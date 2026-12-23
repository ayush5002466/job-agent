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
    ym.safe_load = lambda s: {"name": "Ayush Saraswat", "skills": ["Java 21", "Python", "Spring Boot"]}
    sys.modules["yaml"] = ym

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import db
import discover
from sources import ats_catalog, ats_connectors, base, psu_govt, source_detector


class _Resp:
    def __init__(self, status_code=200, text="", json_data=None, url="https://example.com/careers", headers=None):
        self.status_code = status_code
        self._json = json_data
        self.text = json.dumps(json_data) if json_data is not None else text
        self.url = url
        self.headers = headers or {}

    def json(self):
        return self._json if self._json is not None else json.loads(self.text)


class ModularSourcesTests(unittest.TestCase):
    def setUp(self):
        self.orig_cwd = os.getcwd()
        self.tmp_dir = tempfile.TemporaryDirectory()
        os.chdir(self.tmp_dir.name)
        Path("data").mkdir(parents=True, exist_ok=True)
        self.orig_db = db.DB
        db.DB = Path(self.tmp_dir.name) / "data" / "test_sources.db"
        self.con = db.get_db()

    def tearDown(self):
        self.con.close()
        db.DB = self.orig_db
        os.chdir(self.orig_cwd)
        self.tmp_dir.cleanup()

    def test_1_ats_catalog_deduplicated_and_honest(self):
        ids = [x["id"] for x in ats_catalog.ATS_PLATFORM_CATALOG]
        self.assertEqual(len(ids), len(set(ids)), "Duplicate ATS IDs detected in catalog")
        for expected in ("workday", "oracle_hcm", "smartrecruiters", "eightfold", "greenhouse", "lever", "ashby", "workable", "recruitee", "personio", "teamtailor", "pinpoint", "breezy", "bamboohr", "jobvite", "sap_successfactors", "icims", "rippling"):
            self.assertIn(expected, ids)
        caps = ats_catalog.summarize_ats_capabilities()
        self.assertGreaterEqual(caps["auth_gated_no_public_api"], 5)
        self.assertGreaterEqual(caps["verified_public_api_or_feed"], 10)

    def test_2_modular_ats_connectors_parse_real_schemas(self):
        # 1. Workable
        with patch("sources.ats_connectors.fetch_with_retry", return_value=(_Resp(json_data={"jobs": [{"shortcode": "WK1", "title": "Backend Intern", "city": "Bengaluru", "country": "India", "published_on": "2026-12-22", "telecommuting": True}]}), "")):
            posts, err = ats_connectors.fetch_workable_board("acme", "Acme")
        self.assertEqual(err, "")
        self.assertEqual(posts[0]["source_job_id"], "WK1")
        self.assertTrue(posts[0]["is_remote"])
        self.assertEqual(posts[0]["country"], "India")

        # 2. Recruitee
        with patch("sources.ats_connectors.fetch_with_retry", return_value=(_Resp(json_data={"offers": [{"id": 99, "title": "Java Intern", "location": "India", "remote": True, "published_at": "2026-12-22T10:00:00Z"}]}), "")):
            posts, _ = ats_connectors.fetch_recruitee_board("acme", "Acme")
        self.assertEqual(posts[0]["job_id"], "recruitee_acme_99")

        # 3. Personio XML
        xml_feed = "<workzag-jobs><position><id>77</id><name>Python Developer Intern</name><office>Remote India</office><employmentType>intern</employmentType><createdAt>2026-12-22T09:00:00+00:00</createdAt><jobDescriptions><jobDescription><value>Spring Boot &amp; Python</value></jobDescription></jobDescriptions></position></workzag-jobs>"
        with patch("sources.ats_connectors.fetch_with_retry", return_value=(_Resp(text=xml_feed), "")):
            posts, _ = ats_connectors.fetch_personio_xml("acme", "Acme")
        self.assertEqual(posts[0]["source_job_id"], "77")
        self.assertEqual(posts[0]["published_at"], "2026-12-22 09:00:00")

        # 4. Breezy HR, Pinpoint, BambooHR, Teamtailor RSS, JSON-LD (Rippling/UKG/Dayforce/iCIMS)
        with patch("sources.ats_connectors.fetch_with_retry", return_value=(_Resp(json_data=[{"id": "bz1", "name": "SWE Intern", "url": "https://acme.breezy.hr/p/bz1", "location": {"name": "India", "is_remote": False}, "published_date": "2026-12-22"}]), "")):
            self.assertEqual(ats_connectors.fetch_breezy_board("acme", "Acme")[0][0]["source_job_id"], "bz1")

        with patch("sources.ats_connectors.fetch_with_retry", return_value=(_Resp(json_data={"data": [{"id": "pp1", "title": "Graduate Engineer", "url": "https://acme.pinpointhq.com/postings/pp1", "location": {"name": "India"}, "workplace_type": "remote"}]}), "")):
            self.assertTrue(ats_connectors.fetch_pinpoint_board("acme", "Acme")[0][0]["is_remote"])

        with patch("sources.ats_connectors.fetch_with_retry", return_value=(_Resp(json_data={"result": [{"id": "bb1", "jobOpeningName": "Backend Engineer", "location": {"city": "Pune", "country": "India"}, "isRemote": False}]}), "")):
            self.assertEqual(ats_connectors.fetch_bamboohr_board("acme", "Acme")[0][0]["country"], "India")

        rss_xml = '<rss><channel><item><title>Java Intern</title><link>https://acme.teamtailor.com/jobs/123</link><pubDate>Tue, 22 Dec 2026 10:00:00 GMT</pubDate></item></channel></rss>'
        with patch("sources.ats_connectors.fetch_with_retry", return_value=(_Resp(text=rss_xml), "")):
            self.assertEqual(len(ats_connectors.fetch_teamtailor_board("https://acme.teamtailor.com", "Acme")[0]), 1)

        jsonld_html = '<script type="application/ld+json">{"@type":"JobPosting","title":"Backend Intern","identifier":"RIP-1","url":"https://ats.rippling.com/acme/jobs/1","datePosted":"2026-12-22","jobLocationType":"TELECOMMUTE","jobLocation":{"address":{"addressLocality":"Bengaluru","addressCountry":"India"}}}</script>'
        with patch("sources.ats_connectors.fetch_with_retry", return_value=(_Resp(text=jsonld_html), "")):
            jposts, _ = ats_connectors.fetch_jsonld_career_portal("https://ats.rippling.com/acme", "Acme", "rippling")
        self.assertEqual(jposts[0]["source_job_id"], "RIP-1")
        self.assertTrue(jposts[0]["is_remote"])

    def test_3_retry_rate_limit_and_broken_source_flagging(self):
        with patch("sources.base.time.sleep") as _, \
             patch("sources.base.requests.get", side_effect=[_Resp(status_code=429, headers={"Retry-After": "0"}), _Resp(status_code=503), _Resp(status_code=200, json_data={"ok": True})]):
            resp, err = base.fetch_with_retry("https://example.com/api", max_retries=3)
        self.assertIsNotNone(resp)
        self.assertEqual(err, "")

        # Broken ATS endpoint marks integration_status = 'BROKEN' in source_registry
        reg = {"workable": [{"slug": "broken-co", "company": "BrokenCo"}]}
        with patch("sources.ats_connectors.fetch_with_retry", return_value=(None, "HTTP 404")):
            ats_connectors.discover_additional_ats_sources(self.con, reg, discover._insert_job)
        row = self.con.execute("SELECT integration_status, last_error, verification_status FROM source_registry WHERE source_id='workable:broken-co'").fetchone()
        self.assertEqual(row["integration_status"], "BROKEN")
        self.assertEqual(row["verification_status"], "BROKEN")
        self.assertEqual(row["last_error"], "HTTP 404")

    def test_4_source_detector_and_psu_separation(self):
        self.assertEqual(source_detector.detect_ats_from_response("https://boards.greenhouse.io/datadog", ""), ("greenhouse", "datadog"))
        self.assertEqual(source_detector.detect_ats_from_response("https://careers.acme.com", '<iframe src="https://jobs.lever.co/acme-corp">'), ("lever", "acme-corp"))
        self.assertEqual(source_detector.detect_ats_from_response("https://eofe.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/BNY-Careers", ""), ("oracle_hcm", "eofe.fa.us2.oraclecloud.com"))

        isro_html = '<a href="/ScientistEngineer2026.html">Recruitment of Scientist/Engineer SC Computer Science (BE/B.Tech)</a>'
        cdac_html = '<a href="projects_eng.aspx">Project Engineer (Java / Python Software Developer) Recruitment 2026</a>'
        with patch("sources.psu_govt.fetch_with_retry", side_effect=[(_Resp(text=isro_html), ""), (_Resp(text=cdac_html), "")]):
            added = psu_govt.discover_psu_and_govt(self.con)
        self.assertEqual(added, 2)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM psu_opportunities").fetchone()[0], 2)
        # Strictly separated from private-sector applications table!
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM applications").fetchone()[0], 0)

        cov = source_detector.sync_source_registry(self.con, registry_path=ROOT / "companies_registry.json")
        self.assertGreaterEqual(cov["companies_registered"], 210)
        self.assertGreaterEqual(cov["working_integrations"], 2)


if __name__ == "__main__":
    unittest.main()
