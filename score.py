import json
import os
import time
import requests
from bs4 import BeautifulSoup
from groq import Groq
from db import get_db, update_status
from job_utils import (
    chat_json_with_fallback,
    clean_description,
    is_early_career,
    is_eligible_location,
    is_relevant_title,
    load_profile,
)

def _get_client():
    return Groq(api_key=os.getenv("GROQ_API_KEY"))


def _fetch_description(job) -> str:
    """Prefer the description already stored in SQLite; fetch the URL only if missing."""
    desc = clean_description(job["description"] or "")
    if len(desc) >= 80:
        return desc
    try:
        r = requests.get(job["url"], headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
        soup = BeautifulSoup(r.text, "html.parser")
        return clean_description(" ".join(soup.stripped_strings))
    except Exception:
        return desc or "No description available."


def score_pending():
    con = get_db()
    profile = load_profile()
    jobs = con.execute(
        """SELECT * FROM applications
           WHERE status IN ('DISCOVERED', 'ERROR')
           ORDER BY
               CASE WHEN status = 'DISCOVERED' THEN 0 ELSE 1 END,
               CASE
                   WHEN url LIKE '%jobs.ashbyhq.com%' THEN 0
                   WHEN url LIKE '%greenhouse.io%' THEN 1
                   WHEN url LIKE '%jobs.lever.co%' THEN 2
                   ELSE 3
               END,
               CASE
                   WHEN lower(title) LIKE '%intern%'
                     OR lower(title) LIKE '%new grad%'
                     OR lower(title) LIKE '%junior%'
                     OR lower(title) LIKE '%graduate%'
                   THEN 0 ELSE 1
               END,
               id ASC
           LIMIT 25"""
    ).fetchall()
    print(f"Found {len(jobs)} jobs to score.")

    for j in jobs:
        title = j["title"] or ""
        company = j["company"] or ""
        try:
            if not is_relevant_title(title):
                update_status(
                    con,
                    j["job_id"],
                    "REJECTED",
                    score=10,
                    rationale="Filtered out by title eligibility rules (senior, non-backend, or non-tech role).",
                )
                print(f" -> Rejected by title filter: {title} @ {company}")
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
                print(f" -> Rejected by location ({loc_hint}): {title} @ {company}")
                continue

            if is_early_career(title):
                print(f"⭐ PRIORITY: {title} @ {company} — auto-scoring 85")
                update_status(
                    con,
                    j["job_id"],
                    "SCORED",
                    score=85,
                    rationale="Early-career software/backend role matching candidate profile.",
                )
                continue

            description = _fetch_description(j)[:1000]
            print(f"Scoring {title} @ {company}...")

            prompt = f"""Score this job 0-100 for fit for this candidate.
CANDIDATE PROFILE: {json.dumps(profile)}
JOB TITLE: {title}
COMPANY: {company}
JOB DESCRIPTION: {description}

STRICT SCORING RULES:
- Candidate is a 3rd-year B.Tech CSE student (graduating 2028) based in India seeking backend/software internships or entry-level Java/Python/Spring Boot roles in India or Remote-Worldwide.
- Score 0-30 (REJECTED) if the description requires 3+ years of full-time experience, senior/staff/principal/lead level, PhD, US Security Clearance, or restricts hiring strictly to US/EU/UK residents only.
- Score 50-85 if it is an internship, new-grad, junior, or entry-level software/backend/Java/Python/API/cloud role open to India or worldwide remote.
- Be realistic and base the 1-sentence rationale strictly on the actual title and description.

Return JSON only: {{"score": int, "rationale": "1 sentence"}}"""

            data = chat_json_with_fallback(_get_client(), prompt)
            score_val = int(data.get("score", 0))
            rationale = str(data.get("rationale", "")).strip()[:400]
            new_status = "SCORED" if score_val >= 40 else "REJECTED"
            update_status(con, j["job_id"], new_status, score=score_val, rationale=rationale)
            print(f" -> Score: {score_val} ({new_status})")

        except Exception as e:
            err_str = str(e)
            print(f" -> Error processing {title}: {err_str}")
            if "429" in err_str or "rate_limit" in err_str.lower():
                print(" -> Groq rate limit reached; pausing scoring until next cycle.")
                break
            update_status(con, j["job_id"], "ERROR", score=0, rationale=f"Error: {err_str[:200]}")

        time.sleep(3)


if __name__ == "__main__":
    score_pending()
