# AI Job Agent & 24×7 Cold Outreach Platform

An automated end-to-end engineering career pipeline that discovers early-career & internship openings across global MNC portals and developer boards, scores stack alignment, drafts grounded cover letters, auto-submits supported ATS forms, executes 24×7 paced HR cold outreach with resume attachment, and stays synced across Laptop, Mobile (`Lemur` / `Streamlit`), and GitHub Actions.

## Architecture

```text
discover.py ──▶ worker.py (cleanup & filter) ──▶ score.py ──▶ answer.py (Groq)
                                                      │
        ┌─────────────────────────────────────────────┼───────────────────────────────┐
        ▼                                             ▼                               ▼
submit_universal.py                         APPLY_ON_SITE / CAPTCHA          cold_outreach.py
(Playwright headless on                    (Extension + Cross-Device         (Public HR finder +
 non-CAPTCHA Ashby + IMAP OTP)              manual_overrides.json sync)       Gmail PDF drip 24×7)
        │                                             │                               │
        └─────────────────────────────────────────────┴───────────────────────────────┘
                                                      ▼
                              view_drafts.py (Streamlit Dashboard) + notify.py
```

## Key Modules

| File | Purpose |
| :--- | :--- |
| [discover.py](discover.py) | Fetches jobs from Amazon, Oracle Cloud, Cisco/Salesforce/Adobe Workday, Atlassian, SmartRecruiters (`country=in`), Greenhouse, Ashby, Lever, JobSpy, Wellfound, Foundit, Internshala, Unstop, Cutshort, Freshersworld, and remote boards. |
| [score.py](score.py) | Deterministic rule-based scoring (`85` early-career/intern match, stack overlap `55–80`, strict foreign-onsite & 3+ yr rejections). |
| [answer.py](answer.py) | Generates concise, resume-grounded cover letters via Groq with deterministic fallbacks. |
| [submit_universal.py](submit_universal.py) | Playwright form filler handling Ashby submissions, custom questions, resume uploads, and Gmail IMAP OTP verification ([otp_reader.py](otp_reader.py)). |
| [cold_outreach.py](cold_outreach.py) | Automatically discovers public HR/recruiting emails (MNC career pages, Greenhouse/Ashby/Lever JDs, HN Who's Hiring, vetted DB JDs), verifies DNS, and sends paced outreach with `Ayush_Saraswat_resume.pdf` attached (`20/day` cap). |
| [knowledge.py](knowledge.py) | Knowledge-Based Agent engine storing `company_knowledge`, symbolic `knowledge_facts`, Gmail IMAP reply/bounce learning, forward-chaining routing/outreach reasoning, and `decision_log`. |
| [notify.py](notify.py) | Sends Gmail alert digests for newly discovered Big MNC & high-score (`≥ 80`) opportunities. |
| [worker.py](worker.py) | Main orchestrator run every 10 minutes via `.github/workflows/agent.yml`. |
| [view_drafts.py](view_drafts.py) | Streamlit Cloud dashboard (`Career Automation Hub`) with analytics, skill-gap matching, quick-copy profile, cold outreach logs, and cross-device override sync. |
| [extension/](extension/) | Manifest V3 Chrome/Edge/Android (`Lemur`) extension for 1-click autofill, PDF attachment, and live GitHub `SUBMITTED` sync. |

## Cross-Device Sync & Secrets

Configure these secrets to enable full 24×7 automation and Laptop ↔ Phone sync:

- **GitHub Actions Repository Secrets (`.github/workflows/agent.yml`):**
  - `GROQ_API_KEY` — LLM drafting & custom form Q&A
  - `GMAIL_USER` & `GMAIL_APP_PASSWORD` — Gmail IMAP OTP reader, job alerts, and 24×7 cold email drip
- **Streamlit Cloud Secrets (`GITHUB_TOKEN`):** Personal Access Token (`repo` scope) so `Mark Submitted` / `Closed` actions persist to `data/manual_overrides.json`.
- **Browser Extension (`extension/`):** Load unpacked in `chrome://extensions` / `edge://extensions` (or `Lemur Browser` on Android) and save the same `GITHUB_TOKEN` under **Cross-Device Sync**.
