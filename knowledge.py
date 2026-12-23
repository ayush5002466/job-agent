import email
import imaplib
import json
import os
import re

from db import get_db, record_event
import email_delivery
from job_utils import (
    analyze_skill_match,
    chat_json_with_fallback,
    extract_job_age_days,
    fix_mojibake,
    is_big_mnc,
    is_early_career,
    is_job_expired,
    load_profile,
)
from otp_reader import _extract_body

BOUNCE_RE = re.compile(
    r"(?:550\s+5\.|450\s+4\.1\.1|recipient\s+address\s+rejected|address\s+not\s+found|message\s+blocked|undeliverable|mailer-daemon)",
    re.I,
)
OPTOUT_RE = re.compile(
    r"(?:unsubscribe|remove\s+me\s+from|do\s+not\s+(?:email|contact)|stop\s+emailing|opt[- ]?out)",
    re.I,
)
INTERVIEW_RE = re.compile(
    r"(?:schedule\s+(?:an?\s+)?(?:interview|call|chat)|invite\s+you\s+to\s+(?:an?\s+)?interview|interview\s+invitation|"
    r"calendly\.com|interview\s+slots|next\s+round\s+interview)",
    re.I,
)
ASSESSMENT_RE = re.compile(
    r"(?:coding\s+(?:challenge|test|assessment)|hackerrank|codesignal|codility|online\s+assessment|technical\s+assessment|take[- ]home)",
    re.I,
)
REFERRAL_RE = re.compile(
    r"(?:happy\s+to\s+refer|submitted\s+your\s+referral|referral\s+link|referred\s+you|pass\s+your\s+resume\s+to)",
    re.I,
)
INFO_REQ_RE = re.compile(
    r"(?:send\s+(?:us|me)\s+your|could\s+you\s+share|availability|expected\s+graduation|please\s+confirm|additional\s+information)",
    re.I,
)
ACK_RE = re.compile(
    r"(?:thank\s+you\s+for\s+applying|thanks\s+for\s+applying|application\s+(?:was\s+|has\s+been\s+)?received|"
    r"we\s+received\s+your\s+application|reviewing\s+your\s+application)",
    re.I,
)
REJECTION_RE = re.compile(
    r"(?:unfortunately|not\s+(?:be\s+)?moving\s+forward|decided\s+not\s+to\s+proceed|other\s+candidates|unable\s+to\s+offer|"
    r"position\s+(?:has\s+been\s+)?filled|regret\s+to\s+inform)",
    re.I,
)
AUTO_REPLY_RE = re.compile(
    r"(?:check\s+out\s+our\s+careers\s+page|ticket\s+created|jira|zendesk|servicenow|out\s+of\s+office|auto[- ]?reply|"
    r"do\s+not\s+reply|request\s+receipt|we\s+have\s+received\s+your\s+inquiry|deemed\s+export\s+license)",
    re.I,
)
POSITIVE_REPLY_RE = re.compile(
    r"(?:shortlist|speak\s+with\s+you|resume\s+looks|next\s+steps|move\s+forward|connect\s+with\s+the\s+hiring)",
    re.I,
)
EMAIL_IN_BODY_RE = re.compile(r"\b([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")

MANUAL_HOSTS = (
    "internshala.com", "unstop.com", "wellfound.com", "foundit.in", "monsterindia.com",
    "cutshort.io", "freshersworld.com", "glassdoor.", "linkedin.com", "indeed.com",
    "amazon.jobs", "myworkdayjobs.com", "careers.oracle.com", "oraclecloud.com",
    "icims.com", "atlassian.com", "jobs.lever.co",
)


def _norm_company(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", fix_mojibake(name or "").lower()).strip() or "unknown"


def _detect_ats(url: str) -> str:
    u = (url or "").lower()
    if "ashbyhq.com" in u:
        return "ashby"
    if "greenhouse.io" in u or "stripe.com" in u:
        return "greenhouse"
    if "myworkdayjobs.com" in u:
        return "workday"
    if "lever.co" in u:
        return "lever"
    if "smartrecruiters.com" in u:
        return "smartrecruiters"
    if "amazon.jobs" in u:
        return "amazon"
    if "oracle.com" in u or "oraclecloud.com" in u:
        return "oracle"
    if "internshala.com" in u:
        return "internshala"
    if "unstop.com" in u:
        return "unstop"
    if "linkedin.com" in u or "indeed.com" in u:
        return "aggregator"
    return "web"


def store_fact(con, subject: str, predicate: str, obj: str, confidence: float = 0.85, source: str = "system") -> None:
    """Persist or reinforce a normalized knowledge triple (subject, predicate, object)."""
    s_raw = (subject or "").strip().lower()
    if "@" in s_raw or re.match(r"^[a-z0-9.-]+\.[a-z]{2,}$", s_raw):
        subj = s_raw
    else:
        subj = _norm_company(subject)
    if not subj or not predicate or not obj:
        return
    con.execute(
        """INSERT INTO knowledge_facts (subject, predicate, object, confidence, source)
           VALUES (?, ?, ?, ?, ?)
           ON CONFLICT(subject, predicate, object) DO UPDATE SET
               confidence = MAX(knowledge_facts.confidence, excluded.confidence),
               source = excluded.source""",
        (subj, predicate, str(obj), float(confidence), source),
    )


def log_decision(
    con,
    entity_type: str,
    entity_id: str,
    company: str,
    decision: str,
    priority_score: float,
    confidence: float,
    reasoning: str,
    facts_used: list[str] | None = None,
) -> None:
    """Record an auditable reasoning & decision entry in decision_log (keeps latest 400 rows)."""
    facts_json = json.dumps(facts_used or [], ensure_ascii=False)
    con.execute(
        """INSERT INTO decision_log
           (entity_type, entity_id, company, decision, priority_score, confidence, reasoning, facts_used)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (entity_type, entity_id, fix_mojibake(company or ""), decision, round(float(priority_score), 2), round(float(confidence), 2), reasoning[:400], facts_json),
    )
    con.execute(
        """DELETE FROM decision_log
           WHERE id NOT IN (SELECT id FROM decision_log ORDER BY id DESC LIMIT 400)"""
    )


def _classify_gmail_message(sender: str, subj: str, body: str) -> str:
    """Classify an incoming Gmail message into 11 recruitment categories."""
    combined = f"{subj}\n{body}"
    if "mailer-daemon" in sender or BOUNCE_RE.search(combined):
        return "HARD_BOUNCE"
    if OPTOUT_RE.search(combined):
        return "UNSUBSCRIBE_OPTOUT"
    if INTERVIEW_RE.search(combined):
        return "INTERVIEW_INVITE"
    if ASSESSMENT_RE.search(combined):
        return "ASSESSMENT_INVITE"
    if REFERRAL_RE.search(combined):
        return "REFERRAL_OFFERED"
    if AUTO_REPLY_RE.search(combined) or any(h in sender for h in ("noreply", "no-reply", "atlassian.net", "zendesk", "servicenow", "postmaster")):
        if ACK_RE.search(combined):
            return "APPLICATION_ACKNOWLEDGEMENT"
        return "AUTOMATED_RESPONSE"
    if REJECTION_RE.search(combined):
        return "REJECTION"
    if ACK_RE.search(combined):
        return "APPLICATION_ACKNOWLEDGEMENT"
    if INFO_REQ_RE.search(combined):
        return "INFO_REQUESTED"
    if POSITIVE_REPLY_RE.search(combined):
        return "POSITIVE_RECRUITER_RESPONSE"
    if "?" in body[:800]:
        return "FOLLOW_UP_REQUIRED"
    return "IRRELEVANT"


def _draft_suggested_reply(category: str, company: str, sender: str) -> str:
    """Draft an honest, grounded response for human approval (never auto-sent without approval)."""
    if category == "INTERVIEW_INVITE":
        return (
            f"Hello {company} Team,\n\n"
            f"Thank you for inviting me to interview! I am very excited about this opportunity and would be happy to share my available times (Kanpur, IST) or use your scheduling link.\n\n"
            f"Best regards,\nAyush Saraswat"
        )
    if category == "ASSESSMENT_INVITE":
        return (
            f"Hello {company} Recruiting Team,\n\n"
            f"Thank you for sending the technical assessment! I have received the details and will complete it promptly within the given window.\n\n"
            f"Best regards,\nAyush Saraswat"
        )
    if category == "REFERRAL_OFFERED":
        return (
            f"Hello,\n\n"
            f"Thank you very much for offering to refer me at {company}! I truly appreciate your help and support.\n\n"
            f"Best regards,\nAyush Saraswat"
        )
    if category in ("INFO_REQUESTED", "POSITIVE_RECRUITER_RESPONSE", "FOLLOW_UP_REQUIRED"):
        return (
            f"Hello {company} Team,\n\n"
            f"Thank you for getting back to me! Please let me know what additional details would be helpful—I am currently a 3rd-year B.Tech CSE (AI) student at PSIT, AKTU (graduating May 2028) based in Kanpur, India, and ready to join for an internship or graduate role.\n\n"
            f"Best regards,\nAyush Saraswat"
        )
    return ""


def learn_from_gmail_inbox(con=None, max_messages: int = 40) -> dict[str, int]:
    """Monitor Gmail IMAP, classify recruitment replies into 11 classes, link to applications, and draft approvals."""
    user = os.getenv("GMAIL_USER", "").strip()
    password = os.getenv("GMAIL_APP_PASSWORD", "").strip()
    stats = {"bounces": 0, "auto_replies": 0, "human_replies": 0, "interviews": 0, "assessments": 0, "acks": 0, "rejections": 0}
    if not user or not password:
        return stats

    con = con or get_db()
    known_emails = {
        r["email"].lower(): (r["id"], r["company"], r["domain"])
        for r in con.execute("SELECT id, email, company, domain FROM cold_emails").fetchall()
    }
    known_domains = {dom: (cid, comp) for _, (cid, comp, dom) in known_emails.items() if dom}
    app_companies: dict[str, list] = {}
    for ar in con.execute(
        "SELECT job_id, company, title, status FROM applications WHERE status IN ('SUBMITTED', 'ACKNOWLEDGED', 'ASSESSMENT', 'INTERVIEW', 'APPLY_ON_SITE', 'AWAITING_APPROVAL') ORDER BY updated_at DESC"
    ).fetchall():
        app_companies.setdefault(_norm_company(ar["company"]), []).append(ar)

    try:
        mail = imaplib.IMAP4_SSL("imap.gmail.com", timeout=15)
        mail.login(user, password)
        mail.select("inbox", readonly=True)
        res, data = mail.search(None, "ALL")
        if res != "OK" or not data or not data[0]:
            mail.logout()
            return stats
        msg_ids = data[0].split()[-max_messages:]
        processed = {
            r[0]
            for r in con.execute(
                "SELECT object FROM knowledge_facts WHERE subject='gmail_imap' AND predicate='processed_msg'"
            ).fetchall()
        }

        for mid_bytes in reversed(msg_ids):
            mid = mid_bytes.decode("ascii", errors="ignore")
            f_res, msg_data = mail.fetch(mid_bytes, "(RFC822)")
            if f_res != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                continue
            msg = email.message_from_bytes(msg_data[0][1])
            msg_key = (msg.get("Message-ID") or f"uid_{mid}").strip()[:120]
            if msg_key in processed:
                continue

            sender = (msg.get("From") or "").lower()
            subj = (msg.get("Subject") or "")
            body = _extract_body(msg)[:3000]
            combined = f"{subj}\n{body}"
            cat = _classify_gmail_message(sender, subj, body)

            # 1. Delivery Status Notification (DSN): Distinguish Temporary Failures (111 / Delivery incomplete) vs Permanent Bounces
            if cat == "HARD_BOUNCE" or email_delivery.TEMP_SMTP_ERROR_RE.search(combined) and ("mailer-daemon" in sender or "postmaster" in sender or "delivery incomplete" in combined.lower()):
                is_temp = bool(email_delivery.TEMP_SMTP_ERROR_RE.search(combined)) and not bool(email_delivery.PERM_BOUNCE_RE.search(combined))
                dsn_class = email_delivery.classify_error(combined) if is_temp else "PERMANENT_BOUNCE"
                if is_temp and dsn_class == "UNKNOWN":
                    dsn_class = "DELIVERY_PENDING"
                bounced_addrs = [e.lower() for e in EMAIL_IN_BODY_RE.findall(combined) if e.lower() in known_emails]
                for addr in bounced_addrs:
                    cid, comp, dom = known_emails[addr]
                    if is_temp:
                        con.execute(
                            """UPDATE cold_emails
                               SET status='SENT',
                                   delivery_status=?,
                                   gmail_retry_until=datetime('now', '+48 hours'),
                                   last_error_code=?,
                                   error_msg=?
                               WHERE id=? AND COALESCE(delivery_status, '') != 'DELIVERED'""",
                            ("DELIVERY_PENDING" if "delivery incomplete" in combined.lower() else dsn_class, dsn_class, f"Gmail DSN transient deferral ({dsn_class}): {combined[:160].replace(chr(10), ' ')}", cid),
                        )
                        email_delivery.record_domain_outcome(con, dom, dsn_class, combined[:180])
                        email_delivery.log_delivery_event(con, cid, addr, dom, dsn_class, 1, None, dsn_class, "Gmail temporary deferral / connection refused (do NOT mark invalid)")
                        store_fact(con, dom, "email_outcome", f"temp_{dsn_class.lower()}", 0.85, "gmail_feedback")
                    else:
                        con.execute(
                            "UPDATE cold_emails SET status='FAILED', delivery_status='PERMANENT_BOUNCE', last_error_code='PERMANENT_BOUNCE', error_msg=? WHERE id=?",
                            ("Learned hard bounce via Gmail IMAP", cid),
                        )
                        email_delivery.record_domain_outcome(con, dom, "PERMANENT_BOUNCE", combined[:180])
                        email_delivery.log_delivery_event(con, cid, addr, dom, "PERMANENT_BOUNCE", 1, None, "PERMANENT_BOUNCE", "Permanent bounce detected in Gmail")
                        store_fact(con, addr, "email_outcome", "invalid_address", 0.98, "gmail_feedback")
                        store_fact(con, comp, "hr_inbox_behavior", f"bounced_{addr}", 0.95, "gmail_feedback")
                        stats["bounces"] += 1
                        cur_dup = con.execute("SELECT 1 FROM knowledge_facts WHERE subject='gmail_imap' AND predicate='processed_msg' AND object=?", (msg_key,)).fetchone()
                        if not cur_dup:
                            log_decision(con, "outreach", addr, comp, "LEARNED_BOUNCE", 0.0, 0.98, f"Permanent bounce for single address {addr} (domain {dom} kept open unless multiple permanent bounces).", ["signal=perm_bounce"])
                store_fact(con, "gmail_imap", "processed_msg", msg_key, 1.0, "gmail_feedback")
                continue

            # 2. Match sender/company to outreach domain or active application
            sender_emails = EMAIL_IN_BODY_RE.findall(sender)
            sender_em = sender_emails[0].lower() if sender_emails else ""
            sender_dom = sender_em.split("@", 1)[1] if "@" in sender_em else ""
            matched_comp = None
            if sender_dom in known_domains:
                _, matched_comp = known_domains[sender_dom]
            else:
                for dom, (_, comp) in known_domains.items():
                    brand = dom.split(".")[0]
                    if len(brand) >= 5 and brand in f"{sender} {subj}".lower():
                        matched_comp = comp
                        sender_dom = dom
                        break
            if not matched_comp:
                hay = f"{sender} {subj} {body[:400]}".lower()
                for ckey, rows_list in app_companies.items():
                    if len(ckey) >= 4 and ckey in hay:
                        matched_comp = rows_list[0]["company"]
                        break

            # 3. Opt-out protection
            if cat == "UNSUBSCRIBE_OPTOUT":
                if sender_em:
                    con.execute("INSERT OR IGNORE INTO email_optouts (pattern, reason) VALUES (?, ?)", (sender_em, f"Opt-out reply: {subj[:80]}"))
                if sender_dom:
                    con.execute("INSERT OR IGNORE INTO email_optouts (pattern, reason) VALUES (?, ?)", (sender_dom, f"Domain opt-out: {subj[:80]}"))
                    con.execute("UPDATE cold_emails SET status='SKIPPED', error_msg='Recipient opted out' WHERE domain=?", (sender_dom,))
                store_fact(con, "gmail_imap", "processed_msg", msg_key, 1.0, "gmail_feedback")
                continue

            # 4. Update linked application & outreach knowledge
            linked_job_id = None
            if matched_comp:
                ck = _norm_company(matched_comp)
                linked_rows = app_companies.get(ck, [])
                target_app = next((r for r in linked_rows if r["status"] in ("SUBMITTED", "ACKNOWLEDGED", "ASSESSMENT")), linked_rows[0] if linked_rows else None)
                linked_job_id = target_app["job_id"] if target_app else None

                if cat in ("APPLICATION_ACKNOWLEDGEMENT", "AUTOMATED_RESPONSE", "INTERVIEW_INVITE", "ASSESSMENT_INVITE", "POSITIVE_RECRUITER_RESPONSE", "REFERRAL_OFFERED", "INFO_REQUESTED"):
                    # Reliable recipient delivery proof: recipient mail server processed and replied!
                    if sender_dom:
                        if cat in ("INTERVIEW_INVITE", "ASSESSMENT_INVITE", "POSITIVE_RECRUITER_RESPONSE", "REFERRAL_OFFERED", "INFO_REQUESTED"):
                            con.execute(
                                "UPDATE cold_emails SET status='REPLIED', delivery_status='DELIVERED' WHERE domain=? AND status='SENT'",
                                (sender_dom,),
                            )
                        else:
                            con.execute(
                                "UPDATE cold_emails SET delivery_status='DELIVERED' WHERE domain=? AND status='SENT' AND COALESCE(delivery_status, '') != 'DELIVERED'",
                                (sender_dom,),
                            )
                        email_delivery.record_domain_outcome(con, sender_dom, "DELIVERED")

                if cat == "AUTOMATED_RESPONSE":
                    store_fact(con, matched_comp, "hr_inbox_behavior", "auto_responder_ticket_or_portal", 0.92, "gmail_feedback")
                    if sender_dom:
                        store_fact(con, sender_dom, "email_outcome", "auto_responder", 0.92, "gmail_feedback")
                    stats["auto_replies"] += 1
                elif cat == "APPLICATION_ACKNOWLEDGEMENT":
                    stats["acks"] += 1
                    if target_app and target_app["status"] == "SUBMITTED":
                        con.execute("UPDATE applications SET status='ACKNOWLEDGED', updated_at=CURRENT_TIMESTAMP WHERE job_id=?", (linked_job_id,))
                        record_event(con, linked_job_id, "ACKNOWLEDGED", f"Email confirmation: {subj[:120]}", source="gmail")
                elif cat == "ASSESSMENT_INVITE":
                    stats["assessments"] += 1
                    if target_app:
                        con.execute("UPDATE applications SET status='ASSESSMENT', updated_at=CURRENT_TIMESTAMP WHERE job_id=?", (linked_job_id,))
                        record_event(con, linked_job_id, "ASSESSMENT", f"Assessment invite: {subj[:120]}", source="gmail")
                elif cat == "INTERVIEW_INVITE":
                    stats["interviews"] += 1
                    stats["human_replies"] += 1
                    store_fact(con, matched_comp, "hr_inbox_behavior", "interview_signal", 0.98, "gmail_feedback")
                    if target_app:
                        con.execute("UPDATE applications SET status='INTERVIEW', updated_at=CURRENT_TIMESTAMP WHERE job_id=?", (linked_job_id,))
                        record_event(con, linked_job_id, "INTERVIEW", f"Interview invite: {subj[:120]}", source="gmail")
                elif cat == "REJECTION":
                    stats["rejections"] += 1
                    if target_app and target_app["status"] in ("SUBMITTED", "ACKNOWLEDGED", "ASSESSMENT"):
                        con.execute("UPDATE applications SET status='REJECTED', updated_at=CURRENT_TIMESTAMP WHERE job_id=?", (linked_job_id,))
                        record_event(con, linked_job_id, "REJECTED", f"Email rejection: {subj[:120]}", source="gmail")
                elif cat in ("POSITIVE_RECRUITER_RESPONSE", "REFERRAL_OFFERED", "INFO_REQUESTED", "FOLLOW_UP_REQUIRED"):
                    stats["human_replies"] += 1
                    store_fact(con, matched_comp, "hr_inbox_behavior", "human_replied", 0.95, "gmail_feedback")
                    if sender_dom:
                        store_fact(con, sender_dom, "email_outcome", "human_response", 0.95, "gmail_feedback")

                if cat != "IRRELEVANT":
                    needs_approval = 1 if cat in ("INTERVIEW_INVITE", "ASSESSMENT_INVITE", "REFERRAL_OFFERED", "INFO_REQUESTED", "POSITIVE_RECRUITER_RESPONSE", "FOLLOW_UP_REQUIRED") else 0
                    suggested = _draft_suggested_reply(cat, matched_comp, sender) if needs_approval else ""
                    con.execute(
                        """INSERT OR IGNORE INTO gmail_responses
                           (msg_key, sender, subject, company, job_id, category, summary, suggested_reply, requires_approval, status)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'NEW')""",
                        (msg_key, sender[:160], subj[:200], matched_comp, linked_job_id, cat, body[:280].replace("\n", " "), suggested, needs_approval),
                    )
                    if needs_approval:
                        log_decision(con, "gmail", msg_key, matched_comp, cat, 98.0, 0.95, f"{cat}: {subj[:120]}", [f"job_id={linked_job_id or 'outreach'}"])

            store_fact(con, "gmail_imap", "processed_msg", msg_key, 1.0, "gmail_feedback")

        con.commit()
        mail.logout()
    except Exception as e:
        print(f"Knowledge Gmail sync skipped: {e}")

    return stats


def sync_knowledge_base(con=None, poll_gmail: bool = True) -> int:
    """Aggregate episodic outcomes across jobs, cold outreach, and Gmail feedback into company_knowledge."""
    con = con or get_db()
    if poll_gmail:
        learn_from_gmail_inbox(con)

    app_rows = con.execute(
        "SELECT company, url, status, score FROM applications WHERE company IS NOT NULL AND company != ''"
    ).fetchall()
    cold_rows = con.execute(
        "SELECT company, domain, email, status, error_msg FROM cold_emails"
    ).fetchall()
    fact_rows = con.execute(
        "SELECT subject, predicate, object, confidence FROM knowledge_facts"
    ).fetchall()

    facts_by_subj: dict[str, list[tuple[str, str, float]]] = {}
    for fr in fact_rows:
        facts_by_subj.setdefault(fr["subject"], []).append((fr["predicate"], fr["object"], fr["confidence"]))

    comp_stats: dict[str, dict] = {}
    for r in app_rows:
        comp_name = fix_mojibake(r["company"] or "").strip()
        key = _norm_company(comp_name)
        entry = comp_stats.setdefault(
            key,
            {
                "name": comp_name,
                "domain": "",
                "ats_counts": {},
                "total_jobs": 0,
                "submitted": 0,
                "captcha": 0,
                "failed": 0,
                "rejected": 0,
                "scores": [],
                "hr_sent": 0,
                "hr_bounce": 0,
                "hr_auto": 0,
                "hr_human": 0,
            },
        )
        entry["total_jobs"] += 1
        ats = _detect_ats(r["url"] or "")
        entry["ats_counts"][ats] = entry["ats_counts"].get(ats, 0) + 1
        st = r["status"] or ""
        if st == "SUBMITTED":
            entry["submitted"] += 1
        elif st == "NEEDS_MANUAL_CAPTCHA":
            entry["captcha"] += 1
        elif st in ("FAILED_SUBMIT", "FAILED_OTP"):
            entry["failed"] += 1
        elif st == "REJECTED":
            entry["rejected"] += 1
        if r["score"] is not None:
            entry["scores"].append(r["score"])

    for cr in cold_rows:
        comp_name = fix_mojibake(cr["company"] or "").strip()
        key = _norm_company(comp_name)
        entry = comp_stats.setdefault(
            key,
            {
                "name": comp_name,
                "domain": cr["domain"] or "",
                "ats_counts": {},
                "total_jobs": 0,
                "submitted": 0,
                "captcha": 0,
                "failed": 0,
                "rejected": 0,
                "scores": [],
                "hr_sent": 0,
                "hr_bounce": 0,
                "hr_auto": 0,
                "hr_human": 0,
            },
        )
        if cr["domain"] and not entry["domain"] and cr["domain"] != "invalid-encoded":
            entry["domain"] = cr["domain"]
        if cr["status"] == "SENT":
            entry["hr_sent"] += 1
        elif cr["status"] == "FAILED":
            entry["hr_bounce"] += 1

    updated = 0
    for key, st_obj in comp_stats.items():
        dom = st_obj["domain"]
        comp_facts = facts_by_subj.get(key, []) + (facts_by_subj.get(dom, []) if dom else [])
        for pred, obj, _ in comp_facts:
            if pred == "hr_inbox_behavior" and "auto_responder" in obj:
                st_obj["hr_auto"] += 1
            elif pred == "hr_inbox_behavior" and ("human" in obj or "interview" in obj):
                st_obj["hr_human"] += 1
            elif pred == "email_outcome" and "hard_bounce" in obj:
                st_obj["hr_bounce"] += 1

        primary_ats = max(st_obj["ats_counts"].items(), key=lambda x: x[1])[0] if st_obj["ats_counts"] else "direct_email"
        avg_score = round(sum(st_obj["scores"]) / len(st_obj["scores"]), 1) if st_obj["scores"] else 0.0
        mnc_flag = 1 if is_big_mnc(st_obj["name"]) else 0

        # Symbolic strategy deduction
        if st_obj["submitted"] >= 1 and st_obj["captcha"] == 0 and primary_ats == "ashby":
            strategy = "AUTO_APPLY_FRIENDLY"
            conf = min(0.98, 0.80 + 0.04 * st_obj["submitted"])
            belief = f"Proven CAPTCHA-free auto-submit on {primary_ats} ({st_obj['submitted']} submitted)."
            store_fact(con, key, "ats_behavior", "captcha_free_auto_submit", conf, "episodic_memory")
        elif st_obj["captcha"] >= 1:
            strategy = "CAPTCHA_GATED"
            conf = min(0.98, 0.82 + 0.03 * st_obj["captcha"])
            belief = f"Protected by CAPTCHA/bot challenge ({st_obj['captcha']} hits); route to browser extension."
            store_fact(con, key, "ats_behavior", "captcha_gated", conf, "episodic_memory")
        elif st_obj["hr_human"] >= 1:
            strategy = "HUMAN_RESPONSIVE"
            conf = 0.95
            belief = f"Real human replied via email ({st_obj['hr_human']} response); prioritize outreach & follow-up."
        elif st_obj["hr_auto"] >= 1:
            strategy = "AUTO_RESPONDER"
            conf = 0.90
            belief = f"Support/Zendesk/Jira inbox auto-redirects to careers portal; prefer portal extension apply."
        elif primary_ats in ("workday", "amazon", "oracle", "internshala", "unstop", "lever", "aggregator", "smartrecruiters"):
            strategy = "EXTENSION_PORTAL"
            conf = 0.88
            belief = f"Uses {primary_ats} portal workflow; route directly to Apply Yourself with extension autofill."
        elif dom and (con.execute("SELECT perm_bounce_count, has_mx FROM email_domains WHERE domain=?", (dom,)).fetchone() or (0, 1))[0] >= 2:
            strategy = "AVOID_BOUNCE"
            conf = 0.94
            belief = f"Multiple permanent bounces recorded on {dom}; pause outreach to domain."
        else:
            strategy = "EXPLORE"
            conf = 0.65
            belief = f"Active {primary_ats} target ({st_obj['total_jobs']} jobs, avg score {avg_score})."

        con.execute(
            """INSERT INTO company_knowledge (
                   company_key, company_name, primary_domain, ats_platform, is_mnc,
                   total_jobs, submitted_count, captcha_count, failed_count, rejected_count,
                   avg_score, hr_sent_count, hr_bounce_count, hr_auto_reply_count,
                   hr_human_reply_count, strategy, confidence, belief_summary, updated_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
               ON CONFLICT(company_key) DO UPDATE SET
                   company_name = excluded.company_name,
                   primary_domain = COALESCE(NULLIF(excluded.primary_domain, ''), company_knowledge.primary_domain),
                   ats_platform = excluded.ats_platform,
                   is_mnc = excluded.is_mnc,
                   total_jobs = excluded.total_jobs,
                   submitted_count = excluded.submitted_count,
                   captcha_count = excluded.captcha_count,
                   failed_count = excluded.failed_count,
                   rejected_count = excluded.rejected_count,
                   avg_score = excluded.avg_score,
                   hr_sent_count = excluded.hr_sent_count,
                   hr_bounce_count = excluded.hr_bounce_count,
                   hr_auto_reply_count = excluded.hr_auto_reply_count,
                   hr_human_reply_count = excluded.hr_human_reply_count,
                   strategy = excluded.strategy,
                   confidence = excluded.confidence,
                   belief_summary = excluded.belief_summary,
                   updated_at = CURRENT_TIMESTAMP""",
            (
                key, st_obj["name"], dom, primary_ats, mnc_flag,
                st_obj["total_jobs"], st_obj["submitted"], st_obj["captcha"], st_obj["failed"], st_obj["rejected"],
                avg_score, st_obj["hr_sent"], st_obj["hr_bounce"], st_obj["hr_auto"], st_obj["hr_human"],
                strategy, round(conf, 2), belief,
            ),
        )
        updated += 1

    con.commit()
    return updated


def decide_job_action(con, job_row, captcha_companies: set[str] | None = None) -> dict:
    """Apply symbolic + knowledge rules to decide exact action, priority, and reasoning for a job."""
    company = fix_mojibake(job_row["company"] or "").strip()
    title = fix_mojibake(job_row["title"] or "").strip()
    url = (job_row["url"] or "").strip()
    score_val = float(job_row["score"] or 0)
    desc = job_row["description"] or ""
    created_at = job_row["created_at"] if "created_at" in job_row.keys() else None
    ckey = _norm_company(company)

    if is_job_expired(desc, fallback_ts=created_at, max_age_days=21):
        return {
            "status": "REJECTED",
            "decision": "EXPIRE_STALE_3W",
            "priority": 0.0,
            "confidence": 0.98,
            "reasoning": "Closed or older than 21 days (3-week window expired).",
            "facts": ["expired_3w"],
        }

    kb = con.execute("SELECT * FROM company_knowledge WHERE company_key=?", (ckey,)).fetchone()
    facts = []
    strategy = kb["strategy"] if kb else "EXPLORE"
    submitted_cnt = kb["submitted_count"] if kb else 0
    captcha_cnt = kb["captcha_count"] if kb else 0

    priority = score_val
    matched_skills, _ = analyze_skill_match(title, desc)
    if matched_skills:
        priority += min(12.0, len(matched_skills) * 2.0)
        facts.append(f"skills={len(matched_skills)}")
    if is_early_career(title):
        priority += 15
        facts.append("early_career_match")
    if is_big_mnc(company):
        priority += 12
        facts.append("big_mnc")
    age_days = extract_job_age_days(desc, fallback_ts=created_at)
    if age_days is not None and age_days <= 1:
        priority += 25
        facts.append("first_24h_strike")
    elif age_days is not None and age_days <= 3:
        priority += 12
        facts.append("fresh_72h")

    lower_url = url.lower()
    is_manual = any(h in lower_url for h in MANUAL_HOSTS)
    is_captcha_known = (
        (captcha_companies and company.lower() in captcha_companies)
        or strategy == "CAPTCHA_GATED"
        or captcha_cnt >= 2
    )

    if is_manual:
        status = "APPLY_ON_SITE"
        decision = "ROUTE_EXTENSION"
        conf = 0.92
        facts.append(f"portal={_detect_ats(url)}")
        reasoning = (
            f"Portal host ({_detect_ats(url)}) requires authenticated/custom browser flow; "
            f"routed to Apply Yourself for extension autofill (priority {priority:.0f})."
        )
    elif is_captcha_known:
        status = "NEEDS_MANUAL_CAPTCHA"
        decision = "ROUTE_CAPTCHA_MANUAL"
        conf = 0.94
        facts.append(f"memory={strategy}(captcha={captcha_cnt})")
        reasoning = (
            f"Company Knowledge marks {company} as CAPTCHA-gated ({captcha_cnt} prior challenges); "
            f"bypassed headless runner to save CI cycles and queued for manual 1-click extension fill."
        )
    elif strategy == "AUTO_APPLY_FRIENDLY" or (submitted_cnt >= 1 and captcha_cnt == 0):
        status = "AWAITING_APPROVAL"
        decision = "AUTO_APPLY_FAST_TRACK"
        conf = 0.96
        priority += 20
        facts.append(f"prior_submits={submitted_cnt}")
        reasoning = (
            f"Knowledge Base confirms {company} accepts CAPTCHA-free headless submissions ({submitted_cnt} prior); "
            f"fast-tracked into Playwright auto-apply."
        )
    else:
        status = "AWAITING_APPROVAL"
        decision = "AUTO_APPLY_PROBE"
        conf = 0.72
        facts.append(f"ats={_detect_ats(url)}")
        reasoning = (
            f"No CAPTCHA blocker recorded for {company} yet; queuing controlled headless probe "
            f"and updating company knowledge from outcome."
        )

    return {
        "status": status,
        "decision": decision,
        "priority": priority,
        "confidence": conf,
        "reasoning": reasoning,
        "facts": facts,
    }


def select_outreach_targets(con, max_per_run: int = 3, limit_pool: int = 25) -> list[tuple]:
    """Reason over queued HR contacts using Company Knowledge, MX health, retry schedule & domain reliability."""
    queued = con.execute(
        """SELECT * FROM cold_emails
           WHERE status='QUEUED'
             AND (next_retry_at IS NULL OR next_retry_at <= CURRENT_TIMESTAMP)
             AND (gmail_retry_until IS NULL OR gmail_retry_until <= CURRENT_TIMESTAMP)
           ORDER BY COALESCE(retry_count, 0) ASC, id ASC"""
    ).fetchall()
    if not queued:
        return []

    kb_map = {
        r["company_key"]: r
        for r in con.execute("SELECT * FROM company_knowledge").fetchall()
    }
    domain_health = {
        r["domain"]: r
        for r in con.execute("SELECT * FROM email_domains").fetchall()
    } if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='email_domains'").fetchone() else {}
    invalid_addrs = {
        r[0]
        for r in con.execute(
            "SELECT subject FROM knowledge_facts WHERE predicate='email_outcome' AND object='invalid_address'"
        ).fetchall()
    }
    fact_autos = {
        r[0]
        for r in con.execute(
            "SELECT subject FROM knowledge_facts WHERE predicate='email_outcome' AND object='auto_responder'"
        ).fetchall()
    }
    high_job_companies = set()
    fresh_24h_companies = set()
    fresh_3d_companies = set()
    for ar in con.execute(
        "SELECT company, description, created_at FROM applications WHERE COALESCE(score, 0) >= 60 AND status != 'REJECTED'"
    ).fetchall():
        cname = ar["company"]
        if not cname or is_job_expired(ar["description"] or "", fallback_ts=ar["created_at"], max_age_days=21):
            continue
        nk = _norm_company(cname)
        high_job_companies.add(nk)
        ad = extract_job_age_days(ar["description"] or "", fallback_ts=ar["created_at"])
        if ad is not None and ad <= 1:
            fresh_24h_companies.add(nk)
        elif ad is not None and ad <= 3:
            fresh_3d_companies.add(nk)

    scored = []
    for row in queued:
        comp = fix_mojibake(row["company"] or "").strip()
        ckey = _norm_company(comp)
        dom = (row["domain"] or "").lower().strip()
        em = (row["email"] or "").lower().strip()
        kb = kb_map.get(ckey)
        dh = domain_health.get(dom)

        if em in invalid_addrs:
            con.execute(
                "UPDATE cold_emails SET status='SKIPPED', delivery_status='INVALID_ADDRESS', error_msg='Specific recipient address previously hard-bounced' WHERE id=?",
                (row["id"],),
            )
            continue

        if dh:
            if dh["has_mx"] == 0 and dh["checked_at"]:
                con.execute(
                    "UPDATE cold_emails SET status='SKIPPED', delivery_status='INVALID_ADDRESS', error_msg='Domain has no active MX mail records' WHERE id=?",
                    (row["id"],),
                )
                continue
            if (dh["perm_bounce_count"] or 0) >= 2:
                con.execute(
                    "UPDATE cold_emails SET status='SKIPPED', delivery_status='PERMANENT_BOUNCE', error_msg='Domain paused (>=2 permanent bounces)' WHERE id=?",
                    (row["id"],),
                )
                continue
            if dh["cooldown_until"]:
                in_cool = con.execute("SELECT 1 WHERE ? > CURRENT_TIMESTAMP", (dh["cooldown_until"],)).fetchone()
                if in_cool:
                    continue

        if kb and kb["strategy"] == "AVOID_BOUNCE" and (dh and (dh["perm_bounce_count"] or 0) >= 2):
            con.execute(
                "UPDATE cold_emails SET status='SKIPPED', delivery_status='PERMANENT_BOUNCE', error_msg='Knowledge Base: repeated permanent bounces' WHERE id=?",
                (row["id"],),
            )
            continue

        facts = []
        utility = 50.0
        if kb and kb["strategy"] == "AUTO_RESPONDER" or dom in fact_autos:
            utility -= 35.0
            facts.append("memory=auto_responder_downrank")
        if is_big_mnc(comp):
            utility += 22.0
            facts.append("big_mnc")
        if ckey in fresh_24h_companies:
            utility += 30.0
            facts.append("first_24h_referral_window")
        elif ckey in fresh_3d_companies:
            utility += 20.0
            facts.append("fresh_72h_referral_window")
        elif ckey in high_job_companies:
            utility += 15.0
            facts.append("active_open_role_referral")
        if kb and kb["hr_human_reply_count"] > 0:
            utility += 25.0
            facts.append("memory=human_responsive")
        if any(tok in em.split("@", 1)[0] for tok in ("ceo", "founder", "cto", "hiring-manager", "eng-hiring", "hiring")):
            utility += 14.0
            facts.append("hiring_manager_or_exec")
        elif any(em.startswith(p) for p in ("careers@", "jobs@", "recruiting@", "talent@", "hr@", "internship@")):
            utility += 10.0
            facts.append("direct_recruiting_alias")
        if row["source"] in ("HN Who's Hiring", "Company Leadership Page"):
            utility += 12.0
            facts.append("direct_team_contact")
        if dom in ("gmail.com", "yahoo.com", "outlook.com", "hotmail.com"):
            utility -= 10.0
            facts.append("webmail_domain")

        reason = (
            f"Utility {utility:.0f}: sending to {em} ({row['source']}) — "
            f"signals: {', '.join(facts) if facts else 'verified_domain'}."
        )
        scored.append((utility, row, reason, facts))

    con.commit()
    scored.sort(key=lambda item: (item[0], item[1]["id"]), reverse=True)
    chosen = scored[: min(max_per_run, limit_pool)]
    for utility, row, reason, facts in chosen:
        log_decision(
            con,
            "outreach",
            row["email"],
            row["company"] or "",
            "COLD_EMAIL_PRIORITIZE",
            utility,
            min(0.95, max(0.55, utility / 100.0)),
            reason,
            facts,
        )
    con.commit()
    return [(item[1], item[2]) for item in chosen]


def generate_strategic_brief(con=None) -> str:
    """Hybrid Model + Knowledge Agent intelligence: prioritize top <24h strike roles and resume keywords."""
    con = con or get_db()
    recent_brief = con.execute(
        """SELECT reasoning FROM decision_log
           WHERE decision='STRATEGIC_PLAN' AND created_at >= datetime('now', '-6 hours')
           ORDER BY id DESC LIMIT 1"""
    ).fetchone()
    if recent_brief:
        return recent_brief["reasoning"] or ""

    rows = con.execute(
        """SELECT job_id, company, title, description, score, status, created_at
           FROM applications
           WHERE status IN ('AWAITING_APPROVAL', 'APPLY_ON_SITE', 'NEEDS_MANUAL_CAPTCHA')
             AND COALESCE(score, 0) >= 60
           ORDER BY COALESCE(score, 0) DESC, id DESC LIMIT 80"""
    ).fetchall()
    profile = load_profile()
    fresh_targets = []
    skill_gaps: dict[str, int] = {}
    for r in rows:
        desc = r["description"] or ""
        if is_job_expired(desc, fallback_ts=r["created_at"], max_age_days=21):
            continue
        age = extract_job_age_days(desc, fallback_ts=r["created_at"])
        matched, extras = analyze_skill_match(r["title"] or "", desc, profile=profile)
        for ex in extras:
            skill_gaps[ex] = skill_gaps.get(ex, 0) + 1
        fresh_targets.append((
            0 if (age is not None and age <= 1) else (age if age is not None else 9),
            1 if is_big_mnc(r["company"] or "") else 0,
            int(r["score"] or 0),
            r["company"] or "",
            r["title"] or "",
            matched[:5],
        ))
    fresh_targets.sort(key=lambda x: (x[0], -x[1], -x[2]))
    top5 = fresh_targets[:5]
    top_gaps = [k for k, _ in sorted(skill_gaps.items(), key=lambda x: -x[1])[:4]]

    summary_txt = ""
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if api_key and top5:
        try:
            from groq import Groq

            lines = [f"- {t[3]} | {t[4]} (age={t[0]}d, mnc={t[1]}, score={t[2]}, skills={t[5]})" for t in top5]
            prompt = (
                "Analyze these top live engineering roles for candidate Ayush Saraswat (Java 21, Spring Boot, PostgreSQL 17, Docker, Python, Playwright).\n"
                + "\n".join(lines)
                + f"\nMost requested adjacent stack items in active JDs: {top_gaps}.\n"
                + 'Return JSON with one concise 1-sentence edge strategy ("strategy") focusing on first-24h speed and warm referrals.'
            )
            data = chat_json_with_fallback(Groq(api_key=api_key), prompt)
            summary_txt = (data.get("strategy") or "").strip()[:360]
        except Exception:
            summary_txt = ""

    if not summary_txt:
        lead = f"{top5[0][3]} ({top5[0][4]})" if top5 else "active <24h roles"
        gap_str = f" Key JD keywords to foreground: {', '.join(top_gaps)}." if top_gaps else ""
        summary_txt = f"First-24h Strike Mode: prioritize {lead} + warm hiring-manager referrals before early applicant queues close.{gap_str}"

    store_fact(con, "agent_model", "strategic_focus", summary_txt, 0.92, "hybrid_model")
    log_decision(
        con,
        "strategy",
        "daily_strike_plan",
        top5[0][3] if top5 else "Portfolio",
        "STRATEGIC_PLAN",
        95.0,
        0.92,
        summary_txt,
        [f"top_targets={len(top5)}", f"adjacent_skills={','.join(top_gaps)}"],
    )
    con.commit()
    return summary_txt
