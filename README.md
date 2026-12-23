# CareerOS — Autonomous 24×7 AI Career, Referral & Application Agent

An autonomous engineering career operating system that discovers India & global-remote early-career and internship roles across Big MNC career portals (`Microsoft`, `NVIDIA`, `Qualcomm`, `PayPal`, `Google`, `Amazon`, `Oracle`, `Nokia`, `Cisco`, `Salesforce`, `Adobe`, `Mastercard`, `Barclays`, `HP`, `Ericsson`, `Snowflake`, `GitLab`, `Stripe`, etc.) via a declarative company registry, prioritizes first-24h openings, submits supported ATS forms headlessly, conducts 24×7 paced HR/CEO/Hiring-Manager referral outreach, classifies incoming Gmail responses into 11 categories, and exposes live operational telemetry on Streamlit Cloud.

## Architecture

```text
companies_registry.json ──▶ discover.py (19 adapters + integration_health)
                                │
                                ▼
    worker.py (crash-isolated stages + agent_runs telemetry + 21d expiry)
       ├──▶ score.py (First-24h Strike boost + MNC weighting) ──▶ answer.py (Groq)
       ├──▶ submit_universal.py (Playwright + strict tracking ID verification + IMAP OTP)
       ├──▶ cold_outreach.py (MX check, opt-out shield, warm referrals, 7d single follow-up, 10/day)
       ├──▶ knowledge.py (11-class Gmail AI, lifecycle transitions, approval drafts, strategic plan)
       └──▶ view_drafts.py (CareerOS Dashboard) + notify.py + extension/ (duplicate & field guard)
```

## Key Files

| File | Purpose |
| :--- | :--- |
| [companies_registry.json](companies_registry.json) | Declarative configuration for 130+ Eightfold, Workday, Oracle HCM, SmartRecruiters, Greenhouse, Ashby, and Lever integrations. |
| [discover.py](discover.py) | Registry-driven discovery across Eightfold (`Microsoft`, `NVIDIA`, `Qualcomm`, `PayPal`, `Ericsson`, `Amdocs`), Google Careers, Amazon, Oracle, Nokia, Workday, SmartRecruiters, ATS boards, and Indian job portals; logs `integration_health`. |
| [db.py](db.py) | SQLite schema with full lifecycle tracking (`applications`, `application_events`, `cold_emails`, `company_knowledge`, `knowledge_facts`, `decision_log`, `integration_health`, `agent_runs`, `email_optouts`, `gmail_responses`). |
| [score.py](score.py) | Rule-based eligibility scoring with First-24h Strike (`+7`), Big MNC (`+4`), Web/Backend/Java/Spring stack matching, and 21-day expiration filtering. |
| [submit_universal.py](submit_universal.py) | Playwright auto-submit engine with `IN_PROGRESS` lock/crash recovery, confirmation-phrase & tracking ID verification, CAPTCHA detection, and Gmail IMAP OTP entry. |
| [cold_outreach.py](cold_outreach.py) | 24×7 HR/Hiring-Manager/CEO outreach with DNS MX verification, `email_optouts` suppression, 1-week single follow-up (`10/day`, `2/run`), and warm referral pitches grounded in open roles & GitHub projects. |
| [knowledge.py](knowledge.py) | 11-class Gmail IMAP classifier (`INTERVIEW_INVITE`, `ASSESSMENT_INVITE`, `REFERRAL_OFFERED`, `APPLICATION_ACKNOWLEDGEMENT`, `UNSUBSCRIBE_OPTOUT`, etc.), automatic application stage updates, human-approval reply drafting, and `generate_strategic_brief`. |
| [notify.py](notify.py) | Sends Gmail alerts for fresh `<24h` Big MNC matches and urgent interview/assessment recruiter responses. |
| [worker.py](worker.py) | Resilient orchestrator via `.github/workflows/agent.yml` with isolated per-step exception handling, `agent_runs` telemetry, and `extension_jobs.json` export. |
| [view_drafts.py](view_drafts.py) | CareerOS operational Streamlit Cloud dashboard (`Strike Hub`, `Apply Studio`, `Referral & Outreach`, `Knowledge Brain`, `Toolkit & Sync`). |
| [extension/](extension/) | Manifest V3 Chrome/Edge extension with autofill, PDF attach, duplicate-submission prevention, unsupported required field warnings, and GitHub status sync. |
| [tests/test_careeros.py](tests/test_careeros.py) | Automated unit tests for registry, scoring/expiry, opt-out protection, Gmail classification, and lifecycle recovery. |

## Environment Variables & Secrets

- **GitHub Actions Repository Secrets (`.github/workflows/agent.yml`):**
  - `GROQ_API_KEY`: Groq LLM drafting & strategic reasoning fallback
  - `GMAIL_USER` & `GMAIL_APP_PASSWORD`: Gmail IMAP inbox monitoring/OTP reader, alerts, and 24×7 outreach (`COLD_EMAIL_DAILY_LIMIT` optional, default `10`)
- **Streamlit Cloud Secrets:**
  - `GITHUB_TOKEN`: Personal Access Token (`repo` scope) to sync `data/manual_overrides.json` & `data/manual_cold_contacts.json`
- **Desktop Extension (`extension/`):** Load unpacked in Chrome/Edge (`chrome://extensions`) and set `GITHUB_TOKEN` under Cross-Device Sync.
