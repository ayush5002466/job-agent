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
    followup_sent_at TIMESTAMP,
    delivery_status TEXT DEFAULT 'QUEUED',
    retry_count INTEGER DEFAULT 0,
    next_retry_at TIMESTAMP,
    gmail_retry_until TIMESTAMP,
    message_id TEXT,
    last_error_code TEXT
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
"""

def get_db():
    DB.parent.mkdir(exist_ok=True)
    con = sqlite3.connect(DB, timeout=30.0)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA busy_timeout = 30000;")
        con.execute("PRAGMA journal_mode = WAL;")
    except sqlite3.OperationalError:
        pass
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
