import re
import sqlite3
import time
from typing import Any, Dict, List, Optional, Tuple
from web_ui.i18n import translate

WATER_WH_PER_L_K = 1.163  # Víz fajhője: 1.163 Wh / (liter * K)
DEFAULT_AC_SCOP = 3.6
DEFAULT_MODULATION_RATIO = 0.60  # 3/5-ös átlagos üzemi terhelés
DEFAULT_AC_CALC_MODE = "scop_house_cap"  # "scop_house_cap" | "fixed_ratio"
DEFAULT_BASE_LOAD_MODE = "auto"  # "auto" | "manual"
HOUSE_BASE_LOAD_W = 150.0  # Ház kézi / tartalék alapfogyasztása (W)

DEFAULT_FANCOIL_SPEED1_W = 18.0
DEFAULT_FANCOIL_SPEED2_W = 32.0
DEFAULT_FANCOIL_SPEED3_W = 55.0
DEFAULT_FANCOIL_SPEED = 1

VALID_AC_CALC_MODES = ("scop_house_cap", "fixed_ratio")
VALID_BASE_LOAD_MODES = ("auto", "manual")


def ensure_hvac_power_tables(conn: sqlite3.Connection) -> None:
    """Létrehozza/frissíti a ház-korlát, fancoil fokozat, klíma, elektromos fűtés és osztó-gyűjtő táblákat."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS hvac_estimation_settings (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            default_ac_scop REAL DEFAULT 3.6,
            modulation_ratio REAL DEFAULT 0.60,
            electric_duty_ratio REAL DEFAULT 1.0,
            use_house_load_cap INTEGER DEFAULT 1,
            house_base_load_w REAL DEFAULT 150.0,
            base_load_mode TEXT DEFAULT 'auto'
        )
    """)

    existing_cols = {
        r["name"]
        for r in conn.execute("PRAGMA table_info(hvac_estimation_settings)").fetchall()
    }
    if "base_load_mode" not in existing_cols:
        conn.execute("ALTER TABLE hvac_estimation_settings ADD COLUMN base_load_mode TEXT DEFAULT 'auto'")

    conn.execute("""
        INSERT OR IGNORE INTO hvac_estimation_settings (
            id, default_ac_scop, modulation_ratio, electric_duty_ratio,
            use_house_load_cap, house_base_load_w, base_load_mode
        ) VALUES (1, 3.6, 0.60, 1.0, 1, 150.0, 'auto')
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS fancoil_fan_specs (
            emitter_id INTEGER PRIMARY KEY,
            speed1_w REAL DEFAULT 18.0,
            speed2_w REAL DEFAULT 32.0,
            speed3_w REAL DEFAULT 55.0,
            default_speed INTEGER DEFAULT 1
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS ac_unit_power_specs (
            link_id INTEGER PRIMARY KEY,
            calc_mode TEXT DEFAULT 'scop_house_cap',
            scop REAL DEFAULT 3.6,
            load_ratio REAL DEFAULT 0.60
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS electric_heater_power_specs (
            link_id INTEGER PRIMARY KEY,
            manual_w REAL DEFAULT 0.0,
            level1_w REAL DEFAULT 0.0,
            level2_w REAL DEFAULT 0.0,
            level3_w REAL DEFAULT 0.0,
            level_entity_id TEXT DEFAULT ''
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS emitter_manifold_links (
            room_emitter_id INTEGER PRIMARY KEY,
            circuit_index INTEGER NOT NULL
        )
    """)
    conn.commit()


def _percentile(sorted_vals: List[float], p: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    idx = (len(sorted_vals) - 1) * max(0.0, min(1.0, float(p)))
    lo = int(idx)
    hi = min(len(sorted_vals) - 1, lo + 1)
    frac = idx - lo
    return float(sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac)


def compute_auto_house_base_load(
    conn: sqlite3.Connection,
    lookback_hours: int = 72,
    fallback_w: float = HOUSE_BASE_LOAD_W,
) -> Dict[str, Any]:
    """
    Automatikusan becsüli a nem fűtési háttérfogyasztást (W) a telemetry_snapshots mintákból.
    Elsődlegesen a fűtésmentes (hvac_power_w <= 5 W) percek 25. percentilisét használja,
    így a sütő/vízforraló/mosógép tüskéi nem húzzák el az alapfogyasztást.
    """
    cutoff = int(time.time()) - (max(6, int(lookback_hours)) * 3600)
    rows = []
    try:
        rows = conn.execute(
            """
            SELECT house_load_w, hvac_power_w
            FROM telemetry_snapshots
            WHERE ts_epoch >= ?
              AND house_load_w IS NOT NULL
              AND house_load_w > 20.0
            ORDER BY ts_epoch DESC
            """,
            (cutoff,),
        ).fetchall()
    except sqlite3.Error:
        rows = []

    quiet_vals: List[float] = []
    net_vals: List[float] = []

    for r in rows:
        hl = float(r["house_load_w"] or 0.0)
        hv = max(0.0, float(r["hvac_power_w"] or 0.0))
        net = hl - hv
        if hv <= 5.0 and hl >= 20.0:
            quiet_vals.append(hl)
        if net >= 20.0:
            net_vals.append(net)

    fb = round(max(0.0, float(fallback_w or HOUSE_BASE_LOAD_W)), 0)

    if len(quiet_vals) >= 15:
        quiet_vals.sort()
        p25 = round(max(20.0, min(3000.0, _percentile(quiet_vals, 0.25))), 0)
        return {
            "effective_w": p25,
            "computed_w": p25,
            "valid": True,
            "sample_count": len(quiet_vals),
            "total_samples": len(rows),
            "window_hours": lookback_hours,
            "method": "quiet_p25",
            "method_label": translate("ce.phys.base.quiet", n=len(quiet_vals), h=lookback_hours),
        }

    if len(net_vals) >= 15:
        net_vals.sort()
        p25 = round(max(20.0, min(3000.0, _percentile(net_vals, 0.25))), 0)
        return {
            "effective_w": p25,
            "computed_w": p25,
            "valid": True,
            "sample_count": len(net_vals),
            "total_samples": len(rows),
            "window_hours": lookback_hours,
            "method": "net_p25",
            "method_label": translate("ce.phys.base.net", n=len(net_vals), h=lookback_hours),
        }

    return {
        "effective_w": fb,
        "computed_w": None,
        "valid": False,
        "sample_count": len(quiet_vals) if quiet_vals else len(net_vals),
        "total_samples": len(rows),
        "window_hours": lookback_hours,
        "method": "fallback_manual",
        "method_label": translate("ce.phys.base.fallback", n=len(quiet_vals), w=int(fb)),
    }


def get_hvac_estimation_settings(conn: sqlite3.Connection) -> Dict[str, Any]:
    ensure_hvac_power_tables(conn)
    row = conn.execute("SELECT * FROM hvac_estimation_settings WHERE id = 1").fetchone()
    if not row:
        return {
            "default_ac_scop": DEFAULT_AC_SCOP,
            "modulation_ratio": DEFAULT_MODULATION_RATIO,
            "electric_duty_ratio": 1.0,
            "use_house_load_cap": True,
            "house_base_load_w": HOUSE_BASE_LOAD_W,
            "base_load_mode": DEFAULT_BASE_LOAD_MODE,
        }
    mode = str(row["base_load_mode"] or DEFAULT_BASE_LOAD_MODE).strip().lower()
    if mode not in VALID_BASE_LOAD_MODES:
        mode = DEFAULT_BASE_LOAD_MODE
    return {
        "default_ac_scop": round(float(row["default_ac_scop"] or DEFAULT_AC_SCOP), 2),
        "modulation_ratio": round(float(row["modulation_ratio"] or DEFAULT_MODULATION_RATIO), 2),
        "electric_duty_ratio": 1.0,
        "use_house_load_cap": bool(int(row["use_house_load_cap"] if row["use_house_load_cap"] is not None else 1)),
        "house_base_load_w": round(float(row["house_base_load_w"] if row["house_base_load_w"] is not None else HOUSE_BASE_LOAD_W), 0),
        "base_load_mode": mode,
    }


def save_hvac_estimation_settings(conn: sqlite3.Connection, payload: Dict[str, Any]) -> Dict[str, Any]:
    ensure_hvac_power_tables(conn)
    cur = get_hvac_estimation_settings(conn)

    scop = max(1.2, min(7.0, float(payload.get("default_ac_scop", cur["default_ac_scop"]))))
    mod = max(0.10, min(1.0, float(payload.get("modulation_ratio", cur["modulation_ratio"]))))
    use_cap = 1 if bool(payload.get("use_house_load_cap", cur["use_house_load_cap"])) else 0
    base_w = max(0.0, min(5000.0, float(payload.get("house_base_load_w", cur["house_base_load_w"]))))
    mode = str(payload.get("base_load_mode", cur["base_load_mode"]) or DEFAULT_BASE_LOAD_MODE).strip().lower()
    if mode not in VALID_BASE_LOAD_MODES:
        mode = DEFAULT_BASE_LOAD_MODE

    conn.execute(
        """
        UPDATE hvac_estimation_settings
        SET default_ac_scop = ?,
            modulation_ratio = ?,
            electric_duty_ratio = 1.0,
            use_house_load_cap = ?,
            house_base_load_w = ?,
            base_load_mode = ?
        WHERE id = 1
        """,
        (scop, mod, use_cap, base_w, mode),
    )
    conn.commit()
    return get_hvac_estimation_settings(conn)


def get_fancoil_fan_specs_map(conn: sqlite3.Connection) -> Dict[int, Dict[str, Any]]:
    ensure_hvac_power_tables(conn)
    rows = conn.execute("SELECT * FROM fancoil_fan_specs").fetchall()
    out: Dict[int, Dict[str, Any]] = {}
    for r in rows:
        eid = int(r["emitter_id"])
        def_spd = int(r["default_speed"] or DEFAULT_FANCOIL_SPEED)
        if def_spd not in (1, 2, 3):
            def_spd = 1
        out[eid] = {
            "emitter_id": eid,
            "speed1_w": round(max(0.0, float(r["speed1_w"] or DEFAULT_FANCOIL_SPEED1_W)), 1),
            "speed2_w": round(max(0.0, float(r["speed2_w"] or DEFAULT_FANCOIL_SPEED2_W)), 1),
            "speed3_w": round(max(0.0, float(r["speed3_w"] or DEFAULT_FANCOIL_SPEED3_W)), 1),
            "default_speed": def_spd,
        }
    return out


def save_fancoil_fan_spec(
    conn: sqlite3.Connection,
    emitter_id: int,
    speed1_w: float,
    speed2_w: float,
    speed3_w: float,
    default_speed: int = 1,
) -> Dict[str, Any]:
    ensure_hvac_power_tables(conn)
    s1 = round(max(0.0, float(speed1_w)), 1)
    s2 = round(max(0.0, float(speed2_w)), 1)
    s3 = round(max(0.0, float(speed3_w)), 1)
    ds = int(default_speed) if int(default_speed) in (1, 2, 3) else 1

    conn.execute(
        """
        INSERT INTO fancoil_fan_specs (emitter_id, speed1_w, speed2_w, speed3_w, default_speed)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(emitter_id) DO UPDATE SET
            speed1_w = excluded.speed1_w,
            speed2_w = excluded.speed2_w,
            speed3_w = excluded.speed3_w,
            default_speed = excluded.default_speed
        """,
        (int(emitter_id), s1, s2, s3, ds),
    )
    conn.commit()
    return {
        "emitter_id": int(emitter_id),
        "speed1_w": s1,
        "speed2_w": s2,
        "speed3_w": s3,
        "default_speed": ds,
    }


def get_ac_unit_specs_map(conn: sqlite3.Connection) -> Dict[int, Dict[str, Any]]:
    """Visszaadja az egységenként mentett klíma fogyasztás-számítási beállításokat (link_id -> spec)."""
    ensure_hvac_power_tables(conn)
    rows = conn.execute("SELECT * FROM ac_unit_power_specs").fetchall()
    out: Dict[int, Dict[str, Any]] = {}
    for r in rows:
        lid = int(r["link_id"])
        mode = str(r["calc_mode"] or DEFAULT_AC_CALC_MODE).strip()
        if mode not in VALID_AC_CALC_MODES:
            mode = DEFAULT_AC_CALC_MODE
        out[lid] = {
            "link_id": lid,
            "calc_mode": mode,
            "scop": round(max(1.2, min(7.0, float(r["scop"] or DEFAULT_AC_SCOP))), 2),
            "load_ratio": round(max(0.10, min(1.0, float(r["load_ratio"] or DEFAULT_MODULATION_RATIO))), 2),
        }
    return out


def save_ac_unit_spec(
    conn: sqlite3.Connection,
    link_id: int,
    calc_mode: str = DEFAULT_AC_CALC_MODE,
    scop: float = DEFAULT_AC_SCOP,
    load_ratio: float = DEFAULT_MODULATION_RATIO,
) -> Dict[str, Any]:
    ensure_hvac_power_tables(conn)
    mode = str(calc_mode or DEFAULT_AC_CALC_MODE).strip()
    if mode not in VALID_AC_CALC_MODES:
        mode = DEFAULT_AC_CALC_MODE
    sc = round(max(1.2, min(7.0, float(scop))), 2)
    lr = round(max(0.10, min(1.0, float(load_ratio))), 2)

    conn.execute(
        """
        INSERT INTO ac_unit_power_specs (link_id, calc_mode, scop, load_ratio)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(link_id) DO UPDATE SET
            calc_mode = excluded.calc_mode,
            scop = excluded.scop,
            load_ratio = excluded.load_ratio
        """,
        (int(link_id), mode, sc, lr),
    )
    conn.commit()
    return {
        "link_id": int(link_id),
        "calc_mode": mode,
        "scop": sc,
        "load_ratio": lr,
    }


def get_electric_heater_specs_map(conn: sqlite3.Connection) -> Dict[int, Dict[str, Any]]:
    """Visszaadja az elektromos hőtermelők fokozat- és kézi W beállításait (link_id -> spec)."""
    ensure_hvac_power_tables(conn)
    rows = conn.execute("SELECT * FROM electric_heater_power_specs").fetchall()
    out: Dict[int, Dict[str, Any]] = {}
    for r in rows:
        lid = int(r["link_id"])
        out[lid] = {
            "link_id": lid,
            "manual_w": round(max(0.0, float(r["manual_w"] or 0.0)), 1),
            "level1_w": round(max(0.0, float(r["level1_w"] or 0.0)), 1),
            "level2_w": round(max(0.0, float(r["level2_w"] or 0.0)), 1),
            "level3_w": round(max(0.0, float(r["level3_w"] or 0.0)), 1),
            "level_entity_id": str(r["level_entity_id"] or "").strip(),
        }
    return out


def save_electric_heater_spec(
    conn: sqlite3.Connection,
    link_id: int,
    manual_w: float = 0.0,
    level1_w: float = 0.0,
    level2_w: float = 0.0,
    level3_w: float = 0.0,
    level_entity_id: str = "",
) -> Dict[str, Any]:
    ensure_hvac_power_tables(conn)
    mw = round(max(0.0, min(20000.0, float(manual_w or 0.0))), 1)
    l1 = round(max(0.0, min(20000.0, float(level1_w or 0.0))), 1)
    l2 = round(max(0.0, min(20000.0, float(level2_w or 0.0))), 1)
    l3 = round(max(0.0, min(20000.0, float(level3_w or 0.0))), 1)
    eid = str(level_entity_id or "").strip()

    conn.execute(
        """
        INSERT INTO electric_heater_power_specs (link_id, manual_w, level1_w, level2_w, level3_w, level_entity_id)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(link_id) DO UPDATE SET
            manual_w = excluded.manual_w,
            level1_w = excluded.level1_w,
            level2_w = excluded.level2_w,
            level3_w = excluded.level3_w,
            level_entity_id = excluded.level_entity_id
        """,
        (int(link_id), mw, l1, l2, l3, eid),
    )
    conn.commit()
    return {
        "link_id": int(link_id),
        "manual_w": mw,
        "level1_w": l1,
        "level2_w": l2,
        "level3_w": l3,
        "level_entity_id": eid,
    }


def get_emitter_manifold_map(conn: sqlite3.Connection) -> Dict[int, int]:
    """Visszaadja a vízoldali hőleadók osztó-gyűjtő kör-hozzárendelését (room_emitter_id -> 1-alapú körszám)."""
    ensure_hvac_power_tables(conn)
    rows = conn.execute("SELECT room_emitter_id, circuit_index FROM emitter_manifold_links").fetchall()
    out: Dict[int, int] = {}
    for r in rows:
        c_idx = int(r["circuit_index"] or 0)
        if c_idx > 0:
            out[int(r["room_emitter_id"])] = c_idx
    return out


def save_emitter_manifold_link(
    conn: sqlite3.Connection,
    room_emitter_id: int,
    circuit_index: Optional[int],
) -> Dict[str, Any]:
    """Elmenti vagy törli egy vízoldali hőleadó (room_emitters.id) osztó-gyűjtő kör-hozzárendelését."""
    ensure_hvac_power_tables(conn)
    rid = int(room_emitter_id)
    if circuit_index is None or int(circuit_index) <= 0:
        conn.execute("DELETE FROM emitter_manifold_links WHERE room_emitter_id = ?", (rid,))
        conn.commit()
        return {"room_emitter_id": rid, "circuit_index": None}

    c_idx = int(circuit_index)
    conn.execute(
        """
        INSERT INTO emitter_manifold_links (room_emitter_id, circuit_index)
        VALUES (?, ?)
        ON CONFLICT(room_emitter_id) DO UPDATE SET
            circuit_index = excluded.circuit_index
        """,
        (rid, c_idx),
    )
    conn.commit()
    return {"room_emitter_id": rid, "circuit_index": c_idx}


def _parse_speed_token(val: Any) -> Optional[int]:
    if val is None:
        return None
    txt = str(val).strip().lower()
    if not txt or txt in ("unknown", "unavailable", "auto", "automatic", "none"):
        return None
    if txt in ("off", "0", "stop", "stopped", "ki", "idle"):
        return 0
    if txt in (
        "1", "low", "min", "quiet", "silent", "eco", "alacsony", "kis", "lassú", "lassu",
        "speed_1", "level_1", "fokozat_1", "fokozat 1", "szint_1", "szint 1", "1.",
    ):
        return 1
    if txt in (
        "2", "med", "medium", "mid", "normal", "comfort", "közepes", "kozepes",
        "speed_2", "level_2", "fokozat_2", "fokozat 2", "szint_2", "szint 2", "2.",
    ):
        return 2
    if txt in (
        "3", "high", "max", "magas", "nagy", "gyors", "turbo", "boost",
        "speed_3", "level_3", "fokozat_3", "fokozat 3", "szint_3", "szint 3", "3.",
    ):
        return 3

    m = re.match(r"^(\d+(?:[.,]\d+)?)\s*%?$", txt)
    if m:
        num = float(m.group(1).replace(",", "."))
        if num <= 0:
            return 0
        if num <= 3:
            return int(round(num))
        if num <= 39:
            return 1
        if num <= 74:
            return 2
        return 3
    return None


def parse_heater_level_token(val: Any) -> Optional[int]:
    """Kinyeri egy elektromos fűtés fokozat-entitásából az 1/2/3 fokozatot (vagy 0 ha ki)."""
    return _parse_speed_token(val)


def _is_active_entity_state(ent: Dict[str, Any]) -> bool:
    st = str(ent.get("state") or "").strip().lower()
    if st in ("on", "true", "1", "heating", "active", "running"):
        return True
    num = ent.get("num_val")
    return bool(num is not None and float(num) > 0.0)


def detect_fancoil_speed_and_power(
    paired_entities: List[Dict[str, Any]],
) -> Tuple[Optional[float], List[str], Optional[int], Optional[str]]:
    """Kiolvassa a fancoilhoz párosított fogyasztásmérőt és/vagy HA fokozat-entitást."""
    measured_w_total = 0.0
    measured_entity_ids: List[str] = []

    for ent in paired_entities:
        eid = str(ent.get("entity_id") or "")
        role = str(ent.get("role") or "")
        pw = ent.get("power_w")
        if pw is not None:
            measured_w_total += max(0.0, float(pw))
            measured_entity_ids.append(eid)
        elif role in ("fancoil_power", "power", "hvac_power") and ent.get("num_val") is not None:
            measured_w_total += max(0.0, float(ent["num_val"]))
            measured_entity_ids.append(eid)

    measured_w: Optional[float] = round(measured_w_total, 1) if measured_entity_ids else None

    relay_speed_hits: List[Tuple[int, str]] = []
    has_speed_relays = False
    for ent in paired_entities:
        eid = str(ent.get("entity_id") or "").lower()
        fname = str(ent.get("friendly_name") or "").lower()
        if not (eid.startswith("switch.") or eid.startswith("binary_sensor.") or ent.get("role") == "fancoil_relay"):
            continue
        label = f"{eid} {fname}"
        matched_spd = None
        if re.search(r"(?:speed|fokozat|seb|fan)[\s_\-]*3\b|\b(?:high|magas|max)\b", label):
            matched_spd = 3
        elif re.search(r"(?:speed|fokozat|seb|fan)[\s_\-]*2\b|\b(?:med|medium|mid|közepes|kozepes)\b", label):
            matched_spd = 2
        elif re.search(r"(?:speed|fokozat|seb|fan)[\s_\-]*1\b|\b(?:low|alacsony|min)\b", label):
            matched_spd = 1

        if matched_spd is not None:
            has_speed_relays = True
            if _is_active_entity_state(ent):
                relay_speed_hits.append((matched_spd, str(ent.get("entity_id") or "")))

    if relay_speed_hits:
        relay_speed_hits.sort(key=lambda x: x[0], reverse=True)
        return measured_w, measured_entity_ids, relay_speed_hits[0][0], relay_speed_hits[0][1]
    if has_speed_relays:
        return measured_w, measured_entity_ids, 0, None

    detected_speed: Optional[int] = None
    speed_entity_id: Optional[str] = None

    for ent in paired_entities:
        eid = str(ent.get("entity_id") or "")
        eid_low = eid.lower()
        attrs = ent.get("attributes") or {}

        if eid_low.startswith("fan."):
            st_low = str(ent.get("state") or "").strip().lower()
            if st_low == "off":
                return measured_w, measured_entity_ids, 0, eid
            for key in ("percentage", "preset_mode", "speed"):
                spd = _parse_speed_token(attrs.get(key))
                if spd is not None:
                    return measured_w, measured_entity_ids, spd, eid

        if eid_low.startswith(("select.", "input_select.", "number.", "input_number.")):
            spd = _parse_speed_token(ent.get("state"))
            if spd is not None:
                return measured_w, measured_entity_ids, spd, eid

        if eid_low.startswith("climate."):
            for key in ("fan_mode", "fan_speed", "speed", "percentage"):
                spd = _parse_speed_token(attrs.get(key))
                if spd is not None and spd > 0:
                    detected_speed = spd
                    speed_entity_id = eid
                    break

    return measured_w, measured_entity_ids, detected_speed, speed_entity_id


def compute_fancoil_fan_power(
    is_fan_running: bool,
    quantity: float,
    fan_spec: Optional[Dict[str, Any]],
    paired_entities: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Fancoil ventilátor elektromos fogyasztása: 1. Fogyasztásmérő -> 2. HA fokozat -> 3. Alap fokozat."""
    qty = max(1.0, float(quantity or 1.0))
    spec = fan_spec or {}
    s1 = round(max(0.0, float(spec.get("speed1_w", DEFAULT_FANCOIL_SPEED1_W))), 1)
    s2 = round(max(0.0, float(spec.get("speed2_w", DEFAULT_FANCOIL_SPEED2_W))), 1)
    s3 = round(max(0.0, float(spec.get("speed3_w", DEFAULT_FANCOIL_SPEED3_W))), 1)
    def_spd = int(spec.get("default_speed", DEFAULT_FANCOIL_SPEED))
    if def_spd not in (1, 2, 3):
        def_spd = 1

    speed_watts = {1: s1, 2: s2, 3: s3}
    measured_w, measured_eids, detected_spd, speed_eid = detect_fancoil_speed_and_power(paired_entities)

    if measured_w is not None:
        inferred_spd = detected_spd
        if inferred_spd is None and measured_w > 2.0:
            per_unit_w = measured_w / qty
            inferred_spd = min((1, 2, 3), key=lambda k: abs(speed_watts[k] - per_unit_w))
        return {
            "fan_power_w": round(measured_w, 1),
            "active_speed": inferred_spd if measured_w > 2.0 else 0,
            "default_speed": def_spd,
            "speed1_w": s1,
            "speed2_w": s2,
            "speed3_w": s3,
            "source": "measured_sensor",
            "source_label": translate("ce.phys.fan.meter"),
            "measured_entity_ids": measured_eids,
            "speed_entity_id": speed_eid,
        }

    if not is_fan_running:
        return {
            "fan_power_w": 0.0,
            "active_speed": 0,
            "default_speed": def_spd,
            "speed1_w": s1,
            "speed2_w": s2,
            "speed3_w": s3,
            "source": "idle",
            "source_label": translate("ce.phys.fan.idle"),
            "measured_entity_ids": [],
            "speed_entity_id": speed_eid,
        }

    if detected_spd in (1, 2, 3):
        return {
            "fan_power_w": round(speed_watts[detected_spd] * qty, 1),
            "active_speed": detected_spd,
            "default_speed": def_spd,
            "speed1_w": s1,
            "speed2_w": s2,
            "speed3_w": s3,
            "source": "ha_speed_entity",
            "source_label": translate("ce.phys.fan.ha_spd", spd=detected_spd),
            "measured_entity_ids": [],
            "speed_entity_id": speed_eid,
        }

    if detected_spd == 0:
        return {
            "fan_power_w": 0.0,
            "active_speed": 0,
            "default_speed": def_spd,
            "speed1_w": s1,
            "speed2_w": s2,
            "speed3_w": s3,
            "source": "ha_speed_entity",
            "source_label": translate("ce.phys.fan.ha_off"),
            "measured_entity_ids": [],
            "speed_entity_id": speed_eid,
        }

    return {
        "fan_power_w": round(speed_watts[def_spd] * qty, 1),
        "active_speed": def_spd,
        "default_speed": def_spd,
        "speed1_w": s1,
        "speed2_w": s2,
        "speed3_w": s3,
        "source": "default_speed",
        "source_label": translate("ce.phys.fan.default", spd=def_spd),
        "measured_entity_ids": [],
        "speed_entity_id": None,
    }


def compute_buffer_state(
    buffer_temp_c: Optional[float],
    return_temp_c: Optional[float],
    buffer_volume_l: float,
    pump_start_c: float = 34.0,
    return_min_c: float = 29.0,
    max_buffer_c: float = 80.0,
    building_loss_kw: Optional[float] = None,
    circuit_thermal_kw: Optional[float] = None,
    ambient_ref_c: float = 20.0,
    trend_c_per_h: Optional[float] = None,
) -> Dict[str, Any]:
    """Kiszámítja a puffer ténylegesen hasznosítható energiatartalékát és kazán töltését."""
    vol = max(0.0, float(buffer_volume_l or 0.0))
    usable_floor_c = max(float(pump_start_c), float(return_min_c))
    max_usable_kwh = round((vol * max(1.0, max_buffer_c - usable_floor_c) * WATER_WH_PER_L_K) / 1000.0, 2)

    if buffer_temp_c is None or vol <= 0.0:
        return {
            "usable_kwh": 0.0,
            "max_usable_kwh": max_usable_kwh,
            "usable_pct": 0.0,
            "usable_floor_c": usable_floor_c,
            "pump_active": False,
            "fancoil_enabled": False,
            "total_above_ambient_kwh": 0.0,
            "deficit_to_start_kwh": 0.0,
            "is_charging": False,
            "charge_power_kw": 0.0,
            "eta_to_usable_min": None,
            "autonomy_minutes": 0,
            "autonomy_label": translate("ce.phys.buf.no_data"),
            "status_mode": "no_data",
        }

    t_buf = float(buffer_temp_c)
    pump_active = t_buf >= float(pump_start_c)
    fancoil_enabled = pump_active and (return_temp_c is not None and float(return_temp_c) >= float(return_min_c))

    total_above_ambient_kwh = round((vol * max(0.0, t_buf - ambient_ref_c) * WATER_WH_PER_L_K) / 1000.0, 2)

    if pump_active and t_buf > usable_floor_c:
        usable_kwh = round((vol * (t_buf - usable_floor_c) * WATER_WH_PER_L_K) / 1000.0, 2)
        deficit_to_start_kwh = 0.0
    else:
        usable_kwh = 0.0
        deficit_to_start_kwh = round((vol * max(0.0, usable_floor_c - t_buf) * WATER_WH_PER_L_K) / 1000.0, 2)

    usable_pct = round(min(100.0, max(0.0, (usable_kwh / max_usable_kwh) * 100.0)), 1) if max_usable_kwh > 0 else 0.0

    charge_power_kw = 0.0
    is_charging = False
    eta_to_usable_min: Optional[int] = None

    if trend_c_per_h is not None:
        raw_trend_kw = (vol * float(trend_c_per_h) * WATER_WH_PER_L_K) / 1000.0
        if trend_c_per_h >= 0.8 and raw_trend_kw >= 0.35:
            is_charging = True
            charge_power_kw = round(raw_trend_kw, 2)
            if deficit_to_start_kwh > 0.0 and charge_power_kw > 0.1:
                eta_to_usable_min = int(round((deficit_to_start_kwh / charge_power_kw) * 60.0))

    autonomy_minutes = 0
    if usable_kwh <= 0.0:
        if is_charging and eta_to_usable_min is not None:
            status_mode = "charging_below_threshold"
            autonomy_label = translate("ce.phys.buf.charging_below", min=eta_to_usable_min, defi=f"{deficit_to_start_kwh:.2f}")
        else:
            status_mode = "below_threshold"
            autonomy_label = translate("ce.phys.buf.below", defi=f"{deficit_to_start_kwh:.2f}")
    else:
        status_mode = "charging_usable" if is_charging else "discharging_usable"
        load_kw = None
        if circuit_thermal_kw is not None and float(circuit_thermal_kw) > 0.2:
            load_kw = float(circuit_thermal_kw)
        elif building_loss_kw is not None and float(building_loss_kw) > 0.2:
            load_kw = float(building_loss_kw)

        if load_kw and load_kw > 0.05:
            autonomy_minutes = int(round((usable_kwh / load_kw) * 60.0))
            hrs, mins = divmod(autonomy_minutes, 60)
            autonomy_label = translate("ce.phys.buf.hrs_mins", h=hrs, m=mins)
        else:
            autonomy_label = translate("ce.phys.buf.standby")

    return {
        "usable_kwh": usable_kwh,
        "max_usable_kwh": max_usable_kwh,
        "usable_pct": usable_pct,
        "usable_floor_c": usable_floor_c,
        "pump_active": pump_active,
        "fancoil_enabled": fancoil_enabled,
        "total_above_ambient_kwh": total_above_ambient_kwh,
        "deficit_to_start_kwh": deficit_to_start_kwh,
        "is_charging": is_charging,
        "charge_power_kw": charge_power_kw,
        "eta_to_usable_min": eta_to_usable_min,
        "autonomy_minutes": autonomy_minutes,
        "autonomy_label": autonomy_label,
        "status_mode": status_mode,
    }


def compute_buffer_trend_c_per_h(conn: sqlite3.Connection, lookback_minutes: int = 15) -> Optional[float]:
    """Kiszámolja a puffer hőmérsékletének változási sebességét (°C/óra) az utolsó N perc mintáiból."""
    rows = conn.execute(
        """
        SELECT ts_epoch, buffer_temp
        FROM telemetry_snapshots
        WHERE buffer_temp IS NOT NULL
        ORDER BY ts_epoch DESC
        LIMIT 30
        """
    ).fetchall()
    if len(rows) < 2:
        return None

    newest = rows[0]
    target_epoch = int(newest["ts_epoch"]) - (lookback_minutes * 60)

    oldest = rows[-1]
    for r in rows[1:]:
        if int(r["ts_epoch"]) <= target_epoch:
            oldest = r
            break

    dt_h = (int(newest["ts_epoch"]) - int(oldest["ts_epoch"])) / 3600.0
    if dt_h < (2.0 / 60.0):
        return None

    return round((float(newest["buffer_temp"]) - float(oldest["buffer_temp"])) / dt_h, 2)


def compute_interlock_labels(
    pump_active: bool,
    return_temp_c: Optional[float],
    return_min_c: float = 29.0,
) -> Dict[str, Any]:
    """Fancoil / hőleadó retesz fizikai állapota. Álló szivattyúnál NEM enged nyugalmi hőleadást."""
    if not pump_active:
        return {
            "fancoil_state": "stopped_no_flow",
            "fancoil_label": translate("ce.phys.ilk.no_flow"),
            "allow_passive_emission": False,
            "allow_active_emission": False,
        }

    if return_temp_c is not None and float(return_temp_c) >= float(return_min_c):
        return {
            "fancoil_state": "active",
            "fancoil_label": translate("ce.phys.ilk.active"),
            "allow_passive_emission": True,
            "allow_active_emission": True,
        }

    return {
        "fancoil_state": "passive_only",
        "fancoil_label": translate("ce.phys.ilk.passive"),
        "allow_passive_emission": True,
        "allow_active_emission": False,
    }


def estimate_cop_for_outdoor_temp(scop: float, outdoor_temp_c: Optional[float]) -> float:
    base_scop = float(scop) if (scop and float(scop) > 1.2) else DEFAULT_AC_SCOP
    if outdoor_temp_c is None:
        return round(base_scop, 2)
    adj = base_scop - (7.0 - float(outdoor_temp_c)) * 0.09
    return round(max(1.8, min(base_scop * 1.15, adj)), 2)


def _estimate_cop_for_outdoor_temp(scop: float, outdoor_temp_c: Optional[float]) -> float:
    return estimate_cop_for_outdoor_temp(scop, outdoor_temp_c)


def estimate_eer_for_outdoor_temp(scop: float, outdoor_temp_c: Optional[float]) -> float:
    """Hűtési hatékonyság (EER) becslése külső hőmérséklet alapján klímákhoz."""
    base_scop = float(scop) if (scop and float(scop) > 1.2) else DEFAULT_AC_SCOP
    base_eer = max(2.4, min(6.5, base_scop * 1.12))
    if outdoor_temp_c is None:
        return round(base_eer, 2)
    adj = base_eer - max(0.0, float(outdoor_temp_c) - 25.0) * 0.08
    return round(max(2.0, min(base_eer * 1.2, adj)), 2)


def compute_local_generators_power(
    units: List[Dict[str, Any]],
    outdoor_temp_c: Optional[float] = None,
    house_load_w: Optional[float] = None,
    house_base_load_w: float = HOUSE_BASE_LOAD_W,
    fancoil_fan_power_w: float = 0.0,
    ac_specs_map: Optional[Dict[int, Dict[str, Any]]] = None,
    default_settings: Optional[Dict[str, Any]] = None,
    electric_specs_map: Optional[Dict[int, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Egységenkénti villamos-, fűtési és hűtési teljesítmény számítás helyi hőtermelőkhöz:
    - Valódi HA mérő mindig elsődleges (fűtésnél fűtési áram, hűtésnél hűtési áram).
    - Direkt elektromos fűtések (befújó, infrapanel, konvektor):
        1. Valós HA wattmérő (ha van)
        2. Élő fokozat-segédentitás (vagy termosztát fan_mode) + beállított fokozat W -> automatikusan felülírja a manuális/névleges értéket
        3. Manuális W (ha be van állítva)
        4. Fix 100% névleges teljesítmény
    - Klímák: egységenként 'scop_house_cap' vagy 'fixed_ratio' (fűtésnél COP, hűtésnél EER alapon).
    """
    specs_map = ac_specs_map or {}
    elec_specs_map = electric_specs_map or {}
    cfg = default_settings or {}
    fallback_scop = float(cfg.get("default_ac_scop") or DEFAULT_AC_SCOP)
    fallback_ratio = float(cfg.get("modulation_ratio") or DEFAULT_MODULATION_RATIO)
    fallback_mode = "scop_house_cap" if bool(cfg.get("use_house_load_cap", True)) else "fixed_ratio"

    results_by_link: Dict[int, Dict[str, Any]] = {}
    capped_ac_candidates: List[Dict[str, Any]] = []
    known_electric_w = max(0.0, float(fancoil_fan_power_w or 0.0))

    for u in units:
        link_id = int(u.get("link_id") or -1)
        kind = str(u.get("kind") or "ac").lower()
        nom_kw = max(0.0, float(u.get("nominal_kw") or 0.0))
        qty = max(1.0, float(u.get("quantity") or 1.0))
        is_cooling = bool(u.get("is_cooling"))
        has_ctrl = bool(u.get("has_ctrl"))
        is_heating = bool(u.get("is_heating")) and not is_cooling
        has_meter = bool(u.get("has_power_meter"))
        measured_w = max(0.0, float(u.get("measured_w") or 0.0)) if has_meter else None
        detected_level = u.get("detected_level")
        detected_level_source = str(u.get("detected_level_source") or "").strip()

        if kind == "boiler":
            results_by_link[link_id] = {
                "elec_w": 0.0,
                "elec_kw": 0.0,
                "heating_elec_w": 0.0,
                "cooling_elec_w": 0.0,
                "thermal_kw": 0.0,
                "cooling_kw": 0.0,
                "is_cooling": False,
                "source": "boiler",
                "source_label": translate("ce.phys.gen.boiler"),
                "is_estimated": False,
                "calc_mode": "boiler",
                "active_level": None,
            }
            continue

        ac_spec = specs_map.get(link_id) or {}
        unit_mode = str(ac_spec.get("calc_mode") or fallback_mode)
        if unit_mode not in VALID_AC_CALC_MODES:
            unit_mode = fallback_mode
        unit_scop = float(ac_spec.get("scop") or u.get("default_scop") or fallback_scop)
        unit_ratio = float(ac_spec.get("load_ratio") or fallback_ratio)
        unit_cop = _estimate_cop_for_outdoor_temp(unit_scop, outdoor_temp_c)
        unit_eer = estimate_eer_for_outdoor_temp(unit_scop, outdoor_temp_c)

        if has_meter and measured_w is not None:
            elec_w = round(measured_w, 1)
            elec_kw = round(elec_w / 1000.0, 3)
            cooling_elec_w = 0.0
            cooling_kw = 0.0
            # Hűtés és készenléti (standby) fogyasztás NEM számíthat fűtési hőnek
            if is_cooling:
                therm_kw = 0.0
                heating_elec_w = 0.0
                cooling_elec_w = elec_w if elec_w > 25.0 else 0.0
                cooling_kw = round((cooling_elec_w / 1000.0) * unit_eer, 2) if cooling_elec_w > 0.0 else 0.0
                src_label = translate("ce.phys.gen.meter_cool") if cooling_elec_w > 0.0 else translate("ce.phys.gen.meter_cool_standby")
            elif kind == "ac":
                ac_active_heating = (is_heating and elec_w > 25.0) or ((not has_ctrl) and elec_w > 40.0)
                therm_kw = round(elec_kw * unit_cop, 2) if ac_active_heating else 0.0
                heating_elec_w = elec_w if ac_active_heating else 0.0
                src_label = translate("ce.phys.gen.meter") if ac_active_heating else translate("ce.phys.gen.meter_standby")
            else:
                el_active_heating = (is_heating and elec_w > 15.0) or ((not has_ctrl) and elec_w > 25.0)
                therm_kw = round(elec_kw, 2) if el_active_heating else 0.0
                heating_elec_w = elec_w if el_active_heating else 0.0
                src_label = translate("ce.phys.gen.meter") if el_active_heating else translate("ce.phys.gen.meter_standby")

            known_electric_w += elec_w
            results_by_link[link_id] = {
                "elec_w": elec_w,
                "elec_kw": round(elec_kw, 2),
                "heating_elec_w": heating_elec_w,
                "cooling_elec_w": cooling_elec_w,
                "thermal_kw": therm_kw,
                "cooling_kw": cooling_kw,
                "is_cooling": is_cooling,
                "source": "measured_sensor",
                "source_label": src_label,
                "is_estimated": False,
                "calc_mode": unit_mode,
                "cop": unit_cop if kind == "ac" else 1.0,
                "eer": unit_eer if kind == "ac" else 1.0,
                "active_level": detected_level if therm_kw > 0.0 else None,
            }
            continue

        if kind == "electric":
            e_spec = elec_specs_map.get(link_id) or {}
            manual_w = max(0.0, float(e_spec.get("manual_w") or 0.0))
            level_watts = {
                1: max(0.0, float(e_spec.get("level1_w") or 0.0)),
                2: max(0.0, float(e_spec.get("level2_w") or 0.0)),
                3: max(0.0, float(e_spec.get("level3_w") or 0.0)),
            }

            if not is_heating:
                results_by_link[link_id] = {
                    "elec_w": 0.0,
                    "elec_kw": 0.0,
                    "heating_elec_w": 0.0,
                    "cooling_elec_w": 0.0,
                    "thermal_kw": 0.0,
                    "cooling_kw": 0.0,
                    "is_cooling": False,
                    "source": "idle",
                    "source_label": translate("ce.phys.fan.idle"),
                    "is_estimated": False,
                    "calc_mode": "ha_level" if any(v > 0 for v in level_watts.values()) else "fixed_nominal",
                    "cop": 1.0,
                    "active_level": None,
                }
                continue

            # 1. Élő fokozat-entitás (vagy termosztát fan_mode) + konfigurált fokozat-W -> automatikusan felülírja a manuális/névleges W-ot
            if detected_level in (1, 2, 3) and level_watts.get(int(detected_level), 0.0) > 0.0:
                lvl = int(detected_level)
                elec_w = round(level_watts[lvl] * qty, 1)
                elec_kw = round(elec_w / 1000.0, 2)
                known_electric_w += elec_w
                src_code = "ha_level_entity" if detected_level_source == "ha_level_entity" else "climate_fan_mode"
                src_lbl = (
                    translate("ce.phys.gen.ha_lvl", lvl=lvl)
                    if detected_level_source == "ha_level_entity"
                    else translate("ce.phys.gen.therm_lvl", lvl=lvl)
                )
                results_by_link[link_id] = {
                    "elec_w": elec_w,
                    "elec_kw": elec_kw,
                    "heating_elec_w": elec_w,
                    "cooling_elec_w": 0.0,
                    "thermal_kw": elec_kw,
                    "cooling_kw": 0.0,
                    "is_cooling": False,
                    "source": src_code,
                    "source_label": src_lbl,
                    "is_estimated": True,
                    "calc_mode": "ha_level",
                    "cop": 1.0,
                    "active_level": lvl,
                }
                continue

            if detected_level == 0 and any(v > 0 for v in level_watts.values()):
                results_by_link[link_id] = {
                    "elec_w": 0.0,
                    "elec_kw": 0.0,
                    "heating_elec_w": 0.0,
                    "cooling_elec_w": 0.0,
                    "thermal_kw": 0.0,
                    "cooling_kw": 0.0,
                    "is_cooling": False,
                    "source": "ha_level_entity",
                    "source_label": translate("ce.phys.gen.ha_lvl_off"),
                    "is_estimated": False,
                    "calc_mode": "ha_level",
                    "cop": 1.0,
                    "active_level": 0,
                }
                continue

            # 2. Tartalék: manuális fix W (ha meg van adva)
            if manual_w > 0.0:
                elec_w = round(manual_w * qty, 1)
                elec_kw = round(elec_w / 1000.0, 2)
                known_electric_w += elec_w
                results_by_link[link_id] = {
                    "elec_w": elec_w,
                    "elec_kw": elec_kw,
                    "heating_elec_w": elec_w,
                    "cooling_elec_w": 0.0,
                    "thermal_kw": elec_kw,
                    "cooling_kw": 0.0,
                    "is_cooling": False,
                    "source": "manual_fixed_w",
                    "source_label": translate("ce.phys.gen.manual_w", w=int(round(manual_w))),
                    "is_estimated": True,
                    "calc_mode": "manual_fixed_w",
                    "cop": 1.0,
                    "active_level": detected_level if detected_level in (1, 2, 3) else None,
                }
                continue

            # 3. Tartalék: névleges teljesítmény (100%)
            if nom_kw <= 0.0:
                results_by_link[link_id] = {
                    "elec_w": 0.0,
                    "elec_kw": 0.0,
                    "heating_elec_w": 0.0,
                    "cooling_elec_w": 0.0,
                    "thermal_kw": 0.0,
                    "cooling_kw": 0.0,
                    "is_cooling": False,
                    "source": "idle",
                    "source_label": translate("ce.phys.fan.idle"),
                    "is_estimated": False,
                    "calc_mode": "fixed_nominal",
                    "cop": 1.0,
                    "active_level": None,
                }
                continue

            elec_w = round(nom_kw * 1000.0, 1)
            known_electric_w += elec_w
            results_by_link[link_id] = {
                "elec_w": elec_w,
                "elec_kw": round(nom_kw, 2),
                "heating_elec_w": elec_w,
                "cooling_elec_w": 0.0,
                "thermal_kw": round(nom_kw, 2),
                "cooling_kw": 0.0,
                "is_cooling": False,
                "source": "fixed_nominal",
                "source_label": translate("ce.phys.gen.fixed_nom"),
                "is_estimated": True,
                "calc_mode": "fixed_nominal",
                "cop": 1.0,
                "active_level": detected_level if detected_level in (1, 2, 3) else None,
            }
            continue

        # Klíma (AC): sem fűtés, sem hűtés (vagy nincs névleges teljesítmény)
        if (not is_heating and not is_cooling) or nom_kw <= 0.0:
            results_by_link[link_id] = {
                "elec_w": 0.0,
                "elec_kw": 0.0,
                "heating_elec_w": 0.0,
                "cooling_elec_w": 0.0,
                "thermal_kw": 0.0,
                "cooling_kw": 0.0,
                "is_cooling": False,
                "source": "idle",
                "source_label": translate("ce.phys.fan.idle"),
                "is_estimated": False,
                "calc_mode": unit_mode,
                "cop": unit_cop,
                "eer": unit_eer,
                "active_level": None,
            }
            continue

        eff_factor = unit_eer if is_cooling else unit_cop
        raw_elec_w = ((nom_kw * 1000.0) / eff_factor) * unit_ratio

        if unit_mode == "fixed_ratio":
            elec_w = round(raw_elec_w, 1)
            elec_kw = elec_w / 1000.0
            known_electric_w += elec_w
            if is_cooling:
                results_by_link[link_id] = {
                    "elec_w": elec_w,
                    "elec_kw": round(elec_kw, 2),
                    "heating_elec_w": 0.0,
                    "cooling_elec_w": elec_w,
                    "thermal_kw": 0.0,
                    "cooling_kw": round(elec_kw * unit_eer, 2),
                    "is_cooling": True,
                    "source": "fixed_ratio",
                    "source_label": translate("ce.phys.gen.cool_eer", eer=f"{unit_eer:.1f}", pct=int(round(unit_ratio * 100))),
                    "is_estimated": True,
                    "calc_mode": "fixed_ratio",
                    "cop": unit_cop,
                    "eer": unit_eer,
                    "active_level": None,
                }
            else:
                results_by_link[link_id] = {
                    "elec_w": elec_w,
                    "elec_kw": round(elec_kw, 2),
                    "heating_elec_w": elec_w,
                    "cooling_elec_w": 0.0,
                    "thermal_kw": round(elec_kw * unit_cop, 2),
                    "cooling_kw": 0.0,
                    "is_cooling": False,
                    "source": "fixed_ratio",
                    "source_label": translate("ce.phys.gen.fix_scop", scop=f"{unit_scop:.1f}", pct=int(round(unit_ratio * 100))),
                    "is_estimated": True,
                    "calc_mode": "fixed_ratio",
                    "cop": unit_cop,
                    "eer": unit_eer,
                    "active_level": None,
                }
        else:
            capped_ac_candidates.append({
                "link_id": link_id,
                "raw_elec_w": raw_elec_w,
                "unit_scop": unit_scop,
                "unit_ratio": unit_ratio,
                "unit_cop": unit_cop,
                "unit_eer": unit_eer,
                "is_cooling": is_cooling,
            })

    if capped_ac_candidates:
        raw_sum_w = sum(c["raw_elec_w"] for c in capped_ac_candidates)
        has_house_meter = house_load_w is not None and float(house_load_w) > 50.0
        scale = 1.0
        was_capped = False

        if has_house_meter:
            available_w = max(0.0, float(house_load_w) - float(house_base_load_w or 0.0) - known_electric_w)
            if raw_sum_w > available_w and raw_sum_w > 0.0:
                scale = available_w / raw_sum_w
                was_capped = True

        for c in capped_ac_candidates:
            elec_w = round(c["raw_elec_w"] * scale, 1)
            elec_kw = elec_w / 1000.0
            c_cool = bool(c.get("is_cooling"))
            if not has_house_meter:
                src = "estimated_ratio_no_house_meter"
                lbl = (
                    translate("ce.phys.gen.cool_eer_no_hm", eer=f"{c['unit_eer']:.1f}", pct=int(round(c["unit_ratio"] * 100)))
                    if c_cool
                    else translate("ce.phys.gen.scop_no_hm", scop=f"{c['unit_scop']:.1f}", pct=int(round(c["unit_ratio"] * 100)))
                )
            elif was_capped:
                src = "estimated_house_capped"
                lbl = translate("ce.phys.gen.cool_cap") if c_cool else translate("ce.phys.gen.scop_cap")
            else:
                src = "estimated_scop_house_verified"
                lbl = (
                    translate("ce.phys.gen.cool_ok", eer=f"{c['unit_eer']:.1f}")
                    if c_cool
                    else translate("ce.phys.gen.scop_ok", scop=f"{c['unit_scop']:.1f}")
                )

            results_by_link[c["link_id"]] = {
                "elec_w": elec_w,
                "elec_kw": round(elec_kw, 2),
                "heating_elec_w": 0.0 if c_cool else elec_w,
                "cooling_elec_w": elec_w if c_cool else 0.0,
                "thermal_kw": 0.0 if c_cool else round(elec_kw * c["unit_cop"], 2),
                "cooling_kw": round(elec_kw * c["unit_eer"], 2) if c_cool else 0.0,
                "is_cooling": c_cool,
                "source": src,
                "source_label": lbl,
                "is_estimated": True,
                "calc_mode": "scop_house_cap",
                "cop": c["unit_cop"],
                "eer": c["unit_eer"],
                "active_level": None,
            }

    total_elec_w = round(sum(r["elec_w"] for r in results_by_link.values()), 1)
    total_heating_elec_w = round(sum(r.get("heating_elec_w", 0.0) for r in results_by_link.values()), 1)
    total_cooling_elec_w = round(sum(r.get("cooling_elec_w", 0.0) for r in results_by_link.values()), 1)
    total_thermal_kw = round(sum(r["thermal_kw"] for r in results_by_link.values()), 2)
    total_cooling_kw = round(sum(r.get("cooling_kw", 0.0) for r in results_by_link.values()), 2)
    any_estimated = any(r["is_estimated"] and r["elec_w"] > 0 for r in results_by_link.values())
    any_measured = any(r["source"] == "measured_sensor" and r["elec_w"] > 0 for r in results_by_link.values())

    if total_elec_w <= 0.0:
        agg_source = "idle"
        agg_label = translate("ce.phys.fan.idle")
    elif any_measured and not any_estimated:
        agg_source = "measured_sensor"
        agg_label = translate("ce.phys.gen.meter")
    elif any_measured and any_estimated:
        agg_source = "mixed"
        agg_label = translate("ce.phys.gen.mixed")
    else:
        agg_source = "per_unit_estimated"
        agg_label = translate("ce.phys.gen.per_unit")

    return {
        "by_link": results_by_link,
        "total_elec_w": total_elec_w,
        "total_elec_kw": round(total_elec_w / 1000.0, 2),
        "total_heating_elec_w": total_heating_elec_w,
        "total_cooling_elec_w": total_cooling_elec_w,
        "total_thermal_kw": total_thermal_kw,
        "total_cooling_kw": total_cooling_kw,
        "source": agg_source,
        "source_label": agg_label,
        "is_estimated": any_estimated,
    }
