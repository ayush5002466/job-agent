from datetime import datetime, timezone
import email
from email.header import decode_header
from email.utils import parseaddr
import imaplib
import json
import os
import re

from db import get_db, record_event
from datetime import datetime, timezone
import email_delivery
from job_utils import (
    analyze_skill_match,
    chat_json_with_fallback,
    extract_job_age_days,
    fix_mojibake,
    get_company_classification,
    is_big_mnc,
    is_early_career,
    is_job_expired,
    load_profile,
)
from otp_reader import _extract_body

GMAIL_CATEGORIES = (
    "HUMAN_RECRUITER_RESPONSE",
    "INTERVIEW_INVITATION",
    "ASSESSMENT_INVITATION",
    "REFERRAL_OFFER",
    "REQUEST_FOR_INFORMATION",
    "APPLICATION_ACKNOWLEDGEMENT",
    "AUTOMATED_REJECTION",
    "APPLICATION_PORTAL_REDIRECT",
    "AUTO_RESPONDER",
    "DELIVERY_FAILURE",
    "HUMAN_RESPONSE_REQUIRING_REVIEW",
    "UNKNOWN",
)

ACTIONABLE_HUMAN_CATEGORIES = frozenset({
    "HUMAN_RECRUITER_RESPONSE",
    "INTERVIEW_INVITATION",
    "ASSESSMENT_INVITATION",
    "REFERRAL_OFFER",
    "REQUEST_FOR_INFORMATION",
    "HUMAN_RESPONSE_REQUIRING_REVIEW",
})

AUTOMATED_OR_NON_ACTIONABLE_CATEGORIES = frozenset({
    "APPLICATION_ACKNOWLEDGEMENT",
    "AUTOMATED_REJECTION",
    "APPLICATION_PORTAL_REDIRECT",
    "AUTO_RESPONDER",
    "DELIVERY_FAILURE",
    "UNKNOWN",
})

URL_STRIP_RE = re.compile(r"https?://\S+", re.I)
FREE_WEBMAIL_DOMAINS = frozenset({"gmail.com", "googlemail.com", "yahoo.com", "outlook.com", "hotmail.com", "icloud.com", "proton.me", "protonmail.com"})

BOUNCE_RE = re.compile(
    r"(?:550\s+5\.|450\s+4\.1\.1|recipient\s+address\s+rejected|address\s+not\s+found|message\s+blocked|undeliverable|"
    r"delivery\s+incomplete|temporary\s+problem\s+while\s+delivering|mailer-daemon|postmaster@)",
    re.I,
)
OPTOUT_RE = re.compile(
    r"(?:unsubscribe|remove\s+me\s+from|do\s+not\s+(?:email|contact)\s+me|stop\s+emailing|opt[- ]?out\s+of\s+future)",
    re.I,
)
INTERVIEW_RE = re.compile(
    r"(?:schedule\s+(?:an?\s+)?(?:interview|call|chat)|invite\s+you\s+to\s+(?:an?\s+)?interview|interview\s+invitation|"
    r"calendly\.com/\S+|interview\s+slots|next\s+round\s+interview|can\s+we\s+schedule\s+(?:a\s+)?(?:quick\s+)?(?:call|chat|interview)|"
    r"available\s+for\s+(?:an?\s+)?interview)",
    re.I,
)
ASSESSMENT_RE = re.compile(
    r"(?:coding\s+(?:challenge|test|assessment)|hackerrank|codesignal|codility|online\s+assessment|technical\s+assessment|take[- ]home\s+(?:test|assignment))",
    re.I,
)
REFERRAL_RE = re.compile(
    r"(?:happy\s+to\s+refer|submitted\s+your\s+referral|referral\s+link|refer\s+you\s+(?:to|for)|pass\s+your\s+(?:resume|profile|cv)\s+(?:along|to))",
    re.I,
)
PORTAL_REDIRECT_RE = re.compile(
    r"(?:please\s+(?:check\s+out|visit|explore|use|submit\s+via|apply\s+(?:on|at|via|through))\s+(?:our\s+)?(?:careers?\s+(?:page|portal|site)|jobs?\s+portal)|"
    r"to\s+explore\s+and\s+apply\s+for\s+(?:all\s+)?available\s+roles|"
    r"do\s+not\s+accept\s+applications?\s+(?:by|via)\s+email|deemed\s+export\s+license|"
    r"interest\s+in\s+a\s+role\s+at\s+\w+.*?(?:check\s+out|visit)\s+our\s+careers\s+page)",
    re.I | re.S,
)
INFO_REQ_RE = re.compile(
    r"(?:send\s+(?:us|me)\s+your|could\s+you\s+(?:please\s+)?share|what\s+is\s+your\s+(?:availability|expected|notice)|"
    r"expected\s+graduation|please\s+confirm\s+your|when\s+are\s+you\s+available|share\s+your\s+(?:resume|cv|availability|phone))",
    re.I,
)
ACK_RE = re.compile(
    r"(?:thank\s+you\s+for\s+applying|thanks\s+for\s+applying|application\s+(?:was\s+|has\s+been\s+)?received|"
    r"we\s+(?:have\s+)?received\s+your\s+application|reviewing\s+your\s+application)",
    re.I,
)
REJECTION_RE = re.compile(
    r"(?:unfortunately|not\s+(?:be\s+)?moving\s+forward|decided\s+not\s+to\s+proceed|other\s+candidates|unable\s+to\s+offer|"
    r"position\s+(?:has\s+been\s+filled|is\s+no\s+longer\s+open)|regret\s+to\s+inform|"
    r"not\s+(?:currently\s+)?(?:opening|hiring|offering)\s+(?:any\s+)?(?:employed\s+)?(?:roles|positions|internships)|"
    r"not\s+(?:a\s+)?paid\s+(?:position|role|internship)|unpaid\s+(?:position|role|collaboration)|research\s+partner\s+program|"
    r"cannot\s+offer\s+you\s+(?:a\s+)?(?:position|role|internship)|no\s+longer\s+accepting\s+applications)",
    re.I,
)
AUTO_REPLY_RE = re.compile(
    r"(?:ticket\s+created|request\s+receipt|delivered\s+by\s+zendesk|atlassian\.net|servicenow|freshdesk|"
    r"get\s+back\s+to\s+you\s+within\s+\d+[-–]\d+\s+(?:business\s+)?hours|out\s+of\s+office|"
    r"auto[- ]?reply|automatic\s+reply|automated\s+message|do\s+not\s+reply(?:\s+directly)?\s+to\s+this|"
    r"we\s+have\s+received\s+your\s+inquiry|thanks\s+for\s+reaching\s+out!\s*we'?ll\s+review\s+your\s+email)",
    re.I,
)
POSITIVE_REPLY_RE = re.compile(
    r"(?:shortlist(?:ed)?|speak\s+with\s+you|resume\s+looks\s+(?:great|strong|impressive)|"
    r"would\s+love\s+to\s+(?:chat|connect|speak)|love\s+to\s+interview|connect\s+with\s+(?:you|our\s+hiring))",
    re.I,
)
NOREPLY_SENDER_RE = re.compile(
    r"(?:no[-_.]?reply|donotreply|do[-_.]?not[-_.]?reply|mailer-daemon|postmaster|notifications?@|"
    r"atlassian\.net|zendesk\.com|servicenow\.com|freshdesk\.com|ta-ops\+noreply|careers-noreply|greenhouse\.io)",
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
               confidence = CASE WHEN excluded.confidence > knowledge_facts.confidence THEN excluded.confidence ELSE knowledge_facts.confidence END,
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


def _decode_mime_header(val: str) -> str:
    if not val:
        return ""
    parts = []
    for chunk, enc in decode_header(val):
        if isinstance(chunk, bytes):
            parts.append(chunk.decode(enc or "utf-8", errors="ignore"))
        else:
            parts.append(str(chunk))
    return "".join(parts)


def _bare_gmail(addr: str) -> str:
    em = (parseaddr(addr or "")[1] or addr or "").strip().lower()
    if "@" not in em:
        return em
    loc, dom = em.split("@", 1)
    if dom in ("gmail.com", "googlemail.com"):
        loc = loc.split("+", 1)[0].replace(".", "")
        dom = "gmail.com"
    return f"{loc}@{dom}"


def _extract_email_headers(msg) -> dict[str, str]:
    keys = (
        "Auto-Submitted",
        "Precedence",
        "List-ID",
        "List-Unsubscribe",
        "X-Autoreply",
        "X-Autorespond",
        "X-Auto-Response-Suppress",
        "X-Mailer",
        "Feedback-ID",
        "X-CareerOS-Internal",
        "X-CareerOS-Kind",
        "Thread-Index",
        "References",
        "In-Reply-To",
    )
    return {k: str(msg.get(k) or "").strip() for k in keys if msg.get(k)}


def _is_self_or_internal_email(sender: str, subj: str, user_email: str = "", headers: dict[str, str] | None = None, msg_id: str = "") -> bool:
    hdrs = {k.lower(): str(v).strip() for k, v in (headers or {}).items()}
    if hdrs.get("x-careeros-internal") or hdrs.get("x-careeros-kind"):
        return True
    if (msg_id or "").lower().startswith("<careeros."):
        return True
    sender_low = (sender or "").lower()
    # Delivery failures come from mailer-daemon / postmaster — never treat DSNs as self-sent
    if "mailer-daemon" in sender_low or "postmaster@" in sender_low:
        return False
    if re.match(r"^(?:Job Agent:|ACTION REQUIRED:|\[CareerOS\])", (subj or "").strip(), re.I):
        return True
    sender_em = (parseaddr(sender or "")[1] or "").strip().lower()
    if user_email and sender_em:
        if _bare_gmail(sender_em) == _bare_gmail(user_email):
            return True
    return False


def _compute_thread_key(msg, sender_em: str, subj: str) -> str:
    refs = (msg.get("References") or "").strip().split()
    in_reply = (msg.get("In-Reply-To") or "").strip()
    root_id = (refs[0] if refs else "") or in_reply or (msg.get("Message-ID") or "").strip()
    if root_id:
        return f"thr:{root_id[:120]}"
    base_subj = re.sub(r"^(?:re|fwd?)\s*:\s*", "", subj or "", flags=re.I).strip().lower()
    return f"sub:{sender_em}:{base_subj[:80]}"


def classify_email_intent(sender: str, subj: str, body: str, headers: dict[str, str] | None = None) -> tuple[str, dict]:
    """Multi-signal 12-class classifier distinguishing genuine recruiter engagement from automated mail."""
    hdrs = {k.lower(): str(v).strip().lower() for k, v in (headers or {}).items() if v}
    sender_low = (sender or "").lower()
    clean_body = URL_STRIP_RE.sub(" ", body or "")
    combined = f"{subj}\n{clean_body}"

    auto_submitted = hdrs.get("auto-submitted", "")
    precedence = hdrs.get("precedence", "")
    has_auto_header = bool(
        (auto_submitted and auto_submitted != "no")
        or precedence in ("bulk", "auto_reply", "junk", "list")
        or hdrs.get("list-id")
        or hdrs.get("list-unsubscribe")
        or hdrs.get("x-autoreply")
        or hdrs.get("x-autorespond")
        or hdrs.get("x-auto-response-suppress")
    )
    is_noreply_sender = bool(NOREPLY_SENDER_RE.search(sender_low))
    is_ticketing_sender = any(h in sender_low for h in ("atlassian.net", "zendesk", "servicenow", "freshdesk"))
    is_auto_signal = has_auto_header or is_noreply_sender or is_ticketing_sender

    signals = {
        "auto_header": has_auto_header,
        "noreply_sender": is_noreply_sender,
        "ticketing_sender": is_ticketing_sender,
    }

    # 1. Delivery Failure / Bounce (mailer-daemon, SMTP DSN, permanent or temporary)
    if (
        "mailer-daemon" in sender_low
        or "postmaster@" in sender_low
        or BOUNCE_RE.search(combined)
        or email_delivery.PERM_BOUNCE_RE.search(combined)
        or (email_delivery.TEMP_SMTP_ERROR_RE.search(combined) and ("delivery" in combined.lower() or "smtp" in combined.lower() or "bounce" in combined.lower()))
    ):
        return "DELIVERY_FAILURE", {**signals, "reason": "smtp_dsn_or_bounce"}

    # 2. Assessment Invitation (coding assessments often come from no-reply@ ATS/HackerRank)
    if ASSESSMENT_RE.search(combined) and not PORTAL_REDIRECT_RE.search(combined):
        return "ASSESSMENT_INVITATION", {**signals, "reason": "assessment_keyword"}

    # 3. Application Portal Redirect (Pure Storage / Cloudflare Zenny / career-page redirects)
    if PORTAL_REDIRECT_RE.search(combined):
        return "APPLICATION_PORTAL_REDIRECT", {**signals, "reason": "portal_redirect_phrase"}

    # 4. Automated or Firm Rejection (checked before ACK because rejections often open with "Thanks for applying/interest")
    if REJECTION_RE.search(combined):
        return "AUTOMATED_REJECTION", {**signals, "reason": "rejection_phrase"}

    # 5. Application Acknowledgement (ATS confirmation receipt)
    if ACK_RE.search(combined):
        return "APPLICATION_ACKNOWLEDGEMENT", {**signals, "reason": "application_ack"}

    # 6. Auto-Responder / Ticketing / Out-of-Office / Bulk Auto Headers without Interview/OA
    if AUTO_REPLY_RE.search(combined) or is_ticketing_sender:
        return "AUTO_RESPONDER", {**signals, "reason": "ticketing_or_autoresponder"}

    # 7. Genuine Interview Invitation (never auto-flagged from automated/bulk headers)
    if INTERVIEW_RE.search(combined) and not (has_auto_header or precedence == "list"):
        return "INTERVIEW_INVITATION", {**signals, "reason": "interview_schedule_phrase"}

    # 8. Genuine Referral Offer
    if REFERRAL_RE.search(combined) and not is_auto_signal:
        return "REFERRAL_OFFER", {**signals, "reason": "referral_offer_phrase"}

    # 9. Automated bulk/no-reply without specific interview/OA -> AUTO_RESPONDER or UNKNOWN
    if is_auto_signal:
        if hdrs.get("list-id") or precedence in ("bulk", "list"):
            return "UNKNOWN", {**signals, "reason": "bulk_mailing_list"}
        return "AUTO_RESPONDER", {**signals, "reason": "auto_header_or_noreply"}

    # 10. Request for Information from a human
    if INFO_REQ_RE.search(combined):
        return "REQUEST_FOR_INFORMATION", {**signals, "reason": "human_info_request"}

    # 11. Human Recruiter Response (non-automated positive engagement)
    if POSITIVE_REPLY_RE.search(combined):
        return "HUMAN_RECRUITER_RESPONSE", {**signals, "reason": "positive_human_engagement"}

    # 12. Human Response Requiring Review (real human reply containing genuine question outside URLs/footers)
    no_footer = "\n".join(
        ln for ln in clean_body[:900].splitlines()
        if not re.search(r"(?:unsubscribe|questions\?\s*visit|help\s+center|privacy\s+policy|do\s+not\s+reply)", ln, re.I)
    )
    if "?" in no_footer:
        return "HUMAN_RESPONSE_REQUIRING_REVIEW", {**signals, "reason": "human_question_in_reply"}

    return "UNKNOWN", {**signals, "reason": "no_actionable_signal"}


def _classify_gmail_message(sender: str, subj: str, body: str, headers: dict[str, str] | None = None) -> str:
    """Classify an incoming Gmail message into the 12 canonical CareerOS categories."""
    cat, _ = classify_email_intent(sender, subj, body, headers=headers)
    return cat


def _draft_suggested_reply(category: str, company: str, sender: str) -> str:
    """Draft an honest, grounded reply ONLY for genuine human categories (never sent automatically)."""
    if category == "INTERVIEW_INVITATION":
        return (
            f"Hello {company} Team,\n\n"
            f"Thank you for inviting me to interview! I am very excited about this opportunity and would be happy to share my available times (Kanpur, IST) or use your scheduling link.\n\n"
            f"Best regards,\nAyush Saraswat"
        )
    if category == "ASSESSMENT_INVITATION":
        return (
            f"Hello {company} Recruiting Team,\n\n"
            f"Thank you for sending the technical assessment! I have received the details and will complete it promptly within the given window.\n\n"
            f"Best regards,\nAyush Saraswat"
        )
    if category == "REFERRAL_OFFER":
        return (
            f"Hello,\n\n"
            f"Thank you very much for offering to refer me at {company}! I truly appreciate your help and support.\n\n"
            f"Best regards,\nAyush Saraswat"
        )
    if category in ("REQUEST_FOR_INFORMATION", "HUMAN_RECRUITER_RESPONSE", "HUMAN_RESPONSE_REQUIRING_REVIEW"):
        return (
            f"Hello {company} Team,\n\n"
            f"Thank you for getting back to me! Please let me know what additional details would be helpful—I am currently a 3rd-year B.Tech CSE (AI) student at PSIT, AKTU (graduating May 2028) based in Kanpur, India, and ready to join for an internship or graduate role.\n\n"
            f"Best regards,\nAyush Saraswat"
        )
    return ""


def cleanup_polluted_gmail_data(con, user_email: str = "") -> int:
    """Purge historical self-generated loop alerts and re-label false-positive human/company rows."""
    removed = 0
    cur = con.execute(
        """DELETE FROM gmail_responses
           WHERE lower(COALESCE(subject, '')) LIKE 'job agent:%'
              OR lower(COALESCE(subject, '')) LIKE 'action required:%'
              OR lower(COALESCE(subject, '')) LIKE '[careeros]%'
              OR (? != '' AND lower(COALESCE(sender, '')) LIKE ? AND category NOT IN ('DELIVERY_FAILURE'))""",
        (user_email.lower(), f"%{user_email.lower()}%"),
    )
    removed += cur.rowcount or 0
    con.execute(
        "DELETE FROM knowledge_facts WHERE source='gmail_feedback' AND subject IN ('gmail.com', 'gm technosys', 'googlemail.com', 'gm', 'cainc com', 'cainc.com', 'curriculum associates', 'nevral forensics intelligence nfi', 'nevrallab.com') AND object IN ('human_response', 'human_replied', 'interview_signal')"
    )
    con.execute(
        """DELETE FROM knowledge_facts
           WHERE source='gmail_feedback'
             AND object IN ('human_replied', 'human_response', 'interview_signal')
             AND subject NOT IN (
                 SELECT lower(trim(company)) FROM gmail_responses WHERE COALESCE(is_human_actionable, 0)=1 AND company IS NOT NULL
             )"""
    )
    # Remap legacy category names cleanly
    legacy_map = {
        "POSITIVE_RECRUITER_RESPONSE": "HUMAN_RECRUITER_RESPONSE",
        "INTERVIEW_INVITE": "INTERVIEW_INVITATION",
        "ASSESSMENT_INVITE": "ASSESSMENT_INVITATION",
        "REFERRAL_OFFERED": "REFERRAL_OFFER",
        "INFO_REQUESTED": "REQUEST_FOR_INFORMATION",
        "REJECTION": "AUTOMATED_REJECTION",
        "AUTOMATED_RESPONSE": "AUTO_RESPONDER",
        "HARD_BOUNCE": "DELIVERY_FAILURE",
        "IRRELEVANT": "UNKNOWN",
    }
    for old_cat, new_cat in legacy_map.items():
        con.execute("UPDATE gmail_responses SET category=? WHERE category=?", (new_cat, old_cat))
    # Any legacy FOLLOW_UP_REQUIRED with noreply or ticketing sender is NOT human actionable
    con.execute(
        """UPDATE gmail_responses
           SET category='AUTO_RESPONDER', requires_approval=0, is_automated=1, is_human_actionable=0, suggested_reply=''
           WHERE category='FOLLOW_UP_REQUIRED'
             AND (lower(COALESCE(sender, '')) LIKE '%noreply%' OR lower(COALESCE(sender, '')) LIKE '%no-reply%'
                  OR lower(COALESCE(sender, '')) LIKE '%atlassian.net%' OR lower(COALESCE(sender, '')) LIKE '%zendesk%')"""
    )
    con.execute(
        "UPDATE gmail_responses SET category='HUMAN_RESPONSE_REQUIRING_REVIEW' WHERE category='FOLLOW_UP_REQUIRED'"
    )
    con.execute(
        """UPDATE gmail_responses
           SET is_human_actionable = CASE WHEN category IN ('HUMAN_RECRUITER_RESPONSE','INTERVIEW_INVITATION','ASSESSMENT_INVITATION','REFERRAL_OFFER','REQUEST_FOR_INFORMATION','HUMAN_RESPONSE_REQUIRING_REVIEW') THEN 1 ELSE 0 END,
               is_automated = CASE WHEN category IN ('APPLICATION_ACKNOWLEDGEMENT','AUTOMATED_REJECTION','APPLICATION_PORTAL_REDIRECT','AUTO_RESPONDER','DELIVERY_FAILURE','UNKNOWN') THEN 1 ELSE 0 END"""
    )
    if removed:
        con.commit()
    return removed


def _extract_sender_domain(sender_em: str) -> str:
    if "@" not in (sender_em or ""):
        return ""
    dom = sender_em.split("@", 1)[1].lower().strip()
    parts = dom.split(".")
    if len(parts) >= 3 and parts[-2] in ("atlassian", "zendesk", "freshdesk", "greenhouse", "lever", "myworkday"):
        return dom
    return dom


NON_RECRUITING_MAIL_DOMAINS = frozenset({
    "linkedin.com", "e.linkedin.com", "facebookmail.com", "x.com", "twitter.com",
    "medium.com", "substack.com", "quora.com", "youtube.com", "zebpay.com",
    "amazon.in", "flipkart.com", "swiggy.in", "zomato.com", "paytm.com",
    "accounts.google.com", "google.com", "github.com", "coursera.org", "udemy.com",
    "nvidianews.nvidia.com", "nvidia.com",
})


def _match_company_from_message(sender_decoded: str, sender_em: str, subj: str, known_domains: dict, app_companies: dict) -> tuple[str | None, str]:
    sender_dom = sender_em.split("@", 1)[1].lower() if "@" in sender_em else ""
    if sender_dom in NON_RECRUITING_MAIL_DOMAINS:
        # Never treat social notifications, newsletters, or personal app alerts as tracked company responses
        return None, sender_dom
    if sender_dom and sender_dom not in FREE_WEBMAIL_DOMAINS:
        if sender_dom in known_domains:
            return known_domains[sender_dom][1], sender_dom
        # Handle ticketing subdomains such as jira@rubrik.atlassian.net -> rubrik
        sub_prefix = sender_dom.split(".")[0]
        if len(sub_prefix) >= 3:
            for dom, (_, comp) in known_domains.items():
                if dom.split(".")[0] == sub_prefix:
                    return comp, sender_dom
            if sub_prefix in app_companies:
                return app_companies[sub_prefix][0]["company"], sender_dom

    # Match explicit whole-word company name (>=3 chars) ONLY in decoded From display name + Subject
    header_hay = f"{sender_decoded} {subj}".lower()
    best_comp = None
    best_len = 0
    for ckey, rows_list in app_companies.items():
        if len(ckey) >= 3 and len(ckey) > best_len:
            if re.search(rf"(?<![a-z0-9]){re.escape(ckey)}(?![a-z0-9])", header_hay):
                best_comp = rows_list[0]["company"]
                best_len = len(ckey)
    if best_comp:
        return best_comp, sender_dom
    return None, sender_dom


def learn_from_gmail_inbox(con=None, max_messages: int = 40) -> dict[str, int]:
    """Monitor Gmail IMAP safely: ignore self-loops, classify into 12 categories, dedupe threads, draft only genuine human replies."""
    user = os.getenv("GMAIL_USER", "").strip()
    password = os.getenv("GMAIL_APP_PASSWORD", "").strip()
    stats = {
        "bounces": 0,
        "auto_replies": 0,
        "portal_redirects": 0,
        "human_replies": 0,
        "interviews": 0,
        "assessments": 0,
        "referrals": 0,
        "acks": 0,
        "rejections": 0,
        "skipped_self": 0,
        "skipped_duplicate_thread": 0,
    }
    if not user or not password:
        return stats

    con = con or get_db()
    cleanup_polluted_gmail_data(con, user_email=user)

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
        processed_threads = {
            (r[0], r[1])
            for r in con.execute(
                "SELECT thread_id, category FROM gmail_responses WHERE thread_id IS NOT NULL AND thread_id != ''"
            ).fetchall()
        }
        latest_msg_key = ""

        for mid_bytes in reversed(msg_ids):
            mid = mid_bytes.decode("ascii", errors="ignore")
            f_res, msg_data = mail.fetch(mid_bytes, "(RFC822)")
            if f_res != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                continue
            msg = email.message_from_bytes(msg_data[0][1])
            msg_key = (msg.get("Message-ID") or f"uid_{mid}").strip()[:120]
            if not latest_msg_key:
                latest_msg_key = msg_key
            if msg_key in processed:
                continue

            sender_raw = msg.get("From") or ""
            sender_decoded = _decode_mime_header(sender_raw)
            sender_em = (parseaddr(sender_decoded)[1] or parseaddr(sender_raw)[1] or "").strip().lower()
            subj = _decode_mime_header(msg.get("Subject") or "")
            headers = _extract_email_headers(msg)

            # 0. STRICT SELF-LOOP FILTER: never ingest own sent emails or CareerOS internal notifications
            if _is_self_or_internal_email(sender_decoded, subj, user_email=user, headers=headers, msg_id=msg_key):
                stats["skipped_self"] += 1
                store_fact(con, "gmail_imap", "processed_msg", msg_key, 1.0, "gmail_feedback")
                processed.add(msg_key)
                continue

            body = _extract_body(msg)[:3500]
            combined = f"{subj}\n{body}"
            cat, sig = classify_email_intent(sender_decoded, subj, body, headers=headers)
            thread_id = _compute_thread_key(msg, sender_em, subj)

            # 1. Opt-out / Unsubscribe enforcement
            if OPTOUT_RE.search(combined) and "mailer-daemon" not in sender_em:
                if sender_em:
                    con.execute("INSERT OR IGNORE INTO email_optouts (pattern, reason) VALUES (?, ?)", (sender_em, f"Opt-out reply: {subj[:80]}"))
                sender_dom = sender_em.split("@", 1)[1] if "@" in sender_em else ""
                if sender_dom and sender_dom not in FREE_WEBMAIL_DOMAINS:
                    con.execute("INSERT OR IGNORE INTO email_optouts (pattern, reason) VALUES (?, ?)", (sender_dom, f"Domain opt-out: {subj[:80]}"))
                    con.execute("UPDATE cold_emails SET status='SKIPPED', error_msg='Recipient opted out' WHERE domain=?", (sender_dom,))
                store_fact(con, "gmail_imap", "processed_msg", msg_key, 1.0, "gmail_feedback")
                processed.add(msg_key)
                continue

            # 2. Delivery Failure / Bounce (DSN): Distinguish Temporary Failures (111 / Delivery incomplete) vs Permanent Bounces
            if cat == "DELIVERY_FAILURE":
                is_perm = bool(email_delivery.PERM_BOUNCE_RE.search(combined)) and not bool(
                    email_delivery.TEMP_SMTP_ERROR_RE.search(combined) and not email_delivery.PERM_BOUNCE_RE.search(combined)
                )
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
                    elif is_perm or True:
                        con.execute(
                            "UPDATE cold_emails SET status='FAILED', delivery_status='PERMANENT_BOUNCE', last_error_code='PERMANENT_BOUNCE', error_msg=? WHERE id=?",
                            ("Learned hard bounce via Gmail IMAP", cid),
                        )
                        email_delivery.record_domain_outcome(con, dom, "PERMANENT_BOUNCE", combined[:180])
                        email_delivery.log_delivery_event(con, cid, addr, dom, "PERMANENT_BOUNCE", 1, None, "PERMANENT_BOUNCE", "Permanent bounce detected in Gmail")
                        store_fact(con, addr, "email_outcome", "invalid_address", 0.98, "gmail_feedback")
                        store_fact(con, comp, "hr_inbox_behavior", f"bounced_{addr}", 0.95, "gmail_feedback")
                        stats["bounces"] += 1
                        log_decision(con, "outreach", addr, comp, "LEARNED_BOUNCE", 0.0, 0.98, f"Permanent bounce for single address {addr} (domain {dom} kept open unless multiple permanent bounces).", ["signal=perm_bounce"])
                store_fact(con, "gmail_imap", "processed_msg", msg_key, 1.0, "gmail_feedback")
                processed.add(msg_key)
                continue

            # 3. Match company safely via domain / sender / subject (NEVER arbitrary body substrings)
            matched_comp, sender_dom = _match_company_from_message(sender_decoded, sender_em, subj, known_domains, app_companies)
            if not matched_comp or cat == "UNKNOWN":
                store_fact(con, "gmail_imap", "processed_msg", msg_key, 1.0, "gmail_feedback")
                processed.add(msg_key)
                continue

            if (thread_id, cat) in processed_threads:
                stats["skipped_duplicate_thread"] += 1
                store_fact(con, "gmail_imap", "processed_msg", msg_key, 1.0, "gmail_feedback")
                processed.add(msg_key)
                continue

            ck = _norm_company(matched_comp)
            linked_rows = app_companies.get(ck, [])
            target_app = next((r for r in linked_rows if r["status"] in ("SUBMITTED", "ACKNOWLEDGED", "ASSESSMENT")), linked_rows[0] if linked_rows else None)
            linked_job_id = target_app["job_id"] if target_app else None

            # Update mail delivery status honestly (automated replies confirm domain mail server received mail,
            # while status='REPLIED' is ONLY set for genuine human recruiter engagement!)
            is_human_actionable = cat in ACTIONABLE_HUMAN_CATEGORIES
            if sender_dom and sender_dom not in FREE_WEBMAIL_DOMAINS:
                if is_human_actionable or cat == "AUTOMATED_REJECTION":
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

            if cat == "AUTO_RESPONDER":
                store_fact(con, matched_comp, "hr_inbox_behavior", "auto_responder_ticket_or_portal", 0.92, "gmail_feedback")
                if sender_dom:
                    store_fact(con, sender_dom, "email_outcome", "auto_responder", 0.92, "gmail_feedback")
                stats["auto_replies"] += 1
            elif cat == "APPLICATION_PORTAL_REDIRECT":
                store_fact(con, matched_comp, "hr_inbox_behavior", "portal_redirect", 0.95, "gmail_feedback")
                if sender_dom:
                    store_fact(con, sender_dom, "email_outcome", "portal_redirect", 0.95, "gmail_feedback")
                stats["portal_redirects"] += 1
            elif cat == "APPLICATION_ACKNOWLEDGEMENT":
                store_fact(con, matched_comp, "hr_inbox_behavior", "application_acknowledgement", 0.92, "gmail_feedback")
                stats["acks"] += 1
                if target_app and target_app["status"] == "SUBMITTED":
                    con.execute("UPDATE applications SET status='ACKNOWLEDGED', updated_at=CURRENT_TIMESTAMP WHERE job_id=?", (linked_job_id,))
                    record_event(con, linked_job_id, "ACKNOWLEDGED", f"Email confirmation: {subj[:120]}", source="gmail")
            elif cat == "ASSESSMENT_INVITATION":
                stats["assessments"] += 1
                store_fact(con, matched_comp, "hr_inbox_behavior", "assessment_signal", 0.96, "gmail_feedback")
                if target_app:
                    con.execute("UPDATE applications SET status='ASSESSMENT', updated_at=CURRENT_TIMESTAMP WHERE job_id=?", (linked_job_id,))
                    record_event(con, linked_job_id, "ASSESSMENT", f"Assessment invite: {subj[:120]}", source="gmail")
            elif cat == "INTERVIEW_INVITATION":
                stats["interviews"] += 1
                stats["human_replies"] += 1
                store_fact(con, matched_comp, "hr_inbox_behavior", "interview_signal", 0.98, "gmail_feedback")
                if target_app:
                    con.execute("UPDATE applications SET status='INTERVIEW', updated_at=CURRENT_TIMESTAMP WHERE job_id=?", (linked_job_id,))
                    record_event(con, linked_job_id, "INTERVIEW", f"Interview invite: {subj[:120]}", source="gmail")
            elif cat == "REFERRAL_OFFER":
                stats["referrals"] += 1
                stats["human_replies"] += 1
                store_fact(con, matched_comp, "hr_inbox_behavior", "referral_offered", 0.97, "gmail_feedback")
            elif cat == "AUTOMATED_REJECTION":
                stats["rejections"] += 1
                store_fact(con, matched_comp, "hr_inbox_behavior", "rejection_signal", 0.93, "gmail_feedback")
                if target_app and target_app["status"] in ("SUBMITTED", "ACKNOWLEDGED", "ASSESSMENT"):
                    con.execute("UPDATE applications SET status='REJECTED', updated_at=CURRENT_TIMESTAMP WHERE job_id=?", (linked_job_id,))
                    record_event(con, linked_job_id, "REJECTED", f"Email rejection: {subj[:120]}", source="gmail")
            elif cat in ("HUMAN_RECRUITER_RESPONSE", "REQUEST_FOR_INFORMATION", "HUMAN_RESPONSE_REQUIRING_REVIEW"):
                stats["human_replies"] += 1
                store_fact(con, matched_comp, "hr_inbox_behavior", "human_replied", 0.95, "gmail_feedback")
                if sender_dom:
                    store_fact(con, sender_dom, "email_outcome", "human_response", 0.95, "gmail_feedback")

            requires_approval = 1 if is_human_actionable else 0
            suggested = _draft_suggested_reply(cat, matched_comp, sender_decoded) if requires_approval else ""
            hdr_sum = json.dumps(sig, ensure_ascii=False)[:220]
            con.execute(
                """INSERT OR IGNORE INTO gmail_responses
                   (msg_key, sender, subject, company, job_id, category, summary, suggested_reply,
                    requires_approval, status, thread_id, is_automated, is_human_actionable, headers_summary)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'NEW', ?, ?, ?, ?)""",
                (
                    msg_key,
                    sender_decoded[:160],
                    subj[:200],
                    matched_comp,
                    linked_job_id,
                    cat,
                    URL_STRIP_RE.sub("[link]", body)[:280].replace("\n", " "),
                    suggested,
                    requires_approval,
                    thread_id,
                    0 if is_human_actionable else 1,
                    1 if is_human_actionable else 0,
                    hdr_sum,
                ),
            )
            processed_threads.add((thread_id, cat))
            if requires_approval:
                log_decision(con, "gmail", msg_key, matched_comp, cat, 98.0, 0.95, f"{cat}: {subj[:120]}", [f"job_id={linked_job_id or 'outreach'}"])

            store_fact(con, "gmail_imap", "processed_msg", msg_key, 1.0, "gmail_feedback")
            processed.add(msg_key)

        if latest_msg_key:
            con.execute(
                """INSERT INTO gmail_checkpoints (account, last_msg_id, updated_at)
                   VALUES (?, ?, CURRENT_TIMESTAMP)
                   ON CONFLICT(account) DO UPDATE SET last_msg_id=excluded.last_msg_id, updated_at=CURRENT_TIMESTAMP""",
                (user, latest_msg_key),
            )
        con.commit()
        mail.logout()
    except Exception as e:
        print(f"Knowledge Gmail sync skipped: {e}")

    return stats


def sync_knowledge_base(con=None, poll_gmail: bool = True) -> int:
    """Aggregate episodic outcomes across jobs, cold outreach, and Gmail feedback into company_knowledge."""
    own_con = con is None
    con = con or get_db()
    try:
        return _sync_knowledge_base_body(con, poll_gmail=poll_gmail)
    finally:
        if own_con:
            con.close()


def _sync_knowledge_base_body(con, poll_gmail: bool = True) -> int:
    if poll_gmail:
        learn_from_gmail_inbox(con)
    else:
        cleanup_polluted_gmail_data(con, user_email=os.getenv("GMAIL_USER", "").strip())

    app_rows = con.execute(
        "SELECT company, url, status, score FROM applications WHERE company IS NOT NULL AND company != ''"
    ).fetchall()
    cold_rows = con.execute(
        "SELECT company, domain, email, status, error_msg FROM cold_emails"
    ).fetchall()
    fact_rows = con.execute(
        "SELECT subject, predicate, object, confidence FROM knowledge_facts"
    ).fetchall()
    gmail_rows = con.execute(
        "SELECT company, category, is_human_actionable FROM gmail_responses"
    ).fetchall()

    facts_by_subj: dict[str, list[tuple[str, str, float]]] = {}
    for fr in fact_rows:
        facts_by_subj.setdefault(fr["subject"], []).append((fr["predicate"], fr["object"], fr["confidence"]))

    gmail_by_comp: dict[str, dict[str, int]] = {}
    for gr in gmail_rows:
        ck = _norm_company(gr["company"] or "")
        bucket = gmail_by_comp.setdefault(ck, {"human": 0, "auto": 0, "portal": 0, "ack": 0, "interview": 0, "referral": 0, "rejected": 0})
        cat = gr["category"] or ""
        if cat in ACTIONABLE_HUMAN_CATEGORIES:
            bucket["human"] += 1
        if cat == "INTERVIEW_INVITATION":
            bucket["interview"] += 1
        elif cat == "REFERRAL_OFFER":
            bucket["referral"] += 1
        elif cat == "APPLICATION_PORTAL_REDIRECT":
            bucket["portal"] += 1
        elif cat == "APPLICATION_ACKNOWLEDGEMENT":
            bucket["ack"] += 1
        elif cat == "AUTOMATED_REJECTION":
            bucket["rejected"] += 1
        elif cat == "AUTO_RESPONDER":
            bucket["auto"] += 1

    comp_stats: dict[str, dict] = {}
    def _new_entry(name: str, dom: str = "") -> dict:
        return {
            "name": name,
            "domain": dom,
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
            "portal_redirects": 0,
            "acks": 0,
            "interviews": 0,
            "referrals": 0,
        }

    for r in app_rows:
        comp_name = fix_mojibake(r["company"] or "").strip()
        key = _norm_company(comp_name)
        entry = comp_stats.setdefault(key, _new_entry(comp_name))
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
        entry = comp_stats.setdefault(key, _new_entry(comp_name, cr["domain"] or ""))
        if cr["domain"] and not entry["domain"] and cr["domain"] != "invalid-encoded":
            entry["domain"] = cr["domain"]
        if cr["status"] in ("SENT", "REPLIED"):
            entry["hr_sent"] += 1
        elif cr["status"] == "FAILED":
            entry["hr_bounce"] += 1

    updated = 0
    for key, st_obj in comp_stats.items():
        dom = st_obj["domain"]
        gb = gmail_by_comp.get(key)
        if gb:
            st_obj["hr_human"] = gb["human"]
            st_obj["hr_auto"] = gb["auto"]
            st_obj["portal_redirects"] = gb["portal"]
            st_obj["acks"] = gb["ack"]
            st_obj["interviews"] = gb["interview"]
            st_obj["referrals"] = gb["referral"]
            st_obj["rejected"] = max(st_obj["rejected"], gb["rejected"])
        else:
            comp_facts = facts_by_subj.get(key, []) + (facts_by_subj.get(dom, []) if dom else [])
            for pred, obj, _ in comp_facts:
                if pred == "hr_inbox_behavior" and obj == "auto_responder_ticket_or_portal":
                    st_obj["hr_auto"] += 1
                elif pred == "hr_inbox_behavior" and obj == "portal_redirect":
                    st_obj["portal_redirects"] += 1
                elif pred == "hr_inbox_behavior" and obj == "application_acknowledgement":
                    st_obj["acks"] += 1
                elif pred == "hr_inbox_behavior" and obj in ("human_replied", "interview_signal", "referral_offered"):
                    st_obj["hr_human"] += 1
                elif pred == "email_outcome" and "hard_bounce" in obj:
                    st_obj["hr_bounce"] += 1

        primary_ats = max(st_obj["ats_counts"].items(), key=lambda x: x[1])[0] if st_obj["ats_counts"] else "direct_email"
        avg_score = round(sum(st_obj["scores"]) / len(st_obj["scores"]), 1) if st_obj["scores"] else 0.0
        mnc_flag = 1 if is_big_mnc(st_obj["name"]) else 0

        # Symbolic strategy deduction (strict separation: automated acks/redirects NEVER mark HUMAN_RESPONSIVE)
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
            conf = 0.96
            belief = f"Genuine human recruiter engaged ({st_obj['hr_human']} human reply, {st_obj['interviews']} interview, {st_obj['referrals']} referral); prioritize direct follow-up."
        elif st_obj["portal_redirects"] >= 1:
            strategy = "PORTAL_REDIRECT_ONLY"
            conf = 0.93
            belief = f"Cold email inbox redirects to official careers portal ({st_obj['portal_redirects']} redirects); apply via extension instead of retrying inbox."
        elif st_obj["hr_auto"] >= 1 or st_obj["acks"] >= 1:
            strategy = "AUTO_RESPONDER"
            conf = 0.90
            belief = f"Automated ticketing/acknowledgement inbox (acks={st_obj['acks']}, auto={st_obj['hr_auto']}); not human recruiter engagement."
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
                   hr_human_reply_count, portal_redirect_count, ack_count, interview_count, referral_count,
                   strategy, confidence, belief_summary, updated_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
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
                   portal_redirect_count = excluded.portal_redirect_count,
                   ack_count = excluded.ack_count,
                   interview_count = excluded.interview_count,
                   referral_count = excluded.referral_count,
                   strategy = excluded.strategy,
                   confidence = excluded.confidence,
                   belief_summary = excluded.belief_summary,
                   updated_at = CURRENT_TIMESTAMP""",
            (
                key, st_obj["name"], dom, primary_ats, mnc_flag,
                st_obj["total_jobs"], st_obj["submitted"], st_obj["captcha"], st_obj["failed"], st_obj["rejected"],
                avg_score, st_obj["hr_sent"], st_obj["hr_bounce"], st_obj["hr_auto"], st_obj["hr_human"],
                st_obj["portal_redirects"], st_obj["acks"], st_obj["interviews"], st_obj["referrals"],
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

    cls = get_company_classification(company, url=url)
    tier = cls["priority_tier"]
    tier_boost = {"P0": 30.0, "P1": 22.0, "P2": 10.0, "P3": 0.0, "P4": -5.0}.get(tier, 0.0)
    priority = score_val + tier_boost
    facts = [f"tier={tier}"]
    matched_skills, _ = analyze_skill_match(title, desc)
    if matched_skills:
        priority += min(12.0, len(matched_skills) * 2.0)
        facts.append(f"skills={len(matched_skills)}")
    if is_early_career(title):
        priority += 15
        facts.append("early_career_match")
    if cls["is_mnc"]:
        facts.append("big_mnc")
    pub_ts = job_row["published_at"] if "published_at" in job_row.keys() else None
    age_days = extract_job_age_days(desc, fallback_ts=pub_ts)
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
    now_utc_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    raw_queued = con.execute(
        """SELECT * FROM cold_emails
           WHERE status='QUEUED'
           ORDER BY COALESCE(retry_count, 0) ASC, id ASC"""
    ).fetchall()
    queued = []
    for r in raw_queued:
        nr = r["next_retry_at"] if "next_retry_at" in r.keys() else None
        gr = r["gmail_retry_until"] if "gmail_retry_until" in r.keys() else None
        if nr and str(nr).replace("T", " ").rstrip("Z")[:19] > now_utc_str:
            continue
        if gr and str(gr).replace("T", " ").rstrip("Z")[:19] > now_utc_str:
            continue
        queued.append(r)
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
            "SELECT subject FROM knowledge_facts WHERE predicate='email_outcome' AND object IN ('auto_responder', 'portal_redirect')"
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
                cd_norm = str(dh["cooldown_until"]).replace("T", " ").rstrip("Z")[:19]
                if cd_norm > now_utc_str:
                    continue

        if kb and kb["strategy"] == "AVOID_BOUNCE" and (dh and (dh["perm_bounce_count"] or 0) >= 2):
            con.execute(
                "UPDATE cold_emails SET status='SKIPPED', delivery_status='PERMANENT_BOUNCE', error_msg='Knowledge Base: repeated permanent bounces' WHERE id=?",
                (row["id"],),
            )
            continue

        facts = []
        utility = 50.0
        if kb and kb["strategy"] in ("AUTO_RESPONDER", "PORTAL_REDIRECT_ONLY") or dom in fact_autos:
            utility -= 35.0
            facts.append("memory=auto_or_portal_downrank")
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
