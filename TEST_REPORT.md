# Test report

Environment: Linux sandbox, Python 3.13, Node 22. **The sandbox could not
reach PyPI or the npm registry** (blocked by network policy), which limited
what could run here:

- FastAPI 0.143 ran from its GitHub source against the preinstalled
  Starlette, Pydantic and Uvicorn. `google-genai` couldn't be installed, so the
  tests register a stub for the import and use a fake Gemini client.
- `next`, `tailwindcss` and `@types/node` couldn't be installed. The frontend
  was checked in two other ways (see below), but **`npm install` /
  `next build` / Tailwind styling were not run here.**

Legend: ✅ run and passed · ❌ failed · ⏸ not run (reason given).

## Backend — `python -m unittest -v tests.test_api` (25 tests, all passed)

The real FastAPI app runs in a real uvicorn server against a temporary SQLite
file. Only external services are faked: Foursquare (fixture JSON), prospect
websites (local HTTP servers, scraped by the real `WebsiteScraper`), Gemini
(deterministic JSON) and SMTP (a local SMTP server that records every message
and reached through the real `smtplib`).

| Area | Test | Result |
|---|---|---|
| Health | `/api/health` returns ok, absolute DB path | ✅ |
| Config | `/api/config` contains no secret values (SMTP password, API keys) | ✅ |
| Stats | 7 original metric keys in original order | ✅ |
| Autocomplete | `deck` → "Deck Design" first (original ranking) | ✅ |
| Locations | 50 states, counties per state, 404 for unknown state | ✅ |
| CORS | Allowed origin gets `Access-Control-Allow-Origin`, other origins don't | ✅ |
| Search validation | Blank keyword / no state / wrong county / limit 51 → 422 with original messages | ✅ |
| Search upstream error | Foursquare 401 → 502 "Foursquare API failed (HTTP 401)…" | ✅ |
| Search | 4 places → 3 unique saved (duplicate website removed); `near`, query and auth header match the original | ✅ |
| Qualify | Email scraped from `/contact` (mailto), VALID, score 90 → QUALIFIED; Gemini called only at score ≥ 60; proposal fields present; REJECTED below 60 | ✅ |
| Qualify | Row ids unchanged after enrichment (no duplicate rows) | ✅ |
| Qualify | Stats: quality_leads, verified_emails, ready_to_send updated | ✅ |
| Export | `scope=qualified` returns a valid xlsx (starts with the zip header `PK`), sheet `Sheet1`, header `id` + 27 fields, the right rows, a timestamped filename | ✅ |
| Export | `scope=all` matches the original export and also writes `exports/qualified_leads.xlsx` | ✅ |
| Export | Selected ids → only those rows; unknown scope → 422 | ✅ |
| Send rules | INVALID email, REVIEW, REJECTED, no email and already-sent are excluded; READY + VERIFIED included; ordered by score | ✅ |
| Send safety | Live send without `confirm_live_send` → 400, 0 SMTP connections | ✅ |
| Send safety | `max_send` 0 or 101 → 422 | ✅ |
| Send | Fewer eligible than `max_send` → "Only N leads…", nothing sent | ✅ |
| Dry run | 3 emails generated, **0 SMTP connections**, no lead marked sent, 3 DRY RUN rows in history | ✅ |
| Signature | Body ends with the `SENDER_*` signature; AI-written sign-off removed; no hardcoded name; prompt contains the configured sender | ✅ |
| Live send | 2 messages delivered to the local SMTP server with SMTP login; `From: Name <SMTP_USERNAME>`; leads marked SENT with campaign id; no duplicate rows | ✅ |
| No double send | A second live run sends nothing more | ✅ |
| Re-qualify | Sent leads are skipped; row count unchanged | ✅ |
| Concurrency | While a job runs, send and search return 409 with the active job | ✅ |
| Units | Template fallback fills `{{first_name}}`; paths absolute; scorer unchanged (90/QUALIFIED, 0/REJECTED) | ✅ |

## Backend — manual checks

| Check | Result |
|---|---|
| Started via `run_api.py` from a different working folder on a **copy of your real `leads.db`**: 20 leads, original ids, stats as before, your 2026-10-08 campaign shown in history, export of 20 rows with the original 28 columns | ✅ |
| `.env` loaded from the project root when started from `/` (no variables set in the shell) | ✅ |
| Data persists across a backend restart (stats identical before and after) | ✅ |
| Your real database file is unchanged in the package (tests used copies) | ✅ |

## Frontend

| Check | How | Result |
|---|---|---|
| TypeScript, `strict: true` | `tsc --noEmit` against real React 19 types from DefinitelyTyped; small hand-written stubs for `next/link`, `next/navigation`, `next` (Metadata) and `process.env` | ✅ 0 errors |
| Real browser behaviour | The same `src/views`, `src/components` and `src/lib` code bundled with esbuild (Next's `Link`/`usePathname` replaced by small stand-ins), run in headless Chromium (Playwright) against the live backend with the fakes above | ✅ 42/42 checks |
| `npm install`, `next build`, `next dev` | — | ⏸ npm registry blocked here. Please run `npm install && npm run build` once on your machine. |
| Tailwind styling / visual layout | — | ⏸ Tailwind couldn't be installed, so the browser tests ran unstyled. Behaviour is verified; the look is not. |

The 42 browser checks cover: dashboard empty state; keyword suggestions;
state and county validation messages; county disabled until a state is
chosen; search success message, 3 result rows and stats refresh; keyword
carried over to Qualify; qualification job with progress, results and scraped
email; Qualified Leads table (2 rows, AI analysis, ELIGIBLE status); **Export
to Excel download** (real file, `onexa_qualified_leads_<timestamp>.xlsx`,
opened with openpyxl: Sheet1, 28 columns, the 2 expected leads); export of a
selected row (1 row); detail drawer; Rejected tab; dry-run default taken from
`.env`; "Only 2 leads" warning with the "Set to 2" shortcut; dry run (0 SMTP
messages, signature correct, Emails Sent still 0); live mode label;
confirmation dialog listing recipients; live send (2 SMTP messages, stats
updated, eligible list empty); a second live run sends nothing; history (2
campaigns, 4 log entries, 2 emailed leads); All Leads (3 rows, all columns
available); **no browser console errors**.

Backend-down check: with the API stopped, the page shows "Backend
unavailable", the table shows "Could not load leads: Cannot reach the
backend…" (not an empty table), the stats show an error, and Export shows
"Excel export failed: …". ✅

## Not tested (needs your credentials or machine)

| Item | Why |
|---|---|
| Live Foursquare Places API | No key here, and outbound traffic is blocked. Request format verified against the original code in tests. |
| Live Gemini (`google-genai`) | Package and key unavailable. Prompts are unchanged from the original. |
| Real SMTP (Gmail, STARTTLS on 587) | No credentials. Sending was tested end-to-end against a local SMTP server without TLS; the STARTTLS branch is the original code, unchanged. |
| Scraping real websites | No outbound network. Tested against local sites. |
| Docker / docker-compose | Docker isn't available here. The files are standard but unbuilt. |
| Windows PowerShell commands in README | Written for PowerShell; not executed on Windows. |

## Recommended first run on your machine

1. Run `python -m unittest -v tests.test_api` in `backend/`. It should report 25 tests OK.
2. Run `npm install` and `npm run build` in `frontend/`.
3. With `DRY_RUN=true`: Find, then Qualify, then Qualified Leads, then Export,
   then a Dry Run send. Read the generated emails under Sending History before
   turning off Dry Run.
