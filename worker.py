from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import requests
import answer
import discover
import score
from db import get_db, update_status
from job_utils import (
    FOREIGN_ONSITE_RE,
    INDIA_OR_GLOBAL_LOC_RE,
    analyze_skill_match,
    extract_job_age_days,
    fix_mojibake,
    get_company_classification,
    is_big_mnc,
    is_eligible_location,
    is_job_expired,
    is_relevant_title,
    is_suspicious_or_unpaid,
    load_candidate_profile,
)


def _check_unstop_live(row) -> tuple[str, str]:
    """Return (job_id, rejection_reason) if an Unstop listing is closed, expired, or unpaid."""
    jid = row["job_id"]
    oid = jid.replace("unstop_", "")
    try:
        r = requests.get(
            f"https://unstop.com/api/public/competition/{oid}",
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=6,
        )
        if r.status_code in (404, 410):
            return jid, "Removed dead Unstop listing (HTTP 404)."
        if r.status_code != 200:
            return jid, ""
        comp = (r.json().get("data") or {}).get("competition") or {}
        if (comp.get("status") or "").upper() != "LIVE" or int(comp.get("regn_open") or 0) != 1:
            return jid, f"Closed on Unstop (status={comp.get('status')})."
        end_str = comp.get("end_date") or ""
        if end_str:
            try:
                end_dt = datetime.fromisoformat(str(end_str).replace("Z", "+00:00"))
                if end_dt.tzinfo is None:
                    end_dt = end_dt.replace(tzinfo=timezone.utc)
                if end_dt < datetime.now(timezone.utc):
                    return jid, "Expired deadline on Unstop."
            except ValueError:
                pass
        jd = comp.get("jobDetail") or {}
        if (jd.get("paid_unpaid") or comp.get("paid_unpaid") or "").strip().lower() == "unpaid":
            return jid, "Excluded unpaid Unstop listing."
    except Exception:
        pass
    return jid, ""


def _check_portal_live(row) -> tuple[str, str]:
    """Return (job_id, rejection_reason) if an Internshala or JobSpy link is closed, 404, or unpaid."""
    jid = row["job_id"]
    url = row["url"] or ""
    if not url:
        return jid, "Missing URL."
    try:
        r = requests.get(
            url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
            timeout=6,
            allow_redirects=True,
        )
        if r.status_code in (404, 410):
            return jid, f"Removed dead listing (HTTP {r.status_code})."
        if r.status_code != 200:
            return jid, ""
        text = r.text
        low = text.lower()
        if jid.startswith("internshala_"):
            if (
                "no longer accepting" in low
                or "this internship has been closed" in low
                or (r.url.rstrip("/") != url.rstrip("/") and "/internships/" in r.url)
            ):
                return jid, "Closed on Internshala."
            stip_m = re.search(r'<div[^>]*stipend_container[^>]*>(.*?)</div>\s*</div>', text, re.S) or re.search(
                r'class=["\']stipend["\'][^>]*>(.*?)</span>', text, re.S
            )
            if stip_m and re.search(r"\bunpaid\b", stip_m.group(0), re.I):
                return jid, "Excluded unpaid Internshala listing."
        elif jid.startswith("jobspy_"):
            if (
                "no longer accepting applications" in low
                or "this job has expired" in low
                or is_suspicious_or_unpaid(row["title"] or "", row["company"] or "", low[:6000])
            ):
                return jid, "Expired or unpaid listing."
    except Exception:
        pass
    return jid, ""


def cleanup_ineligible():
    """Reject closed, fake, unpaid, WeWorkRemotely, duplicate, foreign, or Lever listings."""
    con = get_db()
    try:
        _cleanup_ineligible_body(con)
    finally:
        con.close()


def _cleanup_ineligible_body(con):
    overrides_path = Path("data/manual_overrides.json")
    if overrides_path.exists():
        try:
            overrides = json.loads(overrides_path.read_text(encoding="utf-8"))
            if isinstance(overrides, dict):
                for jid, st_val in overrides.items():
                    if st_val in ("SUBMITTED", "REJECTED"):
                        con.execute("UPDATE applications SET status=? WHERE job_id=?", (st_val, jid))
                con.commit()
        except Exception:
            pass
    rows = con.execute(
        """SELECT job_id, company, title, url, description, created_at
           FROM applications
           WHERE status IN ('DISCOVERED', 'ERROR', 'SCORED', 'DRAFTED', 'AWAITING_APPROVAL', 'APPLY_ON_SITE', 'NEEDS_MANUAL_CAPTCHA', 'UNKNOWN', 'UNSUPPORTED_FORM')"""
    ).fetchall()
    removed = 0
    seen_portal_keys = set()
    for r in rows:
        jid = r["job_id"]
        company = r["company"] or ""
        title = r["title"] or ""
        url = r["url"] or ""
        desc = r["description"] or ""
        loc_hint = ""
        if desc.startswith("[Location: ") and "]" in desc:
            loc_hint = desc[len("[Location: "):desc.index("]")]

        reason = ""
        is_exp = False
        if jid.startswith("wwr_") or "weworkremotely.com" in url.lower():
            reason = "Removed WeWorkRemotely listing."
        elif is_job_expired(desc, fallback_ts=r["created_at"], max_age_days=21):
            reason = "Expired (>3 weeks old) or closed position."
            is_exp = True
        elif is_suspicious_or_unpaid(title, company, desc):
            reason = "Excluded unpaid, fee-charging, or known spam listing."
        elif not is_relevant_title(title):
            reason = "Excluded by updated title eligibility rules."
        elif loc_hint and not is_eligible_location(loc_hint, title=title, description=desc):
            reason = f"Excluded by location filter ({loc_hint})."
        elif FOREIGN_ONSITE_RE.search(title) and not INDIA_OR_GLOBAL_LOC_RE.search(title):
            reason = "Excluded US/UK/EU-specific role title."
        elif jid.startswith(("jobspy_", "unstop_", "internshala_", "wellfound_", "foundit_", "cutshort_", "freshersworld_")):
            pkey = (company.strip().lower(), title.strip().lower())
            if pkey in seen_portal_keys:
                reason = "Removed duplicate company/title spam listing."
            else:
                seen_portal_keys.add(pkey)

        if reason:
            con.execute(
                "UPDATE applications SET status=?, score=10, rationale=?, updated_at=CURRENT_TIMESTAMP WHERE job_id=?",
                ("EXPIRED" if is_exp else "REJECTED", reason, jid),
            )
            removed += 1

    # Purge Stripe jobs whose live Greenhouse API location is non-India / non-remote-global.
    try:
        sr = requests.get("https://boards-api.greenhouse.io/v1/boards/stripe/jobs", timeout=8)
        if sr.status_code == 200:
            smap = {str(j["id"]): (j.get("title", ""), (j.get("location") or {}).get("name", "")) for j in sr.json().get("jobs", [])}
            stripe_rows = con.execute(
                "SELECT job_id, title FROM applications WHERE company='Stripe' AND status IN ('AWAITING_APPROVAL', 'UNKNOWN', 'FAILED_SUBMIT', 'FAILED_OTP')"
            ).fetchall()
            for sr_row in stripe_rows:
                sid = sr_row["job_id"].replace("gh_stripe_", "")
                if sid not in smap:
                    con.execute(
                        "UPDATE applications SET status='REJECTED', score=10, rationale='Closed on Stripe Greenhouse board.', updated_at=CURRENT_TIMESTAMP WHERE job_id=?",
                        (sr_row["job_id"],),
                    )
                    removed += 1
                else:
                    api_title, api_loc = smap[sid]
                    if not is_eligible_location(api_loc, title=api_title):
                        con.execute(
                            "UPDATE applications SET status='REJECTED', score=10, rationale=?, updated_at=CURRENT_TIMESTAMP WHERE job_id=?",
                            (f"Excluded non-India Stripe role ({api_loc}).", sr_row["job_id"]),
                        )
                        removed += 1
    except Exception:
        pass

    # Verify live status/stipend on active APPLY_ON_SITE portal links (Unstop, Internshala, JobSpy).
    portal_check_rows = con.execute(
        """SELECT job_id, company, title, url
           FROM applications
           WHERE status='APPLY_ON_SITE'
             AND (job_id LIKE 'unstop_%' OR job_id LIKE 'internshala_%' OR job_id LIKE 'jobspy_%')"""
    ).fetchall()
    unstop_rows = [r for r in portal_check_rows if r["job_id"].startswith("unstop_")]
    other_portal_rows = [r for r in portal_check_rows if not r["job_id"].startswith("unstop_")]
    if unstop_rows:
        with ThreadPoolExecutor(max_workers=12) as ex:
            for jid, rsn in ex.map(_check_unstop_live, unstop_rows):
                if rsn:
                    con.execute(
                        "UPDATE applications SET status='REJECTED', score=10, rationale=?, updated_at=CURRENT_TIMESTAMP WHERE job_id=?",
                        (rsn, jid),
                    )
                    removed += 1
    if other_portal_rows:
        with ThreadPoolExecutor(max_workers=10) as ex:
            for jid, rsn in ex.map(_check_portal_live, other_portal_rows):
                if rsn:
                    con.execute(
                        "UPDATE applications SET status='REJECTED', score=10, rationale=?, updated_at=CURRENT_TIMESTAMP WHERE job_id=?",
                        (rsn, jid),
                    )
                    removed += 1

    if removed:
        con.commit()
        print(f"🧹 Cleaned {removed} closed/unpaid/fake/foreign/duplicate jobs.")

    # Re-queue recoverable non-CAPTCHA Greenhouse/Ashby/SmartRecruiters roles up to attempt 2 instead of prematurely parking in APPLY_ON_SITE
    gh_retry = con.execute(
        """UPDATE applications
           SET status='AWAITING_APPROVAL', updated_at=CURRENT_TIMESTAMP
           WHERE (
               (url LIKE '%boards.greenhouse.io%' OR url LIKE '%job-boards.greenhouse.io%' OR url LIKE '%jobs.ashbyhq.com%' OR url LIKE '%jobs.smartrecruiters.com%')
               AND status IN ('UNSUPPORTED_FORM', 'UNKNOWN')
               AND COALESCE(attempt, 0) < 2
               AND COALESCE(score, 0) >= 75
           )"""
    )
    if gh_retry.rowcount:
        con.commit()
        print(f"🔁 Queued {gh_retry.rowcount} recoverable ATS jobs for upgraded headless auto-apply.")

    # One-time re-score of score=30 non-CAPTCHA target Ashby jobs with expanded stack keywords.
    ashby_rescore = con.execute(
        """UPDATE applications
           SET status='DISCOVERED', score=NULL, updated_at=CURRENT_TIMESTAMP
           WHERE status='REJECTED'
             AND score=30
             AND (
                 url LIKE '%jobs.ashbyhq.com/plane/%'
                 OR url LIKE '%jobs.ashbyhq.com/Railway/%'
                 OR url LIKE '%jobs.ashbyhq.com/notion/%'
                 OR url LIKE '%jobs.ashbyhq.com/cohere/%'
                 OR url LIKE '%jobs.ashbyhq.com/ramp/%'
                 OR url LIKE '%jobs.ashbyhq.com/ElevenLabs/%'
                 OR url LIKE '%jobs.ashbyhq.com/incident/%'
                 OR url LIKE '%jobs.ashbyhq.com/Perplexity/%'
             )"""
    )
    if ashby_rescore.rowcount:
        con.commit()
        print(f"🔄 Queued {ashby_rescore.rowcount} Ashby roles for expanded stack re-scoring.")

    # Re-queue remaining eligible India Stripe jobs once for label-click checkbox & cookie-banner fix.
    cur = con.execute(
        """UPDATE applications
           SET status='AWAITING_APPROVAL', updated_at=CURRENT_TIMESTAMP
           WHERE company='Stripe'
             AND status IN ('UNKNOWN', 'FAILED_OTP', 'FAILED_SUBMIT')
             AND COALESCE(attempt, 0) <= 5"""
    )
    if cur.rowcount:
        con.commit()
        print(f"🔁 Re-queued {cur.rowcount} Stripe roles for updated label/cookie form solver.")

    # Restore verified India/remote Lever boards so they score and route into Apply Yourself for 1-click autofill.
    lev_cur = con.execute(
        """UPDATE applications
           SET status='DISCOVERED', score=NULL, updated_at=CURRENT_TIMESTAMP
           WHERE status='REJECTED'
             AND rationale='Skipped Lever board (gated by hCaptcha).'
             AND (
                 url LIKE '%jobs.lever.co/veeva/%'
                 OR url LIKE '%jobs.lever.co/paytm/%'
                 OR url LIKE '%jobs.lever.co/meesho/%'
                 OR url LIKE '%jobs.lever.co/cred/%'
                 OR url LIKE '%jobs.lever.co/coupa/%'
             )"""
    )
    if lev_cur.rowcount:
        con.commit()
        print(f"🔗 Restored {lev_cur.rowcount} India/remote Lever jobs to score & route into Apply Yourself.")

    # Move manual-portal jobs out of UNSUPPORTED_FORM / AWAITING_APPROVAL into APPLY_ON_SITE for easy manual applying.
    portal_rows = con.execute(
        "SELECT job_id, url FROM applications WHERE status IN ('AWAITING_APPROVAL', 'UNSUPPORTED_FORM')"
    ).fetchall()
    moved = 0
    for pr in portal_rows:
        if _is_manual_portal(pr["url"] or ""):
            con.execute(
                "UPDATE applications SET status='APPLY_ON_SITE', updated_at=CURRENT_TIMESTAMP WHERE job_id=?",
                (pr["job_id"],),
            )
            moved += 1
    if moved:
        con.commit()
        print(f"🔗 Moved {moved} portal jobs to APPLY_ON_SITE tab.")

    # Move remaining AWAITING_APPROVAL rows at CAPTCHA-blocked companies into NEEDS_MANUAL_CAPTCHA
    # so Auto-Apply Queue only counts actually auto-applicable jobs.
    captcha_companies = _get_captcha_companies(con)
    if captcha_companies:
        awaiting = con.execute("SELECT job_id, company FROM applications WHERE status='AWAITING_APPROVAL'").fetchall()
        moved_captcha = 0
        for ar in awaiting:
            if (ar["company"] or "").strip().lower() in captcha_companies:
                con.execute(
                    "UPDATE applications SET status='NEEDS_MANUAL_CAPTCHA', rationale='Skipped auto-submit (CAPTCHA-gated company); open URL to submit manually.', updated_at=CURRENT_TIMESTAMP WHERE job_id=?",
                    (ar["job_id"],),
                )
                moved_captcha += 1
        if moved_captcha:
            con.commit()
            print(f"🛑 Moved {moved_captcha} CAPTCHA-company rows to NEEDS_MANUAL_CAPTCHA.")


MANUAL_PORTAL_HOSTS = (
    "internshala.com",
    "unstop.com",
    "wellfound.com",
    "foundit.in",
    "monsterindia.com",
    "cutshort.io",
    "freshersworld.com",
    "glassdoor.",
    "linkedin.com",
    "indeed.com",
    "amazon.jobs",
    "myworkdayjobs.com",
    "careers.oracle.com",
    "oraclecloud.com",
    "icims.com",
    "atlassian.com",
    "jobs.lever.co",
)


def _is_manual_portal(url: str) -> bool:
    lower = (url or "").lower()
    return any(host in lower for host in MANUAL_PORTAL_HOSTS)


def _get_captcha_companies(con) -> set[str]:
    return {
        r[0].strip().lower()
        for r in con.execute(
            "SELECT company FROM applications WHERE status='NEEDS_MANUAL_CAPTCHA' GROUP BY company HAVING COUNT(*) >= 2"
        ).fetchall()
        if r[0]
    }


def auto_approve():
    con = get_db()
    try:
        import knowledge

        captcha_companies = _get_captcha_companies(con)
        jobs = con.execute("SELECT * FROM applications WHERE status='DRAFTED'").fetchall()
        for job in jobs:
            if (job["score"] or 0) >= 60 and is_relevant_title(job["title"] or ""):
                plan = knowledge.decide_job_action(con, job, captcha_companies)
                update_status(con, job["job_id"], plan["status"])
                knowledge.log_decision(
                    con,
                    "job",
                    job["job_id"],
                    job["company"] or "",
                    plan["decision"],
                    plan["priority"],
                    plan["confidence"],
                    plan["reasoning"],
                    plan["facts"],
                )
                print(f"✅ Approved ({plan['status']} | {plan['decision']}) {job['title']} @ {job['company']}")
            else:
                update_status(
                    con,
                    job["job_id"],
                    "REJECTED",
                    rationale=job["rationale"] or "Did not meet auto-approval criteria.",
                )
    finally:
        con.close()


def run_application_engine():
    con = get_db()
    try:
        pending_count = con.execute(
            "SELECT COUNT(*) FROM applications WHERE status='AWAITING_APPROVAL'"
        ).fetchone()[0]
    finally:
        con.close()
    if pending_count:
        print(f"\n🚀 Processing up to 25 of {pending_count} AWAITING_APPROVAL jobs...")
        try:
            subprocess.run(["python3", "submit_universal.py"], timeout=1100)
        except Exception as e:
            print(f"Subprocess error: {e}")


_ALLOWED_OVERRIDE_STATUSES = {
    "SUBMITTED",
    "REJECTED",
    "NEEDS_MANUAL_CAPTCHA",
    "UNSUPPORTED_FORM",
    "NEEDS_MANUAL_ACTION",
    "APPLY_ON_SITE",
}
_POST_SUBMIT_STAGES = {"SUBMITTED", "ACKNOWLEDGED", "ASSESSMENT", "INTERVIEW", "OFFER"}
_ADVANCED_RECRUITER_STAGES = {"ACKNOWLEDGED", "ASSESSMENT", "INTERVIEW", "OFFER"}


def _parse_iso_ts(val: str) -> datetime | None:
    s = (val or "").strip()
    if not s:
        return None
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def _normalize_override_entry(raw_val) -> dict | None:
    if isinstance(raw_val, str):
        st = raw_val.strip().upper()
        if st not in _ALLOWED_OVERRIDE_STATUSES:
            return None
        return {"status": st, "updated_at": "", "note": "", "source": "sync", "unsupported_fields": [], "form_report": None}
    if isinstance(raw_val, dict):
        st = str(raw_val.get("status") or "").strip().upper()
        if st not in _ALLOWED_OVERRIDE_STATUSES:
            return None
        fields = raw_val.get("unsupported_fields")
        form_rep = raw_val.get("form_report") if isinstance(raw_val.get("form_report"), dict) else None
        return {
            "status": st,
            "updated_at": str(raw_val.get("updated_at") or "").strip(),
            "note": str(raw_val.get("note") or "").strip(),
            "source": str(raw_val.get("source") or "extension").strip()[:40],
            "unsupported_fields": [str(f)[:80] for f in fields[:15]] if isinstance(fields, list) else [],
            "form_report": form_rep,
        }
    return None


def _merge_override_maps(*maps: dict) -> dict:
    merged: dict[str, dict | str] = {}
    for m in maps:
        if not isinstance(m, dict):
            continue
        for jid, raw_val in m.items():
            parsed = _normalize_override_entry(raw_val)
            if not parsed:
                continue
            existing = _normalize_override_entry(merged.get(jid))
            if not existing:
                merged[jid] = raw_val
                continue
            t_new = _parse_iso_ts(parsed["updated_at"])
            t_old = _parse_iso_ts(existing["updated_at"])
            if t_new and t_old:
                if t_new >= t_old:
                    merged[jid] = raw_val
            elif t_new and not t_old:
                merged[jid] = raw_val
            elif not t_new and t_old:
                continue
            else:
                merged[jid] = raw_val
    return merged


def sync_manual_overrides():
    """Merge local and GitHub data/manual_overrides.json into applications.db with conflict protection."""
    local_data = {}
    remote_data = {}
    local_path = Path("data/manual_overrides.json")
    try:
        if local_path.exists():
            data = json.loads(local_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                local_data = data
    except Exception:
        pass
    for ov_url in (
        "https://raw.githubusercontent.com/ayush5002466/job-agent/main/data/manual_overrides.json",
        "https://cdn.jsdelivr.net/gh/ayush5002466/job-agent@main/data/manual_overrides.json",
    ):
        try:
            resp = requests.get(ov_url, timeout=8)
            if resp.status_code == 200:
                remote = resp.json()
                if isinstance(remote, dict):
                    remote_data = remote
                    break
        except Exception:
            continue
    overrides = _merge_override_maps(local_data, remote_data)
    if not overrides:
        return
    con = get_db()
    try:
        return _sync_manual_overrides_body(con, overrides)
    finally:
        con.close()


def _sync_manual_overrides_body(con, overrides: dict):
    applied = 0
    for jid, raw_val in overrides.items():
        entry = _normalize_override_entry(raw_val)
        if not entry:
            continue
        st_val = entry["status"]
        row = con.execute(
            "SELECT status, updated_at, rationale FROM applications WHERE job_id=?",
            (jid,),
        ).fetchone()
        if not row or row["status"] == st_val:
            continue

        db_status = row["status"] or ""
        in_ts = _parse_iso_ts(entry["updated_at"])
        db_ts = _parse_iso_ts(row["updated_at"] or "")

        # Protect newer recruiter progression / submitted confirmation from stale overrides
        if db_status in _ADVANCED_RECRUITER_STAGES:
            if not (in_ts and db_ts and in_ts > db_ts):
                continue
        if db_status == "SUBMITTED" and st_val in ("APPLY_ON_SITE", "NEEDS_MANUAL_CAPTCHA", "UNSUPPORTED_FORM", "NEEDS_MANUAL_ACTION"):
            if not (in_ts and db_ts and in_ts > db_ts):
                continue
        if in_ts and db_ts and in_ts < db_ts and db_status in _POST_SUBMIT_STAGES:
            continue

        note_parts = []
        if entry["note"]:
            note_parts.append(entry["note"][:200])
        if entry["unsupported_fields"]:
            note_parts.append("Unsupported fields: " + ", ".join(entry["unsupported_fields"][:6]))
        note_text = " | ".join(note_parts)

        fields = {"event_note": note_text or f"Synced override -> {st_val}", "event_source": entry["source"] or "extension"}
        if note_text:
            fields["rationale"] = note_text[:300]
        if entry.get("form_report"):
            fields["form_report"] = json.dumps(entry["form_report"], ensure_ascii=False)[:4000]
        update_status(con, jid, st_val, **fields)
        applied += 1
    if applied:
        print(f"🔁 Synced {applied} cross-device manual status updates into DB.")


def sync_answer_memory():
    """Merge local and GitHub data/answer_memory.json into DB (keeping legal declarations company-scoped)."""
    items = []
    local_path = Path("data/answer_memory.json")
    for src_loader in (
        lambda: json.loads(local_path.read_text(encoding="utf-8")) if local_path.exists() else [],
        lambda: requests.get("https://raw.githubusercontent.com/ayush5002466/job-agent/main/data/answer_memory.json", timeout=8).json(),
        lambda: requests.get("https://cdn.jsdelivr.net/gh/ayush5002466/job-agent@main/data/answer_memory.json", timeout=8).json(),
    ):
        try:
            data = src_loader()
            if isinstance(data, list):
                items.extend(x for x in data if isinstance(x, dict))
        except Exception:
            pass
    if not items:
        return 0
    con = get_db()
    try:
        upserted = 0
        now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        for it in items:
            akey = str(it.get("answer_key") or "").strip()[:120]
            nq = str(it.get("normalized_question") or "").strip()[:300]
            ans = str(it.get("answer_value") or "").strip()[:1500]
            if not akey or not nq or not ans or not it.get("confirmed", True):
                continue
            cat = str(it.get("category") or "UNKNOWN").upper()[:40]
            scope = "company_specific" if cat in ("E_LEGAL_DECLARATIONS", "LEGAL_DECLARATION") else str(it.get("scope") or "universal")[:30]
            upd_ts = str(it.get("updated_at") or now_str)[:40]
            con.execute(
                """INSERT INTO answer_memory (answer_key, normalized_question, canonical_field, answer_value, category, scope, company, ats_platform, confirmed, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                   ON CONFLICT(answer_key) DO UPDATE SET
                     answer_value=excluded.answer_value,
                     canonical_field=excluded.canonical_field,
                     category=excluded.category,
                     scope=excluded.scope,
                     updated_at=excluded.updated_at""",
                (
                    akey,
                    nq,
                    str(it.get("canonical_field") or "")[:60],
                    ans,
                    cat,
                    scope,
                    str(it.get("company") or "")[:80],
                    str(it.get("ats_platform") or "")[:50],
                    upd_ts,
                ),
            )
            upserted += 1
        con.commit()
        return upserted
    finally:
        con.close()


def rescue_stranded_jobs():
    """Recover stale IN_PROGRESS jobs (>45m crash recovery) and move UNSUPPORTED_FORM/UNKNOWN/FAILED into APPLY_ON_SITE."""
    con = get_db()
    try:
        _rescue_stranded_jobs_body(con)
    finally:
        con.close()


def _rescue_stranded_jobs_body(con):
    stale = con.execute(
        """UPDATE applications
           SET status='AWAITING_APPROVAL', updated_at=CURRENT_TIMESTAMP
           WHERE status='IN_PROGRESS' AND updated_at < datetime('now', '-45 minutes')"""
    )
    if stale.rowcount:
        con.commit()
        print(f"🔄 Recovered {stale.rowcount} crashed IN_PROGRESS jobs back to AWAITING_APPROVAL.")

    rows = con.execute(
        "SELECT * FROM applications WHERE status IN ('UNSUPPORTED_FORM', 'UNKNOWN', 'FAILED_SUBMIT', 'FAILED_OTP') AND score >= 60"
    ).fetchall()
    rescued = 0
    retried = 0
    for r in rows:
        title = r["title"] or ""
        company = (r["company"] or "").strip()
        rationale = r["rationale"] or ""
        if not is_relevant_title(title):
            continue
        elif (
            r["status"] in ("UNKNOWN", "FAILED_SUBMIT")
            and any(h in (r["url"] or "").lower() for h in ("boards.greenhouse.io", "job-boards.greenhouse.io", "jobs.ashbyhq.com", "jobs.smartrecruiters.com"))
            and (r["attempt"] or 0) < 2
        ):
            update_status(con, r["job_id"], "AWAITING_APPROVAL")
            retried += 1
        else:
            note = f"{rationale} | Moved to Apply Yourself for 1-click extension autofill." if r["status"].startswith("FAILED") and rationale else rationale
            update_status(con, r["job_id"], "APPLY_ON_SITE", rationale=note or None)
            rescued += 1
    if rescued or retried:
        print(f"🛟 Rescued {rescued} stranded jobs to APPLY_ON_SITE and queued {retried} for retry.")


def export_extension_jobs():
    """Export enriched connected JSON index, 11-state email health, and global dedup registry for Chrome/Edge extension."""
    con = get_db()
    try:
        _export_extension_jobs_body(con)
    finally:
        con.close()


def _export_extension_jobs_body(con):
    import email_delivery
    rows = con.execute(
        "SELECT job_id, company, title, url, description, score, status, draft_answers, created_at, updated_at, published_at, rationale FROM applications"
    ).fetchall()
    kb_map = {}
    try:
        for kr in con.execute("SELECT company_name, strategy FROM company_knowledge").fetchall():
            if kr["company_name"]:
                kb_map[re.sub(r"[^a-z0-9]+", " ", fix_mojibake(kr["company_name"]).lower()).strip()] = kr["strategy"]
    except Exception:
        pass

    outreach_map: dict[str, dict] = {}
    outreach_emails: dict[str, dict] = {}
    active_domains: set[str] = set()
    delivery_counts = {st: 0 for st in email_delivery.DELIVERY_STATUSES}
    total_outreach = 0

    try:
        cold_rows = con.execute(
            """SELECT company, email, domain, status, delivery_status, retry_count, next_retry_at, gmail_retry_until, error_msg
               FROM cold_emails
               ORDER BY CASE delivery_status
                          WHEN 'DELIVERED' THEN 0
                          WHEN 'SENT_TO_GMAIL' THEN 1
                          WHEN 'DELIVERY_PENDING' THEN 2
                          WHEN 'QUEUED' THEN 3
                          ELSE 4
                        END, id DESC"""
        ).fetchall()
        for cr in cold_rows:
            total_outreach += 1
            em = (cr["email"] or "").strip().lower()
            dom = (cr["domain"] or (em.split("@", 1)[1] if "@" in em else "")).strip().lower()
            raw_ds = (cr["delivery_status"] or "").strip().upper()
            if raw_ds not in delivery_counts:
                if (cr["status"] or "") == "SENT":
                    raw_ds = "SENT_TO_GMAIL"
                elif (cr["status"] or "") == "QUEUED":
                    raw_ds = "QUEUED"
                else:
                    raw_ds = "UNKNOWN"
            delivery_counts[raw_ds] = delivery_counts.get(raw_ds, 0) + 1

            info = {
                "status": cr["status"] or "UNKNOWN",
                "delivery_status": raw_ds,
                "company": fix_mojibake(cr["company"] or ""),
                "retry_count": int(cr["retry_count"] or 0),
                "next_retry_at": cr["next_retry_at"] or "",
                "gmail_retry_until": cr["gmail_retry_until"] or "",
                "error": (cr["error_msg"] or "")[:140],
            }
            if em and em not in outreach_emails:
                outreach_emails[em] = info
            if dom and (
                cr["status"] in ("QUEUED", "SENT", "REPLIED")
                or raw_ds in ("QUEUED", "SENT_TO_GMAIL", "DELIVERY_PENDING", "TEMPORARY_DELIVERY_FAILURE", "DELIVERED", "RATE_LIMITED")
            ):
                active_domains.add(dom)
            ck = re.sub(r"[^a-z0-9]+", " ", fix_mojibake(cr["company"] or "").lower()).strip()
            if ck and ck not in outreach_map:
                outreach_map[ck] = {"email": em, **info}
    except Exception:
        pass

    optouts: list[str] = []
    try:
        optouts = [
            (r["pattern"] or "").strip().lower()
            for r in con.execute("SELECT pattern FROM email_optouts").fetchall()
            if r["pattern"]
        ]
    except Exception:
        pass

    sender_status = "HEALTHY"
    sender_detail = ""
    sender_last_sync = ""
    try:
        srow = con.execute(
            "SELECT status, last_error, updated_at FROM sender_account_health ORDER BY updated_at DESC LIMIT 1"
        ).fetchone()
        if srow:
            sender_status = srow["status"] or "HEALTHY"
            sender_detail = (srow["last_error"] or "")[:160]
            sender_last_sync = srow["updated_at"] or ""
    except Exception:
        pass

    last_run_status = "UNKNOWN"
    last_run_at = ""
    try:
        rrow = con.execute(
            "SELECT status, COALESCE(finished_at, CAST(started_at AS TEXT)) AS run_ts FROM agent_runs ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if rrow:
            last_run_status = rrow["status"] or "UNKNOWN"
            last_run_at = rrow["run_ts"] or ""
    except Exception:
        pass

    import knowledge as _kb_mod
    recruiter_by_comp: dict[str, dict] = {}
    recent_human: list[dict] = []
    recent_automated: list[dict] = []
    human_actionable_count = 0
    automated_count = 0
    try:
        gr_rows = con.execute(
            "SELECT company, sender, subject, category, is_human_actionable, is_automated, created_at FROM gmail_responses ORDER BY id DESC LIMIT 60"
        ).fetchall()
        for gr in gr_rows:
            cat = (gr["category"] or "UNKNOWN").upper()
            is_hum = bool(gr["is_human_actionable"]) or (cat in _kb_mod.ACTIONABLE_HUMAN_CATEGORIES)
            item = {
                "company": fix_mojibake(gr["company"] or ""),
                "sender": gr["sender"] or "",
                "subject": gr["subject"] or "",
                "category": cat,
                "is_human_actionable": is_hum,
                "created_at": gr["created_at"] or "",
            }
            if is_hum:
                human_actionable_count += 1
                if len(recent_human) < 10:
                    recent_human.append(item)
            else:
                automated_count += 1
                if len(recent_automated) < 10:
                    recent_automated.append(item)
            ck = re.sub(r"[^a-z0-9]+", " ", fix_mojibake(gr["company"] or "").lower()).strip()
            if ck and (ck not in recruiter_by_comp or (is_hum and not recruiter_by_comp[ck]["is_human_actionable"])):
                recruiter_by_comp[ck] = {"category": cat, "is_human_actionable": is_hum}
    except Exception:
        pass

    recruiter_intel = {
        "human_actionable_count": human_actionable_count,
        "automated_count": automated_count,
        "recent_human": recent_human,
        "recent_automated": recent_automated,
    }

    email_health = {
        **delivery_counts,
        "total_outreach": total_outreach,
        "accepted_by_gmail": delivery_counts["SENT_TO_GMAIL"] + delivery_counts["DELIVERY_PENDING"] + delivery_counts["DELIVERED"],
        "confirmed_delivered": delivery_counts["DELIVERED"],
        "pending_or_retry": (
            delivery_counts["QUEUED"]
            + delivery_counts["DELIVERY_PENDING"]
            + delivery_counts["TEMPORARY_DELIVERY_FAILURE"]
            + delivery_counts["SMTP_CONNECTION_REFUSED"]
            + delivery_counts["SMTP_TIMEOUT"]
            + delivery_counts["RATE_LIMITED"]
        ),
        "bounced_or_invalid": delivery_counts["PERMANENT_BOUNCE"] + delivery_counts["INVALID_ADDRESS"],
        "sender_status": sender_status,
        "sender_detail": sender_detail,
        "sender_last_sync": sender_last_sync,
    }

    counts = {
        "apply_yourself": sum(1 for r in rows if r["status"] == "APPLY_ON_SITE"),
        "auto_queue": sum(1 for r in rows if r["status"] in ("DRAFTED", "AWAITING_APPROVAL")),
        "needs_captcha": sum(1 for r in rows if r["status"] == "NEEDS_MANUAL_CAPTCHA"),
        "unsupported_form": sum(1 for r in rows if r["status"] in ("UNSUPPORTED_FORM", "NEEDS_MANUAL_ACTION")),
        "submitted": sum(1 for r in rows if r["status"] == "SUBMITTED"),
        "acknowledged": sum(1 for r in rows if r["status"] == "ACKNOWLEDGED"),
        "assessment": sum(1 for r in rows if r["status"] == "ASSESSMENT"),
        "interview": sum(1 for r in rows if r["status"] == "INTERVIEW"),
        "offer": sum(1 for r in rows if r["status"] == "OFFER"),
        "total": len(rows),
    }
    active = [
        r
        for r in rows
        if r["status"]
        in ("APPLY_ON_SITE", "AWAITING_APPROVAL", "DRAFTED", "NEEDS_MANUAL_CAPTCHA", "UNSUPPORTED_FORM", "NEEDS_MANUAL_ACTION")
    ]

    def _ext_sort(r):
        pub_ts = r["published_at"] if "published_at" in r.keys() else None
        age = extract_job_age_days(r["description"] or "", fallback_ts=pub_ts)
        is_24h = 1 if (age is not None and age <= 1) else 0
        cls = get_company_classification(r["company"] or "", url=r["url"] or "")
        import mnc_master
        return (is_24h, mnc_master.priority_rank(cls["priority_tier"]), r["score"] or 0)

    active.sort(key=_ext_sort, reverse=True)
    jobs_out = []
    for r in active[:500]:
        cover = ""
        try:
            ans = json.loads(r["draft_answers"] or "[]")
            if ans and isinstance(ans, list):
                cover = (ans[0].get("answer") or "")[:2000]
        except Exception:
            pass
        comp = r["company"] or ""
        cls = get_company_classification(comp, url=r["url"] or "")
        ck = re.sub(r"[^a-z0-9]+", " ", fix_mojibake(comp).lower()).strip()
        pub_ts = r["published_at"] if "published_at" in r.keys() else None
        age = extract_job_age_days(r["description"] or "", fallback_ts=pub_ts)
        fresh_lbl = "First 24h" if (age is not None and age <= 1) else ("Fresh <=3d" if (age is not None and age <= 3) else "Open")
        matched, _ = analyze_skill_match(r["title"] or "", r["description"] or "")
        out_info = outreach_map.get(ck) or {}
        rec_info = recruiter_by_comp.get(ck) or {}
        jobs_out.append({
            "job_id": r["job_id"],
            "company": comp,
            "title": r["title"],
            "url": r["url"],
            "score": r["score"] or 0,
            "status": r["status"],
            "updated_at": r["updated_at"] or "",
            "freshness": fresh_lbl,
            "is_mnc": bool(cls["is_mnc"]),
            "priority_tier": cls["priority_tier"],
            "company_category": cls["category"],
            "published_at": pub_ts or "",
            "strategy": kb_map.get(ck, "EXPLORE"),
            "matched_skills": matched[:4],
            "outreach_status": out_info.get("status", "NONE"),
            "delivery_status": out_info.get("delivery_status", "NONE"),
            "retry_count": out_info.get("retry_count", 0),
            "next_retry_at": out_info.get("next_retry_at", ""),
            "gmail_retry_until": out_info.get("gmail_retry_until", ""),
            "outreach_error": out_info.get("error", ""),
            "hr_email": out_info.get("email", ""),
            "recruiter_category": rec_info.get("category", ""),
            "recruiter_is_human": bool(rec_info.get("is_human_actionable", False)),
            "cover_letter": cover,
        })
    out_path = Path("data/extension_jobs.json")
    out_path.parent.mkdir(exist_ok=True)
    submitted_urls = [
        (r["url"] or "").split("#")[0].rstrip("/").lower()
        for r in rows
        if r["status"] in ("SUBMITTED", "ACKNOWLEDGED", "ASSESSMENT", "INTERVIEW", "OFFER") and r["url"]
    ]
    verified_answers = []
    try:
        ans_rows = con.execute(
            """SELECT answer_key, normalized_question, canonical_field, answer_value, category, scope, company, ats_platform, updated_at
               FROM answer_memory WHERE confirmed=1 ORDER BY updated_at DESC LIMIT 200"""
        ).fetchall()
        verified_answers = [dict(ar) for ar in ans_rows]
    except Exception:
        pass

    payload = {
        "counts": counts,
        "jobs": jobs_out,
        "submitted_urls": submitted_urls[:1000],
        "candidate_profile": load_candidate_profile(),
        "verified_answers": verified_answers,
        "email_health": email_health,
        "recruiter_intel": recruiter_intel,
        "outreach_registry": {
            "emails": outreach_emails,
            "active_domains": sorted(active_domains),
            "optouts": optouts,
        },
        "backend_meta": {
            "exported_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "last_run_status": last_run_status,
            "last_run_at": last_run_at,
            "next_run_interval_min": 15,
        },
    }
    out_path.write_text(json.dumps(payload, ensure_ascii=False, default=str), encoding="utf-8")


if __name__ == "__main__":
    print("🔄 Starting autonomous CareerOS cycle...")
    run_con = get_db()
    run_cur = run_con.execute("INSERT INTO agent_runs (status) VALUES ('RUNNING')")
    run_id = run_cur.lastrowid
    run_con.commit()
    errors: list[str] = []
    submitted_before = run_con.execute("SELECT COUNT(*) FROM applications WHERE status IN ('SUBMITTED','ACKNOWLEDGED','ASSESSMENT','INTERVIEW','OFFER')").fetchone()[0]
    sent_before = run_con.execute("SELECT COUNT(*) FROM cold_emails WHERE status='SENT'").fetchone()[0]
    replies_learned = 0

    def _safe_step(label, fn):
        try:
            res = fn()
            run_con.commit()
            return res
        except Exception as exc:
            try:
                run_con.rollback()
            except Exception:
                pass
            msg = f"{label}: {str(exc)[:120]}"
            errors.append(msg)
            print(f"⚠️ {msg}")
            return None

    _safe_step("discover", discover.discover)
    _safe_step("cleanup", cleanup_ineligible)
    _safe_step("sync_overrides", sync_manual_overrides)
    _safe_step("sync_answer_memory", sync_answer_memory)

    def _kb_step():
        global replies_learned
        import knowledge
        stats = knowledge.learn_from_gmail_inbox(run_con)
        run_con.commit()
        replies_learned = int(stats.get("human_replies", 0) + stats.get("interviews", 0) + stats.get("assessments", 0))
        learned = knowledge.sync_knowledge_base(con=run_con, poll_gmail=False)
        print(f"🧠 Synced Knowledge Base ({learned} companies profiled; Gmail replies={replies_learned}).")

    _safe_step("knowledge_pre", _kb_step)
    _safe_step("score", score.score_pending)
    _safe_step("answer", answer.draft_for_scored)
    _safe_step("auto_approve", auto_approve)
    _safe_step("rescue_pre", rescue_stranded_jobs)
    _safe_step("submit_engine", run_application_engine)
    _safe_step("sync_post", sync_manual_overrides)
    _safe_step("rescue_post", rescue_stranded_jobs)
    _safe_step("export_ext", export_extension_jobs)

    def _notify_step():
        import notify
        notify.notify_fresh_matches()
        notify.notify_recruiter_responses(run_con)
        run_con.commit()

    _safe_step("notify", _notify_step)

    def _outreach_step():
        import cold_outreach
        cold_outreach.run_cold_outreach()

    _safe_step("cold_outreach", _outreach_step)

    def _kb_post():
        import knowledge
        knowledge.sync_knowledge_base(con=run_con, poll_gmail=False)
        knowledge.generate_strategic_brief(con=run_con)

    _safe_step("knowledge_post", _kb_post)

    # Record final telemetry into agent_runs
    submitted_after = run_con.execute("SELECT COUNT(*) FROM applications WHERE status IN ('SUBMITTED','ACKNOWLEDGED','ASSESSMENT','INTERVIEW','OFFER')").fetchone()[0]
    sent_after = run_con.execute("SELECT COUNT(*) FROM cold_emails WHERE status='SENT'").fetchone()[0]
    new_24h = run_con.execute("SELECT COUNT(*) FROM applications WHERE created_at >= datetime('now', '-24 hours')").fetchone()[0]
    new_total = run_con.execute("SELECT COALESCE(SUM(new_jobs), 0) FROM integration_health").fetchone()[0]
    run_status = "PARTIAL" if errors else "SUCCESS"
    run_con.execute(
        """UPDATE agent_runs
           SET finished_at=CURRENT_TIMESTAMP,
               status=?,
               new_jobs=?,
               first_24h_jobs=?,
               submitted_count=?,
               emails_sent=?,
               replies_learned=?,
               error_summary=?
           WHERE id=?""",
        (run_status, int(new_total), int(new_24h), max(0, submitted_after - submitted_before), max(0, sent_after - sent_before), replies_learned, "; ".join(errors)[:400], run_id),
    )
    run_con.commit()
    run_con.close()
    try:
        import db as _db_mod
        if not _db_mod.using_postgres():
            _db_mod.checkpoint_and_sanitize_sqlite()
    except Exception as _san_exc:
        print(f"⚠️ SQLite checkpoint warning: {_san_exc}")
    print(f"🏁 Done ({run_status}).")
