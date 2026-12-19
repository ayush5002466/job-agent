from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage
import html
import os
from pathlib import Path
import re
import smtplib
import socket
from urllib.parse import unquote
import requests

from groq import Groq

from db import get_db
from job_utils import (
    BLOCKED_SPAM_COMPANIES,
    FOREIGN_ONSITE_RE,
    TECH_ROLE_RE,
    chat_json_with_fallback,
    fix_mojibake,
    is_big_mnc,
    is_eligible_location,
    is_suspicious_or_unpaid,
    load_profile,
)

EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.(?:com|org|net|io|co|in|ai|dev|tech|uk|de))\b", re.I)
HR_LOCAL_RE = re.compile(
    r"(hr|career|careers|job|jobs|talent|recruit|recruitment|recruiting|hiring|"
    r"intern|internships|campus|university|earlycareer|early|resume|resumes|fresher|join)",
    re.I,
)
BLOCKED_LOCAL_HINTS = (
    "noreply", "no-reply", "donotreply", "do-not-reply", "support", "customercare",
    "helpdesk", "ta-ops", "applicationsreview",
    "privacy", "legal", "security", "dpo", "abuse", "dmca", "press", "media",
    "investor", "ir", "billing", "invoice", "sales", "marketing", "newsletter",
    "accomm", "accessib", "disab", "eeo",
    "postmaster", "webmaster", "hostmaster", "admin", "bounce", "mailer-daemon",
    "example", "sentry", "wixpress",
)
FREE_MAIL_DOMAINS = {"gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "protonmail.com", "icloud.com"}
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
]


def _ensure_tables(con) -> None:
    con.execute(
        """CREATE TABLE IF NOT EXISTS cold_scanned_domains (
            domain TEXT PRIMARY KEY,
            checked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )"""
    )


def _is_valid_hr_email(email: str, require_hr_keyword: bool = True) -> bool:
    em = (email or "").strip().lower()
    if "@" not in em or len(em) > 90:
        return False
    local, domain = em.split("@", 1)
    if not local or not domain or "." not in domain:
        return False
    if any(b in local or b in domain for b in BLOCKED_LOCAL_HINTS):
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


def _domain_resolves(domain: str) -> bool:
    try:
        socket.getaddrinfo(domain, None)
        return True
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
    comp = fix_mojibake(company or domain.split(".")[0].title()).strip()
    if any(b in comp.lower() for b in BLOCKED_SPAM_COMPANIES):
        return 0
    exists = con.execute(
        "SELECT 1 FROM cold_emails WHERE email=? OR domain=? LIMIT 1",
        (em, domain),
    ).fetchone()
    if exists:
        return 0
    if not _domain_resolves(domain):
        return 0
    con.execute(
        """INSERT OR IGNORE INTO cold_emails (email, company, domain, role_focus, source, source_url, status)
           VALUES (?, ?, ?, ?, ?, ?, 'QUEUED')""",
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
            for em in EMAIL_RE.findall(unquote(r.text)):
                el = em.lower()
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
        for em in EMAIL_RE.findall(unquote(desc)):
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


def _discover_from_hn_hiring(con) -> int:
    """Fetch direct hiring/recruiter emails from the last 12 Ask HN: Who is hiring threads."""
    _ensure_tables(con)
    scanned = {r[0] for r in con.execute("SELECT domain FROM cold_scanned_domains").fetchall()}
    added = 0
    try:
        r = requests.get(
            "https://hn.algolia.com/api/v1/search_by_date",
            params={"query": '"Ask HN: Who is hiring"', "tags": "ask_hn", "hitsPerPage": 12},
            timeout=12,
        )
        if r.status_code != 200 or not r.json().get("hits"):
            return 0
        hits = r.json().get("hits", [])[:12]
        target_sids = []
        for idx, hit in enumerate(hits):
            sid = hit.get("objectID")
            if not sid or "who is hiring" not in (hit.get("title") or "").lower():
                continue
            # Always scan newest thread; skip historical ones already scanned
            if idx > 0 and f"hn_story:{sid}" in scanned:
                continue
            target_sids.append((idx, sid))

        def _fetch_story(item):
            idx, sid = item
            try:
                return idx, sid, requests.get(f"https://hn.algolia.com/api/v1/items/{sid}", timeout=12).json()
            except Exception:
                return idx, sid, {}

        with ThreadPoolExecutor(max_workers=6) as ex:
            stories = list(ex.map(_fetch_story, target_sids))

        for idx, sid, story in stories:
            if idx > 0 and story:
                con.execute("INSERT OR IGNORE INTO cold_scanned_domains (domain) VALUES (?)", (f"hn_story:{sid}",))
            for c in story.get("children") or []:
                raw_html = html.unescape(c.get("text") or "")
                plain = re.sub(r"<[^>]+>", " ", raw_html)
                if not TECH_ROLE_RE.search(plain):
                    continue
                header = plain.strip().splitlines()[0][:120] if plain.strip() else ""
                if "applications closed" in header.lower() or re.match(r"^(?:location:|seeking\s)", header, re.I):
                    continue
                if FOREIGN_ONSITE_RE.search(header) and not is_eligible_location(header, plain[:250], "remote" in header.lower()):
                    continue
                if not is_eligible_location(header, plain[:250], "remote" in plain[:300].lower()):
                    continue
                if re.search(r"\b(?:senior\s+only|staff\s+only|principal\s+only)\b", header, re.I):
                    continue
                ems = [e for e in EMAIL_RE.findall(unquote(plain)) if _is_valid_hr_email(e, require_hr_keyword=False)]
                if not ems:
                    continue
                company = re.sub(r"\s*\(?\s*https?://[^\s)]+\s*\)?", "", header.split("|")[0]).strip()[:60] or ems[0].split("@")[1].split(".")[0].title()
                added += _queue_contact(
                    con,
                    ems[0],
                    company,
                    "Backend / Software / AI Engineering",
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


def _discover_from_greenhouse_mncs(con, max_boards_per_run: int = 8) -> int:
    """Scan full Greenhouse MNC job HTML descriptions (?content=true) for direct HR/TA emails."""
    _ensure_tables(con)
    scanned = {r[0] for r in con.execute("SELECT domain FROM cold_scanned_domains").fetchall()}
    batch = [(slug, comp) for slug, comp in GREENHOUSE_MNC_EMAIL_BOARDS if f"gh_board:{slug}" not in scanned][:max_boards_per_run]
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
                txt = html.unescape(unquote(j.get("content") or ""))
                for em in EMAIL_RE.findall(txt):
                    el = em.lower()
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


def _discover_from_ats_boards(con, max_boards_per_run: int = 10) -> int:
    """Scan Ashby & Lever public job descriptions for direct recruiting emails."""
    _ensure_tables(con)
    scanned = {r[0] for r in con.execute("SELECT domain FROM cold_scanned_domains").fetchall()}
    batch = [
        (kind, slug, comp)
        for kind, slug, comp in ATS_EMAIL_BOARDS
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
            else:
                r = requests.get(f"https://api.lever.co/v0/postings/{slug}", params={"mode": "json"}, timeout=8)
                jobs = r.json()[:50] if r.status_code == 200 and isinstance(r.json(), list) else []
                get_text = lambda j: unquote(j.get("descriptionPlain") or j.get("description") or "")
                get_url = lambda j: j.get("applyUrl") or j.get("hostedUrl") or ""
            seen = set()
            for j in jobs:
                for em in EMAIL_RE.findall(html.unescape(get_text(j))):
                    el = em.lower()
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


def _discover_from_mnc_pages(con, max_domains_per_run: int = 25) -> int:
    """Incrementally scan MNC & discovered tech company career pages (25 per 10-min run, 24x7)."""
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
            """SELECT DISTINCT company FROM applications
               WHERE company IS NOT NULL AND company != ''
               ORDER BY COALESCE(score, 0) DESC, id DESC LIMIT 600"""
        ).fetchall()
        for r in rows:
            if len(batch) >= max_domains_per_run:
                break
            comp = fix_mojibake(r["company"] or "").strip()
            slug = re.sub(r"[^a-z0-9]", "", comp.lower())
            if len(slug) < 3 or any(b in comp.lower() for b in BLOCKED_SPAM_COMPANIES):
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
                        f"https://{dom}/contact",
                        f"https://{slug}.in/careers",
                    ],
                )
            )

    if not batch:
        # Cycle completed across all known domains — clear old scan cache (> 14 days) so MNCs refresh periodically
        con.execute("DELETE FROM cold_scanned_domains WHERE checked_at < datetime('now', '-14 days')")
        con.commit()
        return 0

    added = 0
    with ThreadPoolExecutor(max_workers=8) as ex:
        results = list(ex.map(lambda item: _scan_urls_for_hr_emails(*item), batch))

    for (_, dom, _), hits in zip(batch, results):
        con.execute("INSERT OR IGNORE INTO cold_scanned_domains (domain) VALUES (?)", (dom,))
        for em, comp, src_url in hits:
            added += _queue_contact(
                con,
                em,
                comp,
                "Software / Backend / AI Engineering",
                "Company Career Page",
                src_url,
            )
    con.commit()
    return added


def discover_hr_contacts(con=None) -> int:
    """Run all automated HR/recruiting email finders and return newly queued count."""
    con = con or get_db()
    # Clean up malformed URL-encoded %20 emails and auto-responder queues
    con.execute(
        """UPDATE cold_emails
           SET status='FAILED', domain='invalid-encoded', error_msg='Malformed %20 email prefix'
           WHERE email LIKE '20%' AND domain='ltm.com'"""
    )
    for row in con.execute("SELECT id, email FROM cold_emails WHERE status='QUEUED'").fetchall():
        if not _is_valid_hr_email(row["email"], require_hr_keyword=False):
            con.execute(
                "UPDATE cold_emails SET status='FAILED', error_msg='Filtered auto-responder or invalid HR inbox' WHERE id=?",
                (row["id"],),
            )
    n_db = _discover_from_db_descriptions(con)
    n_hn = _discover_from_hn_hiring(con)
    n_gh = _discover_from_greenhouse_mncs(con, max_boards_per_run=10)
    n_ats = _discover_from_ats_boards(con, max_boards_per_run=10)
    n_mnc = _discover_from_mnc_pages(con, max_domains_per_run=25)
    con.commit()
    total = n_db + n_hn + n_gh + n_ats + n_mnc
    if total:
        print(f"📧 Discovered {total} new HR/recruiting contacts (DB: {n_db}, HN: {n_hn}, GH MNC: {n_gh}, ATS: {n_ats}, MNC Pages: {n_mnc}).")
    return total


def _fallback_cold_email(company: str, role_focus: str, profile: dict) -> tuple[str, str]:
    name = profile.get("name", "Ayush Saraswat")
    links = profile.get("links") or {}
    github = links.get("github", "https://github.com/ayush5002466")
    portfolio = links.get("portfolio", "https://my-portfolio-six-theta-yil8fepa0s.vercel.app/")
    phone = profile.get("phone", "+919555171241")

    subject = f"Software / Backend Engineering Intern & Entry-Level Inquiry — {name}"
    body = (
        f"Hello {company} Recruiting Team,\n\n"
        f"I am {name}, a third-year B.Tech CSE (AI) student at PSIT, AKTU (Kanpur, India, graduating 2028), "
        f"reaching out regarding internship or entry-level opportunities in {role_focus or 'Software & Backend Engineering'} at {company}.\n\n"
        f"My core stack includes Java 21, Spring Boot, PostgreSQL 17, Docker, Python, REST APIs, and Playwright. "
        f"Recently, I built a Dockerized Task Manager REST API (Spring Boot, Spring Data JPA, PostgreSQL 17, OpenAPI/Swagger, JUnit 5) "
        f"and an automated end-to-end job workflow platform using Python, SQLite, Playwright, and GitHub Actions.\n\n"
        f"I have attached my resume for your review. Thank you for your time—I would welcome any opportunity to interview or connect.\n\n"
        f"Best regards,\n{name}\n"
        f"GitHub: {github}\n"
        f"Portfolio: {portfolio}\n"
        f"Phone: {phone}\n"
    )
    return subject, body


def draft_cold_email(company: str, role_focus: str, profile: dict) -> tuple[str, str]:
    """Generate a concise tailored cold email grounded in profile.yaml facts."""
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        return _fallback_cold_email(company, role_focus, profile)

    links = profile.get("links") or {}
    prompt = f"""Write a short, professional cold outreach email to the HR/Recruiting team at {company} regarding {role_focus or 'Software / Backend Engineering Intern & Entry-Level roles'}.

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
- Do not invent prior full-time experience, fake metrics, or fake contacts.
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
    return _fallback_cold_email(company, role_focus, profile)


def send_queued_cold_emails(con=None, max_per_run: int = 3) -> int:
    """Safely send queued cold emails 24x7 with strict daily anti-spam cap and resume PDF attachment."""
    gmail_user = os.getenv("GMAIL_USER", "").strip()
    gmail_pass = os.getenv("GMAIL_APP_PASSWORD", "").strip()
    if not gmail_user or not gmail_pass:
        print("Gmail credentials not set; skipping automated cold email sending.")
        return 0
    if not RESUME_PATH.exists():
        print(f"Resume PDF missing at {RESUME_PATH}; skipping cold email sending.")
        return 0

    try:
        daily_cap = max(1, min(25, int(os.getenv("COLD_EMAIL_DAILY_LIMIT", "20"))))
    except ValueError:
        daily_cap = 20

    con = con or get_db()
    sent_24h = con.execute(
        "SELECT COUNT(*) FROM cold_emails WHERE status='SENT' AND sent_at >= datetime('now', '-24 hours')"
    ).fetchone()[0]
    remaining_today = daily_cap - sent_24h
    if remaining_today <= 0:
        print(f"⏸️ Cold email daily safety cap reached ({sent_24h}/{daily_cap} sent in last 24h).")
        return 0

    queued = con.execute("SELECT * FROM cold_emails WHERE status='QUEUED' ORDER BY id ASC").fetchall()
    if not queued:
        return 0

    # Prioritize Big MNCs first, then corporate domains over free webmail
    queued_sorted = sorted(
        queued,
        key=lambda r: (
            1 if is_big_mnc(r["company"] or "") else 0,
            0 if (r["domain"] or "").lower() in FREE_MAIL_DOMAINS else 1,
            r["id"],
        ),
        reverse=True,
    )
    batch = queued_sorted[: min(max_per_run, remaining_today)]
    profile = load_profile()
    resume_bytes = RESUME_PATH.read_bytes()
    sender_name = profile.get("name", "Ayush Saraswat")

    sent_count = 0
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20) as server:
            server.login(gmail_user, gmail_pass)
            for row in batch:
                to_email = (row["email"] or "").strip()
                company = row["company"] or "Company"
                role_focus = row["role_focus"] or "Software / Backend Engineering"
                subject = row["subject"] or ""
                body = row["body"] or ""
                if not subject or not body:
                    subject, body = draft_cold_email(company, role_focus, profile)

                msg = EmailMessage()
                msg["Subject"] = subject
                msg["From"] = f"{sender_name} <{gmail_user}>"
                msg["To"] = to_email
                msg.set_content(body)
                msg.add_attachment(
                    resume_bytes,
                    maintype="application",
                    subtype="pdf",
                    filename=RESUME_PATH.name,
                )

                try:
                    server.send_message(msg)
                    con.execute(
                        """UPDATE cold_emails
                           SET status='SENT', subject=?, body=?, sent_at=CURRENT_TIMESTAMP, error_msg=NULL
                           WHERE id=?""",
                        (subject, body, row["id"]),
                    )
                    con.commit()
                    sent_count += 1
                    print(f"✉️ Sent cold email + resume -> {to_email} ({company})")
                except Exception as send_err:
                    con.execute(
                        "UPDATE cold_emails SET status='FAILED', subject=?, body=?, error_msg=? WHERE id=?",
                        (subject, body, str(send_err)[:250], row["id"]),
                    )
                    con.commit()
                    print(f"❌ Cold email failed ({to_email}): {send_err}")
    except Exception as smtp_err:
        print(f"Cold outreach SMTP connection error: {smtp_err}")

    return sent_count


def run_cold_outreach() -> None:
    """24x7 cold outreach cycle: discover real HR/MNC emails -> draft tailored pitch -> send with PDF."""
    con = get_db()
    discover_hr_contacts(con)
    send_queued_cold_emails(con)


if __name__ == "__main__":
    run_cold_outreach()
