"""Safe, verified, idempotent SQLite -> PostgreSQL migration tool for CareerOS."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import getpass
import json
from pathlib import Path
import sqlite3
import sys
import urllib.parse

import db
import db_postgres


def build_supabase_pooler_dsn(
    raw_input: str,
    user: str,
    host: str,
    port: int = 5432,
    dbname: str = "postgres",
) -> tuple[str, bool]:
    """Build a safely URL-encoded PostgreSQL DSN from a password or full URI.

    Returns (dsn, password_was_percent_encoded).
    """
    val = (raw_input or "").strip()
    if not val:
        raise ValueError("Empty input: enter your Supabase database password or full postgresql:// URI.")
    if val.startswith(("http://", "https://")):
        raise ValueError(
            "You entered a web browser URL (https://...), NOT your database password. Type only your database password."
        )
    for marker in ("[YOUR-DATABASE-PASSWORD]", "[YOUR-PASSWORD]", "<YOUR-PASSWORD>", "PASTE_YOUR_"):
        if marker in val:
            raise ValueError(
                f"You pasted the Supabase template containing '{marker}'. Do not copy from Connect; type only the password you saved in Database Settings."
            )
    if val.startswith(("postgresql://", "postgres://")):
        return val, False
    encoded_pw = urllib.parse.quote(val, safe="")
    dsn = f"postgresql://{user}:{encoded_pw}@{host}:{port}/{dbname}?sslmode=require"
    return dsn, encoded_pw != val


def _collect_sqlite_snapshot(sqlite_path: Path) -> dict:
    ok, msg = db.verify_sqlite_file(sqlite_path)
    if not ok:
        raise RuntimeError(f"SQLite integrity check failed before migration: {msg}")
    con = sqlite3.connect(str(sqlite_path), timeout=10.0)
    con.row_factory = sqlite3.Row
    try:
        tables = [
            r[0]
            for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        ]
        counts = {t: con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}
        app_statuses = dict(con.execute("SELECT status, COUNT(*) FROM applications GROUP BY status").fetchall())
        cold_statuses = dict(con.execute("SELECT status, COUNT(*) FROM cold_emails GROUP BY status").fetchall())
        return {
            "tables": tables,
            "counts": counts,
            "application_statuses": app_statuses,
            "cold_email_statuses": cold_statuses,
        }
    finally:
        con.close()


def _collect_pg_snapshot(pg_con) -> dict:
    counts = {}
    for t in db.ALL_TABLES:
        counts[t] = pg_con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
    app_statuses = {
        r[0]: r[1] for r in pg_con.execute("SELECT status, COUNT(*) FROM applications GROUP BY status").fetchall()
    }
    cold_statuses = {
        r[0]: r[1] for r in pg_con.execute("SELECT status, COUNT(*) FROM cold_emails GROUP BY status").fetchall()
    }
    return {
        "counts": counts,
        "application_statuses": app_statuses,
        "cold_email_statuses": cold_statuses,
    }


def migrate_sqlite_to_postgres(
    sqlite_path: Path | None = None,
    pg_dsn: str | None = None,
    backup_dir: Path = Path("data/backups"),
    verify_only: bool = False,
) -> dict:
    src = Path(sqlite_path or db.DB)
    if not src.exists():
        raise FileNotFoundError(f"SQLite source not found: {src}")

    pre = _collect_sqlite_snapshot(src)
    pg_con = db_postgres.get_pg_connection(pg_dsn)
    try:
        if verify_only:
            post = _collect_pg_snapshot(pg_con)
            mismatches = {
                t: (pre["counts"].get(t, 0), post["counts"].get(t, 0))
                for t in pre["tables"]
                if pre["counts"].get(t, 0) != post["counts"].get(t, 0)
            }
            return {"ok": len(mismatches) == 0, "pre": pre, "post": post, "mismatches": mismatches}

        # 1. Verified backup before touching Postgres
        backup_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        bak_path = backup_dir / f"applications_pre_pg_{ts}.db"
        scon = sqlite3.connect(str(src), timeout=10.0)
        try:
            bcon = sqlite3.connect(str(bak_path))
            try:
                scon.backup(bcon)
                bcon.execute("PRAGMA journal_mode = DELETE;")
                bcon.commit()
            finally:
                bcon.close()
        finally:
            scon.close()

        ok_bak, msg_bak = db.verify_sqlite_file(bak_path)
        if not ok_bak:
            raise RuntimeError(f"Backup integrity verification failed: {msg_bak}")

        # 2. Copy every table idempotently inside PostgreSQL
        scon = sqlite3.connect(str(src), timeout=10.0)
        scon.row_factory = sqlite3.Row
        migrated_counts: dict[str, int] = {}
        try:
            for tbl in pre["tables"]:
                pg_cols = [
                    r[0]
                    for r in pg_con._conn.execute(
                        "SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name=%s",
                        (tbl,),
                    ).fetchall()
                ]
                if not pg_cols:
                    continue
                pg_col_set = set(pg_cols)
                src_rows = scon.execute(f'SELECT * FROM "{tbl}"').fetchall()
                if not src_rows:
                    migrated_counts[tbl] = 0
                    continue

                cols = [c for c in src_rows[0].keys() if c in pg_col_set]
                col_list = ", ".join(f'"{c}"' for c in cols)
                placeholders = ", ".join(["%s"] * len(cols))

                pk = db_postgres.TABLE_PK_MAP.get(tbl)
                if pk and pk in cols:
                    conflict = f"ON CONFLICT ({pk}) DO NOTHING"
                elif tbl in db_postgres.SERIAL_ID_TABLES:
                    conflict = "ON CONFLICT DO NOTHING"
                else:
                    conflict = "ON CONFLICT DO NOTHING"

                sql = f'INSERT INTO "{tbl}" ({col_list}) VALUES ({placeholders}) {conflict}'
                batch = [tuple(r[c] for c in cols) for r in src_rows]
                with pg_con._conn.cursor() as cur:
                    cur.executemany(sql, batch)
                pg_con.commit()
                migrated_counts[tbl] = len(batch)

                if tbl in db_postgres.SERIAL_ID_TABLES and "id" in cols:
                    pg_con._conn.execute(
                        f"SELECT setval(pg_get_serial_sequence('{tbl}', 'id'), COALESCE((SELECT MAX(id) FROM {tbl}), 1), true)"
                    )
                    pg_con.commit()
        finally:
            scon.close()

        post = _collect_pg_snapshot(pg_con)
        mismatches = {
            t: (pre["counts"].get(t, 0), post["counts"].get(t, 0))
            for t in pre["tables"]
            if pre["counts"].get(t, 0) != post["counts"].get(t, 0)
        }
        status_ok = (
            pre["application_statuses"] == post["application_statuses"]
            and pre["cold_email_statuses"] == post["cold_email_statuses"]
        )
        return {
            "ok": len(mismatches) == 0 and status_ok,
            "backup_path": str(bak_path),
            "pre": pre,
            "post": post,
            "mismatches": mismatches,
            "status_ok": status_ok,
        }
    finally:
        pg_con.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Migrate CareerOS SQLite database to PostgreSQL cleanly.")
    parser.add_argument("--sqlite", default=str(db.DB), help="Path to SQLite applications.db")
    parser.add_argument("--verify-only", action="store_true", help="Verify counts match without writing")
    parser.add_argument("--prompt-user", default="", help="Prompt safely for DB password for this Postgres user")
    parser.add_argument("--prompt-host", default="", help="Postgres pooler host used with --prompt-user")
    args = parser.parse_args()

    pg_dsn = None
    if args.prompt_user and args.prompt_host:
        raw_secret = getpass.getpass("Enter Supabase DB password (or full postgresql:// URI): ")
        pg_dsn, was_encoded = build_supabase_pooler_dsn(raw_secret, args.prompt_user, args.prompt_host)
        if was_encoded:
            print(
                "Note: your password had special characters, so it was automatically URL-encoded for Postgres.",
                file=sys.stderr,
            )

    res = migrate_sqlite_to_postgres(Path(args.sqlite), pg_dsn=pg_dsn, verify_only=args.verify_only)
    print(json.dumps(res, indent=2))
    sys.exit(0 if res.get("ok") else 1)
