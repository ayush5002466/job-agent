"""Dedicated PSU, Government Technical Graduate, Apprenticeship & Global Public-Sector discovery."""
from __future__ import annotations

import html
import os
import re

from sources.base import fetch_with_retry, parse_iso_date, upsert_source_registry

# Keep PSU and government entities strictly separate from private-sector MNCs.
PSU_AND_GOVT_SOURCES: tuple[dict, ...] = (
    # Indian Government, Space, Defense, Research & Electronics PSUs
    {"id": "govt:upsc", "name": "UPSC", "cat": "PSU & Government (India)", "url": "https://upsc.gov.in/recruitment", "domain": "upsc.gov.in"},
    {"id": "govt:ssc", "name": "SSC", "cat": "PSU & Government (India)", "url": "https://ssc.gov.in/", "domain": "ssc.gov.in"},
    {"id": "psu:isro", "name": "ISRO", "cat": "PSU & Government (India)", "url": "https://www.isro.gov.in/Careers.html", "domain": "isro.gov.in"},
    {"id": "psu:drdo", "name": "DRDO", "cat": "PSU & Government (India)", "url": "https://www.drdo.gov.in/drdo/careers", "domain": "drdo.gov.in"},
    {"id": "psu:barc", "name": "BARC", "cat": "PSU & Government (India)", "url": "https://recruit.barc.gov.in/", "domain": "barc.gov.in"},
    {"id": "govt:nic", "name": "NIC", "cat": "PSU & Government (India)", "url": "https://www.nic.in/recruitment/", "domain": "nic.in"},
    {"id": "psu:cdac", "name": "CDAC", "cat": "PSU & Government (India)", "url": "https://www.cdac.in/index.aspx?id=ca_current_job_opportunities", "domain": "cdac.in"},
    {"id": "psu:bel", "name": "BEL", "cat": "PSU & Government (India)", "url": "https://bel-india.in/careers/", "domain": "bel-india.in"},
    {"id": "psu:bhel", "name": "BHEL", "cat": "PSU & Government (India)", "url": "https://careers.bhel.in/", "domain": "bhel.in"},
    {"id": "psu:ecil", "name": "ECIL", "cat": "PSU & Government (India)", "url": "https://www.ecil.co.in/jobs.html", "domain": "ecil.co.in"},
    {"id": "psu:ntpc", "name": "NTPC", "cat": "PSU & Government (India)", "url": "https://careers.ntpc.co.in/", "domain": "ntpc.co.in"},
    {"id": "psu:powergrid", "name": "Power Grid", "cat": "PSU & Government (India)", "url": "https://www.powergrid.in/en/job-opportunities-0", "domain": "powergrid.in"},
    {"id": "psu:iocl", "name": "IOCL", "cat": "PSU & Government (India)", "url": "https://iocl.com/latest-job-opening", "domain": "iocl.com"},
    {"id": "psu:ongc", "name": "ONGC", "cat": "PSU & Government (India)", "url": "https://ongcindia.com/web/eng/career", "domain": "ongcindia.com"},
    {"id": "psu:gail", "name": "GAIL", "cat": "PSU & Government (India)", "url": "https://gailonline.com/CRApplyingGail.html", "domain": "gailonline.com"},
    {"id": "psu:npcil", "name": "NPCIL", "cat": "PSU & Government (India)", "url": "https://www.npcilcareers.co.in/", "domain": "npcilcareers.co.in"},
    # Indian Government Apprenticeships & Official Employment Portals
    {"id": "appr:nats", "name": "NATS (National Apprenticeship Training Scheme)", "cat": "Government Apprenticeship (India)", "url": "https://nats.education.gov.in/", "domain": "nats.education.gov.in"},
    {"id": "appr:naps", "name": "NAPS / Apprenticeship India", "cat": "Government Apprenticeship (India)", "url": "https://www.apprenticeshipindia.gov.in/", "domain": "apprenticeshipindia.gov.in"},
    {"id": "govt:ncs", "name": "National Career Service (NCS)", "cat": "Government Portal (India)", "url": "https://www.ncs.gov.in/", "domain": "ncs.gov.in"},
    {"id": "govt:aicte", "name": "AICTE Internship Portal", "cat": "Government Apprenticeship (India)", "url": "https://internship.aicte-india.org/", "domain": "internship.aicte-india.org"},
    # International Public-Sector Portals
    {"id": "intl:usajobs", "name": "USAJOBS", "cat": "International Public Sector", "url": "https://www.usajobs.gov/", "domain": "usajobs.gov"},
    {"id": "intl:eures", "name": "EURES", "cat": "International Public Sector", "url": "https://eures.europa.eu/", "domain": "eures.europa.eu"},
    {"id": "intl:eu_epso", "name": "EU Institutions Careers (EPSO)", "cat": "International Public Sector", "url": "https://eu-careers.europa.eu/", "domain": "eu-careers.europa.eu"},
    {"id": "intl:uk_cs", "name": "UK Civil Service Jobs", "cat": "International Public Sector", "url": "https://www.civilservicejobs.service.gov.uk/", "domain": "civilservicejobs.service.gov.uk"},
    {"id": "intl:sg_gov", "name": "Singapore Careers@Gov", "cat": "International Public Sector", "url": "https://www.careers.gov.sg/", "domain": "careers.gov.sg"},
    {"id": "intl:au_aps", "name": "Australian Government APS Jobs", "cat": "International Public Sector", "url": "https://www.apsjobs.gov.au/", "domain": "apsjobs.gov.au"},
    {"id": "intl:ca_jb", "name": "Canada Job Bank", "cat": "International Public Sector", "url": "https://www.jobbank.gc.ca/", "domain": "jobbank.gc.ca"},
    {"id": "intl:jp_gov", "name": "Japan Official Employment & Graduate Portals", "cat": "International Public Sector", "url": "https://www.hellowork.mhlw.go.jp/", "domain": "hellowork.mhlw.go.jp"},
)


def register_psu_sources(con) -> int:
    for src in PSU_AND_GOVT_SOURCES:
        upsert_source_registry(
            con,
            source_id=src["id"],
            company_id=src["id"],
            company_name=src["name"],
            official_domain=src["domain"],
            careers_url=src["url"],
            ats_platform="psu_govt_portal",
            ats_board_id=src["id"],
            source_type="psu_govt",
            country_coverage="India" if "India" in src["cat"] else "International",
            api_or_feed_url=src["url"],
            integration_status="PORTAL_MAPPED",
            verification_status="PORTAL_MAPPED",
        )
    return len(PSU_AND_GOVT_SOURCES)


def _upsert_psu_opp(con, job_id: str, org: str, cat: str, title: str, url: str, desc: str = "", pub: str | None = None) -> int:
    cur = con.execute(
        """INSERT OR IGNORE INTO psu_opportunities (
               job_id, organization, category, title, url, description, published_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (job_id, org, cat, title.strip()[:180], url.strip()[:300], desc[:600], pub),
    )
    if cur.rowcount == 0:
        con.execute("UPDATE psu_opportunities SET last_verified_at=CURRENT_TIMESTAMP WHERE job_id=?", (job_id,))
    return cur.rowcount


def discover_psu_and_govt(con) -> int:
    """Scan public PSU/Government technical career announcements safely into dedicated psu_opportunities table."""
    register_psu_sources(con)
    new = 0

    # 1. ISRO public announcements HTML
    resp, err = fetch_with_retry("https://www.isro.gov.in/Careers.html", timeout=10)
    if resp:
        isro_links = re.findall(r'href="([^"]*(?:career|recruit|advt|icrb|job|scientist|engineer)[^"]*)"[^>]*>([^<]{8,160})<', resp.text, re.I)
        hits = 0
        for href, raw_t in isro_links[:20]:
            title = html.unescape(re.sub(r"\s+", " ", raw_t)).strip()
            if not re.search(r"(engineer|scientist|apprentice|intern|fellow|technical|b\.?tech|cs|it)", title, re.I):
                continue
            url = href if href.startswith("http") else f"https://www.isro.gov.in/{href.lstrip('/')}"
            jid = f"psu_isro_{re.sub(r'[^a-z0-9]', '', title.lower())[:28]}"
            new += _upsert_psu_opp(con, jid, "ISRO", "PSU & Government (India)", title, url)
            hits += 1
        upsert_source_registry(
            con,
            source_id="psu:isro",
            company_id="psu:isro",
            company_name="ISRO",
            official_domain="isro.gov.in",
            careers_url="https://www.isro.gov.in/Careers.html",
            ats_platform="official_html_announcement",
            source_type="psu_govt",
            api_or_feed_url="https://www.isro.gov.in/Careers.html",
            integration_status="ACTIVE_API",
            scan_ok=True,
            jobs_discovered=hits,
            verification_status="VERIFIED",
        )
    elif err:
        upsert_source_registry(
            con,
            source_id="psu:isro",
            company_id="psu:isro",
            company_name="ISRO",
            source_type="psu_govt",
            integration_status="BROKEN",
            scan_ok=False,
            last_error=err,
            verification_status="BROKEN",
        )

    # 2. CDAC public current job opportunities HTML
    resp_c, err_c = fetch_with_retry("https://www.cdac.in/index.aspx?id=ca_current_job_opportunities", timeout=10)
    if resp_c:
        cdac_links = re.findall(r'href="([^"]+)"[^>]*>([^<]*(?:engineer|project|developer|intern|software|trainee)[^<]{0,120})<', resp_c.text, re.I)
        hits = 0
        for href, raw_t in cdac_links[:20]:
            title = html.unescape(re.sub(r"\s+", " ", raw_t)).strip()
            url = href if href.startswith("http") else f"https://www.cdac.in/{href.lstrip('/')}"
            jid = f"psu_cdac_{re.sub(r'[^a-z0-9]', '', title.lower())[:28]}"
            new += _upsert_psu_opp(con, jid, "CDAC", "PSU & Government (India)", title, url)
            hits += 1
        upsert_source_registry(
            con,
            source_id="psu:cdac",
            company_id="psu:cdac",
            company_name="CDAC",
            official_domain="cdac.in",
            careers_url="https://www.cdac.in/index.aspx?id=ca_current_job_opportunities",
            ats_platform="official_html_announcement",
            source_type="psu_govt",
            api_or_feed_url="https://www.cdac.in/index.aspx?id=ca_current_job_opportunities",
            integration_status="ACTIVE_API",
            scan_ok=True,
            jobs_discovered=hits,
            verification_status="VERIFIED",
        )
    elif err_c:
        upsert_source_registry(
            con,
            source_id="psu:cdac",
            company_id="psu:cdac",
            company_name="CDAC",
            source_type="psu_govt",
            integration_status="BROKEN",
            scan_ok=False,
            last_error=err_c,
            verification_status="BROKEN",
        )

    # 3. USAJOBS documented official API (ONLY when authorized API key env vars are set)
    usa_key = os.getenv("USAJOBS_API_KEY", "").strip()
    usa_ua = os.getenv("USAJOBS_USER_AGENT", "").strip()
    if usa_key and usa_ua:
        resp_u, err_u = fetch_with_retry(
            "https://data.usajobs.gov/api/Search",
            params={"Keyword": "Software Engineer Intern", "ResultsPerPage": 15},
            headers={"Authorization-Key": usa_key, "User-Agent": usa_ua, "Host": "data.usajobs.gov"},
            timeout=12,
        )
        if resp_u:
            items = ((resp_u.json().get("SearchResult") or {}).get("SearchResultItems")) or []
            for it in items:
                d = it.get("MatchedObjectDescriptor") or {}
                mid = str(it.get("MatchedObjectId") or "")
                title = d.get("PositionTitle") or ""
                url = d.get("PositionURI") or ""
                if mid and title and url:
                    new += _upsert_psu_opp(
                        con,
                        f"intl_usajobs_{mid}",
                        d.get("OrganizationName") or "USAJOBS",
                        "International Public Sector",
                        title,
                        url,
                        pub=parse_iso_date(d.get("PublicationStartDate")),
                    )
            upsert_source_registry(
                con,
                source_id="intl:usajobs",
                company_id="intl:usajobs",
                company_name="USAJOBS",
                source_type="psu_govt",
                integration_status="ACTIVE_API",
                scan_ok=True,
                jobs_discovered=len(items),
                verification_status="VERIFIED",
            )

    con.commit()
    return new
