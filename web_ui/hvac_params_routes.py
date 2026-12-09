from typing import Any, Dict, List
from fastapi import APIRouter, Request
from pydantic import BaseModel
from core_engine.param_calibrator import (
    _calibrate_buffer_and_hydraulics,
    _calibrate_windows,
    ensure_calibration_tables,
    get_db,
    resolve_operational_thresholds,
    run_full_calibration,
)
from web_ui.i18n import get_request_lang, translate

router = APIRouter(prefix="/api/settings", tags=["HVAC Math Params"])


class HvacOperationalThresholdsModel(BaseModel):
    buffer_pump_start_temp: float = 34.0
    min_usable_return_temp: float = 29.0
    buffer_max_temp: float = 80.0
    min_useful_dt_k: float = 3.0
    heating_circuit_flow_lpm: float = 6.0
    active_circuits_count: int = 1
    primary_flow_lpm: float = 12.0
    boiler_nominal_kw: float = 12.0
    boiler_efficiency_pct: float = 78.0
    pump_threshold_mode: str = "static"
    pump_threshold_entity_id: str = ""
    return_threshold_mode: str = "static"
    return_threshold_entity_id: str = ""
    boiler_threshold_mode: str = "static"
    boiler_threshold_entity_id: str = ""


def _collect_climate_candidates(conn, lang: str = "hu") -> List[Dict[str, str]]:
    candidates: List[Dict[str, str]] = []
    seen = set()

    def add_item(eid: str, fname: str = "", grp: str = "") -> None:
        clean_id = (eid or "").strip()
        if not clean_id or clean_id in seen:
            return
        seen.add(clean_id)
        label_parts = [clean_id]
        if fname and fname.strip() and fname.strip() != clean_id:
            label_parts.append(fname.strip())
        if grp and grp.strip():
            label_parts.append(f"[{grp.strip()}]")
        candidates.append({
            "entity_id": clean_id,
            "label": " — ".join(label_parts),
        })

    try:
        rows = conn.execute(
            "SELECT entity_id, friendly_name, group_name, role FROM monitored_entities ORDER BY entity_id"
        ).fetchall()
        for r in rows:
            eid = str(r["entity_id"] or "")
            role = str(r["role"] or "")
            if eid.startswith("climate.") or "thermostat" in role:
                add_item(eid, str(r["friendly_name"] or ""), str(r["group_name"] or ""))
    except Exception:
        pass

    for key in ("pump_threshold_entity_id", "return_threshold_entity_id", "boiler_threshold_entity_id"):
        try:
            p_row = conn.execute(f"SELECT {key} FROM hvac_math_params WHERE id = 1").fetchone()
            if p_row and p_row[key]:
                add_item(str(p_row[key]), translate("be.hvac.saved_thermostat", lang))
        except Exception:
            pass

    return candidates


@router.get("/hvac-math-params")
def get_hvac_math_params(request: Request) -> Dict[str, Any]:
    lang = get_request_lang(request)
    conn = get_db()
    try:
        ensure_calibration_tables(conn)
        cal_row = dict(conn.execute("SELECT * FROM calibrated_system_params WHERE id = 1").fetchone())
    finally:
        conn.close()

    if not cal_row.get("updated_at") or (cal_row.get("h_total_wk") or 0.0) <= 0.0:
        run_full_calibration(include_ha_history=False)

    conn = get_db()
    try:
        params_row = dict(conn.execute("SELECT * FROM hvac_math_params WHERE id = 1").fetchone())
        cal_row = dict(conn.execute("SELECT * FROM calibrated_system_params WHERE id = 1").fetchone())
        rooms = [dict(r) for r in conn.execute("SELECT * FROM calibrated_room_params ORDER BY room_id").fetchall()]
        hyd_live = _calibrate_buffer_and_hydraulics(conn, include_ha_history=False)
        win_live = _calibrate_windows(conn)
        resolved = resolve_operational_thresholds(conn)
        climate_entities = _collect_climate_candidates(conn, lang=lang)

        cal_row["manifold_loops"] = hyd_live.get("manifold_loops", [])
        return {
            "thresholds": params_row,
            "resolved_thresholds": resolved,
            "climate_entities": climate_entities,
            "calibrated": cal_row,
            "rooms": rooms,
            "openings": win_live.get("openings", []),
        }
    finally:
        conn.close()


@router.post("/hvac-math-params")
def save_hvac_math_params(payload: HvacOperationalThresholdsModel) -> Dict[str, Any]:
    pump_mode = payload.pump_threshold_mode if payload.pump_threshold_mode in ("static", "thermostat") else "static"
    ret_mode = payload.return_threshold_mode if payload.return_threshold_mode in ("static", "thermostat") else "static"
    boil_mode = payload.boiler_threshold_mode if payload.boiler_threshold_mode in ("static", "thermostat") else "static"

    conn = get_db()
    try:
        ensure_calibration_tables(conn)
        conn.execute(
            """
            UPDATE hvac_math_params SET
                buffer_pump_start_temp = ?,
                min_usable_return_temp = ?,
                buffer_max_temp = ?,
                min_useful_dt_k = ?,
                heating_circuit_flow_lpm = ?,
                active_circuits_count = ?,
                primary_flow_lpm = ?,
                boiler_nominal_kw = ?,
                boiler_efficiency_pct = ?,
                pump_threshold_mode = ?,
                pump_threshold_entity_id = ?,
                return_threshold_mode = ?,
                return_threshold_entity_id = ?,
                boiler_threshold_mode = ?,
                boiler_threshold_entity_id = ?
            WHERE id = 1
            """,
            (
                payload.buffer_pump_start_temp,
                payload.min_usable_return_temp,
                payload.buffer_max_temp,
                payload.min_useful_dt_k,
                payload.heating_circuit_flow_lpm,
                max(1, payload.active_circuits_count),
                payload.primary_flow_lpm,
                payload.boiler_nominal_kw,
                payload.boiler_efficiency_pct,
                pump_mode,
                (payload.pump_threshold_entity_id or "").strip(),
                ret_mode,
                (payload.return_threshold_entity_id or "").strip(),
                boil_mode,
                (payload.boiler_threshold_entity_id or "").strip(),
            ),
        )
        conn.commit()
    finally:
        conn.close()

    cal_result = run_full_calibration(include_ha_history=False)
    return {"status": "ok", "calibration": cal_result}


@router.post("/hvac-math-params/recalibrate")
def recalibrate_system_params() -> Dict[str, Any]:
    return run_full_calibration(include_ha_history=True)