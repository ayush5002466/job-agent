"""Modular documented public ATS & Schema.org career portal connectors."""
from __future__ import annotations

import html
import json
import re
import xml.etree.ElementTree as ET

from sources.base import (
    detect_remote_hybrid,
    extract_country,
    extract_employment_type,
    fetch_with_retry,
    parse_iso_date,
    upsert_source_registry,
)


def _normalize_post(
    *,
    job_id: str,
    source_job_id: str,
    company: str,
    title: str,
    url: str,
    description: str = "",
    location: str = "",
    employment_type: str = "",
    published_at: str | None = None,
    explicit_remote: bool = False,
) -> dict:
    is_rem, is_hyb = detect_remote_hybrid(f"{title} {location} {description[:400]}", explicit_remote=explicit_remote)
    return {
        "job_id": job_id,
        "source_job_id": str(source_job_id),
        "company": company,
        "title": title.strip(),
        "url": url.strip(),
        "description": html.unescape(description or "").strip(),
        "location": location.strip(),
        "country": extract_country(location, description),
        "is_remote": is_rem,
        "is_hybrid": is_hyb,
        "employment_type": extract_employment_type(title, employment_type, description),
        "published_at": published_at,
    }


def fetch_workable_board(slug: str, company: str) -> tuple[list[dict], str]:
    """Fetch public jobs from Workable's documented widget JSON API."""
    api = f"https://apply.workable.com/api/v1/widget/accounts/{slug}"
    resp, err = fetch_with_retry(api)
    if not resp:
        return [], err
    try:
        items = resp.json().get("jobs") or []
    except Exception as exc:
        return [], f"Workable parse error: {exc}"
    out = []
    for j in items:
        sc = str(j.get("shortcode") or j.get("id") or "").strip()
        if not sc or not j.get("title"):
            continue
        loc_parts = [j.get("city"), j.get("state"), j.get("country")]
        loc = ", ".join(str(x).strip() for x in loc_parts if x) or str(j.get("location") or "")
        out.append(
            _normalize_post(
                job_id=f"workable_{slug}_{sc}",
                source_job_id=sc,
                company=company,
                title=j.get("title", ""),
                url=j.get("url") or f"https://apply.workable.com/{slug}/j/{sc}/",
                description=j.get("description") or f"{company} Workable opening ({loc}).",
                location=loc,
                employment_type=j.get("employment_type") or "",
                published_at=parse_iso_date(j.get("published_on") or j.get("created_at")),
                explicit_remote=bool(j.get("telecommuting")),
            )
        )
    return out, ""


def fetch_recruitee_board(slug: str, company: str) -> tuple[list[dict], str]:
    """Fetch public jobs from Recruitee's documented /api/offers/ JSON API."""
    api = f"https://{slug}.recruitee.com/api/offers/"
    resp, err = fetch_with_retry(api)
    if not resp:
        return [], err
    try:
        offers = resp.json().get("offers") or []
    except Exception as exc:
        return [], f"Recruitee parse error: {exc}"
    out = []
    for o in offers:
        oid = str(o.get("id") or o.get("slug") or "").strip()
        if not oid or not o.get("title"):
            continue
        loc = str(o.get("location") or o.get("city") or o.get("country") or "")
        out.append(
            _normalize_post(
                job_id=f"recruitee_{slug}_{oid}",
                source_job_id=oid,
                company=company,
                title=o.get("title", ""),
                url=o.get("careers_url") or f"https://{slug}.recruitee.com/o/{o.get('slug') or oid}",
                description=o.get("description") or "",
                location=loc,
                employment_type=o.get("employment_type_code") or "",
                published_at=parse_iso_date(o.get("published_at") or o.get("created_at")),
                explicit_remote=bool(o.get("remote")),
            )
        )
    return out, ""


def fetch_personio_xml(slug: str, company: str) -> tuple[list[dict], str]:
    """Fetch public jobs from Personio's documented /xml career feed."""
    api = f"https://{slug}.jobs.personio.com/xml"
    resp, err = fetch_with_retry(api)
    if not resp:
        return [], err
    try:
        root = ET.fromstring(resp.text)
    except Exception as exc:
        return [], f"Personio XML parse error: {exc}"
    out = []
    for pos in root.findall(".//position"):
        pid = (pos.findtext("id") or "").strip()
        title = (pos.findtext("name") or "").strip()
        if not pid or not title:
            continue
        loc = (pos.findtext("office") or "").strip()
        emp_type = (pos.findtext("employmentType") or pos.findtext("schedule") or "").strip()
        desc_parts = [
            html.unescape((d.findtext("value") or "").strip())
            for d in pos.findall(".//jobDescription")
        ]
        desc = " ".join(p for p in desc_parts if p) or f"{company} opening in {loc}."
        out.append(
            _normalize_post(
                job_id=f"personio_{slug}_{pid}",
                source_job_id=pid,
                company=company,
                title=title,
                url=f"https://{slug}.jobs.personio.com/job/{pid}",
                description=desc,
                location=loc,
                employment_type=emp_type,
                published_at=parse_iso_date(pos.findtext("createdAt")),
            )
        )
    return out, ""


def fetch_breezy_board(slug: str, company: str) -> tuple[list[dict], str]:
    """Fetch public jobs from Breezy HR's documented /json endpoint."""
    api = f"https://{slug}.breezy.hr/json"
    resp, err = fetch_with_retry(api)
    if not resp:
        return [], err
    try:
        items = resp.json()
        if not isinstance(items, list):
            return [], "Breezy JSON unexpected type"
    except Exception as exc:
        return [], f"Breezy parse error: {exc}"
    out = []
    for j in items:
        jid = str(j.get("id") or "").strip()
        title = (j.get("name") or "").strip()
        url = (j.get("url") or "").strip()
        if not jid or not title or not url:
            continue
        loc_obj = j.get("location") or {}
        loc = loc_obj.get("name") or ", ".join(str(x) for x in (loc_obj.get("city"), loc_obj.get("country", {}).get("name") if isinstance(loc_obj.get("country"), dict) else "") if x)
        emp_t = (j.get("type") or {}).get("name", "") if isinstance(j.get("type"), dict) else ""
        out.append(
            _normalize_post(
                job_id=f"breezy_{slug}_{jid}",
                source_job_id=jid,
                company=company,
                title=title,
                url=url,
                description=f"{company} {j.get('department') or ''} role ({loc}).",
                location=str(loc or ""),
                employment_type=emp_t,
                published_at=parse_iso_date(j.get("published_date")),
                explicit_remote=bool(loc_obj.get("is_remote")),
            )
        )
    return out, ""


def fetch_pinpoint_board(slug: str, company: str) -> tuple[list[dict], str]:
    """Fetch public jobs from Pinpoint's documented /postings.json endpoint."""
    api = f"https://{slug}.pinpointhq.com/postings.json"
    resp, err = fetch_with_retry(api)
    if not resp:
        return [], err
    try:
        items = resp.json().get("data") or []
    except Exception as exc:
        return [], f"Pinpoint parse error: {exc}"
    out = []
    for j in items:
        pid = str(j.get("id") or "").strip()
        title = (j.get("title") or "").strip()
        url = (j.get("url") or "").strip()
        if not pid or not title or not url:
            continue
        loc_obj = j.get("location") or {}
        loc = loc_obj.get("name") or loc_obj.get("city") or ""
        out.append(
            _normalize_post(
                job_id=f"pinpoint_{slug}_{pid}",
                source_job_id=pid,
                company=company,
                title=title,
                url=url,
                description=j.get("description") or f"{company} opening ({loc}).",
                location=str(loc),
                employment_type=j.get("employment_type_text") or "",
                published_at=None,
                explicit_remote=(str(j.get("workplace_type") or "").lower() == "remote"),
            )
        )
    return out, ""


def fetch_bamboohr_board(slug: str, company: str) -> tuple[list[dict], str]:
    """Fetch public jobs from BambooHR's public /careers/list endpoint."""
    api = f"https://{slug}.bamboohr.com/careers/list"
    resp, err = fetch_with_retry(api)
    if not resp:
        return [], err
    try:
        items = resp.json().get("result") or []
    except Exception as exc:
        return [], f"BambooHR parse error: {exc}"
    out = []
    for j in items:
        jid = str(j.get("id") or "").strip()
        title = (j.get("jobOpeningName") or "").strip()
        if not jid or not title:
            continue
        loc_obj = j.get("location") or {}
        loc = ", ".join(str(x).strip() for x in (loc_obj.get("city"), loc_obj.get("state"), loc_obj.get("country")) if x)
        out.append(
            _normalize_post(
                job_id=f"bamboohr_{slug}_{jid}",
                source_job_id=jid,
                company=company,
                title=title,
                url=f"https://{slug}.bamboohr.com/careers/{jid}",
                description=f"{company} {j.get('departmentLabel') or ''} role ({loc}).",
                location=loc,
                employment_type=j.get("employmentStatusLabel") or "",
                published_at=None,
                explicit_remote=bool(j.get("isRemote")),
            )
        )
    return out, ""


def fetch_teamtailor_board(base_url: str, company: str) -> tuple[list[dict], str]:
    """Fetch public jobs from Teamtailor's RSS feed (/jobs.rss) or fallback JSON-LD career page."""
    clean_base = base_url.rstrip("/")
    rss_url = f"{clean_base}/jobs.rss" if not clean_base.endswith(".rss") else clean_base
    resp, err = fetch_with_retry(rss_url)
    if resp and "<rss" in resp.text[:400].lower():
        try:
            root = ET.fromstring(resp.text)
            out = []
            for idx, item in enumerate(root.findall(".//item")):
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                if not title or not link:
                    continue
                guid = (item.findtext("guid") or link.rstrip("/").split("/")[-1] or str(idx)).strip()[-40:]
                loc = (item.findtext("{https://teamtailor.com/locations}location") or "").strip()
                out.append(
                    _normalize_post(
                        job_id=f"tt_{re.sub(r'[^a-z0-9]+', '', company.lower())}_{guid}",
                        source_job_id=guid,
                        company=company,
                        title=title,
                        url=link,
                        description=item.findtext("description") or "",
                        location=loc,
                        published_at=parse_iso_date(item.findtext("pubDate")),
                    )
                )
            return out, ""
        except Exception:
            pass
    return fetch_jsonld_career_portal(clean_base, company, "teamtailor")


def fetch_jobvite_board(slug: str, company: str) -> tuple[list[dict], str]:
    """Fetch public jobs from Jobvite's career portal HTML/JSON-LD page."""
    url = f"https://jobs.jobvite.com/{slug}/jobs"
    jobs, err = fetch_jsonld_career_portal(url, company, "jobvite")
    if jobs:
        return jobs, ""
    resp, err2 = fetch_with_retry(url)
    if not resp:
        return [], err2 or err
    out = []
    for href, title in re.findall(r'href="(/' + re.escape(slug) + r'/job/[^"]+)"[^>]*>([^<]{4,140})<', resp.text):
        jid = href.rstrip("/").split("/")[-1]
        out.append(
            _normalize_post(
                job_id=f"jobvite_{slug}_{jid}",
                source_job_id=jid,
                company=company,
                title=html.unescape(title),
                url=f"https://jobs.jobvite.com{href}",
                description=f"Jobvite posting at {company}.",
            )
        )
    return out, ""


def fetch_sap_successfactors(search_url: str, company: str) -> tuple[list[dict], str]:
    """Extract jobs from public SAP SuccessFactors Career Site Builder / RMK search pages."""
    jobs, err = fetch_jsonld_career_portal(search_url, company, "sap_successfactors")
    if jobs:
        return jobs, ""
    resp, err2 = fetch_with_retry(search_url)
    if not resp:
        return [], err2 or err
    base = re.match(r"^(https?://[^/]+)", search_url).group(1) if re.match(r"^(https?://[^/]+)", search_url) else ""
    out = []
    seen = set()
    for href, raw_t in re.findall(r'href="(/job/[^"]+)"[^>]*class="[^"]*jobTitle[^"]*"[^>]*>([^<]{4,140})<', resp.text):
        full = f"{base}{href}" if href.startswith("/") else href
        if full in seen:
            continue
        seen.add(full)
        jid = re.sub(r"[^a-zA-Z0-9]+", "_", href).strip("_")[-40:]
        out.append(
            _normalize_post(
                job_id=f"sapsf_{re.sub(r'[^a-z0-9]', '', company.lower())}_{jid}",
                source_job_id=jid,
                company=company,
                title=html.unescape(raw_t),
                url=full,
                description=f"SAP SuccessFactors opening at {company}.",
            )
        )
    return out, ""


def fetch_icims_portal(search_url: str, company: str) -> tuple[list[dict], str]:
    """Extract jobs from public iCIMS portals via embedded Schema.org JobPosting or link markup."""
    return fetch_jsonld_career_portal(search_url, company, "icims")


def fetch_jsonld_career_portal(portal_url: str, company: str, ats_name: str = "career_portal") -> tuple[list[dict], str]:
    """Parse standard Schema.org JobPosting JSON-LD blocks (Rippling, UKG, Dayforce, ADP, CSB, iCIMS)."""
    resp, err = fetch_with_retry(portal_url)
    if not resp:
        return [], err
    blocks = re.findall(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', resp.text, re.I | re.S)
    out = []
    comp_slug = re.sub(r"[^a-z0-9]", "", company.lower())[:16]
    for blk in blocks:
        try:
            data = json.loads(html.unescape(blk.strip()))
        except Exception:
            continue
        items = data if isinstance(data, list) else (data.get("@graph") if isinstance(data, dict) and isinstance(data.get("@graph"), list) else [data])
        for it in items:
            if not isinstance(it, dict) or it.get("@type") != "JobPosting":
                continue
            title = str(it.get("title") or "").strip()
            url = str(it.get("url") or portal_url).strip()
            if not title:
                continue
            jid_raw = str((it.get("identifier") or {}).get("value") if isinstance(it.get("identifier"), dict) else (it.get("identifier") or re.sub(r"[^a-z0-9]", "", url.lower())[-20:]))
            loc_obj = it.get("jobLocation")
            if isinstance(loc_obj, list) and loc_obj:
                loc_obj = loc_obj[0]
            addr = (loc_obj.get("address") or {}) if isinstance(loc_obj, dict) else {}
            loc = ", ".join(str(x).strip() for x in (addr.get("addressLocality"), addr.get("addressRegion"), addr.get("addressCountry")) if x)
            out.append(
                _normalize_post(
                    job_id=f"{ats_name}_{comp_slug}_{jid_raw}"[:80],
                    source_job_id=jid_raw,
                    company=company,
                    title=title,
                    url=url,
                    description=str(it.get("description") or ""),
                    location=loc,
                    employment_type=str(it.get("employmentType") or ""),
                    published_at=parse_iso_date(it.get("datePosted")),
                    explicit_remote=("TELECOMMUTE" in str(it.get("jobLocationType") or "").upper()),
                )
            )
    return out, ""


_ADAPTER_DISPATCH = {
    "workable": lambda cfg: fetch_workable_board(cfg["slug"], cfg["company"]),
    "recruitee": lambda cfg: fetch_recruitee_board(cfg["slug"], cfg["company"]),
    "personio": lambda cfg: fetch_personio_xml(cfg["slug"], cfg["company"]),
    "breezy": lambda cfg: fetch_breezy_board(cfg["slug"], cfg["company"]),
    "pinpoint": lambda cfg: fetch_pinpoint_board(cfg["slug"], cfg["company"]),
    "bamboohr": lambda cfg: fetch_bamboohr_board(cfg["slug"], cfg["company"]),
    "teamtailor": lambda cfg: fetch_teamtailor_board(cfg["url"], cfg["company"]),
    "jobvite": lambda cfg: fetch_jobvite_board(cfg["slug"], cfg["company"]),
    "sap_successfactors": lambda cfg: fetch_sap_successfactors(cfg["url"], cfg["company"]),
    "icims": lambda cfg: fetch_icims_portal(cfg["url"], cfg["company"]),
    "jsonld_portals": lambda cfg: fetch_jsonld_career_portal(cfg["url"], cfg["company"], cfg.get("ats", "career_portal")),
}


def discover_additional_ats_sources(con, registry_dict: dict, insert_fn) -> int:
    """Execute all configured modular Section-B ATS connectors cleanly and record health into source_registry."""
    total_new = 0
    for key, runner in _ADAPTER_DISPATCH.items():
        entries = registry_dict.get(key) or []
        for cfg in entries:
            company = cfg.get("company") or cfg.get("slug") or "Unknown"
            board_id = cfg.get("slug") or cfg.get("url") or company.lower()
            ats_name = cfg.get("ats") or key
            feed_url = cfg.get("url") or board_id
            posts, err = runner(cfg)
            comp_new = 0
            for p in posts:
                ins = insert_fn(
                    con,
                    p["job_id"],
                    p["company"],
                    p["title"],
                    p["url"],
                    p["description"],
                    location=p["location"],
                    is_remote=p["is_remote"],
                    published_at=p["published_at"],
                    source_job_id=p["source_job_id"],
                    employment_type=p["employment_type"],
                )
                comp_new += ins
            ok = not err
            upsert_source_registry(
                con,
                source_id=f"{ats_name}:{board_id}",
                company_id=re.sub(r"[^a-z0-9]+", " ", company.lower()).strip(),
                company_name=company,
                official_domain=cfg.get("domain", ""),
                careers_url=cfg.get("careers_url") or feed_url,
                ats_platform=ats_name,
                ats_board_id=str(board_id),
                source_type="private_mnc",
                api_or_feed_url=str(feed_url),
                integration_status="ACTIVE_API" if (ok and posts) else ("BROKEN" if err else "CONFIGURED_EMPTY"),
                scan_ok=ok,
                last_error=err,
                jobs_discovered=len(posts),
                verification_status="VERIFIED" if ok else "BROKEN",
            )
            total_new += comp_new
    return total_new
