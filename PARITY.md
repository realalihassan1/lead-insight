# Feature parity: Streamlit → Next.js + FastAPI

Source of truth: `legacy-streamlit/app.py` and the modules it imports.
The upload contained no earlier Next.js/FastAPI code, so both layers were
built new around the original Python modules.

Status: ✅ fully working · ⚠️ working, behaviour intentionally changed (see notes) · ➕ new.

## Search (Streamlit sidebar + FIND BUSINESSES)

| Original feature | Status | Backend | Frontend | Notes |
|---|---|---|---|---|
| Service / Keyword input | ✅ | `POST /api/leads/search` | `SearchView` `#keyword` | |
| "Related official services" buttons (`get_matching_services`, 20 services + knowledge base) | ✅ | `GET /api/services/suggest` → `services_catalog.py` (verbatim copy) | suggestion chips; clicking fills the keyword | Same ranking, top 10 |
| Country (default "United States") | ✅ | same | `#country` | |
| State select from counties.json | ✅ | `GET /api/locations/states` | `#state` | 50 states |
| County select, disabled with "Select a State First" | ✅ | `GET /api/locations/counties` | `#county` | |
| City (Optional), ZIP Code | ✅ | same | `#city`, `#zip` | |
| Search limit 1–50, default 20 | ✅ | Pydantic `ge=1, le=50` + provider clamp | `#limit` | |
| Validation messages (keyword / state / county) | ✅ | 422 with the same text | same text shown inline | |
| Foursquare Places API call (URL, headers, API version, fields, `near` = city, county, state, country, sort) | ✅ | `providers/foursquare_provider.py` (verbatim) | | |
| Foursquare error messages (HTTP / connection / JSON / missing key) | ✅ | 502 "Business search failed: …" | red alert | |
| normalize → deduplicate → upsert | ✅ | `pipeline.find_businesses` | | |
| "Found N unique businesses." + results table | ✅ | response `leads` | results table with detail drawer | |
| "Foursquare returned no businesses…" | ✅ | | info alert / empty state | |
| OSM Overpass provider (`providers/business_provider.py`) | ✅ kept | not exposed | — | Unused by the original app.py too; file kept unchanged |

## Dashboard metrics (`stats()`)

| Original | Status | Where |
|---|---|---|
| 7 metrics: Businesses Found, Unique Businesses, Emails Found, Verified Emails, Quality Leads, Ready To Send, Emails Sent | ✅ | `GET /api/stats` → `StatsRow` on every page, refreshed after each operation. Each has a one-line definition so the counts aren't confused. |

## QUALIFY LEADS

| Original feature | Status | Backend | Frontend | Notes |
|---|---|---|---|---|
| Loads all leads | ⚠️ | `pipeline.qualify_leads` | `QualifyView` | Leads already emailed are skipped (fix 4) |
| Website enrichment (`WebsiteScraper.enrich`, 5 pages, emails/phones/headings) | ⚠️ | unchanged scraper | | Email extraction used to crash on every page (fix 1) |
| Proposal engine `analyze_lead` (+ all 9 proposal_* fields) | ✅ | unchanged | "Qualification results" table: proposal columns, the rest in the detail drawer | As in the original, these fields are shown for the run and not stored in the DB |
| `score()` with keyword/state/city from the sidebar | ✅ | unchanged scorer | inputs prefilled from the search form | |
| Gemini `qualify()` for score ≥ 60, `{"error"}` on failure | ✅ | unchanged prompt | AI analysis column + drawer | |
| Save via `upsert_leads` | ⚠️ | | | Row replaced by id (fix 2) |
| Spinner "Enriching, analyzing proposals, and scoring leads..." | ✅ | background job + `/api/jobs/{id}` | progress bar, per-lead message, log | |
| "Qualification complete." + table | ✅ | | success alert with status counts + table | |

## Qualified Leads table (bottom of the Streamlit page)

| Original | Status | Where | Notes |
|---|---|---|---|
| "Qualified Leads" table = `get_all()`, all columns, sorted by score | ✅ | **All Leads** page (`GET /api/leads`): all 28 columns via the "Columns" menu, plus a detail drawer | The original heading said "Qualified Leads" but listed every lead |
| "No leads found yet. Use FIND BUSINESSES to start." | ✅ | empty state | |
| — | ➕ | **Qualified Leads** page: QUALIFIED/READY only (`GET /api/leads/qualified`), with tabs for Ready to send, Review, Rejected, Sent and All | Business, website, email, verification, score, qualification, AI analysis, generated subject, sending status. Every other column can be shown. Search, sort, pagination, row selection. Backend errors are shown, not hidden behind an empty table |

## EXPORT TO EXCEL

| Original | Status | Where | Notes |
|---|---|---|---|
| `export_xlsx()`: all leads → `exports/qualified_leads.xlsx`, pandas + openpyxl, sheet "Sheet1", every column, no index | ✅ | `GET /api/leads/export?scope=all` writes the same file and returns it | Byte-for-byte the same structure (28 columns) |
| Download button | ✅ | `ExportControls`: fetches the real `.xlsx`, filename from `Content-Disposition`, success/error message with row count | |
| — | ➕ | `scope=qualified` (default button **Export Qualified Leads to Excel**), `sendable`, `sent`, `ids=` (selected rows) | Same columns and format |

## SEND 10 QUALITY EMAILS

| Original feature | Status | Backend | Frontend | Notes |
|---|---|---|---|---|
| Dry Run checkbox, default `DRY_RUN` | ✅ | `dry_run` field | toggle, default from `/api/config` | |
| Max emails/run 1–100, default min(MAX_EMAILS_PER_RUN, 100) | ✅ | Pydantic 1–100 | `#max-send` | |
| SEND DEBUG: total leads, debug table, sendable count | ✅ | `result.debug` | "Show send debug" | |
| `get_sendable()[:max_send]` | ⚠️ | strict rules restored (fix 3) | "Eligible leads" table | |
| "No eligible leads…" / "Only N leads are currently available." (nothing sent) | ✅ | `outcome` = `no_leads` / `insufficient` | warning, plus a "Set to N" shortcut | Same rule as the original |
| Campaign id `CAMPAIGN-YYYYmmdd-HHMMSS` | ✅ | | | `-2` suffix only if two runs start in the same second |
| `generate_email` (Gemini) / template fallback | ⚠️ | unchanged prompts | | Configured sender passed in; `{{first_name}}` filled (fix 5) |
| Python-controlled signature | ⚠️ | from `SENDER_*` | "Sender identity" card | Defaults are identical to the old hardcoded text |
| Empty subject/body checks | ✅ | unchanged | | |
| Dry run: no SMTP, lead not marked | ✅ | | | Tested: 0 SMTP connections |
| SMTP init failure stops the run | ✅ | 400 before start, or job failed | error shown | |
| Real send: `email_sent=1`, `lead_status=SENT`, `email_status=SENT`, `sent_at`, `campaign_id` | ✅ | unchanged | | |
| Per-lead FAILED with traceback | ✅ | result row + job log | red badge, log viewer | |
| Results table (business, email, subject, status) | ✅ | | table; click a row to read the full email | |
| SEND SUMMARY (Successfully Sent / Dry Run / Failed) | ✅ | `summary` | 3 metrics | |
| — | ➕ | live send requires `confirm_live_send=true` | confirmation dialog listing the recipients | Extra safeguard |
| — | ➕ | one write job at a time (409) + re-check `email_sent` right before each send | | Prevents double sends |

## Sending history

| Original | Status | Where |
|---|---|---|
| Sent state lives only on the lead rows | ✅ | Still written exactly as before |
| — | ➕ | New `email_log` table (additive; `leads` untouched): every generated email with subject, body, status and mode. **Sending History** page lists campaigns (pre-migration ones recovered from `leads.campaign_id`), the email log and the emailed leads. |

## Configuration

| Original | Status |
|---|---|
| `GEMINI_API_KEY`, `GEMINI_MODEL`, `FOURSQUARE_API_KEY`, `SMTP_*`, `SENDER_NAME`, `MAX_EMAILS_PER_RUN`, `DRY_RUN`, `USER_AGENT` | ✅ same names |
| `EMAIL_FINDER_API_KEY`, `EMAIL_VERIFICATION_API_KEY` | ✅ accepted; documented as **not used by any code** (they weren't in the original either) |
| Relative paths `data/leads.db`, `exports/`, `config/email_template.json` (broke when started from another folder) | ⚠️ now resolved from `backend/`; `DATABASE_PATH`, `EXPORT_DIR` optional |
| New: `SENDER_TITLE`, `SENDER_COMPANY`, `SENDER_WEBSITE`, `SENDER_EMAIL`, `API_HOST`, `API_PORT`, `CORS_ORIGINS`, `NEXT_PUBLIC_API_BASE_URL` | ➕ |

## Fixes to original behaviour (each one is necessary and commented in the code)

1. **`scraper/contact_extractor.py`: email extraction never worked.**
   `sorted(set(...)) | {...}` combined a list with a set and raised `TypeError`
   on every page. `app.py` caught it as a generic error, so no email was ever
   scraped from a website. Fixed so it builds the union first and then sorts.
2. **`database/db.upsert_leads`: duplicate rows.** Once enrichment finds a new
   email, the email-based duplicate check no longer matched the old row, so a
   second copy was inserted. Rows that already have an `id` are now replaced in
   place and keep their id. Leads without an id (new search results) behave
   exactly as before.
3. **`get_sendable()` was in "TEMPORARY TEST MODE"** and ignored lead status.
   This is how REJECTED leads were emailed on 2026-10-08. The strict
   production version that was commented out has been restored: email present,
   VALID/VERIFIED, QUALIFIED/READY, `email_sent = 0`, LIMIT 10.
4. **Re-qualifying emailed leads** made a duplicate row (upsert only deletes
   unsent rows) and overwrote the SENT status on it. Leads with
   `email_sent = 1` are now skipped during qualification.
5. **Email generation:** the hardcoded sender identity now uses configured ONEXA values
   signature now comes from `SENDER_*` (same defaults, so the text is
   identical). `SENDER_NAME` is now passed to `generate_email()`; the original
   didn't pass it, so the prompt said "BuildAxis Team". The template fallback
   used to send a literal `{{first_name}}`; it now uses the contact's first
   name or "there".
