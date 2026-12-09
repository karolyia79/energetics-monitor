import base64
import hashlib
import json
import os
import socket
import sqlite3
import ssl
import statistics
import struct
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from core_engine.ha_processor import (
    compute_gas_useful_heat_kwh,
    compute_meter_delta,
    ensure_telemetry_tables,
    load_gas_heating_params,
    load_utility_meter_config,
)
from core_engine.param_calibrator import get_db
from web_ui.dashboard.common import (
    _fetch_ha_states_map,
    normalize_energy_kwh,
    normalize_volume_m3,
    safe_float,
)
from web_ui.i18n import translate

WS_MAGIC_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

# Fizikai napi felső határok az LTS szinkron során történő kiugrás-szűréshez
LTS_MAX_DAILY_LIMITS: Dict[str, float] = {
    "gas": 80.0,
    "elec": 250.0,
    "elec_export": 200.0,
    "water": 15.0,
    "sewage": 15.0,
}

# Anomália-detektor meződefiníciók (fizikai felső határ + statisztikai zajszint)
ANOMALY_FIELD_SPECS: List[Dict[str, Any]] = [
    {"col": "elec_meter_kwh", "label": "Villany (bejövő)", "unit": "kWh", "abs_max": 150.0, "noise_floor": 15.0},
    {"col": "house_consumed_kwh", "label": "Ház összes áram", "unit": "kWh", "abs_max": 180.0, "noise_floor": 20.0},
    {"col": "elec_export_meter_kwh", "label": "Kimenő PV", "unit": "kWh", "abs_max": 120.0, "noise_floor": 15.0},
    {"col": "grid_import_kwh", "label": "Hálózati import", "unit": "kWh", "abs_max": 150.0, "noise_floor": 15.0},
    {"col": "grid_export_kwh", "label": "Hálózati export", "unit": "kWh", "abs_max": 120.0, "noise_floor": 15.0},
    {"col": "gas_consumed_m3", "label": "Földgáz", "unit": "m³", "abs_max": 60.0, "noise_floor": 5.0},
    {"col": "water_consumed_m3", "label": "Víz", "unit": "m³", "abs_max": 5.0, "noise_floor": 0.6},
    {"col": "sewage_consumed_m3", "label": "Szennyvíz", "unit": "m³", "abs_max": 5.0, "noise_floor": 0.6},
    {"col": "ac_elec_kwh", "label": "Klíma fűtési áram", "unit": "kWh", "abs_max": 100.0, "noise_floor": 10.0},
    {"col": "direct_elec_kwh", "label": "Direkt fűtési áram", "unit": "kWh", "abs_max": 100.0, "noise_floor": 10.0},
    {"col": "cooling_elec_kwh", "label": "Hűtési áram", "unit": "kWh", "abs_max": 100.0, "noise_floor": 10.0},
    {"col": "mech_elec_kwh", "label": "Gépészeti áram", "unit": "kWh", "abs_max": 50.0, "noise_floor": 5.0},
]

EDITABLE_DAILY_FIELDS: Tuple[str, ...] = (
    "elec_meter_kwh",
    "house_consumed_kwh",
    "elec_export_meter_kwh",
    "grid_import_kwh",
    "grid_export_kwh",
    "ac_elec_kwh",
    "direct_elec_kwh",
    "cooling_elec_kwh",
    "mech_elec_kwh",
    "hvac_elec_kwh",
    "gas_consumed_m3",
    "water_consumed_m3",
    "sewage_consumed_m3",
    "pv_generated_kwh",
    "heating_delivered_kwh",
)


def ensure_sync_backup_table(conn: sqlite3.Connection) -> None:
    """Létrehozza az energy_sync_backups táblát, ha még nem létezik."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS energy_sync_backups (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            reason TEXT DEFAULT '',
            days_count INTEGER DEFAULT 0,
            readings_count INTEGER DEFAULT 0,
            rollup_json TEXT NOT NULL DEFAULT '[]',
            readings_json TEXT NOT NULL DEFAULT '[]'
        )
    """)
    conn.commit()


def ensure_approved_anomalies_table(conn: sqlite3.Connection) -> None:
    """Létrehozza az approved_anomalies táblát a felhasználó által jóváhagyott kiugró napi értékekhez (pl. EV töltés, hegesztés, medencetöltés)."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS approved_anomalies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date_str TEXT NOT NULL,
            col TEXT NOT NULL,
            approved_value REAL NOT NULL DEFAULT 0.0,
            note TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            UNIQUE(date_str, col)
        )
    """)
    conn.commit()


def approve_anomaly(
    conn: sqlite3.Connection,
    date_str: str,
    col: Optional[str] = None,
    value: Optional[float] = None,
    note: str = "",
) -> Dict[str, Any]:
    """Jóváhagy egy adott napra (és opcionálisan konkrét oszlopra) eső kiugró értéket."""
    clean_d = (date_str or "").strip()[:10]
    try:
        date.fromisoformat(clean_d)
    except ValueError:
        raise ValueError(translate("ce.lts.err.date_fmt"))

    ensure_telemetry_tables(conn)
    ensure_approved_anomalies_table(conn)

    row = conn.execute(
        "SELECT * FROM daily_energy_rollup WHERE date_str = ?",
        (clean_d,),
    ).fetchone()
    rd = dict(row) if row else {}

    target_cols: List[str] = []
    if col and str(col).strip() and str(col).strip().lower() != "all":
        target_cols = [str(col).strip()]
    else:
        # Ha nem adtak meg konkrét oszlopot, a nap jelenlegi anomáliáit vagy szerkeszthető mezőit hagyjuk jóvá
        anom_now = detect_daily_anomalies(conn, limit=200)
        day_item = next((a for a in anom_now.get("anomalies", []) if a["date_str"] == clean_d), None)
        if day_item and day_item.get("issues"):
            target_cols = [iss["col"] for iss in day_item["issues"] if iss.get("col")]
        if not target_cols:
            target_cols = ["house_consumed_kwh", "elec_meter_kwh", "elec_export_meter_kwh"]

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    approved_entries: List[Dict[str, Any]] = []
    clean_note = (note or translate("ec.anom.approve_default_note")).strip()[:200]

    for c_name in target_cols:
        if len(target_cols) == 1 and value is not None:
            v_num = safe_float(value)
            val_to_save = round(float(v_num), 4) if v_num is not None else round(float(rd.get(c_name) or 0.0), 4)
        else:
            val_to_save = round(float(rd.get(c_name) or 0.0), 4)

        conn.execute(
            """
            INSERT INTO approved_anomalies (date_str, col, approved_value, note, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(date_str, col) DO UPDATE SET
                approved_value = excluded.approved_value,
                note = excluded.note,
                created_at = excluded.created_at
            """,
            (clean_d, c_name, val_to_save, clean_note, now_str),
        )
        approved_entries.append({"date_str": clean_d, "col": c_name, "approved_value": val_to_save})

    conn.commit()
    return {
        "status": "ok",
        "date_str": clean_d,
        "approved": approved_entries,
        "created_at": now_str,
    }


def unapprove_anomaly(
    conn: sqlite3.Connection,
    date_str: str,
    col: Optional[str] = None,
) -> Dict[str, Any]:
    """Visszavonja egy korábban jóváhagyott nap (vagy adott oszlop) jóváhagyását."""
    clean_d = (date_str or "").strip()[:10]
    try:
        date.fromisoformat(clean_d)
    except ValueError:
        raise ValueError(translate("ce.lts.err.date_fmt"))

    ensure_approved_anomalies_table(conn)
    if col and str(col).strip() and str(col).strip().lower() != "all":
        cur = conn.execute(
            "DELETE FROM approved_anomalies WHERE date_str = ? AND col = ?",
            (clean_d, str(col).strip()),
        )
    else:
        cur = conn.execute(
            "DELETE FROM approved_anomalies WHERE date_str = ?",
            (clean_d,),
        )
    conn.commit()
    return {"status": "ok", "date_str": clean_d, "removed": int(cur.rowcount or 0)}


def create_sync_backup(
    conn: sqlite3.Connection,
    reason: str = "HA LTS szinkronizálás előtt",
    max_keep: int = 10,
) -> Dict[str, Any]:
    """
    Pillanatképet készít a daily_energy_rollup tábláról és az automatikus (ha_auto)
    óraállásokról az energy_sync_backups táblába. A kézi óraállásokat nem érinti.
    """
    ensure_telemetry_tables(conn)
    ensure_sync_backup_table(conn)

    rollup_rows = [
        dict(r)
        for r in conn.execute("SELECT * FROM daily_energy_rollup ORDER BY date_str ASC").fetchall()
    ]

    readings_rows: List[Dict[str, Any]] = []
    try:
        has_umr = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='utility_meter_readings'"
        ).fetchone()
        if has_umr:
            readings_rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM utility_meter_readings WHERE COALESCE(source, 'manual') = 'ha_auto' ORDER BY id ASC"
                ).fetchall()
            ]
    except sqlite3.Error:
        readings_rows = []

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cur = conn.execute(
        """
        INSERT INTO energy_sync_backups (
            created_at, reason, days_count, readings_count, rollup_json, readings_json
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            now_str,
            (reason or "").strip()[:200],
            len(rollup_rows),
            len(readings_rows),
            json.dumps(rollup_rows, ensure_ascii=False),
            json.dumps(readings_rows, ensure_ascii=False),
        ),
    )
    backup_id = int(cur.lastrowid)

    keep = max(1, min(50, int(max_keep)))
    conn.execute(
        """
        DELETE FROM energy_sync_backups
        WHERE id NOT IN (
            SELECT id FROM energy_sync_backups ORDER BY id DESC LIMIT ?
        )
        """,
        (keep,),
    )
    conn.commit()
    return {
        "id": backup_id,
        "created_at": now_str,
        "reason": (reason or "").strip()[:200],
        "days_count": len(rollup_rows),
        "readings_count": len(readings_rows),
    }


def list_sync_backups(conn: sqlite3.Connection, limit: int = 10) -> List[Dict[str, Any]]:
    """Visszaadja az elérhető visszaállítási pontok listáját (a nyers JSON nélkül)."""
    ensure_sync_backup_table(conn)
    lim = max(1, min(50, int(limit)))
    rows = conn.execute(
        """
        SELECT id, created_at, reason, days_count, readings_count
        FROM energy_sync_backups
        ORDER BY id DESC
        LIMIT ?
        """,
        (lim,),
    ).fetchall()
    return [dict(r) for r in rows]


def restore_sync_backup(
    conn: sqlite3.Connection,
    backup_id: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Visszaállítja a daily_energy_rollup táblát és a ha_auto óraállásokat a választott
    (vagy legutóbbi) mentésből egyetlen tranzakcióban. A kézi óraállásokat nem módosítja.
    """
    ensure_telemetry_tables(conn)
    ensure_sync_backup_table(conn)

    if backup_id is not None:
        row = conn.execute(
            "SELECT * FROM energy_sync_backups WHERE id = ?",
            (int(backup_id),),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT * FROM energy_sync_backups ORDER BY id DESC LIMIT 1"
        ).fetchone()

    if not row:
        raise ValueError(translate("ce.lts.err.no_backup"))

    rollup_data = json.loads(row["rollup_json"] or "[]")
    readings_data = json.loads(row["readings_json"] or "[]")

    valid_rollup_cols = [
        r[1] for r in conn.execute("PRAGMA table_info(daily_energy_rollup)").fetchall()
    ]
    valid_rollup_set = set(valid_rollup_cols)

    conn.execute("DELETE FROM daily_energy_rollup")
    restored_days = 0
    for item in rollup_data:
        if not isinstance(item, dict) or not item.get("date_str"):
            continue
        cols = [k for k in item.keys() if k in valid_rollup_set]
        if "date_str" not in cols:
            continue
        placeholders = ", ".join("?" for _ in cols)
        col_list = ", ".join(cols)
        conn.execute(
            f"INSERT OR REPLACE INTO daily_energy_rollup ({col_list}) VALUES ({placeholders})",
            [item[k] for k in cols],
        )
        restored_days += 1

    restored_readings = 0
    try:
        has_umr = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='utility_meter_readings'"
        ).fetchone()
        if has_umr:
            valid_umr_cols = {
                r[1] for r in conn.execute("PRAGMA table_info(utility_meter_readings)").fetchall()
            }
            conn.execute("DELETE FROM utility_meter_readings WHERE COALESCE(source, 'manual') = 'ha_auto'")
            for item in readings_data:
                if not isinstance(item, dict):
                    continue
                cols = [k for k in item.keys() if k in valid_umr_cols and k != "id"]
                if not cols:
                    continue
                placeholders = ", ".join("?" for _ in cols)
                col_list = ", ".join(cols)
                conn.execute(
                    f"INSERT INTO utility_meter_readings ({col_list}) VALUES ({placeholders})",
                    [item[k] for k in cols],
                )
                restored_readings += 1
    except sqlite3.Error:
        pass

    conn.commit()
    return {
        "status": "ok",
        "backup_id": int(row["id"]),
        "backup_created_at": str(row["created_at"]),
        "backup_reason": str(row["reason"] or ""),
        "restored_days": restored_days,
        "restored_readings": restored_readings,
    }


# ---------------------------------------------------------------------------
# Külső csomag nélküli, RFC 6455 szabványos Home Assistant WebSocket kliens
# ---------------------------------------------------------------------------

class _MinimalWSClient:
    """Könnyű, szinkron RFC 6455 WebSocket kliens kizárólag Python alapmodulokból."""

    def __init__(self, ws_url: str, timeout: float = 20.0) -> None:
        self.ws_url = ws_url
        self.timeout = float(timeout)
        self.sock: Optional[socket.socket] = None
        self._buf = bytearray()

    def connect(self) -> None:
        parsed = urlparse(self.ws_url)
        scheme = (parsed.scheme or "ws").lower()
        if scheme not in ("ws", "wss"):
            raise RuntimeError(translate("ce.lts.err.ws_proto", scheme=scheme))

        host = parsed.hostname
        if not host:
            raise RuntimeError(translate("ce.lts.err.no_host"))
        port = parsed.port or (443 if scheme == "wss" else 80)
        path = parsed.path or "/api/websocket"
        if parsed.query:
            path = f"{path}?{parsed.query}"

        raw_sock = socket.create_connection((host, port), timeout=self.timeout)
        raw_sock.settimeout(self.timeout)
        if scheme == "wss":
            ctx = ssl.create_default_context()
            raw_sock = ctx.wrap_socket(raw_sock, server_hostname=host)
        self.sock = raw_sock

        sec_key = base64.b64encode(os.urandom(16)).decode("ascii")
        host_hdr = f"{host}:{port}" if parsed.port else host
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host_hdr}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {sec_key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n"
            f"\r\n"
        ).encode("ascii")
        self.sock.sendall(req)

        # HTTP válasz fejléc olvasása
        header_end = -1
        while header_end == -1:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RuntimeError(translate("ce.lts.err.ws_handshake_drop"))
            self._buf.extend(chunk)
            header_end = self._buf.find(b"\r\n\r\n")
            if len(self._buf) > 65536 and header_end == -1:
                raise RuntimeError(translate("ce.lts.err.ws_bad_hdr"))

        header_bytes = bytes(self._buf[:header_end])
        del self._buf[: header_end + 4]

        header_lines = header_bytes.decode("iso-8859-1", errors="replace").split("\r\n")
        status_line = header_lines[0] if header_lines else ""
        if " 101 " not in status_line:
            raise RuntimeError(translate("ce.lts.err.ws_connect_fail", status=status_line))

        headers: Dict[str, str] = {}
        for line in header_lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()

        expected_accept = base64.b64encode(
            hashlib.sha1((sec_key + WS_MAGIC_GUID).encode("ascii")).digest()
        ).decode("ascii")
        if headers.get("sec-websocket-accept") != expected_accept:
            raise RuntimeError(translate("ce.lts.err.ws_bad_accept"))

    def _recv_exact(self, n: int) -> bytes:
        assert self.sock is not None
        while len(self._buf) < n:
            chunk = self.sock.recv(max(4096, n - len(self._buf)))
            if not chunk:
                raise RuntimeError(translate("ce.lts.err.ws_closed"))
            self._buf.extend(chunk)
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        assert self.sock is not None
        first_byte = 0x80 | (opcode & 0x0F)
        mask_key = os.urandom(4)
        length = len(payload)
        header = bytearray([first_byte])
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        header.extend(mask_key)

        masked = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def send_json(self, obj: Dict[str, Any]) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send_frame(0x1, raw)

    def recv_json(self) -> Dict[str, Any]:
        fragments = bytearray()
        msg_opcode: Optional[int] = None

        while True:
            b1, b2 = self._recv_exact(2)
            fin = bool(b1 & 0x80)
            opcode = b1 & 0x0F
            masked = bool(b2 & 0x80)
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._recv_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._recv_exact(8))[0]
            mask_key = self._recv_exact(4) if masked else None
            payload = self._recv_exact(length) if length > 0 else b""
            if mask_key:
                payload = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))

            if opcode == 0x9:  # PING -> PONG
                self._send_frame(0xA, payload)
                continue
            if opcode == 0xA:  # PONG
                continue
            if opcode == 0x8:  # CLOSE
                raise RuntimeError(translate("ce.lts.err.ws_ha_closed"))

            if opcode in (0x1, 0x2):
                msg_opcode = opcode
                fragments.extend(payload)
            elif opcode == 0x0 and msg_opcode is not None:
                fragments.extend(payload)

            if fin and msg_opcode is not None:
                return json.loads(fragments.decode("utf-8"))

    def close(self) -> None:
        if self.sock is not None:
            try:
                self._send_frame(0x8, b"")
            except Exception:
                pass
            try:
                self.sock.close()
            except Exception:
                pass
            self.sock = None


def _build_ha_ws_url(ha_url: str) -> str:
    base = (ha_url or "").strip().rstrip("/")
    if not base:
        raise RuntimeError(translate("ce.lts.err.no_url"))
    if base.startswith("https://"):
        return "wss://" + base[len("https://"):] + "/api/websocket"
    if base.startswith("http://"):
        return "ws://" + base[len("http://"):] + "/api/websocket"
    if base.startswith(("ws://", "wss://")):
        return base if base.endswith("/api/websocket") else base + "/api/websocket"
    return f"ws://{base}/api/websocket"


def fetch_ha_lts_daily(
    ha_url: str,
    ha_token: str,
    statistic_ids: List[str],
    start_dt: date,
    end_dt: date,
    timeout: float = 25.0,
) -> Dict[str, List[Dict[str, Any]]]:
    """
    Lekéri a Home Assistant Long-Term Statistics napi statisztikáit
    (recorder/statistics_during_period, period='day') WebSocket API-n keresztül.
    """
    clean_ids = [s.strip() for s in statistic_ids if s and s.strip()]
    if not clean_ids:
        return {}
    if not (ha_token or "").strip():
        raise RuntimeError(translate("ce.lts.err.no_token"))

    local_tz = datetime.now().astimezone().tzinfo or timezone.utc
    start_iso = datetime(start_dt.year, start_dt.month, start_dt.day, 0, 0, 0, tzinfo=local_tz).isoformat()
    end_plus = end_dt + timedelta(days=1)
    end_iso = datetime(end_plus.year, end_plus.month, end_plus.day, 0, 0, 0, tzinfo=local_tz).isoformat()

    ws_url = _build_ha_ws_url(ha_url)
    client = _MinimalWSClient(ws_url, timeout=timeout)
    try:
        client.connect()
        hello = client.recv_json()
        if hello.get("type") == "auth_required":
            client.send_json({"type": "auth", "access_token": ha_token.strip()})
            auth_res = client.recv_json()
            if auth_res.get("type") != "auth_ok":
                raise RuntimeError(
                    translate("ce.lts.err.ws_auth", err=auth_res.get("message") or auth_res.get("type"))
                )

        req_id = 1
        client.send_json({
            "id": req_id,
            "type": "recorder/statistics_during_period",
            "start_time": start_iso,
            "end_time": end_iso,
            "statistic_ids": clean_ids,
            "period": "day",
            "types": ["change", "state", "sum"],
        })

        for _ in range(20):
            msg = client.recv_json()
            if msg.get("id") == req_id and msg.get("type") == "result":
                if not msg.get("success"):
                    err_info = msg.get("error") or {}
                    raise RuntimeError(
                        translate("ce.lts.err.lts_query", err=err_info.get("message") or err_info.get("code") or "unknown")
                    )
                res_obj = msg.get("result")
                return res_obj if isinstance(res_obj, dict) else {}

        raise RuntimeError(translate("ce.lts.err.lts_timeout"))
    finally:
        client.close()


def _parse_lts_start_to_date(raw_start: Any) -> Optional[str]:
    """Konvertálja a HA LTS 'start' mezőjét (epoch ms, epoch s vagy ISO string) helyi YYYY-MM-DD dátummá."""
    if raw_start is None:
        return None
    if isinstance(raw_start, (int, float)):
        ts = float(raw_start)
        if ts > 1e12:
            ts /= 1000.0
        try:
            return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
        except (OSError, OverflowError, ValueError):
            return None
    s = str(raw_start).strip()
    if not s:
        return None
    if s.isdigit():
        return _parse_lts_start_to_date(int(s))
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone()
        return dt.strftime("%Y-%m-%d")
    except ValueError:
        return s[:10] if len(s) >= 10 else None


def _extract_lts_daily_series(
    raw_points: List[Dict[str, Any]],
    unit: str,
    kind: str,
    max_daily_limit: float,
) -> Tuple[Dict[str, float], Dict[str, float], int]:
    """
    Kinyeri a napi fogyasztásokat (change / delta sum) és nap végi óraállásokat (state)
    egy HA LTS idősorból, mértékegység-konverzióval és kiugrás-szűréssel.
    Visszatérés: (daily_deltas, daily_states, filtered_spikes_count)
    """
    def _norm(val: Optional[float]) -> Optional[float]:
        if val is None:
            return None
        return normalize_energy_kwh(val, unit) if kind == "energy" else normalize_volume_m3(val, unit)

    sorted_pts: List[Tuple[str, Dict[str, Any]]] = []
    for pt in raw_points or []:
        if not isinstance(pt, dict):
            continue
        ds = _parse_lts_start_to_date(pt.get("start"))
        if ds:
            sorted_pts.append((ds, pt))
    sorted_pts.sort(key=lambda x: x[0])

    daily_deltas: Dict[str, float] = {}
    daily_states: Dict[str, float] = {}
    filtered_spikes = 0

    prev_sum: Optional[float] = None
    prev_state: Optional[float] = None

    for ds, pt in sorted_pts:
        raw_change = safe_float(pt.get("change"))
        raw_sum = safe_float(pt.get("sum"))
        raw_state = safe_float(pt.get("state"))

        norm_change = _norm(raw_change)
        norm_sum = _norm(raw_sum)
        norm_state = _norm(raw_state)

        if norm_state is not None and norm_state >= 0.0:
            daily_states[ds] = round(norm_state, 3)

        val_delta: Optional[float] = None
        if norm_change is not None:
            val_delta = norm_change
        elif norm_sum is not None and prev_sum is not None:
            diff = norm_sum - prev_sum
            val_delta = diff if diff >= 0.0 else 0.0
        elif norm_state is not None and prev_state is not None:
            if prev_state <= 1e-6 and norm_state > max_daily_limit:
                val_delta = None
                filtered_spikes += 1
            elif norm_state >= prev_state - 1e-6:
                val_delta = max(0.0, norm_state - prev_state)

        prev_sum = norm_sum if norm_sum is not None else prev_sum
        prev_state = norm_state if norm_state is not None else prev_state

        if val_delta is None:
            continue
        if val_delta < -1e-4 or val_delta > max_daily_limit:
            filtered_spikes += 1
            continue
        daily_deltas[ds] = round(max(0.0, val_delta), 4)

    return daily_deltas, daily_states, filtered_spikes


def _resolve_sync_targets(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    """Összegyűjti a szinkronizálható aktív HA mérőentitásokat és cél oszlopaikat."""
    meter_cfg = load_utility_meter_config(conn)

    role_map: Dict[str, Tuple[str, str]] = {}
    try:
        for r in conn.execute(
            "SELECT entity_id, role, unit FROM monitored_entities WHERE role IN ('gas_meter','elec_meter','elec_export_meter','water_meter','sewage_meter')"
        ).fetchall():
            role = str(r["role"] or "")
            if role and role not in role_map:
                role_map[role] = (str(r["entity_id"] or "").strip(), str(r["unit"] or "").strip())
    except sqlite3.Error:
        pass

    # Élő egységek lekérése HA-ból (pl. Wh vs kWh, L vs m³ pontos konverzióhoz)
    live_units: Dict[str, str] = {}
    try:
        r_cfg = conn.execute("SELECT ha_url, ha_token FROM ha_config WHERE id = 1").fetchone()
        if r_cfg and r_cfg["ha_url"] and r_cfg["ha_token"]:
            states = _fetch_ha_states_map(r_cfg["ha_url"], r_cfg["ha_token"])
            for eid, st in states.items():
                u = str((st.get("attributes") or {}).get("unit_of_measurement") or "").strip()
                if u:
                    live_units[eid] = u
    except Exception:
        pass

    specs = [
        ("gas", "gas_meter", "gas_consumed_m3", "volume", "Földgáz"),
        ("elec", "elec_meter", "elec_meter_kwh", "energy", "Villany (bejövő)"),
        ("elec_export", "elec_export_meter", "elec_export_meter_kwh", "energy", "Villany (kimenő PV)"),
        ("water", "water_meter", "water_consumed_m3", "volume", "Víz"),
        ("sewage", "sewage_meter", "sewage_consumed_m3", "volume", "Szennyvíz"),
    ]

    targets: List[Dict[str, Any]] = []
    for utype, role_key, rollup_col, kind, label in specs:
        ucfg = meter_cfg.get(utype) or {}
        if not ucfg.get("enabled", False):
            continue
        if utype == "sewage" and ucfg.get("mode") == "water_mirror":
            continue
        if ucfg.get("source_mode") == "manual":
            continue

        explicit_eid = str(ucfg.get("entity_id") or "").strip()
        fallback_eid, fallback_unit = role_map.get(role_key, ("", ""))
        eid = explicit_eid or fallback_eid
        if not eid:
            continue

        unit = live_units.get(eid) or fallback_unit or ("kWh" if kind == "energy" else "m³")
        targets.append({
            "utility_type": utype,
            "label": translate(f"ec.util.{utype}", default=label),
            "entity_id": eid,
            "rollup_col": rollup_col,
            "kind": kind,
            "unit": unit,
            "max_daily": LTS_MAX_DAILY_LIMITS.get(utype, 200.0),
        })

    return targets


def sync_from_ha_lts(
    days_back: int = 365,
    mode: str = "fill_missing",
    start_date_str: Optional[str] = None,
    end_date_str: Optional[str] = None,
    utilities: Optional[List[str]] = None,
    reason_override: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Szinkronizálja a napi mérőóra-fogyasztásokat a Home Assistant Long-Term Statistics
    táblájából a daily_energy_rollup táblába. Módosítás előtt automatikusan mentést készít!
    """
    merge_mode = (mode or "fill_missing").strip().lower()
    if merge_mode not in ("fill_missing", "overwrite"):
        merge_mode = "fill_missing"

    today = date.today()
    if start_date_str:
        start_dt = date.fromisoformat(start_date_str.strip()[:10])
    else:
        span = max(1, min(1095, int(days_back or 365)))
        start_dt = today - timedelta(days=span - 1)

    if end_date_str:
        end_dt = date.fromisoformat(end_date_str.strip()[:10])
    else:
        end_dt = today

    if end_dt < start_dt:
        start_dt, end_dt = end_dt, start_dt

    conn = get_db()
    try:
        ensure_telemetry_tables(conn)
        ensure_sync_backup_table(conn)

        cfg_row = conn.execute("SELECT ha_url, ha_token FROM ha_config WHERE id = 1").fetchone()
        if not cfg_row or not (cfg_row["ha_url"] or "").strip() or not (cfg_row["ha_token"] or "").strip():
            raise RuntimeError(translate("ce.lts.err.no_url_token"))
        ha_url = str(cfg_row["ha_url"]).strip()
        ha_token = str(cfg_row["ha_token"]).strip()

        targets = _resolve_sync_targets(conn)
        if utilities:
            allowed = {str(u).strip().lower() for u in utilities}
            targets = [t for t in targets if t["utility_type"] in allowed]

        if not targets:
            raise ValueError(
                translate("ce.lts.err.no_targets")
            )

        stat_ids = list(dict.fromkeys(t["entity_id"] for t in targets))
        lts_raw = fetch_ha_lts_daily(ha_url, ha_token, stat_ids, start_dt, end_dt)

        backup_reason = reason_override or translate(
            "ce.lts.bk.lts_sync",
            start=start_dt.isoformat(),
            end=end_dt.isoformat(),
            mode=translate("ce.lts.bk.mode_overwrite") if merge_mode == "overwrite" else translate("ce.lts.bk.mode_fill"),
        )
        backup_info = create_sync_backup(conn, reason=backup_reason)
        gas_params = load_gas_heating_params(conn)

        per_utility_stats: List[Dict[str, Any]] = []
        total_updated_cells = 0
        total_filtered_spikes = 0
        touched_dates = set()

        for t in targets:
            raw_pts = lts_raw.get(t["entity_id"]) or []
            daily_deltas, _daily_states, spikes_cnt = _extract_lts_daily_series(
                raw_pts,
                unit=t["unit"],
                kind=t["kind"],
                max_daily_limit=float(t["max_daily"]),
            )
            total_filtered_spikes += spikes_cnt

            updated_cnt = 0
            skipped_existing = 0
            col = t["rollup_col"]

            for ds, val in sorted(daily_deltas.items()):
                if ds < start_dt.isoformat() or ds > end_dt.isoformat():
                    continue
                conn.execute("INSERT OR IGNORE INTO daily_energy_rollup (date_str) VALUES (?)", (ds,))
                row_cur = conn.execute(
                    f"SELECT {col} FROM daily_energy_rollup WHERE date_str = ?",
                    (ds,),
                ).fetchone()
                cur_val = safe_float(row_cur[col]) if row_cur else None

                if merge_mode == "fill_missing" and cur_val is not None and cur_val > 0.0001:
                    skipped_existing += 1
                    continue

                if t["utility_type"] == "gas":
                    g_heat_m3, g_th_kwh = compute_gas_useful_heat_kwh(val, 24.0, gas_params)
                    conn.execute(
                        """
                        UPDATE daily_energy_rollup SET
                            gas_consumed_m3 = round(?, 6),
                            gas_heating_m3 = round(?, 6),
                            gas_thermal_kwh = round(?, 4)
                        WHERE date_str = ?
                        """,
                        (val, g_heat_m3, g_th_kwh, ds),
                    )
                else:
                    conn.execute(
                        f"UPDATE daily_energy_rollup SET {col} = round(?, 4) WHERE date_str = ?",
                        (val, ds),
                    )
                updated_cnt += 1
                total_updated_cells += 1
                touched_dates.add(ds)

            per_utility_stats.append({
                "utility_type": t["utility_type"],
                "label": t["label"],
                "entity_id": t["entity_id"],
                "unit": t["unit"],
                "lts_points": len(raw_pts),
                "updated_days": updated_cnt,
                "skipped_existing": skipped_existing,
                "filtered_spikes": spikes_cnt,
            })

        conn.commit()
        return {
            "status": "ok",
            "mode": merge_mode,
            "start_date": start_dt.isoformat(),
            "end_date": end_dt.isoformat(),
            "backup": backup_info,
            "touched_days": len(touched_dates),
            "updated_cells": total_updated_cells,
            "filtered_spikes": total_filtered_spikes,
            "utilities": per_utility_stats,
        }
    finally:
        conn.close()


def sync_single_day_from_ha_lts(date_str: str) -> Dict[str, Any]:
    """Egyetlen kiválasztott nap adatait húzza újra a HA Long-Term Statistics-ből (felülírással)."""
    clean_d = (date_str or "").strip()[:10]
    try:
        target_dt = date.fromisoformat(clean_d)
    except ValueError:
        raise ValueError(translate("ce.lts.err.date_fmt"))

    # 1 napos elő-ablakkal kérjük le, hogy sum/state differencia is működjön, de csak target_dt-re írunk
    res = sync_from_ha_lts(
        mode="overwrite",
        start_date_str=target_dt.isoformat(),
        end_date_str=target_dt.isoformat(),
        reason_override=translate("ce.lts.bk.single_day", date=target_dt.isoformat()),
    )
    return res


def detect_daily_anomalies(
    conn: sqlite3.Connection,
    limit: int = 100,
    multiplier: float = 4.0,
) -> Dict[str, Any]:
    """
    Átvizsgálja a daily_energy_rollup táblát és kigyűjti a kiugró vagy negatív értékeket
    tartalmazó napokat (fizikai észszerűségi határ + medián × szorzó alapú statisztikai szűrés),
    kihagyva a felhasználó által már jóváhagyott értékeket.
    """
    ensure_telemetry_tables(conn)
    ensure_approved_anomalies_table(conn)

    col_meta = {s["col"]: (translate(f"ce.lts.col.{s['col']}", default=s["label"]), s["unit"]) for s in ANOMALY_FIELD_SPECS}
    approved_map: Dict[Tuple[str, str], float] = {}
    approved_items: List[Dict[str, Any]] = []
    for ar in conn.execute(
        "SELECT date_str, col, approved_value, note, created_at FROM approved_anomalies ORDER BY date_str DESC, id DESC"
    ).fetchall():
        ds_a = str(ar["date_str"])[:10]
        col_a = str(ar["col"])
        val_a = float(ar["approved_value"] or 0.0)
        approved_map[(ds_a, col_a)] = val_a
        lbl_a, unit_a = col_meta.get(col_a, (col_a, ""))
        approved_items.append({
            "date_str": ds_a,
            "col": col_a,
            "label": lbl_a,
            "unit": unit_a,
            "approved_value": round(val_a, 2),
            "note": str(ar["note"] or ""),
            "created_at": str(ar["created_at"] or ""),
        })
    existing_cols = {
        r[1] for r in conn.execute("PRAGMA table_info(daily_energy_rollup)").fetchall()
    }
    rows = [
        dict(r)
        for r in conn.execute("SELECT * FROM daily_energy_rollup ORDER BY date_str DESC").fetchall()
    ]

    # Statisztikai mediánok számítása oszloponként a pozitív, nem extrém napokból
    medians: Dict[str, Optional[float]] = {}
    for spec in ANOMALY_FIELD_SPECS:
        col = spec["col"]
        if col not in existing_cols:
            medians[col] = None
            continue
        pos_vals = [
            float(r[col])
            for r in rows
            if r.get(col) is not None and 0.001 < float(r[col]) <= float(spec["abs_max"])
        ]
        medians[col] = statistics.median(pos_vals) if len(pos_vals) >= 5 else None

    mult = max(2.0, float(multiplier or 4.0))
    anomalies: List[Dict[str, Any]] = []

    for r in rows:
        issues: List[Dict[str, Any]] = []
        severity_score = 0.0

        for spec in ANOMALY_FIELD_SPECS:
            col = spec["col"]
            if col not in existing_cols:
                continue
            val = safe_float(r.get(col))
            if val is None:
                continue

            abs_max = float(spec["abs_max"])
            noise_floor = float(spec["noise_floor"])
            med = medians.get(col)

            ds_clean = str(r["date_str"])[:10]
            app_val = approved_map.get((ds_clean, col))
            is_approved_val = (
                app_val is not None
                and abs(val - app_val) <= max(0.05, abs(app_val) * 0.02)
            )
            if is_approved_val:
                continue

            spec_lbl = translate(f"ce.lts.col.{col}", default=spec["label"])
            if val < -0.001:
                issues.append({
                    "col": col,
                    "label": spec_lbl,
                    "value": round(val, 3),
                    "unit": spec["unit"],
                    "reason": translate("ce.lts.anom.negative"),
                    "severity": "high",
                })
                severity_score += 100.0
            elif val > abs_max:
                issues.append({
                    "col": col,
                    "label": spec_lbl,
                    "value": round(val, 2),
                    "unit": spec["unit"],
                    "reason": translate("ce.lts.anom.abs_max", lim=f"{abs_max:g}", unit=spec["unit"]),
                    "severity": "high",
                })
                severity_score += 50.0 + (val / max(1.0, abs_max))
            elif med is not None and val > max(noise_floor, med * mult):
                issues.append({
                    "col": col,
                    "label": spec_lbl,
                    "value": round(val, 2),
                    "unit": spec["unit"],
                    "reason": translate("ce.lts.anom.median", med=f"{med:.1f}", unit=spec["unit"], mult=f"{val / max(0.01, med):.1f}"),
                    "severity": "medium",
                })
                severity_score += 10.0 + (val / max(0.1, med))

        if issues:
            anomalies.append({
                "date_str": str(r["date_str"])[:10],
                "severity_score": round(severity_score, 1),
                "issues_count": len(issues),
                "issues": issues,
                "values": {
                    k: round(float(r.get(k) or 0.0), 3)
                    for k in EDITABLE_DAILY_FIELDS
                    if k in existing_cols
                },
            })

    anomalies.sort(key=lambda x: (x["severity_score"], x["date_str"]), reverse=True)
    lim = max(1, min(365, int(limit or 100)))
    return {
        "status": "ok",
        "total_days_scanned": len(rows),
        "anomalies_count": len(anomalies),
        "approved_count": len(approved_map),
        "approved_items": approved_items,
        "anomalies": anomalies[:lim],
    }


def get_daily_record(conn: sqlite3.Connection, date_str: str) -> Dict[str, Any]:
    """Visszaadja egy adott nap teljes szerkeszthető napi adatát + az aznapi óraállásokat és tűzifát."""
    clean_d = (date_str or "").strip()[:10]
    try:
        date.fromisoformat(clean_d)
    except ValueError:
        raise ValueError(translate("ce.lts.err.date_fmt"))

    ensure_telemetry_tables(conn)
    existing_cols = {
        r[1] for r in conn.execute("PRAGMA table_info(daily_energy_rollup)").fetchall()
    }
    row = conn.execute(
        "SELECT * FROM daily_energy_rollup WHERE date_str = ?",
        (clean_d,),
    ).fetchone()
    exists = row is not None
    rd = dict(row) if row else {}

    values = {
        k: round(float(rd.get(k) or 0.0), 4)
        for k in EDITABLE_DAILY_FIELDS
        if k in existing_cols
    }

    readings: List[Dict[str, Any]] = []
    wood_logs: List[Dict[str, Any]] = []
    try:
        readings = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM utility_meter_readings WHERE reading_date = ? ORDER BY id ASC",
                (clean_d,),
            ).fetchall()
        ]
    except sqlite3.Error:
        pass
    try:
        wood_logs = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM wood_consumption_logs WHERE log_date = ? ORDER BY id ASC",
                (clean_d,),
            ).fetchall()
        ]
    except sqlite3.Error:
        pass

    return {
        "status": "ok",
        "date_str": clean_d,
        "exists": exists,
        "samples_count": int(rd.get("samples_count") or 0),
        "values": values,
        "readings": readings,
        "wood_logs": wood_logs,
    }


def update_daily_record(
    conn: sqlite3.Connection,
    date_str: str,
    fields: Dict[str, Any],
    make_backup: bool = True,
) -> Dict[str, Any]:
    """
    Manuálisan felülírja egy nap kiválasztott értékeit a daily_energy_rollup táblában.
    Mentés előtt automatikusan biztonsági visszaállítási pontot készít.
    """
    clean_d = (date_str or "").strip()[:10]
    try:
        date.fromisoformat(clean_d)
    except ValueError:
        raise ValueError(translate("ce.lts.err.date_fmt"))

    ensure_telemetry_tables(conn)
    existing_cols = {
        r[1] for r in conn.execute("PRAGMA table_info(daily_energy_rollup)").fetchall()
    }

    updates: Dict[str, float] = {}
    for k, raw_v in (fields or {}).items():
        if k not in EDITABLE_DAILY_FIELDS or k not in existing_cols:
            continue
        if raw_v is None or raw_v == "":
            continue
        num = safe_float(raw_v)
        if num is None or num < 0.0:
            raise ValueError(translate("ce.lts.err.neg_field", col=k))
        updates[k] = round(float(num), 4)

    if not updates:
        raise ValueError(translate("ce.lts.err.no_fields"))

    backup_info = None
    if make_backup:
        backup_info = create_sync_backup(conn, reason=translate("ce.lts.bk.manual_day", date=clean_d))

    conn.execute("INSERT OR IGNORE INTO daily_energy_rollup (date_str) VALUES (?)", (clean_d,))

    # Ha a gázfogyasztás módosult, frissítjük a fűtési gáz és hőmennyiség mezőket is
    if "gas_consumed_m3" in updates:
        gas_params = load_gas_heating_params(conn)
        g_heat_m3, g_th_kwh = compute_gas_useful_heat_kwh(updates["gas_consumed_m3"], 24.0, gas_params)
        if "gas_heating_m3" in existing_cols:
            updates["gas_heating_m3"] = round(g_heat_m3, 6)
        if "gas_thermal_kwh" in existing_cols:
            updates["gas_thermal_kwh"] = round(g_th_kwh, 4)

    # Csak akkor számoljuk újra a hvac_elec_kwh-t a részmezőkből, ha a részmezők közül legalább egy ténylegesen változott
    hvac_parts = ("ac_elec_kwh", "direct_elec_kwh", "cooling_elec_kwh", "mech_elec_kwh")
    if any(p in updates for p in hvac_parts) and "hvac_elec_kwh" not in updates:
        cur_row = dict(
            conn.execute("SELECT * FROM daily_energy_rollup WHERE date_str = ?", (clean_d,)).fetchone()
        )
        changed_part = any(
            abs(float(updates[p]) - float(cur_row.get(p) or 0.0)) > 1e-5
            for p in hvac_parts
            if p in updates
        )
        if changed_part:
            new_hvac = sum(
                float(updates[p] if p in updates else (cur_row.get(p) or 0.0))
                for p in hvac_parts
                if p in existing_cols
            )
            updates["hvac_elec_kwh"] = round(new_hvac, 4)

    set_clause = ", ".join(f"{k} = ?" for k in updates.keys())
    conn.execute(
        f"UPDATE daily_energy_rollup SET {set_clause} WHERE date_str = ?",
        list(updates.values()) + [clean_d],
    )
    conn.commit()

    rec = get_daily_record(conn, clean_d)
    rec["backup"] = backup_info
    return rec


# ---------------------------------------------------------------------------
# Snapshot-alapú napi anomália-kereső és szelektív/csoportos helyreállító
# ---------------------------------------------------------------------------

SNAPSHOT_REBUILD_COLUMNS: List[Dict[str, Any]] = [
    {"col": "mech_elec_kwh", "label": "HVAC gépészet (kWh)", "unit": "kWh", "tol": 0.05},
    {"col": "hvac_elec_kwh", "label": "HVAC összes villany (kWh)", "unit": "kWh", "tol": 0.05},
    {"col": "ac_elec_kwh", "label": "Klíma fűtési áram (kWh)", "unit": "kWh", "tol": 0.05},
    {"col": "direct_elec_kwh", "label": "Direkt fűtési áram (kWh)", "unit": "kWh", "tol": 0.05},
    {"col": "cooling_elec_kwh", "label": "Hűtési áram (kWh)", "unit": "kWh", "tol": 0.05},
    {"col": "house_consumed_kwh", "label": "Ház összes áram (kWh)", "unit": "kWh", "tol": 0.10},
    {"col": "heating_delivered_kwh", "label": "Vízköri leadott hő (kWh)", "unit": "kWh", "tol": 0.20},
    {"col": "heat_loss_kwh", "label": "Épület hőveszteség (kWh)", "unit": "kWh", "tol": 0.20},
    {"col": "pv_generated_kwh", "label": "PV termelés (kWh)", "unit": "kWh", "tol": 0.10},
    {"col": "grid_import_kwh", "label": "Hálózati import (kWh)", "unit": "kWh", "tol": 0.10},
    {"col": "grid_export_kwh", "label": "Hálózati export (kWh)", "unit": "kWh", "tol": 0.10},
    {"col": "gas_consumed_m3", "label": "Földgáz delta (m³)", "unit": "m³", "tol": 0.02},
    {"col": "water_consumed_m3", "label": "Víz delta (m³)", "unit": "m³", "tol": 0.02},
    {"col": "elec_meter_kwh", "label": "Villanyóra delta (kWh)", "unit": "kWh", "tol": 0.10},
    {"col": "elec_export_meter_kwh", "label": "Kimenő PV óra delta (kWh)", "unit": "kWh", "tol": 0.10},
    {"col": "sewage_consumed_m3", "label": "Szennyvíz delta (m³)", "unit": "m³", "tol": 0.02},
]


def _reintegrate_snapshots_by_day(
    conn: sqlite3.Connection,
    start_date_iso: Optional[str] = None,
    end_date_iso: Optional[str] = None,
) -> Dict[str, Dict[str, Any]]:
    """
    Újraintegrálja a percenkénti telemetry_snapshots mintákat naptári napokra (date_str),
    és visszaadja a naponta számított oszlopértékeket + mintaszámot + az adatot tartalmazó oszlopok listáját.
    Régebbi snapshotoknál, ahol még nem volt kitöltve a mech_power_w oszlop, a fennmaradó HVAC teljesítményt
    (hvac_power_w - ac_power_w - direct_elec_power_w - cooling_power_w) gépészetként integrálja.
    """
    snap_cols = {
        r[1] for r in conn.execute("PRAGMA table_info(telemetry_snapshots)").fetchall()
    }
    if not snap_cols or "ts_epoch" not in snap_cols:
        return {}

    sql = "SELECT * FROM telemetry_snapshots"
    params: List[Any] = []
    conds: List[str] = []
    if start_date_iso:
        conds.append("substr(ts_iso, 1, 10) >= ?")
        params.append(start_date_iso[:10])
    if end_date_iso:
        conds.append("substr(ts_iso, 1, 10) <= ?")
        params.append(end_date_iso[:10])
    if conds:
        sql += " WHERE " + " AND ".join(conds)
    sql += " ORDER BY ts_epoch ASC, id ASC"

    rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    if not rows:
        return {}

    def _trap_kwh(v_prev: Optional[float], v_curr: Optional[float], dt_h: float, is_watts: bool) -> float:
        if v_prev is None or v_curr is None or dt_h <= 0.0:
            return 0.0
        avg_v = 0.5 * (float(v_prev) + float(v_curr))
        kw = (avg_v / 1000.0) if is_watts else avg_v
        return max(0.0, kw * dt_h)

    def _safe_house_w(raw_w: Optional[float]) -> Optional[float]:
        if raw_w is None:
            return None
        w = float(raw_w)
        if w < 0.0:
            return None
        return min(w, 25000.0)

    def _eff_mech_w(row_obj: Dict[str, Any]) -> float:
        m_raw = safe_float(row_obj.get("mech_power_w"))
        if m_raw is not None and m_raw > 0.001:
            return max(0.0, float(m_raw))
        hv = max(0.0, float(safe_float(row_obj.get("hvac_power_w")) or 0.0))
        ac = max(0.0, float(safe_float(row_obj.get("ac_power_w")) or 0.0))
        dr = max(0.0, float(safe_float(row_obj.get("direct_elec_power_w")) or 0.0))
        cl = max(0.0, float(safe_float(row_obj.get("cooling_power_w")) or 0.0))
        return max(0.0, hv - ac - dr - cl)

    meter_specs = (
        ("gas_consumed_m3", "gas_meter_m3", 15.0, 8.0, 5.0),
        ("water_consumed_m3", "water_meter_m3", 6.0, 2.0, 1.0),
        ("sewage_consumed_m3", "sewage_meter_m3", 6.0, 2.0, 1.0),
        ("elec_meter_kwh", "elec_meter_kwh", 35.0, 15.0, 5.0),
        ("elec_export_meter_kwh", "elec_export_meter_kwh", 35.0, 15.0, 5.0),
    )

    by_day: Dict[str, Dict[str, Any]] = {}
    prev_r: Optional[Dict[str, Any]] = None
    last_meter: Dict[str, Tuple[float, int]] = {}

    for r in rows:
        ts_ep = int(r.get("ts_epoch") or 0)
        ts_iso = str(r.get("ts_iso") or "")
        ds = ts_iso[:10] if len(ts_iso) >= 10 else datetime.fromtimestamp(ts_ep).strftime("%Y-%m-%d")

        if ds not in by_day:
            by_day[ds] = {
                "date_str": ds,
                "samples_count": 0,
                "has_data": set(),
                "mech_elec_kwh": 0.0,
                "hvac_elec_kwh": 0.0,
                "ac_elec_kwh": 0.0,
                "direct_elec_kwh": 0.0,
                "cooling_elec_kwh": 0.0,
                "heating_delivered_kwh": 0.0,
                "heat_loss_kwh": 0.0,
                "pv_generated_kwh": 0.0,
                "house_consumed_kwh": 0.0,
                "grid_import_kwh": 0.0,
                "grid_export_kwh": 0.0,
                "gas_consumed_m3": 0.0,
                "water_consumed_m3": 0.0,
                "elec_meter_kwh": 0.0,
                "elec_export_meter_kwh": 0.0,
                "sewage_consumed_m3": 0.0,
            }

        acc = by_day[ds]
        acc["samples_count"] += 1
        has_d = acc["has_data"]

        # Növekvő számláló-delták snapshot mérőórákból (csak ha ténylegesen van mérőadat)
        for target_col, snap_col, rate_per_h, min_cap, zero_jump in meter_specs:
            cur_mv = safe_float(r.get(snap_col))
            if cur_mv is None:
                continue
            prev_m = last_meter.get(snap_col)
            if prev_m is not None:
                dt_m_h = (ts_ep - prev_m[1]) / 3600.0
                if 0.0 < dt_m_h <= 24.0:
                    delta_m, _rst = compute_meter_delta(
                        prev_m[0],
                        cur_mv,
                        max_plausible_delta=max(min_cap, rate_per_h * dt_m_h),
                        zero_jump_threshold=zero_jump,
                    )
                    acc[target_col] += delta_m
                    has_d.add(target_col)
            last_meter[snap_col] = (cur_mv, ts_ep)

        if prev_r is not None:
            prev_ts = int(prev_r.get("ts_epoch") or 0)
            prev_iso = str(prev_r.get("ts_iso") or "")
            prev_ds = prev_iso[:10] if len(prev_iso) >= 10 else datetime.fromtimestamp(prev_ts).strftime("%Y-%m-%d")
            dt_h = (ts_ep - prev_ts) / 3600.0
            if prev_ds == ds and 0.0 < dt_h <= 0.25:
                p_hl = _safe_house_w(safe_float(prev_r.get("house_load_w")))
                c_hl = _safe_house_w(safe_float(r.get("house_load_w")))
                if p_hl is not None and c_hl is not None:
                    acc["house_consumed_kwh"] += _trap_kwh(p_hl, c_hl, dt_h, True)
                    has_d.add("house_consumed_kwh")

                p_pv, c_pv = safe_float(prev_r.get("pv_power_w")), safe_float(r.get("pv_power_w"))
                if p_pv is not None and c_pv is not None:
                    acc["pv_generated_kwh"] += _trap_kwh(p_pv, c_pv, dt_h, True)
                    has_d.add("pv_generated_kwh")

                p_ht, c_ht = safe_float(prev_r.get("circuit_thermal_kw")), safe_float(r.get("circuit_thermal_kw"))
                if p_ht is not None and c_ht is not None:
                    acc["heating_delivered_kwh"] += _trap_kwh(p_ht, c_ht, dt_h, False)
                    has_d.add("heating_delivered_kwh")

                p_ls, c_ls = safe_float(prev_r.get("building_loss_kw")), safe_float(r.get("building_loss_kw"))
                if p_ls is not None and c_ls is not None:
                    acc["heat_loss_kwh"] += _trap_kwh(p_ls, c_ls, dt_h, False)
                    has_d.add("heat_loss_kwh")

                if prev_r.get("hvac_power_w") is not None or r.get("hvac_power_w") is not None:
                    acc["hvac_elec_kwh"] += _trap_kwh(
                        safe_float(prev_r.get("hvac_power_w")) or 0.0,
                        safe_float(r.get("hvac_power_w")) or 0.0,
                        dt_h,
                        True,
                    )
                    acc["mech_elec_kwh"] += _trap_kwh(_eff_mech_w(prev_r), _eff_mech_w(r), dt_h, True)
                    has_d.add("hvac_elec_kwh")
                    has_d.add("mech_elec_kwh")

                if prev_r.get("ac_power_w") is not None or r.get("ac_power_w") is not None:
                    acc["ac_elec_kwh"] += _trap_kwh(
                        safe_float(prev_r.get("ac_power_w")) or 0.0,
                        safe_float(r.get("ac_power_w")) or 0.0,
                        dt_h,
                        True,
                    )
                    has_d.add("ac_elec_kwh")

                if prev_r.get("direct_elec_power_w") is not None or r.get("direct_elec_power_w") is not None:
                    acc["direct_elec_kwh"] += _trap_kwh(
                        safe_float(prev_r.get("direct_elec_power_w")) or 0.0,
                        safe_float(r.get("direct_elec_power_w")) or 0.0,
                        dt_h,
                        True,
                    )
                    has_d.add("direct_elec_kwh")

                if prev_r.get("cooling_power_w") is not None or r.get("cooling_power_w") is not None:
                    acc["cooling_elec_kwh"] += _trap_kwh(
                        safe_float(prev_r.get("cooling_power_w")) or 0.0,
                        safe_float(r.get("cooling_power_w")) or 0.0,
                        dt_h,
                        True,
                    )
                    has_d.add("cooling_elec_kwh")

                p_gp, c_gp = safe_float(prev_r.get("grid_power_w")), safe_float(r.get("grid_power_w"))
                if p_gp is not None and c_gp is not None:
                    acc["grid_import_kwh"] += _trap_kwh(max(0.0, p_gp), max(0.0, c_gp), dt_h, True)
                    acc["grid_export_kwh"] += _trap_kwh(max(0.0, -p_gp), max(0.0, -c_gp), dt_h, True)
                    has_d.add("grid_import_kwh")
                    has_d.add("grid_export_kwh")

        prev_r = r

    for ds, acc in by_day.items():
        for k in (
            "mech_elec_kwh", "hvac_elec_kwh", "ac_elec_kwh", "direct_elec_kwh",
            "cooling_elec_kwh", "heating_delivered_kwh", "heat_loss_kwh",
            "pv_generated_kwh", "house_consumed_kwh", "grid_import_kwh",
            "grid_export_kwh", "elec_meter_kwh", "elec_export_meter_kwh",
        ):
            acc[k] = round(float(acc.get(k) or 0.0), 4)
        for k in ("gas_consumed_m3", "water_consumed_m3", "sewage_consumed_m3"):
            acc[k] = round(float(acc.get(k) or 0.0), 6)

    return by_day


def scan_rollup_vs_snapshots_anomalies(
    conn: sqlite3.Connection,
    columns: Optional[List[str]] = None,
    start_date_str: Optional[str] = None,
    end_date_str: Optional[str] = None,
    days_back: int = 30,
) -> Dict[str, Any]:
    """
    Összehasonlítja a daily_energy_rollup napi értékeit a telemetry_snapshots mintákból
    újraintegrált értékekkel (szűrhető oszlopokra és időszakra).
    """
    ensure_telemetry_tables(conn)
    rollup_cols = {
        r[1] for r in conn.execute("PRAGMA table_info(daily_energy_rollup)").fetchall()
    }

    available_specs = [{**s, "label": translate(f"ce.lts.rb.{s['col']}", default=s["label"])} for s in SNAPSHOT_REBUILD_COLUMNS if s["col"] in rollup_cols]
    selected_set = {str(c).strip() for c in (columns or []) if str(c).strip()}
    if selected_set:
        active_specs = [s for s in available_specs if s["col"] in selected_set]
    else:
        active_specs = available_specs

    today = date.today()
    s_iso = (start_date_str or "").strip()[:10] or None
    e_iso = (end_date_str or "").strip()[:10] or None
    if not s_iso and not e_iso:
        span = max(1, min(60, int(days_back or 30)))
        s_iso = (today - timedelta(days=span - 1)).isoformat()
        e_iso = today.isoformat()

    snap_by_day = _reintegrate_snapshots_by_day(conn, s_iso, e_iso)

    q_sql = "SELECT * FROM daily_energy_rollup WHERE 1=1"
    q_params: List[Any] = []
    if s_iso:
        q_sql += " AND date_str >= ?"
        q_params.append(s_iso)
    if e_iso:
        q_sql += " AND date_str <= ?"
        q_params.append(e_iso)
    q_sql += " ORDER BY date_str DESC"

    rollup_rows = {
        str(r["date_str"])[:10]: dict(r)
        for r in conn.execute(q_sql, q_params).fetchall()
    }

    all_dates = sorted(set(snap_by_day.keys()) | set(rollup_rows.keys()), reverse=True)
    findings: List[Dict[str, Any]] = []
    rows_grouped: List[Dict[str, Any]] = []

    for ds in all_dates:
        s_day = snap_by_day.get(ds)
        if not s_day or int(s_day.get("samples_count") or 0) < 2:
            continue
        r_day = rollup_rows.get(ds) or {}
        has_d = s_day.get("has_data") or set()
        day_cells: List[Dict[str, Any]] = []

        for sp in active_specs:
            col = sp["col"]
            if col not in has_d:
                continue
            tol = float(sp.get("tol", 0.05))
            cur_raw = safe_float(r_day.get(col))
            cur_val = round(float(cur_raw), 4) if cur_raw is not None else 0.0
            snap_val = round(float(s_day.get(col) or 0.0), 4)
            diff_val = round(snap_val - cur_val, 4)

            if abs(diff_val) > tol:
                cell_obj = {
                    "id": f"{ds}__{col}",
                    "date_str": ds,
                    "col": col,
                    "label": sp["label"],
                    "unit": sp["unit"],
                    "current_value": round(cur_val, 3),
                    "snapshot_value": round(snap_val, 3),
                    "diff_value": round(diff_val, 3),
                    "samples_count": int(s_day.get("samples_count") or 0),
                }
                findings.append(cell_obj)
                day_cells.append(cell_obj)

        if day_cells:
            rows_grouped.append({
                "date_str": ds,
                "samples_count": int(s_day.get("samples_count") or 0),
                "cells_count": len(day_cells),
                "cells": day_cells,
            })

    return {
        "status": "ok",
        "start_date": s_iso,
        "end_date": e_iso,
        "snapshot_days_count": len(snap_by_day),
        "available_columns": available_specs,
        "selected_columns": [s["col"] for s in active_specs],
        "findings_count": len(findings),
        "affected_days_count": len(rows_grouped),
        "findings": findings,
        "rows": rows_grouped,
    }


def repair_rollup_from_snapshots(
    conn: sqlite3.Connection,
    targets: List[Dict[str, str]],
    start_date_str: Optional[str] = None,
    end_date_str: Optional[str] = None,
    days_back: int = 30,
) -> Dict[str, Any]:
    """
    Szelektíven vagy csoportosan helyreállítja a daily_energy_rollup megadott celláit
    (date_str + col párok) a telemetry_snapshots mintákból újraintegrált értékekre.
    """
    clean_targets: List[Tuple[str, str]] = []
    seen = set()
    for t in (targets or []):
        if not isinstance(t, dict):
            continue
        ds = str(t.get("date_str") or "").strip()[:10]
        col = str(t.get("col") or "").strip()
        if not ds or not col:
            continue
        try:
            date.fromisoformat(ds)
        except ValueError:
            continue
        if (ds, col) not in seen:
            seen.add((ds, col))
            clean_targets.append((ds, col))

    if not clean_targets:
        raise ValueError(translate("ce.lts.err.no_cells"))

    ensure_telemetry_tables(conn)
    rollup_cols = {
        r[1] for r in conn.execute("PRAGMA table_info(daily_energy_rollup)").fetchall()
    }
    valid_cols = {s["col"] for s in SNAPSHOT_REBUILD_COLUMNS} & rollup_cols
    filtered_targets = [(ds, c) for ds, c in clean_targets if c in valid_cols]
    if not filtered_targets:
        raise ValueError(translate("ce.lts.err.no_repairable_cols"))

    dates_only = sorted({ds for ds, _ in filtered_targets})
    snap_by_day = _reintegrate_snapshots_by_day(conn, dates_only[0], dates_only[-1])

    backup_info = create_sync_backup(
        conn,
        reason=translate("ce.lts.bk.snap_repair", n=len(filtered_targets), start=dates_only[0], end=dates_only[-1]),
    )

    by_date_cols: Dict[str, List[str]] = {}
    for ds, col in filtered_targets:
        by_date_cols.setdefault(ds, []).append(col)

    updated_cells = 0
    updated_days = 0
    gas_params = load_gas_heating_params(conn)

    for ds, cols_for_day in sorted(by_date_cols.items()):
        s_day = snap_by_day.get(ds)
        if not s_day:
            continue
        conn.execute("INSERT OR IGNORE INTO daily_energy_rollup (date_str) VALUES (?)", (ds,))
        updates: Dict[str, float] = {}
        for col in cols_for_day:
            updates[col] = round(float(s_day.get(col) or 0.0), 4)

        if "gas_consumed_m3" in updates:
            g_heat_m3, g_th_kwh = compute_gas_useful_heat_kwh(updates["gas_consumed_m3"], 24.0, gas_params)
            if "gas_heating_m3" in rollup_cols:
                updates["gas_heating_m3"] = round(g_heat_m3, 6)
            if "gas_thermal_kwh" in rollup_cols:
                updates["gas_thermal_kwh"] = round(g_th_kwh, 4)

        set_clause = ", ".join(f"{k} = ?" for k in updates.keys())
        conn.execute(
            f"UPDATE daily_energy_rollup SET {set_clause} WHERE date_str = ?",
            list(updates.values()) + [ds],
        )
        updated_cells += len(cols_for_day)
        updated_days += 1

    conn.commit()
    return {
        "status": "ok",
        "updated_cells": updated_cells,
        "updated_days": updated_days,
        "backup": backup_info,
    }
