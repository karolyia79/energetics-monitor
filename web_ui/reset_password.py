"""
Parancssori (SSH) vészhelyzeti jelszó-visszaállító az Energetics Monitorhoz.

Használat a projekt gyökérkönyvtárából:
    ./venv/bin/python -m web_ui.reset_password
    ./venv/bin/python -m web_ui.reset_password --setup-mode
"""
import argparse
import getpass
import secrets
import sys
from datetime import datetime

from web_ui.security import (
    DEFAULT_PASSWORD,
    DB_PATH,
    _get_db,
    ensure_security_table,
    generate_recovery_key,
    hash_password,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Energetics Monitor — parancssori admin jelszó-visszaállítás"
    )
    parser.add_argument(
        "--setup-mode",
        action="store_true",
        help="Visszaállítja az alkalmazást az első indulásos webes admin-beállító képernyőre.",
    )
    parser.add_argument(
        "--db",
        default=DB_PATH,
        help="Alternatív SQLite adatbázis útvonal (alapértelmezett: data/energy_analytics.db).",
    )
    args = parser.parse_args()

    conn = _get_db(args.db)
    try:
        ensure_security_table(conn)
        row = conn.execute("SELECT username FROM security_settings WHERE id = 1").fetchone()
        cur_user = (row["username"] if row and row["username"] else "admin").strip()
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        new_secret = secrets.token_hex(32)

        if args.setup_mode:
            conn.execute(
                """
                UPDATE security_settings SET
                    password_hash = '',
                    is_default_password = 1,
                    setup_required = 1,
                    recovery_key_hash = '',
                    auth_enabled = 1,
                    terminal_enabled = 0,
                    session_secret = ?,
                    updated_at = ?
                WHERE id = 1
                """,
                (new_secret, now_str),
            )
            conn.commit()
            print("OK: Az alkalmazás visszaállítva első indításos (setup) módba.")
            print("Nyisd meg a webes felületet, és add meg az új admin jelszót!")
            return 0

        print("=== Energetics Monitor — Admin jelszó visszaállítása ===")
        entered_user = input(f"Felhasználónév [{cur_user}]: ").strip() or cur_user
        if len(entered_user) < 3 or len(entered_user) > 40:
            print("HIBA: A felhasználónév hossza 3 és 40 karakter között legyen.", file=sys.stderr)
            return 1

        pw1 = getpass.getpass("Új jelszó (min. 8 karakter): ")
        if len(pw1) < 8:
            print("HIBA: A jelszónak legalább 8 karakter hosszúnak kell lennie.", file=sys.stderr)
            return 1
        if pw1 == DEFAULT_PASSWORD:
            print("HIBA: Az új jelszó nem lehet az alapértelmezett (admin1234) jelszó.", file=sys.stderr)
            return 1
        pw2 = getpass.getpass("Új jelszó megerősítése: ")
        if pw1 != pw2:
            print("HIBA: A két jelszó nem egyezik.", file=sys.stderr)
            return 1

        pw_hash = hash_password(pw1)
        recovery_plain, recovery_hash = generate_recovery_key()

        conn.execute(
            """
            UPDATE security_settings SET
                username = ?,
                password_hash = ?,
                is_default_password = 0,
                setup_required = 0,
                recovery_key_hash = ?,
                auth_enabled = 1,
                terminal_enabled = 0,
                session_secret = ?,
                updated_at = ?
            WHERE id = 1
            """,
            (entered_user, pw_hash, recovery_hash, new_secret, now_str),
        )
        conn.commit()

        print("")
        print(f"OK: A jelszó sikeresen frissítve ({entered_user}).")
        print("Minden korábbi munkamenet érvénytelenné vált, és a jelszóvédelem aktív.")
        print(f"Új egyszer használatos helyreállító kulcs: {recovery_plain}")
        print("(Mentsd el biztonságos helyre — többször nem jeleníthető meg!)")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
