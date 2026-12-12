import subprocess
import answer
import discover
import score
from db import get_db, update_status
from job_utils import is_relevant_title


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
    pending = con.execute(
        """SELECT company, title FROM applications
           WHERE status='AWAITING_APPROVAL'
           ORDER BY CASE WHEN url LIKE '%greenhouse.io%' THEN 0 ELSE 1 END, attempt ASC, score DESC, id ASC
           LIMIT 1"""
    ).fetchone()
    if pending:
        print(f"\n🚀 Applying to {pending['title']} @ {pending['company']}...")
        try:
            subprocess.run(["python3", "submit_universal.py"], timeout=240)
        except Exception as e:
            print(f"Subprocess error: {e}")


if __name__ == "__main__":
    print("🔄 Starting cycle...")
    discover.discover()
    score.score_pending()
    answer.draft_for_scored()
    auto_approve()
    run_application_engine()
    print("🏁 Done.")
