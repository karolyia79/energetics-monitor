import json
import os
import sqlite3
import urllib.error
import urllib.request
from typing import List
from urllib.parse import urlparse
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from web_ui.i18n import get_request_lang, translate

router = APIRouter(prefix="/api/ha", tags=["Home Assistant"])

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "data", "energy_analytics.db")


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=30000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


class HaConfigModel(BaseModel):
    ha_url: str
    # Üres token = a már elmentett token megtartása (a token sosem megy vissza a kliensnek).
    ha_token: str = ""


def _validate_ha_url(raw_url: str, lang: str = "hu") -> str:
    """Csak http(s) sémájú, hosztot tartalmazó URL-t enged (SSRF / file:// ellen)."""
    url = (raw_url or "").strip().rstrip("/")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise HTTPException(
            status_code=400,
            detail=translate("api.ha.invalid_url", lang),
        )
    return url


def _load_stored_token(conn) -> str:
    row = conn.execute("SELECT ha_token FROM ha_config WHERE id = 1").fetchone()
    return (row["ha_token"] or "") if row else ""


class MonitoredEntityItem(BaseModel):
    entity_id: str
    friendly_name: str = ""
    role: str = "ignore"
    group_name: str = ""
    unit: str = ""


class MonitoredEntitiesSaveModel(BaseModel):
    items: List[MonitoredEntityItem]


def _fetch_ha_states(ha_url: str, ha_token: str, lang: str = "hu"):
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
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw)
    except urllib.error.HTTPError as e:
        raise HTTPException(
            status_code=e.code,
            detail=translate("api.ha.http_err", lang, code=e.code, reason=e.reason),
        )
    except Exception as e:
        raise HTTPException(
            status_code=502,
            detail=translate("api.ha.conn_err", lang, err=e),
        )


@router.get("/config")
def get_ha_config():
    conn = get_db()
    row = conn.execute("SELECT ha_url, ha_token FROM ha_config WHERE id = 1").fetchone()
    conn.close()
    if not row:
        return {"ha_url": "http://homeassistant.local:8123", "has_token": False}
    return {"ha_url": row["ha_url"], "has_token": bool(row["ha_token"])}


@router.post("/config")
def save_ha_config(cfg: HaConfigModel, request: Request):
    lang = get_request_lang(request)
    url = _validate_ha_url(cfg.ha_url, lang=lang)
    conn = get_db()
    try:
        token = cfg.ha_token.strip() or _load_stored_token(conn)
        conn.execute(
            "UPDATE ha_config SET ha_url = ?, ha_token = ? WHERE id = 1",
            (url, token),
        )
        conn.commit()
    finally:
        conn.close()
    return {"status": "ok"}


@router.post("/test-connection")
def test_ha_connection(cfg: HaConfigModel, request: Request):
    lang = get_request_lang(request)
    url = _validate_ha_url(cfg.ha_url, lang=lang)
    token = cfg.ha_token.strip()
    if not token:
        conn = get_db()
        try:
            token = _load_stored_token(conn)
        finally:
            conn.close()
    if not token:
        raise HTTPException(status_code=400, detail=translate("api.ha.need_url_token", lang))
    states = _fetch_ha_states(url, token, lang=lang)
    return {"status": "ok", "entity_count": len(states)}


@router.get("/entities")
def get_merged_entities(request: Request):
    """Lekéri a HA élő entitásait és összefésüli az adatbázisban mentett szerepkörökkel."""
    lang = get_request_lang(request)
    conn = get_db()
    cfg = conn.execute("SELECT ha_url, ha_token FROM ha_config WHERE id = 1").fetchone()
    saved_rows = conn.execute("SELECT * FROM monitored_entities").fetchall()
    conn.close()

    saved_map = {r["entity_id"]: dict(r) for r in saved_rows}
    live_states = []

    if cfg and cfg["ha_url"] and cfg["ha_token"]:
        try:
            live_states = _fetch_ha_states(cfg["ha_url"], cfg["ha_token"], lang=lang)
        except HTTPException:
            live_states = []

    merged = []
    seen_ids = set()

    lbl_wind = translate("api.ha.attr_wind", lang)
    lbl_indoor = translate("api.ha.attr_indoor", lang)
    lbl_mode = translate("api.ha.attr_mode", lang)

    for st in live_states:
        eid = st.get("entity_id", "")
        if not eid:
            continue
        seen_ids.add(eid)
        attrs = st.get("attributes", {})
        saved = saved_map.get(eid, {})
        detail_parts = []
        for attr_key, label, unit_suffix in [
            ("temperature", "T", "°C"),
            ("humidity", "RH", "%"),
            ("wind_speed", lbl_wind, " km/h"),
            ("current_temperature", lbl_indoor, "°C"),
            ("hvac_action", lbl_mode, ""),
        ]:
            val = attrs.get(attr_key)
            if val is not None and val != "":
                detail_parts.append(f"{label}: {val}{unit_suffix}")

        merged.append({
            "entity_id": eid,
            "friendly_name": saved.get("friendly_name") or attrs.get("friendly_name") or eid,
            "state": st.get("state", ""),
            "unit": saved.get("unit") or attrs.get("unit_of_measurement") or "",
            "details": " • ".join(detail_parts),
            "domain": eid.split(".")[0] if "." in eid else "",
            "role": saved.get("role", "ignore"),
            "group_name": saved.get("group_name", ""),
            "is_online": True,
        })

    for eid, saved in saved_map.items():
        if eid not in seen_ids:
            merged.append({
                "entity_id": eid,
                "friendly_name": saved.get("friendly_name") or eid,
                "state": "unavailable",
                "unit": saved.get("unit") or "",
                "domain": eid.split(".")[0] if "." in eid else "",
                "role": saved.get("role", "ignore"),
                "group_name": saved.get("group_name", ""),
                "is_online": False,
            })

    return {"entities": merged, "ha_connected": len(live_states) > 0}


@router.post("/entities")
def save_monitored_entities(payload: MonitoredEntitiesSaveModel):
    conn = get_db()
    for item in payload.items:
        if item.role == "ignore":
            conn.execute("DELETE FROM monitored_entities WHERE entity_id = ?", (item.entity_id,))
        else:
            conn.execute(
                """
                INSERT INTO monitored_entities (entity_id, friendly_name, role, group_name, unit)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(entity_id) DO UPDATE SET
                    friendly_name = excluded.friendly_name,
                    role = excluded.role,
                    group_name = excluded.group_name,
                    unit = excluded.unit
                """,
                (item.entity_id, item.friendly_name, item.role, item.group_name.strip(), item.unit),
            )
    conn.commit()
    conn.close()
    return {"status": "ok"}
