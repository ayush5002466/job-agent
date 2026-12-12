import asyncio
import datetime
import json
import os
from pathlib import Path
from playwright.async_api import async_playwright
from db import get_db, update_status
from job_utils import load_profile
from otp_reader import get_otp


async def safe_fill(page, label: str, text: str) -> bool:
    try:
        await page.get_by_label(label, exact=False).first.fill(text, timeout=2500)
        print(f"  ✅ Filled '{label}'")
        return True
    except Exception:
        return False


async def safe_fill_selector(page, selector: str, text: str, label: str) -> bool:
    try:
        loc = page.locator(selector).first
        if await loc.count() > 0:
            await loc.fill(text, timeout=2500)
            print(f"  ✅ Filled '{label}'")
            return True
    except Exception:
        pass
    return False


async def force_dropdown(page, question_part: str, option_text: str):
    try:
        q_element = page.get_by_text(question_part, exact=False).first
        parent = q_element.locator(
            "xpath=ancestor::div[contains(@class, 'application-question') or contains(@class, 'field')]"
        ).first
        if await parent.count() == 0:
            parent = q_element.locator("xpath=..").first
        dropdown = parent.locator("div[role='combobox'], input[role='combobox']").first
        await dropdown.click(timeout=4000)
        await page.wait_for_timeout(600)
        await page.keyboard.type(option_text, delay=80)
        await page.wait_for_timeout(400)
        await page.keyboard.press("Enter")
        print(f"  ✅ Selected '{option_text}' for '{question_part[:25]}...'")
    except Exception:
        pass


async def _follow_outbound_apply(page, url: str):
    """If landing on an aggregator listing page, follow its outbound apply link if present."""
    lower = url.lower()
    if "remoteok.com" in lower:
        selector = "a.action-apply, a[href*='/l/']"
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
                    from urllib.parse import urljoin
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
    github_url = links.get("github", "")
    portfolio_url = links.get("portfolio", "")

    con = get_db()
    attempt = (job["attempt"] or 0) + 1
    print(f"\n🌐 Opening browser for {job['company']} ({job['title']}) [attempt {attempt}]...")

    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    Path("screenshots").mkdir(exist_ok=True)
    shot_path = f"screenshots/{job['job_id']}_{ts}"
    resume_file = "Ayush_Saraswat_resume.pdf"
    answers = json.loads(job["draft_answers"] or "[]")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()

        try:
            await page.goto(job["url"], timeout=90000, wait_until="domcontentloaded")
            await page.wait_for_timeout(3000)
            await _follow_outbound_apply(page, job["url"])

            current_url = page.url.lower()
            is_lever = "lever.co" in current_url
            is_ashby = "ashbyhq.com" in current_url

            submit_btn = page.get_by_role("button", name="Submit application", exact=False).first
            if await submit_btn.count() == 0:
                submit_btn = page.locator("button[type='submit']").first

            has_form = (
                (await submit_btn.count() > 0)
                or (await page.locator("input[type='file'], input[name='email']").count() > 0)
                or (await page.get_by_label("First Name", exact=False).count() > 0)
            )

            if not has_form:
                print("  ⏭️ Page does not expose a supported application form.")
                await page.screenshot(path=f"{shot_path}_unsupported.png", full_page=True)
                update_status(
                    con,
                    job["job_id"],
                    "UNSUPPORTED_FORM",
                    attempt=attempt,
                    screenshot_path=f"{shot_path}_unsupported.png",
                )
                return

            print("  -> Filling candidate fields...")
            if is_lever:
                await safe_fill_selector(page, "input[name='name']", full_name, "Full name")
                await safe_fill_selector(page, "input[name='email']", email, "Email")
                await safe_fill_selector(page, "input[name='phone']", phone, "Phone")
                await safe_fill_selector(page, "input[name='urls[GitHub]']", github_url, "GitHub")
                await safe_fill_selector(page, "input[name='urls[Portfolio]']", portfolio_url, "Portfolio")
            elif is_ashby:
                if not await safe_fill_selector(page, "input[name='_systemfield_name']", full_name, "Name"):
                    await safe_fill(page, "Name", full_name)
                if not await safe_fill_selector(page, "input[name='_systemfield_email']", email, "Email"):
                    await safe_fill(page, "Email", email)
                await safe_fill(page, "Phone", phone)
                await safe_fill(page, "GitHub", github_url)
                await safe_fill(page, "Portfolio", portfolio_url)
            else:
                await safe_fill(page, "First Name", first_name)
                await safe_fill(page, "Last Name", last_name)
                await safe_fill(page, "Email", email)
                await safe_fill(page, "Phone", phone)
                await safe_fill(page, "GitHub", github_url)
                await safe_fill(page, "Portfolio", portfolio_url)

            # Location field (Greenhouse / Lever / Ashby)
            try:
                loc = page.get_by_label("Location", exact=False).first
                if await loc.count() > 0:
                    await loc.click()
                    await loc.fill("Kanpur, India")
                    await page.wait_for_timeout(1200)
                    suggestion = page.locator(".pac-item").first
                    if await suggestion.count() > 0:
                        await suggestion.click()
                    else:
                        await loc.press("ArrowDown")
                        await loc.press("Enter")
                    print("  ✅ Location filled.")
            except Exception:
                pass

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
                print("  -> Filling Greenhouse dropdowns...")
                await force_dropdown(page, "Are you open to working in person", "Yes")
                await force_dropdown(page, "Are you currently bound by any agreements", "No")
                await force_dropdown(page, "Are you legally authorized to work", "Yes")
                await force_dropdown(page, "Will you now or in the future require company sponsorship", "Yes")

            print("  -> Filling custom text questions...")
            textareas = page.locator("textarea")
            textarea_count = await textareas.count()
            for i, a in enumerate(answers):
                if i < textarea_count:
                    try:
                        await textareas.nth(i).fill(a["answer"], timeout=3000)
                    except Exception:
                        pass

            print("  -> Clicking Submit Button...")
            try:
                await submit_btn.click(timeout=5000)
                print("  🚀 Clicked Submit!")

                await page.wait_for_timeout(4000)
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
                success_phrases = (
                    "thank you",
                    "application has been submitted",
                    "application submitted",
                    "received your application",
                )
                if any(phrase in lower_content for phrase in success_phrases):
                    print("  ✅ Submitted successfully!")
                    await page.screenshot(path=f"{shot_path}_submitted.png", full_page=True)
                    update_status(
                        con,
                        job["job_id"],
                        "SUBMITTED",
                        attempt=attempt,
                        screenshot_path=f"{shot_path}_submitted.png",
                    )
                else:
                    print("  ⚠️ Could not confirm success. Check screenshot.")
                    await page.screenshot(path=f"{shot_path}_unknown.png", full_page=True)
                    update_status(
                        con,
                        job["job_id"],
                        "UNKNOWN",
                        attempt=attempt,
                        screenshot_path=f"{shot_path}_unknown.png",
                    )

            except Exception as e:
                print(f"  ❌ Could not click submit: {e}")
                next_status = "FAILED_SUBMIT" if attempt >= 2 else "AWAITING_APPROVAL"
                update_status(con, job["job_id"], next_status, attempt=attempt)

        except Exception as e:
            print(f"  ❌ Major error: {e}")
            next_status = "FAILED_SUBMIT" if attempt >= 2 else "AWAITING_APPROVAL"
            update_status(con, job["job_id"], next_status, attempt=attempt)
        finally:
            await browser.close()


async def main():
    con = get_db()
    jobs = con.execute(
        """SELECT * FROM applications
           WHERE status='AWAITING_APPROVAL'
           ORDER BY CASE
               WHEN url LIKE '%greenhouse.io%' OR url LIKE '%jobs.lever.co%' OR url LIKE '%jobs.ashbyhq.com%' THEN 0
               ELSE 1
           END, attempt ASC, score DESC, id ASC
           LIMIT 10"""
    ).fetchall()
    if not jobs:
        print("No jobs in AWAITING_APPROVAL.")
        return
    for job in jobs:
        await submit_one(job)


if __name__ == "__main__":
    asyncio.run(main())
