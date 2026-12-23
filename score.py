import re
from db import get_db, update_status
from job_utils import (
    BATCH_2028_RE,
    clean_description,
    extract_job_age_days,
    get_company_classification,
    is_early_career,
    is_eligible_location,
    is_job_expired,
    is_relevant_title,
)

EXPERIENCE_REQ_RE = re.compile(r"\b([3-9]|1\d)\+?\s*(?:years?|yrs)\b", re.IGNORECASE)
DISQUALIFIER_RE = re.compile(
    r"(security\s+clearance|us\s+citizen\s+only|u\.s\.\s+citizen|"
    r"authorized\s+to\s+work\s+in\s+the\s+(?:united\s+states|u\.s\.)|"
    r"must\s+reside\s+in\s+the\s+(?:us|united\s+states|uk|eu)|"
    r"requires?\s+(?:a\s+)?ph\.?d|ph\.?d\s+required)",
    re.IGNORECASE,
)
STACK_KEYWORDS = (
    "java", "python", "spring", "sql", "postgres", "sqlite", "docker", "rest", "api",
    "backend", "microservice", "kubernetes", "ci/cd", "git", "llm", "playwright", "node",
    "typescript", "fastapi", "django", "flask", "aws", "gcp", "linux", "redis", "graphql",
    "golang", "devops", "cloud", "automation", "testing", "junit", "database", "nosql",
    "mongodb", "kafka", "distributed", "monitoring", "observability", "security",
    "scripting", "maven", "spring boot", "rag", "selenium", "machine learning", "ai",
)
TIER_SCORE_BOOST = {"P0": 6, "P1": 4, "P2": 2, "P3": 0, "P4": -2}


def _score_job_rules(
    title: str,
    description: str,
    company: str = "",
    created_at: str | None = None,
    published_at: str | None = None,
    url: str = "",
) -> tuple[str, int, str]:
    """Score candidate eligibility strictly against real profile, P0..P4 company tier, and verified 24h freshness."""
    desc_lower = description.lower()
    combined_lower = f"{title} {description}".lower()
    cls = get_company_classification(company, url=url)
    tier = cls["priority_tier"]
    is_mnc = bool(cls["is_mnc"])

    if DISQUALIFIER_RE.search(desc_lower):
        return "REJECTED", 20, "Requires US/UK/EU work authorization, security clearance, or mandatory PhD."

    if EXPERIENCE_REQ_RE.search(desc_lower):
        return "REJECTED", 22, "Requires 3+ years of full-time professional experience."

    if is_job_expired(description, fallback_ts=published_at or created_at, max_age_days=21):
        return "REJECTED", 10, "Expired (>3 weeks old) or closed position."

    # Use ONLY real publication timestamp/tag when checking First-24h window (never fabricate dates)
    age_days = extract_job_age_days(description, fallback_ts=published_at)
    fresh_bonus = 7 if (age_days is not None and age_days <= 1) else (3 if (age_days is not None and age_days <= 3) else 0)
    tier_bonus = TIER_SCORE_BOOST.get(tier, 0)
    batch_bonus = 3 if BATCH_2028_RE.search(combined_lower) else 0

    tags = [f"[{tier}]"]
    if age_days is not None and age_days <= 1:
        tags.append("[FIRST-24H]")
    elif age_days is not None and age_days <= 3:
        tags.append("[FRESH <=3d]")
    if is_mnc:
        tags.append("[MNC]")
    if batch_bonus:
        tags.append("[2028-BATCH]")
    tag_prefix = " ".join(tags) + " "

    if is_early_career(title):
        score_val = max(45, min(99, 82 + fresh_bonus + tier_bonus + batch_bonus))
        return "SCORED", score_val, f"{tag_prefix}Early-career role matching B.Tech CSE (AI) 2028 profile."

    hits = [kw for kw in STACK_KEYWORDS if kw in combined_lower]
    if len(hits) >= 2:
        matched = ", ".join(hits[:5])
        score_val = max(45, min(94, 54 + len(hits) * 3 + fresh_bonus + tier_bonus + batch_bonus))
        return "SCORED", score_val, f"{tag_prefix}Backend/software match on skills: {matched}."

    return "REJECTED", 29, "Low overlap with candidate's Java/Python/Spring Boot backend stack."


def score_pending():
    con = get_db()
    jobs = con.execute(
        """SELECT * FROM applications
           WHERE status IN ('DISCOVERED', 'ERROR')
           ORDER BY
               CASE WHEN status = 'DISCOVERED' THEN 0 ELSE 1 END,
               CASE company_priority
                   WHEN 'P0' THEN 0
                   WHEN 'P1' THEN 1
                   WHEN 'P2' THEN 2
                   WHEN 'P3' THEN 3
                   ELSE 4
               END,
               CASE
                   WHEN lower(title) LIKE '%intern%'
                     OR lower(title) LIKE '%new grad%'
                     OR lower(title) LIKE '%junior%'
                     OR lower(title) LIKE '%graduate%'
                   THEN 0 ELSE 1
               END,
               id ASC
           LIMIT 350"""
    ).fetchall()
    print(f"Found {len(jobs)} jobs to score.")

    for j in jobs:
        title = j["title"] or ""
        company = j["company"] or ""
        url = j["url"] or ""
        cls = get_company_classification(company, url=url)
        extra_cols = {
            "company_priority": cls["priority_tier"],
            "company_category": cls["category"],
            "is_mnc_employer": cls["is_mnc"],
        }
        if not is_relevant_title(title):
            update_status(
                con,
                j["job_id"],
                "REJECTED",
                score=10,
                rationale="Filtered out by title eligibility rules.",
                **extra_cols,
            )
            continue

        raw_desc = j["description"] or ""
        loc_hint = ""
        if raw_desc.startswith("[Location: ") and "]" in raw_desc:
            loc_hint = raw_desc[len("[Location: "):raw_desc.index("]")]
        desc = clean_description(raw_desc)
        if not is_eligible_location(loc_hint, title=title, is_remote=("remote" in loc_hint.lower() or "remote" in title.lower()), description=desc):
            update_status(
                con,
                j["job_id"],
                "REJECTED",
                score=10,
                rationale=f"Filtered out by India/Remote location eligibility ({loc_hint or 'Remote restricted'}).",
                **extra_cols,
            )
            continue

        pub_ts = j["published_at"] if "published_at" in j.keys() else None
        new_status, score_val, rationale = _score_job_rules(
            title,
            desc,
            company=company,
            created_at=j["created_at"],
            published_at=pub_ts,
            url=url,
        )
        update_status(con, j["job_id"], new_status, score=score_val, rationale=rationale, **extra_cols)
        print(f" -> [{cls['priority_tier']}] {company} — {title}: {score_val} ({new_status})")


if __name__ == "__main__":
    score_pending()
