# Job Search Agent

A personal, local-first agent for entry-level U.S. finance and consulting roles. It runs only on your Mac, finds jobs every day, labels international-student eligibility with quoted evidence, prepares applications ahead of time, drafts truthful cover letters, and updates your tracker from Gmail. **It never submits an application, sends a message, accepts terms, or pays for anything.** You do those yourself.

Design proposal: see the project doc ("Job-search agent: design proposal").

## What's in this MVP

| Area | What works now |
| --- | --- |
| Profile | Upload resume, transcript, LinkedIn export (.zip), other documents. Claude extracts facts; each starts as *needs confirmation*. Conflicts are shown side by side. Full change history. |
| Discovery | Daily pull from public Greenhouse, Lever and Ashby job boards for ~80 seeded employers (auto-matched on first run) plus any you add by pasting a careers link. U.S.-only, entry-level, finance/consulting title filters. Dedupe across sources, prefers direct employer links. |
| Eligibility | *Eligible / Ineligible / Needs verification*, always with the quoted sentence and source link. Rules first; Claude only when rules are unsure, and its quote must appear verbatim in the posting. |
| Flags | Senior, expired, commission-only, suspicious, non-U.S. |
| Daily list | Up to 100 jobs, eligible first, ranked by an explainable fit score. Notification when ready (once per day). CSV export. |
| To-do and prefill | Adding a job prepares the application: for Greenhouse jobs, the employer's real form questions; otherwise standard fields. Values come only from confirmed facts and approved answers. Unknown questions are listed for you. EEO questions are never auto-filled. A cover-letter draft is generated in the background. |
| Answer library | Your corrections can be saved as default, role-specific, company-specific or one-time. |
| Cover letters | Each sentence must cite a confirmed fact; unsupported sentences are flagged and block approval until edited or accepted. Versioned; download as .docx. |
| Tracker | 10 statuses, history, duplicate and related-role warnings, follow-up dates, CSV export. |
| Gmail | Read-only. Scans at 12:00 AM America/Indiana/Indianapolis (and catches up if the Mac was off). Clear rejections, interviews, assessments, offers and confirmations update the tracker; anything ambiguous goes to a review queue. Only a short summary and a link to the message are stored. |
| Security | Keys in macOS Keychain; sensitive fields encrypted (Fernet); optional SQLCipher whole-DB encryption; localhost-only API with host/origin checks; hash-chained audit log; redacted logs; approval gate for irreversible actions; export and delete-all. |

Not yet (Phase 2+): the Chrome extension that fills forms in place, Workday and other non-API career sites, parsing job lists out of LinkedIn/Indeed/Handshake alert emails (today it only picks up Greenhouse/Lever/Ashby links from them), Outlook.

## Platform rules this respects

LinkedIn, Indeed and Handshake prohibit automated scraping, so the agent does not crawl them. Use your LinkedIn data export for your profile, and their job-alert emails (read via Gmail) for leads. The agent does not bypass CAPTCHAs, logins or identity checks.

## Setup on your Mac

Requirements: Python 3.11+ and Node.js 20+ (`brew install python node`).

```bash
git clone https://github.com/bansaludit90/job-search-agent.git
cd job-search-agent
./scripts/setup_mac.sh      # installs, builds the dashboard, runs tests
./scripts/start.sh          # opens http://127.0.0.1:8765
./scripts/install_launch_agent.sh   # optional: run in the background at login (needed for the 12 AM scan)
```

### Connect Claude

Connections → Claude → paste an Anthropic API key (from console.anthropic.com → API keys). It is stored in your Keychain. Default model: `claude-opus-5-5`; change with `JOBAGENT_LLM_MODEL`.

### Connect Gmail (read-only, about 5 minutes, one time)

Google requires you to create your own OAuth client for a personal app:

1. Go to https://console.cloud.google.com/ → create a project (e.g. "Job Agent").
2. APIs & Services → Library → enable **Gmail API**.
3. APIs & Services → OAuth consent screen (Google Auth Platform) → User type **External** → fill app name and your email → Audience: add your Gmail address as a **test user**. Leave it in **Testing**.
4. Data access / Scopes → add `https://www.googleapis.com/auth/gmail.readonly`.
5. Clients → Create client → Application type **Desktop app** → Create → **Download JSON**.
6. Dashboard → Connections → Gmail → upload that JSON → **Connect Gmail** and approve in the browser.

In Testing mode Google ends the sign-in 7 days after consent. The Connections screen shows the expiry; click Connect Gmail again when it passes. Disconnect revokes the token at Google and deletes it from the Keychain.

## Using it

1. **Profile & answers**: upload your resume and LinkedIn export, confirm the extracted facts, set work authorization, and add answers to common questions (sponsorship, relocation, start date).
2. **Preferences**: states, work mode, minimum pay, discovery time. Add employers by pasting a Greenhouse/Lever/Ashby careers link.
3. **Today's jobs**: click a row for evidence and requirements; **Add to to-do** prepares the application.
4. **Review queue**: open the prepared application, answer what's missing, edit and approve the cover letter, then open the employer's site and submit yourself. Click **I submitted it** to update the tracker.

## Development

```bash
. .venv/bin/activate
cd backend && python -m pytest -q        # backend tests
cd frontend && npm run dev                # dashboard with hot reload on :5173 (proxies /api)
```

Swappable parts: LLM (`backend/app/llm/`), job sources (`backend/app/sources/`), email (`backend/app/mail/`), database (SQLAlchemy; `backend/app/db.py`).

Data lives in `~/Library/Application Support/JobAgent/` (override with `JOBAGENT_HOME`).
