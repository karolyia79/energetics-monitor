import calendar
import sqlite3
import time
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

from core_engine.heating_physics import (
    compute_auto_house_base_load,
    compute_buffer_state,
    compute_buffer_trend_c_per_h,
    compute_fancoil_fan_power,
    compute_interlock_labels,
    compute_local_generators_power,
    ensure_hvac_power_tables,
    estimate_cop_for_outdoor_temp,
    get_ac_unit_specs_map,
    get_electric_heater_specs_map,
    get_emitter_manifold_map,
    get_fancoil_fan_specs_map,
    get_hvac_estimation_settings,
    parse_heater_level_token,
)
from core_engine.param_calibrator import (
    DB_PATH,
    compute_indexed_emitter_kw,
    ensure_calibration_tables,
    resolve_operational_thresholds,
    run_full_calibration,
)
from web_ui.dashboard.common import (
    _fetch_ha_states_map,
    load_dashboard_context,
    normalize_energy_kwh,
    normalize_volume_m3,
    safe_float,
)
from web_ui.entity_grouping_routes import ensure_entity_grouping_schema

_LAST_SNAPSHOT_TS = 0.0


def _get_db(db_path: str = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=30000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def ensure_telemetry_tables(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS telemetry_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts_epoch INTEGER NOT NULL,
            ts_iso TEXT NOT NULL,
            outdoor_temp REAL,
            indoor_temp REAL,
            buffer_temp REAL,
            supply_temp REAL,
            return_temp REAL,
            building_loss_kw REAL,
            circuit_thermal_kw REAL,
            buffer_stored_kwh REAL,
            pv_power_w REAL,
            house_load_w REAL,
            grid_power_w REAL,
            battery_power_w REAL,
            battery_soc REAL,
            hvac_power_w REAL
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_telemetry_ts ON telemetry_snapshots(ts_epoch)")

    conn.execute("""
        CREATE TABLE IF NOT EXISTS daily_energy_rollup (
            date_str TEXT PRIMARY KEY,
            heat_loss_kwh REAL DEFAULT 0.0,
            heating_delivered_kwh REAL DEFAULT 0.0,
            pv_generated_kwh REAL DEFAULT 0.0,
            house_consumed_kwh REAL DEFAULT 0.0,
            grid_import_kwh REAL DEFAULT 0.0,
            grid_export_kwh REAL DEFAULT 0.0,
            hvac_elec_kwh REAL DEFAULT 0.0,
            samples_count INTEGER DEFAULT 0
        )
    """)

    snap_cols = [r[1] for r in conn.execute("PRAGMA table_info(telemetry_snapshots)").fetchall()]
    for col_name, col_def in (
        ("ac_power_w", "REAL"),
        ("direct_elec_power_w", "REAL"),
        ("cooling_power_w", "REAL DEFAULT 0.0"),
        ("mech_power_w", "REAL DEFAULT 0.0"),
        ("hvac_thermal_kw", "REAL"),
        ("unmeasured_heat", "INTEGER DEFAULT 0"),
        ("gas_meter_m3", "REAL"),
        ("gas_delta_m3", "REAL DEFAULT 0.0"),
        ("gas_thermal_kw", "REAL DEFAULT 0.0"),
        ("water_meter_m3", "REAL"),
        ("elec_meter_kwh", "REAL"),
        ("elec_export_meter_kwh", "REAL"),
        ("sewage_meter_m3", "REAL"),
    ):
        if col_name not in snap_cols:
            conn.execute(f"ALTER TABLE telemetry_snapshots ADD COLUMN {col_name} {col_def}")

    rollup_cols = [r[1] for r in conn.execute("PRAGMA table_info(daily_energy_rollup)").fetchall()]
    for col_name, col_def in (
        ("ac_elec_kwh", "REAL DEFAULT 0.0"),
        ("direct_elec_kwh", "REAL DEFAULT 0.0"),
        ("cooling_elec_kwh", "REAL DEFAULT 0.0"),
        ("mech_elec_kwh", "REAL DEFAULT 0.0"),
        ("hvac_thermal_kwh", "REAL DEFAULT 0.0"),
        ("gas_consumed_m3", "REAL DEFAULT 0.0"),
        ("gas_heating_m3", "REAL DEFAULT 0.0"),
        ("gas_thermal_kwh", "REAL DEFAULT 0.0"),
        ("water_consumed_m3", "REAL DEFAULT 0.0"),
        ("elec_meter_kwh", "REAL DEFAULT 0.0"),
        ("elec_export_meter_kwh", "REAL DEFAULT 0.0"),
        ("sewage_consumed_m3", "REAL DEFAULT 0.0"),
    ):
        if col_name not in rollup_cols:
            conn.execute(f"ALTER TABLE daily_energy_rollup ADD COLUMN {col_name} {col_def}")

    conn.commit()


def _room_name_matches(group_name: str, room_name: str) -> bool:
    g = (group_name or "").strip().lower()
    r = (room_name or "").strip().lower()
    if not g or not r:
        return False
    if g == r:
        return True
    aliases = {
        "fürdő": {"fürdőszoba", "furdoszoba", "furdo"},
        "fürdőszoba": {"fürdő", "furdo", "furdoszoba"},
        "háló": {"hálószoba", "haloszoba", "halo"},
        "hálószoba": {"háló", "halo", "haloszoba"},
    }
    return g in aliases.get(r, set())


def _extract_temp_from_item(item: Dict[str, Any]) -> Optional[float]:
    if item.get("num_val") is not None:
        return float(item["num_val"])
    attrs = item.get("attributes") or {}
    for key in ("temperature", "current_temperature", "outdoor_temperature"):
        val = safe_float(attrs.get(key))
        if val is not None:
            return val
    return None


def _avg_role(items: List[Dict[str, Any]]) -> Optional[float]:
    vals = [_extract_temp_from_item(x) for x in items]
    nums = [v for v in vals if v is not None]
    return sum(nums) / len(nums) if nums else None


def _is_non_instant_power_entity(ent: Dict[str, Any]) -> bool:
    """Kiszűri a kumulatív számlálókat / energia-entitásokat (kWh, Wh, total_load_consumption, device_class=energy, state_class=total_increasing), hogy ne kerüljenek pillanatnyi W-ba."""
    attrs = ent.get("attributes") or {}
    dev_cls = str(attrs.get("device_class") or "").strip().lower()
    st_cls = str(attrs.get("state_class") or "").strip().lower()
    if dev_cls in ("energy", "gas", "water", "volume") or st_cls in ("total", "total_increasing"):
        return True
    eid = str(ent.get("entity_id") or "").lower()
    fname = str(ent.get("friendly_name") or "").lower()
    blob = f"{eid} {fname}"
    if any(tok in blob for tok in (
        "total_load_consumption", "total_consumption", "energy_consumption",
        "today_energy", "daily_energy", "total_energy", "_kwh", "_wh", "_mwh",
    )):
        return True
    unit = str(
        ent.get("unit")
        or attrs.get("unit_of_measurement")
        or ""
    ).strip().lower().replace(" ", "")
    if unit in ("kwh", "wh", "mwh", "mj", "m³", "m3", "l", "liter"):
        return True
    return False


def _sum_power_w(items: List[Dict[str, Any]]) -> Optional[float]:
    vals = [
        float(x["power_w"])
        for x in items
        if x.get("power_w") is not None and not _is_non_instant_power_entity(x)
    ]
    return sum(vals) if vals else None


def _sum_energy_kwh(items: List[Dict[str, Any]]) -> Optional[float]:
    vals = [
        float(x["energy_kwh"])
        for x in items
        if x.get("online", True) and x.get("energy_kwh") is not None
    ]
    return sum(vals) if vals else None


def _sum_volume_m3(items: List[Dict[str, Any]]) -> Optional[float]:
    """Összegzi az online térfogatmérő (gázóra, vízóra) entitások m³ értékét."""
    vals: List[float] = []
    for x in items:
        if not x.get("online", True):
            continue
        v = x.get("volume_m3")
        if v is None:
            v = x.get("num_val")
        if v is not None:
            vals.append(float(v))
    return sum(vals) if vals else None


def compute_meter_delta(
    prev_val: Optional[float],
    curr_val: Optional[float],
    max_plausible_delta: Optional[float] = None,
    zero_jump_threshold: Optional[float] = None,
) -> Tuple[float, bool]:
    """
    Kiszámítja két egymást követő növekvő számláló-állás (mérőóra) közötti fogyasztást.
    Óracsere, számláló-nullázás (curr_val < prev_val), 0-ról induló kezdeti számláló-ugrás
    (pl. inverter/HA újraindulás utáni első olvasás), vagy fizikailag lehetetlen ugrás esetén
    nem könyvel fals fogyasztást: (0.0, True) értékkel jelzi az új bázispontot.
    """
    if prev_val is None or curr_val is None:
        return 0.0, False
    p = float(prev_val)
    c = float(curr_val)
    if c < p - 1e-6:
        return 0.0, True
    delta = max(0.0, c - p)
    if p <= 1e-6 and zero_jump_threshold is not None and delta > float(zero_jump_threshold):
        return 0.0, True
    if max_plausible_delta is not None and delta > float(max_plausible_delta):
        return 0.0, True
    return round(delta, 6), False



def load_utility_meter_config(conn: sqlite3.Connection) -> Dict[str, Any]:
    """Beolvassa a közmű mérőentitás- és havi diktálási beállításokat az energy_cost_settings táblából."""
    cfg: Dict[str, Any] = {
        "gas": {"enabled": True, "source_mode": "hybrid", "entity_id": "", "dictation_day": 1},
        "elec": {"enabled": True, "source_mode": "hybrid", "entity_id": "", "dictation_day": 1},
        "elec_export": {"enabled": False, "source_mode": "hybrid", "entity_id": "", "dictation_day": 1},
        "water": {"enabled": True, "source_mode": "hybrid", "entity_id": "", "dictation_day": 1},
        "sewage": {
            "enabled": True,
            "mode": "water_mirror",
            "source_mode": "hybrid",
            "entity_id": "",
            "dictation_day": 1,
        },
    }
    try:
        exists = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='energy_cost_settings'"
        ).fetchone()
        if not exists:
            return cfg
        row = conn.execute("SELECT * FROM energy_cost_settings WHERE id = 1").fetchone()
        if not row:
            return cfg
        rd = dict(row)

        def _b(key: str, default: bool) -> bool:
            v = rd.get(key)
            return bool(int(v)) if v is not None else default

        def _day(key: str, default: int = 1) -> int:
            try:
                v = int(rd.get(key)) if rd.get(key) is not None else default
            except (TypeError, ValueError):
                v = default
            return max(1, min(28, v))

        def _str(key: str, default: str = "") -> str:
            v = rd.get(key)
            return str(v).strip() if v is not None else default

        cfg["gas"] = {
            "enabled": _b("gas_enabled", True),
            "source_mode": _str("gas_source_mode", "hybrid").lower() or "hybrid",
            "entity_id": _str("gas_entity_id", ""),
            "dictation_day": _day("gas_dictation_day", 1),
        }
        cfg["elec"] = {
            "enabled": _b("elec_enabled", True),
            "source_mode": _str("elec_source_mode", "hybrid").lower() or "hybrid",
            "entity_id": _str("elec_entity_id", ""),
            "dictation_day": _day("elec_dictation_day", 1),
        }
        cfg["elec_export"] = {
            "enabled": _b("elec_export_enabled", False),
            "source_mode": _str("elec_export_source_mode", "hybrid").lower() or "hybrid",
            "entity_id": _str("elec_export_entity_id", ""),
            "dictation_day": _day("elec_export_dictation_day", 1),
        }
        cfg["water"] = {
            "enabled": _b("water_enabled", True),
            "source_mode": _str("water_source_mode", "hybrid").lower() or "hybrid",
            "entity_id": _str("water_entity_id", ""),
            "dictation_day": _day("water_dictation_day", 1),
        }
        sew_mode = _str("sewage_mode", "water_mirror").lower()
        if sew_mode not in ("water_mirror", "separate_meter"):
            sew_mode = "water_mirror"
        cfg["sewage"] = {
            "enabled": _b("sewage_enabled", True),
            "mode": sew_mode,
            "source_mode": _str("sewage_source_mode", "hybrid").lower() or "hybrid",
            "entity_id": _str("sewage_entity_id", ""),
            "dictation_day": _day("sewage_dictation_day", 1),
        }
    except sqlite3.Error:
        pass
    return cfg


def _read_ha_entity_meter_value(
    entity_id: str,
    kind: str,
    all_ha_states: Dict[str, Dict[str, Any]],
    entities_list: List[Dict[str, Any]],
) -> Optional[float]:
    """Kiolvas egy kifejezetten beállított HA mérőentitás értékét m³ vagy kWh egységben."""
    eid = (entity_id or "").strip()
    if not eid:
        return None

    st_obj = all_ha_states.get(eid)
    if st_obj:
        raw_st = st_obj.get("state")
        if str(raw_st or "").strip().lower() not in ("", "unknown", "unavailable", "none"):
            num = safe_float(raw_st)
            if num is not None:
                unit = str((st_obj.get("attributes") or {}).get("unit_of_measurement") or "")
                return normalize_energy_kwh(num, unit) if kind == "energy" else normalize_volume_m3(num, unit)

    for ent in entities_list:
        if str(ent.get("entity_id") or "") == eid and ent.get("online", True):
            if kind == "energy":
                v = ent.get("energy_kwh")
                return float(v) if v is not None else safe_float(ent.get("num_val"))
            v = ent.get("volume_m3")
            return float(v) if v is not None else safe_float(ent.get("num_val"))
    return None


def _auto_record_monthly_ha_readings(
    conn: sqlite3.Connection,
    now_epoch: int,
    meter_values: Dict[str, Optional[float]],
    meter_cfg: Dict[str, Any],
) -> None:
    """
    A beállított havi diktálási napon (vagy azután, ha még nincs az adott hónapra záró állás)
    automatikusan rögzíti az élő HA mérőórák állását a utility_meter_readings táblába (source='ha_auto').
    """
    try:
        tbl_ok = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='utility_meter_readings'"
        ).fetchone()
        if not tbl_ok:
            return
    except sqlite3.Error:
        return

    dt_now = datetime.fromtimestamp(now_epoch)
    today = dt_now.date()
    ts_iso = dt_now.strftime("%Y-%m-%d %H:%M:%S")
    max_day_in_month = calendar.monthrange(today.year, today.month)[1]

    for utype, unit in (
        ("gas", "m³"),
        ("elec", "kWh"),
        ("elec_export", "kWh"),
        ("water", "m³"),
        ("sewage", "m³"),
    ):
        val = meter_values.get(utype)
        if val is None or val < 0.0:
            continue
        ucfg = meter_cfg.get(utype) or {}
        if not ucfg.get("enabled", False):
            continue
        if utype == "sewage" and ucfg.get("mode") != "separate_meter":
            continue
        if ucfg.get("source_mode") == "manual":
            continue

        due_day = min(max(1, int(ucfg.get("dictation_day") or 1)), max_day_in_month)
        if today.day < due_day:
            continue

        due_date_iso = date(today.year, today.month, due_day).isoformat()
        month_end_iso = date(today.year, today.month, max_day_in_month).isoformat()

        already = conn.execute(
            """
            SELECT id FROM utility_meter_readings
            WHERE utility_type = ?
              AND reading_date >= ?
              AND reading_date <= ?
            LIMIT 1
            """,
            (utype, due_date_iso, month_end_iso),
        ).fetchone()
        if already:
            continue

        conn.execute(
            """
            INSERT INTO utility_meter_readings (
                utility_type, reading_date, ts_epoch, reading_value,
                unit, source, is_meter_reset, note, created_at
            ) VALUES (?, ?, ?, ?, ?, 'ha_auto', 0, ?, ?)
            """,
            (
                utype,
                today.isoformat(),
                now_epoch,
                round(float(val), 3),
                unit,
                f"Automatikus HA havi rögzítés ({due_day}. nap)",
                ts_iso,
            ),
        )


def load_gas_heating_params(conn: sqlite3.Connection) -> Dict[str, Any]:
    """
    Beolvassa a gázfűtési átváltási és hatásfok paramétereket az energy_cost_settings
    (vagy tartalékként a roi_settings) táblából.
    A fűtőérték (kWh/m³) és a kazánhatásfok (%) azonos alapra (alsó/felső) vonatkozik.
    """
    defaults: Dict[str, Any] = {
        "gas_mj_per_m3": 34.0,
        "gas_calorific_basis": "lhv",
        "gas_calorific_kwh_per_m3": round(34.0 / 3.6, 3),
        "gas_boiler_eff_pct": 92.0,
        "gas_non_heating_m3_per_day": 0.0,
    }
    row_dict: Dict[str, Any] = {}
    for tbl in ("energy_cost_settings", "roi_settings"):
        try:
            exists = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
                (tbl,),
            ).fetchone()
            if exists:
                r = conn.execute(f"SELECT * FROM {tbl} WHERE id = 1").fetchone()
                if r:
                    row_dict = dict(r)
                    if tbl == "energy_cost_settings" or "gas_calorific_kwh_per_m3" in row_dict:
                        break
        except sqlite3.Error:
            continue

    mj_m3 = safe_float(row_dict.get("gas_mj_per_m3"))
    if mj_m3 is None or mj_m3 < 15.0:
        mj_m3 = defaults["gas_mj_per_m3"]

    basis = str(row_dict.get("gas_calorific_basis") or "lhv").strip().lower()
    if basis not in ("lhv", "hhv"):
        basis = "lhv"

    cal_kwh = safe_float(row_dict.get("gas_calorific_kwh_per_m3"))
    if cal_kwh is None or cal_kwh < 4.0:
        cal_kwh = round(mj_m3 / 3.6, 3)

    eff_pct = safe_float(row_dict.get("gas_boiler_eff_pct"))
    if eff_pct is None or eff_pct < 30.0:
        # Tartalék: ha van gázkazán definiálva hatásfokkal a heat_generators táblában
        try:
            g_row = conn.execute(
                "SELECT efficiency_pct FROM heat_generators WHERE LOWER(COALESCE(category, '')) = 'gas_boiler' AND efficiency_pct > 30 LIMIT 1"
            ).fetchone()
            if g_row and safe_float(g_row["efficiency_pct"]):
                eff_pct = float(g_row["efficiency_pct"])
        except sqlite3.Error:
            pass
    if eff_pct is None or eff_pct < 30.0:
        eff_pct = defaults["gas_boiler_eff_pct"]

    # Alsó fűtőérték (Hu) alapú kondenzációs kazánnál 108%-ig, felső fűtőérték (Hs) alapnál 100%-ig érvényes
    max_eff = 100.0 if basis == "hhv" else 110.0
    eff_pct = min(max_eff, max(35.0, float(eff_pct)))

    non_heat_day = max(0.0, safe_float(row_dict.get("gas_non_heating_m3_per_day")) or 0.0)

    return {
        "gas_mj_per_m3": round(float(mj_m3), 2),
        "gas_calorific_basis": basis,
        "gas_calorific_kwh_per_m3": round(float(cal_kwh), 3),
        "gas_boiler_eff_pct": round(float(eff_pct), 1),
        "gas_non_heating_m3_per_day": round(float(non_heat_day), 3),
    }


def compute_gas_useful_heat_kwh(
    gas_m3: float,
    period_hours: float,
    gas_params: Dict[str, Any],
) -> Tuple[float, float]:
    """
    Gázfogyasztásból (m³) számítja a fűtési gázmennyiséget (m³) és a hasznos fűtési hőt (kWh):
      (gáz m³ − nem fűtési gáz m³) × fűtőérték [kWh/m³] × hatásfok
    """
    tot_m3 = max(0.0, float(gas_m3 or 0.0))
    hrs = max(0.0, float(period_hours or 0.0))
    non_heat_day = max(0.0, float(gas_params.get("gas_non_heating_m3_per_day") or 0.0))
    non_heat_m3 = non_heat_day * (hrs / 24.0)
    heating_m3 = max(0.0, tot_m3 - non_heat_m3)
    cal_kwh = max(4.0, float(gas_params.get("gas_calorific_kwh_per_m3") or 9.444))
    eff = max(0.35, float(gas_params.get("gas_boiler_eff_pct") or 92.0) / 100.0)
    useful_kwh = heating_m3 * cal_kwh * eff
    return round(heating_m3, 6), round(useful_kwh, 4)


def _extract_entity_power_w(ent: Dict[str, Any]) -> Optional[float]:
    """Visszaadja egy online entitás mért teljesítményét (W), ha valódi pillanatnyi teljesítménymérő."""
    if not ent.get("online", True):
        return None
    if _is_non_instant_power_entity(ent):
        return None
    if ent.get("power_w") is not None:
        return max(0.0, float(ent["power_w"]))
    role = str(ent.get("role") or "").strip().lower()
    if role in ("hvac_power", "fancoil_power", "power", "ac_power", "electric_heater_power"):
        if ent.get("num_val") is not None:
            return max(0.0, float(ent["num_val"]))
    return None


def _is_entity_active(item: Dict[str, Any]) -> bool:
    st = str(item.get("state") or "").strip().lower()
    if st in ("on", "true", "1", "heating", "active", "running"):
        return True
    num = item.get("num_val")
    return bool(num is not None and num > 0.0)


def _is_contact_open(item: Dict[str, Any]) -> bool:
    """Nyitásérzékelő (binary_sensor.*) kiértékelése."""
    st = str(item.get("state") or "").strip().lower()
    return st in ("on", "open", "true", "1", "tilted")


def _is_climate_heating(item: Dict[str, Any]) -> bool:
    """
    Csak akkor igaz, ha a termosztát vagy kapcsoló ténylegesen fűt/hőt kér.
    Ha nincs hvac_action attribútum (pl. Tuya heat_cool/heat fűtőtest), a state + (aktuális < cél) alapján dönt.
    """
    st = str(item.get("state") or "").strip().lower()
    attrs = item.get("attributes") or {}
    hvac_act = str(attrs.get("hvac_action") or "").strip().lower()

    if hvac_act:
        return hvac_act == "heating"
    if st in ("heating", "on", "true", "1"):
        return True
    if st in ("heat", "heat_cool", "auto"):
        cur_t = safe_float(attrs.get("current_temperature"))
        tgt_t = safe_float(attrs.get("temperature"))
        if cur_t is not None and tgt_t is not None:
            return cur_t < tgt_t
        return st in ("heat", "heat_cool")
    return False


def _is_climate_cooling(item: Dict[str, Any]) -> bool:
    """Igaz, ha a klíma / termosztát aktívan hűt, párátlanít vagy csak ventilátor módban megy."""
    st = str(item.get("state") or "").strip().lower()
    attrs = item.get("attributes") or {}
    hvac_act = str(attrs.get("hvac_action") or "").strip().lower()
    if hvac_act:
        return hvac_act in ("cooling", "drying", "fan")
    return st in ("cool", "cooling", "dry", "fan_only")


def detect_unmeasured_heat_sources(
    conn: sqlite3.Connection,
    supply_temp_online: Optional[bool] = None,
    return_temp_online: Optional[bool] = None,
    gas_meter_online: Optional[bool] = None,
) -> Tuple[bool, List[str]]:
    """
    Ellenőrzi, hogy a rendszerben van-e olyan hőtermelő, amelynek leadott hője nem mérhető
    (pl. gázóra és vízoldali mérés nélküli gázkazán, vízoldali mérés nélküli vegyeskazán,
    kandalló/cserépkályha, vagy HA entitás nélküli helyi fűtőkészülék).
    Elsődlegesen a category mezőt veszi figyelembe a név helyett.
    """
    reasons: List[str] = []
    try:
        gens = [dict(r) for r in conn.execute("SELECT * FROM heat_generators").fetchall()]
    except sqlite3.Error:
        gens = []

    if not gens:
        return False, []

    try:
        mon_rows = [dict(r) for r in conn.execute("SELECT * FROM monitored_entities").fetchall()]
    except sqlite3.Error:
        mon_rows = []

    try:
        room_gens = [dict(r) for r in conn.execute("SELECT * FROM room_generators").fetchall()]
    except sqlite3.Error:
        room_gens = []

    try:
        rooms_by_id = {int(r["id"]): dict(r) for r in conn.execute("SELECT * FROM rooms").fetchall()}
    except sqlite3.Error:
        rooms_by_id = {}

    roles_present = {str(m.get("role") or "").strip().lower() for m in mon_rows}
    has_supply_sensor = ("supply_temp" in roles_present) and (supply_temp_online is not False)
    has_return_sensor = ("return_temp" in roles_present) and (return_temp_online is not False)
    has_water_metering = has_supply_sensor and has_return_sensor
    has_gas_meter = (gas_meter_online is True) or (("gas_meter" in roles_present) and (gas_meter_online is not False))

    has_any_hvac_power = "hvac_power" in roles_present

    def _gen_text(g: Dict[str, Any]) -> str:
        return " ".join(
            str(g.get(k) or "")
            for k in ("category", "generator_type", "sub_type", "name", "type")
        ).lower()

    gens_by_id = {int(g["id"]): g for g in gens if g.get("id") is not None}

    for g in gens:
        cat = str(g.get("category") or g.get("generator_type") or "").strip().lower()
        scope = str(g.get("scope") or "").strip().lower()
        txt = _gen_text(g)
        g_name = str(g.get("name") or "Hőtermelő")

        is_fireplace = (cat == "fireplace") or (
            not cat and any(k in txt for k in ("kandalló", "kandallo", "cserépkályha", "cserepkalyha", "kályha", "kalyha", "fireplace"))
        )
        if is_fireplace:
            reasons.append(f"Nem mért helyi tüzelőberendezés: {g_name} (nincs közvetlen hőmennyiség-mérés)")
            continue

        is_gas_boiler = (cat == "gas_boiler") or (
            not cat and any(k in txt for k in ("gázkazán", "gazkazan", "gas_boiler", "gázfűt", "gazfut"))
        )
        if is_gas_boiler:
            if not (has_water_metering or has_gas_meter):
                reasons.append(
                    f"Gázóra (gas_meter) és vízoldali hőmérés (előremenő + visszatérő) is hiányzik a gázkazánhoz: {g_name}"
                )
            continue

        is_central_water = (
            cat in ("wood_boiler", "pellet_boiler", "electric_boiler", "heat_pump")
            or scope == "central"
            or (
                not cat
                and any(k in txt for k in ("kazán", "kazan", "boiler", "hőszivattyú", "heat_pump"))
            )
        )
        if is_central_water and not has_water_metering:
            reasons.append(f"Vízoldali hőmérés (előremenő + visszatérő szenzor) hiányzik a hőtermelőhöz: {g_name}")

    linked_rg_ids = {
        int(m["target_id"])
        for m in mon_rows
        if str(m.get("target_type") or "") == "room_generator" and m.get("target_id") is not None
    }
    linked_gen_ids = {
        int(m["target_id"])
        for m in mon_rows
        if str(m.get("target_type") or "") == "heat_generator" and m.get("target_id") is not None
    }

    for rg in room_gens:
        rid = int(rg.get("room_id") or -1)
        rm = rooms_by_id.get(rid)
        if rm and rm.get("is_heated", 1) in (0, False, "0"):
            continue
        gid = int(rg.get("generator_id") or -1)
        g = gens_by_id.get(gid)
        if not g:
            continue
        g_kind = _classify_generator_kind(g)
        if g_kind == "boiler":
            continue
        cat = str(g.get("category") or "").strip().lower()
        if cat == "fireplace":
            continue

        rg_id = int(rg.get("id") or -1)
        if rg_id in linked_rg_ids or gid in linked_gen_ids or has_any_hvac_power:
            continue

        r_name = str((rm or {}).get("name") or "")
        expected_roles = (
            {"electric_heater_thermostat", "electric_heater_switch", "electric_heater_power", "hvac_power"}
            if g_kind == "electric"
            else {"ac_thermostat", "ac_unit", "ac_power", "hvac_power"}
        )
        has_room_ent = any(
            str(m.get("role") or "").strip().lower() in expected_roles
            and _room_name_matches(str(m.get("group_name") or ""), r_name)
            for m in mon_rows
        )
        if not has_room_ent:
            g_name = str(g.get("name") or f"Hőtermelő #{gid}")
            room_suffix = f" ({r_name})" if r_name else ""
            reasons.append(f"HA entitás nélküli helyi hőtermelő: {g_name}{room_suffix}")

    unique_reasons = list(dict.fromkeys(reasons))
    return bool(unique_reasons), unique_reasons


def _climate_status_label(item: Dict[str, Any]) -> str:
    st = str(item.get("state") or "").strip().lower()
    attrs = item.get("attributes") or {}
    hvac_act = str(attrs.get("hvac_action") or "").strip().lower()
    if hvac_act:
        return hvac_act
    if st in ("heat", "heat_cool", "auto"):
        cur_t = safe_float(attrs.get("current_temperature"))
        tgt_t = safe_float(attrs.get("temperature"))
        if cur_t is not None and tgt_t is not None:
            return "heating" if cur_t < tgt_t else "idle"
    return st or "unknown"


def _classify_generator_kind(gen_def: Dict[str, Any]) -> str:
    """Elsődlegesen a category mező alapján sorolja be a hőtermelőt ('boiler' | 'electric' | 'ac')."""
    cat = str(gen_def.get("category") or gen_def.get("generator_type") or "").strip().lower()
    if cat in ("gas_boiler", "wood_boiler", "pellet_boiler", "electric_boiler", "fireplace"):
        return "boiler"
    if cat in ("electric_convector", "infrared_panel", "electric_fan", "electric_heater", "electric_fan_heater"):
        return "electric"
    if cat in ("ac", "air_conditioner", "heat_pump"):
        return "ac"

    # Név-alapú tartalék csak akkor, ha nincs kitöltve a category mező
    raw = " ".join(
        str(gen_def.get(k) or "")
        for k in ("type", "sub_type", "name")
    ).lower()
    if any(k in raw for k in ("kazán", "kazan", "boiler", "vegyes", "pellet", "kandalló", "kandallo")):
        return "boiler"
    if any(k in raw for k in ("infra", "konvektor", "convector", "befúj", "befuj", "elektromos", "electric", "yandia", "klarstein", "hősugárzó", "hosugarzo")):
        return "electric"
    return "ac"


def _dedup_entities(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen = set()
    out = []
    for it in items:
        eid = it.get("entity_id")
        if eid and eid not in seen:
            seen.add(eid)
            out.append(it)
    return out


def _detect_electric_heater_level(
    configured_level_eid: str,
    paired_entities: List[Dict[str, Any]],
    ctrl_entities: List[Dict[str, Any]],
    unlinked_room_level_ents: List[Dict[str, Any]],
    all_ha_states: Dict[str, Dict[str, Any]],
) -> Tuple[Optional[int], Optional[str], str]:
    """
    Feloldja egy elektromos hőtermelő aktuális fokozatát (1/2/3 vagy 0).
    Sorrend:
      1. Kifejezetten beállított segédentitás (level_entity_id a power-configból)
      2. A hőtermelőhöz párosított electric_heater_level / select.* / number.* entitás
      3. Helyiséghez rendelt, még nem párosított electric_heater_level entitás
      4. A vezérlő climate.* entitás saját fan_mode / preset_mode attribútuma
    Visszatérés: (level, entity_id, source_code)
    """
    cfg_eid = str(configured_level_eid or "").strip()
    if cfg_eid:
        st_obj = all_ha_states.get(cfg_eid)
        if not st_obj:
            for e in paired_entities + unlinked_room_level_ents:
                if str(e.get("entity_id") or "") == cfg_eid:
                    st_obj = e
                    break
        if st_obj:
            raw_st = str(st_obj.get("state") or "").strip().lower()
            if raw_st not in ("unknown", "unavailable", ""):
                lvl = parse_heater_level_token(raw_st)
                if lvl is not None:
                    return lvl, cfg_eid, "ha_level_entity"

    for ent in paired_entities:
        eid = str(ent.get("entity_id") or "")
        role = str(ent.get("role") or "").strip().lower()
        if role == "electric_heater_level" or eid.lower().startswith(("select.", "input_select.", "number.", "input_number.")):
            if ent.get("online", True):
                lvl = parse_heater_level_token(ent.get("state"))
                if lvl is not None:
                    return lvl, eid, "ha_level_entity"

    for ent in unlinked_room_level_ents:
        if ent.get("online", True):
            lvl = parse_heater_level_token(ent.get("state"))
            if lvl is not None:
                return lvl, str(ent.get("entity_id") or ""), "ha_level_entity"

    for ent in ctrl_entities:
        eid = str(ent.get("entity_id") or "")
        if not eid.lower().startswith("climate.") or not ent.get("online", True):
            continue
        attrs = ent.get("attributes") or {}
        for key in ("fan_mode", "fan_speed", "preset_mode", "heat_level", "level"):
            lvl = parse_heater_level_token(attrs.get(key))
            if lvl is not None and lvl > 0:
                return lvl, eid, "climate_fan_mode"

    return None, (cfg_eid or None), ""


def _compute_contact_ventilation_boost_wk(
    contact_ent: Dict[str, Any],
    room_volume_m3: float,
    opening_def: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Kiszámítja a nyitott ablak, ajtó vagy garázsajtó többlet szellőztetési hőveszteségét (W/K)."""
    is_open = _is_contact_open(contact_ent)
    role = str(contact_ent.get("role") or "")
    op_type = str((opening_def or {}).get("opening_type") or "").strip().lower()
    is_garage_door = op_type in ("garage_door", "garage", "garázsajtó", "garazsajto")
    is_door = (role == "door_contact") or (op_type == "door") or is_garage_door
    vol = max(12.0, float(room_volume_m3 or 35.0))

    label_text = " ".join(
        str(x or "")
        for x in [
            contact_ent.get("friendly_name"),
            contact_ent.get("entity_id"),
            (opening_def or {}).get("name"),
            (opening_def or {}).get("opening_type"),
            (opening_def or {}).get("boundary"),
            (opening_def or {}).get("note"),
        ]
    ).lower()

    is_interior_door = False
    if is_door and not is_garage_door:
        if any(k in label_text for k in ("belső", "belso", "interior", "szobaajtó", "szobaajto", "fürdőajtó", "furdoajto")):
            is_interior_door = True
        elif opening_def and str(opening_def.get("boundary") or "").strip().lower() in ("interior", "heated", "internal"):
            is_interior_door = True

    kind_str = "garage_door" if is_garage_door else ("door" if is_door else "window")

    if not is_open:
        return {
            "entity_id": contact_ent["entity_id"],
            "name": contact_ent.get("friendly_name") or contact_ent["entity_id"],
            "kind": kind_str,
            "is_open": False,
            "is_interior": is_interior_door,
            "extra_vent_wk": 0.0,
        }

    air_cap_wh_m3k = 0.34
    op_area = None
    if opening_def:
        op_area = safe_float(opening_def.get("area_m2"))
        if op_area is None or op_area <= 0.0:
            w_cm = safe_float(opening_def.get("width_cm"))
            h_cm = safe_float(opening_def.get("height_cm"))
            if w_cm and h_cm:
                op_area = (w_cm / 100.0) * (h_cm / 100.0)
            elif opening_def.get("width_m") and opening_def.get("height_m"):
                op_area = (safe_float(opening_def.get("width_m")) or 0.0) * (safe_float(opening_def.get("height_m")) or 0.0)

    if is_interior_door:
        extra_wk = air_cap_wh_m3k * (0.4 * vol)
    elif is_garage_door:
        if op_area and op_area > 0.5:
            eff_flow_m3h = min(8.5 * vol, max(3.5 * vol, 110.0 * op_area))
            extra_wk = air_cap_wh_m3k * eff_flow_m3h
        else:
            extra_wk = air_cap_wh_m3k * (7.0 * vol)
    elif is_door:
        if op_area and op_area > 0.2:
            eff_flow_m3h = min(6.5 * vol, max(2.5 * vol, 95.0 * op_area))
            extra_wk = air_cap_wh_m3k * eff_flow_m3h
        else:
            extra_wk = air_cap_wh_m3k * (5.5 * vol)
    else:
        if op_area and op_area > 0.1:
            eff_flow_m3h = min(5.5 * vol, max(2.0 * vol, 65.0 * op_area))
            extra_wk = air_cap_wh_m3k * eff_flow_m3h
        else:
            extra_wk = air_cap_wh_m3k * (4.0 * vol)

    return {
        "entity_id": contact_ent["entity_id"],
        "name": contact_ent.get("friendly_name") or contact_ent["entity_id"],
        "kind": kind_str,
        "is_open": True,
        "is_interior": is_interior_door,
        "extra_vent_wk": round(extra_wk, 2),
    }


def _persist_snapshot_and_rollup(
    conn: sqlite3.Connection,
    snap: Dict[str, Any],
    now_epoch_override: Optional[int] = None,
) -> None:
    global _LAST_SNAPSHOT_TS
    now_epoch = int(now_epoch_override) if now_epoch_override is not None else int(time.time())
    if now_epoch_override is None and (now_epoch - _LAST_SNAPSHOT_TS) < 55:
        return

    ensure_telemetry_tables(conn)
    prev = conn.execute(
        "SELECT * FROM telemetry_snapshots ORDER BY ts_epoch DESC LIMIT 1"
    ).fetchone()

    if prev and (now_epoch - int(prev["ts_epoch"])) < 55:
        if now_epoch_override is None:
            _LAST_SNAPSHOT_TS = float(prev["ts_epoch"])
        return

    ts_iso = datetime.fromtimestamp(now_epoch).strftime("%Y-%m-%d %H:%M:%S")
    date_str = ts_iso[:10]

    gas_params = load_gas_heating_params(conn)
    gas_meter_m3 = safe_float(snap.get("gas_meter_m3"))
    water_meter_m3 = safe_float(snap.get("water_meter_m3"))
    elec_meter_kwh = safe_float(snap.get("elec_meter_kwh"))
    elec_export_meter_kwh = safe_float(snap.get("elec_export_meter_kwh"))
    sewage_meter_m3 = safe_float(snap.get("sewage_meter_m3"))

    gas_delta_m3 = 0.0
    gas_thermal_kw = 0.0
    water_delta_m3 = 0.0
    elec_meter_delta_kwh = 0.0
    elec_export_meter_delta_kwh = 0.0
    sewage_delta_m3 = 0.0

    prev_d = dict(prev) if prev else None
    dt_hours = ((now_epoch - int(prev_d["ts_epoch"])) / 3600.0) if prev_d else 0.0

    def _prev_meter_and_dt(col_name: str) -> Tuple[Optional[float], float]:
        if not prev_d:
            return None, 0.0
        pv = safe_float(prev_d.get(col_name))
        if pv is not None:
            return pv, dt_hours
        row_p = conn.execute(
            f"SELECT {col_name}, ts_epoch FROM telemetry_snapshots WHERE {col_name} IS NOT NULL ORDER BY ts_epoch DESC LIMIT 1"
        ).fetchone()
        if not row_p:
            return None, 0.0
        return safe_float(row_p[col_name]), (now_epoch - int(row_p["ts_epoch"])) / 3600.0

    # Növekvő számlálók különbsége hosszabb üzemszünet után is pontos marad (óracsere- és 0-ugrás-védelemmel)
    if prev_d and 0.0 < dt_hours <= 168.0:
        if gas_meter_m3 is not None:
            prev_gas, dt_gas_h = _prev_meter_and_dt("gas_meter_m3")
            if prev_gas is not None and 0.0 < dt_gas_h <= 168.0:
                gas_delta_m3, _gas_reset = compute_meter_delta(
                    prev_gas,
                    gas_meter_m3,
                    max_plausible_delta=max(8.0, 15.0 * dt_gas_h),
                    zero_jump_threshold=5.0,
                )
                if gas_delta_m3 > 0.0:
                    _, gas_heat_kwh_step = compute_gas_useful_heat_kwh(gas_delta_m3, dt_gas_h, gas_params)
                    gas_thermal_kw = round(gas_heat_kwh_step / dt_gas_h, 3)

        if water_meter_m3 is not None:
            prev_water, dt_water_h = _prev_meter_and_dt("water_meter_m3")
            if prev_water is not None and 0.0 < dt_water_h <= 168.0:
                water_delta_m3, _water_reset = compute_meter_delta(
                    prev_water,
                    water_meter_m3,
                    max_plausible_delta=max(2.0, 6.0 * dt_water_h),
                    zero_jump_threshold=1.0,
                )

        if elec_meter_kwh is not None:
            prev_elec, dt_elec_h = _prev_meter_and_dt("elec_meter_kwh")
            if prev_elec is not None and 0.0 < dt_elec_h <= 168.0:
                elec_meter_delta_kwh, _elec_reset = compute_meter_delta(
                    prev_elec,
                    elec_meter_kwh,
                    max_plausible_delta=max(15.0, 35.0 * dt_elec_h),
                    zero_jump_threshold=5.0,
                )

        if elec_export_meter_kwh is not None:
            prev_exp, dt_exp_h = _prev_meter_and_dt("elec_export_meter_kwh")
            if prev_exp is not None and 0.0 < dt_exp_h <= 168.0:
                elec_export_meter_delta_kwh, _exp_reset = compute_meter_delta(
                    prev_exp,
                    elec_export_meter_kwh,
                    max_plausible_delta=max(15.0, 35.0 * dt_exp_h),
                    zero_jump_threshold=5.0,
                )

        if sewage_meter_m3 is not None:
            prev_sew, dt_sew_h = _prev_meter_and_dt("sewage_meter_m3")
            if prev_sew is not None and 0.0 < dt_sew_h <= 168.0:
                sewage_delta_m3, _sew_reset = compute_meter_delta(
                    prev_sew,
                    sewage_meter_m3,
                    max_plausible_delta=max(2.0, 6.0 * dt_sew_h),
                    zero_jump_threshold=1.0,
                )

    conn.execute(
        """
        INSERT INTO telemetry_snapshots (
            ts_epoch, ts_iso, outdoor_temp, indoor_temp, buffer_temp,
            supply_temp, return_temp, building_loss_kw, circuit_thermal_kw,
            buffer_stored_kwh, pv_power_w, house_load_w, grid_power_w,
            battery_power_w, battery_soc, hvac_power_w, ac_power_w,
            direct_elec_power_w, cooling_power_w, mech_power_w,
            hvac_thermal_kw, unmeasured_heat,
            gas_meter_m3, gas_delta_m3, gas_thermal_kw,
            water_meter_m3, elec_meter_kwh,
            elec_export_meter_kwh, sewage_meter_m3
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            now_epoch,
            ts_iso,
            snap["outdoor_temp"],
            snap["indoor_temp"],
            snap["buffer_temp"],
            snap["supply_temp"],
            snap["return_temp"],
            snap["building_loss_kw"],
            snap["circuit_thermal_kw"],
            snap["buffer_stored_kwh"],
            snap["pv_power_w"],
            snap["house_load_w"],
            snap["grid_power_w"],
            snap["battery_power_w"],
            snap["battery_soc"],
            snap["hvac_power_w"],
            snap.get("ac_power_w", 0.0),
            snap.get("direct_elec_power_w", 0.0),
            snap.get("cooling_power_w", 0.0),
            snap.get("mech_power_w", 0.0),
            snap.get("hvac_thermal_kw"),
            1 if snap.get("unmeasured_heat") else 0,
            gas_meter_m3,
            gas_delta_m3,
            gas_thermal_kw,
            water_meter_m3,
            elec_meter_kwh,
            elec_export_meter_kwh,
            sewage_meter_m3,
        ),
    )

    conn.execute("INSERT OR IGNORE INTO daily_energy_rollup (date_str) VALUES (?)", (date_str,))

    if prev_d and 0.0 < dt_hours <= 0.25:
        def trap_kwh(v_prev: Optional[float], v_curr: Optional[float], is_watts: bool = False) -> float:
            if v_prev is None or v_curr is None:
                return 0.0
            avg_val = 0.5 * (float(v_prev) + float(v_curr))
            kw = (avg_val / 1000.0) if is_watts else avg_val
            return max(0.0, kw * dt_hours)

        def _safe_house_w(raw_w: Optional[float]) -> Optional[float]:
            if raw_w is None:
                return None
            w = float(raw_w)
            if w < 0.0:
                return None
            # Felső fizikai védőkorlát hibás szenzorugrás ellen (25 kW felett; 11 kW EV töltés + hegesztés/háztartás még zavartalanul átmegy)
            return min(w, 25000.0)

        hl_prev_safe = _safe_house_w(prev_d.get("house_load_w"))
        hl_curr_safe = _safe_house_w(snap.get("house_load_w"))

        d_loss = trap_kwh(prev_d.get("building_loss_kw"), snap["building_loss_kw"], is_watts=False)
        d_heat = trap_kwh(prev_d.get("circuit_thermal_kw"), snap["circuit_thermal_kw"], is_watts=False)
        d_pv = trap_kwh(prev_d.get("pv_power_w"), snap["pv_power_w"], is_watts=True)
        d_house = trap_kwh(hl_prev_safe, hl_curr_safe, is_watts=True)
        d_hvac = trap_kwh(
            prev_d.get("hvac_power_w") if prev_d.get("hvac_power_w") is not None else 0.0,
            snap["hvac_power_w"] if snap["hvac_power_w"] is not None else 0.0,
            is_watts=True,
        )
        d_ac = trap_kwh(
            prev_d.get("ac_power_w") if prev_d.get("ac_power_w") is not None else 0.0,
            snap.get("ac_power_w", 0.0),
            is_watts=True,
        )
        d_direct = trap_kwh(
            prev_d.get("direct_elec_power_w") if prev_d.get("direct_elec_power_w") is not None else 0.0,
            snap.get("direct_elec_power_w", 0.0),
            is_watts=True,
        )
        d_cooling = trap_kwh(
            prev_d.get("cooling_power_w") if prev_d.get("cooling_power_w") is not None else 0.0,
            snap.get("cooling_power_w", 0.0),
            is_watts=True,
        )
        d_mech = trap_kwh(
            prev_d.get("mech_power_w") if prev_d.get("mech_power_w") is not None else 0.0,
            snap.get("mech_power_w", 0.0),
            is_watts=True,
        )
        d_hvac_th = trap_kwh(
            prev_d.get("hvac_thermal_kw") if prev_d.get("hvac_thermal_kw") is not None else 0.0,
            snap.get("hvac_thermal_kw") if snap.get("hvac_thermal_kw") is not None else 0.0,
            is_watts=False,
        )

        g_prev = float(prev_d.get("grid_power_w") or 0.0)
        g_curr = float(snap["grid_power_w"] or 0.0)
        d_imp = trap_kwh(max(0.0, g_prev), max(0.0, g_curr), is_watts=True)
        d_exp = trap_kwh(max(0.0, -g_prev), max(0.0, -g_curr), is_watts=True)

        conn.execute(
            """
            UPDATE daily_energy_rollup SET
                heat_loss_kwh = round(heat_loss_kwh + ?, 4),
                heating_delivered_kwh = round(heating_delivered_kwh + ?, 4),
                pv_generated_kwh = round(pv_generated_kwh + ?, 4),
                house_consumed_kwh = round(house_consumed_kwh + ?, 4),
                grid_import_kwh = round(grid_import_kwh + ?, 4),
                grid_export_kwh = round(grid_export_kwh + ?, 4),
                hvac_elec_kwh = round(hvac_elec_kwh + ?, 4),
                ac_elec_kwh = round(COALESCE(ac_elec_kwh, 0.0) + ?, 4),
                direct_elec_kwh = round(COALESCE(direct_elec_kwh, 0.0) + ?, 4),
                cooling_elec_kwh = round(COALESCE(cooling_elec_kwh, 0.0) + ?, 4),
                mech_elec_kwh = round(COALESCE(mech_elec_kwh, 0.0) + ?, 4),
                hvac_thermal_kwh = round(COALESCE(hvac_thermal_kwh, 0.0) + ?, 4),
                samples_count = samples_count + 1
            WHERE date_str = ?
            """,
            (d_loss, d_heat, d_pv, d_house, d_imp, d_exp, d_hvac, d_ac, d_direct, d_cooling, d_mech, d_hvac_th, date_str),
        )

    # Növekvő számláló-alapú napi közmű összesítő (akkor is frissül, ha >15 perc volt a szünet)
    if (
        gas_delta_m3 > 0.0
        or water_delta_m3 > 0.0
        or elec_meter_delta_kwh > 0.0
        or elec_export_meter_delta_kwh > 0.0
        or sewage_delta_m3 > 0.0
    ):
        r_day = conn.execute(
            "SELECT gas_consumed_m3, samples_count FROM daily_energy_rollup WHERE date_str = ?",
            (date_str,),
        ).fetchone()
        cur_gas_day = safe_float(r_day["gas_consumed_m3"]) or 0.0 if r_day else 0.0
        new_gas_day = round(cur_gas_day + gas_delta_m3, 6)
        day_samples = int((r_day["samples_count"] or 0) if r_day else 0)
        # Napi eltelt órák becslése a nem fűtési gáz kvantálásmentes levonásához
        day_span_h = min(24.0, max(dt_hours, day_samples / 60.0))
        new_gas_heating_m3, new_gas_thermal_kwh = compute_gas_useful_heat_kwh(
            new_gas_day,
            day_span_h,
            gas_params,
        )
        conn.execute(
            """
            UPDATE daily_energy_rollup SET
                gas_consumed_m3 = round(?, 6),
                gas_heating_m3 = round(?, 6),
                gas_thermal_kwh = round(?, 4),
                water_consumed_m3 = round(COALESCE(water_consumed_m3, 0.0) + ?, 6),
                elec_meter_kwh = round(COALESCE(elec_meter_kwh, 0.0) + ?, 4),
                elec_export_meter_kwh = round(COALESCE(elec_export_meter_kwh, 0.0) + ?, 4),
                sewage_consumed_m3 = round(COALESCE(sewage_consumed_m3, 0.0) + ?, 6)
            WHERE date_str = ?
            """,
            (
                new_gas_day,
                new_gas_heating_m3,
                new_gas_thermal_kwh,
                water_delta_m3,
                elec_meter_delta_kwh,
                elec_export_meter_delta_kwh,
                sewage_delta_m3,
                date_str,
            ),
        )

    # Havi automatikus HA óraállás-rögzítés a beállított diktálási napon
    meter_cfg = load_utility_meter_config(conn)
    _auto_record_monthly_ha_readings(
        conn,
        now_epoch,
        {
            "gas": gas_meter_m3,
            "elec": elec_meter_kwh,
            "elec_export": elec_export_meter_kwh,
            "water": water_meter_m3,
            "sewage": sewage_meter_m3,
        },
        meter_cfg,
    )

    cutoff_epoch = now_epoch - (30 * 86400)
    conn.execute("DELETE FROM telemetry_snapshots WHERE ts_epoch < ?", (cutoff_epoch,))
    conn.commit()
    if now_epoch_override is None:
        _LAST_SNAPSHOT_TS = float(now_epoch)


def process_live_telemetry(persist: bool = True) -> Dict[str, Any]:
    """Feldolgozza az élő HA szenzorokat a reteszek, fancoilok, osztó-gyűjtő körök és egységenkénti hőtermelők alapján."""
    ctx = load_dashboard_context()
    by_role = ctx["by_role"]
    static = ctx["static"]
    entities = ctx["entities"]

    conn = _get_db()
    try:
        ensure_calibration_tables(conn)
        ensure_entity_grouping_schema(conn)
        ensure_telemetry_tables(conn)
        ensure_hvac_power_tables(conn)
        sys_cal = dict(conn.execute("SELECT * FROM calibrated_system_params WHERE id = 1").fetchone())
    finally:
        conn.close()

    if not sys_cal.get("updated_at") or (sys_cal.get("h_total_wk") or 0.0) <= 0.0:
        run_full_calibration(include_ha_history=False)

    conn = _get_db()
    try:
        sys_cal = dict(conn.execute("SELECT * FROM calibrated_system_params WHERE id = 1").fetchone())
        hvac_p = dict(conn.execute("SELECT * FROM hvac_math_params WHERE id = 1").fetchone())
        hvac_est_settings = get_hvac_estimation_settings(conn)
        fancoil_fan_specs = get_fancoil_fan_specs_map(conn)
        ac_unit_specs = get_ac_unit_specs_map(conn)
        electric_heater_specs = get_electric_heater_specs_map(conn)
        emitter_manifold_map = get_emitter_manifold_map(conn)
        auto_base_load_info = compute_auto_house_base_load(
            conn,
            lookback_hours=72,
            fallback_w=float(hvac_est_settings.get("house_base_load_w", 150.0)),
        )

        cfg_row = conn.execute("SELECT ha_url, ha_token FROM ha_config WHERE id = 1").fetchone()
        ha_url = cfg_row["ha_url"] if cfg_row else ""
        ha_token = cfg_row["ha_token"] if cfg_row else ""

        room_cals = {
            int(r["room_id"]): dict(r)
            for r in conn.execute("SELECT * FROM calibrated_room_params").fetchall()
        }
        emitter_cals = {
            int(e["emitter_id"]): dict(e)
            for e in conn.execute("SELECT * FROM calibrated_emitter_params").fetchall()
        }
        generator_defs = {
            int(g["id"]): dict(g)
            for g in conn.execute("SELECT * FROM heat_generators").fetchall()
        }
        grouping_rows = {
            str(r["entity_id"]): {
                "target_type": str(r["target_type"] or "").strip(),
                "target_id": r["target_id"],
            }
            for r in conn.execute("SELECT entity_id, target_type, target_id FROM monitored_entities").fetchall()
        }

        openings_by_id: Dict[int, Dict[str, Any]] = {}
        try:
            has_ro = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='room_openings'"
            ).fetchone()
            has_wt = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='window_types'"
            ).fetchone()
            if has_ro and has_wt:
                rows = conn.execute("""
                    SELECT ro.*,
                           wt.name AS wt_name,
                           wt.opening_type AS wt_opening_type,
                           wt.area_m2 AS wt_area_m2,
                           wt.width_cm AS wt_width_cm,
                           wt.height_cm AS wt_height_cm
                    FROM room_openings ro
                    LEFT JOIN window_types wt ON wt.id = ro.window_type_id
                """).fetchall()
                for r in rows:
                    rd = dict(r)
                    if rd.get("wt_name") and not rd.get("name"):
                        rd["name"] = rd["wt_name"]
                    if rd.get("wt_opening_type"):
                        rd["opening_type"] = rd["wt_opening_type"]
                    if rd.get("wt_area_m2") is not None and not rd.get("area_m2"):
                        rd["area_m2"] = rd["wt_area_m2"]
                    if rd.get("wt_width_cm") is not None and not rd.get("width_cm"):
                        rd["width_cm"] = rd["wt_width_cm"]
                    if rd.get("wt_height_cm") is not None and not rd.get("height_cm"):
                        rd["height_cm"] = rd["wt_height_cm"]
                    openings_by_id[int(rd["id"])] = rd
        except sqlite3.Error:
            openings_by_id = {}

        if not openings_by_id:
            for tbl_name in ("room_openings", "openings", "windows"):
                try:
                    t_exists = conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
                        (tbl_name,),
                    ).fetchone()
                    if t_exists:
                        for r in conn.execute(f"SELECT * FROM {tbl_name}").fetchall():
                            rd = dict(r)
                            openings_by_id[int(rd["id"])] = rd
                        if openings_by_id:
                            break
                except sqlite3.Error:
                    continue

        live_states_lookup = {
            e["entity_id"]: {
                "entity_id": e["entity_id"],
                "state": e["state"],
                "attributes": e.get("attributes") or {},
            }
            for e in entities
            if e.get("online")
        }
        resolved_thresholds = resolve_operational_thresholds(conn, live_states_map=live_states_lookup)
        buffer_trend_c_per_h = compute_buffer_trend_c_per_h(conn, lookback_minutes=15)
        utility_meter_cfg = load_utility_meter_config(conn)
    finally:
        conn.close()

    # Gyorsítótárazott teljes HA állapot-térkép (segédentitásokhoz, pl. select.*)
    all_ha_states = _fetch_ha_states_map(ha_url, ha_token) if (ha_url and ha_token) else {}

    base_load_mode = str(hvac_est_settings.get("base_load_mode") or "auto").strip().lower()
    if base_load_mode == "manual":
        effective_house_base_load_w = round(float(hvac_est_settings.get("house_base_load_w", 150.0)), 0)
    else:
        effective_house_base_load_w = round(float(auto_base_load_info["effective_w"]), 0)

    paired_by_target: Dict[str, List[Dict[str, Any]]] = {}
    for ent in entities:
        g_info = grouping_rows.get(ent["entity_id"], {})
        t_type = g_info.get("target_type") or ""
        t_id = g_info.get("target_id")
        ent["target_type"] = t_type
        ent["target_id"] = t_id
        if t_type and t_id is not None:
            key = f"{t_type}:{int(t_id)}"
            paired_by_target.setdefault(key, []).append(ent)

    # 1. Alap hőmérsékletek és villamos alapszenzorok
    outdoor_temp = _avg_role(by_role.get("outdoor_temp", []))
    if outdoor_temp is None and by_role.get("weather_forecast"):
        outdoor_temp = _avg_role(by_role.get("weather_forecast", []))

    weather_summary = None
    weather_candidates = [
        e for e in (by_role.get("outdoor_temp", []) + by_role.get("weather_forecast", []))
        if str(e.get("entity_id") or "").startswith("weather.")
    ]
    if weather_candidates:
        w0 = weather_candidates[0]
        w_attrs = w0.get("attributes") or {}
        weather_summary = {
            "state": w0["state"],
            "temperature": safe_float(w_attrs.get("temperature")),
            "humidity": safe_float(w_attrs.get("humidity")),
            "wind_speed": safe_float(w_attrs.get("wind_speed")),
        }

    room_temp_items = by_role.get("room_temp", [])
    thermostat_items = (
        by_role.get("thermostat", [])
        + by_role.get("fancoil_thermostat", [])
        + by_role.get("ac_thermostat", [])
        + by_role.get("electric_heater_thermostat", [])
        + by_role.get("radiator_thermostat", [])
    )

    boiler_room_temp = 18.0
    heated_room_temps: List[float] = []
    for rt in room_temp_items:
        gname = (rt.get("group_name") or "").lower()
        val = rt.get("num_val")
        if val is None:
            continue
        if "kazán" in gname or "pince" in gname or "műhely" in gname:
            boiler_room_temp = val
        else:
            heated_room_temps.append(val)

    indoor_temp = (sum(heated_room_temps) / len(heated_room_temps)) if heated_room_temps else _avg_role(room_temp_items)
    if indoor_temp is None and thermostat_items:
        t_vals = [
            safe_float((t.get("attributes") or {}).get("current_temperature"))
            for t in thermostat_items
        ]
        t_vals = [v for v in t_vals if v is not None]
        if t_vals:
            indoor_temp = sum(t_vals) / len(t_vals)

    buffer_temp = _avg_role(by_role.get("buffer_temp", []))
    supply_temp = _avg_role(by_role.get("supply_temp", []))
    return_temp = _avg_role(by_role.get("return_temp", []))
    boiler_temp = _avg_role(by_role.get("boiler_temp", []))

    pv_power_w = _sum_power_w(by_role.get("pv_power", []))
    house_load_w = _sum_power_w(by_role.get("house_load_power", []))
    grid_power_w = _sum_power_w(by_role.get("grid_power", []))
    battery_power_w = _sum_power_w(by_role.get("battery_power", []))

    gas_meter_m3 = _read_ha_entity_meter_value(
        utility_meter_cfg["gas"]["entity_id"], "volume", all_ha_states, entities
    )
    if gas_meter_m3 is None:
        gas_meter_m3 = _sum_volume_m3(by_role.get("gas_meter", []))

    water_meter_m3 = _read_ha_entity_meter_value(
        utility_meter_cfg["water"]["entity_id"], "volume", all_ha_states, entities
    )
    if water_meter_m3 is None:
        water_meter_m3 = _sum_volume_m3(by_role.get("water_meter", []))

    sewage_meter_m3 = _read_ha_entity_meter_value(
        utility_meter_cfg["sewage"]["entity_id"], "volume", all_ha_states, entities
    )
    if sewage_meter_m3 is None:
        sewage_meter_m3 = _sum_volume_m3(by_role.get("sewage_meter", []))

    elec_meter_kwh = _read_ha_entity_meter_value(
        utility_meter_cfg["elec"]["entity_id"], "energy", all_ha_states, entities
    )
    if elec_meter_kwh is None:
        elec_meter_kwh = _sum_energy_kwh(by_role.get("elec_meter", []))

    elec_export_meter_kwh = _read_ha_entity_meter_value(
        utility_meter_cfg["elec_export"]["entity_id"], "energy", all_ha_states, entities
    )
    if elec_export_meter_kwh is None:
        elec_export_meter_kwh = _sum_energy_kwh(by_role.get("elec_export_meter", []))

    delta_t_building = round(indoor_temp - outdoor_temp, 1) if (indoor_temp is not None and outdoor_temp is not None) else None
    delta_t_water = round(supply_temp - return_temp, 1) if (supply_temp is not None and return_temp is not None) else None

    # 2. Hibrid küszöbértékek és hidraulikai reteszek
    pump_th = resolved_thresholds["pump_start"]
    ret_th = resolved_thresholds["min_usable_return"]
    boiler_th = resolved_thresholds["boiler_charge"]

    pump_start_temp = float(pump_th["effective_value"])
    min_return_temp = float(ret_th["effective_value"])
    buffer_max_temp = safe_float(hvac_p.get("buffer_max_temp")) or 80.0

    pump_items = by_role.get("pump_state", [])
    boiler_items = by_role.get("boiler_state", []) + by_role.get("boiler_thermostat", [])

    if pump_items:
        pump_running = any(_is_entity_active(p) for p in pump_items)
    elif pump_th["mode"] == "thermostat" and pump_th["online"]:
        pump_running = bool(pump_th["is_active"])
    else:
        pump_running = bool(buffer_temp is not None and buffer_temp >= pump_start_temp)

    interlock_state = compute_interlock_labels(pump_running, return_temp, min_return_temp)

    if ret_th["mode"] == "thermostat" and ret_th["online"]:
        emitters_active_allowed = bool(pump_running and ret_th["is_active"])
    else:
        emitters_active_allowed = bool(interlock_state["allow_active_emission"])

    allow_passive_emission = bool(interlock_state["allow_passive_emission"])

    boiler_running = any(
        _is_climate_heating(b) if "thermostat" in str(b.get("role") or "") else _is_entity_active(b)
        for b in boiler_items
    )

    if sys_cal.get("has_manifold_flow"):
        active_flow_lpm = safe_float(sys_cal.get("manifold_total_flow_lpm")) or 12.0
        active_circuits = int(sys_cal.get("manifold_circuits_count") or 1)
        flow_source = "manifold"
    else:
        per_c = safe_float(hvac_p.get("heating_circuit_flow_lpm")) or 6.0
        active_circuits = int(hvac_p.get("active_circuits_count") or 1)
        active_flow_lpm = round(per_c * active_circuits, 2)
        flow_source = "manual"

    cp_kj_kgk = safe_float(sys_cal.get("specific_heat_kj_kgk")) or 4.186
    hx_eff = safe_float(sys_cal.get("heat_exchanger_eff")) or 0.92
    buffer_vol_l = safe_float(sys_cal.get("buffer_volume_l")) or 0.0
    standby_ua_wk = safe_float(sys_cal.get("buffer_standby_loss_wk")) or 0.0

    circuit_thermal_kw = 0.0
    if pump_running and delta_t_water is not None and delta_t_water > 0.1:
        mass_flow_kgs = active_flow_lpm / 60.0
        circuit_thermal_kw = round(mass_flow_kgs * cp_kj_kgk * delta_t_water * hx_eff, 2)

    buffer_standby_w = 0.0
    if buffer_temp is not None and standby_ua_wk > 0:
        buffer_standby_w = round(standby_ua_wk * max(0.0, buffer_temp - boiler_room_temp), 0)

    total_discharge_kw = round(circuit_thermal_kw + (buffer_standby_w / 1000.0), 2)

    # 3. Helyiségenkénti nyitásérzékelők, dinamikus szellőztetés, hőleadók és helyi hőtermelők
    room_emitters_links = static.get("room_emitters") or []
    room_generators_links = static.get("room_generators") or []
    all_contact_entities = by_role.get("window_contact", []) + by_role.get("door_contact", [])

    rooms_processed: List[Dict[str, Any]] = []
    all_generator_units: List[Dict[str, Any]] = []
    fancoil_measured_eids = set()
    generator_measured_power_eids = set()

    total_emitters_active_kw = 0.0
    total_emitters_passive_kw = 0.0
    total_fancoil_fan_power_w = 0.0
    total_fancoil_fan_heat_w = 0.0
    active_ac_units_count = 0
    any_ac_cooling = False

    total_vent_extra_wk = 0.0
    total_open_windows = 0
    total_open_doors = 0

    for r in (static.get("rooms") or []):
        rid = int(r["id"])
        r_name = (r.get("name") or "").strip()
        r_cal = room_cals.get(rid, {})
        is_heated = r.get("is_heated", 1) not in (0, False, "0")
        area_m2 = safe_float(r_cal.get("area_m2") or r.get("area_m2")) or 0.0
        vol_m3 = safe_float(r_cal.get("volume_m3")) or (area_m2 * 2.7 if area_m2 > 0 else 35.0)

        r_h_opaque = safe_float(r_cal.get("h_opaque_wk")) or 0.0
        r_h_win = safe_float(r_cal.get("h_windows_wk")) or 0.0
        r_h_vent_base = safe_float(r_cal.get("h_vent_wk")) or 0.0
        r_h_base_total = safe_float(r_cal.get("h_total_wk")) or round(r_h_opaque + r_h_win + r_h_vent_base, 2)

        room_contacts = []
        for c_ent in all_contact_entities:
            t_type = c_ent.get("target_type") or ""
            t_id = c_ent.get("target_id")
            if t_type == "room_opening" and t_id is not None:
                op_def = openings_by_id.get(int(t_id))
                if op_def and int(op_def.get("room_id") or -1) == rid:
                    room_contacts.append((c_ent, op_def))
                elif _room_name_matches(c_ent.get("group_name") or "", r_name):
                    room_contacts.append((c_ent, op_def))
            elif _room_name_matches(c_ent.get("group_name") or "", r_name):
                room_contacts.append((c_ent, None))

        contact_statuses: List[Dict[str, Any]] = []
        r_h_vent_extra = 0.0
        r_open_windows = 0
        r_open_doors = 0

        for c_ent, op_def in room_contacts:
            c_res = _compute_contact_ventilation_boost_wk(c_ent, vol_m3, opening_def=op_def)
            contact_statuses.append(c_res)
            if c_res["is_open"]:
                r_h_vent_extra += c_res["extra_vent_wk"]
                if c_res["kind"] in ("door", "garage_door"):
                    r_open_doors += 1
                else:
                    r_open_windows += 1

        r_h_vent_extra = round(r_h_vent_extra, 2)
        r_h_vent_dynamic = round(r_h_vent_base + r_h_vent_extra, 2)
        r_h_wk = round(r_h_base_total + r_h_vent_extra, 2)

        if is_heated:
            total_vent_extra_wk += r_h_vent_extra
        total_open_windows += r_open_windows
        total_open_doors += r_open_doors

        r_temp = None
        for rt in room_temp_items:
            if _room_name_matches(rt.get("group_name") or "", r_name) and rt.get("num_val") is not None:
                r_temp = rt["num_val"]
                break

        room_all_therms = [
            e for e in thermostat_items
            if _room_name_matches(e.get("group_name") or "", r_name)
        ]

        if r_temp is None and room_all_therms:
            def _therm_temp_priority(item: Dict[str, Any]) -> int:
                eid_low = str(item.get("entity_id") or "").lower()
                if "zb" in eid_low or "fali" in eid_low or "wall" in eid_low:
                    return 0
                if item.get("role") == "ac_thermostat":
                    return 1
                return 2

            for th in sorted(room_all_therms, key=_therm_temp_priority):
                cur_t = safe_float((th.get("attributes") or {}).get("current_temperature"))
                if cur_t is not None:
                    r_temp = cur_t
                    break

        room_unlinked_fc_relays = [
            e for e in by_role.get("fancoil_relay", [])
            if _room_name_matches(e.get("group_name") or "", r_name) and not e.get("target_type")
        ]
        room_unlinked_fc_therms = [
            e for e in (by_role.get("fancoil_thermostat", []) + by_role.get("thermostat", []))
            if _room_name_matches(e.get("group_name") or "", r_name) and not e.get("target_type")
        ]
        room_unlinked_fc_powers = [
            e for e in by_role.get("fancoil_power", [])
            if _room_name_matches(e.get("group_name") or "", r_name) and not e.get("target_type")
        ]
        room_unlinked_rad_therms = [
            e for e in (by_role.get("radiator_thermostat", []) + by_role.get("valve_state", []))
            if _room_name_matches(e.get("group_name") or "", r_name) and not e.get("target_type")
        ]

        ref_in_temp = r_temp if r_temp is not None else (indoor_temp if indoor_temp is not None else 21.0)
        r_loss_w = None
        if is_heated and r_h_wk > 0 and outdoor_temp is not None:
            r_loss_w = round(r_h_wk * max(0.0, ref_in_temp - outdoor_temp), 0)

        # Vízoldali hőleadók (álló szivattyúnál 0,00 kW — nincs nyugalmi hőleadás sem)
        r_active_kw = 0.0
        r_passive_kw = 0.0
        r_fancoil_fan_w = 0.0
        emitter_details: List[Dict[str, Any]] = []

        room_fc_links = [
            lk for lk in room_emitters_links
            if int(lk.get("room_id") or -1) == rid
            and (emitter_cals.get(int(lk.get("emitter_id") or lk.get("emitter_type_id") or -1)) or {}).get("category") == "fancoil"
        ]

        for link in room_emitters_links:
            if int(link.get("room_id") or -1) != rid:
                continue
            link_id = int(link.get("id") or -1)
            em_id = int(link.get("emitter_id") or link.get("emitter_type_id") or -1)
            qty = safe_float(link.get("quantity") or link.get("count")) or 1.0
            em_cal = emitter_cals.get(em_id)
            if not em_cal:
                continue

            paired_ents = _dedup_entities(
                paired_by_target.get(f"room_emitter:{link_id}", [])
                + paired_by_target.get(f"heat_emitter:{em_id}", [])
            )
            paired_relays = [e for e in paired_ents if e["role"] in ("fancoil_relay", "pump_state", "valve_state")]
            paired_therms = [e for e in paired_ents if e["role"] in ("fancoil_thermostat", "radiator_thermostat", "thermostat")]

            if em_cal["category"] == "fancoil":
                ctrl_relays = paired_relays if paired_relays else room_unlinked_fc_relays
                ctrl_therms = paired_therms if paired_therms else room_unlinked_fc_therms
            else:
                ctrl_relays = paired_relays
                ctrl_therms = paired_therms if paired_therms else room_unlinked_rad_therms

            em_target_temp = None
            em_status = "standby"
            for pt in ctrl_therms:
                p_attrs = pt.get("attributes") or {}
                if em_target_temp is None and p_attrs.get("temperature") is not None:
                    em_target_temp = safe_float(p_attrs.get("temperature"))
                st_lbl = _climate_status_label(pt)
                if st_lbl == "heating":
                    em_status = "heating"
                elif em_status == "standby":
                    em_status = st_lbl

            if ctrl_relays and any(_is_entity_active(rel) for rel in ctrl_relays):
                em_status = "on"

            cur_kw = 0.0
            mode = "off"
            if allow_passive_emission and supply_temp is not None and return_temp is not None:
                if em_cal["category"] == "fancoil":
                    if ctrl_relays:
                        fan_on = any(_is_entity_active(rel) for rel in ctrl_relays)
                    elif ctrl_therms:
                        fan_on = any(_is_climate_heating(th) for th in ctrl_therms)
                    else:
                        fan_on = emitters_active_allowed

                    if fan_on and emitters_active_allowed:
                        cur_kw = compute_indexed_emitter_kw(
                            em_cal["active_nominal_kw"],
                            supply_temp,
                            return_temp,
                            ref_in_temp,
                            em_cal["delta_t_nominal_k"],
                            em_cal["exponent_active"],
                        ) * qty
                        mode = "active_fan"
                        r_active_kw += cur_kw
                    else:
                        cur_kw = compute_indexed_emitter_kw(
                            em_cal["passive_nominal_kw"],
                            supply_temp,
                            return_temp,
                            ref_in_temp,
                            em_cal["delta_t_nominal_k"],
                            em_cal["exponent_passive"],
                        ) * qty
                        mode = "passive_convection"
                        r_passive_kw += cur_kw
                else:
                    valve_open = True
                    if ctrl_relays:
                        valve_open = any(_is_entity_active(rel) for rel in ctrl_relays)
                    elif ctrl_therms:
                        valve_open = any(str(th.get("state") or "").lower() != "off" for th in ctrl_therms)

                    if valve_open:
                        cur_kw = compute_indexed_emitter_kw(
                            em_cal["active_nominal_kw"],
                            supply_temp,
                            return_temp,
                            ref_in_temp,
                            em_cal["delta_t_nominal_k"],
                            em_cal["exponent_active"],
                        ) * qty
                        mode = "radiative"
                        r_active_kw += cur_kw

            fan_info = {
                "fan_power_w": 0.0,
                "active_speed": 0,
                "default_speed": 1,
                "speed1_w": 0.0,
                "speed2_w": 0.0,
                "speed3_w": 0.0,
                "source": "none",
                "source_label": "—",
                "measured_entity_ids": [],
                "speed_entity_id": None,
            }
            if em_cal["category"] == "fancoil":
                room_named_fc_powers = [
                    e for e in by_role.get("hvac_power", [])
                    if _room_name_matches(e.get("group_name") or "", r_name)
                    and not e.get("target_type")
                    and any(
                        k in f"{e.get('entity_id', '')} {e.get('friendly_name', '')}".lower()
                        for k in ("fancoil", "fan_coil", "fan-coil")
                    )
                ]
                fan_entities = _dedup_entities(
                    paired_ents
                    + ctrl_relays
                    + ctrl_therms
                    + ((room_unlinked_fc_powers + room_named_fc_powers) if len(room_fc_links) == 1 else [])
                )
                fan_info = compute_fancoil_fan_power(
                    is_fan_running=(mode == "active_fan"),
                    quantity=qty,
                    fan_spec=fancoil_fan_specs.get(em_id),
                    paired_entities=fan_entities,
                )
                fc_w = float(fan_info["fan_power_w"] or 0.0)
                r_fancoil_fan_w += fc_w
                # Csak fűtött helyiségben, aktív ventilátorüzemben (nem standby) számoljuk hőnyereségnek
                if is_heated and (mode == "active_fan" or (fan_info.get("source") == "measured_sensor" and fc_w > 5.0)):
                    total_fancoil_fan_heat_w += fc_w
                for mid in fan_info.get("measured_entity_ids") or []:
                    fancoil_measured_eids.add(mid)
                for fe in fan_entities:
                    if _extract_entity_power_w(fe) is not None and fe.get("entity_id"):
                        fancoil_measured_eids.add(fe["entity_id"])

            emitter_details.append({
                "link_id": link_id,
                "emitter_id": em_id,
                "name": em_cal["name"],
                "category": em_cal["category"],
                "quantity": qty,
                "manifold_circuit": emitter_manifold_map.get(link_id),
                "mode": mode,
                "status": em_status,
                "target_temp": em_target_temp,
                "current_kw": round(cur_kw, 2),
                "nominal_active_kw": round(em_cal["active_nominal_kw"] * qty, 2),
                "nominal_passive_kw": round(em_cal["passive_nominal_kw"] * qty, 2),
                "fan_power_w": fan_info["fan_power_w"],
                "fan_active_speed": fan_info["active_speed"],
                "fan_default_speed": fan_info["default_speed"],
                "fan_speed1_w": fan_info["speed1_w"],
                "fan_speed2_w": fan_info["speed2_w"],
                "fan_speed3_w": fan_info["speed3_w"],
                "fan_power_source": fan_info["source"],
                "fan_power_source_label": fan_info["source_label"],
                "fan_speed_entity_id": fan_info["speed_entity_id"],
                "paired_entities": [e["entity_id"] for e in paired_ents],
            })

        # Helyi hőtermelők: Klímák (AC) ÉS Elektromos fűtések (befújó, infrapanel, konvektor stb.)
        room_unlinked_acs = [
            e for e in (by_role.get("ac_thermostat", []) + by_role.get("ac_unit", []))
            if _room_name_matches(e.get("group_name") or "", r_name) and not e.get("target_type")
        ]
        room_unlinked_elecs = [
            e for e in (by_role.get("electric_heater_thermostat", []) + by_role.get("electric_heater_switch", []))
            if _room_name_matches(e.get("group_name") or "", r_name) and not e.get("target_type")
        ]
        room_unlinked_elec_levels = [
            e for e in by_role.get("electric_heater_level", [])
            if _room_name_matches(e.get("group_name") or "", r_name) and not e.get("target_type")
        ]

        room_unlinked_hvac_powers = [
            e for e in by_role.get("hvac_power", [])
            if _room_name_matches(e.get("group_name") or "", r_name)
            and not e.get("target_type")
            and e.get("entity_id") not in fancoil_measured_eids
            and not any(
                k in f"{e.get('entity_id', '')} {e.get('friendly_name', '')}".lower()
                for k in ("fancoil", "fan_coil", "fan-coil")
            )
        ]

        room_non_boiler_gen_links = [
            gl for gl in room_generators_links
            if int(gl.get("room_id") or -1) == rid
            and _classify_generator_kind(generator_defs.get(int(gl.get("generator_id") or -1), {})) != "boiler"
        ]
        room_electric_gen_links = [
            gl for gl in room_non_boiler_gen_links
            if _classify_generator_kind(generator_defs.get(int(gl.get("generator_id") or -1), {})) == "electric"
        ]

        generator_details: List[Dict[str, Any]] = []
        r_ac_heating_active = False

        for g_link in room_generators_links:
            if int(g_link.get("room_id") or -1) != rid:
                continue
            g_link_id = int(g_link.get("id") or -1)
            gen_id = int(g_link.get("generator_id") or -1)
            g_qty = safe_float(g_link.get("quantity") or g_link.get("count")) or 1.0
            gen_def = generator_defs.get(gen_id, {})
            gen_name = str(gen_def.get("name") or f"Hőtermelő #{gen_id}")
            gen_kw = (safe_float(gen_def.get("power_kw")) or 0.0) * g_qty
            gen_kind = _classify_generator_kind(gen_def)

            raw_scop = safe_float(gen_def.get("scop") or gen_def.get("cop") or gen_def.get("efficiency"))
            if raw_scop is not None and raw_scop > 10.0:
                raw_scop = raw_scop / 100.0

            paired_gen_ents = _dedup_entities(
                paired_by_target.get(f"room_generator:{g_link_id}", [])
                + paired_by_target.get(f"heat_generator:{gen_id}", [])
            )

            power_candidates = list(paired_gen_ents)
            if gen_kind != "boiler" and len(room_non_boiler_gen_links) == 1:
                power_candidates = _dedup_entities(power_candidates + room_unlinked_hvac_powers)

            gen_measured_w = 0.0
            gen_has_meter = False
            gen_meter_eids: List[str] = []
            for pe in power_candidates:
                pw = _extract_entity_power_w(pe)
                if pw is not None:
                    gen_measured_w += pw
                    gen_has_meter = True
                    eid = str(pe.get("entity_id") or "")
                    if eid:
                        gen_meter_eids.append(eid)
                        generator_measured_power_eids.add(eid)

            paired_ctrl_ents = [
                e for e in paired_gen_ents
                if _extract_entity_power_w(e) is None
                and str(e.get("role") or "").lower() not in (
                    "hvac_power", "fancoil_power", "power", "ac_power",
                    "electric_heater_power", "electric_heater_level",
                )
                and not str(e.get("entity_id") or "").lower().startswith(("select.", "input_select.", "number.", "input_number."))
            ]

            if paired_ctrl_ents:
                ctrl_ents = paired_ctrl_ents
            elif gen_kind == "electric":
                ctrl_ents = room_unlinked_elecs
            else:
                ctrl_ents = room_unlinked_acs

            is_cooling_now = any(
                (not str(ent.get("entity_id") or "").startswith("switch.")) and _is_climate_cooling(ent)
                for ent in ctrl_ents
            )
            if is_cooling_now and gen_kind == "ac":
                any_ac_cooling = True

            is_heating_now = (not is_cooling_now) and any(
                _is_entity_active(ent) if str(ent.get("entity_id") or "").startswith("switch.") else _is_climate_heating(ent)
                for ent in ctrl_ents
            )

            dev_state = "unlinked"
            dev_target = None
            if ctrl_ents:
                first_ent = ctrl_ents[0]
                if str(first_ent.get("entity_id") or "").startswith("switch."):
                    dev_state = "on" if _is_entity_active(first_ent) else "off"
                else:
                    dev_state = _climate_status_label(first_ent)
                    attrs0 = first_ent.get("attributes") or {}
                    dev_target = safe_float(attrs0.get("temperature"))
            elif gen_has_meter:
                meter_thresh_w = 40.0 if gen_kind == "ac" else 25.0
                dev_state = "on" if gen_measured_w > meter_thresh_w else "off"
                is_heating_now = gen_measured_w > meter_thresh_w

            detected_level = None
            detected_level_eid = None
            detected_level_source = ""
            if gen_kind == "electric":
                e_spec = electric_heater_specs.get(g_link_id) or {}
                unlinked_lvl = room_unlinked_elec_levels if len(room_electric_gen_links) == 1 else []
                detected_level, detected_level_eid, detected_level_source = _detect_electric_heater_level(
                    configured_level_eid=str(e_spec.get("level_entity_id") or ""),
                    paired_entities=paired_gen_ents,
                    ctrl_entities=ctrl_ents,
                    unlinked_room_level_ents=unlinked_lvl,
                    all_ha_states=all_ha_states,
                )

            if is_heating_now and gen_kind == "ac":
                r_ac_heating_active = True
                active_ac_units_count += 1

            all_generator_units.append({
                "link_id": g_link_id,
                "room_id": rid,
                "generator_id": gen_id,
                "name": gen_name,
                "kind": gen_kind,
                "quantity": g_qty,
                "nominal_kw": gen_kw,
                "is_heating": is_heating_now,
                "is_cooling": is_cooling_now,
                "has_ctrl": bool(ctrl_ents),
                "has_power_meter": gen_has_meter,
                "measured_w": round(gen_measured_w, 1) if gen_has_meter else None,
                "default_scop": raw_scop,
                "detected_level": detected_level,
                "detected_level_entity_id": detected_level_eid,
                "detected_level_source": detected_level_source,
            })

            generator_details.append({
                "link_id": g_link_id,
                "generator_id": gen_id,
                "name": gen_name,
                "kind": gen_kind,
                "nominal_kw": round(gen_kw, 2),
                "current_kw": 0.0,
                "estimated_elec_kw": round(gen_measured_w / 1000.0, 2) if gen_has_meter else 0.0,
                "estimated_elec_w": round(gen_measured_w, 1) if gen_has_meter else 0.0,
                "has_power_meter": gen_has_meter,
                "measured_entity_ids": gen_meter_eids,
                "source": "measured_sensor" if gen_has_meter else "idle",
                "source_label": "Valós HA mérő" if gen_has_meter else "Áll",
                "calc_mode": "fixed_nominal" if gen_kind == "electric" else "scop_house_cap",
                "active_level": None,
                "detected_level": detected_level,
                "detected_level_entity_id": detected_level_eid,
                "detected_level_source": detected_level_source,
                "state": dev_state,
                "target_temp": dev_target,
                "is_heating": is_heating_now,
                "paired_entities": [e["entity_id"] for e in paired_gen_ents],
            })

        target_temp = safe_float(r.get("target_temp") or r.get("target_temp_c"))
        hvac_action = None
        for gen in generator_details:
            if gen["is_heating"]:
                target_temp = gen["target_temp"] if gen["target_temp"] is not None else target_temp
                hvac_action = "heating"
                break
        if hvac_action is None:
            for em in emitter_details:
                if em["status"] in ("heating", "on"):
                    target_temp = em["target_temp"] if em["target_temp"] is not None else target_temp
                    hvac_action = "heating"
                    break
        if target_temp is None:
            for gen in generator_details:
                if gen["target_temp"] is not None:
                    target_temp = gen["target_temp"]
                    break
        if target_temp is None:
            for em in emitter_details:
                if em["target_temp"] is not None:
                    target_temp = em["target_temp"]
                    break

        total_emitters_active_kw += r_active_kw
        total_emitters_passive_kw += r_passive_kw
        total_fancoil_fan_power_w += r_fancoil_fan_w

        rooms_processed.append({
            "room_id": rid,
            "name": r_name,
            "area_m2": area_m2,
            "is_heated": is_heated,
            "h_total_wk": r_h_wk,
            "h_base_total_wk": round(r_h_base_total, 2),
            "h_opaque_wk": round(r_h_opaque, 2),
            "h_windows_wk": round(r_h_win, 2),
            "h_vent_base_wk": round(r_h_vent_base, 2),
            "h_vent_extra_wk": r_h_vent_extra,
            "h_vent_wk": r_h_vent_dynamic,
            "open_windows_count": r_open_windows,
            "open_doors_count": r_open_doors,
            "ventilation_active": (r_open_windows + r_open_doors) > 0,
            "openings_sensors": contact_statuses,
            "measured_temp": round(r_temp, 1) if r_temp is not None else None,
            "target_temp": round(target_temp, 1) if target_temp is not None else None,
            "hvac_action": hvac_action,
            "heat_loss_w": r_loss_w,
            "emitter_active_kw": round(r_active_kw, 2),
            "emitter_passive_kw": round(r_passive_kw, 2),
            "fancoil_fan_power_w": round(r_fancoil_fan_w, 1),
            "electric_heating_kw": 0.0,
            "emitter_total_kw": round(r_active_kw + r_passive_kw, 2),
            "net_balance_w": None,
            "ac_heating_active": r_ac_heating_active,
            "emitters": emitter_details,
            "generators": generator_details,
        })

    # 3b. Helyi hőtermelők (klímák + direkt elektromos fűtések fokozattal) egységenkénti számítása
    total_fancoil_fan_power_w = round(total_fancoil_fan_power_w, 1)
    hvac_est = compute_local_generators_power(
        units=all_generator_units,
        outdoor_temp_c=outdoor_temp,
        house_load_w=house_load_w,
        house_base_load_w=effective_house_base_load_w,
        fancoil_fan_power_w=total_fancoil_fan_power_w,
        ac_specs_map=ac_unit_specs,
        default_settings=hvac_est_settings,
        electric_specs_map=electric_heater_specs,
    )

    unassigned_hvac_items = [
        e for e in by_role.get("hvac_power", [])
        if e.get("entity_id") not in fancoil_measured_eids
        and e.get("entity_id") not in generator_measured_power_eids
    ]
    unassigned_hvac_w = _sum_power_w(unassigned_hvac_items) or 0.0

    by_link_results = hvac_est["by_link"]
    hvac_gen_power_w = round(float(hvac_est["total_elec_w"] or 0.0) + float(unassigned_hvac_w), 1)
    hvac_power_w = round(hvac_gen_power_w + total_fancoil_fan_power_w, 1)
    total_electric_heating_kw = round(hvac_gen_power_w / 1000.0, 2)
    local_gen_thermal_kw = float(hvac_est["total_thermal_kw"] or 0.0)

    ac_power_w = 0.0
    direct_elec_power_w = 0.0
    cooling_power_w = 0.0
    mech_power_w = float(total_fancoil_fan_power_w or 0.0)
    total_hvac_cooling_kw = float(hvac_est.get("total_cooling_kw") or 0.0)

    for rm in rooms_processed:
        r_local_thermal_kw = 0.0
        r_local_elec_kw = 0.0
        r_local_cool_elec_kw = 0.0
        for gen in rm["generators"]:
            g_res = by_link_results.get(gen["link_id"])
            if g_res:
                gen["estimated_elec_w"] = g_res["elec_w"]
                gen["estimated_elec_kw"] = g_res["elec_kw"]
                gen["current_kw"] = g_res["thermal_kw"]
                gen["cooling_kw"] = round(float(g_res.get("cooling_kw") or 0.0), 2)
                gen["is_cooling"] = bool(g_res.get("is_cooling"))
                gen["source"] = g_res["source"]
                gen["source_label"] = g_res["source_label"]
                gen["calc_mode"] = g_res.get("calc_mode") or gen["calc_mode"]
                gen["active_level"] = g_res.get("active_level")

                g_elec_w = max(0.0, float(g_res.get("elec_w") or 0.0))
                g_therm_kw = max(0.0, float(g_res.get("thermal_kw") or 0.0))
                # Fűtési és hűtési villamos fogyasztás tiszta elválasztása (készenlét kizárásával)
                g_heat_elec_w = max(
                    0.0,
                    float(g_res["heating_elec_w"]) if "heating_elec_w" in g_res else (g_elec_w if g_therm_kw > 0.0 else 0.0),
                )
                g_cool_elec_w = max(0.0, float(g_res.get("cooling_elec_w") or 0.0))
                r_local_thermal_kw += g_therm_kw
                r_local_elec_kw += g_heat_elec_w / 1000.0
                r_local_cool_elec_kw += g_cool_elec_w / 1000.0
                cooling_power_w += g_cool_elec_w

                gen_kind = str(gen.get("kind") or "").strip().lower()
                if gen_kind == "electric":
                    direct_elec_power_w += g_heat_elec_w
                elif gen_kind == "ac":
                    ac_power_w += g_heat_elec_w
                else:
                    g_blob = " ".join(
                        str(gen.get(k) or "")
                        for k in ("category", "generator_type", "sub_type", "name", "type")
                    ).lower()
                    is_direct_gen = any(
                        k in g_blob
                        for k in (
                            "electric_convector", "infrared_panel", "electric_fan",
                            "convector", "konvektor", "infrared", "infra",
                            "hősugárzó", "panel", "direct", "resistive",
                        )
                    )
                    if is_direct_gen:
                        direct_elec_power_w += g_heat_elec_w
                    else:
                        ac_power_w += g_heat_elec_w

        rm["electric_heating_kw"] = round(r_local_elec_kw, 2)
        rm["electric_cooling_kw"] = round(r_local_cool_elec_kw, 2)
        rm["emitter_total_kw"] = round(rm["emitter_active_kw"] + rm["emitter_passive_kw"] + r_local_thermal_kw, 2)
        if rm["heat_loss_w"] is not None:
            rm["net_balance_w"] = round((rm["emitter_total_kw"] * 1000.0) - rm["heat_loss_w"], 0)

    # Hőtermelőhöz nem rendelt hvac_power mérők (fűtés, hűtés és gépészeti segédüzem szétválasztása)
    default_unassigned_cop = estimate_cop_for_outdoor_temp(
        float(hvac_est_settings.get("default_ac_scop") or 3.6),
        outdoor_temp,
    )
    has_ac_cfg = any(_classify_generator_kind(g) == "ac" for g in generator_defs.values())
    has_direct_cfg = any(_classify_generator_kind(g) == "electric" for g in generator_defs.values())
    is_heating_conditions = (outdoor_temp is None) or (indoor_temp is None) or ((indoor_temp - outdoor_temp) >= 2.0)

    unassigned_hvac_thermal_kw = 0.0
    for u_item in unassigned_hvac_items:
        pw = _extract_entity_power_w(u_item)
        if pw is None or pw < 25.0:
            # Készenléti / standby fogyasztás nem számít aktív fogyasztásnak
            continue
        u_blob = f"{u_item.get('entity_id', '')} {u_item.get('friendly_name', '')} {u_item.get('group_name', '')}".lower()
        if any(k in u_blob for k in ("szivattyú", "szivattyu", "pump", "kazán", "kazan", "boiler", "puffer", "buffer")):
            # Gépészeti segédüzem / kazánházi szivattyú: külön mech_power_w-be kerül, nem klímahő
            mech_power_w += pw
            continue
        is_u_direct = any(
            k in u_blob
            for k in (
                "infra", "konvektor", "convector", "panel", "befúj", "befuj",
                "hősugárzó", "hosugarzo", "electric", "törölköző", "torolkozo",
                "radiátor", "radiator", "fűtő", "futo",
            )
        )
        is_u_ac = any(
            k in u_blob
            for k in (
                "klíma", "klima", "ac_", "_ac", " ac", "heat_pump", "hőszivattyú", "hoszivattyu",
                "gree", "aux", "daikin", "mitsubishi", "midea", "fisher", "lg", "samsung",
                "panasonic", "hisense", "vivax", "toshiba", "fujitsu", "sinclair", "syen", "cascade",
            )
        )
        if is_u_direct:
            direct_elec_power_w += pw
            unassigned_hvac_thermal_kw += pw / 1000.0
        elif is_u_ac or (has_ac_cfg and not has_direct_cfg):
            if (not any_ac_cooling) and is_heating_conditions and pw >= 40.0:
                ac_power_w += pw
                unassigned_hvac_thermal_kw += (pw / 1000.0) * default_unassigned_cop
            elif (any_ac_cooling or (not is_heating_conditions)) and pw >= 40.0:
                cooling_power_w += pw
        elif pw >= 40.0 and is_heating_conditions and not any_ac_cooling:
            direct_elec_power_w += pw
            unassigned_hvac_thermal_kw += pw / 1000.0

    fancoil_fan_thermal_kw = total_fancoil_fan_heat_w / 1000.0
    total_hvac_thermal_kw = round(local_gen_thermal_kw + fancoil_fan_thermal_kw + unassigned_hvac_thermal_kw, 3)

    # 4. Teljes épület dinamikus hővesztesége és valós (hasznosítható) puffer-tartalék
    h_total_base_wk = safe_float(sys_cal.get("h_total_wk")) or 0.0
    h_vent_base_sys_wk = safe_float(sys_cal.get("h_ventilation_wk")) or 0.0
    total_vent_extra_wk = round(total_vent_extra_wk, 2)
    h_vent_dynamic_sys_wk = round(h_vent_base_sys_wk + total_vent_extra_wk, 2)
    h_total_wk = round(h_total_base_wk + total_vent_extra_wk, 2)

    building_loss_w = None
    building_loss_kw = None
    if delta_t_building is not None and h_total_wk > 0:
        building_loss_w = round(h_total_wk * max(0.0, delta_t_building), 0)
        building_loss_kw = round(building_loss_w / 1000.0, 2)

    buf_state = compute_buffer_state(
        buffer_temp_c=buffer_temp,
        return_temp_c=return_temp,
        buffer_volume_l=buffer_vol_l,
        pump_start_c=pump_start_temp,
        return_min_c=min_return_temp,
        max_buffer_c=buffer_max_temp,
        building_loss_kw=(building_loss_kw + (buffer_standby_w / 1000.0)) if building_loss_kw is not None else None,
        circuit_thermal_kw=total_discharge_kw if pump_running else 0.0,
        ambient_ref_c=boiler_room_temp,
        trend_c_per_h=buffer_trend_c_per_h,
    )

    if not boiler_items and buf_state["is_charging"]:
        boiler_running = True

    buffer_stored_kwh = None
    buffer_charge_pct = None
    bridge_hours_building = None
    bridge_hours_circuit = None

    if buffer_temp is not None and buffer_vol_l > 0:
        return_blocked_discharge = (
            return_temp is not None
            and return_temp < min_return_temp
            and not emitters_active_allowed
            and not buf_state["is_charging"]
            and not boiler_running
        )
        if not pump_running or buf_state["usable_kwh"] <= 0.0 or return_blocked_discharge:
            buffer_stored_kwh = 0.0
            buffer_charge_pct = 0
            bridge_hours_building = 0.0
            bridge_hours_circuit = None
        else:
            buffer_stored_kwh = buf_state["usable_kwh"]
            buffer_charge_pct = round(buf_state["usable_pct"], 0)
            if building_loss_kw and (building_loss_kw + buffer_standby_w / 1000.0) > 0.05:
                bridge_hours_building = round(
                    buffer_stored_kwh / (building_loss_kw + (buffer_standby_w / 1000.0)), 2
                )
            if total_discharge_kw > 0.15:
                bridge_hours_circuit = round(buffer_stored_kwh / total_discharge_kw, 2)

    # 5. Villamos energia és Napenergia mérleg
    battery_soc = _avg_role(by_role.get("battery_soc", []))
    pv_forecast_kwh = _sum_energy_kwh(by_role.get("pv_forecast", []))

    solar_cfg = static.get("solar") or {}
    bat_cap_kwh = safe_float(solar_cfg.get("battery_capacity_kwh") or solar_cfg.get("battery_kwh")) or 0.0
    battery_stored_kwh = round(bat_cap_kwh * (battery_soc / 100.0), 2) if (battery_soc is not None and bat_cap_kwh > 0) else None

    self_sufficiency_pct = None
    if house_load_w is not None and house_load_w > 10:
        grid_imp = max(0.0, grid_power_w or 0.0)
        self_sup = max(0.0, house_load_w - grid_imp)
        self_sufficiency_pct = round(min(100.0, (self_sup / house_load_w) * 100.0), 0)

    # 6. Gépészeti beavatkozók és nyitott nyílászárók listája
    actuators: List[Dict[str, Any]] = []
    for role_key, icon in [
        ("boiler_state", "🪵"),
        ("boiler_thermostat", "🪵"),
        ("pump_state", "💧"),
        ("valve_state", "🔀"),
        ("fancoil_relay", "🔌"),
        ("electric_heater_switch", "⚡"),
        ("electric_heater_thermostat", "🔥"),
        ("ac_thermostat", "❄️"),
        ("ac_unit", "❄️"),
    ]:
        for item in by_role.get(role_key, []):
            actuators.append({
                "name": f"{item['group_name']}: {item['friendly_name']}" if item.get("group_name") else item["friendly_name"],
                "role": role_key,
                "icon": icon,
                "state": _climate_status_label(item) if "thermostat" in role_key else str(item["state"]),
                "online": item["online"],
            })

    for role_key, icon in [("window_contact", "🪟"), ("door_contact", "🚪")]:
        for item in by_role.get(role_key, []):
            if _is_contact_open(item):
                actuators.append({
                    "name": f"{item['group_name']}: {item['friendly_name']}" if item.get("group_name") else item["friendly_name"],
                    "role": role_key,
                    "icon": icon,
                    "state": "Nyitva",
                    "online": item["online"],
                })

    # 6b. Nem mért hőforrások ellenőrzése és élő gázfűtési teljesítmény becslése
    live_gas_thermal_kw = 0.0
    conn_u = _get_db()
    try:
        has_unmeasured_heat, unmeasured_heat_reasons = detect_unmeasured_heat_sources(
            conn_u,
            supply_temp_online=(supply_temp is not None),
            return_temp_online=(return_temp is not None),
            gas_meter_online=(gas_meter_m3 is not None),
        )
        if gas_meter_m3 is not None:
            r_g = conn_u.execute(
                "SELECT gas_thermal_kw FROM telemetry_snapshots WHERE gas_meter_m3 IS NOT NULL ORDER BY ts_epoch DESC LIMIT 1"
            ).fetchone()
            if r_g and r_g["gas_thermal_kw"] is not None:
                live_gas_thermal_kw = round(float(r_g["gas_thermal_kw"]), 2)
    finally:
        conn_u.close()

    # 7. Idősoros mentés SQLite-ba
    ac_power_w = round(ac_power_w, 1)
    direct_elec_power_w = round(direct_elec_power_w, 1)
    cooling_power_w = round(cooling_power_w, 1)
    mech_power_w = round(mech_power_w, 1)

    if persist and ctx["ha_online"]:
        snap_payload = {
            "outdoor_temp": outdoor_temp,
            "indoor_temp": indoor_temp,
            "buffer_temp": buffer_temp,
            "supply_temp": supply_temp,
            "return_temp": return_temp,
            "building_loss_kw": building_loss_kw,
            "circuit_thermal_kw": circuit_thermal_kw,
            "buffer_stored_kwh": buffer_stored_kwh,
            "pv_power_w": pv_power_w,
            "house_load_w": house_load_w,
            "grid_power_w": grid_power_w,
            "battery_power_w": battery_power_w,
            "battery_soc": battery_soc,
            "hvac_power_w": hvac_power_w,
            "ac_power_w": ac_power_w,
            "direct_elec_power_w": direct_elec_power_w,
            "cooling_power_w": cooling_power_w,
            "mech_power_w": mech_power_w,
            "hvac_thermal_kw": total_hvac_thermal_kw,
            "unmeasured_heat": 1 if has_unmeasured_heat else 0,
            "gas_meter_m3": gas_meter_m3,
            "water_meter_m3": water_meter_m3,
            "elec_meter_kwh": elec_meter_kwh,
            "elec_export_meter_kwh": elec_export_meter_kwh,
            "sewage_meter_m3": sewage_meter_m3,
        }
        conn_w = _get_db()
        try:
            _persist_snapshot_and_rollup(conn_w, snap_payload)
            if gas_meter_m3 is not None:
                r_g2 = conn_w.execute(
                    "SELECT gas_thermal_kw FROM telemetry_snapshots WHERE gas_meter_m3 IS NOT NULL ORDER BY ts_epoch DESC LIMIT 1"
                ).fetchone()
                if r_g2 and r_g2["gas_thermal_kw"] is not None:
                    live_gas_thermal_kw = round(float(r_g2["gas_thermal_kw"]), 2)
        finally:
            conn_w.close()

    heated_area_m2 = sum(
        safe_float(r.get("area_m2")) or 0.0
        for r in room_cals.values()
        if r.get("is_heated", 1)
    )

    return {
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "ha_online": ctx["ha_online"],
        "monitored_count": len(entities),
        "weather": weather_summary,
        "actuators": actuators,
        "thermal": {
            "outdoor_temp": round(outdoor_temp, 1) if outdoor_temp is not None else None,
            "indoor_temp": round(indoor_temp, 1) if indoor_temp is not None else None,
            "boiler_room_temp": round(boiler_room_temp, 1),
            "delta_t_building": delta_t_building,
            "heated_area_m2": round(heated_area_m2, 1),
            "h_total_wk": h_total_wk,
            "h_base_total_wk": round(h_total_base_wk, 2),
            "h_envelope_wk": round(safe_float(sys_cal.get("h_envelope_wk")) or 0.0, 2),
            "h_windows_wk": round(safe_float(sys_cal.get("h_windows_wk")) or 0.0, 2),
            "h_ventilation_base_wk": round(h_vent_base_sys_wk, 2),
            "h_ventilation_extra_wk": total_vent_extra_wk,
            "h_ventilation_wk": h_vent_dynamic_sys_wk,
            "open_windows_count": total_open_windows,
            "open_doors_count": total_open_doors,
            "building_loss_w": building_loss_w,
            "building_loss_kw": building_loss_kw,
            "building_time_constant_h": safe_float(sys_cal.get("building_time_constant_h")) or 0.0,
            "hvac_thermal_kw": total_hvac_thermal_kw,
            "gas_thermal_kw": live_gas_thermal_kw,
            "unmeasured_heat": has_unmeasured_heat,
            "unmeasured_heat_reasons": unmeasured_heat_reasons,
        },
        "hydraulic": {
            "buffer_volume_l": buffer_vol_l,
            "buffer_temp": round(buffer_temp, 1) if buffer_temp is not None else None,
            "supply_temp": round(supply_temp, 1) if supply_temp is not None else None,
            "return_temp": round(return_temp, 1) if return_temp is not None else None,
            "boiler_temp": round(boiler_temp, 1) if boiler_temp is not None else None,
            "delta_t_water": delta_t_water,
            "pump_running": pump_running,
            "boiler_running": boiler_running,
            "emitters_active_allowed": emitters_active_allowed,
            "fancoil_interlock_state": interlock_state["fancoil_state"],
            "fancoil_interlock_label": interlock_state["fancoil_label"],
            "pump_start_threshold_c": pump_start_temp,
            "pump_threshold_mode": pump_th["mode"],
            "min_return_threshold_c": min_return_temp,
            "return_threshold_mode": ret_th["mode"],
            "boiler_threshold_mode": boiler_th["mode"],
            "active_flow_lpm": active_flow_lpm,
            "active_circuits": active_circuits,
            "flow_source": flow_source,
            "hx_efficiency_pct": round(hx_eff * 100.0, 1),
            "circuit_thermal_kw": circuit_thermal_kw,
            "buffer_standby_w": buffer_standby_w,
            "total_discharge_kw": total_discharge_kw,
            "buffer_stored_kwh": buffer_stored_kwh,
            "buffer_charge_pct": buffer_charge_pct,
            "buffer_usable_floor_c": buf_state["usable_floor_c"],
            "buffer_max_usable_kwh": buf_state["max_usable_kwh"],
            "buffer_total_kwh": buf_state["total_above_ambient_kwh"],
            "buffer_deficit_kwh": buf_state["deficit_to_start_kwh"],
            "buffer_trend_c_per_h": buffer_trend_c_per_h,
            "buffer_is_charging": buf_state["is_charging"],
            "buffer_charge_kw": buf_state["charge_power_kw"],
            "buffer_eta_usable_min": buf_state["eta_to_usable_min"],
            "buffer_autonomy_label": buf_state["autonomy_label"],
            "buffer_status_mode": buf_state["status_mode"],
            "bridge_hours_building": bridge_hours_building,
            "bridge_hours_circuit": bridge_hours_circuit,
            "emitters_active_total_kw": round(total_emitters_active_kw, 2),
            "emitters_passive_total_kw": round(total_emitters_passive_kw, 2),
            "fancoil_fan_power_w": total_fancoil_fan_power_w,
            "electric_heating_total_kw": round(total_electric_heating_kw, 2),
            "ac_thermal_est_kw": round(total_hvac_thermal_kw, 2),
            "active_ac_units_count": active_ac_units_count,
        },
        "electrical": {
            "pv_power_w": round(pv_power_w, 0) if pv_power_w is not None else None,
            "house_load_w": round(house_load_w, 0) if house_load_w is not None else None,
            "house_load_online": house_load_w is not None,
            "grid_power_w": round(grid_power_w, 0) if grid_power_w is not None else None,
            "battery_power_w": round(battery_power_w, 0) if battery_power_w is not None else None,
            "battery_soc": round(battery_soc, 0) if battery_soc is not None else None,
            "battery_stored_kwh": battery_stored_kwh,
            "hvac_power_w": round(hvac_power_w, 0) if hvac_power_w is not None else 0,
            "hvac_gen_power_w": round(hvac_gen_power_w, 0),
            "cooling_power_w": round(cooling_power_w, 0),
            "mech_power_w": round(mech_power_w, 0),
            "hvac_cooling_est_kw": round(total_hvac_cooling_kw, 2),
            "fancoil_fan_power_w": total_fancoil_fan_power_w,
            "hvac_power_source": hvac_est["source"],
            "hvac_power_source_label": hvac_est["source_label"],
            "hvac_power_estimated": hvac_est["is_estimated"],
            "hvac_thermal_est_kw": total_hvac_thermal_kw,
            "hvac_estimation_settings": hvac_est_settings,
            "base_load_mode": base_load_mode,
            "effective_house_base_load_w": effective_house_base_load_w,
            "auto_base_load": auto_base_load_info,
            "pv_forecast_kwh": round(pv_forecast_kwh, 2) if pv_forecast_kwh is not None else None,
            "self_sufficiency_pct": self_sufficiency_pct,
        },
        "utilities": {
            "gas_meter_m3": round(gas_meter_m3, 3) if gas_meter_m3 is not None else None,
            "gas_thermal_kw": live_gas_thermal_kw,
            "water_meter_m3": round(water_meter_m3, 3) if water_meter_m3 is not None else None,
            "sewage_meter_m3": round(sewage_meter_m3, 3) if sewage_meter_m3 is not None else None,
            "elec_meter_kwh": round(elec_meter_kwh, 3) if elec_meter_kwh is not None else None,
            "elec_export_meter_kwh": round(elec_export_meter_kwh, 3) if elec_export_meter_kwh is not None else None,
        },
        "rooms": rooms_processed,
    }


def get_telemetry_history(hours: int = 24) -> Dict[str, Any]:
    """Visszaadja az elmúlt N óra idősoros mintáit és az elmúlt 7 nap kWh összesítőjét."""
    conn = _get_db()
    try:
        ensure_telemetry_tables(conn)
        cutoff = int(time.time()) - (max(1, min(168, hours)) * 3600)
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM telemetry_snapshots WHERE ts_epoch >= ? ORDER BY ts_epoch ASC",
                (cutoff,),
            ).fetchall()
        ]
        daily = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM daily_energy_rollup ORDER BY date_str DESC LIMIT 7"
            ).fetchall()
        ]
        return {
            "hours": hours,
            "samples": rows,
            "daily_summary": list(reversed(daily)),
        }
    finally:
        conn.close()
