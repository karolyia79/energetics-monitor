import sqlite3
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Query, Request

from core_engine.ha_processor import ensure_telemetry_tables
from core_engine.param_calibrator import get_db
from web_ui.dashboard.common import safe_float
from web_ui.dashboard.roi_routes import ensure_roi_tables, load_roi_settings
from web_ui.i18n import get_request_lang, translate

router = APIRouter()

# Magyar fűtési foknapok havi súlyozása (összeg = 1.00) az éves előkalkuláció bontásához
MONTHLY_HEATING_WEIGHTS = {
    1: 0.195, 2: 0.160, 3: 0.120, 4: 0.055,
    5: 0.010, 6: 0.000, 7: 0.000, 8: 0.000,
    9: 0.015, 10: 0.075, 11: 0.165, 12: 0.205,
}

HU_MONTHS_SHORT = {
    1: "jan.", 2: "febr.", 3: "márc.", 4: "ápr.",
    5: "máj.", 6: "jún.", 7: "júl.", 8: "aug.",
    9: "szept.", 10: "okt.", 11: "nov.", 12: "dec.",
}


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set:
    try:
        return {r[1] for r in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}
    except sqlite3.Error:
        return set()


def _estimate_annual_net_heat_kwh(conn: sqlite3.Connection) -> float:
    row = conn.execute(
        "SELECT h_total_wk, total_solar_aperture_m2 FROM calibrated_system_params WHERE id = 1"
    ).fetchone()
    if not row:
        return 0.0
    h_wk = safe_float(row["h_total_wk"]) or 0.0
    sol_ap = safe_float(row["total_solar_aperture_m2"]) or 0.0
    gross = (h_wk * 2350.0 * 24.0) / 1000.0
    return max(0.0, gross - (sol_ap * 310.0))


def _seasonal_plan_for_date(annual_heat_kwh: float, dt: datetime) -> float:
    w = MONTHLY_HEATING_WEIGHTS.get(dt.month, 0.0)
    days_in_month = 30.4
    return round((annual_heat_kwh * w) / days_in_month, 2)


def _seasonal_plan_for_month(annual_heat_kwh: float, month: int) -> float:
    return round(annual_heat_kwh * MONTHLY_HEATING_WEIGHTS.get(month, 0.0), 1)


def _compute_snapshot_split_for_window(
    snaps: List[Dict[str, Any]],
    has_split_cols: bool,
    ac_cop: float,
) -> Dict[str, Any]:
    """Összesíti egy időablak (pl. 1 óra vagy 1 nap) snapshotjait: tartalék, ütem, terv vs. tény."""
    if not snaps:
        return {
            "planned_loss_kwh": 0.0,
            "wood_heat_kwh": 0.0,
            "ac_elec_kwh": 0.0,
            "ac_heat_kwh": 0.0,
            "direct_elec_kwh": 0.0,
            "pv_kwh": 0.0,
            "house_kwh": 0.0,
            "grid_import_kwh": 0.0,
            "grid_export_kwh": 0.0,
            "avg_buffer_kwh": None,
            "min_buffer_kwh": None,
            "max_buffer_kwh": None,
            "avg_buffer_temp": None,
            "avg_outdoor_temp": None,
            "avg_indoor_temp": None,
            "avg_discharge_kw": 0.0,
            "max_discharge_kw": 0.0,
            "avg_loss_kw": 0.0,
            "avg_soc": None,
            "samples": 0,
        }

    planned_loss_kwh = 0.0
    wood_heat_kwh = 0.0
    ac_elec_kwh = 0.0
    direct_elec_kwh = 0.0
    pv_kwh = 0.0
    house_kwh = 0.0
    grid_imp_kwh = 0.0
    grid_exp_kwh = 0.0

    for i in range(1, len(snaps)):
        s0 = snaps[i - 1]
        s1 = snaps[i]
        dt_h = (float(s1["ts_epoch"]) - float(s0["ts_epoch"])) / 3600.0
        if dt_h <= 0.0 or dt_h > 0.5:
            continue

        loss_kw = 0.5 * ((safe_float(s0.get("building_loss_kw")) or 0.0) + (safe_float(s1.get("building_loss_kw")) or 0.0))
        water_kw = 0.5 * ((safe_float(s0.get("circuit_thermal_kw")) or 0.0) + (safe_float(s1.get("circuit_thermal_kw")) or 0.0))
        planned_loss_kwh += max(0.0, loss_kw) * dt_h
        wood_heat_kwh += max(0.0, water_kw) * dt_h

        if has_split_cols and (s0.get("ac_power_w") is not None or s1.get("ac_power_w") is not None):
            ac_w = 0.5 * ((safe_float(s0.get("ac_power_w")) or 0.0) + (safe_float(s1.get("ac_power_w")) or 0.0))
            dir_w = 0.5 * ((safe_float(s0.get("direct_elec_power_w")) or 0.0) + (safe_float(s1.get("direct_elec_power_w")) or 0.0))
            ac_elec_kwh += max(0.0, ac_w) / 1000.0 * dt_h
            direct_elec_kwh += max(0.0, dir_w) / 1000.0 * dt_h
        else:
            hv_w = 0.5 * ((safe_float(s0.get("hvac_power_w")) or 0.0) + (safe_float(s1.get("hvac_power_w")) or 0.0))
            if hv_w >= 25.0 and not (water_kw > 0.2 and hv_w < 120.0):
                ac_elec_kwh += (hv_w / 1000.0) * dt_h

        pv_w = 0.5 * ((safe_float(s0.get("pv_power_w")) or 0.0) + (safe_float(s1.get("pv_power_w")) or 0.0))
        hs_w = 0.5 * ((safe_float(s0.get("house_load_w")) or 0.0) + (safe_float(s1.get("house_load_w")) or 0.0))
        gr_w = 0.5 * ((safe_float(s0.get("grid_power_w")) or 0.0) + (safe_float(s1.get("grid_power_w")) or 0.0))

        pv_kwh += max(0.0, pv_w) / 1000.0 * dt_h
        house_kwh += max(0.0, hs_w) / 1000.0 * dt_h
        if gr_w >= 0:
            grid_imp_kwh += (gr_w / 1000.0) * dt_h
        else:
            grid_exp_kwh += (abs(gr_w) / 1000.0) * dt_h

    buf_kwh_vals = [safe_float(s.get("buffer_stored_kwh")) for s in snaps if safe_float(s.get("buffer_stored_kwh")) is not None]
    buf_t_vals = [safe_float(s.get("buffer_temp")) for s in snaps if safe_float(s.get("buffer_temp")) is not None]
    out_t_vals = [safe_float(s.get("outdoor_temp")) for s in snaps if safe_float(s.get("outdoor_temp")) is not None]
    in_t_vals = [safe_float(s.get("indoor_temp")) for s in snaps if safe_float(s.get("indoor_temp")) is not None]
    soc_vals = [safe_float(s.get("battery_soc")) for s in snaps if safe_float(s.get("battery_soc")) is not None]
    disch_vals = [max(0.0, safe_float(s.get("circuit_thermal_kw")) or 0.0) for s in snaps]
    active_disch = [v for v in disch_vals if v > 0.15]
    loss_vals = [max(0.0, safe_float(s.get("building_loss_kw")) or 0.0) for s in snaps if safe_float(s.get("building_loss_kw")) is not None]

    return {
        "planned_loss_kwh": round(planned_loss_kwh, 2),
        "wood_heat_kwh": round(wood_heat_kwh, 2),
        "ac_elec_kwh": round(ac_elec_kwh, 2),
        "ac_heat_kwh": round(ac_elec_kwh * ac_cop, 2),
        "direct_elec_kwh": round(direct_elec_kwh, 2),
        "pv_kwh": round(pv_kwh, 2),
        "house_kwh": round(house_kwh, 2),
        "grid_import_kwh": round(grid_imp_kwh, 2),
        "grid_export_kwh": round(grid_exp_kwh, 2),
        "avg_buffer_kwh": round(sum(buf_kwh_vals) / len(buf_kwh_vals), 2) if buf_kwh_vals else None,
        "min_buffer_kwh": round(min(buf_kwh_vals), 2) if buf_kwh_vals else None,
        "max_buffer_kwh": round(max(buf_kwh_vals), 2) if buf_kwh_vals else None,
        "avg_buffer_temp": round(sum(buf_t_vals) / len(buf_t_vals), 1) if buf_t_vals else None,
        "avg_outdoor_temp": round(sum(out_t_vals) / len(out_t_vals), 1) if out_t_vals else None,
        "avg_indoor_temp": round(sum(in_t_vals) / len(in_t_vals), 1) if in_t_vals else None,
        "avg_discharge_kw": round(sum(active_disch) / len(active_disch), 2) if active_disch else 0.0,
        "max_discharge_kw": round(max(disch_vals), 2) if disch_vals else 0.0,
        "avg_loss_kw": round(sum(loss_vals) / len(loss_vals), 2) if loss_vals else 0.0,
        "avg_soc": round(sum(soc_vals) / len(soc_vals), 0) if soc_vals else None,
        "samples": len(snaps),
    }


def build_charts_payload(period: str = "weekly", lang: str = "hu") -> Dict[str, Any]:
    clean_period = (period or "weekly").strip().lower()
    if clean_period not in ("daily", "weekly", "monthly", "yearly"):
        clean_period = "weekly"

    period_labels = {
        "daily": translate("be.charts.period_daily", lang),
        "weekly": translate("be.charts.period_weekly", lang),
        "monthly": translate("be.charts.period_monthly", lang),
        "yearly": translate("be.charts.period_yearly", lang),
    }

    conn = get_db()
    try:
        ensure_telemetry_tables(conn)
        ensure_roi_tables(conn)
        roi_cfg = load_roi_settings(conn)
        ac_cop = min(6.0, max(1.5, safe_float(roi_cfg.get("ac_seasonal_cop")) or 3.2))
        annual_heat_kwh = _estimate_annual_net_heat_kwh(conn)

        snap_cols = _table_columns(conn, "telemetry_snapshots")
        rollup_cols = _table_columns(conn, "daily_energy_rollup")
        has_snap_split = "ac_power_w" in snap_cols and "direct_elec_power_w" in snap_cols
        has_rollup_split = "ac_elec_kwh" in rollup_cols and "direct_elec_kwh" in rollup_cols

        # Legfrissebb pillanatnyi állapot a tartalék / üzemidő kártyához
        latest_row = conn.execute(
            "SELECT * FROM telemetry_snapshots ORDER BY ts_epoch DESC LIMIT 1"
        ).fetchone()
        latest = dict(latest_row) if latest_row else {}

        now = datetime.now()
        series: List[Dict[str, Any]] = []

        if clean_period == "daily":
            start_epoch = int((now - timedelta(hours=24)).timestamp())
            raw_snaps = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM telemetry_snapshots WHERE ts_epoch >= ? ORDER BY ts_epoch ASC",
                    (start_epoch,),
                ).fetchall()
            ]
            by_hour: Dict[str, List[Dict[str, Any]]] = {}
            for s in raw_snaps:
                ts_iso = str(s.get("ts_iso") or "")
                h_key = ts_iso[:13] if len(ts_iso) >= 13 else datetime.fromtimestamp(int(s["ts_epoch"])).strftime("%Y-%m-%dT%H")
                by_hour.setdefault(h_key, []).append(s)

            seasonal_hour = _seasonal_plan_for_date(annual_heat_kwh, now) / 24.0
            for h_key in sorted(by_hour.keys()):
                agg = _compute_snapshot_split_for_window(by_hour[h_key], has_snap_split, ac_cop)
                actual_heat = round(agg["wood_heat_kwh"] + agg["ac_heat_kwh"] + agg["direct_elec_kwh"], 2)
                planned = agg["planned_loss_kwh"]
                delta = round(actual_heat - planned, 2)
                delta_pct = round((delta / planned) * 100.0, 1) if planned > 0.1 else None
                label = f"{h_key[11:13]}:00" if len(h_key) >= 13 else h_key
                series.append({
                    "key": h_key,
                    "label": label,
                    "planned_loss_kwh": planned,
                    "seasonal_plan_kwh": round(seasonal_hour, 2),
                    "actual_heat_kwh": actual_heat,
                    "delta_kwh": delta,
                    "delta_pct": delta_pct,
                    "wood_heat_kwh": agg["wood_heat_kwh"],
                    "ac_heat_kwh": agg["ac_heat_kwh"],
                    "direct_elec_kwh": agg["direct_elec_kwh"],
                    "buffer_stored_kwh": agg["avg_buffer_kwh"],
                    "buffer_min_kwh": agg["min_buffer_kwh"],
                    "buffer_max_kwh": agg["max_buffer_kwh"],
                    "buffer_temp": agg["avg_buffer_temp"],
                    "discharge_rate_kw": agg["avg_discharge_kw"],
                    "max_discharge_kw": agg["max_discharge_kw"],
                    "outdoor_temp": agg["avg_outdoor_temp"],
                    "indoor_temp": agg["avg_indoor_temp"],
                    "pv_kwh": agg["pv_kwh"],
                    "house_kwh": agg["house_kwh"],
                    "grid_import_kwh": agg["grid_import_kwh"],
                    "grid_export_kwh": agg["grid_export_kwh"],
                    "battery_soc": agg["avg_soc"],
                    "samples": agg["samples"],
                })

        elif clean_period in ("weekly", "monthly"):
            days_back = 7 if clean_period == "weekly" else 30
            start_dt = (now - timedelta(days=days_back - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
            start_date_str = start_dt.strftime("%Y-%m-%d")
            start_epoch = int(start_dt.timestamp())

            rollups = {
                str(r["date_str"]): dict(r)
                for r in conn.execute(
                    "SELECT * FROM daily_energy_rollup WHERE date_str >= ? ORDER BY date_str ASC",
                    (start_date_str,),
                ).fetchall()
            }

            raw_snaps = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM telemetry_snapshots WHERE ts_epoch >= ? ORDER BY ts_epoch ASC",
                    (start_epoch,),
                ).fetchall()
            ]
            snaps_by_day: Dict[str, List[Dict[str, Any]]] = {}
            for s in raw_snaps:
                ts_iso = str(s.get("ts_iso") or "")
                d_key = ts_iso[:10] if len(ts_iso) >= 10 else datetime.fromtimestamp(int(s["ts_epoch"])).strftime("%Y-%m-%d")
                snaps_by_day.setdefault(d_key, []).append(s)

            all_days = sorted(set(list(rollups.keys()) + list(snaps_by_day.keys())))
            for d_str in all_days:
                rup = rollups.get(d_str) or {}
                s_agg = _compute_snapshot_split_for_window(snaps_by_day.get(d_str, []), has_snap_split, ac_cop)

                try:
                    dt_obj = datetime.strptime(d_str, "%Y-%m-%d")
                    label = dt_obj.strftime("%m.%d.")
                    seasonal_plan = _seasonal_plan_for_date(annual_heat_kwh, dt_obj)
                except ValueError:
                    label = d_str
                    seasonal_plan = 0.0

                planned = safe_float(rup.get("heat_loss_kwh"))
                if planned is None or planned <= 0:
                    planned = s_agg["planned_loss_kwh"]

                wood_kwh = safe_float(rup.get("heating_delivered_kwh"))
                if wood_kwh is None or wood_kwh <= 0:
                    wood_kwh = s_agg["wood_heat_kwh"]

                if has_rollup_split and (safe_float(rup.get("ac_elec_kwh")) is not None or safe_float(rup.get("direct_elec_kwh")) is not None):
                    ac_heat = round((safe_float(rup.get("ac_elec_kwh")) or 0.0) * ac_cop, 2)
                    dir_heat = round(safe_float(rup.get("direct_elec_kwh")) or 0.0, 2)
                elif s_agg["samples"] >= 2:
                    ac_heat = s_agg["ac_heat_kwh"]
                    dir_heat = s_agg["direct_elec_kwh"]
                else:
                    ac_heat = round((safe_float(rup.get("hvac_elec_kwh")) or 0.0) * ac_cop, 2)
                    dir_heat = 0.0

                actual_heat = round((wood_kwh or 0.0) + ac_heat + dir_heat, 2)
                planned = round(planned or 0.0, 2)
                delta = round(actual_heat - planned, 2)
                delta_pct = round((delta / planned) * 100.0, 1) if planned > 0.5 else None

                pv_kwh = round(safe_float(rup.get("pv_generated_kwh")) or s_agg["pv_kwh"], 2)
                house_kwh = round(safe_float(rup.get("house_consumed_kwh")) or s_agg["house_kwh"], 2)
                grid_imp = round(safe_float(rup.get("grid_import_kwh")) or s_agg["grid_import_kwh"], 2)
                grid_exp = round(safe_float(rup.get("grid_export_kwh")) or s_agg["grid_export_kwh"], 2)

                series.append({
                    "key": d_str,
                    "label": label,
                    "planned_loss_kwh": planned,
                    "seasonal_plan_kwh": seasonal_plan,
                    "actual_heat_kwh": actual_heat,
                    "delta_kwh": delta,
                    "delta_pct": delta_pct,
                    "wood_heat_kwh": round(wood_kwh or 0.0, 2),
                    "ac_heat_kwh": ac_heat,
                    "direct_elec_kwh": dir_heat,
                    "buffer_stored_kwh": s_agg["avg_buffer_kwh"],
                    "buffer_min_kwh": s_agg["min_buffer_kwh"],
                    "buffer_max_kwh": s_agg["max_buffer_kwh"],
                    "buffer_temp": s_agg["avg_buffer_temp"],
                    "discharge_rate_kw": s_agg["avg_discharge_kw"],
                    "max_discharge_kw": s_agg["max_discharge_kw"],
                    "outdoor_temp": s_agg["avg_outdoor_temp"],
                    "indoor_temp": s_agg["avg_indoor_temp"],
                    "pv_kwh": pv_kwh,
                    "house_kwh": house_kwh,
                    "grid_import_kwh": grid_imp,
                    "grid_export_kwh": grid_exp,
                    "battery_soc": s_agg["avg_soc"],
                    "samples": int(rup.get("samples_count") or s_agg["samples"] or 0),
                })

        else:  # yearly (havi bontás, utolsó 12 hónap)
            start_dt = (now - timedelta(days=365)).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            start_date_str = start_dt.strftime("%Y-%m-%d")

            rollups = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM daily_energy_rollup WHERE date_str >= ? ORDER BY date_str ASC",
                    (start_date_str,),
                ).fetchall()
            ]
            by_month: Dict[str, List[Dict[str, Any]]] = {}
            for r in rollups:
                ym = str(r["date_str"])[:7]
                by_month.setdefault(ym, []).append(r)

            snap_month_stats: Dict[str, Dict[str, Any]] = {}
            try:
                m_rows = conn.execute("""
                    SELECT
                        substr(ts_iso, 1, 7) AS ym,
                        AVG(buffer_stored_kwh) AS avg_buf,
                        MIN(buffer_stored_kwh) AS min_buf,
                        MAX(buffer_stored_kwh) AS max_buf,
                        AVG(buffer_temp) AS avg_bt,
                        AVG(outdoor_temp) AS avg_out,
                        AVG(indoor_temp) AS avg_in,
                        AVG(CASE WHEN circuit_thermal_kw > 0.15 THEN circuit_thermal_kw END) AS avg_disch,
                        MAX(circuit_thermal_kw) AS max_disch,
                        AVG(battery_soc) AS avg_soc
                    FROM telemetry_snapshots
                    WHERE ts_iso >= ?
                    GROUP BY substr(ts_iso, 1, 7)
                """, (start_date_str,)).fetchall()
                for mr in m_rows:
                    snap_month_stats[str(mr["ym"])] = dict(mr)
            except sqlite3.Error:
                pass

            for ym in sorted(by_month.keys()):
                rows_m = by_month[ym]
                sm = snap_month_stats.get(ym) or {}
                try:
                    y_num, m_num = int(ym[:4]), int(ym[5:7])
                    m_lbl = translate(f"be.month.{m_num}", lang, default=HU_MONTHS_SHORT.get(m_num, ym[5:7]))
                    label = f"{y_num}. {m_lbl}" if str(lang).lower().startswith("hu") else f"{m_lbl} {y_num}"
                    seasonal_plan = _seasonal_plan_for_month(annual_heat_kwh, m_num)
                except ValueError:
                    label = ym
                    seasonal_plan = 0.0

                planned = round(sum(safe_float(r.get("heat_loss_kwh")) or 0.0 for r in rows_m), 1)
                wood_kwh = round(sum(safe_float(r.get("heating_delivered_kwh")) or 0.0 for r in rows_m), 1)
                if has_rollup_split:
                    ac_heat = round(sum((safe_float(r.get("ac_elec_kwh")) or 0.0) * ac_cop for r in rows_m), 1)
                    dir_heat = round(sum(safe_float(r.get("direct_elec_kwh")) or 0.0 for r in rows_m), 1)
                else:
                    ac_heat = round(sum((safe_float(r.get("hvac_elec_kwh")) or 0.0) * ac_cop for r in rows_m), 1)
                    dir_heat = 0.0

                actual_heat = round(wood_kwh + ac_heat + dir_heat, 1)
                delta = round(actual_heat - planned, 1)
                delta_pct = round((delta / planned) * 100.0, 1) if planned > 1.0 else None

                series.append({
                    "key": ym,
                    "label": label,
                    "planned_loss_kwh": planned,
                    "seasonal_plan_kwh": seasonal_plan,
                    "actual_heat_kwh": actual_heat,
                    "delta_kwh": delta,
                    "delta_pct": delta_pct,
                    "wood_heat_kwh": wood_kwh,
                    "ac_heat_kwh": ac_heat,
                    "direct_elec_kwh": dir_heat,
                    "buffer_stored_kwh": round(float(sm["avg_buf"]), 2) if sm.get("avg_buf") is not None else None,
                    "buffer_min_kwh": round(float(sm["min_buf"]), 2) if sm.get("min_buf") is not None else None,
                    "buffer_max_kwh": round(float(sm["max_buf"]), 2) if sm.get("max_buf") is not None else None,
                    "buffer_temp": round(float(sm["avg_bt"]), 1) if sm.get("avg_bt") is not None else None,
                    "discharge_rate_kw": round(float(sm["avg_disch"]), 2) if sm.get("avg_disch") is not None else 0.0,
                    "max_discharge_kw": round(float(sm["max_disch"]), 2) if sm.get("max_disch") is not None else 0.0,
                    "outdoor_temp": round(float(sm["avg_out"]), 1) if sm.get("avg_out") is not None else None,
                    "indoor_temp": round(float(sm["avg_in"]), 1) if sm.get("avg_in") is not None else None,
                    "pv_kwh": round(sum(safe_float(r.get("pv_generated_kwh")) or 0.0 for r in rows_m), 1),
                    "house_kwh": round(sum(safe_float(r.get("house_consumed_kwh")) or 0.0 for r in rows_m), 1),
                    "grid_import_kwh": round(sum(safe_float(r.get("grid_import_kwh")) or 0.0 for r in rows_m), 1),
                    "grid_export_kwh": round(sum(safe_float(r.get("grid_export_kwh")) or 0.0 for r in rows_m), 1),
                    "battery_soc": round(float(sm["avg_soc"]), 0) if sm.get("avg_soc") is not None else None,
                    "samples": sum(int(r.get("samples_count") or 0) for r in rows_m),
                })

        # Összesített időszaki KPI-k
        tot_planned = round(sum(p["planned_loss_kwh"] for p in series), 1)
        tot_seasonal = round(sum(p["seasonal_plan_kwh"] for p in series), 1)
        tot_actual = round(sum(p["actual_heat_kwh"] for p in series), 1)
        tot_delta = round(tot_actual - tot_planned, 1)
        tot_delta_pct = round((tot_delta / tot_planned) * 100.0, 1) if tot_planned > 0.5 else None

        tot_wood = round(sum(p["wood_heat_kwh"] for p in series), 1)
        tot_ac = round(sum(p["ac_heat_kwh"] for p in series), 1)
        tot_dir = round(sum(p["direct_elec_kwh"] for p in series), 1)
        tot_pv = round(sum(p["pv_kwh"] for p in series), 1)
        tot_house = round(sum(p["house_kwh"] for p in series), 1)
        tot_imp = round(sum(p["grid_import_kwh"] for p in series), 1)
        tot_exp = round(sum(p["grid_export_kwh"] for p in series), 1)

        self_suff = (
            round(min(100.0, max(0.0, ((tot_house - tot_imp) / tot_house) * 100.0)), 1)
            if tot_house > 0.1
            else None
        )

        buf_vals = [p["buffer_stored_kwh"] for p in series if p["buffer_stored_kwh"] is not None]
        disch_vals = [p["discharge_rate_kw"] for p in series if (p["discharge_rate_kw"] or 0) > 0]
        out_vals = [p["outdoor_temp"] for p in series if p["outdoor_temp"] is not None]
        soc_vals = [p["battery_soc"] for p in series if p["battery_soc"] is not None]

        cur_buf_kwh = safe_float(latest.get("buffer_stored_kwh"))
        cur_buf_temp = safe_float(latest.get("buffer_temp"))
        cur_loss_kw = safe_float(latest.get("building_loss_kw")) or 0.0
        cur_disch_kw = safe_float(latest.get("circuit_thermal_kw")) or 0.0
        rate_for_autonomy = cur_disch_kw if cur_disch_kw > 0.3 else cur_loss_kw
        autonomy_h = (
            round(cur_buf_kwh / rate_for_autonomy, 1)
            if (cur_buf_kwh is not None and cur_buf_kwh > 0 and rate_for_autonomy > 0.2)
            else None
        )

        return {
            "status": "ok",
            "period": clean_period,
            "period_label": period_labels[clean_period],
            "generated_at": now.strftime("%Y-%m-%d %H:%M"),
            "has_direct_elec_split": has_snap_split or has_rollup_split,
            "summary": {
                "points_count": len(series),
                "planned_loss_kwh": tot_planned,
                "seasonal_plan_kwh": tot_seasonal,
                "actual_heat_kwh": tot_actual,
                "delta_kwh": tot_delta,
                "delta_pct": tot_delta_pct,
                "wood_heat_kwh": tot_wood,
                "ac_heat_kwh": tot_ac,
                "direct_elec_kwh": tot_dir,
                "pv_kwh": tot_pv,
                "house_kwh": tot_house,
                "grid_import_kwh": tot_imp,
                "grid_export_kwh": tot_exp,
                "self_sufficiency_pct": self_suff,
                "avg_buffer_kwh": round(sum(buf_vals) / len(buf_vals), 2) if buf_vals else None,
                "avg_discharge_kw": round(sum(disch_vals) / len(disch_vals), 2) if disch_vals else 0.0,
                "avg_outdoor_temp": round(sum(out_vals) / len(out_vals), 1) if out_vals else None,
                "avg_battery_soc": round(sum(soc_vals) / len(soc_vals), 0) if soc_vals else None,
                "current_buffer_kwh": round(cur_buf_kwh, 2) if cur_buf_kwh is not None else None,
                "current_buffer_temp": round(cur_buf_temp, 1) if cur_buf_temp is not None else None,
                "current_discharge_kw": round(cur_disch_kw, 2),
                "current_loss_kw": round(cur_loss_kw, 2),
                "autonomy_hours": autonomy_h,
                "last_ts": latest.get("ts_iso"),
            },
            "series": series,
        }
    finally:
        conn.close()


@router.get("/charts/telemetry")
def get_charts_telemetry(request: Request, period: str = Query("weekly")) -> Dict[str, Any]:
    return build_charts_payload(period=period, lang=get_request_lang(request))