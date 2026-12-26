from datetime import datetime, timezone
import html
import re
from pathlib import Path
import yaml

try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None

PROFILE_PATH = Path("profile.yaml")

MNC_BRAND_HINTS = (
    "amazon", "oracle", "cisco", "salesforce", "adobe", "atlassian",
    "bosch", "wise", "experian", "western digital", "continental",
    "servicenow", "publicis sapient", "databricks", "okta", "zscaler",
    "stripe", "mongodb", "twilio", "rubrik", "gitlab", "coinbase",
    "airbnb", "toast", "pure storage", "samsara", "anthropic", "waymo",
    "block", "nutanix", "veeva", "paytm", "meesho", "cred", "coupa",
    "openai", "notion", "vercel", "supabase", "linear", "microsoft",
    "google", "nvidia", "sap", "ibm", "intel", "walmart", "paypal",
    "visa", "mastercard", "qualcomm", "uber", "figma", "cloudflare", "robinhood",
    "barclays", "braze", "mixpanel", "roblox", "mindtickle", "jpmorgan",
    "goldman sachs", "morgan stanley", "intuit", "broadcom", "amd", "arm",
    "deloitte", "accenture", "infosys", "tcs", "hcl", "wipro",
    "tech mahindra", "capgemini", "cognizant", "persistent", "ltimindtree",
    "mphasis", "coforge", "zoho", "freshworks", "browserstack", "postman",
    "razorpay", "zerodha", "flipkart", "swiggy", "zomato", "phonepe",
    "groww", "confluent", "hashicorp", "grafana", "docker",
    "microsoft", "nvidia", "ericsson", "nokia", "amdocs", "hp", "dell",
    "samsung", "sony", "snowflake", "canva", "hubspot", "revolut",
    "spotify", "booking.com", "jio", "tata", "reliance", "mercedes",
    "apple", "meta", "ibm", "github",
)

SKILL_CATALOG = [
    ("Java", r"\bjava\b"),
    ("Spring Boot", r"\bspring(?:\s+boot|\s+data|\s+jpa)?\b"),
    ("PostgreSQL", r"\bpostgres(?:ql)?\b"),
    ("SQL", r"\bsql\b"),
    ("Python", r"\bpython\b"),
    ("Docker", r"\bdocker(?:\s+compose)?\b"),
    ("REST API", r"\brest(?:ful)?\s*apis?|\bapis?\b"),
    ("Playwright", r"\bplaywright\b"),
    ("GitHub Actions / CI", r"\b(?:github\s+actions|ci/cd)\b"),
    ("JUnit / Testing", r"\b(?:junit|unit\s+tests?)\b"),
    ("Linux", r"\blinux\b"),
    ("Backend / Systems", r"\b(?:backend|back-end|microservices?|distributed\s+systems?)\b"),
    ("Kubernetes", r"\bkubernetes|\bk8s\b"),
    ("AWS / Cloud", r"\b(?:aws|gcp|azure|cloud)\b"),
    ("Kafka / Queues", r"\b(?:kafka|rabbitmq|queues?)\b"),
    ("Redis", r"\bredis\b"),
    ("Golang", r"\bgolang\b"),
    ("TypeScript / JS", r"\b(?:typescript|javascript|node\.?js)\b"),
    ("React", r"\breact\b"),
    ("GraphQL", r"\bgraphql\b"),
]


def get_company_classification(company: str, url: str = "") -> dict:
    """Resolve company to canonical P0..P4 priority, category, official portal, and is_mnc flag."""
    import mnc_master
    return mnc_master.classify_company(company, url=url)


def is_big_mnc(company: str) -> bool:
    """Return True strictly for verified P0/P1 Global MNC employers (never small startups)."""
    import mnc_master
    return mnc_master.is_mnc_company(company)


EXPIRED_DESC_RE = re.compile(
    r"(?:no\s+longer\s+accepting\s+applications|position\s+has\s+been\s+(?:filled|closed)|"
    r"job\s+(?:is|has\s+been)\s+closed|applications?\s+(?:are\s+)?closed|posting\s+has\s+expired|"
    r"30\+\s*days?\s+ago)",
    re.IGNORECASE,
)


def extract_job_age_days(description: str, fallback_ts: str | None = None) -> int | None:
    """Parse posting age in days from [Posted: ...] tag or fallback DB timestamp."""
    now = datetime.now(timezone.utc)
    desc = description or ""
    m = re.search(r"\[Posted:\s*([^\]]+)\]", desc, re.IGNORECASE)
    if m:
        raw = m.group(1).strip()
        low = raw.lower()
        if any(k in low for k in ("today", "just posted", "hours ago", "hour ago", "minutes ago")):
            return 0
        if "yesterday" in low:
            return 1
        d_m = re.search(r"(\d+)\+?\s*days?\s+ago", low)
        if d_m:
            return int(d_m.group(1))
        w_m = re.search(r"(\d+)\+?\s*weeks?\s+ago", low)
        if w_m:
            return int(w_m.group(1)) * 7
        mo_m = re.search(r"(\d+)\+?\s*months?\s+ago", low)
        if mo_m:
            return int(mo_m.group(1)) * 30
        iso_m = re.match(r"^(\d{4}-\d{2}-\d{2})", raw)
        if iso_m:
            try:
                dt = datetime.strptime(iso_m.group(1), "%Y-%m-%d").replace(tzinfo=timezone.utc)
                return max(0, (now - dt).days)
            except ValueError:
                pass
        for fmt in ("%B %d, %Y", "%b %d, %Y"):
            try:
                dt = datetime.strptime(raw, fmt).replace(tzinfo=timezone.utc)
                return max(0, (now - dt).days)
            except ValueError:
                continue

    if fallback_ts:
        ts_clean = str(fallback_ts).strip()[:19]
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                dt = datetime.strptime(ts_clean[:len(fmt.replace("%Y", "2026").replace("%m", "01").replace("%d", "01").replace("%H", "00").replace("%M", "00").replace("%S", "00"))], fmt).replace(tzinfo=timezone.utc)
                return max(0, (now - dt).days)
            except ValueError:
                continue
    return None


def is_job_expired(description: str, fallback_ts: str | None = None, max_age_days: int = 21) -> bool:
    """Return True when a role is closed or older than 3 weeks (21 days)."""
    if EXPIRED_DESC_RE.search(description or ""):
        return True
    age = extract_job_age_days(description, fallback_ts=fallback_ts)
    return age is not None and age > max_age_days


def analyze_skill_match(title: str, description: str, profile: dict | None = None) -> tuple[list[str], list[str]]:
    """Compare job requirements against candidate skills; returns (matched_skills, jd_extras)."""
    text = fix_mojibake(f"{title or ''} {description or ''}").lower()
    cand_parts = [
        "java spring boot postgresql sql python docker rest api playwright github actions junit linux backend microservices"
    ]
    if isinstance(profile, dict):
        skills_val = profile.get("skills")
        if isinstance(skills_val, dict):
            for v in skills_val.values():
                cand_parts.append(str(v))
        elif skills_val:
            cand_parts.append(str(skills_val))
    cand_text = " ".join(cand_parts).lower()

    matched: list[str] = []
    extras: list[str] = []
    for label, pat in SKILL_CATALOG:
        if not re.search(pat, text, re.IGNORECASE):
            continue
        if re.search(pat, cand_text, re.IGNORECASE):
            matched.append(label)
        else:
            extras.append(label)
    return matched, extras

# Word-boundary rules so "intern" never matches "internal" or "international".
BATCH_2028_RE = re.compile(
    r"\b(?:2028(?:\s+batch|\s+grad(?:uate|uating)?)?|2027/2028|pre[- ]?final\s+year|3rd\s+year|"
    r"currently\s+pursuing\s+(?:a\s+)?(?:b\.?\s*tech|b\.?\s*e\.?|bachelor|undergraduate))\b",
    re.IGNORECASE,
)

TECH_ROLE_RE = re.compile(
    r"\b("
    r"software|backend|back-end|java|python|spring|full[- ]?stack|web|"
    r"platform|infrastructure|api|cloud|devops|distributed|systems|swe|sde|amts|"
    r"ai|ml|machine\s+learning|applied\s+ai"
    r")\b",
    re.IGNORECASE,
)

ROLE_NOUN_RE = re.compile(
    r"\b("
    r"engineer|engineering|developer|programmer|intern|internship|"
    r"trainee|apprentice|fellow|new grad|graduate|swe|sde|amts|co-op"
    r")\b",
    re.IGNORECASE,
)

EXCLUDED_TITLE_RE = re.compile(
    r"\b("
    r"senior|sr\.?|staff|principal|lead|manager|mgr|director|vp|head|"
    r"vice\s+president|assistant\s+vice\s+president|technical\s+leader|"
    r"architect|chief|founding|distinguished|level\s*[2-9]|l[2-9]|"
    r"(?:engineer|developer|sde|swe)\s*[2-9]|ii|iii|iv|mts|pmts|smts|"
    r"escalation\s+engineer|field\s+engineer|"
    r"wholesaler|sales|marketing|recruiter|recruiting|people\s+ops|hr|"
    r"human\s+resources|tax|accounting|finance|financial|legal|counsel|"
    r"m&a|praktikum|events|interpreter|translator|nurse|clinical|medical|"
    r"content|writer|copywriter|documentation|designer|ux|ui/ux|product\s+designer|"
    r"graphic\s+designer|ios|android|mobile|embedded|firmware|"
    r"hardware|mechanical|electrical|robotics|mechatronics|civil|manufacturing|"
    r"dynamics\s*365|salesforce|support|developer\s+relations|devrel|"
    r"developer\s+advocate|product\s+manager|solution\s+specialist|"
    r"latam|brazil|germany|gemany|sweden|high\s+school|phd"
    r")\b",
    re.IGNORECASE,
)

EARLY_CAREER_RE = re.compile(
    r"\b("
    r"intern|internship|new\s+grad|graduate|university|fresher|junior|jr\.?|"
    r"entry[- ]?level|trainee|apprentice|co-op|student|sde\s*i|amts"
    r")\b",
    re.IGNORECASE,
)

INDIA_OR_GLOBAL_LOC_RE = re.compile(
    r"\b("
    r"india|bengaluru|bangalore|hyderabad|pune|gurugram|gurgaon|noida|"
    r"delhi|ncr|mumbai|chennai|kanpur|kolkata|ahmedabad|jaipur|"
    r"worldwide|anywhere|global|apac"
    r")\b",
    re.IGNORECASE,
)

FOREIGN_ONSITE_RE = re.compile(
    r"\b("
    r"san\s+francisco|new\s+york|nyc|seattle|austin|boston|chicago|"
    r"los\s+angeles|palo\s+alto|mountain\s+view|menlo\s+park|foster\s+city|"
    r"sunnyvale|san\s+jose|washington|d\.c\.|united\s+states|usa|u\.s\.|"
    r"remote\s*[-–/(]\s*us\b|us\s+remote|us-only|united\s+kingdom|\buk\b|"
    r"london|lisbon|portugal|berlin|germany|munich|paris|france|dublin|"
    r"ireland|europe|\beu\b|emea|canada|toronto|vancouver|montreal|"
    r"latam|brazil|mexico|argentina|colombia|singapore|tokyo|japan|"
    r"sydney|melbourne|australia|us\s+government|uk\s+government|"
    r"public\s+sector|defense|aarhus|denmark|amsterdam|netherlands|"
    r"belgrade|serbia|stockholm|sweden|zurich|switzerland|warsaw|"
    r"poland|prague|czech|taipei|taiwan|seoul|korea|hong\s+kong|"
    r"bucharest|romania|israel|\bamer\b|latam|africa|mexico|brazil|"
    r"north\s+america|middle\s+east|"
    r"california|texas|florida|virginia|illinois|massachusetts|new\s+jersey|colorado|georgia|ohio|"
    r"malaysia|kuala\s+lumpur|spain|madrid|barcelona|italy|milan|belgium|brussels|norway|oslo"
    r")\b",
    re.IGNORECASE,
)

# RemoteOK injects base64 IP canary tokens like "#RMjAuMTEwLjE2Ni4yMzk=" or "RMjAu..."
CANARY_RE = re.compile(r"#?R[A-Za-z0-9+/]{12,}={0,2}")

UNPAID_OR_FEE_RE = re.compile(
    r"\b("
    r"unpaid|no\s+stipend|without\s+stipend|volunteer|"
    r"registration\s+fee|training\s+fee|internship\s+fee|application\s+fee|"
    r"security\s+deposit|certification\s+fee|course\s+fee|"
    r"pay\s+to\s+(?:apply|join|train|enroll)"
    r")\b",
    re.IGNORECASE,
)

BLOCKED_SPAM_COMPANIES = (
    "ipcs global",
    "medinex workforce",
    "dexterz technology",
    "thinknovaa",
    "college kaksha",
    "v cube marketing",
    "intelleqacademy",
    "nayepankh",
    "hope behind tails",
    "queens of change",
    "pledge india",
    "basti ki pathshala",
    "women first india",
    "internship mela",
    "kukbit sl",
    "app genesis soft",
    "happieloop technologies",
    "scalora academy",
)


def is_suspicious_or_unpaid(title: str, company: str = "", description: str = "") -> bool:
    """Return True if a listing is unpaid, fee-charging, volunteer, or known training/spam."""
    comp_lower = fix_mojibake(company or "").strip().lower()
    if any(b in comp_lower for b in BLOCKED_SPAM_COMPANIES):
        return True
    combined = fix_mojibake(f"{title or ''} {description or ''}")
    return bool(UNPAID_OR_FEE_RE.search(combined))


def load_profile() -> dict:
    """Load candidate profile from profile.yaml."""
    if PROFILE_PATH.exists():
        return yaml.safe_load(PROFILE_PATH.read_text(encoding="utf-8")) or {}
    return {
        "name": "Ayush Saraswat",
        "first_name": "Ayush",
        "last_name": "Saraswat",
        "email": "ayushsaraswat861@gmail.com",
        "phone": "+919555171241",
        "location": "Kanpur, India",
        "skills": ["Java 21", "Python", "Spring Boot", "PostgreSQL", "Docker", "REST APIs"],
    }


CANDIDATE_PROFILE_PATH = Path("candidate_profile.json")


def load_candidate_profile() -> dict:
    """Load central candidate_profile.json merged with verified profile.yaml basics (no fabricated fields)."""
    import json
    for path in (CANDIDATE_PROFILE_PATH, Path("extension/candidate_profile.json")):
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
    base = load_profile()
    links = base.get("links") or {}
    return {
        "schema_version": 2,
        "personal": {
            "first_name": base.get("first_name", "Ayush"),
            "last_name": base.get("last_name", "Saraswat"),
            "full_name": base.get("name", "Ayush Saraswat"),
            "email": base.get("email", "ayushsaraswat861@gmail.com"),
            "phone": base.get("phone", "+919555171241"),
            "country_code": "+91",
            "country": "India",
            "city": "Kanpur",
            "state": "Uttar Pradesh",
            "location": base.get("location", "Kanpur, Uttar Pradesh, India"),
            "postal_code": "",
        },
        "education": {
            "degree": "Bachelor of Technology (B.Tech)",
            "specialisation": "Computer Science Engineering with Artificial Intelligence",
            "college": "PSIT",
            "school_full": "Pranveer Singh Institute of Technology (PSIT), AKTU",
            "university": "AKTU",
            "expected_graduation": "2028",
            "current_status": "Undergraduate student",
            "experience_level": "Fresher",
        },
        "skills": {"all": list(base.get("skills") or [])},
        "projects": list(base.get("projects") or []),
        "achievements": list(base.get("achievements") or []),
        "links": {
            "linkedin": links.get("linkedin", "https://www.linkedin.com/in/ayush-saraswat/"),
            "github": links.get("github", "https://github.com/ayush5002466"),
            "portfolio": links.get("portfolio", "https://my-portfolio-six-theta-yil8fepa0s.vercel.app/"),
        },
        "resume": {
            "filename": "Ayush_Saraswat_resume.pdf",
            "mime_type": "application/pdf",
            "approved": True,
        },
        "voluntary_disclosures": {"gender": None, "disability": None, "race_ethnicity": None, "veteran": None},
        "legal_declarations": {},
    }


def fix_mojibake(text: str) -> str:
    """Repair common UTF-8-decoded-as-Latin-1 sequences (e.g. em-dash, curly apostrophe)."""
    if not text:
        return ""
    try:
        fixed = text.encode("latin1").decode("utf-8")
        return fixed
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text


def clean_description(raw_text: str, max_chars: int = 3000) -> str:
    """Strip HTML tags, repair mojibake, and remove anti-scraper canary tokens."""
    if not raw_text:
        return ""
    text = fix_mojibake(raw_text)
    if "<" in text and ">" in text:
        if BeautifulSoup is not None:
            text = BeautifulSoup(text, "html.parser").get_text(" ", strip=True)
        else:
            text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    text = CANARY_RE.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:max_chars]


def is_relevant_title(title: str) -> bool:
    """Return True for non-senior software/backend/Java/Python engineering or intern titles."""
    t = fix_mojibake(title or "")
    if not t or EXCLUDED_TITLE_RE.search(t):
        return False
    return bool(TECH_ROLE_RE.search(t) and ROLE_NOUN_RE.search(t))


def is_early_career(title: str) -> bool:
    """Return True if a relevant title explicitly targets interns, new grads, or juniors."""
    t = fix_mojibake(title or "")
    return is_relevant_title(t) and bool(EARLY_CAREER_RE.search(t))


REMOTE_RESTRICTED_RE = re.compile(
    r"(?:must\s+(?:be\s+)?(?:based|located|reside)\s+in\s+(?:the\s+)?(?:us|usa|united\s+states|uk|eu|europe|canada|germany)|"
    r"us[- ]only|north\s+america\s+only|emea\s+only|uk\s+only|europe\s+only|"
    r"work\s+authorization\s+in\s+the\s+(?:united\s+states|us|u\.s\.|uk|canada)|"
    r"(?:pst|est|cst|cet)\s+time\s+zone\s+only)",
    re.IGNORECASE,
)


def is_eligible_location(location: str, title: str = "", is_remote: bool = False, description: str = "") -> bool:
    """Keep India & verified India-eligible worldwide-remote roles; never assume any remote role accepts India."""
    loc_norm = fix_mojibake(location or "").strip().lower()
    if loc_norm in ("na", "n/a"):
        return False
    desc_clean = fix_mojibake(description or "")[:2000]
    if desc_clean and REMOTE_RESTRICTED_RE.search(desc_clean) and not INDIA_OR_GLOBAL_LOC_RE.search(loc_norm):
        return False
    combined = fix_mojibake(f"{location or ''} {title or ''}").strip()
    if not combined:
        return bool(is_remote and not REMOTE_RESTRICTED_RE.search(desc_clean))
    if INDIA_OR_GLOBAL_LOC_RE.search(combined):
        return True
    if FOREIGN_ONSITE_RE.search(combined):
        return False
    # Accept remote ONLY when India/Global/Anywhere/Work-from-Home India or generic Remote with no US/UK/EU-only text
    if is_remote or re.search(r"\bremote\b", combined, re.IGNORECASE):
        if desc_clean and REMOTE_RESTRICTED_RE.search(desc_clean):
            return False
        # Require either generic/unrestricted Remote or global/India marker; reject ambiguous country-locked remote
        if re.search(r"\b(india|apac|worldwide|anywhere|global|remote)\b", combined, re.IGNORECASE):
            return True
    return False


def chat_json_with_fallback(
    client,
    prompt: str,
    models: tuple[str, ...] = (
        "openai/gpt-oss-20b",
        "openai/gpt-oss-120b",
        "llama-3.3-70b-versatile",
        "meta-llama/llama-4-scout-17b-16e-instruct",
    ),
) -> dict:
    """Call Groq JSON completion across fallback models, prioritizing 429 over 404 on failure."""
    import json
    import time
    rate_limit_err = None
    last_err = None
    for model in models:
        try:
            resp = client.chat.completions.create(
                messages=[{"role": "user", "content": prompt}],
                model=model,
                response_format={"type": "json_object"},
            )
            return json.loads(resp.choices[0].message.content)
        except Exception as err:
            last_err = err
            err_lower = str(err).lower()
            if "429" in err_lower or "rate_limit" in err_lower:
                rate_limit_err = err
                time.sleep(1.5)
                continue
            if any(k in err_lower for k in ("404", "does not exist", "not_found", "decommissioned")):
                continue
            raise
    raise (rate_limit_err or last_err)
