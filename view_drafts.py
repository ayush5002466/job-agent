# Fix for SQLite version on Streamlit Cloud
try:
    __import__("pysqlite3")
    import sys
    sys.modules["sqlite3"] = sys.modules.pop("pysqlite3")
except ImportError:
    pass

import base64
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re

import requests
import streamlit as st

from db import DB, get_db
from job_utils import analyze_skill_match, fix_mojibake, is_big_mnc as is_mnc_company, load_profile

GITHUB_REPO = os.getenv("GITHUB_REPO", "ayush5002466/job-agent")
GITHUB_BRANCH = os.getenv("GITHUB_BRANCH", "main")
REMOTE_DB_URL = f"https://raw.githubusercontent.com/{GITHUB_REPO}/{GITHUB_BRANCH}/data/applications.db"
REMOTE_OVERRIDES_URL = f"https://raw.githubusercontent.com/{GITHUB_REPO}/{GITHUB_BRANCH}/data/manual_overrides.json"
OVERRIDES_PATH = Path("data/manual_overrides.json")


def _load_overrides() -> dict[str, str]:
    try:
        if OVERRIDES_PATH.exists():
            data = json.loads(OVERRIDES_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


@st.cache_data(ttl=30, show_spinner=False)
def fetch_remote_overrides(url: str) -> dict[str, str]:
    """Fetch shared manual status overrides (submitted/rejected across devices) from GitHub."""
    try:
        resp = requests.get(f"{url}?t={int(datetime.now().timestamp())}", timeout=8)
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, dict):
                return {str(k): str(v) for k, v in data.items() if v in ("SUBMITTED", "REJECTED")}
    except Exception:
        pass
    return {}


def _get_github_token() -> str:
    tok = os.getenv("GITHUB_TOKEN", "")
    if not tok:
        try:
            tok = st.secrets.get("GITHUB_TOKEN", "")
        except Exception:
            tok = ""
    return tok


def _push_overrides_to_github(job_id: str, new_status: str, local_overrides: dict[str, str]) -> bool:
    token = _get_github_token()
    if not token:
        return False
    api_url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/data/manual_overrides.json"
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    try:
        sha = None
        remote_data: dict[str, str] = {}
        r_get = requests.get(f"{api_url}?ref={GITHUB_BRANCH}", headers=headers, timeout=8)
        if r_get.status_code == 200:
            info = r_get.json()
            sha = info.get("sha")
            raw_b64 = info.get("content", "")
            if raw_b64:
                decoded = json.loads(base64.b64decode(raw_b64).decode("utf-8"))
                if isinstance(decoded, dict):
                    remote_data = decoded
        merged = {**remote_data, **local_overrides, job_id: new_status}
        content_b64 = base64.b64encode(json.dumps(merged, indent=2).encode("utf-8")).decode("ascii")
        payload = {"message": f"chore: sync {job_id} -> {new_status} [skip ci]", "content": content_b64, "branch": GITHUB_BRANCH}
        if sha:
            payload["sha"] = sha
        r_put = requests.put(api_url, headers=headers, json=payload, timeout=10)
        return r_put.status_code in (200, 201)
    except Exception:
        return False


def _save_manual_status(job_id: str, new_status: str) -> None:
    remote = fetch_remote_overrides(REMOTE_OVERRIDES_URL)
    overrides = {**remote, **_load_overrides(), job_id: new_status}
    OVERRIDES_PATH.parent.mkdir(parents=True, exist_ok=True)
    OVERRIDES_PATH.write_text(json.dumps(overrides, indent=2), encoding="utf-8")
    con = get_db()
    con.execute(
        "UPDATE applications SET status=?, updated_at=CURRENT_TIMESTAMP WHERE job_id=?",
        (new_status, job_id),
    )
    con.commit()
    pushed = _push_overrides_to_github(job_id, new_status, overrides)
    fetch_remote_overrides.clear()
    if not pushed and not _get_github_token():
        st.session_state["sync_warn"] = (
            "Saved on this device only — add `GITHUB_TOKEN` in Streamlit Secrets (or Extension Sync Token) to sync between Phone & Laptop."
        )


def _apply_overrides_to_db() -> None:
    remote = fetch_remote_overrides(REMOTE_OVERRIDES_URL)
    local = _load_overrides()
    overrides = {**remote, **local}
    if not overrides or not DB.exists():
        return
    if remote:
        OVERRIDES_PATH.parent.mkdir(parents=True, exist_ok=True)
        OVERRIDES_PATH.write_text(json.dumps(overrides, indent=2), encoding="utf-8")
    con = get_db()
    for jid, st_val in overrides.items():
        if st_val in ("SUBMITTED", "REJECTED"):
            con.execute("UPDATE applications SET status=? WHERE job_id=? AND status != ?", (st_val, jid, st_val))
    con.commit()

st.set_page_config(page_title="Career Automation Hub", page_icon="⚡", layout="wide")

st.markdown(
    """
    <style>
    .block-container { padding-top: 1.6rem; padding-bottom: 2.5rem; max-width: 1220px; }
    div[data-testid="stMetric"] {
        background: rgba(30, 41, 59, 0.45);
        border: 1px solid rgba(148, 163, 184, 0.18);
        border-radius: 10px;
        padding: 12px 16px;
    }
    div[data-testid="stExpander"] {
        border: 1px solid rgba(148, 163, 184, 0.16);
        border-radius: 10px;
        margin-bottom: 6px;
    }
    button[data-baseweb="tab"] { font-weight: 600; font-size: 14px; }
    </style>
    """,
    unsafe_allow_html=True,
)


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
    st.title("⚡ Career Automation Hub")
    st.caption("Autonomous job discovery, tailored drafting, 24×7 HR outreach, and cross-device sync.")
with action_col:
    st.write("")
    if st.button("🔄 Sync Latest", use_container_width=True):
        sync_remote_db.clear()
        fetch_remote_overrides.clear()
        fetch_latest_run_status.clear()
        st.rerun()

if not DB.exists():
    sync_remote_db.clear()

synced, sync_msg = sync_remote_db(REMOTE_DB_URL)
_apply_overrides_to_db()
if st.session_state.get("sync_warn"):
    st.warning(st.session_state.pop("sync_warn"))

latest_run = fetch_latest_run_status(GITHUB_REPO)
status_parts = [f"{'🟢' if synced else '🟠'} {sync_msg}"]
if latest_run:
    run_status = latest_run.get("status")
    run_number = latest_run.get("run_number", "")
    conclusion = latest_run.get("conclusion")
    run_url = latest_run.get("html_url", "")
    updated_at = (latest_run.get("updated_at") or "").replace("T", " ").replace("Z", " UTC")
    run_label = f"Run #{run_number}" if run_number else "Workflow"
    if run_status in ("in_progress", "queued", "requested", "waiting"):
        st.info(f"🟡 **{run_label}** is {run_status.replace('_', ' ')} — [Live Logs]({run_url})")
    else:
        icon = "✅" if conclusion == "success" else "⚠️"
        status_parts.append(f"{icon} [{run_label}]({run_url}) `{conclusion or run_status}` ({updated_at})")
st.caption("  |  ".join(status_parts))

try:
    con = get_db()
    rows = con.execute("SELECT * FROM applications ORDER BY updated_at DESC, id DESC").fetchall()

    counts: dict[str, int] = {}
    for row in rows:
        status = row["status"] or "UNKNOWN"
        counts[status] = counts.get(status, 0) + 1

    def detect_platform(row) -> str:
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
        if "weworkremotely.com" in url or jid.startswith("wwr_"):
            return "WeWorkRemotely"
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
        return "RemoteOK / Other"

    def is_big_mnc(row) -> bool:
        return is_mnc_company(row["company"] or "")

    def extract_posted_tag(row) -> str:
        desc = row["description"] or ""
        m = re.search(r"\[Posted:\s*([^\]]+)\]", desc)
        return m.group(1).strip() if m else ""

    def is_fresh_posting(row) -> bool:
        tag = extract_posted_tag(row).lower()
        if tag:
            if any(k in tag for k in ("today", "just posted", "yesterday", "1 day", "2 days", "3 days", "hours")):
                return True
            today = datetime.now().date()
            for d in (today, today - timedelta(days=1), today - timedelta(days=2)):
                if d.strftime("%Y-%m-%d") in tag or d.strftime("%B %-d, %Y").lower() in tag or d.strftime("%B %d, %Y").lower() in tag:
                    return True
        created = str(row["created_at"] or "")[:10]
        today_str = datetime.now().strftime("%Y-%m-%d")
        return created == today_str

    review_jobs = [r for r in rows if r["status"] in ("DRAFTED", "AWAITING_APPROVAL")]
    manual_jobs = [r for r in rows if r["status"] == "APPLY_ON_SITE"]
    submitted_jobs = [r for r in rows if r["status"] == "SUBMITTED"]
    captcha_jobs = [r for r in rows if r["status"] == "NEEDS_MANUAL_CAPTCHA"]
    other_jobs = [
        r for r in rows
        if r["status"] not in ("DRAFTED", "AWAITING_APPROVAL", "APPLY_ON_SITE", "SUBMITTED")
    ]

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Total Jobs", len(rows))
    m2.metric("Ready for Review", len(review_jobs) + len(manual_jobs))
    m3.metric("Submitted", len(submitted_jobs))
    m4.metric("In Progress / Other", len(other_jobs))

    active_mnc_count = sum(
        1 for r in rows
        if r["status"] in ("APPLY_ON_SITE", "AWAITING_APPROVAL", "DRAFTED", "NEEDS_MANUAL_CAPTCHA", "SUBMITTED")
        and is_big_mnc(r)
    )
    profile = load_profile()
    panel_left, panel_right = st.columns(2)
    with panel_left:
        with st.expander(f"📊 Pipeline & Big MNC Analytics ({active_mnc_count} Active MNC Roles)"):
            a1, a2, a3 = st.columns(3)
            with a1:
                st.markdown("**Actionable Queues**")
                st.write(f"- Ready to Apply: `{len(manual_jobs)}`")
                st.write(f"- Auto-Queue: `{len(review_jobs)}`")
                st.write(f"- CAPTCHA Needed: `{len(captcha_jobs)}`")
                st.write(f"- Submitted: `{len(submitted_jobs)}`")
            with a2:
                st.markdown("**Top Submitted**")
                sub_comp_counts: dict[str, int] = {}
                for r in submitted_jobs:
                    c = fix_mojibake(r["company"] or "Unknown")
                    sub_comp_counts[c] = sub_comp_counts.get(c, 0) + 1
                for c, n in sorted(sub_comp_counts.items(), key=lambda x: x[1], reverse=True)[:6]:
                    st.write(f"- {c}: `{n}`")
                if not sub_comp_counts:
                    st.caption("No submissions yet.")
            with a3:
                st.markdown("**MNC Platforms**")
                mnc_plat_counts: dict[str, int] = {}
                for r in manual_jobs + review_jobs + captcha_jobs + submitted_jobs:
                    if is_big_mnc(r):
                        p = detect_platform(r)
                        mnc_plat_counts[p] = mnc_plat_counts.get(p, 0) + 1
                for p, n in sorted(mnc_plat_counts.items(), key=lambda x: x[1], reverse=True)[:6]:
                    st.write(f"- {p}: `{n}`")
                if not mnc_plat_counts:
                    st.caption("Waiting for next sync.")

    with panel_right:
        with st.expander("📋 Profile & Resume Quick-Copy"):
            resume_path = Path("Ayush_Saraswat_resume.pdf")
            if resume_path.exists():
                st.download_button(
                    "📄 Download Ayush_Saraswat_resume.pdf",
                    data=resume_path.read_bytes(),
                    file_name="Ayush_Saraswat_resume.pdf",
                    mime="application/pdf",
                )
            c1, c2 = st.columns(2)
            links = profile.get("links") or {}
            with c1:
                st.caption("Contact")
                st.code(profile.get("name", "Ayush Saraswat"), language=None)
                st.code(profile.get("email", "ayushsaraswat861@gmail.com"), language=None)
                st.code(profile.get("phone", "+919555171241"), language=None)
            with c2:
                st.caption("Education & Links")
                st.code("PSIT, AKTU (B.Tech CSE AI, 2024–2028)", language=None)
                st.code(links.get("github", "https://github.com/ayush5002466"), language=None)
                st.code(links.get("portfolio", "https://my-portfolio-six-theta-yil8fepa0s.vercel.app/"), language=None)

    try:
        cold_rows = con.execute("SELECT * FROM cold_emails ORDER BY CASE status WHEN 'SENT' THEN 0 WHEN 'QUEUED' THEN 1 ELSE 2 END, COALESCE(sent_at, created_at) DESC, id DESC").fetchall()
    except Exception:
        cold_rows = []
    cold_sent_count = sum(1 for r in cold_rows if r["status"] == "SENT")
    cold_queued_count = sum(1 for r in cold_rows if r["status"] == "QUEUED")

    try:
        kb_companies = con.execute("SELECT * FROM company_knowledge ORDER BY confidence DESC, total_jobs DESC").fetchall()
        kb_facts_count = con.execute("SELECT COUNT(*) FROM knowledge_facts").fetchone()[0]
        kb_decisions = con.execute("SELECT * FROM decision_log ORDER BY id DESC LIMIT 120").fetchall()
    except Exception:
        kb_companies = []
        kb_facts_count = 0
        kb_decisions = []

    tab_manual, tab_cold, tab_kb, tab_review, tab_submitted, tab_captcha, tab_all = st.tabs([
        f"🔗 Apply Yourself ({len(manual_jobs)})",
        f"📧 Cold Outreach ({cold_sent_count} Sent / {cold_queued_count} Queued)",
        f"🧠 Knowledge Base ({len(kb_companies)})",
        f"🤖 Auto-Apply Queue ({len(review_jobs)})",
        f"✅ Submitted ({len(submitted_jobs)})",
        f"🛑 Needs CAPTCHA ({len(captcha_jobs)})",
        f"📋 All Jobs ({len(rows)})",
    ])

    STATUS_LABELS = {
        "APPLY_ON_SITE": "Ready to Apply",
        "AWAITING_APPROVAL": "Auto-Queue",
        "DRAFTED": "Drafted",
        "SUBMITTED": "Submitted",
        "NEEDS_MANUAL_CAPTCHA": "CAPTCHA Needed",
        "REJECTED": "Filtered / Closed",
    }

    def render_job_list(job_list, empty_message: str, key_prefix: str = "all", allow_actions: bool = False, max_items: int = 80) -> None:
        if not job_list:
            st.info(empty_message)
            return
        visible = job_list[:max_items]
        if len(job_list) > max_items:
            st.caption(f"Showing top {max_items} of {len(job_list)} entries — use filters above to narrow results.")
        for j in visible:
            score_label = f"{j['score']}/100" if j["score"] is not None else "N/A"
            title = fix_mojibake(j["title"] or "")
            company = fix_mojibake(j["company"] or "")
            posted_tag = extract_posted_tag(j)
            meta_parts = [detect_platform(j)]
            if is_big_mnc(j):
                meta_parts.append("MNC")
            if posted_tag:
                meta_parts.append(f"Posted: {posted_tag}")
            elif is_fresh_posting(j):
                meta_parts.append("Just Posted")
            meta_parts.append(score_label)
            header = f"{company} — {title}  |  {' · '.join(meta_parts)}"
            human_status = STATUS_LABELS.get(j["status"] or "", j["status"] or "")
            with st.expander(header):
                st.markdown(f"**Status:** `{human_status}` | **Updated:** `{j['updated_at']}`")
                if j["rationale"]:
                    st.markdown(f"**Rationale:** {j['rationale']}")
                matched_skills, jd_extras = analyze_skill_match(title, j["description"] or "", profile)
                if matched_skills:
                    st.markdown(f"✅ **Matched Skills:** `{'`, `'.join(matched_skills)}`")
                if jd_extras:
                    st.markdown(f"📌 **JD Extra Keywords:** `{'`, `'.join(jd_extras)}`")
                if j["url"]:
                    st.markdown(f"**URL:** [Open Job Posting]({j['url']})")
                if allow_actions:
                    b1, b2 = st.columns(2)
                    with b1:
                        if st.button("✅ Mark Submitted", key=f"sub_{key_prefix}_{j['job_id']}", use_container_width=True):
                            _save_manual_status(j["job_id"], "SUBMITTED")
                            st.rerun()
                    with b2:
                        if st.button("🗑️ Closed / Remove", key=f"rej_{key_prefix}_{j['job_id']}", use_container_width=True):
                            _save_manual_status(j["job_id"], "REJECTED")
                            st.rerun()
                st.divider()
                st.write("### 📝 Drafted Answers")
                answers = json.loads(j["draft_answers"] or "[]")
                if not answers:
                    st.write("No answers drafted yet.")
                else:
                    for a in answers:
                        ans_text = a.get("answer", "")
                        st.write(f"**❓ {a.get('question', 'Question')}**")
                        st.info(ans_text)
                        if ans_text:
                            st.code(ans_text, language=None)

    with tab_manual:
        f_col1, f_col2, f_col3, f_col4 = st.columns([2, 1, 1, 1])
        platforms = sorted({detect_platform(j) for j in manual_jobs})
        with f_col1:
            selected_platform = st.selectbox(
                "Filter by Platform",
                ["All Platforms"] + platforms,
                key="manual_platform_filter",
            )
        with f_col2:
            sort_manual = st.selectbox(
                "Sort by",
                ["Newest / Fresh First", "Highest Score"],
                key="manual_sort_mode",
            )
        with f_col3:
            st.write("")
            only_mnc_manual = st.checkbox("Big MNCs only", value=False, key="manual_mnc_only")
        with f_col4:
            st.write("")
            only_intern_manual = st.checkbox("Intern / New Grad only (Score ≥ 80)", value=True, key="manual_intern_only")

        def _manual_sort_key(r):
            if sort_manual == "Newest / Fresh First":
                return (1 if is_fresh_posting(r) else 0, 1 if is_big_mnc(r) else 0, r["id"], r["score"] or 0)
            return (r["score"] or 0, 1 if is_fresh_posting(r) else 0, r["id"])

        raw_filtered_manual = sorted(
            [
                j for j in manual_jobs
                if (selected_platform == "All Platforms" or detect_platform(j) == selected_platform)
                and (not only_intern_manual or (j["score"] or 0) >= 80)
                and (not only_mnc_manual or is_big_mnc(j))
            ],
            key=_manual_sort_key,
            reverse=True,
        )
        seen_manual_keys: set[tuple[str, str]] = set()
        filtered_manual = []
        for j in raw_filtered_manual:
            k = (
                fix_mojibake(j["company"] or "").strip().lower(),
                re.sub(r"\s+", " ", fix_mojibake(j["title"] or "").strip().lower()),
            )
            if k in seen_manual_keys:
                continue
            seen_manual_keys.add(k)
            filtered_manual.append(j)
        st.caption(f"Showing {len(filtered_manual)} deduplicated jobs out of {len(manual_jobs)} total (uncheck `Score ≥ 80` to view all mid/general roles).")
        render_job_list(
            filtered_manual,
            "No portal internships/jobs match this filter yet.",
            key_prefix="manual",
            allow_actions=True,
        )

    with tab_review:
        render_job_list(
            review_jobs,
            "No CAPTCHA-free jobs in Auto-Apply Queue right now. All open Ramp/Cohere/ElevenLabs/Perplexity/Railway/incident.io matches (23) were auto-submitted; login/CAPTCHA-protected openings route to Apply Yourself and Needs CAPTCHA so the extension can 1-click fill them.",
            key_prefix="review",
            allow_actions=True,
        )

    with tab_submitted:
        render_job_list(submitted_jobs, "No submitted applications yet.", key_prefix="submitted")

    with tab_captcha:
        c_col1, c_col2 = st.columns([2, 1])
        captcha_companies = sorted({fix_mojibake(j["company"] or "") for j in captcha_jobs if j["company"]})
        with c_col1:
            selected_company = st.selectbox(
                "Filter by Company",
                ["All Companies"] + captcha_companies,
                key="captcha_company_filter",
            )
        with c_col2:
            st.write("")
            only_intern_captcha = st.checkbox(
                "Internships / New Grad only (Score ≥ 80)",
                value=True,
                key="captcha_intern_only",
            )

        filtered_captcha = sorted(
            [
                j for j in captcha_jobs
                if (selected_company == "All Companies" or fix_mojibake(j["company"] or "") == selected_company)
                and (not only_intern_captcha or (j["score"] or 0) >= 80)
            ],
            key=lambda r: (r["score"] or 0, r["id"]),
            reverse=True,
        )
        st.caption(f"Showing {len(filtered_captcha)} of {len(captcha_jobs)} CAPTCHA-gated jobs. Open the link, attach your PDF, copy the answer, and solve the CAPTCHA.")
        render_job_list(
            filtered_captcha,
            "No CAPTCHA-gated internships match this filter (uncheck the box above to see all roles).",
            key_prefix="captcha",
            allow_actions=True,
        )

    with tab_cold:
        st.caption(
            "24×7 Autonomous Cold Email Engine — discovers public HR/recruiting emails from MNC career pages, ATS job boards, active HN hiring posts (<45d), and job listings in your sector, verifies DNS MX records, drafts tailored emails with Ayush_Saraswat_resume.pdf attached, and sends safely via Gmail (max 2/run, 10/day)."
        )
        ce1, ce2, ce3, ce4 = st.columns(4)
        ce1.metric("HR Emails Found", len(cold_rows))
        ce2.metric("Sent (+ Resume PDF)", cold_sent_count)
        ce3.metric("Queued (24×7 Drip)", cold_queued_count)
        ce4.metric("Failed", sum(1 for r in cold_rows if r["status"] == "FAILED"))

        cold_filter = st.selectbox("Filter Outreach Status", ["All", "SENT", "QUEUED", "FAILED"], key="cold_status_filter")
        filtered_cold = [r for r in cold_rows if cold_filter == "All" or r["status"] == cold_filter]
        if not filtered_cold:
            st.info("No cold outreach contacts in this view yet — the next 10-minute workflow run will populate & start sending automatically.")
        for r in filtered_cold[:100]:
            mnc_badge = " [MNC]" if is_mnc_company(r["company"] or "") else ""
            c_header = f"📧{mnc_badge} {fix_mojibake(r['company'] or '')} ({r['email']}) — {r['status']}"
            with st.expander(c_header):
                st.markdown(f"**HR Email:** `{r['email']}` | **Source:** `{r['source']}` | **Status:** `{r['status']}`")
                if r["role_focus"]:
                    st.markdown(f"**Sector / Role Focus:** {r['role_focus']}")
                if r["source_url"]:
                    st.markdown(f"**Found At:** [Source Link]({r['source_url']})")
                if r["sent_at"]:
                    fu_note = f" | **7-Day Follow-Up Sent:** `{r['followup_sent_at']}`" if ("followup_sent_at" in r.keys() and r["followup_sent_at"]) else ""
                    st.markdown(f"**Sent At (UTC):** `{r['sent_at']}` (with `Ayush_Saraswat_resume.pdf` attached){fu_note}")
                if r["error_msg"]:
                    st.warning(f"Error: {r['error_msg']}")
                if r["subject"]:
                    st.markdown(f"**Subject:** `{r['subject']}`")
                if r["body"]:
                    st.code(r["body"], language=None)

    with tab_kb:
        st.caption(
            "Knowledge-Based Agent Memory & Reasoning — learns company ATS behavior, CAPTCHA walls, bounces, and Gmail replies automatically to guide routing and outreach decisions."
        )
        k1, k2, k3, k4 = st.columns(4)
        k1.metric("Companies Profiled", len(kb_companies))
        k2.metric("Stored Knowledge Facts", kb_facts_count)
        k3.metric("Logged Decisions", len(kb_decisions))
        k4.metric("Human Replies Learned", sum(1 for c in kb_companies if (c["hr_human_reply_count"] or 0) > 0))

        kb_strategies = sorted({c["strategy"] for c in kb_companies if c["strategy"]})
        sel_strat = st.selectbox("Filter Company Strategy", ["All Strategies"] + kb_strategies, key="kb_strat_filter")
        filtered_kb = [c for c in kb_companies if sel_strat == "All Strategies" or c["strategy"] == sel_strat]

        st.subheader("Stored Company Beliefs")
        if not filtered_kb:
            st.info("Knowledge Base will populate on the next workflow run.")
        for c in filtered_kb[:60]:
            label = f"{c['company_name']} — {c['strategy']}  |  ATS: {c['ats_platform']} · Confidence: {int((c['confidence'] or 0) * 100)}%"
            with st.expander(label):
                st.markdown(f"**Belief:** {c['belief_summary']}")
                st.markdown(
                    f"**Jobs:** `{c['total_jobs']}` | **Submitted:** `{c['submitted_count']}` | "
                    f"**CAPTCHA:** `{c['captcha_count']}` | **HR Sent/Bounce/Human:** "
                    f"`{c['hr_sent_count']}` / `{c['hr_bounce_count']}` / `{c['hr_human_reply_count']}`"
                )

        st.subheader("Recent Agent Reasoning & Decisions")
        if not kb_decisions:
            st.info("No reasoning traces logged yet.")
        for d in kb_decisions[:40]:
            with st.expander(f"[{d['decision']}] {d['company'] or d['entity_id']} — Confidence {int((d['confidence'] or 0) * 100)}% ({d['created_at']})"):
                st.markdown(f"**Reasoning:** {d['reasoning']}")
                if d["facts_used"]:
                    st.caption(f"Facts used: {d['facts_used']}")

    with tab_all:
        if counts:
            st.write("Status breakdown:", counts)
        render_job_list(rows, "No jobs found in the database yet.")

except Exception as e:
    st.error(f"Error loading dashboard: {e}")
