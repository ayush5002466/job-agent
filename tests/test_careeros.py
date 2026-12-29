import json
from pathlib import Path
import shutil
import sys
import tempfile
import types
import unittest

# Ensure optional cloud runtime dependencies don't block offline unit tests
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
import job_utils
import knowledge
import score
import worker


class CareerOSTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.tmp_db = Path(self.tmp_dir.name) / "test.db"
        self.orig_db = db.DB
        db.DB = self.tmp_db
        self.con = db.get_db()

    def tearDown(self):
        self.con.close()
        db.DB = self.orig_db
        self.tmp_dir.cleanup()

    def test_company_registry_valid(self):
        reg = json.loads((ROOT / "companies_registry.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(reg.get("eightfold", [])), 6)
        self.assertGreaterEqual(len(reg.get("workday", [])), 6)
        self.assertGreaterEqual(len(reg.get("greenhouse", [])), 35)
        self.assertGreaterEqual(len(reg.get("ashby", [])), 65)

    def test_web_developer_and_expiry_rules(self):
        self.assertTrue(job_utils.is_relevant_title("Web Developer Intern"))
        self.assertTrue(job_utils.is_relevant_title("Java Backend Developer Intern"))
        self.assertTrue(job_utils.is_relevant_title("Full Stack Software Engineer Intern (React / Java)"))
        self.assertFalse(job_utils.is_relevant_title("Senior Staff Software Engineer"))
        self.assertFalse(job_utils.is_relevant_title("Senior UI/UX Product Designer"))
        self.assertEqual(job_utils.extract_job_age_days("[Posted: Today] Java"), 0)
        self.assertTrue(job_utils.is_job_expired("[Posted: 22 days ago] Role"))
        self.assertFalse(job_utils.is_job_expired("[Posted: Today] Role"))

    def test_obfuscated_hr_email_extraction_and_nonblocking_domain_retry(self):
        ems = cold_outreach._extract_emails_from_text("Reach founders at talent [at] acmecorp [dot] io or hr@example.com")
        self.assertIn("talent@acmecorp.io", ems)
        cold_outreach._ensure_tables(self.con)
        cold_outreach._domain_resolves = lambda d, con=None: True
        self.con.execute(
            "INSERT INTO cold_emails (email, company, domain, status, delivery_status) VALUES ('bad@acmecorp.io', 'AcmeCorp', 'acmecorp.io', 'FAILED', 'PERMANENT_BOUNCE')"
        )
        self.con.commit()
        added = cold_outreach._queue_contact(self.con, "talent@acmecorp.io", "AcmeCorp", "Backend Intern", "HN")
        self.assertEqual(added, 1)

        # Substring clinic / architecture / unpaid research firm domains must never pass
        self.assertFalse(cold_outreach._is_relevant_cold_company("Theglasshouseclinic", "theglasshouseclinic.co.uk"))
        self.assertFalse(cold_outreach._is_relevant_cold_company("Odonnell-Tuomey", "odonnell-tuomey.ie"))
        self.assertFalse(cold_outreach._is_relevant_cold_company("Nevral Forensics", "nevrallab.com"))

        # Contacts whose company/domain already has a response in gmail_responses must NOT receive 7d follow-ups
        self.con.execute(
            "INSERT INTO cold_emails (email, company, domain, status, sent_at, followup_count) VALUES ('team@repliedco.io', 'RepliedCo', 'repliedco.io', 'SENT', datetime('now', '-10 days'), 0)"
        )
        self.con.execute(
            "INSERT INTO gmail_responses (msg_key, sender, company, category, status) VALUES ('m1', 'hr@repliedco.io', 'RepliedCo', 'AUTOMATED_REJECTION', 'NEW')"
        )
        self.con.commit()
        due = cold_outreach._select_due_followups(self.con, limit=5)
        self.assertFalse(any(r["domain"] == "repliedco.io" for r in due))

    def test_scoring_24h_strike_and_expiry(self):
        fresh = score._score_job_rules(
            "Web Developer Intern",
            "[Posted: Today] Java 21 Spring Boot PostgreSQL Docker",
            company="Microsoft",
        )
        self.assertEqual(fresh[0], "SCORED")
        self.assertGreaterEqual(fresh[1], 95)
        self.assertIn("[FIRST-24H]", fresh[2])
        expired = score._score_job_rules(
            "Software Engineer Intern",
            "[Posted: 30+ days ago] Java 21",
            company="Microsoft",
        )
        self.assertEqual(expired[0], "REJECTED")

    def test_optout_blocks_queue_and_followup(self):
        cold_outreach._ensure_tables(self.con)
        cold_outreach._domain_resolves = lambda d: True
        self.con.execute("INSERT INTO email_optouts (pattern, reason) VALUES ('noemail.com', 'optout')")
        self.con.commit()
        added = cold_outreach._queue_contact(
            self.con, "hr@noemail.com", "NoEmail", "Backend", "Manual", ""
        )
        self.assertEqual(added, 0)
        self.assertTrue(cold_outreach._is_valid_hr_email("hiring@acme.io", require_hr_keyword=True))

    def test_11_class_gmail_classifier(self):
        cases = [
            ("mailer-daemon@google.com", "Delivery Failure", "550 5.1.1 address not found", "DELIVERY_FAILURE"),
            ("recruiter@co.com", "Interview Invitation", "Let us schedule an interview this week", "INTERVIEW_INVITATION"),
            ("ta@co.com", "Coding Test", "Complete your HackerRank online assessment", "ASSESSMENT_INVITATION"),
            ("eng@co.com", "Referral", "I am happy to refer you for the role", "REFERRAL_OFFER"),
            ("no-reply@co.com", "Application Received", "Thank you for applying to Co", "APPLICATION_ACKNOWLEDGEMENT"),
            ("no-reply@co.com", "Portal Application", "Please visit our careers portal to explore and apply for all available roles", "APPLICATION_PORTAL_REDIRECT"),
            ("no-reply@co.com", "Ticket Created", "Zendesk request receipt", "AUTO_RESPONDER"),
            ("careers@co.com", "Application Update", "Unfortunately not moving forward", "AUTOMATED_REJECTION"),
            ("hr@co.com", "Question", "Could you share your expected graduation date?", "REQUEST_FOR_INFORMATION"),
            ("hr@co.com", "Next Steps", "Your resume looks strong, let's speak with you", "HUMAN_RECRUITER_RESPONSE"),
            ("hr@co.com", "Re: Internship", "Are you free for a quick call tomorrow?", "HUMAN_RESPONSE_REQUIRING_REVIEW"),
            ("newsletter@co.com", "Weekly digest", "Here is our monthly engineering blog.", "UNKNOWN"),
        ]
        for s, subj, body, exp in cases:
            self.assertEqual(knowledge._classify_gmail_message(s, subj, body), exp)

    def test_lifecycle_event_and_crash_recovery(self):
        self.con.execute(
            """INSERT INTO applications (job_id, company, title, url, status, updated_at)
               VALUES ('j1', 'Microsoft', 'Software Engineer Intern', 'https://apply.careers.microsoft.com/1', 'IN_PROGRESS', datetime('now', '-2 hours'))"""
        )
        self.con.commit()
        worker.rescue_stranded_jobs()
        row = self.con.execute("SELECT status FROM applications WHERE job_id='j1'").fetchone()
        self.assertEqual(row["status"], "AWAITING_APPROVAL")
        db.update_status(self.con, "j1", "SUBMITTED", event_note="Confirmed", event_source="test")
        ev = self.con.execute("SELECT stage, note FROM application_events WHERE job_id='j1'").fetchone()
        self.assertEqual(ev["stage"], "SUBMITTED")


if __name__ == "__main__":
    unittest.main(verbosity=2)
