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
        "skills": ["Java 21", "Spring Boot", "Python", "PostgreSQL", "Docker", "REST APIs", "Git"],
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
import discover
import email_delivery
import job_utils
import knowledge
import mnc_master
import notify
import score
import worker


SUPPLIED_MASTER_COMPANIES = {
    "Google", "Microsoft", "Amazon", "Apple", "Meta", "Netflix", "Adobe", "Oracle", "IBM", "Cisco", "NVIDIA", "Intel", "AMD", "Qualcomm",
    "Salesforce", "ServiceNow", "SAP", "Workday", "Atlassian", "Red Hat", "GitHub", "GitLab", "Cloudflare", "Datadog", "Snowflake", "Databricks", "MongoDB", "Elastic", "Confluent", "HashiCorp",
    "JPMorgan Chase", "Goldman Sachs", "Morgan Stanley", "Barclays", "Deutsche Bank", "HSBC", "Wells Fargo", "Citi", "BlackRock", "Fidelity", "Bloomberg", "Visa", "Mastercard", "PayPal", "Stripe", "Block", "Wise", "Revolut", "Adyen",
    "Samsung", "Dell", "HP", "HPE", "Broadcom", "Bosch", "Siemens", "Schneider Electric", "Honeywell", "ABB", "Ericsson", "Nokia", "Lenovo", "Sony", "Panasonic", "Micron", "ASML", "Arm", "Marvell", "Texas Instruments",
    "Accenture", "Deloitte", "EY", "PwC", "KPMG", "Capgemini", "Cognizant", "TCS", "Infosys", "Wipro", "HCLTech", "Tech Mahindra", "LTIMindtree", "Mphasis", "Persistent Systems", "GlobalLogic", "EPAM Systems", "CGI", "DXC Technology", "NTT DATA",
    "Uber", "Airbnb", "Spotify", "Booking Holdings", "Expedia", "eBay", "Walmart Global Tech", "Tesla", "ByteDance", "TikTok", "Tencent", "Alibaba", "Huawei", "Xiaomi", "Rakuten", "LinkedIn", "Zoom", "Dropbox", "Shopify", "HubSpot", "Twilio",
    "Palo Alto Networks", "Fortinet", "CrowdStrike", "Zscaler", "Okta", "Akamai", "F5", "Equinix", "DigitalOcean", "Fastly", "Canonical",
    "GE Aerospace", "GE HealthCare", "Siemens Healthineers", "Philips", "Medtronic", "Thermo Fisher Scientific", "Roche", "Novartis", "Pfizer", "AstraZeneca", "GSK", "Synopsys", "Cadence", "Autodesk", "Dassault Systèmes",
    "Zoho", "Freshworks", "Razorpay", "CRED", "PhonePe", "Groww", "Pine Labs", "PayU", "Juspay", "Cashfree Payments", "BrowserStack", "Postman", "Chargebee", "Hasura", "Druva", "Icertis", "Amagi", "Whatfix", "Darwinbox", "Kissflow", "InMobi", "Glance", "Meesho", "Flipkart", "Myntra", "Swiggy", "Zomato", "Dream11", "Urban Company", "Ather Energy", "Ola Electric", "Jio Platforms", "Reliance Retail", "Tata Digital", "Tata Elxsi", "KPIT Technologies", "Mastek", "Birlasoft", "Zensar Technologies", "Cyient", "Coforge", "Hexaware", "Sonata Software", "Newgen Software", "LTTS", "Happiest Minds", "UST", "Virtusa", "Amdocs", "ThoughtSpot", "Couchbase", "Informatica",
}


class CareerOSV2Tests(unittest.TestCase):
    def setUp(self):
        self.orig_cwd = os.getcwd()
        self.tmp_dir = tempfile.TemporaryDirectory()
        os.chdir(self.tmp_dir.name)
        Path("data").mkdir(parents=True, exist_ok=True)
        self.orig_db = db.DB
        db.DB = Path(self.tmp_dir.name) / "data" / "test_v2.db"
        self.con = db.get_db()
        cold_outreach._ensure_tables(self.con)

    def tearDown(self):
        self.con.close()
        db.DB = self.orig_db
        os.chdir(self.orig_cwd)
        self.tmp_dir.cleanup()

    def test_1_complete_mnc_master_catalog_without_omissions(self):
        names = {e["company_name"] for e in mnc_master.MNC_MASTER_CATALOG}
        missing = SUPPLIED_MASTER_COMPANIES - names
        self.assertEqual(missing, set(), f"Missing companies from supplied master list: {missing}")

        count = mnc_master.sync_mnc_master_table(self.con, registry_path=ROOT / "companies_registry.json")
        self.assertEqual(count, len(mnc_master.MNC_MASTER_CATALOG))
        db_cnt = self.con.execute("SELECT COUNT(*) FROM mnc_companies").fetchone()[0]
        self.assertEqual(db_cnt, len(mnc_master.MNC_MASTER_CATALOG))

        # Word-boundary & strict non-MNC precision checks
        self.assertEqual(mnc_master.classify_company("Google")["priority_tier"], "P0")
        self.assertEqual(mnc_master.classify_company("Salesforce")["priority_tier"], "P1")
        self.assertEqual(mnc_master.classify_company("Zoho")["priority_tier"], "P2")
        self.assertEqual(mnc_master.classify_company("Zoho")["is_mnc"], 0)
        self.assertEqual(mnc_master.classify_company("TinyStartup Labs")["priority_tier"], "P4")
        self.assertEqual(mnc_master.classify_company("TinyStartup Labs")["is_mnc"], 0)
        # Word-boundary: 'Arm', 'HP', 'F5', 'EY' must NOT false-match unrelated substrings
        self.assertEqual(mnc_master.classify_company("Farmhouse AI")["is_mnc"], 0)
        self.assertEqual(mnc_master.classify_company("Spatial alphabet")["is_mnc"], 0)
        self.assertEqual(mnc_master.classify_company("TrustCore Tech")["is_mnc"], 0)
        self.assertEqual(mnc_master.classify_company("EY")["is_mnc"], 1)

    def test_2_priority_system_and_no_dynamic_startup_p0_promotion(self):
        # High job score at a startup must NOT promote company to P0 or make it an MNC
        cls_startup = job_utils.get_company_classification("Notion", "https://jobs.ashbyhq.com/notion/1")
        self.assertEqual(cls_startup["priority_tier"], "P3")
        self.assertEqual(cls_startup["is_mnc"], 0)

        st_ms, sc_ms, rat_ms = score._score_job_rules(
            "Software Engineer Intern",
            "[Posted: Today] B.Tech CSE 2028 batch Java Spring Boot Python PostgreSQL Docker",
            company="Microsoft",
        )
        st_st, sc_st, _ = score._score_job_rules(
            "Software Engineer Intern",
            "[Posted: Today] B.Tech CSE 2028 batch Java Spring Boot Python PostgreSQL Docker",
            company="Notion",
        )
        self.assertEqual(st_ms, "SCORED")
        self.assertEqual(st_st, "SCORED")
        self.assertGreater(sc_ms, sc_st)
        self.assertIn("[P0]", rat_ms)
        self.assertIn("[2028-BATCH]", rat_ms)

        plan_ms = knowledge.decide_job_action(self.con, {"job_id": "jms", "company": "Microsoft", "title": "Software Engineer Intern", "url": "https://apply.careers.microsoft.com/1", "score": sc_ms, "description": "[Posted: Today] Java"})
        plan_st = knowledge.decide_job_action(self.con, {"job_id": "jst", "company": "Notion", "title": "Software Engineer Intern", "url": "https://jobs.ashbyhq.com/notion/1", "score": sc_st, "description": "[Posted: Today] Java"})
        self.assertGreater(plan_ms["priority"], plan_st["priority"])

    def test_3_candidate_matching_and_strict_remote_disqualifiers(self):
        # Remote US-only / PST-only MUST NOT assume India eligibility
        self.assertFalse(
            job_utils.is_eligible_location("Remote", title="Backend Intern", is_remote=True, description="Must reside in the US. Work authorization in the United States required.")
        )
        self.assertFalse(
            job_utils.is_eligible_location("Remote", title="Software Intern", is_remote=True, description="PST time zone only, North America only.")
        )
        self.assertTrue(
            job_utils.is_eligible_location("Bengaluru, India", title="Java Backend Intern", is_remote=False, description="B.Tech 2028 batch")
        )
        # Ineligible MNC jobs (PhD, 3+ yrs exp, clearance) MUST be rejected despite P0 company
        self.assertEqual(
            score._score_job_rules("Software Engineer Intern", "Requires PhD in Machine Learning", company="Google")[0],
            "REJECTED",
        )
        self.assertEqual(
            score._score_job_rules("Backend Software Engineer", "Requires 4+ years of Java backend experience", company="Amazon")[0],
            "REJECTED",
        )
        self.assertEqual(
            score._score_job_rules("Software Engineer", "Requires active US security clearance", company="Oracle")[0],
            "REJECTED",
        )
        # Suitable AI/ML internship passes for B.Tech CSE (AI) 2028 undergrad
        st_ai, sc_ai, _ = score._score_job_rules(
            "AI/ML Engineer Intern",
            "[Posted: Today] Pursuing B.Tech CSE AI graduating 2028, Python, REST APIs, LLM.",
            company="NVIDIA",
        )
        self.assertEqual(st_ai, "SCORED")
        self.assertGreaterEqual(sc_ai, 85)

    def test_4_no_invented_dates_cross_ats_dedup_and_expiry(self):
        # Insert role WITHOUT any publication date -> published_at MUST stay NULL (never invented!)
        ins1 = discover._insert_job(
            self.con,
            "wd_cisco_101",
            "Cisco",
            "Software Engineer Intern",
            "https://cisco.wd5.myworkdayjobs.com/en-US/Cisco_Careers/job/101",
            "Java Spring Boot internship in Bengaluru.",
            location="Bengaluru, India",
        )
        self.assertEqual(ins1, 1)
        row = self.con.execute("SELECT published_at, first_seen_at, company_priority FROM applications WHERE job_id='wd_cisco_101'").fetchone()
        self.assertIsNone(row["published_at"])
        self.assertIsNotNone(row["first_seen_at"])
        self.assertEqual(row["company_priority"], "P0")

        # Duplicate role across a second ATS feed for Cisco must be prevented by canonical_key
        ins_dup = discover._insert_job(
            self.con,
            "ef_cisco_101",
            "Cisco Systems",
            "Software Engineer Intern",
            "https://cisco.eightfold.ai/careers/job/101",
            "Java Spring Boot internship in Bengaluru.",
            location="India",
        )
        self.assertEqual(ins_dup, 0)

        # Cleanup marks stale >21d job as EXPIRED cleanly
        self.con.execute(
            "INSERT INTO applications (job_id, company, title, url, description, status) VALUES ('old_1', 'Oracle', 'Java Intern', 'https://careers.oracle.com/1', '[Posted: 30+ days ago] Java', 'APPLY_ON_SITE')"
        )
        self.con.commit()
        with patch.object(worker.requests, "get", side_effect=RuntimeError("offline")):
            worker.cleanup_ineligible()
        exp_row = self.con.execute("SELECT status FROM applications WHERE job_id='old_1'").fetchone()
        self.assertEqual(exp_row["status"], "EXPIRED")

    def test_5_mnc_referrals_and_non_duplicate_priority_alerts(self):
        self.con.execute(
            """INSERT INTO applications (job_id, company, title, url, description, score, status, company_priority, is_mnc_employer, created_at)
               VALUES ('ms_intern_2028', 'Microsoft', 'Software Engineering Intern (2028 Batch)', 'https://apply.careers.microsoft.com/1',
                       '[Posted: Today] Java 21 Spring Boot Python B.Tech 2028 graduating batch', 95, 'APPLY_ON_SITE', 'P0', 1, CURRENT_TIMESTAMP),
                      ('startup_1', 'SmallCo', 'Software Intern', 'https://smallco.io/1', 'Python', 82, 'APPLY_ON_SITE', 'P4', 0, CURRENT_TIMESTAMP)"""
        )
        self.con.execute(
            "INSERT INTO cold_emails (email, company, domain, role_focus, source, status, delivery_status) VALUES ('eng.hiring@microsoft.com', 'Microsoft', 'microsoft.com', 'Software Engineering Intern', 'Company Career Page', 'QUEUED', 'QUEUED')"
        )
        self.con.commit()

        upserted = cold_outreach.sync_mnc_referrals(self.con)
        self.assertEqual(upserted, 1)
        ref = self.con.execute("SELECT job_id, company, contact_email, status, pitch_body FROM referrals WHERE job_id='ms_intern_2028'").fetchone()
        self.assertEqual(ref["company"], "Microsoft")
        self.assertEqual(ref["status"], "AWAITING_APPROVAL")
        self.assertIn("https://apply.careers.microsoft.com/1", ref["pitch_body"])

        # Alert fires once for P0 MNC / 2028 batch, never repeats same job
        with patch.dict(os.environ, {"GMAIL_USER": "ayush@gmail.com", "GMAIL_APP_PASSWORD": "secret"}, clear=False), \
             patch.object(email_delivery, "send_via_gmail", return_value=(True, "SENT_TO_GMAIL", "<a1@gmail.com>", "250 OK")) as mock_send:
            n1 = notify.notify_fresh_matches()
            n2 = notify.notify_fresh_matches()
        self.assertEqual(n1, 1)
        self.assertEqual(n2, 0)
        self.assertEqual(mock_send.call_count, 1)
        subj = mock_send.call_args[0][1]["Subject"]
        self.assertIn("P0/P1 MNC", subj)

        # Verify worker extension export preserves priority_tier and company_category
        worker.export_extension_jobs()
        ext_data = json.loads(Path("data/extension_jobs.json").read_text(encoding="utf-8"))
        ms_job = next(j for j in ext_data["jobs"] if j["job_id"] == "ms_intern_2028")
        self.assertEqual(ms_job["priority_tier"], "P0")
        self.assertEqual(ms_job["company_category"], "A. Global Big Tech")


if __name__ == "__main__":
    unittest.main()
