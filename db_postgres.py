"""PostgreSQL shared persistence & SQLite-SQL compatibility adapter for CareerOS."""
from __future__ import annotations

import atexit
from collections.abc import Iterator
from datetime import datetime, timezone
import logging
import os
import re
import threading
from typing import Any

logger = logging.getLogger("careeros.postgres")

_POOL_LOCK = threading.Lock()
_POOL = None
_POOL_DSN = ""
_PG_SCHEMA_INITIALIZED = False

SERIAL_ID_TABLES = frozenset({
    "applications",
    "cold_emails",
    "knowledge_facts",
    "decision_log",
    "application_events",
    "agent_runs",
    "gmail_responses",
    "email_delivery_logs",
    "referrals",
})

TABLE_PK_MAP = {
    "applications": "job_id",
    "cold_emails": "email",
    "cold_scanned_domains": "domain",
    "company_knowledge": "company_key",
    "gmail_checkpoints": "account",
    "integration_health": "integration_key",
    "email_optouts": "pattern",
    "email_domains": "domain",
    "sender_account_health": "account",
    "mnc_companies": "company_key",
    "source_registry": "source_id",
    "psu_opportunities": "job_id",
    "answer_memory": "answer_key",
    "notified_jobs": "job_id",
}

PG_SCHEMA_STATEMENTS = [
    """CREATE TABLE IF NOT EXISTS applications (
        id BIGSERIAL PRIMARY KEY,
        job_id TEXT UNIQUE NOT NULL,
        company TEXT,
        title TEXT,
        url TEXT,
        description TEXT,
        score INTEGER,
        rationale TEXT,
        draft_answers TEXT,
        status TEXT DEFAULT 'DISCOVERED',
        attempt INTEGER DEFAULT 0,
        screenshot_path TEXT,
        created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        company_priority TEXT DEFAULT 'P4',
        company_category TEXT DEFAULT '',
        is_mnc_employer INTEGER DEFAULT 0,
        published_at TEXT,
        first_seen_at TEXT,
        deadline_at TEXT,
        canonical_key TEXT,
        last_verified_at TEXT,
        employment_type TEXT,
        source_job_id TEXT,
        form_report TEXT
    )""",
    "CREATE INDEX IF NOT EXISTS idx_status ON applications(status)",
    "CREATE INDEX IF NOT EXISTS idx_apps_priority ON applications(company_priority, status)",
    "CREATE INDEX IF NOT EXISTS idx_apps_canonical ON applications(canonical_key)",

    """CREATE TABLE IF NOT EXISTS cold_emails (
        id BIGSERIAL PRIMARY KEY,
        email TEXT UNIQUE NOT NULL,
        company TEXT,
        domain TEXT,
        role_focus TEXT,
        source TEXT,
        source_url TEXT,
        status TEXT DEFAULT 'QUEUED',
        subject TEXT,
        body TEXT,
        error_msg TEXT,
        created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        sent_at TEXT,
        followup_count INTEGER DEFAULT 0,
        followup_sent_at TEXT,
        delivery_status TEXT DEFAULT 'QUEUED',
        retry_count INTEGER DEFAULT 0,
        next_retry_at TEXT,
        gmail_retry_until TEXT,
        message_id TEXT,
        last_error_code TEXT
    )""",
    "CREATE INDEX IF NOT EXISTS idx_cold_status ON cold_emails(status)",

    """CREATE TABLE IF NOT EXISTS cold_scanned_domains (
        domain TEXT PRIMARY KEY,
        checked_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
    )""",

    """CREATE TABLE IF NOT EXISTS company_knowledge (
        company_key TEXT PRIMARY KEY,
        company_name TEXT,
        primary_domain TEXT,
        ats_platform TEXT,
        is_mnc INTEGER DEFAULT 0,
        total_jobs INTEGER DEFAULT 0,
        submitted_count INTEGER DEFAULT 0,
        captcha_count INTEGER DEFAULT 0,
        failed_count INTEGER DEFAULT 0,
        rejected_count INTEGER DEFAULT 0,
        avg_score DOUBLE PRECISION DEFAULT 0,
        hr_sent_count INTEGER DEFAULT 0,
        hr_bounce_count INTEGER DEFAULT 0,
        hr_auto_reply_count INTEGER DEFAULT 0,
        hr_human_reply_count INTEGER DEFAULT 0,
        strategy TEXT,
        confidence DOUBLE PRECISION DEFAULT 0.5,
        belief_summary TEXT,
        updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        portal_redirect_count INTEGER DEFAULT 0,
        ack_count INTEGER DEFAULT 0,
        interview_count INTEGER DEFAULT 0,
        referral_count INTEGER DEFAULT 0
    )""",

    """CREATE TABLE IF NOT EXISTS knowledge_facts (
        id BIGSERIAL PRIMARY KEY,
        subject TEXT NOT NULL,
        predicate TEXT NOT NULL,
        object TEXT NOT NULL,
        confidence DOUBLE PRECISION DEFAULT 0.8,
        source TEXT,
        created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(subject, predicate, object)
    )""",
    "CREATE INDEX IF NOT EXISTS idx_kfacts_subj ON knowledge_facts(subject)",

    """CREATE TABLE IF NOT EXISTS decision_log (
        id BIGSERIAL PRIMARY KEY,
        entity_type TEXT NOT NULL,
        entity_id TEXT,
        company TEXT,
        decision TEXT NOT NULL,
        priority_score DOUBLE PRECISION DEFAULT 0,
        confidence DOUBLE PRECISION DEFAULT 0.5,
        reasoning TEXT,
        facts_used TEXT,
        created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
    )""",
    "CREATE INDEX IF NOT EXISTS idx_decisions_created ON decision_log(created_at)",

    """CREATE TABLE IF NOT EXISTS application_events (
        id BIGSERIAL PRIMARY KEY,
        job_id TEXT NOT NULL,
        stage TEXT NOT NULL,
        note TEXT,
        source TEXT DEFAULT 'system',
        created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
    )""",
    "CREATE INDEX IF NOT EXISTS idx_appevents_job ON application_events(job_id)",

    """CREATE TABLE IF NOT EXISTS integration_health (
        integration_key TEXT PRIMARY KEY,
        company TEXT NOT NULL,
        adapter TEXT NOT NULL,
        tier TEXT DEFAULT 'enterprise',
        status TEXT DEFAULT 'UNKNOWN',
        live_openings INTEGER DEFAULT 0,
        new_jobs INTEGER DEFAULT 0,
        first_24h_jobs INTEGER DEFAULT 0,
        last_error TEXT,
        checked_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
    )""",

    """CREATE TABLE IF NOT EXISTS agent_runs (
        id BIGSERIAL PRIMARY KEY,
        started_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        finished_at TEXT,
        status TEXT DEFAULT 'RUNNING',
        new_jobs INTEGER DEFAULT 0,
        first_24h_jobs INTEGER DEFAULT 0,
        submitted_count INTEGER DEFAULT 0,
        emails_sent INTEGER DEFAULT 0,
        replies_learned INTEGER DEFAULT 0,
        error_summary TEXT
    )""",

    """CREATE TABLE IF NOT EXISTS email_optouts (
        pattern TEXT PRIMARY KEY,
        reason TEXT,
        created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
    )""",

    """CREATE TABLE IF NOT EXISTS gmail_responses (
        id BIGSERIAL PRIMARY KEY,
        msg_key TEXT UNIQUE NOT NULL,
        sender TEXT,
        subject TEXT,
        company TEXT,
        job_id TEXT,
        category TEXT NOT NULL,
        summary TEXT,
        suggested_reply TEXT,
        requires_approval INTEGER DEFAULT 1,
        status TEXT DEFAULT 'NEW',
        created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        thread_id TEXT,
        is_automated INTEGER DEFAULT 0,
        is_human_actionable INTEGER DEFAULT 0,
        headers_summary TEXT,
        low_priority_notified INTEGER DEFAULT 0
    )""",
    "CREATE INDEX IF NOT EXISTS idx_gmail_resp_cat ON gmail_responses(category)",

    """CREATE TABLE IF NOT EXISTS email_domains (
        domain TEXT PRIMARY KEY,
        has_mx INTEGER DEFAULT 0,
        mx_hosts TEXT,
        dns_ok INTEGER DEFAULT 1,
        smtp_refused_count INTEGER DEFAULT 0,
        temp_failure_count INTEGER DEFAULT 0,
        perm_bounce_count INTEGER DEFAULT 0,
        accepted_count INTEGER DEFAULT 0,
        confirmed_delivered_count INTEGER DEFAULT 0,
        last_error TEXT,
        cooldown_until TEXT,
        checked_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
    )""",

    """CREATE TABLE IF NOT EXISTS sender_account_health (
        account TEXT PRIMARY KEY,
        status TEXT DEFAULT 'HEALTHY',
        last_error TEXT,
        consecutive_failures INTEGER DEFAULT 0,
        sent_24h INTEGER DEFAULT 0,
        rate_limited_until TEXT,
        updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
    )""",

    """CREATE TABLE IF NOT EXISTS email_delivery_logs (
        id BIGSERIAL PRIMARY KEY,
        cold_email_id INTEGER,
        email TEXT NOT NULL,
        domain TEXT,
        kind TEXT DEFAULT 'COLD_OUTREACH',
        delivery_status TEXT NOT NULL,
        attempt INTEGER DEFAULT 1,
        smtp_port INTEGER,
        error_code TEXT,
        detail TEXT,
        created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
    )""",
    "CREATE INDEX IF NOT EXISTS idx_delivery_logs_email ON email_delivery_logs(email)",

    """CREATE TABLE IF NOT EXISTS gmail_checkpoints (
        account TEXT PRIMARY KEY,
        last_uid INTEGER DEFAULT 0,
        last_msg_id TEXT,
        updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
    )""",

    """CREATE TABLE IF NOT EXISTS mnc_companies (
        company_key TEXT PRIMARY KEY,
        company_name TEXT NOT NULL,
        category TEXT NOT NULL,
        priority_tier TEXT NOT NULL DEFAULT 'P4',
        is_mnc INTEGER DEFAULT 0,
        domain TEXT,
        career_portal_url TEXT,
        ats_platform TEXT DEFAULT 'career_portal',
        ats_slug TEXT,
        integration_status TEXT DEFAULT 'PORTAL_MAPPED',
        active_openings INTEGER DEFAULT 0,
        new_24h_count INTEGER DEFAULT 0,
        last_checked_at TEXT,
        updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
    )""",
    "CREATE INDEX IF NOT EXISTS idx_mnc_tier ON mnc_companies(priority_tier)",

    """CREATE TABLE IF NOT EXISTS referrals (
        id BIGSERIAL PRIMARY KEY,
        job_id TEXT NOT NULL,
        company TEXT NOT NULL,
        role_title TEXT,
        job_url TEXT,
        contact_name TEXT,
        contact_role TEXT,
        contact_email TEXT,
        contact_source TEXT,
        status TEXT DEFAULT 'CONTACT_IDENTIFIED',
        pitch_subject TEXT,
        pitch_body TEXT,
        created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(job_id, contact_email)
    )""",
    "CREATE INDEX IF NOT EXISTS idx_referrals_status ON referrals(status)",

    """CREATE TABLE IF NOT EXISTS source_registry (
        source_id TEXT PRIMARY KEY,
        company_id TEXT,
        company_name TEXT NOT NULL,
        official_domain TEXT,
        careers_url TEXT,
        ats_platform TEXT,
        ats_board_id TEXT,
        source_type TEXT DEFAULT 'private_mnc',
        country_coverage TEXT DEFAULT 'India / Global',
        api_or_feed_url TEXT,
        integration_status TEXT DEFAULT 'PORTAL_MAPPED',
        last_successful_scan TEXT,
        last_error TEXT,
        jobs_discovered INTEGER DEFAULT 0,
        verification_status TEXT DEFAULT 'UNVERIFIED',
        verified_at TEXT,
        updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
    )""",
    "CREATE INDEX IF NOT EXISTS idx_source_reg_type ON source_registry(source_type, integration_status)",

    """CREATE TABLE IF NOT EXISTS psu_opportunities (
        job_id TEXT PRIMARY KEY,
        organization TEXT NOT NULL,
        category TEXT DEFAULT 'PSU & Government',
        title TEXT NOT NULL,
        url TEXT NOT NULL,
        description TEXT,
        published_at TEXT,
        first_seen_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        last_verified_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
        deadline_at TEXT,
        eligibility_note TEXT,
        status TEXT DEFAULT 'ACTIVE'
    )""",

    """CREATE TABLE IF NOT EXISTS answer_memory (
        answer_key TEXT PRIMARY KEY,
        normalized_question TEXT NOT NULL,
        canonical_field TEXT,
        answer_value TEXT NOT NULL,
        category TEXT DEFAULT 'UNKNOWN',
        scope TEXT DEFAULT 'universal',
        company TEXT DEFAULT '',
        ats_platform TEXT DEFAULT '',
        confirmed INTEGER DEFAULT 1,
        updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
    )""",
    "CREATE INDEX IF NOT EXISTS idx_answer_mem_field ON answer_memory(canonical_field)",

    """CREATE TABLE IF NOT EXISTS notified_jobs (
        job_id TEXT PRIMARY KEY,
        notified_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
    )""",
]


def get_database_url() -> str:
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        return ""
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    return url


def _replace_qmarks_outside_quotes(sql: str, escape_percent: bool = False) -> str:
    out: list[str] = []
    in_single = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_single and i + 1 < n and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_single = not in_single
        elif ch == "?" and not in_single:
            out.append("%s")
        elif ch == "%" and escape_percent:
            if not in_single and sql[i:i + 2] in ("%s", "%b", "%t", "%%"):
                out.append(sql[i:i + 2])
                i += 2
                continue
            out.append("%%")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def translate_sqlite_to_postgres(sql: str, escape_percent: bool = False) -> tuple[str, str]:
    """Translate CareerOS SQLite SQL idioms into safe parameterized PostgreSQL SQL.

    Returns `(pg_sql, kind)` where kind is `'normal'`, `'pragma_noop'`, or `'pragma_table_info:<table>'`.
    """
    raw = (sql or "").strip()
    if not raw:
        return "", "noop"

    m_ti = re.match(r"^PRAGMA\s+table_info\(([^)]+)\)\s*;?$", raw, re.IGNORECASE)
    if m_ti:
        tbl = m_ti.group(1).strip().strip("'\"`")
        pg = (
            "SELECT ordinal_position - 1 AS cid, column_name AS name, data_type AS type, "
            "CASE WHEN is_nullable='NO' THEN 1 ELSE 0 END AS notnull, "
            "column_default AS dflt_value, 0 AS pk "
            "FROM information_schema.columns WHERE table_schema='public' AND table_name=%s "
            "ORDER BY ordinal_position"
        )
        return f"{pg}::TABLE:{tbl}", "pragma_table_info"

    if re.match(r"^PRAGMA\s+", raw, re.IGNORECASE):
        return "", "pragma_noop"

    out = raw
    # sqlite_master -> information_schema.tables
    out = re.sub(
        r"SELECT\s+1\s+FROM\s+sqlite_master\s+WHERE\s+type\s*=\s*'table'\s+AND\s+name\s*=\s*(\?|%s|'[^']+')",
        r"SELECT 1 FROM information_schema.tables WHERE table_schema='public' AND table_name=\1",
        out,
        flags=re.IGNORECASE,
    )

    # datetime('now', '<offset>') -> ((CURRENT_TIMESTAMP AT TIME ZONE 'UTC') + INTERVAL '<offset>')
    def _dt_offset_repl(m: re.Match) -> str:
        off = m.group(1).strip()
        if off.startswith("-"):
            return f"((CURRENT_TIMESTAMP AT TIME ZONE 'UTC') - INTERVAL '{off[1:].strip()}')"
        if off.startswith("+"):
            return f"((CURRENT_TIMESTAMP AT TIME ZONE 'UTC') + INTERVAL '{off[1:].strip()}')"
        return f"((CURRENT_TIMESTAMP AT TIME ZONE 'UTC') + INTERVAL '{off}')"

    out = re.sub(r"datetime\(\s*'now'\s*,\s*'([^']+)'\s*\)", _dt_offset_repl, out, flags=re.IGNORECASE)
    out = re.sub(r"datetime\(\s*'now'\s*\)", "CURRENT_TIMESTAMP", out, flags=re.IGNORECASE)

    # Handle string vs timestamp comparisons cleanly when created_at/updated_at are TIMESTAMPTZ and others TEXT
    # Rewrite INSERT OR IGNORE INTO tbl ... -> INSERT INTO tbl ... ON CONFLICT DO NOTHING
    had_on_conflict = bool(re.search(r"\bON\s+CONFLICT\b", out, re.IGNORECASE))
    if re.match(r"^\s*INSERT\s+OR\s+IGNORE\s+INTO\s+", out, re.IGNORECASE):
        out = re.sub(r"^\s*INSERT\s+OR\s+IGNORE\s+INTO\s+", "INSERT INTO ", out, flags=re.IGNORECASE)
        if not had_on_conflict:
            out = out.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
        had_on_conflict = True

    # Rewrite INSERT OR REPLACE INTO tbl (cols...) VALUES (...) -> ON CONFLICT (pk) DO UPDATE SET col=excluded.col
    m_rep = re.match(r"^\s*INSERT\s+OR\s+REPLACE\s+INTO\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*\(([^)]+)\)", out, re.IGNORECASE)
    if m_rep:
        tbl = m_rep.group(1).lower()
        cols = [c.strip().strip('"') for c in m_rep.group(2).split(",")]
        pk = TABLE_PK_MAP.get(tbl, cols[0])
        upd_cols = [c for c in cols if c != pk]
        out = re.sub(r"^\s*INSERT\s+OR\s+REPLACE\s+INTO\s+", "INSERT INTO ", out, flags=re.IGNORECASE)
        if upd_cols:
            set_clause = ", ".join(f"{c}=EXCLUDED.{c}" for c in upd_cols)
            out = out.rstrip().rstrip(";") + f" ON CONFLICT ({pk}) DO UPDATE SET {set_clause}"
        else:
            out = out.rstrip().rstrip(";") + f" ON CONFLICT ({pk}) DO NOTHING"
        had_on_conflict = True

    out = _replace_qmarks_outside_quotes(out, escape_percent=escape_percent)

    # Auto-add RETURNING id for inserts into SERIAL ID tables so cur.lastrowid works
    m_ins = re.match(r"^\s*INSERT\s+INTO\s+([a-zA-Z_][a-zA-Z0-9_]*)\b", out, re.IGNORECASE)
    kind = "normal"
    if m_ins and not had_on_conflict and not re.search(r"\bRETURNING\b", out, re.IGNORECASE):
        tbl = m_ins.group(1).lower()
        if tbl in SERIAL_ID_TABLES:
            out = out.rstrip().rstrip(";") + " RETURNING id"
            kind = "insert_returning_id"

    return out, kind


class CompatRow:
    """Row object supporting BOTH index access (row[0]) and column-name access (row['col']) & keys()."""
    __slots__ = ("_cols", "_vals", "_map")

    def __init__(self, cols: list[str], vals: tuple[Any, ...]):
        self._cols = cols
        self._vals = vals
        self._map = {c: v for c, v in zip(cols, vals)}

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._vals[key]
        return self._map[key]

    def get(self, key: str, default=None):
        return self._map.get(key, default)

    def keys(self) -> list[str]:
        return list(self._cols)

    def __iter__(self) -> Iterator[Any]:
        return iter(self._vals)

    def __len__(self) -> int:
        return len(self._vals)

    def __contains__(self, key: object) -> bool:
        return key in self._map

    def __repr__(self) -> str:
        return repr(self._map)


class CompatCursor:
    def __init__(self, cols: list[str], rows: list[CompatRow], rowcount: int, lastrowid: int | None):
        self._cols = cols
        self._rows = rows
        self._pos = 0
        self.rowcount = rowcount
        self.lastrowid = lastrowid

    def fetchone(self) -> CompatRow | None:
        if self._pos >= len(self._rows):
            return None
        r = self._rows[self._pos]
        self._pos += 1
        return r

    def fetchall(self) -> list[CompatRow]:
        rem = self._rows[self._pos:]
        self._pos = len(self._rows)
        return rem

    def __iter__(self) -> Iterator[CompatRow]:
        return iter(self.fetchall())


class CompatConnection:
    """Connection wrapper around pooled psycopg3 connection matching sqlite3.Connection API."""

    def __init__(self, pool):
        self._pool = pool
        self._conn = pool.getconn()
        self._closed = False
        self.is_postgres = True

    def _raw_exec(self, sql: str, params=None) -> CompatCursor:
        param_tuple = tuple(params) if params is not None else ()
        has_params = len(param_tuple) > 0
        pg_sql, kind = translate_sqlite_to_postgres(sql, escape_percent=has_params)
        if kind in ("noop", "pragma_noop"):
            return CompatCursor([], [], 0, None)
        if kind == "pragma_table_info":
            real_sql, tbl = pg_sql.split("::TABLE:", 1)
            param_tuple = (tbl,)
            has_params = True
            pg_sql = real_sql

        with self._conn.cursor() as cur:
            cur.execute(pg_sql, param_tuple if has_params else None)
            lastrowid = None
            rows: list[CompatRow] = []
            cols: list[str] = []
            if cur.description is not None:
                cols = [d.name for d in cur.description]
                raw_rows = cur.fetchall()
                rows = [
                    CompatRow(
                        cols,
                        tuple(
                            v.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
                            if isinstance(v, datetime) and v.tzinfo is not None
                            else (v.strftime("%Y-%m-%d %H:%M:%S") if isinstance(v, datetime) else v)
                            for v in r
                        ),
                    )
                    for r in raw_rows
                ]
                if kind == "insert_returning_id" and raw_rows:
                    lastrowid = raw_rows[0][0]
            return CompatCursor(cols, rows, cur.rowcount if cur.rowcount is not None else 0, lastrowid)

    def execute(self, sql: str, params=None) -> CompatCursor:
        try:
            return self._raw_exec(sql, params)
        except Exception as exc:
            logger.error("PostgreSQL execute error (%s): %s | SQL=%.180s", type(exc).__name__, exc, sql)
            raise

    def executemany(self, sql: str, seq_of_params) -> CompatCursor:
        pg_sql, kind = translate_sqlite_to_postgres(sql)
        if kind in ("noop", "pragma_noop"):
            return CompatCursor([], [], 0, None)
        with self._conn.cursor() as cur:
            cur.executemany(pg_sql, [tuple(p) for p in seq_of_params])
            return CompatCursor([], [], cur.rowcount if cur.rowcount is not None else 0, None)

    def executescript(self, script: str) -> None:
        for stmt in script.split(";"):
            st = stmt.strip()
            if st:
                self.execute(st)

    def commit(self) -> None:
        if not self._closed:
            self._conn.commit()

    def rollback(self) -> None:
        if not self._closed:
            self._conn.rollback()

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            try:
                self._conn.rollback()
            except Exception:
                pass
            try:
                self._pool.putconn(self._conn)
            except Exception:
                pass

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass

    def __enter__(self) -> CompatConnection:
        return self

    def __exit__(self, exc_type, _exc_val, _exc_tb) -> None:
        try:
            if exc_type is None:
                self.commit()
            else:
                self.rollback()
        finally:
            self.close()


def _get_pool(dsn: str):
    global _POOL, _POOL_DSN
    with _POOL_LOCK:
        if _POOL is not None and _POOL_DSN == dsn:
            return _POOL
        if _POOL is not None:
            try:
                _POOL.close()
            except Exception:
                pass
            _POOL = None
            _POOL_DSN = ""
        # Single-shot preflight prevents psycopg_pool background retries from tripping Supabase ECIRCUITBREAKER
        try:
            import psycopg
            with psycopg.connect(dsn, connect_timeout=8):
                pass
        except Exception as exc:
            raise RuntimeError(f"PostgreSQL connection failed ({type(exc).__name__}: {exc})") from exc

        from psycopg_pool import ConnectionPool
        _POOL = ConnectionPool(
            conninfo=dsn,
            min_size=1,
            max_size=24,
            timeout=15.0,
            kwargs={"connect_timeout": 8},
            check=ConnectionPool.check_connection,
        )
        _POOL_DSN = dsn
        return _POOL


def ensure_pg_schema(con: CompatConnection) -> None:
    global _PG_SCHEMA_INITIALIZED
    with _POOL_LOCK:
        if _PG_SCHEMA_INITIALIZED:
            return
        for stmt in PG_SCHEMA_STATEMENTS:
            con._raw_exec(stmt)
        con.commit()
        _PG_SCHEMA_INITIALIZED = True


_PLACEHOLDER_MARKERS = (
    "PASTE_YOUR_",
    "USER:PASSWORD@HOST",
    "[YOUR-DATABASE-PASSWORD]",
    "[YOUR-PASSWORD]",
    "<YOUR-PASSWORD>",
    "<PASSWORD>",
    "PUT_YOUR_REAL_PASSWORD_HERE",
    "YOUR_ACTUAL_PASSWORD",
    "YOUR_REAL_HOST",
)


def _diagnose_pool_timeout(url: str) -> str:
    try:
        import psycopg
        with psycopg.connect(url, connect_timeout=8) as _probe:
            return "Direct psycopg probe succeeded; pool acquire timed out."
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"


def get_pg_connection(dsn: str | None = None) -> CompatConnection:
    url = (dsn or get_database_url()).strip()
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if not url:
        raise RuntimeError("DATABASE_URL is not configured.")
    matched_placeholder = next((m for m in _PLACEHOLDER_MARKERS if m in url), None)
    if matched_placeholder:
        raise ValueError(
            f"Invalid DATABASE_URL: input still contains literal placeholder '{matched_placeholder}'. Replace it with your actual password."
        )
    if not url.startswith("postgresql://"):
        preview = url.split("://", 1)[0] + "://..." if "://" in url else f"(non-postgresql input, {len(url)} chars)"
        raise ValueError(
            f"Invalid DATABASE_URL: expected postgresql:// URI, got {preview}. Do not paste an https:// browser URL."
        )
    pool = _get_pool(url)
    try:
        con = CompatConnection(pool)
    except Exception as exc:
        if type(exc).__name__ == "PoolTimeout":
            detail = _diagnose_pool_timeout(url)
            reset_pg_cache()
            raise RuntimeError(f"PostgreSQL connection failed ({detail})") from exc
        raise
    ensure_pg_schema(con)
    return con


def reset_pg_cache() -> None:
    global _POOL, _POOL_DSN, _PG_SCHEMA_INITIALIZED
    with _POOL_LOCK:
        if _POOL is not None:
            try:
                _POOL.close()
            except Exception:
                pass
        _POOL = None
        _POOL_DSN = ""
        _PG_SCHEMA_INITIALIZED = False


atexit.register(reset_pg_cache)
