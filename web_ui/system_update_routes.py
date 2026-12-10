import hashlib
import hmac
import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Body, HTTPException, Query, Request
from pydantic import BaseModel

from core_engine.ha_lts_sync import repair_rollup_from_snapshots, scan_rollup_vs_snapshots_anomalies

from web_ui.db_migrator import sync_database
from web_ui.logger import sys_logger
from web_ui.i18n import get_request_lang, translate
from web_ui.security import require_authenticated_admin

router = APIRouter(prefix="/api/system/update", tags=["SystemUpdate"])

GITHUB_REPO = "karolyia79/energetics-monitor"
GITHUB_REPO_URL = f"https://github.com/{GITHUB_REPO}"
GITHUB_LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
GITHUB_RELEASES_LIST_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases?per_page=25"
GITHUB_TAG_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/tags/{{tag}}"
CHECK_CACHE_TTL_SEC = 15 * 60  # 15 perc

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERSION_FILE = os.path.join(BASE_DIR, "VERSION")
DB_PATH = os.path.join(BASE_DIR, "data", "energy_analytics.db")
BACKUP_DIR = os.path.join(BASE_DIR, "data", "backups")
SCHEMA_PATH = os.path.join(BASE_DIR, "data", "schema.json")
REQUIREMENTS_PATH = os.path.join(BASE_DIR, "requirements.txt")

ALLOWED_DOWNLOAD_HOSTS = {
    "api.github.com",
    "github.com",
    "codeload.github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
}
SHA256_HEX_RE = re.compile(r"\b([0-9a-fA-F]{64})\b")
TAG_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def _checksum_policy() -> str:
    """
    Visszatér:
      - 'strict': ENERGY_UPDATE_REQUIRE_CHECKSUM=1 (soha nem enged checksum nélküli csomagot)
      - 'off':    ENERGY_UPDATE_REQUIRE_CHECKSUM=0 (opcionális)
      - 'default': alapértelmezetten kötelező, kivéve ha a felhasználó régi rollbacknél kifejezetten jóváhagyja
    """
    raw = os.environ.get("ENERGY_UPDATE_REQUIRE_CHECKSUM", "").strip().lower()
    if raw in {"1", "true", "yes", "on"}:
        return "strict"
    if raw in {"0", "false", "no", "off"}:
        return "off"
    return "default"


def _require_checksum_env() -> bool:
    return _checksum_policy() != "off"


def _validate_github_download_url(url: str) -> str:
    parsed = urllib.parse.urlparse(str(url or "").strip())
    if parsed.scheme != "https":
        raise ValueError(f"Csak HTTPS letöltési URL engedélyezett: {url}")
    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_DOWNLOAD_HOSTS:
        raise ValueError(f"Nem megbízható letöltési host: {host}")
    if host in {"api.github.com", "github.com", "codeload.github.com"}:
        if GITHUB_REPO.lower() not in (parsed.path or "").lower():
            raise ValueError(f"A letöltési útvonal nem a várt repóra ({GITHUB_REPO}) mutat.")
    return parsed.geturl()


def _select_release_package_and_checksum(rel: Dict[str, Any]) -> Dict[str, Any]:
    """
    Kiválasztja a letöltendő csomag URL-jét és az opcionális SHA256 ellenőrző összeget.
    Prioritás:
      1) Csatolt .tar.gz release asset + hozzá tartozó SHA256SUMS / *.sha256 asset
      2) GitHub tarball_url + SHA256SUMS / *.sha256 asset vagy 'SHA256: <64 hex>' a kiadási jegyzetben
    """
    assets = rel.get("assets") if isinstance(rel.get("assets"), list) else []
    tarball_url = str(rel.get("tarball_url") or "").strip()
    release_body = str(rel.get("body") or "")

    tar_asset = None
    checksum_asset = None
    for a in assets:
        if not isinstance(a, dict):
            continue
        name = str(a.get("name") or "").strip()
        low = name.lower()
        dl = str(a.get("browser_download_url") or "").strip()
        if not dl:
            continue
        if (low.endswith(".tar.gz") or low.endswith(".tgz")) and tar_asset is None:
            tar_asset = {"name": name, "url": dl}
        elif (
            low.endswith(".sha256")
            or low.endswith(".sha256.txt")
            or "sha256sum" in low
            or "checksum" in low
        ) and checksum_asset is None:
            checksum_asset = {"name": name, "url": dl}

    download_url = tar_asset["url"] if tar_asset else tarball_url
    asset_name = tar_asset["name"] if tar_asset else ""

    inline_sha = None
    m_body = re.search(r"sha256\s*[:=]\s*([0-9a-fA-F]{64})", release_body, re.IGNORECASE)
    if m_body:
        inline_sha = m_body.group(1).lower()

    has_checksum = bool(checksum_asset or inline_sha)
    checksum_source = (
        f"asset:{checksum_asset['name']}"
        if checksum_asset
        else ("release_notes" if inline_sha else "none")
    )
    return {
        "download_url": download_url,
        "asset_name": asset_name,
        "checksum_asset": checksum_asset,
        "inline_sha256": inline_sha,
        "has_checksum": has_checksum,
        "checksum_source": checksum_source,
    }


def _fetch_expected_sha256(pkg_info: Dict[str, Any]) -> Optional[str]:
    cs_asset = pkg_info.get("checksum_asset")
    if cs_asset and cs_asset.get("url"):
        safe_url = _validate_github_download_url(cs_asset["url"])
        req = urllib.request.Request(
            safe_url,
            headers={"User-Agent": "energetics-monitor-updater/1.0"},
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            text = resp.read(65536).decode("utf-8", errors="replace")
        asset_name = (pkg_info.get("asset_name") or "").lower()
        first_hash = None
        for line in text.splitlines():
            line_s = line.strip()
            if not line_s or line_s.startswith("#"):
                continue
            m = SHA256_HEX_RE.search(line_s)
            if not m:
                continue
            h_hex = m.group(1).lower()
            if first_hash is None:
                first_hash = h_hex
            if asset_name and asset_name in line_s.lower():
                return h_hex
        if first_hash:
            return first_hash
    return pkg_info.get("inline_sha256")

# Gyökér szinten védett mappák / fájlok (frissítéskor soha nem töröljük vagy írjuk felül)
PROTECTED_TOP_NAMES = {
    "venv",
    ".venv",
    ".git",
    "__pycache__",
    ".env",
    "VERSION",
}

# A data/ mappán belül védett elemek (adatbázis, mentések, naplók megmaradnak; schema.json frissülhet)
PROTECTED_DATA_NAMES = {
    "energy_analytics.db",
    "energy_analytics.db-wal",
    "energy_analytics.db-shm",
    "backups",
    "system.log",
}

_cache_lock = threading.Lock()
_cached_check: Optional[Dict[str, Any]] = None
_cached_check_ts: float = 0.0
_cached_releases: Optional[List[Dict[str, Any]]] = None
_cached_releases_ts: float = 0.0

_update_lock = threading.Lock()
_update_state: Dict[str, Any] = {
    "state": "idle",  # idle | running | restarting | done | error
    "target_version": None,
    "started_at": None,
    "finished_at": None,
    "logs": [],
    "error": None,
}


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _append_update_log(msg: str) -> None:
    line = f"[{_now_str()}] {msg}"
    with _update_lock:
        _update_state["logs"].append(line)
        if len(_update_state["logs"]) > 200:
            _update_state["logs"] = _update_state["logs"][-200:]


def _get_update_state_snapshot() -> Dict[str, Any]:
    with _update_lock:
        return {
            "state": _update_state["state"],
            "target_version": _update_state["target_version"],
            "started_at": _update_state["started_at"],
            "finished_at": _update_state["finished_at"],
            "logs": list(_update_state["logs"]),
            "error": _update_state["error"],
        }


def get_current_version() -> Tuple[str, bool]:
    """Kiolvassa a helyi VERSION fájlt (vagy git taget, ha létezik)."""
    if os.path.exists(VERSION_FILE):
        try:
            with open(VERSION_FILE, "r", encoding="utf-8-sig") as f:
                ver = f.read().strip()
            if ver:
                return ver, True
        except OSError:
            pass

    if os.path.isdir(os.path.join(BASE_DIR, ".git")):
        try:
            proc = subprocess.run(
                ["git", "describe", "--tags", "--abbrev=0"],
                cwd=BASE_DIR,
                capture_output=True,
                text=True,
                timeout=5,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.strip(), True
        except Exception:
            pass

    return "v0.0.0", False


def _get_local_version_mtime_iso() -> Optional[str]:
    if not os.path.exists(VERSION_FILE):
        return None
    try:
        ts = os.path.getmtime(VERSION_FILE)
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%dT%H:%M:%S")
    except OSError:
        return None


def _parse_version_tuple(ver_str: Optional[str]) -> Optional[Tuple[Tuple[int, ...], int, str]]:
    """
    Szemantikus verzió összehasonlító kulcs:
    ((major, minor, patch, ...), is_stable_flag, prerelease_str)
    A stabil kiadás (is_stable_flag=1) újabbnak számít az azonos számú előzetesnél (0).
    """
    if not ver_str:
        return None
    s = str(ver_str).strip()
    if s.lower().startswith("v"):
        s = s[1:]
    m = re.match(r"^(\d+(?:\.\d+)*)(?:[-._]?(.*))?$", s)
    if not m:
        return None
    nums = tuple(int(p) for p in m.group(1).split("."))
    pre = (m.group(2) or "").strip().lower()
    is_stable = 0 if pre else 1
    return (nums, is_stable, pre)


def is_newer_version(current_ver: str, latest_ver: Optional[str]) -> bool:
    if not latest_ver:
        return False
    cur_clean = str(current_ver or "").strip()
    lat_clean = str(latest_ver or "").strip()
    if not lat_clean:
        return False
    if cur_clean.lstrip("vV") == lat_clean.lstrip("vV"):
        return False

    cur_p = _parse_version_tuple(cur_clean)
    lat_p = _parse_version_tuple(lat_clean)
    if cur_p is not None and lat_p is not None:
        max_len = max(len(cur_p[0]), len(lat_p[0]))
        cur_nums = cur_p[0] + (0,) * (max_len - len(cur_p[0]))
        lat_nums = lat_p[0] + (0,) * (max_len - len(lat_p[0]))
        if lat_nums != cur_nums:
            return lat_nums > cur_nums
        if lat_p[1] != cur_p[1]:
            return lat_p[1] > cur_p[1]
        return lat_p[2] > cur_p[2]

    return cur_clean != lat_clean


def _github_get_json(url: str) -> Dict[str, Any]:
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "energetics-monitor-updater/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=12) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw)


def _fetch_latest_github_release() -> Dict[str, Any]:
    return _github_get_json(GITHUB_LATEST_RELEASE_API)


def _list_github_releases_internal(force: bool = False) -> Dict[str, Any]:
    global _cached_releases, _cached_releases_ts

    cur_ver, _ = get_current_version()
    now_mono = time.monotonic()
    raw_items: Optional[List[Dict[str, Any]]] = None
    is_cached = False

    with _cache_lock:
        if (
            not force
            and _cached_releases is not None
            and (now_mono - _cached_releases_ts) < CHECK_CACHE_TTL_SEC
        ):
            raw_items = [dict(it) for it in _cached_releases]
            is_cached = True

    if raw_items is None:
        raw_list = _github_get_json(GITHUB_RELEASES_LIST_API)
        parsed: List[Dict[str, Any]] = []
        if isinstance(raw_list, list):
            for rel in raw_list:
                if not isinstance(rel, dict) or rel.get("draft"):
                    continue
                tag = str(rel.get("tag_name") or "").strip()
                if not tag or not TAG_NAME_RE.match(tag):
                    continue
                pkg_info = _select_release_package_and_checksum(rel)
                parsed.append({
                    "tag": tag,
                    "name": str(rel.get("name") or tag).strip(),
                    "published_at": rel.get("published_at"),
                    "release_url": str(rel.get("html_url") or f"{GITHUB_REPO_URL}/releases").strip(),
                    "release_notes": str(rel.get("body") or "").strip(),
                    "prerelease": bool(rel.get("prerelease", False)),
                    "tarball_url": pkg_info["download_url"] or None,
                    "has_checksum": pkg_info["has_checksum"],
                    "checksum_source": pkg_info["checksum_source"],
                })
        with _cache_lock:
            _cached_releases = [dict(it) for it in parsed]
            _cached_releases_ts = now_mono
        raw_items = parsed

    latest_stable_tag = next((it["tag"] for it in raw_items if not it.get("prerelease")), None)
    if not latest_stable_tag and raw_items:
        latest_stable_tag = raw_items[0]["tag"]

    cur_norm = str(cur_ver or "").strip().lstrip("vV")
    lat_norm = str(latest_stable_tag or "").strip().lstrip("vV")
    enriched: List[Dict[str, Any]] = []
    for it in raw_items:
        row = dict(it)
        t_norm = str(row["tag"]).strip().lstrip("vV")
        row["is_current"] = bool(cur_norm and t_norm == cur_norm)
        row["is_latest"] = bool(lat_norm and t_norm == lat_norm)
        row["is_upgrade"] = is_newer_version(cur_ver, row["tag"])
        row["is_downgrade"] = is_newer_version(row["tag"], cur_ver)
        enriched.append(row)

    return {
        "status": "ok",
        "current_version": cur_ver,
        "latest_version": latest_stable_tag,
        "checksum_policy": _checksum_policy(),
        "require_checksum": _require_checksum_env(),
        "cached": is_cached,
        "releases": enriched,
    }


def _fetch_release_by_tag(tag: str) -> Optional[Dict[str, Any]]:
    clean = str(tag or "").strip()
    if not clean or clean == "v0.0.0":
        return None
    candidates = [clean]
    if clean.lower().startswith("v"):
        candidates.append(clean[1:])
    else:
        candidates.append(f"v{clean}")

    for cand in candidates:
        url = GITHUB_TAG_RELEASE_API.format(tag=urllib.parse.quote(cand, safe=""))
        try:
            return _github_get_json(url)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                continue
            return None
        except Exception:
            return None
    return None


def _resolve_current_release_info(
    cur_ver: str,
    latest_tag: Optional[str],
    latest_name: Optional[str],
    latest_notes: str,
    latest_published_at: Optional[str],
    latest_url: str,
) -> Dict[str, Any]:
    """Visszaadja a telepített verzió kiadási dátumát és release notes leírását."""
    cur_norm = str(cur_ver or "").strip().lstrip("vV")
    lat_norm = str(latest_tag or "").strip().lstrip("vV")

    if cur_norm and lat_norm and cur_norm == lat_norm:
        return {
            "current_release_name": latest_name or cur_ver,
            "current_release_notes": latest_notes or "",
            "current_published_at": latest_published_at,
            "current_published_source": "github" if latest_published_at else "none",
            "current_release_url": latest_url or f"{GITHUB_REPO_URL}/releases",
        }

    tag_rel = _fetch_release_by_tag(cur_ver)
    if tag_rel:
        t_name = str(tag_rel.get("name") or tag_rel.get("tag_name") or cur_ver).strip()
        t_body = str(tag_rel.get("body") or "").strip()
        t_pub = tag_rel.get("published_at")
        t_url = str(tag_rel.get("html_url") or f"{GITHUB_REPO_URL}/releases").strip()
        return {
            "current_release_name": t_name,
            "current_release_notes": t_body,
            "current_published_at": t_pub,
            "current_published_source": "github" if t_pub else "none",
            "current_release_url": t_url,
        }

    local_dt = _get_local_version_mtime_iso()
    return {
        "current_release_name": cur_ver,
        "current_release_notes": "",
        "current_published_at": local_dt,
        "current_published_source": "local_file" if local_dt else "none",
        "current_release_url": f"{GITHUB_REPO_URL}/releases",
    }


def _localized_check_message(res: Dict[str, Any], lang: str) -> str:
    st = res.get("status")
    if st == "ok":
        if res.get("update_available") and res.get("latest_version"):
            return translate("api.upd.new_ver", lang, tag=res.get("latest_version"))
        return translate("api.upd.up_to_date", lang, ver=res.get("current_version"))
    if st == "no_release":
        return translate("api.upd.no_release", lang)
    if res.get("_err_kind") == "rate_limit":
        return translate("api.upd.rate_limit", lang)
    if res.get("_err_kind") == "http":
        return translate("api.upd.http_err", lang, code=res.get("_err_code", ""))
    if res.get("_err_kind") == "conn":
        return translate("api.upd.conn_err", lang, err=res.get("_err_detail", ""))
    return str(res.get("message") or "")


def _check_release_internal(force: bool = False, lang: str = "hu") -> Dict[str, Any]:
    global _cached_check, _cached_check_ts

    cur_ver, has_version_file = get_current_version()
    now_mono = time.monotonic()

    with _cache_lock:
        if (
            not force
            and _cached_check is not None
            and _cached_check.get("current_version") == cur_ver
            and (now_mono - _cached_check_ts) < CHECK_CACHE_TTL_SEC
        ):
            res = dict(_cached_check)
            res["has_version_file"] = has_version_file
            res["update_available"] = is_newer_version(cur_ver, res.get("latest_version"))
            res["cached"] = True
            res["message"] = _localized_check_message(res, lang)
            res["update_state"] = _get_update_state_snapshot()
            return res

    local_mtime = _get_local_version_mtime_iso()
    base_res: Dict[str, Any] = {
        "repo": GITHUB_REPO,
        "repo_url": GITHUB_REPO_URL,
        "current_version": cur_ver,
        "has_version_file": has_version_file,
        "current_release_name": cur_ver,
        "current_release_notes": "",
        "current_published_at": local_mtime,
        "current_published_source": "local_file" if local_mtime else "none",
        "current_release_url": f"{GITHUB_REPO_URL}/releases",
        "latest_version": None,
        "release_name": None,
        "release_notes": "",
        "release_url": f"{GITHUB_REPO_URL}/releases",
        "published_at": None,
        "tarball_url": None,
        "has_checksum": False,
        "checksum_source": "none",
        "require_checksum": _require_checksum_env(),
        "update_available": False,
        "checked_at": _now_str(),
        "cached": False,
        "status": "ok",
        "message": "",
    }

    try:
        rel = _fetch_latest_github_release()
        tag = str(rel.get("tag_name") or "").strip()
        rel_name = str(rel.get("name") or tag).strip()
        rel_body = str(rel.get("body") or "").strip()
        rel_url = str(rel.get("html_url") or f"{GITHUB_REPO_URL}/releases").strip()
        published_at = rel.get("published_at")
        pkg_info = _select_release_package_and_checksum(rel)
        tarball_url = pkg_info["download_url"]

        upd_avail = is_newer_version(cur_ver, tag)
        cur_info = _resolve_current_release_info(
            cur_ver=cur_ver,
            latest_tag=tag,
            latest_name=rel_name,
            latest_notes=rel_body,
            latest_published_at=published_at,
            latest_url=rel_url,
        )

        base_res.update(cur_info)
        base_res.update({
            "latest_version": tag or None,
            "release_name": rel_name or None,
            "release_notes": rel_body,
            "release_url": rel_url,
            "published_at": published_at,
            "tarball_url": tarball_url or None,
            "has_checksum": pkg_info["has_checksum"],
            "checksum_source": pkg_info["checksum_source"],
            "require_checksum": _require_checksum_env(),
            "update_available": upd_avail,
            "status": "ok",
            "message": (
                f"Új verzió érhető el: {tag}"
                if upd_avail
                else f"A rendszer naprakész ({cur_ver})."
            ),
        })
    except urllib.error.HTTPError as e:
        if e.code == 404:
            base_res["status"] = "no_release"
        elif e.code in (403, 429):
            base_res["status"] = "error"
            base_res["_err_kind"] = "rate_limit"
        else:
            base_res["status"] = "error"
            base_res["_err_kind"] = "http"
            base_res["_err_code"] = e.code
    except Exception as e:
        base_res["status"] = "error"
        base_res["_err_kind"] = "conn"
        base_res["_err_detail"] = str(e)

    base_res["message"] = _localized_check_message(base_res, lang)

    with _cache_lock:
        _cached_check = dict(base_res)
        _cached_check_ts = now_mono

    base_res["update_state"] = _get_update_state_snapshot()
    return base_res


def _file_sha256(path: str) -> str:
    if not os.path.exists(path):
        return ""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _create_pre_update_backup(prefix: str = "pre_update") -> str:
    os.makedirs(BACKUP_DIR, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_prefix = re.sub(r"[^A-Za-z0-9_-]+", "_", prefix).strip("_") or "pre_update"
    backup_file = os.path.join(BACKUP_DIR, f"{safe_prefix}_{ts}.db")
    if os.path.exists(DB_PATH):
        src = sqlite3.connect(DB_PATH)
        dst = sqlite3.connect(backup_file)
        with dst:
            src.backup(dst)
        dst.close()
        src.close()
    return os.path.basename(backup_file)


def _safe_extract_tarball(tar_path: str, dest_dir: str) -> str:
    abs_dest = os.path.abspath(dest_dir)
    with tarfile.open(tar_path, "r:gz") as tf:
        safe_members = []
        for member in tf.getmembers():
            if member.issym() or member.islnk() or member.isdev() or member.isfifo():
                raise ValueError(f"Tiltott fájltípus (link/eszköz) az archívumban: {member.name}")
            if os.path.isabs(member.name):
                raise ValueError(f"Abszolút útvonal az archívumban: {member.name}")
            target_path = os.path.abspath(os.path.join(abs_dest, member.name))
            if not (target_path == abs_dest or target_path.startswith(abs_dest + os.sep)):
                raise ValueError(f"Nem biztonságos útvonal az archívumban: {member.name}")
            safe_members.append(member)
        tf.extractall(path=abs_dest, members=safe_members)

    entries = [
        os.path.join(abs_dest, name)
        for name in os.listdir(abs_dest)
        if os.path.isdir(os.path.join(abs_dest, name))
    ]
    if len(entries) == 1:
        return entries[0]
    return abs_dest


def _should_skip_relpath(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/").strip("/")
    if not norm:
        return True
    parts = norm.split("/")
    if parts[0] in PROTECTED_TOP_NAMES:
        return True
    if any(p == "__pycache__" or p.endswith(".pyc") for p in parts):
        return True
    if parts[0] == "data":
        if len(parts) >= 2 and (
            parts[1] in PROTECTED_DATA_NAMES
            or parts[1].endswith(".db")
            or parts[1].endswith(".db-wal")
            or parts[1].endswith(".db-shm")
            or parts[1].endswith(".log")
        ):
            return True
    return False


def _copy_release_tree(src_root: str, dst_root: str) -> int:
    copied_files = 0
    for dirpath, dirnames, filenames in os.walk(src_root):
        rel_dir = os.path.relpath(dirpath, src_root)
        if rel_dir == ".":
            rel_dir = ""

        kept_dirs = []
        for d in dirnames:
            rel_sub = os.path.join(rel_dir, d) if rel_dir else d
            if not _should_skip_relpath(rel_sub):
                kept_dirs.append(d)
        dirnames[:] = kept_dirs

        for fname in filenames:
            rel_file = os.path.join(rel_dir, fname) if rel_dir else fname
            if _should_skip_relpath(rel_file):
                continue
            src_file = os.path.join(dirpath, fname)
            dst_file = os.path.join(dst_root, rel_file)
            os.makedirs(os.path.dirname(dst_file), exist_ok=True)
            shutil.copy2(src_file, dst_file)
            copied_files += 1
    return copied_files


def _trigger_graceful_restart() -> None:
    """
    A systemd unit fájlban `Restart=always` és `RestartSec=5` van beállítva,
    így a SIGTERM jelzésre az uvicorn tisztán leáll, a systemd pedig 5 mp múlva újraindítja.
    """
    time.sleep(1.5)
    os.kill(os.getpid(), signal.SIGTERM)


def _run_update_worker(
    expected_tag: Optional[str] = None,
    target_tag: Optional[str] = None,
    allow_missing_checksum: bool = False,
) -> None:
    global _cached_check, _cached_check_ts, _cached_releases, _cached_releases_ts
    tmp_dir = None
    try:
        cur_ver, _ = get_current_version()
        clean_target = (target_tag or "").strip()
        if clean_target:
            _append_update_log(f"🔍 Kiválasztott GitHub Release lekérése: {clean_target}...")
            rel = _fetch_release_by_tag(clean_target)
            if not rel:
                raise RuntimeError(translate("api.upd.err_tag_not_found", tag=clean_target))
        else:
            _append_update_log("🔍 Legfrissebb GitHub Release lekérése...")
            rel = _fetch_latest_github_release()

        tag = str(rel.get("tag_name") or "").strip()
        pkg_info = _select_release_package_and_checksum(rel)
        tarball_url = pkg_info["download_url"]
        if not tag or not tarball_url:
            raise RuntimeError("A GitHub Release nem tartalmaz letölthető csomagot.")

        if clean_target and tag.lstrip("vV") != clean_target.lstrip("vV"):
            raise RuntimeError(
                f"Verzió-eltérés (tag pinning): a kiválasztott verzió '{clean_target}', "
                f"de a GitHub válasza '{tag}' volt."
            )
        if (not clean_target) and expected_tag and expected_tag.strip() and expected_tag.strip() != tag:
            raise RuntimeError(
                f"Verzió-eltérés (tag pinning): a jóváhagyott verzió '{expected_tag.strip()}', "
                f"de a GitHubon jelenleg '{tag}' a legfrissebb. Frissítsd az oldalt és ellenőrizd újra!"
            )

        safe_download_url = _validate_github_download_url(tarball_url)

        expected_sha = _fetch_expected_sha256(pkg_info)
        policy = _checksum_policy()
        if not expected_sha:
            if policy == "strict":
                raise RuntimeError(translate("api.upd.err_no_checksum_strict"))
            if policy == "default" and not allow_missing_checksum:
                raise RuntimeError(translate("api.upd.err_no_checksum"))

        with _update_lock:
            _update_state["target_version"] = tag

        is_downgrade = is_newer_version(tag, cur_ver)
        is_reinstall = cur_ver.lstrip("vV") == tag.lstrip("vV")
        if is_downgrade:
            _append_update_log(f"⏪ Visszaállítás (rollback): {cur_ver} → {tag}")
        elif is_reinstall:
            _append_update_log(f"🔁 Újratelepítés: {tag}")
        else:
            _append_update_log(f"📦 Célverzió: {cur_ver} → {tag}")

        _append_update_log("💾 Biztonsági adatbázis-mentés készítése...")
        backup_prefix = f"pre_rollback_{cur_ver}_to_{tag}" if is_downgrade else "pre_update"
        backup_name = _create_pre_update_backup(prefix=backup_prefix)
        _append_update_log(f"✅ Adatbázis elmentve: data/backups/{backup_name}")

        old_req_hash = _file_sha256(REQUIREMENTS_PATH)

        tmp_dir = tempfile.mkdtemp(prefix="em_update_")
        tar_path = os.path.join(tmp_dir, "release.tar.gz")
        extract_dir = os.path.join(tmp_dir, "extracted")
        os.makedirs(extract_dir, exist_ok=True)

        _append_update_log("⬇️ Release csomag letöltése GitHubról...")
        req = urllib.request.Request(
            safe_download_url,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": "energetics-monitor-updater/1.0",
            },
        )
        with urllib.request.urlopen(req, timeout=60) as resp, open(tar_path, "wb") as out_f:
            final_url = resp.geturl()
            _validate_github_download_url(final_url)
            shutil.copyfileobj(resp, out_f)

        size_kb = round(os.path.getsize(tar_path) / 1024.0, 1)
        actual_sha = _file_sha256(tar_path).lower()
        if expected_sha:
            if not hmac.compare_digest(actual_sha, expected_sha.lower()):
                raise RuntimeError(
                    f"SHA256 integritási hiba! Várt: {expected_sha[:16]}..., "
                    f"kapott: {actual_sha[:16]}... — a frissítés megszakítva."
                )
            _append_update_log(f"🛡️ SHA256 ellenőrzés sikeres ({pkg_info['checksum_source']}): {actual_sha[:16]}...")
        else:
            _append_update_log(f"⚠️ A kiadás nem tartalmaz SHA256 checksumot (letöltött SHA256: {actual_sha[:16]}...).")

        _append_update_log(f"✅ Letöltés kész ({size_kb} KB). Kicsomagolás...")

        src_root = _safe_extract_tarball(tar_path, extract_dir)
        copied = _copy_release_tree(src_root, BASE_DIR)
        _append_update_log(f"📂 {copied} fájl sikeresen frissítve (adatbázis, mentések és venv megőrizve).")

        with open(VERSION_FILE, "w", encoding="utf-8") as vf:
            vf.write(tag + "\n")
        _append_update_log(f"🏷️ VERSION fájl frissítve: {tag}")

        new_req_hash = _file_sha256(REQUIREMENTS_PATH)
        if new_req_hash and new_req_hash != old_req_hash:
            _append_update_log("📦 A requirements.txt változott — Python csomagok frissítése...")
            proc = subprocess.run(
                [sys.executable, "-m", "pip", "install", "-r", REQUIREMENTS_PATH],
                cwd=BASE_DIR,
                capture_output=True,
                text=True,
                timeout=180,
            )
            if proc.returncode != 0:
                _append_update_log(f"⚠️ pip figyelmeztetés: {proc.stderr.strip()[:300]}")
            else:
                _append_update_log("✅ Python függőségek naprakészek.")

        _append_update_log("🗄️ Adatbázis-séma szinkronizálása (schema.json)...")
        sync_database(DB_PATH, SCHEMA_PATH)
        _append_update_log("✅ Séma szinkronizálva.")

        with _cache_lock:
            _cached_check = None
            _cached_check_ts = 0.0
            _cached_releases = None
            _cached_releases_ts = 0.0

        with _update_lock:
            _update_state["state"] = "restarting"
            _update_state["finished_at"] = _now_str()
        _append_update_log("🔄 Szolgáltatás újraindítása (systemd ~5 mp múlva újraindítja)...")

        threading.Thread(target=_trigger_graceful_restart, daemon=True).start()
    except Exception as e:
        sys_logger.error(f"Rendszerfrissítési hiba: {e}", exc_info=True)
        with _update_lock:
            _update_state["state"] = "error"
            _update_state["error"] = str(e)
            _update_state["finished_at"] = _now_str()
        _append_update_log(f"❌ Hiba történt: {e}")
    finally:
        if tmp_dir and os.path.isdir(tmp_dir):
            shutil.rmtree(tmp_dir, ignore_errors=True)


@router.get("/check")
def check_for_updates(request: Request, force: bool = Query(False)) -> Dict[str, Any]:
    lang = get_request_lang(request)
    return _check_release_internal(force=force, lang=lang)


@router.get("/releases")
def list_available_releases(request: Request, force: bool = Query(False)) -> Dict[str, Any]:
    lang = get_request_lang(request)
    try:
        return _list_github_releases_internal(force=force)
    except urllib.error.HTTPError as e:
        if e.code in (403, 429):
            raise HTTPException(status_code=429, detail=translate("api.upd.rate_limit", lang))
        raise HTTPException(status_code=502, detail=translate("api.upd.http_err", lang, code=e.code))
    except Exception as e:
        raise HTTPException(status_code=502, detail=translate("api.upd.conn_err", lang, err=str(e)))


@router.get("/status")
def get_update_status() -> Dict[str, Any]:
    cur_ver, _ = get_current_version()
    st = _get_update_state_snapshot()
    st["current_version"] = cur_ver
    return st


class UpdateApplyPayload(BaseModel):
    expected_tag: Optional[str] = None
    target_tag: Optional[str] = None
    allow_missing_checksum: bool = False


@router.post("/apply")
def apply_latest_update(
    request: Request,
    payload: Optional[UpdateApplyPayload] = Body(default=None),
) -> Dict[str, Any]:
    lang = get_request_lang(request)
    require_authenticated_admin(request, translate("api.upd.action_label", lang))
    expected_tag = (payload.expected_tag or "").strip() if payload else None
    target_tag = (payload.target_tag or "").strip() if payload else None
    allow_missing_checksum = bool(payload.allow_missing_checksum) if payload else False

    if target_tag and not TAG_NAME_RE.match(target_tag):
        raise HTTPException(status_code=400, detail=translate("api.upd.err_bad_tag", lang, tag=target_tag))

    with _update_lock:
        if _update_state["state"] in ("running", "restarting"):
            raise HTTPException(status_code=409, detail=translate("api.upd.already_running", lang))
        _update_state["state"] = "running"
        _update_state["target_version"] = target_tag or expected_tag or None
        _update_state["started_at"] = _now_str()
        _update_state["finished_at"] = None
        _update_state["logs"] = []
        _update_state["error"] = None

    threading.Thread(
        target=_run_update_worker,
        args=(expected_tag, target_tag, allow_missing_checksum),
        daemon=True,
    ).start()
    return {"status": "started", "update_state": _get_update_state_snapshot()}


class DbAnomalyRepairTarget(BaseModel):
    date_str: str
    col: str


class DbAnomalyRepairPayload(BaseModel):
    targets: List[DbAnomalyRepairTarget]
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    days_back: int = 30


@router.get("/db-anomalies")
def get_db_snapshot_anomalies(
    columns: Optional[str] = Query(None),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    days_back: int = Query(30),
) -> Dict[str, Any]:
    col_list = [c.strip() for c in (columns or "").split(",") if c.strip()] if columns else None
    conn = sqlite3.connect(DB_PATH, timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        return scan_rollup_vs_snapshots_anomalies(
            conn,
            columns=col_list,
            start_date_str=start_date,
            end_date_str=end_date,
            days_back=days_back,
        )
    finally:
        conn.close()


@router.post("/db-anomalies/repair")
def post_db_snapshot_repair(payload: DbAnomalyRepairPayload, request: Request) -> Dict[str, Any]:
    lang = get_request_lang(request)
    require_authenticated_admin(request, translate("api.upd.action_db_repair", lang))
    conn = sqlite3.connect(DB_PATH, timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        t_dicts = [{"date_str": t.date_str, "col": t.col} for t in (payload.targets or [])]
        return repair_rollup_from_snapshots(
            conn,
            targets=t_dicts,
            start_date_str=payload.start_date,
            end_date_str=payload.end_date,
            days_back=payload.days_back,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    finally:
        conn.close()
