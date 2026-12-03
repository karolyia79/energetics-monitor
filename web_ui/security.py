import base64
import binascii
import hashlib
import hmac
import os
import secrets
import sqlite3
import time
from datetime import datetime
from typing import Any, Dict, Optional
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

DEFAULT_USERNAME = "admin"
DEFAULT_PASSWORD = "admin1234"
SESSION_COOKIE_NAME = "ea_session"
SESSION_TTL_SECONDS = 30 * 86400
PBKDF2_ITERATIONS = 200_000

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "data", "energy_analytics.db")

PUBLIC_EXACT_PATHS = {
    "/",
    "/favicon.ico",
    "/api/auth/status",
    "/api/auth/login",
    "/api/auth/logout",
}
PUBLIC_PREFIXES = ("/static/",)

security_router = APIRouter(prefix="/api/auth", tags=["Auth"])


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


def ensure_security_table(conn: sqlite3.Connection) -> None:
    """Létrehozza a security_settings táblát és alapértelmezett admin/admin1234 rekorddal inicializálja."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS security_settings (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            username TEXT NOT NULL DEFAULT 'admin',
            password_hash TEXT NOT NULL DEFAULT '',
            is_default_password INTEGER NOT NULL DEFAULT 1,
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
        ("auth_enabled", "INTEGER NOT NULL DEFAULT 1"),
        ("terminal_enabled", "INTEGER NOT NULL DEFAULT 0"),
        ("session_secret", "TEXT NOT NULL DEFAULT ''"),
        ("updated_at", "TEXT DEFAULT ''"),
    ):
        if col_name not in cols:
            conn.execute(f"ALTER TABLE security_settings ADD COLUMN {col_name} {col_def}")

    row = conn.execute("SELECT * FROM security_settings WHERE id = 1").fetchone()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if not row:
        conn.execute(
            """
            INSERT INTO security_settings (
                id, username, password_hash, is_default_password,
                auth_enabled, terminal_enabled, session_secret, updated_at
            ) VALUES (1, ?, ?, 1, 1, 0, ?, ?)
            """,
            (
                DEFAULT_USERNAME,
                hash_password(DEFAULT_PASSWORD),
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
        sec_key = str(rd.get("session_secret") or "").strip()
        uname = str(rd.get("username") or "").strip() or DEFAULT_USERNAME
        auth_en = int(rd.get("auth_enabled") if rd.get("auth_enabled") is not None else 1)
        term_en = int(rd.get("terminal_enabled") if rd.get("terminal_enabled") is not None else 0)

        if not pw_hash:
            pw_hash = hash_password(DEFAULT_PASSWORD)
            is_def = 1
            auth_en = 1
            term_en = 0
            need_update = True
        if not sec_key:
            sec_key = secrets.token_hex(32)
            need_update = True
        # Biztonsági alapelv: alapértelmezett jelszóval sem a kikapcsolt védelem, sem a terminál nem maradhat aktív
        if is_def == 1 and (auth_en == 0 or term_en == 1):
            auth_en = 1
            term_en = 0
            need_update = True

        if need_update:
            conn.execute(
                """
                UPDATE security_settings SET
                    username = ?,
                    password_hash = ?,
                    is_default_password = ?,
                    auth_enabled = ?,
                    terminal_enabled = ?,
                    session_secret = ?,
                    updated_at = ?
                WHERE id = 1
                """,
                (uname, pw_hash, is_def, auth_en, term_en, sec_key, now_str),
            )
            conn.commit()


def load_security_settings(conn: Optional[sqlite3.Connection] = None) -> Dict[str, Any]:
    own_conn = conn is None
    c = conn if conn is not None else _get_db()
    try:
        ensure_security_table(c)
        row = c.execute("SELECT * FROM security_settings WHERE id = 1").fetchone()
        rd = dict(row) if row else {}
        is_def = bool(int(rd.get("is_default_password", 1)))
        auth_en = True if is_def else bool(int(rd.get("auth_enabled", 1)))
        term_db_en = False if is_def else bool(int(rd.get("terminal_enabled", 0)))
        return {
            "username": str(rd.get("username") or DEFAULT_USERNAME),
            "password_hash": str(rd.get("password_hash") or ""),
            "is_default_password": is_def,
            "auth_enabled": auth_en,
            "terminal_db_enabled": term_db_en,
            "session_secret": str(rd.get("session_secret") or ""),
            "updated_at": str(rd.get("updated_at") or ""),
        }
    finally:
        if own_conn:
            c.close()


def _env_terminal_enabled() -> bool:
    return os.environ.get("ENERGY_ENABLE_TERMINAL", "").strip().lower() in {"1", "true", "yes", "on"}


def terminal_enabled() -> bool:
    """Igaz, ha a terminál engedélyezve van (megváltoztatott jelszó mellett a DB-ben, vagy környezeti változóval)."""
    if _env_terminal_enabled():
        return True
    try:
        cfg = load_security_settings()
        return bool(cfg["terminal_db_enabled"] and not cfg["is_default_password"])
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
    cookie_token = request.cookies.get(SESSION_COOKIE_NAME, "")
    if cookie_token and _verify_session_token(cookie_token, cfg["username"], cfg["session_secret"]):
        return True
    if _check_basic_auth(request.headers.get("authorization", ""), cfg):
        return True
    return False


def _is_auth_required(cfg: Dict[str, Any]) -> bool:
    if os.environ.get("ENERGY_UI_PASSWORD", ""):
        return True
    return bool(cfg["auth_enabled"] or cfg["is_default_password"])


def _set_session_cookie(response: Response, username: str, secret_hex: str) -> None:
    token = _create_session_token(username, secret_hex)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        path="/",
    )


def _is_public_path(path: str) -> bool:
    if path in PUBLIC_EXACT_PATHS:
        return True
    return any(path.startswith(pref) for pref in PUBLIC_PREFIXES)


class SecurityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        # 1. Origin CSRF ellenőrzés minden módosító kérésre
        if request.method.upper() not in SAFE_METHODS:
            origin = request.headers.get("origin")
            if origin and origin != "null":
                origin_host = urlparse(origin).netloc.lower()
                req_host = (request.headers.get("host") or "").lower()
                if not origin_host or origin_host != req_host:
                    return JSONResponse(status_code=403, content={"detail": "Idegen eredetű kérés elutasítva."})
            elif origin == "null":
                return JSONResponse(status_code=403, content={"detail": "Idegen eredetű kérés elutasítva."})

        # 2. Hitelesítés ellenőrzése (a felület vázát és az /api/auth/* végpontokat átengedi a login overlay miatt)
        if not _is_public_path(request.url.path):
            cfg = load_security_settings()
            if _is_auth_required(cfg) and not is_request_authenticated(request, cfg):
                return JSONResponse(
                    status_code=401,
                    content={
                        "detail": "Bejelentkezés szükséges.",
                        "auth_required": True,
                        "is_default_password": cfg["is_default_password"],
                    },
                )

        return await call_next(request)


# --- Pydantic modellek a biztonsági végpontokhoz ---
class LoginPayload(BaseModel):
    username: str
    password: str


class ChangePasswordPayload(BaseModel):
    current_password: str
    new_password: str
    new_username: Optional[str] = None


class ToggleSecurityFeaturePayload(BaseModel):
    enabled: bool
    current_password: str
    risk_acknowledged: bool = False


@security_router.get("/status")
def get_auth_status(request: Request) -> Dict[str, Any]:
    cfg = load_security_settings()
    auth_req = _is_auth_required(cfg)
    authed = (not auth_req) or is_request_authenticated(request, cfg)
    env_term = _env_terminal_enabled()

    if not authed:
        return {
            "auth_enabled": auth_req,
            "authenticated": False,
            "is_default_password": cfg["is_default_password"],
            "username": "",
            "terminal_enabled": False,
            "terminal_db_enabled": False,
            "terminal_env_override": False,
        }

    return {
        "auth_enabled": auth_req,
        "authenticated": True,
        "is_default_password": cfg["is_default_password"],
        "username": cfg["username"],
        "terminal_enabled": bool(env_term or (cfg["terminal_db_enabled"] and not cfg["is_default_password"])),
        "terminal_db_enabled": cfg["terminal_db_enabled"],
        "terminal_env_override": env_term,
        "updated_at": cfg["updated_at"],
    }


@security_router.post("/login")
def login_user(payload: LoginPayload, response: Response) -> Dict[str, Any]:
    cfg = load_security_settings()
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
            raise HTTPException(status_code=401, detail="Hibás felhasználónév vagy jelszó.")

    _set_session_cookie(response, cfg["username"], cfg["session_secret"])
    env_term = _env_terminal_enabled()
    return {
        "status": "ok",
        "authenticated": True,
        "username": cfg["username"],
        "auth_enabled": _is_auth_required(cfg),
        "is_default_password": cfg["is_default_password"],
        "must_change_password": cfg["is_default_password"],
        "terminal_enabled": bool(env_term or (cfg["terminal_db_enabled"] and not cfg["is_default_password"])),
    }


@security_router.post("/logout")
def logout_user(response: Response) -> Dict[str, Any]:
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return {"status": "ok", "authenticated": False}


@security_router.post("/change-password")
def change_password(payload: ChangePasswordPayload, request: Request, response: Response) -> Dict[str, Any]:
    conn = _get_db()
    try:
        cfg = load_security_settings(conn)
        if _is_auth_required(cfg) and not is_request_authenticated(request, cfg):
            raise HTTPException(status_code=401, detail="Bejelentkezés szükséges.")

        if not verify_password(payload.current_password or "", cfg["password_hash"]):
            raise HTTPException(status_code=403, detail="A megadott jelenlegi jelszó hibás.")

        new_pw = payload.new_password or ""
        if len(new_pw) < 8:
            raise HTTPException(status_code=400, detail="Az új jelszónak legalább 8 karakter hosszúnak kell lennie.")
        if new_pw == DEFAULT_PASSWORD:
            raise HTTPException(
                status_code=400,
                detail="Az új jelszó nem lehet az alapértelmezett (admin1234) jelszó.",
            )
        if cfg["is_default_password"] and verify_password(new_pw, cfg["password_hash"]):
            raise HTTPException(status_code=400, detail="Az új jelszónak különböznie kell az alapértelmezett jelszótól.")

        new_user = (payload.new_username or "").strip() if payload.new_username is not None else cfg["username"]
        if not new_user:
            new_user = cfg["username"]
        if len(new_user) < 3 or len(new_user) > 40:
            raise HTTPException(status_code=400, detail="A felhasználónév hossza 3 és 40 karakter között legyen.")

        new_hash = hash_password(new_pw)
        new_secret = secrets.token_hex(32)
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        conn.execute(
            """
            UPDATE security_settings SET
                username = ?,
                password_hash = ?,
                is_default_password = 0,
                session_secret = ?,
                updated_at = ?
            WHERE id = 1
            """,
            (new_user, new_hash, new_secret, now_str),
        )
        conn.commit()

        _set_session_cookie(response, new_user, new_secret)
        return {
            "status": "ok",
            "message": "A jelszó sikeresen megváltoztatva.",
            "username": new_user,
            "is_default_password": False,
        }
    finally:
        conn.close()


@security_router.post("/toggle-auth")
def toggle_auth_enabled(payload: ToggleSecurityFeaturePayload, request: Request, response: Response) -> Dict[str, Any]:
    conn = _get_db()
    try:
        cfg = load_security_settings(conn)
        if _is_auth_required(cfg) and not is_request_authenticated(request, cfg):
            raise HTTPException(status_code=401, detail="Bejelentkezés szükséges.")

        if cfg["is_default_password"]:
            raise HTTPException(
                status_code=403,
                detail="Alapértelmezett jelszóval (admin1234) nem módosítható a jelszavas beléptetés! Előbb változtasd meg a jelszót.",
            )

        if not verify_password(payload.current_password or "", cfg["password_hash"]):
            raise HTTPException(status_code=403, detail="Hibás jelszó! A módosításhoz add meg az aktuális jelszavad.")

        if (not payload.enabled) and (not payload.risk_acknowledged):
            raise HTTPException(
                status_code=400,
                detail="A jelszavas védelem kikapcsolásához el kell fogadni a biztonsági kockázatra vonatkozó figyelmeztetést.",
            )

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            "UPDATE security_settings SET auth_enabled = ?, updated_at = ? WHERE id = 1",
            (1 if payload.enabled else 0, now_str),
        )
        conn.commit()

        # Visszakapcsoláskor friss munkamenet-sütit adunk, hogy ne léptesse ki azonnal a felhasználót
        if payload.enabled:
            _set_session_cookie(response, cfg["username"], cfg["session_secret"])

        return {
            "status": "ok",
            "auth_enabled": bool(payload.enabled),
            "message": (
                "Jelszavas beléptetés bekapcsolva."
                if payload.enabled
                else "Jelszavas beléptetés kikapcsolva."
            ),
        }
    finally:
        conn.close()


@security_router.post("/toggle-terminal")
def toggle_terminal_enabled(payload: ToggleSecurityFeaturePayload, request: Request) -> Dict[str, Any]:
    conn = _get_db()
    try:
        cfg = load_security_settings(conn)
        if _is_auth_required(cfg) and not is_request_authenticated(request, cfg):
            raise HTTPException(status_code=401, detail="Bejelentkezés szükséges.")

        if cfg["is_default_password"]:
            raise HTTPException(
                status_code=403,
                detail="Alapértelmezett jelszóval (admin1234) a terminál nem engedélyezhető! Előbb változtasd meg a jelszót.",
            )

        if not verify_password(payload.current_password or "", cfg["password_hash"]):
            raise HTTPException(
                status_code=403,
                detail="Hibás jelszó! A terminál beállításának módosításához add meg az aktuális jelszavad.",
            )

        if payload.enabled and (not payload.risk_acknowledged):
            raise HTTPException(
                status_code=400,
                detail="A beépített terminál engedélyezéséhez el kell fogadni a biztonsági kockázatra vonatkozó figyelmeztetést.",
            )

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            "UPDATE security_settings SET terminal_enabled = ?, updated_at = ? WHERE id = 1",
            (1 if payload.enabled else 0, now_str),
        )
        conn.commit()

        return {
            "status": "ok",
            "terminal_enabled": bool(payload.enabled or _env_terminal_enabled()),
            "terminal_db_enabled": bool(payload.enabled),
            "message": (
                "Beépített terminál engedélyezve."
                if payload.enabled
                else "Beépített terminál letiltva."
            ),
        }
    finally:
        conn.close()
