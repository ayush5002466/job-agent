from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
import html
import json
import os
from pathlib import Path
import re
import smtplib
import socket
import subprocess
import time
from urllib.parse import unquote
import requests

from groq import Groq

from db import get_db
import email_delivery
from job_utils import (
    BLOCKED_SPAM_COMPANIES,
    FOREIGN_ONSITE_RE,
    TECH_ROLE_RE,
    analyze_skill_match,
    chat_json_with_fallback,
    extract_job_age_days,
    fix_mojibake,
    get_company_classification,
    is_big_mnc,
    is_eligible_location,
    is_job_expired,
    is_suspicious_or_unpaid,
    load_profile,
)

EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.(?:com|org|net|io|co|in|ai|dev|tech|uk|de))\b", re.I)
OBFUSCATED_EMAIL_RE = re.compile(
    r"\b([A-Za-z0-9._%+-]+)\s*(?:\[at\]|\(at\)|<at>)\s*([A-Za-z0-9.-]+)\s*(?:\[dot\]|\(dot\)|\.)\s*(com|org|net|io|co|in|ai|dev|tech|uk|de)\b",
    re.I,
)


def _extract_emails_from_text(raw_text: str) -> list[str]:
    """Extract both plain and lightly obfuscated ([at]/[dot]) emails without false matches."""
    decoded = html.unescape(unquote(raw_text or ""))
    found: list[str] = []
    seen: set[str] = set()
    for em in EMAIL_RE.findall(decoded):
        el = em.lower()
        if el not in seen:
            seen.add(el)
            found.append(el)
    for local, dom, tld in OBFUSCATED_EMAIL_RE.findall(decoded):
        el = f"{local}@{dom}.{tld}".lower()
        if el not in seen:
            seen.add(el)
            found.append(el)
    return found


def _load_registry_boards(section: str, fallback: list) -> list[tuple[str, str]]:
    """Merge hardcoded email-discovery boards with companies_registry.json boards."""
    seen: set[str] = set()
    merged: list[tuple[str, str]] = []
    for item in fallback:
        slug, comp = item[0], item[1]
        if slug.lower() not in seen:
            seen.add(slug.lower())
            merged.append((slug, comp))
    reg_path = Path("companies_registry.json")
    try:
        if reg_path.exists():
            reg = json.loads(reg_path.read_text(encoding="utf-8"))
            for row in reg.get(section) or []:
                slug = str(row.get("slug") or "").strip()
                comp = str(row.get("company") or slug).strip()
                if slug and slug.lower() not in seen:
                    seen.add(slug.lower())
                    merged.append((slug, comp))
    except Exception:
        pass
    return merged
HR_LOCAL_RE = re.compile(
    r"(hr|career|careers|job|jobs|talent|recruit|recruitment|recruiting|hiring|"
    r"intern|internships|campus|university|earlycareer|early|resume|resumes|fresher|join|"
    r"ceo|founder|founders|cofounder|cto|people|peopleops|"
    r"hiring-manager|hiringmanager|eng-hiring|engineering-hiring|techlead|tech-recruiting|talent-acquisition)",
    re.I,
)
LEADERSHIP_LOCAL_RE = re.compile(r"\b(?:ceo|founder|founders|cofounder|cto)\b", re.I)
BLOCKED_LOCAL_HINTS = (
    "noreply", "no-reply", "donotreply", "do-not-reply", "support", "customercare",
    "helpdesk", "ta-ops", "applicationsreview",
    "privacy", "legal", "security", "dpo", "abuse", "dmca", "press", "media",
    "investor", "billing", "invoice", "sales", "marketing", "newsletter",
    "accomm", "accomod", "accessib", "disab", "eeo", "servicenow",
    "postmaster", "webmaster", "hostmaster", "admin", "bounce", "mailer-daemon",
    "example", "sentry", "wixpress",
)
BLOCKED_EXACT_TOKENS = {"ir"}
FREE_MAIL_DOMAINS = {"gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "protonmail.com", "icloud.com"}
REGIONAL_EMAIL_TOKENS = {"us", "uk", "eu", "emea", "germany", "fr", "ca", "anz", "latam", "jp"}
NON_TECH_COMP_RE = re.compile(
    r"(?:sotheby(?:['’]?s)?|st\.?\s*jude|hospital|clinic|medical|dental|aesthetic|salon|architecture|tuomey|nevral|argilette|"
    r"abhiloans|abhi\s+loans|altfunding|alternative\s+funding|curriculum\s+associates|mortgage|insurance|auction|real\s+estate|fiserv|\bn26\b|staffing)",
    re.I,
)
_MX_CACHE: dict[str, bool] = {}
RESUME_PATH = Path("Ayush_Saraswat_resume.pdf")
BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    )
}

# Verified MNC & major India/global tech career/contact endpoints to scan automatically 24x7
MNC_CAREER_PAGES = [
    ("Wipro", "wipro.com", ["https://careers.wipro.com/"]),
    ("BrowserStack", "browserstack.com", ["https://www.browserstack.com/careers"]),
    ("Zoho", "zoho.com", ["https://www.zoho.com/careers/", "https://www.zoho.com/contactus.html"]),
    ("Freshworks", "freshworks.com", ["https://www.freshworks.com/company/careers/"]),
    ("Postman", "postman.com", ["https://www.postman.com/company/careers/"]),
    ("Razorpay", "razorpay.com", ["https://razorpay.com/jobs/", "https://razorpay.com/about/"]),
    ("Zerodha", "zerodha.com", ["https://zerodha.com/careers/", "https://zerodha.com/contact/"]),
    ("Flipkart", "flipkart.com", ["https://www.flipkartcareers.com/"]),
    ("Infosys", "infosys.com", ["https://www.infosys.com/careers/apply.html", "https://www.infosys.com/contact/india.html"]),
    ("TCS", "tcs.com", ["https://www.tcs.com/careers/india"]),
    ("HCLTech", "hcltech.com", ["https://www.hcltech.com/careers/careers-in-india"]),
    ("Tech Mahindra", "techmahindra.com", ["https://careers.techmahindra.com/"]),
    ("Capgemini", "capgemini.com", ["https://www.capgemini.com/in-en/careers/"]),
    ("Cognizant", "cognizant.com", ["https://careers.cognizant.com/india-en/"]),
    ("Swiggy", "swiggy.com", ["https://careers.swiggy.com/"]),
    ("Zomato", "zomato.com", ["https://www.zomato.com/careers"]),
    ("Meesho", "meesho.com", ["https://www.meesho.io/jobs"]),
    ("Paytm", "paytm.com", ["https://paytm.com/careers/"]),
    ("PhonePe", "phonepe.com", ["https://www.phonepe.com/careers/"]),
    ("CRED", "cred.club", ["https://careers.cred.club/"]),
    ("Groww", "groww.in", ["https://groww.in/careers"]),
    ("Persistent", "persistent.com", ["https://www.persistent.com/careers/"]),
    ("LTIMindtree", "ltimindtree.com", ["https://www.ltimindtree.com/careers/"]),
    ("Mphasis", "mphasis.com", ["https://careers.mphasis.com/"]),
    ("Coforge", "coforge.com", ["https://www.coforge.com/careers"]),
    ("Oracle", "oracle.com", ["https://www.oracle.com/in/corporate/careers/"]),
    ("Cisco", "cisco.com", ["https://www.cisco.com/c/en_in/about/careers.html"]),
    ("SAP", "sap.com", ["https://jobs.sap.com/content/Careers-in-India/?locale=en_US"]),
    ("IBM", "ibm.com", ["https://www.ibm.com/in-en/careers"]),
    ("Adobe", "adobe.com", ["https://www.adobe.com/in/careers.html"]),
    ("Salesforce", "salesforce.com", ["https://careers.salesforce.com/en/university/"]),
    ("Atlassian", "atlassian.com", ["https://www.atlassian.com/company/careers/students"]),
    ("Databricks", "databricks.com", ["https://www.databricks.com/company/careers"]),
    ("Stripe", "stripe.com", ["https://stripe.com/jobs/university"]),
    ("Zscaler", "zscaler.com", ["https://www.zscaler.com/careers"]),
    ("Okta", "okta.com", ["https://www.okta.com/company/careers/"]),
    ("ServiceNow", "servicenow.com", ["https://careers.servicenow.com/careers/early-in-career/"]),
    ("Publicis Sapient", "publicissapient.com", ["https://careers.publicissapient.com/locations/india"]),
    ("Nvidia", "nvidia.com", ["https://www.nvidia.com/en-in/about-nvidia/careers/"]),
    ("Intel", "intel.com", ["https://www.intel.com/content/www/us/en/jobs/locations/india.html"]),
    ("Qualcomm", "qualcomm.com", ["https://www.qualcomm.com/company/careers/internships"]),
    ("Deloitte", "deloitte.com", ["https://www2.deloitte.com/in/en/careers/students.html"]),
    ("Accenture", "accenture.com", ["https://www.accenture.com/in-en/careers"]),
    ("Chargebee", "chargebee.com", ["https://www.chargebee.com/company/careers/", "https://www.chargebee.com/company/about-us/"]),
    ("Hasura", "hasura.io", ["https://hasura.io/careers/", "https://hasura.io/about/"]),
    ("Sprinklr", "sprinklr.com", ["https://www.sprinklr.com/careers/", "https://www.sprinklr.com/about-us/"]),
    ("Druva", "druva.com", ["https://www.druva.com/about/careers", "https://www.druva.com/about/leadership"]),
    ("Cashfree", "cashfree.com", ["https://www.cashfree.com/careers/", "https://www.cashfree.com/about-us/"]),
    ("Juspay", "juspay.in", ["https://juspay.in/careers", "https://juspay.in/about"]),
    ("Pine Labs", "pinelabs.com", ["https://www.pinelabs.com/careers", "https://www.pinelabs.com/about-us"]),
    ("InMobi", "inmobi.com", ["https://www.inmobi.com/company/careers/", "https://www.inmobi.com/company/leadership/"]),
    ("Dream11", "dream11.com", ["https://www.dreamsports.group/careers/", "https://www.dreamsports.group/leadership/"]),
    ("Urban Company", "urbancompany.com", ["https://www.urbancompany.com/careers", "https://www.urbancompany.com/about"]),
    ("Nykaa", "nykaa.com", ["https://www.nykaa.com/careers"]),
    ("Ather Energy", "atherenergy.com", ["https://www.atherenergy.com/careers", "https://www.atherenergy.com/team"]),
    ("Sarvam AI", "sarvam.ai", ["https://www.sarvam.ai/careers", "https://www.sarvam.ai/about"]),
    ("Krutrim", "olakrutrim.com", ["https://www.olakrutrim.com/careers", "https://www.olakrutrim.com/about"]),
    ("Appsmith", "appsmith.com", ["https://www.appsmith.com/careers", "https://www.appsmith.com/about"]),
    ("Chatwoot", "chatwoot.com", ["https://www.chatwoot.com/careers", "https://www.chatwoot.com/about"]),
    ("ToolJet", "tooljet.com", ["https://www.tooljet.com/careers", "https://www.tooljet.com/about"]),
    ("SigNoz", "signoz.io", ["https://signoz.io/careers/", "https://signoz.io/about/"]),
    ("Sprinto", "sprinto.com", ["https://sprinto.com/careers/", "https://sprinto.com/about-us/"]),
    ("Plane", "plane.so", ["https://plane.so/careers", "https://plane.so/about"]),
    ("Cal.com", "cal.com", ["https://cal.com/jobs", "https://cal.com/about"]),
    ("Appwrite", "appwrite.io", ["https://appwrite.io/careers", "https://appwrite.io/company"]),
    ("Birlasoft", "birlasoft.com", ["https://www.birlasoft.com/careers"]),
    ("Zensar", "zensar.com", ["https://www.zensar.com/careers"]),
    ("Hexaware", "hexaware.com", ["https://hexaware.com/careers/"]),
    ("Tata Elxsi", "tataelxsi.com", ["https://www.tataelxsi.com/careers"]),
    ("KPIT", "kpit.com", ["https://www.kpit.com/careers/"]),
    ("Confluent", "confluent.io", ["https://www.confluent.io/careers/", "https://www.confluent.io/about/"]),
    ("HashiCorp", "hashicorp.com", ["https://www.hashicorp.com/careers"]),
    ("Grafana Labs", "grafana.com", ["https://grafana.com/about/careers/", "https://grafana.com/about/team/"]),
    ("Docker", "docker.com", ["https://www.docker.com/careers/"]),
]


def _ensure_tables(con) -> None:
    con.execute(
        """CREATE TABLE IF NOT EXISTS cold_scanned_domains (
            domain TEXT PRIMARY KEY,
            checked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    cols = {r[1] for r in con.execute("PRAGMA table_info(cold_emails)").fetchall()}
    if "followup_count" not in cols:
        con.execute("ALTER TABLE cold_emails ADD COLUMN followup_count INTEGER DEFAULT 0")
    if "followup_sent_at" not in cols:
        con.execute("ALTER TABLE cold_emails ADD COLUMN followup_sent_at TIMESTAMP")


def _is_valid_hr_email(email: str, require_hr_keyword: bool = True) -> bool:
    em = (email or "").strip().lower()
    if "@" not in em or len(em) > 90:
        return False
    local, domain = em.split("@", 1)
    if not local or not domain or "." not in domain or not re.match(r"^[a-z0-9]", local):
        return False
    if any(b in local or b in domain for b in BLOCKED_LOCAL_HINTS):
        return False
    local_tokens = {t for t in re.split(r"[._-]+", local) if t}
    if local_tokens & BLOCKED_EXACT_TOKENS:
        return False
    if local_tokens & REGIONAL_EMAIL_TOKENS:
        return False
    if "%" in local or re.match(r"^(?:20|u00)[a-z]", local):
        return False
    if any(domain.endswith(ext) for ext in (".png", ".jpg", ".jpeg", ".webp", ".svg", ".gif", ".css", ".js")):
        return False
    if domain in ("email.com", "domain.com", "fetlife.com") or local in ("your", "you", "name", "user", "test", "firstname", "lastname"):
        return False
    if domain in FREE_MAIL_DOMAINS and not HR_LOCAL_RE.search(local):
        return False
    if require_hr_keyword and not HR_LOCAL_RE.search(local):
        return False
    return True


def _is_relevant_cold_company(company: str, domain: str = "") -> bool:
    combined = f"{company or ''} {domain or ''}".strip()
    if any(b in combined.lower() for b in BLOCKED_SPAM_COMPANIES):
        return False
    if NON_TECH_COMP_RE.search(combined):
        return False
    return True


def _domain_resolves(domain: str, con=None) -> bool:
    """Verify domain has real DNS MX mail exchanger records via DoH + DB cache."""
    has_mx, _, _ = email_delivery.verify_domain_mx(con, domain)
    return has_mx


def _is_opted_out(con, email: str, domain: str) -> bool:
    try:
        row = con.execute(
            "SELECT 1 FROM email_optouts WHERE pattern=? OR pattern=? LIMIT 1",
            ((email or "").strip().lower(), (domain or "").strip().lower()),
        ).fetchone()
        return row is not None
    except Exception:
        return False


def _queue_contact(
    con,
    email: str,
    company: str,
    role_focus: str,
    source: str,
    source_url: str = "",
) -> int:
    em = (email or "").strip().lower()
    if "@" not in em:
        return 0
    domain = em.split("@", 1)[1]
    if _is_opted_out(con, em, domain):
        return 0
    comp = fix_mojibake(company or domain.split(".")[0].title()).strip()
    if not _is_relevant_cold_company(comp, domain):
        return 0
    exists = con.execute(
        "SELECT 1 FROM cold_emails WHERE email=? OR (domain=? AND status IN ('QUEUED', 'SENT', 'REPLIED')) LIMIT 1",
        (em, domain),
    ).fetchone()
    if exists:
        return 0
    if not _domain_resolves(domain, con=con):
        return 0
    con.execute(
        """INSERT OR IGNORE INTO cold_emails (email, company, domain, role_focus, source, source_url, status, delivery_status)
           VALUES (?, ?, ?, ?, ?, ?, 'QUEUED', 'QUEUED')""",
        (em, comp, domain, role_focus[:160], source, source_url[:300]),
    )
    return 1


def _scan_urls_for_hr_emails(company: str, domain_hint: str, urls: list[str]) -> list[tuple[str, str, str]]:
    hits: list[tuple[str, str, str]] = []
    seen_em: set[str] = set()
    for u in urls:
        try:
            r = requests.get(u, headers=BROWSER_HEADERS, timeout=7)
            if r.status_code != 200:
                continue
            for el in _extract_emails_from_text(r.text):
                if el in seen_em:
                    continue
                if not _is_valid_hr_email(el, require_hr_keyword=True):
                    continue
                seen_em.add(el)
                hits.append((el, company, u))
        except Exception:
            continue
    return hits


def _discover_from_db_descriptions(con) -> int:
    """Extract verified recruiting emails already embedded inside vetted sector job descriptions."""
    added = 0
    rows = con.execute(
        """SELECT company, title, description, url, score, status
           FROM applications
           WHERE description LIKE '%@%'
           ORDER BY COALESCE(score, 0) DESC, id DESC"""
    ).fetchall()
    for r in rows:
        company = r["company"] or ""
        title = r["title"] or ""
        desc = r["description"] or ""
        if is_suspicious_or_unpaid(title, company, desc):
            continue
        if not (TECH_ROLE_RE.search(f"{title} {desc[:400]}") or is_big_mnc(company)):
            continue
        for em in _extract_emails_from_text(desc):
            if _is_valid_hr_email(em, require_hr_keyword=False):
                added += _queue_contact(
                    con,
                    em,
                    company,
                    title or "Software / Backend Engineering",
                    "Job Description",
                    r["url"] or "",
                )
                break
    return added


def _extract_hn_role_focus(header: str, plain: str) -> str:
    """Build a concise, real role/product snippet from an HN Who's Hiring comment."""
    clean_hdr = re.sub(r"https?://\S+", "", header).strip(" |-–:")
    body = re.sub(r"https?://\S+", "", plain)
    body = re.sub(r"\s+", " ", body).strip()
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+|\s+\|\s+", body) if len(p.strip()) > 12]
    focus = ""
    for part in parts[:8]:
        if re.search(r"@", part):
            continue
        if TECH_ROLE_RE.search(part) or re.search(r"\b(?:hiring|engineer|intern|backend|software|ai|api|stack|build)\b", part, re.I):
            focus = part
            break
    if not focus and clean_hdr:
        focus = clean_hdr
    if clean_hdr and focus and clean_hdr.lower() not in focus.lower():
        snippet = f"{clean_hdr} — {focus}"
    else:
        snippet = focus or clean_hdr or "Backend / Software / AI Engineering"
    return snippet[:200]


def _discover_from_hn_hiring(con) -> int:
    """Fetch direct hiring/recruiter emails from Ask HN: Who is hiring threads posted in the last 45 days."""
    _ensure_tables(con)
    scanned = {r[0] for r in con.execute("SELECT domain FROM cold_scanned_domains").fetchall()}
    cutoff_ts = int(time.time()) - 45 * 86400
    added = 0
    try:
        r = requests.get(
            "https://hn.algolia.com/api/v1/search_by_date",
            params={"query": '"Ask HN: Who is hiring"', "tags": "ask_hn", "hitsPerPage": 6},
            timeout=12,
        )
        if r.status_code != 200 or not r.json().get("hits"):
            return 0
        hits = r.json().get("hits", [])[:6]
        target_sids = []
        for idx, hit in enumerate(hits):
            sid = hit.get("objectID")
            created_i = int(hit.get("created_at_i") or 0)
            if not sid or "who is hiring" not in (hit.get("title") or "").lower():
                continue
            if created_i and created_i < cutoff_ts:
                continue
            # Always scan newest active thread; skip historical ones already scanned
            if idx > 0 and f"hn_story:{sid}" in scanned:
                continue
            target_sids.append((idx, sid))

        def _fetch_story(item):
            idx, sid = item
            try:
                return idx, sid, requests.get(f"https://hn.algolia.com/api/v1/items/{sid}", timeout=12).json()
            except Exception:
                return idx, sid, {}

        with ThreadPoolExecutor(max_workers=4) as ex:
            stories = list(ex.map(_fetch_story, target_sids))

        for idx, sid, story in stories:
            if idx > 0 and story:
                con.execute("INSERT OR IGNORE INTO cold_scanned_domains (domain) VALUES (?)", (f"hn_story:{sid}",))
            for c in story.get("children") or []:
                raw_html = html.unescape(c.get("text") or "")
                plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw_html)).strip()
                if not TECH_ROLE_RE.search(plain):
                    continue
                first_line = html.unescape(raw_html).replace("<p>", "\n").replace("<br>", "\n")
                first_line = re.sub(r"<[^>]+>", " ", first_line).strip().splitlines()
                header = first_line[0][:140].strip() if first_line else plain[:140]
                if "applications closed" in header.lower() or re.match(r"^(?:location:|seeking\s)", header, re.I):
                    continue
                if FOREIGN_ONSITE_RE.search(header) and not is_eligible_location(header, plain[:250], "remote" in header.lower()):
                    continue
                if not is_eligible_location(header, plain[:250], "remote" in plain[:300].lower()):
                    continue
                has_early = bool(re.search(r"\b(?:intern|junior|new\s*grad|entry[- ]level|all\s*levels?)\b", plain[:500], re.I))
                if not has_early and re.search(
                    r"\b(?:senior\s+only|staff\s+only|principal\s+only|(?:5|6|7|8|10)\+?\s*years?\b)\b",
                    plain[:500],
                    re.I,
                ):
                    continue
                ems = [e for e in _extract_emails_from_text(plain) if _is_valid_hr_email(e, require_hr_keyword=False)]
                if not ems:
                    continue
                company = re.sub(r"\s*\(?\s*https?://[^\s)]+\s*\)?", "", header.split("|")[0]).strip()[:60] or ems[0].split("@")[1].split(".")[0].title()
                role_focus = _extract_hn_role_focus(header, plain)
                added += _queue_contact(
                    con,
                    ems[0],
                    company,
                    role_focus,
                    "HN Who's Hiring",
                    f"https://news.ycombinator.com/item?id={c.get('id', sid)}",
                )
    except Exception as e:
        print(f"Cold outreach HN scan skipped: {e}")
    return added


GREENHOUSE_MNC_EMAIL_BOARDS = [
    ("rubrik", "Rubrik"),
    ("purestorage", "Pure Storage"),
    ("reddit", "Reddit"),
    ("druva", "Druva"),
    ("databricks", "Databricks"),
    ("okta", "Okta"),
    ("zscaler", "Zscaler"),
    ("twilio", "Twilio"),
    ("mongodb", "MongoDB"),
    ("elastic", "Elastic"),
    ("stripe", "Stripe"),
    ("postman", "Postman"),
    ("browserstack", "BrowserStack"),
    ("razorpay", "Razorpay"),
    ("groww", "Groww"),
    ("coinbase", "Coinbase"),
    ("airbnb", "Airbnb"),
    ("samsara", "Samsara"),
    ("toast", "Toast"),
    ("figma", "Figma"),
    ("scaleai", "Scale AI"),
    ("canonical", "Canonical"),
    ("gitlab", "GitLab"),
    ("dropbox", "Dropbox"),
    ("nutanix", "Nutanix"),
    ("block", "Block"),
    ("waymo", "Waymo"),
    ("anthropic", "Anthropic"),
    ("cloudflare", "Cloudflare"),
]


def _discover_from_greenhouse_mncs(con, max_boards_per_run: int = 12) -> int:
    """Scan full Greenhouse MNC job HTML descriptions (?content=true) for direct HR/TA emails (3-day rolling refresh)."""
    _ensure_tables(con)
    cutoff_3d = (datetime.now(timezone.utc) - timedelta(days=3)).strftime("%Y-%m-%d %H:%M:%S")
    con.execute("DELETE FROM cold_scanned_domains WHERE domain LIKE 'gh_board:%' AND checked_at < ?", (cutoff_3d,))
    scanned = {r[0] for r in con.execute("SELECT domain FROM cold_scanned_domains").fetchall()}
    all_gh = _load_registry_boards("greenhouse", GREENHOUSE_MNC_EMAIL_BOARDS)
    batch = [(slug, comp) for slug, comp in all_gh if f"gh_board:{slug}" not in scanned][:max_boards_per_run]
    if not batch:
        return 0

    def _fetch_gh_emails(item):
        slug, comp = item
        found = []
        try:
            r = requests.get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true", timeout=10)
            if r.status_code != 200:
                return slug, comp, []
            seen = set()
            for j in r.json().get("jobs", [])[:60]:
                for el in _extract_emails_from_text(j.get("content") or ""):
                    if el in seen or not _is_valid_hr_email(el, require_hr_keyword=True):
                        continue
                    seen.add(el)
                    found.append((el, j.get("absolute_url") or ""))
        except Exception:
            pass
        return slug, comp, found

    added = 0
    with ThreadPoolExecutor(max_workers=6) as ex:
        results = list(ex.map(_fetch_gh_emails, batch))
    for slug, comp, hits in results:
        con.execute("INSERT OR IGNORE INTO cold_scanned_domains (domain) VALUES (?)", (f"gh_board:{slug}",))
        for em, src_url in hits:
            added += _queue_contact(
                con,
                em,
                comp,
                "Software / Backend / AI Engineering",
                "MNC Job Board JD",
                src_url,
            )
    con.commit()
    return added


ATS_EMAIL_BOARDS = [
    ("ashby", "coder", "Coder"),
    ("ashby", "deepgram", "Deepgram"),
    ("ashby", "livekit", "LiveKit"),
    ("ashby", "ramp", "Ramp"),
    ("ashby", "cohere", "Cohere"),
    ("ashby", "elevenlabs", "ElevenLabs"),
    ("ashby", "perplexity", "Perplexity"),
    ("ashby", "railway", "Railway"),
    ("ashby", "incident", "incident.io"),
    ("ashby", "notion", "Notion"),
    ("ashby", "openai", "OpenAI"),
    ("ashby", "supabase", "Supabase"),
    ("ashby", "render", "Render"),
    ("ashby", "vanta", "Vanta"),
    ("ashby", "resend", "Resend"),
    ("ashby", "replit", "Replit"),
    ("ashby", "linear", "Linear"),
    ("ashby", "posthog", "PostHog"),
    ("ashby", "modal", "Modal"),
    ("ashby", "sentry", "Sentry"),
    ("lever", "veeva", "Veeva Systems"),
    ("lever", "paytm", "Paytm"),
    ("lever", "meesho", "Meesho"),
    ("lever", "cred", "CRED"),
    ("lever", "coupa", "Coupa"),
]


def _discover_from_ats_boards(con, max_boards_per_run: int = 16) -> int:
    """Scan Ashby, Lever & Recruitee public job descriptions for direct recruiting emails (3-day rolling refresh)."""
    _ensure_tables(con)
    cutoff_3d = (datetime.now(timezone.utc) - timedelta(days=3)).strftime("%Y-%m-%d %H:%M:%S")
    con.execute("DELETE FROM cold_scanned_domains WHERE domain LIKE 'ats:%' AND checked_at < ?", (cutoff_3d,))
    scanned = {r[0] for r in con.execute("SELECT domain FROM cold_scanned_domains").fetchall()}

    all_boards = list(ATS_EMAIL_BOARDS)
    seen_pairs = {(k, s.lower()) for k, s, _ in all_boards}
    for kind in ("ashby", "lever", "recruitee"):
        for slug, comp in _load_registry_boards(kind, []):
            if (kind, slug.lower()) not in seen_pairs:
                seen_pairs.add((kind, slug.lower()))
                all_boards.append((kind, slug, comp))

    batch = [
        (kind, slug, comp)
        for kind, slug, comp in all_boards
        if f"ats:{kind}:{slug}" not in scanned
    ][:max_boards_per_run]
    if not batch:
        return 0

    def _fetch_ats(item):
        kind, slug, comp = item
        found = []
        try:
            if kind == "ashby":
                r = requests.get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}", timeout=8)
                jobs = r.json().get("jobs", [])[:50] if r.status_code == 200 else []
                get_text = lambda j: unquote(j.get("descriptionPlain") or j.get("descriptionHtml") or "")
                get_url = lambda j: j.get("applyUrl") or j.get("jobUrl") or ""
            elif kind == "recruitee":
                r = requests.get(f"https://{slug}.recruitee.com/api/offers/", timeout=8)
                jobs = r.json().get("offers", [])[:50] if r.status_code == 200 else []
                get_text = lambda j: unquote(j.get("description") or "")
                get_url = lambda j: j.get("careers_url") or ""
            else:
                r = requests.get(f"https://api.lever.co/v0/postings/{slug}", params={"mode": "json"}, timeout=8)
                jobs = r.json()[:50] if r.status_code == 200 and isinstance(r.json(), list) else []
                get_text = lambda j: unquote(j.get("descriptionPlain") or j.get("description") or "")
                get_url = lambda j: j.get("applyUrl") or j.get("hostedUrl") or ""
            seen = set()
            for j in jobs:
                for el in _extract_emails_from_text(get_text(j)):
                    if el in seen or not _is_valid_hr_email(el, require_hr_keyword=True):
                        continue
                    seen.add(el)
                    found.append((el, get_url(j)))
        except Exception:
            pass
        return kind, slug, comp, found

    added = 0
    with ThreadPoolExecutor(max_workers=6) as ex:
        results = list(ex.map(_fetch_ats, batch))
    for kind, slug, comp, hits in results:
        con.execute("INSERT OR IGNORE INTO cold_scanned_domains (domain) VALUES (?)", (f"ats:{kind}:{slug}",))
        for em, src_url in hits:
            added += _queue_contact(
                con,
                em,
                comp,
                "Software / Backend / AI Engineering",
                "ATS Job Board JD",
                src_url,
            )
    con.commit()
    return added


def _discover_from_mnc_pages(con, max_domains_per_run: int = 35) -> int:
    """Incrementally scan MNC & discovered tech company career/leadership pages (35 per 10-min run, 24x7)."""
    _ensure_tables(con)
    scanned = {r[0] for r in con.execute("SELECT domain FROM cold_scanned_domains").fetchall()}

    batch: list[tuple[str, str, list[str]]] = []
    seen_domains = set(scanned)
    for comp, dom, urls in MNC_CAREER_PAGES:
        if dom not in seen_domains:
            batch.append((comp, dom, urls))
            seen_domains.add(dom)
        if len(batch) >= max_domains_per_run:
            break

    if len(batch) < max_domains_per_run:
        rows = con.execute(
            """SELECT company FROM applications
               WHERE company IS NOT NULL AND company != ''
               GROUP BY company
               ORDER BY MAX(COALESCE(score, 0)) DESC, MAX(id) DESC LIMIT 600"""
        ).fetchall()
        for r in rows:
            if len(batch) >= max_domains_per_run:
                break
            comp = fix_mojibake(r["company"] or "").strip()
            slug = re.sub(r"[^a-z0-9]", "", comp.lower())
            if len(slug) < 3 or not _is_relevant_cold_company(comp, f"{slug}.com"):
                continue
            dom = f"{slug}.com"
            if dom in seen_domains:
                continue
            seen_domains.add(dom)
            batch.append(
                (
                    comp,
                    dom,
                    [
                        f"https://{dom}/careers",
                        f"https://{dom}/jobs",
                        f"https://{dom}/about",
                        f"https://{dom}/team",
                        f"https://{dom}/contact",
                        f"https://{slug}.in/careers",
                    ],
                )
            )

    if not batch:
        # Cycle completed across all known domains — clear old scan cache (> 14 days) so MNCs refresh periodically
        cutoff_14d = (datetime.now(timezone.utc) - timedelta(days=14)).strftime("%Y-%m-%d %H:%M:%S")
        con.execute("DELETE FROM cold_scanned_domains WHERE checked_at < ?", (cutoff_14d,))
        con.commit()
        return 0

    added = 0
    with ThreadPoolExecutor(max_workers=8) as ex:
        results = list(ex.map(lambda item: _scan_urls_for_hr_emails(*item), batch))

    for (_, dom, _), hits in zip(batch, results):
        con.execute("INSERT OR IGNORE INTO cold_scanned_domains (domain) VALUES (?)", (dom,))
        for em, comp, src_url in hits:
            local = em.split("@", 1)[0]
            if LEADERSHIP_LOCAL_RE.search(local):
                role_label = "CEO / Founder Leadership — Software & AI Engineering"
                src_label = "Company Leadership Page"
            else:
                role_label = "Software / Backend / AI Engineering"
                src_label = "Company Career Page"
            added += _queue_contact(
                con,
                em,
                comp,
                role_label,
                src_label,
                src_url,
            )
    con.commit()
    return added


def _sync_manual_cold_contacts(con) -> int:
    """Ingest user-added HR/Hiring Manager/CEO referral contacts from local & GitHub manual_cold_contacts.json."""
    entries: list[dict] = []
    local_path = Path("data/manual_cold_contacts.json")
    try:
        if local_path.exists():
            raw = json.loads(local_path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                entries.extend(x for x in raw if isinstance(x, dict))
    except Exception:
        pass
    try:
        resp = requests.get(
            "https://raw.githubusercontent.com/ayush5002466/job-agent/main/data/manual_cold_contacts.json",
            timeout=8,
        )
        if resp.status_code == 200 and isinstance(resp.json(), list):
            entries.extend(x for x in resp.json() if isinstance(x, dict))
    except Exception:
        pass

    added = 0
    seen_emails: set[str] = set()
    for item in entries:
        em = (item.get("email") or "").strip().lower()
        if not em or em in seen_emails:
            continue
        seen_emails.add(em)
        comp = (item.get("company") or "").strip()
        role_focus = (item.get("role_focus") or "Hiring Manager / Warm Referral").strip()
        src = (item.get("source") or "Manual Hiring Manager / Referral").strip()
        src_url = (item.get("source_url") or "").strip()
        if not _is_valid_hr_email(em, require_hr_keyword=False):
            continue
        added += _queue_contact(con, em, comp, role_focus, src, src_url)
    con.commit()
    return added


def discover_hr_contacts(con=None) -> int:
    """Run all automated HR/recruiting email finders and return newly queued count."""
    con = con or get_db()
    _ensure_tables(con)
    n_manual = _sync_manual_cold_contacts(con)
    # Clean up malformed URL-encoded %20 emails and auto-responder queues
    con.execute(
        """UPDATE cold_emails
           SET status='FAILED', domain='invalid-encoded', error_msg='Malformed %20 email prefix'
           WHERE email LIKE '20%' AND domain='ltm.com'"""
    )
    for row in con.execute("SELECT id, email, company, domain, source, role_focus FROM cold_emails WHERE status='QUEUED'").fetchall():
        em = row["email"] or ""
        comp = row["company"] or ""
        dom = row["domain"] or ""
        src = row["source"] or ""
        if _is_opted_out(con, em, dom):
            continue
        if not _is_valid_hr_email(em, require_hr_keyword=False):
            con.execute(
                "UPDATE cold_emails SET status='SKIPPED', error_msg='Filtered regional/auto-responder/invalid HR inbox' WHERE id=?",
                (row["id"],),
            )
            continue
        if not _is_relevant_cold_company(comp, dom):
            con.execute(
                "UPDATE cold_emails SET status='SKIPPED', error_msg='Filtered non-tech/non-target sector company' WHERE id=?",
                (row["id"],),
            )
            continue
        if not _domain_resolves(dom, con=con):
            con.execute(
                "UPDATE cold_emails SET status='SKIPPED', delivery_status='INVALID_ADDRESS', error_msg='Filtered domain with no active DNS MX record' WHERE id=?",
                (row["id"],),
            )
            continue
        if src in ("HN Who's Hiring", "HN Who is Hiring") and (row["role_focus"] or "").strip() in (
            "Backend / Software / AI Engineering",
            "Backend / Software Engineering (Remote/India)",
        ):
            con.execute(
                "UPDATE cold_emails SET status='SKIPPED', error_msg='Filtered stale generic HN thread contact (refresh via <45d threads)' WHERE id=?",
                (row["id"],),
            )
    n_db = _discover_from_db_descriptions(con)
    n_hn = _discover_from_hn_hiring(con)
    n_gh = _discover_from_greenhouse_mncs(con, max_boards_per_run=12)
    n_ats = _discover_from_ats_boards(con, max_boards_per_run=16)
    n_mnc = _discover_from_mnc_pages(con, max_domains_per_run=35)
    con.commit()
    total = n_manual + n_db + n_hn + n_gh + n_ats + n_mnc
    if total:
        print(f"📧 Discovered {total} new HR/CEO/HM contacts (Manual: {n_manual}, DB: {n_db}, HN: {n_hn}, GH MNC: {n_gh}, ATS: {n_ats}, MNC Pages: {n_mnc}).")
    return total


def _fallback_cold_email(
    company: str,
    role_focus: str,
    profile: dict,
    referral_ctx: dict | None = None,
) -> tuple[str, str]:
    name = profile.get("name", "Ayush Saraswat")
    links = profile.get("links") or {}
    github = links.get("github", "https://github.com/ayush5002466")
    portfolio = links.get("portfolio", "https://my-portfolio-six-theta-yil8fepa0s.vercel.app/")
    phone = profile.get("phone", "+919555171241")

    role_text = (role_focus or "Software & Backend Engineering").strip()
    if referral_ctx and referral_ctx.get("title"):
        open_title = referral_ctx["title"]
        open_url = referral_ctx.get("url") or ""
        matched = referral_ctx.get("matched_skills") or []
        age_days = referral_ctx.get("age_days")
        fresh_note = "just posted within the last 24 hours " if (age_days is not None and age_days <= 1) else ""
        skill_note = f" (matching {', '.join(matched[:4])})" if matched else ""
        url_line = f"\nRole link: {open_url}" if open_url else ""
        subject = f"Warm Referral / Hiring Manager Inquiry: {open_title} at {company} — {name}"
        body = (
            f"Hello {company} Team,\n\n"
            f"I noticed the {open_title} opening {fresh_note}at {company} and wanted to reach out directly regarding a quick warm referral "
            f"or hiring manager review.{url_line}\n\n"
            f"I am {name}, a third-year B.Tech CSE (AI) student at PSIT, AKTU (Kanpur, India, graduating 2028){skill_note}. "
            f"Recently, I built a Dockerized Task Manager REST API (Java 21, Spring Boot, Spring Data JPA, PostgreSQL 17, JUnit 5) "
            f"and an Autonomous AI Job Agent (Python, SQLite, Playwright, GitHub Actions).\n\n"
            f"I have attached my resume PDF—if this aligns with the hiring team's needs, I would be truly grateful if you could point me to the hiring manager or consider passing my profile along.\n\n"
            f"Best regards,\n{name}\n"
            f"GitHub: {github}\n"
            f"Portfolio: {portfolio}\n"
            f"Phone: {phone}\n"
        )
        return subject[:160], body

    subject = f"Software / Backend Engineering Intern & Entry-Level Inquiry — {company} ({name})"
    body = (
        f"Hello {company} Recruiting Team,\n\n"
        f"I am {name}, a third-year B.Tech CSE (AI) student at PSIT, AKTU (Kanpur, India, graduating 2028), "
        f"reaching out after seeing {company}'s work on {role_text}.\n\n"
        f"My core stack includes Java 21, Spring Boot, PostgreSQL 17, Docker, Python, REST APIs, and Playwright. "
        f"Recently, I built a Dockerized Task Manager REST API (Spring Boot, Spring Data JPA, PostgreSQL 17, OpenAPI/Swagger, JUnit 5) "
        f"and an automated end-to-end job workflow platform using Python, SQLite, Playwright, and GitHub Actions.\n\n"
        f"I would love to be considered for Software, Backend, or AI Engineering internship/entry-level roles at {company}. "
        f"My resume is attached for your review—thank you for your time.\n\n"
        f"Best regards,\n{name}\n"
        f"GitHub: {github}\n"
        f"Portfolio: {portfolio}\n"
        f"Phone: {phone}\n"
    )
    return subject[:160], body


def _find_open_role_context(con, company: str, profile: dict | None = None) -> dict | None:
    """Find the freshest non-expired (<=21d) active role at company for Hiring Manager / Warm Referral outreach."""
    if con is None or not company:
        return None
    try:
        rows = con.execute(
            """SELECT title, url, description, score, created_at FROM applications
               WHERE LOWER(company) = LOWER(?) AND COALESCE(score, 0) >= 60 AND status != 'REJECTED'
               ORDER BY COALESCE(score, 0) DESC, id DESC LIMIT 8""",
            (company.strip(),),
        ).fetchall()
        candidates = []
        for row in rows:
            desc = row["description"] or ""
            if is_job_expired(desc, fallback_ts=row["created_at"], max_age_days=21):
                continue
            age = extract_job_age_days(desc, fallback_ts=row["created_at"])
            matched, _ = analyze_skill_match(row["title"] or "", desc, profile=profile)
            candidates.append((
                0 if (age is not None and age <= 1) else (age if age is not None else 10),
                -(row["score"] or 0),
                {
                    "title": row["title"] or "",
                    "url": row["url"] or "",
                    "age_days": age,
                    "matched_skills": matched,
                },
            ))
        if candidates:
            candidates.sort(key=lambda x: (x[0], x[1]))
            return candidates[0][2]
    except Exception:
        pass
    return None


def _lookup_company_context(con, company: str, role_focus: str) -> str:
    """Enrich cold email context using the freshest open non-expired role in applications."""
    ctx = _find_open_role_context(con, company)
    if ctx and ctx["title"] and ctx["title"].lower() not in (role_focus or "").lower():
        return f"{ctx['title']} ({role_focus})" if role_focus else ctx["title"]
    return role_focus


def draft_cold_email(company: str, role_focus: str, profile: dict, con=None) -> tuple[str, str]:
    """Generate a concise tailored cold email / warm-referral Hiring Manager pitch grounded in profile facts."""
    referral_ctx = _find_open_role_context(con, company, profile=profile)
    enriched_focus = _lookup_company_context(con, company, role_focus)
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        return _fallback_cold_email(company, enriched_focus, profile, referral_ctx=referral_ctx)

    links = profile.get("links") or {}
    referral_block = ""
    outreach_goal = f"HR/Recruiting/Leadership team at {company}"
    if referral_ctx and referral_ctx.get("title"):
        outreach_goal = f"Hiring Manager / Team Contact at {company} asking politely for a warm referral or brief hiring manager review"
        age_txt = "posted within the last 24h" if (referral_ctx.get("age_days") is not None and referral_ctx["age_days"] <= 1) else "currently open"
        skills_txt = ", ".join(referral_ctx.get("matched_skills") or []) or "Java 21, Spring Boot, Python, Docker"
        referral_block = (
            f"\n- Active Open Role ({age_txt}): {referral_ctx['title']}"
            f"\n- Role URL: {referral_ctx.get('url', '')}"
            f"\n- Key Matched Resume Skills: {skills_txt}"
            "\n- Ask politely for a quick referral or forwarding to the hiring manager (do NOT claim you already know them)."
        )

    prompt = f"""Write a short, high-signal email to the {outreach_goal}.

TARGET CONTEXT:
- Company: {company}
- Specific team/role/product focus: {enriched_focus or 'Software / Backend Engineering Intern & Entry-Level roles'}{referral_block}

CANDIDATE FACTS (STRICT — USE ONLY THESE):
- Name: {profile.get('name', 'Ayush Saraswat')}
- Education: 3rd-year B.Tech CSE (AI), PSIT AKTU, Kanpur, India (2024-2028)
- Skills: Java 21, Spring Boot, PostgreSQL 17, SQLite, Docker, Python, Playwright, REST APIs, GitHub Actions
- Projects:
  1) Task Manager REST API (Java 21, Spring Boot, Spring Data JPA, PostgreSQL 17, Docker Compose, Swagger/OpenAPI, JUnit 5)
  2) Autonomous AI Job Agent (Python, SQLite, Playwright, Groq/Llama 3, GitHub Actions)
- Links: GitHub {links.get('github', '')}, Portfolio {links.get('portfolio', '')}
- Phone: {profile.get('phone', '+919555171241')}

RULES:
- 115-150 words body, crisp and respectful, mention resume PDF is attached.
- Do not invent prior full-time experience, fake metrics, or fake acquaintance.
- Return JSON only: {{"subject": "...", "body": "..."}}"""

    try:
        client = Groq(api_key=api_key)
        data = chat_json_with_fallback(client, prompt)
        subj = (data.get("subject") or "").strip()
        body = (data.get("body") or "").strip()
        if subj and body:
            return subj[:160], body
    except Exception as e:
        print(f"Groq cold email draft fallback ({company}): {e}")
    return _fallback_cold_email(company, enriched_focus, profile, referral_ctx=referral_ctx)


def draft_followup_email(company: str, orig_subject: str, role_focus: str, profile: dict) -> tuple[str, str]:
    """Build a crisp, polite 1-week follow-up email (never repeated more than once per contact)."""
    name = profile.get("name", "Ayush Saraswat")
    links = profile.get("links") or {}
    github = links.get("github", "https://github.com/ayush5002466")
    portfolio = links.get("portfolio", "https://my-portfolio-six-theta-yil8fepa0s.vercel.app/")
    base_subj = (orig_subject or f"Software / Backend Engineering Inquiry — {company}").strip()
    subj = base_subj if base_subj.lower().startswith("re:") else f"Re: {base_subj}"
    focus_line = f" regarding {role_focus}" if role_focus else ""
    body = (
        f"Hello {company} Team,\n\n"
        f"I hope your week is going well. I am gently following up on my note from last week{focus_line}.\n\n"
        f"I am {name} (B.Tech CSE AI, PSIT AKTU, graduating 2028) working with Java 21, Spring Boot, PostgreSQL 17, Docker, Python, "
        f"and REST APIs, and would love to be considered for any Software, Backend, or AI Engineering internship or entry-level openings.\n\n"
        f"I have re-attached my resume PDF for convenience. Thank you very much for your time.\n\n"
        f"Best regards,\n{name}\n"
        f"GitHub: {github}\n"
        f"Portfolio: {portfolio}\n"
    )
    return subj[:160], body


def _select_due_followups(con, limit: int = 1) -> list:
    """Select verified SENT contacts >= 7 days old with 0 prior follow-ups, skipping bounces, auto-responders & human replies."""
    if limit <= 0:
        return []
    now_utc = datetime.now(timezone.utc)
    cutoff_7d = (now_utc - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
    now_utc_str = now_utc.strftime("%Y-%m-%d %H:%M:%S")
    rows = con.execute(
        """SELECT * FROM cold_emails
           WHERE status='SENT'
             AND COALESCE(followup_count, 0) = 0
             AND sent_at IS NOT NULL
             AND sent_at <= ?
           ORDER BY sent_at ASC, id ASC""",
        (cutoff_7d,),
    ).fetchall()
    if not rows:
        return []

    bad_domains = {
        r[0].lower()
        for r in con.execute(
            "SELECT subject FROM knowledge_facts WHERE predicate='email_outcome' AND object IN ('hard_bounce', 'auto_responder')"
        ).fetchall()
        if r[0]
    }
    skip_companies = {
        r[0].lower()
        for r in con.execute(
            "SELECT company_name FROM company_knowledge WHERE strategy IN ('AVOID_BOUNCE', 'AUTO_RESPONDER', 'HUMAN_RESPONSIVE') OR COALESCE(hr_human_reply_count, 0) > 0"
        ).fetchall()
        if r[0]
    }
    replied_domains: set[str] = set()
    replied_companies: set[str] = set()
    try:
        for gr in con.execute("SELECT sender, company FROM gmail_responses").fetchall():
            sd = (gr["sender"] or "").split("@")[-1].rstrip(">").strip().lower()
            if sd:
                replied_domains.add(sd)
            rc = re.sub(r"[^a-z0-9]+", " ", (gr["company"] or "").lower()).strip()
            if rc:
                replied_companies.add(rc)
    except Exception:
        pass

    due = []
    for r in rows:
        em = (r["email"] or "").strip().lower()
        comp = (r["company"] or "").strip()
        dom = (r["domain"] or "").strip().lower()
        comp_norm = re.sub(r"[^a-z0-9]+", " ", comp.lower()).strip()
        if dom in bad_domains or dom in replied_domains or comp.lower() in skip_companies or comp_norm in replied_companies:
            continue
        if _is_opted_out(con, em, dom):
            continue
        if not _is_valid_hr_email(em, require_hr_keyword=False):
            continue
        if not _is_relevant_cold_company(comp, dom):
            continue
        if not _domain_resolves(dom, con=con):
            continue
        if "delivery_status" in r.keys() and r["delivery_status"] in ("DELIVERY_PENDING", "PERMANENT_BOUNCE", "INVALID_ADDRESS"):
            continue
        if "gmail_retry_until" in r.keys() and r["gmail_retry_until"]:
            retry_norm = str(r["gmail_retry_until"]).replace("T", " ").rstrip("Z")[:19]
            if retry_norm > now_utc_str:
                continue
        due.append(r)
        if len(due) >= limit:
            break
    return due


def send_queued_cold_emails(con=None, max_per_run: int = 3) -> int:
    """Safely send queued cold emails + 1-week follow-ups 24x7 within daily anti-spam cap."""
    gmail_user = os.getenv("GMAIL_USER", "").strip()
    gmail_pass = os.getenv("GMAIL_APP_PASSWORD", "").strip()
    if not gmail_user or not gmail_pass:
        print("Gmail credentials not set; skipping automated cold email sending.")
        return 0
    if not RESUME_PATH.exists():
        print(f"Resume PDF missing at {RESUME_PATH}; skipping cold email sending.")
        return 0

    try:
        daily_cap = max(1, min(25, int(os.getenv("COLD_EMAIL_DAILY_LIMIT", "12"))))
    except ValueError:
        daily_cap = 12

    con = con or get_db()
    _ensure_tables(con)

    now_utc = datetime.now(timezone.utc)
    now_utc_str = now_utc.strftime("%Y-%m-%d %H:%M:%S")
    cutoff_24h = (now_utc - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")

    # Check sender account health / active rate-limit cooldown
    sh = con.execute("SELECT status, rate_limited_until, last_error FROM sender_account_health WHERE account=?", (gmail_user,)).fetchone()
    if sh:
        if sh["status"] == "AUTH_ERROR":
            print(f"🚨 Gmail sender {gmail_user} has AUTH_ERROR ({sh['last_error']}); aborting outreach until fixed.")
            return 0
        if sh["rate_limited_until"]:
            rl_norm = str(sh["rate_limited_until"]).replace("T", " ").rstrip("Z")[:19]
            if rl_norm > now_utc_str:
                print(f"⏸️ Gmail sender {gmail_user} rate-limited until {sh['rate_limited_until']} UTC; skipping run.")
                return 0

    sent_24h = con.execute(
        """SELECT COUNT(*) FROM cold_emails
           WHERE (status='SENT' AND sent_at >= ?)
              OR (followup_sent_at IS NOT NULL AND followup_sent_at >= ?)""",
        (cutoff_24h, cutoff_24h),
    ).fetchone()[0]
    remaining_today = daily_cap - sent_24h
    if remaining_today <= 0:
        print(f"⏸️ Cold email daily safety cap reached ({sent_24h}/{daily_cap} sent in last 24h).")
        return 0

    import knowledge

    run_budget = min(max_per_run, remaining_today)
    due_followups = _select_due_followups(con, limit=min(1, run_budget))
    fresh_budget = max(0, run_budget - len(due_followups))
    selected = (
        knowledge.select_outreach_targets(con, max_per_run=fresh_budget, limit_pool=remaining_today)
        if fresh_budget > 0
        else []
    )
    batch = [row for row, _ in selected]
    if len(batch) < fresh_budget:
        extra_followups = _select_due_followups(con, limit=run_budget - len(batch))
        due_ids = {r["id"] for r in due_followups}
        for er in extra_followups:
            if er["id"] not in due_ids:
                due_followups.append(er)

    if not batch and not due_followups:
        return 0
    profile = load_profile()
    resume_bytes = RESUME_PATH.read_bytes()
    sender_name = profile.get("name", "Ayush Saraswat")

    sent_count = 0
    for row in batch:
        to_email = (row["email"] or "").strip()
        dom = to_email.split("@", 1)[1].lower() if "@" in to_email else ""
        if _is_opted_out(con, to_email, dom):
            con.execute("UPDATE cold_emails SET status='SKIPPED', delivery_status='INVALID_ADDRESS', error_msg='Opt-out suppression list' WHERE id=?", (row["id"],))
            con.commit()
            continue
        if "delivery_status" in row.keys() and row["delivery_status"] in ("DELIVERY_PENDING", "SENT_TO_GMAIL", "DELIVERED"):
            continue
        company = row["company"] or "Company"
        role_focus = row["role_focus"] or "Software / Backend Engineering"
        subject = row["subject"] or ""
        body = row["body"] or ""
        if not subject or not body:
            subject, body = draft_cold_email(company, role_focus, profile, con=con)

        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = f"{sender_name} <{gmail_user}>"
        msg["To"] = to_email
        msg["Message-ID"] = email_delivery.generate_message_id(gmail_user)
        msg.set_content(body)
        msg.add_attachment(resume_bytes, maintype="application", subtype="pdf", filename=RESUME_PATH.name)

        retries_so_far = (row["retry_count"] or 0) if "retry_count" in row.keys() else 0
        ok, d_status, used_port, err_s = email_delivery.send_via_gmail(
            con, msg, gmail_user, gmail_pass, cold_email_id=row["id"], recipient=to_email, kind="COLD_OUTREACH", attempt=retries_so_far + 1
        )
        if ok:
            con.execute(
                """UPDATE cold_emails
                   SET status='SENT',
                       delivery_status='SENT_TO_GMAIL',
                       message_id=?,
                       subject=?,
                       body=?,
                       sent_at=CURRENT_TIMESTAMP,
                       next_retry_at=NULL,
                       last_error_code=NULL,
                       error_msg=NULL
                   WHERE id=?""",
                (msg["Message-ID"], subject, body, row["id"]),
            )
            con.commit()
            sent_count += 1
            print(f"✉️ Accepted by Gmail (port {used_port}) -> {to_email} ({company})")
        else:
            con.execute("UPDATE cold_emails SET subject=?, body=? WHERE id=?", (subject, body, row["id"]))
            if d_status in ("AUTH_ERROR", "RATE_LIMITED"):
                email_delivery.schedule_retry(con, row["id"], to_email, dom, d_status if d_status != "AUTH_ERROR" else "UNKNOWN", err_s, retries_so_far, smtp_port=used_port)
                con.commit()
                print(f"🛑 Pausing outreach batch due to {d_status}: {err_s}")
                return sent_count
            requeued = email_delivery.schedule_retry(con, row["id"], to_email, dom, d_status, err_s, retries_so_far, smtp_port=used_port)
            con.commit()
            print(f"{'🔁 Scheduled retry' if requeued else '❌ Terminal failure'} ({d_status}) -> {to_email}: {err_s}")

    for frow in due_followups:
        to_email = (frow["email"] or "").strip()
        dom = to_email.split("@", 1)[1].lower() if "@" in to_email else ""
        if _is_opted_out(con, to_email, dom):
            con.execute("UPDATE cold_emails SET status='SKIPPED', delivery_status='INVALID_ADDRESS', error_msg='Opt-out suppression list' WHERE id=?", (frow["id"],))
            con.commit()
            continue
        company = frow["company"] or "Company"
        role_focus = frow["role_focus"] or ""
        subject, body = draft_followup_email(company, frow["subject"] or "", role_focus, profile)

        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = f"{sender_name} <{gmail_user}>"
        msg["To"] = to_email
        msg["Message-ID"] = email_delivery.generate_message_id(gmail_user)
        msg.set_content(body)
        msg.add_attachment(resume_bytes, maintype="application", subtype="pdf", filename=RESUME_PATH.name)

        ok, d_status, used_port, err_s = email_delivery.send_via_gmail(
            con, msg, gmail_user, gmail_pass, cold_email_id=frow["id"], recipient=to_email, kind="FOLLOWUP_7D", attempt=1
        )
        if ok:
            con.execute(
                """UPDATE cold_emails
                   SET followup_count = COALESCE(followup_count, 0) + 1,
                       followup_sent_at = CURRENT_TIMESTAMP,
                       delivery_status = CASE WHEN delivery_status='DELIVERED' THEN 'DELIVERED' ELSE 'SENT_TO_GMAIL' END
                   WHERE id=?""",
                (frow["id"],),
            )
            con.commit()
            sent_count += 1
            print(f"🔁 Accepted 7-day follow-up by Gmail -> {to_email} ({company})")
        else:
            con.execute(
                "UPDATE cold_emails SET last_error_code=?, error_msg=? WHERE id=?",
                (d_status, f"7d follow-up {d_status}: {err_s[:180]}", frow["id"]),
            )
            con.commit()
            print(f"⚠️ 7-day follow-up deferred ({d_status}) -> {to_email}: {err_s}")
            if d_status in ("AUTH_ERROR", "RATE_LIMITED"):
                break

    return sent_count


def sync_mnc_referrals(con=None) -> int:
    """Link suitable MNC openings to real verified company contacts cleanly with 8-stage referral lifecycle."""
    con = con or get_db()
    profile = load_profile() if hasattr(__import__("job_utils"), "load_profile") else {}
    import job_utils as _ju
    profile = _ju.load_profile()

    jobs = con.execute(
        """SELECT job_id, company, title, url, description, score, company_priority, published_at, created_at
           FROM applications
           WHERE status IN ('APPLY_ON_SITE', 'AWAITING_APPROVAL', 'NEEDS_MANUAL_CAPTCHA', 'SUBMITTED')
             AND COALESCE(score, 0) >= 70
           ORDER BY CASE company_priority WHEN 'P0' THEN 0 WHEN 'P1' THEN 1 WHEN 'P2' THEN 2 ELSE 3 END, score DESC
           LIMIT 80"""
    ).fetchall()
    cold_rows = con.execute(
        "SELECT id, email, company, domain, role_focus, source, status, delivery_status FROM cold_emails"
    ).fetchall()
    cold_by_key: dict[str, list] = {}
    for cr in cold_rows:
        ck = get_company_classification(cr["company"] or "")["company_key"]
        cold_by_key.setdefault(ck, []).append(cr)

    replied_domains = set()
    referral_domains = set()
    try:
        for gr in con.execute("SELECT company, category, is_human_actionable FROM gmail_responses").fetchall():
            ck = get_company_classification(gr["company"] or "")["company_key"]
            if gr["category"] == "REFERRAL_OFFER":
                referral_domains.add(ck)
            elif gr["is_human_actionable"]:
                replied_domains.add(ck)
    except Exception:
        pass

    upserted = 0
    for j in jobs:
        cls = get_company_classification(j["company"] or "", url=j["url"] or "")
        if cls["priority_tier"] not in ("P0", "P1", "P2"):
            continue
        ck = cls["company_key"]
        contacts = cold_by_key.get(ck) or []
        if not contacts:
            continue
        best = contacts[0]
        em = (best["email"] or "").strip().lower()
        if not em:
            continue
        c_src = best["source"] or "Public Career Page"
        loc_part = em.split("@", 1)[0]
        c_role = "Engineering / Hiring Manager" if re.search(r"(ceo|founder|cto|eng|hiring|manager)", loc_part, re.I) else "Recruiter / Talent Team"

        age = extract_job_age_days(j["description"] or "", fallback_ts=j["published_at"] or j["created_at"])
        matched, _ = analyze_skill_match(j["title"] or "", j["description"] or "", profile=profile)
        ref_ctx = {"title": j["title"] or "", "url": j["url"] or "", "age_days": age, "matched_skills": matched}
        pitch_subj, pitch_body = _fallback_cold_email(cls["company_name"], j["title"] or "", profile, referral_ctx=ref_ctx)

        if ck in referral_domains:
            r_status = "REFERRAL_OFFERED"
        elif ck in replied_domains or best["status"] == "REPLIED":
            r_status = "HUMAN_RESPONSE_RECEIVED"
        elif best["status"] == "SENT":
            r_status = "SENT"
        elif best["status"] == "QUEUED":
            r_status = "AWAITING_APPROVAL"
        else:
            r_status = "REFERRAL_REQUEST_DRAFTED"

        con.execute(
            """INSERT INTO referrals (
                   job_id, company, role_title, job_url, contact_name, contact_role,
                   contact_email, contact_source, status, pitch_subject, pitch_body, updated_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
               ON CONFLICT(job_id, contact_email) DO UPDATE SET
                   status = CASE
                       WHEN referrals.status IN ('REFERRAL_COMPLETED', 'REFERRAL_OFFERED') THEN referrals.status
                       ELSE excluded.status
                   END,
                   pitch_subject = excluded.pitch_subject,
                   pitch_body = excluded.pitch_body,
                   updated_at = CURRENT_TIMESTAMP""",
            (
                j["job_id"],
                cls["company_name"],
                (j["title"] or "")[:160],
                (j["url"] or "")[:300],
                loc_part.replace(".", " ").title()[:80],
                c_role,
                em,
                c_src,
                r_status,
                pitch_subj[:180],
                pitch_body[:2400],
            ),
        )
        upserted += 1
    con.commit()
    return upserted


def run_cold_outreach() -> None:
    """24x7 cold outreach cycle: discover real HR/MNC emails -> link MNC referrals -> draft tailored pitch -> send with PDF."""
    con = get_db()
    try:
        discover_hr_contacts(con)
        try:
            sync_mnc_referrals(con)
        except Exception as exc:
            print(f"Referral sync warning: {exc}")
        send_queued_cold_emails(con)
    finally:
        con.close()


if __name__ == "__main__":
    run_cold_outreach()
