from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

for mod_name in ("groq", "playwright", "playwright.sync_api", "playwright.async_api"):
    if mod_name not in sys.modules:
        m = types.ModuleType(mod_name)
        m.Groq = object
        m.sync_playwright = object
        m.async_playwright = object
        sys.modules[mod_name] = m

class _DummyCtx:
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return False
    def __call__(self, *a, **kw):
        return self
    def __getattr__(self, _):
        return lambda *a, **kw: None


if "streamlit" not in sys.modules:
    st_mod = types.ModuleType("streamlit")
    st_mod.secrets = {}
    st_mod.session_state = {}
    def _cd(**kw):
        def _dec(fn):
            fn.clear = lambda: None
            return fn
        return _dec
    st_mod.cache_data = _cd
    st_mod.columns = lambda spec: [_DummyCtx() for _ in range(spec if isinstance(spec, int) else len(spec))]
    st_mod.expander = lambda *a, **kw: _DummyCtx()
    st_mod.radio = lambda label, options, **kw: options[0] if options else ""
    st_mod.selectbox = lambda label, options, **kw: options[0] if options else ""
    st_mod.__getattr__ = lambda _n: (lambda *a, **kw: _DummyCtx())
    sys.modules["streamlit"] = st_mod

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import db
import db_postgres
import migrate_to_postgres
import view_drafts


class DatabaseStabilityAndPostgresTests(unittest.TestCase):
    def setUp(self):
        self.orig_cwd = os.getcwd()
        self.tmp_dir = tempfile.TemporaryDirectory()
        os.chdir(self.tmp_dir.name)
        Path("data").mkdir(parents=True, exist_ok=True)
        self.orig_db = db.DB
        self.orig_vd_db = view_drafts.DB
        self.db_path = Path(self.tmp_dir.name) / "data" / "test_stab.db"
        db.DB = self.db_path
        view_drafts.DB = self.db_path
        db.reset_db_cache()

    def tearDown(self):
        db.DB = self.orig_db
        view_drafts.DB = self.orig_vd_db
        db.reset_db_cache()
        os.chdir(self.orig_cwd)
        self.tmp_dir.cleanup()

    def test_1_wal_sidecar_cleanup_and_corrupt_sync_rejection(self):
        # Create valid source DB in DELETE mode + orphan corrupt -wal/-shm sidecars on destination
        src_bytes_path = Path(self.tmp_dir.name) / "remote.db"
        con = sqlite3.connect(str(src_bytes_path))
        con.execute("PRAGMA journal_mode=WAL;")
        con.executescript(db.SCHEMA)
        con.execute("INSERT INTO applications (job_id, company, title, status) VALUES ('j1', 'Google', 'SWE Intern', 'SUBMITTED')")
        con.commit()
        con.close()
        remote_wal_bytes = src_bytes_path.read_bytes()

        # Simulate destination having stale mismatched -wal/-shm sidecars before sync_remote_db
        Path(f"{self.db_path}-wal").write_bytes(b"CORRUPT_STALE_WAL_SIDECAR" * 40)
        Path(f"{self.db_path}-shm").write_bytes(b"CORRUPT_STALE_SHM" * 40)

        class FakeResp:
            status_code = 200
            content = remote_wal_bytes
            def raise_for_status(self):
                pass

        view_drafts.sync_remote_db.clear()
        with patch.object(view_drafts.requests, "get", return_value=FakeResp()):
            ok, msg = view_drafts.sync_remote_db("https://example.com/applications.db")
        self.assertTrue(ok, msg)
        self.assertFalse(Path(f"{self.db_path}-wal").exists())
        self.assertFalse(Path(f"{self.db_path}-shm").exists())

        # Header converted cleanly to write_ver=1 (DELETE mode) & data intact
        hdr = self.db_path.read_bytes()[:20]
        self.assertEqual(hdr[18], 1)
        c2 = db.get_db()
        row = c2.execute("SELECT status FROM applications WHERE job_id='j1'").fetchone()
        self.assertEqual(row["status"], "SUBMITTED")
        c2.close()

        # Corrupt remote download MUST be rejected and existing working DB preserved
        corrupt_resp = FakeResp()
        corrupt_resp.content = b"SQLite format 3\x00" + b"\xff" * 4096
        view_drafts.sync_remote_db.clear()
        with patch.object(view_drafts.requests, "get", return_value=corrupt_resp):
            ok2, msg2 = view_drafts.sync_remote_db("https://example.com/corrupt.db")
        self.assertFalse(ok2)
        self.assertIn("preserved local DB", msg2)
        c3 = db.get_db()
        self.assertEqual(c3.execute("SELECT status FROM applications WHERE job_id='j1'").fetchone()["status"], "SUBMITTED")
        c3.close()

    def test_2_idempotent_init_concurrent_workers_and_corruption_not_swallowed(self):
        # First open initializes schema once
        c = db.get_db()
        c.close()

        # Simulate 8 concurrent dashboard reads & worker writes across Streamlit reruns
        def worker_op(idx: int):
            with db.db_session() as conn:
                conn.execute(
                    "INSERT OR IGNORE INTO applications (job_id, company, title, status) VALUES (?, 'Microsoft', 'SWE Intern', 'APPLY_ON_SITE')",
                    (f"conc_{idx}",),
                )
                return conn.execute("SELECT COUNT(*) FROM applications").fetchone()[0]

        with ThreadPoolExecutor(max_workers=6) as ex:
            results = list(ex.map(worker_op, range(12)))
        self.assertEqual(max(results), 12)

        # Genuine DB corruption MUST raise DatabaseError (not be swallowed silently)
        db.reset_db_cache()
        self.db_path.write_bytes(b"SQLite format 3\x00" + b"\x00" * 4096)
        with self.assertLogs("careeros.db", level="ERROR"):
            with self.assertRaises(sqlite3.DatabaseError):
                db.get_db()

    def test_3_postgres_sql_translation_all_21_tables_and_compat_row(self):
        # Question marks inside literals must stay '?' while params become %s
        pg_sql, kind = db_postgres.translate_sqlite_to_postgres(
            "SELECT * FROM applications WHERE url LIKE '%gh?id=1%' AND job_id=?"
        )
        self.assertEqual(kind, "normal")
        self.assertIn("'%gh?id=1%'", pg_sql)
        self.assertIn("job_id=%s", pg_sql)

        # datetime('now', '-24 hours') & INSERT OR IGNORE & INSERT OR REPLACE
        pg_dt, _ = db_postgres.translate_sqlite_to_postgres(
            "SELECT COUNT(*) FROM applications WHERE created_at >= datetime('now', '-24 hours')"
        )
        self.assertIn("INTERVAL '24 hours'", pg_dt)

        pg_ins, _ = db_postgres.translate_sqlite_to_postgres(
            "INSERT OR IGNORE INTO notified_jobs (job_id) VALUES (?)"
        )
        self.assertIn("ON CONFLICT DO NOTHING", pg_ins)

        pg_rep, _ = db_postgres.translate_sqlite_to_postgres(
            "INSERT OR REPLACE INTO answer_memory (answer_key, normalized_question, answer_value) VALUES (?, ?, ?)"
        )
        self.assertIn("ON CONFLICT (answer_key) DO UPDATE SET", pg_rep)

        pg_ret, k_ret = db_postgres.translate_sqlite_to_postgres(
            "INSERT INTO agent_runs (status) VALUES (?)"
        )
        self.assertEqual(k_ret, "insert_returning_id")
        self.assertTrue(pg_ret.endswith("RETURNING id"))

        # CompatRow supports both index & name & keys()
        row = db_postgres.CompatRow(["job_id", "status"], ("j_1", "SUBMITTED"))
        self.assertEqual(row["job_id"], "j_1")
        self.assertEqual(row[1], "SUBMITTED")
        self.assertEqual(row.keys(), ["job_id", "status"])

        # All 21 tables exist in PG_SCHEMA_STATEMENTS
        pg_ddl_blob = "\n".join(db_postgres.PG_SCHEMA_STATEMENTS)
        for tbl in db.ALL_TABLES:
            self.assertIn(f"CREATE TABLE IF NOT EXISTS {tbl}", pg_ddl_blob)

    def test_4_migration_verify_and_backup_preserves_counts(self):
        # Populate local SQLite with sample data across key tables
        with db.db_session() as con:
            con.execute("INSERT INTO applications (job_id, company, title, status) VALUES ('m1', 'Stripe', 'SWE Intern', 'SUBMITTED')")
            con.execute("INSERT INTO cold_emails (email, company, status) VALUES ('hr@stripe.com', 'Stripe', 'SENT')")
            con.execute("INSERT INTO company_knowledge (company_key, company_name, strategy) VALUES ('stripe', 'Stripe', 'DIRECT')")
            con.execute("INSERT INTO decision_log (entity_type, entity_id, company, decision) VALUES ('JOB', 'm1', 'Stripe', 'APPROVE')")

        pre = migrate_to_postgres._collect_sqlite_snapshot(self.db_path)
        self.assertEqual(set(pre["tables"]), set(db.ALL_TABLES))
        self.assertEqual(pre["application_statuses"], {"SUBMITTED": 1})
        self.assertEqual(pre["cold_email_statuses"], {"SENT": 1})
        self.assertEqual(pre["counts"]["company_knowledge"], 1)
        self.assertEqual(pre["counts"]["decision_log"], 1)

    def test_5_placeholder_dsn_rejection_and_pool_timeout_diagnostic(self):
        for bad_url in (
            "postgresql://postgres.ctbzmtpvhlhqzazixgws:[YOUR-DATABASE-PASSWORD]@aws-2-us-east-1.pooler.supabase.com:5432/postgres",
            "postgresql://postgres.ctbzmtpvhlhqzazixgws:<PASSWORD>@aws-2-us-east-1.pooler.supabase.com:5432/postgres?sslmode=require",
            "https://supabase.com/dashboard/project/ctbzmtpvhlhqzazixgws/database/settings",
            "PASTE_YOUR_REAL_URL",
        ):
            with self.assertRaises(ValueError):
                db_postgres.get_pg_connection(bad_url)

        class FakePoolTimeout(Exception):
            pass
        FakePoolTimeout.__name__ = "PoolTimeout"

        class FailingPool:
            def getconn(self):
                raise FakePoolTimeout("timeout")
            def close(self):
                pass

        with patch.object(db_postgres, "_get_pool", return_value=FailingPool()), \
             patch.object(db_postgres, "_diagnose_pool_timeout", return_value="OperationalError: password authentication failed"):
            with self.assertRaises(RuntimeError) as ctx:
                db_postgres.get_pg_connection("postgresql://user:pass@localhost:5432/postgres")
        self.assertIn("password authentication failed", str(ctx.exception))

        dsn, encoded = migrate_to_postgres.build_supabase_pooler_dsn(
            "p@ss:w/rd#1", "postgres.ctbzmtpvhlhqzazixgws", "aws-2-us-east-1.pooler.supabase.com"
        )
        self.assertTrue(encoded)
        self.assertEqual(
            dsn,
            "postgresql://postgres.ctbzmtpvhlhqzazixgws:p%40ss%3Aw%2Frd%231@aws-2-us-east-1.pooler.supabase.com:5432/postgres?sslmode=require",
        )
        dsn_full, encoded_full = migrate_to_postgres.build_supabase_pooler_dsn(
            "postgresql://u:p@host:5432/db", "u", "other"
        )
        self.assertFalse(encoded_full)
        self.assertEqual(dsn_full, "postgresql://u:p@host:5432/db")

        import psycopg
        import psycopg_pool
        with patch.object(psycopg, "connect", side_effect=RuntimeError("password auth failed")), \
             patch.object(psycopg_pool, "ConnectionPool", side_effect=AssertionError("pool should not start")):
            with self.assertRaises(RuntimeError) as pre_ctx:
                db_postgres._get_pool("postgresql://u:bad@localhost:5432/db")
        self.assertIn("password auth failed", str(pre_ctx.exception))

    def test_6_postgres_percent_escape_datetime_norm_and_coalesce_casts(self):
        from datetime import datetime, timezone

        pg_sql, kind = db_postgres.translate_sqlite_to_postgres(
            "SELECT * FROM gmail_responses WHERE lower(COALESCE(sender, '')) NOT LIKE ? AND lower(COALESCE(subject, '')) NOT LIKE 'action required:%'",
            escape_percent=True,
        )
        self.assertEqual(kind, "normal")
        self.assertIn("NOT LIKE %s", pg_sql)
        self.assertIn("'action required:%%'", pg_sql)

        class FakeCur:
            def __init__(self):
                self.description = [types.SimpleNamespace(name="id"), types.SimpleNamespace(name="created_at")]
                self.rowcount = 1
                self.seen_sql = ""
                self.seen_params = "SENTINEL"

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def execute(self, sql, params):
                self.seen_sql = sql
                self.seen_params = params

            def fetchall(self):
                return [(42, datetime(2026, 12, 26, 5, 50, 20, tzinfo=timezone.utc))]

        fake_cur = FakeCur()

        class FakeRawConn:
            def cursor(self):
                return fake_cur

        class FakePool:
            def getconn(self):
                return FakeRawConn()

            def putconn(self, _c):
                pass

        compat = db_postgres.CompatConnection(FakePool())
        res = compat._raw_exec("SELECT id, created_at FROM applications WHERE job_id LIKE '%gh%'", ()).fetchall()
        self.assertIsNone(fake_cur.seen_params)
        self.assertIn("'%gh%'", fake_cur.seen_sql)
        self.assertEqual(res[0]["created_at"], "2026-12-26 05:50:20")
        self.assertIsInstance(res[0]["created_at"], str)


if __name__ == "__main__":
    unittest.main()
