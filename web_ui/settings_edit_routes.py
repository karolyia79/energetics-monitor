import os
import sqlite3
from typing import Any, Dict
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from core_engine.param_calibrator import ensure_building_structure_schema, ensure_opening_schema
from web_ui.i18n import get_request_lang, translate

router = APIRouter(prefix="/api/settings", tags=["Settings Global Edit"])

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "data", "energy_analytics.db")

EDITABLE_TABLES = {
    "slab_layers": "Szint-rétegzés szerkesztése",
    "window_types": "Nyílászáró típus szerkesztése",
    "heat_emitters": "Hőleadó szerkesztése",
    "heat_generators": "Hőtermelő szerkesztése",
    "hvac_components": "Hidraulikai / Gépészeti elem szerkesztése",
    "rooms": "Helyiség szerkesztése",
    "room_openings": "Helyiség nyílászáró hozzárendelés szerkesztése",
    "room_emitters": "Helyiség hőleadó hozzárendelés szerkesztése",
    "room_generators": "Helyiség hőtermelő hozzárendelés szerkesztése",
}

FK_LOOKUP_MAP = {
    "room_id": ("rooms", "name"),
    "below_layer_id": ("slab_layers", "name"),
    "above_layer_id": ("slab_layers", "name"),
    "window_type_id": ("window_types", "name"),
    "secondary_window_type_id": ("window_types", "name"),
    "opening_type_id": ("window_types", "name"),
    "emitter_id": ("heat_emitters", "name"),
    "emitter_type_id": ("heat_emitters", "name"),
    "generator_id": ("heat_generators", "name"),
    "generator_type_id": ("heat_generators", "name"),
}


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=30000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def _recalc_window_area(conn: sqlite3.Connection) -> None:
    try:
        total_win = conn.execute("""
            SELECT COALESCE(SUM(ro.quantity * wt.area_m2), 0)
            FROM room_openings ro
            JOIN window_types wt ON ro.window_type_id = wt.id
        """).fetchone()[0]
        conn.execute(
            "UPDATE building_settings SET window_total_area_m2 = ? WHERE id = 1",
            (round(float(total_win or 0.0), 2),),
        )
    except sqlite3.Error:
        pass


class ItemUpdatePayload(BaseModel):
    fields: Dict[str, Any]


@router.get("/item/{table}/{item_id}")
def get_settings_item(table: str, item_id: int, request: Request):
    lang = get_request_lang(request)
    if table not in EDITABLE_TABLES:
        raise HTTPException(status_code=400, detail=translate("be.edit.err.not_editable", lang, table=table))

    conn = get_db()
    try:
        if table in ("window_types", "room_openings"):
            ensure_opening_schema(conn)
        elif table in ("slab_layers", "rooms"):
            ensure_building_structure_schema(conn)

        cols_info = conn.execute(f"PRAGMA table_info({table})").fetchall()
        if not cols_info:
            raise HTTPException(status_code=404, detail=translate("be.edit.err.table_not_found", lang, table=table))

        row = conn.execute(f"SELECT * FROM {table} WHERE id = ?", (item_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=translate("be.edit.err.record_not_found", lang))

        columns = []
        lookups = {}
        for col in cols_info:
            col_name = col["name"]
            if col_name == "id":
                continue
            columns.append({
                "name": col_name,
                "type": (col["type"] or "TEXT").upper(),
                "notnull": bool(col["notnull"]),
            })
            if col_name in FK_LOOKUP_MAP:
                ref_table, ref_label_col = FK_LOOKUP_MAP[col_name]
                try:
                    ref_rows = conn.execute(
                        f"SELECT id, {ref_label_col} AS label FROM {ref_table} ORDER BY id"
                    ).fetchall()
                    lookups[col_name] = [dict(r) for r in ref_rows]
                except sqlite3.Error:
                    lookups[col_name] = []

        return {
            "table": table,
            "title": translate(f"be.edit.tbl.{table}", lang, default=EDITABLE_TABLES[table]),
            "item": dict(row),
            "columns": columns,
            "lookups": lookups,
        }
    finally:
        conn.close()


@router.put("/item/{table}/{item_id}")
def update_settings_item(table: str, item_id: int, payload: ItemUpdatePayload, request: Request):
    lang = get_request_lang(request)
    if table not in EDITABLE_TABLES:
        raise HTTPException(status_code=400, detail=translate("be.edit.err.not_editable", lang, table=table))

    conn = get_db()
    try:
        if table in ("window_types", "room_openings"):
            ensure_opening_schema(conn)
        elif table in ("slab_layers", "rooms"):
            ensure_building_structure_schema(conn)

        cols_info = conn.execute(f"PRAGMA table_info({table})").fetchall()
        valid_cols = {
            c["name"]: {
                "type": (c["type"] or "TEXT").upper(),
                "notnull": bool(c["notnull"]),
            }
            for c in cols_info
            if c["name"] != "id"
        }

        incoming = dict(payload.fields or {})

        # Nyílászáró-típus normalizálás és üvegméret / felület konzisztencia
        if table == "window_types":
            op_type = str(incoming.get("opening_type") or "").strip().lower()
            if op_type in ("garage", "garazsajto", "garázsajtó"):
                op_type = "garage_door"
                incoming["opening_type"] = op_type

            if op_type and op_type != "garage_door":
                incoming["garage_door_type"] = ""

            raw_layers = incoming.get("glazing_layers")
            gas_lowe = str(incoming.get("gas_lowe") or "").strip().lower()
            no_glass = (
                gas_lowe in ("none", "nincs", "no_glass", "solid")
                or (raw_layers is not None and str(raw_layers).strip() != "" and int(float(str(raw_layers).replace(",", "."))) <= 0)
            )
            if no_glass:
                incoming["glazing_layers"] = 0
                incoming["gas_lowe"] = "none"
                incoming["glass_width_cm"] = 0
                incoming["glass_height_cm"] = 0
                incoming["glass_area_m2"] = 0
            else:
                gw = incoming.get("glass_width_cm")
                gh = incoming.get("glass_height_cm")
                ga = incoming.get("glass_area_m2")
                if gw not in (None, "") and gh not in (None, ""):
                    gw_f = float(str(gw).replace(",", "."))
                    gh_f = float(str(gh).replace(",", "."))
                    if gw_f > 0 and gh_f > 0 and (ga in (None, "") or float(str(ga).replace(",", ".")) <= 0):
                        incoming["glass_area_m2"] = round((gw_f / 100.0) * (gh_f / 100.0), 3)

            w_val = incoming.get("width_cm")
            h_val = incoming.get("height_cm")
            a_val = incoming.get("area_m2")
            if w_val not in (None, "") and h_val not in (None, ""):
                w_f = float(str(w_val).replace(",", "."))
                h_f = float(str(h_val).replace(",", "."))
                if w_f > 0 and h_f > 0 and (a_val in (None, "") or float(str(a_val).replace(",", ".")) <= 0):
                    incoming["area_m2"] = round((w_f / 100.0) * (h_f / 100.0), 3)

        # Szint-rétegzés normalizálás
        if table == "slab_layers":
            role_val = str(incoming.get("role") or "intermediate").strip().lower()
            if role_val not in ("ground_floor", "basement_ceiling", "intermediate", "roof_slab"):
                role_val = "intermediate"
            incoming["role"] = role_val

            ins_type = str(incoming.get("insulation_type") or "none").strip().lower()
            if ins_type in ("none", "nincs", ""):
                incoming["insulation_type"] = "none"
                incoming["insulation_cm"] = 0
            else:
                incoming["insulation_type"] = ins_type

            cu_raw = incoming.get("custom_u_value")
            if cu_raw in ("", None):
                incoming["custom_u_value"] = None
            else:
                cu_f = float(str(cu_raw).replace(",", "."))
                incoming["custom_u_value"] = round(cu_f, 3) if cu_f > 0.01 else None

        # Helyiség szint, határolás és opcionális rétegrend / falhossz normalizálás
        if table == "rooms":
            for fk_col in ("below_layer_id", "above_layer_id"):
                if fk_col in incoming and incoming[fk_col] in ("", None, 0, "0"):
                    incoming[fk_col] = None

            if "below_boundary" in incoming:
                bb = str(incoming.get("below_boundary") or "auto").strip().lower()
                incoming["below_boundary"] = bb if bb in ("auto", "ground", "unheated", "heated", "exterior") else "auto"

            if "above_boundary" in incoming:
                ab = str(incoming.get("above_boundary") or "auto").strip().lower()
                incoming["above_boundary"] = ab if ab in ("auto", "unheated", "heated", "exterior") else "auto"

            if "is_heated" in incoming:
                incoming["is_heated"] = 0 if incoming["is_heated"] in (0, False, "0", "false", "False") else 1

            if "ceiling_height_m" in incoming and incoming["ceiling_height_m"] not in ("", None):
                ch_f = float(str(incoming["ceiling_height_m"]).replace(",", "."))
                incoming["ceiling_height_m"] = round(ch_f, 2) if ch_f > 0.5 else None

        # Helyiség-nyílászáró dupla opció és opening_type szinkronizálás
        if table == "room_openings":
            sec_raw = incoming.get("secondary_window_type_id")
            if sec_raw in ("", None, 0, "0"):
                incoming["secondary_window_type_id"] = None
            if incoming.get("window_type_id") not in (None, ""):
                wt_row = conn.execute(
                    "SELECT opening_type FROM window_types WHERE id = ?",
                    (int(float(incoming["window_type_id"])),),
                ).fetchone()
                if wt_row:
                    incoming["opening_type"] = wt_row["opening_type"]

        set_clauses = []
        values = []

        for key, raw_val in incoming.items():
            if key not in valid_cols:
                continue

            col_meta = valid_cols[key]
            col_type = col_meta["type"]

            if raw_val == "" or raw_val is None:
                if "INT" in col_type or "REAL" in col_type or "FLOAT" in col_type or "NUM" in col_type:
                    val = 0 if col_meta["notnull"] else None
                else:
                    val = "" if col_meta["notnull"] else None
            elif "INT" in col_type:
                val = int(float(str(raw_val).replace(",", ".")))
            elif "REAL" in col_type or "FLOAT" in col_type or "NUM" in col_type:
                val = float(str(raw_val).replace(",", "."))
            else:
                val = str(raw_val)

            set_clauses.append(f"{key} = ?")
            values.append(val)

        if not set_clauses:
            raise HTTPException(status_code=400, detail=translate("be.edit.err.no_valid_fields", lang))

        values.append(item_id)
        sql = f"UPDATE {table} SET {', '.join(set_clauses)} WHERE id = ?"
        cur = conn.execute(sql, values)

        if cur.rowcount == 0:
            conn.rollback()
            raise HTTPException(status_code=404, detail=translate("be.edit.err.record_not_found", lang))

        if table == "window_types":
            wt_now = conn.execute("SELECT opening_type FROM window_types WHERE id = ?", (item_id,)).fetchone()
            if wt_now:
                conn.execute(
                    "UPDATE room_openings SET opening_type = ? WHERE window_type_id = ?",
                    (wt_now["opening_type"], item_id),
                )
            _recalc_window_area(conn)
        elif table == "room_openings":
            _recalc_window_area(conn)

        conn.commit()
        return {"status": "ok"}
    except sqlite3.IntegrityError as e:
        raise HTTPException(status_code=400, detail=translate("be.edit.err.integrity", lang, err=e))
    finally:
        conn.close()
