from datetime import datetime, timezone
import html
import re
import requests
from db import get_db
from job_utils import (
    clean_description,
    fix_mojibake,
    is_eligible_location,
    is_relevant_title,
    is_suspicious_or_unpaid,
)

GREENHOUSE_BOARDS = [
    # India & global engineering hubs
    ("groww", "Groww"),
    ("druva", "Druva"),
    ("rubrik", "Rubrik"),
    ("razorpay", "Razorpay"),
    ("browserstack", "BrowserStack"),
    ("postman", "Postman"),
    ("canonical", "Canonical"),
    ("elastic", "Elastic"),
    ("mongodb", "MongoDB"),
    ("datadog", "Datadog"),
    ("twilio", "Twilio"),
    ("gitlab", "GitLab"),
    ("dropbox", "Dropbox"),
    ("coinbase", "Coinbase"),
    ("airbnb", "Airbnb"),
    ("cloudflare", "Cloudflare"),
    ("databricks", "Databricks"),
    ("duolingo", "Duolingo"),
    ("gusto", "Gusto"),
    ("plaid", "Plaid"),
    ("cockroachlabs", "Cockroach Labs"),
    ("grafanalabs", "Grafana Labs"),
    ("netlify", "Netlify"),
    ("reddit", "Reddit"),
    ("okta", "Okta"),
    ("zscaler", "Zscaler"),
    ("pagerduty", "PagerDuty"),
    ("fastly", "Fastly"),
    ("slice", "Slice"),
]

ASHBY_BOARDS = [
    ("notion", "Notion"),
    ("coder", "Coder"),
    ("render", "Render"),
    ("neon", "Neon"),
    ("linear", "Linear"),
    ("ramp", "Ramp"),
    ("replit", "Replit"),
    ("perplexity", "Perplexity"),
    ("posthog", "PostHog"),
    ("supabase", "Supabase"),
    ("vanta", "Vanta"),
    ("langchain", "LangChain"),
    ("modal", "Modal"),
    ("cohere", "Cohere"),
    ("elevenlabs", "ElevenLabs"),
    ("resend", "Resend"),
    ("sanity", "Sanity"),
    ("baseten", "Baseten"),
    ("hex", "Hex"),
    ("incident", "incident.io"),
    ("vapi", "Vapi"),
    ("sierra", "Sierra"),
    ("openai", "OpenAI"),
    ("airbyte", "Airbyte"),
    ("prefect", "Prefect"),
    ("sentry", "Sentry"),
    ("clickhouse", "ClickHouse"),
    ("pinecone", "Pinecone"),
    ("weaviate", "Weaviate"),
    ("harvey", "Harvey"),
    ("zapier", "Zapier"),
    ("livekit", "LiveKit"),
    ("firecrawl", "Firecrawl"),
    ("e2b", "E2B"),
    ("temporal", "Temporal"),
    ("runpod", "RunPod"),
    ("anyscale", "Anyscale"),
    ("benchling", "Benchling"),
    ("crusoe", "Crusoe"),
    ("workos", "WorkOS"),
    ("clerk", "Clerk"),
    ("inngest", "Inngest"),
    ("mintlify", "Mintlify"),
    ("mercor", "Mercor"),
    ("ashby", "Ashby"),
    ("mux", "Mux"),
    ("railway", "Railway"),
    ("knock", "Knock"),
    ("hightouch", "Hightouch"),
    ("omni", "Omni"),
    ("motherduck", "MotherDuck"),
    ("fireworks", "Fireworks AI"),
    ("deepgram", "Deepgram"),
    ("cartesia", "Cartesia"),
    ("speechmatics", "Speechmatics"),
    ("cognition", "Cognition"),
    ("warp", "Warp"),
    ("tldraw", "tldraw"),
    ("checkly", "Checkly"),
    ("amplitude", "Amplitude"),
    ("snyk", "Snyk"),
    ("orca", "Orca Security"),
    ("drata", "Drata"),
    ("secureframe", "Secureframe"),
    ("oyster", "Oyster"),
    ("plane", "Plane"),
]

HEADERS = {"User-Agent": "Mozilla/5.0"}


def _insert_job(
    con,
    job_id: str,
    company: str,
    title: str,
    url: str,
    description: str,
    location: str = "",
    is_remote: bool = False,
) -> int:
    title = fix_mojibake(title or "").strip()
    company = fix_mojibake(company or "Unknown").strip()
    location = fix_mojibake(location or "").strip()
    if not title or not url or not is_relevant_title(title):
        return 0
    if not is_eligible_location(location, title=title, is_remote=is_remote):
        return 0

    cleaned_desc = clean_description(description or "")
    if is_suspicious_or_unpaid(title, company, cleaned_desc):
        return 0
    if location:
        cleaned_desc = f"[Location: {location}] {cleaned_desc}"[:3000]

    if job_id.startswith(("jobspy_", "unstop_", "internshala_")):
        dup = con.execute(
            """SELECT 1 FROM applications
               WHERE LOWER(company)=LOWER(?) AND LOWER(title)=LOWER(?) AND status != 'REJECTED'
               LIMIT 1""",
            (company, title),
        ).fetchone()
        if dup:
            return 0

    cur = con.execute(
        """INSERT OR IGNORE INTO applications (job_id, company, title, url, description, status)
           VALUES (?, ?, ?, ?, ?, 'DISCOVERED')""",
        (job_id, company, title, url, cleaned_desc),
    )
    return cur.rowcount


def discover_greenhouse(con) -> int:
    """Fetch matching India/remote jobs from public Greenhouse JSON boards."""
    new = 0
    for token, company in GREENHOUSE_BOARDS:
        api_url = f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"
        try:
            r = requests.get(api_url, timeout=10)
            if r.status_code != 200:
                continue
            for j in r.json().get("jobs", []):
                loc_name = (j.get("location") or {}).get("name", "")
                raw_desc = html.unescape(j.get("content", "") or "")
                new += _insert_job(
                    con,
                    f"gh_{token}_{j.get('id')}",
                    company,
                    j.get("title", ""),
                    j.get("absolute_url", ""),
                    raw_desc,
                    location=loc_name,
                )
        except Exception as e:
            print(f"Greenhouse ({token}) skipped: {e}")
    return new


def discover_ashby(con) -> int:
    """Fetch matching India/remote jobs from public Ashby job board APIs."""
    new = 0
    for token, company in ASHBY_BOARDS:
        api_url = f"https://api.ashbyhq.com/posting-api/job-board/{token}"
        try:
            r = requests.get(api_url, timeout=10)
            if r.status_code != 200:
                continue
            for j in r.json().get("jobs", []):
                url = j.get("applyUrl") or j.get("jobUrl") or ""
                desc = j.get("descriptionPlain") or j.get("descriptionHtml") or ""
                loc = str(j.get("location") or "")
                is_remote = bool(j.get("isRemote"))
                new += _insert_job(
                    con,
                    f"ashby_{token}_{j.get('id')}",
                    company,
                    j.get("title", ""),
                    url,
                    desc,
                    location=loc,
                    is_remote=is_remote,
                )
        except Exception as e:
            print(f"Ashby ({token}) skipped: {e}")
    return new


def discover_remotive(con) -> int:
    """Fetch matching worldwide/India software-dev jobs from Remotive."""
    new = 0
    try:
        r = requests.get(
            "https://remotive.com/api/remote-jobs?category=software-dev&limit=100",
            headers=HEADERS,
            timeout=15,
        )
        if r.status_code != 200:
            return 0
        for j in r.json().get("jobs", []):
            new += _insert_job(
                con,
                f"remotive_{j.get('id')}",
                j.get("company_name", "Unknown"),
                j.get("title", ""),
                j.get("url", ""),
                j.get("description", ""),
                location=j.get("candidate_required_location", "Remote"),
                is_remote=True,
            )
    except Exception as e:
        print(f"Failed to fetch Remotive: {e}")
    return new


def discover_arbeitnow(con) -> int:
    """Fetch matching remote/India jobs from Arbeitnow."""
    new = 0
    try:
        r = requests.get("https://www.arbeitnow.com/api/job-board-api", headers=HEADERS, timeout=15)
        if r.status_code != 200:
            return 0
        for j in r.json().get("data", []):
            desc = html.unescape(j.get("description", "") or "")
            new += _insert_job(
                con,
                f"arbeitnow_{j.get('slug')}",
                j.get("company_name", "Unknown"),
                j.get("title", ""),
                j.get("url", ""),
                desc,
                location=j.get("location", ""),
                is_remote=bool(j.get("remote")),
            )
    except Exception as e:
        print(f"Failed to fetch Arbeitnow: {e}")
    return new


def discover_himalayas(con) -> int:
    """Fetch matching worldwide/India jobs from Himalayas."""
    new = 0
    try:
        r = requests.get("https://himalayas.app/jobs/api?limit=50", headers=HEADERS, timeout=15)
        if r.status_code != 200:
            return 0
        for j in r.json().get("jobs", []):
            guid = str(j.get("guid") or j.get("applicationLink") or "").rstrip("/").split("/")[-1]
            if not guid:
                continue
            locs = j.get("locationRestrictions") or []
            loc_str = ", ".join(locs) if locs else "Worldwide Remote"
            new += _insert_job(
                con,
                f"himalayas_{guid}",
                j.get("companyName", "Unknown"),
                j.get("title", ""),
                j.get("applicationLink", ""),
                j.get("description", ""),
                location=loc_str,
                is_remote=True,
            )
    except Exception as e:
        print(f"Failed to fetch Himalayas: {e}")
    return new


def discover_remoteok(con) -> int:
    """Fetch matching worldwide/India jobs from RemoteOK."""
    new = 0
    try:
        r = requests.get("https://remoteok.com/api", headers=HEADERS, timeout=15)
        if r.status_code != 200:
            return 0
        for j in r.json():
            if not isinstance(j, dict) or "position" not in j:
                continue
            new += _insert_job(
                con,
                f"remoteok_{j.get('id', '')}",
                j.get("company", "Unknown"),
                j.get("position", ""),
                j.get("apply_url") or j.get("url") or "",
                j.get("description", ""),
                location=j.get("location", "Remote"),
                is_remote=True,
            )
    except Exception as e:
        print(f"Failed to fetch RemoteOK: {e}")
    return new


def discover_jobspy(con) -> int:
    """Fetch India software/backend/intern roles via python-jobspy (Indeed & LinkedIn)."""
    try:
        from jobspy import scrape_jobs
    except ImportError:
        return 0

    new = 0
    queries = [
        "software engineer intern",
        "java spring boot backend developer",
        "python backend intern",
    ]
    for q in queries:
        try:
            df = scrape_jobs(
                site_name=["indeed", "linkedin"],
                search_term=q,
                location="India",
                results_wanted=20,
                hours_old=72,
                country_indeed="India",
            )
            if df is None or df.empty:
                continue
            for _, row in df.iterrows():
                direct = str(row.get("job_url_direct") or "").strip()
                fallback = str(row.get("job_url") or "").strip()
                url = direct if direct.startswith("http") else fallback
                if not url or url == "nan":
                    continue
                site = str(row.get("site") or "jobspy")
                jid_raw = str(row.get("id") or url.split("?")[0].rstrip("/").split("/")[-1])
                loc = str(row.get("location") or "India")
                if loc == "nan":
                    loc = "India"
                desc = str(row.get("description") or "")
                if desc == "nan":
                    desc = ""
                if is_suspicious_or_unpaid(str(row.get("title") or ""), str(row.get("company") or ""), desc):
                    continue
                new += _insert_job(
                    con,
                    f"jobspy_{site}_{jid_raw}",
                    str(row.get("company") or "Unknown"),
                    str(row.get("title") or ""),
                    url,
                    desc,
                    location=loc,
                    is_remote=bool(row.get("is_remote")) if row.get("is_remote") is not None else False,
                )
        except Exception as e:
            print(f"JobSpy ({q}) skipped: {e}")
    return new


def discover_unstop(con) -> int:
    """Fetch India internships and entry-level tech jobs from Unstop's public JSON API."""
    new = 0
    endpoints = [
        ("internships", "software", True),
        ("internships", "java", True),
        ("internships", "python", True),
        ("internships", "backend", True),
        ("jobs", "software developer", False),
    ]
    for opp_type, term, is_intern in endpoints:
        api_url = (
            f"https://unstop.com/api/public/opportunity/search-result"
            f"?opportunity={opp_type}&per_page=25&searchTerm={term}"
        )
        try:
            r = requests.get(api_url, headers=HEADERS, timeout=12)
            if r.status_code != 200:
                continue
            items = ((r.json().get("data") or {}).get("data")) or []
            for j in items:
                if (j.get("status") or "").upper() != "LIVE" or int(j.get("regn_open") or 0) != 1:
                    continue
                jd = j.get("jobDetail") or {}
                paid_flag = (jd.get("paid_unpaid") or j.get("paid_unpaid") or "").strip().lower()
                min_sal = jd.get("min_salary")
                max_sal = jd.get("max_salary")
                if paid_flag == "unpaid" or (min_sal == 0 and max_sal == 0):
                    continue
                regn_req = j.get("regnRequirements") or {}
                end_str = regn_req.get("end_regn_dt") or j.get("end_date") or ""
                if end_str:
                    try:
                        end_dt = datetime.fromisoformat(str(end_str).replace("Z", "+00:00"))
                        if end_dt.tzinfo is None:
                            end_dt = end_dt.replace(tzinfo=timezone.utc)
                        if end_dt < datetime.now(timezone.utc):
                            continue
                    except ValueError:
                        pass

                title = (j.get("title") or "").strip()
                if is_intern and title and "intern" not in title.lower():
                    title = f"{title} Internship"
                pub = (j.get("public_url") or "").lstrip("/")
                if not pub:
                    continue
                url = f"https://unstop.com/{pub}"
                org = (j.get("organisation") or {}).get("name", "Unknown")
                is_wfh = jd.get("type") == "wfh" or j.get("region") == "online"
                locs = jd.get("locations") or []
                loc = ", ".join(str(x) for x in locs) if locs else ("India (Remote)" if is_wfh else "India")
                sal_note = f" Stipend: {min_sal}-{max_sal}." if (min_sal or max_sal) else ""
                new += _insert_job(
                    con,
                    f"unstop_{j.get('id')}",
                    org,
                    title,
                    url,
                    f"Unstop {opp_type}: {title} at {org} ({loc}).{sal_note}",
                    location=loc,
                    is_remote=is_wfh,
                )
        except Exception as e:
            print(f"Unstop ({opp_type}/{term}) skipped: {e}")
    return new


def discover_internshala(con) -> int:
    """Fetch India backend/Java/Python/software internships from Internshala."""
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        return 0

    new = 0
    urls = [
        "https://internshala.com/internships/backend-development,java,python-internship/",
        "https://internshala.com/internships/software-development-internship/",
    ]
    for page_url in urls:
        try:
            r = requests.get(page_url, headers=HEADERS, timeout=15)
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            for card in soup.select("div.individual_internship"):
                link_el = card.select_one("a.job-title-href")
                if not link_el:
                    continue
                title = link_el.get_text(" ", strip=True)
                if title and "intern" not in title.lower():
                    title = f"{title} Internship"
                href = link_el.get("href") or ""
                if not href:
                    continue
                full_url = href if href.startswith("http") else f"https://internshala.com{href}"
                comp_el = card.select_one(".company-name")
                company = comp_el.get_text(" ", strip=True) if comp_el else "Unknown"
                stip_el = card.select_one(".stipend, .salary")
                stip_txt = stip_el.get_text(" ", strip=True) if stip_el else ""
                card_text_low = card.get_text(" ", strip=True).lower()
                if "unpaid" in stip_txt.lower() or re.search(r"\bunpaid\b", card_text_low):
                    continue
                if re.search(r"^\s*(?:₹|rs\.?|inr)?\s*0\s*(?:/|\-|$)", stip_txt.lower()):
                    continue
                loc_el = card.select_one(".locations a, .location_link")
                loc = loc_el.get_text(" ", strip=True) if loc_el else "India"
                is_wfh = "work from home" in loc.lower()
                if is_wfh:
                    loc = "India (Work From Home)"
                slug = href.split("?")[0].rstrip("/").split("/")[-1]
                stip_note = f" Stipend: {stip_txt}." if stip_txt else ""
                new += _insert_job(
                    con,
                    f"internshala_{slug}",
                    company,
                    title,
                    full_url.split("?")[0],
                    f"Internshala internship: {title} at {company} ({loc}).{stip_note}",
                    location=loc,
                    is_remote=is_wfh,
                )
        except Exception as e:
            print(f"Internshala ({page_url}) skipped: {e}")
    return new


def discover_jobicy(con) -> int:
    """Fetch worldwide/APAC remote tech jobs from Jobicy's public JSON API."""
    new = 0
    try:
        r = requests.get("https://jobicy.com/api/v2/remote-jobs?count=50", headers=HEADERS, timeout=15)
        if r.status_code != 200:
            return 0
        for j in r.json().get("jobs", []):
            new += _insert_job(
                con,
                f"jobicy_{j.get('id')}",
                j.get("companyName", "Unknown"),
                j.get("jobTitle", ""),
                j.get("url", ""),
                j.get("jobDescription") or j.get("jobExcerpt") or "",
                location=j.get("jobGeo", "Remote"),
                is_remote=True,
            )
    except Exception as e:
        print(f"Failed to fetch Jobicy: {e}")
    return new


def discover_smartrecruiters(con) -> int:
    """Fetch India/remote engineering jobs from SmartRecruiters public API."""
    new = 0
    companies = ["BoschGroup", "PublicisSapient", "ServiceNow"]
    for company in companies:
        try:
            r = requests.get(
                f"https://api.smartrecruiters.com/v1/companies/{company}/postings?limit=50",
                headers=HEADERS,
                timeout=12,
            )
            if r.status_code != 200:
                continue
            for j in r.json().get("content", []):
                loc_obj = j.get("location") or {}
                country = (loc_obj.get("country") or "").lower()
                is_remote = bool(loc_obj.get("remote"))
                full_loc = loc_obj.get("fullLocation") or loc_obj.get("city") or ("India" if country == "in" else "")
                if country == "in" and "india" not in full_loc.lower():
                    full_loc = f"{full_loc}, India".strip(", ")
                pid = j.get("id")
                if not pid:
                    continue
                apply_url = f"https://jobs.smartrecruiters.com/{company}/{pid}"
                new += _insert_job(
                    con,
                    f"sr_{company.lower()}_{pid}",
                    company,
                    j.get("name", ""),
                    apply_url,
                    f"SmartRecruiters posting at {company} ({full_loc}).",
                    location=full_loc,
                    is_remote=is_remote,
                )
        except Exception as e:
            print(f"SmartRecruiters ({company}) skipped: {e}")
    return new


def discover():
    print("Discovering India & remote-worldwide jobs across 11 platforms...")
    con = get_db()
    counts = {
        "Greenhouse": discover_greenhouse(con),
        "Ashby": discover_ashby(con),
        "SmartRecruiters": discover_smartrecruiters(con),
        "Unstop": discover_unstop(con),
        "Internshala": discover_internshala(con),
        "JobSpy": discover_jobspy(con),
        "Jobicy": discover_jobicy(con),
        "Remotive": discover_remotive(con),
        "Arbeitnow": discover_arbeitnow(con),
        "Himalayas": discover_himalayas(con),
        "RemoteOK": discover_remoteok(con),
    }
    con.commit()
    summary = ", ".join(f"{k}: {v}" for k, v in counts.items())
    print(f"New jobs discovered -> {summary} (Total: {sum(counts.values())})")


if __name__ == "__main__":
    discover()
