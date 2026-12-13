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
             AND COALESCE(attempt, 0) <= 1"""
    )
    if cur.rowcount:
        con.commit()
        print(f"🔁 Re-queued {cur.rowcount} Stripe roles for retry with updated form & OTP solver.")


def auto_approve():
    con = get_db()
    jobs = con.execute("SELECT * FROM applications WHERE status='DRAFTED'").fetchall()
    for job in jobs:
        if (job["score"] or 0) >= 60 and is_relevant_title(job["title"] or ""):
            update_status(con, job["job_id"], "AWAITING_APPROVAL")
            print(f"✅ Auto-approved {job['title']} @ {job['company']}")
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
