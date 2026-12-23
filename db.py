import sqlite3
from pathlib import Path

DB = Path("data/applications.db")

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
    followup_sent_at TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_cold_status ON cold_emails(status);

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
"""

def get_db():
    DB.parent.mkdir(exist_ok=True)
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    cols = {r[1] for r in con.execute("PRAGMA table_info(cold_emails)").fetchall()}
    if "followup_count" not in cols:
        con.execute("ALTER TABLE cold_emails ADD COLUMN followup_count INTEGER DEFAULT 0")
    if "followup_sent_at" not in cols:
        con.execute("ALTER TABLE cold_emails ADD COLUMN followup_sent_at TIMESTAMP")
    return con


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
