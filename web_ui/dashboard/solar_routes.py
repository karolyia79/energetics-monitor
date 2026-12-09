from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Query, Request
from core_engine.ha_processor import get_telemetry_history, process_live_telemetry
from web_ui.dashboard.common import load_dashboard_context, safe_float
from web_ui.i18n import get_request_lang, translate

router = APIRouter()


def _sum_energy_kwh(items: List[Dict[str, Any]]) -> Optional[float]:
    vals = [x["energy_kwh"] for x in items if x.get("energy_kwh") is not None]
    return round(sum(vals), 2) if vals else None


def _extract_solcast_hourly(entities: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Kinyeri a Solcast órás bontású előrejelzést, ha elérhető az entitás attribútumaiban."""
    for ent in entities:
        eid = str(ent.get("entity_id") or "").lower()
        if "solcast" not in eid:
            continue
        attrs = ent.get("attributes") or {}
        raw_list = attrs.get("detailedHourly") or attrs.get("detailedForecast")
        if isinstance(raw_list, list) and len(raw_list) > 0:
            points: List[Dict[str, Any]] = []
            for row in raw_list[:24]:
                if not isinstance(row, dict):
                    continue
                ts = str(row.get("period_start") or row.get("period_end") or "")
                est = safe_float(row.get("pv_estimate"))
                if ts and est is not None:
                    points.append({
                        "time": ts[11:16] if len(ts) >= 16 else ts,
                        "kw": round(est, 2),
                    })
            if points:
                return points
    return []


@router.get("/solar")
def get_dashboard_solar(request: Request, hours: int = Query(24, ge=1, le=168)) -> Dict[str, Any]:
    lang = get_request_lang(request)
    live = process_live_telemetry(persist=True)
    ctx = load_dashboard_context()
    by_role = ctx["by_role"]
    static = ctx["static"]
    entities = ctx["entities"]

    el = live.get("electrical") or {}
    hyd = live.get("hydraulic") or {}
    th = live.get("thermal") or {}
    solar_cfg = static.get("solar") or {}

    # 1. Rendszerparaméterek (Beállítások -> Napenergia & Akkumulátor)
    pv_kwp = (
        safe_float(solar_cfg.get("pv_kwp"))
        or safe_float(solar_cfg.get("panel_kwp"))
        or safe_float(solar_cfg.get("peak_power_kw"))
        or safe_float(solar_cfg.get("system_power_kw"))
        or 0.0
    )
    inverter_kw = (
        safe_float(solar_cfg.get("inverter_kw"))
        or safe_float(solar_cfg.get("inverter_power_kw"))
        or 0.0
    )
    bat_cap_kwh = (
        safe_float(solar_cfg.get("battery_capacity_kwh"))
        or safe_float(solar_cfg.get("battery_kwh"))
        or 0.0
    )
    min_soc_pct = (
        safe_float(solar_cfg.get("min_soc_pct"))
        or safe_float(solar_cfg.get("battery_min_soc"))
        or safe_float(solar_cfg.get("reserve_soc_pct"))
        or 10.0
    )

    # 2. Élő villamos teljesítmények (W)
    pv_w = el.get("pv_power_w")
    house_w = el.get("house_load_w")
    grid_w = el.get("grid_power_w")
    bat_w = el.get("battery_power_w")
    hvac_w = el.get("hvac_power_w")

    grid_import_w = round(max(0.0, float(grid_w)), 0) if grid_w is not None else None
    grid_export_w = round(max(0.0, -float(grid_w)), 0) if grid_w is not None else None

    if grid_w is None:
        grid_direction = "unknown"
    elif grid_w > 25:
        grid_direction = "import"
    elif grid_w < -25:
        grid_direction = "export"
    else:
        grid_direction = "balanced"

    other_load_w = None
    if house_w is not None:
        other_load_w = round(max(0.0, float(house_w) - float(hvac_w or 0.0)), 0)

    # PV kihasználtság (%) és saját felhasználási arány (%)
    pv_utilization_pct = None
    if pv_w is not None and pv_kwp > 0:
        pv_utilization_pct = round(min(120.0, (float(pv_w) / (pv_kwp * 1000.0)) * 100.0), 1)

    pv_self_consumption_pct = None
    if pv_w is not None and float(pv_w) > 20:
        exp = float(grid_export_w or 0.0)
        used_locally = max(0.0, float(pv_w) - exp)
        pv_self_consumption_pct = round(min(100.0, (used_locally / float(pv_w)) * 100.0), 0)

    # Pillanatnyi PV többlet / hiány a ház fogyasztásához képest (W)
    pv_net_surplus_w = None
    if pv_w is not None and house_w is not None:
        pv_net_surplus_w = round(float(pv_w) - float(house_w), 0)

    # 3. Akkumulátor állapot, hasznos tartalék és áthidalási / töltési becslés
    bat_soc = el.get("battery_soc")
    bat_stored_kwh = el.get("battery_stored_kwh")
    if bat_stored_kwh is None and bat_soc is not None and bat_cap_kwh > 0:
        bat_stored_kwh = round(bat_cap_kwh * (float(bat_soc) / 100.0), 2)

    usable_bat_kwh = None
    if bat_soc is not None and bat_cap_kwh > 0:
        usable_pct = max(0.0, float(bat_soc) - min_soc_pct)
        usable_bat_kwh = round(bat_cap_kwh * (usable_pct / 100.0), 2)

    # Akkumulátor irány (töltés / kisütés) és időbecslés
    bat_mode = "idle"
    bat_eta_hours = None
    bat_eta_label = "—"
    if bat_w is not None:
        bw = float(bat_w)
        # Pozitív vagy negatív konvenció kezelése a ház mérlege alapján
        is_charging = bw < -30 if (pv_w is not None and house_w is not None and pv_w > house_w and bw < 0) else (bw > 30)
        is_discharging = bw > 30 if (pv_w is not None and house_w is not None and pv_w < house_w and bw > 0) else (bw < -30)

        # Ha van grid_w és pv_w és house_w, pontosítható az előjel:
        # P_pv - P_house - P_grid_export + P_grid_import = P_bat_charge
        if pv_w is not None and house_w is not None and grid_w is not None:
            implied_charge_w = float(pv_w) - float(house_w) + float(grid_w)
            if abs(implied_charge_w) > 40:
                is_charging = implied_charge_w > 0
                is_discharging = implied_charge_w < 0

        abs_bw = abs(bw)
        if is_charging and abs_bw > 40:
            bat_mode = "charging"
            if bat_cap_kwh > 0 and bat_stored_kwh is not None:
                rem_to_full_kwh = max(0.0, bat_cap_kwh - float(bat_stored_kwh))
                bat_eta_hours = round(rem_to_full_kwh / (abs_bw / 1000.0), 1)
                bat_eta_label = translate("be.solar.eta_charge", lang, h=bat_eta_hours)
        elif is_discharging and abs_bw > 40:
            bat_mode = "discharging"
            if usable_bat_kwh is not None and usable_bat_kwh > 0.05:
                bat_eta_hours = round(usable_bat_kwh / (abs_bw / 1000.0), 1)
                bat_eta_label = translate("be.solar.eta_reserve", lang, min=f"{min_soc_pct:.0f}", h=bat_eta_hours)
        else:
            bat_mode = "idle"
            if usable_bat_kwh is not None and house_w and float(house_w) > 50:
                bat_eta_hours = round(usable_bat_kwh / (float(house_w) / 1000.0), 1)
                bat_eta_label = translate("be.solar.eta_load", lang, h=bat_eta_hours)

    # Kombinált energiatartalék (Akkumulátor + Puffertartály)
    buf_stored_kwh = hyd.get("buffer_stored_kwh")
    combined_reserve_kwh = None
    if bat_stored_kwh is not None or buf_stored_kwh is not None:
        combined_reserve_kwh = round(float(bat_stored_kwh or 0.0) + float(buf_stored_kwh or 0.0), 2)

    # 4. Napi összesítő szenzorok (ha a HA-ban külön kWh entitások is fel vannak véve)
    ha_pv_daily_kwh = _sum_energy_kwh(by_role.get("pv_energy", []))
    ha_grid_daily_kwh = _sum_energy_kwh(by_role.get("grid_energy", []))
    ha_bat_daily_kwh = _sum_energy_kwh(by_role.get("battery_energy", []))
    solcast_hourly = _extract_solcast_hourly(entities)

    # 5. Kijelölt villamos és napelemes szenzorok listája
    mapped_sensors: List[Dict[str, Any]] = []
    role_meta = [
        ("pv_power", "☀️", translate("be.solar.role.pv_power", lang)),
        ("house_load_power", "🏠", translate("be.solar.role.house_load_power", lang)),
        ("grid_power", "⚡", translate("be.solar.role.grid_power", lang)),
        ("battery_power", "🔋", translate("be.solar.role.battery_power", lang)),
        ("battery_soc", "📊", translate("be.solar.role.battery_soc", lang)),
        ("hvac_power", "🌡️", translate("be.solar.role.hvac_power", lang)),
        ("pv_forecast", "🔮", translate("be.solar.role.pv_forecast", lang)),
        ("pv_energy", "📈", translate("be.solar.role.pv_energy", lang)),
        ("grid_energy", "🔌", translate("be.solar.role.grid_energy", lang)),
        ("battery_energy", "🪫", translate("be.solar.role.battery_energy", lang)),
    ]
    for r_key, icon, r_label in role_meta:
        for item in by_role.get(r_key, []):
            val_str = f"{item['state']} {item.get('unit') or ''}".strip()
            mapped_sensors.append({
                "entity_id": item["entity_id"],
                "name": item.get("friendly_name") or item["entity_id"],
                "group_name": item.get("group_name") or "",
                "role_label": r_label,
                "icon": icon,
                "value": val_str,
                "online": bool(item.get("online")),
            })

    # 6. Idősoros előzmények és napi összesítő
    hist_raw = get_telemetry_history(hours=hours)
    samples = hist_raw.get("samples") or []
    if len(samples) > 240:
        step = max(1, len(samples) // 240)
        samples = samples[::step]

    chart_samples = [
        {
            "ts_iso": s.get("ts_iso"),
            "pv_power_w": s.get("pv_power_w"),
            "house_load_w": s.get("house_load_w"),
            "grid_power_w": s.get("grid_power_w"),
            "battery_power_w": s.get("battery_power_w"),
            "battery_soc": s.get("battery_soc"),
            "hvac_power_w": s.get("hvac_power_w"),
        }
        for s in samples
    ]

    daily_enriched: List[Dict[str, Any]] = []
    for d in hist_raw.get("daily_summary") or []:
        cons = safe_float(d.get("house_consumed_kwh")) or 0.0
        imp = safe_float(d.get("grid_import_kwh")) or 0.0
        day_self_pct = round(min(100.0, max(0.0, ((cons - imp) / cons) * 100.0)), 0) if cons > 0.05 else None
        daily_enriched.append({
            **d,
            "self_sufficiency_pct": day_self_pct,
        })

    return {
        "timestamp": live["timestamp"],
        "ha_online": live["ha_online"],
        "monitored_count": live["monitored_count"],
        "system": {
            "pv_kwp": pv_kwp,
            "inverter_kw": inverter_kw,
            "battery_capacity_kwh": bat_cap_kwh,
            "min_soc_pct": min_soc_pct,
        },
        "live": {
            "pv_power_w": pv_w,
            "pv_utilization_pct": pv_utilization_pct,
            "pv_self_consumption_pct": pv_self_consumption_pct,
            "pv_net_surplus_w": pv_net_surplus_w,
            "pv_forecast_kwh": el.get("pv_forecast_kwh"),
            "house_load_w": house_w,
            "hvac_power_w": hvac_w,
            "other_load_w": other_load_w,
            "self_sufficiency_pct": el.get("self_sufficiency_pct"),
            "grid_power_w": grid_w,
            "grid_import_w": grid_import_w,
            "grid_export_w": grid_export_w,
            "grid_direction": grid_direction,
            "battery_power_w": bat_w,
            "battery_soc": bat_soc,
            "battery_stored_kwh": bat_stored_kwh,
            "usable_battery_kwh": usable_bat_kwh,
            "battery_mode": bat_mode,
            "battery_eta_label": bat_eta_label,
            "buffer_stored_kwh": buf_stored_kwh,
            "combined_reserve_kwh": combined_reserve_kwh,
            "circuit_thermal_kw": hyd.get("circuit_thermal_kw") or 0.0,
            "electric_heating_kw": hyd.get("electric_heating_total_kw") or 0.0,
            "active_ac_units_count": hyd.get("active_ac_units_count") or 0,
            "building_loss_kw": th.get("building_loss_kw"),
            "ha_pv_daily_kwh": ha_pv_daily_kwh,
            "ha_grid_daily_kwh": ha_grid_daily_kwh,
            "ha_bat_daily_kwh": ha_bat_daily_kwh,
        },
        "solcast_hourly": solcast_hourly,
        "sensors": mapped_sensors,
        "history": {
            "hours": hours,
            "samples": chart_samples,
            "daily_summary": daily_enriched,
        },
    }