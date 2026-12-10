import base64
import binascii
import hashlib
import hmac
import ipaddress
import json
import logging
import math
import os
import secrets
import sqlite3
import threading
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from web_ui.i18n import get_request_lang, reset_current_lang, set_current_lang, translate

logger = logging.getLogger("energy_analyzer.security")

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

DEFAULT_USERNAME = "admin"
DEFAULT_PASSWORD = "admin1234"
SESSION_COOKIE_NAME = "ea_session"
SESSION_TTL_SECONDS = 30 * 86400
PBKDF2_ITERATIONS = 600_000

# Recovery key karakterkészlet (félreolvasható 0/O/1/I karakterek nélkül, 32 karakter = 5 bit/karakter -> 80 bit entrópia)
RECOVERY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

# Brute-force védelem: max 5 hibás próbálkozás / 60 mp, utána 5 perc (300 mp) zárolás IP-nként
LOGIN_RATE_WINDOW_SEC = 60
LOGIN_RATE_MAX_ATTEMPTS = 5
LOGIN_LOCKOUT_SEC = 300

# Terminál automatikus lezárási tétlenségi idő (alapértelmezett: 10 perc = 600 mp)
DEFAULT_TERMINAL_IDLE_TIMEOUT_SEC = 600

_rate_lock = threading.Lock()
_login_attempts: Dict[str, List[float]] = {}
_login_lockouts: Dict[str, float] = {}

_term_lock = threading.Lock()
_terminal_unlock_state: Dict[str, Any] = {
    "expires_at": 0.0,
    "session_secret": "",
    "session_binding": "",
    "username": "",
}

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "data", "energy_analytics.db")

PUBLIC_EXACT_PATHS = {
    "/",
    "/favicon.ico",
    "/api/auth/status",
    "/api/auth/login",
    "/api/auth/logout",
    "/api/auth/setup",
    "/api/auth/recover",
}
PUBLIC_PREFIXES = ("/static/", "/api/i18n/")

security_router = APIRouter(prefix="/api/auth", tags=["Auth"])


def _env_truthy(var_name: str) -> bool:
    return os.environ.get(var_name, "").strip().lower() in {"1", "true", "yes", "on"}


def get_terminal_idle_timeout_sec() -> int:
    raw = os.environ.get("ENERGY_TERMINAL_IDLE_SEC", "").strip()
    if raw:
        try:
            val = int(raw)
            return max(60, min(3600, val))
        except ValueError:
            pass
    return DEFAULT_TERMINAL_IDLE_TIMEOUT_SEC


def _trusted_proxy_networks() -> List[Any]:
    raw = os.environ.get("ENERGY_TRUSTED_PROXIES", "").strip()
    entries = [e.strip() for e in raw.split(",") if e.strip()] if raw else ["127.0.0.1/32", "::1/128"]
    nets: List[Any] = []
    for entry in entries:
        try:
            nets.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            continue
    return nets


def _is_trusted_proxy(ip_str: str) -> bool:
    if not ip_str:
        return False
    try:
        addr = ipaddress.ip_address(ip_str.strip())
    except ValueError:
        return False
    return any(addr in net for net in _trusted_proxy_networks())


def _is_proxy_headers_trusted(request: Optional[Request]) -> bool:
    if request is None or not _env_truthy("ENERGY_TRUST_PROXY_HEADERS"):
        return False
    direct_ip = (request.client.host if request.client else "") or ""
    return _is_trusted_proxy(direct_ip)


def _get_client_ip(request: Request) -> str:
    direct_ip = (request.client.host if request.client else "") or "unknown"
    if _is_proxy_headers_trusted(request):
        xff = (request.headers.get("x-forwarded-for") or "").strip()
        if xff:
            # Jobbról balra haladva az első nem-proxy IP-t választjuk (XFF spoofing védelem)
            parts = [p.strip() for p in xff.split(",") if p.strip()]
            for candidate in reversed(parts):
                try:
                    ipaddress.ip_address(candidate)
                except ValueError:
                    continue
                if not _is_trusted_proxy(candidate):
                    return candidate
            if parts:
                return parts[-1]
        xri = (request.headers.get("x-real-ip") or "").strip()
        if xri:
            try:
                ipaddress.ip_address(xri)
                return xri
            except ValueError:
                pass
    return direct_ip


def _check_login_rate_limit(client_ip: str) -> Optional[int]:
    now = time.monotonic()
    with _rate_lock:
        locked_until = _login_lockouts.get(client_ip, 0.0)
        if locked_until > now:
            return max(1, int(locked_until - now))
        if client_ip in _login_lockouts:
            _login_lockouts.pop(client_ip, None)
    return None


def _record_failed_login(client_ip: str, reason: str = "bejelentkezési") -> Optional[int]:
    now = time.monotonic()
    cutoff = now - LOGIN_RATE_WINDOW_SEC
    with _rate_lock:
        if len(_login_attempts) > 1000:
            stale = [ip for ip, ts_list in _login_attempts.items() if not ts_list or ts_list[-1] < cutoff]
            for ip in stale:
                _login_attempts.pop(ip, None)
        if len(_login_lockouts) > 1000:
            expired = [ip for ip, until in _login_lockouts.items() if until <= now]
            for ip in expired:
                _login_lockouts.pop(ip, None)

        attempts = [t for t in _login_attempts.get(client_ip, []) if t >= cutoff]
        attempts.append(now)
        if len(attempts) >= LOGIN_RATE_MAX_ATTEMPTS:
            _login_attempts.pop(client_ip, None)
            _login_lockouts[client_ip] = now + LOGIN_LOCKOUT_SEC
            logger.warning(
                "Túl sok sikertelen %s kísérlet (%s) — IP zárolva %d másodpercre.",
                reason,
                client_ip,
                LOGIN_LOCKOUT_SEC,
            )
            return LOGIN_LOCKOUT_SEC
        _login_attempts[client_ip] = attempts
    return None


def _clear_failed_logins(client_ip: str) -> None:
    with _rate_lock:
        _login_attempts.pop(client_ip, None)
        _login_lockouts.pop(client_ip, None)


def _is_https_request(request: Optional[Request]) -> bool:
    if _env_truthy("ENERGY_COOKIE_SECURE"):
        return True
    if request is None:
        return False
    if (request.url.scheme or "").lower() == "https":
        return True
    if _is_proxy_headers_trusted(request):
        xfp = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
        if xfp == "https":
            return True
    return False


def _get_db(db_path: Optional[str] = None) -> sqlite3.Connection:
    target = db_path or DB_PATH
    parent = os.path.dirname(target)
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(target, timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=30000;")
    return conn


def hash_password(password: str, salt_hex: Optional[str] = None) -> str:
    """Sózott PBKDF2-HMAC-SHA256 jelszó-hash előállítása."""
    salt = salt_hex or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        bytes.fromhex(salt),
        PBKDF2_ITERATIONS,
    )
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Időzítésbiztos jelszó-ellenőrzés a tárolt PBKDF2 hash alapján."""
    if not password or not stored_hash:
        return False
    parts = str(stored_hash).split("$")
    if len(parts) != 4 or parts[0] != "pbkdf2_sha256":
        return False
    try:
        iters = int(parts[1])
        salt_bytes = bytes.fromhex(parts[2])
        expected_hex = parts[3]
    except (ValueError, TypeError):
        return False
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_bytes, iters)
    return hmac.compare_digest(dk.hex(), expected_hex)


def _normalize_recovery_key(raw_key: str) -> str:
    cleaned = "".join(ch for ch in str(raw_key or "").upper() if ch.isalnum())
    if cleaned.startswith("EM") and len(cleaned) == 18:
        return cleaned
    return cleaned


def generate_recovery_key() -> Tuple[str, str]:
    """
    Egyszer használatos offline helyreállító kulcs generálása.
    Visszatér: (megjeleníthető kulcs: 'EM-XXXX-XXXX-XXXX-XXXX', PBKDF2 hash).
    """
    groups = [
        "".join(secrets.choice(RECOVERY_ALPHABET) for _ in range(4))
        for _ in range(4)
    ]
    display_key = "EM-" + "-".join(groups)
    norm = _normalize_recovery_key(display_key)
    return display_key, hash_password(norm)


def verify_recovery_key(provided_key: str, stored_hash: str) -> bool:
    if not provided_key or not stored_hash:
        return False
    norm = _normalize_recovery_key(provided_key)
    if len(norm) < 12:
        return False
    return verify_password(norm, stored_hash)


def ensure_security_table(conn: sqlite3.Connection) -> None:
    """
    Létrehozza a security_settings táblát.
    Friss telepítésnél nem állít be gyenge alapjelszót, hanem első indításos
    admin-beállításra (setup_required=1) irányítja a felhasználót.
    """
    conn.execute("""
        CREATE TABLE IF NOT EXISTS security_settings (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            username TEXT NOT NULL DEFAULT 'admin',
            password_hash TEXT NOT NULL DEFAULT '',
            is_default_password INTEGER NOT NULL DEFAULT 1,
            setup_required INTEGER NOT NULL DEFAULT 1,
            recovery_key_hash TEXT NOT NULL DEFAULT '',
            auth_enabled INTEGER NOT NULL DEFAULT 1,
            terminal_enabled INTEGER NOT NULL DEFAULT 0,
            session_secret TEXT NOT NULL DEFAULT '',
            updated_at TEXT DEFAULT ''
        )
    """)

    cols = {r[1] for r in conn.execute("PRAGMA table_info(security_settings)").fetchall()}
    for col_name, col_def in (
        ("username", "TEXT NOT NULL DEFAULT 'admin'"),
        ("password_hash", "TEXT NOT NULL DEFAULT ''"),
        ("is_default_password", "INTEGER NOT NULL DEFAULT 1"),
        ("setup_required", "INTEGER NOT NULL DEFAULT 0"),
        ("recovery_key_hash", "TEXT NOT NULL DEFAULT ''"),
        ("auth_enabled", "INTEGER NOT NULL DEFAULT 1"),
        ("terminal_enabled", "INTEGER NOT NULL DEFAULT 0"),
        ("session_secret", "TEXT NOT NULL DEFAULT ''"),
        ("updated_at", "TEXT DEFAULT ''"),
    ):
        if col_name not in cols:
            conn.execute(f'ALTER TABLE security_settings ADD COLUMN "{col_name}" {col_def}')

    row = conn.execute("SELECT * FROM security_settings WHERE id = 1").fetchone()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if not row:
        # Friss telepítés: kötelező kezdeti jelszóbeállítás (nincs beégetett admin1234!)
        conn.execute(
            """
            INSERT INTO security_settings (
                id, username, password_hash, is_default_password, setup_required,
                recovery_key_hash, auth_enabled, terminal_enabled, session_secret, updated_at
            ) VALUES (1, ?, '', 1, 1, '', 1, 0, ?, ?)
            """,
            (
                DEFAULT_USERNAME,
                secrets.token_hex(32),
                now_str,
            ),
        )
        conn.commit()
    else:
        rd = dict(row)
        need_update = False
        pw_hash = str(rd.get("password_hash") or "").strip()
        is_def = int(rd.get("is_default_password") if rd.get("is_default_password") is not None else 1)
        setup_req = int(rd.get("setup_required") if rd.get("setup_required") is not None else (1 if not pw_hash else 0))
        sec_key = str(rd.get("session_secret") or "").strip()
        uname = str(rd.get("username") or "").strip() or DEFAULT_USERNAME
        auth_en = int(rd.get("auth_enabled") if rd.get("auth_enabled") is not None else 1)
        term_en = int(rd.get("terminal_enabled") if rd.get("terminal_enabled") is not None else 0)

        if not pw_hash:
            if setup_req != 1 or is_def != 1 or auth_en != 1:
                setup_req = 1
                is_def = 1
                auth_en = 1
                need_update = True
        else:
            if setup_req != 0:
                setup_req = 0
                need_update = True

        if not sec_key:
            sec_key = secrets.token_hex(32)
            need_update = True

        # A terminál tartós DB-alapú engedélyezése kivezetve (csak memóriabeli 10 perces unlock élhet)
        if term_en != 0:
            term_en = 0
            need_update = True

        # Biztonsági alapelv: alapértelmezett vagy beállítatlan jelszóval az auth nem maradhat kikapcsolva
        if (is_def == 1 or setup_req == 1) and auth_en == 0:
            auth_en = 1
            need_update = True

        if need_update:
            conn.execute(
                """
                UPDATE security_settings SET
                    username = ?,
                    password_hash = ?,
                    is_default_password = ?,
                    setup_required = ?,
                    auth_enabled = ?,
                    terminal_enabled = ?,
                    session_secret = ?,
                    updated_at = ?
                WHERE id = 1
                """,
                (uname, pw_hash, is_def, setup_req, auth_en, term_en, sec_key, now_str),
            )
            conn.commit()


def load_security_settings(conn: Optional[sqlite3.Connection] = None) -> Dict[str, Any]:
    own_conn = conn is None
    c = conn if conn is not None else _get_db()
    try:
        ensure_security_table(c)
        row = c.execute("SELECT * FROM security_settings WHERE id = 1").fetchone()
        rd = dict(row) if row else {}
        pw_hash = str(rd.get("password_hash") or "").strip()
        setup_req = bool(int(rd.get("setup_required", 1 if not pw_hash else 0))) or (not pw_hash)
        is_def = True if setup_req else bool(int(rd.get("is_default_password", 1)))
        auth_en = True if (setup_req or is_def) else bool(int(rd.get("auth_enabled", 1)))
        rec_hash = str(rd.get("recovery_key_hash") or "").strip()
        return {
            "username": str(rd.get("username") or DEFAULT_USERNAME),
            "password_hash": pw_hash,
            "setup_required": setup_req,
            "is_default_password": is_def,
            "has_recovery_key": bool(rec_hash),
            "recovery_key_hash": rec_hash,
            "auth_enabled": auth_en,
            "terminal_db_enabled": False,
            "session_secret": str(rd.get("session_secret") or ""),
            "updated_at": str(rd.get("updated_at") or ""),
        }
    finally:
        if own_conn:
            c.close()


def _env_terminal_enabled() -> bool:
    return _env_truthy("ENERGY_ENABLE_TERMINAL")


def _get_session_binding(request: Request, cfg: Dict[str, Any]) -> str:
    cookie_token = request.cookies.get(SESSION_COOKIE_NAME, "")
    if cookie_token and _verify_session_token(cookie_token, cfg["username"], cfg["session_secret"]):
        return f"cookie:{hashlib.sha256(cookie_token.encode('utf-8')).hexdigest()[:32]}"
    if _check_basic_auth(request.headers.get("authorization", ""), cfg):
        return f"basic:{cfg['username']}"
    return ""


def _can_use_terminal_base(cfg: Dict[str, Any]) -> bool:
    if cfg.get("setup_required"):
        return False
    if not _is_auth_required(cfg):
        return False
    if cfg.get("is_default_password") and not os.environ.get("ENERGY_UI_PASSWORD", ""):
        return False
    return True


def lock_terminal(reason: str = "") -> None:
    with _term_lock:
        was_active = _terminal_unlock_state["expires_at"] > time.monotonic()
        _terminal_unlock_state["expires_at"] = 0.0
        _terminal_unlock_state["session_secret"] = ""
        _terminal_unlock_state["session_binding"] = ""
        _terminal_unlock_state["username"] = ""
    if was_active and reason:
        logger.info("Beépített terminál lezárva (%s).", reason)


def unlock_terminal_for_request(request: Request, cfg: Dict[str, Any]) -> int:
    timeout_sec = get_terminal_idle_timeout_sec()
    binding = _get_session_binding(request, cfg)
    with _term_lock:
        _terminal_unlock_state["expires_at"] = time.monotonic() + timeout_sec
        _terminal_unlock_state["session_secret"] = cfg.get("session_secret", "")
        _terminal_unlock_state["session_binding"] = binding
        _terminal_unlock_state["username"] = cfg.get("username", "")
    logger.warning(
        "Beépített terminál feloldva (%s, %d mp tétlenségi időzítővel).",
        cfg.get("username", "admin"),
        timeout_sec,
    )
    return timeout_sec


def get_terminal_access_state(request: Optional[Request] = None, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    c = cfg if cfg is not None else load_security_settings()
    timeout_sec = get_terminal_idle_timeout_sec()
    env_on = _env_terminal_enabled()
    can_unlock = _can_use_terminal_base(c)

    if not can_unlock:
        lock_terminal("hitelesítési feltétel nem teljesül")
        return {
            "enabled": False,
            "mode": "off",
            "remaining_sec": 0,
            "timeout_sec": timeout_sec,
            "can_unlock": False,
            "env_override": env_on,
        }

    if request is not None and not is_request_authenticated(request, c):
        return {
            "enabled": False,
            "mode": "off",
            "remaining_sec": 0,
            "timeout_sec": timeout_sec,
            "can_unlock": True,
            "env_override": env_on,
        }

    if env_on:
        return {
            "enabled": True,
            "mode": "env",
            "remaining_sec": 0,
            "timeout_sec": timeout_sec,
            "can_unlock": True,
            "env_override": True,
        }

    now = time.monotonic()
    expired_now = False
    with _term_lock:
        exp = _terminal_unlock_state["expires_at"]
        if exp > 0.0 and now >= exp:
            _terminal_unlock_state["expires_at"] = 0.0
            _terminal_unlock_state["session_secret"] = ""
            _terminal_unlock_state["session_binding"] = ""
            _terminal_unlock_state["username"] = ""
            expired_now = True
            active = False
            rem = 0
        elif exp > now:
            secret_ok = hmac.compare_digest(
                _terminal_unlock_state["session_secret"],
                c.get("session_secret", ""),
            )
            if request is not None:
                req_bind = _get_session_binding(request, c)
                bind_ok = bool(req_bind) and hmac.compare_digest(
                    _terminal_unlock_state["session_binding"],
                    req_bind,
                )
            else:
                bind_ok = True
            active = bool(secret_ok and bind_ok)
            rem = max(1, int(exp - now)) if active else 0
        else:
            active = False
            rem = 0

    if expired_now:
        logger.info("Beépített terminál automatikusan lezárva (%d perc tétlenség után).", timeout_sec // 60)

    return {
        "enabled": active,
        "mode": "timed" if active else "off",
        "remaining_sec": rem,
        "timeout_sec": timeout_sec,
        "can_unlock": True,
        "env_override": False,
    }


def touch_terminal_activity(request: Request, cfg: Dict[str, Any]) -> int:
    """Parancs futtatásakor újraindítja a 10 perces tétlenségi visszaszámlálót."""
    if _env_terminal_enabled():
        return 0
    timeout_sec = get_terminal_idle_timeout_sec()
    req_bind = _get_session_binding(request, cfg)
    now = time.monotonic()
    with _term_lock:
        if (
            _terminal_unlock_state["expires_at"] > now
            and hmac.compare_digest(_terminal_unlock_state["session_secret"], cfg.get("session_secret", ""))
            and req_bind
            and hmac.compare_digest(_terminal_unlock_state["session_binding"], req_bind)
        ):
            _terminal_unlock_state["expires_at"] = now + timeout_sec
            return timeout_sec
    return 0


def terminal_enabled(request: Optional[Request] = None) -> bool:
    """Igaz, ha a terminál jelenleg aktív (szerver env vagy aktív, le nem járt 10 perces feloldás)."""
    try:
        return bool(get_terminal_access_state(request=request)["enabled"])
    except Exception:
        return False


def allowed_hosts() -> list:
    raw = os.environ.get("ENERGY_ALLOWED_HOSTS", "")
    return [h.strip() for h in raw.split(",") if h.strip()]


def _create_session_token(username: str, secret_hex: str, ttl_sec: int = SESSION_TTL_SECONDS) -> str:
    exp = int(time.time()) + int(ttl_sec)
    user_b64 = base64.urlsafe_b64encode(username.encode("utf-8")).decode("ascii")
    payload = f"{user_b64}.{exp}"
    sig = hmac.new(secret_hex.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def _verify_session_token(token: str, expected_username: str, secret_hex: str) -> bool:
    if not token or not secret_hex:
        return False
    parts = token.split(".")
    if len(parts) != 3:
        return False
    user_b64, exp_str, sig = parts
    payload = f"{user_b64}.{exp_str}"
    expected_sig = hmac.new(secret_hex.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected_sig):
        return False
    try:
        exp = int(exp_str)
        if exp < int(time.time()):
            return False
        got_user = base64.urlsafe_b64decode(user_b64.encode("ascii")).decode("utf-8")
    except (ValueError, binascii.Error, UnicodeDecodeError):
        return False
    return secrets.compare_digest(got_user.encode("utf-8"), expected_username.encode("utf-8"))


def _check_basic_auth(header_value: str, cfg: Dict[str, Any]) -> bool:
    if not header_value or not header_value.lower().startswith("basic "):
        return False
    if cfg.get("setup_required"):
        return False
    try:
        decoded = base64.b64decode(header_value[6:].strip()).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError):
        return False
    got_user, sep, got_pass = decoded.partition(":")
    if not sep:
        return False

    # 1. Ellenőrzés a DB-ben tárolt felhasználó/hash ellen
    if secrets.compare_digest(got_user.encode("utf-8"), cfg["username"].encode("utf-8")):
        if verify_password(got_pass, cfg["password_hash"]):
            return True

    # 2. Visszafelé kompatibilitás: ENERGY_UI_PASSWORD környezeti változó (ha meg van adva)
    env_pw = os.environ.get("ENERGY_UI_PASSWORD", "")
    if env_pw:
        env_user = os.environ.get("ENERGY_UI_USER", DEFAULT_USERNAME)
        if secrets.compare_digest(got_user.encode("utf-8"), env_user.encode("utf-8")) and secrets.compare_digest(
            got_pass.encode("utf-8"), env_pw.encode("utf-8")
        ):
            return True

    return False


def is_request_authenticated(request: Request, cfg: Dict[str, Any]) -> bool:
    if cfg.get("setup_required"):
        return False
    cookie_token = request.cookies.get(SESSION_COOKIE_NAME, "")
    if cookie_token and _verify_session_token(cookie_token, cfg["username"], cfg["session_secret"]):
        return True
    if _check_basic_auth(request.headers.get("authorization", ""), cfg):
        return True
    return False


def _is_auth_required(cfg: Dict[str, Any]) -> bool:
    if cfg.get("setup_required"):
        return True
    if os.environ.get("ENERGY_UI_PASSWORD", ""):
        return True
    return bool(cfg["auth_enabled"] or cfg["is_default_password"])


def require_authenticated_admin(request: Request, action_label: str = "ez a művelet") -> Dict[str, Any]:
    """
    Kiemelt kockázatú műveletek (db-reset, frissítés indítása, terminál) védelme:
    kikapcsolt jelszóvédelem mellett blokkolja a futtatást, aktív védelemnél pedig
    érvényes hitelesítést követel meg.
    """
    lang = get_request_lang(request)
    cfg = load_security_settings()
    if cfg.get("setup_required"):
        raise HTTPException(
            status_code=403,
            detail=translate("api.sec.setup_first", lang),
        )
    if not _is_auth_required(cfg):
        raise HTTPException(
            status_code=403,
            detail=translate("api.sec.blocked_no_auth", lang, action=action_label),
        )
    if not is_request_authenticated(request, cfg):
        raise HTTPException(status_code=401, detail=translate("api.sec.login_required", lang))
    return cfg


def _set_session_cookie(
    response: Response,
    username: str,
    secret_hex: str,
    request: Optional[Request] = None,
) -> None:
    token = _create_session_token(username, secret_hex)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        secure=_is_https_request(request),
        samesite="lax",
        path="/",
    )


def _is_public_path(path: str, method: str = "GET") -> bool:
    if path in PUBLIC_EXACT_PATHS:
        return True
    if path.startswith("/api/i18n/"):
        return method.upper() in SAFE_METHODS
    return any(path.startswith(pref) for pref in PUBLIC_PREFIXES)


def _get_allowed_request_hosts(request: Request) -> set:
    hosts = set()
    req_host = (request.headers.get("host") or "").strip().lower()
    if req_host:
        hosts.add(req_host)
    if _is_proxy_headers_trusted(request):
        xfh = (request.headers.get("x-forwarded-host") or "").split(",")[0].strip().lower()
        if xfh:
            hosts.add(xfh)
    return hosts


def _check_csrf_headers(request: Request) -> Optional[str]:
    """Ellenőrzi az Origin, Referer és Sec-Fetch-Site fejléceket módosító kéréseknél."""
    lang = get_request_lang(request)
    allowed_req_hosts = _get_allowed_request_hosts(request)

    sec_fetch_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
    if sec_fetch_site and sec_fetch_site not in {"same-origin", "none"}:
        return translate("api.sec.csrf_sec_fetch", lang)

    origin = request.headers.get("origin")
    referer = request.headers.get("referer")

    if origin is not None:
        if not origin or origin == "null":
            return translate("api.sec.csrf_origin", lang)
        origin_host = urlparse(origin).netloc.lower()
        if not allowed_req_hosts or not origin_host or origin_host not in allowed_req_hosts:
            return translate("api.sec.csrf_origin", lang)
        return None

    if referer is not None:
        ref_host = urlparse(referer).netloc.lower()
        if not allowed_req_hosts or not ref_host or ref_host not in allowed_req_hosts:
            return translate("api.sec.csrf_referer", lang)
        return None

    has_session_cookie = bool(request.cookies.get(SESSION_COOKIE_NAME))
    has_basic_auth = (request.headers.get("authorization") or "").lower().startswith("basic ")
    if has_session_cookie and not has_basic_auth:
        return translate("api.sec.csrf_missing", lang)

    return None


def _validate_new_credentials(username: str, password: str, lang: str = "hu") -> Tuple[str, str]:
    clean_user = (username or "").strip()
    if len(clean_user) < 3 or len(clean_user) > 40:
        raise HTTPException(status_code=400, detail=translate("api.sec.user_len", lang))
    new_pw = password or ""
    if len(new_pw) < 8:
        raise HTTPException(status_code=400, detail=translate("api.sec.pw_len", lang))
    if new_pw == DEFAULT_PASSWORD:
        raise HTTPException(
            status_code=400,
            detail=translate("api.sec.pw_default_forbidden", lang),
        )
    return clean_user, new_pw


_NON_FINITE_STR_TOKENS = {
    "nan", "+nan", "-nan",
    "inf", "+inf", "-inf",
    "infinity", "+infinity", "-infinity",
}
_FREE_TEXT_JSON_KEYS = {"password", "current_password", "new_password", "command", "note", "recovery_key"}
_MAX_JSON_INSPECT_BYTES = 5 * 1024 * 1024


def _reject_non_finite_constant(token: str) -> None:
    raise ValueError(f"Non-finite JSON constant: {token}")


def _contains_non_finite_value(obj: Any, parent_key: str = "") -> bool:
    if isinstance(obj, float):
        return not math.isfinite(obj)
    if isinstance(obj, str):
        if parent_key.lower() in _FREE_TEXT_JSON_KEYS:
            return False
        return obj.strip().lower() in _NON_FINITE_STR_TOKENS
    if isinstance(obj, dict):
        return any(_contains_non_finite_value(v, str(k)) for k, v in obj.items())
    if isinstance(obj, list):
        return any(_contains_non_finite_value(v, parent_key) for v in obj)
    return False


class JsonSafetyMiddleware:
    """
    Tisztán ASGI middleware (stream- és Starlette-kompatibilis):
    elutasítja a NaN / Infinity / -Infinity értékeket minden JSON módosító kérésben.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method") or "GET").upper()
        if method in SAFE_METHODS:
            await self.app(scope, receive, send)
            return

        content_type = ""
        for k, v in scope.get("headers") or ():
            if k.lower() == b"content-type":
                content_type = v.decode("latin-1", errors="ignore").lower()
                break

        if "application/json" not in content_type:
            await self.app(scope, receive, send)
            return

        chunks: List[bytes] = []
        total_len = 0
        more_body = True
        while more_body:
            message = await receive()
            msg_type = message.get("type")
            if msg_type == "http.disconnect":
                return
            if msg_type != "http.request":
                continue
            chunk = message.get("body", b"")
            if chunk:
                total_len += len(chunk)
                chunks.append(chunk)
                if total_len > _MAX_JSON_INSPECT_BYTES:
                    break
            more_body = bool(message.get("more_body", False))

        raw_body = b"".join(chunks)
        if not more_body and raw_body.strip():
            invalid_num = False
            try:
                parsed = json.loads(raw_body.decode("utf-8"), parse_constant=_reject_non_finite_constant)
                if _contains_non_finite_value(parsed):
                    invalid_num = True
            except ValueError as exc:
                if "Non-finite JSON constant" in str(exc):
                    invalid_num = True
            except UnicodeDecodeError:
                pass

            if invalid_num:
                req = Request(scope)
                lang = get_request_lang(req)
                resp = JSONResponse(
                    status_code=400,
                    content={"detail": translate("api.sec.invalid_number", lang)},
                )
                await resp(scope, receive, send)
                return

        sent_buffered = False

        async def replay_receive():
            nonlocal sent_buffered
            if not sent_buffered:
                sent_buffered = True
                return {"type": "http.request", "body": raw_body, "more_body": more_body}
            return await receive()

        await self.app(scope, replay_receive, send)


def _needs_hash_upgrade(stored_hash: str) -> bool:
    parts = str(stored_hash or "").split("$")
    if len(parts) != 4 or parts[0] != "pbkdf2_sha256":
        return False
    try:
        return int(parts[1]) < PBKDF2_ITERATIONS
    except (ValueError, TypeError):
        return False


class SecurityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        lang = get_request_lang(request)
        lang_tok = set_current_lang(lang)
        try:
            # 1. CSRF ellenőrzés minden módosító kérésre
            if request.method.upper() not in SAFE_METHODS:
                csrf_err = _check_csrf_headers(request)
                if csrf_err:
                    return JSONResponse(status_code=403, content={"detail": csrf_err})

            # 2. Hitelesítés ellenőrzése (a felület vázát és az /api/auth/* végpontokat átengedi a login/setup overlay miatt)
            if not _is_public_path(request.url.path, request.method):
                cfg = load_security_settings()
                if cfg.get("setup_required"):
                    return JSONResponse(
                        status_code=401,
                        content={
                            "detail": translate("api.sec.setup_required_msg", lang),
                            "auth_required": True,
                            "setup_required": True,
                            "is_default_password": True,
                        },
                    )
                if _is_auth_required(cfg):
                    auth_hdr = request.headers.get("authorization", "")
                    has_basic = auth_hdr.lower().startswith("basic ")
                    client_ip = _get_client_ip(request)

                    if has_basic:
                        retry_after = _check_login_rate_limit(client_ip)
                        if retry_after is not None:
                            return JSONResponse(
                                status_code=429,
                                headers={"Retry-After": str(retry_after)},
                                content={"detail": translate("api.sec.rate_limit_auth", lang, sec=retry_after)},
                            )

                    if not is_request_authenticated(request, cfg):
                        if has_basic:
                            locked = _record_failed_login(client_ip, "HTTP Basic")
                            if locked is not None:
                                return JSONResponse(
                                    status_code=429,
                                    headers={"Retry-After": str(locked)},
                                    content={"detail": translate("api.sec.rate_limit_auth", lang, sec=locked)},
                                )
                        return JSONResponse(
                            status_code=401,
                            content={
                                "detail": translate("api.sec.login_required", lang),
                                "auth_required": True,
                                "setup_required": False,
                                "is_default_password": cfg["is_default_password"],
                            },
                        )
                    elif has_basic:
                        _clear_failed_logins(client_ip)

            return await call_next(request)
        finally:
            reset_current_lang(lang_tok)


# --- Pydantic modellek a biztonsági végpontokhoz ---
class LoginPayload(BaseModel):
    username: str
    password: str


class InitialSetupPayload(BaseModel):
    username: str = DEFAULT_USERNAME
    password: str


class RecoverPasswordPayload(BaseModel):
    username: str
    recovery_key: str
    new_password: str


class RegenerateRecoveryKeyPayload(BaseModel):
    current_password: str


class ChangePasswordPayload(BaseModel):
    current_password: str
    new_password: str
    new_username: Optional[str] = None


class ToggleSecurityFeaturePayload(BaseModel):
    enabled: bool
    current_password: str = ""
    risk_acknowledged: bool = False


@security_router.get("/status")
def get_auth_status(request: Request) -> Dict[str, Any]:
    cfg = load_security_settings()
    auth_req = _is_auth_required(cfg)
    authed = (not cfg["setup_required"]) and ((not auth_req) or is_request_authenticated(request, cfg))

    if not authed:
        return {
            "auth_enabled": auth_req,
            "authenticated": False,
            "setup_required": cfg["setup_required"],
            "is_default_password": cfg["is_default_password"],
            "has_recovery_key": cfg["has_recovery_key"],
            "username": "",
            "terminal_enabled": False,
            "terminal_mode": "off",
            "terminal_remaining_sec": 0,
            "terminal_timeout_sec": get_terminal_idle_timeout_sec(),
            "terminal_can_unlock": False,
            "terminal_db_enabled": False,
            "terminal_env_override": False,
        }

    term_st = get_terminal_access_state(request=request, cfg=cfg)
    return {
        "auth_enabled": auth_req,
        "authenticated": True,
        "setup_required": False,
        "is_default_password": cfg["is_default_password"],
        "has_recovery_key": cfg["has_recovery_key"],
        "username": cfg["username"],
        "terminal_enabled": term_st["enabled"],
        "terminal_mode": term_st["mode"],
        "terminal_remaining_sec": term_st["remaining_sec"],
        "terminal_timeout_sec": term_st["timeout_sec"],
        "terminal_can_unlock": term_st["can_unlock"],
        "terminal_db_enabled": False,
        "terminal_env_override": term_st["env_override"],
        "updated_at": cfg["updated_at"],
    }


@security_router.post("/setup")
def initial_admin_setup(payload: InitialSetupPayload, request: Request, response: Response) -> Dict[str, Any]:
    """Első indításos admin fiók létrehozása (kizárólag setup_required=True állapotban hívható)."""
    lang = get_request_lang(request)
    conn = _get_db()
    try:
        cfg = load_security_settings(conn)
        if not cfg["setup_required"]:
            raise HTTPException(
                status_code=403,
                detail=translate("api.sec.setup_done", lang),
            )

        clean_user, new_pw = _validate_new_credentials(payload.username, payload.password, lang=lang)
        new_hash = hash_password(new_pw)
        new_secret = secrets.token_hex(32)
        recovery_plain, recovery_hash = generate_recovery_key()
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        conn.execute(
            """
            UPDATE security_settings SET
                username = ?,
                password_hash = ?,
                is_default_password = 0,
                setup_required = 0,
                recovery_key_hash = ?,
                auth_enabled = 1,
                terminal_enabled = 0,
                session_secret = ?,
                updated_at = ?
            WHERE id = 1
            """,
            (clean_user, new_hash, recovery_hash, new_secret, now_str),
        )
        conn.commit()

        lock_terminal("kezdeti beállítás")
        _set_session_cookie(response, clean_user, new_secret, request=request)
        logger.info("Kezdeti admin fiók sikeresen létrehozva (%s).", clean_user)
        return {
            "status": "ok",
            "authenticated": True,
            "setup_required": False,
            "is_default_password": False,
            "has_recovery_key": True,
            "username": clean_user,
            "recovery_key": recovery_plain,
            "message": translate("api.sec.setup_ok", lang),
        }
    finally:
        conn.close()


@security_router.post("/login")
def login_user(payload: LoginPayload, request: Request, response: Response) -> Dict[str, Any]:
    lang = get_request_lang(request)
    client_ip = _get_client_ip(request)
    retry_after = _check_login_rate_limit(client_ip)
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            headers={"Retry-After": str(retry_after)},
            detail=translate("api.sec.rate_limit_login", lang, sec=retry_after),
        )

    cfg = load_security_settings()
    if cfg["setup_required"]:
        raise HTTPException(
            status_code=403,
            detail=translate("api.sec.setup_before_login", lang),
        )

    got_user = (payload.username or "").strip()
    got_pass = payload.password or ""

    user_ok = secrets.compare_digest(got_user.encode("utf-8"), cfg["username"].encode("utf-8"))
    pass_ok = verify_password(got_pass, cfg["password_hash"])

    if not (user_ok and pass_ok):
        env_pw = os.environ.get("ENERGY_UI_PASSWORD", "")
        env_user = os.environ.get("ENERGY_UI_USER", DEFAULT_USERNAME)
        if not (
            env_pw
            and secrets.compare_digest(got_user.encode("utf-8"), env_user.encode("utf-8"))
            and secrets.compare_digest(got_pass.encode("utf-8"), env_pw.encode("utf-8"))
        ):
            locked = _record_failed_login(client_ip, "bejelentkezési")
            if locked is not None:
                raise HTTPException(
                    status_code=429,
                    headers={"Retry-After": str(locked)},
                    detail=translate("api.sec.rate_limit_login", lang, sec=locked),
                )
            raise HTTPException(status_code=401, detail=translate("api.sec.bad_creds", lang))

    # Régebbi (<600k iterációs) jelszóhash transzparens frissítése sikeres belépéskor
    if user_ok and pass_ok and _needs_hash_upgrade(cfg["password_hash"]):
        try:
            conn_up = _get_db()
            try:
                upgraded_hash = hash_password(got_pass)
                conn_up.execute(
                    "UPDATE security_settings SET password_hash = ?, updated_at = ? WHERE id = 1",
                    (upgraded_hash, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
                )
                conn_up.commit()
                logger.info("Jelszóhash automatikusan frissítve %d PBKDF2 iterációra.", PBKDF2_ITERATIONS)
            finally:
                conn_up.close()
        except Exception:
            pass

    _clear_failed_logins(client_ip)
    _set_session_cookie(response, cfg["username"], cfg["session_secret"], request=request)
    return {
        "status": "ok",
        "authenticated": True,
        "username": cfg["username"],
        "auth_enabled": _is_auth_required(cfg),
        "setup_required": False,
        "is_default_password": cfg["is_default_password"],
        "has_recovery_key": cfg["has_recovery_key"],
        "must_change_password": cfg["is_default_password"],
        "terminal_enabled": False,
    }


@security_router.post("/recover")
def recover_password(payload: RecoverPasswordPayload, request: Request, response: Response) -> Dict[str, Any]:
    """Offline jelszó-visszaállítás egyszer használatos helyreállító kulccsal (rate-limited)."""
    lang = get_request_lang(request)
    client_ip = _get_client_ip(request)
    retry_after = _check_login_rate_limit(client_ip)
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            headers={"Retry-After": str(retry_after)},
            detail=translate("api.sec.rate_limit_generic", lang, sec=retry_after),
        )

    conn = _get_db()
    try:
        cfg = load_security_settings(conn)
        if cfg["setup_required"]:
            raise HTTPException(status_code=400, detail=translate("api.sec.no_account", lang))
        if not cfg["has_recovery_key"]:
            raise HTTPException(status_code=403, detail=translate("api.sec.no_recovery_key", lang))

        got_user = (payload.username or "").strip()
        user_ok = secrets.compare_digest(got_user.encode("utf-8"), cfg["username"].encode("utf-8"))
        key_ok = verify_recovery_key(payload.recovery_key or "", cfg["recovery_key_hash"])

        if not (user_ok and key_ok):
            locked = _record_failed_login(client_ip, "helyreállítási")
            if locked is not None:
                raise HTTPException(
                    status_code=429,
                    headers={"Retry-After": str(locked)},
                    detail=translate("api.sec.rate_limit_generic", lang, sec=locked),
                )
            raise HTTPException(status_code=403, detail=translate("api.sec.bad_recovery", lang))

        _, new_pw = _validate_new_credentials(cfg["username"], payload.new_password, lang=lang)
        new_hash = hash_password(new_pw)
        new_secret = secrets.token_hex(32)
        next_recovery_plain, next_recovery_hash = generate_recovery_key()
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        conn.execute(
            """
            UPDATE security_settings SET
                password_hash = ?,
                is_default_password = 0,
                setup_required = 0,
                recovery_key_hash = ?,
                auth_enabled = 1,
                terminal_enabled = 0,
                session_secret = ?,
                updated_at = ?
            WHERE id = 1
            """,
            (new_hash, next_recovery_hash, new_secret, now_str),
        )
        conn.commit()

        _clear_failed_logins(client_ip)
        lock_terminal("jelszó-visszaállítás")
        _set_session_cookie(response, cfg["username"], new_secret, request=request)
        logger.warning("Jelszó visszaállítva helyreállító kulccsal (%s, IP: %s) — új kulcs generálva.", cfg["username"], client_ip)
        return {
            "status": "ok",
            "authenticated": True,
            "username": cfg["username"],
            "recovery_key": next_recovery_plain,
            "message": translate("api.sec.recover_ok", lang),
        }
    finally:
        conn.close()


@security_router.post("/recovery-key/regenerate")
def regenerate_recovery_key(payload: RegenerateRecoveryKeyPayload, request: Request) -> Dict[str, Any]:
    """Új egyszer használatos helyreállító kulcs generálása a jelenlegi jelszó megerősítésével."""
    lang = get_request_lang(request)
    client_ip = _get_client_ip(request)
    retry_after = _check_login_rate_limit(client_ip)
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            headers={"Retry-After": str(retry_after)},
            detail=translate("api.sec.rate_limit_generic", lang, sec=retry_after),
        )

    conn = _get_db()
    try:
        cfg = load_security_settings(conn)
        if cfg["setup_required"]:
            raise HTTPException(status_code=403, detail=translate("api.sec.setup_first", lang))
        if _is_auth_required(cfg) and not is_request_authenticated(request, cfg):
            raise HTTPException(status_code=401, detail=translate("api.sec.login_required", lang))
        if cfg["is_default_password"]:
            raise HTTPException(status_code=403, detail=translate("api.sec.change_default_first", lang))

        if not verify_password(payload.current_password or "", cfg["password_hash"]):
            locked = _record_failed_login(client_ip, "kulcsgenerálási")
            if locked is not None:
                raise HTTPException(
                    status_code=429,
                    headers={"Retry-After": str(locked)},
                    detail=translate("api.sec.rate_limit_generic", lang, sec=locked),
                )
            raise HTTPException(status_code=403, detail=translate("api.sec.bad_pw_regen", lang))

        _clear_failed_logins(client_ip)
        recovery_plain, recovery_hash = generate_recovery_key()
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            "UPDATE security_settings SET recovery_key_hash = ?, updated_at = ? WHERE id = 1",
            (recovery_hash, now_str),
        )
        conn.commit()
        logger.info("Új offline helyreállító kulcs generálva (%s).", cfg["username"])
        return {
            "status": "ok",
            "has_recovery_key": True,
            "recovery_key": recovery_plain,
            "message": translate("api.sec.regen_ok", lang),
        }
    finally:
        conn.close()


@security_router.post("/logout")
def logout_user(request: Request, response: Response) -> Dict[str, Any]:
    lock_terminal("kijelentkezés")
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        secure=_is_https_request(request),
        samesite="lax",
    )
    return {"status": "ok", "authenticated": False}


@security_router.post("/change-password")
def change_password(payload: ChangePasswordPayload, request: Request, response: Response) -> Dict[str, Any]:
    lang = get_request_lang(request)
    client_ip = _get_client_ip(request)
    retry_after = _check_login_rate_limit(client_ip)
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            headers={"Retry-After": str(retry_after)},
            detail=translate("api.sec.rate_limit_generic", lang, sec=retry_after),
        )

    conn = _get_db()
    try:
        cfg = load_security_settings(conn)
        if cfg["setup_required"]:
            raise HTTPException(status_code=403, detail=translate("api.sec.setup_first", lang))
        if _is_auth_required(cfg) and not is_request_authenticated(request, cfg):
            raise HTTPException(status_code=401, detail=translate("api.sec.login_required", lang))

        if not verify_password(payload.current_password or "", cfg["password_hash"]):
            locked = _record_failed_login(client_ip, "jelszócsere")
            if locked is not None:
                raise HTTPException(
                    status_code=429,
                    headers={"Retry-After": str(locked)},
                    detail=translate("api.sec.rate_limit_generic", lang, sec=locked),
                )
            raise HTTPException(status_code=403, detail=translate("api.sec.bad_cur_pw", lang))

        new_user_raw = payload.new_username if payload.new_username is not None else cfg["username"]
        new_user, new_pw = _validate_new_credentials(new_user_raw or cfg["username"], payload.new_password, lang=lang)
        if cfg["is_default_password"] and verify_password(new_pw, cfg["password_hash"]):
            raise HTTPException(status_code=400, detail=translate("api.sec.pw_must_differ", lang))

        new_hash = hash_password(new_pw)
        new_secret = secrets.token_hex(32)
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        # Ha még nem volt helyreállító kulcs, jelszócserekor automatikusan generálunk egyet
        generated_recovery = None
        rec_hash = cfg["recovery_key_hash"]
        if not rec_hash:
            generated_recovery, rec_hash = generate_recovery_key()

        conn.execute(
            """
            UPDATE security_settings SET
                username = ?,
                password_hash = ?,
                is_default_password = 0,
                setup_required = 0,
                recovery_key_hash = ?,
                session_secret = ?,
                updated_at = ?
            WHERE id = 1
            """,
            (new_user, new_hash, rec_hash, new_secret, now_str),
        )
        conn.commit()

        _clear_failed_logins(client_ip)
        lock_terminal("jelszócsere")
        _set_session_cookie(response, new_user, new_secret, request=request)
        logger.info("Felhasználónév / belépési jelszó frissítve (%s).", new_user)
        res = {
            "status": "ok",
            "message": translate("api.sec.pw_changed", lang),
            "username": new_user,
            "is_default_password": False,
            "has_recovery_key": True,
        }
        if generated_recovery:
            res["recovery_key"] = generated_recovery
        return res
    finally:
        conn.close()


@security_router.post("/toggle-auth")
def toggle_auth_enabled(payload: ToggleSecurityFeaturePayload, request: Request, response: Response) -> Dict[str, Any]:
    lang = get_request_lang(request)
    client_ip = _get_client_ip(request)
    retry_after = _check_login_rate_limit(client_ip)
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            headers={"Retry-After": str(retry_after)},
            detail=translate("api.sec.rate_limit_generic", lang, sec=retry_after),
        )

    conn = _get_db()
    try:
        cfg = load_security_settings(conn)
        if cfg["setup_required"]:
            raise HTTPException(status_code=403, detail=translate("api.sec.setup_first", lang))
        if _is_auth_required(cfg) and not is_request_authenticated(request, cfg):
            raise HTTPException(status_code=401, detail=translate("api.sec.login_required", lang))

        if cfg["is_default_password"]:
            raise HTTPException(status_code=403, detail=translate("api.sec.default_no_toggle_auth", lang))

        if not verify_password(payload.current_password or "", cfg["password_hash"]):
            locked = _record_failed_login(client_ip, "biztonsági beállítás")
            if locked is not None:
                raise HTTPException(
                    status_code=429,
                    headers={"Retry-After": str(locked)},
                    detail=translate("api.sec.rate_limit_generic", lang, sec=locked),
                )
            raise HTTPException(status_code=403, detail=translate("api.sec.bad_pw_toggle", lang))

        if (not payload.enabled) and (not payload.risk_acknowledged):
            raise HTTPException(status_code=400, detail=translate("api.sec.need_risk_auth", lang))

        _clear_failed_logins(client_ip)
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            "UPDATE security_settings SET auth_enabled = ?, terminal_enabled = 0, updated_at = ? WHERE id = 1",
            (1 if payload.enabled else 0, now_str),
        )
        conn.commit()

        if not payload.enabled:
            lock_terminal("jelszóvédelem kikapcsolva")
        else:
            _set_session_cookie(response, cfg["username"], cfg["session_secret"], request=request)

        logger.warning(
            "Jelszavas beléptetés állapota módosítva: %s",
            "BEKAPCSOLVA" if payload.enabled else "KIKAPCSOLVA (DB reset, frissítés és terminál zárolva)",
        )
        return {
            "status": "ok",
            "auth_enabled": bool(payload.enabled),
            "message": (
                translate("api.sec.auth_enabled_ok", lang)
                if payload.enabled
                else translate("api.sec.auth_disabled_ok", lang)
            ),
        }
    finally:
        conn.close()


@security_router.post("/toggle-terminal")
def toggle_terminal_enabled(payload: ToggleSecurityFeaturePayload, request: Request) -> Dict[str, Any]:
    """
    A beépített terminál ideiglenes feloldása (10 perc tétlenségi lejárattal) vagy azonnali lezárása.
    - Feloldás (enabled=True): kizárólag aktív jelszavas beléptetés mellett, kockázat-elfogadással
      és a jelszó újbóli megadásával (rate-limited).
    - Lezárás (enabled=False): 1 kattintással, azonnal lezárja a munkamenetet.
    """
    lang = get_request_lang(request)
    cfg = load_security_settings()
    if cfg["setup_required"]:
        raise HTTPException(status_code=403, detail=translate("api.sec.setup_first", lang))
    if _is_auth_required(cfg) and not is_request_authenticated(request, cfg):
        raise HTTPException(status_code=401, detail=translate("api.sec.login_required", lang))

    if not payload.enabled:
        lock_terminal("felhasználói lezárás")
        term_st = get_terminal_access_state(request=request, cfg=cfg)
        return {
            "status": "ok",
            "terminal_enabled": term_st["enabled"],
            "terminal_mode": term_st["mode"],
            "terminal_remaining_sec": term_st["remaining_sec"],
            "terminal_timeout_sec": term_st["timeout_sec"],
            "terminal_db_enabled": False,
            "message": (
                translate("api.sec.term_locked_ok", lang)
                if not term_st["enabled"]
                else translate("api.sec.term_locked_env", lang)
            ),
        }

    # --- Feloldás (enabled=True) ---
    if not _is_auth_required(cfg):
        raise HTTPException(status_code=403, detail=translate("api.sec.term_needs_auth", lang))
    if cfg["is_default_password"]:
        raise HTTPException(status_code=403, detail=translate("api.sec.default_no_term", lang))

    client_ip = _get_client_ip(request)
    retry_after = _check_login_rate_limit(client_ip)
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            headers={"Retry-After": str(retry_after)},
            detail=translate("api.sec.rate_limit_term", lang, sec=retry_after),
        )

    if not payload.risk_acknowledged:
        raise HTTPException(status_code=400, detail=translate("api.sec.need_risk_term", lang))

    if not verify_password(payload.current_password or "", cfg["password_hash"]):
        locked = _record_failed_login(client_ip, "terminál-feloldási")
        if locked is not None:
            raise HTTPException(
                status_code=429,
                headers={"Retry-After": str(locked)},
                detail=translate("api.sec.rate_limit_term", lang, sec=locked),
            )
        raise HTTPException(status_code=403, detail=translate("api.sec.bad_pw_term", lang))

    _clear_failed_logins(client_ip)
    rem_sec = unlock_terminal_for_request(request, cfg)
    mins = max(1, rem_sec // 60)
    return {
        "status": "ok",
        "terminal_enabled": True,
        "terminal_mode": "timed",
        "terminal_remaining_sec": rem_sec,
        "terminal_timeout_sec": rem_sec,
        "terminal_db_enabled": False,
        "message": translate("api.sec.term_unlocked_ok", lang, mins=mins),
    }
