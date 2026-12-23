"""Dynamic ATS signature detection, source_registry synchronization, and honest coverage telemetry."""
from __future__ import annotations

import json
from pathlib import Path
import re

import mnc_master
from sources.ats_catalog import summarize_ats_capabilities
from sources.base import fetch_with_retry, upsert_source_registry

ATS_SIGNATURES: tuple[tuple[str, re.Pattern], ...] = (
    ("greenhouse", re.compile(r"boards(?:-api)?\.greenhouse\.io/([\w-]+)", re.I)),
    ("lever", re.compile(r"jobs\.lever\.co/([\w-]+)", re.I)),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([\w-]+)", re.I)),
    ("smartrecruiters", re.compile(r"jobs\.smartrecruiters\.com/([\w-]+)", re.I)),
    ("workday", re.compile(r"([\w-]+\.wd\d+\.myworkdayjobs\.com)", re.I)),
    ("oracle_hcm", re.compile(r"([\w.-]+\.oraclecloud\.com)", re.I)),
    ("eightfold", re.compile(r"([\w-]+\.eightfold\.ai)", re.I)),
    ("workable", re.compile(r"apply\.workable\.com/([\w-]+)", re.I)),
    ("recruitee", re.compile(r"([\w-]+)\.recruitee\.com", re.I)),
    ("personio", re.compile(r"([\w-]+)\.jobs\.personio\.(?:de|com)", re.I)),
    ("teamtailor", re.compile(r"([\w-]+)\.teamtailor\.com", re.I)),
    ("pinpoint", re.compile(r"([\w-]+)\.pinpointhq\.com", re.I)),
    ("breezy", re.compile(r"([\w-]+)\.breezy\.hr", re.I)),
    ("bamboohr", re.compile(r"([\w-]+)\.bamboohr\.com", re.I)),
    ("jobvite", re.compile(r"jobs\.jobvite\.com/([\w-]+)", re.I)),
    ("icims", re.compile(r"([\w.-]+\.icims\.com)", re.I)),
    ("rippling", re.compile(r"ats\.rippling\.com/([\w-]+)", re.I)),
    ("sap_successfactors", re.compile(r"(career\d*\.successfactors\.com|jobs\.sap\.com)", re.I)),
    ("ukg_pro", re.compile(r"(recruiting\d*\.ultipro\.com)", re.I)),
    ("dayforce", re.compile(r"(dayforcehcm\.com)", re.I)),
    ("adp", re.compile(r"(recruiting\.adp\.com)", re.I)),
)


def detect_ats_from_response(final_url: str, html_text: str) -> tuple[str, str]:
    """Identify underlying ATS platform & tenant/board identifier from URL and career HTML."""
    hay = f"{final_url or ''} {(html_text or '')[:80000]}"
    for ats_name, pat in ATS_SIGNATURES:
        m = pat.search(hay)
        if m:
            return ats_name, m.group(1)
    if '"JobPosting"' in hay:
        return "jsonld_portal", ""
    return "career_portal", ""


def probe_company_careers_portal(careers_url: str, company: str = "") -> dict:
    """Safely probe an official careers URL (no auth bypass) to detect ATS signature & availability."""
    resp, err = fetch_with_retry(careers_url, max_retries=2, timeout=8)
    if not resp:
        return {"ok": False, "ats": "unknown", "board_id": "", "final_url": careers_url, "error": err}
    ats_name, board_id = detect_ats_from_response(resp.url, resp.text)
    return {
        "ok": True,
        "ats": ats_name,
        "board_id": board_id,
        "final_url": resp.url,
        "error": "",
    }


def sync_source_registry(con, registry_path: Path = Path("companies_registry.json")) -> dict[str, int]:
    """Reconcile private MNC master catalog, verified ATS boards, integration health & active vacancies into source_registry."""
    mnc_master.sync_mnc_master_table(con, registry_path=registry_path)

    reg = {}
    try:
        if registry_path.exists():
            reg = json.loads(registry_path.read_text(encoding="utf-8"))
    except Exception:
        reg = {}

    health_by_comp: dict[str, dict] = {}
    for hr in con.execute("SELECT * FROM integration_health").fetchall():
        ck = mnc_master.classify_company(hr["company"] or "")["company_key"]
        health_by_comp[ck] = dict(hr)

    eligible_by_comp: dict[str, int] = {}
    for ar in con.execute(
        """SELECT company, COUNT(*) AS cnt FROM applications
           WHERE status IN ('APPLY_ON_SITE', 'AWAITING_APPROVAL', 'DRAFTED', 'NEEDS_MANUAL_CAPTCHA', 'SUBMITTED')
             AND COALESCE(score, 0) >= 60
           GROUP BY company"""
    ).fetchall():
        ck = mnc_master.classify_company(ar["company"] or "")["company_key"]
        eligible_by_comp[ck] = eligible_by_comp.get(ck, 0) + int(ar["cnt"] or 0)

    # 1. All official MNC / Indian Master Companies
    for item in mnc_master.MNC_MASTER_CATALOG:
        ck = item["company_key"]
        h = health_by_comp.get(ck)
        if h:
            status = "ACTIVE_API" if (h["status"] == "OK" and (h["live_openings"] or 0) > 0) else ("BROKEN" if h["status"] == "ERROR" else "CONFIGURED_EMPTY")
            vstatus = "VERIFIED" if h["status"] == "OK" else "BROKEN"
            upsert_source_registry(
                con,
                source_id=h["integration_key"],
                company_id=ck,
                company_name=item["company_name"],
                official_domain=item["domain"],
                careers_url=item["career_portal_url"],
                ats_platform=h["adapter"],
                ats_board_id=h["integration_key"].split(":", 1)[-1],
                source_type="private_mnc" if item["is_mnc"] else "indian_tech",
                country_coverage="India / Global" if item["is_mnc"] else "India",
                api_or_feed_url=item["career_portal_url"],
                integration_status=status,
                scan_ok=(h["status"] == "OK"),
                last_error=h["last_error"] or "",
                jobs_discovered=int(h["live_openings"] or 0),
                verification_status=vstatus,
            )
        else:
            upsert_source_registry(
                con,
                source_id=f"portal:{ck}",
                company_id=ck,
                company_name=item["company_name"],
                official_domain=item["domain"],
                careers_url=item["career_portal_url"],
                ats_platform="career_portal",
                ats_board_id="",
                source_type="private_mnc" if item["is_mnc"] else "indian_tech",
                country_coverage="India / Global" if item["is_mnc"] else "India",
                api_or_feed_url=item["career_portal_url"],
                integration_status="PORTAL_MAPPED",
                verification_status="PORTAL_MAPPED",
            )

    # 2. Additional verified high-growth boards from integration_health not in MNC_MASTER_CATALOG
    master_keys = {it["company_key"] for it in mnc_master.MNC_MASTER_CATALOG}
    for hr in con.execute("SELECT * FROM integration_health").fetchall():
        ck = mnc_master.classify_company(hr["company"] or "")["company_key"]
        if ck in master_keys:
            continue
        status = "ACTIVE_API" if (hr["status"] == "OK" and (hr["live_openings"] or 0) > 0) else ("BROKEN" if hr["status"] == "ERROR" else "CONFIGURED_EMPTY")
        upsert_source_registry(
            con,
            source_id=hr["integration_key"],
            company_id=ck,
            company_name=hr["company"],
            ats_platform=hr["adapter"],
            ats_board_id=hr["integration_key"].split(":", 1)[-1],
            source_type="startup_ats",
            integration_status=status,
            scan_ok=(hr["status"] == "OK"),
            last_error=hr["last_error"] or "",
            jobs_discovered=int(hr["live_openings"] or 0),
            verification_status="VERIFIED" if hr["status"] == "OK" else "BROKEN",
        )

    con.commit()
    return get_source_coverage_metrics(con)


def get_source_coverage_metrics(con) -> dict[str, int]:
    """Return honest coverage counts across registered, verified portals, working integrations, scanned & eligible."""
    rows = con.execute("SELECT * FROM source_registry").fetchall() if con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='source_registry'"
    ).fetchone() else []
    registered = len(rows)
    verified_portals = sum(1 for r in rows if r["careers_url"])
    working_integrations = sum(1 for r in rows if r["integration_status"] in ("ACTIVE_API", "VERIFIED"))
    scanned_ok = sum(1 for r in rows if r["verification_status"] == "VERIFIED")
    with_active = sum(1 for r in rows if (r["jobs_discovered"] or 0) > 0)

    elig_companies = {
        mnc_master.classify_company(r["company"] or "")["company_key"]
        for r in con.execute(
            """SELECT DISTINCT company FROM applications
               WHERE status IN ('APPLY_ON_SITE', 'AWAITING_APPROVAL', 'DRAFTED', 'NEEDS_MANUAL_CAPTCHA', 'SUBMITTED')
                 AND COALESCE(score, 0) >= 60"""
        ).fetchall()
        if r["company"]
    }
    caps = summarize_ats_capabilities()
    return {
        "companies_registered": registered,
        "verified_career_portals": verified_portals,
        "working_integrations": working_integrations,
        "scanned_successfully": scanned_ok,
        "with_active_vacancies": with_active,
        "with_eligible_vacancies": len(elig_companies),
        "ats_public_connectors": caps["verified_public_api_or_feed"],
        "ats_jsonld_portals": caps["jsonld_or_html_portal"],
        "ats_auth_gated": caps["auth_gated_no_public_api"],
    }
