# Fix for SQLite version on Streamlit Cloud
try:
    __import__("pysqlite3")
    import sys

    sys.modules["sqlite3"] = sys.modules.pop("pysqlite3")
except ImportError:
    pass

import base64
import csv
from datetime import datetime, timezone
import html
import io
import json
import logging
import os
from pathlib import Path
import re
import threading
from urllib.parse import quote

import requests
import streamlit as st

import cold_outreach
from db import (
    DB,
    checkpoint_and_sanitize_sqlite,
    get_db,
    remove_sqlite_sidecars,
    reset_db_cache,
    using_postgres,
    verify_sqlite_file,
)

# Bridge Streamlit Secrets DATABASE_URL to environment (and refresh if Secrets changed without a reboot)
try:
    if "DATABASE_URL" in st.secrets:
        _sec_dsn = str(st.secrets["DATABASE_URL"] or "").strip()
        if _sec_dsn and os.getenv("DATABASE_URL", "").strip() != _sec_dsn:
            os.environ["DATABASE_URL"] = _sec_dsn
            reset_db_cache()
except Exception:
    pass

_dash_logger = logging.getLogger("careeros.dashboard")
_DB_REPLACE_LOCK = threading.Lock()
from job_utils import (
    analyze_skill_match,
    extract_job_age_days,
    fix_mojibake,
    get_company_classification,
    is_big_mnc as is_mnc_company,
    is_early_career,
    is_job_expired,
    load_profile,
)
import mnc_master

GITHUB_REPO = os.getenv("GITHUB_REPO", "ayush5002466/job-agent")
GITHUB_BRANCH = os.getenv("GITHUB_BRANCH", "main")
REMOTE_DB_URL = f"https://raw.githubusercontent.com/{GITHUB_REPO}/{GITHUB_BRANCH}/data/applications.db"
REMOTE_OVERRIDES_URL = f"https://raw.githubusercontent.com/{GITHUB_REPO}/{GITHUB_BRANCH}/data/manual_overrides.json"
REMOTE_CONTACTS_URL = f"https://raw.githubusercontent.com/{GITHUB_REPO}/{GITHUB_BRANCH}/data/manual_cold_contacts.json"
OVERRIDES_PATH = Path("data/manual_overrides.json")
CONTACTS_PATH = Path("data/manual_cold_contacts.json")
GSHEET_URL = "https://docs.google.com/spreadsheets/d/1l-_oPYkww68l_Gookk0rC1Do472LA5dFzJZCenYPUPY/edit"

st.set_page_config(page_title="CareerOS — AI Job Command Hub", page_icon="⚡", layout="wide")


def _inject_theme_css() -> None:
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;600&display=swap');

        html, body, [class*="css"] {
            font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif;
        }
        code, pre, .co-mono {
            font-family: 'JetBrains Mono', monospace !important;
        }
        .stApp {
            background: radial-gradient(circle at 12% 0%, rgba(56, 189, 248, 0.08) 0%, transparent 40%),
                        radial-gradient(circle at 88% 4%, rgba(99, 102, 241, 0.10) 0%, transparent 42%),
                        #070b14;
        }
        .block-container {
            padding-top: 1.25rem;
            padding-bottom: 3rem;
            max-width: 1280px;
        }
        .co-hero {
            background: linear-gradient(135deg, rgba(15, 23, 42, 0.92) 0%, rgba(17, 24, 39, 0.85) 100%);
            border: 1px solid rgba(56, 189, 248, 0.22);
            border-radius: 16px;
            padding: 18px 22px;
            margin-bottom: 14px;
            box-shadow: 0 12px 32px rgba(0, 0, 0, 0.35);
        }
        .co-hero-title {
            font-size: 1.55rem;
            font-weight: 800;
            letter-spacing: -0.02em;
            background: linear-gradient(90deg, #f8fafc 0%, #38bdf8 55%, #818cf8 100%);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
            margin: 0;
        }
        .co-hero-sub {
            color: #94a3b8;
            font-size: 0.86rem;
            margin-top: 4px;
        }
        .co-kpi {
            background: rgba(15, 23, 42, 0.78);
            border: 1px solid rgba(148, 163, 184, 0.15);
            border-radius: 14px;
            padding: 14px 16px;
            transition: border-color 0.18s ease;
        }
        .co-kpi:hover {
            border-color: rgba(56, 189, 248, 0.4);
        }
        .co-kpi-lbl {
            color: #94a3b8;
            font-size: 0.76rem;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.05em;
        }
        .co-kpi-val {
            color: #f8fafc;
            font-size: 1.75rem;
            font-weight: 800;
            line-height: 1.15;
            margin: 4px 0 2px;
        }
        .co-kpi-sub {
            color: #64748b;
            font-size: 0.76rem;
        }
        .co-brief {
            background: linear-gradient(120deg, rgba(79, 70, 229, 0.16), rgba(6, 182, 212, 0.10));
            border: 1px solid rgba(129, 140, 248, 0.35);
            border-left: 4px solid #38bdf8;
            border-radius: 12px;
            padding: 12px 16px;
            margin: 10px 0 14px;
            color: #e2e8f0;
            font-size: 0.9rem;
            line-height: 1.45;
        }
        .co-alert-human {
            background: linear-gradient(120deg, rgba(16, 185, 129, 0.16), rgba(6, 95, 70, 0.18));
            border: 1px solid rgba(16, 185, 129, 0.45);
            border-left: 4px solid #10b981;
            border-radius: 12px;
            padding: 12px 16px;
            margin: 8px 0 14px;
            color: #ecfdf5;
            font-size: 0.88rem;
        }
        .co-pill-row {
            display: flex;
            flex-wrap: wrap;
            gap: 6px;
            margin: 6px 0 10px;
            align-items: center;
        }
        .co-pill {
            display: inline-block;
            padding: 3px 9px;
            border-radius: 9999px;
            font-size: 0.72rem;
            font-weight: 700;
            letter-spacing: 0.02em;
            border: 1px solid transparent;
        }
        .co-pill-fire { background: rgba(249, 115, 22, 0.16); color: #fdba74; border-color: rgba(249, 115, 22, 0.42); }
        .co-pill-mnc  { background: rgba(99, 102, 241, 0.18); color: #c7d2fe; border-color: rgba(99, 102, 241, 0.45); }
        .co-pill-cyan { background: rgba(6, 182, 212, 0.16); color: #a5f3fc; border-color: rgba(6, 182, 212, 0.38); }
        .co-pill-ok   { background: rgba(16, 185, 129, 0.16); color: #6ee7b7; border-color: rgba(16, 185, 129, 0.40); }
        .co-pill-warn { background: rgba(244, 63, 94, 0.16); color: #fda4af; border-color: rgba(244, 63, 94, 0.40); }
        .co-pill-muted{ background: rgba(148, 163, 184, 0.12); color: #cbd5e1; border-color: rgba(148, 163, 184, 0.24); }

        div[data-testid="stExpander"] {
            background: rgba(15, 23, 42, 0.72);
            border: 1px solid rgba(148, 163, 184, 0.16);
            border-radius: 12px;
            margin-bottom: 8px;
        }
        div[data-testid="stRadio"] > div {
            background: rgba(15, 23, 42, 0.85);
            border: 1px solid rgba(148, 163, 184, 0.18);
            border-radius: 12px;
            padding: 6px 10px;
            gap: 8px;
        }
        .co-box {
            background: rgba(15, 23, 42, 0.62);
            border: 1px solid rgba(148, 163, 184, 0.15);
            border-radius: 12px;
            padding: 12px 14px;
            margin-bottom: 10px;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _get_github_token() -> str:
    tok = os.getenv("GITHUB_TOKEN", "")
    if not tok:
        try:
            tok = st.secrets.get("GITHUB_TOKEN", "")
        except Exception:
            tok = ""
    return tok


def _load_json_file(path: Path, default):
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        pass
    return default


def _fetch_json_with_mirrors(primary_url: str, rel_path: str) -> object | None:
    ts = int(datetime.now().timestamp())
    candidates = [
        f"{primary_url}?t={ts}",
        f"https://cdn.jsdelivr.net/gh/{GITHUB_REPO}@{GITHUB_BRANCH}/{rel_path}?t={ts}",
    ]
    for u in candidates:
        try:
            resp = requests.get(u, timeout=8)
            if resp.status_code == 200:
                return resp.json()
        except Exception:
            continue
    return None


@st.cache_data(ttl=30, show_spinner=False)
def fetch_remote_overrides(url: str) -> dict:
    data = _fetch_json_with_mirrors(url, "data/manual_overrides.json")
    if isinstance(data, dict):
        return {
            str(k): v
            for k, v in data.items()
            if (isinstance(v, str) and v in ("SUBMITTED", "REJECTED"))
            or (isinstance(v, dict) and v.get("status"))
        }
    return {}


@st.cache_data(ttl=30, show_spinner=False)
def fetch_remote_contacts(url: str) -> list[dict]:
    data = _fetch_json_with_mirrors(url, "data/manual_cold_contacts.json")
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    return []


def _push_json_to_github(repo_path: str, data_obj, commit_msg: str) -> bool:
    token = _get_github_token()
    if not token:
        return False
    api_url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{repo_path}"
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    try:
        sha = None
        existing = None
        r_get = requests.get(f"{api_url}?ref={GITHUB_BRANCH}", headers=headers, timeout=8)
        if r_get.status_code == 200:
            info = r_get.json()
            sha = info.get("sha")
            raw_b64 = info.get("content", "")
            if raw_b64:
                existing = json.loads(base64.b64decode(raw_b64).decode("utf-8"))
        if isinstance(data_obj, dict) and isinstance(existing, dict):
            merged = {**existing, **data_obj}
        elif isinstance(data_obj, list) and isinstance(existing, list):
            seen = {str(x.get("email", "")).lower(): x for x in existing if isinstance(x, dict)}
            for x in data_obj:
                if isinstance(x, dict) and x.get("email"):
                    seen[str(x["email"]).lower()] = x
            merged = list(seen.values())
        else:
            merged = data_obj

        content_b64 = base64.b64encode(json.dumps(merged, indent=2).encode("utf-8")).decode("ascii")
        payload = {"message": f"{commit_msg} [skip ci]", "content": content_b64, "branch": GITHUB_BRANCH}
        if sha:
            payload["sha"] = sha
        r_put = requests.put(api_url, headers=headers, json=payload, timeout=10)
        return r_put.status_code in (200, 201)
    except Exception:
        return False


def _save_manual_status(job_id: str, new_status: str) -> None:
    remote = fetch_remote_overrides(REMOTE_OVERRIDES_URL)
    local = _load_json_file(OVERRIDES_PATH, {})
    ts_now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    entry = {"status": new_status, "updated_at": ts_now, "source": "dashboard"}
    overrides = {**(remote if isinstance(remote, dict) else {}), **(local if isinstance(local, dict) else {}), job_id: entry}
    OVERRIDES_PATH.parent.mkdir(parents=True, exist_ok=True)
    OVERRIDES_PATH.write_text(json.dumps(overrides, indent=2), encoding="utf-8")
    con = get_db()
    try:
        con.execute(
            "UPDATE applications SET status=?, updated_at=CURRENT_TIMESTAMP WHERE job_id=?",
            (new_status, job_id),
        )
        con.execute(
            "INSERT INTO application_events (job_id, stage, note, source) VALUES (?, ?, ?, 'dashboard')",
            (job_id, new_status, f"Dashboard status update -> {new_status}"),
        )
        con.commit()
    finally:
        con.close()
    pushed = _push_json_to_github("data/manual_overrides.json", overrides, f"chore: sync {job_id} -> {new_status}")
    fetch_remote_overrides.clear()
    if not pushed and not _get_github_token():
        st.session_state["sync_warn"] = (
            "Saved on this device — add `GITHUB_TOKEN` in Streamlit Secrets to sync changes across Phone & Laptop."
        )


def _queue_manual_contact(email: str, company: str, role_focus: str, source_url: str = "") -> tuple[bool, str]:
    em = (email or "").strip().lower()
    if not cold_outreach._is_valid_hr_email(em, require_hr_keyword=False):
        return False, "Invalid or blocked/regional email format."
    domain = em.split("@", 1)[1]
    comp = fix_mojibake(company or domain.split(".")[0].title()).strip()
    if not cold_outreach._is_relevant_cold_company(comp, domain):
        return False, "Company blocked by non-tech / staffing safety filter."

    con = get_db()
    try:
        cold_outreach._ensure_tables(con)
        if cold_outreach._is_opted_out(con, em, domain):
            return False, f"{em} or @{domain} is on the opt-out / suppression list."
        exists = con.execute(
            """SELECT email, status, delivery_status FROM cold_emails
               WHERE email=? OR (domain=? AND status IN ('QUEUED', 'SENT', 'REPLIED'))
               LIMIT 1""",
            (em, domain),
        ).fetchone()
        if exists:
            ds = exists["delivery_status"] or exists["status"]
            return False, f"Duplicate blocked: {exists['email']} at @{domain} is already {ds}."
        if not cold_outreach._domain_resolves(domain, con=con):
            return False, f"Domain @{domain} has no active MX mail servers."

        con.execute(
            """INSERT OR IGNORE INTO cold_emails (email, company, domain, role_focus, source, source_url, status, delivery_status)
               VALUES (?, ?, ?, ?, 'Manual Hiring Manager / Referral', ?, 'QUEUED', 'QUEUED')""",
            (em, comp, domain, (role_focus or "Hiring Manager / Warm Referral")[:160], source_url[:300]),
        )
        con.commit()
    finally:
        con.close()

    remote = fetch_remote_contacts(REMOTE_CONTACTS_URL)
    local = _load_json_file(CONTACTS_PATH, [])
    by_email = {str(x.get("email", "")).lower(): x for x in ((remote or []) + (local if isinstance(local, list) else [])) if isinstance(x, dict)}
    by_email[em] = {
        "email": em,
        "company": comp,
        "role_focus": role_focus or "Hiring Manager / Warm Referral",
        "source": "Manual Hiring Manager / Referral",
        "source_url": source_url,
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    CONTACTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    contacts_list = list(by_email.values())
    CONTACTS_PATH.write_text(json.dumps(contacts_list, indent=2), encoding="utf-8")
    _push_json_to_github("data/manual_cold_contacts.json", contacts_list, f"chore: queue outreach contact {em}")
    fetch_remote_contacts.clear()
    return True, f"Queued {em} ({comp}) for Warm Referral 24×7 drip!"


def _apply_overrides_to_db() -> None:
    remote = fetch_remote_overrides(REMOTE_OVERRIDES_URL)
    local = _load_json_file(OVERRIDES_PATH, {})
    overrides = {**(remote if isinstance(remote, dict) else {}), **(local if isinstance(local, dict) else {})}
    if not overrides:
        return
    if not using_postgres() and not DB.exists():
        return
    # Prevent Streamlit reruns from repeatedly applying identical override batches
    ov_sig = str(hash(json.dumps(overrides, sort_keys=True)))
    if st.session_state.get("_applied_overrides_sig") == ov_sig:
        return
    if remote:
        OVERRIDES_PATH.parent.mkdir(parents=True, exist_ok=True)
        OVERRIDES_PATH.write_text(json.dumps(overrides, indent=2), encoding="utf-8")

    con = None
    try:
        con = get_db()
        allowed = {"SUBMITTED", "REJECTED", "NEEDS_MANUAL_CAPTCHA", "UNSUPPORTED_FORM", "NEEDS_MANUAL_ACTION", "APPLY_ON_SITE"}
        protected = {"ACKNOWLEDGED", "ASSESSMENT", "INTERVIEW", "OFFER"}
        for jid, raw_val in overrides.items():
            if isinstance(raw_val, dict):
                st_val = str(raw_val.get("status") or "").strip().upper()
                source = str(raw_val.get("source") or "sync")[:40]
                note = str(raw_val.get("note") or "")[:200]
            else:
                st_val = str(raw_val or "").strip().upper()
                source = "sync"
                note = ""
            if st_val not in allowed:
                continue
            row = con.execute("SELECT status FROM applications WHERE job_id=?", (jid,)).fetchone()
            if not row or row["status"] == st_val:
                continue
            if row["status"] in protected:
                continue
            if row["status"] == "SUBMITTED" and st_val in ("NEEDS_MANUAL_CAPTCHA", "UNSUPPORTED_FORM", "NEEDS_MANUAL_ACTION", "APPLY_ON_SITE"):
                continue
            con.execute("UPDATE applications SET status=?, updated_at=CURRENT_TIMESTAMP WHERE job_id=?", (st_val, jid))
            con.execute(
                "INSERT INTO application_events (job_id, stage, note, source) VALUES (?, ?, ?, ?)",
                (jid, st_val, note or f"Applied override -> {st_val}", source),
            )
        con.commit()
        st.session_state["_applied_overrides_sig"] = ov_sig
    except Exception as exc:
        _dash_logger.error("Failed applying overrides to DB (%s): %s", type(exc).__name__, exc, exc_info=True)
        raise
    finally:
        if con is not None:
            try:
                con.close()
            except Exception:
                pass


@st.cache_data(ttl=300, show_spinner=False)
def sync_remote_db(url: str) -> tuple[bool, str]:
    if using_postgres():
        return True, "Shared PostgreSQL connected"
    try:
        resp = requests.get(url, timeout=15)
        if resp.status_code == 404:
            return False, "No `data/applications.db` on GitHub `main` yet."
        resp.raise_for_status()
        if not resp.content.startswith(b"SQLite format 3"):
            return False, "Downloaded file is not a valid SQLite DB."
        DB.parent.mkdir(parents=True, exist_ok=True)
        with _DB_REPLACE_LOCK:
            tmp_path = Path(f"{DB}.tmp")
            tmp_path.write_bytes(resp.content)
            # Sanitize WAL headers & verify PRAGMA integrity_check BEFORE replacing live DB
            ok_san, msg_san = checkpoint_and_sanitize_sqlite(tmp_path)
            if not ok_san:
                _dash_logger.error("Downloaded SQLite DB failed integrity check (%s); preserving existing DB.", msg_san)
                try:
                    tmp_path.unlink(missing_ok=True)
                except Exception:
                    pass
                return False, f"Remote DB integrity check failed ({msg_san}); preserved local DB."
            remove_sqlite_sidecars(DB)
            tmp_path.replace(DB)
            remove_sqlite_sidecars(DB)
            reset_db_cache()
        return True, f"Synced `{GITHUB_REPO}@{GITHUB_BRANCH}`"
    except Exception as exc:
        _dash_logger.warning("Remote SQLite sync fallback (%s): %s", type(exc).__name__, exc)
        return False, f"Using local DB ({type(exc).__name__}: {exc})"


@st.cache_data(ttl=30, show_spinner=False)
def fetch_latest_run_status(repo: str) -> dict | None:
    try:
        resp = requests.get(
            f"https://api.github.com/repos/{repo}/actions/runs?per_page=1",
            headers={"Accept": "application/vnd.github+json", "User-Agent": "careeros-dashboard"},
            timeout=8,
        )
        if resp.status_code == 200:
            runs = resp.json().get("workflow_runs", [])
            return runs[0] if runs else None
    except Exception:
        pass
    return None


def _norm_comp(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", fix_mojibake(name or "").lower()).strip() or "unknown"


def _detect_platform(row) -> str:
    url = (row["url"] or "").lower()
    jid = (row["job_id"] or "").lower()
    if "amazon.jobs" in url or jid.startswith("amz_"):
        return "Amazon"
    if "myworkdayjobs.com" in url or jid.startswith("wd_"):
        return "Workday MNC"
    if "oracle.com" in url or "oraclecloud.com" in url or jid.startswith("oracle_"):
        return "Oracle"
    if "atlassian.com" in url or "icims.com" in url or jid.startswith("atl_"):
        return "Atlassian"
    if "internshala.com" in url or jid.startswith("internshala_"):
        return "Internshala"
    if "unstop.com" in url or jid.startswith("unstop_"):
        return "Unstop"
    if "wellfound.com" in url or jid.startswith("wellfound_"):
        return "Wellfound"
    if "foundit.in" in url or "monster" in url or jid.startswith("foundit_"):
        return "Foundit (Monster)"
    if "cutshort.io" in url or jid.startswith("cutshort_"):
        return "Cutshort"
    if "freshersworld.com" in url or jid.startswith("freshersworld_"):
        return "Freshersworld"
    if "glassdoor." in url or jid.startswith("jobspy_glassdoor"):
        return "Glassdoor"
    if "linkedin.com" in url or "indeed.com" in url or jid.startswith("jobspy_"):
        return "LinkedIn / Indeed"
    if "jobicy.com" in url or jid.startswith("jobicy_"):
        return "Jobicy"
    if "smartrecruiters.com" in url or jid.startswith("sr_"):
        return "SmartRecruiters"
    if "greenhouse.io" in url or "stripe.com" in url or jid.startswith("gh_"):
        return "Greenhouse"
    if "ashbyhq.com" in url or jid.startswith("ashby_"):
        return "Ashby"
    if "lever.co" in url or jid.startswith("lever_"):
        return "Lever"
    return "Remote / Other"


def _pills_html(items: list[tuple[str, str]]) -> str:
    if not items:
        return ""
    spans = [f'<span class="co-pill {cls}">{html.escape(txt)}</span>' for cls, txt in items if txt]
    return f'<div class="co-pill-row">{"".join(spans)}</div>'


def _gmail_compose_url(to_email: str, subject: str, body: str) -> str:
    return f"https://mail.google.com/mail/?view=cm&to={quote(to_email)}&su={quote(subject)}&body={quote(body)}"


_inject_theme_css()

# Top Command Header
h_left, h_right = st.columns([4, 1])
with h_left:
    st.markdown(
        """
        <div class="co-hero">
            <div class="co-hero-title">⚡ CareerOS · Autonomous Job & Referral Engine</div>
            <div class="co-hero-sub">Connected First-24h Strike Discovery · Hybrid Model Intelligence · Warm Hiring-Manager Referrals · 7-Day Auto Follow-Ups · Cross-Device Extension Sync</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
with h_right:
    st.write("")
    if st.button("🔄 Sync Live DB", use_container_width=True):
        sync_remote_db.clear()
        fetch_remote_overrides.clear()
        fetch_remote_contacts.clear()
        fetch_latest_run_status.clear()
        st.rerun()
    st.link_button("📊 Live HR Sheet", GSHEET_URL, use_container_width=True)

if not using_postgres() and not DB.exists():
    sync_remote_db.clear()

synced, sync_msg = sync_remote_db(REMOTE_DB_URL)
try:
    _apply_overrides_to_db()
except Exception as ov_exc:
    _dash_logger.error("Dashboard override sync error (%s): %s", type(ov_exc).__name__, ov_exc, exc_info=True)
    st.warning(f"Database override sync warning ({type(ov_exc).__name__}): {ov_exc}")
if st.session_state.get("sync_warn"):
    st.warning(st.session_state.pop("sync_warn"))

latest_run = fetch_latest_run_status(GITHUB_REPO)
status_line = [f"{'🟢' if synced else '🟠'} {sync_msg}"]
if latest_run:
    r_stat = latest_run.get("status")
    r_num = latest_run.get("run_number", "")
    r_conc = latest_run.get("conclusion")
    r_url = latest_run.get("html_url", "")
    r_time = (latest_run.get("updated_at") or "").replace("T", " ").replace("Z", " UTC")
    label = f"Run #{r_num}" if r_num else "Workflow"
    if r_stat in ("in_progress", "queued", "requested", "waiting"):
        st.info(f"🟡 **{label}** is currently {r_stat.replace('_', ' ')} — [Watch Live Logs]({r_url})")
    else:
        icon = "✅" if r_conc == "success" else "⚠️"
        status_line.append(f"{icon} [{label}]({r_url}) `{r_conc or r_stat}` ({r_time})")
st.caption("  ·  ".join(status_line))

con = None
try:
    con = get_db()
    profile = load_profile()
    rows = con.execute("SELECT * FROM applications ORDER BY updated_at DESC, id DESC").fetchall()

    try:
        cold_rows = con.execute(
            "SELECT * FROM cold_emails ORDER BY CASE status WHEN 'SENT' THEN 0 WHEN 'QUEUED' THEN 1 ELSE 2 END, COALESCE(NULLIF(sent_at, ''), CAST(created_at AS TEXT)) DESC, id DESC"
        ).fetchall()
    except Exception as _q_exc:
        _dash_logger.warning("cold_emails load warning (%s): %s", type(_q_exc).__name__, _q_exc)
        try:
            con.rollback()
        except Exception:
            pass
        cold_rows = []

    try:
        kb_companies = con.execute("SELECT * FROM company_knowledge ORDER BY confidence DESC, total_jobs DESC").fetchall()
        kb_facts_count = con.execute("SELECT COUNT(*) FROM knowledge_facts").fetchone()[0]
        kb_decisions = con.execute("SELECT * FROM decision_log ORDER BY id DESC LIMIT 150").fetchall()
        strat_row = con.execute(
            "SELECT reasoning FROM decision_log WHERE decision='STRATEGIC_PLAN' ORDER BY id DESC LIMIT 1"
        ).fetchone()
    except Exception as _q_exc:
        _dash_logger.warning("knowledge load warning (%s): %s", type(_q_exc).__name__, _q_exc)
        try:
            con.rollback()
        except Exception:
            pass
        kb_companies = []
        kb_facts_count = 0
        kb_decisions = []
        strat_row = None

    try:
        health_rows = con.execute("SELECT * FROM integration_health ORDER BY live_openings DESC").fetchall()
        last_agent_run = con.execute("SELECT * FROM agent_runs ORDER BY id DESC LIMIT 1").fetchone()
        gmail_resp_rows = con.execute("SELECT * FROM gmail_responses ORDER BY id DESC LIMIT 40").fetchall()
        event_rows = con.execute("SELECT * FROM application_events ORDER BY id DESC LIMIT 500").fetchall()
        mnc_master_rows = con.execute("SELECT * FROM mnc_companies ORDER BY CASE priority_tier WHEN 'P0' THEN 0 WHEN 'P1' THEN 1 WHEN 'P2' THEN 2 ELSE 3 END, active_openings DESC, company_name ASC").fetchall()
        referral_rows = con.execute("SELECT * FROM referrals ORDER BY id DESC LIMIT 120").fetchall()
        source_reg_rows = con.execute("SELECT * FROM source_registry ORDER BY CASE source_type WHEN 'private_mnc' THEN 0 WHEN 'indian_tech' THEN 1 WHEN 'psu_govt' THEN 2 ELSE 3 END, jobs_discovered DESC").fetchall()
        psu_rows = con.execute("SELECT * FROM psu_opportunities ORDER BY first_seen_at DESC LIMIT 60").fetchall()
    except Exception as _q_exc:
        _dash_logger.warning("telemetry load warning (%s): %s", type(_q_exc).__name__, _q_exc)
        try:
            con.rollback()
        except Exception:
            pass
        health_rows = []
        last_agent_run = None
        gmail_resp_rows = []
        event_rows = []
        mnc_master_rows = []
        referral_rows = []
        source_reg_rows = []
        psu_rows = []

    if not mnc_master_rows:
        try:
            mnc_master.sync_mnc_master_table(con)
            mnc_master_rows = con.execute("SELECT * FROM mnc_companies ORDER BY CASE priority_tier WHEN 'P0' THEN 0 WHEN 'P1' THEN 1 WHEN 'P2' THEN 2 ELSE 3 END, active_openings DESC, company_name ASC").fetchall()
        except Exception:
            mnc_master_rows = []
    if not source_reg_rows:
        try:
            from sources import psu_govt, source_detector
            psu_govt.register_psu_sources(con)
            source_detector.sync_source_registry(con)
            source_reg_rows = con.execute("SELECT * FROM source_registry ORDER BY CASE source_type WHEN 'private_mnc' THEN 0 WHEN 'indian_tech' THEN 1 WHEN 'psu_govt' THEN 2 ELSE 3 END, jobs_discovered DESC").fetchall()
        except Exception:
            source_reg_rows = []

    try:
        from sources import source_detector
        source_cov = source_detector.get_source_coverage_metrics(con)
    except Exception:
        source_cov = {"companies_registered": len(source_reg_rows), "verified_career_portals": 0, "working_integrations": 0, "scanned_successfully": 0, "with_active_vacancies": 0, "with_eligible_vacancies": 0, "ats_public_connectors": 0}

    events_by_job: dict[str, list] = {}
    for ev in event_rows:
        events_by_job.setdefault(ev["job_id"], []).append(ev)

    # O(1) Cross-Connection Maps connecting Jobs <-> Outreach <-> Knowledge Brain
    kb_by_comp = {_norm_comp(c["company_name"]): c for c in kb_companies if c["company_name"]}
    cold_by_comp: dict[str, list] = {}
    for cr in cold_rows:
        ck = _norm_comp(cr["company"])
        cold_by_comp.setdefault(ck, []).append(cr)

    open_role_by_comp: dict[str, dict] = {}
    job_age_cache: dict[str, int | None] = {}
    job_cls_cache: dict[str, dict] = {}
    manual_jobs, needs_action_jobs, captcha_jobs, review_jobs, submitted_jobs, interview_jobs, rejected_jobs, expired_jobs = [], [], [], [], [], [], [], []
    fresh_24h_active = []

    for r in rows:
        st_val = r["status"] or "UNKNOWN"
        desc = r["description"] or ""
        pub_ts = r["published_at"] if "published_at" in r.keys() else None
        age = extract_job_age_days(desc, fallback_ts=pub_ts)
        job_age_cache[r["job_id"]] = age
        cls = get_company_classification(r["company"] or "", url=r["url"] or "")
        job_cls_cache[r["job_id"]] = cls
        expired = st_val == "EXPIRED" or is_job_expired(desc, fallback_ts=pub_ts or r["created_at"], max_age_days=21)

        if st_val == "EXPIRED" or (expired and st_val not in ("SUBMITTED", "ACKNOWLEDGED", "ASSESSMENT", "INTERVIEW", "OFFER", "REJECTED")):
            expired_jobs.append(r)
        elif st_val == "APPLY_ON_SITE":
            manual_jobs.append(r)
        elif st_val in ("UNSUPPORTED_FORM", "NEEDS_MANUAL_ACTION"):
            needs_action_jobs.append(r)
        elif st_val == "NEEDS_MANUAL_CAPTCHA":
            captcha_jobs.append(r)
        elif st_val in ("AWAITING_APPROVAL", "DRAFTED", "IN_PROGRESS"):
            review_jobs.append(r)
        elif st_val in ("SUBMITTED", "ACKNOWLEDGED"):
            submitted_jobs.append(r)
        elif st_val in ("ASSESSMENT", "INTERVIEW", "OFFER"):
            interview_jobs.append(r)
        elif st_val == "REJECTED":
            rejected_jobs.append(r)

        if st_val in ("APPLY_ON_SITE", "NEEDS_MANUAL_CAPTCHA", "AWAITING_APPROVAL", "DRAFTED", "UNSUPPORTED_FORM", "NEEDS_MANUAL_ACTION") and not expired:
            if age is not None and age <= 1 and (r["score"] or 0) >= 60:
                fresh_24h_active.append(r)
            ck = _norm_comp(r["company"])
            cand_rank = (0 if (age is not None and age <= 1) else (age if age is not None else 9), -mnc_master.priority_rank(cls["priority_tier"]), -(r["score"] or 0))
            prev = open_role_by_comp.get(ck)
            if (r["score"] or 0) >= 60 and (prev is None or cand_rank < prev["_rank"]):
                open_role_by_comp[ck] = {
                    "_rank": cand_rank,
                    "job_id": r["job_id"],
                    "title": fix_mojibake(r["title"] or ""),
                    "url": r["url"] or "",
                    "score": r["score"] or 0,
                    "age_days": age,
                    "status": st_val,
                }

    cold_sent_count = sum(1 for r in cold_rows if r["status"] in ("SENT", "REPLIED"))
    cold_queued_count = sum(1 for r in cold_rows if r["status"] == "QUEUED")
    cold_followup_count = sum(1 for r in cold_rows if ("followup_sent_at" in r.keys() and r["followup_sent_at"]))
    _human_cats = {
        "HUMAN_RECRUITER_RESPONSE",
        "INTERVIEW_INVITATION",
        "ASSESSMENT_INVITATION",
        "REFERRAL_OFFER",
        "REQUEST_FOR_INFORMATION",
        "HUMAN_RESPONSE_REQUIRING_REVIEW",
    }
    _clean_gmail_rows = [
        g for g in gmail_resp_rows
        if not re.match(r"^(?:job agent:|action required:|\[careeros\])", (g["subject"] or "").strip(), re.I)
        and not (g["sender"] or "").lower().startswith("ayushsaraswat")
    ]
    _human_comp_keys = {_norm_comp(g["company"] or "") for g in _clean_gmail_rows if g["category"] in _human_cats}
    human_responsive = [
        c for c in kb_companies
        if c["strategy"] == "HUMAN_RESPONSIVE"
        and (c["hr_human_reply_count"] or 0) > 0
        and _norm_comp(c["company_name"] or "") in _human_comp_keys
    ]
    all_actionable = manual_jobs + needs_action_jobs + captcha_jobs + review_jobs
    active_mnc_count = sum(1 for r in all_actionable if job_cls_cache[r["job_id"]]["is_mnc"])
    mnc_monitored_total = sum(1 for m in mnc_master_rows if m["is_mnc"])
    mnc_with_openings = sum(1 for m in mnc_master_rows if m["is_mnc"] and (m["active_openings"] or 0) > 0)
    mnc_new_24h = sum(
        1 for r in fresh_24h_active if job_cls_cache[r["job_id"]]["is_mnc"]
    )
    mnc_internships = sum(
        1 for r in all_actionable
        if job_cls_cache[r["job_id"]]["is_mnc"] and "intern" in (r["title"] or "").lower()
    )
    mnc_grad_roles = sum(
        1 for r in all_actionable
        if job_cls_cache[r["job_id"]]["is_mnc"]
        and is_early_career(r["title"] or "")
        and "intern" not in (r["title"] or "").lower()
    )
    monitored_total = len(health_rows)
    monitored_ok = sum(1 for h in health_rows if h["status"] == "OK")
    monitored_fail = sum(1 for h in health_rows if h["status"] == "ERROR")
    failed_attempts = sum(1 for r in rows if r["status"] in ("FAILED_SUBMIT", "FAILED_OTP"))
    total_submitted_and_interviews = len(submitted_jobs) + len(interview_jobs)
    success_rate = int(round(100 * total_submitted_and_interviews / max(1, total_submitted_and_interviews + failed_attempts)))
    interview_count = len(interview_jobs)
    pending_approvals = [
        g for g in _clean_gmail_rows
        if (g["category"] in _human_cats) and g["requires_approval"] and g["status"] in ("NEW", "NOTIFIED")
    ]
    automated_inbox_rows = [g for g in _clean_gmail_rows if g["category"] not in _human_cats]

    if last_agent_run:
        r_state = last_agent_run["status"] or "IDLE"
        r_fin = last_agent_run["finished_at"] or last_agent_run["started_at"] or ""
        r_err = f" · Errors: `{last_agent_run['error_summary']}`" if last_agent_run["error_summary"] else ""
        st.caption(
            f"🤖 **Agent State:** `{r_state}` · **Last Run:** `{r_fin} UTC` · **Schedule:** Every ~10m · "
            f"**Monitored Cos:** `{monitored_ok}/{monitored_total} OK` (`{monitored_fail} failed`) · "
            f"**Auto-Apply Success Rate:** `{success_rate}%`{r_err}"
        )

    # KPI Row
    k1, k2, k3, k4 = st.columns(4)
    k1.markdown(
        f'<div class="co-kpi"><div class="co-kpi-lbl">🔥 First-24h Strike</div>'
        f'<div class="co-kpi-val">{len(fresh_24h_active)}</div>'
        f'<div class="co-kpi-sub">{active_mnc_count} active Big MNC · {monitored_ok}/{monitored_total} ATS OK</div></div>',
        unsafe_allow_html=True,
    )
    k2.markdown(
        f'<div class="co-kpi"><div class="co-kpi-lbl">🎯 Actionable Queue</div>'
        f'<div class="co-kpi-val">{len(all_actionable)}</div>'
        f'<div class="co-kpi-sub">{len(manual_jobs)} Portal · {len(needs_action_jobs)} Manual · {len(captcha_jobs)} CAPTCHA · {len(review_jobs)} Auto</div></div>',
        unsafe_allow_html=True,
    )
    k3.markdown(
        f'<div class="co-kpi"><div class="co-kpi-lbl">✉️ Referral & Outreach</div>'
        f'<div class="co-kpi-val">{cold_sent_count} <span style="font-size:1rem;color:#38bdf8;">/ {cold_queued_count}q</span></div>'
        f'<div class="co-kpi-sub">{len(referral_rows)} MNC referrals · {len(pending_approvals)} human drafts</div></div>',
        unsafe_allow_html=True,
    )
    k4.markdown(
        f'<div class="co-kpi"><div class="co-kpi-lbl">💬 Submitted & Interviews</div>'
        f'<div class="co-kpi-val">{total_submitted_and_interviews} <span style="font-size:1rem;color:#10b981;">· {interview_count} inv / {len(human_responsive)} rep</span></div>'
        f'<div class="co-kpi-sub">{mnc_monitored_total} MNCs tracked · {success_rate}% submit rate</div></div>',
        unsafe_allow_html=True,
    )

    # Global Model Brief & Human Reply Alert
    if strat_row and strat_row["reasoning"]:
        st.markdown(
            f'<div class="co-brief"><strong>🤖 Hybrid Model + Agent Brief:</strong> {html.escape(strat_row["reasoning"])}</div>',
            unsafe_allow_html=True,
        )
    if human_responsive:
        names = ", ".join(html.escape(c["company_name"] or "") for c in human_responsive[:5])
        st.markdown(
            f'<div class="co-alert-human">💬 <strong>Human Replies Learned ({len(human_responsive)}):</strong> {names} — Check your Gmail inbox and respond personally!</div>',
            unsafe_allow_html=True,
        )

    # Unified Workspace Switcher
    SECTION_OPTIONS = [
        "⚡ Strike Hub",
        f"🎯 Apply Studio ({len(all_actionable)})",
        f"✉️ Referral & Outreach ({cold_sent_count}s / {cold_queued_count}q)",
        f"🧠 Knowledge Brain ({len(mnc_master_rows) or len(kb_companies)})",
        "⚙️ Toolkit & Sync",
    ]
    active_section = st.radio("Workspace", SECTION_OPTIONS, horizontal=True, label_visibility="collapsed", key="careeros_nav")

    def render_connected_job_card(j, key_prefix: str, allow_actions: bool = True) -> None:
        title = fix_mojibake(j["title"] or "")
        company = fix_mojibake(j["company"] or "")
        ck = _norm_comp(company)
        score_val = j["score"] if j["score"] is not None else 0
        age = job_age_cache.get(j["job_id"])
        cls = job_cls_cache.get(j["job_id"]) or get_company_classification(company, url=j["url"] or "")
        tier = cls["priority_tier"]
        kb = kb_by_comp.get(ck)
        contacts = cold_by_comp.get(ck, [])
        strat = kb["strategy"] if kb else "EXPLORE"
        plat = _detect_platform(j)

        pills = []
        tier_cls = "co-pill-fire" if tier == "P0" else ("co-pill-mnc" if tier == "P1" else ("co-pill-cyan" if tier == "P2" else "co-pill-muted"))
        pills.append((tier_cls, tier))
        if age is not None and age <= 1:
            pills.append(("co-pill-fire", "🔥 <24H STRIKE"))
        elif age is not None and age <= 3:
            pills.append(("co-pill-cyan", f"Fresh {age}d"))
        elif age is not None:
            pills.append(("co-pill-muted", f"{age}d ago"))
        if cls["is_mnc"]:
            pills.append(("co-pill-mnc", "MNC"))
        pills.append(("co-pill-muted", plat))
        pills.append(("co-pill-ok" if score_val >= 85 else "co-pill-cyan", f"Score {score_val}"))
        strat_cls = "co-pill-ok" if strat in ("AUTO_APPLY_FRIENDLY", "HUMAN_RESPONSIVE") else ("co-pill-warn" if strat in ("CAPTCHA_GATED", "AVOID_BOUNCE") else "co-pill-muted")
        pills.append((strat_cls, strat))
        if contacts:
            top_c = contacts[0]
            c_cls = "co-pill-ok" if top_c["status"] == "SENT" else ("co-pill-cyan" if top_c["status"] == "QUEUED" else "co-pill-warn")
            pills.append((c_cls, f"✉️ {top_c['status']}: {top_c['email']}"))
        else:
            pills.append(("co-pill-muted", "No Referral Email Queued"))

        header = f"{'🔥 ' if (age is not None and age <= 1) else ''}{company} — {title}  ({score_val}/100 · {plat})"
        with st.expander(header):
            st.markdown(_pills_html(pills), unsafe_allow_html=True)
            left, right = st.columns([3, 2])
            with left:
                if j["rationale"]:
                    st.caption(f"Model rationale: {j['rationale']}")
                matched, extras = analyze_skill_match(title, j["description"] or "", profile)
                if matched:
                    st.markdown(f"✅ **Matched Resume Stack:** `{'`, `'.join(matched[:6])}`")
                if extras:
                    st.markdown(f"⚡ **JD Extra Keywords:** `{'`, `'.join(extras[:5])}`")

                act_cols = st.columns(3 if allow_actions else 1)
                if j["url"]:
                    act_cols[0].link_button("🚀 Open & Apply", j["url"], use_container_width=True)
                if allow_actions:
                    if act_cols[1].button("✅ Submitted", key=f"sub_{key_prefix}_{j['job_id']}", use_container_width=True):
                        _save_manual_status(j["job_id"], "SUBMITTED")
                        st.rerun()
                    if act_cols[2].button("🗑️ Closed", key=f"rej_{key_prefix}_{j['job_id']}", use_container_width=True):
                        _save_manual_status(j["job_id"], "REJECTED")
                        st.rerun()

                answers = json.loads(j["draft_answers"] or "[]")
                if answers:
                    with st.popover("📝 View / Copy Drafted Answers"):
                        for a in answers:
                            st.write(f"**{a.get('question', 'Cover Letter / Note')}**")
                            st.code(a.get("answer", ""), language=None)
                job_evs = events_by_job.get(j["job_id"], [])
                if job_evs:
                    with st.popover(f"🕒 Lifecycle History ({len(job_evs)})"):
                        for ev in job_evs[:10]:
                            st.caption(f"`{ev['created_at']}` · **{ev['stage']}** ({ev['source']}) — {ev['note'] or ''}")

            with right:
                st.markdown('<div class="co-box">', unsafe_allow_html=True)
                st.markdown("**🔗 Connected Outreach & Referral**")
                if kb and kb["belief_summary"]:
                    st.caption(f"🧠 {kb['belief_summary']}")
                if contacts:
                    for c in contacts[:2]:
                        fu = f" · Follow-Up: `{c['followup_sent_at']}`" if ("followup_sent_at" in c.keys() and c["followup_sent_at"]) else ""
                        st.markdown(f"- `{c['email']}` (**{c['status']}**{fu})")
                else:
                    st.caption("Found a Hiring Manager / Founder / HR email for this company? Queue them directly:")

                em_input = st.text_input("HR / Hiring Manager Email", key=f"qem_{key_prefix}_{j['job_id']}", placeholder="hiring@company.com")
                if st.button("📨 Queue Referral Drip", key=f"qbtn_{key_prefix}_{j['job_id']}", use_container_width=True):
                    ok, msg = _queue_manual_contact(em_input, company, title, j["url"] or "")
                    if ok:
                        st.success(msg)
                    else:
                        st.error(msg)

                ref_ctx = {"title": title, "url": j["url"] or "", "age_days": age, "matched_skills": matched}
                r_subj, r_body = cold_outreach._fallback_cold_email(company, title, profile, referral_ctx=ref_ctx)
                with st.popover("✉️ Copy Warm Referral Pitch"):
                    st.code(f"Subject: {r_subj}\n\n{r_body}", language=None)
                    if contacts:
                        st.link_button("Open in Gmail", _gmail_compose_url(contacts[0]["email"], r_subj, r_body), use_container_width=True)
                st.markdown("</div>", unsafe_allow_html=True)

    # ================= 1. STRIKE HUB =================
    if active_section.startswith("⚡"):
        with st.expander(
            f"🏢 MNC Command Hub — {mnc_monitored_total} MNCs Monitored · {mnc_with_openings} Active · {mnc_new_24h} New <24h",
            expanded=False,
        ):
            mc1, mc2, mc3, mc4, mc5 = st.columns(5)
            mc1.metric("MNCs Monitored", mnc_monitored_total)
            mc2.metric("Active MNCs", mnc_with_openings)
            mc3.metric("New MNC <24h", mnc_new_24h)
            mc4.metric("MNC Internships", mnc_internships)
            mc5.metric("MNC Grad Roles", mnc_grad_roles)
            mc6, mc7, mc8, mc9 = st.columns(4)
            mc6.metric("MNC Ready", active_mnc_count)
            mc7.metric("Submitted", len(submitted_jobs))
            mc8.metric("Referrals", len(referral_rows))
            mc9.metric("Interviews", interview_count)
            st.caption(
                f"📡 **Source Coverage:** Registered: `{source_cov['companies_registered']}` · "
                f"Verified Portals: `{source_cov['verified_career_portals']}` · "
                f"Working APIs: `{source_cov['working_integrations']}` · "
                f"Scanned OK: `{source_cov['scanned_successfully']}` · "
                f"With Active Roles: `{source_cov['with_active_vacancies']}` · "
                f"Eligible Matches: `{source_cov['with_eligible_vacancies']}` · "
                f"Documented Public ATS Connectors: `{source_cov.get('ats_public_connectors', 0)}`"
            )

        c_main, c_side = st.columns([3, 2])
        with c_main:
            st.subheader("🔥 MNC First-24h Strike Queue (P0 → P1 → P2 Priority)")
            strike_pool = sorted(
                all_actionable,
                key=lambda r: (
                    1 if (job_age_cache.get(r["job_id"]) is not None and job_age_cache[r["job_id"]] <= 1) else 0,
                    mnc_master.priority_rank(job_cls_cache[r["job_id"]]["priority_tier"]),
                    r["score"] or 0,
                    r["id"],
                ),
                reverse=True,
            )
            seen_sk = set()
            top_strike = []
            for r in strike_pool:
                desc = r["description"] or ""
                if is_job_expired(desc, fallback_ts=r["created_at"], max_age_days=21):
                    continue
                k = (_norm_comp(r["company"] or ""), re.sub(r"\s+", " ", (r["title"] or "").lower()))
                if k in seen_sk:
                    continue
                seen_sk.add(k)
                top_strike.append(r)
                if len(top_strike) >= 12:
                    break
            if not top_strike:
                st.info("No active <21d roles yet — waiting for next discovery cycle.")
            for j in top_strike:
                render_connected_job_card(j, key_prefix="strike", allow_actions=True)

        with c_side:
            st.subheader("✉️ Live Outreach Pulse")
            st.markdown(
                f"""
                <div class="co-box">
                <strong>24×7 Cold + 1-Week Follow-Up Engine</strong><br/>
                <span style="color:#94a3b8;font-size:0.84rem;">
                • Safety pace: <b>3 emails/run · 12/day</b> (+ 1 single 7-day follow-up)<br/>
                • MX verified + &lt;45d fresh threads + Warm Referral pitch when role is open<br/>
                • Sent: <b>{cold_sent_count}</b> · Queued: <b>{cold_queued_count}</b> · 7d Follow-Ups: <b>{cold_followup_count}</b>
                </span>
                </div>
                """,
                unsafe_allow_html=True,
            )

            # High-ROI Conversion Coach: Top MNC targets needing a warm referral + high-frequency JD skills
            no_ref_mncs = []
            seen_nr = set()
            extra_freq: dict[str, int] = {}
            for r in all_actionable[:120]:
                comp = fix_mojibake(r["company"] or "")
                ck = _norm_comp(comp)
                if job_cls_cache[r["job_id"]]["is_mnc"] and not cold_by_comp.get(ck) and ck not in seen_nr:
                    seen_nr.add(ck)
                    no_ref_mncs.append((comp, r["title"] or "", job_cls_cache[r["job_id"]]["priority_tier"]))
                _, ex_k = analyze_skill_match(r["title"] or "", r["description"] or "", profile)
                for sk in ex_k:
                    extra_freq[sk] = extra_freq.get(sk, 0) + 1
            if no_ref_mncs or extra_freq:
                top_gaps = ", ".join(k for k, _ in sorted(extra_freq.items(), key=lambda x: x[1], reverse=True)[:4])
                mnc_bullets = "".join(
                    f"<li><b>[{html.escape(t)}] {html.escape(c)}</b> — {html.escape(rt[:42])}</li>"
                    for c, rt, t in no_ref_mncs[:4]
                )
                st.markdown(
                    f"""
                    <div class="co-box">
                    <strong>🎯 Daily Conversion Coach</strong>
                    {f'<ul style="margin:6px 0 6px 18px;padding:0;font-size:0.82rem;color:#cbd5e1;">{mnc_bullets}</ul>' if mnc_bullets else ''}
                    <span style="color:#94a3b8;font-size:0.80rem;">
                    {f'⚡ Add Hiring Manager / Alumni referral for the MNCs above to boost reply rate.<br/>' if mnc_bullets else ''}
                    {f'📌 Top adjacent JD skills to highlight: <b>{html.escape(top_gaps)}</b>' if top_gaps else ''}
                    </span>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            st.link_button("📊 Open Live HR Contacts Google Sheet", GSHEET_URL, use_container_width=True)
            st.write("")
            st.markdown("**Recent Outreach Activity**")
            for cr in cold_rows[:6]:
                ck = _norm_comp(cr["company"])
                linked = open_role_by_comp.get(ck)
                role_note = f" → linked to *{linked['title']}*" if linked else ""
                badge = "🟢" if cr["status"] == "SENT" else ("🔵" if cr["status"] == "QUEUED" else "🔴")
                st.caption(f"{badge} **{fix_mojibake(cr['company'] or '')}** (`{cr['email']}`) — `{cr['status']}`{role_note}")

            st.divider()
            st.markdown("**Quick Resume & Extension**")
            rp = Path("Ayush_Saraswat_resume.pdf")
            if rp.exists():
                st.download_button("📄 Download Resume PDF", data=rp.read_bytes(), file_name="Ayush_Saraswat_resume.pdf", mime="application/pdf", use_container_width=True)

    # ================= 2. APPLY STUDIO =================
    elif active_section.startswith("🎯"):
        stage = st.radio(
            "Pipeline Stage",
            [
                f"Ready to Apply ({len(manual_jobs)})",
                f"Needs Manual Action ({len(needs_action_jobs)})",
                f"CAPTCHA Required ({len(captcha_jobs)})",
                f"Auto-Queue ({len(review_jobs)})",
                f"Submitted ({len(submitted_jobs)})",
                f"Interview ({len(interview_jobs)})",
                f"Rejected ({len(rejected_jobs)})",
                f"Expired ({len(expired_jobs)})",
                f"All Jobs ({len(rows)})",
            ],
            horizontal=True,
            key="apply_stage",
        )
        if stage.startswith("Ready"):
            pool, allow_act = manual_jobs, True
        elif stage.startswith("Needs Manual"):
            pool, allow_act = needs_action_jobs, True
        elif stage.startswith("CAPTCHA"):
            pool, allow_act = captcha_jobs, True
        elif stage.startswith("Auto"):
            pool, allow_act = review_jobs, True
        elif stage.startswith("Submitted"):
            pool, allow_act = submitted_jobs, False
        elif stage.startswith("Interview"):
            pool, allow_act = interview_jobs, False
        elif stage.startswith("Rejected"):
            pool, allow_act = rejected_jobs, False
        elif stage.startswith("Expired"):
            pool, allow_act = expired_jobs, False
        else:
            pool, allow_act = rows, False

        fc1, fc2, fc3, fc4, fc5 = st.columns([2, 1.3, 1.2, 1.1, 1])
        with fc1:
            q_search = st.text_input("Search company or role", placeholder="e.g. Google, Microsoft, Backend, Intern", key="apply_search")
        with fc2:
            plats = sorted({_detect_platform(j) for j in pool})
            sel_plat = st.selectbox("Platform", ["All Platforms"] + plats, key="apply_plat")
        with fc3:
            sort_mode = st.selectbox("Sort", ["MNC First-24h Strike", "Highest Score", "Newest"], key="apply_sort")
        with fc4:
            sel_tier = st.selectbox("Priority Tier", ["All Tiers", "P0", "P1", "P2", "P3", "P4", "MNC Only (P0/P1)"], key="apply_tier")
        with fc5:
            st.write("")
            only_high = st.checkbox("Score ≥ 80", value=stage.startswith(("Ready", "Needs", "CAPTCHA")), key="apply_high")

        ql = q_search.strip().lower()
        filtered = [
            j for j in pool
            if (not ql or ql in f"{j['company'] or ''} {j['title'] or ''}".lower())
            and (sel_plat == "All Platforms" or _detect_platform(j) == sel_plat)
            and (
                sel_tier == "All Tiers"
                or (sel_tier == "MNC Only (P0/P1)" and job_cls_cache[j["job_id"]]["is_mnc"])
                or job_cls_cache[j["job_id"]]["priority_tier"] == sel_tier
            )
            and (not only_high or (j["score"] or 0) >= 80)
        ]

        def _studio_key(r):
            age = job_age_cache.get(r["job_id"])
            is_24 = 1 if (age is not None and age <= 1) else 0
            p_rank = mnc_master.priority_rank(job_cls_cache[r["job_id"]]["priority_tier"])
            if sort_mode == "MNC First-24h Strike":
                return (is_24, p_rank, r["score"] or 0, r["id"])
            if sort_mode == "Highest Score":
                return (r["score"] or 0, p_rank, is_24, r["id"])
            return (r["id"], p_rank, r["score"] or 0)

        filtered.sort(key=_studio_key, reverse=True)
        deduped = []
        seen_dk = set()
        for j in filtered:
            dk = (_norm_comp(j["company"] or ""), re.sub(r"\s+", " ", (j["title"] or "").lower()))
            if dk not in seen_dk:
                seen_dk.add(dk)
                deduped.append(j)

        st.caption(f"Showing {min(80, len(deduped))} of {len(deduped)} deduplicated roles ({len(pool)} total in stage).")
        if not deduped:
            st.info("No jobs match these filters.")
        for j in deduped[:80]:
            render_connected_job_card(j, key_prefix="studio", allow_actions=allow_act)

    # ================= 3. REFERRAL & OUTREACH =================
    elif active_section.startswith("✉️"):
        try:
            sender_h = con.execute("SELECT * FROM sender_account_health ORDER BY updated_at DESC LIMIT 1").fetchone()
            bad_domains_h = con.execute(
                """SELECT domain, has_mx, smtp_refused_count, temp_failure_count, perm_bounce_count, last_error
                   FROM email_domains
                   WHERE smtp_refused_count > 0 OR temp_failure_count > 0 OR perm_bounce_count > 0 OR has_mx = 0
                   ORDER BY (smtp_refused_count + temp_failure_count + perm_bounce_count) DESC LIMIT 12"""
            ).fetchall()
        except Exception:
            sender_h = None
            bad_domains_h = []

        with st.expander("📡 Global Email Delivery Health & Retry Monitor", expanded=False):
            d_stats = {}
            for r in cold_rows:
                ds = (r["delivery_status"] if "delivery_status" in r.keys() and r["delivery_status"] else r["status"]) or "UNKNOWN"
                d_stats[ds] = d_stats.get(ds, 0) + 1
            retry_q_cnt = sum(1 for r in cold_rows if r["status"] == "QUEUED" and ("retry_count" in r.keys() and (r["retry_count"] or 0) > 0))
            dh1, dh2, dh3, dh4, dh5 = st.columns(5)
            dh1.metric("Attempted", sum(1 for r in cold_rows if r["status"] in ("SENT", "FAILED")))
            dh2.metric("Gmail Accepted", d_stats.get("SENT_TO_GMAIL", 0))
            dh3.metric("Confirmed Delivered", d_stats.get("DELIVERED", 0))
            dh4.metric("Pending / Temp Fail", d_stats.get("DELIVERY_PENDING", 0) + d_stats.get("TEMPORARY_DELIVERY_FAILURE", 0) + d_stats.get("SMTP_CONNECTION_REFUSED", 0) + d_stats.get("SMTP_TIMEOUT", 0))
            dh5.metric("Permanent Bounces", d_stats.get("PERMANENT_BOUNCE", 0) + d_stats.get("INVALID_ADDRESS", 0))
            s_badge = f"`{sender_h['status']}` (`{sender_h['account']}`)" if sender_h else "`HEALTHY` (ready)"
            st.caption(f"**Sender Health:** {s_badge} · **Retry Queue:** `{retry_q_cnt}` scheduled with exponential backoff")
            if bad_domains_h:
                for bd in bad_domains_h[:8]:
                    st.caption(f"🌐 `{bd['domain']}` — MX=`{'OK' if bd['has_mx'] else 'MISSING'}` · Refused=`{bd['smtp_refused_count']}` · TempFail=`{bd['temp_failure_count']}` · PermBounce=`{bd['perm_bounce_count']}`")

        top_a, top_b = st.columns([3, 1])
        with top_a:
            with st.expander("➕ Add Hiring Manager / CEO / HR Email (Auto-Syncs & Enters Warm Referral Drip)"):
                ac1, ac2, ac3 = st.columns([2, 1.5, 2])
                new_em = ac1.text_input("Contact Email", placeholder="manager@company.com", key="add_cm_em")
                new_co = ac2.text_input("Company", placeholder="Razorpay", key="add_cm_co")
                new_ro = ac3.text_input("Role / Focus", placeholder="Backend Engineering Intern Referral", key="add_cm_ro")
                if st.button("Add to Connected Outreach Queue", type="primary"):
                    ok, msg = _queue_manual_contact(new_em, new_co, new_ro)
                    if ok:
                        st.success(msg)
                    else:
                        st.error(msg)
        with top_b:
            csv_buf = io.StringIO()
            cw = csv.writer(csv_buf)
            cw.writerow(["Company", "HR Email", "Domain", "Status", "Role Focus", "Source", "Sent At", "Followup Sent At"])
            for r in cold_rows:
                cw.writerow([
                    r["company"], r["email"], r["domain"], r["status"],
                    r["role_focus"], r["source"], r["sent_at"],
                    r["followup_sent_at"] if "followup_sent_at" in r.keys() else "",
                ])
            st.download_button("⬇️ Download HR CSV", csv_buf.getvalue().encode("utf-8-sig"), "hr_emails.csv", "text/csv", use_container_width=True)
            st.link_button("📊 Open Google Sheet", GSHEET_URL, use_container_width=True)

        if pending_approvals:
            with st.expander(f"🚨 Genuine Recruiter Conversations Awaiting Approval ({len(pending_approvals)})", expanded=True):
                for gr in pending_approvals[:10]:
                    st.markdown(f"**[{gr['category']}] {fix_mojibake(gr['company'] or '')}** — `{gr['subject']}` (`{gr['sender']}`)")
                    st.caption(gr["summary"] or "")
                    if gr["suggested_reply"]:
                        st.code(gr["suggested_reply"], language=None)
                        sender_em_m = re.search(r"[\w.%+-]+@[\w.-]+\.[A-Za-z]{2,}", gr["sender"] or "")
                        if sender_em_m:
                            st.link_button("📤 Open Reply in Gmail", _gmail_compose_url(sender_em_m.group(0), f"Re: {gr['subject'] or ''}", gr["suggested_reply"]))
        if referral_rows:
            with st.expander(f"🤝 MNC Referral Intelligence & Tracking ({len(referral_rows)})", expanded=False):
                for rr in referral_rows[:25]:
                    st.markdown(f"**[{rr['status']}] {fix_mojibake(rr['company'] or '')}** — {rr['role_title']} (`{rr['contact_email']}` · {rr['contact_role']})")
                    if rr["job_url"]:
                        st.caption(f"Job ID: `{rr['job_id']}` · Source: `{rr['contact_source']}` · [Role Link]({rr['job_url']})")
        if automated_inbox_rows:
            with st.expander(f"🤖 Automated Company Replies, Portal Redirects & Rejections ({len(automated_inbox_rows)} — No Action Required)", expanded=False):
                for ar in automated_inbox_rows[:20]:
                    st.caption(f"`{ar['category']}` · **{fix_mojibake(ar['company'] or '')}** — `{ar['subject']}` (`{ar['sender']}`)")

        of1, of2 = st.columns([1.4, 2])
        with of1:
            c_filter = st.selectbox(
                "Filter Contacts",
                ["All", "QUEUED", "SENT", "7-Day Follow-Up Sent", "SKIPPED", "FAILED"],
                key="outreach_status_sel",
            )
        with of2:
            c_search = st.text_input("Search company or email", placeholder="e.g. Cloudflare, hiring@, ceo@", key="outreach_search")

        cql = c_search.strip().lower()
        filtered_cold = []
        for r in cold_rows:
            has_fu = bool("followup_sent_at" in r.keys() and r["followup_sent_at"])
            if c_filter == "7-Day Follow-Up Sent" and not has_fu:
                continue
            elif c_filter not in ("All", "7-Day Follow-Up Sent") and r["status"] != c_filter:
                continue
            if cql and cql not in f"{r['company'] or ''} {r['email'] or ''} {r['role_focus'] or ''}".lower():
                continue
            filtered_cold.append(r)

        st.caption(f"Showing {min(100, len(filtered_cold))} of {len(filtered_cold)} contacts (24×7 Engine: max 2/run, 10/day + 1 polite follow-up after 7 days).")
        for r in filtered_cold[:100]:
            comp = fix_mojibake(r["company"] or "")
            ck = _norm_comp(comp)
            linked_job = open_role_by_comp.get(ck)
            kb = kb_by_comp.get(ck)
            em = r["email"] or ""
            is_exec = bool(re.search(r"\b(?:ceo|founder|cofounder|cto|hiring-manager|eng-hiring|leadership)\b", f"{em} {r['source'] or ''}", re.I))

            pills = []
            pills.append(("co-pill-mnc" if is_exec else "co-pill-muted", "👔 Leadership / HM" if is_exec else "📧 HR / Recruiting"))
            st_cls = "co-pill-ok" if r["status"] == "SENT" else ("co-pill-cyan" if r["status"] == "QUEUED" else "co-pill-warn")
            pills.append((st_cls, r["status"]))
            if "followup_sent_at" in r.keys() and r["followup_sent_at"]:
                pills.append(("co-pill-ok", f"🔁 7d Follow-Up Sent"))
            if is_mnc_company(comp):
                pills.append(("co-pill-mnc", "MNC"))
            if linked_job:
                f_lbl = "🔥 <24h Role" if (linked_job["age_days"] is not None and linked_job["age_days"] <= 1) else "Open Role"
                pills.append(("co-pill-fire" if "<24h" in f_lbl else "co-pill-cyan", f"{f_lbl}: {linked_job['title'][:36]}"))
            if kb:
                pills.append(("co-pill-muted", kb["strategy"]))

            with st.expander(f"{'👔' if is_exec else '📧'} {comp} ({em}) — {r['status']}"):
                st.markdown(_pills_html(pills), unsafe_allow_html=True)
                st.markdown(f"**Source:** `{r['source']}` · **Focus:** {r['role_focus'] or 'Software / Backend Engineering'}")
                if linked_job and linked_job["url"]:
                    st.markdown(f"🔗 **Connected Open Role:** [{linked_job['title']}]({linked_job['url']}) (Score `{linked_job['score']}`)")
                if r["sent_at"]:
                    st.markdown(f"✉️ **Sent (UTC):** `{r['sent_at']}` with `Ayush_Saraswat_resume.pdf`")
                if "followup_sent_at" in r.keys() and r["followup_sent_at"]:
                    st.markdown(f"🔁 **7-Day Follow-Up Sent (UTC):** `{r['followup_sent_at']}`")
                if r["error_msg"]:
                    st.warning(f"Note: {r['error_msg']}")

                preview_subj = r["subject"]
                preview_body = r["body"]
                if not preview_subj or not preview_body:
                    preview_subj, preview_body = cold_outreach._fallback_cold_email(comp, r["role_focus"] or "", profile, referral_ctx=linked_job)
                st.code(f"Subject: {preview_subj}\n\n{preview_body}", language=None)
                st.link_button("📤 Open Prefilled in Gmail Now", _gmail_compose_url(em, preview_subj, preview_body))

    # ================= 4. KNOWLEDGE BRAIN =================
    elif active_section.startswith("🧠"):
        b1, b2 = st.columns(2)
        with b1:
            st.subheader("📊 Pipeline & Strategy Funnel")
            strat_counts: dict[str, int] = {}
            for c in kb_companies:
                s = c["strategy"] or "EXPLORE"
                strat_counts[s] = strat_counts.get(s, 0) + 1
            for s, cnt in sorted(strat_counts.items(), key=lambda x: x[1], reverse=True):
                st.write(f"- `{s}`: **{cnt}** companies")
            st.caption(f"Stored Knowledge Facts: `{kb_facts_count}` · Logged Decisions: `{len(kb_decisions)}`")
        with b2:
            st.subheader("🔌 Big MNC & ATS Integration Health")
            if health_rows:
                st.caption(f"Monitored: `{monitored_total}` | Functioning: `{monitored_ok}` | Failing: `{monitored_fail}`")
                for h in health_rows[:14]:
                    icon = "🟢" if h["status"] == "OK" else "🔴"
                    st.caption(f"{icon} **{h['company']}** (`{h['adapter']}`) — Live: `{h['live_openings']}` · New: `{h['new_jobs']}` · <24h: `{h['first_24h_jobs']}`")
            else:
                st.caption("Integration telemetry populates on the next discovery cycle.")

        st.divider()
        with st.expander(f"🏢 Global MNC Master Database & Portal Coverage ({len(mnc_master_rows)} Companies)", expanded=True):
            mc_f1, mc_f2 = st.columns([1.2, 2])
            with mc_f1:
                pick_tier = st.selectbox("Filter Priority", ["All Tiers", "P0", "P1", "P2"], key="mnc_tier_pick")
            with mc_f2:
                cats = sorted({m["category"] for m in mnc_master_rows})
                pick_cat = st.selectbox("Filter Category", ["All Categories"] + cats, key="mnc_cat_pick")
            shown_mnc = [
                m for m in mnc_master_rows
                if (pick_tier == "All Tiers" or m["priority_tier"] == pick_tier)
                and (pick_cat == "All Categories" or m["category"] == pick_cat)
            ]
            st.caption(f"Showing {min(100, len(shown_mnc))} of {len(shown_mnc)} tracked MNC & Indian tech employers.")
            for m in shown_mnc[:100]:
                checked_lbl = m["last_checked_at"] or "Portal mapped"
                st.caption(
                    f"`{m['priority_tier']}` · **{m['company_name']}** ({m['category']}) · "
                    f"ATS: `{m['ats_platform']}` · Active: `{m['active_openings']}` · <24h: `{m['new_24h_count']}` · "
                    f"Checked: `{checked_lbl}` · [Careers Portal]({m['career_portal_url']})"
                )

        with st.expander(f"🏛️ PSU, Government & Apprenticeship Portals ({len([s for s in source_reg_rows if s['source_type']=='psu_govt'])} Portals · {len(psu_rows)} Active)", expanded=False):
            st.caption("Kept strictly separated from private-sector MNCs. Tracks Indian PSUs (ISRO, DRDO, BARC, BEL, CDAC, BHEL, NTPC, ONGC, etc.), NATS/NAPS/AICTE/NCS, and international public-sector portals.")
            for p_row in psu_rows[:20]:
                st.markdown(f"- **[{p_row['organization']}]** [{p_row['title']}]({p_row['url']}) (`{p_row['status']}`)")
            psu_srcs = [s for s in source_reg_rows if s["source_type"] == "psu_govt"]
            for s in psu_srcs[:30]:
                st.caption(f"• **{s['company_name']}** (`{s['ats_platform']}` · `{s['integration_status']}`) — [Official Portal]({s['careers_url']})")

        strats = sorted({c["strategy"] for c in kb_companies if c["strategy"]})
        sel_strat = st.selectbox("Filter Company Strategy", ["All Strategies"] + strats, key="kb_strat_pick")
        shown_kb = [c for c in kb_companies if sel_strat == "All Strategies" or c["strategy"] == sel_strat]
        st.subheader(f"Stored Company Beliefs ({len(shown_kb)})")
        for c in shown_kb[:60]:
            ck = _norm_comp(c["company_name"] or "")
            linked = open_role_by_comp.get(ck)
            conns = len(cold_by_comp.get(ck, []))
            with st.expander(f"{c['company_name']} — {c['strategy']} · {c['ats_platform']} · {int((c['confidence'] or 0) * 100)}%"):
                st.markdown(f"**Belief:** {c['belief_summary']}")
                ck_keys = set(c.keys())
                p_red = c["portal_redirect_count"] if "portal_redirect_count" in ck_keys else 0
                ack_c = c["ack_count"] if "ack_count" in ck_keys else 0
                inv_c = c["interview_count"] if "interview_count" in ck_keys else 0
                st.markdown(
                    f"**Jobs:** `{c['total_jobs']}` | **Submitted:** `{c['submitted_count']}` | "
                    f"**CAPTCHA:** `{c['captcha_count']}` | **HR Sent/Bounce/Human:** "
                    f"`{c['hr_sent_count']}` / `{c['hr_bounce_count']}` / `{c['hr_human_reply_count']}` | "
                    f"**Portal/Ack/Intv:** `{p_red}` / `{ack_c}` / `{inv_c}` | "
                    f"**Connected Contacts:** `{conns}`"
                )
                if linked and linked["url"]:
                    st.markdown(f"🎯 **Freshest Open Role:** [{linked['title']}]({linked['url']})")

        st.subheader("Recent Model + Agent Reasoning Traces")
        for d in kb_decisions[:40]:
            with st.expander(f"[{d['decision']}] {d['company'] or d['entity_id']} — Confidence {int((d['confidence'] or 0) * 100)}% ({d['created_at']})"):
                st.markdown(f"**Reasoning:** {d['reasoning']}")
                if d["facts_used"]:
                    st.caption(f"Facts used: {d['facts_used']}")

    # ================= 5. TOOLKIT & SYNC =================
    else:
        t1, t2 = st.columns(2)
        with t1:
            st.subheader("📄 Resume & Chrome Extension")
            rp = Path("Ayush_Saraswat_resume.pdf")
            if rp.exists():
                st.download_button("📄 Download Ayush_Saraswat_resume.pdf", data=rp.read_bytes(), file_name="Ayush_Saraswat_resume.pdf", mime="application/pdf", use_container_width=True)
            zp = Path("job-agent-extension.zip")
            if zp.exists():
                st.download_button("🧩 Download Chrome/Edge Extension (.zip)", data=zp.read_bytes(), file_name="job-agent-extension.zip", mime="application/zip", use_container_width=True)
            st.link_button("📊 Open Live HR Contacts Google Sheet", GSHEET_URL, use_container_width=True)

            st.subheader("🔁 Cross-Device Sync Health")
            tok_ok = bool(_get_github_token())
            st.write(f"- GitHub Sync Token (`GITHUB_TOKEN`): `{'Configured ✅' if tok_ok else 'Missing (Local only) ⚠️'}`")
            ov_cnt = len(_load_json_file(OVERRIDES_PATH, {}))
            mc_cnt = len(_load_json_file(CONTACTS_PATH, []))
            st.write(f"- Manual Job Overrides cached: `{ov_cnt}`")
            st.write(f"- Manual Referral Contacts cached: `{mc_cnt}`")

            with st.expander("🧠 Candidate Profile & Extension Answer Memory", expanded=False):
                from job_utils import load_candidate_profile
                cprof = load_candidate_profile()
                st.caption(
                    f"Central profile: `candidate_profile.json` · Education: `{cprof.get('education', {}).get('school_full', 'PSIT, AKTU')}` · "
                    f"Resume: `{cprof.get('resume', {}).get('filename', 'Ayush_Saraswat_resume.pdf')}`"
                )
                try:
                    am_rows = con.execute(
                        "SELECT answer_key, normalized_question, canonical_field, answer_value, category, scope, company, updated_at FROM answer_memory ORDER BY updated_at DESC LIMIT 40"
                    ).fetchall()
                except Exception:
                    am_rows = []
                if am_rows:
                    for am in am_rows[:15]:
                        st.caption(f"• `{am['canonical_field'] or am['category']}` ({am['scope']}) — **Q:** {am['normalized_question'][:60]} → **A:** {am['answer_value'][:80]}")
                else:
                    st.caption("No custom extension answers saved yet — answers confirmed in the extension will sync here.")
                with st.form("add_reusable_answer_form"):
                    q_in = st.text_input("Question wording / prompt", placeholder="Are you currently enrolled in university?")
                    cf_in = st.text_input("Canonical field (optional)", placeholder="currently_enrolled")
                    a_in = st.text_input("Verified truthful answer", placeholder="Yes")
                    if st.form_submit_button("Save Reusable Verified Answer") and q_in.strip() and a_in.strip():
                        nq = re.sub(r"\s+", " ", q_in.strip().lower())[:260]
                        akey = f"dash:{abs(hash(nq)) % 10**9}"
                        con.execute(
                            """INSERT OR REPLACE INTO answer_memory
                               (answer_key, normalized_question, canonical_field, answer_value, category, scope, confirmed, updated_at)
                               VALUES (?, ?, ?, ?, 'D_PREFERENCES', 'universal', 1, CURRENT_TIMESTAMP)""",
                            (akey, nq, cf_in.strip() or "unknown", a_in.strip()),
                        )
                        con.commit()
                        st.success("Saved verified reusable answer to database (will export to extension on next sync).")
                        st.rerun()

        with t2:
            st.subheader("🪪 Quick-Copy Profile")
            links = profile.get("links") or {}
            for lbl, val in [
                ("Full Name", profile.get("name", "Ayush Saraswat")),
                ("Email", profile.get("email", "ayushsaraswat861@gmail.com")),
                ("Phone", profile.get("phone", "+919555171241")),
                ("Education", "PSIT, AKTU — B.Tech CSE (AI), 2024–2028"),
                ("GitHub", links.get("github", "https://github.com/ayush5002466")),
                ("Portfolio", links.get("portfolio", "https://my-portfolio-six-theta-yil8fepa0s.vercel.app/")),
            ]:
                st.caption(lbl)
                st.code(val, language=None)

except Exception as e:
    _dash_logger.error("CareerOS dashboard DB error (%s): %s", type(e).__name__, e, exc_info=True)
    st.error(f"Error loading CareerOS dashboard ({type(e).__name__}): {e}")
finally:
    if con is not None:
        try:
            con.close()
        except Exception:
            pass
