import json
import os
import re
import sqlite3
from contextvars import ContextVar, Token
from datetime import datetime
import threading
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LANG_DIR = os.path.join(BASE_DIR, "language")
DB_PATH = os.path.join(BASE_DIR, "data", "energy_analytics.db")
DEFAULT_LANG = "hu"
DEFAULT_CURRENCY = "Ft"
LANG_CODE_RE = re.compile(r"^[a-zA-Z]{2,5}(?:[-_][a-zA-Z0-9]{2,8})?$")
CURRENCY_FORBIDDEN_RE = re.compile(r'[<>"\x27`;\\\x00-\x1f\x7f]')

i18n_router = APIRouter(prefix="/api/i18n", tags=["i18n"])

_cache_lock = threading.Lock()
_file_cache: Dict[str, Tuple[int, Dict[str, Any]]] = {}
_currency_cache: Optional[str] = None
_current_lang_var: ContextVar[str] = ContextVar("ea_current_lang", default=DEFAULT_LANG)


def _get_pref_db() -> sqlite3.Connection:
    parent = os.path.dirname(DB_PATH)
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=30000;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS app_preferences (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL DEFAULT '',
            updated_at TEXT DEFAULT ''
        )
        """
    )
    return conn


def get_currency() -> str:
    global _currency_cache
    with _cache_lock:
        if _currency_cache:
            return _currency_cache
    val = DEFAULT_CURRENCY
    try:
        conn = _get_pref_db()
        try:
            row = conn.execute("SELECT value FROM app_preferences WHERE key = 'currency'").fetchone()
            if row and str(row["value"] or "").strip():
                val = str(row["value"]).strip()[:12]
        finally:
            conn.close()
    except Exception:
        val = DEFAULT_CURRENCY
    with _cache_lock:
        _currency_cache = val
    return val


def set_currency(raw_currency: str, lang: Optional[str] = None) -> str:
    global _currency_cache
    cleaned = str(raw_currency or "").strip()
    if not cleaned:
        raise ValueError(translate("system.currency.err_empty", lang))
    if len(cleaned) > 12 or CURRENCY_FORBIDDEN_RE.search(cleaned):
        raise ValueError(translate("system.currency.err_invalid", lang))

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = _get_pref_db()
    try:
        conn.execute(
            """
            INSERT INTO app_preferences (key, value, updated_at)
            VALUES ('currency', ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value = excluded.value,
                updated_at = excluded.updated_at
            """,
            (cleaned, now_str),
        )
        conn.commit()
    finally:
        conn.close()

    with _cache_lock:
        _currency_cache = cleaned

    try:
        from core_engine.ha_publisher import invalidate_mqtt_discovery_cache
        invalidate_mqtt_discovery_cache()
    except Exception:
        pass

    return cleaned


class CurrencyPayload(BaseModel):
    currency: str


def _normalize_code(code: str) -> str:
    return str(code or "").strip().lower().replace("_", "-")


def _validate_code(code: str) -> str:
    norm = _normalize_code(code)
    if not norm or not LANG_CODE_RE.match(norm):
        raise ValueError(f"Érvénytelen nyelvkód: {code!r}")
    return norm


def _load_lang_file(path: str, fallback_code: str) -> Dict[str, Any]:
    st = os.stat(path)
    mtime_ns = st.st_mtime_ns
    with _cache_lock:
        cached = _file_cache.get(path)
        if cached and cached[0] == mtime_ns:
            return cached[1]

    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)

    if not isinstance(raw, dict):
        raise ValueError(f"Érvénytelen .lang formátum: {path}")

    meta_raw = raw.get("_meta") if isinstance(raw.get("_meta"), dict) else {}
    strings_raw = raw.get("strings") if isinstance(raw.get("strings"), dict) else {}

    # Ha lapos JSON-ként van megadva (strings kulcs nélkül), akkor a nem '_' kulcsokat vesszük szótárnak
    if not strings_raw:
        strings_raw = {k: v for k, v in raw.items() if not str(k).startswith("_") and isinstance(v, str)}

    code = _normalize_code(meta_raw.get("code") or fallback_code)
    meta = {
        "code": code,
        "name": str(meta_raw.get("name") or code.upper()),
        "native_name": str(meta_raw.get("native_name") or meta_raw.get("name") or code.upper()),
        "flag": str(meta_raw.get("flag") or "🌐"),
        "locale": str(meta_raw.get("locale") or (f"{code}-{code.upper()}" if len(code) == 2 else code)),
    }
    strings = {str(k): str(v) for k, v in strings_raw.items() if isinstance(v, str)}
    parsed = {"meta": meta, "strings": strings}

    with _cache_lock:
        _file_cache[path] = (mtime_ns, parsed)
    return parsed


def _scan_lang_files() -> Dict[str, str]:
    found: Dict[str, str] = {}
    if not os.path.isdir(LANG_DIR):
        return found
    for fname in sorted(os.listdir(LANG_DIR)):
        if not fname.lower().endswith(".lang"):
            continue
        stem = fname[:-5]
        try:
            code = _validate_code(stem)
        except ValueError:
            continue
        full_path = os.path.join(LANG_DIR, fname)
        if os.path.isfile(full_path):
            found[code] = full_path
    return found


def list_languages() -> List[Dict[str, str]]:
    files = _scan_lang_files()
    items: List[Dict[str, str]] = []
    for code, path in files.items():
        try:
            data = _load_lang_file(path, code)
            items.append(dict(data["meta"]))
        except Exception:
            continue

    # Alapértelmezett sorrend: hu, en, majd ábécé
    priority = {"hu": 0, "en": 1}
    items.sort(key=lambda m: (priority.get(m["code"], 99), m["code"]))
    return items


def load_translations(lang_code: str) -> Dict[str, Any]:
    files = _scan_lang_files()
    available = list_languages()

    req_code = _normalize_code(lang_code)
    if req_code and not LANG_CODE_RE.match(req_code):
        raise HTTPException(status_code=400, detail="Érvénytelen nyelvkód.")

    # Ha 'en-us' érkezik, de csak 'en' létezik, visszalépünk az alap nyelvkódra
    resolved = req_code
    if resolved not in files and "-" in resolved:
        base_code = resolved.split("-", 1)[0]
        if base_code in files:
            resolved = base_code

    if resolved not in files:
        if DEFAULT_LANG in files:
            resolved = DEFAULT_LANG
        elif files:
            resolved = next(iter(files.keys()))
        else:
            return {
                "lang": DEFAULT_LANG,
                "meta": {"code": DEFAULT_LANG, "name": "Hungarian", "native_name": "Magyar", "flag": "🇭🇺", "locale": "hu-HU"},
                "strings": {},
                "available": [],
            }

    merged_strings: Dict[str, str] = {}
    if DEFAULT_LANG in files:
        try:
            merged_strings.update(_load_lang_file(files[DEFAULT_LANG], DEFAULT_LANG)["strings"])
        except Exception:
            pass

    target_data = _load_lang_file(files[resolved], resolved)
    merged_strings.update(target_data["strings"])

    return {
        "lang": resolved,
        "meta": target_data["meta"],
        "strings": merged_strings,
        "available": available,
    }


def get_request_lang(request: Optional[Request]) -> str:
    if request is None:
        return DEFAULT_LANG
    cookie_lang = _normalize_code(request.cookies.get("ea_lang", ""))
    if cookie_lang and LANG_CODE_RE.match(cookie_lang):
        return cookie_lang
    accept = (request.headers.get("accept-language") or "").strip()
    if accept:
        first = accept.split(",")[0].split(";")[0].strip()
        norm = _normalize_code(first)
        if norm and LANG_CODE_RE.match(norm):
            return norm
    return DEFAULT_LANG


def get_current_lang() -> str:
    return _current_lang_var.get()


def set_current_lang(lang: str) -> Token:
    norm = _normalize_code(lang)
    if not norm or not LANG_CODE_RE.match(norm):
        norm = DEFAULT_LANG
    return _current_lang_var.set(norm)


def reset_current_lang(token: Token) -> None:
    _current_lang_var.reset(token)


def translate(key: str, lang: Optional[str] = None, default: Optional[str] = None, **kwargs: Any) -> str:
    eff_lang = lang if lang else get_current_lang()
    bundle = load_translations(eff_lang)
    text = bundle["strings"].get(key)
    if text is None:
        text = default if default is not None else key
    fmt_kwargs = dict(kwargs)
    if "{cur}" in text and "cur" not in fmt_kwargs:
        fmt_kwargs["cur"] = get_currency()
    if fmt_kwargs:
        try:
            return text.format(**fmt_kwargs)
        except Exception:
            return text
    return text


@i18n_router.get("/languages")
def api_list_languages() -> Dict[str, Any]:
    return {
        "default": DEFAULT_LANG,
        "currency": get_currency(),
        "languages": list_languages(),
    }


@i18n_router.get("/currency")
def api_get_currency() -> Dict[str, Any]:
    return {"currency": get_currency()}


@i18n_router.post("/currency")
def api_set_currency(payload: CurrencyPayload, request: Request) -> Dict[str, Any]:
    lang = get_request_lang(request)
    try:
        saved = set_currency(payload.currency, lang=lang)
        return {
            "status": "ok",
            "currency": saved,
            "message": translate("system.currency.toast_saved", lang, cur=saved),
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@i18n_router.get("/{lang}")
def api_get_translations(lang: str) -> Dict[str, Any]:
    res = load_translations(lang)
    res["currency"] = get_currency()
    return res
