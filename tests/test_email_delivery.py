from email.message import EmailMessage
from pathlib import Path
import smtplib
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
        "phone": "+919555171241",
        "links": {
            "github": "https://github.com/ayush5002466",
            "portfolio": "https://my-portfolio-six-theta-yil8fepa0s.vercel.app/",
        },
    }
    sys.modules["yaml"] = ym

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import db
import cold_outreach
import email_delivery
import knowledge


class EmailDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.tmp_db = Path(self.tmp_dir.name) / "test_email.db"
        self.orig_db = db.DB
        db.DB = self.tmp_db
        self.con = db.get_db()
        cold_outreach._ensure_tables(self.con)
        email_delivery._MX_MEM_CACHE.clear()

    def tearDown(self):
        self.con.close()
        db.DB = self.orig_db
        self.tmp_dir.cleanup()

    def _insert_cold(self, email: str, company: str, status: str = "QUEUED", delivery_status: str = "QUEUED") -> int:
        dom = email.split("@", 1)[1]
        self.con.execute(
            """INSERT INTO cold_emails (email, company, domain, role_focus, source, status, delivery_status)
               VALUES (?, ?, ?, 'Backend Intern', 'Test', ?, ?)""",
            (email, company, dom, status, delivery_status),
        )
        self.con.commit()
        return self.con.execute("SELECT id FROM cold_emails WHERE email=?", (email,)).fetchone()[0]

    def test_1_and_2_multiple_vs_single_domain_failure_isolation(self):
        cid1 = self._insert_cold("bad@wdc.com", "Western Digital")
        cid2 = self._insert_cold("good.hr@wdc.com", "Western Digital")
        cid3 = self._insert_cold("hr@razorpay.com", "Razorpay")
        # Mark wdc.com MX healthy
        self.con.execute("INSERT INTO email_domains (domain, has_mx, dns_ok) VALUES ('wdc.com', 1, 1)")
        self.con.execute("INSERT INTO email_domains (domain, has_mx, dns_ok) VALUES ('razorpay.com', 1, 1)")

        # One permanent bounce at wdc.com should invalidate ONLY bad@wdc.com, NOT good.hr@wdc.com or razorpay.com
        self.con.execute("UPDATE cold_emails SET status='FAILED', delivery_status='PERMANENT_BOUNCE' WHERE id=?", (cid1,))
        email_delivery.record_domain_outcome(self.con, "wdc.com", "PERMANENT_BOUNCE", "550 5.1.1 user unknown")
        knowledge.store_fact(self.con, "bad@wdc.com", "email_outcome", "invalid_address", 0.98, "test")
        self.con.commit()

        selected = [r[0]["email"] for r in knowledge.select_outreach_targets(self.con, max_per_run=5, limit_pool=10)]
        self.assertIn("good.hr@wdc.com", selected)
        self.assertIn("hr@razorpay.com", selected)
        self.assertNotIn("bad@wdc.com", selected)

        # Two domains failing with temp errors -> tracked independently without marking recipients invalid
        email_delivery.record_domain_outcome(self.con, "alpha-fail.io", "SMTP_CONNECTION_REFUSED", "connect error (111)")
        email_delivery.record_domain_outcome(self.con, "beta-fail.io", "TEMPORARY_DELIVERY_FAILURE", "450 try again")
        self.con.commit()
        a = self.con.execute("SELECT smtp_refused_count, perm_bounce_count FROM email_domains WHERE domain='alpha-fail.io'").fetchone()
        b = self.con.execute("SELECT temp_failure_count, perm_bounce_count FROM email_domains WHERE domain='beta-fail.io'").fetchone()
        self.assertEqual((a["smtp_refused_count"], a["perm_bounce_count"]), (1, 0))
        self.assertEqual((b["temp_failure_count"], b["perm_bounce_count"]), (1, 0))

    def test_3_smtp_connection_refused_classified_and_retried(self):
        err = "FAILED_PRECONDITION: connect error (111): Connection refused"
        self.assertEqual(email_delivery.classify_error(err), "SMTP_CONNECTION_REFUSED")
        cid = self._insert_cold("hr@acme.io", "Acme")
        requeued = email_delivery.schedule_retry(self.con, cid, "hr@acme.io", "acme.io", "SMTP_CONNECTION_REFUSED", err, current_retries=0)
        self.assertTrue(requeued)
        row = self.con.execute("SELECT status, delivery_status, retry_count, next_retry_at FROM cold_emails WHERE id=?", (cid,)).fetchone()
        self.assertEqual(row["status"], "QUEUED")
        self.assertEqual(row["delivery_status"], "SMTP_CONNECTION_REFUSED")
        self.assertEqual(row["retry_count"], 1)
        self.assertIsNotNone(row["next_retry_at"])

    def test_4_smtp_timeout_schedules_exponential_backoff(self):
        cid = self._insert_cold("hr@slowcorp.com", "SlowCorp")
        self.assertEqual(email_delivery.classify_error("TimeoutError: [Errno 110] Connection timed out"), "SMTP_TIMEOUT")
        requeued = email_delivery.schedule_retry(self.con, cid, "hr@slowcorp.com", "slowcorp.com", "SMTP_TIMEOUT", "timed out", current_retries=2)
        self.assertTrue(requeued)
        row = self.con.execute("SELECT delivery_status, retry_count FROM cold_emails WHERE id=?", (cid,)).fetchone()
        self.assertEqual(row["delivery_status"], "SMTP_TIMEOUT")
        self.assertEqual(row["retry_count"], 3)

    def test_5_rate_limiting_pauses_sender_account(self):
        msg = EmailMessage()
        msg["Subject"] = "Test"
        msg["From"] = "sender@gmail.com"
        msg["To"] = "hr@target.com"
        msg.set_content("Body")

        with patch("email_delivery.connect_gmail_smtp", side_effect=smtplib.SMTPDataError(421, b"4.7.0 Daily user sending limit exceeded")):
            ok, st, _, _ = email_delivery.send_via_gmail(self.con, msg, "sender@gmail.com", "pass", recipient="hr@target.com")
        self.assertFalse(ok)
        self.assertEqual(st, "RATE_LIMITED")
        sh = self.con.execute("SELECT status, rate_limited_until FROM sender_account_health WHERE account='sender@gmail.com'").fetchone()
        self.assertEqual(sh["status"], "RATE_LIMITED")
        self.assertIsNotNone(sh["rate_limited_until"])

    def test_6_permanent_bounce_terminates_without_retries(self):
        err = "550 5.1.1 : Recipient address rejected: User unknown"
        self.assertEqual(email_delivery.classify_error(err), "PERMANENT_BOUNCE")
        cid = self._insert_cold("ghost@corp.com", "Corp")
        requeued = email_delivery.schedule_retry(self.con, cid, "ghost@corp.com", "corp.com", "PERMANENT_BOUNCE", err, current_retries=0)
        self.assertFalse(requeued)
        row = self.con.execute("SELECT status, delivery_status FROM cold_emails WHERE id=?", (cid,)).fetchone()
        self.assertEqual(row["status"], "FAILED")
        self.assertEqual(row["delivery_status"], "PERMANENT_BOUNCE")

    def test_7_successful_send_to_gmail_and_confirmed_delivery(self):
        msg = EmailMessage()
        msg["Subject"] = "Backend Intern"
        msg["From"] = "sender@gmail.com"
        msg["To"] = "careers@postman.com"
        msg.set_content("Hello")

        class _FakeSMTP:
            def send_message(self, m):
                return {}
            def quit(self):
                pass

        with patch("email_delivery.connect_gmail_smtp", return_value=(_FakeSMTP(), 587)):
            ok, st, port, _ = email_delivery.send_via_gmail(self.con, msg, "sender@gmail.com", "app_pass", recipient="careers@postman.com")
        self.assertTrue(ok)
        self.assertEqual(st, "SENT_TO_GMAIL")
        self.assertEqual(port, 587)
        sh = self.con.execute("SELECT status FROM sender_account_health WHERE account='sender@gmail.com'").fetchone()
        self.assertEqual(sh["status"], "HEALTHY")

    def test_8_duplicate_prevention_while_gmail_retrying(self):
        cid = self._insert_cold("hr@retrying.com", "RetryingCo", status="SENT", delivery_status="DELIVERY_PENDING")
        self.con.execute("UPDATE cold_emails SET sent_at=datetime('now', '-8 days'), gmail_retry_until=datetime('now', '+24 hours') WHERE id=?", (cid,))
        self.con.execute("INSERT INTO email_domains (domain, has_mx, dns_ok) VALUES ('retrying.com', 1, 1)")
        self.con.commit()
        cold_outreach._domain_resolves = lambda d, con=None: True
        due = cold_outreach._select_due_followups(self.con, limit=5)
        self.assertEqual(due, [])

    def test_9_recovery_after_temporary_failure(self):
        cid = self._insert_cold("hr@recover.io", "Recover", status="QUEUED", delivery_status="QUEUED")
        self.con.execute("INSERT INTO email_domains (domain, has_mx, dns_ok) VALUES ('recover.io', 1, 1)")
        email_delivery.schedule_retry(self.con, cid, "hr@recover.io", "recover.io", "SMTP_CONNECTION_REFUSED", "connect error (111)", current_retries=0)
        # Simulate retry time arriving
        self.con.execute("UPDATE cold_emails SET next_retry_at=datetime('now', '-5 minutes') WHERE id=?", (cid,))
        self.con.commit()

        class _OkSMTP:
            def send_message(self, m):
                return {}
            def quit(self):
                pass

        with patch("email_delivery.connect_gmail_smtp", return_value=(_OkSMTP(), 465)):
            msg = EmailMessage()
            msg["Subject"] = "Recovery Test"
            msg["From"] = "sender@gmail.com"
            msg["To"] = "hr@recover.io"
            msg.set_content("Test")
            ok, st, _, _ = email_delivery.send_via_gmail(self.con, msg, "sender@gmail.com", "pass", cold_email_id=cid, recipient="hr@recover.io", attempt=2)
        self.assertTrue(ok)
        self.assertEqual(st, "SENT_TO_GMAIL")
        self.con.execute("UPDATE cold_emails SET status='SENT', delivery_status='SENT_TO_GMAIL', next_retry_at=NULL WHERE id=?", (cid,))
        self.con.commit()
        log_rows = self.con.execute("SELECT delivery_status, attempt FROM email_delivery_logs WHERE cold_email_id=? ORDER BY id", (cid,)).fetchall()
        self.assertEqual([(r[0], r[1]) for r in log_rows], [("SMTP_CONNECTION_REFUSED", 1), ("SENT_TO_GMAIL", 2)])


if __name__ == "__main__":
    unittest.main(verbosity=2)
