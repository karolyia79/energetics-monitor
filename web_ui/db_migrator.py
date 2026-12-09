import json
import os
import re
import sqlite3

IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
FORBIDDEN_DDL_TOKENS = (";", "--", "/*", "*/", "\x00")
SEED_INSERT_RE = re.compile(
    r'^INSERT\s+(?:OR\s+(?:IGNORE|REPLACE)\s+)?INTO\s+"?([A-Za-z_][A-Za-z0-9_]*)"?\b',
    re.IGNORECASE,
)


def _validate_identifier(name: str, kind: str = "azonosító") -> str:
    if not isinstance(name, str) or not IDENT_RE.match(name):
        raise ValueError(f"Érvénytelen SQL {kind} a sémában: {name!r}")
    return name


def _validate_ddl_fragment(fragment: str, kind: str = "definíció") -> str:
    if not isinstance(fragment, str) or not fragment.strip():
        raise ValueError(f"Üres SQL {kind} a sémában.")
    cleaned = fragment.strip()
    for tok in FORBIDDEN_DDL_TOKENS:
        if tok in cleaned:
            raise ValueError(f"Tiltott SQL token ({tok!r}) a sémában ({kind}): {cleaned!r}")
    return cleaned


def _validate_seed_sql(seed: str, table_name: str) -> str:
    if not isinstance(seed, str) or not seed.strip():
        raise ValueError("Üres seed_sql bejegyzés a sémában.")
    cleaned = seed.strip()
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].strip()
    for tok in FORBIDDEN_DDL_TOKENS:
        if tok in cleaned:
            raise ValueError(f"Tiltott SQL token ({tok!r}) a seed_sql utasításban: {cleaned!r}")
    m = SEED_INSERT_RE.match(cleaned)
    if not m:
        raise ValueError(f"Csak INSERT utasítás engedélyezett seed_sql-ben: {cleaned!r}")
    target_tbl = m.group(1)
    if target_tbl != table_name:
        raise ValueError(
            f"A seed_sql cél táblája ({target_tbl!r}) nem egyezik a séma táblájával ({table_name!r})."
        )
    return cleaned


def sync_database(db_path: str, schema_path: str) -> None:
    if not os.path.exists(schema_path):
        raise FileNotFoundError(f"Séma fájl nem található: {schema_path}")

    with open(schema_path, "r", encoding="utf-8") as f:
        schema = json.load(f)

    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()

    cur.execute("PRAGMA journal_mode=WAL;")
    cur.execute("PRAGMA foreign_keys=ON;")

    tables = schema.get("tables", {})
    if not isinstance(tables, dict):
        conn.close()
        raise ValueError("Érvénytelen schema.json formátum: a 'tables' mezőnek objektumnak kell lennie.")

    for raw_table_name, table_spec in tables.items():
        table_name = _validate_identifier(raw_table_name, "táblanév")
        columns = table_spec.get("columns", [])
        constraints = table_spec.get("constraints", [])

        validated_cols = []
        col_defs = []
        for col in columns:
            col_name = _validate_identifier(col["name"], f"oszlopnév ({table_name})")
            col_def = _validate_ddl_fragment(col["def"], f"oszlopdefiníció ({table_name}.{col_name})")
            validated_cols.append((col_name, col_def))
            col_defs.append(f'"{col_name}" {col_def}')

        validated_constraints = [
            _validate_ddl_fragment(c, f"megszorítás ({table_name})")
            for c in constraints
        ]

        # 1. Tábla létrehozása, ha még nem létezik
        all_defs = col_defs + validated_constraints
        create_sql = f'CREATE TABLE IF NOT EXISTS "{table_name}" (\n  ' + ",\n  ".join(all_defs) + "\n);"
        cur.execute(create_sql)

        # 2. Meglévő oszlopok ellenőrzése és hiányzók hozzáadása
        existing_cols = {row[1] for row in cur.execute(f'PRAGMA table_info("{table_name}");').fetchall()}
        for col_name, col_def in validated_cols:
            if col_name not in existing_cols:
                # PRIMARY KEY / AUTOINCREMENT nélkül tisztítva biztonságos ALTER TABLE-hez
                alter_def = col_def.replace("PRIMARY KEY", "").replace("AUTOINCREMENT", "").strip()
                alter_sql = f'ALTER TABLE "{table_name}" ADD COLUMN "{col_name}" {alter_def};'
                cur.execute(alter_sql)
                print(f"[DB Migrator] Új oszlop hozzáadva: {table_name}.{col_name}")

        # 3. Kezdeti rekordok (seed) futtatása
        for seed in table_spec.get("seed_sql", []):
            safe_seed = _validate_seed_sql(seed, table_name)
            cur.execute(safe_seed)

    conn.commit()
    conn.close()
