# ONEXA CRM — Outreach upgrade (October 2026)

Branch: `crm-improvements` (the untouched original is `main`, commit `339746e`).

## 1. Audit of the project as received

**Stack:** FastAPI + SQLite backend (`backend/`), Next.js 15 / React 19 / Tailwind frontend (`frontend/`),
Google Gemini (`gemini-2.5-flash-lite`, `google-genai`) for AI, SMTP for sending. Kept as is.

**Already in place (kept):** Foursquare search, website scraping, proposal engine (25 proposals),
AI qualification, recipient-type strategy, drafts with edit / regenerate / "alternative version" /
undo, preview, dry run, explicit live-send confirmation, atomic "claim before send" (no double
sends), do-not-email list, sending accounts with encrypted passwords, daily limits, warm-up and
cooldowns, SMTP error classification, email log. 41 backend tests, all passing.

**Gaps and problems found**

| # | Finding | Effect |
|---|---|---|
| 1 | No website-based workflow (URL → relevance decision → email) | Requirement missing |
| 2 | No workflow for "I only have an email address" | Requirement missing |
| 3 | Regeneration was all-or-nothing; no subject-only / body-only, no tone choice | Users lose good parts of a draft |
| 4 | Every draft needed its own *Approve* click (21 drafts were stuck in "awaiting review" in the real database) | Conflicts with the handwritten notes |
| 5 | Proposal chosen per lead, never once per campaign | Conflicts with the handwritten notes |
| 6 | Campaigns existed only as an id per send run; no name, proposal or draft counts | Hard to organise / revisit campaigns |
| 7 | Score threshold 40 marked "TEMPORARY" with an unreachable REVIEW band (`>=40 … elif >=60`) | Confusing dead code |
| 8 | Two lead pages (Qualified Leads, All Leads) and a history page with three overlapping tables | Notes ask to remove them |
| 9 | Prompts didn't encode company-level claim rules (no guarantees, stamps, prices, dates) | Risk of unsupported promises |
| 10 | `backend/.venv` in the upload is empty; `next build` had never been run (see TEST_REPORT.md) | Setup friction |

**Handwritten notes (transcribed)**
1. Make the project less complex. 2. Qualify leads at **40**. 3. Remove the **Qualified Leads** section.
4. Keep only a **campaigns table** (bulk sending, per-lead data unnecessary). 5. Replace **All Leads** with a
**Campaign** section and **History** with **all-campaign history**. 6. Simpler for non-technical users
(Settings may stay detailed). 7. Review & Send: choose the **proposal only once**. 8. Keep checking/editing
proposals; **no manual approving per email** — with thousands of emails they should already be approved.

**Conflict and resolution.** Note 8 ("no manual approving") vs. the spec ("retain manual review and
approval before sending"). Smallest safe change: a setting **"Emails that pass every check are ready to
send"** (default *on*). Drafts that pass every check are created ready to send; drafts with any problem or
risky warning (AI failed, possible competitor, guarantee wording, a manual email that pretends to know
the recipient) wait in **Needs attention**. A human still approves every send on the confirmation screen,
which shows recipient, subject, full body and sending account and needs an explicit click (live sending
also requires `confirm_live_send`). Turning the setting off restores one-click-per-email approval.

## 2. What was implemented (mapped to files)

| Requirement | Where |
|---|---|
| Threshold 40, REVIEW band removed | `backend/leads/scorer.py` (`QUALIFY_THRESHOLD`) |
| Structured service knowledge (who each service suits, claim cautions, company facts, email rules) | `backend/proposals/service_knowledge.json`, `backend/ai/service_knowledge.py` (reads `proposals.json` + `proposal_keywords.json`; no description is duplicated) |
| Website fetch (home + about/services/projects/contact, scripts removed, emails/phones, clear failure reasons, private-network guard) | `backend/scraper/website_analyzer.py` |
| Relevance decision + evidence verification | `backend/ai/website_relevance.py` |
| Website & manual workflows (lead reuse, override, draft creation) | `backend/outreach_workflows.py`, `backend/api/workflow_routes.py` |
| Website / manual prompts, tones, rotating openings, banned phrases, subject-only / body-only | `backend/ai/email_generator.py` |
| Auto-approval, content warnings, campaign per draft, partial regeneration, approve-many | `backend/outreach.py`, `backend/api/outreach_routes.py` |
| Campaign record + overview with draft counts | `backend/database/outreach_db.py` (`campaigns` table, `campaign_overview`) |
| Lead look-ups (by domain / email) | `backend/database/db.py` |
| UI: Website Outreach, Manual Email pages | `frontend/src/views/WebsiteOutreachView.tsx`, `ManualEmailView.tsx`, `components/workspace.tsx` |
| UI: draft editor (tone, subject/body-only, banners, evidence), send confirmation with body | `frontend/src/components/drafts.tsx` |
| UI: Campaigns (name + proposal once, Ready / Needs attention, Mark all ready, campaign filter) | `frontend/src/views/CampaignView.tsx` |
| UI: Campaign History (one campaigns table → its emails) | `frontend/src/views/HistoryView.tsx` |
| Navigation, dashboard, settings toggle, removed lead pages (redirect to /campaigns) | `shell.tsx`, `DashboardView.tsx`, `SettingsView.tsx`, `next.config.mjs` |

**Removed (per the notes):** the *Qualified Leads* and *All Leads* pages (`LeadsTableView.tsx`) and the
*Emailed leads* table in history. Their data is still available: eligible leads are on Campaigns, the
status breakdown and Excel export are on the Dashboard, every send is in Campaign History, and the API
endpoints (`/api/leads…`, `/api/leads/export`) are unchanged. Old links redirect to `/campaigns`.

**Data model.** One new table, `campaigns` (id, name, kind, proposal, created_at). Everything else reuses
existing tables: a website-analysed company or a manually emailed address is one row in `leads`
(found again by domain or email, never duplicated), its email is a normal row in `email_drafts`, the AI
assessment is stored in the existing `leads.ai_analysis` column (with any manual override stored *next
to* it), and sends go to `email_log`. AI qualification (lead status / decision) and email status (draft
status) remain separate. Created automatically on start-up; nothing to migrate by hand. Drafts created
before this change have no campaign and are grouped per send run, as before.

## 3. The two manual workflows

**Website-Based Smart Outreach** – *"Analyze a company's website, assess its relevance to ONEXA, and
generate a context-based email."*
1. URL is validated (http/https only; private/loopback addresses refused).
2. Up to 6 pages are read. Unreachable site → **Insufficient information** (no AI call; explanation says
   it does not mean the business is irrelevant). Under 250 characters of text → same.
3. The AI returns decision, explanation, company facts, 2–5 **exact quotes** with page URLs, best service
   and fit. Python then: drops quotes not found word-for-word on the site (or in the notes the user typed,
   labelled "team notes"); downgrades to *Insufficient information* if no evidence is left; drops unknown
   service ids; drops "services offered" not supported by site text.
4. Relevant → choose recipient (found addresses suggested), service (recommended pre-selected), tone,
   instructions → email. Not relevant → explanation only, no sales email. Insufficient → retry, or add
   what you know and analyse again.
5. Override: "Relevant / Not relevant" + required reason, shown next to the AI's decision; removable.

**Manual Email Generator** – *"Create a general introduction to ONEXA's services using the
recipient's email address and any additional details you provide."* Email required; name, company,
industry, notes, service focus, purpose, tone optional. The prompt lists only what was typed and forbids
claiming knowledge of the recipient. If the text still says "I noticed / your website / your recent
projects", or promises a guarantee, the draft goes to *Needs attention* with a warning. The lead is saved
as `NEW` (never "qualified"), so bulk campaigns don't pick it up.

## 4. AI prompts (summary)

All prompts live in `backend/ai/` and are plain prompt engineering on the existing Gemini model — no
fine-tuning, no new provider. Shared rules (from `service_knowledge.json`):
never guarantee permit approval, code compliance, price, delivery date or outcome; never claim licensure,
stamps or sealed drawings for a project/state; never invent clients, projects, numbers or testimonials;
invite the recipient to send details, sketches, dimensions, PDFs or drawings for an estimated cost and
turnaround; one main service. Plus: a rotating opening style, a banned-phrase list ("I hope this email
finds you well", "I wanted to reach out", "My name is"…), optional tone, and per-service cautions (e.g.
#3 plan stamping "depends on state and project, never promise", #4 "don't promise 24–48 h").

* `website_relevance.build_prompt` — `TASK: WEBSITE_RELEVANCE`: company summary, good/poor-fit signals,
  service catalogue (id, name, who it suits), page texts, labelled team notes, decision definitions,
  evidence rules, JSON schema.
* `email_generator.build_website_prompt` — verified facts and quotes only, the chosen service's
  description/deliverables/cautions, contact history, override note if a human overrode the AI.
* `email_generator.build_manual_prompt` — "WHAT WE KNOW (nothing else is known)", "NOT A RESEARCHED OR
  QUALIFIED PROSPECT" rules, purpose, service focus or a general 2–3-service intro.
* Bulk prompt (`build_prompt`) unchanged except for the shared rules, tone and openings.
* Regeneration: `part="subject"` writes a subject for the *current* body (keeping the user's edits);
  `part="body"` keeps the subject. Service, recipient and verified context never change on regenerate;
  tone and instructions are remembered for the next one.

## 5. Tests

`cd backend; python -m unittest -v tests.test_api` → **61 tests, all pass** (41 original + 20 new). Real app, real SQLite, real scraper over HTTP, real `smtplib`; only Foursquare, Gemini,
prospect websites and the SMTP server are local fakes (`tests/fakes.py`).

| Required case | Test |
|---|---|
| 1 Relevant architecture firm, detailed site | `T10.test_01` (5 pages read, scripts stripped, quotes verified, partner fit) |
| 2 Construction business needing drafting | `T10.test_02` (email uses verified quote + chosen service, auto-ready) |
| 3 Business that doesn't fit | `T10.test_03` (no email; override with reason; removal) |
| 4 Inaccessible website | `T10.test_04` (insufficient, no AI call, status REVIEW not REJECTED) |
| 5 Insufficient information | `T10.test_05` (+ retry with team notes, labelled) |
| — Invented findings rejected | `T10.test_05b` (fake quotes dropped → insufficient; fake service/skill removed) |
| — URL validation / private network | `T10.test_05c` |
| 6 Email address only | `T10.test_06` (prompt contains only the address; "Hi there,"; lead NEW) |
| 7 Email + service category | `T10.test_07` |
| — Unsupported claims / guarantees | `T10.test_07b` (Needs attention; approve-many) |
| 8 Edit, don't regenerate | `T10.test_08` (edit kept; subject-only regen keeps hand-written body) |
| 9 Regenerate with instructions + tone | `T10.test_09` (service unchanged, still general intro) |
| 10 Review & approve before sending | `T10.test_10` + `T06.test_e` (manual-approval path, setting off) |
| 11 Failed send | `T10.test_11` (FAILED, not marked sent, logged, counted in campaign) |
| 12 Repeated lead / campaign entry | `T10.test_12` (same lead & draft reused; already-emailed address blocked) + `T06.test_e` |
| — Campaign with one proposal | `T10.test_13` |
| — Threshold 40 | `T10.test_14` |

Frontend: `tsc --noEmit` clean; `next build` succeeds (all 10 routes). Browser check against the
fake-services server (`tests/e2e_server.py`): website analysis (relevant + not relevant), email
generation, hand edit + "Subject only" (edit kept), send confirmation with full body, dry run,
Manual Email, Campaigns, Campaign History — no console errors.

**Live check (real Gemini, real websites, throwaway database, nothing sent).** A first run against
three public sites hit Gemini "503 – model experiencing high demand" on every call. The workflows
failed safely (no business marked irrelevant; the template fallback waited in *Needs attention*), and
the run led to three fixes, each covered by a test in `T11Robustness`:
* `ai/gemini_client.py` retries temporary errors (503 / 429 / overloaded) after 2, 5 and 10 seconds;
  other errors are not retried.
* `scraper/website_analyzer.clean_emails` drops empty `mailto:` links, image names and placeholders
  (one real site produced an empty address).
* An AI failure is labelled `decision_source: "ai_unavailable"` instead of `"rule"`.
The unreachable-address case and the Manual Email Generator worked correctly with the real model.

**Not tested here:** relevance decisions by the live Gemini model on real websites (the re-run after
the retry fix was not done), real SMTP providers, Docker. Prompts were
verified for content; the quality of real AI wording must be checked on a few real companies.

## 6. Setup / upgrade steps

1. `git switch crm-improvements` (review, then merge into `main` when happy).
2. Backend: `pip install -r backend/requirements.txt` (no new packages). Start as before; the
   `campaigns` table is created automatically and existing data is untouched.
3. Frontend: `npm install` then `npm run build` / `npm run dev`.
4. No new environment variables. Website Outreach needs `GEMINI_API_KEY` for decisions (without it, every
   analysis is "Insufficient information").
5. Settings → Sending → "Emails that pass every check are ready to send" (on by default).

## 7. Open items / needs a decision

* **Max 100 emails per send run** is the hard cap in code. With "thousands of emails" this is a
  deliverability vs. effort trade-off the business should decide; raising it is a one-line change but
  daily account limits and warm-up still apply.
* **Proposal #3 / #25 (plan stamping)** are in the company's own materials; the AI is told to treat
  stamping as "support to be confirmed per project" and never promise it. Confirm with the team which
  states/licences actually apply and update `service_knowledge.json`.
* Website analysis runs while you wait (up to ~1 minute for slow sites); a Qualify run started at the
  same moment could overwrite the same lead's analysis.
* Redirects from a public site to a private address are not re-checked (the app is local-only).
* `backend/.venv` in the upload is empty — create it with the README steps.

## 8. Email safety, spam prevention & deliverability (October 2026)

A second pass hardened the sending path. Nothing about the review workflow changed; these are safety
stops around it.

**Recipient suppression.** A permanent recipient rejection (SMTP 5xx on `RCPT`, e.g. "no such user") is
never retried: the address is added to the central do-not-email list and the lead's `email_status` is set
to `BOUNCED` (the AI qualification decision is left untouched). A campaign that produces
`CAMPAIGN_BOUNCE_PAUSE_THRESHOLD` (3) permanent bounces in one day is paused automatically.

**One-click unsubscribe (RFC 8058).** Every real email carries a `List-Unsubscribe` header with both a
`mailto:` and an `https://…/unsubscribe/<token>` URL, plus `List-Unsubscribe-Post: List-Unsubscribe=One-Click`.
The visible footer link is a branded **"Unsubscribe here"** hyperlink (HTML part) — the API host is never
shown to recipients. `GET /unsubscribe/<token>` on the web app shows a branded page and performs the opt-out;
`POST` is the one-click target used by mailbox providers. Both add the address to the do-not-email list and
cancel any open draft to it. Tokens are stable per address (`unsubscribe_tokens` table). The public base URL
is the `unsubscribe_base_url` setting (default `http://localhost:3000`, the web app — set it to your public
domain in production). The backend keeps `GET/POST /api/unsubscribe/<token>` for already-sent links.

**Sending limits.** Two new settings, both `0 = off`: `global_daily_limit` (all accounts) and
`campaign_daily_limit` (one campaign). When a limit is reached the remaining drafts are skipped — never
sent from another account. Each account keeps its own daily limit, warm-up and minimum delay.

**Campaign pause / resume.** `POST /api/campaigns/{id}/pause` and `/resume`. A paused campaign sends
nothing until resumed; the reason is shown in Campaigns and Campaign History.

**Account backoff & pauses.** Repeated connection/temporary failures now escalate a per-account backoff
(15 min, 30 min, 1 h … capped at 24 h) tracked by `consecutive_failures`. An authentication failure pauses
the account until a successful connection test; a provider quota pauses it for 24 h. Clearing a pause
records a reason, and an auth pause cannot be cleared until the login is re-tested. Passwords are redacted
from every stored error message.

**Deliverability view.** `GET /api/deliverability` (shown on Campaign History) reports accepted sends,
failures, permanent bounces, unsubscribes, suppressed addresses and paused accounts/campaigns for today,
with the provider spam-rate thresholds as guidance. SMTP cannot see spam complaints, so none are invented.

**Files:** `backend/mailer/smtp_sender.py` (headers, HTML alternative, error classification, redaction),
`backend/mailer/accounts.py` (backoff, pause kinds, clear-cooldown gate, TLS in `dns_check`),
`backend/database/outreach_db.py` (`unsubscribe_tokens`, campaign pause columns, deliverability aggregates),
`backend/config/app_settings.py` (limits, branded unsubscribe URL, plain-text + HTML footer),
`backend/outreach.py` (limits, suppression, unsubscribe, `record_send_ok`),
`backend/api/outreach_routes.py` (unsubscribe, deliverability, pause/resume, clear-cooldown reason),
`frontend/src/app/unsubscribe/[token]/route.ts` (branded unsubscribe page + one-click target), and the
matching frontend types, API client, Settings, Campaigns and History views.

**Tests:** `T12EmailSafety` (8 cases) covers the malformed-address block, one-click unsubscribe, permanent
bounce suppression, the global and per-campaign limits, campaign pause/resume, automatic pause after
repeated bounces, the deliverability view and the backoff/auth-gate. Full suite: **70 tests, all pass**.

## 9. Qualify is scoped to the latest search (October 2026)

**Bug.** QUALIFY LEADS processed *every* lead in the database (only skipping ones already emailed). After
several searches the table held hundreds of businesses, so a single qualify run re-scraped and re-scored
all of them — slow, and it re-touched leads from earlier searches that had already been reviewed.

**Fix.** Each FIND BUSINESSES run now gets its own id, and QUALIFY only processes that run's businesses.
The intended roadmap is: **Find businesses → qualify those businesses → approve/send → CRM**, so a new
search starts a clean pipeline stage instead of re-processing the whole table.

* New `search_runs` table (one row per search: keyword, location, limit, raw/unique counts, timestamp).
* New `leads.search_batch` column (added by the existing `ALTER TABLE` migration; existing rows keep
  `NULL` and are simply not part of any batch).
* `pipeline.find_businesses` opens a run, stamps `search_batch` on every lead it saves, and records the
  counts. `pipeline.qualify_leads` reads the most recent run and processes only `get_by_search_batch(...)`,
  still skipping anything already emailed. With no search yet it raises a clear "run FIND BUSINESSES
  first" error (HTTP 400).
* `GET /api/leads/last-search` returns the latest run and its leads, so the UI can show exactly what is
  about to be qualified. The Qualify page shows "Next up: your latest search — N businesses", disables the
  button until a search exists, and the Find Businesses success message links to "qualify these N leads".

**Files:** `backend/database/db.py` (`search_runs`, `search_batch`, `get_by_search_batch`,
`latest_search_run`), `backend/pipeline.py` (`find_businesses`, `qualify_leads`), `backend/api/main.py`
(`GET /api/leads/last-search`, qualify guard), and the frontend `types.ts`, `api.ts`, `QualifyView.tsx`,
`SearchView.tsx`.

**Tests:** `T02Search.test_c`/`test_d` assert the batch is stamped and reported; `T03Qualify` asserts the
run is scoped to the latest batch; `T06Send.test_f` asserts a seeded lead from an earlier batch is not
re-qualified. Full suite: **71 tests, all pass**.
