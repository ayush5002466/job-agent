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

def update_status(con, job_id, status, **fields):
    """Updates the status and any other provided fields for a specific job."""
    sets = ", ".join([f"{k}=?" for k in fields] + ["status=?", "updated_at=CURRENT_TIMESTAMP"])
    vals = list(fields.values()) + [status, job_id]
    con.execute(f"UPDATE applications SET {sets} WHERE job_id=?", vals)
    con.commit()
