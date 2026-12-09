import calendar
import sqlite3
import time
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from core_engine.ha_lts_sync import (
    approve_anomaly,
    detect_daily_anomalies,
    ensure_sync_backup_table,
    get_daily_record,
    list_sync_backups,
    restore_sync_backup,
    sync_from_ha_lts,
    sync_single_day_from_ha_lts,
    unapprove_anomaly,
    update_daily_record,
)
from core_engine.ha_processor import ensure_telemetry_tables
from core_engine.param_calibrator import get_db
from web_ui.dashboard.common import (
    _fetch_ha_states_map,
    load_dashboard_context,
    normalize_energy_kwh,
    normalize_volume_m3,
    safe_float,
)
from web_ui.i18n import get_current_lang, get_request_lang, translate

router = APIRouter()

_HEADER_RATING_CACHE: Dict[str, Any] = {"ts": 0.0, "lang": "", "data": None}

VALID_UTILITY_TYPES = ("gas", "elec", "elec_export", "water", "sewage")
VALID_SOURCE_MODES = ("hybrid", "auto", "ha", "manual")
VALID_SEWAGE_MODES = ("water_mirror", "separate_meter")
VALID_PV_BILLING_MODES = ("gross", "net")
VALID_WOOD_UNITS = ("q", "kg", "m3", "erdei_m3")
VALID_GRANULARITIES = ("daily", "weekly", "monthly", "yearly")

UTILITY_META: Dict[str, Dict[str, str]] = {
    "gas": {"label": "Földgáz", "icon": "🔥", "unit": "m³", "role": "gas_meter", "kind": "volume"},
    "elec": {"label": "Villany (bejövő)", "icon": "⚡", "unit": "kWh", "role": "elec_meter", "kind": "energy"},
    "elec_export": {
        "label": "Villany (kimenő / PV)",
        "icon": "☀️",
        "unit": "kWh",
        "role": "elec_export_meter",
        "kind": "energy",
    },
    "water": {"label": "Víz", "icon": "💧", "unit": "m³", "role": "water_meter", "kind": "volume"},
    "sewage": {"label": "Szennyvíz", "icon": "🚰", "unit": "m³", "role": "sewage_meter", "kind": "volume"},
}

DEFAULT_ENERGY_COST_SETTINGS: Dict[str, Any] = {
    "billing_period_start_month": 8,
    "billing_period_start_day": 1,
    "tiered_pricing_enabled": True,
    # Földgáz (magyar rezsicsökkentés: 63 645 MJ/év + nagycsaládos pótlék)
    "gas_enabled": True,
    "gas_source_mode": "hybrid",
    "gas_entity_id": "",
    "gas_dictation_day": 1,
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
    "elec_source_mode": "hybrid",
    "elec_entity_id": "",
    "elec_dictation_day": 1,
    "elec_pv_billing_mode": "gross",       # "gross" (bruttó) vagy "net" (szaldó)
    "elec_tier_enabled": True,
    "elec_tier1_limit_kwh": 2523.0,
    "elec_price_tier1_ft_per_kwh": 36.9,
    "elec_price_tier2_ft_per_kwh": 70.1,
    "elec_fixed_fee_ft_per_month": 0.0,
    "elec_h_tariff_enabled": False,
    "elec_h_tariff_ft_per_kwh": 23.5,
    "elec_pre_used_kwh": 0.0,
    # Kimenő (visszatáplált) napelemes villanyóra
    "elec_export_enabled": False,
    "elec_export_source_mode": "hybrid",
    "elec_export_entity_id": "",
    "elec_export_price_ft_per_kwh": 5.0,
    "elec_export_pre_used_kwh": 0.0,
    "elec_export_dictation_day": 1,
    # Tűzifa / Biomassza
    "wood_enabled": True,
    "wood_source_mode": "manual",
    "wood_price_ft_per_q": 5500.0,
    "wood_lhv_kwh_per_kg": 4.0,
    "wood_boiler_eff_pct": 75.0,
    "wood_kg_per_m3": 650.0,
    "wood_pre_used_q": 0.0,
    # Víz
    "water_enabled": True,
    "water_source_mode": "hybrid",
    "water_entity_id": "",
    "water_dictation_day": 1,
    "water_price_ft_per_m3": 450.0,
    "sewer_price_ft_per_m3": 550.0,        # visszafelé kompatibilitás: szinkronban a sewage_price_ft_per_m3-rel
    "water_fixed_fee_ft_per_month": 0.0,
    "water_pre_used_m3": 0.0,
    # Önálló Szennyvíz közmű (vízóra alapján vagy külön mérővel, pl. saját kút esetén)
    "sewage_enabled": True,
    "sewage_mode": "water_mirror",         # "water_mirror" | "separate_meter"
    "sewage_source_mode": "hybrid",
    "sewage_entity_id": "",
    "sewage_price_ft_per_m3": 550.0,
    "sewage_fixed_fee_ft_per_month": 0.0,
    "sewage_pre_used_m3": 0.0,
    "sewage_dictation_day": 1,
}

_ENERGY_COST_COLUMNS: List[Tuple[str, str]] = [
    ("billing_period_start_month", "INTEGER DEFAULT 8"),
    ("billing_period_start_day", "INTEGER DEFAULT 1"),
    ("tiered_pricing_enabled", "INTEGER DEFAULT 1"),
    ("gas_enabled", "INTEGER DEFAULT 1"),
    ("gas_source_mode", "TEXT DEFAULT 'hybrid'"),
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
    ("elec_source_mode", "TEXT DEFAULT 'hybrid'"),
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
    ("water_source_mode", "TEXT DEFAULT 'hybrid'"),
    ("water_price_ft_per_m3", "REAL DEFAULT 450.0"),
    ("sewer_price_ft_per_m3", "REAL DEFAULT 550.0"),
    ("water_fixed_fee_ft_per_month", "REAL DEFAULT 0.0"),
    ("water_pre_used_m3", "REAL DEFAULT 0.0"),
    ("gas_entity_id", "TEXT DEFAULT ''"),
    ("gas_dictation_day", "INTEGER DEFAULT 1"),
    ("elec_entity_id", "TEXT DEFAULT ''"),
    ("elec_dictation_day", "INTEGER DEFAULT 1"),
    ("elec_pv_billing_mode", "TEXT DEFAULT 'gross'"),
    ("elec_export_enabled", "INTEGER DEFAULT 0"),
    ("elec_export_source_mode", "TEXT DEFAULT 'hybrid'"),
    ("elec_export_entity_id", "TEXT DEFAULT ''"),
    ("elec_export_price_ft_per_kwh", "REAL DEFAULT 5.0"),
    ("elec_export_pre_used_kwh", "REAL DEFAULT 0.0"),
    ("elec_export_dictation_day", "INTEGER DEFAULT 1"),
    ("water_entity_id", "TEXT DEFAULT ''"),
    ("water_dictation_day", "INTEGER DEFAULT 1"),
    ("sewage_enabled", "INTEGER DEFAULT 1"),
    ("sewage_mode", "TEXT DEFAULT 'water_mirror'"),
    ("sewage_source_mode", "TEXT DEFAULT 'hybrid'"),
    ("sewage_entity_id", "TEXT DEFAULT ''"),
    ("sewage_price_ft_per_m3", "REAL DEFAULT 550.0"),
    ("sewage_fixed_fee_ft_per_month", "REAL DEFAULT 0.0"),
    ("sewage_pre_used_m3", "REAL DEFAULT 0.0"),
    ("sewage_dictation_day", "INTEGER DEFAULT 1"),
    ("updated_at", "TEXT DEFAULT ''"),
]


class EnergyCostSettingsPayload(BaseModel):
    billing_period_start_month: int = 8
    billing_period_start_day: int = 1
    tiered_pricing_enabled: bool = True

    gas_enabled: bool = True
    gas_source_mode: str = "hybrid"
    gas_entity_id: Optional[str] = None
    gas_dictation_day: Optional[int] = None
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
    elec_source_mode: str = "hybrid"
    elec_entity_id: Optional[str] = None
    elec_dictation_day: Optional[int] = None
    elec_pv_billing_mode: Optional[str] = None
    elec_tier_enabled: bool = True
    elec_tier1_limit_kwh: float = 2523.0
    elec_price_tier1_ft_per_kwh: float = 36.9
    elec_price_tier2_ft_per_kwh: float = 70.1
    elec_fixed_fee_ft_per_month: float = 0.0
    elec_h_tariff_enabled: bool = False
    elec_h_tariff_ft_per_kwh: float = 23.5
    elec_pre_used_kwh: float = 0.0

    elec_export_enabled: Optional[bool] = None
    elec_export_source_mode: Optional[str] = None
    elec_export_entity_id: Optional[str] = None
    elec_export_price_ft_per_kwh: Optional[float] = None
    elec_export_pre_used_kwh: Optional[float] = None
    elec_export_dictation_day: Optional[int] = None

    wood_enabled: bool = True
    wood_source_mode: str = "manual"
    wood_price_ft_per_q: float = 5500.0
    wood_lhv_kwh_per_kg: float = 4.0
    wood_boiler_eff_pct: float = 75.0
    wood_kg_per_m3: float = 650.0
    wood_pre_used_q: float = 0.0

    water_enabled: bool = True
    water_source_mode: str = "hybrid"
    water_entity_id: Optional[str] = None
    water_dictation_day: Optional[int] = None
    water_price_ft_per_m3: float = 450.0
    sewer_price_ft_per_m3: Optional[float] = None
    water_fixed_fee_ft_per_month: float = 0.0
    water_pre_used_m3: float = 0.0

    sewage_enabled: Optional[bool] = None
    sewage_mode: Optional[str] = None
    sewage_source_mode: Optional[str] = None
    sewage_entity_id: Optional[str] = None
    sewage_price_ft_per_m3: Optional[float] = None
    sewage_fixed_fee_ft_per_month: Optional[float] = None
    sewage_pre_used_m3: Optional[float] = None
    sewage_dictation_day: Optional[int] = None


class MeterConfigPayload(BaseModel):
    gas_enabled: bool = True
    gas_source_mode: str = "hybrid"
    gas_entity_id: str = ""
    gas_dictation_day: int = 1

    elec_enabled: bool = True
    elec_source_mode: str = "hybrid"
    elec_entity_id: str = ""
    elec_dictation_day: int = 1
    elec_pv_billing_mode: str = "gross"

    elec_export_enabled: bool = False
    elec_export_source_mode: str = "hybrid"
    elec_export_entity_id: str = ""
    elec_export_dictation_day: int = 1

    water_enabled: bool = True
    water_source_mode: str = "hybrid"
    water_entity_id: str = ""
    water_dictation_day: int = 1

    sewage_enabled: bool = True
    sewage_mode: str = "water_mirror"
    sewage_source_mode: str = "hybrid"
    sewage_entity_id: str = ""
    sewage_dictation_day: int = 1


class MeterReadingCreatePayload(BaseModel):
    utility_type: str
    reading_date: str = ""
    reading_value: float
    unit: str = ""
    is_meter_reset: bool = False
    export_claimed: bool = False
    note: str = ""


class WoodLogCreatePayload(BaseModel):
    log_date: str = ""
    amount: float
    unit: str = "q"
    cost_ft: Optional[float] = None
    note: str = ""


class MonthlyExportClaimPayload(BaseModel):
    month_key: str
    claimed: bool = False
    note: str = ""


class HaLtsSyncPayload(BaseModel):
    days_back: int = 365
    mode: str = "fill_missing"
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    utilities: Optional[List[str]] = None


class SyncRestorePayload(BaseModel):
    backup_id: Optional[int] = None


class DailyRecordUpdatePayload(BaseModel):
    date_str: str
    values: Dict[str, Any]


class SingleDaySyncPayload(BaseModel):
    date_str: str


class AnomalyApprovePayload(BaseModel):
    date_str: str
    col: Optional[str] = None
    value: Optional[float] = None
    note: str = ""


def _norm_source_mode(mode: Optional[str], fallback: str = "hybrid") -> str:
    s = str(mode or fallback).strip().lower()
    if s == "auto":
        return "hybrid"
    return s if s in ("hybrid", "ha", "manual") else fallback


def ensure_energy_cost_tables(conn: sqlite3.Connection) -> None:
    """Létrehozza vagy frissíti az Energiaköltségek modul adatbázis-tábláit és oszlopait."""
    col_sql = ",\n            ".join(f"{name} {col_def}" for name, col_def in _ENERGY_COST_COLUMNS)
    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS energy_cost_settings (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            {col_sql}
        )
    """)

    existing_cols = {
        r[1] for r in conn.execute("PRAGMA table_info(energy_cost_settings)").fetchall()
    }
    added_sewage_price = False
    for name, col_def in _ENERGY_COST_COLUMNS:
        if name not in existing_cols:
            conn.execute(f"ALTER TABLE energy_cost_settings ADD COLUMN {name} {col_def}")
            if name == "sewage_price_ft_per_m3":
                added_sewage_price = True

    existing_row = conn.execute("SELECT id FROM energy_cost_settings WHERE id = 1").fetchone()
    if not existing_row:
        conn.execute("INSERT OR IGNORE INTO energy_cost_settings (id) VALUES (1)")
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
                            elec_price_tier2_ft_per_kwh = COALESCE(?, elec_price_tier2_ft_per_kwh),
                            elec_pv_billing_mode = COALESCE(NULLIF(?, ''), elec_pv_billing_mode),
                            elec_export_price_ft_per_kwh = COALESCE(?, elec_export_price_ft_per_kwh)
                        WHERE id = 1
                        """,
                        (
                            safe_float(rd.get("wood_price_ft_per_q")),
                            safe_float(rd.get("wood_lhv_kwh_per_kg")),
                            safe_float(rd.get("boiler_eff_pct")),
                            safe_float(rd.get("elec_price_ft_per_kwh")),
                            str(rd.get("pv_billing_mode") or "").strip().lower(),
                            safe_float(rd.get("pv_feedin_ft_per_kwh")),
                        ),
                    )
        except sqlite3.Error:
            pass
    elif added_sewage_price:
        # Migráció korábbi v0.3.0-ról: meglévő csatornadíj átvétele az önálló szennyvíz oszlopba
        conn.execute(
            "UPDATE energy_cost_settings SET sewage_price_ft_per_m3 = COALESCE(sewer_price_ft_per_m3, 550.0) WHERE id = 1"
        )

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
            created_at TEXT DEFAULT '',
            export_claimed INTEGER DEFAULT 0
        )
    """)
    umr_cols = {
        r[1] for r in conn.execute("PRAGMA table_info(utility_meter_readings)").fetchall()
    }
    if "export_claimed" not in umr_cols:
        conn.execute("ALTER TABLE utility_meter_readings ADD COLUMN export_claimed INTEGER DEFAULT 0")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_meter_readings_type_ts ON utility_meter_readings(utility_type, ts_epoch)"
    )

    conn.execute("""
        CREATE TABLE IF NOT EXISTS monthly_export_claims (
            month_key TEXT PRIMARY KEY,
            claimed INTEGER NOT NULL DEFAULT 0,
            note TEXT DEFAULT '',
            updated_at TEXT DEFAULT ''
        )
    """)
    ensure_sync_backup_table(conn)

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


def load_monthly_export_claims(conn: sqlite3.Connection) -> Dict[str, bool]:
    """Betölti a havi elszámolású kimenő PV visszaigénylések állapotát (month_key -> bool)."""
    ensure_energy_cost_tables(conn)
    out: Dict[str, bool] = {}
    for r in conn.execute("SELECT month_key, claimed FROM monthly_export_claims").fetchall():
        mk = str(r["month_key"] or "").strip()[:7]
        if mk:
            out[mk] = bool(int(r["claimed"] or 0))
    return out


def set_monthly_export_claim(
    conn: sqlite3.Connection,
    month_key: str,
    claimed: bool,
    note: str = "",
    lang: str = "hu",
) -> Dict[str, Any]:
    """Beállítja egy adott hónap (ÉÉÉÉ-HH) kimenő PV visszaigénylés állapotát."""
    mk = (month_key or "").strip()[:7]
    if len(mk) != 7 or mk[4] != "-":
        raise HTTPException(status_code=400, detail=translate("be.ec.err.month_fmt", lang))
    try:
        date(int(mk[:4]), int(mk[5:7]), 1)
    except ValueError:
        raise HTTPException(status_code=400, detail=translate("be.ec.err.month_fmt", lang))

    ensure_energy_cost_tables(conn)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        """
        INSERT INTO monthly_export_claims (month_key, claimed, note, updated_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(month_key) DO UPDATE SET
            claimed = excluded.claimed,
            note = CASE WHEN excluded.note != '' THEN excluded.note ELSE monthly_export_claims.note END,
            updated_at = excluded.updated_at
        """,
        (mk, 1 if claimed else 0, (note or "").strip(), now_str),
    )
    conn.commit()
    return {"month_key": mk, "claimed": bool(claimed), "updated_at": now_str}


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
        "elec_export_enabled",
        "wood_enabled",
        "water_enabled",
        "sewage_enabled",
    }
    int_keys = {
        "billing_period_start_month",
        "billing_period_start_day",
        "gas_family_children",
        "gas_dictation_day",
        "elec_dictation_day",
        "elec_export_dictation_day",
        "water_dictation_day",
        "sewage_dictation_day",
    }
    str_keys = {
        "gas_entity_id",
        "elec_entity_id",
        "elec_export_entity_id",
        "water_entity_id",
        "sewage_entity_id",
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
        elif k in str_keys:
            out[k] = str(raw_v or "").strip()
        elif k.endswith("_source_mode"):
            if k == "wood_source_mode":
                s = str(raw_v or default_v).strip().lower()
                out[k] = s if s in ("auto", "ha", "manual", "hybrid") else str(default_v)
            else:
                out[k] = _norm_source_mode(raw_v, str(default_v))
        elif k == "gas_calorific_basis":
            s = str(raw_v or default_v).strip().lower()
            out[k] = s if s in ("lhv", "hhv") else "lhv"
        elif k == "gas_pre_used_unit":
            s = str(raw_v or default_v).strip().lower()
            out[k] = s if s in ("m3", "mj") else "m3"
        elif k == "elec_pv_billing_mode":
            s = str(raw_v or default_v).strip().lower()
            out[k] = s if s in VALID_PV_BILLING_MODES else "gross"
        elif k == "sewage_mode":
            s = str(raw_v or default_v).strip().lower()
            out[k] = s if s in VALID_SEWAGE_MODES else "water_mirror"
        else:
            val = safe_float(raw_v)
            out[k] = val if val is not None else default_v

    out["billing_period_start_month"] = max(1, min(12, int(out["billing_period_start_month"])))
    out["billing_period_start_day"] = max(1, min(31, int(out["billing_period_start_day"])))
    out["gas_family_children"] = max(0, min(15, int(out["gas_family_children"])))
    for dk in (
        "gas_dictation_day",
        "elec_dictation_day",
        "elec_export_dictation_day",
        "water_dictation_day",
        "sewage_dictation_day",
    ):
        out[dk] = max(1, min(28, int(out[dk])))
    out["sewer_price_ft_per_m3"] = out["sewage_price_ft_per_m3"]
    out["updated_at"] = str(rd.get("updated_at") or "")
    return out


def sync_energy_costs_to_roi_settings(conn: sqlite3.Connection, cfg: Dict[str, Any]) -> None:
    """Szinkronizálja a közös energiaár-, PV- és gázparamétereket a roi_settings táblába."""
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
            eff_elec = (
                float(cfg["elec_price_tier2_ft_per_kwh"])
                if (cfg["tiered_pricing_enabled"] and cfg["elec_tier_enabled"])
                else float(cfg["elec_price_tier1_ft_per_kwh"])
            )
            updates["elec_price_ft_per_kwh"] = eff_elec
        if "pv_billing_mode" in cols:
            updates["pv_billing_mode"] = str(cfg.get("elec_pv_billing_mode") or "gross")
        if "pv_feedin_ft_per_kwh" in cols:
            updates["pv_feedin_ft_per_kwh"] = float(cfg.get("elec_export_price_ft_per_kwh") or 5.0)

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
        pre_t1_mj = min(pre_mj, limit_mj)
        pre_t2_mj = max(0.0, pre_mj - pre_t1_mj)

        rem_after_pre_mj = max(0.0, limit_mj - pre_t1_mj)
        meas_t1_mj = min(meas_mj, rem_after_pre_mj)
        meas_t2_mj = max(0.0, meas_mj - meas_t1_mj)

        tot_t1_mj = pre_t1_mj + meas_t1_mj
        tot_t2_mj = pre_t2_mj + meas_t2_mj
        rem_mj = max(0.0, limit_mj - tot_t1_mj)

        meas_t1_m3, meas_t2_m3 = meas_t1_mj / mj_per_m3, meas_t2_mj / mj_per_m3
        tot_t1_m3, tot_t2_m3 = tot_t1_mj / mj_per_m3, tot_t2_mj / mj_per_m3
        rem_m3 = rem_mj / mj_per_m3

        meas_var_cost = (meas_t1_m3 * p1) + (meas_t2_m3 * p2)
        tot_var_cost = (tot_t1_m3 * p1) + (tot_t2_m3 * p2)
        quota_used_pct = round(min(999.0, (tot_mj / limit_mj) * 100.0), 1) if limit_mj > 0 else 0.0
    else:
        tot_t1_m3, tot_t2_m3 = tot_m3, 0.0
        tot_t1_mj, tot_t2_mj = tot_mj, 0.0
        rem_mj, rem_m3 = 0.0, 0.0
        meas_var_cost = meas_m3 * p1
        tot_var_cost = tot_m3 * p1
        quota_used_pct = 0.0

    fixed_cost = fixed_mo * max(0.0, float(months_elapsed))
    tot_cost_ft = tot_var_cost + fixed_cost
    meas_cost_ft = meas_var_cost + fixed_cost

    ratio = max(1.0 / 365.0, float(elapsed_days) / max(1.0, float(total_days)))
    projected_m3 = round(tot_m3 / ratio, 1) if tot_m3 > 0 else 0.0
    projected_mj = round(projected_m3 * mj_per_m3, 0)
    projected_overrun_m3 = round(max(0.0, projected_m3 - limit_m3), 1) if tier_active else 0.0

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
    export_measured_kwh: float = 0.0,
    export_claimed_kwh: Optional[float] = None,
    lang: str = "hu",
) -> Dict[str, Any]:
    """
    Kiszámítja a villamos energia kedvezményes keretét (2 523 kWh/év) és sávos költségét,
    támogatva a napelemes kimenő (visszatáplált) villanyórát bruttó (gross) és szaldó (net) módban is.
    Bruttó (havi) elszámolásnál csak a visszaigényelt (export_claimed_kwh) mennyiség ad jóváírást.
    """
    limit_kwh = max(0.0, float(cfg.get("elec_tier1_limit_kwh") or 2523.0))
    p1 = max(0.0, float(cfg.get("elec_price_tier1_ft_per_kwh") or 36.9))
    p2 = max(0.0, float(cfg.get("elec_price_tier2_ft_per_kwh") or 70.1))
    fixed_mo = max(0.0, float(cfg.get("elec_fixed_fee_ft_per_month") or 0.0))
    tier_active = bool(cfg.get("tiered_pricing_enabled", True)) and bool(cfg.get("elec_tier_enabled", True))

    pv_billing_mode = str(cfg.get("elec_pv_billing_mode") or "gross").strip().lower()
    if pv_billing_mode not in VALID_PV_BILLING_MODES:
        pv_billing_mode = "gross"

    export_enabled = bool(cfg.get("elec_export_enabled", False))
    export_price = max(0.0, float(cfg.get("elec_export_price_ft_per_kwh") or 5.0))
    export_pre_kwh = max(0.0, float(cfg.get("elec_export_pre_used_kwh") or 0.0)) if export_enabled else 0.0
    export_meas_kwh = max(0.0, float(export_measured_kwh or 0.0)) if export_enabled else 0.0
    export_tot_kwh = export_pre_kwh + export_meas_kwh

    pre_kwh = max(0.0, float(cfg.get("elec_pre_used_kwh") or 0.0))
    meas_kwh = max(0.0, float(measured_kwh or 0.0))
    tot_import_kwh = pre_kwh + meas_kwh

    if export_enabled and pv_billing_mode == "net":
        # Szaldó elszámolás: a nettó vételezés terheli a 2 523 kWh/év keretet; a túltermelés betáplálási áron jóváíródik
        billable_kwh = max(0.0, tot_import_kwh - export_tot_kwh)
        surplus_export_kwh = max(0.0, export_tot_kwh - tot_import_kwh)
        claimed_kwh_eff = surplus_export_kwh
        unclaimed_kwh_eff = 0.0
        export_credit_ft = surplus_export_kwh * export_price
    else:
        # Bruttó (havi) elszámolás: a teljes bejövő terheli a keretet; jóváírás CSAK a visszaigényelt kWh után jár
        billable_kwh = tot_import_kwh
        surplus_export_kwh = export_tot_kwh if export_enabled else 0.0
        if export_enabled:
            claimed_kwh_eff = min(export_tot_kwh, max(0.0, float(export_claimed_kwh or 0.0)))
            unclaimed_kwh_eff = max(0.0, export_tot_kwh - claimed_kwh_eff)
            export_credit_ft = claimed_kwh_eff * export_price
        else:
            claimed_kwh_eff = 0.0
            unclaimed_kwh_eff = 0.0
            export_credit_ft = 0.0

    if tier_active:
        tot_t1 = min(billable_kwh, limit_kwh)
        tot_t2 = max(0.0, billable_kwh - tot_t1)
        rem_kwh = max(0.0, limit_kwh - tot_t1)

        tot_var_cost = (tot_t1 * p1) + (tot_t2 * p2)
        quota_used_pct = round(min(999.0, (billable_kwh / limit_kwh) * 100.0), 1) if limit_kwh > 0 else 0.0
    else:
        tot_t1, tot_t2 = billable_kwh, 0.0
        rem_kwh = 0.0
        tot_var_cost = billable_kwh * p1
        quota_used_pct = 0.0

    fixed_cost = fixed_mo * max(0.0, float(months_elapsed))
    gross_cost_ft = tot_var_cost + fixed_cost
    net_balance_ft = gross_cost_ft - export_credit_ft
    tot_cost_ft = max(0.0, net_balance_ft)

    ratio = max(1.0 / 365.0, float(elapsed_days) / max(1.0, float(total_days)))
    projected_kwh = round(billable_kwh / ratio, 1) if billable_kwh > 0 else 0.0
    projected_overrun_kwh = round(max(0.0, projected_kwh - limit_kwh), 1) if tier_active else 0.0
    blended_ft_per_kwh = round(tot_var_cost / billable_kwh, 2) if billable_kwh > 0.1 else round(p1, 2)

    return {
        "tier_active": tier_active,
        "pv_billing_mode": pv_billing_mode,
        "pv_billing_label": translate("pdf.ec.pv_net", lang) if pv_billing_mode == "net" else translate("pdf.ec.pv_gross", lang),
        "limit_kwh": round(limit_kwh, 1),
        "pre_used_kwh": round(pre_kwh, 2),
        "measured_kwh": round(meas_kwh, 2),
        "import_total_kwh": round(tot_import_kwh, 2),
        "total_kwh": round(billable_kwh, 2),
        "billable_kwh": round(billable_kwh, 2),
        "export_enabled": export_enabled,
        "export_pre_used_kwh": round(export_pre_kwh, 2),
        "export_measured_kwh": round(export_meas_kwh, 2),
        "export_total_kwh": round(export_tot_kwh, 2),
        "surplus_export_kwh": round(surplus_export_kwh, 2),
        "export_price_ft_per_kwh": export_price,
        "export_claimed_kwh": round(claimed_kwh_eff, 2),
        "export_unclaimed_kwh": round(unclaimed_kwh_eff, 2),
        "export_claimed_ft": int(round(claimed_kwh_eff * export_price)),
        "export_unclaimed_ft": int(round(unclaimed_kwh_eff * export_price)),
        "export_credit_ft": int(round(export_credit_ft)),
        "tier1_kwh": round(tot_t1, 2),
        "tier2_kwh": round(tot_t2, 2),
        "remaining_kwh": round(rem_kwh, 1),
        "quota_used_pct": quota_used_pct,
        "over_quota": tier_active and (billable_kwh > limit_kwh + 0.1),
        "projected_kwh": projected_kwh,
        "projected_overrun_kwh": projected_overrun_kwh,
        "price_tier1_ft_per_kwh": p1,
        "price_tier2_ft_per_kwh": p2,
        "h_tariff_enabled": bool(cfg.get("elec_h_tariff_enabled", False)),
        "h_tariff_ft_per_kwh": float(cfg.get("elec_h_tariff_ft_per_kwh") or 23.5),
        "blended_ft_per_kwh": blended_ft_per_kwh,
        "variable_cost_ft": int(round(tot_var_cost)),
        "fixed_fee_ft": int(round(fixed_cost)),
        "gross_cost_ft": int(round(gross_cost_ft)),
        "net_balance_ft": int(round(net_balance_ft)),
        "total_cost_ft": int(round(tot_cost_ft)),
        "measured_cost_ft": int(round(tot_cost_ft)),
    }


def compute_manual_meter_consumption(
    conn: sqlite3.Connection,
    utility_type: str,
    period_start_iso: str,
    period_end_iso: str,
    only_manual_source: bool = False,
    cutoff_date_iso: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Kiszámítja a rögzített óraállásokból a fogyasztást az elszámolási időszakra.
    Kezeli az óracserét (is_meter_reset=1 vagy csökkenő állás) negatív ugrás nélkül.
    Hibrid módban `only_manual_source=True` és `cutoff_date_iso=ha_first_date` paraméterekkel
    kizárólag a HA mérés indulása előtti kézi szakaszt számolja (duplaszámolás kizárva).
    """
    sql = """
        SELECT * FROM utility_meter_readings
        WHERE utility_type = ?
    """
    params: List[Any] = [utility_type]
    if only_manual_source:
        sql += " AND COALESCE(source, 'manual') != 'ha_auto'"
    sql += " ORDER BY reading_date ASC, ts_epoch ASC, id ASC"

    rows = [dict(r) for r in conn.execute(sql, params).fetchall()]

    if not rows:
        return {
            "consumed": 0.0,
            "readings_in_period": 0,
            "resets_count": 0,
            "latest_reading": None,
            "latest_date": None,
            "has_consumption": False,
        }

    eff_end = period_end_iso
    if cutoff_date_iso and cutoff_date_iso < eff_end:
        eff_end = cutoff_date_iso

    baseline_val: Optional[float] = None
    in_period: List[Dict[str, Any]] = []
    for r in rows:
        r_date = str(r.get("reading_date") or "")[:10]
        if r_date < period_start_iso:
            baseline_val = safe_float(r.get("reading_value"))
        elif r_date <= eff_end:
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


def _find_ha_first_date(
    conn: sqlite3.Connection,
    rollup_col: str,
    start_iso: str,
    end_iso: str,
) -> Optional[str]:
    try:
        row = conn.execute(
            f"""
            SELECT MIN(date_str) AS first_date
            FROM daily_energy_rollup
            WHERE date_str >= ? AND date_str <= ? AND COALESCE({rollup_col}, 0.0) > 0.0001
            """,
            (start_iso, end_iso),
        ).fetchone()
        if row and row["first_date"]:
            return str(row["first_date"])[:10]
    except sqlite3.Error:
        pass
    return None


def compute_hybrid_meter_consumption(
    conn: sqlite3.Connection,
    utility_type: str,
    source_mode: str,
    period_start_iso: str,
    period_end_iso: str,
    ha_period_val: float,
    ha_rollup_col: str,
    has_ha_entity: bool,
    ha_label: str,
    lang: str = "hu",
) -> Dict[str, Any]:
    """
    Hibrid mérőóra-összesítés:
      - `manual`: kizárólag a manuális óraállásokból számol
      - `ha`: kizárólag a HA napi összesítőből számol
      - `hybrid` (és a korábbi `auto`): ha van HA mérés `ha_first_date`-től, akkor az addigi
        kézi óraállásokat (duplaszámolás nélkül) összefűzi a HA méréssel; ha nincs még HA adat,
        a teljes manuális idősort használja.
    """
    mode = _norm_source_mode(source_mode, "hybrid")
    ha_val = max(0.0, float(ha_period_val or 0.0))
    ha_first_date = _find_ha_first_date(conn, ha_rollup_col, period_start_iso, period_end_iso)

    full_manual = compute_manual_meter_consumption(
        conn, utility_type, period_start_iso, period_end_iso, only_manual_source=True
    )

    if mode == "manual":
        return {
            "measured_total": full_manual["consumed"],
            "manual_part": full_manual["consumed"],
            "ha_part": 0.0,
            "ha_first_date": ha_first_date,
            "active_source": translate("be.ec.src.manual", lang) if full_manual["has_consumption"] else translate("be.ec.src.no_manual", lang),
            "manual": full_manual,
        }

    if mode == "ha":
        return {
            "measured_total": round(ha_val, 3),
            "manual_part": 0.0,
            "ha_part": round(ha_val, 3),
            "ha_first_date": ha_first_date,
            "active_source": ha_label if (ha_val > 0.0001 or has_ha_entity) else translate("be.ec.src.no_ha", lang),
            "manual": full_manual,
        }

    # Hibrid mód: HA előtti kézi óraállások + HA mérés
    if ha_first_date and ha_val > 0.0001:
        pre_ha_manual = compute_manual_meter_consumption(
            conn,
            utility_type,
            period_start_iso,
            period_end_iso,
            only_manual_source=True,
            cutoff_date_iso=ha_first_date,
        )
        manual_part = pre_ha_manual["consumed"]
        total_val = round(manual_part + ha_val, 3)
        if manual_part > 0.0001:
            src_lbl = translate("be.ec.src.hybrid_split", lang, date=ha_first_date, ha=ha_label)
        else:
            src_lbl = ha_label
        return {
            "measured_total": total_val,
            "manual_part": round(manual_part, 3),
            "ha_part": round(ha_val, 3),
            "ha_first_date": ha_first_date,
            "active_source": src_lbl,
            "manual": full_manual,
        }

    if full_manual["has_consumption"]:
        src_lbl = (
            translate("be.ec.src.hybrid_ready", lang, ha=ha_label)
            if has_ha_entity
            else translate("be.ec.src.manual", lang)
        )
        return {
            "measured_total": full_manual["consumed"],
            "manual_part": full_manual["consumed"],
            "ha_part": 0.0,
            "ha_first_date": ha_first_date,
            "active_source": src_lbl,
            "manual": full_manual,
        }

    return {
        "measured_total": 0.0,
        "manual_part": 0.0,
        "ha_part": 0.0,
        "ha_first_date": ha_first_date,
        "active_source": translate("be.ec.src.ha_starting", lang, ha=ha_label) if has_ha_entity else translate("be.ec.src.none", lang),
        "manual": full_manual,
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
        return amt * (density * 1.54)
    return amt * 100.0


def _parse_date_to_epoch(date_str: str, lang: str = "hu") -> Tuple[str, int]:
    cleaned = (date_str or "").strip()
    if not cleaned:
        now = datetime.now()
        return now.strftime("%Y-%m-%d"), int(now.timestamp())
    try:
        dt = datetime.strptime(cleaned[:10], "%Y-%m-%d")
        now = datetime.now()
        if dt.date() == now.date():
            return cleaned[:10], int(now.timestamp())
        return cleaned[:10], int(datetime(dt.year, dt.month, dt.day, 12, 0, 0).timestamp())
    except ValueError:
        raise HTTPException(status_code=400, detail=translate("be.ec.err.date_fmt", lang))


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
            COALESCE(SUM(sewage_consumed_m3), 0.0) AS sewage_m3,
            COALESCE(SUM(elec_meter_kwh), 0.0) AS elec_meter_kwh,
            COALESCE(SUM(elec_export_meter_kwh), 0.0) AS elec_export_meter_kwh,
            COALESCE(SUM(grid_import_kwh), 0.0) AS grid_import_kwh,
            COALESCE(SUM(grid_export_kwh), 0.0) AS grid_export_kwh,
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
            "sewage_m3": 0.0,
            "elec_meter_kwh": 0.0,
            "elec_export_meter_kwh": 0.0,
            "grid_import_kwh": 0.0,
            "grid_export_kwh": 0.0,
            "house_consumed_kwh": 0.0,
            "heating_delivered_kwh": 0.0,
        }
    rd = dict(row)
    return {k: (int(v or 0) if k == "days_cnt" else round(float(v or 0.0), 3)) for k, v in rd.items()}


def _live_ha_meter_info(cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Kiolvas egy könnyű összefoglalót a bekötött HA mérőórákról (közvetlen entity_id + szerepkörök)."""
    try:
        ctx = load_dashboard_context()
        by_role = ctx.get("by_role") or {}
    except Exception:
        return {
            "ha_online": False,
            "gas_entities": [],
            "water_entities": [],
            "sewage_entities": [],
            "elec_entities": [],
            "elec_export_entities": [],
            "grid_entities": [],
            "gas_live_m3": None,
            "water_live_m3": None,
            "sewage_live_m3": None,
            "elec_live_kwh": None,
            "elec_export_live_kwh": None,
        }

    all_states: Dict[str, Dict[str, Any]] = {}
    if cfg and any(
        cfg.get(k)
        for k in ("gas_entity_id", "elec_entity_id", "elec_export_entity_id", "water_entity_id", "sewage_entity_id")
    ):
        conn = get_db()
        try:
            r = conn.execute("SELECT ha_url, ha_token FROM ha_config WHERE id = 1").fetchone()
            if r and r["ha_url"] and r["ha_token"]:
                all_states = _fetch_ha_states_map(r["ha_url"], r["ha_token"])
        except sqlite3.Error:
            pass
        finally:
            conn.close()

    def _read_explicit(eid: str, kind: str) -> Optional[float]:
        eid = (eid or "").strip()
        if not eid:
            return None
        st = all_states.get(eid)
        if not st:
            return None
        raw_st = str(st.get("state") or "").strip().lower()
        if raw_st in ("", "unknown", "unavailable", "none"):
            return None
        num = safe_float(raw_st)
        if num is None:
            return None
        unit = str((st.get("attributes") or {}).get("unit_of_measurement") or "")
        val = normalize_energy_kwh(num, unit) if kind == "energy" else normalize_volume_m3(num, unit)
        return round(float(val), 3) if val is not None else None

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

    cfg = cfg or {}
    gas_ents = by_role.get("gas_meter", [])
    water_ents = by_role.get("water_meter", [])
    sewage_ents = by_role.get("sewage_meter", [])
    elec_ents = by_role.get("elec_meter", [])
    elec_exp_ents = by_role.get("elec_export_meter", [])
    grid_ents = by_role.get("grid_power", [])

    def _ent_ids(cfg_key: str, role_items: List[Dict[str, Any]]) -> List[str]:
        eid = str(cfg.get(cfg_key) or "").strip()
        out = [eid] if eid else []
        for it in role_items:
            if it["entity_id"] not in out:
                out.append(it["entity_id"])
        return out

    gas_live = _read_explicit(cfg.get("gas_entity_id", ""), "volume")
    if gas_live is None:
        gas_live = _sum_vol(gas_ents)

    water_live = _read_explicit(cfg.get("water_entity_id", ""), "volume")
    if water_live is None:
        water_live = _sum_vol(water_ents)

    sewage_live = _read_explicit(cfg.get("sewage_entity_id", ""), "volume")
    if sewage_live is None:
        sewage_live = _sum_vol(sewage_ents)

    elec_live = _read_explicit(cfg.get("elec_entity_id", ""), "energy")
    if elec_live is None:
        elec_live = _sum_en(elec_ents)

    elec_exp_live = _read_explicit(cfg.get("elec_export_entity_id", ""), "energy")
    if elec_exp_live is None:
        elec_exp_live = _sum_en(elec_exp_ents)

    return {
        "ha_online": bool(ctx.get("ha_online")),
        "gas_entities": _ent_ids("gas_entity_id", gas_ents),
        "water_entities": _ent_ids("water_entity_id", water_ents),
        "sewage_entities": _ent_ids("sewage_entity_id", sewage_ents),
        "elec_entities": _ent_ids("elec_entity_id", elec_ents),
        "elec_export_entities": _ent_ids("elec_export_entity_id", elec_exp_ents),
        "grid_entities": [e["entity_id"] for e in grid_ents],
        "gas_live_m3": gas_live,
        "water_live_m3": water_live,
        "sewage_live_m3": sewage_live,
        "elec_live_kwh": elec_live,
        "elec_export_live_kwh": elec_exp_live,
    }


def _list_available_ha_meter_entities(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    """Összegyűjti a Home Assistantban elérhető, mérőórának választható szenzorokat."""
    result: List[Dict[str, Any]] = []
    seen = set()

    # 1. Először a már figyelt entitásokból a közmű mérők
    try:
        rows = conn.execute("SELECT entity_id, friendly_name, role, unit FROM monitored_entities ORDER BY entity_id").fetchall()
        for r in rows:
            eid = str(r["entity_id"] or "").strip()
            if not eid or eid in seen:
                continue
            role = str(r["role"] or "")
            unit = str(r["unit"] or "")
            if role in ("gas_meter", "elec_meter", "elec_export_meter", "water_meter", "sewage_meter", "grid_power") or (
                eid.startswith("sensor.") and unit.lower() in ("m³", "m3", "l", "liter", "kwh", "wh", "mwh", "mj", "ft³")
            ):
                seen.add(eid)
                result.append({
                    "entity_id": eid,
                    "friendly_name": str(r["friendly_name"] or eid),
                    "unit": unit,
                    "role": role,
                    "state": None,
                })
    except sqlite3.Error:
        pass

    # 2. Élő HA szenzorok lekérése
    try:
        cfg_row = conn.execute("SELECT ha_url, ha_token FROM ha_config WHERE id = 1").fetchone()
        if cfg_row and cfg_row["ha_url"] and cfg_row["ha_token"]:
            states = _fetch_ha_states_map(cfg_row["ha_url"], cfg_row["ha_token"])
            for eid, st in sorted(states.items()):
                if not eid.startswith(("sensor.", "input_number.", "counter.")):
                    continue
                attrs = st.get("attributes") or {}
                unit = str(attrs.get("unit_of_measurement") or "").strip()
                dev_cls = str(attrs.get("device_class") or "").strip().lower()
                st_cls = str(attrs.get("state_class") or "").strip().lower()
                u_low = unit.lower().replace(" ", "")
                is_meter_candidate = (
                    dev_cls in ("gas", "energy", "water", "volume")
                    or st_cls in ("total", "total_increasing")
                    or u_low in ("m³", "m3", "l", "liter", "kwh", "wh", "mwh", "mj", "ft³", "ccf")
                )
                if not is_meter_candidate:
                    continue
                if eid in seen:
                    for item in result:
                        if item["entity_id"] == eid:
                            item["state"] = st.get("state")
                            if not item["unit"]:
                                item["unit"] = unit
                            break
                    continue
                seen.add(eid)
                result.append({
                    "entity_id": eid,
                    "friendly_name": str(attrs.get("friendly_name") or eid),
                    "unit": unit,
                    "role": "",
                    "state": st.get("state"),
                })
    except Exception:
        pass

    return result


def compute_dictation_alerts(
    conn: sqlite3.Connection,
    cfg: Optional[Dict[str, Any]] = None,
    ref_date: Optional[date] = None,
    lang: str = "hu",
) -> Dict[str, Any]:
    """
    Kigyűjti az aktuális hónapban esedékes, manuális diktálást igénylő közműveket
    az oldalsáv figyelmeztető buborékjához és a Rendszerbeállítások → Általános fülhöz.
    """
    ensure_energy_cost_tables(conn)
    cfg = cfg or load_energy_cost_settings(conn)
    today = ref_date or date.today()
    max_day_in_month = calendar.monthrange(today.year, today.month)[1]

    # Felismerjük, mely szerepkörökre van bekötött HA entitás a monitored_entities táblában
    role_entities: Dict[str, List[str]] = {}
    try:
        for r in conn.execute(
            "SELECT entity_id, role FROM monitored_entities WHERE role IN ('gas_meter','elec_meter','elec_export_meter','water_meter','sewage_meter')"
        ).fetchall():
            role_entities.setdefault(str(r["role"]), []).append(str(r["entity_id"]))
    except sqlite3.Error:
        pass

    due_items: List[Dict[str, Any]] = []
    meters_status: List[Dict[str, Any]] = []

    for utype in VALID_UTILITY_TYPES:
        meta = UTILITY_META[utype]
        enabled = bool(cfg.get(f"{utype}_enabled", False))
        source_mode = _norm_source_mode(cfg.get(f"{utype}_source_mode"), "hybrid")
        explicit_eid = str(cfg.get(f"{utype}_entity_id") or "").strip()
        role_eids = role_entities.get(meta["role"], [])
        effective_eid = explicit_eid or (role_eids[0] if role_eids else "")
        has_ha_entity = bool(effective_eid)
        dictation_day = min(max(1, int(cfg.get(f"{utype}_dictation_day") or 1)), max_day_in_month)
        due_date = date(today.year, today.month, dictation_day)
        month_end = date(today.year, today.month, max_day_in_month)

        is_water_mirror = (utype == "sewage" and cfg.get("sewage_mode") == "water_mirror")

        latest_row = conn.execute(
            """
            SELECT reading_date, reading_value, source
            FROM utility_meter_readings
            WHERE utility_type = ?
            ORDER BY reading_date DESC, ts_epoch DESC, id DESC
            LIMIT 1
            """,
            (utype,),
        ).fetchone()
        last_date = str(latest_row["reading_date"])[:10] if latest_row else None
        last_val = safe_float(latest_row["reading_value"]) if latest_row else None
        last_src = str(latest_row["source"] or "manual") if latest_row else None

        recorded_this_cycle = bool(
            conn.execute(
                """
                SELECT id FROM utility_meter_readings
                WHERE utility_type = ? AND reading_date >= ? AND reading_date <= ?
                LIMIT 1
                """,
                (utype, due_date.isoformat(), month_end.isoformat()),
            ).fetchone()
        )

        # Ha nincs HA entitás (vagy a felhasználó direkt 'manual' módot választott), manuális havi diktálás szükséges
        is_manual_dictation = enabled and (not is_water_mirror) and ((not has_ha_entity) or source_mode == "manual")
        is_due = is_manual_dictation and (today.day >= dictation_day) and (not recorded_this_cycle)

        item_info = {
            "utility_type": utype,
            "label": translate(f"ec.util.{utype}", lang, default=meta["label"]),
            "icon": meta["icon"],
            "unit": meta["unit"],
            "enabled": enabled,
            "source_mode": source_mode,
            "sewage_mode": cfg.get("sewage_mode") if utype == "sewage" else None,
            "entity_id": explicit_eid,
            "effective_entity_id": effective_eid,
            "has_ha_entity": has_ha_entity,
            "tracking_mode": (
                "disabled"
                if not enabled
                else (
                    "water_mirror"
                    if is_water_mirror
                    else ("manual_dictation" if is_manual_dictation else "ha_auto")
                )
            ),
            "dictation_day": int(cfg.get(f"{utype}_dictation_day") or 1),
            "due_date": due_date.isoformat(),
            "days_overdue": max(0, (today - due_date).days) if is_due else 0,
            "recorded_this_cycle": recorded_this_cycle,
            "is_due": is_due,
            "last_reading_date": last_date,
            "last_reading_value": last_val,
            "last_reading_source": last_src,
        }
        meters_status.append(item_info)
        if is_due:
            due_items.append(item_info)

    return {
        "status": "ok",
        "today": today.isoformat(),
        "due_count": len(due_items),
        "due_items": due_items,
        "meters_status": meters_status,
    }


def _distribute_manual_readings_to_days(
    conn: sqlite3.Connection,
    utility_type: str,
    window_start: date,
    window_end: date,
    cutoff_date: Optional[str] = None,
) -> Dict[str, float]:
    """
    Elosztja a manuális mérőóraállások közötti fogyasztást naptári napokra (egyenletesen két leolvasás között),
    így a napi/heti/havi/éves kimutatásokban és diagramokon a HA mérés előtti hónapok is tisztán megjelennek.
    """
    rows = [
        dict(r)
        for r in conn.execute(
            """
            SELECT reading_date, reading_value, is_meter_reset
            FROM utility_meter_readings
            WHERE utility_type = ? AND COALESCE(source, 'manual') != 'ha_auto'
            ORDER BY reading_date ASC, ts_epoch ASC, id ASC
            """,
            (utility_type,),
        ).fetchall()
    ]
    if len(rows) < 2:
        return {}

    daily_map: Dict[str, float] = {}
    prev_d: Optional[date] = None
    prev_v: Optional[float] = None

    for r in rows:
        try:
            curr_d = date.fromisoformat(str(r["reading_date"])[:10])
        except ValueError:
            continue
        curr_v = safe_float(r["reading_value"])
        if curr_v is None:
            continue
        is_reset = bool(r.get("is_meter_reset"))
        if is_reset or prev_d is None or prev_v is None or curr_v < prev_v - 1e-6:
            prev_d, prev_v = curr_d, curr_v
            continue

        delta = curr_v - prev_v
        if delta > 0.0:
            span_days = (curr_d - prev_d).days
            if span_days <= 0:
                ds = curr_d.isoformat()
                if window_start <= curr_d <= window_end and (not cutoff_date or ds < cutoff_date):
                    daily_map[ds] = daily_map.get(ds, 0.0) + delta
            else:
                per_day = delta / float(span_days)
                # (prev_d, curr_d] napokra elosztva
                cur = max(prev_d + timedelta(days=1), window_start)
                end_d = min(curr_d, window_end)
                while cur <= end_d:
                    ds = cur.isoformat()
                    if not cutoff_date or ds < cutoff_date:
                        daily_map[ds] = daily_map.get(ds, 0.0) + per_day
                    cur += timedelta(days=1)

        prev_d, prev_v = curr_d, curr_v

    return daily_map


def _build_buckets(
    granularity: str,
    anchor: date,
    billing_period: Dict[str, Any],
    earliest_data_year: int,
    start_override: Optional[date] = None,
    end_override: Optional[date] = None,
    daily_days: Optional[int] = None,
    lang: str = "hu",
) -> List[Dict[str, Any]]:
    buckets: List[Dict[str, Any]] = []

    if granularity == "daily":
        if start_override and end_override:
            s_dt = min(start_override, end_override)
            e_dt = max(start_override, end_override)
            if (e_dt - s_dt).days > 365:
                s_dt = e_dt - timedelta(days=365)
        else:
            span = max(1, min(366, int(daily_days or 30)))
            e_dt = anchor
            s_dt = anchor - timedelta(days=span - 1)
        cur = s_dt
        while cur <= e_dt:
            buckets.append({
                "key": cur.isoformat(),
                "label": cur.strftime("%m.%d"),
                "start_date": cur,
                "end_date": cur,
            })
            cur += timedelta(days=1)
        return buckets

    if granularity == "weekly":
        if start_override and end_override:
            s_dt = min(start_override, end_override)
            e_dt = max(start_override, end_override)
            w_cur = s_dt - timedelta(days=s_dt.weekday())
            while w_cur <= e_dt and len(buckets) < 60:
                w_end = min(e_dt, w_cur + timedelta(days=6))
                iso_yr, iso_wk, _ = w_cur.isocalendar()
                buckets.append({
                    "key": f"{iso_yr}-W{iso_wk:02d}",
                    "label": f"{w_cur.strftime('%m.%d')}–{w_end.strftime('%m.%d')}",
                    "start_date": max(s_dt, w_cur),
                    "end_date": w_end,
                })
                w_cur += timedelta(weeks=1)
            return buckets

        this_monday = anchor - timedelta(days=anchor.weekday())
        start_monday = this_monday - timedelta(weeks=11)
        for i in range(12):
            w_start = start_monday + timedelta(weeks=i)
            w_end = min(anchor, w_start + timedelta(days=6))
            iso_yr, iso_wk, _ = w_start.isocalendar()
            buckets.append({
                "key": f"{iso_yr}-W{iso_wk:02d}",
                "label": f"{w_start.strftime('%m.%d')}–{w_end.strftime('%m.%d')}",
                "start_date": w_start,
                "end_date": w_end,
            })
        return buckets

    if granularity == "monthly":
        if start_override and end_override:
            s_dt = min(start_override, end_override)
            e_dt = max(start_override, end_override)
            y, m = s_dt.year, s_dt.month
            while date(y, m, 1) <= e_dt and len(buckets) < 36:
                m_start = date(y, m, 1)
                m_end = date(y, m, calendar.monthrange(y, m)[1])
                buckets.append({
                    "key": f"{y}-{m:02d}",
                    "label": f"{y}.{m:02d}",
                    "start_date": m_start,
                    "end_date": m_end,
                })
                m += 1
                if m > 12:
                    m = 1
                    y += 1
            return buckets

        p_start = date.fromisoformat(billing_period["start_date"])
        y, m = p_start.year, p_start.month
        for _ in range(12):
            m_start = date(y, m, 1)
            m_end = date(y, m, calendar.monthrange(y, m)[1])
            buckets.append({
                "key": f"{y}-{m:02d}",
                "label": f"{y}.{m:02d}",
                "start_date": m_start,
                "end_date": m_end,
            })
            m += 1
            if m > 12:
                m = 1
                y += 1
        return buckets

    # yearly: az első adat évétől az anchor évéig (min. 3 év, max. 6 év)
    end_yr = end_override.year if end_override else anchor.year
    start_yr = start_override.year if start_override else min(end_yr - 2, max(end_yr - 5, earliest_data_year))
    if start_yr > end_yr:
        start_yr, end_yr = end_yr, start_yr
    for yr in range(start_yr, end_yr + 1):
        buckets.append({
            "key": str(yr),
            "label": translate("be.ec.bucket.year_lbl", lang, yr=yr),
            "start_date": date(yr, 1, 1),
            "end_date": date(yr, 12, 31),
        })
    return buckets


def _shift_year_safe(dt: date, delta_years: int) -> date:
    ty = dt.year + int(delta_years)
    max_d = calendar.monthrange(ty, dt.month)[1]
    return date(ty, dt.month, min(dt.day, max_d))


def _compute_period_claimed_export_kwh(
    conn: sqlite3.Connection,
    cfg: Dict[str, Any],
    period_start_iso: str,
    period_end_iso: str,
    ha_export_col: str,
    claims_map: Dict[str, bool],
) -> float:
    """Kiszámítja az elszámolási időszakon belül a visszaigényelt hónapokra eső kimenő PV (kWh) összeget."""
    if not (cfg["elec_enabled"] and cfg["elec_export_enabled"]):
        return 0.0
    if str(cfg.get("elec_pv_billing_mode") or "gross").strip().lower() != "gross":
        return 0.0
    if not any(claims_map.values()):
        return 0.0

    p_start = date.fromisoformat(period_start_iso)
    p_end = date.fromisoformat(period_end_iso)

    ha_first = _find_ha_first_date(conn, ha_export_col, period_start_iso, period_end_iso)
    smode = _norm_source_mode(cfg.get("elec_export_source_mode"), "hybrid")
    if smode == "ha":
        man_days: Dict[str, float] = {}
    elif smode == "manual":
        man_days = _distribute_manual_readings_to_days(conn, "elec_export", p_start, p_end, cutoff_date=None)
    else:
        man_days = _distribute_manual_readings_to_days(conn, "elec_export", p_start, p_end, cutoff_date=ha_first)

    r_cols = {c[1] for c in conn.execute("PRAGMA table_info(daily_energy_rollup)").fetchall()}
    ha_by_day: Dict[str, float] = {}
    if ha_export_col in r_cols and smode != "manual":
        for r in conn.execute(
            f"SELECT date_str, COALESCE({ha_export_col}, 0.0) AS val FROM daily_energy_rollup WHERE date_str >= ? AND date_str <= ?",
            (period_start_iso, period_end_iso),
        ).fetchall():
            ha_by_day[str(r["date_str"])[:10]] = float(r["val"] or 0.0)

    claimed_kwh = 0.0
    cur = p_start
    while cur <= p_end:
        ds = cur.isoformat()
        if claims_map.get(ds[:7], False):
            if smode == "manual":
                claimed_kwh += man_days.get(ds, 0.0)
            elif smode == "ha":
                claimed_kwh += ha_by_day.get(ds, 0.0)
            else:
                if ha_first and ds >= ha_first:
                    claimed_kwh += ha_by_day.get(ds, 0.0)
                else:
                    claimed_kwh += man_days.get(ds, 0.0)
        cur += timedelta(days=1)

    return round(claimed_kwh, 3)


def build_energy_costs_report(
    granularity: str = "monthly",
    anchor_date_str: Optional[str] = None,
    start_date_str: Optional[str] = None,
    end_date_str: Optional[str] = None,
    days: Optional[int] = None,
    lang: str = "hu",
) -> Dict[str, Any]:
    """
    Összeállítja az Energiaköltségek Kimutatás adatait (napi, heti, havi vagy éves bontásban),
    hibrid módon ötvözve a HA napi idősorokat, a korábbi kézi óraállásokat és a tűzifa-naplót.
    Külön bontja a fűtési, hűtési és gépészeti áramot, a HVAC Áram (Ft) díjat, a Fűtés–Hűtés
    összköltséget és a havi bruttó PV visszaigénylések állapotát.
    """
    gran = (granularity or "monthly").strip().lower()
    if gran not in VALID_GRANULARITIES:
        gran = "monthly"

    today = date.today()
    if anchor_date_str:
        try:
            anchor = date.fromisoformat(anchor_date_str.strip()[:10])
        except ValueError:
            anchor = today
    else:
        anchor = today

    start_override: Optional[date] = None
    end_override: Optional[date] = None
    if start_date_str:
        try:
            start_override = date.fromisoformat(start_date_str.strip()[:10])
        except ValueError:
            start_override = None
    if end_date_str:
        try:
            end_override = date.fromisoformat(end_date_str.strip()[:10])
        except ValueError:
            end_override = None
    if start_override and not end_override:
        end_override = today
    elif end_override and not start_override:
        start_override = end_override - timedelta(days=6)
    is_custom_range = bool(start_override and end_override)

    summary = get_energy_costs_summary(lang=lang)
    cfg = summary["settings"]
    period = compute_billing_period(
        cfg["billing_period_start_month"],
        cfg["billing_period_start_day"],
        ref_date=anchor,
    )

    conn = get_db()
    try:
        ensure_energy_cost_tables(conn)
        ensure_telemetry_tables(conn)
        claims_map = load_monthly_export_claims(conn)

        earliest_year = anchor.year
        for q_sql in (
            "SELECT MIN(date_str) FROM daily_energy_rollup",
            "SELECT MIN(reading_date) FROM utility_meter_readings",
            "SELECT MIN(log_date) FROM wood_consumption_logs",
        ):
            r_min = conn.execute(q_sql).fetchone()
            if r_min and r_min[0]:
                try:
                    earliest_year = min(earliest_year, int(str(r_min[0])[:4]))
                except ValueError:
                    pass

        buckets = _build_buckets(
            gran,
            anchor,
            period,
            earliest_year,
            start_override=start_override,
            end_override=end_override,
            daily_days=days,
            lang=lang,
        )
        win_start = buckets[0]["start_date"]
        win_end = buckets[-1]["end_date"]
        win_start_iso = win_start.isoformat()
        win_end_iso = win_end.isoformat()

        r_cols = {c[1] for c in conn.execute("PRAGMA table_info(daily_energy_rollup)").fetchall()}
        sel_cols = [
            "date_str",
            "gas_consumed_m3" if "gas_consumed_m3" in r_cols else "0.0 AS gas_consumed_m3",
            "gas_heating_m3" if "gas_heating_m3" in r_cols else "0.0 AS gas_heating_m3",
            "elec_meter_kwh" if "elec_meter_kwh" in r_cols else "0.0 AS elec_meter_kwh",
            "grid_import_kwh" if "grid_import_kwh" in r_cols else "0.0 AS grid_import_kwh",
            "elec_export_meter_kwh" if "elec_export_meter_kwh" in r_cols else "0.0 AS elec_export_meter_kwh",
            "grid_export_kwh" if "grid_export_kwh" in r_cols else "0.0 AS grid_export_kwh",
            "water_consumed_m3" if "water_consumed_m3" in r_cols else "0.0 AS water_consumed_m3",
            "sewage_consumed_m3" if "sewage_consumed_m3" in r_cols else "0.0 AS sewage_consumed_m3",
            "house_consumed_kwh" if "house_consumed_kwh" in r_cols else "0.0 AS house_consumed_kwh",
            "heating_delivered_kwh" if "heating_delivered_kwh" in r_cols else "0.0 AS heating_delivered_kwh",
            "gas_thermal_kwh" if "gas_thermal_kwh" in r_cols else "0.0 AS gas_thermal_kwh",
            "hvac_elec_kwh" if "hvac_elec_kwh" in r_cols else "0.0 AS hvac_elec_kwh",
            "ac_elec_kwh" if "ac_elec_kwh" in r_cols else "0.0 AS ac_elec_kwh",
            "direct_elec_kwh" if "direct_elec_kwh" in r_cols else "0.0 AS direct_elec_kwh",
            "cooling_elec_kwh" if "cooling_elec_kwh" in r_cols else "0.0 AS cooling_elec_kwh",
            "mech_elec_kwh" if "mech_elec_kwh" in r_cols else "0.0 AS mech_elec_kwh",
        ]
        ha_rows_by_day: Dict[str, Dict[str, float]] = {}
        for r in conn.execute(
            f"""
            SELECT {", ".join(sel_cols)}
            FROM daily_energy_rollup
            WHERE date_str >= ? AND date_str <= ?
            ORDER BY date_str ASC
            """,
            (win_start_iso, win_end_iso),
        ).fetchall():
            rd = dict(r)
            ha_rows_by_day[str(rd["date_str"])[:10]] = {
                k: float(rd.get(k) or 0.0) for k in rd.keys() if k != "date_str"
            }

        ha_elec_col = (
            "elec_meter_kwh"
            if any(v.get("elec_meter_kwh", 0.0) > 0.001 for v in ha_rows_by_day.values())
            else "grid_import_kwh"
        )
        ha_export_col = (
            "elec_export_meter_kwh"
            if any(v.get("elec_export_meter_kwh", 0.0) > 0.001 for v in ha_rows_by_day.values())
            else "grid_export_kwh"
        )

        def _first_ha_day(col: str) -> Optional[str]:
            for ds in sorted(ha_rows_by_day.keys()):
                if ha_rows_by_day[ds].get(col, 0.0) > 0.0001:
                    return ds
            return None

        ha_first = {
            "gas": _first_ha_day("gas_consumed_m3"),
            "elec": _first_ha_day(ha_elec_col),
            "elec_export": _first_ha_day(ha_export_col),
            "water": _first_ha_day("water_consumed_m3"),
            "sewage": _first_ha_day("sewage_consumed_m3"),
        }

        manual_days: Dict[str, Dict[str, float]] = {}
        for utype in VALID_UTILITY_TYPES:
            smode = _norm_source_mode(cfg.get(f"{utype}_source_mode"), "hybrid")
            if smode == "ha":
                manual_days[utype] = {}
            elif smode == "manual":
                manual_days[utype] = _distribute_manual_readings_to_days(
                    conn, utype, win_start, win_end, cutoff_date=None
                )
            else:
                manual_days[utype] = _distribute_manual_readings_to_days(
                    conn, utype, win_start, win_end, cutoff_date=ha_first[utype]
                )

        wood_by_day: Dict[str, Tuple[float, float]] = {}
        for r in conn.execute(
            """
            SELECT log_date, equivalent_kg, cost_ft
            FROM wood_consumption_logs
            WHERE log_date >= ? AND log_date <= ?
            """,
            (win_start_iso, win_end_iso),
        ).fetchall():
            ds = str(r["log_date"])[:10]
            q_val = float(r["equivalent_kg"] or 0.0) / 100.0
            c_val = float(r["cost_ft"] or 0.0)
            prev_q, prev_c = wood_by_day.get(ds, (0.0, 0.0))
            wood_by_day[ds] = (prev_q + q_val, prev_c + c_val)
    finally:
        conn.close()

    gas_unit_ft = float(summary["gas"]["blended_ft_per_m3"])
    gas_non_heat_per_day = max(0.0, float(cfg.get("gas_non_heating_m3_per_day") or 0.0))
    elec_unit_ft = float(summary["elec"]["blended_ft_per_kwh"])
    export_unit_ft = float(cfg["elec_export_price_ft_per_kwh"])
    pv_mode = str(cfg["elec_pv_billing_mode"])
    water_unit_ft = float(cfg["water_price_ft_per_m3"])
    sewage_unit_ft = float(cfg["sewage_price_ft_per_m3"])
    wood_price_q = float(cfg["wood_price_ft_per_q"])
    wood_lhv = max(1.5, float(cfg["wood_lhv_kwh_per_kg"]))
    wood_eff = max(0.35, float(cfg["wood_boiler_eff_pct"]) / 100.0)
    useful_kwh_per_q = 100.0 * wood_lhv * wood_eff

    fixed_per_day = {
        "gas": (float(cfg["gas_fixed_fee_ft_per_month"]) * 12.0 / 365.0) if cfg["gas_enabled"] else 0.0,
        "elec": (float(cfg["elec_fixed_fee_ft_per_month"]) * 12.0 / 365.0) if cfg["elec_enabled"] else 0.0,
        "water": (float(cfg["water_fixed_fee_ft_per_month"]) * 12.0 / 365.0) if cfg["water_enabled"] else 0.0,
        "sewage": (float(cfg["sewage_fixed_fee_ft_per_month"]) * 12.0 / 365.0) if cfg["sewage_enabled"] else 0.0,
    }

    series: List[Dict[str, Any]] = []
    tot_gas_m3 = tot_gas_heat_m3 = 0.0
    tot_elec_in = tot_elec_house = tot_elec_total = 0.0
    tot_elec_heat = tot_elec_cool = tot_elec_mech = tot_elec_hvac = tot_elec_other = 0.0
    tot_elec_out = tot_exp_claimed_kwh = tot_exp_unclaimed_kwh = 0.0
    tot_wood_q = tot_water_m3 = tot_sewage_m3 = 0.0
    tot_gas_ft = tot_gas_heat_ft = 0
    tot_elec_ft = tot_elec_gross_ft = tot_hvac_elec_ft = tot_mech_elec_ft = tot_heat_elec_ft = tot_cool_elec_ft = tot_non_hvac_elec_ft = 0
    tot_elec_credit_ft = tot_exp_claimed_ft = tot_exp_unclaimed_ft = 0
    tot_wood_ft = tot_water_ft = tot_sewage_ft = tot_hvac_total_ft = 0
    claimed_months_cnt = unclaimed_months_cnt = 0

    for b in buckets:
        b_start: date = b["start_date"]
        b_end: date = b["end_date"]
        eff_end_for_fixed = min(b_end, today)
        active_days = max(0, (eff_end_for_fixed - b_start).days + 1) if eff_end_for_fixed >= b_start else 0

        g_m3 = g_heat_m3 = 0.0
        e_in = e_house = e_heat = e_cool = e_mech = 0.0
        e_out = e_out_claimed = e_out_unclaimed = 0.0
        w_m3 = s_m3 = wd_q = wd_cost = 0.0
        used_ha = False
        used_manual = False

        cur = b_start
        while cur <= b_end:
            ds = cur.isoformat()
            mk = ds[:7]
            ha_d = ha_rows_by_day.get(ds)
            if ha_d:
                e_house += max(0.0, float(ha_d.get("house_consumed_kwh") or 0.0))
                ac_d = max(0.0, float(ha_d.get("ac_elec_kwh") or 0.0))
                dir_d = max(0.0, float(ha_d.get("direct_elec_kwh") or 0.0))
                cool_d = max(0.0, float(ha_d.get("cooling_elec_kwh") or 0.0))
                mech_d = max(0.0, float(ha_d.get("mech_elec_kwh") or 0.0))
                hvac_d = max(0.0, float(ha_d.get("hvac_elec_kwh") or 0.0))

                if "ac_elec_kwh" in r_cols:
                    day_heat_e = ac_d + dir_d
                else:
                    day_heat_e = max(0.0, hvac_d - cool_d - mech_d)

                day_mech_e = mech_d if mech_d > 0.0001 else max(0.0, hvac_d - day_heat_e - cool_d)

                e_heat += day_heat_e
                e_cool += cool_d
                e_mech += day_mech_e

            def _day_val(utype: str, ha_col: str) -> float:
                nonlocal used_ha, used_manual
                smode = _norm_source_mode(cfg.get(f"{utype}_source_mode"), "hybrid")
                hv = ha_d.get(ha_col, 0.0) if ha_d else 0.0
                mv = manual_days[utype].get(ds, 0.0)
                if smode == "manual":
                    if mv > 0:
                        used_manual = True
                    return mv
                if smode == "ha":
                    if hv > 0:
                        used_ha = True
                    return hv
                if ha_first[utype] and ds >= ha_first[utype]:
                    if hv > 0:
                        used_ha = True
                    return hv
                if mv > 0:
                    used_manual = True
                return mv

            if cfg["gas_enabled"]:
                day_g = _day_val("gas", "gas_consumed_m3")
                g_m3 += day_g
                if ha_d and ha_d.get("gas_heating_m3", 0.0) > 0.0001 and ha_d.get("gas_consumed_m3", 0.0) > 0.0001:
                    g_heat_m3 += min(day_g, float(ha_d["gas_heating_m3"]))
                else:
                    g_heat_m3 += max(0.0, day_g - gas_non_heat_per_day) if day_g > 0.0001 else 0.0

            if cfg["elec_enabled"]:
                e_in += _day_val("elec", ha_elec_col)

            if cfg["elec_enabled"] and cfg["elec_export_enabled"]:
                day_out = _day_val("elec_export", ha_export_col)
                e_out += day_out
                if pv_mode == "gross":
                    if claims_map.get(mk, False):
                        e_out_claimed += day_out
                    else:
                        e_out_unclaimed += day_out
                else:
                    e_out_claimed += day_out

            if cfg["water_enabled"]:
                w_m3 += _day_val("water", "water_consumed_m3")
            if cfg["sewage_enabled"]:
                if cfg["sewage_mode"] == "water_mirror":
                    s_m3 += _day_val("water", "water_consumed_m3")
                else:
                    s_m3 += _day_val("sewage", "sewage_consumed_m3")

            if cfg["wood_enabled"]:
                if ds in wood_by_day:
                    wq, wc = wood_by_day[ds]
                    wd_q += wq
                    wd_cost += wc
                    used_manual = True
                elif cfg["wood_source_mode"] == "ha" and ha_d and useful_kwh_per_q > 1.0:
                    hw_kwh = max(0.0, ha_d.get("heating_delivered_kwh", 0.0) - ha_d.get("gas_thermal_kwh", 0.0))
                    est_q = hw_kwh / useful_kwh_per_q
                    if est_q > 0.0001:
                        wd_q += est_q
                        wd_cost += est_q * wood_price_q
                        used_ha = True

            cur += timedelta(days=1)

        has_any_usage = (g_m3 + e_in + e_out + w_m3 + s_m3 + wd_q) > 0.0001

        gas_ft = int(round((g_m3 * gas_unit_ft) + (fixed_per_day["gas"] * active_days if has_any_usage or active_days > 0 else 0.0))) if (cfg["gas_enabled"] and active_days > 0) else 0
        gas_heat_ft = int(round(g_heat_m3 * gas_unit_ft)) if (cfg["gas_enabled"] and active_days > 0) else 0

        if cfg["elec_enabled"] and active_days > 0:
            if cfg["elec_export_enabled"] and pv_mode == "net":
                e_bill = max(0.0, e_in - e_out)
                e_cred_raw = max(0.0, e_out - e_in) * export_unit_ft
                b_exp_claimed_kwh = max(0.0, e_out - e_in)
                b_exp_unclaimed_kwh = 0.0
                b_exp_claimed_ft = int(round(e_cred_raw))
                b_exp_unclaimed_ft = 0
            else:
                e_bill = e_in
                b_exp_claimed_kwh = e_out_claimed if cfg["elec_export_enabled"] else 0.0
                b_exp_unclaimed_kwh = e_out_unclaimed if cfg["elec_export_enabled"] else 0.0
                e_cred_raw = b_exp_claimed_kwh * export_unit_ft
                b_exp_claimed_ft = int(round(b_exp_claimed_kwh * export_unit_ft))
                b_exp_unclaimed_ft = int(round(b_exp_unclaimed_kwh * export_unit_ft))

            e_gross = (e_bill * elec_unit_ft) + (fixed_per_day["elec"] * active_days)
            elec_gross_ft = int(round(e_gross))
            elec_cred_ft = int(round(e_cred_raw))
            elec_ft = int(round(max(0.0, e_gross - e_cred_raw)))
        else:
            elec_gross_ft = 0
            elec_ft = 0
            elec_cred_ft = 0
            b_exp_claimed_kwh = 0.0
            b_exp_unclaimed_kwh = 0.0
            b_exp_claimed_ft = 0
            b_exp_unclaimed_ft = 0

        water_ft = int(round((w_m3 * water_unit_ft) + (fixed_per_day["water"] * active_days))) if (cfg["water_enabled"] and active_days > 0) else 0
        sewage_ft = int(round((s_m3 * sewage_unit_ft) + (fixed_per_day["sewage"] * active_days))) if (cfg["sewage_enabled"] and active_days > 0) else 0
        wood_ft = int(round(wd_cost)) if cfg["wood_enabled"] else 0

        e_heat_eff = e_heat if cfg["elec_enabled"] else 0.0
        e_cool_eff = e_cool if cfg["elec_enabled"] else 0.0
        e_mech_eff = e_mech if cfg["elec_enabled"] else 0.0
        e_hvac_tot = e_heat_eff + e_cool_eff + e_mech_eff

        e_total = max(e_house, e_in) if cfg["elec_enabled"] else 0.0
        if e_hvac_tot > e_total and e_total <= 0.05:
            e_total = e_hvac_tot
        e_other = max(0.0, e_total - e_hvac_tot)
        e_heat_share = round(min(100.0, (e_heat_eff / e_total) * 100.0), 1) if e_total > 0.1 else 0.0
        e_cool_share = round(min(100.0, (e_cool_eff / e_total) * 100.0), 1) if e_total > 0.1 else 0.0

        # HVAC villamos költségek: teljes HVAC (fűtés + hűtés + gépészet) és külön az egyes részterületek
        if cfg["elec_enabled"] and elec_ft > 0 and e_total > 0.01:
            hvac_elec_ft = int(round(elec_ft * min(1.0, e_hvac_tot / e_total))) if e_hvac_tot > 0.001 else 0
            mech_elec_ft = int(round(elec_ft * min(1.0, e_mech_eff / e_total))) if e_mech_eff > 0.001 else 0
            heat_elec_ft = int(round(elec_ft * min(1.0, e_heat_eff / e_total))) if e_heat_eff > 0.001 else 0
            cool_elec_ft = int(round(elec_ft * min(1.0, e_cool_eff / e_total))) if e_cool_eff > 0.001 else 0
        else:
            hvac_elec_ft = 0
            mech_elec_ft = 0
            heat_elec_ft = 0
            cool_elec_ft = 0
        non_hvac_elec_ft = max(0, elec_ft - hvac_elec_ft)

        # Fűtés–Hűtés ára: HVAC áram + tűzifa + fűtési gáz
        hvac_total_ft = hvac_elec_ft + wood_ft + gas_heat_ft
        # Összesen: teljes rezsi
        bucket_total_ft = gas_ft + elec_ft + wood_ft + water_ft + sewage_ft

        b_month_key = b["key"] if gran == "monthly" else b_start.isoformat()[:7]
        if gran == "monthly":
            b_is_claimed = bool(claims_map.get(b_month_key, False)) if pv_mode == "gross" else True
            if cfg["elec_enabled"] and cfg["elec_export_enabled"] and e_out > 0.05 and pv_mode == "gross":
                if b_is_claimed:
                    claimed_months_cnt += 1
                else:
                    unclaimed_months_cnt += 1
        else:
            b_is_claimed = bool(b_exp_claimed_kwh > 0.001 and b_exp_unclaimed_kwh <= 0.001)

        if used_ha and used_manual:
            src_tag = translate("be.ec.tag.hybrid", lang)
        elif used_ha:
            src_tag = "HA"
        elif used_manual:
            src_tag = translate("be.ec.tag.manual", lang)
        else:
            src_tag = "—"

        series.append({
            "key": b["key"],
            "month_key": b_month_key,
            "label": b["label"],
            "start_date": b_start.isoformat(),
            "end_date": b_end.isoformat(),
            "gas_m3": round(g_m3, 2),
            "gas_heating_m3": round(g_heat_m3, 2),
            "gas_cost_ft": gas_ft,
            "gas_heating_cost_ft": gas_heat_ft,
            "elec_import_kwh": round(e_in, 1),
            "elec_house_kwh": round(e_house, 1),
            "elec_total_kwh": round(e_total, 1),
            "elec_heating_kwh": round(e_heat_eff, 1),
            "elec_cooling_kwh": round(e_cool_eff, 1),
            "elec_mech_kwh": round(e_mech_eff, 1),
            "elec_hvac_total_kwh": round(e_hvac_tot, 1),
            "elec_other_kwh": round(e_other, 1),
            "elec_heating_share_pct": e_heat_share,
            "elec_cooling_share_pct": e_cool_share,
            "elec_export_kwh": round(e_out, 1),
            "elec_export_claimed_kwh": round(b_exp_claimed_kwh, 1),
            "elec_export_unclaimed_kwh": round(b_exp_unclaimed_kwh, 1),
            "elec_export_claimed_ft": b_exp_claimed_ft,
            "elec_export_unclaimed_ft": b_exp_unclaimed_ft,
            "export_claimed": b_is_claimed,
            "elec_net_kwh": round(e_in - e_out, 1),
            "elec_gross_cost_ft": elec_gross_ft,
            "elec_cost_ft": elec_ft,
            "hvac_elec_cost_ft": hvac_elec_ft,
            "mech_elec_cost_ft": mech_elec_ft,
            "heating_elec_cost_ft": heat_elec_ft,
            "cooling_elec_cost_ft": cool_elec_ft,
            "non_hvac_elec_cost_ft": non_hvac_elec_ft,
            "elec_export_credit_ft": elec_cred_ft,
            "wood_q": round(wd_q, 2),
            "wood_cost_ft": wood_ft,
            "water_m3": round(w_m3, 2),
            "water_cost_ft": water_ft,
            "sewage_m3": round(s_m3, 2),
            "sewage_cost_ft": sewage_ft,
            "hvac_total_cost_ft": hvac_total_ft,
            "total_cost_ft": bucket_total_ft,
            "source_tag": src_tag,
        })

        tot_gas_m3 += g_m3
        tot_gas_heat_m3 += g_heat_m3
        tot_elec_in += e_in
        tot_elec_house += e_house
        tot_elec_total += e_total
        tot_elec_heat += e_heat_eff
        tot_elec_cool += e_cool_eff
        tot_elec_mech += e_mech_eff
        tot_elec_hvac += e_hvac_tot
        tot_elec_other += e_other
        tot_elec_out += e_out
        tot_exp_claimed_kwh += b_exp_claimed_kwh
        tot_exp_unclaimed_kwh += b_exp_unclaimed_kwh
        tot_wood_q += wd_q
        tot_water_m3 += w_m3
        tot_sewage_m3 += s_m3
        tot_gas_ft += gas_ft
        tot_gas_heat_ft += gas_heat_ft
        tot_elec_ft += elec_ft
        tot_elec_gross_ft += elec_gross_ft
        tot_hvac_elec_ft += hvac_elec_ft
        tot_mech_elec_ft += mech_elec_ft
        tot_heat_elec_ft += heat_elec_ft
        tot_cool_elec_ft += cool_elec_ft
        tot_non_hvac_elec_ft += non_hvac_elec_ft
        tot_elec_credit_ft += elec_cred_ft
        tot_exp_claimed_ft += b_exp_claimed_ft
        tot_exp_unclaimed_ft += b_exp_unclaimed_ft
        tot_wood_ft += wood_ft
        tot_water_ft += water_ft
        tot_sewage_ft += sewage_ft
        tot_hvac_total_ft += hvac_total_ft

    grand_total_ft = tot_gas_ft + tot_elec_ft + tot_wood_ft + tot_water_ft + tot_sewage_ft
    active_buckets = [x for x in series if x["total_cost_ft"] > 0 or x["source_tag"] != "—"]
    avg_bucket_ft = int(round(grand_total_ft / max(1, len(active_buckets)))) if active_buckets else 0
    peak_bucket = max(series, key=lambda x: x["total_cost_ft"]) if series else None

    if gran == "daily":
        step_d = max(1, len(buckets))
        prev_anchor = (win_start - timedelta(days=1)).isoformat()
        next_candidate = win_end + timedelta(days=step_d)
        next_anchor = min(today, next_candidate).isoformat()
        can_go_next = win_end < today
    elif gran == "weekly":
        prev_anchor = (win_start - timedelta(days=1)).isoformat()
        next_candidate = win_end + timedelta(weeks=12)
        next_anchor = min(today, next_candidate).isoformat()
        can_go_next = win_end < today
    elif gran == "monthly":
        prev_anchor = _shift_year_safe(anchor, -1).isoformat()
        next_candidate = _shift_year_safe(anchor, 1)
        next_anchor = min(today, next_candidate).isoformat()
        cur_bp_start = compute_billing_period(cfg["billing_period_start_month"], cfg["billing_period_start_day"], today)["start_date"]
        can_go_next = period["start_date"] < cur_bp_start
    else:
        prev_anchor = _shift_year_safe(anchor, -3).isoformat()
        next_anchor = min(today, _shift_year_safe(anchor, 3)).isoformat()
        can_go_next = win_end.year < today.year

    sep_k = " " if str(lang).lower().startswith("hu") else ","
    fmt_i = lambda n: f"{int(round(n)):,}".replace(",", sep_k)

    if is_custom_range:
        gran_label = translate("be.ec.gran.custom", lang, start=win_start_iso, end=win_end_iso)
    else:
        gran_labels = {
            "daily": translate("be.ec.gran.daily", lang, n=len(buckets)),
            "weekly": translate("be.ec.gran.weekly", lang),
            "monthly": translate("be.ec.gran.monthly", lang, bp=period["label"]),
            "yearly": translate("be.ec.gran.yearly", lang),
        }
        gran_label = gran_labels[gran]

    cost_shares = [
        (translate("ec.util.gas", lang), tot_gas_ft, cfg["gas_enabled"]),
        (translate("ec.util.elec", lang), tot_elec_ft, cfg["elec_enabled"]),
        (translate("ec.util.wood", lang), tot_wood_ft, cfg["wood_enabled"]),
        (translate("ec.util.water", lang), tot_water_ft, cfg["water_enabled"]),
        (translate("ec.util.sewage", lang), tot_sewage_ft, cfg["sewage_enabled"]),
    ]
    active_shares = [x for x in cost_shares if x[2] and x[1] > 0]
    top_util = max(active_shares, key=lambda x: x[1]) if active_shares else None

    paragraphs: List[str] = []
    highlights: List[str] = []

    if grand_total_ft > 0:
        paragraphs.append(
            translate(
                "be.ec.nar.total",
                lang,
                start=win_start_iso,
                end=win_end_iso,
                gran=gran_label.lower(),
                tot=fmt_i(grand_total_ft),
                hvac=fmt_i(tot_hvac_total_ft),
                avg=fmt_i(avg_bucket_ft),
            )
        )
        if top_util:
            share_pct = round((top_util[1] / grand_total_ft) * 100.0, 1)
            paragraphs.append(
                translate("be.ec.nar.top_util", lang, name=top_util[0], cost=fmt_i(top_util[1]), pct=f"{share_pct:.1f}")
            )
            highlights.append(translate("be.ec.nar.hl_top", lang, name=top_util[0], pct=f"{share_pct:.1f}"))
        if peak_bucket and peak_bucket["total_cost_ft"] > 0:
            paragraphs.append(
                translate("be.ec.nar.peak", lang, label=peak_bucket["label"], cost=fmt_i(peak_bucket["total_cost_ft"]))
            )
            highlights.append(
                translate("be.ec.nar.hl_peak", lang, label=peak_bucket["label"], cost=fmt_i(peak_bucket["total_cost_ft"]))
            )
    else:
        paragraphs.append(translate("be.ec.nar.empty", lang, start=win_start_iso, end=win_end_iso))

    tot_elec_heat_share = round(min(100.0, (tot_elec_heat / tot_elec_total) * 100.0), 1) if tot_elec_total > 0.1 else 0.0
    tot_elec_cool_share = round(min(100.0, (tot_elec_cool / tot_elec_total) * 100.0), 1) if tot_elec_total > 0.1 else 0.0
    if cfg["elec_enabled"] and (tot_elec_heat > 0.1 or tot_elec_cool > 0.1):
        paragraphs.append(
            translate(
                "be.ec.nar.elec_hvac",
                lang,
                tot=f"{tot_elec_total:.1f}",
                heat=f"{tot_elec_heat:.1f}",
                hpct=f"{tot_elec_heat_share:.1f}",
                cool=f"{tot_elec_cool:.1f}",
                cpct=f"{tot_elec_cool_share:.1f}",
                mech=f"{tot_elec_mech:.1f}",
                mechFt=fmt_i(tot_mech_elec_ft),
                other=f"{tot_elec_other:.1f}",
                hvacFt=fmt_i(tot_hvac_elec_ft),
            )
        )
        highlights.append(translate("be.ec.nar.hl_eheat", lang, kwh=f"{tot_elec_heat:.1f}", pct=f"{tot_elec_heat_share:.1f}"))
        if tot_elec_cool > 0.1:
            highlights.append(translate("be.ec.nar.hl_ecool", lang, kwh=f"{tot_elec_cool:.1f}", pct=f"{tot_elec_cool_share:.1f}"))

    if cfg["elec_enabled"] and cfg["elec_export_enabled"] and tot_elec_out > 0.1:
        if pv_mode == "gross":
            paragraphs.append(
                translate(
                    "be.ec.nar.pv_gross",
                    lang,
                    imp=f"{tot_elec_in:.1f}",
                    exp=f"{tot_elec_out:.1f}",
                    ck=f"{tot_exp_claimed_kwh:.1f}",
                    cf=fmt_i(tot_exp_claimed_ft),
                    uk=f"{tot_exp_unclaimed_kwh:.1f}",
                    uf=fmt_i(tot_exp_unclaimed_ft),
                )
            )
            highlights.append(translate("be.ec.nar.hl_pv_cl", lang, kwh=f"{tot_exp_claimed_kwh:.1f}", ft=fmt_i(tot_exp_claimed_ft)))
            if tot_exp_unclaimed_kwh > 0.1:
                highlights.append(translate("be.ec.nar.hl_pv_uncl", lang, kwh=f"{tot_exp_unclaimed_kwh:.1f}", ft=fmt_i(tot_exp_unclaimed_ft)))
        else:
            paragraphs.append(
                translate(
                    "be.ec.nar.pv_net",
                    lang,
                    imp=f"{tot_elec_in:.1f}",
                    exp=f"{tot_elec_out:.1f}",
                    net=f"{tot_elec_in - tot_elec_out:+.1f}",
                    cred=fmt_i(tot_elec_credit_ft),
                )
            )
            highlights.append(translate("be.ec.nar.hl_pv_net", lang, kwh=f"{tot_elec_out:.1f}", cred=fmt_i(tot_elec_credit_ft)))

    if cfg["gas_enabled"] and summary["gas"]["tier_active"]:
        g_sum = summary["gas"]
        highlights.append(
            translate("be.ec.nar.hl_gas_q", lang, pct=f"{g_sum['quota_used_pct']:.1f}", used=f"{g_sum['total_m3']:.1f}", lim=f"{g_sum['limit_m3']:.0f}")
        )
    if cfg["elec_enabled"] and summary["elec"]["tier_active"]:
        e_sum = summary["elec"]
        highlights.append(
            translate("be.ec.nar.hl_elec_q", lang, pct=f"{e_sum['quota_used_pct']:.1f}", used=f"{e_sum['billable_kwh']:.0f}", lim=f"{e_sum['limit_kwh']:.0f}")
        )
    if cfg["sewage_enabled"]:
        sew_mode_txt = translate("pdf.ec.sew_sep", lang) if cfg["sewage_mode"] == "separate_meter" else translate("pdf.ec.sew_mir", lang)
        highlights.append(translate("be.ec.nar.hl_sew", lang, mode=sew_mode_txt, m3=f"{tot_sewage_m3:.1f}", ft=fmt_i(tot_sewage_ft)))

    return {
        "status": "ok",
        "granularity": gran,
        "granularity_label": gran_label,
        "window_start": win_start_iso,
        "window_end": win_end_iso,
        "window_label": f"{win_start_iso} → {win_end_iso}",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "billing_period": period,
        "navigation": {
            "anchor_date": anchor.isoformat(),
            "prev_anchor": prev_anchor,
            "next_anchor": next_anchor,
            "can_go_next": bool(can_go_next),
            "is_custom_range": is_custom_range,
        },
        "settings_snapshot": {
            "gas_enabled": bool(cfg["gas_enabled"]),
            "elec_enabled": bool(cfg["elec_enabled"]),
            "elec_export_enabled": bool(cfg["elec_export_enabled"]),
            "elec_pv_billing_mode": pv_mode,
            "elec_export_price_ft_per_kwh": export_unit_ft,
            "wood_enabled": bool(cfg["wood_enabled"]),
            "water_enabled": bool(cfg["water_enabled"]),
            "sewage_enabled": bool(cfg["sewage_enabled"]),
            "sewage_mode": cfg["sewage_mode"],
            "tiered_pricing_enabled": bool(cfg["tiered_pricing_enabled"]),
        },
        "export_claims_summary": {
            "pv_billing_mode": pv_mode,
            "export_enabled": bool(cfg["elec_enabled"] and cfg["elec_export_enabled"]),
            "export_price_ft_per_kwh": export_unit_ft,
            "claimed_kwh": round(tot_exp_claimed_kwh, 1),
            "claimed_ft": int(tot_exp_claimed_ft),
            "unclaimed_kwh": round(tot_exp_unclaimed_kwh, 1),
            "unclaimed_ft": int(tot_exp_unclaimed_ft),
            "total_export_kwh": round(tot_elec_out, 1),
            "total_potential_ft": int(tot_exp_claimed_ft + tot_exp_unclaimed_ft),
            "claimed_months_count": int(claimed_months_cnt),
            "unclaimed_months_count": int(unclaimed_months_cnt),
            "claims_map": claims_map,
        },
        "totals": {
            "gas_m3": round(tot_gas_m3, 2),
            "gas_heating_m3": round(tot_gas_heat_m3, 2),
            "gas_cost_ft": int(tot_gas_ft),
            "gas_heating_cost_ft": int(tot_gas_heat_ft),
            "elec_import_kwh": round(tot_elec_in, 1),
            "elec_house_kwh": round(tot_elec_house, 1),
            "elec_total_kwh": round(tot_elec_total, 1),
            "elec_heating_kwh": round(tot_elec_heat, 1),
            "elec_cooling_kwh": round(tot_elec_cool, 1),
            "elec_mech_kwh": round(tot_elec_mech, 1),
            "elec_hvac_total_kwh": round(tot_elec_hvac, 1),
            "elec_other_kwh": round(tot_elec_other, 1),
            "elec_heating_share_pct": tot_elec_heat_share,
            "elec_cooling_share_pct": tot_elec_cool_share,
            "elec_export_kwh": round(tot_elec_out, 1),
            "elec_export_claimed_kwh": round(tot_exp_claimed_kwh, 1),
            "elec_export_unclaimed_kwh": round(tot_exp_unclaimed_kwh, 1),
            "elec_export_claimed_ft": int(tot_exp_claimed_ft),
            "elec_export_unclaimed_ft": int(tot_exp_unclaimed_ft),
            "elec_net_kwh": round(tot_elec_in - tot_elec_out, 1),
            "elec_gross_cost_ft": int(tot_elec_gross_ft),
            "elec_cost_ft": int(tot_elec_ft),
            "hvac_elec_cost_ft": int(tot_hvac_elec_ft),
            "mech_elec_cost_ft": int(tot_mech_elec_ft),
            "heating_elec_cost_ft": int(tot_heat_elec_ft),
            "cooling_elec_cost_ft": int(tot_cool_elec_ft),
            "non_hvac_elec_cost_ft": int(tot_non_hvac_elec_ft),
            "elec_export_credit_ft": int(tot_elec_credit_ft),
            "wood_q": round(tot_wood_q, 2),
            "wood_cost_ft": int(tot_wood_ft),
            "water_m3": round(tot_water_m3, 2),
            "water_cost_ft": int(tot_water_ft),
            "sewage_m3": round(tot_sewage_m3, 2),
            "sewage_cost_ft": int(tot_sewage_ft),
            "hvac_total_cost_ft": int(tot_hvac_total_ft),
            "grand_total_ft": int(grand_total_ft),
            "avg_per_bucket_ft": int(avg_bucket_ft),
            "buckets_count": len(series),
            "active_buckets_count": len(active_buckets),
        },
        "series": series,
        "narrative": {
            "headline": paragraphs[0] if paragraphs else "",
            "paragraphs": paragraphs,
            "highlights": highlights,
        },
        "period_summary": {
            "gas": summary["gas"],
            "elec": summary["elec"],
            "wood": summary["wood"],
            "water": summary["water"],
            "sewage": summary["sewage"],
        },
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
        prev = load_energy_cost_settings(conn)
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        basis = payload.gas_calorific_basis.strip().lower()
        if basis not in ("lhv", "hhv"):
            basis = "lhv"
        mj_m3 = max(15.0, min(60.0, float(payload.gas_mj_per_m3)))
        cal_kwh = max(4.0, min(20.0, float(payload.gas_calorific_kwh_per_m3)))
        max_eff = 100.0 if basis == "hhv" else 110.0
        gas_eff = max(35.0, min(max_eff, float(payload.gas_boiler_eff_pct)))

        pre_unit = payload.gas_pre_used_unit.strip().lower()
        if pre_unit not in ("m3", "mj"):
            pre_unit = "m3"

        pv_mode = (payload.elec_pv_billing_mode or prev["elec_pv_billing_mode"]).strip().lower()
        if pv_mode not in VALID_PV_BILLING_MODES:
            pv_mode = "gross"

        sewage_mode = (payload.sewage_mode or prev["sewage_mode"]).strip().lower()
        if sewage_mode not in VALID_SEWAGE_MODES:
            sewage_mode = "water_mirror"

        sewage_price = (
            float(payload.sewage_price_ft_per_m3)
            if payload.sewage_price_ft_per_m3 is not None
            else (
                float(payload.sewer_price_ft_per_m3)
                if payload.sewer_price_ft_per_m3 is not None
                else float(prev["sewage_price_ft_per_m3"])
            )
        )
        sewage_price = max(0.0, sewage_price)

        def _opt_str(v: Optional[str], fallback: str) -> str:
            return v.strip() if v is not None else fallback

        def _opt_day(v: Optional[int], fallback: int) -> int:
            return max(1, min(28, int(v))) if v is not None else max(1, min(28, int(fallback)))

        def _opt_bool(v: Optional[bool], fallback: bool) -> int:
            return 1 if (bool(v) if v is not None else bool(fallback)) else 0

        def _opt_float(v: Optional[float], fallback: float) -> float:
            return max(0.0, float(v)) if v is not None else max(0.0, float(fallback))

        wood_mode = str(payload.wood_source_mode or "manual").strip().lower()
        if wood_mode not in ("manual", "auto", "ha", "hybrid"):
            wood_mode = "manual"

        conn.execute(
            """
            UPDATE energy_cost_settings SET
                billing_period_start_month = ?,
                billing_period_start_day = ?,
                tiered_pricing_enabled = ?,
                gas_enabled = ?,
                gas_source_mode = ?,
                gas_entity_id = ?,
                gas_dictation_day = ?,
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
                elec_entity_id = ?,
                elec_dictation_day = ?,
                elec_pv_billing_mode = ?,
                elec_tier_enabled = ?,
                elec_tier1_limit_kwh = ?,
                elec_price_tier1_ft_per_kwh = ?,
                elec_price_tier2_ft_per_kwh = ?,
                elec_fixed_fee_ft_per_month = ?,
                elec_h_tariff_enabled = ?,
                elec_h_tariff_ft_per_kwh = ?,
                elec_pre_used_kwh = ?,
                elec_export_enabled = ?,
                elec_export_source_mode = ?,
                elec_export_entity_id = ?,
                elec_export_price_ft_per_kwh = ?,
                elec_export_pre_used_kwh = ?,
                elec_export_dictation_day = ?,
                wood_enabled = ?,
                wood_source_mode = ?,
                wood_price_ft_per_q = ?,
                wood_lhv_kwh_per_kg = ?,
                wood_boiler_eff_pct = ?,
                wood_kg_per_m3 = ?,
                wood_pre_used_q = ?,
                water_enabled = ?,
                water_source_mode = ?,
                water_entity_id = ?,
                water_dictation_day = ?,
                water_price_ft_per_m3 = ?,
                sewer_price_ft_per_m3 = ?,
                water_fixed_fee_ft_per_month = ?,
                water_pre_used_m3 = ?,
                sewage_enabled = ?,
                sewage_mode = ?,
                sewage_source_mode = ?,
                sewage_entity_id = ?,
                sewage_price_ft_per_m3 = ?,
                sewage_fixed_fee_ft_per_month = ?,
                sewage_pre_used_m3 = ?,
                sewage_dictation_day = ?,
                updated_at = ?
            WHERE id = 1
            """,
            (
                max(1, min(12, int(payload.billing_period_start_month))),
                max(1, min(31, int(payload.billing_period_start_day))),
                1 if payload.tiered_pricing_enabled else 0,
                1 if payload.gas_enabled else 0,
                _norm_source_mode(payload.gas_source_mode, "hybrid"),
                _opt_str(payload.gas_entity_id, prev["gas_entity_id"]),
                _opt_day(payload.gas_dictation_day, prev["gas_dictation_day"]),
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
                _norm_source_mode(payload.elec_source_mode, "hybrid"),
                _opt_str(payload.elec_entity_id, prev["elec_entity_id"]),
                _opt_day(payload.elec_dictation_day, prev["elec_dictation_day"]),
                pv_mode,
                1 if payload.elec_tier_enabled else 0,
                max(0.0, float(payload.elec_tier1_limit_kwh)),
                max(0.0, float(payload.elec_price_tier1_ft_per_kwh)),
                max(0.0, float(payload.elec_price_tier2_ft_per_kwh)),
                max(0.0, float(payload.elec_fixed_fee_ft_per_month)),
                1 if payload.elec_h_tariff_enabled else 0,
                max(0.0, float(payload.elec_h_tariff_ft_per_kwh)),
                max(0.0, float(payload.elec_pre_used_kwh)),
                _opt_bool(payload.elec_export_enabled, prev["elec_export_enabled"]),
                _norm_source_mode(payload.elec_export_source_mode, prev["elec_export_source_mode"]),
                _opt_str(payload.elec_export_entity_id, prev["elec_export_entity_id"]),
                _opt_float(payload.elec_export_price_ft_per_kwh, prev["elec_export_price_ft_per_kwh"]),
                _opt_float(payload.elec_export_pre_used_kwh, prev["elec_export_pre_used_kwh"]),
                _opt_day(payload.elec_export_dictation_day, prev["elec_export_dictation_day"]),
                1 if payload.wood_enabled else 0,
                wood_mode,
                max(0.0, float(payload.wood_price_ft_per_q)),
                max(1.5, float(payload.wood_lhv_kwh_per_kg)),
                max(35.0, min(98.0, float(payload.wood_boiler_eff_pct))),
                max(300.0, min(1200.0, float(payload.wood_kg_per_m3))),
                max(0.0, float(payload.wood_pre_used_q)),
                1 if payload.water_enabled else 0,
                _norm_source_mode(payload.water_source_mode, "hybrid"),
                _opt_str(payload.water_entity_id, prev["water_entity_id"]),
                _opt_day(payload.water_dictation_day, prev["water_dictation_day"]),
                max(0.0, float(payload.water_price_ft_per_m3)),
                sewage_price,
                max(0.0, float(payload.water_fixed_fee_ft_per_month)),
                max(0.0, float(payload.water_pre_used_m3)),
                _opt_bool(payload.sewage_enabled, prev["sewage_enabled"]),
                sewage_mode,
                _norm_source_mode(payload.sewage_source_mode, prev["sewage_source_mode"]),
                _opt_str(payload.sewage_entity_id, prev["sewage_entity_id"]),
                sewage_price,
                _opt_float(payload.sewage_fixed_fee_ft_per_month, prev["sewage_fixed_fee_ft_per_month"]),
                _opt_float(payload.sewage_pre_used_m3, prev["sewage_pre_used_m3"]),
                _opt_day(payload.sewage_dictation_day, prev["sewage_dictation_day"]),
                now_str,
            ),
        )
        new_cfg = load_energy_cost_settings(conn)
        sync_energy_costs_to_roi_settings(conn, new_cfg)
        conn.commit()
        _HEADER_RATING_CACHE["ts"] = 0.0
        return {"status": "ok", "settings": new_cfg}
    finally:
        conn.close()


@router.get("/energy-costs/dictation-alerts")
def get_dictation_alerts() -> Dict[str, Any]:
    lang = get_current_lang()
    conn = get_db()
    try:
        return compute_dictation_alerts(conn, lang=lang)
    finally:
        conn.close()


@router.get("/energy-costs/meter-config")
def get_meter_config(request: Request) -> Dict[str, Any]:
    lang = get_request_lang(request)
    conn = get_db()
    try:
        cfg = load_energy_cost_settings(conn)
        alerts = compute_dictation_alerts(conn, cfg=cfg, lang=lang)
        available = _list_available_ha_meter_entities(conn)
        return {
            "status": "ok",
            "settings": cfg,
            "meters_status": alerts["meters_status"],
            "due_items": alerts["due_items"],
            "due_count": alerts["due_count"],
            "available_ha_entities": available,
        }
    finally:
        conn.close()


@router.post("/energy-costs/meter-config")
def save_meter_config(payload: MeterConfigPayload, request: Request) -> Dict[str, Any]:
    lang = get_request_lang(request)
    conn = get_db()
    try:
        ensure_energy_cost_tables(conn)
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        pv_mode = payload.elec_pv_billing_mode.strip().lower()
        if pv_mode not in VALID_PV_BILLING_MODES:
            pv_mode = "gross"
        sewage_mode = payload.sewage_mode.strip().lower()
        if sewage_mode not in VALID_SEWAGE_MODES:
            sewage_mode = "water_mirror"

        conn.execute(
            """
            UPDATE energy_cost_settings SET
                gas_enabled = ?,
                gas_source_mode = ?,
                gas_entity_id = ?,
                gas_dictation_day = ?,
                elec_enabled = ?,
                elec_source_mode = ?,
                elec_entity_id = ?,
                elec_dictation_day = ?,
                elec_pv_billing_mode = ?,
                elec_export_enabled = ?,
                elec_export_source_mode = ?,
                elec_export_entity_id = ?,
                elec_export_dictation_day = ?,
                water_enabled = ?,
                water_source_mode = ?,
                water_entity_id = ?,
                water_dictation_day = ?,
                sewage_enabled = ?,
                sewage_mode = ?,
                sewage_source_mode = ?,
                sewage_entity_id = ?,
                sewage_dictation_day = ?,
                updated_at = ?
            WHERE id = 1
            """,
            (
                1 if payload.gas_enabled else 0,
                _norm_source_mode(payload.gas_source_mode, "hybrid"),
                (payload.gas_entity_id or "").strip(),
                max(1, min(28, int(payload.gas_dictation_day))),
                1 if payload.elec_enabled else 0,
                _norm_source_mode(payload.elec_source_mode, "hybrid"),
                (payload.elec_entity_id or "").strip(),
                max(1, min(28, int(payload.elec_dictation_day))),
                pv_mode,
                1 if payload.elec_export_enabled else 0,
                _norm_source_mode(payload.elec_export_source_mode, "hybrid"),
                (payload.elec_export_entity_id or "").strip(),
                max(1, min(28, int(payload.elec_export_dictation_day))),
                1 if payload.water_enabled else 0,
                _norm_source_mode(payload.water_source_mode, "hybrid"),
                (payload.water_entity_id or "").strip(),
                max(1, min(28, int(payload.water_dictation_day))),
                1 if payload.sewage_enabled else 0,
                sewage_mode,
                _norm_source_mode(payload.sewage_source_mode, "hybrid"),
                (payload.sewage_entity_id or "").strip(),
                max(1, min(28, int(payload.sewage_dictation_day))),
                now_str,
            ),
        )
        new_cfg = load_energy_cost_settings(conn)
        sync_energy_costs_to_roi_settings(conn, new_cfg)
        conn.commit()
        _HEADER_RATING_CACHE["ts"] = 0.0
        alerts = compute_dictation_alerts(conn, cfg=new_cfg, lang=lang)
        return {
            "status": "ok",
            "settings": new_cfg,
            "alerts": alerts,
        }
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
def add_meter_reading(payload: MeterReadingCreatePayload, request: Request) -> Dict[str, Any]:
    lang = get_request_lang(request)
    utype = (payload.utility_type or "").strip().lower()
    if utype not in VALID_UTILITY_TYPES:
        raise HTTPException(status_code=400, detail=translate("be.ec.err.util_type", lang))
    if payload.reading_value < 0:
        raise HTTPException(status_code=400, detail=translate("be.ec.err.neg_val", lang))

    date_iso, ts_epoch = _parse_date_to_epoch(payload.reading_date, lang=lang)
    default_unit = UTILITY_META[utype]["unit"]
    unit = (payload.unit or default_unit).strip()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    conn = get_db()
    try:
        ensure_energy_cost_tables(conn)
        exp_claimed_flag = 1 if (utype == "elec_export" and payload.export_claimed) else 0
        cur = conn.execute(
            """
            INSERT INTO utility_meter_readings (
                utility_type, reading_date, ts_epoch, reading_value,
                unit, source, is_meter_reset, note, created_at, export_claimed
            ) VALUES (?, ?, ?, ?, ?, 'manual', ?, ?, ?, ?)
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
                exp_claimed_flag,
            ),
        )
        if utype == "elec_export" and exp_claimed_flag:
            set_monthly_export_claim(conn, date_iso[:7], True, note=(payload.note or "").strip(), lang=lang)
        else:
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
def add_wood_log(payload: WoodLogCreatePayload, request: Request) -> Dict[str, Any]:
    lang = get_request_lang(request)
    if payload.amount <= 0:
        raise HTTPException(status_code=400, detail=translate("be.ec.err.pos_wood", lang))
    unit = (payload.unit or "q").strip().lower()
    if unit not in VALID_WOOD_UNITS:
        unit = "q"

    date_iso, ts_epoch = _parse_date_to_epoch(payload.log_date, lang=lang)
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


@router.get("/energy-costs/report")
def get_energy_costs_report(
    request: Request,
    granularity: str = Query("monthly"),
    anchor_date: Optional[str] = Query(None),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    days: Optional[int] = Query(None),
) -> Dict[str, Any]:
    return build_energy_costs_report(
        granularity=granularity,
        anchor_date_str=anchor_date,
        start_date_str=start_date,
        end_date_str=end_date,
        days=days,
        lang=get_request_lang(request),
    )


@router.get("/energy-costs/export-claims")
def get_export_claims() -> Dict[str, Any]:
    conn = get_db()
    try:
        return {"status": "ok", "claims": load_monthly_export_claims(conn)}
    finally:
        conn.close()


@router.post("/energy-costs/export-claims")
def save_export_claim(payload: MonthlyExportClaimPayload, request: Request) -> Dict[str, Any]:
    lang = get_request_lang(request)
    conn = get_db()
    try:
        res = set_monthly_export_claim(conn, payload.month_key, payload.claimed, payload.note, lang=lang)
        return {"status": "ok", "claim": res, "claims": load_monthly_export_claims(conn)}
    finally:
        conn.close()


@router.get("/energy-costs/sync/backups")
def get_sync_backups(limit: int = Query(10)) -> Dict[str, Any]:
    conn = get_db()
    try:
        return {"status": "ok", "backups": list_sync_backups(conn, limit=limit)}
    finally:
        conn.close()


@router.post("/energy-costs/sync/ha-lts")
def run_ha_lts_sync(payload: HaLtsSyncPayload) -> Dict[str, Any]:
    try:
        res = sync_from_ha_lts(
            days_back=payload.days_back,
            mode=payload.mode,
            start_date_str=payload.start_date,
            end_date_str=payload.end_date,
            utilities=payload.utilities,
        )
        _HEADER_RATING_CACHE["ts"] = 0.0
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@router.post("/energy-costs/sync/restore")
def run_sync_restore(payload: SyncRestorePayload) -> Dict[str, Any]:
    conn = get_db()
    try:
        res = restore_sync_backup(conn, backup_id=payload.backup_id)
        _HEADER_RATING_CACHE["ts"] = 0.0
        res["backups"] = list_sync_backups(conn, limit=10)
        return res
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    finally:
        conn.close()


@router.get("/energy-costs/anomalies")
def get_daily_anomalies(
    limit: int = Query(100),
    multiplier: float = Query(4.0),
) -> Dict[str, Any]:
    conn = get_db()
    try:
        return detect_daily_anomalies(conn, limit=limit, multiplier=multiplier)
    finally:
        conn.close()


@router.post("/energy-costs/anomalies/approve")
def post_approve_anomaly(payload: AnomalyApprovePayload) -> Dict[str, Any]:
    conn = get_db()
    try:
        res = approve_anomaly(
            conn,
            date_str=payload.date_str,
            col=payload.col,
            value=payload.value,
            note=payload.note,
        )
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    finally:
        conn.close()


@router.post("/energy-costs/anomalies/unapprove")
def post_unapprove_anomaly(payload: AnomalyApprovePayload) -> Dict[str, Any]:
    conn = get_db()
    try:
        return unapprove_anomaly(conn, date_str=payload.date_str, col=payload.col)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    finally:
        conn.close()


@router.get("/energy-costs/daily-record")
def fetch_daily_record(date_str: str = Query(...)) -> Dict[str, Any]:
    conn = get_db()
    try:
        return get_daily_record(conn, date_str)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    finally:
        conn.close()


@router.post("/energy-costs/daily-record")
def save_daily_record(payload: DailyRecordUpdatePayload) -> Dict[str, Any]:
    conn = get_db()
    try:
        res = update_daily_record(conn, payload.date_str, payload.values, make_backup=True)
        _HEADER_RATING_CACHE["ts"] = 0.0
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    finally:
        conn.close()


@router.post("/energy-costs/daily-record/sync-ha")
def sync_single_daily_record_ha(payload: SingleDaySyncPayload) -> Dict[str, Any]:
    try:
        sync_res = sync_single_day_from_ha_lts(payload.date_str)
        _HEADER_RATING_CACHE["ts"] = 0.0
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))

    conn = get_db()
    try:
        rec = get_daily_record(conn, payload.date_str)
        rec["sync"] = sync_res
        return rec
    finally:
        conn.close()




def _compute_current_month_usage(
    conn: sqlite3.Connection,
    cfg: Dict[str, Any],
    ref_date: Optional[date] = None,
    lang: str = "hu",
) -> Dict[str, Any]:
    """
    Kiszámítja az aktuális naptári hónap (1. napjától máig) energiafelhasználását
    kizárólag a bekapcsolt/monitorozott közművekre, hibrid (HA + kézi) logikával, duplaszámolás nélkül.
    """
    ensure_telemetry_tables(conn)
    today = ref_date or date.today()
    m_start_dt = date(today.year, today.month, 1)
    m_start = m_start_dt.isoformat()
    m_end = today.isoformat()

    ha_m = _query_ha_period_totals(conn, m_start, m_end)

    # Fűtési áram (ac + direct vagy hvac) az aktuális hónapra
    r_cols = {c[1] for c in conn.execute("PRAGMA table_info(daily_energy_rollup)").fetchall()}
    ac_expr = "COALESCE(SUM(ac_elec_kwh), 0.0)" if "ac_elec_kwh" in r_cols else "0.0"
    dir_expr = "COALESCE(SUM(direct_elec_kwh), 0.0)" if "direct_elec_kwh" in r_cols else "0.0"
    hvac_expr = "COALESCE(SUM(hvac_elec_kwh), 0.0)" if "hvac_elec_kwh" in r_cols else "0.0"
    h_row = conn.execute(
        f"SELECT {ac_expr} AS ac_k, {dir_expr} AS dir_k, {hvac_expr} AS hvac_k FROM daily_energy_rollup WHERE date_str >= ? AND date_str <= ?",
        (m_start, m_end),
    ).fetchone()
    if h_row:
        ac_dir_k = float(h_row["ac_k"] or 0.0) + float(h_row["dir_k"] or 0.0)
        elec_heat_kwh = ac_dir_k if ac_dir_k > 0.001 else float(h_row["hvac_k"] or 0.0)
    else:
        elec_heat_kwh = 0.0

    def _hybrid_month(utype: str, ha_val: float, ha_col: str) -> float:
        sm = _norm_source_mode(cfg.get(f"{utype}_source_mode"), "hybrid")
        if sm == "ha":
            return max(0.0, float(ha_val or 0.0))
        if sm == "manual":
            md = _distribute_manual_readings_to_days(conn, utype, m_start_dt, today, cutoff_date=None)
            return max(0.0, sum(md.values()))
        # hybrid: ha a hónapban van HA mérés, akkor csak a HA indulása előtti kézi napokat adjuk hozzá
        first_ha = _find_ha_first_date(conn, ha_col, m_start, m_end)
        md = _distribute_manual_readings_to_days(conn, utype, m_start_dt, today, cutoff_date=first_ha)
        return max(0.0, float(ha_val or 0.0) + sum(md.values()))

    use_elec_meter = ha_m["elec_meter_kwh"] > 0.01
    elec_ha_col = "elec_meter_kwh" if use_elec_meter else "grid_import_kwh"
    elec_ha_val = ha_m["elec_meter_kwh"] if use_elec_meter else ha_m["grid_import_kwh"]

    use_exp_meter = ha_m["elec_export_meter_kwh"] > 0.01
    exp_ha_col = "elec_export_meter_kwh" if use_exp_meter else "grid_export_kwh"
    exp_ha_val = ha_m["elec_export_meter_kwh"] if use_exp_meter else ha_m["grid_export_kwh"]

    gas_m3 = _hybrid_month("gas", ha_m["gas_m3"], "gas_consumed_m3") if cfg["gas_enabled"] else 0.0
    elec_import_kwh = _hybrid_month("elec", elec_ha_val, elec_ha_col) if cfg["elec_enabled"] else 0.0
    elec_house_kwh = max(0.0, float(ha_m["house_consumed_kwh"] or 0.0)) if cfg["elec_enabled"] else 0.0
    elec_total_kwh = max(elec_house_kwh, elec_import_kwh) if cfg["elec_enabled"] else 0.0
    elec_export_kwh = (
        _hybrid_month("elec_export", exp_ha_val, exp_ha_col)
        if (cfg["elec_enabled"] and cfg["elec_export_enabled"])
        else 0.0
    )
    water_m3 = _hybrid_month("water", ha_m["water_m3"], "water_consumed_m3") if cfg["water_enabled"] else 0.0
    if cfg["sewage_enabled"]:
        if cfg["sewage_mode"] == "water_mirror":
            sewage_m3 = _hybrid_month("water", ha_m["water_m3"], "water_consumed_m3")
        else:
            sewage_m3 = _hybrid_month("sewage", ha_m["sewage_m3"], "sewage_consumed_m3")
    else:
        sewage_m3 = 0.0

    wood_q = 0.0
    if cfg["wood_enabled"]:
        w_row = conn.execute(
            "SELECT COALESCE(SUM(equivalent_kg), 0.0) AS kg FROM wood_consumption_logs WHERE log_date >= ? AND log_date <= ?",
            (m_start, m_end),
        ).fetchone()
        wood_q = float((w_row["kg"] or 0.0) / 100.0) if w_row else 0.0
        if wood_q <= 0.001 and cfg["wood_source_mode"] in ("ha", "auto", "hybrid"):
            wood_lhv = max(1.5, float(cfg.get("wood_lhv_kwh_per_kg") or 4.0))
            wood_eff = max(0.35, float(cfg.get("wood_boiler_eff_pct") or 75.0) / 100.0)
            ukwh_q = 100.0 * wood_lhv * wood_eff
            ha_wh = max(0.0, float(ha_m["heating_delivered_kwh"] or 0.0) - float(ha_m["gas_thermal_kwh"] or 0.0))
            if ukwh_q > 1.0 and ha_wh > 0.1:
                wood_q = ha_wh / ukwh_q

    # Csak a bekapcsolt/monitorozott közművek kerülnek a fejléc listába
    items: List[Dict[str, Any]] = []
    if cfg["elec_enabled"]:
        items.append({
            "key": "elec",
            "icon": "⚡",
            "label": translate("be.ec.hdr.elec", lang),
            "value": round(elec_total_kwh, 1),
            "unit": "kWh",
            "import_kwh": round(elec_import_kwh, 1),
            "heating_kwh": round(elec_heat_kwh, 1),
            "export_kwh": round(elec_export_kwh, 1) if cfg["elec_export_enabled"] else None,
        })
    if cfg["gas_enabled"]:
        items.append({
            "key": "gas",
            "icon": "🔥",
            "label": translate("be.ec.hdr.gas", lang),
            "value": round(gas_m3, 1),
            "unit": "m³",
        })
    if cfg["wood_enabled"]:
        items.append({
            "key": "wood",
            "icon": "🪵",
            "label": translate("be.ec.hdr.wood", lang),
            "value": round(wood_q, 1),
            "unit": "q",
        })
    if cfg["water_enabled"]:
        items.append({
            "key": "water",
            "icon": "💧",
            "label": translate("be.ec.hdr.water", lang),
            "value": round(water_m3, 1),
            "unit": "m³",
        })
    if cfg["sewage_enabled"]:
        items.append({
            "key": "sewage",
            "icon": "🚰",
            "label": translate("be.ec.hdr.sewage", lang),
            "value": round(sewage_m3, 1),
            "unit": "m³",
        })

    return {
        "month_key": m_start[:7],
        "start_date": m_start,
        "end_date": m_end,
        "gas_enabled": bool(cfg["gas_enabled"]),
        "gas_m3": round(gas_m3, 2),
        "elec_enabled": bool(cfg["elec_enabled"]),
        "elec_kwh": round(elec_total_kwh, 1),
        "elec_import_kwh": round(elec_import_kwh, 1),
        "elec_house_kwh": round(elec_house_kwh, 1),
        "elec_heating_kwh": round(elec_heat_kwh, 1),
        "elec_export_enabled": bool(cfg["elec_enabled"] and cfg["elec_export_enabled"]),
        "elec_export_kwh": round(elec_export_kwh, 1),
        "wood_enabled": bool(cfg["wood_enabled"]),
        "wood_q": round(wood_q, 2),
        "water_enabled": bool(cfg["water_enabled"]),
        "water_m3": round(water_m3, 2),
        "sewage_enabled": bool(cfg["sewage_enabled"]),
        "sewage_mode": cfg["sewage_mode"],
        "sewage_m3": round(sewage_m3, 2),
        "items": items,
    }


def _get_cached_energy_rating(ttl_sec: float = 60.0, lang: str = "hu") -> Optional[Dict[str, Any]]:
    """Könnyű, 60 másodperces gyorsítótárazott energetikai besorolás lekérés a fejléchez."""
    now = time.monotonic()
    if (
        _HEADER_RATING_CACHE["data"] is not None
        and _HEADER_RATING_CACHE.get("lang") == lang
        and (now - float(_HEADER_RATING_CACHE["ts"])) < ttl_sec
    ):
        return _HEADER_RATING_CACHE["data"]

    try:
        from web_ui.dashboard.analysis_routes import get_building_energy_analysis

        an = get_building_energy_analysis(recalc=False, lang=lang)
        rat = (an or {}).get("rating") or {}
        ov = rat.get("overall") or {}
        env = rat.get("envelope_only") or {}
        if ov.get("code"):
            res = {
                "code": str(ov.get("code")),
                "color": str(ov.get("color") or "#10b981"),
                "label": str(ov.get("label") or ""),
                "specific_primary_kwh_m2y": rat.get("specific_primary_kwh_m2y"),
                "envelope_code": str(env.get("code") or ""),
            }
            _HEADER_RATING_CACHE["ts"] = now
            _HEADER_RATING_CACHE["lang"] = lang
            _HEADER_RATING_CACHE["data"] = res
            return res
    except Exception:
        pass
    return _HEADER_RATING_CACHE["data"]


@router.get("/energy-costs/header-status")
def get_header_status() -> Dict[str, Any]:
    """
    A felső fejlécsáv adatai egyetlen gyors hívásban:
    - Épület energetikai besorolása (A+++..I)
    - Aktuális havi teljes energiafelhasználás (csak a bekapcsolt/monitorozott közművekre)
    - Aktuális havi diktálási figyelmeztetések
    """
    lang = get_current_lang()
    conn = get_db()
    try:
        cfg = load_energy_cost_settings(conn)
        current_month = _compute_current_month_usage(conn, cfg, lang=lang)
        dictation = compute_dictation_alerts(conn, cfg=cfg, lang=lang)
    finally:
        conn.close()

    rating = _get_cached_energy_rating(lang=lang)
    return {
        "status": "ok",
        "rating": rating,
        "current_month": current_month,
        "dictation": dictation,
    }


@router.get("/energy-costs/summary")
def get_energy_costs_summary(lang: Optional[str] = None) -> Dict[str, Any]:
    """
    Összesíti az aktuális elszámolási időszak gáz-, villany (bejövő + kimenő PV)-,
    tűzifa-, víz- és szennyvízköltségeit, hibrid mérőállásait és kedvezményes kereteit.
    """
    lang = lang or get_current_lang()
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
        ha_live = _live_ha_meter_info(cfg=cfg)
        dictation = compute_dictation_alerts(conn, cfg=cfg, lang=lang)
        available_entities = _list_available_ha_meter_entities(conn)

        # 1. Földgáz hibrid számítás
        gas_hyb = compute_hybrid_meter_consumption(
            conn=conn,
            utility_type="gas",
            source_mode=cfg["gas_source_mode"],
            period_start_iso=period["start_date"],
            period_end_iso=period["end_date"],
            ha_period_val=ha_totals["gas_m3"],
            ha_rollup_col="gas_consumed_m3",
            has_ha_entity=bool(ha_live["gas_entities"]),
            ha_label=translate("be.ec.ha_lbl.gas", lang),
            lang=lang,
        )

        # 2. Villamos energia bejövő hibrid számítás
        use_elec_meter_col = (ha_totals["elec_meter_kwh"] > 0.01) or bool(ha_live["elec_entities"])
        ha_elec_val = ha_totals["elec_meter_kwh"] if use_elec_meter_col else ha_totals["grid_import_kwh"]
        ha_elec_col = "elec_meter_kwh" if use_elec_meter_col else "grid_import_kwh"
        ha_elec_lbl = translate("be.ec.ha_lbl.elec_meter", lang) if use_elec_meter_col else translate("be.ec.ha_lbl.grid_import", lang)
        elec_hyb = compute_hybrid_meter_consumption(
            conn=conn,
            utility_type="elec",
            source_mode=cfg["elec_source_mode"],
            period_start_iso=period["start_date"],
            period_end_iso=period["end_date"],
            ha_period_val=ha_elec_val,
            ha_rollup_col=ha_elec_col,
            has_ha_entity=bool(ha_live["elec_entities"] or ha_live["grid_entities"]),
            ha_label=ha_elec_lbl,
            lang=lang,
        )

        # 2b. Villamos energia kimenő (napelem visszatáplálás) hibrid számítás
        use_exp_meter_col = (ha_totals["elec_export_meter_kwh"] > 0.01) or bool(ha_live["elec_export_entities"])
        ha_exp_val = ha_totals["elec_export_meter_kwh"] if use_exp_meter_col else ha_totals["grid_export_kwh"]
        ha_exp_col = "elec_export_meter_kwh" if use_exp_meter_col else "grid_export_kwh"
        ha_exp_lbl = translate("be.ec.ha_lbl.export_meter", lang) if use_exp_meter_col else translate("be.ec.ha_lbl.grid_export", lang)
        elec_exp_hyb = compute_hybrid_meter_consumption(
            conn=conn,
            utility_type="elec_export",
            source_mode=cfg["elec_export_source_mode"],
            period_start_iso=period["start_date"],
            period_end_iso=period["end_date"],
            ha_period_val=ha_exp_val,
            ha_rollup_col=ha_exp_col,
            has_ha_entity=bool(ha_live["elec_export_entities"] or ha_live["grid_entities"]),
            ha_label=ha_exp_lbl,
            lang=lang,
        )

        # 4. Víz hibrid számítás
        water_hyb = compute_hybrid_meter_consumption(
            conn=conn,
            utility_type="water",
            source_mode=cfg["water_source_mode"],
            period_start_iso=period["start_date"],
            period_end_iso=period["end_date"],
            ha_period_val=ha_totals["water_m3"],
            ha_rollup_col="water_consumed_m3",
            has_ha_entity=bool(ha_live["water_entities"]),
            ha_label=translate("be.ec.ha_lbl.water", lang),
            lang=lang,
        )

        # 5. Szennyvíz hibrid számítás (külön mérő esetén)
        sewage_hyb = compute_hybrid_meter_consumption(
            conn=conn,
            utility_type="sewage",
            source_mode=cfg["sewage_source_mode"],
            period_start_iso=period["start_date"],
            period_end_iso=period["end_date"],
            ha_period_val=ha_totals["sewage_m3"],
            ha_rollup_col="sewage_consumed_m3",
            has_ha_entity=bool(ha_live["sewage_entities"]),
            ha_label=translate("be.ec.ha_lbl.sewage", lang),
            lang=lang,
        )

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
                "SELECT * FROM utility_meter_readings ORDER BY reading_date DESC, ts_epoch DESC, id DESC LIMIT 100"
            ).fetchall()
        ]
        all_wood_logs = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM wood_consumption_logs ORDER BY log_date DESC, ts_epoch DESC, id DESC LIMIT 80"
            ).fetchall()
        ]
        claims_map = load_monthly_export_claims(conn)
        period_claimed_export_kwh = _compute_period_claimed_export_kwh(
            conn=conn,
            cfg=cfg,
            period_start_iso=period["start_date"],
            period_end_iso=period["end_date"],
            ha_export_col=ha_exp_col,
            claims_map=claims_map,
        )
        sync_backups = list_sync_backups(conn, limit=10)
    finally:
        conn.close()

    # 1. Földgáz összegzés
    gas_summary = compute_tiered_gas_breakdown(
        measured_m3=gas_hyb["measured_total"],
        cfg=cfg,
        elapsed_days=period["elapsed_days"],
        total_days=period["total_days"],
        months_elapsed=period["months_elapsed"],
    )
    gas_summary["enabled"] = bool(cfg["gas_enabled"])
    gas_summary["source_mode"] = cfg["gas_source_mode"]
    gas_summary["entity_id"] = cfg["gas_entity_id"]
    gas_summary["dictation_day"] = cfg["gas_dictation_day"]
    gas_summary["active_source"] = gas_hyb["active_source"]
    gas_summary["manual_part_m3"] = gas_hyb["manual_part"]
    gas_summary["ha_part_m3"] = gas_hyb["ha_part"]
    gas_summary["ha_first_date"] = gas_hyb["ha_first_date"]
    gas_summary["ha_entities"] = ha_live["gas_entities"]
    gas_summary["ha_live_m3"] = ha_live["gas_live_m3"]
    gas_summary["ha_period_m3"] = ha_totals["gas_m3"]
    gas_summary["manual"] = gas_hyb["manual"]

    # 2. Villamos energia (bejövő + kimenő PV) összegzés
    elec_summary = compute_tiered_elec_breakdown(
        measured_kwh=elec_hyb["measured_total"],
        cfg=cfg,
        elapsed_days=period["elapsed_days"],
        total_days=period["total_days"],
        months_elapsed=period["months_elapsed"],
        export_measured_kwh=elec_exp_hyb["measured_total"] if cfg["elec_export_enabled"] else 0.0,
        export_claimed_kwh=period_claimed_export_kwh,
        lang=lang,
    )
    elec_summary["enabled"] = bool(cfg["elec_enabled"])
    elec_summary["source_mode"] = cfg["elec_source_mode"]
    elec_summary["entity_id"] = cfg["elec_entity_id"]
    elec_summary["dictation_day"] = cfg["elec_dictation_day"]
    elec_summary["active_source"] = elec_hyb["active_source"]
    elec_summary["manual_part_kwh"] = elec_hyb["manual_part"]
    elec_summary["ha_part_kwh"] = elec_hyb["ha_part"]
    elec_summary["ha_first_date"] = elec_hyb["ha_first_date"]
    elec_summary["ha_entities"] = ha_live["elec_entities"] or ha_live["grid_entities"]
    elec_summary["ha_live_kwh"] = ha_live["elec_live_kwh"]
    elec_summary["ha_period_kwh"] = round(ha_elec_val, 2)
    elec_summary["manual"] = elec_hyb["manual"]

    elec_summary["export"] = {
        "enabled": bool(cfg["elec_export_enabled"]),
        "source_mode": cfg["elec_export_source_mode"],
        "entity_id": cfg["elec_export_entity_id"],
        "dictation_day": cfg["elec_export_dictation_day"],
        "active_source": elec_exp_hyb["active_source"],
        "pre_used_kwh": round(float(cfg["elec_export_pre_used_kwh"] or 0.0), 2),
        "manual_part_kwh": elec_exp_hyb["manual_part"],
        "ha_part_kwh": elec_exp_hyb["ha_part"],
        "measured_kwh": elec_exp_hyb["measured_total"],
        "total_kwh": elec_summary["export_total_kwh"],
        "ha_first_date": elec_exp_hyb["ha_first_date"],
        "ha_entities": ha_live["elec_export_entities"],
        "ha_live_kwh": ha_live["elec_export_live_kwh"],
        "ha_period_kwh": round(ha_exp_val, 2),
        "manual": elec_exp_hyb["manual"],
    }

    # 3. Tűzifa / Biomassza összesítés
    wood_lhv = max(1.5, float(cfg["wood_lhv_kwh_per_kg"] or 4.0))
    wood_eff = max(0.35, float(cfg["wood_boiler_eff_pct"] or 75.0) / 100.0)
    wood_price_q = max(0.0, float(cfg["wood_price_ft_per_q"] or 5500.0))
    useful_kwh_per_q = 100.0 * wood_lhv * wood_eff

    manual_wood_kg = sum(float(w.get("equivalent_kg") or 0.0) for w in wood_rows)
    manual_wood_q = manual_wood_kg / 100.0
    manual_wood_cost = sum(float(w.get("cost_ft") or 0.0) for w in wood_rows)

    ha_wood_heat_kwh = max(0.0, ha_totals["heating_delivered_kwh"] - ha_totals["gas_thermal_kwh"])
    ha_est_wood_q = (ha_wood_heat_kwh / useful_kwh_per_q) if useful_kwh_per_q > 1.0 else 0.0

    wood_mode = cfg["wood_source_mode"]
    if wood_mode == "ha":
        wood_meas_q = ha_est_wood_q
        wood_meas_cost = wood_meas_q * wood_price_q
        wood_active_source = translate("be.ec.wood.ha_est", lang)
    elif wood_mode in ("auto", "hybrid"):
        if manual_wood_q > 0.01:
            wood_meas_q = manual_wood_q
            wood_meas_cost = manual_wood_cost
            wood_active_source = translate("be.ec.wood.manual_log", lang)
        elif ha_est_wood_q > 0.01:
            wood_meas_q = ha_est_wood_q
            wood_meas_cost = wood_meas_q * wood_price_q
            wood_active_source = translate("be.ec.wood.ha_est", lang)
        else:
            wood_meas_q = 0.0
            wood_meas_cost = 0.0
            wood_active_source = translate("be.ec.wood.none", lang)
    else:
        wood_meas_q = manual_wood_q
        wood_meas_cost = manual_wood_cost
        wood_active_source = translate("be.ec.wood.manual_log", lang)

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

    # 4. Víz összesítés (csak a tiszta vízdíj; a szennyvíz önálló közműben számolódik)
    water_pre_m3 = max(0.0, float(cfg["water_pre_used_m3"] or 0.0))
    water_meas_m3 = water_hyb["measured_total"]
    water_tot_m3 = water_pre_m3 + water_meas_m3
    water_unit_ft = max(0.0, float(cfg["water_price_ft_per_m3"] or 0.0))
    water_fixed_ft = max(0.0, float(cfg["water_fixed_fee_ft_per_month"] or 0.0)) * period["months_elapsed"]
    water_tot_cost = (water_tot_m3 * water_unit_ft) + water_fixed_ft

    water_summary = {
        "enabled": bool(cfg["water_enabled"]),
        "source_mode": cfg["water_source_mode"],
        "entity_id": cfg["water_entity_id"],
        "dictation_day": cfg["water_dictation_day"],
        "active_source": water_hyb["active_source"],
        "pre_used_m3": round(water_pre_m3, 2),
        "manual_part_m3": water_hyb["manual_part"],
        "ha_part_m3": water_hyb["ha_part"],
        "measured_m3": round(water_meas_m3, 2),
        "total_m3": round(water_tot_m3, 2),
        "ha_first_date": water_hyb["ha_first_date"],
        "water_price_ft_per_m3": water_unit_ft,
        "sewer_price_ft_per_m3": float(cfg["sewage_price_ft_per_m3"]),
        "combined_price_ft_per_m3": round(water_unit_ft, 1),
        "fixed_fee_ft": int(round(water_fixed_ft)),
        "total_cost_ft": int(round(water_tot_cost)),
        "ha_entities": ha_live["water_entities"],
        "ha_live_m3": ha_live["water_live_m3"],
        "ha_period_m3": ha_totals["water_m3"],
        "manual": water_hyb["manual"],
    }

    # 5. Önálló Szennyvíz összesítés (vízóra alapján vagy külön mérővel, pl. saját kút esetén)
    sewage_mode = cfg["sewage_mode"]
    sewage_unit_ft = max(0.0, float(cfg["sewage_price_ft_per_m3"] or 0.0))
    sewage_fixed_ft = max(0.0, float(cfg["sewage_fixed_fee_ft_per_month"] or 0.0)) * period["months_elapsed"]

    if sewage_mode == "water_mirror":
        sewage_pre_m3 = water_pre_m3
        sewage_meas_m3 = water_meas_m3
        sewage_tot_m3 = water_tot_m3
        sewage_manual_part = water_hyb["manual_part"]
        sewage_ha_part = water_hyb["ha_part"]
        sewage_active_source = (
            translate("be.ec.sew.mirror", lang)
            if cfg["water_enabled"]
            else translate("be.ec.sew.mirror_warn", lang)
        )
        sewage_manual_info = water_hyb["manual"]
        sewage_live_m3 = ha_live["water_live_m3"]
        sewage_ha_entities = ha_live["water_entities"]
        sewage_ha_first = water_hyb["ha_first_date"]
    else:
        sewage_pre_m3 = max(0.0, float(cfg["sewage_pre_used_m3"] or 0.0))
        sewage_meas_m3 = sewage_hyb["measured_total"]
        sewage_tot_m3 = sewage_pre_m3 + sewage_meas_m3
        sewage_manual_part = sewage_hyb["manual_part"]
        sewage_ha_part = sewage_hyb["ha_part"]
        sewage_active_source = sewage_hyb["active_source"]
        sewage_manual_info = sewage_hyb["manual"]
        sewage_live_m3 = ha_live["sewage_live_m3"]
        sewage_ha_entities = ha_live["sewage_entities"]
        sewage_ha_first = sewage_hyb["ha_first_date"]

    sewage_tot_cost = (sewage_tot_m3 * sewage_unit_ft) + sewage_fixed_ft

    sewage_summary = {
        "enabled": bool(cfg["sewage_enabled"]),
        "mode": sewage_mode,
        "mode_label": translate("be.ec.sew.mirror", lang) if sewage_mode == "water_mirror" else translate("be.ec.sew.separate", lang),
        "source_mode": cfg["sewage_source_mode"],
        "entity_id": cfg["sewage_entity_id"],
        "dictation_day": cfg["sewage_dictation_day"],
        "active_source": sewage_active_source,
        "pre_used_m3": round(sewage_pre_m3, 2),
        "manual_part_m3": round(sewage_manual_part, 2),
        "ha_part_m3": round(sewage_ha_part, 2),
        "measured_m3": round(sewage_meas_m3, 2),
        "total_m3": round(sewage_tot_m3, 2),
        "ha_first_date": sewage_ha_first,
        "price_ft_per_m3": sewage_unit_ft,
        "fixed_fee_ft": int(round(sewage_fixed_ft)),
        "total_cost_ft": int(round(sewage_tot_cost)),
        "ha_entities": sewage_ha_entities,
        "ha_live_m3": sewage_live_m3,
        "ha_period_m3": ha_totals["sewage_m3"],
        "manual": sewage_manual_info,
    }

    # Összesített rezsi (csak a bekapcsolt közművekkel)
    grand_total_ft = (
        (gas_summary["total_cost_ft"] if gas_summary["enabled"] else 0)
        + (elec_summary["total_cost_ft"] if elec_summary["enabled"] else 0)
        + (wood_summary["total_cost_ft"] if wood_summary["enabled"] else 0)
        + (water_summary["total_cost_ft"] if water_summary["enabled"] else 0)
        + (sewage_summary["total_cost_ft"] if sewage_summary["enabled"] else 0)
    )
    monthly_avg_ft = int(round(grand_total_ft / max(0.25, period["months_elapsed"]))) if grand_total_ft > 0 else 0

    _conn_cm = get_db()
    try:
        current_month_usage = _compute_current_month_usage(_conn_cm, cfg, lang=lang)
    finally:
        _conn_cm.close()

    return {
        "status": "ok",
        "period": period,
        "current_month": current_month_usage,
        "settings": cfg,
        "totals": {
            "grand_total_ft": int(grand_total_ft),
            "monthly_avg_ft": monthly_avg_ft,
            "gas_cost_ft": gas_summary["total_cost_ft"] if gas_summary["enabled"] else 0,
            "elec_cost_ft": elec_summary["total_cost_ft"] if elec_summary["enabled"] else 0,
            "elec_export_credit_ft": elec_summary["export_credit_ft"] if (elec_summary["enabled"] and elec_summary["export_enabled"]) else 0,
            "wood_cost_ft": wood_summary["total_cost_ft"] if wood_summary["enabled"] else 0,
            "water_cost_ft": water_summary["total_cost_ft"] if water_summary["enabled"] else 0,
            "sewage_cost_ft": sewage_summary["total_cost_ft"] if sewage_summary["enabled"] else 0,
        },
        "gas": gas_summary,
        "elec": elec_summary,
        "wood": wood_summary,
        "water": water_summary,
        "sewage": sewage_summary,
        "ha_live": ha_live,
        "dictation": dictation,
        "available_ha_entities": available_entities,
        "export_claims": claims_map,
        "sync_backups": sync_backups,
        "readings": all_readings,
        "wood_logs": all_wood_logs,
    }
