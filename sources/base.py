"""Shared HTTP retry, pagination, metadata normalization, and source_registry helpers."""
from __future__ import annotations

from datetime import datetime, timezone
import re
import time
import requests

from job_utils import fix_mojibake

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/html, application/xml;q=0.9, */*;q=0.8",
}

EMPLOYMENT_TYPE_RE = re.compile(
    r"\b(internship|intern|full[- ]?time|part[- ]?time|contract|apprenticeship|co[- ]?op|graduate|trainee|temporary)\b",
    re.I,
)


def fetch_with_retry(
    url: str,
    *,
    method: str = "GET",
    params: dict | None = None,
    json_body: dict | None = None,
    headers: dict | None = None,
    max_retries: int = 3,
    timeout: int = 12,
) -> tuple[requests.Response | None, str]:
    """Perform HTTP request with rate-limit (429) handling and exponential backoff retries."""
    hdrs = {**DEFAULT_HEADERS, **(headers or {})}
    last_err = ""
    for attempt in range(max_retries):
        try:
            if method.upper() == "POST":
                resp = requests.post(url, params=params, json=json_body, headers=hdrs, timeout=timeout)
            else:
                resp = requests.get(url, params=params, headers=hdrs, timeout=timeout)
            if resp.status_code == 200:
                return resp, ""
            if resp.status_code in (429, 502, 503, 504):
                last_err = f"HTTP {resp.status_code}"
                retry_after = resp.headers.get("Retry-After")
                try:
                    wait_s = min(6.0, float(retry_after)) if retry_after else min(6.0, 0.7 * (2 ** attempt))
                except ValueError:
                    wait_s = min(6.0, 0.7 * (2 ** attempt))
                if attempt + 1 < max_retries:
                    time.sleep(wait_s)
                    continue
                return None, last_err
            return None, f"HTTP {resp.status_code}"
        except requests.Timeout:
            last_err = "Request timeout"
        except Exception as exc:
            last_err = str(exc)[:140]
        if attempt + 1 < max_retries:
            time.sleep(min(4.0, 0.5 * (2 ** attempt)))
    return None, last_err or "Unknown HTTP error"


def detect_remote_hybrid(text: str, explicit_remote: bool = False) -> tuple[bool, bool]:
    low = (text or "").lower()
    is_hybrid = bool(re.search(r"\bhybrid\b", low))
    is_remote = bool(explicit_remote or re.search(r"\b(remote|work\s+from\s+home|wfh|distributed)\b", low))
    return is_remote, is_hybrid


def extract_employment_type(title: str = "", raw_type: str = "", description: str = "") -> str:
    if raw_type and raw_type.strip():
        return raw_type.strip()[:40]
    m = EMPLOYMENT_TYPE_RE.search(f"{title} {description[:500]}")
    if m:
        val = m.group(1).strip().title()
        return "Internship" if "intern" in val.lower() else val
    return ""


def extract_country(location: str = "", description: str = "") -> str:
    hay = fix_mojibake(f"{location} {description[:300]}").lower()
    if re.search(r"\b(india|bengaluru|bangalore|hyderabad|pune|gurugram|gurgaon|noida|mumbai|chennai|delhi|kolkata)\b", hay):
        return "India"
    if re.search(r"\b(worldwide|global|anywhere)\b", hay):
        return "Global"
    return (location or "").split(",")[-1].strip()[:60]


def parse_iso_date(raw_val: str | int | float | None) -> str | None:
    """Parse an authentic ISO/epoch timestamp into UTC 'YYYY-MM-DD HH:MM:SS' or return None (never manufacture dates)."""
    if raw_val is None or raw_val == "":
        return None
    if isinstance(raw_val, (int, float)) and raw_val > 0:
        ts = float(raw_val) / (1000.0 if raw_val > 1e11 else 1.0)
        return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    s = str(raw_val).strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}", s):
        if len(s) >= 19:
            return s[:19].replace("T", " ")
        return s[:10] + " 00:00:00"
    for fmt in ("%Y-%m-%d %H:%M:%S", "%a, %d %b %Y %H:%M:%S %Z", "%d %b %Y"):
        try:
            return datetime.strptime(s[:30], fmt).replace(tzinfo=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
    return None


def upsert_source_registry(
    con,
    *,
    source_id: str,
    company_id: str,
    company_name: str,
    official_domain: str = "",
    careers_url: str = "",
    ats_platform: str = "career_portal",
    ats_board_id: str = "",
    source_type: str = "private_mnc",
    country_coverage: str = "India / Global",
    api_or_feed_url: str = "",
    integration_status: str = "PORTAL_MAPPED",
    scan_ok: bool | None = None,
    last_error: str = "",
    jobs_discovered: int = 0,
    verification_status: str = "UNVERIFIED",
) -> None:
    """Insert or update a persistent record in source_registry cleanly."""
    con.execute(
        """INSERT INTO source_registry (
               source_id, company_id, company_name, official_domain, careers_url,
               ats_platform, ats_board_id, source_type, country_coverage, api_or_feed_url,
               integration_status, last_successful_scan, last_error, jobs_discovered,
               verification_status, verified_at, updated_at
           ) VALUES (
               ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
               CASE WHEN ? = 1 THEN CURRENT_TIMESTAMP ELSE NULL END,
               ?, ?, ?,
               CASE WHEN ? = 'VERIFIED' THEN CURRENT_TIMESTAMP ELSE NULL END,
               CURRENT_TIMESTAMP
           )
           ON CONFLICT(source_id) DO UPDATE SET
               company_name = excluded.company_name,
               official_domain = COALESCE(NULLIF(excluded.official_domain, ''), source_registry.official_domain),
               careers_url = COALESCE(NULLIF(excluded.careers_url, ''), source_registry.careers_url),
               ats_platform = COALESCE(NULLIF(excluded.ats_platform, ''), source_registry.ats_platform),
               ats_board_id = COALESCE(NULLIF(excluded.ats_board_id, ''), source_registry.ats_board_id),
               source_type = excluded.source_type,
               country_coverage = excluded.country_coverage,
               api_or_feed_url = COALESCE(NULLIF(excluded.api_or_feed_url, ''), source_registry.api_or_feed_url),
               integration_status = excluded.integration_status,
               last_successful_scan = CASE
                   WHEN ? = 1 THEN CURRENT_TIMESTAMP
                   ELSE source_registry.last_successful_scan
               END,
               last_error = excluded.last_error,
               jobs_discovered = CASE
                   WHEN ? = 1 THEN CASE WHEN excluded.jobs_discovered > 0 THEN excluded.jobs_discovered ELSE 0 END
                   ELSE source_registry.jobs_discovered
               END,
               verification_status = CASE
                   WHEN excluded.verification_status != 'UNVERIFIED' THEN excluded.verification_status
                   ELSE source_registry.verification_status
               END,
               verified_at = CASE
                   WHEN excluded.verification_status = 'VERIFIED' THEN CURRENT_TIMESTAMP
                   ELSE source_registry.verified_at
               END,
               updated_at = CURRENT_TIMESTAMP""",
        (
            source_id,
            company_id,
            fix_mojibake(company_name),
            official_domain,
            careers_url,
            ats_platform,
            ats_board_id,
            source_type,
            country_coverage,
            api_or_feed_url,
            integration_status,
            1 if scan_ok else 0,
            (last_error or "")[:240],
            int(jobs_discovered),
            verification_status,
            verification_status,
            1 if scan_ok else 0,
            1 if scan_ok else 0,
        ),
    )
