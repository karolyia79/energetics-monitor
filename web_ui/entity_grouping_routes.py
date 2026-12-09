import sqlite3
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Request
from pydantic import BaseModel
from core_engine.param_calibrator import DB_PATH, ensure_opening_schema
from web_ui.i18n import get_request_lang, translate

router = APIRouter(prefix="/api/entities", tags=["Entity Grouping"])

DEFAULT_SYSTEM_GROUPS = [
    "Napenergia",
    "Kazánház",
    "Alapadat",
    "Hálózati mérő",
    "Közművek / Mérők",
]

GENERATOR_TYPE_LABELS = {
    "ac": "Klíma",
    "air_conditioner": "Klíma",
    "heat_pump": "Hőszivattyú",
    "wood_boiler": "Vegyes/Fatüzelésű kazán",
    "gas_boiler": "Gázkazán",
    "electric_boiler": "Elektromos kazán",
    "pellet_boiler": "Pellet kazán",
    "electric_convector": "Elektromos konvektor",
    "infrared_panel": "Infrapanel",
    "electric_fan": "Elektromos befújós",
    "electric_heater": "Elektromos befújós",
    "electric_fan_heater": "Elektromos befújós",
    "fireplace": "Kandalló / Cserépkályha",
}

CENTRAL_GENERATOR_CATEGORIES = {
    "gas_boiler",
    "wood_boiler",
    "electric_boiler",
    "pellet_boiler",
    "heat_pump",
}

EMITTER_TYPE_LABELS = {
    "radiator": "Radiátor",
    "fancoil": "Fancoil",
    "fan_coil": "Fancoil",
    "underfloor": "Padlófűtés",
    "floor_heating": "Padlófűtés",
    "wall_heating": "Falfűtés",
    "ceiling_heating": "Mennyezetfűtés",
}


def _get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=30000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def ensure_entity_grouping_schema(conn: sqlite3.Connection) -> None:
    cols = [r[1] for r in conn.execute("PRAGMA table_info(monitored_entities)").fetchall()]
    if "target_type" not in cols:
        conn.execute("ALTER TABLE monitored_entities ADD COLUMN target_type TEXT DEFAULT ''")
    if "target_id" not in cols:
        conn.execute("ALTER TABLE monitored_entities ADD COLUMN target_id INTEGER DEFAULT NULL")

    conn.execute(
        "UPDATE monitored_entities SET group_name = 'Napenergia' WHERE LOWER(TRIM(COALESCE(group_name, ''))) = 'solar'"
    )
    conn.commit()


def normalize_group_name(conn: sqlite3.Connection, raw_group: Optional[str]) -> str:
    cleaned = (raw_group or "").strip()
    if not cleaned:
        return ""
    if cleaned.lower() == "solar":
        return "Napenergia"

    canonical_pool: List[str] = list(DEFAULT_SYSTEM_GROUPS)

    for r in conn.execute("SELECT name FROM rooms WHERE name IS NOT NULL AND TRIM(name) != ''").fetchall():
        canonical_pool.append(str(r["name"]).strip())

    for r in conn.execute(
        "SELECT DISTINCT group_name FROM monitored_entities WHERE group_name IS NOT NULL AND TRIM(group_name) != ''"
    ).fetchall():
        canonical_pool.append(str(r["group_name"]).strip())

    low = cleaned.lower()
    for candidate in canonical_pool:
        if candidate.lower() == low:
            return candidate
    return cleaned


def _format_emitter_category(row_dict: Dict[str, Any], lang: str = "hu") -> str:
    raw = str(
        row_dict.get("category")
        or row_dict.get("emitter_type")
        or row_dict.get("type")
        or ""
    ).strip()
    if not raw:
        name_low = str(row_dict.get("name") or "").lower()
        if "fancoil" in name_low or "fan-coil" in name_low:
            return translate("be.eg.em.fancoil", lang)
        if "padló" in name_low or "underfloor" in name_low:
            return translate("be.eg.em.underfloor", lang)
        return translate("be.eg.em.radiator", lang)
    low = raw.lower()
    if low in EMITTER_TYPE_LABELS:
        return translate(f"be.eg.em.{low}", lang, default=EMITTER_TYPE_LABELS[low])
    return raw


def _resolve_generator_category_code(row_dict: Dict[str, Any]) -> str:
    """Elsődlegesen a category mező alapján azonosítja a hőtermelő típusát."""
    return str(
        row_dict.get("category")
        or row_dict.get("generator_type")
        or row_dict.get("type")
        or ""
    ).strip().lower()


def _format_generator_category(row_dict: Dict[str, Any], lang: str = "hu") -> str:
    raw = _resolve_generator_category_code(row_dict)
    if not raw:
        return translate("be.eg.gen.default", lang)
    if raw in GENERATOR_TYPE_LABELS:
        return translate(f"be.eg.gen.{raw}", lang, default=GENERATOR_TYPE_LABELS[raw])
    return raw


def _is_central_generator(row_dict: Dict[str, Any]) -> bool:
    scope = str(
        row_dict.get("scope")
        or row_dict.get("location")
        or row_dict.get("placement")
        or ""
    ).strip().lower()
    if scope in ("central", "központi", "kozponti"):
        return True
    if scope in ("room", "helyiség", "helyiseg"):
        return False
    if row_dict.get("is_central") in (1, True, "1"):
        return True
    cat_code = _resolve_generator_category_code(row_dict)
    return cat_code in CENTRAL_GENERATOR_CATEGORIES


class EntityGroupingUpdateItem(BaseModel):
    entity_id: str
    friendly_name: Optional[str] = None
    role: str = "ignore"
    group_name: str = ""
    unit: Optional[str] = ""
    target_type: Optional[str] = ""
    target_id: Optional[int] = None


class EntityGroupingBulkPayload(BaseModel):
    items: List[EntityGroupingUpdateItem]


@router.get("/grouping-metadata")
def get_grouping_metadata(request: Request):
    lang = get_request_lang(request)
    conn = _get_db()
    try:
        ensure_entity_grouping_schema(conn)
        ensure_opening_schema(conn)

        rooms = [
            {"id": int(r["id"]), "name": str(r["name"]).strip()}
            for r in conn.execute("SELECT id, name FROM rooms ORDER BY id").fetchall()
            if r["name"]
        ]
        rooms_by_id = {rm["id"]: rm["name"] for rm in rooms}

        seen_lower = set()
        groups: List[str] = []

        def add_grp(g: str) -> None:
            val = (g or "").strip()
            if val and val.lower() not in seen_lower:
                seen_lower.add(val.lower())
                groups.append(val)

        for sys_g in DEFAULT_SYSTEM_GROUPS:
            add_grp(sys_g)
        for rm in rooms:
            add_grp(rm["name"])
        for row in conn.execute(
            "SELECT DISTINCT group_name FROM monitored_entities WHERE group_name IS NOT NULL ORDER BY group_name"
        ).fetchall():
            add_grp(str(row["group_name"]))

        # Hőleadók törzsadatok beolvasása
        emitters_map: Dict[int, Dict[str, Any]] = {}
        try:
            for r in conn.execute("SELECT * FROM heat_emitters ORDER BY id").fetchall():
                rd = dict(r)
                emitters_map[int(rd["id"])] = rd
        except sqlite3.Error:
            pass

        # Hőtermelők törzsadatok beolvasása
        generators_map: Dict[int, Dict[str, Any]] = {}
        try:
            for r in conn.execute("SELECT * FROM heat_generators ORDER BY id").fetchall():
                rd = dict(r)
                generators_map[int(rd["id"])] = rd
        except sqlite3.Error:
            pass

        # Helyiségekhez rendelt hőleadók
        room_emitters: List[Dict[str, Any]] = []
        try:
            for r in conn.execute("SELECT * FROM room_emitters ORDER BY room_id, id").fetchall():
                rd = dict(r)
                rid = int(rd["room_id"])
                em_id = int(rd["emitter_id"])
                em_def = emitters_map.get(em_id, {})
                cat_lbl = _format_emitter_category(em_def, lang=lang)
                em_name = str(em_def.get("name") or translate("be.eg.fallback.emitter", lang, id=em_id))
                qty = int(float(rd.get("quantity") or 1))
                kw = em_def.get("power_kw") or 0
                room_emitters.append({
                    "target_type": "room_emitter",
                    "target_id": int(rd["id"]),
                    "emitter_id": em_id,
                    "room_id": rid,
                    "room_name": rooms_by_id.get(rid, ""),
                    "label": f"{cat_lbl}: {em_name} ({qty}×, {kw} kW)",
                })
        except sqlite3.Error:
            pass

        # Helyiségekhez rendelt helyi hőtermelők
        room_generators: List[Dict[str, Any]] = []
        try:
            for r in conn.execute("SELECT * FROM room_generators ORDER BY room_id, id").fetchall():
                rd = dict(r)
                rid = int(rd["room_id"])
                gen_id = int(rd["generator_id"])
                gen_def = generators_map.get(gen_id, {})
                cat_lbl = _format_generator_category(gen_def, lang=lang)
                gen_name = str(gen_def.get("name") or translate("be.eg.fallback.generator", lang, id=gen_id))
                qty = int(float(rd.get("quantity") or 1))
                kw = gen_def.get("power_kw") or 0
                room_generators.append({
                    "target_type": "room_generator",
                    "target_id": int(rd["id"]),
                    "generator_id": gen_id,
                    "category": _resolve_generator_category_code(gen_def),
                    "room_id": rid,
                    "room_name": rooms_by_id.get(rid, ""),
                    "label": f"{cat_lbl}: {gen_name} ({qty}×, {kw} kW)",
                })
        except sqlite3.Error:
            pass

        # Helyiségek nyílászárói (ablakok, ajtók, garázsajtók és dupla nyílászárók) a nyitásérzékelők párosításához
        room_openings: List[Dict[str, Any]] = []
        try:
            has_ro = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='room_openings'"
            ).fetchone()
            has_wt = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='window_types'"
            ).fetchone()

            if has_ro and has_wt:
                rows = conn.execute("""
                    SELECT ro.id, ro.room_id, ro.window_type_id, ro.quantity, ro.note,
                           ro.opening_type AS ro_opening_type,
                           ro.secondary_window_type_id, ro.air_gap_mode,
                           wt.name AS wt_name,
                           wt.opening_type AS wt_opening_type,
                           wt.area_m2 AS wt_area_m2,
                           wt.width_cm AS wt_width_cm,
                           wt.height_cm AS wt_height_cm,
                           wt2.name AS secondary_wt_name
                    FROM room_openings ro
                    LEFT JOIN window_types wt ON ro.window_type_id = wt.id
                    LEFT JOIN window_types wt2 ON ro.secondary_window_type_id = wt2.id
                    ORDER BY ro.room_id, ro.id
                """).fetchall()

                for r in rows:
                    rd = dict(r)
                    rid_raw = rd.get("room_id")
                    if rid_raw is None:
                        continue
                    rid = int(rid_raw)

                    op_type = str(
                        rd.get("wt_opening_type") or rd.get("ro_opening_type") or "window"
                    ).strip().lower()
                    if op_type in ("garage", "garazsajto", "garázsajtó"):
                        op_type = "garage_door"

                    base_name = str(rd.get("wt_name") or translate("be.eg.fallback.opening", lang, id=rd["id"])).strip()
                    sec_name = str(rd.get("secondary_wt_name") or "").strip()
                    is_double = bool(sec_name)
                    if is_double:
                        display_name = translate("be.eg.op.double", lang, base=base_name, sec=sec_name)
                    else:
                        display_name = base_name

                    name_blob = f"{op_type} {display_name}".lower()
                    is_garage = (op_type == "garage_door") or ("garázs" in name_blob) or ("garazs" in name_blob)
                    is_door = is_garage or (op_type == "door") or any(
                        k in name_blob for k in ("ajtó", "ajto", "door", "erkély", "terasz")
                    )

                    if is_garage:
                        icon = "🚗"
                        kind_lbl = translate("be.eg.op.garage_door", lang)
                    elif is_door:
                        icon = "🚪"
                        kind_lbl = translate("be.eg.op.door", lang)
                    else:
                        icon = "🪟"
                        kind_lbl = translate("be.eg.op.window", lang)

                    area = rd.get("wt_area_m2")
                    if (not area or float(area) <= 0) and rd.get("wt_width_cm") and rd.get("wt_height_cm"):
                        area = round((float(rd["wt_width_cm"]) / 100.0) * (float(rd["wt_height_cm"]) / 100.0), 2)
                    else:
                        area = round(float(area), 2) if area else None

                    qty = int(float(rd.get("quantity") or 1))
                    note = str(rd.get("note") or "").strip()

                    details: List[str] = []
                    if qty > 1:
                        details.append(f"{qty}×")
                    if area:
                        details.append(f"{area} m²")
                    if note:
                        details.append(note)
                    detail_txt = f" ({', '.join(details)})" if details else ""

                    room_openings.append({
                        "target_type": "room_opening",
                        "target_id": int(rd["id"]),
                        "room_id": rid,
                        "room_name": rooms_by_id.get(rid, ""),
                        "opening_type": op_type,
                        "is_door": is_door,
                        "is_garage_door": is_garage,
                        "is_double": is_double,
                        "label": f"{icon} {kind_lbl}: {display_name}{detail_txt}",
                    })
        except sqlite3.Error:
            pass

        # Összes definiált hőleadó és hőtermelő
        central_generators: List[Dict[str, Any]] = []
        all_catalog_devices: List[Dict[str, Any]] = []

        for em_id, em_def in emitters_map.items():
            cat_lbl = _format_emitter_category(em_def, lang=lang)
            em_name = str(em_def.get("name") or translate("be.eg.fallback.emitter", lang, id=em_id))
            kw = em_def.get("power_kw") or 0
            all_catalog_devices.append({
                "target_type": "heat_emitter",
                "target_id": em_id,
                "label": f"{cat_lbl}: {em_name} ({kw} kW)",
            })

        for gen_id, gen_def in generators_map.items():
            cat_code = _resolve_generator_category_code(gen_def)
            cat_lbl = _format_generator_category(gen_def, lang=lang)
            gen_name = str(gen_def.get("name") or translate("be.eg.fallback.generator", lang, id=gen_id))
            kw = gen_def.get("power_kw") or 0
            item_obj = {
                "target_type": "heat_generator",
                "target_id": gen_id,
                "category": cat_code,
                "scope": str(gen_def.get("scope") or "").strip().lower(),
                "label": f"{cat_lbl}: {gen_name} ({kw} kW)",
            }
            all_catalog_devices.append(item_obj)
            if _is_central_generator(gen_def):
                central_generators.append(item_obj)

        # Gépészeti komponensek
        hvac_components: List[Dict[str, Any]] = []
        try:
            for r in conn.execute("SELECT * FROM hvac_components ORDER BY id").fetchall():
                rd = dict(r)
                cname = rd.get("name") or rd.get("type") or translate("be.eg.fallback.component", lang, id=rd["id"])
                vol = rd.get("volume_l")
                pw = rd.get("power_w")
                extra = f" ({vol} L)" if vol else (f" ({pw} W)" if pw else "")
                hvac_components.append({
                    "target_type": "hvac_component",
                    "target_id": int(rd["id"]),
                    "label": translate("be.eg.hvac_prefix", lang, name=cname, extra=extra),
                })
        except sqlite3.Error:
            pass

        saved_entities = [
            dict(r) for r in conn.execute("SELECT * FROM monitored_entities ORDER BY id").fetchall()
        ]

        return {
            "groups": groups,
            "rooms": rooms,
            "room_emitters": room_emitters,
            "room_generators": room_generators,
            "room_openings": room_openings,
            "central_generators": central_generators,
            "all_catalog_devices": all_catalog_devices,
            "hvac_components": hvac_components,
            "saved_entities": saved_entities,
        }
    finally:
        conn.close()


@router.post("/save-grouping")
def save_entity_grouping(payload: EntityGroupingBulkPayload):
    conn = _get_db()
    try:
        ensure_entity_grouping_schema(conn)
        for item in payload.items:
            eid = (item.entity_id or "").strip()
            if not eid:
                continue

            if item.role == "ignore":
                conn.execute("DELETE FROM monitored_entities WHERE entity_id = ?", (eid,))
                continue

            norm_group = normalize_group_name(conn, item.group_name)
            t_type = (item.target_type or "").strip()
            t_id = item.target_id if t_type else None

            existing = conn.execute(
                "SELECT id FROM monitored_entities WHERE entity_id = ?", (eid,)
            ).fetchone()

            if existing:
                conn.execute(
                    """
                    UPDATE monitored_entities SET
                        friendly_name = COALESCE(NULLIF(?, ''), friendly_name),
                        role = ?,
                        group_name = ?,
                        unit = COALESCE(?, unit),
                        target_type = ?,
                        target_id = ?
                    WHERE entity_id = ?
                    """,
                    (
                        item.friendly_name or "",
                        item.role,
                        norm_group,
                        item.unit,
                        t_type,
                        t_id,
                        eid,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO monitored_entities (
                        entity_id, friendly_name, role, group_name, unit, target_type, target_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        eid,
                        item.friendly_name or eid,
                        item.role,
                        norm_group,
                        item.unit or "",
                        t_type,
                        t_id,
                    ),
                )
        conn.commit()
        return {"status": "ok"}
    finally:
        conn.close()
