import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Request
from pydantic import BaseModel

from core_engine.ha_processor import (
    compute_gas_useful_heat_kwh,
    compute_meter_delta,
    load_gas_heating_params,
)
from core_engine.param_calibrator import get_db
from web_ui.dashboard.common import safe_float
from web_ui.dashboard.energy_costs_routes import (
    compute_annual_gas_heating_cost,
    ensure_energy_cost_tables,
    load_energy_cost_settings,
)
from web_ui.i18n import get_request_lang, translate

router = APIRouter()

DEFAULT_ROI_SETTINGS: Dict[str, Any] = {
    "mix_mode": "auto",                    # "auto" (telemetria) vagy "manual"
    "wood_share_pct": 75.0,
    "gas_share_pct": 0.0,                  # gázkazán / földgáz fűtési arány [%]
    "direct_elec_share_pct": 5.0,          # direkt (SCOP=1) elektromos fűtőeszközök aránya [%]
    "pv_billing_mode": "gross",            # "gross" (bruttó) vagy "net" (szaldó)
    "pv_winter_heating_share_pct": 18.0,   # éves PV termelés hány %-a hasznosul télen fűtésre
    "wood_price_ft_per_q": 5500.0,         # Ft / mázsa (100 kg légszáraz keményfa)
    "wood_lhv_kwh_per_kg": 4.0,            # fűtőérték [kWh/kg]
    "boiler_eff_pct": 75.0,                # vegyeskazán + puffer + elosztás szezonális hatásfoka [%]
    "elec_price_ft_per_kwh": 70.1,         # villamos energia ára [Ft/kWh]
    "ac_seasonal_cop": 3.2,                # klíma / hőszivattyú téli szezonális SCOP
    "pv_feedin_ft_per_kwh": 5.0,           # bruttó visszatáplálási ár [Ft/kWh]
    "wood_primary_factor": 0.60,           # biomassza primer energia tényező
    "elec_primary_factor": 2.50,           # villamos energia primer energia tényező
    "gas_primary_factor": 1.00,            # földgáz primer energia tényező
    "gas_mj_per_m3": 34.0,                 # földgáz fűtőérték / átváltás [MJ/m³]
    "gas_calorific_basis": "lhv",          # "lhv" (alsó Hu) vagy "hhv" (felső Hs)
    "gas_calorific_kwh_per_m3": 9.44,      # fűtőérték [kWh/m³] az adott alapon
    "gas_boiler_eff_pct": 92.0,            # gázkazán hatásfoka [%] ugyanarra az alapra
    "gas_non_heating_m3_per_day": 0.0,     # nem fűtési gáz (HMV + főzés) [m³/nap]
    "gas_tier_enabled": True,              # magyar sávos kedvezményes gázár aktív-e
    "gas_tier1_limit_mj": 63645.0,         # éves kedvezményes gázkeret [MJ]
    "gas_family_children": 0,              # nagycsaládos kedvezmény gyermekszám
    "gas_price_tier1_ft_per_m3": 102.0,    # kedvezményes / alap gázár [Ft/m³]
    "gas_price_tier2_ft_per_m3": 747.0,    # keret feletti (piaci) gázár [Ft/m³]
}

DEFAULT_INVESTMENT_CATALOG: List[Dict[str, str]] = [
    {"rec_key": "facade", "category": "Épületburok • Homlokzat", "label": "Külső falazat hőszigetelése"},
    {"rec_key": "roof", "category": "Épületburok • Zárófödém", "label": "Zárófödém szigetelésének kiegészítése"},
    {"rec_key": "floor_plinth", "category": "Épületburok • Padló & Lábazat", "label": "Padló- és lábazati hőszigetelés"},
    {"rec_key": "windows", "category": "Nyílászárók • Helyiség diagnosztika", "label": "Gyengébb nyílászárók javítása / cseréje"},
    {"rec_key": "windows_share", "category": "Nyílászárók • Összfelület", "label": "Nyílászárók átfogó korszerűsítése"},
    {"rec_key": "ventilation", "category": "Szellőztetés & Légzárás", "label": "Hővisszanyerős szellőztetés / légzárás"},
    {"rec_key": "buffer_insulation", "category": "Gépészet • Puffertartály", "label": "Puffertartály és csőcsonkok utószigetelése"},
    {"rec_key": "pump_tuning", "category": "Gépészet • Puffer Vezérlés", "label": "Pufferszivattyú vezérlés / termosztát hangolás"},
    {"rec_key": "manifold_balance", "category": "Gépészet • Hidraulika", "label": "Osztó-gyűjtő hidraulikai beszabályozás"},
    {"rec_key": "pv_ac_synergy", "category": "PV + Klíma Szinergia", "label": "PV-alapú klíma előfűtési automatizálás"},
]

_ROI_EXTRA_COLUMNS = [
    ("mix_mode", "TEXT DEFAULT 'auto'"),
    ("gas_share_pct", "REAL DEFAULT 0.0"),
    ("direct_elec_share_pct", "REAL DEFAULT 5.0"),
    ("gas_primary_factor", "REAL DEFAULT 1.00"),
    ("gas_mj_per_m3", "REAL DEFAULT 34.0"),
    ("gas_calorific_basis", "TEXT DEFAULT 'lhv'"),
    ("gas_calorific_kwh_per_m3", "REAL DEFAULT 9.44"),
    ("gas_boiler_eff_pct", "REAL DEFAULT 92.0"),
    ("gas_non_heating_m3_per_day", "REAL DEFAULT 0.0"),
    ("gas_tier_enabled", "INTEGER DEFAULT 1"),
    ("gas_tier1_limit_mj", "REAL DEFAULT 63645.0"),
    ("gas_family_children", "INTEGER DEFAULT 0"),
    ("gas_price_tier1_ft_per_m3", "REAL DEFAULT 102.0"),
    ("gas_price_tier2_ft_per_m3", "REAL DEFAULT 747.0"),
]


class RoiSettingsPayload(BaseModel):
    mix_mode: str = "auto"
    wood_share_pct: float = 75.0
    gas_share_pct: float = 0.0
    direct_elec_share_pct: float = 5.0
    pv_billing_mode: str = "gross"
    pv_winter_heating_share_pct: float = 18.0
    wood_price_ft_per_q: float = 5500.0
    wood_lhv_kwh_per_kg: float = 4.0
    boiler_eff_pct: float = 75.0
    elec_price_ft_per_kwh: float = 70.1
    ac_seasonal_cop: float = 3.2
    pv_feedin_ft_per_kwh: float = 5.0
    wood_primary_factor: float = 0.60
    elec_primary_factor: float = 2.50
    gas_primary_factor: float = 1.00
    gas_mj_per_m3: float = 34.0
    gas_calorific_basis: str = "lhv"
    gas_calorific_kwh_per_m3: float = 9.44
    gas_boiler_eff_pct: float = 92.0
    gas_non_heating_m3_per_day: float = 0.0
    gas_tier_enabled: bool = True
    gas_tier1_limit_mj: float = 63645.0
    gas_family_children: int = 0
    gas_price_tier1_ft_per_m3: float = 102.0
    gas_price_tier2_ft_per_m3: float = 747.0


class RoiInvestmentItem(BaseModel):
    rec_key: str
    label: str = ""
    material_cost_ft: float = 0.0
    labor_cost_ft: float = 0.0
    subsidy_ft: float = 0.0
    note: str = ""


class RoiInvestmentBulkPayload(BaseModel):
    items: List[RoiInvestmentItem]


def classify_heat_generators(generators: Optional[List[Dict[str, Any]]]) -> Dict[str, Any]:
    """
    Hőtermelők típusának meghatározása ELSŐDLEGESEN a category mező alapján (nem a név alapján).
    Név-alapú tartalék csak üres category esetén fut, és ott sem sorolja a gázkazánt a fához.
    """
    has_wood = False
    has_gas = False
    has_ac = False
    has_direct_elec = False
    has_electric_boiler = False
    has_central_heat_pump = False
    central_water_types: List[str] = []

    for g in (generators or []):
        cat = str(g.get("category") or g.get("generator_type") or "").strip().lower()
        scope = str(g.get("scope") or "").strip().lower()

        if cat:
            if cat in ("wood_boiler", "pellet_boiler", "biomass_boiler", "fireplace"):
                has_wood = True
                if cat != "fireplace" and "wood" not in central_water_types:
                    central_water_types.append("wood")
            elif cat == "gas_boiler":
                has_gas = True
                if "gas" not in central_water_types:
                    central_water_types.append("gas")
            elif cat == "electric_boiler":
                has_direct_elec = True
                has_electric_boiler = True
                if "electric_boiler" not in central_water_types:
                    central_water_types.append("electric_boiler")
            elif cat in ("electric_convector", "infrared_panel", "electric_fan", "electric_heater", "electric_fan_heater"):
                has_direct_elec = True
            elif cat == "heat_pump":
                has_ac = True
                if scope == "central":
                    has_central_heat_pump = True
                    if "heat_pump" not in central_water_types:
                        central_water_types.append("heat_pump")
            elif cat in ("ac", "air_conditioner"):
                has_ac = True
            continue

        # Tartalék név-alapú felismerés kizárólag akkor, ha a category üres
        blob = " ".join(str(g.get(k) or "") for k in ("sub_type", "type", "name")).lower()
        if any(k in blob for k in ("gázkazán", "gazkazan", "gáz", "gaz", "condens", "kondenzációs", "kondenzacios", "cirkó", "cirko")):
            has_gas = True
            if "gas" not in central_water_types:
                central_water_types.append("gas")
        elif any(k in blob for k in ("elektromos kazán", "villanykazán", "villanykazan", "fűtőpatron", "futopatron")):
            has_direct_elec = True
            has_electric_boiler = True
            if "electric_boiler" not in central_water_types:
                central_water_types.append("electric_boiler")
        elif any(k in blob for k in ("konvektor", "convector", "infra", "hősugárzó", "hosugarzo", "befúj", "befuj", "resistive")):
            has_direct_elec = True
        elif any(k in blob for k in ("klíma", "klima", "hőszivattyú", "hoszivattyu", "heat_pump")):
            has_ac = True
            if scope == "central" and "heat_pump" not in central_water_types:
                has_central_heat_pump = True
                central_water_types.append("heat_pump")
        elif any(k in blob for k in ("tűzifa", "tuzifa", "fatüzel", "fatuzel", "vegyes", "pellet", "biomass", "kandalló", "kandallo", "kályha", "kalyha")):
            has_wood = True
            if not any(k in blob for k in ("kandalló", "kandallo", "kályha", "kalyha")) and "wood" not in central_water_types:
                central_water_types.append("wood")

    return {
        "has_wood": has_wood,
        "has_gas": has_gas,
        "has_ac": has_ac,
        "has_direct_elec": has_direct_elec,
        "has_electric_boiler": has_electric_boiler,
        "has_central_heat_pump": has_central_heat_pump,
        "central_water_types": central_water_types,
    }


def ensure_roi_tables(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS roi_settings (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            mix_mode TEXT DEFAULT 'auto',
            wood_share_pct REAL DEFAULT 75.0,
            gas_share_pct REAL DEFAULT 0.0,
            direct_elec_share_pct REAL DEFAULT 5.0,
            pv_billing_mode TEXT DEFAULT 'gross',
            pv_winter_heating_share_pct REAL DEFAULT 18.0,
            wood_price_ft_per_q REAL DEFAULT 5500.0,
            wood_lhv_kwh_per_kg REAL DEFAULT 4.0,
            boiler_eff_pct REAL DEFAULT 75.0,
            elec_price_ft_per_kwh REAL DEFAULT 70.1,
            ac_seasonal_cop REAL DEFAULT 3.2,
            pv_feedin_ft_per_kwh REAL DEFAULT 5.0,
            wood_primary_factor REAL DEFAULT 0.60,
            elec_primary_factor REAL DEFAULT 2.50,
            gas_primary_factor REAL DEFAULT 1.00,
            gas_mj_per_m3 REAL DEFAULT 34.0,
            gas_calorific_basis TEXT DEFAULT 'lhv',
            gas_calorific_kwh_per_m3 REAL DEFAULT 9.44,
            gas_boiler_eff_pct REAL DEFAULT 92.0,
            gas_non_heating_m3_per_day REAL DEFAULT 0.0,
            gas_tier_enabled INTEGER DEFAULT 1,
            gas_tier1_limit_mj REAL DEFAULT 63645.0,
            gas_family_children INTEGER DEFAULT 0,
            gas_price_tier1_ft_per_m3 REAL DEFAULT 102.0,
            gas_price_tier2_ft_per_m3 REAL DEFAULT 747.0,
            updated_at TEXT DEFAULT ''
        )
    """)
    conn.execute("INSERT OR IGNORE INTO roi_settings (id) VALUES (1)")

    cols = {r[1] for r in conn.execute("PRAGMA table_info(roi_settings)").fetchall()}
    for col_name, col_def in _ROI_EXTRA_COLUMNS:
        if col_name not in cols:
            conn.execute(f"ALTER TABLE roi_settings ADD COLUMN {col_name} {col_def}")

    conn.execute("""
        CREATE TABLE IF NOT EXISTS roi_investments (
            rec_key TEXT PRIMARY KEY,
            label TEXT DEFAULT '',
            material_cost_ft REAL DEFAULT 0.0,
            labor_cost_ft REAL DEFAULT 0.0,
            subsidy_ft REAL DEFAULT 0.0,
            note TEXT DEFAULT '',
            updated_at TEXT DEFAULT ''
        )
    """)
    conn.commit()


def load_roi_settings(conn: sqlite3.Connection) -> Dict[str, Any]:
    ensure_roi_tables(conn)
    row = conn.execute("SELECT * FROM roi_settings WHERE id = 1").fetchone()
    out = dict(DEFAULT_ROI_SETTINGS)
    if row:
        rd = dict(row)
        for k, default_v in DEFAULT_ROI_SETTINGS.items():
            if k == "pv_billing_mode":
                mode = str(rd.get(k) or default_v).strip().lower()
                out[k] = mode if mode in ("gross", "net") else "gross"
            elif k == "mix_mode":
                mm = str(rd.get(k) or default_v).strip().lower()
                out[k] = mm if mm in ("auto", "manual") else "auto"
            elif k == "gas_calorific_basis":
                b = str(rd.get(k) or default_v).strip().lower()
                out[k] = b if b in ("lhv", "hhv") else "lhv"
            elif k == "gas_tier_enabled":
                raw_b = rd.get(k)
                out[k] = bool(int(raw_b)) if raw_b is not None else bool(default_v)
            elif k == "gas_family_children":
                raw_i = rd.get(k)
                try:
                    out[k] = max(0, int(raw_i)) if raw_i is not None else int(default_v)
                except (TypeError, ValueError):
                    out[k] = int(default_v)
            else:
                val = safe_float(rd.get(k))
                out[k] = val if val is not None else default_v
        out["updated_at"] = rd.get("updated_at") or ""
    else:
        out["updated_at"] = ""

    # Ha az Energiaköltségek oldalon létezik mentett beállítás, a globális sávkapcsolót és közös árakat összhangban tartjuk
    try:
        ec_exists = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='energy_cost_settings'"
        ).fetchone()
        if ec_exists:
            ec_cfg = load_energy_cost_settings(conn)
            out["tiered_pricing_enabled"] = bool(ec_cfg.get("tiered_pricing_enabled", True))
            if ec_cfg.get("updated_at") and (not out["updated_at"] or ec_cfg["updated_at"] >= out["updated_at"]):
                out["wood_price_ft_per_q"] = ec_cfg["wood_price_ft_per_q"]
                out["wood_lhv_kwh_per_kg"] = ec_cfg["wood_lhv_kwh_per_kg"]
                out["boiler_eff_pct"] = ec_cfg["wood_boiler_eff_pct"]
                out["elec_price_ft_per_kwh"] = (
                    ec_cfg["elec_price_tier2_ft_per_kwh"]
                    if (ec_cfg["tiered_pricing_enabled"] and ec_cfg["elec_tier_enabled"])
                    else ec_cfg["elec_price_tier1_ft_per_kwh"]
                )
                out["gas_primary_factor"] = ec_cfg["gas_primary_factor"]
                out["gas_mj_per_m3"] = ec_cfg["gas_mj_per_m3"]
                out["gas_calorific_basis"] = ec_cfg["gas_calorific_basis"]
                out["gas_calorific_kwh_per_m3"] = ec_cfg["gas_calorific_kwh_per_m3"]
                out["gas_boiler_eff_pct"] = ec_cfg["gas_boiler_eff_pct"]
                out["gas_non_heating_m3_per_day"] = ec_cfg["gas_non_heating_m3_per_day"]
                out["gas_tier_enabled"] = bool(ec_cfg["tiered_pricing_enabled"] and ec_cfg["gas_tier_enabled"])
                out["gas_tier1_limit_mj"] = ec_cfg["gas_tier1_limit_mj"]
                out["gas_family_children"] = ec_cfg["gas_family_children"]
                out["gas_price_tier1_ft_per_m3"] = ec_cfg["gas_price_tier1_ft_per_m3"]
                out["gas_price_tier2_ft_per_m3"] = ec_cfg["gas_price_tier2_ft_per_m3"]
        else:
            out["tiered_pricing_enabled"] = True
    except sqlite3.Error:
        out["tiered_pricing_enabled"] = True

    return out


def _sync_roi_to_energy_cost_settings(conn: sqlite3.Connection, roi_cfg: Dict[str, Any]) -> None:
    """Visszaszinkronizálja a Megtérülés oldalon mentett energiaárakat az energy_cost_settings táblába."""
    try:
        ensure_energy_cost_tables(conn)
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            """
            UPDATE energy_cost_settings SET
                wood_price_ft_per_q = ?,
                wood_lhv_kwh_per_kg = ?,
                wood_boiler_eff_pct = ?,
                elec_price_tier2_ft_per_kwh = ?,
                gas_primary_factor = ?,
                gas_mj_per_m3 = ?,
                gas_calorific_basis = ?,
                gas_calorific_kwh_per_m3 = ?,
                gas_boiler_eff_pct = ?,
                gas_non_heating_m3_per_day = ?,
                gas_tier_enabled = ?,
                gas_tier1_limit_mj = ?,
                gas_family_children = ?,
                gas_price_tier1_ft_per_m3 = ?,
                gas_price_tier2_ft_per_m3 = ?,
                updated_at = ?
            WHERE id = 1
            """,
            (
                float(roi_cfg["wood_price_ft_per_q"]),
                float(roi_cfg["wood_lhv_kwh_per_kg"]),
                float(roi_cfg["boiler_eff_pct"]),
                float(roi_cfg["elec_price_ft_per_kwh"]),
                float(roi_cfg["gas_primary_factor"]),
                float(roi_cfg["gas_mj_per_m3"]),
                str(roi_cfg["gas_calorific_basis"]),
                float(roi_cfg["gas_calorific_kwh_per_m3"]),
                float(roi_cfg["gas_boiler_eff_pct"]),
                float(roi_cfg["gas_non_heating_m3_per_day"]),
                1 if roi_cfg["gas_tier_enabled"] else 0,
                float(roi_cfg["gas_tier1_limit_mj"]),
                int(roi_cfg["gas_family_children"]),
                float(roi_cfg["gas_price_tier1_ft_per_m3"]),
                float(roi_cfg["gas_price_tier2_ft_per_m3"]),
                now_str,
            ),
        )
    except sqlite3.Error:
        pass


def load_roi_investments(conn: sqlite3.Connection) -> Dict[str, Dict[str, Any]]:
    ensure_roi_tables(conn)
    rows = conn.execute("SELECT * FROM roi_investments").fetchall()
    result: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        rd = dict(r)
        key = str(rd.get("rec_key") or "").strip()
        if not key:
            continue
        result[key] = {
            "rec_key": key,
            "label": str(rd.get("label") or ""),
            "material_cost_ft": max(0.0, safe_float(rd.get("material_cost_ft")) or 0.0),
            "labor_cost_ft": max(0.0, safe_float(rd.get("labor_cost_ft")) or 0.0),
            "subsidy_ft": max(0.0, safe_float(rd.get("subsidy_ft")) or 0.0),
            "note": str(rd.get("note") or ""),
            "updated_at": str(rd.get("updated_at") or ""),
        }
    return result


def compute_telemetry_heating_mix(
    conn: sqlite3.Connection,
    ac_seasonal_cop: float = 3.2,
    min_hours: float = 24.0,
    min_heat_kwh: float = 20.0,
    generators: Optional[List[Dict[str, Any]]] = None,
    roi_cfg: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Kiszámítja a valós 4-ágú fűtési arányt a telemetriából:
      Fa/biomassza + Földgáz + Klíma/Hőszivattyú (SCOP) + Direkt elektromos (SCOP=1).
    Kezeli a gázóra (gas_meter_m3 / gas_delta_m3) mérését óracsere-védelemmel,
    kizárja a kettős számolást (vízkör + gázóra ugyanazon kazánon), és több központi
    hőtermelő esetén szétosztja a vízköri hőt.
    """
    cop = min(6.0, max(1.5, safe_float(ac_seasonal_cop) or 3.2))
    water_heat_kwh = 0.0
    ac_elec_kwh = 0.0
    direct_elec_kwh = 0.0
    fan_filtered_kwh = 0.0
    gas_total_m3 = 0.0
    gas_resets_count = 0
    hours_sampled = 0.0
    samples_count = 0
    split_samples_count = 0
    source = "none"

    gen_list = list(generators or [])
    if not gen_list:
        try:
            gen_list = [dict(r) for r in conn.execute("SELECT * FROM heat_generators").fetchall()]
        except sqlite3.Error:
            gen_list = []

    gen_flags = classify_heat_generators(gen_list)
    gas_params = load_gas_heating_params(conn)
    if roi_cfg:
        if safe_float(roi_cfg.get("gas_calorific_kwh_per_m3")):
            gas_params["gas_calorific_kwh_per_m3"] = float(roi_cfg["gas_calorific_kwh_per_m3"])
        if safe_float(roi_cfg.get("gas_boiler_eff_pct")):
            gas_params["gas_boiler_eff_pct"] = float(roi_cfg["gas_boiler_eff_pct"])
        if roi_cfg.get("gas_non_heating_m3_per_day") is not None:
            gas_params["gas_non_heating_m3_per_day"] = max(0.0, float(safe_float(roi_cfg.get("gas_non_heating_m3_per_day")) or 0.0))

    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(telemetry_snapshots)").fetchall()}
        select_cols = ["ts_epoch", "circuit_thermal_kw", "hvac_power_w"]
        for opt_c in ("ac_power_w", "direct_elec_power_w", "gas_meter_m3", "gas_delta_m3"):
            if opt_c in cols:
                select_cols.append(opt_c)

        has_split_cols = "ac_power_w" in cols and "direct_elec_power_w" in cols
        has_gas_meter_col = "gas_meter_m3" in cols
        has_gas_delta_col = "gas_delta_m3" in cols

        snaps = conn.execute(
            f"SELECT {', '.join(select_cols)} FROM telemetry_snapshots WHERE ts_epoch IS NOT NULL ORDER BY ts_epoch ASC"
        ).fetchall()

        samples_count = len(snaps)
        if samples_count >= 2:
            source = "telemetry_snapshots"
            min_ep = float(snaps[0]["ts_epoch"])
            max_ep = float(snaps[-1]["ts_epoch"])
            span_h = max(0.0, (max_ep - min_ep) / 3600.0)
            hours_sampled = round(max(span_h, samples_count / 60.0), 1)

            prev_gas_m3: Optional[float] = None
            first_d = dict(snaps[0])
            if has_gas_meter_col and first_d.get("gas_meter_m3") is not None:
                prev_gas_m3 = safe_float(first_d.get("gas_meter_m3"))

            for i in range(1, samples_count):
                s0 = dict(snaps[i - 1])
                s1 = dict(snaps[i])
                dt_h = (float(s1["ts_epoch"]) - float(s0["ts_epoch"])) / 3600.0

                # Gázóra számláló különbsége (hosszabb szünet után és óracsere mellett is pontos)
                if has_gas_meter_col and s1.get("gas_meter_m3") is not None:
                    curr_gas = safe_float(s1.get("gas_meter_m3"))
                    if curr_gas is not None:
                        if prev_gas_m3 is not None:
                            g_delta, was_reset = compute_meter_delta(prev_gas_m3, curr_gas)
                            if was_reset:
                                gas_resets_count += 1
                            else:
                                gas_total_m3 += g_delta
                        prev_gas_m3 = curr_gas
                elif has_gas_delta_col and s1.get("gas_delta_m3") is not None:
                    gas_total_m3 += max(0.0, safe_float(s1.get("gas_delta_m3")) or 0.0)

                if dt_h <= 0.0 or dt_h > 0.5:
                    continue

                c0 = max(0.0, safe_float(s0.get("circuit_thermal_kw")) or 0.0)
                c1 = max(0.0, safe_float(s1.get("circuit_thermal_kw")) or 0.0)
                water_kw = 0.5 * (c0 + c1)
                water_heat_kwh += water_kw * dt_h

                if has_split_cols and (s0.get("ac_power_w") is not None or s1.get("ac_power_w") is not None):
                    split_samples_count += 1
                    ac_w = 0.5 * (max(0.0, safe_float(s0.get("ac_power_w")) or 0.0) + max(0.0, safe_float(s1.get("ac_power_w")) or 0.0))
                    dir_w = 0.5 * (max(0.0, safe_float(s0.get("direct_elec_power_w")) or 0.0) + max(0.0, safe_float(s1.get("direct_elec_power_w")) or 0.0))
                    ac_elec_kwh += (ac_w / 1000.0) * dt_h
                    direct_elec_kwh += (dir_w / 1000.0) * dt_h
                else:
                    h0 = max(0.0, safe_float(s0.get("hvac_power_w")) or 0.0)
                    h1 = max(0.0, safe_float(s1.get("hvac_power_w")) or 0.0)
                    hv_w = 0.5 * (h0 + h1)
                    if hv_w < 25.0:
                        continue
                    if water_kw > 0.2 and hv_w < 120.0:
                        fan_filtered_kwh += (hv_w / 1000.0) * dt_h
                        continue
                    ac_elec_kwh += (hv_w / 1000.0) * dt_h
    except sqlite3.Error:
        pass

    gas_heating_m3, gas_meter_heat_kwh = compute_gas_useful_heat_kwh(
        gas_total_m3,
        hours_sampled,
        gas_params,
    )

    # Vízköri hő és gázóra hő összehangolása duplaszámolás kizárásával
    has_wood = gen_flags["has_wood"]
    has_gas = gen_flags["has_gas"]
    has_elec_boiler = gen_flags["has_electric_boiler"]
    has_central_hp = gen_flags["has_central_heat_pump"]

    wood_heat_kwh = 0.0
    gas_heat_kwh = 0.0
    extra_direct_heat_kwh = 0.0
    extra_ac_heat_kwh = 0.0
    central_allocation_mode = "none"
    dedup_applied = False

    if has_gas and not has_wood:
        # Csak gázkazán a központi hőtermelő: ha a vízkör ÉS a gázóra is mér, csak az egyik számít bele!
        if water_heat_kwh > 0.5 and gas_meter_heat_kwh > 0.5:
            gas_heat_kwh = water_heat_kwh
            dedup_applied = True
            central_allocation_mode = "gas_water_dedup"
        elif water_heat_kwh > 0.5:
            gas_heat_kwh = water_heat_kwh
            central_allocation_mode = "gas_from_water"
        elif gas_meter_heat_kwh > 0.5:
            gas_heat_kwh = gas_meter_heat_kwh
            central_allocation_mode = "gas_from_meter"
    elif has_wood and not has_gas:
        wood_heat_kwh = water_heat_kwh
        central_allocation_mode = "wood_from_water"
        if gas_meter_heat_kwh > 0.5:
            # Gázóra is mér, bár nincs gázkazán rögzítve: külön ágként kezeljük
            gas_heat_kwh = gas_meter_heat_kwh
    elif has_wood and has_gas:
        # Vegyeskazán + Gázkazán együtt
        if gas_meter_heat_kwh > 0.5:
            gas_heat_kwh = gas_meter_heat_kwh
            if water_heat_kwh > 0.5:
                # Közös vízkör esetén a gázóra hőjét levonjuk, a többlet a vegyeskazáné (nincs duplaszámolás)
                wood_heat_kwh = max(0.0, water_heat_kwh - gas_meter_heat_kwh)
                dedup_applied = True
                central_allocation_mode = "dual_gas_meter_plus_water_remainder"
            else:
                wood_heat_kwh = 0.0
                central_allocation_mode = "dual_gas_meter_only"
        elif water_heat_kwh > 0.5:
            # Nincs gázóra, csak közös vízkör -> megosztás a beállított manuális fa/gáz arány szerint
            w_cfg = max(0.0, safe_float((roi_cfg or {}).get("wood_share_pct")) or 0.0)
            g_cfg = max(0.0, safe_float((roi_cfg or {}).get("gas_share_pct")) or 0.0)
            if w_cfg + g_cfg > 0.1:
                w_ratio = w_cfg / (w_cfg + g_cfg)
            else:
                w_ratio = 0.5
            wood_heat_kwh = water_heat_kwh * w_ratio
            gas_heat_kwh = water_heat_kwh * (1.0 - w_ratio)
            central_allocation_mode = "dual_water_ratio_split"
    else:
        # Sem fa, sem gázkazán nincs rögzítve a heat_generators táblában
        if gas_meter_heat_kwh > 0.5:
            gas_heat_kwh = gas_meter_heat_kwh
            central_allocation_mode = "gas_from_meter_unconfigured"
        elif water_heat_kwh > 0.5:
            if has_central_hp:
                extra_ac_heat_kwh = water_heat_kwh
                central_allocation_mode = "hp_from_water"
            elif has_elec_boiler:
                extra_direct_heat_kwh = water_heat_kwh
                central_allocation_mode = "electric_boiler_from_water"
            else:
                wood_heat_kwh = water_heat_kwh
                central_allocation_mode = "unclassified_water"

    ac_heat_kwh = (ac_elec_kwh * cop) + extra_ac_heat_kwh
    direct_heat_kwh = (direct_elec_kwh * 1.0) + extra_direct_heat_kwh
    total_heat_kwh = wood_heat_kwh + gas_heat_kwh + ac_heat_kwh + direct_heat_kwh

    measured_wood_pct: Optional[float] = None
    measured_gas_pct: Optional[float] = None
    measured_ac_pct: Optional[float] = None
    measured_direct_pct: Optional[float] = None
    if total_heat_kwh > 0.5:
        measured_wood_pct = round((wood_heat_kwh / total_heat_kwh) * 100.0, 1)
        measured_gas_pct = round((gas_heat_kwh / total_heat_kwh) * 100.0, 1)
        measured_ac_pct = round((ac_heat_kwh / total_heat_kwh) * 100.0, 1)
        measured_direct_pct = round(max(0.0, 100.0 - measured_wood_pct - measured_gas_pct - measured_ac_pct), 1)

    is_valid = (hours_sampled >= min_hours) and (total_heat_kwh >= min_heat_kwh) and (measured_wood_pct is not None)

    return {
        "source": source,
        "samples_count": samples_count,
        "split_samples_count": split_samples_count,
        "hours_sampled": hours_sampled,
        "min_hours": min_hours,
        "min_heat_kwh": min_heat_kwh,
        "water_heat_kwh": round(water_heat_kwh, 2),
        "wood_heat_kwh": round(wood_heat_kwh, 2),
        "gas_total_m3": round(gas_total_m3, 3),
        "gas_heating_m3": round(gas_heating_m3, 3),
        "gas_meter_heat_kwh": round(gas_meter_heat_kwh, 2),
        "gas_heat_kwh": round(gas_heat_kwh, 2),
        "gas_resets_count": gas_resets_count,
        "ac_elec_kwh": round(ac_elec_kwh, 2),
        "ac_heat_kwh": round(ac_heat_kwh, 2),
        "direct_elec_kwh": round(direct_elec_kwh, 2),
        "direct_heat_kwh": round(direct_heat_kwh, 2),
        "fan_filtered_kwh": round(fan_filtered_kwh, 2),
        "total_heat_kwh": round(total_heat_kwh, 2),
        "central_allocation_mode": central_allocation_mode,
        "dedup_applied": dedup_applied,
        "measured_wood_share_pct": measured_wood_pct,
        "measured_gas_share_pct": measured_gas_pct,
        "measured_ac_share_pct": measured_ac_pct,
        "measured_direct_share_pct": measured_direct_pct,
        "is_valid": is_valid,
    }


def compute_heating_economics(
    roi_cfg: Dict[str, Any],
    has_wood: bool,
    has_ac: bool,
    has_direct_elec: bool,
    pv_kwp: float,
    net_annual_heat_kwh: float,
    telemetry_mix: Optional[Dict[str, Any]] = None,
    has_gas: bool = False,
    energy_cost_cfg: Optional[Dict[str, Any]] = None,
    lang: str = "hu",
) -> Dict[str, Any]:
    """Valós 4-ágú fűtési mixre (Fa + Földgáz + Klíma + Direkt SCOP=1), téli PV-re és sávos energiaárakra alapozott bontás."""
    mix_mode = str(roi_cfg.get("mix_mode") or "auto").strip().lower()
    if mix_mode not in ("auto", "manual"):
        mix_mode = "auto"

    wood_share_cfg = min(100.0, max(0.0, safe_float(roi_cfg.get("wood_share_pct")) if roi_cfg.get("wood_share_pct") is not None else 75.0))
    gas_share_cfg = min(100.0, max(0.0, safe_float(roi_cfg.get("gas_share_pct")) if roi_cfg.get("gas_share_pct") is not None else 0.0))
    direct_share_cfg = min(100.0, max(0.0, safe_float(roi_cfg.get("direct_elec_share_pct")) if roi_cfg.get("direct_elec_share_pct") is not None else 5.0))
    pv_mode = str(roi_cfg.get("pv_billing_mode") or "gross").strip().lower()
    if pv_mode not in ("gross", "net"):
        pv_mode = "gross"

    pv_winter_pct = min(60.0, max(0.0, safe_float(roi_cfg.get("pv_winter_heating_share_pct")) or 18.0))
    wood_price_q = max(0.0, safe_float(roi_cfg.get("wood_price_ft_per_q")) or 5500.0)
    wood_lhv = max(1.5, safe_float(roi_cfg.get("wood_lhv_kwh_per_kg")) or 4.0)
    boiler_eff = min(98.0, max(35.0, safe_float(roi_cfg.get("boiler_eff_pct")) or 75.0)) / 100.0
    elec_price = max(0.0, safe_float(roi_cfg.get("elec_price_ft_per_kwh")) or 70.1)
    ac_cop = min(6.0, max(1.5, safe_float(roi_cfg.get("ac_seasonal_cop")) or 3.2))
    pv_feedin = max(0.0, safe_float(roi_cfg.get("pv_feedin_ft_per_kwh")) or 5.0)
    wood_pf = max(0.1, safe_float(roi_cfg.get("wood_primary_factor")) or 0.60)
    elec_pf = max(0.5, safe_float(roi_cfg.get("elec_primary_factor")) or 2.50)

    # Gáz beállítások összevonása (energy_cost_cfg elsőbbséggel, ha meg van adva)
    gas_cfg: Dict[str, Any] = {
        "tiered_pricing_enabled": bool(
            (energy_cost_cfg or {}).get(
                "tiered_pricing_enabled",
                roi_cfg.get("tiered_pricing_enabled", True),
            )
        ),
        "gas_tier_enabled": bool(
            (energy_cost_cfg or {}).get(
                "gas_tier_enabled",
                roi_cfg.get("gas_tier_enabled", True),
            )
        ),
        "gas_tier1_limit_mj": safe_float((energy_cost_cfg or {}).get("gas_tier1_limit_mj")) or safe_float(roi_cfg.get("gas_tier1_limit_mj")) or 63645.0,
        "gas_family_children": int((energy_cost_cfg or {}).get("gas_family_children") if (energy_cost_cfg or {}).get("gas_family_children") is not None else (roi_cfg.get("gas_family_children") or 0)),
        "gas_mj_per_m3": safe_float((energy_cost_cfg or {}).get("gas_mj_per_m3")) or safe_float(roi_cfg.get("gas_mj_per_m3")) or 34.0,
        "gas_calorific_basis": str((energy_cost_cfg or {}).get("gas_calorific_basis") or roi_cfg.get("gas_calorific_basis") or "lhv"),
        "gas_calorific_kwh_per_m3": safe_float((energy_cost_cfg or {}).get("gas_calorific_kwh_per_m3")) or safe_float(roi_cfg.get("gas_calorific_kwh_per_m3")) or 9.44,
        "gas_boiler_eff_pct": safe_float((energy_cost_cfg or {}).get("gas_boiler_eff_pct")) or safe_float(roi_cfg.get("gas_boiler_eff_pct")) or 92.0,
        "gas_non_heating_m3_per_day": safe_float((energy_cost_cfg or {}).get("gas_non_heating_m3_per_day")) if (energy_cost_cfg or {}).get("gas_non_heating_m3_per_day") is not None else (safe_float(roi_cfg.get("gas_non_heating_m3_per_day")) or 0.0),
        "gas_price_tier1_ft_per_m3": safe_float((energy_cost_cfg or {}).get("gas_price_tier1_ft_per_m3")) if (energy_cost_cfg or {}).get("gas_price_tier1_ft_per_m3") is not None else (safe_float(roi_cfg.get("gas_price_tier1_ft_per_m3")) if roi_cfg.get("gas_price_tier1_ft_per_m3") is not None else 102.0),
        "gas_price_tier2_ft_per_m3": safe_float((energy_cost_cfg or {}).get("gas_price_tier2_ft_per_m3")) if (energy_cost_cfg or {}).get("gas_price_tier2_ft_per_m3") is not None else (safe_float(roi_cfg.get("gas_price_tier2_ft_per_m3")) if roi_cfg.get("gas_price_tier2_ft_per_m3") is not None else 747.0),
        "gas_primary_factor": safe_float((energy_cost_cfg or {}).get("gas_primary_factor")) or safe_float(roi_cfg.get("gas_primary_factor")) or 1.00,
    }

    if telemetry_mix:
        if (telemetry_mix.get("wood_heat_kwh") or 0) > 1.0:
            has_wood = True
        if (telemetry_mix.get("gas_heat_kwh") or 0) > 1.0:
            has_gas = True
        if (telemetry_mix.get("direct_elec_kwh") or 0) > 0.1:
            has_direct_elec = True

    mix_source = "manual"
    wood_share = 0.0
    gas_share = 0.0
    ac_share = 0.0
    direct_share = 0.0

    if (
        mix_mode == "auto"
        and telemetry_mix
        and telemetry_mix.get("is_valid")
        and telemetry_mix.get("measured_wood_share_pct") is not None
    ):
        wood_share = float(telemetry_mix.get("measured_wood_share_pct") or 0.0) / 100.0
        gas_share = float(telemetry_mix.get("measured_gas_share_pct") or 0.0) / 100.0
        ac_share = float(telemetry_mix.get("measured_ac_share_pct") or 0.0) / 100.0
        direct_share = float(telemetry_mix.get("measured_direct_share_pct") or 0.0) / 100.0
        tot_s = wood_share + gas_share + ac_share + direct_share
        if tot_s > 0:
            wood_share, gas_share, ac_share, direct_share = (
                wood_share / tot_s,
                gas_share / tot_s,
                ac_share / tot_s,
                direct_share / tot_s,
            )
        mix_source = "telemetry_auto"
    else:
        mix_source = "manual_fallback" if mix_mode == "auto" else "manual"
        w_raw = wood_share_cfg if has_wood else 0.0
        g_raw = gas_share_cfg if has_gas else 0.0
        d_raw = direct_share_cfg if has_direct_elec else 0.0

        # Ha van gázkazán, de a gas_share_pct még a régi alapértelmezett 0%-on maradt:
        if has_gas and g_raw <= 0.0:
            if not has_wood:
                # Gáz az egyedüli kazán -> átveszi a fő fűtési arányt (pl. 75% vagy 100%)
                g_raw = wood_share_cfg if wood_share_cfg > 0.0 else (100.0 if not has_ac else 75.0)
            elif w_raw <= 0.0:
                g_raw = 75.0

        if w_raw + g_raw + d_raw > 100.0:
            # Arányos skálázás 100%-ra, hogy ne csorduljon túl
            scale_in = 100.0 / (w_raw + g_raw + d_raw)
            w_raw *= scale_in
            g_raw *= scale_in
            d_raw *= scale_in

        a_raw = max(0.0, 100.0 - w_raw - g_raw - d_raw) if has_ac else 0.0
        tot_raw = w_raw + g_raw + a_raw + d_raw
        if tot_raw > 0:
            wood_share = w_raw / tot_raw
            gas_share = g_raw / tot_raw
            ac_share = a_raw / tot_raw
            direct_share = d_raw / tot_raw
        else:
            # Ha van definiált hőtermelő, de mindegyik beállított aránya 0%, osszuk el egyenlően az aktívak között
            active_flags = [k for k, fl in (("wood", has_wood), ("gas", has_gas), ("ac", has_ac), ("direct", has_direct_elec)) if fl]
            if active_flags:
                eq = 1.0 / len(active_flags)
                wood_share = eq if "wood" in active_flags else 0.0
                gas_share = eq if "gas" in active_flags else 0.0
                ac_share = eq if "ac" in active_flags else 0.0
                direct_share = eq if "direct" in active_flags else 0.0

    parts_lbl = []
    if wood_share > 0.005:
        parts_lbl.append(translate("be.roi.mix.wood", lang, pct=int(round(wood_share * 100))))
    if gas_share > 0.005:
        parts_lbl.append(translate("be.roi.mix.gas", lang, pct=int(round(gas_share * 100))))
    if ac_share > 0.005:
        parts_lbl.append(translate("be.roi.mix.ac", lang, pct=int(round(ac_share * 100))))
    if direct_share > 0.005:
        parts_lbl.append(translate("be.roi.mix.direct", lang, pct=int(round(direct_share * 100))))
    mix_prefix = translate("be.roi.mix.auto_prefix", lang) if mix_source == "telemetry_auto" else ""
    mix_label = (mix_prefix + " + ".join(parts_lbl)) if parts_lbl else translate("be.roi.mix.default", lang)

    useful_kwh_per_q = 100.0 * wood_lhv * boiler_eff
    wood_ft_per_kwh = round(wood_price_q / useful_kwh_per_q, 2) if useful_kwh_per_q > 0 else 0.0
    ac_grid_ft_per_kwh = round(elec_price / ac_cop, 2)
    direct_grid_ft_per_kwh = round(elec_price, 2)

    est_annual_pv_kwh = max(0.0, pv_kwp * 1180.0)
    wood_heat_kwh = net_annual_heat_kwh * wood_share
    gas_heat_kwh = net_annual_heat_kwh * gas_share
    ac_heat_kwh = net_annual_heat_kwh * ac_share
    direct_heat_kwh = net_annual_heat_kwh * direct_share
    other_heat_kwh = max(0.0, net_annual_heat_kwh - wood_heat_kwh - gas_heat_kwh - ac_heat_kwh - direct_heat_kwh)

    wood_input_kwh = (wood_heat_kwh / boiler_eff) if wood_heat_kwh > 0 else 0.0
    wood_quintals_y = wood_input_kwh / (100.0 * wood_lhv) if wood_input_kwh > 0 else 0.0

    gas_econ = compute_annual_gas_heating_cost(gas_heat_kwh, gas_cfg)
    gas_input_kwh = float(gas_econ["heating_input_kwh"])
    gas_primary_kwh = float(gas_econ["heating_primary_kwh"])
    gas_cost_ft = float(gas_econ["annual_cost_ft"])
    gas_ft_per_kwh = float(gas_econ["effective_ft_per_kwh"])

    ac_elec_kwh = (ac_heat_kwh / ac_cop) if ac_heat_kwh > 0 else 0.0
    direct_elec_kwh = direct_heat_kwh  # SCOP = 1.0
    total_heating_elec_kwh = ac_elec_kwh + direct_elec_kwh

    if pv_mode == "net":
        pv_avail_for_heating = est_annual_pv_kwh * 0.60
    else:
        pv_avail_for_heating = est_annual_pv_kwh * (pv_winter_pct / 100.0)

    pv_used_ac_kwh = 0.0
    pv_used_direct_kwh = 0.0
    if pv_kwp > 0.1 and total_heating_elec_kwh > 0:
        if pv_mode == "net":
            pv_used_ac_kwh = min(ac_elec_kwh, pv_avail_for_heating)
            pv_rem = max(0.0, pv_avail_for_heating - pv_used_ac_kwh)
            pv_used_direct_kwh = min(direct_elec_kwh, pv_rem)
        else:
            pv_used_ac_kwh = min(ac_elec_kwh * 0.75, pv_avail_for_heating)
            pv_rem = max(0.0, pv_avail_for_heating - pv_used_ac_kwh)
            pv_used_direct_kwh = min(direct_elec_kwh * 0.45, pv_rem)

    pv_used_elec_kwh = pv_used_ac_kwh + pv_used_direct_kwh
    grid_ac_elec_kwh = max(0.0, ac_elec_kwh - pv_used_ac_kwh)
    grid_direct_elec_kwh = max(0.0, direct_elec_kwh - pv_used_direct_kwh)

    wood_primary_kwh = wood_input_kwh * wood_pf
    ac_primary_kwh = grid_ac_elec_kwh * elec_pf
    direct_primary_kwh = grid_direct_elec_kwh * elec_pf
    other_primary_kwh = other_heat_kwh * 1.05
    heating_primary_kwh = wood_primary_kwh + gas_primary_kwh + ac_primary_kwh + direct_primary_kwh + other_primary_kwh

    pv_opp_price = pv_feedin if pv_mode == "gross" else 0.0
    wood_cost_ft = wood_heat_kwh * wood_ft_per_kwh
    ac_cost_ft = (grid_ac_elec_kwh * elec_price) + (pv_used_ac_kwh * pv_opp_price)
    direct_cost_ft = (grid_direct_elec_kwh * elec_price) + (pv_used_direct_kwh * pv_opp_price)
    other_cost_ft = other_heat_kwh * 22.0
    annual_heating_cost_ft = wood_cost_ft + gas_cost_ft + ac_cost_ft + direct_cost_ft + other_cost_ft

    ac_effective_ft_per_kwh = round(ac_cost_ft / ac_heat_kwh, 2) if ac_heat_kwh > 1.0 else ac_grid_ft_per_kwh
    direct_effective_ft_per_kwh = round(direct_cost_ft / direct_heat_kwh, 2) if direct_heat_kwh > 1.0 else direct_grid_ft_per_kwh

    if net_annual_heat_kwh > 1.0:
        blended_ft_per_kwh = round(annual_heating_cost_ft / net_annual_heat_kwh, 2)
    else:
        blended_ft_per_kwh = round(
            wood_share * wood_ft_per_kwh
            + gas_share * gas_ft_per_kwh
            + ac_share * ac_grid_ft_per_kwh
            + direct_share * direct_grid_ft_per_kwh,
            2,
        ) or 22.0

    # Egységes 4-ágú rendszerenkénti bontás az Elemzés felületre és a PDF riportba
    system_breakdown: List[Dict[str, Any]] = []
    if has_wood or wood_heat_kwh > 0.5:
        system_breakdown.append({
            "key": "wood",
            "name": translate("be.roi.bd.wood_name", lang, eff=int(round(boiler_eff * 100))),
            "share_pct": round(wood_share * 100.0, 1),
            "heat_kwh": round(wood_heat_kwh, 0),
            "input_kwh": round(wood_input_kwh, 0),
            "input_detail": translate("be.roi.bd.wood_in", lang, q=round(wood_quintals_y, 1), kwh=int(round(wood_input_kwh))),
            "pv_offset_kwh": 0.0,
            "primary_kwh": round(wood_primary_kwh, 0),
            "unit_price_ft_kwh": wood_ft_per_kwh,
            "annual_cost_ft": int(round(wood_cost_ft)),
        })
    if has_gas or gas_heat_kwh > 0.5:
        basis_lbl = translate("be.roi.bd.gas_hhv", lang) if gas_econ["calorific_basis"] == "hhv" else translate("be.roi.bd.gas_lhv", lang)
        tier_txt = (
            translate("be.roi.bd.gas_tier", lang, t1=gas_econ["tier1_m3"], t2=gas_econ["tier2_m3"])
            if gas_econ["tier_active"]
            else translate("be.roi.bd.gas_flat", lang, p=gas_econ["effective_ft_per_m3"])
        )
        system_breakdown.append({
            "key": "gas",
            "name": translate("be.roi.bd.gas_name", lang, eff=f"{gas_econ['boiler_eff_pct']:.0f}", basis=basis_lbl),
            "share_pct": round(gas_share * 100.0, 1),
            "heat_kwh": round(gas_heat_kwh, 0),
            "input_kwh": round(gas_input_kwh, 0),
            "input_detail": translate("be.roi.bd.gas_in", lang, m3=gas_econ["heating_m3"], tier=tier_txt),
            "pv_offset_kwh": 0.0,
            "primary_kwh": round(gas_primary_kwh, 0),
            "unit_price_ft_kwh": gas_ft_per_kwh,
            "annual_cost_ft": int(round(gas_cost_ft)),
        })
    if has_ac or ac_heat_kwh > 0.5:
        system_breakdown.append({
            "key": "ac",
            "name": translate("be.roi.bd.ac_name", lang, cop=f"{ac_cop:.1f}"),
            "share_pct": round(ac_share * 100.0, 1),
            "heat_kwh": round(ac_heat_kwh, 0),
            "input_kwh": round(ac_elec_kwh, 0),
            "input_detail": translate("be.roi.bd.elec_in", lang, tot=int(round(ac_elec_kwh)), pv=int(round(pv_used_ac_kwh)), grid=int(round(grid_ac_elec_kwh))),
            "pv_offset_kwh": round(pv_used_ac_kwh, 0),
            "primary_kwh": round(ac_primary_kwh, 0),
            "unit_price_ft_kwh": ac_effective_ft_per_kwh,
            "annual_cost_ft": int(round(ac_cost_ft)),
        })
    if has_direct_elec or direct_heat_kwh > 0.5:
        system_breakdown.append({
            "key": "direct_elec",
            "name": translate("be.roi.bd.direct_name", lang),
            "share_pct": round(direct_share * 100.0, 1),
            "heat_kwh": round(direct_heat_kwh, 0),
            "input_kwh": round(direct_elec_kwh, 0),
            "input_detail": translate("be.roi.bd.elec_in", lang, tot=int(round(direct_elec_kwh)), pv=int(round(pv_used_direct_kwh)), grid=int(round(grid_direct_elec_kwh))),
            "pv_offset_kwh": round(pv_used_direct_kwh, 0),
            "primary_kwh": round(direct_primary_kwh, 0),
            "unit_price_ft_kwh": direct_effective_ft_per_kwh,
            "annual_cost_ft": int(round(direct_cost_ft)),
        })

    pv_mode_label = translate("be.roi.pv_gross", lang) if pv_mode == "gross" else translate("be.roi.pv_net", lang)

    return {
        "mix_mode": mix_mode,
        "mix_source": mix_source,
        "telemetry_mix": telemetry_mix or {},
        "heating_mix_label": f"{mix_label} • {pv_mode_label}",
        "pv_billing_mode": pv_mode,
        "pv_mode_label": pv_mode_label,
        "wood_share_pct": round(wood_share * 100.0, 1),
        "gas_share_pct": round(gas_share * 100.0, 1),
        "ac_share_pct": round(ac_share * 100.0, 1),
        "direct_elec_share_pct": round(direct_share * 100.0, 1),
        "wood_ft_per_kwh": wood_ft_per_kwh,
        "gas_ft_per_kwh": gas_ft_per_kwh,
        "gas_ft_per_m3": gas_econ["effective_ft_per_m3"],
        "ac_grid_ft_per_kwh": ac_grid_ft_per_kwh,
        "ac_effective_ft_per_kwh": ac_effective_ft_per_kwh,
        "direct_grid_ft_per_kwh": direct_grid_ft_per_kwh,
        "direct_effective_ft_per_kwh": direct_effective_ft_per_kwh,
        "blended_ft_per_kwh": blended_ft_per_kwh,
        "est_annual_pv_kwh": round(est_annual_pv_kwh, 0),
        "pv_avail_heating_elec_kwh": round(pv_avail_for_heating, 0),
        "pv_used_heating_elec_kwh": round(pv_used_elec_kwh, 0),
        "wood_heat_kwh": round(wood_heat_kwh, 0),
        "wood_quintals_y": round(wood_quintals_y, 1),
        "gas_heat_kwh": round(gas_heat_kwh, 0),
        "gas_heating_m3": gas_econ["heating_m3"],
        "gas_tier1_m3": gas_econ["tier1_m3"],
        "gas_tier2_m3": gas_econ["tier2_m3"],
        "gas_tier_active": gas_econ["tier_active"],
        "ac_heat_kwh": round(ac_heat_kwh, 0),
        "ac_elec_kwh": round(ac_elec_kwh, 0),
        "grid_ac_elec_kwh": round(grid_ac_elec_kwh, 0),
        "direct_heat_kwh": round(direct_heat_kwh, 0),
        "direct_elec_kwh": round(direct_elec_kwh, 0),
        "grid_direct_elec_kwh": round(grid_direct_elec_kwh, 0),
        "wood_primary_kwh": round(wood_primary_kwh, 0),
        "gas_primary_kwh": round(gas_primary_kwh, 0),
        "ac_primary_kwh": round(ac_primary_kwh, 0),
        "direct_primary_kwh": round(direct_primary_kwh, 0),
        "heating_primary_kwh": round(heating_primary_kwh, 0),
        "annual_wood_cost_ft": int(round(wood_cost_ft)),
        "annual_gas_cost_ft": int(round(gas_cost_ft)),
        "annual_ac_cost_ft": int(round(ac_cost_ft)),
        "annual_direct_cost_ft": int(round(direct_cost_ft)),
        "annual_heating_cost_ft": int(round(annual_heating_cost_ft)),
        "system_breakdown": system_breakdown,
    }


def attach_roi_to_rec(
    rec: Dict[str, Any],
    investments_map: Dict[str, Dict[str, Any]],
    unit_price_ft_per_kwh: float,
) -> Dict[str, Any]:
    rec_key = str(rec.get("rec_key") or "").strip()
    saved_kwh_y = max(0.0, safe_float(rec.get("saved_kwh_y")) or 0.0)
    explicit_ft = safe_float(rec.get("annual_saving_ft"))
    annual_saving_ft = int(round(explicit_ft if explicit_ft is not None else (saved_kwh_y * unit_price_ft_per_kwh)))

    inv = investments_map.get(rec_key) or {
        "material_cost_ft": 0.0,
        "labor_cost_ft": 0.0,
        "subsidy_ft": 0.0,
        "note": "",
    }
    mat_ft = max(0.0, safe_float(inv.get("material_cost_ft")) or 0.0)
    lab_ft = max(0.0, safe_float(inv.get("labor_cost_ft")) or 0.0)
    sub_ft = max(0.0, safe_float(inv.get("subsidy_ft")) or 0.0)
    gross_ft = mat_ft + lab_ft
    net_ft = max(0.0, gross_ft - sub_ft)

    payback_years: Optional[float] = None
    ten_year_net_ft: Optional[int] = None
    if net_ft > 0 and annual_saving_ft > 0:
        payback_years = round(net_ft / annual_saving_ft, 1)
        ten_year_net_ft = int(round((annual_saving_ft * 10.0) - net_ft))
    elif net_ft == 0 and gross_ft > 0 and annual_saving_ft > 0:
        payback_years = 0.0
        ten_year_net_ft = int(round(annual_saving_ft * 10.0))

    rec["saved_kwh_y"] = int(round(saved_kwh_y))
    rec["annual_saving_ft"] = annual_saving_ft
    rec["roi"] = {
        "material_cost_ft": int(round(mat_ft)),
        "labor_cost_ft": int(round(lab_ft)),
        "subsidy_ft": int(round(sub_ft)),
        "gross_cost_ft": int(round(gross_ft)),
        "net_cost_ft": int(round(net_ft)),
        "payback_years": payback_years,
        "ten_year_net_ft": ten_year_net_ft,
        "note": str(inv.get("note") or ""),
    }
    return rec


@router.get("/roi/config")
def get_roi_config(request: Request) -> Dict[str, Any]:
    lang = get_request_lang(request)
    conn = get_db()
    try:
        settings = load_roi_settings(conn)
        investments = load_roi_investments(conn)
        telemetry_mix = compute_telemetry_heating_mix(
            conn,
            ac_seasonal_cop=safe_float(settings.get("ac_seasonal_cop")) or 3.2,
            roi_cfg=settings,
        )
        loc_catalog = [
            {
                "rec_key": it["rec_key"],
                "category": translate(f"be.roi.cat.{it['rec_key']}.cat", lang, default=it["category"]),
                "label": translate(f"be.roi.cat.{it['rec_key']}.lbl", lang, default=it["label"]),
            }
            for it in DEFAULT_INVESTMENT_CATALOG
        ]
        return {
            "status": "ok",
            "settings": settings,
            "investments": investments,
            "telemetry_mix": telemetry_mix,
            "catalog": loc_catalog,
        }
    finally:
        conn.close()


@router.post("/roi/settings")
def save_roi_settings(payload: RoiSettingsPayload) -> Dict[str, Any]:
    conn = get_db()
    try:
        ensure_roi_tables(conn)
        mode = payload.pv_billing_mode.strip().lower()
        if mode not in ("gross", "net"):
            mode = "gross"
        mix_mode = payload.mix_mode.strip().lower()
        if mix_mode not in ("auto", "manual"):
            mix_mode = "auto"
        basis = payload.gas_calorific_basis.strip().lower()
        if basis not in ("lhv", "hhv"):
            basis = "lhv"
        max_gas_eff = 100.0 if basis == "hhv" else 110.0
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        conn.execute(
            """
            UPDATE roi_settings SET
                mix_mode = ?,
                wood_share_pct = ?,
                gas_share_pct = ?,
                direct_elec_share_pct = ?,
                pv_billing_mode = ?,
                pv_winter_heating_share_pct = ?,
                wood_price_ft_per_q = ?,
                wood_lhv_kwh_per_kg = ?,
                boiler_eff_pct = ?,
                elec_price_ft_per_kwh = ?,
                ac_seasonal_cop = ?,
                pv_feedin_ft_per_kwh = ?,
                wood_primary_factor = ?,
                elec_primary_factor = ?,
                gas_primary_factor = ?,
                gas_mj_per_m3 = ?,
                gas_calorific_basis = ?,
                gas_calorific_kwh_per_m3 = ?,
                gas_boiler_eff_pct = ?,
                gas_non_heating_m3_per_day = ?,
                gas_tier_enabled = ?,
                gas_tier1_limit_mj = ?,
                gas_family_children = ?,
                gas_price_tier1_ft_per_m3 = ?,
                gas_price_tier2_ft_per_m3 = ?,
                updated_at = ?
            WHERE id = 1
            """,
            (
                mix_mode,
                min(100.0, max(0.0, float(payload.wood_share_pct))),
                min(100.0, max(0.0, float(payload.gas_share_pct))),
                min(100.0, max(0.0, float(payload.direct_elec_share_pct))),
                mode,
                min(60.0, max(0.0, float(payload.pv_winter_heating_share_pct))),
                max(0.0, float(payload.wood_price_ft_per_q)),
                max(1.5, float(payload.wood_lhv_kwh_per_kg)),
                min(98.0, max(35.0, float(payload.boiler_eff_pct))),
                max(0.0, float(payload.elec_price_ft_per_kwh)),
                min(6.0, max(1.5, float(payload.ac_seasonal_cop))),
                max(0.0, float(payload.pv_feedin_ft_per_kwh)),
                max(0.1, float(payload.wood_primary_factor)),
                max(0.5, float(payload.elec_primary_factor)),
                max(0.1, float(payload.gas_primary_factor)),
                max(15.0, min(60.0, float(payload.gas_mj_per_m3))),
                basis,
                max(4.0, min(20.0, float(payload.gas_calorific_kwh_per_m3))),
                max(35.0, min(max_gas_eff, float(payload.gas_boiler_eff_pct))),
                max(0.0, float(payload.gas_non_heating_m3_per_day)),
                1 if payload.gas_tier_enabled else 0,
                max(0.0, float(payload.gas_tier1_limit_mj)),
                max(0, min(15, int(payload.gas_family_children))),
                max(0.0, float(payload.gas_price_tier1_ft_per_m3)),
                max(0.0, float(payload.gas_price_tier2_ft_per_m3)),
                now_str,
            ),
        )
        updated = load_roi_settings(conn)
        _sync_roi_to_energy_cost_settings(conn, updated)
        conn.commit()
        return {"status": "ok", "settings": load_roi_settings(conn)}
    finally:
        conn.close()


@router.post("/roi/investment")
def save_single_investment(payload: RoiInvestmentItem, request: Request) -> Dict[str, Any]:
    lang = get_request_lang(request)
    key = payload.rec_key.strip()
    if not key:
        return {"status": "error", "detail": translate("be.roi.err.missing_key", lang)}
    conn = get_db()
    try:
        ensure_roi_tables(conn)
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            """
            INSERT INTO roi_investments (rec_key, label, material_cost_ft, labor_cost_ft, subsidy_ft, note, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(rec_key) DO UPDATE SET
                label = CASE WHEN excluded.label != '' THEN excluded.label ELSE roi_investments.label END,
                material_cost_ft = excluded.material_cost_ft,
                labor_cost_ft = excluded.labor_cost_ft,
                subsidy_ft = excluded.subsidy_ft,
                note = excluded.note,
                updated_at = excluded.updated_at
            """,
            (
                key,
                payload.label.strip(),
                max(0.0, float(payload.material_cost_ft)),
                max(0.0, float(payload.labor_cost_ft)),
                max(0.0, float(payload.subsidy_ft)),
                payload.note.strip(),
                now_str,
            ),
        )
        conn.commit()
        return {"status": "ok", "investments": load_roi_investments(conn)}
    finally:
        conn.close()


@router.post("/roi/investments/bulk")
def save_bulk_investments(payload: RoiInvestmentBulkPayload) -> Dict[str, Any]:
    conn = get_db()
    try:
        ensure_roi_tables(conn)
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        for item in payload.items:
            key = item.rec_key.strip()
            if not key:
                continue
            conn.execute(
                """
                INSERT INTO roi_investments (rec_key, label, material_cost_ft, labor_cost_ft, subsidy_ft, note, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(rec_key) DO UPDATE SET
                    label = CASE WHEN excluded.label != '' THEN excluded.label ELSE roi_investments.label END,
                    material_cost_ft = excluded.material_cost_ft,
                    labor_cost_ft = excluded.labor_cost_ft,
                    subsidy_ft = excluded.subsidy_ft,
                    note = excluded.note,
                    updated_at = excluded.updated_at
                """,
                (
                    key,
                    item.label.strip(),
                    max(0.0, float(item.material_cost_ft)),
                    max(0.0, float(item.labor_cost_ft)),
                    max(0.0, float(item.subsidy_ft)),
                    item.note.strip(),
                    now_str,
                ),
            )
        conn.commit()
        return {"status": "ok", "investments": load_roi_investments(conn)}
    finally:
        conn.close()
