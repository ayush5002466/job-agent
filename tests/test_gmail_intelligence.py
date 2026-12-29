from email.message import EmailMessage
import json
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

for mod_name in ("groq", "playwright", "playwright.sync_api", "playwright.async_api"):
    if mod_name not in sys.modules:
        m = types.ModuleType(mod_name)
        m.Groq = object
        m.sync_playwright = object
        m.async_playwright = object
        sys.modules[mod_name] = m

if "yaml" not in sys.modules:
    ym = types.ModuleType("yaml")
    ym.safe_load = lambda s: {
        "name": "Ayush Saraswat",
        "email": "ayushsaraswat861@gmail.com",
        "phone": "+919555171241",
        "links": {"github": "https://github.com/ayush5002466", "portfolio": "https://example.com"},
    }
    sys.modules["yaml"] = ym

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import cold_outreach
import db
import email_delivery
import knowledge
import notify
import worker


def _build_raw_email(
    *,
    msg_id: str,
    sender: str,
    to: str,
    subject: str,
    body: str,
    headers: dict[str, str] | None = None,
) -> bytes:
    msg = EmailMessage()
    msg["Message-ID"] = msg_id
    msg["From"] = sender
    msg["To"] = to
    msg["Subject"] = subject
    for k, v in (headers or {}).items():
        msg[k] = v
    msg.set_content(body)
    return msg.as_bytes()


class _MockIMAP:
    messages: list[bytes] = []

    def __init__(self, *a, **kw):
        pass

    def login(self, u, p):
        return "OK", [b"Logged in"]

    def select(self, mailbox, readonly=True):
        return "OK", [str(len(self.messages)).encode()]

    def search(self, ch, query):
        if not self.messages:
            return "OK", [b""]
        ids = " ".join(str(i + 1) for i in range(len(self.messages))).encode()
        return "OK", [ids]

    def fetch(self, mid_bytes, parts):
        idx = int(mid_bytes.decode()) - 1
        return "OK", [(b"1", self.messages[idx])]

    def logout(self):
        return "BYE", [b""]


class GmailIntelligenceRegressionTests(unittest.TestCase):
    def setUp(self):
        self.orig_cwd = os.getcwd()
        self.tmp_dir = tempfile.TemporaryDirectory()
        os.chdir(self.tmp_dir.name)
        Path("data").mkdir(parents=True, exist_ok=True)
        self.orig_db = db.DB
        db.DB = Path(self.tmp_dir.name) / "data" / "test_gmail.db"
        self.con = db.get_db()
        cold_outreach._ensure_tables(self.con)

        # Seed companies representing real inbox cases
        for cid, em, comp, dom in (
            (1, "ta-ops+noreply@purestorage.com", "Pure Storage", "purestorage.com"),
            (2, "hr@cloudflare.com", "Cloudflare", "cloudflare.com"),
            (3, "hr@rubrik.com", "Rubrik", "rubrik.com"),
            (4, "abel@nevrallab.com", "NeVRal Forensics Intelligence", "nevrallab.com"),
            (5, "jobs@stripe.com", "Stripe", "stripe.com"),
            (6, "recruiter@databricks.com", "Databricks", "databricks.com"),
        ):
            self.con.execute(
                "INSERT INTO cold_emails (id, email, company, domain, status, delivery_status) VALUES (?, ?, ?, ?, 'SENT', 'SENT_TO_GMAIL')",
                (cid, em, comp, dom),
            )
        self.con.execute(
            "INSERT INTO applications (job_id, company, title, url, status, score) VALUES ('j_stripe', 'Stripe', 'Software Engineer Intern', 'https://stripe.com/jobs/1', 'SUBMITTED', 95)"
        )
        self.con.commit()

    def tearDown(self):
        self.con.close()
        db.DB = self.orig_db
        os.chdir(self.orig_cwd)
        self.tmp_dir.cleanup()

    def test_1_stop_self_generated_email_loops_and_purge_polluted_history(self):
        # Insert simulated previously polluted self-loop rows into DB
        self.con.execute(
            """INSERT INTO gmail_responses (msg_key, sender, subject, company, category, requires_approval, status)
               VALUES ('<careeros.old1@gmail.com>', 'ayushsaraswat861@gmail.com', 'Job Agent: 2 Fresh MNC Openings', 'GM Technosys', 'FOLLOW_UP_REQUIRED', 1, 'NOTIFIED'),
                      ('<careeros.old2@gmail.com>', 'ayushsaraswat861@gmail.com', 'ACTION REQUIRED: 1 Recruiter Response', 'GM Technosys', 'FOLLOW_UP_REQUIRED', 1, 'NEW')"""
        )
        self.con.execute(
            "INSERT INTO knowledge_facts (subject, predicate, object, source) VALUES ('gmail.com', 'email_outcome', 'human_response', 'gmail_feedback')"
        )
        self.con.commit()

        # Feed incoming inbox with own self-sent notifications + CareerOS digests
        _MockIMAP.messages = [
            _build_raw_email(
                msg_id="<careeros.self1@gmail.com>",
                sender="Ayush Saraswat <ayushsaraswat861@gmail.com>",
                to="ayushsaraswat861@gmail.com",
                subject="ACTION REQUIRED: 1 Recruiter / Interview Response(s) Detected",
                body="[FOLLOW_UP_REQUIRED] Stripe — Interview link? https://stripe.com/jobs?jk=123",
                headers={"X-CareerOS-Internal": "1", "Auto-Submitted": "auto-generated"},
            ),
            _build_raw_email(
                msg_id="<6b2b80a1.digest@mx.google.com>",
                sender="ayushsaraswat861@gmail.com",
                to="ayushsaraswat861@gmail.com",
                subject="Job Agent: 2 Fresh MNC & High-Match Openings (Dec 23)",
                body="Fresh matches:\n- Study Palace - Java Developer Intern -> https://in.indeed.com/viewjob?jk=abc123",
            ),
        ]

        with patch.dict(os.environ, {"GMAIL_USER": "ayushsaraswat861@gmail.com", "GMAIL_APP_PASSWORD": "secret"}, clear=False), \
             patch("knowledge.imaplib.IMAP4_SSL", _MockIMAP), \
             patch.object(email_delivery, "send_via_gmail") as mock_send:
            stats = knowledge.learn_from_gmail_inbox(self.con)
            sent_alerts = notify.notify_recruiter_responses(self.con)

        self.assertEqual(stats["skipped_self"], 2)
        self.assertEqual(stats["human_replies"], 0)
        self.assertEqual(sent_alerts, 0)
        mock_send.assert_not_called()
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM gmail_responses").fetchone()[0], 0)
        self.assertEqual(
            self.con.execute("SELECT COUNT(*) FROM knowledge_facts WHERE subject='gmail.com'").fetchone()[0], 0
        )

    def test_2_automated_portal_redirects_acks_tickets_and_rejections_not_actionable(self):
        # Test real automated patterns from Gmail screenshots (Pure Storage, Cloudflare Zenny, Cloudflare Zendesk, Rubrik Jira, Abel NeVRal)
        _MockIMAP.messages = [
            _build_raw_email(
                msg_id="<pure1@purestorage.com>",
                sender="Global TA Ops <TA-Ops+noreply@purestorage.com>",
                to="ayushsaraswat861@gmail.com",
                subject="Application for Software/Backend Engineering Intern - Ayush Saraswat",
                body=(
                    "Thank you for your interest in Everpure!\n"
                    "- Interest in a role at Everpure: Please check out our careers page to view and apply to our open roles. "
                    "Should there be a fit, someone will reach out to you with next steps.\n"
                    "- Deemed Export License: If you received a rejection notice due to a deemed export license..."
                ),
                headers={"Auto-Submitted": "auto-generated", "Precedence": "bulk"},
            ),
            _build_raw_email(
                msg_id="<cf_zenny@cloudflare.com>",
                sender="Zenny (Cloudflare People Team) <noreply@cloudflare.com>",
                to="ayushsaraswat861@gmail.com",
                subject="Re: Software Engineering Intern",
                body="Hi there, Thank you for contacting Cloudflare! To explore and apply for all available roles, please visit our Careers Portal @ https://www.cloudflare.com/careers/jobs/.",
                headers={"Auto-Submitted": "auto-replied"},
            ),
            _build_raw_email(
                msg_id="<rubrik_jira@rubrik.atlassian.net>",
                sender="jira@rubrik.atlassian.net",
                to="ayushsaraswat861@gmail.com",
                subject="PS-29122 - Ticket Created in Rubrik People Services Desk",
                body="Thank you for contacting Rubrik Global People Services. We have received your inquiry/request and aim to respond within 1 business day.",
                headers={"Auto-Submitted": "auto-generated"},
            ),
            _build_raw_email(
                msg_id="<nevral_rej@nevrallab.com>",
                sender="NEVRAL NEVRAL <abel@nevrallab.com>",
                to="ayushsaraswat861@gmail.com",
                subject="Re: Software / Backend Engineering Intern",
                body="Thank you for your interest. We are not opening employed roles or internships at this time, so I cannot offer you a position.",
            ),
        ]

        with patch.dict(os.environ, {"GMAIL_USER": "ayushsaraswat861@gmail.com", "GMAIL_APP_PASSWORD": "secret"}, clear=False), \
             patch("knowledge.imaplib.IMAP4_SSL", _MockIMAP), \
             patch.object(email_delivery, "send_via_gmail") as mock_send:
            stats = knowledge.learn_from_gmail_inbox(self.con)
            knowledge.sync_knowledge_base(self.con, poll_gmail=False)
            sent_alerts = notify.notify_recruiter_responses(self.con)

        self.assertEqual(stats["human_replies"], 0)
        self.assertEqual(stats["portal_redirects"], 2)
        self.assertEqual(stats["auto_replies"], 1)
        self.assertEqual(stats["rejections"], 1)
        self.assertEqual(sent_alerts, 0)
        mock_send.assert_not_called()

        rows = {
            r["msg_key"]: dict(r)
            for r in self.con.execute("SELECT msg_key, category, requires_approval, suggested_reply, is_automated, is_human_actionable FROM gmail_responses").fetchall()
        }
        self.assertEqual(rows["<pure1@purestorage.com>"]["category"], "APPLICATION_PORTAL_REDIRECT")
        self.assertEqual(rows["<cf_zenny@cloudflare.com>"]["category"], "APPLICATION_PORTAL_REDIRECT")
        self.assertEqual(rows["<rubrik_jira@rubrik.atlassian.net>"]["category"], "AUTO_RESPONDER")
        self.assertEqual(rows["<nevral_rej@nevrallab.com>"]["category"], "AUTOMATED_REJECTION")
        for r in rows.values():
            self.assertEqual(r["requires_approval"], 0)
            self.assertEqual(r["suggested_reply"], "")
            self.assertEqual(r["is_automated"], 1)
            self.assertEqual(r["is_human_actionable"], 0)

        # Knowledge Brain MUST NOT mark Pure Storage, Cloudflare, Rubrik, or NeVRal as HUMAN_RESPONSIVE
        kbs = {
            r["company_key"]: dict(r)
            for r in self.con.execute("SELECT company_key, strategy, hr_human_reply_count, portal_redirect_count FROM company_knowledge").fetchall()
        }
        self.assertEqual(kbs["pure storage"]["strategy"], "PORTAL_REDIRECT_ONLY")
        self.assertEqual(kbs["pure storage"]["hr_human_reply_count"], 0)
        self.assertEqual(kbs["cloudflare"]["strategy"], "PORTAL_REDIRECT_ONLY")
        self.assertEqual(kbs["rubrik"]["strategy"], "AUTO_RESPONDER")
        self.assertEqual(kbs["nevral forensics intelligence"]["hr_human_reply_count"], 0)

    def test_3_genuine_human_responses_deduplication_and_extension_export(self):
        # Two messages in the same interview thread + 1 referral offer + 1 message with URL containing '?' (should be ack, NOT human review!)
        _MockIMAP.messages = [
            _build_raw_email(
                msg_id="<stripe_int_1@stripe.com>",
                sender="Sarah Recruiter <jobs@stripe.com>",
                to="ayushsaraswat861@gmail.com",
                subject="Interview Invitation - Backend Engineering Intern at Stripe",
                body="Hi Ayush, Can we schedule a 30-minute technical interview this week? Let me know your availability.",
            ),
            _build_raw_email(
                msg_id="<stripe_int_2@stripe.com>",
                sender="Sarah Recruiter <jobs@stripe.com>",
                to="ayushsaraswat861@gmail.com",
                subject="Re: Interview Invitation - Backend Engineering Intern at Stripe",
                body="Following up on slots for our interview this Thursday?",
                headers={"In-Reply-To": "<stripe_int_1@stripe.com>", "References": "<stripe_int_1@stripe.com>"},
            ),
            _build_raw_email(
                msg_id="<db_ref@databricks.com>",
                sender="Alex Engineer <recruiter@databricks.com>",
                to="ayushsaraswat861@gmail.com",
                subject="Re: Backend Intern Referral",
                body="Hi Ayush, your Spring Boot project looks solid. I would be happy to refer you to our university recruiting team!",
            ),
            _build_raw_email(
                msg_id="<url_q_ack@stripe.com>",
                sender="Stripe Recruiting <no-reply@greenhouse.io>",
                to="ayushsaraswat861@gmail.com",
                subject="Thank you for applying to Stripe",
                body="We received your application for Backend Intern. View status: https://stripe.com/jobs?gh_jid=999&utm=1",
                headers={"Auto-Submitted": "auto-generated"},
            ),
        ]

        with patch.dict(os.environ, {"GMAIL_USER": "ayushsaraswat861@gmail.com", "GMAIL_APP_PASSWORD": "secret"}, clear=False), \
             patch("knowledge.imaplib.IMAP4_SSL", _MockIMAP), \
             patch.object(email_delivery, "send_via_gmail", return_value=(True, "SENT_TO_GMAIL", "<ok@gmail.com>", "250 OK")) as mock_send:
            stats = knowledge.learn_from_gmail_inbox(self.con)
            knowledge.sync_knowledge_base(self.con, poll_gmail=False)
            alert_count_1 = notify.notify_recruiter_responses(self.con)
            # Second notification call must send 0 alerts (persistent NOTIFIED status + thread dedup)
            alert_count_2 = notify.notify_recruiter_responses(self.con)

        self.assertGreaterEqual(stats["interviews"], 1)
        self.assertEqual(stats["referrals"], 1)
        self.assertEqual(stats["skipped_duplicate_thread"], 1)
        self.assertEqual(alert_count_1, 2)
        self.assertEqual(alert_count_2, 0)
        self.assertEqual(mock_send.call_count, 1)

        # Verify sent alert email is internally tagged so it can never loop
        sent_msg = mock_send.call_args[0][1]
        self.assertEqual(sent_msg["X-CareerOS-Internal"], "1")
        self.assertEqual(sent_msg["Auto-Submitted"], "auto-generated")

        # Verify Stripe & Databricks are marked HUMAN_RESPONSIVE in Knowledge Brain
        kbs = {
            r["company_key"]: dict(r)
            for r in self.con.execute("SELECT company_key, strategy, hr_human_reply_count, interview_count, referral_count FROM company_knowledge").fetchall()
        }
        self.assertEqual(kbs["stripe"]["strategy"], "HUMAN_RESPONSIVE")
        self.assertGreaterEqual(kbs["stripe"]["interview_count"], 1)
        self.assertEqual(kbs["databricks"]["strategy"], "HUMAN_RESPONSIVE")
        self.assertEqual(kbs["databricks"]["referral_count"], 1)

        # Verify extension_jobs.json exposes recruiter_intel separating human actionable vs automated
        worker.export_extension_jobs()
        ext_data = json.loads(Path("data/extension_jobs.json").read_text(encoding="utf-8"))
        self.assertEqual(ext_data["recruiter_intel"]["human_actionable_count"], 2)
        self.assertGreaterEqual(ext_data["recruiter_intel"]["automated_count"], 1)

    def test_4_question_mark_in_url_never_triggers_review_while_real_human_question_does(self):
        # Newsletter / no-action mail with URL containing '?' -> UNKNOWN
        self.assertEqual(
            knowledge._classify_gmail_message(
                "updates@acme.io",
                "Application note",
                "Track link: https://acme.io/status?id=1234&ref=home",
                headers={"Precedence": "bulk"},
            ),
            "UNKNOWN",
        )
        # Real human reply with direct question -> HUMAN_RESPONSE_REQUIRING_REVIEW
        self.assertEqual(
            knowledge._classify_gmail_message(
                "hiring.lead@acme.io",
                "Re: Backend Engineering Intern",
                "Hi Ayush, thanks for your note. Are you available to relocate to Bengaluru for a 6-month internship starting June?",
            ),
            "HUMAN_RESPONSE_REQUIRING_REVIEW",
        )

    def test_5_unpaid_clarification_is_rejection_and_social_newsletters_ignored(self):
        # Unpaid Research Partner Program clarification starting with "Thank you for applying" -> AUTOMATED_REJECTION
        self.assertEqual(
            knowledge._classify_gmail_message(
                "NEVRAL NEVRAL <abel@nevrallab.com>",
                "Re: Software / Backend Engineering Intern",
                "Thank you for applying. One clarification about the program: it is not a paid position. Under the Research Partner Program...",
            ),
            "AUTOMATED_REJECTION",
        )
        # Unrelated social notifications, fintech privacy alerts & newsletters must NOT match tracked companies
        self.assertEqual(
            knowledge._match_company_from_message("LinkedIn", "notifications@linkedin.com", "Aryan reacted to this post", {}, {})[0],
            None,
        )
        self.assertEqual(
            knowledge._match_company_from_message("ZebPay", "no-reply@zebpay.com", "Update to ZebPay Privacy Policy", {}, {})[0],
            None,
        )
        self.assertEqual(
            knowledge._match_company_from_message("Nvidia", "news@nvidianews.nvidia.com", "Your December AI news: GTC 2027", {}, {})[0],
            None,
        )


if __name__ == "__main__":
    unittest.main()
