import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import job_utils
import mnc_master


class ExtensionV3ContractsTests(unittest.TestCase):
    def test_1_v3_candidate_profile_schema_and_truthfulness(self):
        prof = job_utils.load_candidate_profile()
        self.assertEqual(prof["schema_version"], 3)
        edu = prof["education"]
        pref = prof["preferences"]
        self.assertEqual(edu["branch"], "Computer Science and Engineering")
        self.assertEqual(edu["specialisation"], "Computer Science Engineering with Artificial Intelligence")
        self.assertEqual(edu["current_academic_year"], "3rd Year")
        # Must remain blank unless user supplies verified CGPA or postal code
        self.assertEqual(edu["cgpa_or_percentage"], "")
        self.assertEqual(prof["personal"]["postal_code"], "")
        self.assertEqual(pref["notice_period"], "Immediate")
        self.assertIsNone(prof["voluntary_disclosures"]["accommodation"])

    def test_2_v3_semantic_gitlab_dropdown_validator_and_observer_contracts(self):
        sm = (ROOT / "extension" / "semantic_field_mapper.js").read_text(encoding="utf-8")
        qi = (ROOT / "extension" / "question_intelligence.js").read_text(encoding="utf-8")
        de = (ROOT / "extension" / "dropdown_engine.js").read_text(encoding="utf-8")
        fd = (ROOT / "extension" / "form_detector.js").read_text(encoding="utf-8")
        ff = (ROOT / "extension" / "form_filler.js").read_text(encoding="utf-8")
        fv = (ROOT / "extension" / "form_validator.js").read_text(encoding="utf-8")

        for tok in ("preferred_name", "location_city_check", "non_compete_agreement", "accommodation_request", "consulted for"):
            self.assertIn(tok, sm)
        self.assertIn("location_city_check", qi)
        self.assertIn("non_compete_agreement", qi)
        self.assertIn("data-radix-collection-item", de)
        self.assertIn("headlessui-listbox-options", de)
        self.assertIn("british indian ocean", de)
        self.assertIn("observeDynamicFormChanges", fd)
        self.assertIn("manuallyEditedElements", ff)
        self.assertIn("optionalUnansweredCount", fv)
        self.assertIn("READY FOR REVIEW", fv)

    def test_3_v3_section12_companies_present(self):
        must_have = [
            "Google", "Microsoft", "Amazon", "Apple", "Meta", "Netflix", "Adobe", "Oracle", "IBM", "Cisco",
            "NVIDIA", "Intel", "AMD", "Qualcomm", "Salesforce", "SAP", "ServiceNow", "Workday", "Atlassian",
            "PayPal", "Visa", "Mastercard", "JPMorgan Chase", "Goldman Sachs", "Bloomberg", "Uber", "Airbnb",
            "Spotify", "Dell", "HP", "Samsung", "Siemens", "Bosch", "Accenture", "Deloitte", "EY", "PwC", "KPMG",
            "TCS", "Infosys", "Wipro", "HCLTech", "Capgemini", "Cognizant", "Zoho", "Freshworks", "Razorpay",
            "PhonePe", "Flipkart", "Meesho", "Swiggy", "Zomato", "Groww", "CRED", "BrowserStack", "Postman",
            "Stripe", "Databricks", "Cloudflare", "GitHub", "GitLab", "MongoDB", "Snowflake", "OpenAI", "Arm",
        ]
        for comp in must_have:
            cls = mnc_master.classify_company(comp)
            self.assertIn(cls["priority_tier"], ("P0", "P1", "P2"), msg=f"{comp} tier was {cls['priority_tier']}")


if __name__ == "__main__":
    unittest.main()
