from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
import json
import os
from pathlib import Path
import smtplib
import sys
import tempfile
import types
import unittest
from unittest.mock import patch
import zipfile

class _DummyCtx:
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return False
    def __call__(self, *a, **kw):
        return self
    def __getattr__(self, _):
        return lambda *a, **kw: None


def _make_dummy_st():
    st_mod = types.ModuleType("streamlit")
    st_mod.secrets = {}
    st_mod.session_state = {}
    def _cache_data(**kw):
        def _dec(fn):
            fn.clear = lambda: None
            return fn
        return _dec
    st_mod.cache_data = _cache_data
    st_mod.columns = lambda spec: [_DummyCtx() for _ in range(spec if isinstance(spec, int) else len(spec))]
    st_mod.expander = lambda *a, **kw: _DummyCtx()
    st_mod.radio = lambda label, options, **kw: options[0] if options else ""
    st_mod.selectbox = lambda label, options, **kw: options[0] if options else ""
    st_mod.checkbox = lambda *a, **kw: False
    st_mod.text_input = lambda *a, **kw: ""
    st_mod.text_area = lambda *a, **kw: ""
    st_mod.button = lambda *a, **kw: False
    st_mod.__getattr__ = lambda _name: (lambda *a, **kw: _DummyCtx())
    return st_mod


for mod_name in ("groq", "playwright", "playwright.sync_api", "playwright.async_api"):
    if mod_name not in sys.modules:
        m = types.ModuleType(mod_name)
        m.Groq = object
        m.sync_playwright = object
        m.async_playwright = object
        sys.modules[mod_name] = m

if "streamlit" not in sys.modules:
    sys.modules["streamlit"] = _make_dummy_st()

if "yaml" not in sys.modules:
    ym = types.ModuleType("yaml")
    ym.safe_load = lambda s: {
        "name": "Ayush Saraswat",
        "email": "ayushsaraswat861@gmail.com",
        "phone": "+919555171241",
        "links": {
            "github": "https://github.com/ayush5002466",
            "portfolio": "https://my-portfolio-six-theta-yil8fepa0s.vercel.app/",
        },
    }
    sys.modules["yaml"] = ym

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import cold_outreach
import db
import email_delivery
import knowledge
import view_drafts
import worker


class ExtensionGlobalSyncTests(unittest.TestCase):
    def setUp(self):
        self.orig_cwd = os.getcwd()
        self.tmp_dir = tempfile.TemporaryDirectory()
        os.chdir(self.tmp_dir.name)
        Path("data").mkdir(parents=True, exist_ok=True)
        Path("Ayush_Saraswat_resume.pdf").write_bytes(b"%PDF-1.4\n%CareerOS Test Resume\n")

        self.tmp_db = Path(self.tmp_dir.name) / "data" / "test_sync.db"
        self.orig_db = db.DB
        self.orig_vd_db = view_drafts.DB
        self.orig_ov_path = view_drafts.OVERRIDES_PATH
        self.orig_ct_path = view_drafts.CONTACTS_PATH
        db.DB = self.tmp_db
        view_drafts.DB = self.tmp_db
        view_drafts.OVERRIDES_PATH = Path(self.tmp_dir.name) / "data" / "manual_overrides.json"
        view_drafts.CONTACTS_PATH = Path(self.tmp_dir.name) / "data" / "manual_cold_contacts.json"
        self.con = db.get_db()
        cold_outreach._ensure_tables(self.con)
        email_delivery._MX_MEM_CACHE.clear()

    def tearDown(self):
        self.con.close()
        db.DB = self.orig_db
        view_drafts.DB = self.orig_vd_db
        view_drafts.OVERRIDES_PATH = self.orig_ov_path
        view_drafts.CONTACTS_PATH = self.orig_ct_path
        os.chdir(self.orig_cwd)
        self.tmp_dir.cleanup()

    def _insert_job(self, job_id="job_acme_1", company="Acme Cloud", title="Backend Developer Intern", url="https://jobs.acme-tech.io/apply/123", status="APPLY_ON_SITE", score=92):
        self.con.execute(
            """INSERT INTO applications (job_id, company, title, url, description, score, status)
               VALUES (?, ?, ?, ?, 'Java Spring Boot Python PostgreSQL Backend Intern', ?, ?)""",
            (job_id, company, title, url, score, status),
        )
        self.con.commit()

    def test_1_full_10_step_end_to_end_workflow(self):
        # 1. Backend discovers a new job and makes it ready for extension
        self._insert_job()
        self.con.execute("INSERT INTO agent_runs (status, finished_at) VALUES ('SUCCESS', CURRENT_TIMESTAMP)")
        self.con.commit()

        # 2. Export extension jobs -> extension receives job + backend meta + counts
        worker.export_extension_jobs()
        ext_data = json.loads(Path("data/extension_jobs.json").read_text(encoding="utf-8"))
        self.assertEqual(ext_data["counts"]["apply_yourself"], 1)
        self.assertEqual(len(ext_data["jobs"]), 1)
        self.assertEqual(ext_data["jobs"][0]["job_id"], "job_acme_1")
        self.assertEqual(ext_data["backend_meta"]["last_run_status"], "SUCCESS")

        # 3-5. Extension verifies submission on confirmation page -> writes timestamped manual override -> backend updates DB
        ts_sub = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        Path("data/manual_overrides.json").write_text(
            json.dumps({
                "job_acme_1": {
                    "status": "SUBMITTED",
                    "updated_at": ts_sub,
                    "source": "extension",
                    "note": "Verified ATS confirmation page",
                }
            }),
            encoding="utf-8",
        )
        with patch.object(worker.requests, "get", side_effect=RuntimeError("offline")):
            worker.sync_manual_overrides()

        row = self.con.execute("SELECT status, rationale FROM applications WHERE job_id='job_acme_1'").fetchone()
        self.assertEqual(row["status"], "SUBMITTED")
        self.assertIn("Verified ATS confirmation page", row["rationale"] or "")
        ev = self.con.execute(
            "SELECT stage, source, note FROM application_events WHERE job_id='job_acme_1' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        self.assertEqual(ev["stage"], "SUBMITTED")
        self.assertEqual(ev["source"], "extension")

        # 6-7. Backend queues outreach & Gmail accepts (SENT_TO_GMAIL, NEVER DELIVERED)
        with patch.object(email_delivery, "verify_domain_mx", return_value=(True, ["mx.acme-tech.io"], True)):
            n = cold_outreach._queue_contact(
                self.con, "hr@acme-tech.io", "Acme Cloud", "Backend Developer Intern", "Company Career Page"
            )
            self.con.commit()
        self.assertEqual(n, 1)

        class _FakeSMTP:
            def send_message(self, m):
                return {}
            def quit(self):
                pass

        with patch.dict(os.environ, {"GMAIL_USER": "ayush@gmail.com", "GMAIL_APP_PASSWORD": "secret", "GROQ_API_KEY": ""}, clear=False), \
             patch.object(email_delivery, "verify_domain_mx", return_value=(True, ["mx.acme-tech.io"], True)), \
             patch.object(email_delivery, "connect_gmail_smtp", return_value=(_FakeSMTP(), 465)):
            sent = cold_outreach.send_queued_cold_emails(max_per_run=5)
        self.assertEqual(sent, 1)

        # 8-9. Export reflects SENT_TO_GMAIL separately from DELIVERED, plus submitted_urls populated
        worker.export_extension_jobs()
        ext_data = json.loads(Path("data/extension_jobs.json").read_text(encoding="utf-8"))
        self.assertEqual(ext_data["counts"]["submitted"], 1)
        self.assertIn("https://jobs.acme-tech.io/apply/123", ext_data["submitted_urls"])
        self.assertEqual(ext_data["email_health"]["SENT_TO_GMAIL"], 1)
        self.assertEqual(ext_data["email_health"]["DELIVERED"], 0)
        self.assertEqual(ext_data["email_health"]["accepted_by_gmail"], 1)
        self.assertEqual(ext_data["email_health"]["confirmed_delivered"], 0)
        self.assertEqual(
            ext_data["outreach_registry"]["emails"]["hr@acme-tech.io"]["delivery_status"],
            "SENT_TO_GMAIL",
        )

        # 10. Recruiter reply arrives in Gmail -> updates DB to INTERVIEW & DELIVERED, then exports to extension
        reply = EmailMessage()
        reply["Message-ID"] = "<reply-acme-1@acme-tech.io>"
        reply["From"] = "Recruiter <hr@acme-tech.io>"
        reply["Subject"] = "Re: Backend Intern — Interview Invitation at Acme Cloud"
        reply.set_content("Hi Ayush, we would like to schedule your technical interview this Friday at 3 PM IST.")
        raw_bytes = reply.as_bytes()

        class FakeIMAP:
            def __init__(self, *a, **kw):
                pass
            def login(self, u, p):
                return "OK", [b"Logged in"]
            def select(self, m, readonly=True):
                return "OK", [b"1"]
            def search(self, ch, q):
                return "OK", [b"1"]
            def fetch(self, mid, parts):
                return "OK", [(b"1", raw_bytes)]
            def logout(self):
                return "BYE", [b""]

        with patch.dict(os.environ, {"GMAIL_USER": "ayush@gmail.com", "GMAIL_APP_PASSWORD": "secret"}, clear=False), \
             patch("knowledge.imaplib.IMAP4_SSL", FakeIMAP):
            stats = knowledge.learn_from_gmail_inbox(self.con)

        self.assertGreaterEqual(stats["interviews"], 1)
        app_row = self.con.execute("SELECT status FROM applications WHERE job_id='job_acme_1'").fetchone()
        self.assertEqual(app_row["status"], "INTERVIEW")
        ce_row = self.con.execute("SELECT status, delivery_status FROM cold_emails WHERE email='hr@acme-tech.io'").fetchone()
        self.assertEqual(ce_row["status"], "REPLIED")
        self.assertEqual(ce_row["delivery_status"], "DELIVERED")

        worker.export_extension_jobs()
        ext_data = json.loads(Path("data/extension_jobs.json").read_text(encoding="utf-8"))
        self.assertEqual(ext_data["counts"]["interview"], 1)
        self.assertEqual(ext_data["email_health"]["DELIVERED"], 1)

    def test_2_temporary_email_failure_exported_truthfully(self):
        with patch.object(email_delivery, "verify_domain_mx", return_value=(True, ["mx.stripe.com"], True)):
            cold_outreach._queue_contact(self.con, "jobs@stripe.com", "Stripe", "Backend Intern", "Careers")
            self.con.commit()

        with patch.dict(os.environ, {"GMAIL_USER": "ayush@gmail.com", "GMAIL_APP_PASSWORD": "secret", "GROQ_API_KEY": ""}, clear=False), \
             patch.object(email_delivery, "verify_domain_mx", return_value=(True, ["mx.stripe.com"], True)), \
             patch.object(email_delivery, "connect_gmail_smtp", side_effect=ConnectionRefusedError("[Errno 111] Connection refused")):
            cold_outreach.send_queued_cold_emails(max_per_run=5)

        self._insert_job(job_id="job_stripe_1", company="Stripe", title="Backend Intern", url="https://stripe.com/jobs/1")
        worker.export_extension_jobs()
        ext_data = json.loads(Path("data/extension_jobs.json").read_text(encoding="utf-8"))
        job = ext_data["jobs"][0]
        self.assertEqual(job["delivery_status"], "SMTP_CONNECTION_REFUSED")
        self.assertEqual(job["retry_count"], 1)
        self.assertTrue(bool(job["next_retry_at"]))
        self.assertEqual(ext_data["email_health"]["SMTP_CONNECTION_REFUSED"], 1)
        self.assertEqual(ext_data["email_health"]["DELIVERED"], 0)
        self.assertEqual(ext_data["email_health"]["pending_or_retry"], 1)

    def test_3_global_duplicate_prevention_across_worker_dashboard_extension(self):
        with patch.object(email_delivery, "verify_domain_mx", return_value=(True, ["mx.github.com"], True)):
            self.con.execute(
                "INSERT INTO cold_emails (email, company, domain, role_focus, source, status, delivery_status) VALUES ('recruiting@github.com', 'GitHub', 'github.com', 'SWE Intern', 'Careers', 'SENT', 'SENT_TO_GMAIL')"
            )
            self.con.execute("INSERT INTO email_optouts (pattern, reason) VALUES ('no-contact.io', 'Opted out')")
            self.con.commit()

            # 1. Worker _queue_contact rejects same email & same domain & opt-out
            self.assertEqual(cold_outreach._queue_contact(self.con, "recruiting@github.com", "GitHub", "SWE", "Ext"), 0)
            self.assertEqual(cold_outreach._queue_contact(self.con, "hr@github.com", "GitHub", "SWE", "Ext"), 0)
            self.assertEqual(cold_outreach._queue_contact(self.con, "jobs@no-contact.io", "NoContact", "SWE", "Ext"), 0)

            # 2. Extension/manual contact file sync skips duplicates
            Path("data/manual_cold_contacts.json").write_text(
                json.dumps([
                    {"email": "talent@github.com", "company": "GitHub", "role_focus": "SWE Intern", "source": "Extension Manual Outreach"},
                    {"email": "hr@no-contact.io", "company": "NoContact", "role_focus": "SWE Intern", "source": "Extension Manual Outreach"},
                ]),
                encoding="utf-8",
            )
            with patch.object(cold_outreach.requests, "get", side_effect=RuntimeError("offline")):
                self.assertEqual(cold_outreach._sync_manual_cold_contacts(self.con), 0)

            # 3. Dashboard _queue_manual_contact rejects same domain & opt-out with clear reason
            with patch.object(view_drafts, "_push_json_to_github", return_value=True), \
                 patch.object(view_drafts, "fetch_remote_contacts", return_value=[]):
                ok_dom, msg_dom = view_drafts._queue_manual_contact("jobs@github.com", "GitHub", "SWE Intern")
                ok_opt, msg_opt = view_drafts._queue_manual_contact("hr@no-contact.io", "NoContact", "SWE Intern")
            self.assertFalse(ok_dom)
            self.assertIn("Duplicate blocked", msg_dom)
            self.assertFalse(ok_opt)
            self.assertIn("opt-out", msg_opt)

        # 4. Extension registry exports email, active_domains, optouts so browser extension blocks duplicates client-side too
        worker.export_extension_jobs()
        reg = json.loads(Path("data/extension_jobs.json").read_text(encoding="utf-8"))["outreach_registry"]
        self.assertIn("recruiting@github.com", reg["emails"])
        self.assertIn("github.com", reg["active_domains"])
        self.assertIn("no-contact.io", reg["optouts"])

    def test_4_conflict_resolution_and_unsupported_form_preservation(self):
        self._insert_job(job_id="job_int", company="Google", url="https://careers.google.com/1", status="INTERVIEW")
        self._insert_job(job_id="job_unsup", company="Cloudflare", url="https://cloudflare.com/jobs/2", status="APPLY_ON_SITE")

        # Stale un-timestamped override cannot downgrade INTERVIEW -> REJECTED; newer UNSUPPORTED_FORM includes field metadata
        ts_new = (datetime.now(timezone.utc) + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
        Path("data/manual_overrides.json").write_text(
            json.dumps({
                "job_int": "REJECTED",
                "job_unsup": {
                    "status": "UNSUPPORTED_FORM",
                    "updated_at": ts_new,
                    "source": "extension",
                    "note": "Custom work authorization dropdown left empty",
                    "unsupported_fields": ["Work Sponsorship", "Portfolio Essay"],
                },
            }),
            encoding="utf-8",
        )
        with patch.object(worker.requests, "get", side_effect=RuntimeError("offline")):
            worker.sync_manual_overrides()

        r_int = self.con.execute("SELECT status FROM applications WHERE job_id='job_int'").fetchone()
        self.assertEqual(r_int["status"], "INTERVIEW")
        r_unsup = self.con.execute("SELECT status, rationale FROM applications WHERE job_id='job_unsup'").fetchone()
        self.assertEqual(r_unsup["status"], "UNSUPPORTED_FORM")
        self.assertIn("Work Sponsorship", r_unsup["rationale"] or "")

    def test_5_extension_files_security_permissions_and_contracts(self):
        manifest = json.loads((ROOT / "extension" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["version"], "3.0.0")
        self.assertEqual(manifest["permissions"], ["storage"])
        self.assertNotIn("tabs", manifest["permissions"])

        bg_js = (ROOT / "extension" / "background.js").read_text(encoding="utf-8")
        pop_js = (ROOT / "extension" / "popup.js").read_text(encoding="utf-8")
        pop_html = (ROOT / "extension" / "popup.html").read_text(encoding="utf-8")
        cnt_js = (ROOT / "extension" / "content.js").read_text(encoding="utf-8")

        for blob in (bg_js, pop_js, pop_html, cnt_js):
            self.assertNotIn("ghp_", blob)
            self.assertNotIn("github_pat_", blob)

        for status in email_delivery.DELIVERY_STATUSES:
            self.assertIn(status, bg_js)
            self.assertIn(status, pop_js)
            self.assertIn(status, cnt_js)

        for required_tok in ("pendingOverrides", "pendingContacts", "pendingAnswerMemory", "FLUSH_SYNC_QUEUE", "QUEUE_OUTREACH_CONTACT", "checkOutreachDuplicate", "mergeOverrides", "GENERATE_AI_ANSWER", "SAVE_FORM_REPORT", "EXTENSION_JOBS_MIRRORS"):
            self.assertIn(required_tok, bg_js)
        self.assertIn("dash-open-main-btn", pop_html)
        self.assertIn("top-dash-btn", pop_html)
        self.assertIn("dash-open-main-btn", pop_js)
        self.assertIn("https://cdn.jsdelivr.net/*", manifest["host_permissions"])
        self.assertIn("Accepted by Gmail", pop_js)
        self.assertIn("Accepted by Gmail", cnt_js)
        self.assertTrue((ROOT / "job-agent-extension.zip").is_file())
        with zipfile.ZipFile(ROOT / "job-agent-extension.zip", "r") as zf:
            names = set(zf.namelist())
            for f in (
                "manifest.json", "background.js", "popup.html", "popup.js", "content.js",
                "profile_manager.js", "answer_memory.js", "form_detector.js", "semantic_field_mapper.js",
                "question_intelligence.js", "dropdown_engine.js", "resume_uploader.js",
                "form_validator.js", "form_filler.js", "candidate_profile.json", "Ayush_Saraswat_resume.pdf",
            ):
                self.assertIn(f, names)


if __name__ == "__main__":
    unittest.main()
