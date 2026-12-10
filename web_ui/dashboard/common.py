import json
import math
import os
import sqlite3
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DB_PATH = os.path.join(BASE_DIR, "data", "energy_analytics.db")

_STATES_CACHE: Dict[str, Any] = {"ts": 0.0, "data": {}}


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=30000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def safe_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        f = float(val)
        return f if math.isfinite(f) else None
    s = str(val).strip().replace(",", ".")
    if not s or s.lower() in ("unknown", "unavailable", "none", "nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"):
        return None
    try:
        f = float(s)
        return f if math.isfinite(f) else None
    except ValueError:
        return None


def normalize_power_watts(val: Optional[float], unit: str) -> Optional[float]:
    if val is None:
        return None
    u = (unit or "").strip().lower()
    if u == "kw":
        return val * 1000.0
    if u == "mw":
        return val * 1_000_000.0
    return val


def normalize_energy_kwh(val: Optional[float], unit: str) -> Optional[float]:
    if val is None:
        return None
    u = (unit or "").strip().lower()
    if u == "wh":
        return val / 1000.0
    if u == "mwh":
        return val * 1000.0
    if u == "mj":
        return val / 3.6
    return val


def normalize_volume_m3(val: Optional[float], unit: str) -> Optional[float]:
    if val is None:
        return None
    u = (unit or "").strip().lower().replace(" ", "")
    if u in ("", "m³", "m3", "m^3", "cbm"):
        return val
    if u in ("l", "liter", "liters", "dm³", "dm3"):
        return val / 1000.0
    if u in ("hl",):
        return val / 10.0
    if u in ("ft³", "ft3"):
        return val * 0.0283168466
    if u in ("ccf",):
        return val * 2.83168466
    return val


def _fetch_ha_states_map(ha_url: str, ha_token: str) -> Dict[str, Dict[str, Any]]:
    if not ha_url or not ha_token:
        return {}
    now = time.monotonic()
    if (now - _STATES_CACHE["ts"]) < 3.5 and _STATES_CACHE["data"]:
        return _STATES_CACHE["data"]

    url = ha_url.rstrip("/") + "/api/states"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {ha_token.strip()}",
            "Content-Type": "application/json",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=3) as resp:
            states = json.loads(resp.read().decode("utf-8"))
            mapped = {st["entity_id"]: st for st in states if "entity_id" in st}
            _STATES_CACHE["ts"] = now
            _STATES_CACHE["data"] = mapped
            return mapped
    except (urllib.error.URLError, TimeoutError, ValueError):
        return _STATES_CACHE["data"] or {}


def _read_table(conn: sqlite3.Connection, table: str) -> List[Dict[str, Any]]:
    try:
        rows = conn.execute(f"SELECT * FROM {table}").fetchall()
        return [dict(r) for r in rows]
    except sqlite3.Error:
        return []


def load_dashboard_context() -> Dict[str, Any]:
    """Beolvassa a statikus DB adatokat és az élő HA állapotokat a figyelt entitásokhoz."""
    conn = get_db()
    try:
        cfg_row = conn.execute("SELECT ha_url, ha_token FROM ha_config WHERE id = 1").fetchone()
        ha_url = cfg_row["ha_url"] if cfg_row else ""
        ha_token = cfg_row["ha_token"] if cfg_row else ""

        monitored_rows = _read_table(conn, "monitored_entities")
        static_data = {
            "building": (_read_table(conn, "building_settings") or [{}])[0],
            "rooms": _read_table(conn, "rooms"),
            "window_types": _read_table(conn, "window_types"),
            "room_openings": _read_table(conn, "room_openings"),
            "heat_emitters": _read_table(conn, "heat_emitters"),
            "room_emitters": _read_table(conn, "room_emitters"),
            "heat_generators": _read_table(conn, "heat_generators"),
            "room_generators": _read_table(conn, "room_generators"),
            "hvac_components": _read_table(conn, "hvac_components"),
            "hvac_params": (_read_table(conn, "hvac_math_params") or [{}])[0],
            "solar": (_read_table(conn, "solar_settings") or [{}])[0],
        }
    finally:
        conn.close()

    live_map = _fetch_ha_states_map(ha_url, ha_token)
    ha_online = len(live_map) > 0

    by_role: Dict[str, List[Dict[str, Any]]] = {}
    enriched_entities: List[Dict[str, Any]] = []

    for row in monitored_rows:
        eid = row["entity_id"]
        live = live_map.get(eid)
        attrs = live.get("attributes", {}) if live else {}
        raw_state = live.get("state") if live else None
        unit = row.get("unit") or attrs.get("unit_of_measurement") or ""
        num_val = safe_float(raw_state)

        item = {
            "entity_id": eid,
            "friendly_name": row.get("friendly_name") or attrs.get("friendly_name") or eid,
            "role": row.get("role") or "ignore",
            "group_name": (row.get("group_name") or "").strip(),
            "unit": unit,
            "state": raw_state if raw_state is not None else "unavailable",
            "num_val": num_val,
            "power_w": normalize_power_watts(num_val, unit),
            "energy_kwh": normalize_energy_kwh(num_val, unit),
            "volume_m3": normalize_volume_m3(num_val, unit),
            "attributes": attrs,
            "online": live is not None and str(raw_state).lower() not in ("unavailable", "unknown"),
        }
        enriched_entities.append(item)
        by_role.setdefault(item["role"], []).append(item)

    return {
        "ha_online": ha_online,
        "entities": enriched_entities,
        "by_role": by_role,
        "static": static_data,
    }