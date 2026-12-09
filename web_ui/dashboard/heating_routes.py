from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from core_engine.ha_processor import get_telemetry_history, process_live_telemetry
from core_engine.heating_physics import (
    DEFAULT_AC_CALC_MODE,
    DEFAULT_AC_SCOP,
    DEFAULT_BASE_LOAD_MODE,
    DEFAULT_FANCOIL_SPEED,
    DEFAULT_FANCOIL_SPEED1_W,
    DEFAULT_FANCOIL_SPEED2_W,
    DEFAULT_FANCOIL_SPEED3_W,
    DEFAULT_MODULATION_RATIO,
    VALID_AC_CALC_MODES,
    compute_auto_house_base_load,
    compute_interlock_labels,
    ensure_hvac_power_tables,
    get_ac_unit_specs_map,
    get_electric_heater_specs_map,
    get_emitter_manifold_map,
    get_fancoil_fan_specs_map,
    get_hvac_estimation_settings,
    save_ac_unit_spec,
    save_electric_heater_spec,
    save_emitter_manifold_link,
    save_fancoil_fan_spec,
    save_hvac_estimation_settings,
)
from core_engine.param_calibrator import (
    _calibrate_buffer_and_hydraulics,
    ensure_calibration_tables,
    get_db,
    resolve_operational_thresholds,
)
from web_ui.dashboard.common import _fetch_ha_states_map, safe_float
from web_ui.i18n import get_request_lang, translate

router = APIRouter()


class HvacEstimationPayload(BaseModel):
    default_ac_scop: float = Field(DEFAULT_AC_SCOP, ge=1.2, le=7.0)
    modulation_ratio: float = Field(DEFAULT_MODULATION_RATIO, ge=0.10, le=1.0)
    electric_duty_ratio: float = Field(1.0, ge=0.10, le=1.0)
    use_house_load_cap: bool = True
    house_base_load_w: float = Field(150.0, ge=0.0, le=5000.0)
    base_load_mode: str = Field(DEFAULT_BASE_LOAD_MODE)


class FancoilFanSpecPayload(BaseModel):
    speed1_w: float = Field(DEFAULT_FANCOIL_SPEED1_W, ge=0.0, le=1000.0)
    speed2_w: float = Field(DEFAULT_FANCOIL_SPEED2_W, ge=0.0, le=1000.0)
    speed3_w: float = Field(DEFAULT_FANCOIL_SPEED3_W, ge=0.0, le=1000.0)
    default_speed: int = Field(DEFAULT_FANCOIL_SPEED, ge=1, le=3)


class AcUnitPowerSpecPayload(BaseModel):
    calc_mode: str = Field(DEFAULT_AC_CALC_MODE)
    scop: float = Field(DEFAULT_AC_SCOP, ge=1.2, le=7.0)
    load_ratio: float = Field(DEFAULT_MODULATION_RATIO, ge=0.10, le=1.0)


class ElectricHeaterPowerSpecPayload(BaseModel):
    manual_w: float = Field(0.0, ge=0.0, le=20000.0)
    level1_w: float = Field(0.0, ge=0.0, le=20000.0)
    level2_w: float = Field(0.0, ge=0.0, le=20000.0)
    level3_w: float = Field(0.0, ge=0.0, le=20000.0)
    level_entity_id: str = Field("")


class EmitterManifoldLinkPayload(BaseModel):
    circuit_index: Optional[int] = Field(None, ge=0, le=32)


def _list_fancoil_configs(conn) -> List[Dict[str, Any]]:
    ensure_calibration_tables(conn)
    ensure_hvac_power_tables(conn)
    specs_map = get_fancoil_fan_specs_map(conn)

    rows = conn.execute(
        """
        SELECT emitter_id, name, category, active_nominal_kw
        FROM calibrated_emitter_params
        WHERE lower(coalesce(category, '')) = 'fancoil'
        ORDER BY emitter_id
        """
    ).fetchall()

    out: List[Dict[str, Any]] = []
    for r in rows:
        eid = int(r["emitter_id"])
        spec = specs_map.get(eid) or {}
        out.append({
            "emitter_id": eid,
            "name": r["name"],
            "active_nominal_kw": round(float(r["active_nominal_kw"] or 0.0), 2),
            "speed1_w": float(spec.get("speed1_w", DEFAULT_FANCOIL_SPEED1_W)),
            "speed2_w": float(spec.get("speed2_w", DEFAULT_FANCOIL_SPEED2_W)),
            "speed3_w": float(spec.get("speed3_w", DEFAULT_FANCOIL_SPEED3_W)),
            "default_speed": int(spec.get("default_speed", DEFAULT_FANCOIL_SPEED)),
        })
    return out


def _list_ac_unit_configs(
    conn,
    rooms: List[Dict[str, Any]],
    estimation_settings: Dict[str, Any],
) -> List[Dict[str, Any]]:
    ensure_hvac_power_tables(conn)
    ac_specs = get_ac_unit_specs_map(conn)

    fallback_scop = float(estimation_settings.get("default_ac_scop") or DEFAULT_AC_SCOP)
    fallback_ratio = float(estimation_settings.get("modulation_ratio") or DEFAULT_MODULATION_RATIO)
    fallback_mode = (
        "scop_house_cap"
        if bool(estimation_settings.get("use_house_load_cap", True))
        else "fixed_ratio"
    )

    out: List[Dict[str, Any]] = []
    for rm in rooms:
        for gen in rm.get("generators") or []:
            if str(gen.get("kind") or "").lower() != "ac":
                continue
            lid = int(gen.get("link_id") or -1)
            spec = ac_specs.get(lid) or {}
            mode = str(spec.get("calc_mode") or fallback_mode)
            if mode not in VALID_AC_CALC_MODES:
                mode = fallback_mode
            out.append({
                "link_id": lid,
                "generator_id": gen.get("generator_id"),
                "room_id": rm["room_id"],
                "room_name": rm["name"],
                "name": gen["name"],
                "nominal_kw": round(float(gen.get("nominal_kw") or 0.0), 2),
                "calc_mode": mode,
                "scop": round(float(spec.get("scop") or fallback_scop), 2),
                "load_ratio": round(float(spec.get("load_ratio") or fallback_ratio), 2),
                "has_power_meter": bool(gen.get("has_power_meter")),
                "measured_entity_ids": gen.get("measured_entity_ids") or [],
                "state": gen.get("state"),
                "is_heating": bool(gen.get("is_heating")),
            })
    return out


def _list_electric_unit_configs(
    conn,
    rooms: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    ensure_hvac_power_tables(conn)
    elec_specs = get_electric_heater_specs_map(conn)

    out: List[Dict[str, Any]] = []
    for rm in rooms:
        for gen in rm.get("generators") or []:
            if str(gen.get("kind") or "").lower() != "electric":
                continue
            lid = int(gen.get("link_id") or -1)
            spec = elec_specs.get(lid) or {}
            out.append({
                "link_id": lid,
                "generator_id": gen.get("generator_id"),
                "room_id": rm["room_id"],
                "room_name": rm["name"],
                "name": gen["name"],
                "nominal_kw": round(float(gen.get("nominal_kw") or 0.0), 2),
                "manual_w": round(float(spec.get("manual_w") or 0.0), 1),
                "level1_w": round(float(spec.get("level1_w") or 0.0), 1),
                "level2_w": round(float(spec.get("level2_w") or 0.0), 1),
                "level3_w": round(float(spec.get("level3_w") or 0.0), 1),
                "level_entity_id": str(spec.get("level_entity_id") or "").strip(),
                "detected_level": gen.get("detected_level"),
                "detected_level_entity_id": gen.get("detected_level_entity_id"),
                "detected_level_source": gen.get("detected_level_source") or "",
                "has_power_meter": bool(gen.get("has_power_meter")),
                "measured_entity_ids": gen.get("measured_entity_ids") or [],
                "state": gen.get("state"),
                "is_heating": bool(gen.get("is_heating")),
            })
    return out


def _list_level_entity_candidates(conn) -> List[Dict[str, Any]]:
    """Összegyűjti a HA-ból a választható fokozat-segédentitásokat (select.*, input_select.*, number.*, input_number.*)."""
    cfg_row = conn.execute("SELECT ha_url, ha_token FROM ha_config WHERE id = 1").fetchone()
    if not cfg_row or not cfg_row["ha_url"] or not cfg_row["ha_token"]:
        return []

    states_map = _fetch_ha_states_map(cfg_row["ha_url"], cfg_row["ha_token"]) or {}
    out: List[Dict[str, Any]] = []
    for eid, st_obj in states_map.items():
        if not eid.startswith(("select.", "input_select.", "number.", "input_number.")):
            continue
        attrs = st_obj.get("attributes") or {}
        fname = str(attrs.get("friendly_name") or eid).strip()
        options = attrs.get("options") if isinstance(attrs.get("options"), list) else []
        out.append({
            "entity_id": eid,
            "friendly_name": fname,
            "state": str(st_obj.get("state") or ""),
            "options": [str(o) for o in options[:8]],
        })
    out.sort(key=lambda x: x["friendly_name"].lower())
    return out


def _build_base_load_status(
    elec: Dict[str, Any],
    est_cfg: Dict[str, Any],
    auto_base: Dict[str, Any],
    ac_units: List[Dict[str, Any]],
    lang: str = "hu",
) -> Dict[str, Any]:
    house_load_w = elec.get("house_load_w")
    house_load_online = house_load_w is not None
    any_ac_uses_house_cap = any(
        (not bool(ac.get("has_power_meter"))) and ac.get("calc_mode") == "scop_house_cap"
        for ac in ac_units
    )
    needed = house_load_online and any_ac_uses_house_cap

    disabled_reason = None
    if not house_load_online:
        disabled_reason = translate("be.heat.baseload_no_sensor", lang)
    elif not any_ac_uses_house_cap:
        disabled_reason = translate("be.heat.baseload_no_cap", lang)

    mode = str(est_cfg.get("base_load_mode") or DEFAULT_BASE_LOAD_MODE)
    effective_w = (
        round(float(est_cfg.get("house_base_load_w", 150.0)), 0)
        if mode == "manual"
        else round(float(auto_base.get("effective_w", est_cfg.get("house_base_load_w", 150.0))), 0)
    )

    return {
        "house_load_online": house_load_online,
        "live_house_load_w": house_load_w,
        "any_ac_uses_house_cap": any_ac_uses_house_cap,
        "base_load_needed": needed,
        "disabled_reason": disabled_reason,
        "mode": mode,
        "effective_w": effective_w,
        "auto_info": auto_base,
    }


def _build_manifold_info(conn, rooms: List[Dict[str, Any]]) -> Dict[str, Any]:
    ensure_calibration_tables(conn)
    ensure_hvac_power_tables(conn)
    sys_cal = dict(conn.execute("SELECT * FROM calibrated_system_params WHERE id = 1").fetchone())
    hyd_details = _calibrate_buffer_and_hydraulics(conn, include_ha_history=False)
    loops = [round(float(x), 2) for x in (hyd_details.get("manifold_loops") or [])]
    has_manifold = bool(sys_cal.get("has_manifold_flow")) or len(loops) > 0
    links_map = get_emitter_manifold_map(conn)

    circuits = [
        {"circuit_index": idx + 1, "flow_lpm": flow}
        for idx, flow in enumerate(loops)
    ]

    emitters_out: List[Dict[str, Any]] = []
    for rm in rooms:
        for em in rm.get("emitters") or []:
            lid = int(em.get("link_id") or -1)
            c_idx = links_map.get(lid)
            c_flow = loops[c_idx - 1] if (c_idx is not None and 1 <= c_idx <= len(loops)) else None
            emitters_out.append({
                "room_emitter_id": lid,
                "room_id": rm["room_id"],
                "room_name": rm["name"],
                "emitter_id": em.get("emitter_id"),
                "name": em["name"],
                "category": em.get("category"),
                "quantity": em.get("quantity"),
                "circuit_index": c_idx,
                "circuit_flow_lpm": c_flow,
            })

    return {
        "has_manifold": has_manifold,
        "circuits": circuits,
        "links": {str(k): v for k, v in links_map.items()},
        "emitters": emitters_out,
    }


@router.get("/heating/power-config")
def get_heating_power_config(request: Request) -> Dict[str, Any]:
    lang = get_request_lang(request)
    live = process_live_telemetry(persist=False)
    conn = get_db()
    try:
        ensure_hvac_power_tables(conn)
        est_cfg = get_hvac_estimation_settings(conn)
        auto_base = compute_auto_house_base_load(
            conn,
            lookback_hours=72,
            fallback_w=float(est_cfg.get("house_base_load_w", 150.0)),
        )
        rooms = live.get("rooms") or []
        ac_units = _list_ac_unit_configs(conn, rooms, est_cfg)
        electric_units = _list_electric_unit_configs(conn, rooms)
        level_candidates = _list_level_entity_candidates(conn)
        base_status = _build_base_load_status(live.get("electrical") or {}, est_cfg, auto_base, ac_units, lang=lang)
        return {
            "estimation_settings": est_cfg,
            "auto_base_load": auto_base,
            "base_load_status": base_status,
            "fancoils": _list_fancoil_configs(conn),
            "ac_units": ac_units,
            "electric_units": electric_units,
            "level_entity_candidates": level_candidates,
        }
    finally:
        conn.close()


@router.post("/heating/power-config/estimation")
def update_hvac_estimation_config(payload: HvacEstimationPayload) -> Dict[str, Any]:
    conn = get_db()
    try:
        data = payload.model_dump() if hasattr(payload, "model_dump") else payload.dict()
        saved = save_hvac_estimation_settings(conn, data)
        auto_base = compute_auto_house_base_load(
            conn,
            lookback_hours=72,
            fallback_w=float(saved.get("house_base_load_w", 150.0)),
        )
        return {"status": "ok", "estimation_settings": saved, "auto_base_load": auto_base}
    finally:
        conn.close()


@router.post("/heating/power-config/fancoil/{emitter_id}")
def update_fancoil_fan_config(emitter_id: int, payload: FancoilFanSpecPayload) -> Dict[str, Any]:
    conn = get_db()
    try:
        saved = save_fancoil_fan_spec(
            conn=conn,
            emitter_id=emitter_id,
            speed1_w=payload.speed1_w,
            speed2_w=payload.speed2_w,
            speed3_w=payload.speed3_w,
            default_speed=payload.default_speed,
        )
        return {"status": "ok", "fancoil_spec": saved}
    finally:
        conn.close()


@router.post("/heating/power-config/ac/{link_id}")
def update_ac_unit_power_config(link_id: int, payload: AcUnitPowerSpecPayload) -> Dict[str, Any]:
    conn = get_db()
    try:
        saved = save_ac_unit_spec(
            conn=conn,
            link_id=link_id,
            calc_mode=payload.calc_mode,
            scop=payload.scop,
            load_ratio=payload.load_ratio,
        )
        return {"status": "ok", "ac_unit_spec": saved}
    finally:
        conn.close()


@router.post("/heating/power-config/electric/{link_id}")
def update_electric_unit_power_config(link_id: int, payload: ElectricHeaterPowerSpecPayload) -> Dict[str, Any]:
    conn = get_db()
    try:
        saved = save_electric_heater_spec(
            conn=conn,
            link_id=link_id,
            manual_w=payload.manual_w,
            level1_w=payload.level1_w,
            level2_w=payload.level2_w,
            level3_w=payload.level3_w,
            level_entity_id=payload.level_entity_id,
        )
        return {"status": "ok", "electric_unit_spec": saved}
    finally:
        conn.close()


@router.get("/heating/manifold-links")
def get_heating_manifold_links() -> Dict[str, Any]:
    live = process_live_telemetry(persist=False)
    conn = get_db()
    try:
        return _build_manifold_info(conn, live.get("rooms") or [])
    finally:
        conn.close()


@router.post("/heating/manifold-links/{room_emitter_id}")
def update_heating_manifold_link(room_emitter_id: int, payload: EmitterManifoldLinkPayload) -> Dict[str, Any]:
    conn = get_db()
    try:
        saved = save_emitter_manifold_link(conn, room_emitter_id, payload.circuit_index)
        return {"status": "ok", "link": saved}
    finally:
        conn.close()


@router.get("/heating")
def get_dashboard_heating(request: Request, hours: int = Query(24, ge=1, le=168)) -> Dict[str, Any]:
    lang = get_request_lang(request)
    live = process_live_telemetry(persist=True)
    th = live["thermal"]
    hyd = live["hydraulic"]
    elec = live["electrical"]
    rooms = live["rooms"]

    conn = get_db()
    try:
        ensure_calibration_tables(conn)
        ensure_hvac_power_tables(conn)
        sys_cal = dict(conn.execute("SELECT * FROM calibrated_system_params WHERE id = 1").fetchone())
        hvac_p = dict(conn.execute("SELECT * FROM hvac_math_params WHERE id = 1").fetchone())
        hyd_details = _calibrate_buffer_and_hydraulics(conn, include_ha_history=False)
        resolved_th = resolve_operational_thresholds(conn)
        estimation_settings = get_hvac_estimation_settings(conn)
        auto_base = elec.get("auto_base_load") or compute_auto_house_base_load(
            conn,
            lookback_hours=72,
            fallback_w=float(estimation_settings.get("house_base_load_w", 150.0)),
        )
        fancoil_configs = _list_fancoil_configs(conn)
        ac_unit_configs = _list_ac_unit_configs(conn, rooms, estimation_settings)
        electric_unit_configs = _list_electric_unit_configs(conn, rooms)
        base_load_status = _build_base_load_status(elec, estimation_settings, auto_base, ac_unit_configs, lang=lang)
        emitter_models = [
            dict(r)
            for r in conn.execute("SELECT * FROM calibrated_emitter_params ORDER BY emitter_id").fetchall()
        ]
        components = []
        try:
            components = [dict(r) for r in conn.execute("SELECT * FROM hvac_components ORDER BY id").fetchall()]
        except Exception:
            components = []
    finally:
        conn.close()

    # 1. Puffertartály részletes energiamérleg és hasznos kapacitás
    buf_vol_l = safe_float(hyd.get("buffer_volume_l")) or 0.0
    buf_temp = hyd.get("buffer_temp")
    min_ret_c = safe_float(hyd.get("min_return_threshold_c")) or 29.0
    usable_floor_c = safe_float(hyd.get("buffer_usable_floor_c")) or max(
        safe_float(hyd.get("pump_start_threshold_c")) or 34.0,
        min_ret_c,
    )
    buf_max_c = safe_float(hvac_p.get("buffer_max_temp")) or 80.0
    cp_kj_kgk = safe_float(sys_cal.get("specific_heat_kj_kgk")) or 4.186

    max_capacity_kwh = hyd.get("buffer_max_usable_kwh")
    if max_capacity_kwh is None and buf_vol_l > 0 and buf_max_c > usable_floor_c:
        max_capacity_kwh = round((buf_vol_l * (cp_kj_kgk / 3.6) * (buf_max_c - usable_floor_c)) / 1000.0, 2)

    buffer_block = {
        "volume_l": buf_vol_l,
        "buffer_temp": buf_temp,
        "boiler_room_temp": th.get("boiler_room_temp"),
        "min_usable_temp": min_ret_c,
        "usable_floor_c": usable_floor_c,
        "max_temp": buf_max_c,
        "pump_start_temp": hyd.get("pump_start_threshold_c"),
        "stored_kwh": hyd.get("buffer_stored_kwh"),
        "max_capacity_kwh": max_capacity_kwh,
        "charge_pct": hyd.get("buffer_charge_pct"),
        "total_above_ambient_kwh": hyd.get("buffer_total_kwh") or 0.0,
        "deficit_to_start_kwh": hyd.get("buffer_deficit_kwh") or 0.0,
        "trend_c_per_h": hyd.get("buffer_trend_c_per_h"),
        "is_charging": bool(hyd.get("buffer_is_charging")),
        "charge_power_kw": hyd.get("buffer_charge_kw") or 0.0,
        "eta_to_usable_min": hyd.get("buffer_eta_usable_min"),
        "autonomy_label": hyd.get("buffer_autonomy_label"),
        "status_mode": hyd.get("buffer_status_mode"),
        "standby_loss_wk": safe_float(sys_cal.get("buffer_standby_loss_wk")) or 0.0,
        "standby_loss_source": sys_cal.get("buffer_loss_source") or "theoretical",
        "standby_loss_w": hyd.get("buffer_standby_w") or 0,
        "medium_type": sys_cal.get("medium_type") or "water",
        "specific_heat_kj_kgk": cp_kj_kgk,
        "hx_efficiency_pct": hyd.get("hx_efficiency_pct") or 92.0,
        "bridge_hours_building": hyd.get("bridge_hours_building"),
        "bridge_hours_circuit": hyd.get("bridge_hours_circuit"),
    }

    # 2. Vezérlési reteszek
    pump_th_info = resolved_th.get("pump_start") or {}
    ret_th_info = resolved_th.get("min_usable_return") or {}
    boil_th_info = resolved_th.get("boiler_charge") or {}

    pump_active = bool(hyd.get("pump_running"))
    ret_active = bool(hyd.get("emitters_active_allowed"))
    boiler_active = bool(hyd.get("boiler_running"))
    is_charging = bool(hyd.get("buffer_is_charging"))
    charge_kw = safe_float(hyd.get("buffer_charge_kw")) or 0.0
    deficit_kwh = safe_float(hyd.get("buffer_deficit_kwh")) or 0.0
    eta_min = hyd.get("buffer_eta_usable_min")
    trend_c_h = hyd.get("buffer_trend_c_per_h")

    interlock_info = compute_interlock_labels(pump_active, hyd.get("return_temp"), min_ret_c)

    if pump_th_info.get("mode") == "thermostat":
        pump_detail = translate(
            "be.heat.ilk.thermostat_detail",
            lang,
            name=pump_th_info.get("friendly_name") or pump_th_info.get("entity_id"),
            val=pump_th_info.get("effective_value"),
            act=pump_th_info.get("hvac_action"),
        )
    else:
        b_str = f"{buf_temp} °C" if buf_temp is not None else translate("be.heat.ilk.no_sensor", lang)
        pump_detail = translate("be.heat.ilk.pump_detail", lang, buf=b_str, th=hyd.get("pump_start_threshold_c"))
        if not pump_active and deficit_kwh > 0.0:
            pump_detail += translate("be.heat.ilk.pump_deficit", lang, kwh=f"{deficit_kwh:.2f}")
            if is_charging and eta_min is not None:
                pump_detail += translate("be.heat.ilk.pump_eta", lang, min=eta_min)

    if ret_th_info.get("mode") == "thermostat":
        ret_detail = translate(
            "be.heat.ilk.thermostat_detail",
            lang,
            name=ret_th_info.get("friendly_name") or ret_th_info.get("entity_id"),
            val=ret_th_info.get("effective_value"),
            act=ret_th_info.get("hvac_action"),
        )
    else:
        r_str = f"{hyd.get('return_temp')} °C" if hyd.get("return_temp") is not None else translate("be.heat.ilk.no_sensor", lang)
        ret_detail = translate("be.heat.ilk.ret_detail", lang, ret=r_str, th=min_ret_c)
        if not pump_active:
            ret_detail += translate("be.heat.ilk.ret_pump_off", lang)

    fancoil_status_text = translate("be.heat.ilk.ret_allowed", lang) if ret_active else interlock_info["fancoil_label"]

    if boil_th_info.get("mode") == "thermostat":
        boil_detail = translate(
            "be.heat.ilk.thermostat_detail",
            lang,
            name=boil_th_info.get("friendly_name") or boil_th_info.get("entity_id"),
            val=boil_th_info.get("effective_value"),
            act=boil_th_info.get("hvac_action"),
        )
    else:
        boil_t_str = f"{hyd.get('boiler_temp')} °C" if hyd.get("boiler_temp") is not None else translate("be.heat.ilk.no_boiler_sensor", lang)
        boil_detail = translate("be.heat.ilk.boil_detail", lang, boil=boil_t_str, dt=boil_th_info.get("effective_value", 3.0))
        if trend_c_h is not None:
            sign = "+" if trend_c_h >= 0 else ""
            boil_detail += translate("be.heat.ilk.boil_trend", lang, sign=sign, val=trend_c_h)

    if is_charging and charge_kw > 0.0:
        boiler_status_text = translate("be.heat.ilk.boil_charging_kw", lang, kw=f"{charge_kw:.2f}")
    elif boiler_active:
        boiler_status_text = translate("be.heat.ilk.boil_charging", lang)
    else:
        boiler_status_text = translate("be.heat.ilk.boil_idle", lang)

    interlocks = [
        {
            "key": "buffer_pump",
            "title": translate("be.heat.ilk.pump_title", lang),
            "active": pump_active,
            "mode": pump_th_info.get("mode") or "static",
            "threshold_c": hyd.get("pump_start_threshold_c"),
            "status_text": translate("be.heat.ilk.pump_on", lang) if pump_active else translate("be.heat.ilk.pump_off", lang),
            "detail": pump_detail,
        },
        {
            "key": "emitters_return",
            "title": translate("be.heat.ilk.ret_title", lang),
            "active": ret_active,
            "mode": ret_th_info.get("mode") or "static",
            "threshold_c": min_ret_c,
            "status_text": fancoil_status_text,
            "detail": ret_detail,
        },
        {
            "key": "boiler_charge",
            "title": translate("be.heat.ilk.boil_title", lang),
            "active": boiler_active or is_charging,
            "mode": "trend" if (is_charging and not hyd.get("boiler_temp")) else (boil_th_info.get("mode") or "static"),
            "threshold_c": boil_th_info.get("effective_value"),
            "status_text": boiler_status_text,
            "detail": boil_detail,
        },
    ]

    # 3. Hidraulikai körök és osztó-gyűjtő adatok
    manifold_loops = [round(float(x), 2) for x in (hyd_details.get("manifold_loops") or [])]
    has_manifold = bool(sys_cal.get("has_manifold_flow")) or len(manifold_loops) > 0

    hydraulics_block = {
        "supply_temp": hyd.get("supply_temp"),
        "return_temp": hyd.get("return_temp"),
        "boiler_temp": hyd.get("boiler_temp"),
        "delta_t_water": hyd.get("delta_t_water"),
        "active_flow_lpm": hyd.get("active_flow_lpm"),
        "active_circuits": hyd.get("active_circuits"),
        "flow_source": hyd.get("flow_source"),
        "has_manifold": has_manifold,
        "manifold_loops": manifold_loops,
        "primary_flow_lpm": safe_float(hvac_p.get("primary_flow_lpm")) or 12.0,
        "boiler_nominal_kw": safe_float(hvac_p.get("boiler_nominal_kw")) or 12.0,
        "circuit_thermal_kw": hyd.get("circuit_thermal_kw") or 0.0,
        "total_discharge_kw": hyd.get("total_discharge_kw") or 0.0,
    }

    # 4. Hőleadók, fancoil ventilátorok elektromos fogyasztása és helyi hőtermelők összesítése
    emitter_items: List[Dict[str, Any]] = []
    fancoil_electric_items: List[Dict[str, Any]] = []
    local_generator_items: List[Dict[str, Any]] = []

    for rm in rooms:
        for em in rm.get("emitters") or []:
            c_idx = em.get("manifold_circuit")
            c_flow = manifold_loops[c_idx - 1] if (c_idx is not None and 1 <= int(c_idx) <= len(manifold_loops)) else None
            item_row = {
                "link_id": em.get("link_id"),
                "room_id": rm["room_id"],
                "room_name": rm["name"],
                "room_temp": rm.get("measured_temp"),
                "room_loss_w": rm.get("heat_loss_w"),
                "emitter_id": em.get("emitter_id"),
                "name": em["name"],
                "category": em["category"],
                "quantity": em["quantity"],
                "manifold_circuit": c_idx,
                "manifold_flow_lpm": c_flow,
                "mode": em["mode"],
                "status": em["status"],
                "target_temp": em.get("target_temp"),
                "current_kw": em["current_kw"],
                "nominal_active_kw": em["nominal_active_kw"],
                "nominal_passive_kw": em["nominal_passive_kw"],
                "fan_power_w": em.get("fan_power_w", 0.0),
                "fan_active_speed": em.get("fan_active_speed", 0),
                "fan_default_speed": em.get("fan_default_speed", 1),
                "fan_power_source": em.get("fan_power_source", "idle"),
                "fan_power_source_label": em.get("fan_power_source_label", translate("be.heat.src_idle", lang)),
                "paired_entities": em.get("paired_entities") or [],
            }
            emitter_items.append(item_row)

            if str(em.get("category") or "").lower() == "fancoil":
                fancoil_electric_items.append({
                    "link_id": em.get("link_id"),
                    "room_id": rm["room_id"],
                    "room_name": rm["name"],
                    "emitter_id": em.get("emitter_id"),
                    "name": em["name"],
                    "quantity": em["quantity"],
                    "manifold_circuit": c_idx,
                    "mode": em["mode"],
                    "fan_power_w": em.get("fan_power_w", 0.0),
                    "active_speed": em.get("fan_active_speed", 0),
                    "default_speed": em.get("fan_default_speed", 1),
                    "speed1_w": em.get("fan_speed1_w", DEFAULT_FANCOIL_SPEED1_W),
                    "speed2_w": em.get("fan_speed2_w", DEFAULT_FANCOIL_SPEED2_W),
                    "speed3_w": em.get("fan_speed3_w", DEFAULT_FANCOIL_SPEED3_W),
                    "source": em.get("fan_power_source", "idle"),
                    "source_label": em.get("fan_power_source_label", translate("be.heat.src_idle", lang)),
                    "speed_entity_id": em.get("fan_speed_entity_id"),
                })

        for gen in rm.get("generators") or []:
            local_generator_items.append({
                "link_id": gen.get("link_id"),
                "room_id": rm["room_id"],
                "room_name": rm["name"],
                "room_temp": rm.get("measured_temp"),
                "generator_id": gen.get("generator_id"),
                "name": gen["name"],
                "kind": gen.get("kind") or "ac",
                "nominal_kw": gen["nominal_kw"],
                "current_kw": gen.get("current_kw") or 0.0,
                "estimated_elec_kw": gen.get("estimated_elec_kw") or 0.0,
                "estimated_elec_w": gen.get("estimated_elec_w") or 0.0,
                "has_power_meter": bool(gen.get("has_power_meter")),
                "measured_entity_ids": gen.get("measured_entity_ids") or [],
                "source": gen.get("source") or "idle",
                "source_label": gen.get("source_label") or (translate("be.heat.src_active", lang) if gen.get("is_heating") else translate("be.heat.src_idle", lang)),
                "calc_mode": gen.get("calc_mode") or DEFAULT_AC_CALC_MODE,
                "active_level": gen.get("active_level"),
                "detected_level": gen.get("detected_level"),
                "detected_level_entity_id": gen.get("detected_level_entity_id"),
                "cop": gen.get("cop"),
                "state": gen["state"],
                "target_temp": gen.get("target_temp"),
                "is_heating": bool(gen.get("is_heating")),
                "paired_entities": gen.get("paired_entities") or [],
            })

    em_active_kw = hyd.get("emitters_active_total_kw") or 0.0
    em_passive_kw = hyd.get("emitters_passive_total_kw") or 0.0
    elec_heat_kw = hyd.get("electric_heating_total_kw") or 0.0
    ac_thermal_kw = hyd.get("ac_thermal_est_kw") or 0.0
    fancoil_fan_w = hyd.get("fancoil_fan_power_w") or 0.0
    em_combined_kw = round(em_active_kw + em_passive_kw, 2)
    b_loss_kw = th.get("building_loss_kw")

    thermal_balance_kw = None
    if b_loss_kw is not None:
        thermal_balance_kw = round((em_combined_kw + ac_thermal_kw) - b_loss_kw, 2)

    emitters_summary = {
        "active_total_kw": em_active_kw,
        "passive_total_kw": em_passive_kw,
        "combined_total_kw": em_combined_kw,
        "electric_heating_kw": elec_heat_kw,
        "ac_thermal_est_kw": ac_thermal_kw,
        "fancoil_fan_power_w": fancoil_fan_w,
        "hvac_gen_power_w": elec.get("hvac_gen_power_w") or 0,
        "hvac_power_w": elec.get("hvac_power_w") or 0,
        "hvac_power_source": elec.get("hvac_power_source") or "idle",
        "hvac_power_source_label": elec.get("hvac_power_source_label") or translate("be.heat.src_idle", lang),
        "hvac_power_estimated": bool(elec.get("hvac_power_estimated")),
        "active_ac_units_count": hyd.get("active_ac_units_count") or 0,
        "building_loss_kw": b_loss_kw,
        "building_loss_w": th.get("building_loss_w"),
        "h_total_wk": th.get("h_total_wk"),
        "thermal_balance_kw": thermal_balance_kw,
        "items": emitter_items,
        "fancoil_electric_items": fancoil_electric_items,
        "local_generators": local_generator_items,
        "fancoil_configs": fancoil_configs,
        "ac_unit_configs": ac_unit_configs,
        "electric_unit_configs": electric_unit_configs,
        "estimation_settings": estimation_settings,
        "base_load_status": base_load_status,
        "calibrated_models": emitter_models,
    }

    # 5. Idősoros előzmények (max. 240 pontra ritkítva a gyors rajzoláshoz)
    hist_raw = get_telemetry_history(hours=hours)
    samples = hist_raw.get("samples") or []
    if len(samples) > 240:
        step = max(1, len(samples) // 240)
        samples = samples[::step]

    chart_samples = [
        {
            "ts_iso": s.get("ts_iso"),
            "buffer_temp": s.get("buffer_temp"),
            "supply_temp": s.get("supply_temp"),
            "return_temp": s.get("return_temp"),
            "outdoor_temp": s.get("outdoor_temp"),
            "circuit_thermal_kw": s.get("circuit_thermal_kw"),
            "building_loss_kw": s.get("building_loss_kw"),
        }
        for s in samples
    ]

    return {
        "timestamp": live["timestamp"],
        "ha_online": live["ha_online"],
        "monitored_count": live["monitored_count"],
        "thermal": th,
        "buffer": buffer_block,
        "hydraulics": hydraulics_block,
        "interlocks": interlocks,
        "emitters": emitters_summary,
        "actuators": live.get("actuators") or [],
        "components": components,
        "history": {
            "hours": hours,
            "samples": chart_samples,
            "daily_summary": hist_raw.get("daily_summary") or [],
        },
    }
