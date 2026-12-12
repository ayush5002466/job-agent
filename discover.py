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


def _insert_job(con, job_id: str, company: str, title: str, url: str, description: str) -> int:
    cur = con.execute(
        """INSERT OR IGNORE INTO applications (job_id, company, title, url, description, status)
           VALUES (?, ?, ?, ?, ?, 'DISCOVERED')""",
        (job_id, company, title, url, description),
    )
    return cur.rowcount


def discover_greenhouse(con) -> int:
    """Fetch matching software/backend/intern jobs from public Greenhouse JSON boards."""
    new = 0
    for token, default_company in GREENHOUSE_BOARDS:
        api_url = f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"
        try:
            r = requests.get(api_url, timeout=10)
            if r.status_code != 200:
                continue
            jobs = r.json().get("jobs", [])
            for j in jobs:
                title = fix_mojibake(j.get("title", "")).strip()
                if not is_relevant_title(title):
                    continue
                url = j.get("absolute_url", "")
                if not url:
                    continue
                raw_desc = html.unescape(j.get("content", "") or "")
                desc = clean_description(raw_desc)
                jid = f"gh_{token}_{j.get('id')}"
                new += _insert_job(con, jid, default_company, title, url, desc)
        except Exception as e:
            print(f"Greenhouse ({token}) skipped: {e}")
    return new


def discover_remoteok(con) -> int:
    """Fetch matching non-senior software/backend jobs from RemoteOK's public JSON API."""
    new = 0
    try:
        r = requests.get("https://remoteok.com/api", headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
        if r.status_code != 200:
            print(f"RemoteOK API returned status: {r.status_code}")
            return 0
        for j in r.json():
            if not isinstance(j, dict) or "position" not in j:
                continue
            title = fix_mojibake(j.get("position", "")).strip()
            if not is_relevant_title(title):
                continue
            company = fix_mojibake(j.get("company", "Unknown")).strip()
            url = j.get("apply_url") or j.get("url") or ""
            if not url:
                continue
            desc = clean_description(j.get("description", ""))
            jid = f"remoteok_{j.get('id', '')}"
            new += _insert_job(con, jid, company, title, url, desc)
    except Exception as e:
        print(f"Failed to fetch RemoteOK: {e}")
    return new


def discover():
    print("Discovering jobs from Greenhouse boards and RemoteOK...")
    con = get_db()
    gh_new = discover_greenhouse(con)
    ro_new = discover_remoteok(con)
    con.commit()
    print(f"Found {gh_new} new Greenhouse jobs and {ro_new} new RemoteOK jobs.")


if __name__ == "__main__":
    discover()
