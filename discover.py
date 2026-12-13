import html
import requests
from db import get_db
from job_utils import (
    clean_description,
    fix_mojibake,
    is_eligible_location,
    is_relevant_title,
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
    if location:
        cleaned_desc = f"[Location: {location}] {cleaned_desc}"[:3000]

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


def discover():
    print("Discovering India & remote-worldwide jobs (Greenhouse, Ashby, JobSpy, Remotive, Arbeitnow, Himalayas, RemoteOK)...")
    con = get_db()
    counts = {
        "Greenhouse": discover_greenhouse(con),
        "Ashby": discover_ashby(con),
        "JobSpy": discover_jobspy(con),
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
