import calendar
import sqlite3
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from core_engine.ha_processor import ensure_telemetry_tables
from core_engine.param_calibrator import get_db
from web_ui.dashboard.common import load_dashboard_context, safe_float

router = APIRouter()

VALID_UTILITY_TYPES = ("gas", "elec", "water")
VALID_SOURCE_MODES = ("auto", "ha", "manual")
VALID_WOOD_UNITS = ("q", "kg", "m3", "erdei_m3")

DEFAULT_ENERGY_COST_SETTINGS: Dict[str, Any] = {
    "billing_period_start_month": 8,
    "billing_period_start_day": 1,
    "tiered_pricing_enabled": True,
    # Földgáz (magyar rezsicsökkentés: 63 645 MJ/év + nagycsaládos pótlék)
    "gas_enabled": True,
    "gas_source_mode": "auto",
    "gas_tier_enabled": True,
    "gas_tier1_limit_mj": 63645.0,
    "gas_family_children": 0,
    "gas_mj_per_m3": 34.0,
    "gas_calorific_basis": "lhv",          # "lhv" (alsó Hu) vagy "hhv" (felső Hs)
    "gas_calorific_kwh_per_m3": 9.44,      # kWh/m³ (alap: 34,0 / 3,6)
    "gas_boiler_eff_pct": 92.0,            # hatásfok (%) ugyanarra a fűtőérték-alapra
    "gas_non_heating_m3_per_day": 0.0,     # HMV + főzés átlagos napi gázigénye [m³/nap]
    "gas_price_tier1_ft_per_m3": 102.0,    # kedvezményes / alap ár [Ft/m³]
    "gas_price_tier2_ft_per_m3": 747.0,    # versenypiaci ár keret felett [Ft/m³]
    "gas_fixed_fee_ft_per_month": 975.0,   # havi alapdíj [Ft/hó]
    "gas_primary_factor": 1.00,            # földgáz primerenergia-tényező
    "gas_pre_used_value": 0.0,             # mérés előtti elhasznált mennyiség az időszakban
    "gas_pre_used_unit": "m3",             # "m3" vagy "mj"
    # Villamos energia (magyar rezsicsökkentés: 2 523 kWh/év)
    "elec_enabled": True,
    "elec_source_mode": "auto",
    "elec_tier_enabled": True,
    "elec_tier1_limit_kwh": 2523.0,
    "elec_price_tier1_ft_per_kwh": 36.9,
    "elec_price_tier2_ft_per_kwh": 70.1,
    "elec_fixed_fee_ft_per_month": 0.0,
    "elec_h_tariff_enabled": False,
    "elec_h_tariff_ft_per_kwh": 23.5,
    "elec_pre_used_kwh": 0.0,
    # Tűzifa / Biomassza
    "wood_enabled": True,
    "wood_source_mode": "manual",
    "wood_price_ft_per_q": 5500.0,
    "wood_lhv_kwh_per_kg": 4.0,
    "wood_boiler_eff_pct": 75.0,
    "wood_kg_per_m3": 650.0,
    "wood_pre_used_q": 0.0,
    # Víz és csatorna
    "water_enabled": True,
    "water_source_mode": "auto",
    "water_price_ft_per_m3": 450.0,
    "sewer_price_ft_per_m3": 550.0,
    "water_fixed_fee_ft_per_month": 0.0,
    "water_pre_used_m3": 0.0,
}

_ENERGY_COST_COLUMNS: List[Tuple[str, str]] = [
    ("billing_period_start_month", "INTEGER DEFAULT 8"),
    ("billing_period_start_day", "INTEGER DEFAULT 1"),
    ("tiered_pricing_enabled", "INTEGER DEFAULT 1"),
    ("gas_enabled", "INTEGER DEFAULT 1"),
    ("gas_source_mode", "TEXT DEFAULT 'auto'"),
    ("gas_tier_enabled", "INTEGER DEFAULT 1"),
    ("gas_tier1_limit_mj", "REAL DEFAULT 63645.0"),
    ("gas_family_children", "INTEGER DEFAULT 0"),
    ("gas_mj_per_m3", "REAL DEFAULT 34.0"),
    ("gas_calorific_basis", "TEXT DEFAULT 'lhv'"),
    ("gas_calorific_kwh_per_m3", "REAL DEFAULT 9.44"),
    ("gas_boiler_eff_pct", "REAL DEFAULT 92.0"),
    ("gas_non_heating_m3_per_day", "REAL DEFAULT 0.0"),
    ("gas_price_tier1_ft_per_m3", "REAL DEFAULT 102.0"),
    ("gas_price_tier2_ft_per_m3", "REAL DEFAULT 747.0"),
    ("gas_fixed_fee_ft_per_month", "REAL DEFAULT 975.0"),
    ("gas_primary_factor", "REAL DEFAULT 1.00"),
    ("gas_pre_used_value", "REAL DEFAULT 0.0"),
    ("gas_pre_used_unit", "TEXT DEFAULT 'm3'"),
    ("elec_enabled", "INTEGER DEFAULT 1"),
    ("elec_source_mode", "TEXT DEFAULT 'auto'"),
    ("elec_tier_enabled", "INTEGER DEFAULT 1"),
    ("elec_tier1_limit_kwh", "REAL DEFAULT 2523.0"),
    ("elec_price_tier1_ft_per_kwh", "REAL DEFAULT 36.9"),
    ("elec_price_tier2_ft_per_kwh", "REAL DEFAULT 70.1"),
    ("elec_fixed_fee_ft_per_month", "REAL DEFAULT 0.0"),
    ("elec_h_tariff_enabled", "INTEGER DEFAULT 0"),
    ("elec_h_tariff_ft_per_kwh", "REAL DEFAULT 23.5"),
    ("elec_pre_used_kwh", "REAL DEFAULT 0.0"),
    ("wood_enabled", "INTEGER DEFAULT 1"),
    ("wood_source_mode", "TEXT DEFAULT 'manual'"),
    ("wood_price_ft_per_q", "REAL DEFAULT 5500.0"),
    ("wood_lhv_kwh_per_kg", "REAL DEFAULT 4.0"),
    ("wood_boiler_eff_pct", "REAL DEFAULT 75.0"),
    ("wood_kg_per_m3", "REAL DEFAULT 650.0"),
    ("wood_pre_used_q", "REAL DEFAULT 0.0"),
    ("water_enabled", "INTEGER DEFAULT 1"),
    ("water_source_mode", "TEXT DEFAULT 'auto'"),
    ("water_price_ft_per_m3", "REAL DEFAULT 450.0"),
    ("sewer_price_ft_per_m3", "REAL DEFAULT 550.0"),
    ("water_fixed_fee_ft_per_month", "REAL DEFAULT 0.0"),
    ("water_pre_used_m3", "REAL DEFAULT 0.0"),
    ("updated_at", "TEXT DEFAULT ''"),
]


class EnergyCostSettingsPayload(BaseModel):
    billing_period_start_month: int = 8
    billing_period_start_day: int = 1
    tiered_pricing_enabled: bool = True

    gas_enabled: bool = True
    gas_source_mode: str = "auto"
    gas_tier_enabled: bool = True
    gas_tier1_limit_mj: float = 63645.0
    gas_family_children: int = 0
    gas_mj_per_m3: float = 34.0
    gas_calorific_basis: str = "lhv"
    gas_calorific_kwh_per_m3: float = 9.44
    gas_boiler_eff_pct: float = 92.0
    gas_non_heating_m3_per_day: float = 0.0
    gas_price_tier1_ft_per_m3: float = 102.0
    gas_price_tier2_ft_per_m3: float = 747.0
    gas_fixed_fee_ft_per_month: float = 975.0
    gas_primary_factor: float = 1.00
    gas_pre_used_value: float = 0.0
    gas_pre_used_unit: str = "m3"

    elec_enabled: bool = True
    elec_source_mode: str = "auto"
    elec_tier_enabled: bool = True
    elec_tier1_limit_kwh: float = 2523.0
    elec_price_tier1_ft_per_kwh: float = 36.9
    elec_price_tier2_ft_per_kwh: float = 70.1
    elec_fixed_fee_ft_per_month: float = 0.0
    elec_h_tariff_enabled: bool = False
    elec_h_tariff_ft_per_kwh: float = 23.5
    elec_pre_used_kwh: float = 0.0

    wood_enabled: bool = True
    wood_source_mode: str = "manual"
    wood_price_ft_per_q: float = 5500.0
    wood_lhv_kwh_per_kg: float = 4.0
    wood_boiler_eff_pct: float = 75.0
    wood_kg_per_m3: float = 650.0
    wood_pre_used_q: float = 0.0

    water_enabled: bool = True
    water_source_mode: str = "auto"
    water_price_ft_per_m3: float = 450.0
    sewer_price_ft_per_m3: float = 550.0
    water_fixed_fee_ft_per_month: float = 0.0
    water_pre_used_m3: float = 0.0


class MeterReadingCreatePayload(BaseModel):
    utility_type: str
    reading_date: str = ""
    reading_value: float
    unit: str = ""
    is_meter_reset: bool = False
    note: str = ""


class WoodLogCreatePayload(BaseModel):
    log_date: str = ""
    amount: float
    unit: str = "q"
    cost_ft: Optional[float] = None
    note: str = ""


def ensure_energy_cost_tables(conn: sqlite3.Connection) -> None:
    """Létrehozza vagy frissíti az Energiaköltségek modul adatbázis-tábláit és oszlopait."""
    col_sql = ",\n            ".join(f"{name} {col_def}" for name, col_def in _ENERGY_COST_COLUMNS)
    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS energy_cost_settings (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            {col_sql}
        )
    """)

    existing_row = conn.execute("SELECT id FROM energy_cost_settings WHERE id = 1").fetchone()
    if not existing_row:
        conn.execute("INSERT OR IGNORE INTO energy_cost_settings (id) VALUES (1)")
        # Első létrehozáskor átvesszük a meglévő roi_settings árait, ha léteznek
        try:
            roi_exists = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='roi_settings'"
            ).fetchone()
            if roi_exists:
                r = conn.execute("SELECT * FROM roi_settings WHERE id = 1").fetchone()
                if r:
                    rd = dict(r)
                    conn.execute(
                        """
                        UPDATE energy_cost_settings SET
                            wood_price_ft_per_q = COALESCE(?, wood_price_ft_per_q),
                            wood_lhv_kwh_per_kg = COALESCE(?, wood_lhv_kwh_per_kg),
                            wood_boiler_eff_pct = COALESCE(?, wood_boiler_eff_pct),
                            elec_price_tier2_ft_per_kwh = COALESCE(?, elec_price_tier2_ft_per_kwh)
                        WHERE id = 1
                        """,
                        (
                            safe_float(rd.get("wood_price_ft_per_q")),
                            safe_float(rd.get("wood_lhv_kwh_per_kg")),
                            safe_float(rd.get("boiler_eff_pct")),
                            safe_float(rd.get("elec_price_ft_per_kwh")),
                        ),
                    )
        except sqlite3.Error:
            pass

    existing_cols = {
        r[1] for r in conn.execute("PRAGMA table_info(energy_cost_settings)").fetchall()
    }
    for name, col_def in _ENERGY_COST_COLUMNS:
        if name not in existing_cols:
            conn.execute(f"ALTER TABLE energy_cost_settings ADD COLUMN {name} {col_def}")

    conn.execute("""
        CREATE TABLE IF NOT EXISTS utility_meter_readings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            utility_type TEXT NOT NULL,
            reading_date TEXT NOT NULL,
            ts_epoch INTEGER NOT NULL,
            reading_value REAL NOT NULL,
            unit TEXT DEFAULT '',
            source TEXT DEFAULT 'manual',
            is_meter_reset INTEGER DEFAULT 0,
            note TEXT DEFAULT '',
            created_at TEXT DEFAULT ''
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_meter_readings_type_ts ON utility_meter_readings(utility_type, ts_epoch)"
    )

    conn.execute("""
        CREATE TABLE IF NOT EXISTS wood_consumption_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            log_date TEXT NOT NULL,
            ts_epoch INTEGER NOT NULL,
            amount REAL NOT NULL,
            unit TEXT DEFAULT 'q',
            equivalent_kg REAL DEFAULT 0.0,
            cost_ft REAL DEFAULT 0.0,
            source TEXT DEFAULT 'manual',
            note TEXT DEFAULT '',
            created_at TEXT DEFAULT ''
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_wood_logs_ts ON wood_consumption_logs(ts_epoch)"
    )
    conn.commit()


def load_energy_cost_settings(conn: sqlite3.Connection) -> Dict[str, Any]:
    ensure_energy_cost_tables(conn)
    row = conn.execute("SELECT * FROM energy_cost_settings WHERE id = 1").fetchone()
    out = dict(DEFAULT_ENERGY_COST_SETTINGS)
    if not row:
        out["updated_at"] = ""
        return out

    rd = dict(row)
    bool_keys = {
        "tiered_pricing_enabled",
        "gas_enabled",
        "gas_tier_enabled",
        "elec_enabled",
        "elec_tier_enabled",
        "elec_h_tariff_enabled",
        "wood_enabled",
        "water_enabled",
    }
    int_keys = {
        "billing_period_start_month",
        "billing_period_start_day",
        "gas_family_children",
    }

    for k, default_v in DEFAULT_ENERGY_COST_SETTINGS.items():
        raw_v = rd.get(k)
        if k in bool_keys:
            out[k] = bool(int(raw_v)) if raw_v is not None else bool(default_v)
        elif k in int_keys:
            try:
                out[k] = int(raw_v) if raw_v is not None else int(default_v)
            except (TypeError, ValueError):
                out[k] = int(default_v)
        elif k.endswith("_source_mode"):
            s = str(raw_v or default_v).strip().lower()
            out[k] = s if s in VALID_SOURCE_MODES else str(default_v)
        elif k == "gas_calorific_basis":
            s = str(raw_v or default_v).strip().lower()
            out[k] = s if s in ("lhv", "hhv") else "lhv"
        elif k == "gas_pre_used_unit":
            s = str(raw_v or default_v).strip().lower()
            out[k] = s if s in ("m3", "mj") else "m3"
        else:
            val = safe_float(raw_v)
            out[k] = val if val is not None else default_v

    out["billing_period_start_month"] = max(1, min(12, int(out["billing_period_start_month"])))
    out["billing_period_start_day"] = max(1, min(31, int(out["billing_period_start_day"])))
    out["gas_family_children"] = max(0, min(15, int(out["gas_family_children"])))
    out["updated_at"] = str(rd.get("updated_at") or "")
    return out


def sync_energy_costs_to_roi_settings(conn: sqlite3.Connection, cfg: Dict[str, Any]) -> None:
    """Szinkronizálja a közös energiaár- és gázparamétereket a roi_settings táblába."""
    try:
        exists = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='roi_settings'"
        ).fetchone()
        if not exists:
            return
        cols = {r[1] for r in conn.execute("PRAGMA table_info(roi_settings)").fetchall()}
        updates: Dict[str, Any] = {}

        if "wood_price_ft_per_q" in cols:
            updates["wood_price_ft_per_q"] = float(cfg["wood_price_ft_per_q"])
        if "wood_lhv_kwh_per_kg" in cols:
            updates["wood_lhv_kwh_per_kg"] = float(cfg["wood_lhv_kwh_per_kg"])
        if "boiler_eff_pct" in cols:
            updates["boiler_eff_pct"] = float(cfg["wood_boiler_eff_pct"])
        if "elec_price_ft_per_kwh" in cols:
            # Sávos árazásnál a 2. sáv (piaci/megtakarítási határár) vagy kikapcsolt sávnál az 1. sáv ára
            eff_elec = (
                float(cfg["elec_price_tier2_ft_per_kwh"])
                if (cfg["tiered_pricing_enabled"] and cfg["elec_tier_enabled"])
                else float(cfg["elec_price_tier1_ft_per_kwh"])
            )
            updates["elec_price_ft_per_kwh"] = eff_elec

        gas_map = {
            "gas_primary_factor": float(cfg["gas_primary_factor"]),
            "gas_mj_per_m3": float(cfg["gas_mj_per_m3"]),
            "gas_calorific_basis": str(cfg["gas_calorific_basis"]),
            "gas_calorific_kwh_per_m3": float(cfg["gas_calorific_kwh_per_m3"]),
            "gas_boiler_eff_pct": float(cfg["gas_boiler_eff_pct"]),
            "gas_non_heating_m3_per_day": float(cfg["gas_non_heating_m3_per_day"]),
            "gas_tier_enabled": 1 if (cfg["tiered_pricing_enabled"] and cfg["gas_tier_enabled"]) else 0,
            "gas_tier1_limit_mj": float(cfg["gas_tier1_limit_mj"]),
            "gas_family_children": int(cfg["gas_family_children"]),
            "gas_price_tier1_ft_per_m3": float(cfg["gas_price_tier1_ft_per_m3"]),
            "gas_price_tier2_ft_per_m3": float(cfg["gas_price_tier2_ft_per_m3"]),
        }
        for col_name, val in gas_map.items():
            if col_name in cols:
                updates[col_name] = val

        if updates:
            set_clause = ", ".join(f"{k} = ?" for k in updates.keys())
            conn.execute(
                f"UPDATE roi_settings SET {set_clause} WHERE id = 1",
                list(updates.values()),
            )
    except sqlite3.Error:
        pass


def _clamp_day(year: int, month: int, day: int) -> date:
    max_d = calendar.monthrange(year, month)[1]
    return date(year, month, min(max(1, day), max_d))


def compute_billing_period(
    start_month: int = 8,
    start_day: int = 1,
    ref_date: Optional[date] = None,
) -> Dict[str, Any]:
    """
    Meghatározza az aktuális 12 hónapos elszámolási (rezsi) időszakot.
    Magyar alapértelmezés: augusztus 1. – július 31.
    """
    today = ref_date or date.today()
    sm = max(1, min(12, int(start_month)))
    sd = max(1, min(31, int(start_day)))

    candidate = _clamp_day(today.year, sm, sd)
    if today >= candidate:
        p_start = candidate
        next_start = _clamp_day(today.year + 1, sm, sd)
    else:
        p_start = _clamp_day(today.year - 1, sm, sd)
        next_start = candidate

    p_end = next_start - timedelta(days=1)
    total_days = max(1, (p_end - p_start).days + 1)
    elapsed_days = max(1, min(total_days, (today - p_start).days + 1))
    remaining_days = max(0, (p_end - today).days)
    elapsed_ratio = round(elapsed_days / total_days, 4)
    months_elapsed = round((elapsed_days / total_days) * 12.0, 2)

    return {
        "start_date": p_start.isoformat(),
        "end_date": p_end.isoformat(),
        "today_date": today.isoformat(),
        "start_epoch": int(datetime(p_start.year, p_start.month, p_start.day, 0, 0, 0).timestamp()),
        "end_epoch": int(datetime(p_end.year, p_end.month, p_end.day, 23, 59, 59).timestamp()),
        "total_days": total_days,
        "elapsed_days": elapsed_days,
        "remaining_days": remaining_days,
        "elapsed_ratio": elapsed_ratio,
        "elapsed_pct": round(elapsed_ratio * 100.0, 1),
        "months_elapsed": months_elapsed,
        "label": f"{p_start.isoformat()} → {p_end.isoformat()}",
    }


def compute_gas_quota_mj_and_m3(cfg: Dict[str, Any]) -> Tuple[float, float, float]:
    """
    Visszaadja: (teljes_kedvezményes_keret_MJ, teljes_keret_m3, nagycsaládos_pótlék_m3).
    Magyar nagycsaládos kedvezmény: 3 gyermek után +600 m³/év, minden további gyermek után +300 m³/év.
    """
    mj_per_m3 = max(15.0, float(cfg.get("gas_mj_per_m3") or 34.0))
    base_mj = max(0.0, float(cfg.get("gas_tier1_limit_mj") or 63645.0))
    children = max(0, int(cfg.get("gas_family_children") or 0))
    family_bonus_m3 = float(600 + (children - 3) * 300) if children >= 3 else 0.0
    total_limit_mj = base_mj + (family_bonus_m3 * mj_per_m3)
    total_limit_m3 = total_limit_mj / mj_per_m3
    return round(total_limit_mj, 1), round(total_limit_m3, 1), round(family_bonus_m3, 1)


def compute_tiered_gas_breakdown(
    measured_m3: float,
    cfg: Dict[str, Any],
    elapsed_days: int = 365,
    total_days: int = 365,
    months_elapsed: float = 12.0,
    include_pre_used: bool = True,
) -> Dict[str, Any]:
    """
    Kiszámítja a földgáz kedvezményes keretének kihasználtságát és sávos költségét,
    figyelembe véve a mérés előtti keretfelhasználást és a nagycsaládos pótlékot is.
    """
    mj_per_m3 = max(15.0, float(cfg.get("gas_mj_per_m3") or 34.0))
    cal_kwh = max(4.0, float(cfg.get("gas_calorific_kwh_per_m3") or (mj_per_m3 / 3.6)))
    eff = max(0.35, float(cfg.get("gas_boiler_eff_pct") or 92.0) / 100.0)
    p1 = max(0.0, float(cfg.get("gas_price_tier1_ft_per_m3") or 102.0))
    p2 = max(0.0, float(cfg.get("gas_price_tier2_ft_per_m3") or 747.0))
    fixed_mo = max(0.0, float(cfg.get("gas_fixed_fee_ft_per_month") or 0.0))
    tier_active = bool(cfg.get("tiered_pricing_enabled", True)) and bool(cfg.get("gas_tier_enabled", True))

    limit_mj, limit_m3, family_bonus_m3 = compute_gas_quota_mj_and_m3(cfg)

    pre_val = max(0.0, float(cfg.get("gas_pre_used_value") or 0.0)) if include_pre_used else 0.0
    pre_unit = str(cfg.get("gas_pre_used_unit") or "m3").strip().lower()
    if pre_unit == "mj":
        pre_mj = pre_val
        pre_m3 = pre_val / mj_per_m3
    else:
        pre_m3 = pre_val
        pre_mj = pre_val * mj_per_m3

    meas_m3 = max(0.0, float(measured_m3 or 0.0))
    meas_mj = meas_m3 * mj_per_m3

    tot_m3 = pre_m3 + meas_m3
    tot_mj = pre_mj + meas_mj

    if tier_active:
        # Először a mérés előtti mennyiség fogyasztja a keretet
        pre_t1_mj = min(pre_mj, limit_mj)
        pre_t2_mj = max(0.0, pre_mj - pre_t1_mj)

        rem_after_pre_mj = max(0.0, limit_mj - pre_t1_mj)
        meas_t1_mj = min(meas_mj, rem_after_pre_mj)
        meas_t2_mj = max(0.0, meas_mj - meas_t1_mj)

        tot_t1_mj = pre_t1_mj + meas_t1_mj
        tot_t2_mj = pre_t2_mj + meas_t2_mj
        rem_mj = max(0.0, limit_mj - tot_t1_mj)

        pre_t1_m3, pre_t2_m3 = pre_t1_mj / mj_per_m3, pre_t2_mj / mj_per_m3
        meas_t1_m3, meas_t2_m3 = meas_t1_mj / mj_per_m3, meas_t2_mj / mj_per_m3
        tot_t1_m3, tot_t2_m3 = tot_t1_mj / mj_per_m3, tot_t2_mj / mj_per_m3
        rem_m3 = rem_mj / mj_per_m3

        meas_var_cost = (meas_t1_m3 * p1) + (meas_t2_m3 * p2)
        tot_var_cost = (tot_t1_m3 * p1) + (tot_t2_m3 * p2)
        quota_used_pct = round(min(999.0, (tot_mj / limit_mj) * 100.0), 1) if limit_mj > 0 else 0.0
    else:
        pre_t1_m3, pre_t2_m3 = pre_m3, 0.0
        meas_t1_m3, meas_t2_m3 = meas_m3, 0.0
        tot_t1_m3, tot_t2_m3 = tot_m3, 0.0
        tot_t1_mj, tot_t2_mj = tot_mj, 0.0
        rem_mj, rem_m3 = 0.0, 0.0
        meas_var_cost = meas_m3 * p1
        tot_var_cost = tot_m3 * p1
        quota_used_pct = 0.0

    fixed_cost = fixed_mo * max(0.0, float(months_elapsed))
    tot_cost_ft = tot_var_cost + fixed_cost
    meas_cost_ft = meas_var_cost + fixed_cost

    # Időarányos éves előrejelzés
    ratio = max(1.0 / 365.0, float(elapsed_days) / max(1.0, float(total_days)))
    projected_m3 = round(tot_m3 / ratio, 1) if tot_m3 > 0 else 0.0
    projected_mj = round(projected_m3 * mj_per_m3, 0)
    projected_overrun_m3 = round(max(0.0, projected_m3 - limit_m3), 1) if tier_active else 0.0

    # Hasznos fűtési hő és fajlagos hőár
    non_heat_day = max(0.0, float(cfg.get("gas_non_heating_m3_per_day") or 0.0))
    non_heat_m3 = non_heat_day * max(0.0, float(elapsed_days))
    heating_m3 = max(0.0, tot_m3 - non_heat_m3)
    useful_heat_kwh = heating_m3 * cal_kwh * eff

    blended_ft_per_m3 = round(tot_var_cost / tot_m3, 2) if tot_m3 > 0.01 else round(p1, 2)
    useful_kwh_per_m3 = cal_kwh * eff
    blended_ft_per_kwh = round(blended_ft_per_m3 / useful_kwh_per_m3, 2) if useful_kwh_per_m3 > 0.1 else 0.0

    return {
        "tier_active": tier_active,
        "mj_per_m3": round(mj_per_m3, 2),
        "limit_mj": limit_mj,
        "limit_m3": limit_m3,
        "family_bonus_m3": family_bonus_m3,
        "pre_used_m3": round(pre_m3, 2),
        "pre_used_mj": round(pre_mj, 0),
        "measured_m3": round(meas_m3, 2),
        "measured_mj": round(meas_mj, 0),
        "total_m3": round(tot_m3, 2),
        "total_mj": round(tot_mj, 0),
        "tier1_m3": round(tot_t1_m3, 2),
        "tier2_m3": round(tot_t2_m3, 2),
        "tier1_mj": round(tot_t1_mj, 0),
        "tier2_mj": round(tot_t2_mj, 0),
        "remaining_mj": round(rem_mj, 0),
        "remaining_m3": round(rem_m3, 1),
        "quota_used_pct": quota_used_pct,
        "over_quota": tier_active and (tot_mj > limit_mj + 0.1),
        "projected_m3": projected_m3,
        "projected_mj": projected_mj,
        "projected_overrun_m3": projected_overrun_m3,
        "non_heating_m3": round(non_heat_m3, 1),
        "heating_m3": round(heating_m3, 1),
        "useful_heat_kwh": round(useful_heat_kwh, 1),
        "price_tier1_ft_per_m3": p1,
        "price_tier2_ft_per_m3": p2,
        "blended_ft_per_m3": blended_ft_per_m3,
        "blended_ft_per_kwh": blended_ft_per_kwh,
        "variable_cost_ft": int(round(tot_var_cost)),
        "measured_variable_cost_ft": int(round(meas_var_cost)),
        "fixed_fee_ft": int(round(fixed_cost)),
        "total_cost_ft": int(round(tot_cost_ft)),
        "measured_cost_ft": int(round(meas_cost_ft)),
    }


def compute_annual_gas_heating_cost(
    annual_gas_heat_kwh: float,
    cfg: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Éves fűtési hőigényből (kWh) számítja a gázfűtés éves gázigényét (m³), primer energiáját és sávos költségét
    a Megtérülés és az Elemzés modulok számára.
    A nem fűtési gáz (HMV + főzés) a kedvezményes keretből előre foglal helyet, de költsége nem terheli a fűtést.
    """
    mj_per_m3 = max(15.0, float(cfg.get("gas_mj_per_m3") or 34.0))
    cal_kwh = max(4.0, float(cfg.get("gas_calorific_kwh_per_m3") or (mj_per_m3 / 3.6)))
    eff = max(0.35, float(cfg.get("gas_boiler_eff_pct") or 92.0) / 100.0)
    p1 = max(0.0, float(cfg.get("gas_price_tier1_ft_per_m3") or 102.0))
    p2 = max(0.0, float(cfg.get("gas_price_tier2_ft_per_m3") or 747.0))
    gas_pf = max(0.1, float(cfg.get("gas_primary_factor") or 1.00))
    tier_active = bool(cfg.get("tiered_pricing_enabled", True)) and bool(cfg.get("gas_tier_enabled", True))

    heat_kwh = max(0.0, float(annual_gas_heat_kwh or 0.0))
    useful_kwh_per_m3 = cal_kwh * eff
    heating_m3 = (heat_kwh / useful_kwh_per_m3) if (heat_kwh > 0 and useful_kwh_per_m3 > 0.1) else 0.0
    heating_input_kwh = heating_m3 * cal_kwh
    heating_primary_kwh = heating_input_kwh * gas_pf

    non_heat_annual_m3 = max(0.0, float(cfg.get("gas_non_heating_m3_per_day") or 0.0)) * 365.0
    limit_mj, limit_m3, family_bonus_m3 = compute_gas_quota_mj_and_m3(cfg)

    if tier_active:
        rem_for_heating_m3 = max(0.0, limit_m3 - non_heat_annual_m3)
        t1_m3 = min(heating_m3, rem_for_heating_m3)
        t2_m3 = max(0.0, heating_m3 - t1_m3)
        annual_cost_ft = (t1_m3 * p1) + (t2_m3 * p2)
    else:
        t1_m3 = heating_m3
        t2_m3 = 0.0
        annual_cost_ft = heating_m3 * p1

    eff_ft_per_m3 = round(annual_cost_ft / heating_m3, 2) if heating_m3 > 0.1 else round(p1, 2)
    eff_ft_per_kwh = round(annual_cost_ft / heat_kwh, 2) if heat_kwh > 1.0 else round(p1 / useful_kwh_per_m3, 2)

    return {
        "heating_m3": round(heating_m3, 1),
        "tier1_m3": round(t1_m3, 1),
        "tier2_m3": round(t2_m3, 1),
        "limit_m3": limit_m3,
        "limit_mj": limit_mj,
        "family_bonus_m3": family_bonus_m3,
        "tier_active": tier_active,
        "heating_input_kwh": round(heating_input_kwh, 0),
        "heating_primary_kwh": round(heating_primary_kwh, 0),
        "annual_cost_ft": int(round(annual_cost_ft)),
        "effective_ft_per_m3": eff_ft_per_m3,
        "effective_ft_per_kwh": eff_ft_per_kwh,
        "calorific_basis": str(cfg.get("gas_calorific_basis") or "lhv"),
        "calorific_kwh_per_m3": round(cal_kwh, 2),
        "boiler_eff_pct": round(eff * 100.0, 1),
    }


def compute_tiered_elec_breakdown(
    measured_kwh: float,
    cfg: Dict[str, Any],
    elapsed_days: int = 365,
    total_days: int = 365,
    months_elapsed: float = 12.0,
) -> Dict[str, Any]:
    """Kiszámítja a villamos energia kedvezményes keretét (2 523 kWh/év) és sávos költségét."""
    limit_kwh = max(0.0, float(cfg.get("elec_tier1_limit_kwh") or 2523.0))
    p1 = max(0.0, float(cfg.get("elec_price_tier1_ft_per_kwh") or 36.9))
    p2 = max(0.0, float(cfg.get("elec_price_tier2_ft_per_kwh") or 70.1))
    fixed_mo = max(0.0, float(cfg.get("elec_fixed_fee_ft_per_month") or 0.0))
    tier_active = bool(cfg.get("tiered_pricing_enabled", True)) and bool(cfg.get("elec_tier_enabled", True))

    pre_kwh = max(0.0, float(cfg.get("elec_pre_used_kwh") or 0.0))
    meas_kwh = max(0.0, float(measured_kwh or 0.0))
    tot_kwh = pre_kwh + meas_kwh

    if tier_active:
        pre_t1 = min(pre_kwh, limit_kwh)
        pre_t2 = max(0.0, pre_kwh - pre_t1)
        rem_after_pre = max(0.0, limit_kwh - pre_t1)
        meas_t1 = min(meas_kwh, rem_after_pre)
        meas_t2 = max(0.0, meas_kwh - meas_t1)

        tot_t1 = pre_t1 + meas_t1
        tot_t2 = pre_t2 + meas_t2
        rem_kwh = max(0.0, limit_kwh - tot_t1)

        meas_var_cost = (meas_t1 * p1) + (meas_t2 * p2)
        tot_var_cost = (tot_t1 * p1) + (tot_t2 * p2)
        quota_used_pct = round(min(999.0, (tot_kwh / limit_kwh) * 100.0), 1) if limit_kwh > 0 else 0.0
    else:
        tot_t1, tot_t2 = tot_kwh, 0.0
        rem_kwh = 0.0
        meas_var_cost = meas_kwh * p1
        tot_var_cost = tot_kwh * p1
        quota_used_pct = 0.0

    fixed_cost = fixed_mo * max(0.0, float(months_elapsed))
    tot_cost_ft = tot_var_cost + fixed_cost
    meas_cost_ft = meas_var_cost + fixed_cost

    ratio = max(1.0 / 365.0, float(elapsed_days) / max(1.0, float(total_days)))
    projected_kwh = round(tot_kwh / ratio, 1) if tot_kwh > 0 else 0.0
    projected_overrun_kwh = round(max(0.0, projected_kwh - limit_kwh), 1) if tier_active else 0.0
    blended_ft_per_kwh = round(tot_var_cost / tot_kwh, 2) if tot_kwh > 0.1 else round(p1, 2)

    return {
        "tier_active": tier_active,
        "limit_kwh": round(limit_kwh, 1),
        "pre_used_kwh": round(pre_kwh, 2),
        "measured_kwh": round(meas_kwh, 2),
        "total_kwh": round(tot_kwh, 2),
        "tier1_kwh": round(tot_t1, 2),
        "tier2_kwh": round(tot_t2, 2),
        "remaining_kwh": round(rem_kwh, 1),
        "quota_used_pct": quota_used_pct,
        "over_quota": tier_active and (tot_kwh > limit_kwh + 0.1),
        "projected_kwh": projected_kwh,
        "projected_overrun_kwh": projected_overrun_kwh,
        "price_tier1_ft_per_kwh": p1,
        "price_tier2_ft_per_kwh": p2,
        "h_tariff_enabled": bool(cfg.get("elec_h_tariff_enabled", False)),
        "h_tariff_ft_per_kwh": float(cfg.get("elec_h_tariff_ft_per_kwh") or 23.5),
        "blended_ft_per_kwh": blended_ft_per_kwh,
        "variable_cost_ft": int(round(tot_var_cost)),
        "fixed_fee_ft": int(round(fixed_cost)),
        "total_cost_ft": int(round(tot_cost_ft)),
        "measured_cost_ft": int(round(meas_cost_ft)),
    }


def compute_manual_meter_consumption(
    conn: sqlite3.Connection,
    utility_type: str,
    period_start_iso: str,
    period_end_iso: str,
) -> Dict[str, Any]:
    """
    Kiszámítja a manuálisan rögzített óraállásokból a fogyasztást az elszámolási időszakra.
    Kezeli az óracserét (is_meter_reset=1 vagy csökkenő állás) negatív ugrás nélkül.
    """
    rows = [
        dict(r)
        for r in conn.execute(
            """
            SELECT * FROM utility_meter_readings
            WHERE utility_type = ?
            ORDER BY reading_date ASC, ts_epoch ASC, id ASC
            """,
            (utility_type,),
        ).fetchall()
    ]

    if not rows:
        return {
            "consumed": 0.0,
            "readings_in_period": 0,
            "resets_count": 0,
            "latest_reading": None,
            "latest_date": None,
            "has_consumption": False,
        }

    # Az időszak előtti utolsó óraállás az időszak nyitó bázisa
    baseline_val: Optional[float] = None
    in_period: List[Dict[str, Any]] = []
    for r in rows:
        r_date = str(r.get("reading_date") or "")[:10]
        if r_date < period_start_iso:
            baseline_val = safe_float(r.get("reading_value"))
        elif r_date <= period_end_iso:
            in_period.append(r)

    consumed = 0.0
    resets_count = 0
    prev_val = baseline_val

    for r in in_period:
        val = safe_float(r.get("reading_value"))
        if val is None:
            continue
        is_reset = bool(r.get("is_meter_reset"))
        if is_reset or prev_val is None:
            if is_reset and prev_val is not None:
                resets_count += 1
            prev_val = val
            continue
        if val < prev_val - 1e-6:
            # Nem jelölt óracsere / számláló-átfordulás: új bázis, nincs negatív fogyasztás
            resets_count += 1
            prev_val = val
            continue
        consumed += (val - prev_val)
        prev_val = val

    latest = rows[-1]
    return {
        "consumed": round(consumed, 3),
        "readings_in_period": len(in_period),
        "resets_count": resets_count,
        "latest_reading": safe_float(latest.get("reading_value")),
        "latest_date": str(latest.get("reading_date") or "")[:10],
        "has_consumption": (len(in_period) >= 2) or (baseline_val is not None and len(in_period) >= 1),
    }


def _wood_amount_to_kg(amount: float, unit: str, kg_per_m3: float) -> float:
    amt = max(0.0, float(amount or 0.0))
    u = str(unit or "q").strip().lower()
    density = max(300.0, float(kg_per_m3 or 650.0))
    if u == "kg":
        return amt
    if u == "q":
        return amt * 100.0
    if u == "m3":
        return amt * density
    if u == "erdei_m3":
        # 1 erdei m³ (1×1×1,7 m sarangolt keményfa) ≈ 1,54 × ömlesztett m³ (~1000 kg légszárazon)
        return amt * (density * 1.54)
    return amt * 100.0


def _parse_date_to_epoch(date_str: str) -> Tuple[str, int]:
    cleaned = (date_str or "").strip()
    if not cleaned:
        now = datetime.now()
        return now.strftime("%Y-%m-%d"), int(now.timestamp())
    try:
        dt = datetime.strptime(cleaned[:10], "%Y-%m-%d")
        # Ha a mai napra rögzítik, az aktuális órát használjuk a sorrendtartáshoz
        now = datetime.now()
        if dt.date() == now.date():
            return cleaned[:10], int(now.timestamp())
        return cleaned[:10], int(datetime(dt.year, dt.month, dt.day, 12, 0, 0).timestamp())
    except ValueError:
        raise HTTPException(status_code=400, detail="Érvénytelen dátumformátum (elvárt: ÉÉÉÉ-HH-NN).")


def _query_ha_period_totals(
    conn: sqlite3.Connection,
    start_iso: str,
    end_iso: str,
) -> Dict[str, Any]:
    ensure_telemetry_tables(conn)
    row = conn.execute(
        """
        SELECT
            COUNT(*) AS days_cnt,
            COALESCE(SUM(gas_consumed_m3), 0.0) AS gas_m3,
            COALESCE(SUM(gas_heating_m3), 0.0) AS gas_heating_m3,
            COALESCE(SUM(gas_thermal_kwh), 0.0) AS gas_thermal_kwh,
            COALESCE(SUM(water_consumed_m3), 0.0) AS water_m3,
            COALESCE(SUM(elec_meter_kwh), 0.0) AS elec_meter_kwh,
            COALESCE(SUM(grid_import_kwh), 0.0) AS grid_import_kwh,
            COALESCE(SUM(house_consumed_kwh), 0.0) AS house_consumed_kwh,
            COALESCE(SUM(heating_delivered_kwh), 0.0) AS heating_delivered_kwh
        FROM daily_energy_rollup
        WHERE date_str >= ? AND date_str <= ?
        """,
        (start_iso, end_iso),
    ).fetchone()
    if not row:
        return {
            "days_cnt": 0,
            "gas_m3": 0.0,
            "gas_heating_m3": 0.0,
            "gas_thermal_kwh": 0.0,
            "water_m3": 0.0,
            "elec_meter_kwh": 0.0,
            "grid_import_kwh": 0.0,
            "house_consumed_kwh": 0.0,
            "heating_delivered_kwh": 0.0,
        }
    rd = dict(row)
    return {k: (int(v or 0) if k == "days_cnt" else round(float(v or 0.0), 3)) for k, v in rd.items()}


def _live_ha_meter_info() -> Dict[str, Any]:
    """Kiolvas egy könnyű összefoglalót a bekötött HA mérőórákról (gas_meter, water_meter, elec_meter, grid_power)."""
    try:
        ctx = load_dashboard_context()
        by_role = ctx.get("by_role") or {}
    except Exception:
        return {
            "ha_online": False,
            "gas_entities": [],
            "water_entities": [],
            "elec_entities": [],
            "grid_entities": [],
            "gas_live_m3": None,
            "water_live_m3": None,
            "elec_live_kwh": None,
        }

    def _sum_vol(items: List[Dict[str, Any]]) -> Optional[float]:
        vals = [
            float(x["volume_m3"] if x.get("volume_m3") is not None else x["num_val"])
            for x in items
            if x.get("online") and (x.get("volume_m3") is not None or x.get("num_val") is not None)
        ]
        return round(sum(vals), 3) if vals else None

    def _sum_en(items: List[Dict[str, Any]]) -> Optional[float]:
        vals = [
            float(x["energy_kwh"] if x.get("energy_kwh") is not None else x["num_val"])
            for x in items
            if x.get("online") and (x.get("energy_kwh") is not None or x.get("num_val") is not None)
        ]
        return round(sum(vals), 3) if vals else None

    gas_ents = by_role.get("gas_meter", [])
    water_ents = by_role.get("water_meter", [])
    elec_ents = by_role.get("elec_meter", [])
    grid_ents = by_role.get("grid_power", [])

    return {
        "ha_online": bool(ctx.get("ha_online")),
        "gas_entities": [e["entity_id"] for e in gas_ents],
        "water_entities": [e["entity_id"] for e in water_ents],
        "elec_entities": [e["entity_id"] for e in elec_ents],
        "grid_entities": [e["entity_id"] for e in grid_ents],
        "gas_live_m3": _sum_vol(gas_ents),
        "water_live_m3": _sum_vol(water_ents),
        "elec_live_kwh": _sum_en(elec_ents),
    }


@router.get("/energy-costs/settings")
def get_energy_cost_settings() -> Dict[str, Any]:
    conn = get_db()
    try:
        return {"status": "ok", "settings": load_energy_cost_settings(conn)}
    finally:
        conn.close()


@router.post("/energy-costs/settings")
def save_energy_cost_settings(payload: EnergyCostSettingsPayload) -> Dict[str, Any]:
    conn = get_db()
    try:
        ensure_energy_cost_tables(conn)
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        basis = payload.gas_calorific_basis.strip().lower()
        if basis not in ("lhv", "hhv"):
            basis = "lhv"
        mj_m3 = max(15.0, min(60.0, float(payload.gas_mj_per_m3)))
        cal_kwh = max(4.0, min(20.0, float(payload.gas_calorific_kwh_per_m3)))
        max_eff = 100.0 if basis == "hhv" else 110.0
        gas_eff = max(35.0, min(max_eff, float(payload.gas_boiler_eff_pct)))

        def _norm_mode(m: str, fallback: str) -> str:
            s = (m or fallback).strip().lower()
            return s if s in VALID_SOURCE_MODES else fallback

        pre_unit = payload.gas_pre_used_unit.strip().lower()
        if pre_unit not in ("m3", "mj"):
            pre_unit = "m3"

        conn.execute(
            """
            UPDATE energy_cost_settings SET
                billing_period_start_month = ?,
                billing_period_start_day = ?,
                tiered_pricing_enabled = ?,
                gas_enabled = ?,
                gas_source_mode = ?,
                gas_tier_enabled = ?,
                gas_tier1_limit_mj = ?,
                gas_family_children = ?,
                gas_mj_per_m3 = ?,
                gas_calorific_basis = ?,
                gas_calorific_kwh_per_m3 = ?,
                gas_boiler_eff_pct = ?,
                gas_non_heating_m3_per_day = ?,
                gas_price_tier1_ft_per_m3 = ?,
                gas_price_tier2_ft_per_m3 = ?,
                gas_fixed_fee_ft_per_month = ?,
                gas_primary_factor = ?,
                gas_pre_used_value = ?,
                gas_pre_used_unit = ?,
                elec_enabled = ?,
                elec_source_mode = ?,
                elec_tier_enabled = ?,
                elec_tier1_limit_kwh = ?,
                elec_price_tier1_ft_per_kwh = ?,
                elec_price_tier2_ft_per_kwh = ?,
                elec_fixed_fee_ft_per_month = ?,
                elec_h_tariff_enabled = ?,
                elec_h_tariff_ft_per_kwh = ?,
                elec_pre_used_kwh = ?,
                wood_enabled = ?,
                wood_source_mode = ?,
                wood_price_ft_per_q = ?,
                wood_lhv_kwh_per_kg = ?,
                wood_boiler_eff_pct = ?,
                wood_kg_per_m3 = ?,
                wood_pre_used_q = ?,
                water_enabled = ?,
                water_source_mode = ?,
                water_price_ft_per_m3 = ?,
                sewer_price_ft_per_m3 = ?,
                water_fixed_fee_ft_per_month = ?,
                water_pre_used_m3 = ?,
                updated_at = ?
            WHERE id = 1
            """,
            (
                max(1, min(12, int(payload.billing_period_start_month))),
                max(1, min(31, int(payload.billing_period_start_day))),
                1 if payload.tiered_pricing_enabled else 0,
                1 if payload.gas_enabled else 0,
                _norm_mode(payload.gas_source_mode, "auto"),
                1 if payload.gas_tier_enabled else 0,
                max(0.0, float(payload.gas_tier1_limit_mj)),
                max(0, min(15, int(payload.gas_family_children))),
                mj_m3,
                basis,
                cal_kwh,
                gas_eff,
                max(0.0, float(payload.gas_non_heating_m3_per_day)),
                max(0.0, float(payload.gas_price_tier1_ft_per_m3)),
                max(0.0, float(payload.gas_price_tier2_ft_per_m3)),
                max(0.0, float(payload.gas_fixed_fee_ft_per_month)),
                max(0.1, float(payload.gas_primary_factor)),
                max(0.0, float(payload.gas_pre_used_value)),
                pre_unit,
                1 if payload.elec_enabled else 0,
                _norm_mode(payload.elec_source_mode, "auto"),
                1 if payload.elec_tier_enabled else 0,
                max(0.0, float(payload.elec_tier1_limit_kwh)),
                max(0.0, float(payload.elec_price_tier1_ft_per_kwh)),
                max(0.0, float(payload.elec_price_tier2_ft_per_kwh)),
                max(0.0, float(payload.elec_fixed_fee_ft_per_month)),
                1 if payload.elec_h_tariff_enabled else 0,
                max(0.0, float(payload.elec_h_tariff_ft_per_kwh)),
                max(0.0, float(payload.elec_pre_used_kwh)),
                1 if payload.wood_enabled else 0,
                _norm_mode(payload.wood_source_mode, "manual"),
                max(0.0, float(payload.wood_price_ft_per_q)),
                max(1.5, float(payload.wood_lhv_kwh_per_kg)),
                max(35.0, min(98.0, float(payload.wood_boiler_eff_pct))),
                max(300.0, min(1200.0, float(payload.wood_kg_per_m3))),
                max(0.0, float(payload.wood_pre_used_q)),
                1 if payload.water_enabled else 0,
                _norm_mode(payload.water_source_mode, "auto"),
                max(0.0, float(payload.water_price_ft_per_m3)),
                max(0.0, float(payload.sewer_price_ft_per_m3)),
                max(0.0, float(payload.water_fixed_fee_ft_per_month)),
                max(0.0, float(payload.water_pre_used_m3)),
                now_str,
            ),
        )
        new_cfg = load_energy_cost_settings(conn)
        sync_energy_costs_to_roi_settings(conn, new_cfg)
        conn.commit()
        return {"status": "ok", "settings": new_cfg}
    finally:
        conn.close()


@router.get("/energy-costs/readings")
def get_meter_readings(utility_type: Optional[str] = None, limit: int = 100) -> Dict[str, Any]:
    conn = get_db()
    try:
        ensure_energy_cost_tables(conn)
        lim = max(1, min(500, int(limit)))
        if utility_type and utility_type.strip().lower() in VALID_UTILITY_TYPES:
            rows = conn.execute(
                """
                SELECT * FROM utility_meter_readings
                WHERE utility_type = ?
                ORDER BY reading_date DESC, ts_epoch DESC, id DESC
                LIMIT ?
                """,
                (utility_type.strip().lower(), lim),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT * FROM utility_meter_readings
                ORDER BY reading_date DESC, ts_epoch DESC, id DESC
                LIMIT ?
                """,
                (lim,),
            ).fetchall()
        return {"status": "ok", "readings": [dict(r) for r in rows]}
    finally:
        conn.close()


@router.post("/energy-costs/readings")
def add_meter_reading(payload: MeterReadingCreatePayload) -> Dict[str, Any]:
    utype = (payload.utility_type or "").strip().lower()
    if utype not in VALID_UTILITY_TYPES:
        raise HTTPException(status_code=400, detail="Érvénytelen közműtípus (gas, elec, water).")
    if payload.reading_value < 0:
        raise HTTPException(status_code=400, detail="A mérőóra állása nem lehet negatív.")

    date_iso, ts_epoch = _parse_date_to_epoch(payload.reading_date)
    default_unit = "kWh" if utype == "elec" else "m³"
    unit = (payload.unit or default_unit).strip()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    conn = get_db()
    try:
        ensure_energy_cost_tables(conn)
        cur = conn.execute(
            """
            INSERT INTO utility_meter_readings (
                utility_type, reading_date, ts_epoch, reading_value,
                unit, source, is_meter_reset, note, created_at
            ) VALUES (?, ?, ?, ?, ?, 'manual', ?, ?, ?)
            """,
            (
                utype,
                date_iso,
                ts_epoch,
                round(float(payload.reading_value), 3),
                unit,
                1 if payload.is_meter_reset else 0,
                (payload.note or "").strip(),
                now_str,
            ),
        )
        conn.commit()
        return {"status": "ok", "id": cur.lastrowid}
    finally:
        conn.close()


@router.delete("/energy-costs/readings/{reading_id}")
def delete_meter_reading(reading_id: int) -> Dict[str, Any]:
    conn = get_db()
    try:
        ensure_energy_cost_tables(conn)
        conn.execute("DELETE FROM utility_meter_readings WHERE id = ?", (int(reading_id),))
        conn.commit()
        return {"status": "ok"}
    finally:
        conn.close()


@router.get("/energy-costs/wood-logs")
def get_wood_logs(limit: int = 100) -> Dict[str, Any]:
    conn = get_db()
    try:
        ensure_energy_cost_tables(conn)
        lim = max(1, min(500, int(limit)))
        rows = conn.execute(
            "SELECT * FROM wood_consumption_logs ORDER BY log_date DESC, ts_epoch DESC, id DESC LIMIT ?",
            (lim,),
        ).fetchall()
        return {"status": "ok", "logs": [dict(r) for r in rows]}
    finally:
        conn.close()


@router.post("/energy-costs/wood-logs")
def add_wood_log(payload: WoodLogCreatePayload) -> Dict[str, Any]:
    if payload.amount <= 0:
        raise HTTPException(status_code=400, detail="A tűzifa mennyiségének pozitívnak kell lennie.")
    unit = (payload.unit or "q").strip().lower()
    if unit not in VALID_WOOD_UNITS:
        unit = "q"

    date_iso, ts_epoch = _parse_date_to_epoch(payload.log_date)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    conn = get_db()
    try:
        ensure_energy_cost_tables(conn)
        cfg = load_energy_cost_settings(conn)
        eq_kg = round(_wood_amount_to_kg(payload.amount, unit, cfg["wood_kg_per_m3"]), 2)
        if payload.cost_ft is not None and payload.cost_ft >= 0:
            cost_ft = round(float(payload.cost_ft), 0)
        else:
            cost_ft = round((eq_kg / 100.0) * float(cfg["wood_price_ft_per_q"]), 0)

        cur = conn.execute(
            """
            INSERT INTO wood_consumption_logs (
                log_date, ts_epoch, amount, unit, equivalent_kg,
                cost_ft, source, note, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'manual', ?, ?)
            """,
            (
                date_iso,
                ts_epoch,
                round(float(payload.amount), 3),
                unit,
                eq_kg,
                cost_ft,
                (payload.note or "").strip(),
                now_str,
            ),
        )
        conn.commit()
        return {"status": "ok", "id": cur.lastrowid, "equivalent_kg": eq_kg, "cost_ft": int(cost_ft)}
    finally:
        conn.close()


@router.delete("/energy-costs/wood-logs/{log_id}")
def delete_wood_log(log_id: int) -> Dict[str, Any]:
    conn = get_db()
    try:
        ensure_energy_cost_tables(conn)
        conn.execute("DELETE FROM wood_consumption_logs WHERE id = ?", (int(log_id),))
        conn.commit()
        return {"status": "ok"}
    finally:
        conn.close()


@router.get("/energy-costs/summary")
def get_energy_costs_summary() -> Dict[str, Any]:
    """Összesíti az aktuális elszámolási időszak gáz-, villany-, tűzifa- és vízköltségeit és kedvezményes kereteit."""
    conn = get_db()
    try:
        ensure_energy_cost_tables(conn)
        ensure_telemetry_tables(conn)
        cfg = load_energy_cost_settings(conn)
        period = compute_billing_period(
            cfg["billing_period_start_month"],
            cfg["billing_period_start_day"],
        )
        ha_totals = _query_ha_period_totals(conn, period["start_date"], period["end_date"])

        gas_manual = compute_manual_meter_consumption(conn, "gas", period["start_date"], period["end_date"])
        elec_manual = compute_manual_meter_consumption(conn, "elec", period["start_date"], period["end_date"])
        water_manual = compute_manual_meter_consumption(conn, "water", period["start_date"], period["end_date"])

        wood_rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT * FROM wood_consumption_logs
                WHERE log_date >= ? AND log_date <= ?
                ORDER BY log_date DESC, ts_epoch DESC, id DESC
                """,
                (period["start_date"], period["end_date"]),
            ).fetchall()
        ]
        all_readings = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM utility_meter_readings ORDER BY reading_date DESC, ts_epoch DESC, id DESC LIMIT 60"
            ).fetchall()
        ]
        all_wood_logs = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM wood_consumption_logs ORDER BY log_date DESC, ts_epoch DESC, id DESC LIMIT 60"
            ).fetchall()
        ]
    finally:
        conn.close()

    ha_live = _live_ha_meter_info()

    # 1. Földgáz forrás kiválasztása
    gas_mode = cfg["gas_source_mode"]
    has_ha_gas = (ha_totals["gas_m3"] > 0.0001) or bool(ha_live["gas_entities"])
    if gas_mode == "manual":
        gas_meas_m3 = gas_manual["consumed"]
        gas_active_source = "Manuális óraállás"
    elif gas_mode == "ha":
        gas_meas_m3 = ha_totals["gas_m3"]
        gas_active_source = "HA gázóra (gas_meter)"
    else:
        if has_ha_gas and (ha_totals["gas_m3"] > 0.0001 or not gas_manual["has_consumption"]):
            gas_meas_m3 = ha_totals["gas_m3"]
            gas_active_source = "HA gázóra (gas_meter)" if ha_live["gas_entities"] else "HA idősor"
        elif gas_manual["has_consumption"]:
            gas_meas_m3 = gas_manual["consumed"]
            gas_active_source = "Manuális óraállás"
        else:
            gas_meas_m3 = 0.0
            gas_active_source = "Nincs aktív mérés"

    gas_summary = compute_tiered_gas_breakdown(
        measured_m3=gas_meas_m3,
        cfg=cfg,
        elapsed_days=period["elapsed_days"],
        total_days=period["total_days"],
        months_elapsed=period["months_elapsed"],
    )
    gas_summary["enabled"] = bool(cfg["gas_enabled"])
    gas_summary["source_mode"] = gas_mode
    gas_summary["active_source"] = gas_active_source
    gas_summary["ha_entities"] = ha_live["gas_entities"]
    gas_summary["ha_live_m3"] = ha_live["gas_live_m3"]
    gas_summary["ha_period_m3"] = ha_totals["gas_m3"]
    gas_summary["manual"] = gas_manual

    # 2. Villamos energia forrás kiválasztása
    elec_mode = cfg["elec_source_mode"]
    ha_elec_val = ha_totals["elec_meter_kwh"] if ha_totals["elec_meter_kwh"] > 0.01 else ha_totals["grid_import_kwh"]
    ha_elec_lbl = (
        "HA villanyóra (elec_meter)"
        if (ha_totals["elec_meter_kwh"] > 0.01 or ha_live["elec_entities"])
        else "HA hálózati vételezés (grid_power)"
    )
    if elec_mode == "manual":
        elec_meas_kwh = elec_manual["consumed"]
        elec_active_source = "Manuális óraállás"
    elif elec_mode == "ha":
        elec_meas_kwh = ha_elec_val
        elec_active_source = ha_elec_lbl
    else:
        if ha_elec_val > 0.01 or ((ha_live["elec_entities"] or ha_live["grid_entities"]) and not elec_manual["has_consumption"]):
            elec_meas_kwh = ha_elec_val
            elec_active_source = ha_elec_lbl
        elif elec_manual["has_consumption"]:
            elec_meas_kwh = elec_manual["consumed"]
            elec_active_source = "Manuális óraállás"
        else:
            elec_meas_kwh = 0.0
            elec_active_source = "Nincs aktív mérés"

    elec_summary = compute_tiered_elec_breakdown(
        measured_kwh=elec_meas_kwh,
        cfg=cfg,
        elapsed_days=period["elapsed_days"],
        total_days=period["total_days"],
        months_elapsed=period["months_elapsed"],
    )
    elec_summary["enabled"] = bool(cfg["elec_enabled"])
    elec_summary["source_mode"] = elec_mode
    elec_summary["active_source"] = elec_active_source
    elec_summary["ha_entities"] = ha_live["elec_entities"] or ha_live["grid_entities"]
    elec_summary["ha_live_kwh"] = ha_live["elec_live_kwh"]
    elec_summary["ha_period_kwh"] = round(ha_elec_val, 2)
    elec_summary["manual"] = elec_manual

    # 3. Tűzifa / Biomassza összesítés
    wood_lhv = max(1.5, float(cfg["wood_lhv_kwh_per_kg"] or 4.0))
    wood_eff = max(0.35, float(cfg["wood_boiler_eff_pct"] or 75.0) / 100.0)
    wood_price_q = max(0.0, float(cfg["wood_price_ft_per_q"] or 5500.0))
    useful_kwh_per_q = 100.0 * wood_lhv * wood_eff

    manual_wood_kg = sum(float(w.get("equivalent_kg") or 0.0) for w in wood_rows)
    manual_wood_q = manual_wood_kg / 100.0
    manual_wood_cost = sum(float(w.get("cost_ft") or 0.0) for w in wood_rows)

    # HA vízköri hőből becsült fafogyás (gázfűtési hő levonásával, ha mindkettő van)
    ha_wood_heat_kwh = max(0.0, ha_totals["heating_delivered_kwh"] - ha_totals["gas_thermal_kwh"])
    ha_est_wood_q = (ha_wood_heat_kwh / useful_kwh_per_q) if useful_kwh_per_q > 1.0 else 0.0

    wood_mode = cfg["wood_source_mode"]
    if wood_mode == "ha":
        wood_meas_q = ha_est_wood_q
        wood_meas_cost = wood_meas_q * wood_price_q
        wood_active_source = "HA vízköri hőből becsülve"
    elif wood_mode == "auto":
        if manual_wood_q > 0.01:
            wood_meas_q = manual_wood_q
            wood_meas_cost = manual_wood_cost
            wood_active_source = "Manuális tűzifa-napló"
        elif ha_est_wood_q > 0.01:
            wood_meas_q = ha_est_wood_q
            wood_meas_cost = wood_meas_q * wood_price_q
            wood_active_source = "HA vízköri hőből becsülve"
        else:
            wood_meas_q = 0.0
            wood_meas_cost = 0.0
            wood_active_source = "Nincs rögzített fogyasztás"
    else:
        wood_meas_q = manual_wood_q
        wood_meas_cost = manual_wood_cost
        wood_active_source = "Manuális tűzifa-napló"

    wood_pre_q = max(0.0, float(cfg["wood_pre_used_q"] or 0.0))
    wood_pre_cost = wood_pre_q * wood_price_q
    wood_tot_q = wood_pre_q + wood_meas_q
    wood_tot_kg = wood_tot_q * 100.0
    wood_tot_cost = wood_pre_cost + wood_meas_cost
    wood_useful_kwh = wood_tot_q * useful_kwh_per_q
    wood_ft_per_kwh = round(wood_price_q / useful_kwh_per_q, 2) if useful_kwh_per_q > 0.1 else 0.0

    wood_summary = {
        "enabled": bool(cfg["wood_enabled"]),
        "source_mode": wood_mode,
        "active_source": wood_active_source,
        "pre_used_q": round(wood_pre_q, 2),
        "measured_q": round(wood_meas_q, 2),
        "total_q": round(wood_tot_q, 2),
        "total_kg": round(wood_tot_kg, 0),
        "ha_estimated_q": round(ha_est_wood_q, 2),
        "useful_heat_kwh": round(wood_useful_kwh, 0),
        "price_ft_per_q": wood_price_q,
        "ft_per_kwh": wood_ft_per_kwh,
        "total_cost_ft": int(round(wood_tot_cost)),
        "measured_cost_ft": int(round(wood_meas_cost)),
        "logs_count": len(wood_rows),
    }

    # 4. Víz és csatorna összesítés
    water_mode = cfg["water_source_mode"]
    has_ha_water = (ha_totals["water_m3"] > 0.0001) or bool(ha_live["water_entities"])
    if water_mode == "manual":
        water_meas_m3 = water_manual["consumed"]
        water_active_source = "Manuális óraállás"
    elif water_mode == "ha":
        water_meas_m3 = ha_totals["water_m3"]
        water_active_source = "HA vízóra (water_meter)"
    else:
        if has_ha_water and (ha_totals["water_m3"] > 0.0001 or not water_manual["has_consumption"]):
            water_meas_m3 = ha_totals["water_m3"]
            water_active_source = "HA vízóra (water_meter)"
        elif water_manual["has_consumption"]:
            water_meas_m3 = water_manual["consumed"]
            water_active_source = "Manuális óraállás"
        else:
            water_meas_m3 = 0.0
            water_active_source = "Nincs aktív mérés"

    water_pre_m3 = max(0.0, float(cfg["water_pre_used_m3"] or 0.0))
    water_tot_m3 = water_pre_m3 + water_meas_m3
    water_unit_ft = max(0.0, float(cfg["water_price_ft_per_m3"] or 0.0)) + max(
        0.0, float(cfg["sewer_price_ft_per_m3"] or 0.0)
    )
    water_fixed_ft = max(0.0, float(cfg["water_fixed_fee_ft_per_month"] or 0.0)) * period["months_elapsed"]
    water_tot_cost = (water_tot_m3 * water_unit_ft) + water_fixed_ft

    water_summary = {
        "enabled": bool(cfg["water_enabled"]),
        "source_mode": water_mode,
        "active_source": water_active_source,
        "pre_used_m3": round(water_pre_m3, 2),
        "measured_m3": round(water_meas_m3, 2),
        "total_m3": round(water_tot_m3, 2),
        "water_price_ft_per_m3": float(cfg["water_price_ft_per_m3"]),
        "sewer_price_ft_per_m3": float(cfg["sewer_price_ft_per_m3"]),
        "combined_price_ft_per_m3": round(water_unit_ft, 1),
        "fixed_fee_ft": int(round(water_fixed_ft)),
        "total_cost_ft": int(round(water_tot_cost)),
        "ha_entities": ha_live["water_entities"],
        "ha_live_m3": ha_live["water_live_m3"],
        "ha_period_m3": ha_totals["water_m3"],
        "manual": water_manual,
    }

    # Összesített rezsi (csak a bekapcsolt közművekkel)
    grand_total_ft = (
        (gas_summary["total_cost_ft"] if gas_summary["enabled"] else 0)
        + (elec_summary["total_cost_ft"] if elec_summary["enabled"] else 0)
        + (wood_summary["total_cost_ft"] if wood_summary["enabled"] else 0)
        + (water_summary["total_cost_ft"] if water_summary["enabled"] else 0)
    )
    monthly_avg_ft = int(round(grand_total_ft / max(0.25, period["months_elapsed"]))) if grand_total_ft > 0 else 0

    return {
        "status": "ok",
        "period": period,
        "settings": cfg,
        "totals": {
            "grand_total_ft": int(grand_total_ft),
            "monthly_avg_ft": monthly_avg_ft,
            "gas_cost_ft": gas_summary["total_cost_ft"] if gas_summary["enabled"] else 0,
            "elec_cost_ft": elec_summary["total_cost_ft"] if elec_summary["enabled"] else 0,
            "wood_cost_ft": wood_summary["total_cost_ft"] if wood_summary["enabled"] else 0,
            "water_cost_ft": water_summary["total_cost_ft"] if water_summary["enabled"] else 0,
        },
        "gas": gas_summary,
        "elec": elec_summary,
        "wood": wood_summary,
        "water": water_summary,
        "ha_live": ha_live,
        "readings": all_readings,
        "wood_logs": all_wood_logs,
    }
