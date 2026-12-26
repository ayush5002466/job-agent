from datetime import datetime, timedelta, timezone
import html
import json
from pathlib import Path
import re
import requests
from db import get_db, record_event
from job_utils import (
    clean_description,
    extract_job_age_days,
    fix_mojibake,
    get_company_classification,
    is_eligible_location,
    is_job_expired,
    is_relevant_title,
    is_suspicious_or_unpaid,
)

REGISTRY_PATH = Path("companies_registry.json")


def _load_registry() -> dict:
    try:
        if REGISTRY_PATH.exists():
            data = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception as e:
        print(f"Registry load warning: {e}")
    return {}


def _record_health(
    con,
    integration_key: str,
    company: str,
    adapter: str,
    tier: str,
    status: str,
    live_openings: int,
    new_jobs: int,
    first_24h_jobs: int,
    err: str = "",
) -> None:
    try:
        con.execute(
            """INSERT INTO integration_health (
                   integration_key, company, adapter, tier, status,
                   live_openings, new_jobs, first_24h_jobs, last_error, checked_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
               ON CONFLICT(integration_key) DO UPDATE SET
                   company = excluded.company,
                   adapter = excluded.adapter,
                   tier = excluded.tier,
                   status = excluded.status,
                   live_openings = excluded.live_openings,
                   new_jobs = excluded.new_jobs,
                   first_24h_jobs = excluded.first_24h_jobs,
                   last_error = excluded.last_error,
                   checked_at = CURRENT_TIMESTAMP""",
            (integration_key, company, adapter, tier, status, int(live_openings), int(new_jobs), int(first_24h_jobs), (err or "")[:250]),
        )
    except Exception:
        pass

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
    ("sarvam", "Sarvam AI"),
    ("smallest", "Smallest AI"),
    ("composio", "Composio"),
    ("mastra", "Mastra"),
]

HEADERS = {"User-Agent": "Mozilla/5.0"}


def _parse_real_published_at(raw_desc: str, explicit_pub: str | None = None) -> str | None:
    """Extract an authentic publication UTC timestamp when provided by ATS; never fabricate dates."""
    if explicit_pub:
        s = str(explicit_pub).strip()
        if re.match(r"^\d{4}-\d{2}-\d{2}", s):
            return s[:19].replace("T", " ")
    age = extract_job_age_days(raw_desc or "", fallback_ts=None)
    if age is not None:
        return (datetime.now(timezone.utc) - timedelta(days=age)).strftime("%Y-%m-%d %H:%M:%S")
    return None


def _canonical_job_key(company_key: str, title: str) -> str:
    t_norm = re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()
    return f"{company_key}::{t_norm}"[:180]


def _insert_job(
    con,
    job_id: str,
    company: str,
    title: str,
    url: str,
    description: str,
    location: str = "",
    is_remote: bool = False,
    published_at: str | None = None,
    deadline_at: str | None = None,
    source_job_id: str = "",
    employment_type: str = "",
) -> int:
    title = fix_mojibake(title or "").strip()
    company = fix_mojibake(company or "Unknown").strip()
    location = fix_mojibake(location or "").strip()
    if not title or not url or not is_relevant_title(title):
        return 0

    cleaned_desc = clean_description(description or "")
    if not is_eligible_location(location, title=title, is_remote=is_remote, description=cleaned_desc):
        return 0
    if is_suspicious_or_unpaid(title, company, cleaned_desc) or is_job_expired(cleaned_desc, max_age_days=21):
        return 0

    pub_iso = _parse_real_published_at(cleaned_desc, explicit_pub=published_at)
    cls = get_company_classification(company, url=url)
    ckey = _canonical_job_key(cls["company_key"], title)
    src_jid = (source_job_id or job_id.split("_")[-1])[:80]
    emp_t = (employment_type or ("Internship" if "intern" in title.lower() else ("Graduate" if "graduate" in title.lower() or "new grad" in title.lower() else "")))[:40]

    if location:
        cleaned_desc = f"[Location: {location}] {cleaned_desc}"[:3000]

    # Prevent duplicate jobs across multiple ATS feeds / aggregators for the same company + role
    dup = con.execute(
        """SELECT 1 FROM applications
           WHERE (canonical_key=? OR (LOWER(company)=LOWER(?) AND LOWER(title)=LOWER(?)))
             AND job_id != ? AND status != 'REJECTED'
           LIMIT 1""",
        (ckey, company, title, job_id),
    ).fetchone()
    if dup:
        return 0

    cur = con.execute(
        """INSERT OR IGNORE INTO applications (
               job_id, company, title, url, description, status,
               company_priority, company_category, is_mnc_employer,
               published_at, first_seen_at, last_verified_at, deadline_at,
               canonical_key, employment_type, source_job_id
           )
           VALUES (?, ?, ?, ?, ?, 'DISCOVERED', ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, ?, ?, ?, ?)""",
        (
            job_id,
            cls["company_name"] if cls["priority_tier"] in ("P0", "P1", "P2") else company,
            title,
            url,
            cleaned_desc,
            cls["priority_tier"],
            cls["category"],
            cls["is_mnc"],
            pub_iso,
            deadline_at,
            ckey,
            emp_t,
            src_jid,
        ),
    )
    if cur.rowcount:
        record_event(
            con,
            job_id,
            "DISCOVERED",
            f"Discovered at {company} [{cls['priority_tier']}] ({location or 'Remote'})",
            source="discover",
        )
    else:
        con.execute("UPDATE applications SET last_verified_at=CURRENT_TIMESTAMP WHERE job_id=?", (job_id,))
    return cur.rowcount


def discover_greenhouse(con) -> int:
    """Fetch matching India/remote jobs from public Greenhouse JSON boards."""
    reg = _load_registry()
    boards = [(b["slug"], b["company"], b.get("tier", "enterprise")) for b in reg.get("greenhouse", [])] or [
        (t, c, "enterprise") for t, c in GREENHOUSE_BOARDS
    ]
    new = 0
    for token, company, tier in boards:
        api_url = f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"
        try:
            r = requests.get(api_url, timeout=12)
            if r.status_code != 200:
                _record_health(con, f"gh:{token}", company, "greenhouse", tier, "ERROR", 0, 0, 0, f"HTTP {r.status_code}")
                continue
            jobs_list = r.json().get("jobs", [])
            comp_new = 0
            comp_24h = 0
            for j in jobs_list:
                loc_name = (j.get("location") or {}).get("name", "")
                posted = (j.get("updated_at") or j.get("first_published") or "")[:10]
                posted_prefix = f"[Posted: {posted}] " if posted else ""
                raw_desc = posted_prefix + html.unescape(j.get("content", "") or "")
                ins = _insert_job(
                    con,
                    f"gh_{token}_{j.get('id')}",
                    company,
                    j.get("title", ""),
                    j.get("absolute_url", ""),
                    raw_desc,
                    location=loc_name,
                )
                if ins:
                    comp_new += ins
                    age = extract_job_age_days(raw_desc)
                    if age is not None and age <= 1:
                        comp_24h += 1
            _record_health(con, f"gh:{token}", company, "greenhouse", tier, "OK", len(jobs_list), comp_new, comp_24h)
            new += comp_new
        except Exception as e:
            _record_health(con, f"gh:{token}", company, "greenhouse", tier, "ERROR", 0, 0, 0, str(e))
            print(f"Greenhouse ({token}) skipped: {e}")
    return new


def discover_ashby(con) -> int:
    """Fetch matching India/remote jobs from public Ashby job board APIs."""
    reg = _load_registry()
    boards = [(b["slug"], b["company"], b.get("tier", "high_growth")) for b in reg.get("ashby", [])] or [
        (t, c, "high_growth") for t, c in ASHBY_BOARDS
    ]
    new = 0
    for token, company, tier in boards:
        api_url = f"https://api.ashbyhq.com/posting-api/job-board/{token}"
        try:
            r = requests.get(api_url, timeout=10)
            if r.status_code != 200:
                _record_health(con, f"ashby:{token}", company, "ashby", tier, "ERROR", 0, 0, 0, f"HTTP {r.status_code}")
                continue
            jobs_list = r.json().get("jobs", [])
            comp_new = 0
            comp_24h = 0
            for j in jobs_list:
                url = j.get("applyUrl") or j.get("jobUrl") or ""
                posted = (j.get("publishedAt") or "")[:10]
                prefix = f"[Posted: {posted}] " if posted else ""
                desc = prefix + (j.get("descriptionPlain") or j.get("descriptionHtml") or "")
                loc = str(j.get("location") or "")
                is_remote = bool(j.get("isRemote"))
                ins = _insert_job(
                    con,
                    f"ashby_{token}_{j.get('id')}",
                    company,
                    j.get("title", ""),
                    url,
                    desc,
                    location=loc,
                    is_remote=is_remote,
                )
                if ins:
                    comp_new += ins
                    age = extract_job_age_days(desc)
                    if age is not None and age <= 1:
                        comp_24h += 1
            _record_health(con, f"ashby:{token}", company, "ashby", tier, "OK", len(jobs_list), comp_new, comp_24h)
            new += comp_new
        except Exception as e:
            _record_health(con, f"ashby:{token}", company, "ashby", tier, "ERROR", 0, 0, 0, str(e))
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
            pub_raw = str(j.get("publication_date") or "").strip()
            prefix = f"[Posted: {pub_raw[:10]}] " if pub_raw else ""
            new += _insert_job(
                con,
                f"remotive_{j.get('id')}",
                j.get("company_name", "Unknown"),
                j.get("title", ""),
                j.get("url", ""),
                prefix + (j.get("description") or ""),
                location=j.get("candidate_required_location", "Remote"),
                is_remote=True,
                published_at=pub_raw or None,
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
            cts = j.get("created_at")
            pub_str = None
            if isinstance(cts, (int, float)) and cts > 0:
                pub_str = datetime.fromtimestamp(cts, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
                desc = f"[Posted: {pub_str[:10]}] {desc}"
            new += _insert_job(
                con,
                f"arbeitnow_{j.get('slug')}",
                j.get("company_name", "Unknown"),
                j.get("title", ""),
                j.get("url", ""),
                desc,
                location=j.get("location", ""),
                is_remote=bool(j.get("remote")),
                published_at=pub_str,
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
            pts = j.get("pubDate")
            pub_str = None
            if isinstance(pts, (int, float)) and pts > 0:
                pub_str = datetime.fromtimestamp(pts, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
            prefix = f"[Posted: {pub_str[:10]}] " if pub_str else ""
            new += _insert_job(
                con,
                f"himalayas_{guid}",
                j.get("companyName", "Unknown"),
                j.get("title", ""),
                j.get("applicationLink", ""),
                prefix + (j.get("description") or ""),
                location=loc_str,
                is_remote=True,
                published_at=pub_str,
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
            raw_dt = str(j.get("date") or "").strip()
            pub_str = raw_dt[:19].replace("T", " ") if raw_dt else None
            if not pub_str and isinstance(j.get("epoch"), (int, float)) and j["epoch"] > 0:
                pub_str = datetime.fromtimestamp(j["epoch"], timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
            prefix = f"[Posted: {pub_str[:10]}] " if pub_str else ""
            new += _insert_job(
                con,
                f"remoteok_{j.get('id', '')}",
                j.get("company", "Unknown"),
                j.get("position", ""),
                j.get("apply_url") or j.get("url") or "",
                prefix + (j.get("description") or ""),
                location=j.get("location", "Remote"),
                is_remote=True,
                published_at=pub_str,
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
                site_name=["indeed", "linkedin", "glassdoor"],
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
                    published_at=str(row.get("date_posted"))[:19] if row.get("date_posted") and str(row.get("date_posted")) != "nan" else None,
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
                deadline_iso = None
                if end_str:
                    try:
                        end_dt = datetime.fromisoformat(str(end_str).replace("Z", "+00:00"))
                        if end_dt.tzinfo is None:
                            end_dt = end_dt.replace(tzinfo=timezone.utc)
                        if end_dt < datetime.now(timezone.utc):
                            continue
                        deadline_iso = end_dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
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
                    deadline_at=deadline_iso,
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
            pub_raw = str(j.get("pubDate") or "").strip()
            pub_str = pub_raw[:19].replace("T", " ") if re.match(r"^\d{4}-\d{2}-\d{2}", pub_raw) else None
            prefix = f"[Posted: {pub_str[:10]}] " if pub_str else ""
            new += _insert_job(
                con,
                f"jobicy_{j.get('id')}",
                j.get("companyName", "Unknown"),
                j.get("jobTitle", ""),
                j.get("url", ""),
                prefix + (j.get("jobDescription") or j.get("jobExcerpt") or ""),
                location=j.get("jobGeo", "Remote"),
                is_remote=True,
                published_at=pub_str,
            )
    except Exception as e:
        print(f"Failed to fetch Jobicy: {e}")
    return new


def discover_eightfold(con) -> int:
    """Fetch live India/remote engineering jobs from verified Eightfold PCSX portals (Microsoft, NVIDIA, Qualcomm, PayPal, Ericsson, Amdocs)."""
    reg = _load_registry()
    portals = reg.get("eightfold") or []
    new = 0
    browser_headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json",
    }
    for p in portals:
        comp = p.get("company", "")
        dom = p.get("domain", "")
        base_url = p.get("base_url", "")
        url_prefix = (p.get("job_url_prefix") or "").rstrip("/")
        tier = p.get("tier", "big_mnc")
        if not comp or not base_url:
            continue
        live_tot = 0
        comp_new = 0
        comp_24h = 0
        seen_ids = set()
        err_msg = ""
        for q in ("software", "intern", "graduate"):
            try:
                r = requests.get(
                    base_url,
                    params={"domain": dom, "query": q, "location": "India", "start": 0, "num": 25},
                    headers=browser_headers,
                    timeout=12,
                )
                if r.status_code == 429:
                    import time as _t
                    _t.sleep(2.5)
                    r = requests.get(
                        base_url,
                        params={"domain": dom, "query": q, "location": "India", "start": 0, "num": 25},
                        headers=browser_headers,
                        timeout=12,
                    )
                if r.status_code != 200:
                    err_msg = f"HTTP {r.status_code}"
                    continue
                data = r.json().get("data") or {}
                live_tot = max(live_tot, int(data.get("count") or 0))
                for pos in data.get("positions") or []:
                    pid = str(pos.get("id") or pos.get("displayJobId") or "").strip()
                    if not pid or pid in seen_ids:
                        continue
                    seen_ids.add(pid)
                    title = (pos.get("name") or "").strip()
                    locs = pos.get("locations") or []
                    loc = str(locs[0] if locs else "India").strip()
                    pos_url = (pos.get("positionUrl") or f"/careers/job/{pid}").strip()
                    full_url = f"{url_prefix}{pos_url}" if pos_url.startswith("/") else pos_url
                    posted_ts = pos.get("postedTs") or pos.get("creationTs")
                    posted_str = ""
                    if isinstance(posted_ts, (int, float)) and posted_ts > 0:
                        posted_str = datetime.fromtimestamp(posted_ts, timezone.utc).strftime("%Y-%m-%d")
                    prefix = f"[Posted: {posted_str}] " if posted_str else ""
                    dept = pos.get("department") or "Engineering"
                    desc = f"{prefix}{comp} {dept} role in {loc}: {title}."
                    ins = _insert_job(
                        con,
                        f"ef_{dom.split('.')[0]}_{pid}",
                        comp,
                        title,
                        full_url,
                        desc,
                        location=loc,
                        is_remote=("remote" in str(pos.get("locationFlexibility") or "").lower()),
                    )
                    if ins:
                        comp_new += ins
                        age = extract_job_age_days(desc)
                        if age is not None and age <= 1:
                            comp_24h += 1
            except Exception as e:
                err_msg = str(e)
        status = "OK" if live_tot > 0 or not err_msg else "ERROR"
        _record_health(con, f"ef:{dom}", comp, "eightfold", tier, status, live_tot, comp_new, comp_24h, err_msg)
        new += comp_new
    return new


def discover_google_careers(con) -> int:
    """Fetch public India software/intern listings from Google Careers search HTML."""
    new = 0
    browser_headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126.0.0.0 Safari/537.36"}
    total_found = 0
    comp_24h = 0
    err_msg = ""
    seen = set()
    for q in ("software engineer", "software intern"):
        try:
            r = requests.get(
                "https://www.google.com/about/careers/applications/jobs/results/",
                params={"location": "India", "q": q},
                headers=browser_headers,
                timeout=12,
            )
            if r.status_code != 200:
                err_msg = f"HTTP {r.status_code}"
                continue
            pairs = re.findall(r'\["(\d{15,25})","([^"]{8,140})"', r.text)
            total_found = max(total_found, len(pairs))
            for gid, raw_title in pairs[:30]:
                if gid in seen:
                    continue
                seen.add(gid)
                title = html.unescape(raw_title).strip()
                job_url = f"https://www.google.com/about/careers/applications/jobs/results/{gid}"
                new += _insert_job(
                    con,
                    f"google_{gid}",
                    "Google",
                    title,
                    job_url,
                    f"Google India career opening: {title}.",
                    location="India",
                )
        except Exception as e:
            err_msg = str(e)
    _record_health(con, "google:careers", "Google", "google_careers", "big_mnc", "OK" if total_found or not err_msg else "ERROR", total_found, new, comp_24h, err_msg)
    return new


def discover_smartrecruiters(con) -> int:
    """Fetch India/remote engineering jobs from SmartRecruiters public API using company registry."""
    reg = _load_registry()
    companies = reg.get("smartrecruiters") or [
        {"slug": c, "company": c, "tier": "big_mnc"}
        for c in ("BoschGroup", "Wise", "Experian", "WesternDigital", "Continental", "PublicisSapient", "ServiceNow")
    ]
    new = 0
    for item in companies:
        slug = item["slug"]
        comp_name = item.get("company") or slug
        tier = item.get("tier", "big_mnc")
        try:
            r = requests.get(
                f"https://api.smartrecruiters.com/v1/companies/{slug}/postings",
                params={"limit": 50, "country": "in"},
                headers=HEADERS,
                timeout=12,
            )
            if r.status_code != 200:
                _record_health(con, f"sr:{slug}", comp_name, "smartrecruiters", tier, "ERROR", 0, 0, 0, f"HTTP {r.status_code}")
                continue
            items = r.json().get("content", [])
            comp_new = 0
            comp_24h = 0
            for j in items:
                loc_obj = j.get("location") or {}
                country = (loc_obj.get("country") or "").lower()
                is_remote = bool(loc_obj.get("remote"))
                full_loc = loc_obj.get("fullLocation") or loc_obj.get("city") or ("India" if country == "in" else "")
                if country == "in" and "india" not in full_loc.lower():
                    full_loc = f"{full_loc}, India".strip(", ")
                pid = j.get("id")
                if not pid:
                    continue
                posted = (j.get("releasedDate") or "")[:10]
                prefix = f"[Posted: {posted}] " if posted else ""
                apply_url = f"https://jobs.smartrecruiters.com/{slug}/{pid}"
                desc = f"{prefix}SmartRecruiters posting at {comp_name} ({full_loc})."
                ins = _insert_job(
                    con,
                    f"sr_{slug.lower()}_{pid}",
                    comp_name,
                    j.get("name", ""),
                    apply_url,
                    desc,
                    location=full_loc,
                    is_remote=is_remote,
                )
                if ins:
                    comp_new += ins
                    age = extract_job_age_days(desc)
                    if age is not None and age <= 1:
                        comp_24h += 1
            _record_health(con, f"sr:{slug}", comp_name, "smartrecruiters", tier, "OK", len(items), comp_new, comp_24h)
            new += comp_new
        except Exception as e:
            _record_health(con, f"sr:{slug}", comp_name, "smartrecruiters", tier, "ERROR", 0, 0, 0, str(e))
            print(f"SmartRecruiters ({slug}) skipped: {e}")
    return new


def discover_wellfound(con) -> int:
    """Fetch India startup engineering/intern roles from Wellfound SSR pages."""
    new = 0
    pages = [
        "https://wellfound.com/role/l/software-engineer-intern/india",
        "https://wellfound.com/role/l/software-engineer/india",
        "https://wellfound.com/role/l/backend-engineer/india",
        "https://wellfound.com/role/l/python-developer/india",
    ]
    browser_headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    }
    for page_url in pages:
        try:
            r = requests.get(page_url, headers=browser_headers, timeout=15)
            if r.status_code != 200:
                continue
            m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', r.text, re.S)
            if not m:
                continue
            apollo = (
                json.loads(m.group(1))
                .get("props", {})
                .get("pageProps", {})
                .get("apolloState", {})
                .get("data", {})
            )
            for key, st in apollo.items():
                if not key.startswith("StartupResult:") or not isinstance(st, dict):
                    continue
                company = (st.get("name") or "Unknown").strip()
                for ref in st.get("highlightedJobListings") or []:
                    job = apollo.get((ref or {}).get("__ref"), {})
                    if not isinstance(job, dict) or not job.get("id"):
                        continue
                    exp_min = job.get("yearsExperienceMin")
                    if isinstance(exp_min, (int, float)) and exp_min >= 2:
                        continue
                    title = (job.get("title") or "").strip()
                    slug = (job.get("slug") or "").strip()
                    if not slug:
                        continue
                    locs = job.get("locationNames") or []
                    is_remote = bool(job.get("remote"))
                    loc_str = ", ".join(str(x) for x in locs) if locs else ("India (Remote)" if is_remote else "India")
                    url = f"https://wellfound.com/jobs/{job['id']}-{slug}"
                    comp_txt = f" Compensation: {job.get('compensation')}." if job.get("compensation") else ""
                    new += _insert_job(
                        con,
                        f"wellfound_{job['id']}",
                        company,
                        title,
                        url,
                        f"Wellfound {job.get('jobType') or 'role'}: {title} at {company} ({loc_str}).{comp_txt}",
                        location=loc_str,
                        is_remote=is_remote,
                    )
        except Exception as e:
            print(f"Wellfound ({page_url}) skipped: {e}")
    return new


def discover_foundit(con) -> int:
    """Fetch India early-career tech jobs from Foundit (formerly Monster India) JSON API."""
    new = 0
    queries = [
        "software engineer intern",
        "backend developer",
        "java developer fresher",
        "python developer",
    ]
    api_headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept": "application/json",
        "Origin": "https://www.foundit.in",
        "Referer": "https://www.foundit.in/srp/results",
    }
    for term in queries:
        try:
            r = requests.get(
                "https://www.foundit.in/middleware/jobsearch",
                params={"query": term, "locations": "India", "limit": 25},
                headers=api_headers,
                timeout=12,
            )
            if r.status_code != 200:
                continue
            items = ((r.json().get("jobSearchResponse") or {}).get("data")) or []
            for j in items:
                jid = j.get("jobId") or j.get("id")
                title = (j.get("title") or "").strip()
                if not jid or not title:
                    continue
                min_exp = (j.get("minimumExperience") or {}).get("years")
                if isinstance(min_exp, (int, float)) and min_exp >= 2:
                    continue
                company = (j.get("companyName") or "Unknown").strip()
                if j.get("hideCompanyName") and company.lower() in ("confidential", ""):
                    company = "Confidential Employer"
                loc = (j.get("locations") or "India").strip()
                jd_path = (j.get("jdUrl") or j.get("seoJdUrl") or "").strip()
                if jd_path.startswith("/"):
                    url = f"https://www.foundit.in{jd_path}"
                elif str(j.get("redirectUrl") or "").startswith("http"):
                    url = str(j["redirectUrl"])
                else:
                    continue
                desc = j.get("description") or f"Foundit (Monster India) listing: {title} at {company} ({loc})."
                new += _insert_job(
                    con,
                    f"foundit_{jid}",
                    company,
                    title,
                    url.split("?")[0],
                    desc,
                    location=loc,
                    is_remote="remote" in loc.lower() or "work from home" in loc.lower(),
                )
        except Exception as e:
            print(f"Foundit ({term}) skipped: {e}")
    return new


def discover_cutshort(con) -> int:
    """Fetch India startup tech roles from Cutshort's public Next.js SSR listings."""
    new = 0
    pages = [
        "https://cutshort.io/jobs/software-development-jobs",
        "https://cutshort.io/jobs/backend-development-jobs",
        "https://cutshort.io/jobs/python-jobs",
        "https://cutshort.io/jobs/java-jobs",
    ]
    browser_headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    }
    for page_url in pages:
        try:
            r = requests.get(page_url, headers=browser_headers, timeout=15)
            if r.status_code != 200:
                continue
            m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', r.text, re.S)
            if not m:
                continue
            props = (json.loads(m.group(1)) or {}).get("props") or {}
            page_props = props.get("pageProps") or {}
            queries = (page_props.get("dehydratedState") or {}).get("queries") or []
            jobs = []
            for q in queries:
                if not isinstance(q, dict):
                    continue
                d1 = ((q.get("state") or {}).get("data") or {})
                d2 = d1.get("data") if isinstance(d1, dict) else {}
                pd = (d2.get("pageData") if isinstance(d2, dict) else None) or {}
                if isinstance(pd.get("jobs"), list) and pd["jobs"]:
                    jobs = pd["jobs"]
                    break
            for j in jobs:
                if not isinstance(j, dict):
                    continue
                jid = j.get("_id")
                title = (j.get("headline") or j.get("title") or "").strip()
                url = (j.get("publicUrl") or "").strip()
                if not jid or not title or not url:
                    continue
                exp_min = (j.get("expRange") or {}).get("min")
                if isinstance(exp_min, (int, float)) and exp_min >= 2:
                    continue
                company = ((j.get("companyDetails") or {}).get("name") or "Unknown").strip()
                locs = j.get("locations") or []
                is_remote = str(j.get("remoteType") or "").lower() in ("remote", "remote_only", "hybrid_or_remote")
                loc_str = ", ".join(str(x) for x in locs) if locs else ("India (Remote)" if is_remote else "India")
                skills = ", ".join(str(s) for s in (j.get("allSkills") or [])[:8])
                desc = j.get("sanitizedComment") or f"Cutshort role: {title} at {company} ({loc_str}). Skills: {skills}"
                new += _insert_job(
                    con,
                    f"cutshort_{jid}",
                    company,
                    title,
                    url.split("?")[0],
                    desc,
                    location=loc_str,
                    is_remote=is_remote,
                )
        except Exception as e:
            print(f"Cutshort ({page_url}) skipped: {e}")
    return new


def discover_freshersworld(con) -> int:
    """Fetch India fresher/entry-level IT & backend roles from Freshersworld."""
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        return 0

    new = 0
    pages = [
        "https://www.freshersworld.com/jobs/jobsearch/software-engineer-jobs-for-freshers",
        "https://www.freshersworld.com/jobs/jobsearch/java-developer-jobs-for-freshers",
        "https://www.freshersworld.com/jobs/jobsearch/python-jobs-for-freshers",
    ]
    browser_headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    }
    for page_url in pages:
        try:
            r = requests.get(page_url, headers=browser_headers, timeout=15)
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            for card in soup.select("div.job-container[job_display_url]"):
                url = (card.get("job_display_url") or "").strip()
                jid = (card.get("job_id") or "").strip()
                if not url or not jid:
                    continue
                t_el = card.select_one("span.wrap-title.seo_title")
                title = ""
                if t_el:
                    for hidden in t_el.select(".title_less, .title_more"):
                        hidden.decompose()
                    title = t_el.get_text(" ", strip=True)
                comp_el = card.select_one("h3.company-name")
                company = comp_el.get_text(" ", strip=True) if comp_el else "Unknown"
                loc_el = card.select_one("span.job-location")
                loc = loc_el.get_text(" ", strip=True) if loc_el else "India"
                if "india" not in loc.lower():
                    loc = f"{loc}, India".strip(", ")
                new += _insert_job(
                    con,
                    f"freshersworld_{jid}",
                    company,
                    title,
                    url.split("?")[0],
                    f"Freshersworld fresher role: {title} at {company} ({loc}).",
                    location=loc,
                )
        except Exception as e:
            print(f"Freshersworld ({page_url}) skipped: {e}")
    return new


def discover_mnc_careers(con) -> int:
    """Fetch freshly posted India & remote engineering/intern openings directly from Big MNC career portals."""
    import time

    new = 0
    browser_headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json",
    }

    # 1. Amazon Jobs India (sorted by most recently posted)
    amazon_queries = [
        {"base_query": "", "country": "IND", "category[]": "software-development", "sort": "recent", "result_limit": 30},
        {"base_query": "intern", "country": "IND", "sort": "recent", "result_limit": 20},
    ]
    amz_tot = 0
    amz_new = 0
    amz_24h = 0
    amz_err = ""
    for params in amazon_queries:
        try:
            r = requests.get(
                "https://www.amazon.jobs/en/search.json",
                params=params,
                headers=browser_headers,
                timeout=15,
            )
            if r.status_code != 200:
                amz_err = f"HTTP {r.status_code}"
                continue
            jobs_list = r.json().get("jobs", [])
            amz_tot += len(jobs_list)
            for j in jobs_list:
                jid = j.get("id_icims") or j.get("id")
                title = (j.get("title") or "").strip()
                job_path = (j.get("job_path") or "").strip()
                if not jid or not title or not job_path:
                    continue
                url = f"https://www.amazon.jobs{job_path}" if job_path.startswith("/") else job_path
                loc = (j.get("normalized_location") or j.get("location") or "India").strip()
                posted = (j.get("posted_date") or "").strip()
                prefix = f"[Posted: {posted}] " if posted else ""
                raw_desc = html.unescape(
                    f"{j.get('description_short') or j.get('description') or ''} "
                    f"{j.get('basic_qualifications') or ''}"
                ).strip()
                full_desc = prefix + (raw_desc or f"Amazon India role: {title} ({loc}).")
                ins = _insert_job(
                    con,
                    f"amz_{jid}",
                    "Amazon",
                    title,
                    url.split("?")[0],
                    full_desc,
                    location=loc,
                )
                if ins:
                    amz_new += ins
                    age = extract_job_age_days(full_desc)
                    if age is not None and age <= 1:
                        amz_24h += 1
        except Exception as e:
            amz_err = str(e)
            print(f"Amazon MNC discovery skipped: {e}")
    _record_health(con, "amazon:jobs", "Amazon", "amazon_jobs", "big_mnc", "OK" if amz_tot or not amz_err else "ERROR", amz_tot, amz_new, amz_24h, amz_err)
    new += amz_new

    # 2. Oracle Cloud HCM Careers (Oracle, Nokia from registry)
    reg = _load_registry()
    oracle_portals = reg.get("oracle_hcm") or [
        {
            "slug": "oracle",
            "company": "Oracle",
            "api_url": "https://eeho.fa.us2.oraclecloud.com/hcmRestApi/resources/latest/recruitingCEJobRequisitions",
            "site_number": "CX_45001",
            "location_id": "300000000106947",
            "job_url_prefix": "https://careers.oracle.com/en/sites/jobsearch/job/",
            "tier": "big_mnc",
        }
    ]
    for op in oracle_portals:
        op_slug = op["slug"]
        op_comp = op["company"]
        op_api = op["api_url"]
        site_num = op["site_number"]
        loc_id = op.get("location_id", "")
        url_pref = op["job_url_prefix"]
        tier = op.get("tier", "big_mnc")
        op_tot = 0
        op_new = 0
        op_24h = 0
        op_err = ""
        for kw in ("software", "intern"):
            try:
                loc_clause = f",locationId={loc_id}" if loc_id else ""
                r = requests.get(
                    op_api,
                    params={
                        "onlyData": "true",
                        "expand": "requisitionList.secondaryLocations",
                        "finder": f"findReqs;siteNumber={site_num},limit=25,keyword={kw}{loc_clause}",
                    },
                    headers=browser_headers,
                    timeout=15,
                )
                if r.status_code != 200:
                    op_err = f"HTTP {r.status_code}"
                    continue
                reqs = ((r.json().get("items") or [{}])[0]).get("requisitionList") or []
                op_tot += len(reqs)
                for q in reqs:
                    qid = str(q.get("Id") or "").strip()
                    title = (q.get("Title") or "").strip()
                    if not qid or not title:
                        continue
                    loc = (q.get("PrimaryLocation") or ("India" if loc_id else "")).strip()
                    posted = (q.get("PostedDate") or "")[:10]
                    prefix = f"[Posted: {posted}] " if posted else ""
                    desc = (q.get("ShortDescriptionStr") or f"{op_comp} role: {title} ({loc}).").strip()
                    full_desc = prefix + desc
                    ins = _insert_job(
                        con,
                        f"{op_slug}_{qid}",
                        op_comp,
                        title,
                        f"{url_pref}{qid}",
                        full_desc,
                        location=loc,
                    )
                    if ins:
                        op_new += ins
                        age = extract_job_age_days(full_desc)
                        if age is not None and age <= 1:
                            op_24h += 1
            except Exception as e:
                op_err = str(e)
                print(f"{op_comp} HCM discovery ({kw}) skipped: {e}")
        _record_health(con, f"oracle:{op_slug}", op_comp, "oracle_hcm", tier, "OK" if op_tot or not op_err else "ERROR", op_tot, op_new, op_24h, op_err)
        new += op_new

    # 3. Workday CXS Direct MNC Portals from registry
    wd_headers = {**browser_headers, "Content-Type": "application/json"}
    workday_mncs = reg.get("workday") or [
        {"slug": "cisco", "company": "Cisco", "api_url": "https://cisco.wd5.myworkdayjobs.com/wday/cxs/cisco/Cisco_Careers/jobs", "site_base": "https://cisco.wd5.myworkdayjobs.com/en-US/Cisco_Careers", "tier": "big_mnc"},
        {"slug": "salesforce", "company": "Salesforce", "api_url": "https://salesforce.wd12.myworkdayjobs.com/wday/cxs/salesforce/External_Career_Site/jobs", "site_base": "https://salesforce.wd12.myworkdayjobs.com/en-US/External_Career_Site", "tier": "big_mnc"},
        {"slug": "adobe", "company": "Adobe", "api_url": "https://adobe.wd5.myworkdayjobs.com/wday/cxs/adobe/external_experienced/jobs", "site_base": "https://adobe.wd5.myworkdayjobs.com/en-US/external_experienced", "tier": "big_mnc"},
        {"slug": "mastercard", "company": "Mastercard", "api_url": "https://mastercard.wd1.myworkdayjobs.com/wday/cxs/mastercard/CorporateCareers/jobs", "site_base": "https://mastercard.wd1.myworkdayjobs.com/en-US/CorporateCareers", "tier": "big_mnc"},
        {"slug": "barclays", "company": "Barclays", "api_url": "https://barclays.wd3.myworkdayjobs.com/wday/cxs/barclays/External_Career_Site_Barclays/jobs", "site_base": "https://barclays.wd3.myworkdayjobs.com/en-US/External_Career_Site_Barclays", "tier": "big_mnc"},
        {"slug": "hp", "company": "HP", "api_url": "https://hp.wd5.myworkdayjobs.com/wday/cxs/hp/ExternalCareerSite/jobs", "site_base": "https://hp.wd5.myworkdayjobs.com/en-US/ExternalCareerSite", "tier": "big_mnc"},
    ]
    india_city_re = re.compile(
        r"\b(india|bangalore|bengaluru|hyderabad|pune|chennai|noida|gurgaon|gurugram|mumbai)\b",
        re.IGNORECASE,
    )
    for wd_item in workday_mncs:
        slug, company, api_url, site_base = wd_item["slug"], wd_item["company"], wd_item["api_url"], wd_item["site_base"]
        tier = wd_item.get("tier", "big_mnc")
        wd_detail_base = api_url.rsplit("/jobs", 1)[0]
        wd_tot = 0
        wd_new = 0
        wd_24h = 0
        wd_err = ""
        for search_q in ("India Software", "India Intern"):
            try:
                time.sleep(1.0)
                r = requests.post(
                    api_url,
                    json={"limit": 20, "offset": 0, "searchText": search_q},
                    headers=wd_headers,
                    timeout=15,
                )
                if r.status_code == 429:
                    time.sleep(2.5)
                    r = requests.post(
                        api_url,
                        json={"limit": 20, "offset": 0, "searchText": search_q},
                        headers=wd_headers,
                        timeout=15,
                    )
                if r.status_code != 200:
                    wd_err = f"HTTP {r.status_code}"
                    continue
                postings = r.json().get("jobPostings", [])
                wd_tot += len(postings)
                for p in postings:
                    title = (p.get("title") or "").strip()
                    ext_path = (p.get("externalPath") or "").strip()
                    if not title or not ext_path.startswith("/"):
                        continue
                    loc_text = (p.get("locationsText") or "").strip()
                    combined_loc = f"{loc_text} {ext_path}"
                    if not india_city_re.search(combined_loc):
                        continue
                    loc = loc_text if india_city_re.search(loc_text) else "India"
                    posted_raw = (p.get("postedOn") or "").strip()
                    posted_clean = re.sub(r"^Posted\s+", "", posted_raw, flags=re.I)
                    prefix = f"[Posted: {posted_clean}] " if posted_clean else ""
                    slug_id = re.sub(r"[^a-zA-Z0-9]+", "_", ext_path).strip("_")[-48:]
                    jid_candidate = f"wd_{slug}_{slug_id}"
                    already_in_db = con.execute("SELECT 1 FROM applications WHERE job_id=? LIMIT 1", (jid_candidate,)).fetchone()
                    detail_text = ""
                    if is_relevant_title(title) and not already_in_db:
                        try:
                            rd = requests.get(f"{wd_detail_base}{ext_path}", headers=browser_headers, timeout=10)
                            if rd.status_code == 200:
                                info = rd.json().get("jobPostingInfo") or {}
                                detail_text = " " + html.unescape(info.get("jobDescription") or "")[:2000]
                        except Exception:
                            pass
                    full_desc = f"{prefix}{company} India career opening: {title} ({loc}).{detail_text}"
                    ins = _insert_job(
                        con,
                        jid_candidate,
                        company,
                        title,
                        f"{site_base}{ext_path}",
                        full_desc,
                        location=loc,
                        is_remote=("remote" in combined_loc.lower()),
                    )
                    if ins:
                        wd_new += ins
                        age = extract_job_age_days(full_desc)
                        if age is not None and age <= 1:
                            wd_24h += 1
            except Exception as e:
                wd_err = str(e)
                print(f"Workday MNC ({company}) skipped: {e}")
        _record_health(con, f"wd:{slug}", company, "workday", tier, "OK" if wd_tot or not wd_err else "ERROR", wd_tot, wd_new, wd_24h, wd_err)
        new += wd_new

    # 4. Atlassian Careers India
    try:
        r = requests.get("https://www.atlassian.com/endpoint/careers/listings", headers=browser_headers, timeout=15)
        if r.status_code == 200:
            items = r.json()
            atl_new = 0
            atl_24h = 0
            for item in items:
                locs = item.get("locations") or []
                india_locs = [str(x).strip() for x in locs if "india" in str(x).lower()]
                if not india_locs:
                    continue
                title = (item.get("title") or "").strip()
                jid = item.get("id")
                portal_url = ((item.get("portalJobPost") or {}).get("portalUrl") or item.get("applyUrl") or "").strip()
                if not jid or not title or not portal_url:
                    continue
                loc_str = ", ".join(india_locs)
                raw_desc = html.unescape(f"{item.get('overview') or ''} {item.get('qualifications') or ''}").strip()
                ins = _insert_job(
                    con,
                    f"atl_{jid}",
                    "Atlassian",
                    title,
                    portal_url,
                    raw_desc or f"Atlassian India role: {title} ({loc_str}).",
                    location=loc_str,
                    is_remote=("remote" in loc_str.lower()),
                )
                atl_new += ins
            _record_health(con, "atlassian:direct", "Atlassian", "atlassian", "big_mnc", "OK", len(items), atl_new, atl_24h)
            new += atl_new
        else:
            _record_health(con, "atlassian:direct", "Atlassian", "atlassian", "big_mnc", "ERROR", 0, 0, 0, f"HTTP {r.status_code}")
    except Exception as e:
        _record_health(con, "atlassian:direct", "Atlassian", "atlassian", "big_mnc", "ERROR", 0, 0, 0, str(e))
        print(f"Atlassian MNC discovery skipped: {e}")

    return new


def discover_lever(con) -> int:
    """Fetch matching India/remote jobs from verified Lever public boards using registry."""
    from datetime import datetime, timezone

    reg = _load_registry()
    lever_boards = [(b["slug"], b["company"], b.get("tier", "india_tech")) for b in reg.get("lever", [])] or [
        ("veeva", "Veeva Systems", "big_mnc"),
        ("paytm", "Paytm", "india_tech"),
        ("meesho", "Meesho", "india_tech"),
        ("cred", "CRED", "india_tech"),
        ("coupa", "Coupa", "big_mnc"),
        ("mindtickle", "Mindtickle", "india_tech"),
    ]
    new = 0
    for slug, company, tier in lever_boards:
        try:
            r = requests.get(
                f"https://api.lever.co/v0/postings/{slug}",
                params={"mode": "json"},
                timeout=12,
            )
            if r.status_code != 200 or not isinstance(r.json(), list):
                _record_health(con, f"lever:{slug}", company, "lever", tier, "ERROR", 0, 0, 0, f"HTTP {r.status_code}")
                continue
            items = r.json()
            comp_new = 0
            comp_24h = 0
            for j in items:
                jid = j.get("id")
                title = (j.get("text") or "").strip()
                url = (j.get("applyUrl") or j.get("hostedUrl") or "").strip()
                if not jid or not title or not url:
                    continue
                cats = j.get("categories") or {}
                loc = (cats.get("location") or "").strip()
                created_ms = j.get("createdAt")
                posted = ""
                if isinstance(created_ms, (int, float)) and created_ms > 0:
                    posted = datetime.fromtimestamp(created_ms / 1000, timezone.utc).strftime("%Y-%m-%d")
                prefix = f"[Posted: {posted}] " if posted else ""
                desc = prefix + (j.get("descriptionPlain") or j.get("description") or f"Lever role: {title} ({loc}).")
                workplace = str(j.get("workplaceType") or "").lower()
                ins = _insert_job(
                    con,
                    f"lever_{slug}_{jid}",
                    company,
                    title,
                    url,
                    desc,
                    location=loc,
                    is_remote=(workplace == "remote" or "remote" in loc.lower()),
                )
                if ins:
                    comp_new += ins
                    age = extract_job_age_days(desc)
                    if age is not None and age <= 1:
                        comp_24h += 1
            _record_health(con, f"lever:{slug}", company, "lever", tier, "OK", len(items), comp_new, comp_24h)
            new += comp_new
        except Exception as e:
            _record_health(con, f"lever:{slug}", company, "lever", tier, "ERROR", 0, 0, 0, str(e))
            print(f"Lever ({slug}) skipped: {e}")
    return new


def discover():
    print("Discovering India & remote-worldwide jobs across 190+ MNCs, official ATS portals & PSU feeds...")
    con = get_db()
    from sources import ats_connectors, psu_govt, source_detector

    sources = [
        ("Eightfold MNCs", discover_eightfold),
        ("Google Careers", discover_google_careers),
        ("MNC Careers", discover_mnc_careers),
        ("Greenhouse", discover_greenhouse),
        ("Ashby", discover_ashby),
        ("Lever", discover_lever),
        ("SmartRecruiters", discover_smartrecruiters),
        ("Modular ATS Connectors", lambda c: ats_connectors.discover_additional_ats_sources(c, _load_registry(), _insert_job)),
        ("PSU & Govt Portals", psu_govt.discover_psu_and_govt),
        ("Unstop", discover_unstop),
        ("Internshala", discover_internshala),
        ("Wellfound", discover_wellfound),
        ("Foundit", discover_foundit),
        ("Cutshort", discover_cutshort),
        ("Freshersworld", discover_freshersworld),
        ("JobSpy", discover_jobspy),
        ("Jobicy", discover_jobicy),
        ("Remotive", discover_remotive),
        ("Arbeitnow", discover_arbeitnow),
        ("Himalayas", discover_himalayas),
        ("RemoteOK", discover_remoteok),
    ]
    counts = {}
    for label, fn in sources:
        try:
            counts[label] = fn(con)
        except Exception as exc:
            counts[label] = 0
            print(f"⚠️ Source {label} failed cleanly without halting pipeline: {exc}")
    con.commit()
    try:
        cov = source_detector.sync_source_registry(con)
        print(
            f"📡 Source Coverage -> Registered={cov['companies_registered']}, Verified Portals={cov['verified_career_portals']}, "
            f"Working Integrations={cov['working_integrations']}, With Active={cov['with_active_vacancies']}, Eligible={cov['with_eligible_vacancies']}"
        )
    except Exception as exc:
        print(f"MNC Master/Source registry sync warning: {exc}")
    summary = ", ".join(f"{k}: {v}" for k, v in counts.items())
    print(f"New jobs discovered -> {summary} (Total: {sum(counts.values())})")


if __name__ == "__main__":
    discover()
