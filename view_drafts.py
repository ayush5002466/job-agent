# Fix for SQLite version on Streamlit Cloud
try:
    __import__("pysqlite3")
    import sys
    sys.modules["sqlite3"] = sys.modules.pop("pysqlite3")
except ImportError:
    pass

import json
import os
from pathlib import Path

import requests
import streamlit as st

from db import DB, get_db
from job_utils import fix_mojibake

GITHUB_REPO = os.getenv("GITHUB_REPO", "ayush5002466/job-agent")
GITHUB_BRANCH = os.getenv("GITHUB_BRANCH", "main")
REMOTE_DB_URL = f"https://raw.githubusercontent.com/{GITHUB_REPO}/{GITHUB_BRANCH}/data/applications.db"

st.set_page_config(page_title="Job Agent Dashboard", page_icon="🤖", layout="wide")


@st.cache_data(ttl=300, show_spinner=False)
def sync_remote_db(url: str) -> tuple[bool, str]:
    """Download the latest SQLite database from GitHub Raw into data/applications.db."""
    try:
        resp = requests.get(url, timeout=15)
        if resp.status_code == 404:
            return False, (
                "No `data/applications.db` found on GitHub `main` yet. "
                "Trigger the **Run Job Agent** GitHub Action once so it commits the database."
            )
        resp.raise_for_status()
        if not resp.content.startswith(b"SQLite format 3"):
            return False, "Downloaded file is not a valid SQLite database."

        DB.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = Path(f"{DB}.tmp")
        tmp_path.write_bytes(resp.content)
        tmp_path.replace(DB)
        return True, f"Synced latest database from `{GITHUB_REPO}@{GITHUB_BRANCH}`."
    except Exception as exc:
        return False, f"Could not sync remote database (using local copy if present): {exc}"


@st.cache_data(ttl=30, show_spinner=False)
def fetch_latest_run_status(repo: str) -> dict | None:
    """Fetch the latest GitHub Actions workflow run status for the repo."""
    try:
        resp = requests.get(
            f"https://api.github.com/repos/{repo}/actions/runs?per_page=1",
            headers={"Accept": "application/vnd.github+json", "User-Agent": "job-agent-dashboard"},
            timeout=8,
        )
        if resp.status_code != 200:
            return None
        runs = resp.json().get("workflow_runs", [])
        return runs[0] if runs else None
    except Exception:
        return None


header_col, action_col = st.columns([4, 1])
with header_col:
    st.title("🤖 AI Job Agent Dashboard")
    st.write("Review drafted job applications and track pipeline progress.")
with action_col:
    st.write("")
    if st.button("🔄 Sync Latest DB", use_container_width=True):
        sync_remote_db.clear()
        fetch_latest_run_status.clear()
        st.rerun()

if not DB.exists():
    sync_remote_db.clear()

synced, sync_msg = sync_remote_db(REMOTE_DB_URL)
if synced:
    st.caption(f"✅ {sync_msg}")
else:
    st.warning(sync_msg)

latest_run = fetch_latest_run_status(GITHUB_REPO)
if latest_run:
    run_status = latest_run.get("status")
    run_number = latest_run.get("run_number", "")
    conclusion = latest_run.get("conclusion")
    run_url = latest_run.get("html_url", "")
    updated_at = latest_run.get("updated_at", "")
    event = latest_run.get("event", "")
    run_label = f"Run #{run_number}" if run_number else "Agent run"
    if run_status in ("in_progress", "queued", "requested", "waiting"):
        st.info(
            f"🟡 **{run_label} is currently {run_status.replace('_', ' ')}** (triggered via `{event}`) — [View Live Logs]({run_url})"
        )
    elif conclusion == "success":
        st.caption(
            f"🟢 Latest **{run_label}** succeeded (`{updated_at}`, via `{event}`) — [View Run]({run_url})"
        )
    else:
        st.warning(
            f"🟠 Latest **{run_label}** finished with `{conclusion or run_status}` (`{updated_at}`) — [View Run]({run_url})"
        )

try:
    con = get_db()
    rows = con.execute("SELECT * FROM applications ORDER BY updated_at DESC, id DESC").fetchall()

    counts: dict[str, int] = {}
    for row in rows:
        status = row["status"] or "UNKNOWN"
        counts[status] = counts.get(status, 0) + 1

    review_jobs = [r for r in rows if r["status"] in ("DRAFTED", "AWAITING_APPROVAL")]
    submitted_jobs = [r for r in rows if r["status"] == "SUBMITTED"]
    captcha_jobs = [r for r in rows if r["status"] == "NEEDS_MANUAL_CAPTCHA"]
    other_jobs = [r for r in rows if r["status"] not in ("DRAFTED", "AWAITING_APPROVAL", "SUBMITTED")]

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Total Jobs", len(rows))
    m2.metric("Ready for Review", len(review_jobs))
    m3.metric("Submitted", len(submitted_jobs))
    m4.metric("In Progress / Other", len(other_jobs))

    tab_review, tab_submitted, tab_captcha, tab_all = st.tabs([
        f"📝 Drafts & Approval ({len(review_jobs)})",
        f"✅ Submitted ({len(submitted_jobs)})",
        f"🛑 Needs CAPTCHA ({len(captcha_jobs)})",
        f"📋 All Jobs ({len(rows)})",
    ])

    def render_job_list(job_list, empty_message: str) -> None:
        if not job_list:
            st.info(empty_message)
            return
        for j in job_list:
            score_label = j["score"] if j["score"] is not None else "N/A"
            title = fix_mojibake(j["title"] or "")
            company = fix_mojibake(j["company"] or "")
            header = f"🏢 {title} @ {company} — {j['status']} (Score: {score_label})"
            with st.expander(header):
                st.markdown(f"**Status:** `{j['status']}` | **Updated:** `{j['updated_at']}`")
                if j["rationale"]:
                    st.markdown(f"**Rationale:** {j['rationale']}")
                if j["url"]:
                    st.markdown(f"**URL:** [Open Job Posting]({j['url']})")
                st.divider()
                st.write("### 📝 Drafted Answers")
                answers = json.loads(j["draft_answers"] or "[]")
                if not answers:
                    st.write("No answers drafted yet.")
                else:
                    for a in answers:
                        st.write(f"**❓ {a.get('question', 'Question')}**")
                        st.info(a.get("answer", ""))

    with tab_review:
        render_job_list(
            review_jobs,
            "No drafts in DRAFTED or AWAITING_APPROVAL status yet.",
        )

    with tab_submitted:
        render_job_list(submitted_jobs, "No submitted applications yet.")

    with tab_captcha:
        render_job_list(
            captcha_jobs,
            "No CAPTCHA-gated jobs yet. Open any listed URL in your browser to submit manually with the drafted answer below.",
        )

    with tab_all:
        if counts:
            st.write("Status breakdown:", counts)
        render_job_list(rows, "No jobs found in the database yet.")

except Exception as e:
    st.error(f"Error loading dashboard: {e}")
