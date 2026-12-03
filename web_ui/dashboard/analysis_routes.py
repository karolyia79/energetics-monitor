import math
import sqlite3
from typing import Any, Dict, List, Optional, Tuple
from fastapi import APIRouter

from core_engine.ha_processor import (
    compute_gas_useful_heat_kwh,
    compute_meter_delta,
    detect_unmeasured_heat_sources,
    ensure_telemetry_tables,
    load_gas_heating_params,
)
from core_engine.heating_physics import (
    ensure_hvac_power_tables,
    estimate_cop_for_outdoor_temp,
    get_emitter_manifold_map,
    get_hvac_estimation_settings,
)
from core_engine.param_calibrator import (
    compute_effective_opening_specs,
    compute_opening_thermal_specs,
    ensure_calibration_tables,
    ensure_opening_schema,
    get_db,
    run_full_calibration,
)
from web_ui.dashboard.common import load_dashboard_context, safe_float
from web_ui.dashboard.energy_costs_routes import (
    ensure_energy_cost_tables,
    load_energy_cost_settings,
)
from web_ui.dashboard.roi_routes import (
    attach_roi_to_rec,
    classify_heat_generators,
    compute_heating_economics,
    compute_telemetry_heating_mix,
    ensure_roi_tables,
    load_roi_investments,
    load_roi_settings,
)

router = APIRouter()

# Magyar energetikai besorolási skála (fajlagos primer energia [kWh/(m²·év)])
ENERGY_CLASSES = [
    {"code": "A+++", "max_kwh_m2y": 40.0, "color": "#008f39", "label": "Kiemelkedően energiatakarékos"},
    {"code": "A++",  "max_kwh_m2y": 60.0, "color": "#19a34a", "label": "Minimális energiaigényű"},
    {"code": "A+",   "max_kwh_m2y": 80.0, "color": "#4cb848", "label": "Fokozottan energiatakarékos"},
    {"code": "A",    "max_kwh_m2y": 100.0, "color": "#8cc63f", "label": "Közel nulla energiaigényre tervezett"},
    {"code": "B",    "max_kwh_m2y": 120.0, "color": "#c4d92e", "label": "Követelménynél jobb"},
    {"code": "C",    "max_kwh_m2y": 150.0, "color": "#f9ed32", "label": "Követelménynek megfelelő"},
    {"code": "D",    "max_kwh_m2y": 190.0, "color": "#fbb03b", "label": "Követelményt megközelítő"},
    {"code": "E",    "max_kwh_m2y": 250.0, "color": "#f7941d", "label": "Átlagosnál jobb"},
    {"code": "F",    "max_kwh_m2y": 310.0, "color": "#f15a24", "label": "Átlagos"},
    {"code": "G",    "max_kwh_m2y": 400.0, "color": "#ed1c24", "label": "Átlagot megközelítő"},
    {"code": "H",    "max_kwh_m2y": 500.0, "color": "#be1e2d", "label": "Gyenge"},
    {"code": "I",    "max_kwh_m2y": 99999.0, "color": "#8b111c", "label": "Korszerűtlen"},
]

# Közel nulla energiaigényű (KNE) referencia U-értékek [W/(m²·K)]
U_TARGETS = {
    "wall": 0.24,
    "roof": 0.17,
    "floor": 0.30,
    "window": 1.15,
    "door": 1.45,
    "garage_door": 1.45,
}

# Éves fűtési foknap-egyenérték (téli és átmeneti időszak egyensúlyi súlyozással, ~2350 K·nap)
SEASONAL_HEATING_DEGREE_DAYS = 2350.0
MIN_SAMPLING_HOURS = 24.0


def _classify_energy_rating(specific_primary_kwh_m2y: float) -> Dict[str, Any]:
    val = max(0.0, float(specific_primary_kwh_m2y))
    for idx, tier in enumerate(ENERGY_CLASSES):
        if val <= tier["max_kwh_m2y"]:
            prev_max = ENERGY_CLASSES[idx - 1]["max_kwh_m2y"] if idx > 0 else 0.0
            return {
                "code": tier["code"],
                "color": tier["color"],
                "label": tier["label"],
                "index": idx,
                "range_min": round(prev_max, 0),
                "range_max": round(tier["max_kwh_m2y"], 0) if tier["max_kwh_m2y"] < 90000 else None,
            }
    last = ENERGY_CLASSES[-1]
    return {
        "code": last["code"],
        "color": last["color"],
        "label": last["label"],
        "index": len(ENERGY_CLASSES) - 1,
        "range_min": 500,
        "range_max": None,
    }


def _extract_opening_area(row: Dict[str, Any]) -> float:
    area = safe_float(row.get("area_m2") or row.get("surface_m2"))
    if area is not None and area > 0:
        return area
    w = safe_float(row.get("width_cm") or row.get("width_m") or row.get("width"))
    h = safe_float(row.get("height_cm") or row.get("height_m") or row.get("height"))
    if w and h:
        if w > 10.0 or h > 10.0:
            return (w / 100.0) * (h / 100.0)
        return w * h
    return 0.0


def _extract_opening_u(
    row: Dict[str, Any],
    secondary_row: Optional[Dict[str, Any]] = None,
    air_gap_mode: str = "closed",
) -> Optional[float]:
    if (
        secondary_row is None
        and row.get("glazing_layers") is None
        and not row.get("frame_material")
        and not row.get("gas_lowe")
        and not row.get("garage_door_type")
        and str(row.get("opening_type") or "").strip().lower() != "garage_door"
    ):
        for key in ("u_value", "u_wm2k", "uw", "u_val", "u_window", "thermal_transmittance"):
            val = safe_float(row.get(key))
            if val is not None and val > 0.1:
                return round(val, 2)
        return None

    specs = compute_effective_opening_specs(row, secondary_wt=secondary_row, air_gap_mode=air_gap_mode)
    return round(float(specs["u_w"]), 2)


def _split_opaque_losses(
    h_envelope_wk: float,
    h_plinth_wk: float,
    u_wall: Optional[float],
    u_roof: Optional[float],
    u_floor: Optional[float],
    b_roof: float,
    b_floor: float,
    heated_area_m2: float,
    heated_volume_m3: float,
    heated_floors: int = 1,
    h_wall_cal: Optional[float] = None,
    h_roof_cal: Optional[float] = None,
    h_floor_cal: Optional[float] = None,
) -> Tuple[float, float, float]:
    """A kalibrált vagy U-érték/felületarány alapú bontással osztja fel az opak hőveszteséget (fal, födém, padló)."""
    opaque_non_plinth = max(0.0, h_envelope_wk - h_plinth_wk)
    if opaque_non_plinth <= 0.0:
        return 0.0, 0.0, 0.0

    if h_wall_cal is not None and h_roof_cal is not None and h_floor_cal is not None:
        cw = max(0.0, float(h_wall_cal))
        cr = max(0.0, float(h_roof_cal))
        cf = max(0.0, float(h_floor_cal))
        cal_sum = cw + cr + cf
        if cal_sum > 0.01:
            scale = opaque_non_plinth / cal_sum
            return cw * scale, cr * scale, cf * scale

    if heated_area_m2 > 1.0 and u_wall is not None and u_roof is not None and u_floor is not None:
        raw_floors = safe_float(heated_floors)
        n_floors = max(1, int(round(raw_floors))) if (raw_floors is not None and raw_floors >= 1) else 1
        footprint_area_m2 = heated_area_m2 / n_floors
        avg_h = (heated_volume_m3 / heated_area_m2) if heated_volume_m3 > 1.0 else 2.8
        ext_wall_area = 4.0 * math.sqrt(footprint_area_m2) * avg_h * n_floors
        raw_wall = max(0.0, ext_wall_area * u_wall)
        raw_roof = max(0.0, footprint_area_m2 * u_roof * b_roof)
        raw_floor = max(0.0, footprint_area_m2 * u_floor * b_floor)
        raw_sum = raw_wall + raw_roof + raw_floor
        if raw_sum > 0.01:
            scale = opaque_non_plinth / raw_sum
            return raw_wall * scale, raw_roof * scale, raw_floor * scale

    return opaque_non_plinth * 0.50, opaque_non_plinth * 0.30, opaque_non_plinth * 0.20


def _analyze_room_openings(
    conn: sqlite3.Connection,
    rooms_raw: List[Dict[str, Any]],
    room_cals: Dict[int, Dict[str, Any]],
    static: Dict[str, Any],
) -> Dict[str, Any]:
    room_names = {int(r["id"]): (r.get("name") or f"Helyiség #{r['id']}") for r in rooms_raw}
    catalog_by_id: Dict[int, Dict[str, Any]] = {}
    links: List[Dict[str, Any]] = []

    for tbl in ("window_types", "openings", "opening_types", "windows"):
        try:
            exists = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
                (tbl,),
            ).fetchone()
            if exists:
                for r in conn.execute(f"SELECT * FROM {tbl}").fetchall():
                    rd = dict(r)
                    if rd.get("id") is not None:
                        catalog_by_id[int(rd["id"])] = rd
        except sqlite3.Error:
            continue

    for tbl in ("room_openings", "room_windows"):
        try:
            exists = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
                (tbl,),
            ).fetchone()
            if exists:
                links = [dict(r) for r in conn.execute(f"SELECT * FROM {tbl}").fetchall()]
                if links:
                    break
        except sqlite3.Error:
            continue

    if not links:
        links = list(static.get("room_openings") or [])

    weighted_u_num = 0.0
    weighted_u_den = 0.0
    resolved_u_count = 0
    weak_entries: List[Dict[str, Any]] = []

    for lk in links:
        rid = int(lk.get("room_id") or -1)
        if rid not in room_names:
            continue
        rc = room_cals.get(rid, {})
        if not rc.get("is_heated", 1):
            continue

        cat_id = (
            lk.get("window_type_id")
            or lk.get("opening_id")
            or lk.get("opening_type_id")
            or lk.get("window_id")
        )
        cat = catalog_by_id.get(int(cat_id), {}) if cat_id is not None else {}

        sec_id = lk.get("secondary_window_type_id")
        sec_cat = (
            catalog_by_id.get(int(sec_id))
            if (sec_id is not None and str(sec_id).strip() != "")
            else None
        )
        air_gap_mode = str(lk.get("air_gap_mode") or "closed").strip().lower()

        merged = dict(cat)
        for k, v in lk.items():
            # Ne írjuk felül a katalógus valós opening_type-ját a room_openings alapértelmezett 'window'-jával
            if k == "opening_type" and cat.get("opening_type"):
                continue
            if v is not None and v != "":
                merged[k] = v

        qty = safe_float(lk.get("quantity") or lk.get("count")) or 1.0
        area_one = _extract_opening_area(cat) or _extract_opening_area(lk)
        if area_one <= 0.0 and sec_cat:
            area_one = _extract_opening_area(sec_cat)
        total_area = area_one * qty
        u_val = _extract_opening_u(merged, secondary_row=sec_cat, air_gap_mode=air_gap_mode)

        base_name = str(
            lk.get("name")
            or cat.get("name")
            or merged.get("opening_type")
            or "Nyílászáró"
        )
        if sec_cat:
            op_name = f"{base_name} + {sec_cat.get('name') or 'Belső nyílászáró'} (dupla)"
        else:
            op_name = base_name

        boundary = str(lk.get("boundary") or cat.get("boundary") or "").strip().lower()
        if boundary in ("interior", "internal", "heated"):
            continue

        op_type = str(merged.get("opening_type") or "window").strip().lower()
        u_target = U_TARGETS.get(op_type, U_TARGETS["window"])

        if u_val is not None:
            resolved_u_count += 1
            if total_area > 0.05:
                weighted_u_num += u_val * total_area
                weighted_u_den += total_area

        if u_val is not None and u_val > u_target * 1.08:
            target_u = 1.10 if op_type in ("door", "garage_door") else 0.95
            est_area = total_area if total_area > 0.1 else 1.2 * qty
            saved_wk = round(max(0.0, (u_val - target_u) * est_area), 2)
            weak_entries.append({
                "room_id": rid,
                "room_name": room_names[rid],
                "opening_name": op_name,
                "quantity": qty,
                "area_m2": round(est_area, 2),
                "u_value": round(u_val, 2),
                "saved_wk": saved_wk,
            })

    if not weak_entries and resolved_u_count == 0:
        for r in rooms_raw:
            rid = int(r["id"])
            rc = room_cals.get(rid, {})
            if not rc.get("is_heated", 1):
                continue
            r_area = safe_float(rc.get("area_m2")) or 0.0
            r_win_wk = safe_float(rc.get("h_windows_wk")) or 0.0
            r_tot_wk = safe_float(rc.get("h_total_wk")) or 0.0
            if r_area <= 0.5 or r_win_wk <= 0.5:
                continue
            win_per_m2 = r_win_wk / r_area
            win_share = (r_win_wk / r_tot_wk) if r_tot_wk > 0 else 0.0
            if win_per_m2 >= 0.22 or win_share >= 0.14:
                weak_entries.append({
                    "room_id": rid,
                    "room_name": room_names[rid],
                    "opening_name": "Helyiség nyílászárói",
                    "quantity": 1,
                    "area_m2": None,
                    "u_value": None,
                    "saved_wk": round(r_win_wk * 0.40, 2),
                    "room_win_wk": round(r_win_wk, 2),
                })

    avg_u = round(weighted_u_num / weighted_u_den, 2) if weighted_u_den > 0.1 else None
    weak_entries.sort(key=lambda x: ((x.get("u_value") or 0.0), x.get("saved_wk") or 0.0), reverse=True)

    return {
        "avg_u": avg_u,
        "total_area_m2": round(weighted_u_den, 2),
        "weak_entries": weak_entries,
    }


def _trapezoid_window_avg_weight(a: float, b: float, t0: float, t1: float, w_sec: float) -> float:
    """
    A [t0, t1] szakaszra definiált szimmetrikus trapéz-ablak súlyfüggvény (w(t)) egzakt átlaga
    a [a, b] részintervallumon. Parciális integrálással biztosítja, hogy a két végablak
    hőmérséklet-átlaga (T_bent,vége - T_bent,eleje) pontosan egyezzen az integrált hőtárolással.
    """
    if b <= a:
        return 0.0
    if w_sec <= 0.0:
        return 1.0

    def _antideriv(t: float) -> float:
        # w(t) integrálja t0-tól t-ig
        if t <= t0:
            return 0.0
        t_left = t0 + w_sec
        t_right = t1 - w_sec
        if t <= t_left:
            u = t - t0
            return 0.5 * u * u / w_sec
        area = 0.5 * w_sec
        if t <= t_right:
            return area + (t - t_left)
        area += (t_right - t_left)
        if t < t1:
            u = t - t_right
            return area + u - (0.5 * u * u / w_sec)
        return area + 0.5 * w_sec

    a_c = max(t0, min(t1, a))
    b_c = max(t0, min(t1, b))
    if b_c <= a_c:
        return 0.0
    return (_antideriv(b_c) - _antideriv(a_c)) / (b - a)


def _analyze_telemetry_samples(
    conn: sqlite3.Connection,
    h_model_wk: float,
    thermal_mass_kwh_k: float,
    generators: Optional[List[Dict[str, Any]]] = None,
    roi_cfg: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    ensure_telemetry_tables(conn)

    agg = conn.execute("""
        SELECT
            COUNT(*) AS cnt,
            MIN(ts_epoch) AS min_epoch,
            MAX(ts_epoch) AS max_epoch,
            MIN(ts_iso) AS first_ts,
            MAX(ts_iso) AS last_ts,
            AVG(outdoor_temp) AS avg_out,
            MIN(outdoor_temp) AS min_out,
            MAX(outdoor_temp) AS max_out,
            AVG(indoor_temp) AS avg_in,
            AVG(buffer_temp) AS avg_buf,
            AVG(supply_temp) AS avg_sup,
            AVG(return_temp) AS avg_ret,
            AVG(building_loss_kw) AS avg_loss_kw,
            AVG(circuit_thermal_kw) AS avg_circuit_kw,
            AVG(pv_power_w) AS avg_pv_w,
            AVG(house_load_w) AS avg_house_w,
            AVG(grid_power_w) AS avg_grid_w,
            AVG(battery_soc) AS avg_soc
        FROM telemetry_snapshots
    """).fetchone()

    samples_count = int(agg["cnt"] or 0) if agg else 0
    min_ep = agg["min_epoch"] if (agg and agg["min_epoch"] is not None) else None
    max_ep = agg["max_epoch"] if (agg and agg["max_epoch"] is not None) else None

    span_hours = round(max(0.0, (float(max_ep) - float(min_ep)) / 3600.0), 1) if (min_ep is not None and max_ep is not None) else 0.0
    sample_equivalent_hours = round(samples_count / 60.0, 1)
    hours_sampled = round(max(span_hours, sample_equivalent_hours), 1)
    hours_remaining_24h = round(max(0.0, MIN_SAMPLING_HOURS - hours_sampled), 1)
    progress_24h_pct = int(min(100, round((hours_sampled / MIN_SAMPLING_HOURS) * 100.0)))
    min_24h_met = hours_sampled >= MIN_SAMPLING_HOURS

    daily_rows = [
        dict(r)
        for r in conn.execute("SELECT * FROM daily_energy_rollup ORDER BY date_str ASC").fetchall()
    ]
    days_count = len(daily_rows)

    tot_heat_loss_kwh = sum(safe_float(d.get("heat_loss_kwh")) or 0.0 for d in daily_rows)
    tot_heating_deliv_kwh = sum(safe_float(d.get("heating_delivered_kwh")) or 0.0 for d in daily_rows)
    tot_pv_gen_kwh = sum(safe_float(d.get("pv_generated_kwh")) or 0.0 for d in daily_rows)
    tot_house_cons_kwh = sum(safe_float(d.get("house_consumed_kwh")) or 0.0 for d in daily_rows)
    tot_grid_imp_kwh = sum(safe_float(d.get("grid_import_kwh")) or 0.0 for d in daily_rows)
    tot_grid_exp_kwh = sum(safe_float(d.get("grid_export_kwh")) or 0.0 for d in daily_rows)
    tot_hvac_elec_kwh = sum(safe_float(d.get("hvac_elec_kwh")) or 0.0 for d in daily_rows)
    tot_gas_consumed_m3 = sum(safe_float(d.get("gas_consumed_m3")) or 0.0 for d in daily_rows)
    tot_gas_thermal_kwh = sum(safe_float(d.get("gas_thermal_kwh")) or 0.0 for d in daily_rows)

    # Konfigurációs szintű hiányos hőmérés ellenőrzése (gázórás gázkazán már mértnek számít)
    cfg_unmeasured, unmeasured_reasons = detect_unmeasured_heat_sources(conn)

    # Becsült SCOP régi (hvac_thermal_kw nélküli) mintákhoz
    ac_scop = safe_float((roi_cfg or {}).get("ac_seasonal_cop"))
    if ac_scop is None or ac_scop <= 1.2:
        try:
            hvac_est_cfg = get_hvac_estimation_settings(conn)
            ac_scop = safe_float(hvac_est_cfg.get("default_ac_scop"))
        except Exception:
            ac_scop = None
    if ac_scop is None or ac_scop <= 1.2:
        ac_scop = 3.6

    gen_list = list(generators or [])
    if not gen_list:
        try:
            gen_list = [dict(r) for r in conn.execute("SELECT * FROM heat_generators").fetchall()]
        except sqlite3.Error:
            gen_list = []

    gen_flags = classify_heat_generators(gen_list)
    has_wood_cfg = gen_flags["has_wood"]
    has_gas_cfg = gen_flags["has_gas"]
    has_direct_cfg = gen_flags["has_direct_elec"]
    has_ac_cfg = gen_flags["has_ac"]

    gas_params = load_gas_heating_params(conn)
    if roi_cfg:
        if safe_float(roi_cfg.get("gas_calorific_kwh_per_m3")):
            gas_params["gas_calorific_kwh_per_m3"] = float(roi_cfg["gas_calorific_kwh_per_m3"])
        if safe_float(roi_cfg.get("gas_boiler_eff_pct")):
            gas_params["gas_boiler_eff_pct"] = float(roi_cfg["gas_boiler_eff_pct"])
        if roi_cfg.get("gas_non_heating_m3_per_day") is not None:
            gas_params["gas_non_heating_m3_per_day"] = max(
                0.0, float(safe_float(roi_cfg.get("gas_non_heating_m3_per_day")) or 0.0)
            )

    snap_cols = {
        r[1] for r in conn.execute("PRAGMA table_info(telemetry_snapshots)").fetchall()
    }
    has_thermal_col = "hvac_thermal_kw" in snap_cols
    has_ac_pwr_col = "ac_power_w" in snap_cols
    has_dir_pwr_col = "direct_elec_power_w" in snap_cols
    has_unmeas_col = "unmeasured_heat" in snap_cols
    has_gas_meter_col = "gas_meter_m3" in snap_cols
    has_gas_delta_col = "gas_delta_m3" in snap_cols

    select_cols = ["ts_epoch", "outdoor_temp", "indoor_temp", "circuit_thermal_kw", "hvac_power_w"]
    for c_opt in ("hvac_thermal_kw", "ac_power_w", "direct_elec_power_w", "unmeasured_heat", "gas_meter_m3", "gas_delta_m3"):
        if c_opt in snap_cols:
            select_cols.append(c_opt)

    all_snaps = [
        dict(r)
        for r in conn.execute(
            f"SELECT {', '.join(select_cols)} FROM telemetry_snapshots ORDER BY ts_epoch ASC"
        ).fetchall()
    ]

    unmeasured_snap_count = 0
    skipped_legacy_ambiguous = 0

    def _resolve_row_heat_parts(row: Dict[str, Any]) -> Tuple[Optional[float], Optional[float], str]:
        """
        Külön adja vissza a vízoldali (water_kw) és a helyi villamos/klímás (hvac_kw) fűtési hőbevitelt,
        valamint a forrás jelölését ('measured' | 'estimated' | 'skip' | 'unmeasured').
        A szétválasztás biztosítja, hogy a gázóra és a vízkör ne számolódjon duplán.
        """
        nonlocal unmeasured_snap_count, skipped_legacy_ambiguous

        t_out = safe_float(row.get("outdoor_temp"))
        t_in = safe_float(row.get("indoor_temp"))
        if t_out is None or t_in is None:
            return None, None, "skip"

        if has_unmeas_col and row.get("unmeasured_heat") not in (None, "", 0, False, "0"):
            unmeasured_snap_count += 1
            return None, None, "unmeasured"

        water_kw = max(0.0, safe_float(row.get("circuit_thermal_kw")) or 0.0)

        # 1. Új minta: tárolt hvac_thermal_kw (már tartalmazza a COP-ot, fancoil ventilátort és nem rendelt mérőket; hűtés/készenlét kizárva)
        if has_thermal_col and row.get("hvac_thermal_kw") is not None:
            th_kw = safe_float(row.get("hvac_thermal_kw"))
            if th_kw is not None:
                return water_kw, max(0.0, th_kw), "measured"

        dt_now = t_in - t_out
        hvac_w = max(0.0, safe_float(row.get("hvac_power_w")) or 0.0)

        # 2. Régi minta: nincs hvac_thermal_kw, de az ac_power_w és direct_elec_power_w megvan -> becsült COP-pal újraszámoljuk
        if (has_ac_pwr_col and row.get("ac_power_w") is not None) or (
            has_dir_pwr_col and row.get("direct_elec_power_w") is not None
        ):
            ac_w = max(0.0, safe_float(row.get("ac_power_w")) or 0.0)
            dir_w = max(0.0, safe_float(row.get("direct_elec_power_w")) or 0.0)
            ac_eff_w = ac_w if (ac_w >= 40.0 and dt_now >= 2.0) else 0.0
            dir_eff_w = dir_w if dir_w >= 15.0 else 0.0
            fan_rem_w = max(0.0, hvac_w - ac_w - dir_w)
            fan_eff_w = fan_rem_w if (water_kw > 0.0 and fan_rem_w >= 10.0) else 0.0

            cop_est = estimate_cop_for_outdoor_temp(ac_scop, t_out)
            hvac_kw = ((ac_eff_w / 1000.0) * cop_est) + (dir_eff_w / 1000.0) + (fan_eff_w / 1000.0)
            src = "estimated" if ac_eff_w > 0.0 else "measured"
            return water_kw, hvac_kw, src

        # 3. Nagyon régi minta: csak hvac_power_w létezik
        if hvac_w < 40.0:
            return water_kw, 0.0, "measured"

        if has_ac_cfg and not has_direct_cfg:
            if dt_now >= 2.0:
                cop_est = estimate_cop_for_outdoor_temp(ac_scop, t_out)
                return water_kw, (hvac_w / 1000.0) * cop_est, "estimated"
            return water_kw, 0.0, "measured"

        if has_direct_cfg and not has_ac_cfg:
            return water_kw, (hvac_w / 1000.0), "estimated"

        # Vegyes vagy ismeretlen régi minta COP-bontás nélkül -> kihagyjuk, új időszak indul
        skipped_legacy_ambiguous += 1
        return None, None, "skip"

    # Összefüggő időszakokra bontás: adathiánynál, >30 perces ugrásnál vagy nem mérhető mintánál új időszak kezdődik
    segments: List[List[Tuple[int, float, float, float, float, str, Optional[float], float]]] = []
    cur_seg: List[Tuple[int, float, float, float, float, str, Optional[float], float]] = []
    prev_ep: Optional[int] = None

    for row in all_snaps:
        ep = int(row["ts_epoch"])
        w_kw, hv_kw, row_src = _resolve_row_heat_parts(row)
        if w_kw is None or hv_kw is None:
            if cur_seg:
                segments.append(cur_seg)
                cur_seg = []
            prev_ep = None
            continue

        if prev_ep is not None and ((ep - prev_ep) <= 0 or (ep - prev_ep) > 1800):
            if cur_seg:
                segments.append(cur_seg)
                cur_seg = []

        gm_val = safe_float(row.get("gas_meter_m3")) if has_gas_meter_col else None
        gd_val = max(0.0, safe_float(row.get("gas_delta_m3")) or 0.0) if has_gas_delta_col else 0.0

        cur_seg.append((ep, float(row["indoor_temp"]), float(row["outdoor_temp"]), w_kw, hv_kw, row_src, gm_val, gd_val))
        prev_ep = ep

    if cur_seg:
        segments.append(cur_seg)

    # Összesített, percenkénti teljesítményszűrés nélküli hőveszteség-számítás >= 24 órás összefüggő időszakokra
    total_net_heat_kwh = 0.0
    total_dt_kh = 0.0
    valid_period_hours = 0.0
    estimated_hours = 0.0
    measured_hours = 0.0
    valid_segments_count = 0
    longest_segment_hours = 0.0
    gas_meter_used = False
    gas_dedup_applied = False

    for seg in segments:
        if len(seg) < 2:
            continue
        t0 = float(seg[0][0])
        t1 = float(seg[-1][0])
        seg_span_h = (t1 - t0) / 3600.0
        if seg_span_h < MIN_SAMPLING_HOURS:
            continue

        # 15 perces szimmetrikus végablak a szakasz elején és végén a hőmérő-lépések csillapítására
        w_sec = min(900.0, (t1 - t0) * 0.10)
        t_left_end = t0 + w_sec
        t_right_start = t1 - w_sec

        seg_water_kwh = 0.0
        seg_hvac_kwh = 0.0
        seg_gas_w_m3 = 0.0
        seg_dt_kh = 0.0
        seg_eff_h = 0.0
        seg_raw_h = 0.0
        seg_est_h = 0.0
        seg_meas_h = 0.0

        t_start_num = 0.0
        t_start_den = 0.0
        t_end_num = 0.0
        t_end_den = 0.0

        last_gm: Optional[float] = seg[0][6]

        for i in range(1, len(seg)):
            ep0, tin0, tout0, w0, hv0, src0, _gm0, _gd0 = seg[i - 1]
            ep1, tin1, tout1, w1, hv1, src1, gm1, gd1 = seg[i]
            dt_s = float(ep1 - ep0)
            if dt_s <= 0.0 or dt_s > 1800.0:
                if gm1 is not None:
                    last_gm = gm1
                continue
            dt_h = dt_s / 3600.0
            seg_raw_h += dt_h

            w_avg = _trapezoid_window_avg_weight(float(ep0), float(ep1), t0, t1, w_sec)
            water_avg = 0.5 * (w0 + w1)
            hvac_avg = 0.5 * (hv0 + hv1)
            dt_avg = 0.5 * ((tin0 - tout0) + (tin1 - tout1))

            seg_water_kwh += w_avg * water_avg * dt_h
            seg_hvac_kwh += w_avg * hvac_avg * dt_h
            seg_dt_kh += w_avg * dt_avg * dt_h
            seg_eff_h += w_avg * dt_h

            # Gázóra számláló különbsége (óracsere/nullázás védelemmel)
            if gm1 is not None:
                if last_gm is not None:
                    g_step_m3, was_reset = compute_meter_delta(last_gm, gm1)
                    if not was_reset and g_step_m3 > 0.0:
                        seg_gas_w_m3 += w_avg * g_step_m3
                last_gm = gm1
            elif gd1 > 0.0:
                seg_gas_w_m3 += w_avg * gd1

            if src0 == "estimated" or src1 == "estimated":
                seg_est_h += w_avg * dt_h
            else:
                seg_meas_h += w_avg * dt_h

            # Egzakt időátlagolt belső hőmérséklet az [t0, t0 + w_sec] kezdő és [t1 - w_sec, t1] záró ablakban
            if w_sec > 0.0:
                a_s = max(float(ep0), t0)
                b_s = min(float(ep1), t_left_end)
                if b_s > a_s:
                    f_a = (a_s - float(ep0)) / dt_s
                    f_b = (b_s - float(ep0)) / dt_s
                    t_a = tin0 + (tin1 - tin0) * f_a
                    t_b = tin0 + (tin1 - tin0) * f_b
                    t_start_num += 0.5 * (t_a + t_b) * (b_s - a_s)
                    t_start_den += (b_s - a_s)

                a_e = max(float(ep0), t_right_start)
                b_e = min(float(ep1), t1)
                if b_e > a_e:
                    f_a = (a_e - float(ep0)) / dt_s
                    f_b = (b_e - float(ep0)) / dt_s
                    t_a = tin0 + (tin1 - tin0) * f_a
                    t_b = tin0 + (tin1 - tin0) * f_b
                    t_end_num += 0.5 * (t_a + t_b) * (b_e - a_e)
                    t_end_den += (b_e - a_e)

        if seg_raw_h < MIN_SAMPLING_HOURS or seg_eff_h <= 1.0:
            continue

        avg_seg_dt = seg_dt_kh / seg_eff_h
        if avg_seg_dt < 5.0:
            # Túl kicsi kinti–benti hőmérséklet-különbség (átmeneti / nyári időszak)
            continue

        # Gázóra-alapú hasznos hő az összefüggő szakasz egészére (nem fűtési gáz levonásával)
        _, seg_gas_kwh = compute_gas_useful_heat_kwh(seg_gas_w_m3, seg_eff_h, gas_params)

        # Központi hőösszegzés: ha a gázóra és a vízkör ugyanannak a kazánnak a hőjét méri, csak az egyik számít bele
        if has_gas_cfg and not has_wood_cfg:
            if seg_water_kwh > 0.5 and seg_gas_kwh > 0.5:
                seg_central_kwh = seg_water_kwh
                gas_dedup_applied = True
            elif seg_water_kwh > 0.5:
                seg_central_kwh = seg_water_kwh
            else:
                seg_central_kwh = seg_gas_kwh
                if seg_gas_kwh > 0.05:
                    gas_meter_used = True
        elif has_wood_cfg and has_gas_cfg:
            if seg_water_kwh > 0.5 and seg_gas_kwh > 0.5:
                seg_central_kwh = max(seg_water_kwh, seg_gas_kwh)
                gas_dedup_applied = True
                gas_meter_used = True
            else:
                seg_central_kwh = seg_water_kwh + seg_gas_kwh
                if seg_gas_kwh > 0.05:
                    gas_meter_used = True
        else:
            seg_central_kwh = seg_water_kwh + seg_gas_kwh
            if seg_gas_kwh > 0.05:
                gas_meter_used = True

        seg_q_kwh = seg_central_kwh + seg_hvac_kwh

        t_in_start = (t_start_num / t_start_den) if t_start_den > 0.0 else seg[0][1]
        t_in_end = (t_end_num / t_end_den) if t_end_den > 0.0 else seg[-1][1]
        q_storage_kwh = (thermal_mass_kwh_k * (t_in_end - t_in_start)) if thermal_mass_kwh_k > 0.0 else 0.0
        net_heat_kwh = seg_q_kwh - q_storage_kwh

        total_net_heat_kwh += net_heat_kwh
        total_dt_kh += seg_dt_kh
        valid_period_hours += seg_raw_h
        estimated_hours += seg_est_h
        measured_hours += seg_meas_h
        valid_segments_count += 1
        longest_segment_hours = max(longest_segment_hours, seg_raw_h)

    measurement_incomplete = bool(cfg_unmeasured) or (unmeasured_snap_count > 0 and valid_period_hours < MIN_SAMPLING_HOURS)
    if unmeasured_snap_count > 0 and not unmeasured_reasons:
        unmeasured_reasons.append("A rögzített mintákban nem mért hőforrás aktív állapota szerepel")

    thermal_estimated = estimated_hours > 0.05
    if valid_period_hours >= MIN_SAMPLING_HOURS and total_dt_kh > 10.0 and total_net_heat_kwh > 0.0:
        raw_measured_h_wk: Optional[float] = round((1000.0 * total_net_heat_kwh) / total_dt_kh, 1)
    else:
        raw_measured_h_wk = None

    # Hiányos mérés esetén a mért érték nem számít bele a tényleges hőveszteségbe
    measured_h_wk = None if measurement_incomplete else raw_measured_h_wk

    model_deviation_pct = None
    if measured_h_wk is not None and h_model_wk > 10:
        model_deviation_pct = round(((measured_h_wk - h_model_wk) / h_model_wk) * 100.0, 1)

    active_dt_row = conn.execute("""
        SELECT AVG(supply_temp - return_temp) AS avg_water_dt
        FROM telemetry_snapshots
        WHERE supply_temp IS NOT NULL AND return_temp IS NOT NULL AND circuit_thermal_kw > 0.3
    """).fetchone()
    avg_active_water_dt = safe_float(active_dt_row["avg_water_dt"]) if active_dt_row else None

    preferred_7d_met = valid_period_hours >= 168.0
    if measurement_incomplete:
        confidence_level = "incomplete"
        confidence_label = "Hiányos hőmérés • A mért W/K nincs beépítve (nem mért hőtermelő miatt)"
    elif preferred_7d_met and measured_h_wk is not None:
        confidence_level = "high"
        est_tag = " (régi mintákból becsült COP-pal)" if thermal_estimated else ""
        confidence_label = f"7+ napos összefüggő mintavétel aktív ({round(valid_period_hours, 1)} óra){est_tag} • Empirikus H_wk beépítve"
    elif valid_period_hours >= MIN_SAMPLING_HOURS and measured_h_wk is not None:
        confidence_level = "valid_24h"
        est_tag = " • becsült COP" if thermal_estimated else ""
        confidence_label = f"24+ órás összefüggő bázis teljesítve ({round(valid_period_hours, 1)} óra{est_tag}; 7 napnál pontosabb)"
    elif min_24h_met:
        confidence_level = "collecting_24h"
        confidence_label = (
            f"Összefüggő 24 órás fűtési időszak (ΔT ≥ 5 K) még nem gyűlt össze ({hours_sampled} óra összesen)"
        )
    else:
        confidence_level = "collecting_24h"
        confidence_label = (
            f"24 órás összefüggő mintavétel folyamatban ({hours_sampled} / 24,0 óra • még ~{hours_remaining_24h} óra a mérvadó értékig)"
        )

    if thermal_estimated and measured_hours > 0.05:
        thermal_source_label = "Vegyes (tárolt hő + régi mintákból becsült COP)"
    elif thermal_estimated:
        thermal_source_label = "Becsült (régi mintákból, COP-pal)"
    elif gas_meter_used and measured_hours > 0.05:
        thermal_source_label = "Mért / számolt fűtési hő (gázóra + villamos/vízkör)"
    elif measured_hours > 0.05:
        thermal_source_label = "Mért / számolt fűtési hő (hvac_thermal_kw)"
    else:
        thermal_source_label = "Nincs elegendő összefüggő fűtési időszak"

    gains_note = (
        "A mért érték a napsütés és a belső hőforrások (emberek, háztartási gépek) hőnyereségét nem tartalmazza, "
        "ezért napsütéses vagy aktív napokon kisebb lehet a tényleges épület-hőveszteségnél."
    )

    self_sufficiency_avg_pct = None
    if tot_house_cons_kwh > 0.1:
        self_sufficiency_avg_pct = round(
            min(100.0, max(0.0, ((tot_house_cons_kwh - tot_grid_imp_kwh) / tot_house_cons_kwh) * 100.0)), 1
        )

    return {
        "samples_count": samples_count,
        "days_count": days_count,
        "hours_sampled": hours_sampled,
        "min_sampling_hours": MIN_SAMPLING_HOURS,
        "hours_remaining_24h": hours_remaining_24h,
        "progress_24h_pct": progress_24h_pct,
        "min_24h_met": min_24h_met and valid_period_hours >= MIN_SAMPLING_HOURS,
        "preferred_7d_met": preferred_7d_met,
        "first_ts": agg["first_ts"] if agg else None,
        "last_ts": agg["last_ts"] if agg else None,
        "confidence_level": confidence_level,
        "confidence_label": confidence_label,
        "empirical_hours": round(valid_period_hours, 1),
        "valid_segments_count": valid_segments_count,
        "longest_segment_hours": round(longest_segment_hours, 1),
        "measured_h_wk": measured_h_wk,
        "raw_measured_h_wk": raw_measured_h_wk,
        "measurement_incomplete": measurement_incomplete,
        "measurement_incomplete_reasons": unmeasured_reasons,
        "thermal_estimated": thermal_estimated,
        "thermal_source_label": thermal_source_label,
        "gas_meter_used": gas_meter_used,
        "gas_dedup_applied": gas_dedup_applied,
        "gains_note": gains_note,
        "model_deviation_pct": model_deviation_pct,
        "averages": {
            "outdoor_temp": round(float(agg["avg_out"]), 1) if (agg and agg["avg_out"] is not None) else None,
            "min_outdoor_temp": round(float(agg["min_out"]), 1) if (agg and agg["min_out"] is not None) else None,
            "max_outdoor_temp": round(float(agg["max_out"]), 1) if (agg and agg["max_out"] is not None) else None,
            "indoor_temp": round(float(agg["avg_in"]), 1) if (agg and agg["avg_in"] is not None) else None,
            "buffer_temp": round(float(agg["avg_buf"]), 1) if (agg and agg["avg_buf"] is not None) else None,
            "supply_temp": round(float(agg["avg_sup"]), 1) if (agg and agg["avg_sup"] is not None) else None,
            "return_temp": round(float(agg["avg_ret"]), 1) if (agg and agg["avg_ret"] is not None) else None,
            "active_water_dt": round(avg_active_water_dt, 1) if avg_active_water_dt is not None else None,
            "building_loss_kw": round(float(agg["avg_loss_kw"]), 2) if (agg and agg["avg_loss_kw"] is not None) else None,
            "circuit_thermal_kw": round(float(agg["avg_circuit_kw"]), 2) if (agg and agg["avg_circuit_kw"] is not None) else None,
            "pv_power_w": round(float(agg["avg_pv_w"]), 0) if (agg and agg["avg_pv_w"] is not None) else None,
            "house_load_w": round(float(agg["avg_house_w"]), 0) if (agg and agg["avg_house_w"] is not None) else None,
            "battery_soc": round(float(agg["avg_soc"]), 0) if (agg and agg["avg_soc"] is not None) else None,
        },
        "cumulative_kwh": {
            "heat_loss_kwh": round(tot_heat_loss_kwh, 2),
            "heating_delivered_kwh": round(tot_heating_deliv_kwh, 2),
            "pv_generated_kwh": round(tot_pv_gen_kwh, 2),
            "house_consumed_kwh": round(tot_house_cons_kwh, 2),
            "grid_import_kwh": round(tot_grid_imp_kwh, 2),
            "grid_export_kwh": round(tot_grid_exp_kwh, 2),
            "hvac_elec_kwh": round(tot_hvac_elec_kwh, 2),
            "gas_consumed_m3": round(tot_gas_consumed_m3, 2),
            "gas_thermal_kwh": round(tot_gas_thermal_kwh, 2),
            "self_sufficiency_pct": self_sufficiency_avg_pct,
        },
    }


def _resolve_pv_kwp(solar_cfg: Dict[str, Any], conn: sqlite3.Connection) -> float:
    for key in ("pv_kwp", "panel_kwp", "peak_power_kw", "system_power_kw", "total_kwp", "installed_kwp", "kwp", "solar_kwp"):
        val = safe_float(solar_cfg.get(key))
        if val is not None and val > 0:
            return val
    for tbl in ("solar_config", "solar_settings", "pv_config"):
        try:
            exists = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (tbl,)).fetchone()
            if exists:
                row = conn.execute(f"SELECT * FROM {tbl} LIMIT 1").fetchone()
                if row:
                    rd = dict(row)
                    for key in ("pv_kwp", "panel_kwp", "peak_power_kw", "system_power_kw", "total_kwp", "installed_kwp", "kwp"):
                        val = safe_float(rd.get(key))
                        if val is not None and val > 0:
                            return val
        except sqlite3.Error:
            continue
    return 0.0


def _build_recommendations(
    sys_cal: Dict[str, Any],
    hvac_p: Dict[str, Any],
    building_cfg: Dict[str, Any],
    rooms_list: List[Dict[str, Any]],
    room_ranking: List[Dict[str, Any]],
    openings_diag: Dict[str, Any],
    manifold_links_count: int,
    water_emitters_count: int,
    solar_cfg: Dict[str, Any],
    generators: List[Dict[str, Any]],
    sampling: Dict[str, Any],
    heated_area_m2: float,
    h_wall_part: float,
    h_roof_part: float,
    h_floor_part: float,
    h_effective_wk: float,
    annual_net_heat_kwh: float,
    pv_kwp: float,
    economics: Dict[str, Any],
    investments_map: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    recs: List[Dict[str, Any]] = []
    blended_price = safe_float(economics.get("blended_ft_per_kwh")) or 19.0
    wood_price = safe_float(economics.get("wood_ft_per_kwh")) or blended_price

    if not sampling.get("min_24h_met"):
        recs.append({
            "rec_key": "sampling_24h",
            "investable": False,
            "priority": "medium",
            "category": "Mintavételi Időablak (Min. 24 óra)",
            "title": f"Még {sampling.get('hours_remaining_24h', 24)} óra folyamatos mintavétel szükséges a mérvadó bázishoz",
            "problem": (
                f"Jelenleg {sampling.get('hours_sampled', 0)} órányi mintavétel áll rendelkezésre a minimum 24,0 órából "
                f"({sampling.get('progress_24h_pct', 0)}%). A rövid időablakban egyetlen felfűtési vagy szellőztetési ciklus is eltolhatja a mért hőveszteséget."
            ),
            "action": (
                "Hagyd futni a háttér-mintavételezőt legalább 24 órán át (hideg és enyhe napokon is), "
                "majd az Újraszámítás gombbal frissítsd a kalibrált épületfizikai bázist."
            ),
            "saving_label": "Megbízható, tranziens-mentes napi és szezonális bázis",
            "saved_kwh_y": 0,
            "annual_saving_ft": 0,
            "impact_score": 95,
        })

    if heated_area_m2 <= 1.0:
        recs.append({
            "rec_key": "missing_area",
            "investable": False,
            "priority": "high",
            "category": "Adatminőség",
            "title": "Helyiségek alapterületének rögzítése szükséges",
            "problem": "Jelenleg nincs rögzített fűtött alapterület (m²), így a fajlagos mutatók csak becsült értékek.",
            "action": "A Beállítások → Épület & Helyiségek fülön add meg a szobák alapterületét és belmagasságát.",
            "saving_label": "Pontos m²-alapú energetikai besorolás",
            "saved_kwh_y": 0,
            "annual_saving_ft": 0,
            "impact_score": 100,
        })
        return recs

    u_wall = safe_float(sys_cal.get("u_wall_wm2k"))
    u_roof = safe_float(sys_cal.get("u_roof_wm2k"))
    u_floor = safe_float(sys_cal.get("u_floor_wm2k"))
    h_win = safe_float(sys_cal.get("h_windows_wk")) or 0.0
    h_vent = safe_float(sys_cal.get("h_ventilation_wk")) or 0.0
    h_plinth = safe_float(sys_cal.get("h_plinth_wk")) or 0.0
    tau_h = safe_float(sys_cal.get("building_time_constant_h")) or 0.0
    buf_vol = safe_float(sys_cal.get("buffer_volume_l")) or 0.0
    buf_standby_wk = safe_float(sys_cal.get("buffer_standby_loss_wk")) or 0.0

    plinth_ins_cm = safe_float(building_cfg.get("plinth_insulation_cm")) or 0.0
    floor_ins_cm = safe_float(building_cfg.get("floor_insulation_cm")) or 0.0

    # 1. Külső falazat
    if u_wall is not None and u_wall > U_TARGETS["wall"] and h_wall_part > 0.1:
        is_poor = u_wall > U_TARGETS["wall"] * 1.35
        target_goal = 0.20 if u_wall <= 0.32 else U_TARGETS["wall"]
        excess_ratio = max(0.0, (u_wall - target_goal) / u_wall)
        saved_wk = round(h_wall_part * excess_ratio, 1)
        saved_kwh_y = round((saved_wk * SEASONAL_HEATING_DEGREE_DAYS * 24.0) / 1000.0, 0)
        wall_share = round((h_wall_part / h_effective_wk) * 100.0, 1) if h_effective_wk > 0 else 0.0
        recs.append(attach_roi_to_rec({
            "rec_key": "facade",
            "investable": True,
            "priority": "high" if is_poor else "medium",
            "category": "Épületburok • Homlokzat",
            "title": f"Külső falazat hőszigetelésének javítása (jelenlegi U = {u_wall:.2f} W/m²K)",
            "problem": (
                f"A falazat hőátbocsátási tényezője meghaladja a {U_TARGETS['wall']:.2f} W/m²K KNE követelményt, "
                f"és a teljes épület-hőveszteség {wall_share}%-át ({round(h_wall_part, 1)} W/K) adja. "
                "A hidegebb belső falfelület rontja a hőérzetet, ezért magasabb levegőhőmérsékletet igényel ugyanaz a komfort."
            ),
            "action": (
                "15–20 cm grafitos EPS vagy páraáteresztő kőzetgyapot homlokzati rendszer (a sarkoknál, koszorúnál és ablak-káváknál "
                "folyamatos hőhídmentes zárással) jelentősen növeli a falak belső hőtároló képességét is."
            ),
            "saving_label": f"~{saved_wk} W/K csökkenés • ~{int(saved_kwh_y):,} kWh/év fűtési megtakarítás".replace(",", " "),
            "saved_kwh_y": saved_kwh_y,
            "impact_score": min(98, int((76 if is_poor else 58) + saved_kwh_y / 180)),
        }, investments_map, blended_price))

    # 2. Zárófödém / Tető
    if u_roof is not None and u_roof > U_TARGETS["roof"] and h_roof_part > 0.1:
        is_poor = u_roof > U_TARGETS["roof"] * 1.35
        target_goal = 0.12 if u_roof <= 0.24 else U_TARGETS["roof"]
        excess_ratio = max(0.0, (u_roof - target_goal) / u_roof)
        saved_wk = round(h_roof_part * excess_ratio, 1)
        saved_kwh_y = round((saved_wk * SEASONAL_HEATING_DEGREE_DAYS * 24.0) / 1000.0, 0)
        roof_share = round((h_roof_part / h_effective_wk) * 100.0, 1) if h_effective_wk > 0 else 0.0
        extra_cm = "10–15 cm" if not is_poor else "25–30 cm"
        recs.append(attach_roi_to_rec({
            "rec_key": "roof",
            "investable": True,
            "priority": "high" if is_poor else "medium",
            "category": "Épületburok • Zárófödém (Javítható)",
            "title": f"Zárófödém hőszigetelésének kiegészítése (U = {u_roof:.2f} W/m²K, {roof_share}% veszteség)",
            "problem": (
                f"A födém U-értéke ({u_roof:.2f} W/m²K) a {U_TARGETS['roof']:.2f} W/m²K KNE határ felett áll, "
                f"és a nagy felület + a felfelé szálló meleg levegő miatt a teljes hőveszteség {roof_share}%-át ({round(h_roof_part, 1)} W/K) teszi ki."
            ),
            "action": (
                f"Keresztirányú (hézagátfedő) +{extra_cm} kőzetgyapot, üveggyapot vagy fújt cellulóz terítése a padlásfödémre "
                "(cél: U ≤ 0,12 W/m²K), valamint a padlásfeljáró légtömör, szigetelt zárása. Általában ez a leggyorsabban megtérülő beavatkozás."
            ),
            "saving_label": f"~{saved_wk} W/K csökkenés • ~{int(saved_kwh_y):,} kWh/év megtakarítás (U ≈ {target_goal:.2f})".replace(",", " "),
            "saved_kwh_y": saved_kwh_y,
            "impact_score": min(96, int((75 if is_poor else 64) + saved_kwh_y / 160)),
        }, investments_map, blended_price))

    # 3. Padló & Lábazat
    floor_needs_fix = u_floor is not None and u_floor > U_TARGETS["floor"] and h_floor_part > 0.1
    plinth_needs_fix = (h_plinth > 20.0) and (plinth_ins_cm < 8.0)

    if floor_needs_fix or plinth_needs_fix:
        is_poor = (
            (u_floor is not None and u_floor > U_TARGETS["floor"] * 1.55)
            or (plinth_needs_fix and h_plinth > 35.0)
        )
        floor_saved_wk = 0.0
        if floor_needs_fix and u_floor is not None and u_floor > 0:
            floor_saved_wk = max(0.0, h_floor_part * ((u_floor - U_TARGETS["floor"]) / u_floor))
        plinth_saved_wk = max(0.0, h_plinth * 0.65) if plinth_needs_fix else 0.0

        saved_wk = round(max(4.0, floor_saved_wk + plinth_saved_wk), 1)
        saved_kwh_y = round((saved_wk * SEASONAL_HEATING_DEGREE_DAYS * 24.0) / 1000.0, 0)
        tot_fp_wk = h_floor_part + h_plinth
        fp_share = round((tot_fp_wk / h_effective_wk) * 100.0, 1) if h_effective_wk > 0 else 0.0
        u_txt = f"U = {u_floor:.2f} W/m²K vs. ≤ {U_TARGETS['floor']:.2f} cél" if u_floor is not None else "magas lábazati hőhíd"

        if floor_needs_fix and plinth_needs_fix:
            title = f"Padló- és lábazati hőszigetelés javítása ({u_txt}, {round(tot_fp_wk, 1)} W/K)"
            problem = (
                f"A padló ({u_txt}, jelenleg {floor_ins_cm:g} cm szigetelés) és a lábazat "
                f"({plinth_ins_cm:g} cm, hőhíd: {round(h_plinth, 1)} W/K) együtt {round(tot_fp_wk, 1)} W/K ({fp_share}%) "
                "folyamatos hőelvonást okoz a talaj és a fűtetlen alsó terek felé. Ez hideg padlófelületet eredményez, ami alulról hűti a helyiségeket."
            )
            action = (
                "10–12 cm zártcellás XPS lábazati hőszigetelés legalább 50–60 cm-rel a padlószint alá engedve, "
                "illetve fűtetlen pince/kazánház felett 10–15 cm mennyezeti EPS/kőzetgyapot szigetelés ragasztása (bontás nélkül is kivitelezhető)."
            )
        elif plinth_needs_fix:
            title = f"Lábazati hőhíd szigetelése ({round(h_plinth, 1)} W/K, jelenleg {plinth_ins_cm:g} cm)"
            problem = (
                f"A padló U-értéke már megfelelő, de a lábazati hőhíd ({round(h_plinth, 1)} W/K) "
                "továbbra is számottevő hőelvonást okoz a külső falak tövénél és a padlószéleken."
            )
            action = (
                "8–12 cm zártcellás XPS lábazati hőszigetelés legalább 50–60 cm-rel a padlószint alá engedve "
                "jelentősen csökkenti a fal–padló csomópont lehűlését."
            )
        else:
            title = f"Padló / pincefödém hőszigetelésének javítása ({u_txt}, {round(h_floor_part, 1)} W/K)"
            problem = (
                f"A lábazati szigetelés ({plinth_ins_cm:g} cm, hőhíd: {round(h_plinth, 1)} W/K) már alacsony szinten tartja a peremveszteséget, "
                f"de a padlószerkezet ({u_txt}, jelenleg {floor_ins_cm:g} cm) még {round(h_floor_part, 1)} W/K veszteséget jelent."
            )
            action = (
                "Fűtetlen pince/kazánház mennyezetére 10–15 cm EPS vagy kőzetgyapot szigetelés ragasztása "
                "(bontás nélkül kivitelezhető), padlófelújításkor pedig legalább 10–12 cm lépésálló EPS/PIR beépítése."
            )

        recs.append(attach_roi_to_rec({
            "rec_key": "floor_plinth",
            "investable": True,
            "priority": "high" if is_poor else "medium",
            "category": "Épületburok • Padló & Lábazat",
            "title": title,
            "problem": problem,
            "action": action,
            "saving_label": f"~{saved_wk} W/K csökkenés • ~{int(saved_kwh_y):,} kWh/év megtakarítás + jobb padlókomfort".replace(",", " "),
            "saved_kwh_y": saved_kwh_y,
            "impact_score": min(93, int((76 if is_poor else 58) + saved_kwh_y / 170)),
        }, investments_map, blended_price))

    # 4. Helyiségszintű gyenge nyílászárók
    weak_openings = openings_diag.get("weak_entries") or []
    if weak_openings:
        by_room: Dict[str, List[Dict[str, Any]]] = {}
        for we in weak_openings:
            by_room.setdefault(we["room_name"], []).append(we)

        top_rooms = list(by_room.items())[:5]
        room_list_str = ", ".join(rname for rname, _ in top_rooms)
        detail_bits = []
        tot_saved_wk = 0.0
        max_u = 0.0
        for rname, items in top_rooms:
            sub_parts = []
            for it in items[:3]:
                tot_saved_wk += float(it.get("saved_wk") or 0.0)
                qty = int(round(float(it.get("quantity") or 1)))
                qty_prefix = f"{qty}× " if qty > 1 else ""
                if it.get("u_value") is not None:
                    max_u = max(max_u, float(it["u_value"]))
                    sub_parts.append(f"{qty_prefix}{it['opening_name']} (U = {it['u_value']:.2f} W/m²K)")
                elif it.get("room_win_wk") is not None:
                    sub_parts.append(f"{qty_prefix}{it['opening_name']} ({it['room_win_wk']} W/K)")
            detail_bits.append(f"{rname}: " + ", ".join(sub_parts))

        tot_saved_wk = round(max(0.2, tot_saved_wk), 1)
        saved_kwh_y = round((tot_saved_wk * SEASONAL_HEATING_DEGREE_DAYS * 24.0) / 1000.0, 0)
        is_very_poor = max_u >= 2.2
        recs.append(attach_roi_to_rec({
            "rec_key": "windows",
            "investable": True,
            "priority": "high" if is_very_poor else "medium",
            "category": "Nyílászárók • Helyiség diagnosztika",
            "title": f"Gyengébb szigetelésű nyílászárók javítása / cseréje ({room_list_str})",
            "problem": (
                f"Bár az egész házra vetített ablakveszteség aránya mérsékelt ({round((h_win / h_effective_wk) * 100.0, 1) if h_effective_wk > 0 else 0}%), "
                f"egyes helyiségekben a nyílászárók a KNE referencia határ felett veszítenek hőt: "
                + "; ".join(detail_bits)
                + ". Ezek lokális hideg-leáramlást, huzatérzetet és párásodást okoznak."
            ),
            "action": (
                "Rövid távon EPDM gumitömítés-csere, vasalat- és záródási erő beszabályozása, valamint belső/külső kávák szigetelése; "
                "tartós megoldásként 3 rétegű melegperemes üvegezésre (Ug ≤ 0,6 / Uw ≤ 0,9 W/m²K) vagy hőszigetelt nyílászáróra érdemes váltani."
            ),
            "saving_label": f"~{tot_saved_wk} W/K csökkenés • ~{int(saved_kwh_y):,} kWh/év + huzatmentes komfort".replace(",", " "),
            "saved_kwh_y": saved_kwh_y,
            "impact_score": min(88, int((74 if is_very_poor else 63) + saved_kwh_y / 140)),
        }, investments_map, blended_price))

    # 5. Összház-szintű nyílászáró arány
    if h_effective_wk > 0 and (h_win / h_effective_wk) >= 0.20:
        win_share_pct = round((h_win / h_effective_wk) * 100.0, 0)
        saved_wk = round(h_win * 0.35, 1)
        saved_kwh_y = round((saved_wk * SEASONAL_HEATING_DEGREE_DAYS * 24.0) / 1000.0, 0)
        recs.append(attach_roi_to_rec({
            "rec_key": "windows_share",
            "investable": True,
            "priority": "high" if win_share_pct >= 28 else "medium",
            "category": "Nyílászárók • Összfelület",
            "title": f"Nyílászárók hőveszteség-aránya magas ({int(win_share_pct)}%, {round(h_win, 1)} W/K)",
            "problem": "Az épület teljes hőveszteségének jelentős része az üvegfelületeken és tokokon távozik.",
            "action": "3 rétegű melegperemes üvegezés (Ug ≤ 0,6 W/m²K), hőszigetelt redőnytok-lezárás és külső árnyékolás (éjszakai hőmegtartáshoz).",
            "saving_label": f"~{saved_wk} W/K csökkenés • ~{int(saved_kwh_y):,} kWh/év megtakarítás".replace(",", " "),
            "saved_kwh_y": saved_kwh_y,
            "impact_score": min(90, int(52 + saved_kwh_y / 140)),
        }, investments_map, blended_price))

    # 6. Szellőztetés
    if h_effective_wk > 0 and (h_vent / h_effective_wk) >= 0.20:
        vent_pct = round((h_vent / h_effective_wk) * 100.0, 1)
        saved_wk = round(h_vent * 0.55, 1)
        saved_kwh_y = round((saved_wk * SEASONAL_HEATING_DEGREE_DAYS * 24.0) / 1000.0, 0)
        recs.append(attach_roi_to_rec({
            "rec_key": "ventilation",
            "investable": True,
            "priority": "medium" if vent_pct >= 24.0 else "low",
            "category": "Szellőztetés & Légzárás",
            "title": f"Szellőztetési hőveszteség mérséklése ({vent_pct}%, {round(h_vent, 1)} W/K)",
            "problem": (
                f"A filtráció és a szellőztetés {round(h_vent, 1)} W/K ({vent_pct}%) hőveszteséget jelent. "
                "A hosszan bukóra nyitott ablak lehűti a falkávákat és a bútorokat, ami után a fűtésnek többletenergiával kell visszafűtenie."
            ),
            "action": (
                "Bukó helyett napi 3–4× 3–5 perces intenzív kereszthuzatos szellőztetés (nyitásérzékelőhöz kötött fűtés-szüneteltetéssel), "
                "hosszabb távon egyhelyiséges vagy központi hővisszanyerős szellőztető (HRV, 75–85% hatásfok)."
            ),
            "saving_label": f"Akár {saved_wk} W/K csökkenés • ~{int(saved_kwh_y):,} kWh/év megtakarítás".replace(",", " "),
            "saved_kwh_y": saved_kwh_y,
            "impact_score": 66 if vent_pct >= 24.0 else 54,
        }, investments_map, blended_price))

    # 7. Pufferszivattyú indítási küszöb
    pump_start_c = (
        safe_float(hvac_p.get("buffer_pump_start_temp"))
        or safe_float(hvac_p.get("pump_start_temp"))
        or 34.0
    )
    min_return_c = (
        safe_float(hvac_p.get("min_usable_return_temp"))
        or safe_float(hvac_p.get("min_return_temp"))
        or 29.0
    )
    avg_water_dt = safe_float((sampling.get("averages") or {}).get("active_water_dt"))

    if buf_vol >= 200:
        margin_k = round(pump_start_c - min_return_c, 1)
        suggested_up = round(min(42.0, max(pump_start_c + 2.0, min_return_c + 7.0)), 0)
        est_pump_saved_kwh = round((economics.get("wood_heat_kwh") or annual_net_heat_kwh) * 0.04, 0)
        recs.append(attach_roi_to_rec({
            "rec_key": "pump_tuning",
            "investable": True,
            "priority": "medium",
            "category": "Gépészet • Puffer Vezérlés",
            "title": f"Pufferszivattyú indítási küszöb ({pump_start_c:.0f} °C) és rétegződés finomhangolása",
            "problem": (
                f"A pufferszivattyú jelenleg {pump_start_c:.0f} °C-nál indul, míg a fancoilok aktív visszatérő retesze {min_return_c:.0f} °C "
                f"(különbség: {margin_k:.1f} K). Alacsony indítási küszöbnél a szivattyú hosszú ideig csak langyos vizet forgat: "
                "villamos energiát fogyaszt, összekeveri a puffer rétegződését, miközben a fancoilok még nem tudnak aktív fokozatba lépni."
            ),
            "action": (
                f"Fűtési csúcsidőben érdemes a szivattyú-indítási küszöböt {int(suggested_up)}–{int(suggested_up + 2)} °C közé emelni "
                "(a visszatérő retesz felett 7–9 K tartalékkal) a tisztább rétegződésért és kevesebb üresjáratért. "
                "Átmeneti, enyhe napokon viszont a jelenlegi ~34 °C-os küszöb segít kinyerni a puffer maradékhőjét."
            ),
            "saving_label": "4–8% jobb puffer-rétegződés • kevesebb üresjárati szivattyúüzem",
            "saved_kwh_y": est_pump_saved_kwh,
            "impact_score": 68,
        }, investments_map, wood_price))

    # 8. Osztó-gyűjtő térfogatáram és hidraulikai beszabályozás
    has_manifold = bool(sys_cal.get("has_manifold_flow"))
    tot_flow_lpm = safe_float(sys_cal.get("manifold_total_flow_lpm")) or safe_float(hvac_p.get("heating_circuit_flow_lpm")) or 0.0
    circ_cnt = int(sys_cal.get("manifold_circuits_count") or hvac_p.get("active_circuits_count") or 0)

    if has_manifold or tot_flow_lpm > 0:
        top_room = room_ranking[0] if room_ranking else None
        low_room = room_ranking[-1] if len(room_ranking) >= 2 else None
        dt_diag = ""
        flow_action = ""

        if avg_water_dt is not None:
            if avg_water_dt < 4.0:
                dt_diag = f"A mért aktív előremenő–visszatérő ΔT alacsony ({avg_water_dt:.1f} K), ami túl nagy térfogatáramra utal."
                flow_action = (
                    "Csökkentsd az osztó-gyűjtőn az áramlást körönként ~0,5–1,0 L/perccel (vagy válts alacsonyabb szivattyúfokozatra), "
                    "hogy a ΔT az optimális 5–8 K sávba kerüljön: így kíméled a puffer rétegződését és csökken a szivattyú áramfelvétele."
                )
            elif avg_water_dt > 10.0:
                dt_diag = f"A mért aktív előremenő–visszatérő ΔT magas ({avg_water_dt:.1f} K), ami szűk vagy fojtott térfogatáramra utal."
                flow_action = (
                    "Nyiss rá az osztó-gyűjtőn +0,5–1,0 L/perccel a legnagyobb hőigényű körökön, hogy a ΔT 6–8 K közé csökkenjen: "
                    "ezzel nő a hőleadók közepes vízhőmérséklete és alacsonyabb pufferhőfokon is kifűthetők a szobák."
                )
            else:
                dt_diag = f"A mért aktív előremenő–visszatérő ΔT jó tartományban van ({avg_water_dt:.1f} K)."
                flow_action = "Az egyes helyiségek eltérő hőveszteségéhez hangold finomra a köröket: "
        else:
            dt_diag = (
                f"Jelenlegi beállított térfogatáram: {tot_flow_lpm:.1f} L/perc ({max(1, circ_cnt)} kör). "
                "Az egyforma körönkénti áramlás túlmelegítheti a kisebb veszteségű szobákat, míg a nagyobb hőigényűek lemaradnak."
            )
            flow_action = "Hidraulikai beszabályozással oszd el a térfogatáramot a szobák valós hőigénye szerint: "

        if top_room and low_room and top_room["room_id"] != low_room["room_id"]:
            flow_action += (
                f"a legnagyobb fajlagos veszteségű helyiség ({top_room['name']}, {top_room['specific_wk_m2']} W/m²K) körén "
                f"adj nagyobb átfolyást (+0,5–1 L/perc), míg az alacsonyabb igényű körökön ({low_room['name']}, {low_room['specific_wk_m2']} W/m²K) "
                "fojts vissza 0,5 L/perccel."
            )

        if has_manifold and water_emitters_count > 0 and manifold_links_count < water_emitters_count:
            flow_action += (
                f" (Tipp: a Beállítások → Helyiségek fülön rendeld hozzá a vízoldali hőleadókat a pontos osztó-gyűjtő körökhöz — "
                f"jelenleg {manifold_links_count}/{water_emitters_count} rögzítve.)"
            )

        est_hyd_saved_kwh = round(annual_net_heat_kwh * 0.03, 0)
        recs.append(attach_roi_to_rec({
            "rec_key": "manifold_balance",
            "investable": True,
            "priority": "medium" if (avg_water_dt is not None and (avg_water_dt < 4.0 or avg_water_dt > 10.0)) else "low",
            "category": "Gépészet • Osztó-gyűjtő & Hidraulika",
            "title": f"Osztó-gyűjtő áramlás ({tot_flow_lpm:.1f} L/perc) és körök hidraulikai beszabályozása",
            "problem": dt_diag,
            "action": flow_action,
            "saving_label": "Egyenletesebb szobahőmérséklet • optimális 5–8 K ΔT és rétegződés",
            "saved_kwh_y": est_hyd_saved_kwh,
            "impact_score": 65 if (avg_water_dt is not None and (avg_water_dt < 4.0 or avg_water_dt > 10.0)) else 56,
        }, investments_map, blended_price))

    # 9. Puffertartály hőszigetelése
    if buf_vol >= 300 and buf_standby_wk > 3.0:
        extra_standby_kwh = round(max(150.0, ((buf_standby_wk - 2.2) * 35.0 * 24.0 * 180.0) / 1000.0), 0)
        is_high_loss = buf_standby_wk >= 4.5
        recs.append(attach_roi_to_rec({
            "rec_key": "buffer_insulation",
            "investable": True,
            "priority": "medium" if is_high_loss else "low",
            "category": "Gépészet • Puffertartály",
            "title": f"Puffertartály ({int(buf_vol)} L) hőszigetelésének megerősítése ({round(buf_standby_wk, 2)} W/K)",
            "problem": (
                f"A tartály készenléti hővesztesége ({round(buf_standby_wk, 2)} W/K) jelentősen meghaladja a korszerű 2,0–2,2 W/K értéket. "
                "A hő legnagyobb része a tartály tetején, a szigeteletlen csonkokon, csőcsatlakozásokon és gravitációs mikro-cirkuláción távozik."
            ),
            "action": (
                "Kiegészítő 10 cm kőzetgyapot/PUR köpeny (különösen a felső kupolán), a csőcsonkok hőszifonos / héjszigeteléses burkolása, "
                "és rugós visszacsapó szelep ellenőrzése a gravitációs visszahűlés megállítására."
            ),
            "saving_label": f"~{int(extra_standby_kwh):,} kWh/fűtési szezon megtakarítás".replace(",", " "),
            "saved_kwh_y": extra_standby_kwh,
            "impact_score": 69 if is_high_loss else 55,
        }, investments_map, wood_price))

    # 10. PV + Hőszivattyú / Klíma Szinergia
    rec_gen_flags = classify_heat_generators(generators)
    has_ac_or_hp = rec_gen_flags["has_ac"]
    if pv_kwp > 0.5 and has_ac_or_hp:
        unused_winter_pv = max(
            0.0,
            (safe_float(economics.get("pv_avail_heating_elec_kwh")) or 0.0)
            - (safe_float(economics.get("pv_used_heating_elec_kwh")) or 0.0),
        )
        shiftable_heat_kwh = round(min(annual_net_heat_kwh * 0.12, max(600.0, unused_winter_pv * 2.5)), 0)
        gas_price = safe_float(economics.get("gas_ft_per_kwh")) or blended_price
        displaced_fuel_price = gas_price if (rec_gen_flags["has_gas"] and not rec_gen_flags["has_wood"]) else wood_price
        recs.append(attach_roi_to_rec({
            "rec_key": "pv_ac_synergy",
            "investable": True,
            "priority": "medium",
            "category": "PV + Klíma/Hőszivattyú Szinergia",
            "title": f"Napelemes többlettermelés ({pv_kwp:.1f} kWp) célzott fűtési hasznosítása",
            "problem": (
                f"Napos átmeneti és téli napokon a napelemes többlet olcsóbban tárolható az épület hőtároló tömegében "
                f"(τ = {round(tau_h, 1)} óra) a klímákkal (COP ~3–4), mint hálózatra visszatáplálva."
            ),
            "action": (
                "HA automatizmussal indítsd el a klímás rásegítést (+1,0–1,5 °C előfűtés) napközben, amikor a PV termelés meghaladja "
                "a ház terhelését és az akkumulátor töltöttsége magas — így este kevesebb kazán- vagy gázüzem szükséges."
            ),
            "saving_label": f"~{int(shiftable_heat_kwh):,} kWh/év tüzelőanyag-kiváltás napos téli/átmeneti napokon".replace(",", " "),
            "saved_kwh_y": shiftable_heat_kwh,
            "impact_score": 74,
        }, investments_map, max(1.0, displaced_fuel_price - 2.0)))

    # 11. Empirikus telemetria diagnosztika (hiányos mérés + eltérés kiértékelése)
    if sampling.get("measurement_incomplete"):
        reasons_txt = "; ".join(sampling.get("measurement_incomplete_reasons") or ["nem mért hőtermelő"])
        recs.append({
            "rec_key": "measurement_incomplete",
            "investable": False,
            "priority": "medium",
            "category": "Telemetria • Hiányos hőmérés",
            "title": "A mért hőveszteség (W/K) hiányos hőmérés miatt nincs beépítve",
            "problem": (
                f"A rendszerben nem minden fűtési hőforrás mérhető közvetlenül ({reasons_txt}). "
                "Emiatt a mért W/K érték mesterségesen alacsony lenne, ezért az elemzés kizárólag az épületfizikai modellel számol."
            ),
            "action": (
                "Vízoldali kazánhoz rendelj előremenő és visszatérő hőmérőt, gázkazánhoz gázóraállás (gas_meter) entitást (HA Entitások), "
                "helyi hőtermelőkhöz pedig párosíts fogyasztásmérőt vagy termosztát/kapcsoló entitást."
            ),
            "saving_label": "Torzításmentes épületfizikai alapbázis megőrzése",
            "saved_kwh_y": 0,
            "annual_saving_ft": 0,
            "impact_score": 86,
        })

    dev = sampling.get("model_deviation_pct")
    if (not sampling.get("measurement_incomplete")) and sampling.get("min_24h_met") and dev is not None and abs(dev) >= 15.0:
        est_note = " (régi mintákból becsült COP-pal)" if sampling.get("thermal_estimated") else ""
        if dev > 0:
            recs.append({
                "rec_key": "telemetry_deviation",
                "investable": False,
                "priority": "high",
                "category": "24h+ Telemetria Diagnosztika",
                "title": f"A mért hőveszteség {dev}%-kal magasabb a számított modellnél{est_note}",
                "problem": (
                    f"A {sampling['empirical_hours']} órányi összefüggő fűtési időszak alapján a mért hőveszteség ({sampling['measured_h_wk']} W/K) "
                    "meghaladja az elméleti épületfizikai modellt. Ez rejtett hőhídra, fokozott filtrációra vagy nem mért melléktér-hőelvonásra utal."
                ),
                "action": (
                    "Ellenőrizd a padlásfeljárót, a nyílászárók légzárását, a csővezetékek szigetelését a fűtetlen terekben, "
                    "és hideg reggelen hőkamerával vagy infra-hőmérővel mérd meg a falfelületek sarkait."
                ),
                "saving_label": "Összefüggő fűtési időszakra kalibrált diagnosztika",
                "saved_kwh_y": 0,
                "annual_saving_ft": 0,
                "impact_score": 92,
            })
        else:
            recs.append({
                "rec_key": "telemetry_gains_info",
                "investable": False,
                "priority": "low",
                "category": "Telemetria • Napsütés & Belső hőnyereség",
                "title": f"A mért hőveszteség {abs(dev)}%-kal alacsonyabb a modellnél{est_note}",
                "problem": (
                    f"A {sampling['empirical_hours']} órányi összefüggő időszak alapján mért érték ({sampling['measured_h_wk']} W/K) "
                    "alacsonyabb az elméleti modellnél. A mért hőmérleg nem tartalmazza a napsütés és a belső hőforrások "
                    "(emberek, háztartási gépek, főzés) hőnyereségét, illetve a klíma valós COP-ja eltérhet a becsülttől."
                ),
                "action": (
                    "Borult, hidegebb 7+ napos időszak után vesd össze újra a mért és a számított értéket; "
                    "ha tartósan alacsonyabb marad, a tényleges szigetelés vagy légzárás jobb lehet a megadottnál."
                ),
                "saving_label": "Napsütés és belső hőnyereség figyelembevétele az összevetésnél",
                "saved_kwh_y": 0,
                "annual_saving_ft": 0,
                "impact_score": 45,
            })

    recs.sort(key=lambda x: x.get("impact_score", 0), reverse=True)
    return recs


@router.get("/analysis")
def get_building_energy_analysis(recalc: bool = True) -> Dict[str, Any]:
    conn = get_db()
    try:
        ensure_calibration_tables(conn)
        ensure_opening_schema(conn)
        ensure_hvac_power_tables(conn)
        ensure_roi_tables(conn)
        ensure_energy_cost_tables(conn)
    finally:
        conn.close()

    if recalc:
        run_full_calibration(include_ha_history=False)

    ctx = load_dashboard_context()
    static = ctx["static"]

    conn = get_db()
    try:
        sys_row = conn.execute("SELECT * FROM calibrated_system_params WHERE id = 1").fetchone()
        if not sys_row:
            conn.close()
            run_full_calibration(include_ha_history=False)
            conn = get_db()
            sys_row = conn.execute("SELECT * FROM calibrated_system_params WHERE id = 1").fetchone()

        sys_cal = dict(sys_row) if sys_row else {}
        hvac_row = conn.execute("SELECT * FROM hvac_math_params WHERE id = 1").fetchone()
        hvac_p = dict(hvac_row) if hvac_row else {}

        building_cfg: Dict[str, Any] = {}
        try:
            b_row = conn.execute("SELECT * FROM building_settings LIMIT 1").fetchone()
            if b_row:
                building_cfg = dict(b_row)
        except sqlite3.Error:
            building_cfg = {}

        roi_cfg = load_roi_settings(conn)
        energy_cost_cfg = load_energy_cost_settings(conn)
        investments_map = load_roi_investments(conn)
        rooms_raw = static.get("rooms") or []
        generators = static.get("heat_generators") or []

        telemetry_mix = compute_telemetry_heating_mix(
            conn,
            ac_seasonal_cop=safe_float(roi_cfg.get("ac_seasonal_cop")) or 3.2,
            generators=generators,
            roi_cfg=roi_cfg,
        )

        room_cals = {
            int(r["room_id"]): dict(r)
            for r in conn.execute("SELECT * FROM calibrated_room_params").fetchall()
        }
        h_model_wk = safe_float(sys_cal.get("h_total_wk")) or 0.0
        thermal_mass_kwh_k = safe_float(sys_cal.get("thermal_mass_kwh_k")) or 0.0
        sampling = _analyze_telemetry_samples(
            conn,
            h_model_wk,
            thermal_mass_kwh_k,
            generators=generators,
            roi_cfg=roi_cfg,
        )
        solar_cfg = static.get("solar") or {}
        pv_kwp = _resolve_pv_kwp(solar_cfg, conn)
        openings_diag = _analyze_room_openings(conn, rooms_raw, room_cals, static)
        manifold_links_map = get_emitter_manifold_map(conn)
    finally:
        conn.close()

    heated_area_m2 = sum(
        safe_float(rc.get("area_m2")) or 0.0
        for rc in room_cals.values()
        if rc.get("is_heated", 1)
    )
    heated_volume_m3 = sum(
        safe_float(rc.get("volume_m3")) or 0.0
        for rc in room_cals.values()
        if rc.get("is_heated", 1)
    )

    h_envelope_wk = safe_float(sys_cal.get("h_envelope_wk")) or 0.0
    h_windows_wk = safe_float(sys_cal.get("h_windows_wk")) or 0.0
    h_vent_wk = safe_float(sys_cal.get("h_ventilation_wk")) or 0.0
    h_plinth_wk = safe_float(sys_cal.get("h_plinth_wk")) or 0.0
    tau_hours = safe_float(sys_cal.get("building_time_constant_h")) or 0.0
    solar_ap_m2 = safe_float(sys_cal.get("total_solar_aperture_m2")) or 0.0
    buf_vol_l = safe_float(sys_cal.get("buffer_volume_l")) or 0.0

    measured_h_wk = sampling.get("measured_h_wk")
    if (
        (not sampling.get("measurement_incomplete"))
        and sampling.get("min_24h_met")
        and measured_h_wk is not None
        and 20.0 <= float(measured_h_wk) <= 2000.0
        and h_model_wk > 0
    ):
        h_effective_wk = round(0.75 * h_model_wk + 0.25 * float(measured_h_wk), 2)
    else:
        h_effective_wk = round(h_model_wk, 2)

    area_safe = max(1.0, heated_area_m2)
    vol_safe = max(1.0, heated_volume_m3)

    specific_wk_m2 = round(h_effective_wk / area_safe, 2) if heated_area_m2 > 0 else 0.0
    specific_wk_m3 = round(h_effective_wk / vol_safe, 2) if heated_volume_m3 > 0 else 0.0
    design_loss_kw = round((h_effective_wk * 36.0) / 1000.0, 2)

    gross_annual_heat_kwh = (h_effective_wk * SEASONAL_HEATING_DEGREE_DAYS * 24.0) / 1000.0
    passive_solar_gain_kwh = solar_ap_m2 * 310.0
    net_annual_heat_kwh = max(0.0, gross_annual_heat_kwh - passive_solar_gain_kwh)
    specific_net_heat_kwh_m2y = round(net_annual_heat_kwh / area_safe, 1) if heated_area_m2 > 0 else 0.0

    gen_flags = classify_heat_generators(generators)
    has_wood = gen_flags["has_wood"]
    has_gas = gen_flags["has_gas"]
    has_direct_elec = gen_flags["has_direct_elec"]
    has_ac = gen_flags["has_ac"]

    economics = compute_heating_economics(
        roi_cfg=roi_cfg,
        has_wood=has_wood,
        has_ac=has_ac,
        has_direct_elec=has_direct_elec,
        pv_kwp=pv_kwp,
        net_annual_heat_kwh=net_annual_heat_kwh,
        telemetry_mix=telemetry_mix,
        has_gas=has_gas,
        energy_cost_cfg=energy_cost_cfg,
    )

    bat_cap_kwh = (
        safe_float(solar_cfg.get("battery_capacity_kwh"))
        or safe_float(solar_cfg.get("battery_kwh"))
        or 0.0
    )

    dhw_and_aux_primary_kwh_m2y = 18.0
    heating_primary_kwh = safe_float(economics.get("heating_primary_kwh")) or 0.0
    specific_primary_kwh_m2y = round((heating_primary_kwh / area_safe) + dhw_and_aux_primary_kwh_m2y, 1) if heated_area_m2 > 0 else 0.0
    envelope_only_kwh_m2y = round((net_annual_heat_kwh * 0.95 / area_safe) + 22.0, 1) if heated_area_m2 > 0 else 0.0

    overall_rating = _classify_energy_rating(specific_primary_kwh_m2y)
    envelope_rating = _classify_energy_rating(envelope_only_kwh_m2y)

    u_wall = safe_float(sys_cal.get("u_wall_wm2k"))
    u_roof = safe_float(sys_cal.get("u_roof_wm2k"))
    u_floor = safe_float(sys_cal.get("u_floor_wm2k"))
    b_roof = safe_float(sys_cal.get("b_roof_factor")) or 0.92
    b_floor = safe_float(sys_cal.get("b_floor_factor")) or 0.50
    avg_win_u = openings_diag.get("avg_u")

    raw_eff_floors = safe_float(sys_cal.get("effective_heated_floors"))
    raw_cfg_floors = safe_float(building_cfg.get("heated_floors"))
    if raw_eff_floors is not None and raw_eff_floors >= 1:
        heated_floors = max(1, int(round(raw_eff_floors)))
    elif raw_cfg_floors is not None and raw_cfg_floors >= 1:
        heated_floors = max(1, int(round(raw_cfg_floors)))
    else:
        heated_floors = 1

    geometry_mode = str(sys_cal.get("geometry_mode") or "building_auto")
    h_wall_cal = safe_float(sys_cal.get("h_wall_wk"))
    h_roof_cal = safe_float(sys_cal.get("h_roof_wk"))
    h_floor_cal = safe_float(sys_cal.get("h_floor_wk"))

    h_wall_part, h_roof_part, h_floor_part = _split_opaque_losses(
        h_envelope_wk=h_envelope_wk,
        h_plinth_wk=h_plinth_wk,
        u_wall=u_wall,
        u_roof=u_roof,
        u_floor=u_floor,
        b_roof=b_roof,
        b_floor=b_floor,
        heated_area_m2=heated_area_m2,
        heated_volume_m3=heated_volume_m3,
        heated_floors=heated_floors,
        h_wall_cal=h_wall_cal,
        h_roof_cal=h_roof_cal,
        h_floor_cal=h_floor_cal,
    )

    def _audit_row(name: str, actual: Optional[float], target: float, h_part_wk: float) -> Dict[str, Any]:
        if actual is None or actual <= 0:
            status = "missing"
        elif actual <= target:
            status = "good"
        elif actual <= target * 1.35:
            status = "moderate"
        else:
            status = "poor"

        share_pct = round((h_part_wk / h_effective_wk) * 100.0, 1) if h_effective_wk > 0 else 0.0
        return {
            "component": name,
            "actual_u": round(actual, 2) if actual is not None else None,
            "target_u": target,
            "status": status,
            "h_wk": round(h_part_wk, 1),
            "share_pct": share_pct,
        }

    wall_row = _audit_row("Külső falazat", u_wall, U_TARGETS["wall"], round(h_wall_part, 1))
    if h_wall_part <= 0.05 and geometry_mode != "building_auto":
        wall_row["actual_u"] = None
        wall_row["status"] = "good"

    roof_row = _audit_row("Zárófödém / Tető", u_roof, U_TARGETS["roof"], round(h_roof_part, 1))
    if h_roof_part <= 0.05 and geometry_mode != "building_auto":
        roof_row["actual_u"] = None
        roof_row["status"] = "good"

    floor_plinth_row = _audit_row(
        "Padló & Lábazat",
        u_floor,
        U_TARGETS["floor"],
        round(h_floor_part + h_plinth_wk, 1),
    )
    if (h_floor_part + h_plinth_wk) <= 0.05 and geometry_mode != "building_auto":
        floor_plinth_row["actual_u"] = None
        floor_plinth_row["status"] = "good"
    elif h_plinth_wk > 35.0:
        floor_plinth_row["status"] = "poor"
    elif h_plinth_wk > 20.0 and floor_plinth_row["status"] == "good":
        floor_plinth_row["status"] = "moderate"

    if avg_win_u is not None:
        if avg_win_u > U_TARGETS["window"] * 1.35:
            win_status = "poor"
        elif avg_win_u > U_TARGETS["window"] or bool(openings_diag.get("weak_entries")):
            win_status = "moderate"
        else:
            win_status = "good"
    else:
        if h_effective_wk > 0 and h_windows_wk / h_effective_wk > 0.28:
            win_status = "poor"
        elif (h_effective_wk > 0 and h_windows_wk / h_effective_wk > 0.20) or bool(openings_diag.get("weak_entries")):
            win_status = "moderate"
        else:
            win_status = "good"

    envelope_audit = [
        wall_row,
        roof_row,
        floor_plinth_row,
        {
            "component": "Nyílászárók (ablakok, ajtók)",
            "actual_u": avg_win_u,
            "target_u": U_TARGETS["window"],
            "status": win_status,
            "h_wk": round(h_windows_wk, 1),
            "share_pct": round((h_windows_wk / h_effective_wk) * 100.0, 1) if h_effective_wk > 0 else 0.0,
        },
        {
            "component": "Filtráció & Szellőztetés",
            "actual_u": None,
            "target_u": None,
            "status": "moderate" if (h_effective_wk > 0 and h_vent_wk / h_effective_wk >= 0.22) else "good",
            "h_wk": round(h_vent_wk, 1),
            "share_pct": round((h_vent_wk / h_effective_wk) * 100.0, 1) if h_effective_wk > 0 else 0.0,
        },
    ]

    room_ranking: List[Dict[str, Any]] = []
    for r in rooms_raw:
        rid = int(r["id"])
        rc = room_cals.get(rid, {})
        if not rc.get("is_heated", 1):
            continue
        r_area = safe_float(rc.get("area_m2")) or 0.0
        r_h = safe_float(rc.get("h_total_wk")) or 0.0
        r_op = safe_float(rc.get("h_opaque_wk")) or 0.0
        r_win = safe_float(rc.get("h_windows_wk")) or 0.0
        r_vent = safe_float(rc.get("h_vent_wk")) or 0.0
        r_wall = safe_float(rc.get("h_wall_wk")) or 0.0
        r_roof = safe_float(rc.get("h_roof_wk")) or 0.0
        r_floor = safe_float(rc.get("h_floor_wk")) or 0.0
        r_plinth = safe_float(rc.get("h_plinth_wk")) or 0.0
        r_spec = round(r_h / r_area, 2) if r_area > 0 else 0.0
        r_share = round((r_h / h_effective_wk) * 100.0, 1) if h_effective_wk > 0 else 0.0

        raw_lvl = safe_float(rc.get("floor_level") if rc.get("floor_level") is not None else r.get("floor_level"))
        r_level = int(round(raw_lvl)) if raw_lvl is not None else 0
        ext_wall_est = bool(rc.get("ext_wall_estimated", 1))
        plinth_est = bool(rc.get("plinth_estimated", 1))

        parts = [("Burok", r_op), ("Ablakok", r_win), ("Szellőzés", r_vent)]
        parts.sort(key=lambda x: x[1], reverse=True)
        dom_reason = parts[0][0] if parts[0][1] > 0 else "—"

        room_ranking.append({
            "room_id": rid,
            "name": r.get("name") or f"Helyiség #{rid}",
            "area_m2": round(r_area, 1),
            "floor_level": r_level,
            "below_boundary": str(rc.get("below_boundary") or r.get("below_boundary") or "auto"),
            "above_boundary": str(rc.get("above_boundary") or r.get("above_boundary") or "auto"),
            "h_wall_wk": round(r_wall, 2),
            "h_roof_wk": round(r_roof, 2),
            "h_floor_wk": round(r_floor, 2),
            "h_plinth_wk": round(r_plinth, 2),
            "h_total_wk": round(r_h, 2),
            "specific_wk_m2": r_spec,
            "share_pct": r_share,
            "design_loss_w": round(r_h * 36.0, 0),
            "dominant_loss": dom_reason,
            "ext_wall_estimated": ext_wall_est,
            "plinth_estimated": plinth_est,
            "is_estimated": bool(ext_wall_est or plinth_est),
        })

    room_ranking.sort(key=lambda x: x["specific_wk_m2"], reverse=True)
    estimated_rooms_count = sum(1 for rm in room_ranking if rm["is_estimated"])

    water_emitters_count = len(static.get("room_emitters") or [])

    recommendations = _build_recommendations(
        sys_cal=sys_cal,
        hvac_p=hvac_p,
        building_cfg=building_cfg,
        rooms_list=rooms_raw,
        room_ranking=room_ranking,
        openings_diag=openings_diag,
        manifold_links_count=len(manifold_links_map),
        water_emitters_count=water_emitters_count,
        solar_cfg=solar_cfg,
        generators=generators,
        sampling=sampling,
        heated_area_m2=heated_area_m2,
        h_wall_part=h_wall_part,
        h_roof_part=h_roof_part,
        h_floor_part=h_floor_part,
        h_effective_wk=h_effective_wk,
        annual_net_heat_kwh=net_annual_heat_kwh,
        pv_kwp=pv_kwp,
        economics=economics,
        investments_map=investments_map,
    )

    return {
        "rating": {
            "overall": overall_rating,
            "envelope_only": envelope_rating,
            "specific_primary_kwh_m2y": specific_primary_kwh_m2y,
            "envelope_only_kwh_m2y": envelope_only_kwh_m2y,
            "specific_net_heat_kwh_m2y": specific_net_heat_kwh_m2y,
            "annual_net_heat_kwh": round(net_annual_heat_kwh, 0),
            "annual_pv_est_kwh": economics["est_annual_pv_kwh"],
            "heating_mix_label": economics["heating_mix_label"],
            "economics": economics,
            "scale": [
                {"code": c["code"], "color": c["color"], "max_kwh_m2y": c["max_kwh_m2y"]}
                for c in ENERGY_CLASSES
            ],
        },
        "economics": economics,
        "building_metrics": {
            "heated_area_m2": round(heated_area_m2, 1),
            "heated_volume_m3": round(heated_volume_m3, 1),
            "heated_floors": heated_floors,
            "geometry_mode": geometry_mode,
            "estimated_rooms_count": estimated_rooms_count,
            "heated_rooms_count": len(room_ranking),
            "h_model_wk": round(h_model_wk, 2),
            "h_effective_wk": h_effective_wk,
            "specific_wk_m2": specific_wk_m2,
            "specific_wk_m3": specific_wk_m3,
            "design_loss_kw": design_loss_kw,
            "thermal_mass_kwh_k": round(thermal_mass_kwh_k, 2),
            "building_time_constant_h": round(tau_hours, 1),
            "solar_aperture_m2": round(solar_ap_m2, 2),
            "buffer_volume_l": buf_vol_l,
            "pv_kwp": pv_kwp,
            "battery_capacity_kwh": bat_cap_kwh,
            "calibrated_at": sys_cal.get("updated_at"),
        },
        "sampling": sampling,
        "envelope_audit": envelope_audit,
        "room_ranking": room_ranking,
        "recommendations": recommendations,
    }
