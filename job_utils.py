import html
import re
from pathlib import Path
import yaml

try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None

PROFILE_PATH = Path("profile.yaml")

# Word-boundary rules so "intern" never matches "internal" or "international".
TECH_ROLE_RE = re.compile(
    r"\b("
    r"software|backend|back-end|java|python|spring|full[- ]?stack|"
    r"platform|infrastructure|api|cloud|devops|distributed|systems|swe|sde|amts"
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
    r"architect|chief|founding|distinguished|level\s*[3-9]|l[3-9]|"
    r"(?:engineer|developer|sde|swe)\s*[2-9]|ii|iii|iv|"
    r"wholesaler|sales|marketing|recruiter|recruiting|people\s+ops|hr|"
    r"human\s+resources|tax|accounting|finance|financial|legal|counsel|"
    r"m&a|praktikum|events|interpreter|translator|nurse|clinical|medical|"
    r"content|writer|copywriter|documentation|designer|ux|ui|frontend|front-end|"
    r"react|vue|angular|ios|android|mobile|embedded|firmware|"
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
    r"california|texas|florida|virginia|illinois|massachusetts|new\s+jersey|colorado|georgia|ohio"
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


def is_eligible_location(location: str, title: str = "", is_remote: bool = False) -> bool:
    """Keep India and worldwide-remote roles; exclude explicitly US/UK/EU/other-country-only postings."""
    loc_norm = fix_mojibake(location or "").strip().lower()
    if loc_norm in ("na", "n/a"):
        return False
    combined = fix_mojibake(f"{location or ''} {title or ''}").strip()
    if not combined:
        return bool(is_remote)
    if INDIA_OR_GLOBAL_LOC_RE.search(combined):
        return True
    if FOREIGN_ONSITE_RE.search(combined):
        return False
    # Accept generic "Remote" or remote flags when no foreign country/city restriction is listed.
    if is_remote or re.search(r"\bremote\b", combined, re.IGNORECASE):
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
