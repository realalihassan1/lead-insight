# ONEXA CRM — Lead Management & Email Automation

Next.js + FastAPI version of the original Streamlit app. The Python business
logic (Foursquare search, website scraping, scoring, proposal engine, Gemini
prompts, SQLite, Excel export, SMTP) is the original code, served through a
REST API.

```
onexa-crm/
├── backend/                FastAPI + the original Python modules
│   ├── api/                main.py (routes), schemas.py, jobs.py (background jobs)
│   ├── pipeline.py         FIND / QUALIFY / SEND logic, moved from app.py
│   ├── services_catalog.py official services + autocomplete + counties
│   ├── providers/          Foursquare, OpenStreetMap (Overpass) and Overture adapters
│   ├── discovery/          multi-source search engine: areas, sub-areas, merging, status
│   ├── scripts/            overture_extract.py (regional Overture dataset setup)
│   ├── ai/ database/ enrichment/ exports/ leads/ mailer/ models/ scraper/ utils/
│   ├── proposals/ proposal_engine.py counties.json config/
│   ├── data/leads.db       your existing database (kept as-is)
│   └── tests/              API end-to-end tests (external services faked)
├── frontend/               Next.js 15 · React 19 · TypeScript · Tailwind CSS
│   └── src/app, src/views, src/components, src/lib/api.ts
├── legacy-streamlit/       original app.py, kept for reference only
├── .env.example            every environment variable, documented
├── docker-compose.yml
├── PARITY.md               feature-by-feature checklist vs. the Streamlit app
└── TEST_REPORT.md          what was tested, how, and what was not
```

## Requirements

- Python 3.11 or newer (3.12 recommended)
- Node.js 20 or newer (22 LTS recommended)

## 1. Configure

From the project folder in PowerShell:

```powershell
Copy-Item .env.example .env
notepad .env
```

**To reuse your existing settings,** copy your old `b2b-lead-automation\.env`
into the project folder, then add the new optional lines from
`.env.example` (`SENDER_TITLE`, `SENDER_COMPANY`, `SENDER_WEBSITE`,
`SENDER_EMAIL`, `DATABASE_PATH`, `EXPORT_DIR`, `API_HOST`, `API_PORT`,
`CORS_ORIGINS`). All of them have defaults, so the old file also works unchanged.

> Your old `.env` has `DRY_RUN=false`. That makes the Send page start in
> **live** mode. Set `DRY_RUN=true` until you have checked a dry run.

## 2. Start the backend (terminal 1)

```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
$env:PLAYWRIGHT_BROWSERS_PATH = "$PWD\.playwright-browsers"
python -m playwright install chromium
python run_api.py --reload
```

If PowerShell blocks activation:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

The local API runs at http://127.0.0.1:8000. Interactive docs are at
http://127.0.0.1:8000/docs, and http://127.0.0.1:8000/api/health should return
`"status": "ok"`. An equivalent start command is
`uvicorn api.main:app --reload --port 8000`.

## 3. Start the frontend (terminal 2)

```powershell
cd frontend
Copy-Item .env.local.example .env.local
npm install
npm run dev
```

Open http://localhost:3000.

For a production build: `npm run build`, then `npm start`. Set the frontend
build/runtime environment variable `NEXT_PUBLIC_API_BASE_URL` to the public
FastAPI origin (for example `https://your-api.example.com`) before building
and redeploying the frontend.

## Workflow

1. **Find Businesses.** Enter a keyword, a country and a location (state /
   province / county / city / ZIP). One click searches **Foursquare,
   OpenStreetMap and Overture Maps** together, splits large areas into
   smaller ones, merges duplicates and lists **every** matching business:
   with or without website/email/phone, and including ones found or
   contacted before (shown with informational badges). Nothing is
   qualified or filtered out. An optional maximum is off by default.
   Setup and details: `docs/BUSINESS_DISCOVERY.md`.
2. **Set Up Campaign (optional).** Collects and verifies emails for the
   businesses you just found, scores them and opens campaign setup. This
   only affects who can be emailed, never what the search shows.
3. **Campaigns.** Nothing is sent without your confirmation:
   1. Tick eligible leads, give the campaign a name, choose the **proposal
      once** for the whole campaign (or the best match per lead) and click
      **Write emails**.
   2. Emails that pass every check are **Ready to send**; the rest wait in
      **Needs attention**. Open any email to edit it, rewrite the whole email
      or only the **subject** or **body**, change the tone, preview it, or
      cancel it. Your edits are kept until you rewrite or undo them.
   3. Tick ready emails and click **Send**. The confirmation shows every
      recipient, subject, sending account and the full email, each with a
      **Remove** button. Use **Dry Run** first.
4. **Website Outreach.** Enter a company's website: the AI decides whether it
   is a relevant prospect (with quotes checked against the website) and writes
   a context-based email only for relevant companies.
5. **Manual Email.** Only have an email address? Write a general
   introduction to ONEXA; nothing is assumed about the recipient.
6. **Campaign History.** Every campaign with its ready / sent / failed counts
   and every email sent or dry-run.
7. **Settings.** Sending accounts, email & AI settings (including whether
   clean emails are ready to send automatically), do-not-email list.

Details of the October 2026 changes: `docs/OUTREACH_UPGRADE.md`.

### Recipient types
Business Owner / Decision-Maker, Project / Technical Department, General
Company Email, Sales / Business Development. The type comes from real evidence
(e.g. `info@` = General, `projects@` = Technical, a job title on the website),
then an AI suggestion that cites evidence, otherwise your default from
Settings (shown as "unconfirmed"). You can change it on any draft. Tone,
opening, value and call to action per type live in one file:
`backend/ai/recipient_strategy.py`.

### New vs. previously contacted, new vs. existing account
* **Contact:** "New contact" / "Previously contacted" is worked out from real
  send history (email log + leads marked sent). Previously contacted
  addresses are blocked unless you tick **Allow follow-up** on the draft (or
  turn the block off in Settings).
* **Sending account:** each account is marked **New account** (starts with
  warm-up: a small daily limit that grows each day) or **Existing account**.

### Sending accounts, limits and warm-up
* The SMTP account in `.env` appears automatically as "From .env"; its
  password is read from `.env` and never copied into the database.
* Accounts added on the Settings page store their password **encrypted**
  (key in `backend/data/secret.key`, created automatically; back it up with
  `leads.db`, or set `SECRETS_KEY` in `.env`). Passwords are never shown again.
* Per account: daily limit, minimum seconds between emails, opt-in warm-up,
  connection test, test email to **your own** addresses only, SPF/DKIM/DMARC
  lookup, and an error history. When the provider reports a limit or block
  the account pauses (24 h for quota, 1 h for temporary errors). Emails are
  never moved to another account to get around a limit.
* Warm-up never sends fake emails or fake engagement and cannot guarantee a
  provider won't restrict an account.
* Every real email gets a `List-Unsubscribe` header and, from Settings, an
  opt-out line and your postal address (CAN-SPAM). Add people who opt out to
  the **Do-not-email list**.

### Campaign queue

Campaigns started from the lead workflow are persisted before work begins.
Each campaign worker runs the complete existing draft-generation pass for the
campaign's full recipient list; recipients are never split into separate
campaigns or user-facing chunks. Four preparation workers allow campaigns to
generate in parallel by default. Review and edit remain campaign-scoped. Once
approved, each recipient is stored as one send-queue job linked to the same
campaign. Sending remains bounded by a shared rate lease and provider limits.
Campaigns can be paused, resumed or cancelled independently, and the queue
page polls progress and recipient history every three seconds.

The queue and rate leases live in the existing SQLite database. Startup
migrations add queue tables and campaign lifecycle timestamps without
replacing lead, draft or email-log data. Workers claim jobs transactionally
and use shared rate leases. The default maximum is one message start every ten
seconds, in addition to the existing sender-account minimum delay and daily
limits. Tune the worker with these backend environment variables:

```text
CAMPAIGN_PREP_WORKER_CONCURRENCY=4
CAMPAIGN_WORKER_CONCURRENCY=4
CAMPAIGN_SEND_RATE_PER_SECOND=0.1
CAMPAIGN_QUEUE_MAX_ATTEMPTS=5
CAMPAIGN_QUEUE_POLL_SECONDS=2
```

The configured rate is capped at one message start per second and does not
override account or provider quotas. Explicit SMTP 4xx rejections and
connection failures known to happen before message submission can retry with
backoff. A crash after a draft entered `SENDING` is ambiguous: the queue marks
it failed and will not replay it automatically. Check the sender's Sent folder
before manually retrying it. SMTP acceptance is recorded separately from
delivery; this app has no provider delivery webhook, so delivered counts stay
zero unless a future integration confirms them.

The current `.env` SMTP host is `smtp.gmail.com`. Google documents a
500-message/day limit for personal Gmail and 2,000/day for most Workspace
accounts. Until the mailbox type and tenant quotas are confirmed, the CRM
applies a conservative 500/day global ceiling to Gmail sends. This SMTP
account cannot be assumed to support 50,000/day. Google's requirements for
senders exceeding 5,000 messages/day to Gmail also call for SPF, DKIM and
DMARC alignment; the Settings DNS check is diagnostic and does not configure
those records for you.

For Render, the worker runs in the same API service as the web app so the
initial SQLite queue and API share one database file. Configure a persistent
disk on the backend service and set `DATABASE_PATH` beneath its mount path
(for example `/var/data/leads.db`). The repository does not contain the live
Render service configuration, so confirm the disk and path in the Render
Dashboard before deploying; a default ephemeral filesystem loses the queue
and CRM data on restart/deploy. A Render disk is available to only one service
instance, so do not scale this SQLite deployment horizontally or attach the
same database to a separate worker. Before that step, migrate to shared
PostgreSQL and deploy a dedicated worker. No Redis/Celery dependency or paid
queue was added for this single-instance stage.

Security: the API requires JWT authentication for CRM endpoints. User accounts
are active on registration; admin accounts remain pending until approved by an
active administrator. Set `JWT_SECRET` to a random value of at least 32
characters and `BOOTSTRAP_ADMIN_PASSWORD` to the initial admin password in your
private `.env` before first startup. The bootstrap username defaults to
`AH.`. If `JWT_SECRET` is omitted, the backend creates a private
`backend/data/.jwt_secret` file. Never expose the API without HTTPS and an
appropriate network boundary.

If the configured bootstrap admin already exists but its stored password hash
does not match `BOOTSTRAP_ADMIN_PASSWORD`, that configured secret can recover
only that active admin account at sign-in. A successful recovery immediately
re-hashes the supplied password in the database. Other users and inactive
accounts cannot use this recovery path.

## Docker (optional)

```powershell
Copy-Item .env.example .env   # then fill it in (if you have the example file)
docker compose up --build
```

The local frontend is at http://localhost:3000 and the API at http://localhost:8000.
For the deployed ONEXA frontend at `https://onexacrm.fineestimating.com`, set
`NEXT_PUBLIC_API_BASE_URL=https://your-api.example.com` in the frontend host's
build environment, and set backend `CORS_ORIGINS` to include
`https://onexacrm.fineestimating.com` (origin only: no trailing slash). Then
redeploy both services. Localhost URLs remain the defaults only for local development.
In local development, set the frontend environment variable to
`NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000` (for example in
`frontend/.env.local`) and restart Next.js. Configure the local backend `.env`
with `CORS_ORIGINS=http://localhost:3000,http://127.0.0.1:3000,https://onexacrm.fineestimating.com`
if you want both local and production origins to be allowed from that server.
`backend\data` and `backend\exports` are mounted as volumes, so data persists.

## Tests

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m unittest -v tests.test_api tests.test_extractor tests.test_campaign_queue
```

The tests start the real API on a temporary database. Only Foursquare,
Gemini, the prospect websites and the SMTP server are replaced with local
fakes, so no email is sent and no API quota is used. To type-check the
frontend, run `npm run typecheck` in `frontend`.

## Business Website Extractor directory adapters

The extractor returns HTTP 422 for an unregistered directory domain. The
previous implementation accepted only the synthetic directory.onexa.test
search URL; that is the precise reason real directory URLs were rejected.
The built-in demo adapter uses local HTML fixtures and never contacts a
directory or claims its sample URLs are live findings.

Only adapters registered in backend/extractor/adapters.py can be selected.
The default allowlist is demo. EXTRACTOR_ENABLED_ADAPTERS can enable
registered adapters by name. Limits are configured with
EXTRACTOR_MAX_PAGES (default 5), EXTRACTOR_MAX_PROFILES (default 25), and
EXTRACTOR_PAGE_TIMEOUT_MS (default 15000).

A real adapter must define exact hostnames, page selectors, pagination, and
profile website-link extraction in code; confirm its terms and obtain any
required written authorization before setting its access_authorized flag
and enabling its name. Adding a domain to an environment variable alone does
not make it supported. Houzz is explicitly denied in URL validation and has
no registered adapter. Directory requests and redirects are constrained to
the adapter host, DNS results must be public, and external page navigation is
never used for the extracted company URLs. Tests mock all live navigation.

No authorized live directory adapter is currently registered, so the sample
URL remains the only working source until a specific permitted source has been
reviewed and its adapter implemented.

## Environment variables

See `.env.example`. Only `NEXT_PUBLIC_API_BASE_URL` belongs to the frontend.
API keys and SMTP credentials stay on the backend and are never sent to the
browser (`GET /api/config` returns only non-secret values and true/false flags).

## API overview

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Health + database check |
| GET | `/api/config` | Non-secret config (dry-run default, sender, which keys are set) |
| GET | `/api/stats` | The 7 dashboard metrics (original `stats()`) |
| GET | `/api/services/suggest?q=` | Related official services (original autocomplete) |
| GET | `/api/locations/states`, `/api/locations/counties?state=` | counties.json |
| GET | `/api/leads[?status=]` | All leads, ordered by score |
| GET | `/api/leads/qualified` | lead_status QUALIFIED / READY |
| GET | `/api/leads/sendable` | `get_sendable()` |
| GET | `/api/leads/sent`, `/api/leads/{id}` | |
| POST | `/api/leads/search` | FIND BUSINESSES |
| POST | `/api/leads/qualify` | QUALIFY LEADS (background job, 202) |
| GET | `/api/leads/export?scope=qualified\|all\|sendable\|sent[&ids=]` | Real `.xlsx` download |
| POST | `/api/campaigns/send` | SEND (background job, 202; live needs `confirm_live_send`) |
| POST | `/api/drafts/send` | Add selected approved drafts to the persistent queue |
| GET | `/api/campaigns/history`, `/api/campaigns/{id}/log` | Sending history |
| GET | `/api/campaigns/queue`, `/api/campaigns/{id}/queue` | Persistent queue progress and recipient jobs |
| POST | `/api/campaigns/{id}/start`, `/pause`, `/resume`, `/cancel` | Campaign queue controls |
| GET | `/api/jobs`, `/api/jobs/{id}` | Job progress / result |

Search and qualification still use the existing serialized job runner. Draft
sends now persist to the campaign queue and return after enqueueing; workers
can advance separate campaigns without holding the dashboard request open.
