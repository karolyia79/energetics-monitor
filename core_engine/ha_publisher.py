import asyncio
import base64
import hashlib
import hmac
import inspect
import json
import logging
import os
import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from web_ui.i18n import get_currency, translate

logger = logging.getLogger("energy_analyzer.mqtt_publisher")

try:
    import paho.mqtt.client as mqtt  # type: ignore
    PAHO_AVAILABLE = True
except Exception:
    mqtt = None
    PAHO_AVAILABLE = False

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "data", "energy_analytics.db")
VERSION_PATH = os.path.join(BASE_DIR, "VERSION")

PREFIX_RE = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
DISCOVERY_PREFIX_RE = re.compile(r"^[a-zA-Z0-9_-]{1,40}$")
DAILY_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")

GROUP_META: Dict[str, Dict[str, Any]] = {
    "heating": {
        "label": "Fűtés & Puffer",
        "description": "Puffertartály tárolt hő, áthidalási idő, pillanatnyi hőveszteség és fűtési költség.",
        "default_schedule": {"mode": "interval", "interval_sec": 60, "daily_time": "08:00"},
    },
    "costs": {
        "label": "Rezsi & Keretek",
        "description": "Napi, havi és éves előrejelzett költségek, valamint rezsikeret kihasználtság.",
        "default_schedule": {"mode": "interval", "interval_sec": 900, "daily_time": "08:00"},
    },
    "rating": {
        "label": "Épületenergetika",
        "description": "Energetikai besorolás (A+++ – I) és empirikus (mért) hőveszteség (W/K).",
        "default_schedule": {"mode": "daily_time", "interval_sec": 86400, "daily_time": "03:00"},
    },
    "alerts": {
        "label": "Állapotok & Riasztások",
        "description": "Esedékes havi diktálás és kiugró napi fogyasztási adatok jelzése.",
        "default_schedule": {"mode": "daily_time", "interval_sec": 3600, "daily_time": "20:00"},
    },
}

TOPIC_DEFS: List[Dict[str, Any]] = [
    # --- Fűtés & Puffer ---
    {
        "key": "buffer_stored_kwh",
        "group": "heating",
        "component": "sensor",
        "name": "Puffer tárolt hőenergia",
        "unit": "kWh",
        "device_class": "energy",
        "state_class": "measurement",
        "icon": "mdi:storage-tank",
    },
    {
        "key": "buffer_autonomy_hours",
        "group": "heating",
        "component": "sensor",
        "name": "Puffer becsült áthidalási idő",
        "unit": "h",
        "device_class": "duration",
        "state_class": "measurement",
        "icon": "mdi:timer-sand",
    },
    {
        "key": "building_heat_loss_kw",
        "group": "heating",
        "component": "sensor",
        "name": "Pillanatnyi épület-hőveszteség",
        "unit": "kW",
        "device_class": "power",
        "state_class": "measurement",
        "icon": "mdi:home-thermometer-outline",
    },
    {
        "key": "circuit_thermal_kw",
        "group": "heating",
        "component": "sensor",
        "name": "Vízköri leadott teljesítmény",
        "unit": "kW",
        "device_class": "power",
        "state_class": "measurement",
        "icon": "mdi:radiator",
    },
    {
        "key": "heating_cost_per_hour",
        "group": "heating",
        "component": "sensor",
        "name": "Pillanatnyi fűtési költség",
        "unit": "Ft/h",
        "device_class": None,
        "state_class": "measurement",
        "icon": "mdi:cash-clock",
    },
    # --- Rezsi & Keretek ---
    {
        "key": "today_energy_cost",
        "group": "costs",
        "component": "sensor",
        "name": "Mai energiaköltség",
        "unit": "Ft",
        "device_class": "monetary",
        "state_class": "total",
        "icon": "mdi:cash-fast",
    },
    {
        "key": "month_energy_cost",
        "group": "costs",
        "component": "sensor",
        "name": "Aktuális havi energiaköltség",
        "unit": "Ft",
        "device_class": "monetary",
        "state_class": "total",
        "icon": "mdi:calendar-month",
    },
    {
        "key": "month_heating_cost",
        "group": "costs",
        "component": "sensor",
        "name": "Havi fűtés, hűtés és HVAC gépészet",
        "unit": "Ft",
        "device_class": "monetary",
        "state_class": "total",
        "icon": "mdi:fire",
    },
    {
        "key": "yearly_projected_cost",
        "group": "costs",
        "component": "sensor",
        "name": "Előrejelzett éves rezsiköltség",
        "unit": "Ft",
        "device_class": "monetary",
        "state_class": "measurement",
        "icon": "mdi:chart-line",
    },
    {
        "key": "gas_quota_pct",
        "group": "costs",
        "component": "sensor",
        "name": "Gáz rezsikeret kihasználtság",
        "unit": "%",
        "device_class": None,
        "state_class": "measurement",
        "icon": "mdi:meter-gas-outline",
    },
    {
        "key": "elec_quota_pct",
        "group": "costs",
        "component": "sensor",
        "name": "Villany rezsikeret kihasználtság",
        "unit": "%",
        "device_class": None,
        "state_class": "measurement",
        "icon": "mdi:lightning-bolt-circle",
    },
    # --- Épületenergetika ---
    {
        "key": "energy_rating",
        "group": "rating",
        "component": "sensor",
        "name": "Energetikai besorolás",
        "unit": None,
        "device_class": None,
        "state_class": None,
        "icon": "mdi:certificate-outline",
    },
    {
        "key": "measured_heat_loss_wk",
        "group": "rating",
        "component": "sensor",
        "name": "Empirikus épület-hőveszteség",
        "unit": "W/K",
        "device_class": None,
        "state_class": "measurement",
        "icon": "mdi:thermometer-lines",
    },
    # --- Állapotok & Riasztások ---
    {
        "key": "dictation_due",
        "group": "alerts",
        "component": "binary_sensor",
        "name": "Havi diktálás esedékes",
        "unit": None,
        "device_class": "problem",
        "state_class": None,
        "icon": "mdi:bell-alert-outline",
    },
    {
        "key": "anomaly_detected",
        "group": "alerts",
        "component": "binary_sensor",
        "name": "Kiugró napi adat észlelve",
        "unit": None,
        "device_class": "problem",
        "state_class": None,
        "icon": "mdi:alert-octagon-outline",
    },
]

TOPIC_MAP: Dict[str, Dict[str, Any]] = {t["key"]: t for t in TOPIC_DEFS}


def get_localized_group_meta() -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for g_key, meta in GROUP_META.items():
        m = dict(meta)
        m["label"] = translate(f"ce.mqtt.grp.{g_key}.lbl", default=meta["label"])
        m["description"] = translate(f"ce.mqtt.grp.{g_key}.desc", default=meta["description"])
        out[g_key] = m
    return out


def _resolve_topic_unit(tdef: Dict[str, Any]) -> Optional[str]:
    unit = tdef.get("unit")
    if not unit:
        return unit
    if unit == "Ft":
        return get_currency()
    if unit == "Ft/h":
        return f"{get_currency()}/h"
    return unit


def get_localized_topic_defs() -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for t in TOPIC_DEFS:
        item = dict(t)
        item["name"] = translate(f"ce.mqtt.top.{t['key']}", default=t["name"])
        item["unit"] = _resolve_topic_unit(t)
        out.append(item)
    return out


def _read_app_version() -> str:
    try:
        if os.path.exists(VERSION_PATH):
            with open(VERSION_PATH, "r", encoding="utf-8") as f:
                v = f.read().strip()
                if v:
                    return v
    except Exception:
        pass
    return "v0.4.0"


def _derive_mqtt_cipher_key() -> bytes:
    seed_parts = [
        "energetics_monitor_mqtt_pwd_v1",
        os.path.abspath(BASE_DIR),
        os.path.abspath(DB_PATH),
    ]
    for env_key in ("ENERGY_MQTT_SECRET", "ENERGY_SESSION_SECRET", "SECRET_KEY"):
        val = os.environ.get(env_key, "").strip()
        if val:
            seed_parts.append(val)
    return hashlib.sha256("|".join(seed_parts).encode("utf-8")).digest()


def _keystream(key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hmac.new(key, nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def encrypt_mqtt_password(plaintext: str) -> str:
    """Titkosítja az MQTT jelszót adatbázisbeli tároláshoz (enc:v1:<b64>)."""
    if not plaintext:
        return ""
    if plaintext.startswith("enc:v1:"):
        return plaintext
    key = _derive_mqtt_cipher_key()
    nonce = os.urandom(12)
    raw = plaintext.encode("utf-8")
    ks = _keystream(key, nonce, len(raw))
    cipher = bytes(a ^ b for a, b in zip(raw, ks))
    tag = hmac.new(key, b"v1" + nonce + cipher, hashlib.sha256).digest()[:16]
    token = base64.urlsafe_b64encode(nonce + cipher + tag).decode("ascii")
    return f"enc:v1:{token}"


def decrypt_mqtt_password(stored_val: str):
    """Visszafejti a titkosított MQTT jelszót. Visszatér: (jelszó, hiba_történt_e)."""
    if not stored_val:
        return "", False
    if not stored_val.startswith("enc:v1:"):
        return stored_val, False
    try:
        blob = base64.urlsafe_b64decode(stored_val[7:].encode("ascii"))
        if len(blob) < 12 + 16:
            return "", True
        nonce = blob[:12]
        tag = blob[-16:]
        cipher = blob[12:-16]
        key = _derive_mqtt_cipher_key()
        expected_tag = hmac.new(key, b"v1" + nonce + cipher, hashlib.sha256).digest()[:16]
        if not hmac.compare_digest(tag, expected_tag):
            return "", True
        ks = _keystream(key, nonce, len(cipher))
        plain = bytes(a ^ b for a, b in zip(cipher, ks)).decode("utf-8")
        return plain, False
    except Exception:
        return "", True


def _get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn


def ensure_mqtt_publish_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS mqtt_publish_config (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            enabled INTEGER NOT NULL DEFAULT 0,
            broker_host TEXT DEFAULT '',
            broker_port INTEGER DEFAULT 1883,
            username TEXT DEFAULT '',
            password TEXT DEFAULT '',
            use_tls INTEGER DEFAULT 0,
            discovery_prefix TEXT DEFAULT 'homeassistant',
            entity_prefix TEXT DEFAULT 'energetics_monitor',
            publish_on_enable INTEGER DEFAULT 1,
            group_schedules_json TEXT DEFAULT '{}',
            topic_schedules_json TEXT DEFAULT '{}',
            last_sent_json TEXT DEFAULT '{}',
            updated_at TEXT DEFAULT ''
        )
        """
    )
    existing_cols = {
        r["name"] for r in conn.execute("PRAGMA table_info(mqtt_publish_config)").fetchall()
    }
    needed_cols = [
        ("enabled", "INTEGER NOT NULL DEFAULT 0"),
        ("broker_host", "TEXT DEFAULT ''"),
        ("broker_port", "INTEGER DEFAULT 1883"),
        ("username", "TEXT DEFAULT ''"),
        ("password", "TEXT DEFAULT ''"),
        ("use_tls", "INTEGER DEFAULT 0"),
        ("discovery_prefix", "TEXT DEFAULT 'homeassistant'"),
        ("entity_prefix", "TEXT DEFAULT 'energetics_monitor'"),
        ("publish_on_enable", "INTEGER DEFAULT 1"),
        ("group_schedules_json", "TEXT DEFAULT '{}'"),
        ("topic_schedules_json", "TEXT DEFAULT '{}'"),
        ("last_sent_json", "TEXT DEFAULT '{}'"),
        ("updated_at", "TEXT DEFAULT ''"),
    ]
    for col_name, col_def in needed_cols:
        if col_name not in existing_cols:
            conn.execute(f"ALTER TABLE mqtt_publish_config ADD COLUMN {col_name} {col_def}")
    conn.execute("INSERT OR IGNORE INTO mqtt_publish_config (id) VALUES (1)")
    conn.commit()


def default_group_schedules() -> Dict[str, Dict[str, Any]]:
    return {g: dict(meta["default_schedule"]) for g, meta in GROUP_META.items()}


def default_topic_schedules() -> Dict[str, Dict[str, Any]]:
    return {
        t["key"]: {"mode": "inherit", "interval_sec": 300, "daily_time": "08:00"}
        for t in TOPIC_DEFS
    }


def _sanitize_schedule(raw: Any, fallback: Dict[str, Any], allow_inherit: bool = False) -> Dict[str, Any]:
    if not isinstance(raw, dict):
        return dict(fallback)
    valid_modes = ("inherit", "interval", "daily_time", "disabled") if allow_inherit else ("interval", "daily_time", "disabled")
    mode = str(raw.get("mode") or fallback["mode"]).strip().lower()
    if mode not in valid_modes:
        mode = fallback["mode"]
    try:
        interval_sec = int(float(raw.get("interval_sec", fallback.get("interval_sec", 300))))
    except (TypeError, ValueError):
        interval_sec = int(fallback.get("interval_sec", 300))
    interval_sec = max(30, min(86400 * 7, interval_sec))

    daily_time = str(raw.get("daily_time") or fallback.get("daily_time", "08:00")).strip()
    if not DAILY_TIME_RE.match(daily_time):
        daily_time = str(fallback.get("daily_time", "08:00"))
    return {
        "mode": mode,
        "interval_sec": interval_sec,
        "daily_time": daily_time,
    }


def load_mqtt_config(include_secret: bool = False) -> Dict[str, Any]:
    conn = _get_db()
    try:
        ensure_mqtt_publish_table(conn)
        row = conn.execute("SELECT * FROM mqtt_publish_config WHERE id = 1").fetchone()
        raw = dict(row) if row else {}
    finally:
        conn.close()

    try:
        raw_groups = json.loads(raw.get("group_schedules_json") or "{}")
    except Exception:
        raw_groups = {}
    try:
        raw_topics = json.loads(raw.get("topic_schedules_json") or "{}")
    except Exception:
        raw_topics = {}
    try:
        last_sent = json.loads(raw.get("last_sent_json") or "{}")
        if not isinstance(last_sent, dict):
            last_sent = {}
    except Exception:
        last_sent = {}

    groups = {}
    for g, meta in GROUP_META.items():
        groups[g] = _sanitize_schedule(raw_groups.get(g), meta["default_schedule"], allow_inherit=False)

    topics = {}
    for t in TOPIC_DEFS:
        k = t["key"]
        fb = {"mode": "inherit", "interval_sec": groups[t["group"]]["interval_sec"], "daily_time": groups[t["group"]]["daily_time"]}
        topics[k] = _sanitize_schedule(raw_topics.get(k), fb, allow_inherit=True)

    entity_prefix = str(raw.get("entity_prefix") or "energetics_monitor").strip().lower()
    if not PREFIX_RE.match(entity_prefix):
        entity_prefix = "energetics_monitor"

    discovery_prefix = str(raw.get("discovery_prefix") or "homeassistant").strip()
    if not DISCOVERY_PREFIX_RE.match(discovery_prefix):
        discovery_prefix = "homeassistant"

    try:
        broker_port = int(raw.get("broker_port") or 1883)
    except (TypeError, ValueError):
        broker_port = 1883
    broker_port = max(1, min(65535, broker_port))

    raw_pwd_db = str(raw.get("password") or "")
    decrypted_pwd, decrypt_err = decrypt_mqtt_password(raw_pwd_db)
    if decrypt_err:
        logger.error("MQTT jelszó visszafejtési hiba az adatbázisban — add meg újra a jelszót a HA Publikálás fülön.")

    cfg = {
        "enabled": bool(raw.get("enabled", 0)),
        "broker_host": str(raw.get("broker_host") or "").strip(),
        "broker_port": broker_port,
        "username": str(raw.get("username") or "").strip(),
        "has_password": bool(decrypted_pwd) or bool(raw_pwd_db),
        "password_decrypt_error": decrypt_err,
        "use_tls": bool(raw.get("use_tls", 0)),
        "discovery_prefix": discovery_prefix,
        "entity_prefix": entity_prefix,
        "publish_on_enable": bool(raw.get("publish_on_enable", 1)),
        "group_schedules": groups,
        "topic_schedules": topics,
        "last_sent": last_sent,
        "updated_at": str(raw.get("updated_at") or ""),
    }
    if include_secret:
        cfg["password"] = decrypted_pwd
    return cfg


def save_mqtt_config(payload: Dict[str, Any]) -> Dict[str, Any]:
    prev = load_mqtt_config(include_secret=True)

    entity_prefix = str(payload.get("entity_prefix") or prev["entity_prefix"]).strip().lower()
    if not PREFIX_RE.match(entity_prefix):
        raise ValueError(translate("ce.mqtt.err.prefix"))

    discovery_prefix = str(payload.get("discovery_prefix") or prev["discovery_prefix"]).strip()
    if not DISCOVERY_PREFIX_RE.match(discovery_prefix):
        raise ValueError(translate("ce.mqtt.err.disc_prefix"))

    broker_host = str(payload.get("broker_host") if payload.get("broker_host") is not None else prev["broker_host"]).strip()
    try:
        broker_port = int(payload.get("broker_port") if payload.get("broker_port") is not None else prev["broker_port"])
    except (TypeError, ValueError):
        raise ValueError(translate("ce.mqtt.err.port_invalid"))
    if broker_port < 1 or broker_port > 65535:
        raise ValueError(translate("ce.mqtt.err.port_range"))

    enabled = bool(payload.get("enabled", prev["enabled"]))
    if enabled and not broker_host:
        raise ValueError(translate("ce.mqtt.err.no_broker_enable"))

    username = str(payload.get("username") if payload.get("username") is not None else prev["username"]).strip()
    clear_password = bool(payload.get("clear_password", False))
    raw_pwd = payload.get("password")
    if clear_password:
        password = ""
    elif raw_pwd is not None and str(raw_pwd) != "":
        password = str(raw_pwd)
    else:
        password = prev.get("password", "")

    use_tls = bool(payload.get("use_tls", prev["use_tls"]))
    publish_on_enable = bool(payload.get("publish_on_enable", prev["publish_on_enable"]))

    raw_groups = payload.get("group_schedules") if isinstance(payload.get("group_schedules"), dict) else prev["group_schedules"]
    groups = {}
    for g, meta in GROUP_META.items():
        groups[g] = _sanitize_schedule(raw_groups.get(g), meta["default_schedule"], allow_inherit=False)

    raw_topics = payload.get("topic_schedules") if isinstance(payload.get("topic_schedules"), dict) else prev["topic_schedules"]
    topics = {}
    for t in TOPIC_DEFS:
        k = t["key"]
        fb = {"mode": "inherit", "interval_sec": groups[t["group"]]["interval_sec"], "daily_time": groups[t["group"]]["daily_time"]}
        topics[k] = _sanitize_schedule(raw_topics.get(k), fb, allow_inherit=True)

    now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = _get_db()
    try:
        ensure_mqtt_publish_table(conn)
        conn.execute(
            """
            UPDATE mqtt_publish_config SET
                enabled = ?,
                broker_host = ?,
                broker_port = ?,
                username = ?,
                password = ?,
                use_tls = ?,
                discovery_prefix = ?,
                entity_prefix = ?,
                publish_on_enable = ?,
                group_schedules_json = ?,
                topic_schedules_json = ?,
                updated_at = ?
            WHERE id = 1
            """,
            (
                1 if enabled else 0,
                broker_host,
                broker_port,
                username,
                encrypt_mqtt_password(password),
                1 if use_tls else 0,
                discovery_prefix,
                entity_prefix,
                1 if publish_on_enable else 0,
                json.dumps(groups, ensure_ascii=False),
                json.dumps(topics, ensure_ascii=False),
                now_iso,
            ),
        )
        conn.commit()
    finally:
        conn.close()

    logger.info(
        "MQTT publikálási beállítások mentve (enabled=%s, broker=%s:%s, tls=%s, prefix=%s)",
        enabled,
        broker_host or "-",
        broker_port,
        use_tls,
        entity_prefix,
    )
    _publisher_singleton.on_config_updated(prev)
    return load_mqtt_config(include_secret=False)


def _save_last_sent_map(last_sent: Dict[str, Any]) -> None:
    conn = _get_db()
    try:
        ensure_mqtt_publish_table(conn)
        conn.execute(
            "UPDATE mqtt_publish_config SET last_sent_json = ? WHERE id = 1",
            (json.dumps(last_sent, ensure_ascii=False),),
        )
        conn.commit()
    finally:
        conn.close()


def resolve_effective_schedule(cfg: Dict[str, Any], topic_key: str) -> Dict[str, Any]:
    tdef = TOPIC_MAP[topic_key]
    g_sched = cfg["group_schedules"].get(tdef["group"], GROUP_META[tdef["group"]]["default_schedule"])
    t_sched = cfg["topic_schedules"].get(topic_key, {"mode": "inherit", "interval_sec": g_sched["interval_sec"], "daily_time": g_sched["daily_time"]})
    if t_sched.get("mode") == "inherit":
        eff = dict(g_sched)
        eff["inherited"] = True
        return eff
    eff = dict(t_sched)
    eff["inherited"] = False
    return eff


def is_topic_due(
    eff_sched: Dict[str, Any],
    last_info: Optional[Dict[str, Any]],
    now_dt: datetime,
    publish_on_enable: bool = True,
) -> bool:
    mode = eff_sched.get("mode", "disabled")
    if mode == "disabled":
        return False

    last_epoch = float((last_info or {}).get("ts_epoch") or 0.0)
    last_date = str((last_info or {}).get("date") or "")

    if last_epoch <= 0.0 and publish_on_enable:
        return True

    if mode == "interval":
        interval_sec = max(30, int(eff_sched.get("interval_sec") or 60))
        return (now_dt.timestamp() - last_epoch) >= (interval_sec - 1.5)

    if mode == "daily_time":
        m = DAILY_TIME_RE.match(str(eff_sched.get("daily_time") or "08:00"))
        if not m:
            return False
        th, tm = int(m.group(1)), int(m.group(2))
        today_str = now_dt.strftime("%Y-%m-%d")
        if last_date == today_str:
            return False
        return (now_dt.hour, now_dt.minute) >= (th, tm)

    return False


def compute_next_due_str(
    eff_sched: Dict[str, Any],
    last_info: Optional[Dict[str, Any]],
    now_dt: datetime,
    publish_on_enable: bool = True,
) -> str:
    mode = eff_sched.get("mode", "disabled")
    if mode == "disabled":
        return translate("ce.mqtt.due.disabled")

    last_epoch = float((last_info or {}).get("ts_epoch") or 0.0)
    last_date = str((last_info or {}).get("date") or "")

    if last_epoch <= 0.0 and publish_on_enable:
        return translate("ce.mqtt.due.next_cycle")

    if mode == "interval":
        interval_sec = max(30, int(eff_sched.get("interval_sec") or 60))
        if last_epoch <= 0.0:
            return translate("ce.mqtt.due.next_cycle")
        nxt = datetime.fromtimestamp(last_epoch + interval_sec)
        if nxt <= now_dt:
            return translate("ce.mqtt.due.now")
        return nxt.strftime("%Y-%m-%d %H:%M:%S")

    if mode == "daily_time":
        m = DAILY_TIME_RE.match(str(eff_sched.get("daily_time") or "08:00"))
        if not m:
            return "—"
        th, tm = int(m.group(1)), int(m.group(2))
        target = now_dt.replace(hour=th, minute=tm, second=0, microsecond=0)
        today_str = now_dt.strftime("%Y-%m-%d")
        if last_date == today_str:
            target = target + timedelta(days=1)
        elif now_dt >= target:
            return translate("ce.mqtt.due.now")
        return target.strftime("%Y-%m-%d %H:%M")

    return "—"


# ---------------------------------------------------------------------------
# In-process adatgyűjtés (meglévő routerek + pontos SQLite séma)
# ---------------------------------------------------------------------------
def _invoke_router_endpoint(router: Any, path_suffix: str, overrides: Optional[Dict[str, Any]] = None) -> Optional[Any]:
    overrides = overrides or {}
    target_fn = None
    for route in getattr(router, "routes", []):
        rpath = getattr(route, "path", "") or ""
        methods = getattr(route, "methods", set()) or set()
        if "GET" in methods and (rpath == path_suffix or rpath.endswith(path_suffix)):
            target_fn = getattr(route, "endpoint", None)
            break
    if target_fn is None:
        return None

    sig = inspect.signature(target_fn)
    kwargs: Dict[str, Any] = {}
    for pname, param in sig.parameters.items():
        if pname in overrides:
            kwargs[pname] = overrides[pname]
            continue
        if param.default is inspect.Parameter.empty:
            return None
        default_val = param.default
        if hasattr(default_val, "default"):
            inner = default_val.default
            if inner is ... or inner.__class__.__name__ == "PydanticUndefinedType":
                return None
            kwargs[pname] = inner
        else:
            kwargs[pname] = default_val

    res = target_fn(**kwargs)
    if inspect.isawaitable(res):
        try:
            return asyncio.run(res)
        except RuntimeError:
            loop = asyncio.new_event_loop()
            try:
                return loop.run_until_complete(res)
            finally:
                loop.close()
    return res


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        if val is None or val == "":
            return default
        f = float(val)
        return f if f == f else default
    except (TypeError, ValueError):
        return default


def _nested_get(d: Any, *keys: str) -> Any:
    cur = d
    for k in keys:
        if isinstance(cur, dict) and k in cur:
            cur = cur[k]
        else:
            return None
    return cur


def _find_numeric_key_recursive(obj: Any, exact_keys: Tuple[str, ...], regex_pattern: Optional[str] = None, max_depth: int = 4) -> Optional[float]:
    if max_depth < 0 or not isinstance(obj, dict):
        return None
    for k in exact_keys:
        if k in obj and obj[k] is not None and not isinstance(obj[k], (bool, dict, list)):
            v = _safe_float(obj[k], None)
            if v is not None:
                return v
    if regex_pattern:
        rx = re.compile(regex_pattern, re.IGNORECASE)
        for k, val in obj.items():
            if rx.search(str(k)) and val is not None and not isinstance(val, (bool, dict, list)):
                v = _safe_float(val, None)
                if v is not None:
                    return v
    for val in obj.values():
        if isinstance(val, dict):
            found = _find_numeric_key_recursive(val, exact_keys, regex_pattern, max_depth=max_depth - 1)
            if found is not None:
                return found
    return None


def _fetch_header_status_data() -> Dict[str, Any]:
    try:
        from web_ui.dashboard import energy_costs_routes
        res = _invoke_router_endpoint(energy_costs_routes.router, "/energy-costs/header-status")
        if isinstance(res, dict):
            return res
    except Exception as exc:
        logger.debug("header-status in-process hiba: %s", exc)
    return {}


def _fetch_energy_costs_summary() -> Dict[str, Any]:
    try:
        from web_ui.dashboard import energy_costs_routes
        res = _invoke_router_endpoint(energy_costs_routes.router, "/energy-costs/summary")
        if isinstance(res, dict):
            return res
    except Exception as exc:
        logger.debug("energy-costs summary in-process hiba: %s", exc)
    return {}


def _fetch_analysis_data() -> Dict[str, Any]:
    try:
        from web_ui.dashboard import analysis_routes
        res = _invoke_router_endpoint(analysis_routes.router, "/analysis")
        if isinstance(res, dict):
            return res
    except Exception as exc:
        logger.debug("analysis in-process hiba: %s", exc)
    return {}


def _fetch_anomalies_data() -> Dict[str, Any]:
    try:
        from web_ui.dashboard import energy_costs_routes
        for suffix in ("/energy-costs/anomalies", "/energy-costs/outliers"):
            res = _invoke_router_endpoint(energy_costs_routes.router, suffix)
            if isinstance(res, dict):
                return res
    except Exception as exc:
        logger.debug("anomalies in-process hiba: %s", exc)
    return {}


def _extract_wk_from_analysis(analysis: Dict[str, Any]) -> Tuple[Optional[float], Optional[float]]:
    bm = analysis.get("building_metrics") if isinstance(analysis.get("building_metrics"), dict) else {}
    sp = analysis.get("sampling") if isinstance(analysis.get("sampling"), dict) else {}
    rt = analysis.get("rating") if isinstance(analysis.get("rating"), dict) else {}

    measured_exact = (
        "empirical_w_per_k", "empirical_wk", "measured_w_per_k", "measured_wk",
        "empirical_heat_loss_wk", "measured_heat_loss_wk", "empirical_ua_wk",
        "measured_ua_wk", "calibrated_w_per_k", "calibrated_wk",
    )
    theoretical_exact = (
        "theoretical_w_per_k", "theoretical_wk", "calculated_w_per_k", "calculated_wk",
        "theoretical_heat_loss_wk", "total_heat_loss_wk", "total_wk",
        "design_heat_loss_wk", "ua_total_wk", "h_total_wk",
    )

    measured_wk = None
    for scope in (bm, sp, rt, analysis):
        measured_wk = _find_numeric_key_recursive(scope, measured_exact, r"(emp|meas|calibr).*(w_?/?_?k|wk|ua)")
        if measured_wk is not None and measured_wk > 0:
            break

    theoretical_wk = None
    for scope in (bm, rt, analysis):
        theoretical_wk = _find_numeric_key_recursive(scope, theoretical_exact, r"(theor|calc|design|total|envelope).*(w_?/?_?k|wk|ua)")
        if theoretical_wk is not None and theoretical_wk > 0:
            break

    return measured_wk, theoretical_wk


def _collect_heating_group(live_snapshot: Optional[Dict[str, Any]] = None, analysis_cache: Optional[Dict[str, Any]] = None) -> Dict[str, Tuple[Any, Dict[str, Any]]]:
    live = live_snapshot if isinstance(live_snapshot, dict) else {}

    snap_row: Dict[str, Any] = {}
    cost_cfg: Dict[str, Any] = {}
    conn = _get_db()
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "telemetry_snapshots" in tables:
            r = conn.execute("SELECT * FROM telemetry_snapshots ORDER BY id DESC LIMIT 1").fetchone()
            if r:
                snap_row = dict(r)
        if "energy_cost_settings" in tables:
            r = conn.execute("SELECT * FROM energy_cost_settings WHERE id = 1").fetchone()
            if r:
                cost_cfg = dict(r)
    finally:
        conn.close()

    def pick_num(candidates: List[Any], default: Optional[float] = 0.0) -> Optional[float]:
        for c in candidates:
            if c is not None and c != "":
                try:
                    v = float(c)
                    if v == v:
                        return v
                except (TypeError, ValueError):
                    pass
        return default

    # 1. Puffer tárolt hőenergia (kWh)
    buffer_kwh = pick_num([
        live.get("buffer_stored_kwh"),
        live.get("buffer_energy_kwh"),
        _nested_get(live, "heating", "buffer_stored_kwh"),
        _nested_get(live, "buffer", "stored_kwh"),
        snap_row.get("buffer_stored_kwh"),
        snap_row.get("buffer_energy_kwh"),
    ], 0.0) or 0.0

    buffer_temp = pick_num([
        live.get("buffer_temp"),
        _nested_get(live, "heating", "buffer_temp"),
        _nested_get(live, "temperatures", "buffer_temp"),
        snap_row.get("buffer_temp"),
    ], None)

    outdoor_temp = pick_num([
        live.get("outdoor_temp"),
        _nested_get(live, "temperatures", "outdoor_temp"),
        snap_row.get("outdoor_temp"),
    ], None)

    indoor_temp = pick_num([
        live.get("indoor_temp"),
        live.get("avg_indoor_temp"),
        _nested_get(live, "temperatures", "indoor_temp"),
        _nested_get(live, "temperatures", "avg_indoor_temp"),
        snap_row.get("indoor_temp"),
        snap_row.get("avg_indoor_temp"),
    ], None)

    # 2. Pillanatnyi épület-hőveszteség (kW) — pontos oszlopnév: building_loss_kw
    heat_loss_kw = pick_num([
        live.get("building_loss_kw"),
        live.get("building_heat_loss_kw"),
        live.get("heat_loss_kw"),
        _nested_get(live, "heating", "building_loss_kw"),
        _nested_get(live, "heating", "building_heat_loss_kw"),
        snap_row.get("building_loss_kw"),
        snap_row.get("building_heat_loss_kw"),
        snap_row.get("heat_loss_kw"),
    ], -1.0)

    wk_used = None
    if heat_loss_kw is None or heat_loss_kw < 0:
        an = analysis_cache if isinstance(analysis_cache, dict) else _fetch_analysis_data()
        meas_wk, theo_wk = _extract_wk_from_analysis(an)
        wk_used = meas_wk or theo_wk
        if wk_used and outdoor_temp is not None and indoor_temp is not None:
            dt_k = max(0.0, indoor_temp - outdoor_temp)
            heat_loss_kw = (dt_k * wk_used) / 1000.0
        else:
            heat_loss_kw = 0.0
    elif outdoor_temp is not None and indoor_temp is not None and (indoor_temp - outdoor_temp) > 1.0:
        wk_used = (heat_loss_kw * 1000.0) / (indoor_temp - outdoor_temp)

    heat_loss_kw = max(0.0, round(float(heat_loss_kw), 2))
    buffer_kwh = max(0.0, round(float(buffer_kwh), 2))

    # 3. Puffer áthidalási idő (óra)
    if buffer_kwh > 0.05 and heat_loss_kw > 0.05:
        autonomy_h = round(min(72.0, buffer_kwh / heat_loss_kw), 2)
    else:
        autonomy_h = 0.0

    # 4. Vízköri leadott teljesítmény (kW)
    circuit_kw = pick_num([
        live.get("circuit_thermal_kw"),
        live.get("circuit_power_kw"),
        _nested_get(live, "heating", "circuit_thermal_kw"),
        snap_row.get("circuit_thermal_kw"),
        snap_row.get("circuit_power_kw"),
    ], 0.0) or 0.0
    circuit_kw = max(0.0, round(circuit_kw, 3))

    gas_thermal_kw = pick_num([
        live.get("gas_thermal_kw"),
        snap_row.get("gas_thermal_kw"),
    ], 0.0) or 0.0

    # 5. Pillanatnyi fűtési költség (Ft/h)
    elec_price = _safe_float(cost_cfg.get("elec_price_tier1_ft_per_kwh"), 36.9)
    wood_price_q = _safe_float(cost_cfg.get("wood_price_ft_per_q"), 5500.0)
    wood_lhv = max(1.0, _safe_float(cost_cfg.get("wood_lhv_kwh_per_kg"), 4.0))
    wood_eff = max(0.2, _safe_float(cost_cfg.get("wood_boiler_eff_pct"), 75.0) / 100.0)
    wood_ft_per_kwh_th = (wood_price_q / 100.0) / (wood_lhv * wood_eff)

    gas_price_m3 = _safe_float(cost_cfg.get("gas_price_tier1_ft_per_m3"), 102.0)
    gas_kwh_m3 = max(1.0, _safe_float(cost_cfg.get("gas_calorific_kwh_per_m3"), 9.44))
    gas_eff = max(0.2, _safe_float(cost_cfg.get("gas_boiler_eff_pct"), 92.0) / 100.0)
    gas_ft_per_kwh_th = gas_price_m3 / (gas_kwh_m3 * gas_eff)

    hvac_w = pick_num([live.get("hvac_power_w"), snap_row.get("hvac_power_w")], 0.0) or 0.0
    ac_w = pick_num([live.get("ac_power_w"), snap_row.get("ac_power_w")], 0.0) or 0.0
    direct_w = pick_num([live.get("direct_elec_power_w"), snap_row.get("direct_elec_power_w")], 0.0) or 0.0
    mech_w = pick_num([live.get("mech_power_w"), snap_row.get("mech_power_w")], 0.0) or 0.0
    cool_w = pick_num([live.get("cooling_power_w"), snap_row.get("cooling_power_w")], 0.0) or 0.0
    total_hvac_elec_w = max(hvac_w, ac_w + direct_w + mech_w) + cool_w

    elec_cost_h = max(0.0, total_hvac_elec_w / 1000.0) * elec_price
    wood_kw = max(0.0, circuit_kw - gas_thermal_kw)
    wood_cost_h = wood_kw * wood_ft_per_kwh_th if _safe_float(cost_cfg.get("wood_enabled"), 1) else 0.0
    gas_cost_h = gas_thermal_kw * gas_ft_per_kwh_th if _safe_float(cost_cfg.get("gas_enabled"), 0) else 0.0
    heating_cost_h = round(max(0.0, elec_cost_h + wood_cost_h + gas_cost_h), 1)

    return {
        "buffer_stored_kwh": (
            buffer_kwh,
            {
                "buffer_temp_c": round(buffer_temp, 1) if buffer_temp is not None else None,
                "updated_at": snap_row.get("ts_iso") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            },
        ),
        "buffer_autonomy_hours": (
            autonomy_h,
            {
                "buffer_stored_kwh": buffer_kwh,
                "building_heat_loss_kw": heat_loss_kw,
                "capped_at_72h": autonomy_h >= 72.0,
            },
        ),
        "building_heat_loss_kw": (
            heat_loss_kw,
            {
                "indoor_temp_c": round(indoor_temp, 1) if indoor_temp is not None else None,
                "outdoor_temp_c": round(outdoor_temp, 1) if outdoor_temp is not None else None,
                "implied_wk": round(wk_used, 1) if wk_used else None,
            },
        ),
        "circuit_thermal_kw": (
            circuit_kw,
            {
                "supply_temp_c": round(float(snap_row["supply_temp"]), 1) if snap_row.get("supply_temp") is not None else None,
                "return_temp_c": round(float(snap_row["return_temp"]), 1) if snap_row.get("return_temp") is not None else None,
            },
        ),
        "heating_cost_per_hour": (
            heating_cost_h,
            {
                "hvac_elec_cost_ft_h": round(elec_cost_h, 1),
                "hydronic_wood_cost_ft_h": round(wood_cost_h, 1),
                "gas_cost_ft_h": round(gas_cost_h, 1),
                "hvac_elec_w": round(total_hvac_elec_w, 1),
            },
        ),
    }


def _collect_costs_group(summary_cache: Optional[Dict[str, Any]] = None, header_cache: Optional[Dict[str, Any]] = None) -> Dict[str, Tuple[Any, Dict[str, Any]]]:
    summary = summary_cache if isinstance(summary_cache, dict) else _fetch_energy_costs_summary()
    header = header_cache if isinstance(header_cache, dict) else _fetch_header_status_data()

    today_str = datetime.now().strftime("%Y-%m-%d")
    month_prefix = datetime.now().strftime("%Y-%m")

    totals = summary.get("totals") if isinstance(summary.get("totals"), dict) else {}
    cm = summary.get("current_month") if isinstance(summary.get("current_month"), dict) else {}
    header_cm = header.get("current_month") if isinstance(header.get("current_month"), dict) else {}
    gas_u = summary.get("gas") if isinstance(summary.get("gas"), dict) else {}
    elec_u = summary.get("elec") if isinstance(summary.get("elec"), dict) else {}

    gas_quota_pct = _safe_float(
        gas_u.get("quota_used_pct") or gas_u.get("tier1_used_pct") or gas_u.get("quota_pct"),
        0.0,
    )
    elec_quota_pct = _safe_float(
        elec_u.get("quota_used_pct") or elec_u.get("tier1_used_pct") or elec_u.get("quota_pct"),
        0.0,
    )

    # Éves előrejelzés: summary.totals.projected_* vagy monthly_avg_ft * 12
    monthly_avg_ft = _safe_float(totals.get("monthly_avg_ft"), 0.0)
    grand_total_ft = _safe_float(totals.get("grand_total_ft"), 0.0)
    yearly_proj = _safe_float(
        totals.get("projected_yearly_cost_ft")
        or totals.get("projected_annual_ft")
        or _nested_get(summary, "period", "projected_yearly_cost_ft")
        or (monthly_avg_ft * 12.0 if monthly_avg_ft > 0 else 0.0),
        0.0,
    )

    # Közvetlen SQLite lekérdezés pontos oszlopnevekkel (date_str, elec_meter_kwh, wood_consumption_logs)
    today_cost = 0.0
    today_breakdown: Dict[str, Any] = {}
    month_cost = 0.0
    month_breakdown: Dict[str, Any] = {}
    month_heating_cost = 0.0
    month_hvac_elec = 0.0
    month_cool_elec = 0.0
    month_mech_elec = 0.0
    month_wood_ft = 0.0
    month_gas_heat_ft = 0.0
    elec_unit_p = 36.9

    conn = _get_db()
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        cfg_row = dict(conn.execute("SELECT * FROM energy_cost_settings WHERE id = 1").fetchone() or {}) if "energy_cost_settings" in tables else {}

        tiered_global = bool(cfg_row.get("tiered_pricing_enabled", 1))
        elec_tier_on = tiered_global and bool(cfg_row.get("elec_tier_enabled", 1))
        elec_p1 = _safe_float(cfg_row.get("elec_price_tier1_ft_per_kwh"), 36.9)
        elec_p2 = _safe_float(cfg_row.get("elec_price_tier2_ft_per_kwh"), 70.1)
        elec_unit_p = elec_p2 if (elec_tier_on and elec_quota_pct >= 100.0) else (elec_p1 if elec_tier_on else elec_p2)

        gas_tier_on = tiered_global and bool(cfg_row.get("gas_tier_enabled", 1))
        gas_p1 = _safe_float(cfg_row.get("gas_price_tier1_ft_per_m3"), 102.0)
        gas_p2 = _safe_float(cfg_row.get("gas_price_tier2_ft_per_m3"), 747.0)
        gas_unit_p = gas_p2 if (gas_tier_on and gas_quota_pct >= 100.0) else (gas_p1 if gas_tier_on else gas_p2)

        wood_price_q = _safe_float(cfg_row.get("wood_price_ft_per_q"), 5500.0)
        wood_lhv = max(1.0, _safe_float(cfg_row.get("wood_lhv_kwh_per_kg"), 4.0))
        wood_eff = max(0.2, _safe_float(cfg_row.get("wood_boiler_eff_pct"), 75.0) / 100.0)
        wood_kwh_per_q = wood_lhv * wood_eff * 100.0
        wood_source_mode = str(cfg_row.get("wood_source_mode") or "manual").lower()

        water_p = _safe_float(cfg_row.get("water_price_ft_per_m3"), 450.0)
        sewage_p = _safe_float(cfg_row.get("sewage_price_ft_per_m3") or cfg_row.get("sewer_price_ft_per_m3"), 550.0)
        sewage_mode = str(cfg_row.get("sewage_mode") or "water_mirror")

        elec_on = bool(cfg_row.get("elec_enabled", 1))
        gas_on = bool(cfg_row.get("gas_enabled", 0))
        wood_on = bool(cfg_row.get("wood_enabled", 1))
        water_on = bool(cfg_row.get("water_enabled", 0))
        sewage_on = bool(cfg_row.get("sewage_enabled", 1))

        # Tűzifa napló (mai és havi)
        today_wood_log_ft = 0.0
        month_wood_log_ft = 0.0
        if wood_on and "wood_consumption_logs" in tables:
            r_td = conn.execute(
                "SELECT COALESCE(SUM(cost_ft), 0) FROM wood_consumption_logs WHERE log_date = ?",
                (today_str,),
            ).fetchone()
            today_wood_log_ft = _safe_float(r_td[0] if r_td else 0.0, 0.0)
            r_mo = conn.execute(
                "SELECT COALESCE(SUM(cost_ft), 0) FROM wood_consumption_logs WHERE log_date LIKE ?",
                (f"{month_prefix}%",),
            ).fetchone()
            month_wood_log_ft = _safe_float(r_mo[0] if r_mo else 0.0, 0.0)

        m_elec_rollup = 0.0
        m_gas_rollup = 0.0
        m_gas_heat_rollup = 0.0
        m_water_rollup = 0.0
        m_sew_rollup = 0.0
        m_wood_th_rollup = 0.0

        if "daily_energy_rollup" in tables:
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(daily_energy_rollup)").fetchall()}
            date_col = "date_str" if "date_str" in cols else ("day_date" if "day_date" in cols else ("date" if "date" in cols else None))

            if date_col:
                # --- Mai költség ---
                t_row = conn.execute(f"SELECT * FROM daily_energy_rollup WHERE {date_col} = ?", (today_str,)).fetchone()
                t_elec_kwh = 0.0
                t_gas_m3 = 0.0
                t_water_m3 = 0.0
                t_sew_m3 = 0.0
                t_wood_ft = today_wood_log_ft
                if t_row:
                    td = dict(t_row)
                    t_elec_kwh = _safe_float(td.get("elec_meter_kwh"), 0.0) or _safe_float(td.get("grid_import_kwh"), 0.0) or _safe_float(td.get("house_consumed_kwh"), 0.0)
                    t_gas_m3 = _safe_float(td.get("gas_consumed_m3"), 0.0)
                    t_water_m3 = _safe_float(td.get("water_consumed_m3"), 0.0)
                    t_sew_m3 = _safe_float(td.get("sewage_consumed_m3"), 0.0)
                    if t_sew_m3 <= 0.0 and sewage_mode == "water_mirror":
                        t_sew_m3 = t_water_m3
                    if wood_on and t_wood_ft <= 0.0 and wood_source_mode != "manual":
                        wood_th = max(0.0, _safe_float(td.get("heating_delivered_kwh"), 0.0) - _safe_float(td.get("hvac_thermal_kwh"), 0.0) - _safe_float(td.get("gas_thermal_kwh"), 0.0))
                        t_wood_ft = (wood_th / wood_kwh_per_q) * wood_price_q

                t_elec_ft = (t_elec_kwh * elec_unit_p) if elec_on else 0.0
                t_gas_ft = (t_gas_m3 * gas_unit_p) if gas_on else 0.0
                t_water_ft = (t_water_m3 * water_p) if water_on else 0.0
                t_sew_ft = (t_sew_m3 * sewage_p) if sewage_on else 0.0
                today_cost = round(t_elec_ft + t_gas_ft + t_wood_ft + t_water_ft + t_sew_ft, 0)
                today_breakdown = {
                    "elec_kwh": round(t_elec_kwh, 2),
                    "elec_ft": round(t_elec_ft, 0),
                    "wood_ft": round(t_wood_ft, 0),
                    "gas_ft": round(t_gas_ft, 0),
                    "water_ft": round(t_water_ft, 0),
                    "sewage_ft": round(t_sew_ft, 0),
                }

                # --- Havi rollup összesítés (HVAC, fűtés, hűtés, gépészet) ---
                m_rows = conn.execute(
                    f"SELECT * FROM daily_energy_rollup WHERE {date_col} LIKE ?",
                    (f"{month_prefix}%",),
                ).fetchall()

                for mr in m_rows:
                    md = dict(mr)
                    m_elec_rollup += _safe_float(md.get("elec_meter_kwh"), 0.0) or _safe_float(md.get("grid_import_kwh"), 0.0) or _safe_float(md.get("house_consumed_kwh"), 0.0)
                    m_gas_rollup += _safe_float(md.get("gas_consumed_m3"), 0.0)
                    m_gas_heat_rollup += _safe_float(md.get("gas_heating_m3"), 0.0)
                    w = _safe_float(md.get("water_consumed_m3"), 0.0)
                    m_water_rollup += w
                    s = _safe_float(md.get("sewage_consumed_m3"), 0.0)
                    m_sew_rollup += s if s > 0 else (w if sewage_mode == "water_mirror" else 0.0)

                    hvac_d = _safe_float(md.get("hvac_elec_kwh"), 0.0)
                    ac_d = _safe_float(md.get("ac_elec_kwh"), 0.0)
                    dir_d = _safe_float(md.get("direct_elec_kwh"), 0.0)
                    mech_d = _safe_float(md.get("mech_elec_kwh"), 0.0)
                    cool_d = _safe_float(md.get("cooling_elec_kwh"), 0.0)
                    # A hvac_elec_kwh már tartalmazza a mech_elec_kwh-t, ne számoljuk duplán
                    month_hvac_elec += max(hvac_d, ac_d + dir_d + mech_d)
                    month_cool_elec += cool_d
                    month_mech_elec += mech_d
                    m_wood_th_rollup += max(0.0, _safe_float(md.get("heating_delivered_kwh"), 0.0) - _safe_float(md.get("hvac_thermal_kwh"), 0.0) - _safe_float(md.get("gas_thermal_kwh"), 0.0))

        # --- Havi teljes energiaköltség (current_month hibrid értékekre támaszkodva!) ---
        # A summary.current_month már egyesíti a kézi diktálást és a HA adatokat
        cm_elec_kwh = _safe_float(cm.get("elec_import_kwh"), 0.0) or _safe_float(cm.get("elec_kwh"), 0.0) or m_elec_rollup
        cm_gas_m3 = _safe_float(cm.get("gas_m3"), 0.0) or m_gas_rollup
        cm_wood_q = _safe_float(cm.get("wood_q"), 0.0)
        cm_water_m3 = _safe_float(cm.get("water_m3"), 0.0) or m_water_rollup
        cm_sewage_m3 = _safe_float(cm.get("sewage_m3"), 0.0) or m_sew_rollup
        if cm_wood_q <= 0.0:
            for it in (header_cm.get("items") or []):
                if isinstance(it, dict) and it.get("key") == "wood":
                    cm_wood_q = _safe_float(it.get("value"), 0.0)
        if cm_sewage_m3 <= 0.0:
            for it in (header_cm.get("items") or []):
                if isinstance(it, dict) and it.get("key") == "sewage":
                    cm_sewage_m3 = _safe_float(it.get("value"), 0.0)

        m_elec_ft = (cm_elec_kwh * elec_unit_p) if elec_on else 0.0
        m_gas_ft = (cm_gas_m3 * gas_unit_p) if gas_on else 0.0
        if wood_on:
            if month_wood_log_ft > 0.0:
                month_wood_ft = month_wood_log_ft
            elif cm_wood_q > 0.0:
                month_wood_ft = cm_wood_q * wood_price_q
            else:
                month_wood_ft = (m_wood_th_rollup / wood_kwh_per_q) * wood_price_q
        m_water_ft = (cm_water_m3 * water_p) if water_on else 0.0
        m_sewage_ft = (cm_sewage_m3 * sewage_p) if sewage_on else 0.0

        month_cost = round(m_elec_ft + m_gas_ft + month_wood_ft + m_water_ft + m_sewage_ft, 0)
        month_breakdown = {
            "elec": {"value": round(cm_elec_kwh, 1), "unit": "kWh", "cost_ft": round(m_elec_ft, 0)},
            "wood": {"value": round(cm_wood_q, 2), "unit": "q", "cost_ft": round(month_wood_ft, 0)},
            "gas": {"value": round(cm_gas_m3, 2), "unit": "m³", "cost_ft": round(m_gas_ft, 0)},
            "water": {"value": round(cm_water_m3, 2), "unit": "m³", "cost_ft": round(m_water_ft, 0)},
            "sewage": {"value": round(cm_sewage_m3, 2), "unit": "m³", "cost_ft": round(m_sewage_ft, 0)},
        }

        month_elec_heat_ft = (month_hvac_elec + month_cool_elec) * elec_unit_p if elec_on else 0.0
        month_gas_heat_ft = (m_gas_heat_rollup or cm_gas_m3) * gas_unit_p if gas_on else 0.0
        month_heating_cost = round(month_elec_heat_ft + month_wood_ft + month_gas_heat_ft, 0)
    finally:
        conn.close()

    return {
        "today_energy_cost": (
            round(today_cost, 0),
            {"date": today_str, **today_breakdown},
        ),
        "month_energy_cost": (
            round(month_cost, 0),
            {"month": month_prefix, "breakdown": month_breakdown},
        ),
        "month_heating_cost": (
            round(month_heating_cost, 0),
            {
                "month": month_prefix,
                "hvac_elec_kwh": round(month_hvac_elec, 2),
                "cooling_elec_kwh": round(month_cool_elec, 2),
                "mech_elec_kwh": round(month_mech_elec, 2),
                "mech_elec_ft": round(month_mech_elec * elec_unit_p, 0),
                "wood_cost_ft": round(month_wood_ft, 0),
                "gas_heating_cost_ft": round(month_gas_heat_ft, 0),
            },
        ),
        "yearly_projected_cost": (
            round(yearly_proj, 0),
            {
                "month": month_prefix,
                "billing_year_total_ft": round(grand_total_ft, 0),
                "monthly_avg_ft": round(monthly_avg_ft, 0),
                "elec_cost_ft": totals.get("elec_cost_ft", 0),
                "wood_cost_ft": totals.get("wood_cost_ft", 0),
                "gas_cost_ft": totals.get("gas_cost_ft", 0),
                "water_cost_ft": totals.get("water_cost_ft", 0),
                "sewage_cost_ft": totals.get("sewage_cost_ft", 0),
            },
        ),
        "gas_quota_pct": (round(gas_quota_pct, 1), {"period": "rezsiev"}),
        "elec_quota_pct": (round(elec_quota_pct, 1), {"period": "rezsiev"}),
    }


def _collect_rating_group(analysis_cache: Optional[Dict[str, Any]] = None, header_cache: Optional[Dict[str, Any]] = None) -> Dict[str, Tuple[Any, Dict[str, Any]]]:
    header = header_cache if isinstance(header_cache, dict) else _fetch_header_status_data()
    analysis = analysis_cache if isinstance(analysis_cache, dict) else _fetch_analysis_data()

    rating_obj = header.get("rating") or analysis.get("rating") or {}
    code = str(rating_obj.get("code") or _nested_get(rating_obj, "overall", "code") or "—").strip()
    label = str(rating_obj.get("label") or _nested_get(rating_obj, "overall", "label") or "")
    spec_kwh = _safe_float(rating_obj.get("specific_primary_kwh_m2y") or _nested_get(analysis, "rating", "specific_primary_kwh_m2y"), 0.0)
    env_code = str(rating_obj.get("envelope_code") or _nested_get(rating_obj, "envelope_only", "code") or "")

    measured_wk, theoretical_wk = _extract_wk_from_analysis(analysis)

    # Ha az empirikus W/K nem érhető el közvetlenül, a legutóbbi snapshotból is számítható fallbackként
    if not measured_wk:
        conn = _get_db()
        try:
            r = conn.execute(
                "SELECT building_loss_kw, indoor_temp, outdoor_temp FROM telemetry_snapshots WHERE building_loss_kw > 0.1 AND indoor_temp IS NOT NULL AND outdoor_temp IS NOT NULL ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if r:
                dt_k = float(r["indoor_temp"]) - float(r["outdoor_temp"])
                if dt_k > 2.0:
                    measured_wk = (float(r["building_loss_kw"]) * 1000.0) / dt_k
        except Exception:
            pass
        finally:
            conn.close()

    measured_val = round(float(measured_wk), 1) if measured_wk else 0.0
    theoretical_val = round(float(theoretical_wk), 1) if theoretical_wk else None

    return {
        "energy_rating": (
            code,
            {
                "label": label,
                "envelope_code": env_code,
                "specific_primary_kwh_m2y": round(spec_kwh, 1) if spec_kwh else None,
                "measured_wk": measured_val if measured_val > 0 else None,
                "theoretical_wk": theoretical_val,
            },
        ),
        "measured_heat_loss_wk": (
            measured_val,
            {
                "theoretical_wk": theoretical_val,
                "energy_rating": code,
            },
        ),
    }


def _collect_alerts_group(header_cache: Optional[Dict[str, Any]] = None) -> Dict[str, Tuple[Any, Dict[str, Any]]]:
    header = header_cache if isinstance(header_cache, dict) else _fetch_header_status_data()
    dictation = header.get("dictation") or {}
    if not dictation:
        try:
            from web_ui.dashboard import energy_costs_routes
            res = _invoke_router_endpoint(energy_costs_routes.router, "/energy-costs/dictation-alerts")
            if isinstance(res, dict):
                dictation = res
        except Exception:
            dictation = {}

    due_items = dictation.get("due_items") if isinstance(dictation.get("due_items"), list) else []
    due_count = int(dictation.get("due_count") or len(due_items))
    dictation_state = "ON" if due_count > 0 else "OFF"
    dictation_attrs = {
        "due_count": due_count,
        "utilities": [it.get("label") or it.get("utility_type") for it in due_items if isinstance(it, dict)],
        "checked_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }

    anomalies = _fetch_anomalies_data()
    raw_list = (
        anomalies.get("anomalies")
        or anomalies.get("outliers")
        or anomalies.get("items")
        or []
    )
    unapproved = [
        it for it in raw_list
        if isinstance(it, dict) and not it.get("approved") and not it.get("is_approved")
    ]
    anom_count = int(anomalies.get("anomalies_count") if anomalies.get("anomalies_count") is not None else len(unapproved))
    anom_state = "ON" if anom_count > 0 else "OFF"
    anom_dates = [
        it.get("date_str") or it.get("date") or it.get("day_date")
        for it in unapproved[:10]
        if (it.get("date_str") or it.get("date") or it.get("day_date"))
    ]
    anom_details = [
        f"{it.get('date_str') or it.get('date') or ''}: {it.get('label') or it.get('col') or ''}"
        for it in unapproved[:10]
    ]
    anom_attrs = {
        "count": anom_count,
        "dates": anom_dates,
        "details": anom_details,
        "checked_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }

    return {
        "dictation_due": (dictation_state, dictation_attrs),
        "anomaly_detected": (anom_state, anom_attrs),
    }


# ---------------------------------------------------------------------------
# Tartós MQTT Kliens + Discovery + Ütemező
# ---------------------------------------------------------------------------
class MqttPublisherService:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._client: Any = None
        self._connected: bool = False
        self._conn_sig: Optional[Tuple[Any, ...]] = None
        self._published_discovery_keys: set = set()
        self._last_error: str = ""
        self._last_error_at: str = ""
        self._last_success_at: str = ""
        self._last_success_count: int = 0
        self._recent_events: List[Dict[str, str]] = []
        self._last_values: Dict[str, Any] = {}

    def _record_event(self, level: str, message: str) -> None:
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        lvl = level.upper()
        self._recent_events.append({"ts": ts, "level": lvl, "message": message})
        if len(self._recent_events) > 20:
            self._recent_events = self._recent_events[-20:]
        if lvl == "ERROR":
            self._last_error = message
            self._last_error_at = ts
            logger.error("MQTT publikálás: %s", message)
        elif lvl == "WARN":
            self._last_error = message
            self._last_error_at = ts
            logger.warning("MQTT publikálás: %s", message)
        else:
            logger.info("MQTT publikálás: %s", message)

    def _build_client(self, client_id: str) -> Any:
        if hasattr(mqtt, "CallbackAPIVersion"):
            return mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
        return mqtt.Client(client_id=client_id)

    def _status_topic(self, cfg: Dict[str, Any]) -> str:
        return f"{cfg['entity_prefix']}/status"

    def _discovery_topic(self, cfg: Dict[str, Any], tdef: Dict[str, Any]) -> str:
        uid = f"{cfg['entity_prefix']}_{tdef['key']}"
        return f"{cfg['discovery_prefix']}/{tdef['component']}/{uid}/config"

    def _state_topic(self, cfg: Dict[str, Any], tdef: Dict[str, Any]) -> str:
        return f"{cfg['entity_prefix']}/{tdef['group']}/{tdef['key']}/state"

    def _attr_topic(self, cfg: Dict[str, Any], tdef: Dict[str, Any]) -> str:
        return f"{cfg['entity_prefix']}/{tdef['group']}/{tdef['key']}/attributes"

    def _build_discovery_payload(self, cfg: Dict[str, Any], tdef: Dict[str, Any]) -> Dict[str, Any]:
        prefix = cfg["entity_prefix"]
        uid = f"{prefix}_{tdef['key']}"
        payload: Dict[str, Any] = {
            "name": translate(f"ce.mqtt.top.{tdef['key']}", default=tdef["name"]),
            "unique_id": uid,
            "default_entity_id": f"{tdef['component']}.{uid}",
            "state_topic": self._state_topic(cfg, tdef),
            "json_attributes_topic": self._attr_topic(cfg, tdef),
            "availability_topic": self._status_topic(cfg),
            "payload_available": "online",
            "payload_not_available": "offline",
            "device": {
                "identifiers": [f"energetics_monitor_{prefix}"],
                "name": "Energetics Monitor",
                "manufacturer": "karolyia79",
                "model": "Energetics Monitor",
                "sw_version": _read_app_version(),
            },
        }
        eff_unit = _resolve_topic_unit(tdef)
        if eff_unit:
            payload["unit_of_measurement"] = eff_unit
        if tdef.get("device_class"):
            payload["device_class"] = tdef["device_class"]
        if tdef.get("state_class"):
            payload["state_class"] = tdef["state_class"]
        if tdef.get("icon"):
            payload["icon"] = tdef["icon"]
        if tdef["component"] == "binary_sensor":
            payload["payload_on"] = "ON"
            payload["payload_off"] = "OFF"
        return payload

    def _ensure_connected(self, cfg: Dict[str, Any]) -> bool:
        if not PAHO_AVAILABLE:
            self._record_event("ERROR", translate("ce.mqtt.err.no_paho"))
            return False
        if not cfg.get("broker_host"):
            self._record_event("WARN", translate("ce.mqtt.err.no_broker"))
            return False

        sig = (
            cfg["broker_host"],
            cfg["broker_port"],
            cfg["username"],
            cfg.get("password", ""),
            cfg["use_tls"],
            cfg["entity_prefix"],
        )
        if self._client is not None and self._conn_sig == sig and self._connected:
            return True

        self._disconnect_locked()

        try:
            cid = f"energetics_monitor_{os.getpid()}_{int(time.time()) % 10000}"
            client = self._build_client(cid)
            if cfg.get("username"):
                client.username_pw_set(cfg["username"], cfg.get("password", ""))
            if cfg.get("use_tls"):
                client.tls_set()

            status_topic = self._status_topic(cfg)
            client.will_set(status_topic, payload="offline", qos=1, retain=True)

            connect_evt = threading.Event()
            connect_err: Dict[str, str] = {}

            def _on_connect(*args: Any, **kwargs: Any) -> None:
                rc = args[3] if len(args) >= 4 else 0
                ok = (rc == 0) or (getattr(rc, "is_failure", False) is False and str(rc) in ("0", "Success"))
                if ok:
                    self._connected = True
                    self._last_error = ""
                    logger.info("MQTT bróker kapcsolódva (%s:%s)", cfg["broker_host"], cfg["broker_port"])
                    try:
                        client.publish(status_topic, payload="online", qos=1, retain=True)
                    except Exception:
                        pass
                else:
                    self._connected = False
                    connect_err["msg"] = translate("ce.mqtt.err.rc", rc=rc)
                connect_evt.set()

            def _on_disconnect(*args: Any, **kwargs: Any) -> None:
                was_conn = self._connected
                self._connected = False
                if was_conn:
                    logger.warning("MQTT bróker kapcsolat bontva (%s:%s)", cfg["broker_host"], cfg["broker_port"])

            client.on_connect = _on_connect
            client.on_disconnect = _on_disconnect
            client.connect(cfg["broker_host"], int(cfg["broker_port"]), keepalive=60)
            client.loop_start()
            connect_evt.wait(timeout=5.0)

            if not self._connected:
                err_msg = connect_err.get("msg") or translate("ce.mqtt.err.timeout", host=cfg["broker_host"], port=cfg["broker_port"])
                self._record_event("ERROR", err_msg)
                try:
                    client.loop_stop()
                    client.disconnect()
                except Exception:
                    pass
                return False

            self._client = client
            self._conn_sig = sig
            self._published_discovery_keys = set()
            return True
        except Exception as exc:
            self._connected = False
            self._record_event("ERROR", translate("ce.mqtt.err.conn", host=cfg["broker_host"], port=cfg["broker_port"], err=exc))
            return False

    def _disconnect_locked(self) -> None:
        if self._client is not None:
            try:
                if self._connected and self._conn_sig:
                    prefix = self._conn_sig[5]
                    self._client.publish(f"{prefix}/status", payload="offline", qos=1, retain=True)
            except Exception:
                pass
            try:
                self._client.loop_stop()
                self._client.disconnect()
            except Exception:
                pass
        self._client = None
        self._connected = False
        self._conn_sig = None
        self._published_discovery_keys = set()

    def stop(self) -> None:
        with self._lock:
            self._disconnect_locked()

    def on_config_updated(self, prev_cfg: Dict[str, Any]) -> None:
        with self._lock:
            new_cfg = load_mqtt_config(include_secret=True)
            if not new_cfg["enabled"]:
                self._disconnect_locked()
                return

            if self._ensure_connected(new_cfg):
                for tdef in TOPIC_DEFS:
                    eff = resolve_effective_schedule(new_cfg, tdef["key"])
                    if eff["mode"] == "disabled":
                        self._client.publish(self._discovery_topic(new_cfg, tdef), payload="", qos=1, retain=True)
                        self._published_discovery_keys.discard(tdef["key"])
                if (
                    prev_cfg.get("entity_prefix") != new_cfg["entity_prefix"]
                    or prev_cfg.get("discovery_prefix") != new_cfg["discovery_prefix"]
                ):
                    for tdef in TOPIC_DEFS:
                        self._client.publish(self._discovery_topic(prev_cfg, tdef), payload="", qos=1, retain=True)
                    self._published_discovery_keys = set()

    def test_connection(self, override_cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if not PAHO_AVAILABLE:
            return {"ok": False, "message": translate("ce.mqtt.err.no_paho")}

        stored = load_mqtt_config(include_secret=True)
        ov = override_cfg or {}
        host = str(ov.get("broker_host") if ov.get("broker_host") is not None else stored["broker_host"]).strip()
        try:
            port = int(ov.get("broker_port") if ov.get("broker_port") is not None else stored["broker_port"])
        except (TypeError, ValueError):
            return {"ok": False, "message": translate("ce.mqtt.err.port_invalid")}
        if not host:
            return {"ok": False, "message": translate("ce.mqtt.err.no_host")}

        user = str(ov.get("username") if ov.get("username") is not None else stored["username"]).strip()
        clear_pwd = bool(ov.get("clear_password", False))
        raw_pwd = ov.get("password")
        if clear_pwd:
            pwd = ""
        elif raw_pwd is not None and str(raw_pwd) != "":
            pwd = str(raw_pwd)
        else:
            pwd = stored.get("password", "")
        use_tls = bool(ov.get("use_tls", stored["use_tls"]))

        try:
            c = self._build_client(f"energetics_test_{int(time.time()) % 10000}")
            if user:
                c.username_pw_set(user, pwd)
            if use_tls:
                c.tls_set()

            evt = threading.Event()
            res_holder: Dict[str, Any] = {"ok": False, "msg": translate("ce.mqtt.err.timeout_short")}

            def _on_c(*args: Any, **kwargs: Any) -> None:
                rc = args[3] if len(args) >= 4 else 0
                ok = (rc == 0) or (getattr(rc, "is_failure", False) is False and str(rc) in ("0", "Success"))
                res_holder["ok"] = ok
                res_holder["msg"] = translate("ce.mqtt.test.ok") if ok else translate("ce.mqtt.test.rejected", rc=rc)
                evt.set()

            c.on_connect = _on_c
            c.connect(host, port, keepalive=15)
            c.loop_start()
            evt.wait(timeout=5.0)
            c.loop_stop()
            c.disconnect()
            return {"ok": bool(res_holder["ok"]), "message": res_holder["msg"]}
        except Exception as exc:
            return {"ok": False, "message": translate("ce.mqtt.err.conn_short", err=exc)}

    def clear_all_discovery(self) -> Dict[str, Any]:
        with self._lock:
            cfg = load_mqtt_config(include_secret=True)
            if not self._ensure_connected(cfg):
                return {"ok": False, "message": self._last_error or translate("ce.mqtt.err.connect_failed")}
            cleared = 0
            for tdef in TOPIC_DEFS:
                self._client.publish(self._discovery_topic(cfg, tdef), payload="", qos=1, retain=True)
                cleared += 1
            self._published_discovery_keys = set()
            msg_clr = translate("ce.mqtt.cleared", n=cleared)
            self._record_event("INFO", msg_clr)
            return {"ok": True, "cleared": cleared, "message": msg_clr}

    def publish_topics(
        self,
        live_snapshot: Optional[Dict[str, Any]] = None,
        force_all: bool = False,
        only_topic_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            cfg = load_mqtt_config(include_secret=True)
            if not cfg["enabled"] and not force_all and not only_topic_key:
                return {"ok": True, "published": [], "skipped_disabled": True}

            if not cfg["broker_host"]:
                return {"ok": False, "published": [], "message": translate("ce.mqtt.err.no_broker")}

            now_dt = datetime.now()
            last_sent = dict(cfg.get("last_sent") or {})

            if only_topic_key:
                if only_topic_key not in TOPIC_MAP:
                    return {"ok": False, "published": [], "message": translate("ce.mqtt.err.unknown_topic", topic=only_topic_key)}
                due_keys = [only_topic_key]
            else:
                due_keys = []
                for tdef in TOPIC_DEFS:
                    k = tdef["key"]
                    eff = resolve_effective_schedule(cfg, k)
                    if force_all:
                        if eff["mode"] != "disabled":
                            due_keys.append(k)
                    else:
                        if is_topic_due(eff, last_sent.get(k), now_dt, publish_on_enable=cfg["publish_on_enable"]):
                            due_keys.append(k)

            if not due_keys:
                return {"ok": True, "published": []}

            if not self._ensure_connected(cfg):
                return {"ok": False, "published": [], "message": self._last_error or translate("ce.mqtt.err.conn_generic")}

            due_groups = {TOPIC_MAP[k]["group"] for k in due_keys}
            computed: Dict[str, Tuple[Any, Dict[str, Any]]] = {}

            header_cache = _fetch_header_status_data() if ({"costs", "rating", "alerts"} & due_groups) else None
            analysis_cache = _fetch_analysis_data() if ({"heating", "rating"} & due_groups) else None

            if "heating" in due_groups:
                computed.update(_collect_heating_group(live_snapshot, analysis_cache=analysis_cache))
            if "costs" in due_groups:
                computed.update(_collect_costs_group(header_cache=header_cache))
            if "rating" in due_groups:
                computed.update(_collect_rating_group(analysis_cache=analysis_cache, header_cache=header_cache))
            if "alerts" in due_groups:
                computed.update(_collect_alerts_group(header_cache=header_cache))

            published_keys: List[str] = []
            now_epoch = now_dt.timestamp()
            now_date = now_dt.strftime("%Y-%m-%d")
            now_iso = now_dt.strftime("%Y-%m-%d %H:%M:%S")

            for k in due_keys:
                if k not in computed:
                    continue
                tdef = TOPIC_MAP[k]
                state_val, attrs = computed[k]

                if k not in self._published_discovery_keys:
                    disc_payload = self._build_discovery_payload(cfg, tdef)
                    self._client.publish(
                        self._discovery_topic(cfg, tdef),
                        payload=json.dumps(disc_payload, ensure_ascii=False),
                        qos=1,
                        retain=True,
                    )
                    self._published_discovery_keys.add(k)

                self._client.publish(
                    self._state_topic(cfg, tdef),
                    payload=str(state_val),
                    qos=1,
                    retain=True,
                )
                self._client.publish(
                    self._attr_topic(cfg, tdef),
                    payload=json.dumps(attrs or {}, ensure_ascii=False),
                    qos=1,
                    retain=True,
                )

                self._last_values[k] = state_val
                last_sent[k] = {
                    "ts_epoch": now_epoch,
                    "date": now_date,
                    "iso": now_iso,
                    "value": state_val,
                }
                published_keys.append(k)

            if published_keys:
                _save_last_sent_map(last_sent)
                self._last_success_at = now_iso
                self._last_success_count = len(published_keys)
                if force_all or only_topic_key:
                    preview = ", ".join(published_keys[:5]) + ("..." if len(published_keys) > 5 else "")
                    self._record_event("INFO", translate("ce.mqtt.sent_evt", n=len(published_keys), preview=preview))

            return {
                "ok": True,
                "published": published_keys,
                "count": len(published_keys),
                "message": translate("ce.mqtt.sent_ok", n=len(published_keys)),
            }

    def get_status(self) -> Dict[str, Any]:
        cfg = load_mqtt_config(include_secret=False)
        now_dt = datetime.now()
        last_sent = cfg.get("last_sent") or {}
        prefix = cfg["entity_prefix"]

        loc_groups = get_localized_group_meta()
        topics_out = []
        for tdef in TOPIC_DEFS:
            k = tdef["key"]
            eff = resolve_effective_schedule(cfg, k)
            ls = last_sent.get(k) if isinstance(last_sent.get(k), dict) else {}
            topics_out.append({
                "key": k,
                "group": tdef["group"],
                "group_label": loc_groups[tdef["group"]]["label"],
                "name": translate(f"ce.mqtt.top.{k}", default=tdef["name"]),
                "component": tdef["component"],
                "entity_id": f"{tdef['component']}.{prefix}_{k}",
                "state_topic": self._state_topic(cfg, tdef),
                "unit": _resolve_topic_unit(tdef) or "",
                "effective_schedule": eff,
                "topic_schedule": cfg["topic_schedules"].get(k),
                "last_value": ls.get("value", self._last_values.get(k)),
                "last_sent_at": ls.get("iso") or "",
                "next_due_at": compute_next_due_str(eff, ls, now_dt, publish_on_enable=cfg["publish_on_enable"]),
                "enabled": eff["mode"] != "disabled",
            })

        return {
            "paho_available": PAHO_AVAILABLE,
            "enabled": cfg["enabled"],
            "connected": self._connected,
            "last_error": self._last_error,
            "last_error_at": self._last_error_at,
            "last_success_at": self._last_success_at,
            "last_success_count": self._last_success_count,
            "password_decrypt_error": cfg.get("password_decrypt_error", False),
            "recent_events": list(reversed(self._recent_events[-10:])),
            "availability_topic": self._status_topic(cfg),
            "groups": loc_groups,
            "topics": topics_out,
        }


_publisher_singleton = MqttPublisherService()


def mqtt_publish_tick(live_snapshot: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return _publisher_singleton.publish_topics(live_snapshot=live_snapshot, force_all=False)


def mqtt_publish_now(only_topic_key: Optional[str] = None) -> Dict[str, Any]:
    return _publisher_singleton.publish_topics(live_snapshot=None, force_all=True, only_topic_key=only_topic_key)


def mqtt_test_connection(override_cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return _publisher_singleton.test_connection(override_cfg=override_cfg)


def mqtt_clear_discovery() -> Dict[str, Any]:
    return _publisher_singleton.clear_all_discovery()


def mqtt_get_status() -> Dict[str, Any]:
    return _publisher_singleton.get_status()


def invalidate_mqtt_discovery_cache() -> None:
    with _publisher_singleton._lock:
        _publisher_singleton._published_discovery_keys = set()


def stop_mqtt_publisher() -> None:
    _publisher_singleton.stop()
