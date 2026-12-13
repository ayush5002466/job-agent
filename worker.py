import subprocess
import answer
import discover
import score
from db import get_db, update_status
from job_utils import FOREIGN_ONSITE_RE, INDIA_OR_GLOBAL_LOC_RE, is_eligible_location, is_relevant_title


def cleanup_ineligible():
    """Reject existing queue items that are US/UK/EU-only, non-tech, or CAPTCHA-only Lever links."""
    con = get_db()
    rows = con.execute(
        "SELECT job_id, title, url, description FROM applications WHERE status IN ('DISCOVERED', 'ERROR', 'SCORED', 'AWAITING_APPROVAL')"
    ).fetchall()
    removed = 0
    for r in rows:
        title = r["title"] or ""
        url = r["url"] or ""
        desc = r["description"] or ""
        loc_hint = ""
        if desc.startswith("[Location: ") and "]" in desc:
            loc_hint = desc[len("[Location: "):desc.index("]")]

        reason = ""
        if "jobs.lever.co" in url.lower():
            reason = "Skipped Lever board (gated by hCaptcha)."
        elif not is_relevant_title(title):
            reason = "Excluded by updated title eligibility rules."
        elif loc_hint and not is_eligible_location(loc_hint, title=title):
            reason = f"Excluded by location filter ({loc_hint})."
        elif FOREIGN_ONSITE_RE.search(title) and not INDIA_OR_GLOBAL_LOC_RE.search(title):
            reason = "Excluded US/UK/EU-specific role title."

        if reason:
            con.execute(
                "UPDATE applications SET status='REJECTED', score=10, rationale=?, updated_at=CURRENT_TIMESTAMP WHERE job_id=?",
                (reason, r["job_id"]),
            )
            removed += 1
    if removed:
        con.commit()
        print(f"🧹 Cleaned {removed} ineligible/CAPTCHA/non-India jobs from queue.")

    # Re-queue first-attempt Stripe failures once after form & OTP fixes.
    cur = con.execute(
        """UPDATE applications
           SET status='AWAITING_APPROVAL', updated_at=CURRENT_TIMESTAMP
           WHERE company='Stripe'
             AND status IN ('UNKNOWN', 'FAILED_OTP')
             AND COALESCE(attempt, 0) <= 2"""
    )
    if cur.rowcount:
        con.commit()
        print(f"🔁 Re-queued {cur.rowcount} Stripe roles for retry with updated form & OTP solver.")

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
    captcha_companies = {
        r[0].strip().lower()
        for r in con.execute(
            "SELECT company FROM applications WHERE status='NEEDS_MANUAL_CAPTCHA' GROUP BY company HAVING COUNT(*) >= 2"
        ).fetchall()
        if r[0]
    }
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
    "linkedin.com",
    "indeed.com",
    "weworkremotely.com",
    "jobicy.com",
    "remotive.com",
    "arbeitnow.com",
    "himalayas.app",
    "smartrecruiters.com",
)


def _is_manual_portal(url: str) -> bool:
    lower = (url or "").lower()
    return any(host in lower for host in MANUAL_PORTAL_HOSTS)


def auto_approve():
    con = get_db()
    jobs = con.execute("SELECT * FROM applications WHERE status='DRAFTED'").fetchall()
    for job in jobs:
        if (job["score"] or 0) >= 60 and is_relevant_title(job["title"] or ""):
            target_status = "APPLY_ON_SITE" if _is_manual_portal(job["url"] or "") else "AWAITING_APPROVAL"
            update_status(con, job["job_id"], target_status)
            print(f"✅ Approved ({target_status}) {job['title']} @ {job['company']}")
        else:
            update_status(
                con,
                job["job_id"],
                "REJECTED",
                rationale=job["rationale"] or "Did not meet auto-approval criteria.",
            )


def run_application_engine():
    con = get_db()
    pending_count = con.execute(
        "SELECT COUNT(*) FROM applications WHERE status='AWAITING_APPROVAL'"
    ).fetchone()[0]
    if pending_count:
        print(f"\n🚀 Processing up to 15 of {pending_count} AWAITING_APPROVAL jobs...")
        try:
            subprocess.run(["python3", "submit_universal.py"], timeout=1100)
        except Exception as e:
            print(f"Subprocess error: {e}")


if __name__ == "__main__":
    print("🔄 Starting cycle...")
    discover.discover()
    cleanup_ineligible()
    score.score_pending()
    answer.draft_for_scored()
    auto_approve()
    run_application_engine()
    print("🏁 Done.")
