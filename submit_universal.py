import asyncio
import datetime
import json
import os
from pathlib import Path
import re
from urllib.parse import urljoin
from groq import Groq
from playwright.async_api import async_playwright
from db import get_db, update_status
from job_utils import chat_json_with_fallback, load_profile
from otp_reader import get_otp

EEO_SKIP_KEYWORDS = (
    "gender",
    "hispanic",
    "latino",
    "race",
    "ethnicity",
    "veteran",
    "disability",
    "pronoun",
)


def _should_skip_question(q_lower: str) -> bool:
    if any(k in q_lower for k in EEO_SKIP_KEYWORDS):
        return True
    cleaned = q_lower.replace("*", "").strip()
    return cleaned == "country"


def _deterministic_option(question: str, options: list[str]) -> str:
    """Fast 0-token matching for common ATS dropdown/radio questions."""
    if not options:
        return ""
    q = question.lower()

    def pick(*targets: str) -> str:
        for t in targets:
            for opt in options:
                if t in opt.lower():
                    return opt
        return ""

    if "phone country" in q:
        return pick("india (+91)", "india")
    if "nationality" in q:
        return pick("india", "indian", "other")
    if "country" in q and ("reside" in q or "located" in q or "live" in q or "residence" in q or "work" in q or "anticipate" in q):
        return pick("india", "other", "remote")
    if "how many companies" in q:
        return pick("0", "none")
    if any(k in q for k in ("plagiarism", "own words", "only my own", "privacy", "terms", "willing", "commit to this")):
        return pick("yes", "i agree", "agree", "accept", "acknowledge", "confirm")
    if "location preference" in q:
        return pick("bengaluru", "bangalore", "india", "remote", "hyderabad", "pune") or options[0]
    if "location(s) you selected" in q or "previous response" in q:
        return pick("yes")
    if ("eligible to work" in q or "authorized to work" in q or "right to work" in q or "permission to work" in q):
        return pick("yes") if "india" in q else pick("no")
    if "sponsorship" in q:
        return pick("no") if "india" in q else pick("yes")
    if "plan to work remotely" in q or "work from a remote location" in q:
        return pick("yes")
    if any(k in q for k in ("worked for", "worked at", "previously employed", "ever worked", "bound by any")):
        return pick("no")
    if any(k in q for k in ("currently enrolled", "degree programme", "return to the program", "availability", "available for a summer", "confirm")):
        return pick("yes")
    if "graduat" in q:
        return pick("2028", "spring 2028", "may 2028")
    if "hear about" in q or "connect with us" in q or "source" in q:
        return pick("job board", "company website", "website", "linkedin", "other")
    if "area of interest" in q or "type of engineering" in q:
        return pick("backend", "infrastructure", "platform", "distributed", "open")
    return ""


def _get_groq_client():
    api_key = os.getenv("GROQ_API_KEY")
    return Groq(api_key=api_key) if api_key else None


def _ask_groq_option(question: str, options: list[str], job: dict, profile: dict) -> str:
    """Pick the most accurate dropdown option deterministically first, then Groq."""
    direct = _deterministic_option(question, options)
    if direct:
        return direct
    client = _get_groq_client()
    if not client or not options:
        return options[0] if options else ""

    prompt = f"""Pick the single best option from OPTIONS to answer this job application dropdown question honestly.

CANDIDATE PROFILE:
{json.dumps(profile, ensure_ascii=False)}

JOB: {job['title']} @ {job['company']}
QUESTION: {question}
OPTIONS: {json.dumps(options, ensure_ascii=False)}

HONESTY & ACCURACY RULES:
- Candidate is a 3rd-year B.Tech CSE student at PSIT, AKTU (graduating May 2028) living in Kanpur, India.
- Degree: Bachelor's Degree; Discipline: Computer Science.
- For availability/summer internship 2027 questions: candidate is available for Summer 2027 (May-July) and currently enrolled returning to school.
- For work authorization in US/UK/EU/Portugal/non-India countries: answer No (and Yes to requiring visa/immigration sponsorship). For India: answer Yes.
- For "worked at <company> before?" or previous employee questions: answer No.
- For "country or countries you anticipate working in": answer India.
- For "when are you available to start full-time?": answer May 2028 or Immediately/Flexible if intern.
- For "how did you hear about this job?": prefer "Job Board", "Website", "LinkedIn", or "Other".
- For engineering area/interest preferences: prefer Backend, Infrastructure, Platform, Distributed Systems, or Open.
- Return ONLY the exact string of one item from OPTIONS.

Return JSON only: {{"choice": "exact option string"}}"""

    q_low = (question or "").lower()
    if any(k in q_low for k in ("worked for", "ever worked", "previously employed", "been employed by")):
        for opt in options:
            if opt.strip().lower().startswith("no") or "not " in opt.lower():
                return opt
    if "country" in q_low and any(k in q_low for k in ("anticipate working", "reside", "located", "work from")):
        for opt in options:
            if "india" in opt.lower():
                return opt
    if any(k in q_low for k in ("available to start", "start date", "when can you start")):
        for token in ("2028", "may 2027", "summer 2027", "immediate", "flexible", "asap"):
            for opt in options:
                if token in opt.lower():
                    return opt

    try:
        choice = chat_json_with_fallback(client, prompt).get("choice", "")
        if choice in options:
            return choice
        for opt in options:
            if choice.lower() in opt.lower() or opt.lower() in choice.lower():
                return opt
    except Exception as e:
        print(f"  ⚠️ Groq dropdown pick error: {e}")
    return options[0]


def _ask_groq_text(question: str, job: dict, profile: dict) -> str:
    """Draft a short genuine answer for an extra required text/textarea question."""
    q_low = (question or "").lower()
    if any(k in q_low for k in ("available to start", "start date", "when can you start")):
        is_intern = "intern" in (job.get("title") or "").lower()
        return (
            "Available May-July 2027 for summer internship (B.Tech CSE graduating May 2028)."
            if is_intern
            else "May 2028 (graduating B.Tech CSE; available earlier for internships)."
        )
    if "country" in q_low and any(k in q_low for k in ("anticipate working", "reside", "work from", "located")):
        return "India"

    client = _get_groq_client()
    if not client:
        return (
            f"I am Ayush Saraswat, a third-year B.Tech CSE student experienced in Java 21, "
            f"Spring Boot, PostgreSQL, Docker, and Python, excited to contribute to {job['company']}."
        )

    prompt = f"""Answer this job application question concisely (3-4 sentences, English, first person).

CANDIDATE FACTS (USE ONLY THESE FACTS):
{json.dumps(profile, ensure_ascii=False)}

JOB: {job['title']} @ {job['company']}
QUESTION: {question}

RULES:
- Only use facts in CANDIDATE FACTS (3rd-year B.Tech CSE student at PSIT AKTU 2024-2028, Kanpur India, Java 21, Spring Boot, PostgreSQL 17, SQLite, Docker, Python, Playwright, Groq/Llama 3, Task Manager REST API, Autonomous AI Job Application Agent).
- Never invent years of full-time experience.

Return JSON only: {{"answer": "your answer"}}"""

    try:
        ans = chat_json_with_fallback(client, prompt).get("answer", "").strip()
        if ans:
            return ans
    except Exception as e:
        print(f"  ⚠️ Groq text answer error: {e}")
    return (
        f"I am Ayush Saraswat, a third-year B.Tech CSE student at PSIT, AKTU building Java 21, "
        f"Spring Boot, PostgreSQL, and Python projects, and I am eager to apply those backend skills at {job['company']}."
    )


async def safe_fill(page, label: str, text: str) -> bool:
    if not text:
        return False
    try:
        loc = page.get_by_label(label, exact=False).first
        if await loc.count() > 0:
            await loc.fill(text, timeout=2500)
            print(f"  ✅ Filled '{label}'")
            return True
    except Exception:
        pass
    return False


async def safe_fill_selector(page, selector: str, text: str, label: str) -> bool:
    if not text:
        return False
    try:
        loc = page.locator(selector).first
        if await loc.count() > 0:
            await loc.fill(text, timeout=2500)
            print(f"  ✅ Filled '{label}'")
            return True
    except Exception:
        pass
    return False


async def fill_location(page):
    """Fill Greenhouse/ATS Location autocomplete reliably."""
    for label in ("Location (City)", "Location"):
        try:
            loc = page.get_by_label(label, exact=False).first
            if await loc.count() == 0:
                continue
            await loc.scroll_into_view_if_needed()
            await loc.click(timeout=3000)
            await loc.fill("")
            await loc.press_sequentially("Kanpur", delay=70)
            await page.wait_for_timeout(2000)

            opt = page.locator(
                ".pac-item, div[role='option'], [id*='react-select'][id*='option']"
            ).first
            if await opt.count() > 0:
                await opt.click(timeout=3000)
            else:
                await loc.press("ArrowDown")
                await page.wait_for_timeout(300)
                await loc.press("Enter")

            await page.wait_for_timeout(400)
            val = await loc.input_value()
            if val.strip():
                print(f"  ✅ Location selected: {val}")
                return True
        except Exception:
            pass
    print("  ⚠️ Location autocomplete could not be verified.")
    return False


async def select_react_option(page, input_locator, query_text: str, exact_choice: str = "") -> bool:
    """Open a React-Select combobox, inspect options, and pick exact_choice or first match."""
    try:
        await input_locator.scroll_into_view_if_needed()
        control = input_locator.locator("xpath=ancestor::div[contains(@class,'control') or contains(@class,'select')][1]")
        if await control.count() > 0:
            await control.click(timeout=3000)
        else:
            await input_locator.click(timeout=3000)
        await page.wait_for_timeout(400)

        if query_text:
            await input_locator.fill(query_text)
            await page.wait_for_timeout(500)

        options_loc = page.locator("div[role='option'], [id*='react-select'][id*='option']")
        count = await options_loc.count()
        if count == 0:
            await page.keyboard.press("Escape")
            return False

        if exact_choice:
            for idx in range(min(count, 40)):
                txt = (await options_loc.nth(idx).inner_text()).strip()
                if txt == exact_choice or exact_choice.lower() in txt.lower():
                    await options_loc.nth(idx).click(timeout=3000)
                    return True

        await options_loc.first.click(timeout=3000)
        return True
    except Exception:
        try:
            await page.keyboard.press("Escape")
        except Exception:
            pass
        return False


async def fill_education_if_present(page):
    """Fill Greenhouse Education section when present."""
    edu_fields = [
        ("School", "Pranveer Singh Institute of Technology", "Pranveer Singh"),
        ("Degree", "Bachelor", "Bachelor"),
        ("Discipline", "Computer Science", "Computer Science"),
        ("End date month", "May", "May"),
    ]
    for label, query, fallback_choice in edu_fields:
        try:
            inp = page.get_by_label(label, exact=False).first
            if await inp.count() == 0:
                continue
            role = await inp.get_attribute("role")
            if role == "combobox":
                ok = await select_react_option(page, inp, query, fallback_choice)
                if not ok and label == "School":
                    await select_react_option(page, inp, "Other", "Other")
                print(f"  ✅ Education '{label}' handled")
        except Exception:
            pass

    await safe_fill(page, "Start date year", "2024")
    await safe_fill(page, "End date year", "2028")


async def solve_remaining_dropdowns(page, job: dict, profile: dict):
    """Inspect remaining unanswered required/custom React-Select dropdowns and pick options via Groq."""
    comboboxes = page.locator("input[role='combobox']")
    total = await comboboxes.count()

    for i in range(total):
        cb = comboboxes.nth(i)
        try:
            if not await cb.is_visible():
                continue

            meta = await cb.evaluate(
                """(el) => {
                    const lblById = (el.getAttribute('aria-labelledby') || '')
                        .split(/\\s+/)
                        .map((id) => document.getElementById(id)?.innerText || '')
                        .join(' ')
                        .trim();
                    const shellParent = el.closest('.select-shell')?.parentElement;
                    const field = el.closest('[class*="field"], [class*="question"]')
                        || shellParent
                        || el.closest('div[class*="container"]')?.parentElement
                        || el.parentElement;
                    const labelEl = field ? (field.querySelector('label') || field.previousElementSibling) : null;
                    const labelText = (lblById || (labelEl ? labelEl.innerText : '') || el.getAttribute('aria-label') || '').trim();
                    const control = el.closest('[class*="control"]') || el.closest('.select-shell');
                    const ctrlText = control ? control.innerText.trim() : '';
                    const hasValue = Boolean(ctrlText) && !/^select\\b/i.test(ctrlText) && !ctrlText.includes('Select...');
                    return { labelText, hasValue };
                }"""
            )
            q_label = meta.get("labelText", "")
            if not q_label or meta.get("hasValue"):
                continue

            q_lower = q_label.lower()
            q_clean = q_lower.replace("*", "").strip()
            if _should_skip_question(q_lower):
                continue
            if q_clean in (
                "location (city)",
                "location",
                "school",
                "degree",
                "discipline",
                "start date month",
                "start date year",
                "end date month",
                "end date year",
            ):
                continue

            await cb.scroll_into_view_if_needed()
            control = cb.locator("xpath=ancestor::div[contains(@class,'control')][1]")
            if await control.count() > 0:
                await control.click(timeout=3000)
            else:
                await cb.click(timeout=3000)
            await page.wait_for_timeout(450)

            options_loc = page.locator("div[role='option'], [id*='react-select'][id*='option'], [class*='select__option']")
            opt_count = await options_loc.count()
            if opt_count == 0:
                await page.keyboard.press("Escape")
                continue

            # For long country/location dropdowns (25+ options), filter by typing "India" first.
            if opt_count >= 25 and ("country" in q_lower or "location" in q_lower):
                await cb.press_sequentially("India", delay=40)
                await page.wait_for_timeout(400)
                opt_count = await options_loc.count()

            all_texts = [t.strip() for t in await options_loc.all_inner_texts() if t.strip()]
            options = all_texts[:30]
            if not options:
                await page.keyboard.press("Escape")
                continue

            choice = _ask_groq_option(q_label, options, job, profile)
            clicked = False
            for j, txt in enumerate(all_texts):
                if txt == choice:
                    await options_loc.nth(j).click(timeout=3000)
                    clicked = True
                    print(f"  ✅ Selected '{choice}' for '{q_label[:45]}'")
                    break
            if not clicked:
                await options_loc.first.click(timeout=3000)
        except Exception:
            try:
                await page.keyboard.press("Escape")
            except Exception:
                pass


async def fill_radios_and_yesno(page, job: dict, profile: dict):
    """Fill unanswered radio groups and Ashby Yes/No button pairs."""
    groups = page.locator("fieldset, [role='radiogroup'], [class*='ashby-application-form-field-entry']")
    total = await groups.count()
    for i in range(total):
        grp = groups.nth(i)
        try:
            if not await grp.is_visible():
                continue
            radios = grp.locator("input[type='radio']")
            r_count = await radios.count()
            if r_count > 0:
                any_checked = False
                opts = []
                for j in range(r_count):
                    r = radios.nth(j)
                    if await r.is_checked():
                        any_checked = True
                        break
                    lbl = await r.evaluate(
                        "(el) => (el.closest('label')?.innerText || el.value || '').trim()"
                    )
                    if lbl:
                        opts.append((j, lbl))
                if any_checked or not opts:
                    continue
                q_label = await grp.evaluate(
                    "(el) => (el.querySelector('legend, label')?.innerText || '').trim()"
                )
                if not q_label or _should_skip_question(q_label.lower()):
                    continue
                choice = _ask_groq_option(q_label, [o[1] for o in opts], job, profile)
                for idx, lbl in opts:
                    if lbl == choice or choice.lower() in lbl.lower():
                        await radios.nth(idx).check(timeout=2000)
                        print(f"  ✅ Selected radio '{lbl}' for '{q_label[:40]}'")
                        break
                continue

            # Ashby Yes/No toggle button pairs
            yn_btns = grp.locator("button[type='button']")
            if await yn_btns.count() == 2:
                b0 = (await yn_btns.nth(0).inner_text()).strip()
                b1 = (await yn_btns.nth(1).inner_text()).strip()
                if {b0.lower(), b1.lower()} == {"yes", "no"}:
                    already = await grp.evaluate(
                        """(el) => Array.from(el.querySelectorAll('button')).some(
                            b => b.getAttribute('aria-pressed') === 'true' || b.getAttribute('data-selected') === 'true'
                        )"""
                    )
                    if already:
                        continue
                    q_label = await grp.evaluate(
                        "(el) => (el.querySelector('label')?.innerText || '').trim()"
                    )
                    if not q_label or _should_skip_question(q_label.lower()):
                        continue
                    choice = _ask_groq_option(q_label, [b0, b1], job, profile)
                    target_idx = 0 if choice.lower() == b0.lower() else 1
                    await yn_btns.nth(target_idx).click(timeout=2000)
                    print(f"  ✅ Clicked '{choice}' for '{q_label[:40]}'")
        except Exception:
            pass


async def fill_remaining_text_inputs(page, job: dict, profile: dict):
    """Fill remaining visible empty required text/url/number inputs (e.g. LinkedIn, University, Grad Year)."""
    inputs = page.locator("input")
    total = await inputs.count()
    for i in range(total):
        inp = inputs.nth(i)
        try:
            if not await inp.is_visible():
                continue
            itype = (await inp.get_attribute("type") or "text").lower()
            if itype not in ("text", "url", "number", "tel", "date"):
                continue
            if await inp.get_attribute("role") == "combobox":
                continue
            if (await inp.input_value()).strip():
                continue

            meta = await inp.evaluate(
                """(el) => {
                    const field = el.closest('[class*="field"], [class*="question"], [class*="entry"]') || el.parentElement;
                    const lbl = field ? field.querySelector('label') : null;
                    const text = (lbl ? lbl.innerText : (el.getAttribute('aria-label') || el.placeholder || '')).trim();
                    const fieldText = field ? field.innerText : text;
                    const required = el.required || el.getAttribute('aria-required') === 'true' || text.includes('*') || fieldText.includes('*');
                    return { text, required };
                }"""
            )
            q_text = meta.get("text", "")
            q_lower = q_text.lower()
            if not q_text or not meta.get("required"):
                continue
            if any(k in q_lower for k in ("name", "email", "phone", "location", "country", "preferred", "pronoun")):
                continue

            links = profile.get("links") or {}
            if itype == "date":
                val = "2028-06-01"
            elif "if located in the us" in q_lower or "if you are in the us" in q_lower:
                val = "N/A (Based in India)"
            elif len(q_text) > 95:
                val = _ask_groq_text(q_text, job, profile)
            elif "linkedin" in q_lower:
                val = links.get("linkedin", "https://www.linkedin.com/in/ayush-saraswat/")
            elif "github" in q_lower:
                val = links.get("github", "https://github.com/ayush5002466")
            elif "website" in q_lower or "portfolio" in q_lower:
                val = links.get("portfolio", "https://my-portfolio-six-theta-yil8fepa0s.vercel.app/")
            elif "school" in q_lower or "university" in q_lower or "college" in q_lower:
                val = "PSIT, AKTU"
            elif "graduat" in q_lower or "year" in q_lower:
                val = "May 2028" if "month" in q_lower else "2028"
            elif "available" in q_lower or "start" in q_lower:
                val = "May 2027"
            elif "notice" in q_lower:
                val = "Immediate"
            elif "city" in q_lower:
                val = "Kanpur, India"
            else:
                val = _ask_groq_text(q_text, job, profile)

            if val:
                await inp.fill(val, timeout=2000)
                print(f"  ✅ Filled required input '{q_text[:40]}'")
        except Exception:
            pass


async def fill_required_checkboxes(page):
    """Check required privacy/consent, term/cohort, country, and profile-type checkboxes."""
    # First handle multi-checkbox groups (cohort, country, engineer profile types) smartly once per group.
    groups = page.locator("fieldset, [class*='field'], [class*='question']")
    g_count = await groups.count()
    for gi in range(g_count):
        grp = groups.nth(gi)
        try:
            if not await grp.is_visible():
                continue
            boxes = grp.locator("input[type='checkbox']")
            b_count = await boxes.count()
            if b_count == 0:
                continue
            g_text = (await grp.inner_text()).lower()
            if "*" not in g_text and not any(k in g_text for k in ("acknowledge", "confirm", "privacy", "consent", "agree")):
                continue
            if any(await boxes.nth(k).is_checked() for k in range(b_count)):
                continue

            if b_count == 1:
                box_id = await boxes.first.get_attribute("id")
                lbl_loc = grp.locator(f"label[for='{box_id}']").first if box_id else None
                if lbl_loc and await lbl_loc.count() > 0:
                    await lbl_loc.click(timeout=2000)
                else:
                    await boxes.first.check(force=True, timeout=2000)
                print("  ✅ Checked required single checkbox")
                continue

            # Multi-option required checkbox group
            picked = 0
            limit = 3 if "top 3" in g_text else 1
            for k in range(b_count):
                box_el = boxes.nth(k)
                meta = await box_el.evaluate(
                    """(el) => {
                        const forLbl = el.id ? document.querySelector(`label[for="${CSS.escape(el.id)}"]`) : null;
                        const wrap = el.closest('label') || el.closest('[class*="checkbox__wrapper"]') || el.parentElement;
                        return {
                            id: el.id || '',
                            label: ((forLbl ? forLbl.innerText : '') || (wrap ? wrap.innerText : '') || '').trim().toLowerCase()
                        };
                    }"""
                )
                lbl = meta["label"]
                want = (
                    ("country" in g_text and any(c in lbl for c in ("india", "remote")))
                    or (("cohort" in g_text or "term" in g_text or "available" in g_text or "start" in g_text) and any(c in lbl for c in ("q2 2027", "april", "2028", "summer", "may", "june")))
                    or (("kinds of projects" in g_text or "most excited" in g_text or "profile type" in g_text) and any(c in lbl for c in ("server", "cloud", "performance", "backend", "api", "infrastructure", "platform", "full")))
                )
                if want:
                    box_id = meta["id"]
                    lbl_loc = page.locator(f"label[for='{box_id}']").first if box_id else None
                    if lbl_loc and await lbl_loc.count() > 0:
                        await lbl_loc.scroll_into_view_if_needed()
                        await lbl_loc.click(timeout=2000)
                    else:
                        await box_el.check(force=True, timeout=2000)
                    picked += 1
                    print(f"  ✅ Checked '{lbl[:30]}' in checkbox group")
                if picked >= limit:
                    break
            if picked == 0 and any(k in g_text for k in ("cohort", "term", "country", "profile type", "available", "start", "when are you")):
                box_id = await boxes.first.get_attribute("id")
                lbl_loc = page.locator(f"label[for='{box_id}']").first if box_id else None
                if lbl_loc and await lbl_loc.count() > 0:
                    await lbl_loc.click(timeout=2000)
                else:
                    await boxes.first.check(force=True, timeout=2000)
                print("  ✅ Checked fallback checkbox in required group")
        except Exception:
            pass


async def fill_all_textareas(page, job: dict, profile: dict, answers: list):
    """Fill visible empty textareas with question-specific or pre-drafted responses without spamming duplicates."""
    textareas = page.locator("textarea")
    count = await textareas.count()
    used_cover = False
    for i in range(count):
        ta = textareas.nth(i)
        try:
            if not await ta.is_visible():
                continue
            existing = (await ta.input_value()).strip()
            if existing:
                continue

            q_label = await ta.evaluate(
                """(el) => {
                    const container = el.closest('[class*="field"], [class*="question"], fieldset, div');
                    const lbl = container ? container.querySelector('label, legend, [class*="title"], h4, p') : null;
                    return (lbl ? lbl.innerText : (el.getAttribute('aria-label') || '')).trim();
                }"""
            )
            ql = q_label.lower()
            if not used_cover and answers and ("cover" in ql or "additional" in ql or not ql):
                text = answers[0].get("answer", "")
                used_cover = True
            else:
                text = _ask_groq_text(q_label or "Why are you interested in this role?", job, profile)

            if text:
                await ta.fill(text, timeout=3000)
                print(f"  ✅ Filled textarea '{(q_label or 'Question')[:40]}'")
        except Exception:
            pass


async def _follow_outbound_apply(page, url: str):
    """If landing on an aggregator listing page, follow its outbound apply link if present."""
    lower = url.lower()
    if "remoteok.com" in lower:
        selector = "a.action-apply, a[href*='/l/']"
    elif "stripe.com" in lower:
        selector = "a[href*='greenhouse.io'], a[href*='/careers/listing/'], a[href*='/jobs/listing/'], a:has-text('Apply')"
    elif "remotive.com" in lower or "himalayas.app" in lower or "arbeitnow.com" in lower:
        selector = "a:has-text('Apply'), a[href*='greenhouse.io'], a[href*='lever.co'], a[href*='ashbyhq.com']"
    else:
        return

    try:
        apply_link = page.locator(selector).first
        if await apply_link.count() > 0:
            href = await apply_link.get_attribute("href")
            if href and not href.startswith("#"):
                if href.startswith("/"):
                    href = urljoin(url, href)
                print(f"  ↪️ Following outbound apply link: {href}")
                await page.goto(href, timeout=60000, wait_until="domcontentloaded")
                await page.wait_for_timeout(2500)
    except Exception:
        pass


async def submit_one(job):
    profile = load_profile()
    full_name = profile.get("name", "Ayush Saraswat")
    first_name = profile.get("first_name", "Ayush")
    last_name = profile.get("last_name", "Saraswat")
    email = profile.get("email", "ayushsaraswat861@gmail.com")
    phone = profile.get("phone", "+919555171241")
    links = profile.get("links") or {}
    linkedin_url = links.get("linkedin", "https://www.linkedin.com/in/ayush-saraswat/")
    github_url = links.get("github", "https://github.com/ayush5002466")
    portfolio_url = links.get("portfolio", "")

    con = get_db()
    attempt = (job["attempt"] or 0) + 1
    print(f"\n🌐 Opening browser for {job['company']} ({job['title']}) [attempt {attempt}]...")
    update_status(con, job["job_id"], "IN_PROGRESS", attempt=attempt, event_note="Browser auto-apply started", event_source="submit_universal")

    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    Path("screenshots").mkdir(exist_ok=True)
    shot_path = f"screenshots/{job['job_id']}_{ts}"
    resume_file = "Ayush_Saraswat_resume.pdf"
    answers = json.loads(job["draft_answers"] or "[]")
    job_dict = {"title": job["title"], "company": job["company"], "url": job["url"]}

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()

        try:
            await page.goto(job["url"], timeout=90000, wait_until="domcontentloaded")
            try:
                await page.wait_for_load_state("networkidle", timeout=8000)
            except Exception:
                pass
            await page.wait_for_timeout(2000)
            await _follow_outbound_apply(page, job["url"])

            # Handle job-detail landing pages that require clicking "Apply" / "Apply now" / "I'm interested" before showing form
            try:
                has_direct_form = (await page.locator("input[type='file'], input[name='email'], input[id*='first_name']").count()) > 0
                if not has_direct_form:
                    for apply_txt in ("I'm interested", "Apply now", "Apply for this job", "Apply for this role", "Apply"):
                        abtn = page.locator(f"a:has-text('{apply_txt}'), button:has-text('{apply_txt}')").first
                        if await abtn.count() > 0 and await abtn.is_visible():
                            href = await abtn.get_attribute("href")
                            if href and not href.startswith("#") and not href.startswith("javascript"):
                                await page.goto(urljoin(page.url, href), timeout=60000, wait_until="domcontentloaded")
                            else:
                                await abtn.click(timeout=5000)
                            await page.wait_for_timeout(2500)
                            break
            except Exception:
                pass

            # If a company careers page embeds Greenhouse in an iframe (e.g., Stripe), open the iframe URL directly.
            gh_iframe = page.locator("iframe[src*='greenhouse.io']").first
            if await gh_iframe.count() > 0:
                iframe_src = await gh_iframe.get_attribute("src")
                if iframe_src:
                    print(f"  ↪️ Navigating into embedded Greenhouse form: {iframe_src}")
                    await page.goto(iframe_src, timeout=60000, wait_until="domcontentloaded")
                    await page.wait_for_timeout(2000)

            try:
                await page.wait_for_selector(
                    "input[type='file'], button[type='submit'], input[name='email'], input[id*='first_name']",
                    timeout=15000,
                )
            except Exception:
                pass

            current_url = page.url.lower()
            is_lever = "lever.co" in current_url
            is_ashby = "ashbyhq.com" in current_url

            submit_btn = page.locator("button[type='submit'], input[type='submit']").first
            if await submit_btn.count() == 0:
                submit_btn = page.get_by_role("button", name="Submit application", exact=False).first

            has_form = (
                (await submit_btn.count() > 0)
                or (await page.locator("input[type='file'], input[name='email']").count() > 0)
                or (await page.get_by_label("First Name", exact=False).count() > 0)
            )

            if not has_form:
                body_low = (await page.content()).lower()
                if any(p in body_low for p in ("couldn't find that job", "could not find that job", "no longer open", "no longer accepting", "job has been filled", "position has been closed")):
                    print("  🧹 Posting is closed/expired; marking REJECTED.")
                    update_status(con, job["job_id"], "REJECTED", rationale="Closed or expired on ATS board.")
                    return
                agg_hosts = ("weworkremotely.com", "jobicy.com", "remotive.com", "arbeitnow.com", "himalayas.app", "remoteok.com")
                next_st = "APPLY_ON_SITE" if any(h in job["url"].lower() for h in agg_hosts) else "UNSUPPORTED_FORM"
                print(f"  ⏭️ Page does not expose a supported application form ({next_st}).")
                await page.screenshot(path=f"{shot_path}_unsupported.png", full_page=True)
                update_status(
                    con,
                    job["job_id"],
                    next_st,
                    attempt=attempt,
                    screenshot_path=f"{shot_path}_unsupported.png",
                )
                return

            print("  -> Filling candidate fields...")
            if is_lever:
                await safe_fill_selector(page, "input[name='name']", full_name, "Full name")
                await safe_fill_selector(page, "input[name='email']", email, "Email")
                await safe_fill_selector(page, "input[name='phone']", phone, "Phone")
                await safe_fill_selector(page, "input[name='urls[LinkedIn]']", linkedin_url, "LinkedIn")
                await safe_fill_selector(page, "input[name='urls[GitHub]']", github_url, "GitHub")
                await safe_fill_selector(page, "input[name='urls[Portfolio]']", portfolio_url, "Portfolio")
            elif is_ashby:
                if not await safe_fill_selector(page, "input[name='_systemfield_name']", full_name, "Name"):
                    await safe_fill(page, "Name", full_name)
                if not await safe_fill_selector(page, "input[name='_systemfield_email']", email, "Email"):
                    await safe_fill(page, "Email", email)
                await safe_fill(page, "Phone", phone)
                await safe_fill(page, "LinkedIn", linkedin_url)
                await safe_fill(page, "GitHub", github_url)
                await safe_fill(page, "Portfolio", portfolio_url)
                await safe_fill(page, "Website", portfolio_url)
            else:
                await safe_fill(page, "First Name", first_name)
                await safe_fill(page, "Last Name", last_name)
                await safe_fill(page, "Email", email)
                await safe_fill(page, "Phone", phone)
                await safe_fill(page, "LinkedIn", linkedin_url)
                await safe_fill(page, "Github", github_url)
                await safe_fill(page, "Website", portfolio_url)
                await safe_fill(page, "Other Website", portfolio_url)

            await fill_location(page)

            if os.path.exists(resume_file):
                print("  -> Uploading resume...")
                try:
                    file_inputs = page.locator("input[type='file']")
                    if await file_inputs.count() > 0:
                        await file_inputs.first.set_input_files(resume_file)
                        print("  ✅ Resume uploaded.")
                    else:
                        async with page.expect_file_chooser() as fc_info:
                            await page.get_by_role("button", name="Attach", exact=True).first.click(timeout=5000)
                        file_chooser = await fc_info.value
                        await file_chooser.set_files(resume_file)
                        print("  ✅ Resume uploaded.")
                except Exception:
                    print("  ⚠️ Resume upload failed.")

            if not is_lever and not is_ashby:
                await fill_education_if_present(page)

            await solve_remaining_dropdowns(page, job_dict, profile)
            await fill_radios_and_yesno(page, job_dict, profile)
            await fill_remaining_text_inputs(page, job_dict, profile)
            await fill_required_checkboxes(page)
            await fill_all_textareas(page, job_dict, profile, answers)

            for cookie_txt in ("Reject all", "Accept all", "Accept cookies"):
                try:
                    cbtn = page.get_by_role("button", name=cookie_txt, exact=False).first
                    if await cbtn.count() > 0 and await cbtn.is_visible():
                        await cbtn.click(timeout=1500)
                        break
                except Exception:
                    pass

            print("  -> Clicking Submit Button...")
            try:
                await submit_btn.scroll_into_view_if_needed()
                await submit_btn.click(timeout=12000)
                print("  🚀 Clicked Submit!")

                await page.wait_for_timeout(5000)
                page_content = await page.content()

                if "Security code" in page_content or "verification code" in page_content.lower():
                    print("\n🚨 OTP REQUIRED! Fetching from Gmail...")
                    otp_code = get_otp()

                    if otp_code:
                        print(f"  ✅ Found OTP: {otp_code}")
                        inputs = page.locator("input[type='text'], input[type='tel']")
                        for i, char in enumerate(otp_code):
                            if i < await inputs.count():
                                await inputs.nth(i).fill(char)
                                await page.wait_for_timeout(100)

                        await submit_btn.click()
                        await page.wait_for_timeout(5000)
                        print("  🚀 Submitted OTP!")
                    else:
                        print("  ❌ Could not fetch OTP.")
                        update_status(con, job["job_id"], "FAILED_OTP", attempt=attempt)
                        return

                lower_content = (await page.content()).lower()
                plain_content = re.sub(r"<[^>]+>", " ", lower_content)
                success_phrases = (
                    "thank you for applying",
                    "thanks for applying",
                    "application has been submitted",
                    "application submitted",
                    "received your application",
                    "we have received your application",
                    "your application has been received",
                    "application confirmation",
                )
                if any(phrase in plain_content for phrase in success_phrases):
                    tid_m = re.search(r"(?:confirmation|reference|application|tracking)\s*(?:id|number|#|code)\s*[:#-]?\s*([a-z0-9-]{5,24})", plain_content, re.I)
                    tracking_note = f"Verified submission (Tracking ID: {tid_m.group(1).upper()})" if tid_m else "Verified confirmation page"
                    print(f"  ✅ {tracking_note}!")
                    await page.screenshot(path=f"{shot_path}_submitted.png", full_page=True)
                    update_status(
                        con,
                        job["job_id"],
                        "SUBMITTED",
                        attempt=attempt,
                        screenshot_path=f"{shot_path}_submitted.png",
                        rationale=tracking_note,
                        event_note=tracking_note,
                        event_source="submit_universal",
                    )
                elif await page.locator("iframe[src*='hcaptcha'], iframe[title*='hCaptcha'], iframe[src*='recaptcha']").count() > 0:
                    print("  🛑 CAPTCHA challenge detected; marking NEEDS_MANUAL_CAPTCHA.")
                    await page.screenshot(path=f"{shot_path}_captcha.png", full_page=True)
                    update_status(
                        con,
                        job["job_id"],
                        "NEEDS_MANUAL_CAPTCHA",
                        attempt=attempt,
                        screenshot_path=f"{shot_path}_captcha.png",
                        rationale="CAPTCHA challenge shown; open URL in your browser to submit manually.",
                    )
                else:
                    validation_errors = await page.locator("[class*='error'], [role='alert']").all_inner_texts()
                    err_summary = "; ".join(t.strip() for t in validation_errors if t.strip())[:300]
                    if err_summary:
                        print(f"  ⚠️ Validation errors on page: {err_summary}")
                    else:
                        print("  ⚠️ Could not confirm success. Check screenshot.")
                    await page.screenshot(path=f"{shot_path}_unknown.png", full_page=True)
                    update_status(
                        con,
                        job["job_id"],
                        "UNKNOWN",
                        attempt=attempt,
                        screenshot_path=f"{shot_path}_unknown.png",
                        rationale=f"Submit unconfirmed: {err_summary}" if err_summary else job["rationale"],
                    )

            except Exception as e:
                print(f"  ❌ Could not click submit: {e}")
                try:
                    await page.screenshot(path=f"{shot_path}_error.png", full_page=True)
                except Exception:
                    pass
                next_status = "FAILED_SUBMIT" if attempt >= 2 else "AWAITING_APPROVAL"
                update_status(con, job["job_id"], next_status, attempt=attempt, screenshot_path=f"{shot_path}_error.png")

        except Exception as e:
            print(f"  ❌ Major error: {e}")
            try:
                await page.screenshot(path=f"{shot_path}_error.png", full_page=True)
            except Exception:
                pass
            next_status = "FAILED_SUBMIT" if attempt >= 2 else "AWAITING_APPROVAL"
            update_status(con, job["job_id"], next_status, attempt=attempt, screenshot_path=f"{shot_path}_error.png")
        finally:
            await browser.close()
            try:
                con.close()
            except Exception:
                pass


async def main():
    con = get_db()
    try:
        captcha_companies = {
            r[0].strip().lower()
            for r in con.execute(
                """SELECT company FROM applications
                   WHERE status='NEEDS_MANUAL_CAPTCHA'
                   GROUP BY company
                   HAVING COUNT(*) >= 2"""
            ).fetchall()
            if r[0]
        }
        rows = con.execute(
            """SELECT * FROM applications
               WHERE status='AWAITING_APPROVAL'
               ORDER BY CASE
                   WHEN published_at IS NOT NULL AND published_at != '' THEN 0
                   ELSE 1
               END,
               CASE company_priority
                   WHEN 'P0' THEN 0
                   WHEN 'P1' THEN 1
                   WHEN 'P2' THEN 2
                   WHEN 'P3' THEN 3
                   ELSE 4
               END,
               CASE
                   WHEN url LIKE '%jobs.ashbyhq.com%' THEN 0
                   WHEN url LIKE '%greenhouse.io%' THEN 1
                   WHEN url LIKE '%jobs.lever.co%' THEN 2
                   WHEN url LIKE '%smartrecruiters.com%' THEN 3
                   ELSE 4
               END, attempt ASC, score DESC, id DESC"""
        ).fetchall()
    finally:
        con.close()

    if not rows:
        print("No jobs in AWAITING_APPROVAL.")
        return

    # Deduplicate by company (1 per company per batch) and skip companies with >=2 CAPTCHA hits.
    seen_companies = set()
    batch = []
    for row in rows:
        company_key = (row["company"] or "").strip().lower()
        if company_key in seen_companies or company_key in captcha_companies:
            continue
        seen_companies.add(company_key)
        batch.append(row)
        if len(batch) >= 25:
            break

    if not batch:
        print("Only CAPTCHA-blocked companies remain in AWAITING_APPROVAL.")
        return

    print(f"Submitting batch of {len(batch)} unique companies (skipping {len(captcha_companies)} CAPTCHA-gated companies)...")
    for job in batch:
        await submit_one(job)


if __name__ == "__main__":
    asyncio.run(main())
