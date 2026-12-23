"""Deduplicated catalog of enterprise, modern tech, and recruiting ATS platforms and their real integration capabilities."""
from __future__ import annotations

# Canonical deduplicated platform catalog across Tier 1, Tier 2, and Tier 3.
# Overlapping names across tiers (Workable, Recruitee, Teamtailor, Pinpoint) are merged once here.
ATS_PLATFORM_CATALOG: tuple[dict, ...] = (
    # Tier 1 — Major enterprise ATS
    {"id": "workday", "name": "Workday Recruiting", "tier": "Tier 1", "mode": "VERIFIED_PUBLIC_API", "public_api": True, "notes": "Tenant-specific CXS JSON POST API when public career tenant exists"},
    {"id": "oracle_hcm", "name": "Oracle Recruiting Cloud", "tier": "Tier 1", "mode": "VERIFIED_PUBLIC_API", "public_api": True, "notes": "Oracle Cloud HCM REST recruitingCEJobRequisitions public endpoint"},
    {"id": "oracle_taleo", "name": "Oracle Taleo", "tier": "Tier 1", "mode": "JSONLD_OR_HTML_PORTAL", "public_api": False, "notes": "Legacy Taleo career sections expose HTML/JSON-LD per customer tenant"},
    {"id": "sap_successfactors", "name": "SAP SuccessFactors Recruiting / Career Site Builder", "tier": "Tier 1", "mode": "PUBLIC_HTML_OR_JSONLD", "public_api": False, "notes": "Public Career Site Builder / RMK HTML search pages"},
    {"id": "smartrecruiters", "name": "SmartRecruiters", "tier": "Tier 1", "mode": "VERIFIED_PUBLIC_API", "public_api": True, "notes": "Documented v1 public postings REST API"},
    {"id": "icims", "name": "iCIMS", "tier": "Tier 1", "mode": "PUBLIC_HTML_OR_JSONLD", "public_api": False, "notes": "Public /jobs/search portals with JSON-LD / XML sitemaps"},
    {"id": "phenom", "name": "Phenom", "tier": "Tier 1", "mode": "JSONLD_OR_HTML_PORTAL", "public_api": False, "notes": "Tenant JS/SSR career portals; requires browser or tenant verification"},
    {"id": "eightfold", "name": "Eightfold AI", "tier": "Tier 1", "mode": "VERIFIED_PUBLIC_API", "public_api": True, "notes": "PCSX /api/pcsx/search JSON API on enabled enterprise portals"},
    {"id": "avature", "name": "Avature", "tier": "Tier 1", "mode": "JSONLD_OR_HTML_PORTAL", "public_api": False, "notes": "Customer-hosted portals (e.g., Deloitte/Siemens Healthineers)"},
    {"id": "pageup", "name": "PageUp", "tier": "Tier 1", "mode": "JSONLD_OR_HTML_PORTAL", "public_api": False, "notes": "Tenant career microsites"},
    {"id": "cornerstone", "name": "Cornerstone Recruiting", "tier": "Tier 1", "mode": "AUTH_OR_NO_GLOBAL_PUBLIC_API", "public_api": False, "notes": "No standard unauthenticated cross-tenant job feed"},
    {"id": "ukg_pro", "name": "UKG Pro Recruiting", "tier": "Tier 1", "mode": "JSONLD_OR_HTML_PORTAL", "public_api": False, "notes": "recruiting.ultipro.com public portals with embedded JSON/microdata"},
    {"id": "dayforce", "name": "Dayforce Recruiting", "tier": "Tier 1", "mode": "JSONLD_OR_HTML_PORTAL", "public_api": False, "notes": "dayforcehcm.com public job boards"},
    {"id": "adp", "name": "ADP Recruiting Management", "tier": "Tier 1", "mode": "JSONLD_OR_HTML_PORTAL", "public_api": False, "notes": "recruiting.adp.com public portals"},
    {"id": "peoplefluent", "name": "PeopleFluent", "tier": "Tier 1", "mode": "AUTH_OR_NO_GLOBAL_PUBLIC_API", "public_api": False, "notes": "No uniform unauthenticated API"},
    {"id": "jobvite", "name": "Jobvite", "tier": "Tier 1", "mode": "VERIFIED_PUBLIC_FEED", "public_api": True, "notes": "Public XML/HTML boards on jobs.jobvite.com/<company>"},
    {"id": "cegid", "name": "Cegid Talent Acquisition", "tier": "Tier 1", "mode": "JSONLD_OR_HTML_PORTAL", "public_api": False, "notes": "Tenant career sites"},
    {"id": "talentlink", "name": "Lumesse / TalentLink", "tier": "Tier 1", "mode": "AUTH_OR_NO_GLOBAL_PUBLIC_API", "public_api": False, "notes": "API keys required per customer"},
    {"id": "brassring", "name": "Kenexa BrassRing", "tier": "Tier 1", "mode": "AUTH_OR_NO_GLOBAL_PUBLIC_API", "public_api": False, "notes": "Customer session/token gated portals"},

    # Tier 2 — Modern technology-company ATS (deduplicated)
    {"id": "greenhouse", "name": "Greenhouse", "tier": "Tier 2", "mode": "VERIFIED_PUBLIC_API", "public_api": True, "notes": "Documented boards-api.greenhouse.io public JSON API"},
    {"id": "lever", "name": "Lever", "tier": "Tier 2", "mode": "VERIFIED_PUBLIC_API", "public_api": True, "notes": "Documented api.lever.co/v0/postings public JSON API"},
    {"id": "ashby", "name": "Ashby", "tier": "Tier 2", "mode": "VERIFIED_PUBLIC_API", "public_api": True, "notes": "Documented api.ashbyhq.com/posting-api public JSON API"},
    {"id": "workable", "name": "Workable", "tier": "Tier 2", "mode": "VERIFIED_PUBLIC_API", "public_api": True, "notes": "Public widget accounts API apply.workable.com/api/v1/widget/accounts/<slug>"},
    {"id": "recruitee", "name": "Recruitee", "tier": "Tier 2", "mode": "VERIFIED_PUBLIC_API", "public_api": True, "notes": "Public <slug>.recruitee.com/api/offers/ JSON API"},
    {"id": "personio", "name": "Personio", "tier": "Tier 2", "mode": "VERIFIED_PUBLIC_FEED", "public_api": True, "notes": "Public <slug>.jobs.personio.com/xml XML career feed"},
    {"id": "teamtailor", "name": "Teamtailor", "tier": "Tier 2", "mode": "VERIFIED_PUBLIC_FEED", "public_api": True, "notes": "Public /jobs RSS & Schema.org JobPosting pages"},
    {"id": "pinpoint", "name": "Pinpoint", "tier": "Tier 2", "mode": "VERIFIED_PUBLIC_API", "public_api": True, "notes": "Public <slug>.pinpointhq.com/postings.json feed"},
    {"id": "breezy", "name": "Breezy HR", "tier": "Tier 2", "mode": "VERIFIED_PUBLIC_API", "public_api": True, "notes": "Public <slug>.breezy.hr/json feed"},
    {"id": "jazzhr", "name": "JazzHR", "tier": "Tier 2", "mode": "JSONLD_OR_HTML_PORTAL", "public_api": False, "notes": "Hosted applytojob.com microsites"},
    {"id": "bamboohr", "name": "BambooHR", "tier": "Tier 2", "mode": "VERIFIED_PUBLIC_API", "public_api": True, "notes": "Public <slug>.bamboohr.com/careers/list JSON feed"},
    {"id": "rippling", "name": "Rippling ATS", "tier": "Tier 2", "mode": "JSONLD_OR_HTML_PORTAL", "public_api": False, "notes": "Public ats.rippling.com Next.js/JSON-LD career pages"},
    {"id": "gem", "name": "Gem", "tier": "Tier 2", "mode": "AUTH_OR_NO_GLOBAL_PUBLIC_API", "public_api": False, "notes": "Public boards selectively enabled"},
    {"id": "homerun", "name": "Homerun", "tier": "Tier 2", "mode": "JSONLD_OR_HTML_PORTAL", "public_api": False, "notes": "Public microsite HTML"},
    {"id": "freshteam", "name": "Freshteam", "tier": "Tier 2", "mode": "JSONLD_OR_HTML_PORTAL", "public_api": False, "notes": "Customer microsites (Freshworks migrated to SmartRecruiters)"},
    {"id": "manatal", "name": "Manatal", "tier": "Tier 2", "mode": "JSONLD_OR_HTML_PORTAL", "public_api": False, "notes": "Hosted career-page HTML"},
    {"id": "comeet", "name": "Comeet", "tier": "Tier 2", "mode": "JSONLD_OR_HTML_PORTAL", "public_api": False, "notes": "Tokenized widget per employer"},
    {"id": "jobscore", "name": "JobScore", "tier": "Tier 2", "mode": "JSONLD_OR_HTML_PORTAL", "public_api": False, "notes": "Hosted career feeds"},
    {"id": "applicantpro", "name": "ApplicantPro", "tier": "Tier 2", "mode": "JSONLD_OR_HTML_PORTAL", "public_api": False, "notes": "Customer job portals"},
    {"id": "clearcompany", "name": "ClearCompany", "tier": "Tier 2", "mode": "JSONLD_OR_HTML_PORTAL", "public_api": False, "notes": "Embedded career site HTML"},

    # Tier 3 — Additional recruiting & staffing systems (deduplicated)
    {"id": "bullhorn", "name": "Bullhorn", "tier": "Tier 3", "mode": "AUTH_OR_NO_GLOBAL_PUBLIC_API", "public_api": False, "notes": "Swimlane-specific Career Portal JSON per agency"},
    {"id": "jobadder", "name": "JobAdder", "tier": "Tier 3", "mode": "AUTH_OR_NO_GLOBAL_PUBLIC_API", "public_api": False, "notes": "OAuth API; no unauthenticated public board endpoint"},
    {"id": "zoho_recruit", "name": "Zoho Recruit", "tier": "Tier 3", "mode": "JSONLD_OR_HTML_PORTAL", "public_api": False, "notes": "Hosted embed HTML career sites"},
    {"id": "recruit_crm", "name": "Recruit CRM", "tier": "Tier 3", "mode": "AUTH_OR_NO_GLOBAL_PUBLIC_API", "public_api": False, "notes": "API token required"},
    {"id": "ceipal", "name": "CEIPAL", "tier": "Tier 3", "mode": "JSONLD_OR_HTML_PORTAL", "public_api": False, "notes": "Hosted career iframe"},
    {"id": "jobdiva", "name": "JobDiva", "tier": "Tier 3", "mode": "AUTH_OR_NO_GLOBAL_PUBLIC_API", "public_api": False, "notes": "Partner API credentials required"},
    {"id": "aviente", "name": "Avionté", "tier": "Tier 3", "mode": "AUTH_OR_NO_GLOBAL_PUBLIC_API", "public_api": False, "notes": "Partner/board credentials required"},
    {"id": "ismartrecruit", "name": "iSmartRecruit", "tier": "Tier 3", "mode": "AUTH_OR_NO_GLOBAL_PUBLIC_API", "public_api": False, "notes": "Customer widget only"},
    {"id": "fountain", "name": "Fountain", "tier": "Tier 3", "mode": "AUTH_OR_NO_GLOBAL_PUBLIC_API", "public_api": False, "notes": "API key required"},
    {"id": "paradox", "name": "Paradox", "tier": "Tier 3", "mode": "JSONLD_OR_HTML_PORTAL", "public_api": False, "notes": "Conversational widget on careers pages"},
    {"id": "hireology", "name": "Hireology", "tier": "Tier 3", "mode": "JSONLD_OR_HTML_PORTAL", "public_api": False, "notes": "Public HTML job pages"},
    {"id": "jobtarget", "name": "JobTarget", "tier": "Tier 3", "mode": "AUTH_OR_NO_GLOBAL_PUBLIC_API", "public_api": False, "notes": "Publisher/ATS distribution network"},
    {"id": "applicantstack", "name": "ApplicantStack", "tier": "Tier 3", "mode": "JSONLD_OR_HTML_PORTAL", "public_api": False, "notes": "Public board HTML"},
    {"id": "jobsoid", "name": "Jobsoid", "tier": "Tier 3", "mode": "JSONLD_OR_HTML_PORTAL", "public_api": False, "notes": "Hosted HTML job portal"},
    {"id": "recruiterflow", "name": "Recruiterflow", "tier": "Tier 3", "mode": "AUTH_OR_NO_GLOBAL_PUBLIC_API", "public_api": False, "notes": "Customer portal HTML"},
    {"id": "talentreef", "name": "TalentReef", "tier": "Tier 3", "mode": "JSONLD_OR_HTML_PORTAL", "public_api": False, "notes": "Hourly/enterprise career microsites"},
)


def summarize_ats_capabilities() -> dict[str, int]:
    """Return honest counts of verified public API connectors vs portal/JSON-LD vs auth-gated ATS platforms."""
    counts = {"total_unique": len(ATS_PLATFORM_CATALOG), "verified_public_api_or_feed": 0, "jsonld_or_html_portal": 0, "auth_gated_no_public_api": 0}
    for item in ATS_PLATFORM_CATALOG:
        m = item["mode"]
        if m in ("VERIFIED_PUBLIC_API", "VERIFIED_PUBLIC_FEED"):
            counts["verified_public_api_or_feed"] += 1
        elif "JSONLD" in m or "HTML" in m:
            counts["jsonld_or_html_portal"] += 1
        else:
            counts["auth_gated_no_public_api"] += 1
    return counts
