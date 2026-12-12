import html
import requests
from db import get_db
from job_utils import clean_description, fix_mojibake, is_relevant_title

GREENHOUSE_BOARDS = [
    ("scaleai", "Scale AI"),
    ("stripe", "Stripe"),
    ("discord", "Discord"),
    ("figma", "Figma"),
    ("cloudflare", "Cloudflare"),
    ("databricks", "Databricks"),
    ("airbnb", "Airbnb"),
    ("dropbox", "Dropbox"),
    ("gitlab", "GitLab"),
    ("reddit", "Reddit"),
    ("netlify", "Netlify"),
    ("airtable", "Airtable"),
    ("notion", "Notion"),
    ("coinbase", "Coinbase"),
    ("duolingo", "Duolingo"),
    ("robinhood", "Robinhood"),
    ("gusto", "Gusto"),
    ("brex", "Brex"),
    ("plaid", "Plaid"),
    ("cockroachlabs", "Cockroach Labs"),
    ("grafanalabs", "Grafana Labs"),
    ("postman", "Postman"),
    ("razorpay", "Razorpay"),
    ("browserstack", "BrowserStack"),
]

ASHBY_BOARDS = [
    ("linear", "Linear"),
    ("openai", "OpenAI"),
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
]

LEVER_BOARDS = [
    ("palantir", "Palantir"),
    ("zoox", "Zoox"),
]

HEADERS = {"User-Agent": "Mozilla/5.0"}


def _insert_job(con, job_id: str, company: str, title: str, url: str, description: str) -> int:
    title = fix_mojibake(title or "").strip()
    company = fix_mojibake(company or "Unknown").strip()
    if not title or not url or not is_relevant_title(title):
        return 0
    cur = con.execute(
        """INSERT OR IGNORE INTO applications (job_id, company, title, url, description, status)
           VALUES (?, ?, ?, ?, ?, 'DISCOVERED')""",
        (job_id, company, title, url, clean_description(description or "")),
    )
    return cur.rowcount


def discover_greenhouse(con) -> int:
    """Fetch matching jobs from public Greenhouse JSON boards."""
    new = 0
    for token, company in GREENHOUSE_BOARDS:
        api_url = f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"
        try:
            r = requests.get(api_url, timeout=10)
            if r.status_code != 200:
                continue
            for j in r.json().get("jobs", []):
                raw_desc = html.unescape(j.get("content", "") or "")
                new += _insert_job(
                    con,
                    f"gh_{token}_{j.get('id')}",
                    company,
                    j.get("title", ""),
                    j.get("absolute_url", ""),
                    raw_desc,
                )
        except Exception as e:
            print(f"Greenhouse ({token}) skipped: {e}")
    return new


def discover_ashby(con) -> int:
    """Fetch matching jobs from public Ashby job board APIs."""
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
                new += _insert_job(
                    con,
                    f"ashby_{token}_{j.get('id')}",
                    company,
                    j.get("title", ""),
                    url,
                    desc,
                )
        except Exception as e:
            print(f"Ashby ({token}) skipped: {e}")
    return new


def discover_lever(con) -> int:
    """Fetch matching jobs from public Lever posting APIs."""
    new = 0
    for token, company in LEVER_BOARDS:
        api_url = f"https://api.lever.co/v0/postings/{token}?mode=json"
        try:
            r = requests.get(api_url, timeout=10)
            if r.status_code != 200:
                continue
            for j in r.json():
                url = j.get("applyUrl") or j.get("hostedUrl") or ""
                desc = j.get("descriptionPlain") or j.get("description") or ""
                new += _insert_job(
                    con,
                    f"lever_{token}_{j.get('id')}",
                    company,
                    j.get("text", ""),
                    url,
                    desc,
                )
        except Exception as e:
            print(f"Lever ({token}) skipped: {e}")
    return new


def discover_remotive(con) -> int:
    """Fetch matching software-dev jobs from Remotive's public JSON API."""
    new = 0
    try:
        r = requests.get(
            "https://remotive.com/api/remote-jobs?category=software-dev&limit=100",
            headers=HEADERS,
            timeout=15,
        )
        if r.status_code != 200:
            print(f"Remotive API returned status: {r.status_code}")
            return 0
        for j in r.json().get("jobs", []):
            new += _insert_job(
                con,
                f"remotive_{j.get('id')}",
                j.get("company_name", "Unknown"),
                j.get("title", ""),
                j.get("url", ""),
                j.get("description", ""),
            )
    except Exception as e:
        print(f"Failed to fetch Remotive: {e}")
    return new


def discover_arbeitnow(con) -> int:
    """Fetch matching jobs from Arbeitnow's public JSON API."""
    new = 0
    try:
        r = requests.get("https://www.arbeitnow.com/api/job-board-api", headers=HEADERS, timeout=15)
        if r.status_code != 200:
            print(f"Arbeitnow API returned status: {r.status_code}")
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
            )
    except Exception as e:
        print(f"Failed to fetch Arbeitnow: {e}")
    return new


def discover_himalayas(con) -> int:
    """Fetch matching jobs from Himalayas' public JSON API."""
    new = 0
    try:
        r = requests.get("https://himalayas.app/jobs/api?limit=50", headers=HEADERS, timeout=15)
        if r.status_code != 200:
            print(f"Himalayas API returned status: {r.status_code}")
            return 0
        for j in r.json().get("jobs", []):
            guid = str(j.get("guid") or j.get("applicationLink") or "").rstrip("/").split("/")[-1]
            if not guid:
                continue
            new += _insert_job(
                con,
                f"himalayas_{guid}",
                j.get("companyName", "Unknown"),
                j.get("title", ""),
                j.get("applicationLink", ""),
                j.get("description", ""),
            )
    except Exception as e:
        print(f"Failed to fetch Himalayas: {e}")
    return new


def discover_remoteok(con) -> int:
    """Fetch matching jobs from RemoteOK's public JSON API."""
    new = 0
    try:
        r = requests.get("https://remoteok.com/api", headers=HEADERS, timeout=15)
        if r.status_code != 200:
            print(f"RemoteOK API returned status: {r.status_code}")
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
            )
    except Exception as e:
        print(f"Failed to fetch RemoteOK: {e}")
    return new


def discover():
    print("Discovering jobs from Greenhouse, Ashby, Lever, Remotive, Arbeitnow, Himalayas, and RemoteOK...")
    con = get_db()
    counts = {
        "Greenhouse": discover_greenhouse(con),
        "Ashby": discover_ashby(con),
        "Lever": discover_lever(con),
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
