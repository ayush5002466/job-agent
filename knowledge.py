import email
import imaplib
import json
import os
import re

from db import get_db
from job_utils import fix_mojibake, is_big_mnc, is_early_career
from otp_reader import _extract_body

BOUNCE_RE = re.compile(
    r"(?:550\s+5\.|recipient\s+address\s+rejected|address\s+not\s+found|message\s+blocked|undeliverable|mailer-daemon)",
    re.I,
)
AUTO_REPLY_RE = re.compile(
    r"(?:check\s+out\s+our\s+careers\s+page|ticket\s+created|jira|zendesk|servicenow|out\s+of\s+office|auto[- ]?reply|"
    r"do\s+not\s+reply|request\s+receipt|we\s+have\s+received\s+your\s+inquiry|deemed\s+export\s+license)",
    re.I,
)
POSITIVE_REPLY_RE = re.compile(
    r"(?:interview|shortlist|assessment|coding\s+challenge|schedule\s+a\s+call|speak\s+with\s+you|"
    r"resume\s+looks|next\s+steps|move\s+forward)",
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


def learn_from_gmail_inbox(con=None, max_messages: int = 25) -> dict[str, int]:
    """Read recent Gmail replies/bounces via IMAP and store real-world outcomes in the Knowledge Base."""
    user = os.getenv("GMAIL_USER", "").strip()
    password = os.getenv("GMAIL_APP_PASSWORD", "").strip()
    stats = {"bounces": 0, "auto_replies": 0, "human_replies": 0}
    if not user or not password:
        return stats

    con = con or get_db()
    known_emails = {
        r["email"].lower(): (r["id"], r["company"], r["domain"])
        for r in con.execute("SELECT id, email, company, domain FROM cold_emails").fetchall()
    }
    known_domains = {dom: (cid, comp) for _, (cid, comp, dom) in known_emails.items() if dom}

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

            # 1. Hard Bounce Detection
            if "mailer-daemon" in sender or BOUNCE_RE.search(combined):
                bounced_addrs = [e.lower() for e in EMAIL_IN_BODY_RE.findall(combined) if e.lower() in known_emails]
                for addr in bounced_addrs:
                    cid, comp, dom = known_emails[addr]
                    con.execute(
                        "UPDATE cold_emails SET status='FAILED', error_msg=? WHERE id=?",
                        ("Learned hard bounce via Gmail IMAP", cid),
                    )
                    store_fact(con, dom, "email_outcome", "hard_bounce", 0.98, "gmail_feedback")
                    store_fact(con, comp, "hr_inbox_behavior", f"bounced_{addr}", 0.95, "gmail_feedback")
                    stats["bounces"] += 1
                    log_decision(
                        con, "outreach", addr, comp, "LEARNED_BOUNCE", 0.0, 0.98,
                        f"Detected bounce for {addr} in Gmail inbox; marked domain {dom} as unsafe for future sends.",
                        [f"sender={sender[:60]}", "signal=bounce_550"],
                    )
                store_fact(con, "gmail_imap", "processed_msg", msg_key, 1.0, "gmail_feedback")
                continue

            # 2. Match reply domain to any contacted HR domain
            sender_emails = EMAIL_IN_BODY_RE.findall(sender)
            sender_dom = sender_emails[0].split("@", 1)[1].lower() if sender_emails and "@" in sender_emails[0] else ""
            matched_comp = None
            if sender_dom in known_domains:
                _, matched_comp = known_domains[sender_dom]
            else:
                for dom, (_, comp) in known_domains.items():
                    brand = dom.split(".")[0]
                    if len(brand) >= 5 and brand in sender.lower():
                        matched_comp = comp
                        sender_dom = dom
                        break

            if matched_comp:
                if AUTO_REPLY_RE.search(combined) or any(h in sender for h in ("noreply", "atlassian.net", "zendesk", "servicenow", "postmaster")):
                    store_fact(con, matched_comp, "hr_inbox_behavior", "auto_responder_ticket_or_portal", 0.92, "gmail_feedback")
                    store_fact(con, sender_dom, "email_outcome", "auto_responder", 0.92, "gmail_feedback")
                    stats["auto_replies"] += 1
                    log_decision(
                        con, "company", _norm_company(matched_comp), matched_comp, "LEARNED_AUTO_RESPONDER", 20.0, 0.92,
                        f"Gmail reply from {matched_comp} ({sender_dom}) is an automated helpdesk/portal redirect; down-ranking cold email priority.",
                        [f"sender={sender[:60]}", "signal=auto_responder"],
                    )
                else:
                    signal = "interview_signal" if POSITIVE_REPLY_RE.search(combined) else "human_replied"
                    store_fact(con, matched_comp, "hr_inbox_behavior", signal, 0.95, "gmail_feedback")
                    store_fact(con, sender_dom, "email_outcome", "human_response", 0.95, "gmail_feedback")
                    stats["human_replies"] += 1
                    log_decision(
                        con, "company", _norm_company(matched_comp), matched_comp, f"POSITIVE_{signal.upper()}", 95.0, 0.95,
                        f"Real human response received from {matched_comp} ({sender[:60]}): priority boosted in Knowledge Base.",
                        [f"subject={subj[:80]}", f"signal={signal}"],
                    )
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
        elif st_obj["hr_bounce"] >= 1 and st_obj["hr_sent"] == 0:
            strategy = "AVOID_BOUNCE"
            conf = 0.92
            belief = f"Previous email bounced/blocked ({st_obj['hr_bounce']}); skip cold outreach to domain."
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
    ckey = _norm_company(company)

    kb = con.execute("SELECT * FROM company_knowledge WHERE company_key=?", (ckey,)).fetchone()
    facts = []
    strategy = kb["strategy"] if kb else "EXPLORE"
    submitted_cnt = kb["submitted_count"] if kb else 0
    captcha_cnt = kb["captcha_count"] if kb else 0

    priority = score_val
    if is_early_career(title):
        priority += 15
        facts.append("early_career_match")
    if is_big_mnc(company):
        priority += 10
        facts.append("big_mnc")
    if re.search(r"\[Posted:\s*(?:Today|2026-12-\d{2})", desc, re.I):
        priority += 8
        facts.append("freshly_posted")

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
    """Reason over queued HR contacts using Company Knowledge & bounce history; skip bad domains & rank best."""
    queued = con.execute("SELECT * FROM cold_emails WHERE status='QUEUED' ORDER BY id ASC").fetchall()
    if not queued:
        return []

    kb_map = {
        r["company_key"]: r
        for r in con.execute("SELECT * FROM company_knowledge").fetchall()
    }
    fact_bounces = {
        r[0]
        for r in con.execute(
            "SELECT subject FROM knowledge_facts WHERE predicate='email_outcome' AND object='hard_bounce'"
        ).fetchall()
    }
    fact_autos = {
        r[0]
        for r in con.execute(
            "SELECT subject FROM knowledge_facts WHERE predicate='email_outcome' AND object='auto_responder'"
        ).fetchall()
    }
    high_job_companies = {
        _norm_company(r[0])
        for r in con.execute("SELECT DISTINCT company FROM applications WHERE COALESCE(score, 0) >= 80").fetchall()
        if r[0]
    }

    scored = []
    for row in queued:
        comp = fix_mojibake(row["company"] or "").strip()
        ckey = _norm_company(comp)
        dom = (row["domain"] or "").lower().strip()
        em = (row["email"] or "").lower().strip()
        kb = kb_map.get(ckey)

        if dom in fact_bounces or (kb and kb["strategy"] == "AVOID_BOUNCE"):
            con.execute(
                "UPDATE cold_emails SET status='SKIPPED', error_msg='Knowledge Base: avoided bounced/blocked domain' WHERE id=?",
                (row["id"],),
            )
            log_decision(
                con, "outreach", em, comp, "COLD_EMAIL_SKIP_BOUNCE", 0.0, 0.96,
                f"Skipped {em} because Knowledge Base records prior bounce on domain {dom}.",
                [f"domain={dom}", "fact=hard_bounce"],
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
        if ckey in high_job_companies:
            utility += 18.0
            facts.append("active_high_score_job")
        if kb and kb["hr_human_reply_count"] > 0:
            utility += 25.0
            facts.append("memory=human_responsive")
        if any(em.startswith(p) for p in ("careers@", "jobs@", "recruiting@", "talent@", "hr@", "internship@")):
            utility += 10.0
            facts.append("direct_recruiting_alias")
        if row["source"] == "HN Who's Hiring":
            utility += 12.0
            facts.append("source=hn_hiring_manager")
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
