from datetime import datetime
import html
import os
import re
import smtplib
from email.message import EmailMessage

from db import get_db
import email_delivery
from job_utils import analyze_skill_match, fix_mojibake, is_big_mnc, load_profile


def _extract_posted_tag(description: str) -> str:
    m = re.search(r"\[Posted:\s*([^\]]+)\]", description or "")
    return m.group(1).strip() if m else ""


def _status_badge(status: str) -> str:
    return {
        "SUBMITTED": "AUTO-SUBMITTED",
        "AWAITING_APPROVAL": "AUTO-APPLY QUEUE",
        "APPLY_ON_SITE": "APPLY YOURSELF",
        "NEEDS_MANUAL_CAPTCHA": "NEEDS CAPTCHA",
    }.get(status, status or "READY")


def notify_fresh_matches(limit: int = 20) -> int:
    """Email a single digest of freshly discovered high-match or Big MNC jobs via Gmail."""
    gmail_user = os.getenv("GMAIL_USER", "").strip()
    gmail_pass = os.getenv("GMAIL_APP_PASSWORD", "").strip()
    if not gmail_user or not gmail_pass:
        print("Gmail credentials not set; skipping alert email.")
        return 0

    con = get_db()
    con.execute(
        """CREATE TABLE IF NOT EXISTS notified_jobs (
            job_id TEXT PRIMARY KEY,
            notified_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    rows = con.execute(
        """SELECT a.* FROM applications a
           LEFT JOIN notified_jobs n ON a.job_id = n.job_id
           WHERE n.job_id IS NULL
             AND a.status IN ('SUBMITTED', 'APPLY_ON_SITE', 'AWAITING_APPROVAL', 'NEEDS_MANUAL_CAPTCHA')
             AND a.created_at >= datetime('now', '-24 hours')
             AND (a.score >= 80 OR a.score >= 60)
           ORDER BY a.score DESC, a.id DESC"""
    ).fetchall()

    candidates = []
    for r in rows:
        score = r["score"] or 0
        if score >= 80 or (score >= 60 and is_big_mnc(r["company"] or "")):
            candidates.append(r)

    candidates.sort(
        key=lambda r: (
            1 if is_big_mnc(r["company"] or "") else 0,
            1 if r["status"] == "SUBMITTED" else 0,
            r["score"] or 0,
            r["id"],
        ),
        reverse=True,
    )
    batch = candidates[:limit]
    if not batch:
        print("No new high-match or Big MNC alerts to email.")
        return 0

    profile = load_profile()
    items_html = []
    text_lines = []
    for r in batch:
        company = fix_mojibake(r["company"] or "")
        title = fix_mojibake(r["title"] or "")
        url = r["url"] or ""
        score = r["score"] or 0
        posted = _extract_posted_tag(r["description"] or "")
        badge = _status_badge(r["status"] or "")
        mnc_tag = " | BIG MNC" if is_big_mnc(company) else ""
        posted_txt = f" | Posted: {posted}" if posted else ""
        matched, _ = analyze_skill_match(title, r["description"] or "", profile)
        skills_txt = ", ".join(matched[:6]) if matched else "General Backend / Early Career"

        items_html.append(
            f"<li style='margin-bottom:14px;padding:12px;border:1px solid #e2e8f0;border-radius:8px;'>"
            f"<div><strong>{html.escape(company)}</strong> &mdash; {html.escape(title)}</div>"
            f"<div style='font-size:13px;color:#475569;margin:4px 0;'>"
            f"<b>[{html.escape(badge)}{html.escape(mnc_tag)}{html.escape(posted_txt)}]</b> &bull; "
            f"Score: <b>{score}</b> &bull; Matched: {html.escape(skills_txt)}</div>"
            f"<a href='{html.escape(url)}' style='color:#2563eb;font-weight:600;'>Open Application &rarr;</a>"
            f"</li>"
        )
        text_lines.append(
            f"- [{badge}{mnc_tag}{posted_txt}] {company} - {title} (Score: {score}) -> {url}"
        )

    msg = EmailMessage()
    msg["Subject"] = f"Job Agent: {len(batch)} Fresh MNC & High-Match Openings ({datetime.utcnow().strftime('%b %d')})"
    msg["From"] = gmail_user
    msg["To"] = gmail_user
    msg["X-CareerOS-Internal"] = "1"
    msg["X-CareerOS-Kind"] = "ALERT_DIGEST"
    msg["Auto-Submitted"] = "auto-generated"
    msg["Precedence"] = "bulk"
    msg.set_content(
        "Fresh high-match & Big MNC openings found by your Job Agent:\n\n"
        + "\n".join(text_lines)
        + "\n"
    )
    msg.add_alternative(
        f"<html><body style='font-family:Arial,sans-serif;color:#0f172a;max-width:680px;'>"
        f"<h2 style='margin-bottom:8px;'>Job Agent Live Alerts ({len(batch)})</h2>"
        f"<p style='color:#475569;margin-top:0;'>Newly discovered early-career, internship, and Big MNC matches from the last 24h:</p>"
        f"<ul style='list-style:none;padding:0;'>{''.join(items_html)}</ul>"
        f"</body></html>",
        subtype="html",
    )

    ok, d_status, _, err_s = email_delivery.send_via_gmail(con, msg, gmail_user, gmail_pass, recipient=gmail_user, kind="ALERT_DIGEST")
    if not ok:
        print(f"Alert email deferred ({d_status}): {err_s}")
        return 0

    for r in batch:
        con.execute("INSERT OR IGNORE INTO notified_jobs (job_id) VALUES (?)", (r["job_id"],))
    con.commit()
    print(f"Sent alert email for {len(batch)} fresh matches to {gmail_user}.")
    return len(batch)


def notify_recruiter_responses(con=None) -> int:
    """Alert candidate ONLY for genuine actionable human recruiter responses (never automated acks or loops)."""
    gmail_user = os.getenv("GMAIL_USER", "").strip()
    gmail_pass = os.getenv("GMAIL_APP_PASSWORD", "").strip()
    if not gmail_user or not gmail_pass:
        return 0
    con = con or get_db()
    rows = con.execute(
        """SELECT * FROM gmail_responses
           WHERE status='NEW'
             AND requires_approval=1
             AND COALESCE(is_automated, 0)=0
             AND category IN (
                 'HUMAN_RECRUITER_RESPONSE',
                 'INTERVIEW_INVITATION',
                 'ASSESSMENT_INVITATION',
                 'REFERRAL_OFFER',
                 'REQUEST_FOR_INFORMATION',
                 'HUMAN_RESPONSE_REQUIRING_REVIEW'
             )
             AND lower(COALESCE(sender, '')) NOT LIKE ?
             AND lower(COALESCE(subject, '')) NOT LIKE 'action required:%'
             AND lower(COALESCE(subject, '')) NOT LIKE 'job agent:%'
           ORDER BY id DESC LIMIT 15""",
        (f"%{gmail_user.lower()}%",),
    ).fetchall()
    if not rows:
        # Periodically bundle low-priority automated updates (acks/redirects/rejections) without urgent alarm
        low_rows = con.execute(
            """SELECT * FROM gmail_responses
               WHERE status='NEW'
                 AND COALESCE(low_priority_notified, 0)=0
                 AND category IN ('APPLICATION_ACKNOWLEDGEMENT', 'APPLICATION_PORTAL_REDIRECT', 'AUTOMATED_REJECTION', 'AUTO_RESPONDER')
               ORDER BY id DESC LIMIT 20"""
        ).fetchall()
        if len(low_rows) >= 5:
            summary_lines = [
                f"- [{r['category']}] {fix_mojibake(r['company'] or '')}: {(r['subject'] or '')[:100]}"
                for r in low_rows
            ]
            dmsg = EmailMessage()
            dmsg["Subject"] = f"[CareerOS] Low-Priority Automated Inbox Summary ({len(low_rows)} updates)"
            dmsg["From"] = gmail_user
            dmsg["To"] = gmail_user
            dmsg["X-CareerOS-Internal"] = "1"
            dmsg["X-CareerOS-Kind"] = "LOW_PRIORITY_SUMMARY"
            dmsg["Auto-Submitted"] = "auto-generated"
            dmsg["Precedence"] = "bulk"
            dmsg.set_content(
                "Routine automated responses detected (no reply or urgent action needed):\n\n"
                + "\n".join(summary_lines)
            )
            ok_d, _, _, _ = email_delivery.send_via_gmail(con, dmsg, gmail_user, gmail_pass, recipient=gmail_user, kind="LOW_PRIORITY_SUMMARY")
            if ok_d:
                for lr in low_rows:
                    con.execute("UPDATE gmail_responses SET low_priority_notified=1 WHERE id=?", (lr["id"],))
                con.commit()
        return 0

    # Deduplicate alerts per thread_id so the same conversation never alerts twice
    seen_threads: set[str] = set()
    unique_rows = []
    dup_ids = []
    for r in rows:
        tid = (r["thread_id"] or "").strip() if "thread_id" in r.keys() else ""
        key = tid or f"{(r['company'] or '').lower()}::{(r['subject'] or '').lower()}"
        if key in seen_threads:
            dup_ids.append(r["id"])
            continue
        already_notified = False
        if tid:
            prev = con.execute(
                "SELECT 1 FROM gmail_responses WHERE thread_id=? AND status='NOTIFIED' LIMIT 1",
                (tid,),
            ).fetchone()
            already_notified = prev is not None
        if already_notified:
            dup_ids.append(r["id"])
            continue
        seen_threads.add(key)
        unique_rows.append(r)

    if dup_ids:
        for did in dup_ids:
            con.execute("UPDATE gmail_responses SET status='NOTIFIED' WHERE id=?", (did,))
        con.commit()

    if not unique_rows:
        return 0

    lines = []
    for r in unique_rows:
        lines.append(
            f"[{r['category']}] {fix_mojibake(r['company'] or '')} — {r['subject']}\n"
            f"From: {r['sender']}\n"
            f"Summary: {(r['summary'] or '')[:200]}\n"
            f"Suggested Reply (awaiting your approval — never sent automatically):\n{r['suggested_reply'] or '(open Gmail to respond)'}\n"
        )
    msg = EmailMessage()
    msg["Subject"] = f"[CareerOS] Genuine Recruiter Response(s): {len(unique_rows)} Actionable Update(s)"
    msg["From"] = gmail_user
    msg["To"] = gmail_user
    msg["X-CareerOS-Internal"] = "1"
    msg["X-CareerOS-Kind"] = "RECRUITER_ALERT"
    msg["Auto-Submitted"] = "auto-generated"
    msg["Precedence"] = "bulk"
    msg.set_content("\n---\n".join(lines))
    ok, d_status, _, err_s = email_delivery.send_via_gmail(con, msg, gmail_user, gmail_pass, recipient=gmail_user, kind="RECRUITER_ALERT")
    if ok:
        for r in unique_rows:
            con.execute("UPDATE gmail_responses SET status='NOTIFIED' WHERE id=?", (r["id"],))
        con.commit()
        print(f"🚨 Sent genuine recruiter response alert for {len(unique_rows)} thread(s).")
        return len(unique_rows)
    print(f"Recruiter response alert skipped ({d_status}): {err_s}")
    return 0


if __name__ == "__main__":
    notify_fresh_matches()
