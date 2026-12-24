"""CareerOS unified database layer: hardened SQLite + optional shared PostgreSQL (Supabase/Neon)."""
from __future__ import annotations

from contextlib import contextmanager
import logging
import os
from pathlib import Path
import random
import sqlite3
import threading
import time

logger = logging.getLogger("careeros.db")

DB = Path("data/applications.db")

_INIT_LOCK = threading.Lock()
_INITIALIZED_SIGNATURES: set[tuple[str, int]] = set()

ALL_TABLES = (
    "applications",
    "cold_emails",
    "cold_scanned_domains",
    "company_knowledge",
    "knowledge_facts",
    "decision_log",
    "application_events",
    "integration_health",
    "agent_runs",
    "email_optouts",
    "gmail_responses",
    "email_domains",
    "sender_account_health",
    "email_delivery_logs",
    "gmail_checkpoints",
    "mnc_companies",
    "referrals",
    "source_registry",
    "psu_opportunities",
    "answer_memory",
    "notified_jobs",
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS applications (
    id INTEGER PRIMARY KEY,
    job_id TEXT UNIQUE NOT NULL,
    company TEXT, title TEXT, url TEXT,
    description TEXT,
    score INTEGER, rationale TEXT,
    draft_answers TEXT,
    status TEXT DEFAULT 'DISCOVERED',
    attempt INTEGER DEFAULT 0,
    screenshot_path TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_status ON applications(status);

CREATE TABLE IF NOT EXISTS cold_emails (
    id INTEGER PRIMARY KEY,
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
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    sent_at TIMESTAMP,
    followup_count INTEGER DEFAULT 0,
    followup_sent_at TIMESTAMP,
    delivery_status TEXT DEFAULT 'QUEUED',
    retry_count INTEGER DEFAULT 0,
    next_retry_at TIMESTAMP,
    gmail_retry_until TIMESTAMP,
    message_id TEXT,
    last_error_code TEXT
);
CREATE INDEX IF NOT EXISTS idx_cold_status ON cold_emails(status);

CREATE TABLE IF NOT EXISTS cold_scanned_domains (
    domain TEXT PRIMARY KEY,
    checked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS company_knowledge (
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
    avg_score REAL DEFAULT 0,
    hr_sent_count INTEGER DEFAULT 0,
    hr_bounce_count INTEGER DEFAULT 0,
    hr_auto_reply_count INTEGER DEFAULT 0,
    hr_human_reply_count INTEGER DEFAULT 0,
    strategy TEXT,
    confidence REAL DEFAULT 0.5,
    belief_summary TEXT,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS knowledge_facts (
    id INTEGER PRIMARY KEY,
    subject TEXT NOT NULL,
    predicate TEXT NOT NULL,
    object TEXT NOT NULL,
    confidence REAL DEFAULT 0.8,
    source TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(subject, predicate, object)
);
CREATE INDEX IF NOT EXISTS idx_kfacts_subj ON knowledge_facts(subject);

CREATE TABLE IF NOT EXISTS decision_log (
    id INTEGER PRIMARY KEY,
    entity_type TEXT NOT NULL,
    entity_id TEXT,
    company TEXT,
    decision TEXT NOT NULL,
    priority_score REAL DEFAULT 0,
    confidence REAL DEFAULT 0.5,
    reasoning TEXT,
    facts_used TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_decisions_created ON decision_log(created_at);

CREATE TABLE IF NOT EXISTS application_events (
    id INTEGER PRIMARY KEY,
    job_id TEXT NOT NULL,
    stage TEXT NOT NULL,
    note TEXT,
    source TEXT DEFAULT 'system',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_appevents_job ON application_events(job_id);

CREATE TABLE IF NOT EXISTS integration_health (
    integration_key TEXT PRIMARY KEY,
    company TEXT NOT NULL,
    adapter TEXT NOT NULL,
    tier TEXT DEFAULT 'enterprise',
    status TEXT DEFAULT 'UNKNOWN',
    live_openings INTEGER DEFAULT 0,
    new_jobs INTEGER DEFAULT 0,
    first_24h_jobs INTEGER DEFAULT 0,
    last_error TEXT,
    checked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS agent_runs (
    id INTEGER PRIMARY KEY,
    started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    finished_at TIMESTAMP,
    status TEXT DEFAULT 'RUNNING',
    new_jobs INTEGER DEFAULT 0,
    first_24h_jobs INTEGER DEFAULT 0,
    submitted_count INTEGER DEFAULT 0,
    emails_sent INTEGER DEFAULT 0,
    replies_learned INTEGER DEFAULT 0,
    error_summary TEXT
);

CREATE TABLE IF NOT EXISTS email_optouts (
    pattern TEXT PRIMARY KEY,
    reason TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS gmail_responses (
    id INTEGER PRIMARY KEY,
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
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_gmail_resp_cat ON gmail_responses(category);

CREATE TABLE IF NOT EXISTS email_domains (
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
    cooldown_until TIMESTAMP,
    checked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS sender_account_health (
    account TEXT PRIMARY KEY,
    status TEXT DEFAULT 'HEALTHY',
    last_error TEXT,
    consecutive_failures INTEGER DEFAULT 0,
    sent_24h INTEGER DEFAULT 0,
    rate_limited_until TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS email_delivery_logs (
    id INTEGER PRIMARY KEY,
    cold_email_id INTEGER,
    email TEXT NOT NULL,
    domain TEXT,
    kind TEXT DEFAULT 'COLD_OUTREACH',
    delivery_status TEXT NOT NULL,
    attempt INTEGER DEFAULT 1,
    smtp_port INTEGER,
    error_code TEXT,
    detail TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_delivery_logs_email ON email_delivery_logs(email);

CREATE TABLE IF NOT EXISTS gmail_checkpoints (
    account TEXT PRIMARY KEY,
    last_uid INTEGER DEFAULT 0,
    last_msg_id TEXT,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS mnc_companies (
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
    last_checked_at TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_mnc_tier ON mnc_companies(priority_tier);

CREATE TABLE IF NOT EXISTS referrals (
    id INTEGER PRIMARY KEY,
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
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(job_id, contact_email)
);
CREATE INDEX IF NOT EXISTS idx_referrals_status ON referrals(status);

CREATE TABLE IF NOT EXISTS source_registry (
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
    last_successful_scan TIMESTAMP,
    last_error TEXT,
    jobs_discovered INTEGER DEFAULT 0,
    verification_status TEXT DEFAULT 'UNVERIFIED',
    verified_at TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_source_reg_type ON source_registry(source_type, integration_status);

CREATE TABLE IF NOT EXISTS psu_opportunities (
    job_id TEXT PRIMARY KEY,
    organization TEXT NOT NULL,
    category TEXT DEFAULT 'PSU & Government',
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    description TEXT,
    published_at TIMESTAMP,
    first_seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_verified_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    deadline_at TIMESTAMP,
    eligibility_note TEXT,
    status TEXT DEFAULT 'ACTIVE'
);

CREATE TABLE IF NOT EXISTS answer_memory (
    answer_key TEXT PRIMARY KEY,
    normalized_question TEXT NOT NULL,
    canonical_field TEXT,
    answer_value TEXT NOT NULL,
    category TEXT DEFAULT 'UNKNOWN',
    scope TEXT DEFAULT 'universal',
    company TEXT DEFAULT '',
    ats_platform TEXT DEFAULT '',
    confirmed INTEGER DEFAULT 1,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_answer_mem_field ON answer_memory(canonical_field);

CREATE TABLE IF NOT EXISTS notified_jobs (
    job_id TEXT PRIMARY KEY,
    notified_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""


def using_postgres() -> bool:
    """Return True when DATABASE_URL is configured for shared PostgreSQL."""
    return bool(os.getenv("DATABASE_URL", "").strip())


def reset_db_cache() -> None:
    """Clear idempotent schema initialization cache (used after DB file replacement or tests)."""
    with _INIT_LOCK:
        _INITIALIZED_SIGNATURES.clear()
    try:
        import db_postgres
        db_postgres.reset_pg_cache()
    except Exception:
        pass


def remove_sqlite_sidecars(db_path: Path | None = None) -> None:
    """Delete orphan -wal/-shm/-journal files safely when replacing a single-file SQLite DB."""
    target = Path(db_path or DB)
    for ext in ("-wal", "-shm", "-journal"):
        side = Path(f"{target}{ext}")
        if side.exists():
            try:
                side.unlink()
            except OSError as exc:
                logger.warning("Could not remove SQLite sidecar %s: %s", side, exc)


def verify_sqlite_file(path: Path) -> tuple[bool, str]:
    """Run PRAGMA integrity_check on a SQLite file without modifying its contents."""
    try:
        con = sqlite3.connect(str(path), timeout=5.0)
        try:
            res = con.execute("PRAGMA integrity_check;").fetchall()
            ok = res == [("ok",)]
            return ok, "ok" if ok else str(res[:3])
        finally:
            con.close()
    except sqlite3.DatabaseError as exc:
        return False, f"{type(exc).__name__}: {exc}"


def checkpoint_and_sanitize_sqlite(path: Path | None = None) -> tuple[bool, str]:
    """Checkpoint any WAL frames, convert DB to clean single-file DELETE mode, and remove sidecars."""
    target = Path(path or DB)
    if not target.exists():
        return False, "Database file does not exist."
    con = None
    try:
        con = sqlite3.connect(str(target), timeout=15.0)
        con.execute("PRAGMA busy_timeout = 15000;")
        try:
            con.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        except sqlite3.DatabaseError as exc:
            logger.warning("wal_checkpoint failed on %s (%s): %s", target, type(exc).__name__, exc)
        con.execute("PRAGMA journal_mode = DELETE;")
        con.commit()
        chk = con.execute("PRAGMA integrity_check;").fetchall()
        con.close()
        con = None
        remove_sqlite_sidecars(target)
        ok = chk == [("ok",)]
        return ok, "ok" if ok else str(chk[:3])
    except sqlite3.DatabaseError as exc:
        logger.error("SQLite sanitize error on %s (%s): %s", target, type(exc).__name__, exc, exc_info=True)
        return False, f"{type(exc).__name__}: {exc}"
    finally:
        if con is not None:
            try:
                con.close()
            except Exception:
                pass


def _run_sqlite_migrations(con: sqlite3.Connection) -> None:
    """Idempotent SQLite schema creation and column migrations (run once per DB file inode)."""
    con.executescript(SCHEMA)

    cols = {r[1] for r in con.execute("PRAGMA table_info(cold_emails)").fetchall()}
    if "followup_count" not in cols:
        con.execute("ALTER TABLE cold_emails ADD COLUMN followup_count INTEGER DEFAULT 0")
    if "followup_sent_at" not in cols:
        con.execute("ALTER TABLE cold_emails ADD COLUMN followup_sent_at TIMESTAMP")
    if "delivery_status" not in cols:
        con.execute("ALTER TABLE cold_emails ADD COLUMN delivery_status TEXT DEFAULT 'QUEUED'")
        con.execute("UPDATE cold_emails SET delivery_status='SENT_TO_GMAIL' WHERE status='SENT'")
        con.execute("UPDATE cold_emails SET delivery_status='PERMANENT_BOUNCE' WHERE status='FAILED'")
    if "retry_count" not in cols:
        con.execute("ALTER TABLE cold_emails ADD COLUMN retry_count INTEGER DEFAULT 0")
    if "next_retry_at" not in cols:
        con.execute("ALTER TABLE cold_emails ADD COLUMN next_retry_at TIMESTAMP")
    if "gmail_retry_until" not in cols:
        con.execute("ALTER TABLE cold_emails ADD COLUMN gmail_retry_until TIMESTAMP")
    if "message_id" not in cols:
        con.execute("ALTER TABLE cold_emails ADD COLUMN message_id TEXT")
    if "last_error_code" not in cols:
        con.execute("ALTER TABLE cold_emails ADD COLUMN last_error_code TEXT")

    gr_cols = {r[1] for r in con.execute("PRAGMA table_info(gmail_responses)").fetchall()}
    if "thread_id" not in gr_cols:
        con.execute("ALTER TABLE gmail_responses ADD COLUMN thread_id TEXT")
    if "is_automated" not in gr_cols:
        con.execute("ALTER TABLE gmail_responses ADD COLUMN is_automated INTEGER DEFAULT 0")
    if "is_human_actionable" not in gr_cols:
        con.execute("ALTER TABLE gmail_responses ADD COLUMN is_human_actionable INTEGER DEFAULT 0")
    if "headers_summary" not in gr_cols:
        con.execute("ALTER TABLE gmail_responses ADD COLUMN headers_summary TEXT")
    if "low_priority_notified" not in gr_cols:
        con.execute("ALTER TABLE gmail_responses ADD COLUMN low_priority_notified INTEGER DEFAULT 0")

    ck_cols = {r[1] for r in con.execute("PRAGMA table_info(company_knowledge)").fetchall()}
    if "portal_redirect_count" not in ck_cols:
        con.execute("ALTER TABLE company_knowledge ADD COLUMN portal_redirect_count INTEGER DEFAULT 0")
    if "ack_count" not in ck_cols:
        con.execute("ALTER TABLE company_knowledge ADD COLUMN ack_count INTEGER DEFAULT 0")
    if "interview_count" not in ck_cols:
        con.execute("ALTER TABLE company_knowledge ADD COLUMN interview_count INTEGER DEFAULT 0")
    if "referral_count" not in ck_cols:
        con.execute("ALTER TABLE company_knowledge ADD COLUMN referral_count INTEGER DEFAULT 0")

    app_cols = {r[1] for r in con.execute("PRAGMA table_info(applications)").fetchall()}
    if "company_priority" not in app_cols:
        con.execute("ALTER TABLE applications ADD COLUMN company_priority TEXT DEFAULT 'P4'")
    if "company_category" not in app_cols:
        con.execute("ALTER TABLE applications ADD COLUMN company_category TEXT DEFAULT ''")
    if "is_mnc_employer" not in app_cols:
        con.execute("ALTER TABLE applications ADD COLUMN is_mnc_employer INTEGER DEFAULT 0")
    if "published_at" not in app_cols:
        con.execute("ALTER TABLE applications ADD COLUMN published_at TIMESTAMP")
    if "first_seen_at" not in app_cols:
        con.execute("ALTER TABLE applications ADD COLUMN first_seen_at TIMESTAMP")
        con.execute("UPDATE applications SET first_seen_at=created_at WHERE first_seen_at IS NULL")
    if "deadline_at" not in app_cols:
        con.execute("ALTER TABLE applications ADD COLUMN deadline_at TIMESTAMP")
    if "canonical_key" not in app_cols:
        con.execute("ALTER TABLE applications ADD COLUMN canonical_key TEXT")
    if "last_verified_at" not in app_cols:
        con.execute("ALTER TABLE applications ADD COLUMN last_verified_at TIMESTAMP")
    if "employment_type" not in app_cols:
        con.execute("ALTER TABLE applications ADD COLUMN employment_type TEXT")
    if "source_job_id" not in app_cols:
        con.execute("ALTER TABLE applications ADD COLUMN source_job_id TEXT")
    if "form_report" not in app_cols:
        con.execute("ALTER TABLE applications ADD COLUMN form_report TEXT")
    con.execute("CREATE INDEX IF NOT EXISTS idx_apps_priority ON applications(company_priority, status)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_apps_canonical ON applications(canonical_key)")
    con.commit()


def get_db():
    """Return a ready database connection (shared PostgreSQL if DATABASE_URL is set, else hardened SQLite).

    Never blindly alters WAL mode on every call; never swallows DatabaseError corruption;
    retries bounded lock errors cleanly.
    """
    if using_postgres():
        import db_postgres
        return db_postgres.get_pg_connection()

    db_path = Path(DB)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    last_lock_err: Exception | None = None

    for attempt in range(4):
        con: sqlite3.Connection | None = None
        try:
            con = sqlite3.connect(db_path, timeout=30.0, check_same_thread=False)
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA busy_timeout = 30000;")

            try:
                sig = (str(db_path.resolve()), db_path.stat().st_ino)
            except OSError:
                sig = (str(db_path.resolve()), 0)

            need_init = sig not in _INITIALIZED_SIGNATURES
            if need_init:
                with _INIT_LOCK:
                    if sig not in _INITIALIZED_SIGNATURES:
                        # Convert stale WAL-header DB to single-file DELETE mode if opened on synced container
                        head = db_path.read_bytes()[:20] if db_path.exists() and db_path.stat().st_size >= 20 else b""
                        if len(head) >= 20 and head[18] == 2:
                            try:
                                con.execute("PRAGMA wal_checkpoint(TRUNCATE);")
                            except sqlite3.OperationalError:
                                pass
                            try:
                                con.execute("PRAGMA journal_mode = DELETE;")
                            except sqlite3.OperationalError:
                                pass
                        _run_sqlite_migrations(con)
                        try:
                            sig = (str(db_path.resolve()), db_path.stat().st_ino)
                        except OSError:
                            pass
                        _INITIALIZED_SIGNATURES.add(sig)
            return con
        except sqlite3.OperationalError as exc:
            if con is not None:
                try:
                    con.close()
                except Exception:
                    pass
            msg = str(exc).lower()
            if ("locked" in msg or "busy" in msg) and attempt < 3:
                last_lock_err = exc
                time.sleep(0.08 * (2 ** attempt) + random.uniform(0.01, 0.06))
                continue
            logger.error("SQLite OperationalError opening %s (%s): %s", db_path, type(exc).__name__, exc)
            raise
        except sqlite3.DatabaseError as exc:
            if con is not None:
                try:
                    con.close()
                except Exception:
                    pass
            logger.error(
                "CRITICAL SQLite DatabaseError (possible file corruption or stale WAL sidecar) on %s (%s): %s",
                db_path,
                type(exc).__name__,
                exc,
                exc_info=True,
            )
            raise

    assert last_lock_err is not None
    raise last_lock_err


@contextmanager
def db_session():
    """Context manager opening get_db() and ensuring safe commit/rollback/close."""
    con = get_db()
    try:
        yield con
        con.commit()
    except Exception:
        try:
            con.rollback()
        except Exception:
            pass
        raise
    finally:
        try:
            con.close()
        except Exception:
            pass


def record_event(con, job_id: str, stage: str, note: str = "", source: str = "system") -> None:
    """Append an auditable lifecycle transition event to application_events."""
    if not job_id or not stage:
        return
    con.execute(
        "INSERT INTO application_events (job_id, stage, note, source) VALUES (?, ?, ?, ?)",
        (job_id, stage, (note or "")[:400], source),
    )


def update_status(con, job_id, status, **fields):
    """Updates application status/fields and records a lifecycle transition event."""
    note = fields.pop("event_note", None) or fields.get("rationale") or ""
    source = fields.pop("event_source", "system")
    sets = ", ".join([f"{k}=?" for k in fields] + ["status=?", "updated_at=CURRENT_TIMESTAMP"])
    vals = list(fields.values()) + [status, job_id]
    con.execute(f"UPDATE applications SET {sets} WHERE job_id=?", vals)
    record_event(con, job_id, status, note=note, source=source)
    con.commit()
