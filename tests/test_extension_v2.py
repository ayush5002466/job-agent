from datetime import datetime, timezone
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

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import db
import job_utils
import worker


class ExtensionV2BackendAndContractTests(unittest.TestCase):
    def setUp(self):
        self.orig_cwd = os.getcwd()
        self.tmp_dir = tempfile.TemporaryDirectory()
        os.chdir(self.tmp_dir.name)
        Path("data").mkdir(parents=True, exist_ok=True)
        Path("candidate_profile.json").write_text((ROOT / "candidate_profile.json").read_text(encoding="utf-8"), encoding="utf-8")
        Path("profile.yaml").write_text((ROOT / "profile.yaml").read_text(encoding="utf-8"), encoding="utf-8")
        Path("Ayush_Saraswat_resume.pdf").write_bytes((ROOT / "Ayush_Saraswat_resume.pdf").read_bytes())

        self.tmp_db = Path(self.tmp_dir.name) / "data" / "test_v2.db"
        self.orig_db = db.DB
        db.DB = self.tmp_db
        self.con = db.get_db()

    def tearDown(self):
        self.con.close()
        db.DB = self.orig_db
        os.chdir(self.orig_cwd)
        self.tmp_dir.cleanup()

    def test_1_central_candidate_profile_complete_and_honest(self):
        prof = job_utils.load_candidate_profile()
        per = prof["personal"]
        edu = prof["education"]
        lnk = prof["links"]
        self.assertEqual(per["first_name"], "Ayush")
        self.assertEqual(per["last_name"], "Saraswat")
        self.assertEqual(per["email"], "ayushsaraswat861@gmail.com")
        self.assertEqual(per["phone"], "+919555171241")
        self.assertEqual(per["city"], "Kanpur")
        self.assertEqual(per["state"], "Uttar Pradesh")
        self.assertEqual(per["country"], "India")
        # Never invent missing postal code or voluntary demographics
        self.assertEqual(per["postal_code"], "")
        self.assertIsNone(prof["voluntary_disclosures"]["gender"])
        self.assertIsNone(prof["voluntary_disclosures"]["disability"])
        # Distinct LinkedIn vs GitHub vs Portfolio
        self.assertEqual(lnk["linkedin"], "https://www.linkedin.com/in/ayush-saraswat/")
        self.assertEqual(lnk["github"], "https://github.com/ayush5002466")
        self.assertNotEqual(lnk["linkedin"], lnk["portfolio"])
        self.assertEqual(edu["expected_graduation"], "2028")
        self.assertEqual(edu["college"], "PSIT")
        self.assertEqual(edu["university"], "AKTU")
        self.assertTrue(len(prof.get("certifications") or []) >= 3)

    def test_2_answer_memory_sync_and_legal_declaration_scoping(self):
        Path("data/answer_memory.json").write_text(
            json.dumps([
                {
                    "answer_key": "uni:enrolled",
                    "normalized_question": "are you currently enrolled in university",
                    "canonical_field": "currently_enrolled",
                    "answer_value": "Yes",
                    "category": "D_PREFERENCES",
                    "scope": "universal",
                    "confirmed": True,
                },
                {
                    "answer_key": "legal:paypal_conflict",
                    "normalized_question": "do you have any competing business interests",
                    "canonical_field": "competing_interests",
                    "answer_value": "No",
                    "category": "E_LEGAL_DECLARATIONS",
                    "scope": "universal",  # Should be forced to company_specific by backend
                    "company": "PayPal",
                    "confirmed": True,
                },
            ]),
            encoding="utf-8",
        )
        with patch.object(worker.requests, "get", side_effect=RuntimeError("offline")):
            n = worker.sync_answer_memory()
        self.assertEqual(n, 2)

        rows = {r["answer_key"]: dict(r) for r in self.con.execute("SELECT * FROM answer_memory").fetchall()}
        self.assertEqual(rows["uni:enrolled"]["scope"], "universal")
        self.assertEqual(rows["legal:paypal_conflict"]["scope"], "company_specific")

        self.con.execute(
            "INSERT INTO applications (job_id, company, title, url, status, score) VALUES ('paypal_1', 'PayPal', 'SWE Intern', 'https://paypal.eightfold.ai/careers/job/1', 'APPLY_ON_SITE', 95)"
        )
        self.con.commit()
        worker.export_extension_jobs()
        ext = json.loads(Path("data/extension_jobs.json").read_text(encoding="utf-8"))
        self.assertIn("candidate_profile", ext)
        self.assertIn("verified_answers", ext)
        self.assertEqual(len(ext["verified_answers"]), 2)

    def test_3_form_report_persisted_from_extension_override(self):
        self.con.execute(
            "INSERT INTO applications (job_id, company, title, url, status, score) VALUES ('wd_1', 'PayPal', 'Backend Intern', 'https://paypal.wd1.myworkdayjobs.com/job/1', 'APPLY_ON_SITE', 94)"
        )
        self.con.commit()
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        report = {
            "platform": "PayPal / Eightfold",
            "totalDetected": 18,
            "filledCount": 11,
            "needsReviewCount": 7,
            "resumeStatus": "VERIFIED_ATTACHED",
            "completionPercent": 61,
        }
        Path("data/manual_overrides.json").write_text(
            json.dumps({
                "wd_1": {
                    "status": "UNSUPPORTED_FORM",
                    "updated_at": ts,
                    "source": "extension",
                    "note": "PayPal legal declarations awaiting review",
                    "unsupported_fields": ["Competing business interests", "Declaration acknowledgement"],
                    "form_report": report,
                }
            }),
            encoding="utf-8",
        )
        with patch.object(worker.requests, "get", side_effect=RuntimeError("offline")):
            worker.sync_manual_overrides()

        row = self.con.execute("SELECT status, form_report FROM applications WHERE job_id='wd_1'").fetchone()
        self.assertEqual(row["status"], "UNSUPPORTED_FORM")
        parsed = json.loads(row["form_report"])
        self.assertEqual(parsed["resumeStatus"], "VERIFIED_ATTACHED")
        self.assertEqual(parsed["completionPercent"], 61)

    def test_4_extension_v2_modules_and_paypal_protection_contracts(self):
        sm_js = (ROOT / "extension" / "semantic_field_mapper.js").read_text(encoding="utf-8")
        qi_js = (ROOT / "extension" / "question_intelligence.js").read_text(encoding="utf-8")
        de_js = (ROOT / "extension" / "dropdown_engine.js").read_text(encoding="utf-8")
        ru_js = (ROOT / "extension" / "resume_uploader.js").read_text(encoding="utf-8")
        fv_js = (ROOT / "extension" / "form_validator.js").read_text(encoding="utf-8")
        fd_js = (ROOT / "extension" / "form_detector.js").read_text(encoding="utf-8")

        for cls in (
            "competing_interests", "employee_relationship", "government_official",
            "family_government_official", "merchant_supplier_referral_conflict",
            "declaration_acknowledgement", "acknowledgement_date",
        ):
            self.assertIn(cls, sm_js)
            self.assertIn(cls, qi_js)

        for st in (
            "FILLED_SUCCESSFULLY", "ALREADY_FILLED", "NEEDS_REVIEW", "UNKNOWN_FIELD",
            "DROPDOWN_FAILED", "UPLOAD_FAILED", "VALIDATION_ERROR", "NOT_APPLICABLE",
        ):
            self.assertIn(st, fv_js)

        self.assertIn("shadowRoot", fd_js)
        self.assertIn("MutationObserver" if "MutationObserver" in de_js else "findVisibleOptions", de_js)
        self.assertIn("UPLOAD_FAILED", ru_js)


if __name__ == "__main__":
    unittest.main()
