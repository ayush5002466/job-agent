import re
from db import get_db, update_status
from job_utils import (
    clean_description,
    extract_job_age_days,
    is_big_mnc,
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
    r"requires?\s+(?:a\s+)?ph\.?d)",
    re.IGNORECASE,
)
STACK_KEYWORDS = (
    "java",
    "python",
    "spring",
    "sql",
    "postgres",
    "sqlite",
    "docker",
    "rest",
    "api",
    "backend",
    "microservice",
    "kubernetes",
    "ci/cd",
    "git",
    "llm",
    "playwright",
    "node",
    "typescript",
    "fastapi",
    "django",
    "flask",
    "aws",
    "gcp",
    "linux",
    "redis",
    "graphql",
    "golang",
    "devops",
    "cloud",
    "automation",
    "testing",
    "junit",
    "database",
    "nosql",
    "mongodb",
    "kafka",
    "distributed",
    "monitoring",
    "observability",
    "security",
    "scripting",
    "maven",
    "spring boot",
    "rag",
    "selenium",
)


def _score_job_rules(title: str, description: str, company: str = "", created_at: str | None = None) -> tuple[str, int, str]:
    """Score a job deterministically in 0ms with 24h freshness and Big MNC edge."""
    desc_lower = description.lower()
    combined_lower = f"{title} {description}".lower()

    if DISQUALIFIER_RE.search(desc_lower):
        return "REJECTED", 20, "Requires US/UK/EU work authorization, clearance, or PhD."

    if is_job_expired(description, fallback_ts=created_at, max_age_days=21):
        return "REJECTED", 10, "Expired (>3 weeks old) or closed position."

    age_days = extract_job_age_days(description, fallback_ts=created_at)
    fresh_bonus = 7 if (age_days is not None and age_days <= 1) else (3 if (age_days is not None and age_days <= 3) else 0)
    mnc_bonus = 4 if is_big_mnc(company) else 0
    tags = []
    if age_days is not None and age_days <= 1:
        tags.append("[FIRST-24H]")
    elif age_days is not None and age_days <= 3:
        tags.append("[FRESH <=3d]")
    if mnc_bonus:
        tags.append("[MNC]")
    tag_prefix = f"{' '.join(tags)} " if tags else ""

    if is_early_career(title):
        score_val = min(96, 85 + fresh_bonus + mnc_bonus)
        return "SCORED", score_val, f"{tag_prefix}Early-career software/backend role matching candidate profile."

    if EXPERIENCE_REQ_RE.search(desc_lower):
        return "REJECTED", 25, "Requires 3+ years of full-time experience."

    hits = [kw for kw in STACK_KEYWORDS if kw in combined_lower]
    if len(hits) >= 2:
        matched = ", ".join(hits[:5])
        score_val = min(92, 55 + len(hits) * 3 + fresh_bonus + mnc_bonus)
        return "SCORED", score_val, f"{tag_prefix}Backend/software match on skills: {matched}."

    return "REJECTED", 29, "Low overlap with candidate's Java/Python/Spring Boot backend stack."


def score_pending():
    con = get_db()
    jobs = con.execute(
        """SELECT * FROM applications
           WHERE status IN ('DISCOVERED', 'ERROR')
           ORDER BY
               CASE WHEN status = 'DISCOVERED' THEN 0 ELSE 1 END,
               CASE
                   WHEN url LIKE '%jobs.ashbyhq.com%' THEN 0
                   WHEN url LIKE '%greenhouse.io%' THEN 1
                   ELSE 2
               END,
               CASE
                   WHEN lower(title) LIKE '%intern%'
                     OR lower(title) LIKE '%new grad%'
                     OR lower(title) LIKE '%junior%'
                     OR lower(title) LIKE '%graduate%'
                   THEN 0 ELSE 1
               END,
               id ASC
           LIMIT 300"""
    ).fetchall()
    print(f"Found {len(jobs)} jobs to score.")

    for j in jobs:
        title = j["title"] or ""
        company = j["company"] or ""
        if not is_relevant_title(title):
            update_status(
                con,
                j["job_id"],
                "REJECTED",
                score=10,
                rationale="Filtered out by title eligibility rules.",
            )
            continue

        raw_desc = j["description"] or ""
        loc_hint = ""
        if raw_desc.startswith("[Location: ") and "]" in raw_desc:
            loc_hint = raw_desc[len("[Location: "):raw_desc.index("]")]
        if loc_hint and not is_eligible_location(loc_hint, title=title):
            update_status(
                con,
                j["job_id"],
                "REJECTED",
                score=10,
                rationale=f"Filtered out by location eligibility ({loc_hint}).",
            )
            continue

        desc = clean_description(raw_desc)
        new_status, score_val, rationale = _score_job_rules(title, desc, company=company, created_at=j["created_at"])
        update_status(con, j["job_id"], new_status, score=score_val, rationale=rationale)
        print(f" -> {company} — {title}: {score_val} ({new_status})")


if __name__ == "__main__":
    score_pending()
