import sqlite3
import os
import json
import re
import shlex
import subprocess
from collections import deque
from datetime import datetime
from typing import Optional, List, Dict, Any
from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware
from web_ui.db_migrator import sync_database
from web_ui.logger import sys_logger, LOG_PATH
from web_ui.security import (
    JsonSafetyMiddleware,
    SecurityMiddleware,
    allowed_hosts,
    ensure_security_table,
    get_terminal_access_state,
    is_request_authenticated,
    load_security_settings,
    require_authenticated_admin,
    security_router,
    terminal_enabled,
    touch_terminal_activity,
)
from core_engine.param_calibrator import (
    compute_effective_opening_specs,
    compute_opening_thermal_specs,
    compute_slab_layer_thermal_specs,
    ensure_building_structure_schema,
    ensure_opening_schema,
)
from core_engine.ha_publisher import ensure_mqtt_publish_table

app = FastAPI(title="Energy Analyzer API")

app.add_middleware(JsonSafetyMiddleware)
app.add_middleware(SecurityMiddleware)
if allowed_hosts():
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts())

app.include_router(security_router)

from web_ui.i18n import get_request_lang, i18n_router, translate
app.include_router(i18n_router)

from web_ui.ha_routes import router as ha_router
app.include_router(ha_router)

from web_ui.ha_publish_routes import router as ha_publish_router
app.include_router(ha_publish_router)

from web_ui.settings_edit_routes import router as settings_edit_router
app.include_router(settings_edit_router)

from web_ui.dashboard import router as dashboard_router
app.include_router(dashboard_router)

from web_ui.hvac_params_routes import router as hvac_params_router
app.include_router(hvac_params_router)

from web_ui import entity_grouping_routes, telemetry_routes, system_update_routes

app.include_router(entity_grouping_routes.router)
app.include_router(telemetry_routes.router)
app.include_router(system_update_routes.router)

from web_ui.dashboard import (
    analysis_routes,
    charts_routes,
    energy_costs_routes,
    pdf_report_routes,
    roi_routes,
)
app.include_router(analysis_routes.router, prefix="/api", tags=["Analysis"])
app.include_router(roi_routes.router, prefix="/api", tags=["ROI"])
app.include_router(energy_costs_routes.router, prefix="/api", tags=["EnergyCosts"])
app.include_router(charts_routes.router, prefix="/api", tags=["Charts"])
app.include_router(pdf_report_routes.router, prefix="/api", tags=["Reports"])

from core_engine.background_sampler import start_background_sampler, stop_background_sampler


@app.on_event("startup")
def _on_startup_sampler() -> None:
    start_background_sampler()


@app.on_event("shutdown")
def _on_shutdown_sampler() -> None:
    stop_background_sampler()

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "data", "energy_analytics.db")
BACKUP_DIR = os.path.join(BASE_DIR, "data", "backups")
SCHEMA_PATH = os.path.join(BASE_DIR, "data", "schema.json")
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    sys_logger.error(f"API Hiba ({request.method} {request.url.path}): {exc}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={"detail": translate("be.app.err.internal", get_request_lang(request))},
    )

try:
    sync_database(DB_PATH, SCHEMA_PATH)
    _sec_conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    _sec_conn.row_factory = sqlite3.Row
    try:
        ensure_security_table(_sec_conn)
        ensure_mqtt_publish_table(_sec_conn)
    finally:
        _sec_conn.close()
except Exception as e:
    sys_logger.critical(f"Indulási adatbázis-szinkronizációs hiba: {e}", exc_info=True)
    raise

def get_db():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn

def recalc_total_window_area(conn):
    total_win = conn.execute("""
        SELECT COALESCE(SUM(ro.quantity * wt.area_m2), 0)
        FROM room_openings ro
        JOIN window_types wt ON ro.window_type_id = wt.id
    """).fetchone()[0]
    conn.execute("UPDATE building_settings SET window_total_area_m2 = ? WHERE id = 1", (round(total_win, 2),))

# --- Modellek ---
class BuildingSettingsModel(BaseModel):
    address: str
    total_area_m2: float
    ceiling_height_m: Optional[float] = 2.7
    heated_floors: Optional[int] = 1

class BuildingEnvelopeModel(BaseModel):
    wall_material: str
    wall_thickness_cm: float
    facade_insulation_type: str
    facade_insulation_cm: float
    slab_type: str
    slab_insulation_type: str
    slab_insulation_cm: float
    plinth_insulation_cm: float
    floor_insulation_cm: float

class WindowTypeCreateModel(BaseModel):
    name: str
    opening_type: str
    frame_material: Optional[str] = "pvc"
    glazing_layers: Optional[int] = 2
    gas_lowe: Optional[str] = "argon_lowe"
    width_cm: Optional[float] = 0
    height_cm: Optional[float] = 0
    area_m2: Optional[float] = 0
    glass_width_cm: Optional[float] = 0
    glass_height_cm: Optional[float] = 0
    glass_area_m2: Optional[float] = 0
    garage_door_type: Optional[str] = ""

class HeatEmitterCreateModel(BaseModel):
    name: str
    category: str
    size_text: Optional[str] = ""
    sub_type: Optional[str] = ""
    material: Optional[str] = ""
    power_kw: float

class HeatGeneratorCreateModel(BaseModel):
    name: str
    category: str
    scope: str = "room"
    size_text: Optional[str] = ""
    sub_type: Optional[str] = ""
    power_kw: float
    scop: Optional[float] = 0
    efficiency_pct: Optional[float] = 0

class HvacComponentCreateModel(BaseModel):
    name: str
    category: str
    volume_l: Optional[float] = 0
    power_kw: Optional[float] = 0
    power_w: Optional[float] = 0
    circuits_count: Optional[int] = 0
    flow_rate_lpm: Optional[float] = 0
    circuits: Optional[List[Dict[str, Any]]] = []
    attached_to: Optional[str] = ""
    specs_text: Optional[str] = ""

class SolarSettingsModel(BaseModel):
    pv_kwp: float
    pv_tilt_deg: float
    pv_strings: int
    inverter_kw: float
    inverter_phases: int
    inverter_type: str
    battery_kwh: float
    battery_voltage_type: str
    battery_soc_min: float
    battery_soh: float

class SlabLayerCreateModel(BaseModel):
    name: str
    role: Optional[str] = "intermediate"
    structure_material: Optional[str] = "concrete"
    structure_cm: Optional[float] = 20.0
    insulation_type: Optional[str] = "none"
    insulation_cm: Optional[float] = 0.0
    screed_cm: Optional[float] = 6.0
    custom_u_value: Optional[float] = None
    note: Optional[str] = ""

class RoomCreateModel(BaseModel):
    name: str
    area_m2: float = 0
    floor_level: Optional[int] = 0
    is_heated: Optional[int] = 1
    ceiling_height_m: Optional[float] = None
    below_boundary: Optional[str] = "auto"
    below_layer_id: Optional[int] = None
    above_boundary: Optional[str] = "auto"
    above_layer_id: Optional[int] = None
    ext_wall_length_m: Optional[float] = None
    plinth_length_m: Optional[float] = None

class RoomUpdateModel(BaseModel):
    name: Optional[str] = None
    area_m2: Optional[float] = None
    floor_level: Optional[int] = 0
    is_heated: Optional[int] = 1
    ceiling_height_m: Optional[float] = None
    below_boundary: Optional[str] = "auto"
    below_layer_id: Optional[int] = None
    above_boundary: Optional[str] = "auto"
    above_layer_id: Optional[int] = None
    ext_wall_length_m: Optional[float] = None
    plinth_length_m: Optional[float] = None

class RoomOpeningAssignModel(BaseModel):
    room_id: int
    window_type_id: int
    quantity: int = 1
    note: Optional[str] = ""
    secondary_window_type_id: Optional[int] = None
    air_gap_mode: Optional[str] = "closed"

class RoomEmitterAssignModel(BaseModel):
    room_id: int
    emitter_id: int
    quantity: int = 1
    note: Optional[str] = ""

class RoomGeneratorAssignModel(BaseModel):
    room_id: int
    generator_id: int
    quantity: int = 1
    note: Optional[str] = ""

class TerminalCommandModel(BaseModel):
    command: str

class TestLogModel(BaseModel):
    level: str = "ERROR"
    message: str = "Teszt hibaüzenet a WebUI-ból"

@app.get("/")
def serve_index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))

# --- Épület alapok ---
def _ensure_building_floors_column(conn: sqlite3.Connection) -> None:
    ensure_building_structure_schema(conn)


def _normalize_slab_layer_payload(sl: SlabLayerCreateModel, lang: str = "hu") -> Dict[str, Any]:
    name = (sl.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail=translate("be.app.err.slab_name", lang))

    role = (sl.role or "intermediate").strip().lower()
    if role not in ("ground_floor", "basement_ceiling", "intermediate", "roof_slab"):
        role = "intermediate"

    structure_material = (sl.structure_material or "concrete").strip().lower() or "concrete"
    structure_cm = max(0.0, float(sl.structure_cm)) if sl.structure_cm is not None else 20.0

    insulation_type = (sl.insulation_type or "none").strip().lower() or "none"
    if insulation_type in ("none", "nincs"):
        insulation_type = "none"
        insulation_cm = 0.0
    else:
        insulation_cm = max(0.0, float(sl.insulation_cm)) if sl.insulation_cm is not None else 0.0

    screed_cm = max(0.0, float(sl.screed_cm)) if sl.screed_cm is not None else 6.0

    custom_u_value = None
    if sl.custom_u_value is not None:
        cu = float(sl.custom_u_value)
        if cu > 0.01:
            custom_u_value = round(cu, 3)

    return {
        "name": name,
        "role": role,
        "structure_material": structure_material,
        "structure_cm": round(structure_cm, 2),
        "insulation_type": insulation_type,
        "insulation_cm": round(insulation_cm, 2),
        "screed_cm": round(screed_cm, 2),
        "custom_u_value": custom_u_value,
        "note": (sl.note or "").strip(),
    }


def _normalize_room_structure_fields(conn: sqlite3.Connection, data: Any, lang: str = "hu") -> Dict[str, Any]:
    floor_level = int(data.floor_level) if data.floor_level is not None else 0
    floor_level = max(-5, min(20, floor_level))

    is_heated = 0 if data.is_heated in (0, False, "0") else 1

    ceiling_height_m = None
    if data.ceiling_height_m is not None:
        ch = float(data.ceiling_height_m)
        if ch > 0.5:
            ceiling_height_m = round(ch, 2)

    below_boundary = str(data.below_boundary or "auto").strip().lower()
    if below_boundary not in ("auto", "ground", "unheated", "heated", "exterior"):
        below_boundary = "auto"

    above_boundary = str(data.above_boundary or "auto").strip().lower()
    if above_boundary not in ("auto", "unheated", "heated", "exterior"):
        above_boundary = "auto"

    def _resolve_layer_id(raw_id: Any, pos_key: str) -> Optional[int]:
        if raw_id is None or str(raw_id).strip() == "":
            return None
        lid = int(raw_id)
        if lid <= 0:
            return None
        exists = conn.execute("SELECT id FROM slab_layers WHERE id = ?", (lid,)).fetchone()
        if not exists:
            raise HTTPException(
                status_code=404,
                detail=translate("be.app.err.slab_not_found", lang, pos=translate(pos_key, lang)),
            )
        return lid

    below_layer_id = _resolve_layer_id(data.below_layer_id, "be.app.pos.below")
    above_layer_id = _resolve_layer_id(data.above_layer_id, "be.app.pos.above")

    ext_wall_length_m = None
    if data.ext_wall_length_m is not None:
        ext_wall_length_m = round(max(0.0, float(data.ext_wall_length_m)), 2)

    plinth_length_m = None
    if data.plinth_length_m is not None:
        plinth_length_m = round(max(0.0, float(data.plinth_length_m)), 2)

    return {
        "floor_level": floor_level,
        "is_heated": is_heated,
        "ceiling_height_m": ceiling_height_m,
        "below_boundary": below_boundary,
        "below_layer_id": below_layer_id,
        "above_boundary": above_boundary,
        "above_layer_id": above_layer_id,
        "ext_wall_length_m": ext_wall_length_m,
        "plinth_length_m": plinth_length_m,
    }


@app.get("/api/settings/building")
def get_building_settings():
    conn = get_db()
    _ensure_building_floors_column(conn)
    row = conn.execute("SELECT * FROM building_settings WHERE id = 1").fetchone()
    conn.close()
    res = dict(row) if row else {}
    try:
        floors_val = int(res.get("heated_floors")) if res.get("heated_floors") is not None else 1
    except (TypeError, ValueError):
        floors_val = 1
    res["heated_floors"] = max(1, floors_val)
    return res

@app.post("/api/settings/building")
def save_building_settings(data: BuildingSettingsModel):
    heated_floors = max(1, int(data.heated_floors)) if data.heated_floors is not None else 1
    conn = get_db()
    _ensure_building_floors_column(conn)
    conn.execute(
        "UPDATE building_settings SET address = ?, total_area_m2 = ?, ceiling_height_m = ?, heated_floors = ? WHERE id = 1",
        (data.address, data.total_area_m2, data.ceiling_height_m, heated_floors),
    )
    conn.commit()
    conn.close()
    return {"status": "ok"}

@app.post("/api/settings/envelope")
def save_building_envelope(data: BuildingEnvelopeModel):
    conn = get_db()
    conn.execute(
        """
        UPDATE building_settings SET
            wall_material = ?, wall_thickness_cm = ?,
            facade_insulation_type = ?, facade_insulation_cm = ?,
            slab_type = ?, slab_insulation_type = ?, slab_insulation_cm = ?,
            plinth_insulation_cm = ?, floor_insulation_cm = ?
        WHERE id = 1
        """,
        (
            data.wall_material, data.wall_thickness_cm,
            data.facade_insulation_type, data.facade_insulation_cm,
            data.slab_type, data.slab_insulation_type, data.slab_insulation_cm,
            data.plinth_insulation_cm, data.floor_insulation_cm
        ),
    )
    conn.commit()
    conn.close()
    return {"status": "ok"}

# --- Szint-rétegzés (Födémek & Padlók katalógus) ---
@app.get("/api/settings/slab-layers")
def get_slab_layers():
    conn = get_db()
    ensure_building_structure_schema(conn)
    rows = []
    for r in conn.execute("SELECT * FROM slab_layers ORDER BY id").fetchall():
        d = dict(r)
        specs = compute_slab_layer_thermal_specs(d)
        d["estimated_u"] = specs["u_value"]
        d["u_source"] = specs["u_source"]
        d["r_total"] = specs["r_total"]
        d["thermal_cap_kj_m2k"] = specs["thermal_cap_kj_m2k"]
        rows.append(d)
    conn.close()
    return rows

@app.post("/api/settings/slab-layers")
def add_slab_layer(sl: SlabLayerCreateModel, request: Request):
    norm = _normalize_slab_layer_payload(sl, lang=get_request_lang(request))
    conn = get_db()
    ensure_building_structure_schema(conn)
    cur = conn.execute(
        """INSERT INTO slab_layers
           (name, role, structure_material, structure_cm,
            insulation_type, insulation_cm, screed_cm, custom_u_value, note)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            norm["name"], norm["role"], norm["structure_material"], norm["structure_cm"],
            norm["insulation_type"], norm["insulation_cm"], norm["screed_cm"],
            norm["custom_u_value"], norm["note"],
        ),
    )
    conn.commit()
    new_id = cur.lastrowid
    conn.close()
    return {"id": new_id, "status": "ok"}

@app.delete("/api/settings/slab-layers/{layer_id}")
def delete_slab_layer(layer_id: int):
    conn = get_db()
    ensure_building_structure_schema(conn)
    conn.execute("UPDATE rooms SET below_layer_id = NULL WHERE below_layer_id = ?", (layer_id,))
    conn.execute("UPDATE rooms SET above_layer_id = NULL WHERE above_layer_id = ?", (layer_id,))
    conn.execute("DELETE FROM slab_layers WHERE id = ?", (layer_id,))
    conn.commit()
    conn.close()
    return {"status": "ok"}

# --- Nyílászáró típusok ---
@app.get("/api/settings/window-types")
def get_window_types():
    conn = get_db()
    ensure_opening_schema(conn)
    rows = []
    for r in conn.execute("SELECT * FROM window_types ORDER BY id").fetchall():
        d = dict(r)
        specs = compute_opening_thermal_specs(d)
        d["estimated_u"] = specs["u_w"]
        d["calc_glass_area_m2"] = specs["glass_area_m2"]
        d["has_glass"] = specs["has_glass"]
        rows.append(d)
    conn.close()
    return rows

@app.post("/api/settings/window-types")
def add_window_type(wt: WindowTypeCreateModel, request: Request):
    lang = get_request_lang(request)
    if not wt.name.strip():
        raise HTTPException(status_code=400, detail=translate("be.app.err.opening_name", lang))

    op_type = (wt.opening_type or "window").strip().lower()
    if op_type in ("garage", "garazsajto", "garázsajtó"):
        op_type = "garage_door"

    w_cm = float(wt.width_cm or 0)
    h_cm = float(wt.height_cm or 0)
    area_m2 = float(wt.area_m2 or 0)
    if area_m2 <= 0 and w_cm > 0 and h_cm > 0:
        area_m2 = round((w_cm / 100.0) * (h_cm / 100.0), 3)

    frame_mat = (wt.frame_material or ("wood" if op_type == "garage_door" else "pvc")).strip()
    garage_door_type = (wt.garage_door_type or "").strip() if op_type == "garage_door" else ""

    raw_layers = wt.glazing_layers
    gas_lowe = (wt.gas_lowe or "").strip()
    if raw_layers is None:
        glazing_layers = 0 if op_type == "garage_door" else 2
    else:
        glazing_layers = max(0, int(raw_layers))

    if glazing_layers == 0 or gas_lowe.lower() in ("none", "nincs", "no_glass", "solid"):
        glazing_layers = 0
        gas_lowe = "none"
        gw_cm = 0.0
        gh_cm = 0.0
        g_area_m2 = 0.0
    else:
        if not gas_lowe:
            gas_lowe = "argon_lowe"
        gw_cm = max(0.0, float(wt.glass_width_cm or 0))
        gh_cm = max(0.0, float(wt.glass_height_cm or 0))
        g_area_m2 = max(0.0, float(wt.glass_area_m2 or 0))
        if g_area_m2 <= 0 and gw_cm > 0 and gh_cm > 0:
            g_area_m2 = round((gw_cm / 100.0) * (gh_cm / 100.0), 3)

    conn = get_db()
    ensure_opening_schema(conn)
    cur = conn.execute(
        """INSERT INTO window_types
           (name, opening_type, frame_material, glazing_layers, gas_lowe,
            width_cm, height_cm, area_m2,
            glass_width_cm, glass_height_cm, glass_area_m2, garage_door_type)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            wt.name.strip(), op_type, frame_mat, glazing_layers, gas_lowe,
            w_cm, h_cm, area_m2,
            gw_cm, gh_cm, g_area_m2, garage_door_type,
        ),
    )
    conn.commit()
    new_id = cur.lastrowid
    conn.close()
    return {"id": new_id, "status": "ok"}

@app.delete("/api/settings/window-types/{wt_id}")
def delete_window_type(wt_id: int):
    conn = get_db()
    conn.execute("DELETE FROM window_types WHERE id = ?", (wt_id,))
    recalc_total_window_area(conn)
    conn.commit()
    conn.close()
    return {"status": "ok"}

# --- HŐLEADÓK ---
@app.get("/api/settings/heat-emitters")
def get_heat_emitters():
    conn = get_db()
    rows = [dict(r) for r in conn.execute("SELECT * FROM heat_emitters ORDER BY id").fetchall()]
    conn.close()
    return rows

@app.post("/api/settings/heat-emitters")
def add_heat_emitter(em: HeatEmitterCreateModel, request: Request):
    lang = get_request_lang(request)
    if not em.name.strip():
        raise HTTPException(status_code=400, detail=translate("be.app.err.emitter_name", lang))
    conn = get_db()
    cur = conn.execute(
        """INSERT INTO heat_emitters (name, category, size_text, sub_type, material, power_kw)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (em.name.strip(), em.category, em.size_text, em.sub_type, em.material, em.power_kw),
    )
    conn.commit()
    new_id = cur.lastrowid
    conn.close()
    return {"id": new_id, "status": "ok"}

@app.delete("/api/settings/heat-emitters/{em_id}")
def delete_heat_emitter(em_id: int):
    conn = get_db()
    conn.execute("DELETE FROM heat_emitters WHERE id = ?", (em_id,))
    conn.commit()
    conn.close()
    return {"status": "ok"}

# --- HŐTERMELŐK ---
@app.get("/api/settings/heat-generators")
def get_heat_generators():
    conn = get_db()
    rows = [dict(r) for r in conn.execute("SELECT * FROM heat_generators ORDER BY id").fetchall()]
    conn.close()
    return rows

@app.post("/api/settings/heat-generators")
def add_heat_generator(gen: HeatGeneratorCreateModel, request: Request):
    lang = get_request_lang(request)
    if not gen.name.strip():
        raise HTTPException(status_code=400, detail=translate("be.app.err.generator_name", lang))
    conn = get_db()
    cur = conn.execute(
        """INSERT INTO heat_generators (name, category, scope, size_text, sub_type, power_kw, scop, efficiency_pct)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (gen.name.strip(), gen.category, gen.scope, gen.size_text, gen.sub_type,
         gen.power_kw, gen.scop, gen.efficiency_pct),
    )
    conn.commit()
    new_id = cur.lastrowid
    conn.close()
    return {"id": new_id, "status": "ok"}

@app.delete("/api/settings/heat-generators/{gen_id}")
def delete_heat_generator(gen_id: int):
    conn = get_db()
    conn.execute("DELETE FROM heat_generators WHERE id = ?", (gen_id,))
    conn.commit()
    conn.close()
    return {"status": "ok"}

# --- EGYÉB HVAC KOMPONENSEK (Puffer, Osztó-gyűjtő, Hőcserélő, Szivattyúk...) ---
@app.get("/api/settings/hvac-components")
def get_hvac_components():
    conn = get_db()
    rows = []
    for r in conn.execute("SELECT * FROM hvac_components ORDER BY id").fetchall():
        d = dict(r)
        try:
            d["circuits"] = json.loads(d.get("circuits_json") or "[]")
        except Exception:
            d["circuits"] = []
        rows.append(d)
    conn.close()
    return rows

@app.post("/api/settings/hvac-components")
def add_hvac_component(comp: HvacComponentCreateModel, request: Request):
    lang = get_request_lang(request)
    if not comp.name.strip():
        raise HTTPException(status_code=400, detail=translate("be.app.err.hvac_name", lang))
    circuits_str = json.dumps(comp.circuits or [], ensure_ascii=False)
    conn = get_db()
    cur = conn.execute(
        """INSERT INTO hvac_components
           (name, category, volume_l, power_kw, power_w, circuits_count, flow_rate_lpm, circuits_json, attached_to, specs_text)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            comp.name.strip(), comp.category, comp.volume_l, comp.power_kw, comp.power_w,
            comp.circuits_count, comp.flow_rate_lpm, circuits_str, comp.attached_to, comp.specs_text
        ),
    )
    conn.commit()
    new_id = cur.lastrowid
    conn.close()
    return {"id": new_id, "status": "ok"}

@app.delete("/api/settings/hvac-components/{comp_id}")
def delete_hvac_component(comp_id: int):
    conn = get_db()
    conn.execute("DELETE FROM hvac_components WHERE id = ?", (comp_id,))
    conn.commit()
    conn.close()
    return {"status": "ok"}

# --- Napenergia ---
@app.get("/api/settings/solar")
def get_solar_settings():
    conn = get_db()
    row = conn.execute("SELECT * FROM solar_settings WHERE id = 1").fetchone()
    conn.close()
    return dict(row)

@app.post("/api/settings/solar")
def save_solar_settings(data: SolarSettingsModel):
    conn = get_db()
    conn.execute(
        """
        UPDATE solar_settings SET
            pv_kwp = ?, pv_tilt_deg = ?, pv_strings = ?,
            inverter_kw = ?, inverter_phases = ?, inverter_type = ?,
            battery_kwh = ?, battery_voltage_type = ?,
            battery_soc_min = ?, battery_soh = ?
        WHERE id = 1
        """,
        (
            data.pv_kwp, data.pv_tilt_deg, data.pv_strings,
            data.inverter_kw, data.inverter_phases, data.inverter_type,
            data.battery_kwh, data.battery_voltage_type,
            data.battery_soc_min, data.battery_soh
        ),
    )
    conn.commit()
    conn.close()
    return {"status": "ok"}

# --- Helyiségek ---
@app.get("/api/settings/rooms")
def get_rooms_full():
    conn = get_db()
    ensure_opening_schema(conn)
    ensure_building_structure_schema(conn)
    rooms = [dict(r) for r in conn.execute("SELECT * FROM rooms ORDER BY id").fetchall()]
    slab_layers_by_id = {}
    for sl in conn.execute("SELECT * FROM slab_layers").fetchall():
        d = dict(sl)
        d["estimated_u"] = compute_slab_layer_thermal_specs(d)["u_value"]
        slab_layers_by_id[int(d["id"])] = d

    wt_by_id = {
        int(w["id"]): dict(w)
        for w in conn.execute("SELECT * FROM window_types").fetchall()
    }
    raw_openings = [dict(o) for o in conn.execute("""
        SELECT ro.id, ro.room_id, ro.window_type_id, ro.quantity, ro.note,
               ro.secondary_window_type_id, ro.air_gap_mode,
               wt.name AS wt_name, wt.opening_type, wt.frame_material,
               wt.glazing_layers, wt.gas_lowe, wt.width_cm, wt.height_cm, wt.area_m2,
               wt.glass_width_cm, wt.glass_height_cm, wt.glass_area_m2, wt.garage_door_type,
               wt2.name AS secondary_wt_name, wt2.opening_type AS secondary_opening_type
        FROM room_openings ro
        JOIN window_types wt ON ro.window_type_id = wt.id
        LEFT JOIN window_types wt2 ON ro.secondary_window_type_id = wt2.id
        ORDER BY ro.id
    """).fetchall()]

    openings = []
    for o in raw_openings:
        p_wt = wt_by_id.get(int(o["window_type_id"]), o)
        sec_id = o.get("secondary_window_type_id")
        s_wt = wt_by_id.get(int(sec_id)) if sec_id is not None else None
        specs = compute_effective_opening_specs(
            p_wt,
            secondary_wt=s_wt,
            air_gap_mode=o.get("air_gap_mode") or "closed",
        )
        o["effective_u"] = specs["u_w"]
        o["is_double"] = bool(s_wt)
        openings.append(o)

    emitters = [dict(e) for e in conn.execute("""
        SELECT re.id, re.room_id, re.emitter_id, re.quantity, re.note,
               he.name AS em_name, he.category, he.size_text, he.sub_type,
               he.material, he.power_kw
        FROM room_emitters re
        JOIN heat_emitters he ON re.emitter_id = he.id
        ORDER BY re.id
    """).fetchall()]
    generators = [dict(g) for g in conn.execute("""
        SELECT rg.id, rg.room_id, rg.generator_id, rg.quantity, rg.note,
               hg.name AS gen_name, hg.category, hg.size_text, hg.sub_type,
               hg.power_kw, hg.scop, hg.efficiency_pct
        FROM room_generators rg
        JOIN heat_generators hg ON rg.generator_id = hg.id
        ORDER BY rg.id
    """).fetchall()]
    conn.close()

    for room in rooms:
        room["floor_level"] = int(room.get("floor_level") or 0)
        room["is_heated"] = 0 if room.get("is_heated", 1) in (0, False, "0") else 1
        room["below_boundary"] = str(room.get("below_boundary") or "auto")
        room["above_boundary"] = str(room.get("above_boundary") or "auto")

        b_lid = room.get("below_layer_id")
        b_layer = slab_layers_by_id.get(int(b_lid)) if b_lid is not None else None
        room["below_layer_name"] = b_layer["name"] if b_layer else None
        room["below_layer_u"] = b_layer["estimated_u"] if b_layer else None

        a_lid = room.get("above_layer_id")
        a_layer = slab_layers_by_id.get(int(a_lid)) if a_lid is not None else None
        room["above_layer_name"] = a_layer["name"] if a_layer else None
        room["above_layer_u"] = a_layer["estimated_u"] if a_layer else None

        room["openings"] = [o for o in openings if o["room_id"] == room["id"]]
        room["emitters"] = [e for e in emitters if e["room_id"] == room["id"]]
        room["generators"] = [g for g in generators if g["room_id"] == room["id"]]
    return rooms

@app.post("/api/settings/rooms")
def add_room(room: RoomCreateModel, request: Request):
    lang = get_request_lang(request)
    if not room.name.strip():
        raise HTTPException(status_code=400, detail=translate("be.app.err.room_name", lang))
    conn = get_db()
    try:
        ensure_building_structure_schema(conn)
        st = _normalize_room_structure_fields(conn, room, lang=lang)
        cur = conn.execute(
            """INSERT INTO rooms
               (name, area_m2, floor_level, is_heated, ceiling_height_m,
                below_boundary, below_layer_id, above_boundary, above_layer_id,
                ext_wall_length_m, plinth_length_m)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                room.name.strip(),
                max(0.0, float(room.area_m2 or 0.0)),
                st["floor_level"],
                st["is_heated"],
                st["ceiling_height_m"],
                st["below_boundary"],
                st["below_layer_id"],
                st["above_boundary"],
                st["above_layer_id"],
                st["ext_wall_length_m"],
                st["plinth_length_m"],
            ),
        )
        conn.commit()
        new_id = cur.lastrowid
        return {"id": new_id, "status": "ok"}
    finally:
        conn.close()

@app.put("/api/settings/rooms/{room_id}")
def update_room_structure(room_id: int, room: RoomUpdateModel, request: Request):
    lang = get_request_lang(request)
    conn = get_db()
    try:
        ensure_building_structure_schema(conn)
        existing = conn.execute("SELECT * FROM rooms WHERE id = ?", (room_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail=translate("be.app.err.room_not_found", lang))
        ex = dict(existing)

        new_name = room.name.strip() if (room.name is not None and room.name.strip()) else ex["name"]
        new_area = max(0.0, float(room.area_m2)) if room.area_m2 is not None else float(ex.get("area_m2") or 0.0)
        st = _normalize_room_structure_fields(conn, room, lang=lang)

        conn.execute(
            """UPDATE rooms SET
                name = ?, area_m2 = ?, floor_level = ?, is_heated = ?,
                ceiling_height_m = ?, below_boundary = ?, below_layer_id = ?,
                above_boundary = ?, above_layer_id = ?,
                ext_wall_length_m = ?, plinth_length_m = ?
               WHERE id = ?""",
            (
                new_name,
                new_area,
                st["floor_level"],
                st["is_heated"],
                st["ceiling_height_m"],
                st["below_boundary"],
                st["below_layer_id"],
                st["above_boundary"],
                st["above_layer_id"],
                st["ext_wall_length_m"],
                st["plinth_length_m"],
                room_id,
            ),
        )
        conn.commit()
        return {"status": "ok"}
    finally:
        conn.close()

@app.delete("/api/settings/rooms/{room_id}")
def delete_room(room_id: int):
    conn = get_db()
    conn.execute("DELETE FROM rooms WHERE id = ?", (room_id,))
    recalc_total_window_area(conn)
    conn.commit()
    conn.close()
    return {"status": "ok"}

@app.post("/api/settings/openings")
def assign_room_opening(op: RoomOpeningAssignModel, request: Request):
    lang = get_request_lang(request)
    conn = get_db()
    ensure_opening_schema(conn)
    wt = conn.execute("SELECT opening_type FROM window_types WHERE id = ?", (op.window_type_id,)).fetchone()
    if not wt:
        conn.close()
        raise HTTPException(status_code=404, detail=translate("be.app.err.opening_type_not_found", lang))

    sec_id = op.secondary_window_type_id
    if sec_id is not None and int(sec_id) > 0:
        sec_wt = conn.execute("SELECT id FROM window_types WHERE id = ?", (int(sec_id),)).fetchone()
        if not sec_wt:
            conn.close()
            raise HTTPException(status_code=404, detail=translate("be.app.err.sec_opening_not_found", lang))
        sec_id = int(sec_id)
    else:
        sec_id = None

    air_gap_mode = (op.air_gap_mode or "closed").strip().lower()
    if air_gap_mode not in ("closed", "slightly_ventilated"):
        air_gap_mode = "closed"

    cur = conn.execute(
        """INSERT INTO room_openings
           (room_id, window_type_id, quantity, note, opening_type, secondary_window_type_id, air_gap_mode)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (op.room_id, op.window_type_id, max(1, op.quantity), op.note or "", wt["opening_type"], sec_id, air_gap_mode),
    )
    recalc_total_window_area(conn)
    conn.commit()
    new_id = cur.lastrowid
    conn.close()
    return {"id": new_id, "status": "ok"}

@app.delete("/api/settings/openings/{opening_id}")
def delete_opening(opening_id: int):
    conn = get_db()
    conn.execute("DELETE FROM room_openings WHERE id = ?", (opening_id,))
    recalc_total_window_area(conn)
    conn.commit()
    conn.close()
    return {"status": "ok"}

@app.post("/api/settings/room-emitters")
def assign_room_emitter(em: RoomEmitterAssignModel):
    conn = get_db()
    cur = conn.execute(
        "INSERT INTO room_emitters (room_id, emitter_id, quantity, note) VALUES (?, ?, ?, ?)",
        (em.room_id, em.emitter_id, max(1, em.quantity), em.note),
    )
    conn.commit()
    new_id = cur.lastrowid
    conn.close()
    return {"id": new_id, "status": "ok"}

@app.delete("/api/settings/room-emitters/{re_id}")
def delete_room_emitter(re_id: int):
    conn = get_db()
    conn.execute("DELETE FROM room_emitters WHERE id = ?", (re_id,))
    conn.commit()
    conn.close()
    return {"status": "ok"}

@app.post("/api/settings/room-generators")
def assign_room_generator(gen: RoomGeneratorAssignModel):
    conn = get_db()
    cur = conn.execute(
        "INSERT INTO room_generators (room_id, generator_id, quantity, note) VALUES (?, ?, ?, ?)",
        (gen.room_id, gen.generator_id, max(1, gen.quantity), gen.note),
    )
    conn.commit()
    new_id = cur.lastrowid
    conn.close()
    return {"id": new_id, "status": "ok"}

@app.delete("/api/settings/room-generators/{rg_id}")
def delete_room_generator(rg_id: int):
    conn = get_db()
    conn.execute("DELETE FROM room_generators WHERE id = ?", (rg_id,))
    conn.commit()
    conn.close()
    return {"status": "ok"}

# --- SYSTEM SETTINGS API-K ---
@app.get("/api/system/db-info")
def get_db_info(request: Request):
    conn = get_db()
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()]
    stats = []
    for t in tables:
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", str(t)):
            continue
        cnt = conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
        stats.append({"table": t, "rows": cnt})
    conn.close()

    size_kb = round(os.path.getsize(DB_PATH) / 1024, 1) if os.path.exists(DB_PATH) else 0
    os.makedirs(BACKUP_DIR, exist_ok=True)
    all_backups = sorted(
        (b for b in os.listdir(BACKUP_DIR) if os.path.isfile(os.path.join(BACKUP_DIR, b))),
        reverse=True,
    )
    cfg = load_security_settings()
    authed = is_request_authenticated(request, cfg)
    visible_backups = all_backups if authed else []
    rel_db_name = f"data/{os.path.basename(DB_PATH)}"
    return {
        "db_path": rel_db_name,
        "size_kb": size_kb,
        "tables": stats,
        "backups": visible_backups,
        "backups_count": len(all_backups),
    }

@app.post("/api/system/db-sync")
def force_db_sync(request: Request):
    lang = get_request_lang(request)
    require_authenticated_admin(request, translate("be.app.action.db_sync", lang))
    try:
        sync_database(DB_PATH, SCHEMA_PATH)
        conn = get_db()
        try:
            ensure_opening_schema(conn)
            ensure_building_structure_schema(conn)
            entity_grouping_routes.ensure_entity_grouping_schema(conn)
            roi_routes.ensure_roi_tables(conn)
            energy_costs_routes.ensure_energy_cost_tables(conn)
            ensure_security_table(conn)
            ensure_mqtt_publish_table(conn)
            from core_engine.ha_processor import ensure_telemetry_tables
            ensure_telemetry_tables(conn)
        finally:
            conn.close()
        return {"status": "ok", "message": translate("be.app.schema_synced", lang)}
    except Exception as e:
        sys_logger.error(f"Kézi DB szinkronizációs hiba: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

def _perform_db_backup() -> str:
    os.makedirs(BACKUP_DIR, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_file = os.path.join(BACKUP_DIR, f"energy_analytics_{ts}.db")
    src = sqlite3.connect(DB_PATH)
    dst = sqlite3.connect(backup_file)
    with dst:
        src.backup(dst)
    dst.close()
    src.close()
    return os.path.basename(backup_file)


@app.post("/api/system/db-backup")
def create_db_backup(request: Request):
    lang = get_request_lang(request)
    require_authenticated_admin(request, translate("be.app.action.db_backup", lang))
    try:
        fname = _perform_db_backup()
        return {"status": "ok", "file": fname}
    except Exception as e:
        sys_logger.error(f"Adatbázis mentési (backup) hiba: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/system/db-vacuum")
def vacuum_db(request: Request):
    lang = get_request_lang(request)
    require_authenticated_admin(request, translate("be.app.action.db_vacuum", lang))
    try:
        conn = get_db()
        conn.execute("VACUUM;")
        conn.close()
        return {"status": "ok"}
    except Exception as e:
        sys_logger.error(f"SQLite VACUUM hiba: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/system/db-reset")
def reset_db(request: Request):
    lang = get_request_lang(request)
    require_authenticated_admin(request, translate("be.app.action.db_reset", lang))
    try:
        _perform_db_backup()
        for suffix in ["", "-wal", "-shm"]:
            p = DB_PATH + suffix
            if os.path.exists(p):
                os.remove(p)
        sync_database(DB_PATH, SCHEMA_PATH)
        conn_r = get_db()
        try:
            ensure_security_table(conn_r)
            ensure_mqtt_publish_table(conn_r)
        finally:
            conn_r.close()
        sys_logger.warning("Az adatbázis teljes visszaállítása (reset) megtörtént a felhasználó által.")
        return {"status": "ok"}
    except Exception as e:
        sys_logger.critical(f"Adatbázis reset hiba: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/system/terminal")
def run_terminal_command(cmd: TerminalCommandModel, request: Request):
    lang = get_request_lang(request)
    cfg = require_authenticated_admin(request, translate("be.app.action.terminal", lang))
    term_st = get_terminal_access_state(request=request, cfg=cfg)
    if not term_st["enabled"]:
        mins = max(1, int(term_st.get("timeout_sec", 600)) // 60)
        raise HTTPException(
            status_code=403,
            detail=translate("be.app.term.locked", lang, mins=mins),
        )
    rem_sec = touch_terminal_activity(request, cfg)
    command = cmd.command.strip()
    if not command:
        return {"returncode": 0, "stdout": "", "stderr": "", "terminal_remaining_sec": rem_sec}
    try:
        args = shlex.split(command)
    except ValueError as exc:
        return {"returncode": -1, "stdout": "", "stderr": translate("be.app.term.syntax_err", lang, err=exc), "terminal_remaining_sec": rem_sec}
    if not args:
        return {"returncode": 0, "stdout": "", "stderr": "", "terminal_remaining_sec": rem_sec}
    try:
        sys_logger.warning(f"Terminál parancs futtatása (shell=False): {args}")
        proc = subprocess.run(
            args, shell=False, cwd=BASE_DIR, capture_output=True, text=True,
            timeout=30, encoding="utf-8", errors="replace"
        )
        if proc.returncode != 0:
            sys_logger.warning(f"Terminál parancs hibakóddal ({proc.returncode}) tért vissza: '{command}' -> {proc.stderr.strip()}")
        rem_sec = touch_terminal_activity(request, cfg)
        return {
            "returncode": proc.returncode,
            "stdout": proc.stdout,
            "stderr": proc.stderr,
            "terminal_remaining_sec": rem_sec,
        }
    except FileNotFoundError:
        return {
            "returncode": 127,
            "stdout": "",
            "stderr": translate("be.app.term.not_found", lang, cmd=args[0]),
            "terminal_remaining_sec": rem_sec,
        }
    except subprocess.TimeoutExpired:
        sys_logger.error(f"Terminál parancs időtúllépés (30 mp): {command}")
        return {"returncode": -1, "stdout": "", "stderr": translate("be.app.term.timeout", lang), "terminal_remaining_sec": rem_sec}
    except Exception as e:
        sys_logger.error(f"Terminál futtatási hiba: {e}", exc_info=True)
        return {"returncode": -1, "stdout": "", "stderr": str(e), "terminal_remaining_sec": rem_sec}

@app.get("/api/system/logs")
def get_system_logs(lines: int = 200):
    if not os.path.exists(LOG_PATH):
        return {"content": "", "size_kb": 0}
    lines = max(1, min(int(lines), 5000))
    with open(LOG_PATH, "r", encoding="utf-8", errors="replace") as f:
        tail = "".join(deque(f, maxlen=lines))
    size_kb = round(os.path.getsize(LOG_PATH) / 1024, 1)
    return {"content": tail, "size_kb": size_kb}

@app.delete("/api/system/logs")
def clear_system_logs():
    if os.path.exists(LOG_PATH):
        with open(LOG_PATH, "w", encoding="utf-8") as f:
            f.write("")
    return {"status": "ok"}

@app.post("/api/system/logs/test")
def write_test_log(item: TestLogModel):
    lvl = item.level.upper()
    if lvl == "CRITICAL":
        sys_logger.critical(item.message)
    elif lvl == "WARNING":
        sys_logger.warning(item.message)
    elif lvl == "INFO":
        sys_logger.info(item.message)
    else:
        sys_logger.error(item.message)
    return {"status": "ok"}

@app.api_route("/favicon.ico", methods=["GET", "HEAD"], include_in_schema=False)
def favicon():
    return FileResponse(os.path.join(STATIC_DIR, "favicon.ico"))

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
