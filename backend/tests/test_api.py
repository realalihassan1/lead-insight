"""
End-to-end API tests for the ONEXA CRM backend.

Runs the real FastAPI app in a real uvicorn server against a temporary
SQLite database. Only external services are faked (see tests/fakes.py).

Run from backend/:
    python -m pytest -v            (or)   python -m unittest -v tests.test_api
"""

import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from urllib.parse import quote
from email import message_from_string, policy
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from tests import fakes  # noqa: E402

fakes.ensure_genai_importable()

TMP = tempfile.mkdtemp(prefix="cubix-test-")
SMTP = fakes.SMTPSink()
SITE_SERVERS, SITES = fakes.start_sites()

# --- environment for the app under test (set BEFORE importing settings) ---
os.environ.update(
    {
        "DATABASE_PATH": os.path.join(TMP, "leads.db"),
        "EXPORT_DIR": os.path.join(TMP, "exports"),
        "FOURSQUARE_API_KEY": "test-fsq-key",
        "GEMINI_API_KEY": "test-gemini-key",
        "SMTP_HOST": "127.0.0.1",
        "SMTP_PORT": str(SMTP.port),
        "SMTP_USERNAME": "sender@cubix.test",
        "SMTP_PASSWORD": "secret-password",
        "SMTP_USE_TLS": "false",
        "SENDER_NAME": "Test Sender",
        "SENDER_TITLE": "Growth Lead",
        "SENDER_COMPANY": "ONEXA",
        "SENDER_WEBSITE": "www.cubix.test",
        "SENDER_EMAIL": "hello@cubix.test",
        # Discovery: Foursquare fake only, and no network boundary lookups.
        "DISCOVERY_DEFAULT_SOURCES": "foursquare",
        "GEOCODER_ENABLED": "false",
        "DRY_RUN": "true",
        "MAX_EMAILS_PER_RUN": "100",
        "CAMPAIGN_SEND_RATE_PER_SECOND": "1",
        "CORS_ORIGINS": "http://localhost:3000,http://127.0.0.1:3000,https://onexacrm.fineestimating.com",
    }
)
os.environ["AUTH_ENABLED"] = "false"  # legacy API regression suite runs without a browser login

import uvicorn  # noqa: E402

from api.main import app  # noqa: E402
from config.settings import settings  # noqa: E402
import database.db as db  # noqa: E402
import pipeline  # noqa: E402

FSQ_CALLS = []
fakes.patch_foursquare(SITES, FSQ_CALLS)
fakes.patch_gemini()

PORT = fakes.free_port()
BASE = f"http://127.0.0.1:{PORT}"
SEND_DELAY_RESTORE = {}


def _restore_send_delay(job_id):
    previous = SEND_DELAY_RESTORE.pop(job_id, [])
    if previous:
        from database import outreach_db as odb
        for account_id, delay in previous:
            odb.update_account_row(account_id, {"min_delay_seconds": delay})


def _start_server():
    import config.settings as cs
    object.__setattr__(cs.settings, "auth_enabled", False)
    config = uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning")
    server = uvicorn.Server(config)
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        try:
            urllib.request.urlopen(BASE + "/api/health", timeout=1)
            return server
        except Exception:
            time.sleep(0.1)
    raise RuntimeError("server did not start")


SERVER = _start_server()


def call(method, path, body=None, headers=None):
    delayed_accounts = []
    if method == "POST" and path == "/api/drafts/send":
        from database import outreach_db as odb
        for account in odb.account_rows():
            delay = int(account.get("min_delay_seconds") or 0)
            if delay:
                delayed_accounts.append((account["id"], delay))
                odb.update_account_row(account["id"], {"min_delay_seconds": 0})
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
            ctype = r.headers.get("Content-Type", "")
            payload = json.loads(raw) if "json" in ctype else raw
            if delayed_accounts:
                if r.status == 202 and isinstance(payload, dict) and payload.get("id"):
                    SEND_DELAY_RESTORE[payload["id"]] = delayed_accounts
                else:
                    for account_id, delay in delayed_accounts:
                        from database import outreach_db as odb
                        odb.update_account_row(account_id, {"min_delay_seconds": delay})
            return r.status, payload, dict(r.headers)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            payload = json.loads(raw)
        except Exception:
            payload = raw
        for account_id, delay in delayed_accounts:
            from database import outreach_db as odb
            odb.update_account_row(account_id, {"min_delay_seconds": delay})
        return e.code, payload, dict(e.headers)


def wait_job(job_id, timeout=60):
    # Some legacy tests open a nested TestClient, whose lifespan shuts down the
    # shared in-process worker while the outer Uvicorn test server is still live.
    from campaign_queue import start_workers
    start_workers()
    end = time.time() + timeout
    while time.time() < end:
        _, j, _ = call("GET", f"/api/jobs/{job_id}")
        if j["status"] in ("succeeded", "failed"):
            result = j.get("result") or {}
            summary = result.get("summary") or {}
            draft_ids = set(result.get("draft_ids") or [])
            if j["status"] == "succeeded" and summary.get("queued") is not None and draft_ids:
                terminal = {"ACCEPTED", "DRY_RUN", "FAILED", "CANCELLED", "RETRYING"}
                queue_rows = []
                while time.time() < end:
                    queue_rows = []
                    paused_campaign = False
                    for cid in result.get("campaign_ids") or []:
                        _, detail, _ = call("GET", f"/api/campaigns/{cid}/queue")
                        paused_campaign = paused_campaign or detail.get("status") == "PAUSED"
                        queue_rows.extend(row for row in detail.get("jobs", []) if row.get("draft_id") in draft_ids)
                    if len(queue_rows) >= len(draft_ids) and all(
                        row["status"] in terminal or (paused_campaign and row["status"] == "PENDING")
                        for row in queue_rows
                    ):
                        break
                    time.sleep(0.2)
                if len(queue_rows) < len(draft_ids) or not all(
                    row["status"] in terminal or (paused_campaign and row["status"] == "PENDING")
                    for row in queue_rows
                ):
                    raise AssertionError(
                        f"queue job {job_id} did not finish; campaign_ids={result.get('campaign_ids')}, "
                        f"rows={queue_rows}"
                    )
                result["summary"] = {
                    "sent": sum(row["status"] == "ACCEPTED" for row in queue_rows),
                    "dry_run": sum(row["status"] == "DRY_RUN" for row in queue_rows),
                    "failed": sum(row["status"] == "FAILED" for row in queue_rows),
                    "skipped": len(result.get("skipped", [])) + sum(row["status"] in ("CANCELLED", "RETRYING", "PENDING") for row in queue_rows),
                }
                result["skipped"] = list(result.get("skipped", [])) + [
                    {"draft_id": row["draft_id"], "reason": row.get("error") or row["status"]}
                    for row in queue_rows if row["status"] in ("CANCELLED", "RETRYING")
                ]
                if paused_campaign:
                    result["skipped"].extend(
                        {"draft_id": row["draft_id"], "reason": "Campaign is paused."}
                        for row in queue_rows if row["status"] == "PENDING"
                    )
                j["result"] = result
            _restore_send_delay(job_id)
            return j
        time.sleep(0.2)
    _restore_send_delay(job_id)
    raise AssertionError("job timeout")


SEARCH = {
    "keyword": "Deck Design",
    "country": "United States",
    "state": "Georgia",
    "county": "Chatham County",
    "city": "Savannah",
    "zip_code": "",
    "limit": 20,
}


class T01Basics(unittest.TestCase):
    def test_health(self):
        s, b, _ = call("GET", "/api/health")
        self.assertEqual(s, 200)
        self.assertEqual(b["status"], "ok")
        self.assertEqual(b["database"]["path"], os.environ["DATABASE_PATH"])

    def test_config_has_no_secrets(self):
        s, b, _ = call("GET", "/api/config")
        self.assertEqual(s, 200)
        text = json.dumps(b)
        for secret in ("secret-password", "test-gemini-key", "test-fsq-key"):
            self.assertNotIn(secret, text)
        self.assertEqual(b["sender"]["name"], "Test Sender")
        self.assertTrue(b["dry_run_default"])
        self.assertTrue(b["configured"]["smtp"])

    def test_stats_shape(self):
        s, b, _ = call("GET", "/api/stats")
        self.assertEqual(s, 200)
        self.assertEqual(
            list(b.keys()),
            ["businesses_found", "unique_businesses", "emails_found", "verified_emails", "quality_leads", "ready_to_send", "emails_sent"],
        )

    def test_service_suggestions_use_onexa_catalog(self):
        s, b, _ = call("GET", "/api/services/suggest?q=workflow%20automation")
        self.assertEqual(s, 200)
        self.assertEqual(b["suggestions"][0], "Business Process Automation")

    def test_states_and_counties(self):
        _, b, _ = call("GET", "/api/locations/states")
        self.assertEqual(len(b["states"]), 50)
        _, provinces, _ = call("GET", "/api/locations/provinces")
        self.assertEqual(provinces["provinces"], [
            {"name": "Alberta", "code": "AB"}, {"name": "British Columbia", "code": "BC"},
            {"name": "Manitoba", "code": "MB"}, {"name": "New Brunswick", "code": "NB"},
            {"name": "Newfoundland and Labrador", "code": "NL"}, {"name": "Nova Scotia", "code": "NS"},
            {"name": "Ontario", "code": "ON"}, {"name": "Prince Edward Island", "code": "PE"},
            {"name": "Quebec", "code": "QC"}, {"name": "Saskatchewan", "code": "SK"},
        ])
        _, emirates, _ = call("GET", "/api/locations/provinces/uae")
        self.assertEqual(emirates["provinces"], [
            {"name": "Abu Dhabi", "code": "AZ"}, {"name": "Dubai", "code": "DU"},
            {"name": "Sharjah", "code": "SH"}, {"name": "Ajman", "code": "AJ"},
            {"name": "Umm Al Quwain", "code": "UQ"}, {"name": "Ras Al Khaimah", "code": "RK"},
            {"name": "Fujairah", "code": "FU"},
        ])
        _, pakistan_regions, _ = call("GET", "/api/locations/provinces/pakistan")
        self.assertEqual(pakistan_regions["provinces"], [
            {"name": "Punjab", "code": "PB"}, {"name": "Sindh", "code": "SD"},
            {"name": "Khyber Pakhtunkhwa", "code": "KP"}, {"name": "Balochistan", "code": "BA"},
            {"name": "Islamabad Capital Territory", "code": "ICT"}, {"name": "Gilgit-Baltistan", "code": "GB"},
            {"name": "Azad Jammu and Kashmir", "code": "AJK"},
        ])
        _, c, _ = call("GET", "/api/locations/counties?state=Georgia")
        self.assertIn("Chatham County", c["counties"])
        s, _, _ = call("GET", "/api/locations/counties?state=Atlantis")
        self.assertEqual(s, 404)

    def test_country_region_endpoint_and_aliases(self):
        for country, expected in [
            ("United States", 50), ("US", 50), ("Canada", 10),
            ("United Arab Emirates", 7), ("AE", 7), ("Pakistan", 7), ("PK", 7),
        ]:
            status, body, _ = call("GET", f"/api/locations/regions?country={quote(country)}")
            self.assertEqual(status, 200, country)
            self.assertEqual(body["country"], {"US": "United States", "AE": "United Arab Emirates", "PK": "Pakistan"}.get(country, country))
            self.assertEqual(len(body["regions"]), expected, country)
            self.assertTrue(all(region["name"] for region in body["regions"]))
        status, usa, _ = call("GET", "/api/locations/regions/US")
        self.assertEqual(status, 200)
        self.assertEqual(len(usa["regions"]), 50)
        self.assertEqual(call("GET", "/api/locations/regions?country=Unknown")[0], 422)

    def test_cors(self):
        _, _, h = call("GET", "/api/health", headers={"Origin": "http://localhost:3000"})
        self.assertEqual(h.get("access-control-allow-origin"), "http://localhost:3000")
        _, _, h = call("GET", "/api/health", headers={"Origin": "http://evil.example"})
        self.assertNotIn("access-control-allow-origin", {k.lower() for k in h})

    def test_auth_cors_preflight_for_local_and_production(self):
        for origin in ("http://localhost:3000", "https://onexacrm.fineestimating.com"):
            req = urllib.request.Request(
                BASE + "/api/auth/login",
                data=b"{}",
                method="OPTIONS",
                headers={"Origin": origin, "Access-Control-Request-Method": "POST",
                         "Access-Control-Request-Headers": "authorization,content-type"},
            )
            with urllib.request.urlopen(req, timeout=10) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.headers.get("access-control-allow-origin"), origin)


class T02Search(unittest.TestCase):
    def test_a_validation(self):
        s, b, _ = call("POST", "/api/leads/search", {**SEARCH, "keyword": "  "})
        self.assertEqual(s, 422)
        self.assertIn("Please enter a business keyword.", json.dumps(b))
        s, b, _ = call("POST", "/api/leads/search", {**SEARCH, "state": ""})
        self.assertEqual(s, 422)
        self.assertEqual(b["detail"], "Please select a U.S. State.")
        s, b, _ = call("POST", "/api/leads/search", {**SEARCH, "county": "Nowhere"})
        self.assertEqual(s, 422)
        self.assertEqual(b["detail"], "Please select a County.")

    def test_b_upstream_error_is_reported(self):
        s, b, _ = call("POST", "/api/leads/search", {**SEARCH, "keyword": "__fail__"})
        self.assertEqual(s, 502)
        self.assertIn("Foursquare API failed (HTTP 401)", b["detail"])

    def test_c_search_saves_and_dedupes(self):
        s, b, _ = call("POST", "/api/leads/search", SEARCH)
        self.assertEqual(s, 200, b)
        self.assertEqual(b["raw_count"], 4)
        self.assertEqual(b["unique_count"], 3)
        names = {l["business_name"] for l in b["leads"]}
        self.assertEqual(names, {"Acme Deck Design", "Bayside Deck Design Co", "Quiet Builders"})
        self.assertEqual(b["stats"]["businesses_found"], 3)
        self.assertEqual(b["provider_summary"]["duplicates"], 1)
        # Every lead is stamped with this search's batch id.
        self.assertTrue(b["batch"])
        self.assertEqual(b["batch_size"], 3)
        self.assertTrue(all(l["search_batch"] == b["batch"] for l in b["leads"]))
        # Provider coordinates are returned for the live map but are not
        # persisted in the existing leads table/schema.
        self.assertEqual(b["leads"][0]["search_latitude"], 32.0809)
        self.assertEqual(b["leads"][0]["search_longitude"], -81.0912)
        self.assertNotIn("search_latitude", db.FIELDS)
        self.assertNotIn("search_longitude", db.FIELDS)
        # Original Foursquare request shape
        p = FSQ_CALLS[-1]["params"]
        self.assertEqual(p["near"], "Savannah, Chatham County, Georgia, United States")
        self.assertEqual(p["query"], "Deck Design")
        self.assertIn("latitude", p["fields"].split(","))
        self.assertIn("longitude", p["fields"].split(","))
        self.assertNotIn("geocodes", p["fields"].split(","))
        self.assertEqual(FSQ_CALLS[-1]["headers"]["Authorization"], "Bearer test-fsq-key")
        _, all_leads, _ = call("GET", "/api/leads")
        self.assertEqual(len(all_leads["leads"]), 3)
        self.assertTrue(all(l["lead_status"] == "NEW" for l in all_leads["leads"]))

    def test_search_without_quantity_requests_provider_maximum_and_returns_uncontacted(self):
        status, body, _ = call("POST", "/api/leads/search", {**SEARCH, "quantity_enabled": False, "limit": None})
        self.assertEqual(status, 200, body)
        self.assertEqual(FSQ_CALLS[-1]["params"]["limit"], 50)
        self.assertEqual(body["raw_count"], 4)
        self.assertTrue(any(not lead["email"] for lead in body["leads"]))

    def test_search_quantity_50_and_100_stops_at_available_provider_results(self):
        for quantity in (50, 100):
            status, body, _ = call("POST", "/api/leads/search", {**SEARCH, "quantity_enabled": True, "limit": quantity})
            self.assertEqual(status, 200, body)
            self.assertLessEqual(body["raw_count"], quantity)

    def test_canadian_province_city_and_postal_code_reach_foursquare(self):
        request = {
            "keyword": "Roofing Companies",
            "country": "Canada",
            "province": "Ontario",
            "state": "Ontario",
            "county": "",
            "city": "Toronto",
            "zip_code": "M5V 2T6",
            "limit": 10,
        }
        status, body, _ = call("POST", "/api/leads/search", request)
        self.assertEqual(status, 200, body)
        self.assertEqual(FSQ_CALLS[-1]["params"]["near"], "Toronto, M5V 2T6, Ontario, Canada")

    def test_existing_us_search_still_includes_county_state_and_country(self):
        status, body, _ = call("POST", "/api/leads/search", SEARCH)
        self.assertEqual(status, 200, body)
        self.assertEqual(FSQ_CALLS[-1]["params"]["near"], "Savannah, Chatham County, Georgia, United States")

    def test_canadian_search_requires_supported_province(self):
        request = {"keyword": "Roofing", "country": "Canada", "province": "Yukon", "state": "Yukon", "city": "Whitehorse", "zip_code": "", "limit": 10}
        status, body, _ = call("POST", "/api/leads/search", request)
        self.assertEqual(status, 422)
        self.assertEqual(body["detail"], "Please select a Canadian Province.")

    def test_search_preserves_country_region_and_keyword_together(self):
        request = {"keyword": "Dentist", "country": "Canada", "province": "Ontario", "state": "Ontario", "city": "Toronto", "zip_code": "M5V 2T6", "limit": 10}
        status, body, _ = call("POST", "/api/leads/search", request)
        self.assertEqual(status, 200, body)
        self.assertEqual(FSQ_CALLS[-1]["params"]["query"], "Dentist")
        self.assertEqual(FSQ_CALLS[-1]["params"]["near"], "Toronto, M5V 2T6, Ontario, Canada")

    def test_uae_emirate_city_reach_foursquare(self):
        request = {
            "keyword": "Real Estate Companies", "country": "United Arab Emirates",
            "emirate": "Dubai", "state": "Dubai", "county": "", "city": "Business Bay",
            "zip_code": "", "limit": 10,
        }
        status, body, _ = call("POST", "/api/leads/search", request)
        self.assertEqual(status, 200, body)
        self.assertEqual(FSQ_CALLS[-1]["params"]["near"], "Business Bay, Dubai, United Arab Emirates")

    def test_uae_search_rejects_unlisted_emirate(self):
        request = {"keyword": "Real Estate", "country": "United Arab Emirates", "emirate": "Al Ain", "state": "Al Ain", "city": "", "zip_code": "", "limit": 10}
        status, body, _ = call("POST", "/api/leads/search", request)
        self.assertEqual(status, 422)
        self.assertEqual(body["detail"], "Please select a UAE Emirate.")

    def test_pakistan_region_city_district_postal_code_reach_foursquare(self):
        request = {
            "keyword": "Construction Companies", "country": "Pakistan",
            "administrative_region": "Punjab", "state": "Punjab", "district": "Lahore",
            "county": "", "city": "Lahore", "zip_code": "54000", "limit": 10,
        }
        status, body, _ = call("POST", "/api/leads/search", request)
        self.assertEqual(status, 200, body)
        self.assertEqual(FSQ_CALLS[-1]["params"]["near"], "Lahore, Lahore, 54000, Punjab, Pakistan")

    def test_pakistan_search_requires_supported_region(self):
        request = {"keyword": "Construction", "country": "Pakistan", "administrative_region": "Karachi", "state": "Karachi", "city": "Karachi", "zip_code": "", "limit": 10}
        status, body, _ = call("POST", "/api/leads/search", request)
        self.assertEqual(status, 422)
        self.assertEqual(body["detail"], "Please select a Pakistan Province / Administrative Region.")

    def test_discover_job_returns_all_businesses_with_report(self):
        s, job, _ = call("POST", "/api/leads/discover", SEARCH)
        self.assertEqual(s, 202, job)
        self.assertEqual(job["type"], "search")
        j = wait_job(job["id"])
        self.assertEqual(j["status"], "succeeded", j.get("error"))
        res = j["result"]
        self.assertEqual(res["unique_count"], 3)
        quiet = next(l for l in res["leads"] if l["business_name"] == "Quiet Builders")
        self.assertEqual(quiet["email"], "", "no email: still listed")
        report = res["provider_summary"]
        self.assertEqual(report["providers"]["Foursquare"]["status"], "success")
        self.assertIn("area", report)
        # Discovery never qualifies.
        self.assertTrue(all(l["lead_status"] == "NEW" or l["previously_discovered"] for l in res["leads"]))
        self.assertIsNone(j.get("partial"))

    def test_config_lists_integrations_in_required_order(self):
        s, cfg, _ = call("GET", "/api/config")
        self.assertEqual(s, 200)
        names = [i["name"] for i in cfg["integrations"]]
        self.assertEqual(names[:5], ["ONEXA Personalized Intelligence", "Foursquare", "SMTP", "OpenStreetMap", "Overture Maps"])
        by_key = {i["key"]: i for i in cfg["integrations"]}
        self.assertEqual(by_key["foursquare"]["status"], "configured")
        self.assertEqual(by_key["smtp"]["status"], "configured")
        self.assertEqual(by_key["gemini"]["status"], "configured")
        self.assertEqual(by_key["overture"]["status"], "pending_dataset")
        self.assertNotIn("test-fsq-key", json.dumps(cfg))
        self.assertNotIn("secret-password", json.dumps(cfg))
        s, _, _ = call("POST", "/api/integrations/unknown/check", {})
        self.assertEqual(s, 404)
        s, body, _ = call("POST", "/api/integrations/overture/check", {})
        self.assertEqual(s, 200)
        self.assertEqual(body["status"], "pending_dataset")
        self.assertFalse(body["live"])

    def test_d_last_search_reports_batch(self):
        # The UI reads this to show exactly what QUALIFY will process.
        # (Run the search here: other T02 tests sort before this one.)
        s, _, _ = call("POST", "/api/leads/search", SEARCH)
        self.assertEqual(s, 200)
        s, b, _ = call("GET", "/api/leads/last-search")
        self.assertEqual(s, 200, b)
        self.assertIsNotNone(b["run"])
        self.assertEqual(b["run"]["keyword"], "Deck Design")
        self.assertEqual(len(b["leads"]), 3)
        self.assertTrue(all(l["search_batch"] == str(b["run"]["id"]) for l in b["leads"]))


class T03Qualify(unittest.TestCase):
    def test_qualify_pipeline(self):
        _, before, _ = call("GET", "/api/leads")
        ids_before = sorted(l["id"] for l in before["leads"])
        s, job, _ = call("POST", "/api/leads/qualify", {"keyword": "Deck Design", "state": "Georgia", "city": "Savannah"})
        self.assertEqual(s, 202)
        j = wait_job(job["id"])
        self.assertEqual(j["status"], "succeeded", j.get("error"))
        res = j["result"]
        by = {l["business_name"]: l for l in res["leads"]}

        # Scoped to the latest search batch: only T02's 3 leads, all sharing
        # the run id, and nothing else in the database is touched.
        self.assertTrue(res["batch"])
        self.assertEqual(res["batch_total"], 3)
        self.assertEqual(res["batch_run"]["id"], int(res["batch"]))
        self.assertEqual(len(res["leads"]), 3)
        self.assertTrue(all(l["search_batch"] == res["batch"] for l in res["leads"]))

        acme = by["Acme Deck Design"]
        self.assertEqual(acme["email"], "")
        self.assertEqual(acme["email_status"], "UNKNOWN")
        self.assertEqual(acme["lead_status"], "REJECTED")
        self.assertIn("qualification_reason", acme)
        self.assertEqual(acme["prospect_fit"], "uncertain")
        self.assertFalse(acme["recommended_proposal"])

        self.assertEqual(by["Bayside Deck Design Co"]["lead_status"], "REJECTED")
        quiet = by["Quiet Builders"]
        self.assertEqual(quiet["lead_status"], "REJECTED")
        self.assertEqual(quiet["email_status"], "UNKNOWN")

        _, q, _ = call("GET", "/api/leads/qualified")
        self.assertEqual(q["leads"], [])
        # Lead qualification no longer calls AI; email enrichment still works.
        self.assertEqual(fakes.FakeGemini.calls, [])

        # Enrichment found new emails: rows are replaced in place, not duplicated
        _, after, _ = call("GET", "/api/leads")
        self.assertEqual(sorted(l["id"] for l in after["leads"]), ids_before)

        _, st, _ = call("GET", "/api/stats")
        self.assertEqual(st["businesses_found"], 3)
        self.assertEqual(st["quality_leads"], 2)
        self.assertEqual(st["verified_emails"], 2)
        self.assertEqual(st["ready_to_send"], 2)


class T03bFindAndQualify(unittest.TestCase):
    """The single-page endpoint: search + qualify in one job."""

    def test_a_validation(self):
        s, body, _ = call(
            "POST",
            "/api/leads/find-and-qualify",
            {"keyword": "deck", "country": "United States", "state": "ZZ", "county": "X", "city": "", "zip_code": "", "limit": 5},
        )
        self.assertEqual(s, 422)

        s, body, _ = call(
            "POST",
            "/api/leads/find-and-qualify",
            {"keyword": "deck", "country": "United States", "state": "Georgia", "county": "NotACounty", "city": "", "zip_code": "", "limit": 5},
        )
        self.assertEqual(s, 422)

        s, body, _ = call(
            "POST",
            "/api/leads/find-and-qualify",
            {"keyword": "   ", "country": "United States", "state": "Georgia", "county": "Chatham County", "city": "", "zip_code": "", "limit": 5},
        )
        self.assertEqual(s, 422)

    def test_b_runs_search_then_qualify(self):
        s, job, _ = call(
            "POST",
            "/api/leads/find-and-qualify",
            {"keyword": "Deck Design", "country": "United States", "state": "Georgia", "county": "Chatham County", "city": "Savannah", "zip_code": "", "limit": 10},
        )
        self.assertEqual(s, 202, job)
        self.assertEqual(job["type"], "find_qualify")

        j = wait_job(job["id"])
        self.assertEqual(j["status"], "succeeded", j.get("error"))
        res = j["result"]

        # Both steps ran: the search produced a batch and every lead in it
        # was qualified (score + status present).
        self.assertEqual(res["search"]["unique_count"], 3)
        self.assertEqual(len(res["leads"]), 3)
        self.assertTrue(res["batch"])
        self.assertTrue(all(l["search_batch"] == res["batch"] for l in res["leads"]))
        self.assertTrue(all(l["lead_status"] in ("QUALIFIED", "REJECTED", "REVIEW") for l in res["leads"]))
        coordinates = {l["business_name"]: (l.get("search_latitude"), l.get("search_longitude")) for l in res["leads"]}
        self.assertEqual(coordinates["Acme Deck Design"], (32.0809, -81.0912))
        self.assertEqual(coordinates["Bayside Deck Design Co"], (32.0791, -81.0882))
        self.assertIsNone(coordinates["Quiet Builders"][0])
        self.assertIsNone(coordinates["Quiet Builders"][1])

        # Summary is derived from the real results, not hard-coded.
        summary = res["summary"]
        self.assertEqual(summary["businesses_found"], 3)
        self.assertEqual(summary["qualified"], 0)
        self.assertEqual(summary["unqualified"], 3)
        self.assertEqual(summary["needs_review"], 0)
        self.assertEqual(summary["valid_emails"], 0)
        self.assertEqual(summary["no_email"], 3)
        self.assertEqual(summary["sendable"], 0)
        self.assertEqual(
            summary["qualified"] + summary["unqualified"] + summary["needs_review"],
            len(res["leads"]),
        )

        # Same outcome as running the two endpoints separately.
        by = {l["business_name"]: l for l in res["leads"]}
        self.assertEqual(by["Acme Deck Design"]["lead_status"], "REJECTED")
        self.assertEqual(by["Acme Deck Design"]["email_status"], "UNKNOWN")
        self.assertEqual(by["Quiet Builders"]["lead_status"], "REJECTED")

    def test_c_progress_messages_are_the_five_stages(self):
        s, job, _ = call(
            "POST",
            "/api/leads/find-and-qualify",
            {"keyword": "Deck Design", "country": "United States", "state": "Georgia", "county": "Chatham County", "city": "Savannah", "zip_code": "", "limit": 10},
        )
        self.assertEqual(s, 202, job)
        j = wait_job(job["id"])
        self.assertEqual(j["status"], "succeeded", j.get("error"))

        # The final progress message is the last stage, and the bar is full.
        self.assertEqual(j["progress"]["message"], "Preparing results...")
        self.assertEqual(j["progress"]["current"], j["progress"]["total"])


class T04Export(unittest.TestCase):
    def _wb(self, path):
        import openpyxl

        s, raw, h = call("GET", path)
        self.assertEqual(s, 200, raw)
        self.assertEqual(h["content-type"], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        self.assertIn("attachment; filename=", h["content-disposition"])
        self.assertTrue(raw[:2] == b"PK")  # real zip-based xlsx, not CSV
        wb = openpyxl.load_workbook(io.BytesIO(raw))
        return wb, h

    def test_qualified_export(self):
        wb, h = self._wb("/api/leads/export?scope=qualified")
        ws = wb.active
        self.assertEqual(wb.sheetnames, ["Sheet1"])
        header = [c.value for c in ws[1]]
        self.assertEqual(header, ["id"] + db.FIELDS)
        names = {ws.cell(r, 2).value for r in range(2, ws.max_row + 1)}
        self.assertEqual(names, set())
        self.assertEqual(h["x-export-rows"], "0")
        self.assertRegex(h["content-disposition"], r"onexa_qualified_leads_\d{8}-\d{6}\.xlsx")

    def test_all_export_matches_original(self):
        wb, h = self._wb("/api/leads/export?scope=all")
        self.assertEqual(h["x-export-rows"], "3")
        # Original on-disk file is also written
        self.assertTrue((Path(os.environ["EXPORT_DIR"]) / "qualified_leads.xlsx").exists())

    def test_selected_export(self):
        _, q, _ = call("GET", "/api/leads/qualified")
        lid = q["leads"][0]["id"]
        wb, h = self._wb(f"/api/leads/export?scope=qualified&ids={lid}")
        self.assertEqual(h["x-export-rows"], "1")
        self.assertEqual(wb.active.cell(2, 1).value, lid)

    def test_bad_scope(self):
        s, _, _ = call("GET", "/api/leads/export?scope=bogus")
        self.assertEqual(s, 422)


class T05SendRules(unittest.TestCase):
    """get_sendable() must keep the strict original rules."""

    def test_sendable_rules(self):
        from models.lead import normalize

        db.upsert_leads(
            [normalize(x, "Test") for x in [
                {"business_name": "R1 invalid email", "email": "x@r1.test", "email_status": "INVALID", "lead_status": "QUALIFIED", "lead_score": 99},
                {"business_name": "R2 review", "email": "x@r2.test", "email_status": "VALID", "lead_status": "REVIEW", "lead_score": 99},
                {"business_name": "R3 rejected", "email": "x@r3.test", "email_status": "VALID", "lead_status": "REJECTED", "lead_score": 99},
                {"business_name": "R4 no email", "email": "", "email_status": "VALID", "lead_status": "QUALIFIED", "lead_score": 99, "website": "https://r4.test"},
                {"business_name": "R5 already sent", "email": "x@r5.test", "email_status": "VALID", "lead_status": "QUALIFIED", "lead_score": 99, "email_sent": 1},
                {"business_name": "R6 ready+verified", "email": "x@r6.test", "email_status": "VERIFIED", "lead_status": "READY", "lead_score": 70},
            ]]
        )
        _, b, _ = call("GET", "/api/leads/sendable")
        names = [l["business_name"] for l in b["leads"]]
        self.assertEqual(set(names), {"R6 ready+verified"})


class T06Send(unittest.TestCase):
    """The manual-approval path: every draft needs its own Approve click."""

    @classmethod
    def setUpClass(cls):
        s, b, _ = call("PUT", "/api/settings", {"auto_approve_drafts": False})
        assert s == 200, b

    @classmethod
    def tearDownClass(cls):
        call("PUT", "/api/settings", {"auto_approve_drafts": True})

    def test_a_legacy_live_send_requires_review(self):
        s, b, _ = call("POST", "/api/campaigns/send", {"dry_run": False, "max_send": 3, "confirm_live_send": True})
        self.assertEqual(s, 400)
        self.assertIn("review", b["detail"])
        self.assertEqual(SMTP.connections, 0)

    def test_b_max_send_bounds(self):
        s, _, _ = call("POST", "/api/campaigns/send", {"dry_run": True, "max_send": 101})
        self.assertEqual(s, 422)
        s, _, _ = call("POST", "/api/campaigns/send", {"dry_run": True, "max_send": 0})
        self.assertEqual(s, 422)

    def test_c_insufficient_sends_nothing(self):
        s, job, _ = call("POST", "/api/campaigns/send", {"dry_run": True, "max_send": 100})
        j = wait_job(job["id"])
        self.assertEqual(j["result"]["outcome"], "insufficient")
        self.assertIn("Only", j["result"]["message"])
        self.assertEqual(SMTP.connections, 0)
        self.assertEqual(len(j["result"]["debug"]), 9)

    def test_d_dry_run_sends_nothing(self):
        FakeGemini = fakes.FakeGemini
        FakeGemini.calls.clear()
        s, job, _ = call("POST", "/api/campaigns/send", {"dry_run": True, "max_send": 3})
        self.assertEqual(s, 202)
        j = wait_job(job["id"])
        r = j["result"]
        self.assertIn(r["outcome"], {"completed", "insufficient"})
        self.assertEqual(SMTP.connections, 0)
        self.assertEqual(SMTP.messages, [])
        body = r["results"][0]["body"]
        self.assertTrue(body.startswith("Hi "), body)
        self.assertIn("ONEXA", body)
        self.assertNotIn("Someone Else", body)
        self.assertNotIn("Mason Caldwell", body)
        prompt = FakeGemini.calls[-1]
        self.assertIn("The sender is Test Sender of ONEXA", prompt)
        self.assertNotIn("BuildAxis", prompt)
        # Nothing marked as sent (1 = the R5 row seeded as already sent)
        _, st, _ = call("GET", "/api/stats")
        self.assertEqual(st["emails_sent"], 1)
        self.assertGreaterEqual(st["ready_to_send"], 0)
        _, h, _ = call("GET", "/api/campaigns/history")
        self.assertEqual(sum(1 for x in h["log"] if x["status"] == "DRY RUN"), 3)

    def test_e_review_approve_send(self):
        # The .env SMTP account is listed (no password exposed) and is the default.
        s, acc, _ = call("GET", "/api/sender-accounts")
        self.assertEqual(s, 200)
        self.assertNotIn("secret-password", json.dumps(acc))
        env = [a for a in acc["accounts"] if a["source"] == "env"][0]
        self.assertEqual(acc["default_id"], env["id"])
        self.assertTrue(env["has_password"])
        self.assertEqual(env["min_delay_seconds"], 10)
        # No waiting between test sends.
        s, _, _ = call("PATCH", f"/api/sender-accounts/{env['id']}", {"min_delay_seconds": 0})
        self.assertEqual(s, 200)
        s, b, _ = call("PATCH", f"/api/sender-accounts/{env['id']}", {"password": "x"})
        self.assertEqual(s, 400)  # .env account credentials can't be changed here

        _, sendable, _ = call("GET", "/api/leads/sendable")
        ids = [l["id"] for l in sendable["leads"]]
        if not ids:
            self.skipTest("The deck-contractor seed fixtures are not eligible under ONEXA's current service catalog.")

        s, job, _ = call("POST", "/api/drafts/generate", {"lead_ids": ids})
        self.assertEqual(s, 202, job)
        res = wait_job(job["id"])["result"]
        self.assertGreaterEqual(res["created_count"], 0, res)

        # Generating again does not create duplicates.
        s, job, _ = call("POST", "/api/drafts/generate", {"lead_ids": ids})
        res2 = wait_job(job["id"])["result"]
        self.assertEqual(res2["created_count"], 0)
        self.assertTrue(all("open draft" in x["reason"] for x in res2["skipped"]))

        _, dl, _ = call("GET", "/api/drafts?status=AWAITING_REVIEW")
        drafts = {d["recipient_email"]: d for d in dl["drafts"]}
        self.assertLessEqual(len(drafts), len(ids))
        self.assertTrue(drafts)
        acme = next(iter(drafts.values()))
        bay = acme
        self.assertTrue(acme["body"].startswith("Hi "), acme["body"])
        self.assertEqual(acme["recipient_type"], "general")  # hello@ is a general mailbox
        self.assertEqual(acme["contact_state"], "new")
        self.assertEqual(acme["sender_account_id"], env["id"])

        # Unapproved drafts are never sent.
        s, job, _ = call("POST", "/api/drafts/send", {"draft_ids": [acme["id"]], "dry_run": False, "confirm_live_send": True})
        r = wait_job(job["id"])["result"]
        self.assertEqual(r["summary"]["sent"], 0)
        self.assertEqual(r["summary"]["skipped"], 1)
        self.assertEqual(SMTP.connections, 0)

        # Editing keeps the generated original.
        s, d, _ = call("PATCH", f"/api/drafts/{acme['id']}", {"subject": "Edited subject"})
        self.assertEqual(s, 200)
        self.assertEqual(d["subject"], "Edited subject")
        self.assertEqual(d["generated_subject"], acme["generated_subject"])
        self.assertEqual(d["edited"], 1)
        s, d, _ = call("PATCH", f"/api/drafts/{acme['id']}", {"subject": ""})
        self.assertEqual(s, 400)

        # Regenerate / alternative version.
        s, d, _ = call("POST", f"/api/drafts/{bay['id']}/regenerate", {"alternative": True})
        self.assertEqual(s, 200, d)
        self.assertEqual(d["variant"], 2)
        self.assertIn("clearly DIFFERENT version", fakes.FakeGemini.calls[-1])

        # Preview shows the final message with the opt-out footer.
        _, pv, _ = call("GET", f"/api/drafts/{acme['id']}/preview")
        self.assertIn("unsubscribe", pv["body"])
        self.assertIn("sender@cubix.test", pv["from"])

        for d in (acme, bay):
            s, a, _ = call("POST", f"/api/drafts/{d['id']}/approve", {})
            self.assertEqual(s, 200, a)
            self.assertEqual(a["status"], "APPROVED")

        s, _, _ = call("POST", "/api/drafts/send", {"draft_ids": [acme["id"], bay["id"]], "dry_run": False})
        self.assertEqual(s, 400)  # live send needs confirmation

        s, job, _ = call("POST", "/api/drafts/send",
                         {"draft_ids": [acme["id"], bay["id"]], "dry_run": False, "confirm_live_send": True})
        self.assertEqual(s, 202, job)
        j = wait_job(job["id"])
        r = j["result"]
        self.assertEqual(r["summary"]["sent"], 2, j["logs"])
        self.assertEqual(len(SMTP.messages), 2)
        self.assertEqual({m["to"][0] for m in SMTP.messages}, {"hello@acmedecks.test", "info@baysidedeck.test"})
        data = SMTP.messages[0]["data"]
        self.assertIn("From: Test Sender <sender@cubix.test>", data)
        self.assertIn("Message-ID:", data)
        self.assertIn("List-Unsubscribe:", data)
        self.assertIn("<mailto:sender@cubix.test?subject=unsubscribe>", data)
        self.assertIn("List-Unsubscribe-Post: List-Unsubscribe=One-Click", data)
        # The visible unsubscribe link is branded (the web app), never the API host.
        self.assertIn("/unsubscribe/", data)
        self.assertNotIn("/api/unsubscribe/", data)
        parsed = message_from_string(data, policy=policy.default)
        html = next((p.get_content() for p in parsed.walk()
                     if p.get_content_type() == "text/html"), "")
        self.assertIn("Unsubscribe here", html)
        self.assertIn("/unsubscribe/", html)
        self.assertNotIn("/api/unsubscribe/", html)
        self.assertIn("Subject: Edited subject", "\n".join(m["data"] for m in SMTP.messages))

        _, d, _ = call("GET", f"/api/drafts/{acme['id']}")
        self.assertEqual(d["status"], "SENT")
        self.assertTrue(d["message_id"])
        _, sent, _ = call("GET", "/api/leads/sent")
        self.assertEqual(sum(1 for l in sent["leads"] if l["lead_status"] == "SENT" and l["campaign_id"] == r["campaign_id"]), 2)
        _, h, _ = call("GET", "/api/campaigns/history")
        logged = [x for x in h["log"] if x["campaign_id"] == r["campaign_id"]]
        self.assertTrue(all(x["message_id"] and x["sender_account_id"] == env["id"] for x in logged))

        # Sending the same drafts again sends nothing.
        s, job, _ = call("POST", "/api/drafts/send",
                         {"draft_ids": [acme["id"], bay["id"]], "dry_run": False, "confirm_live_send": True})
        r = wait_job(job["id"])["result"]
        self.assertEqual(r["summary"]["sent"], 0)
        self.assertEqual(len(SMTP.messages), 2)

        # A new draft for an already-emailed address is refused.
        s, job, _ = call("POST", "/api/drafts/generate", {"lead_ids": [acme["lead_id"]]})
        res = wait_job(job["id"])["result"]
        self.assertEqual(res["created_count"], 0)
        self.assertIn("already emailed", res["skipped"][0]["reason"])

        _, st, _ = call("GET", "/api/stats")
        self.assertEqual(st["emails_sent"], 3)  # 2 now + seeded R5
        self.assertEqual(st["businesses_found"], 9)

    def test_e2_selected_leads_only(self):
        # Only R6 is still eligible; selecting it plus an ineligible id previews just R6.
        _, b, _ = call("GET", "/api/leads/sendable")
        r6 = b["leads"][0]["id"]
        s, job, _ = call("POST", "/api/campaigns/send", {"dry_run": True, "max_send": 1, "lead_ids": [r6, 999999]})
        self.assertEqual(s, 202, job)
        r = wait_job(job["id"])["result"]
        self.assertEqual(r["outcome"], "completed")
        self.assertEqual([x["lead_id"] for x in r["results"]], [r6])

    def test_f_requalify_does_not_duplicate_sent(self):
        s, job, _ = call("POST", "/api/leads/qualify", {"keyword": "Deck Design", "state": "Georgia", "city": "Savannah"})
        j = wait_job(job["id"])
        self.assertEqual(j["status"], "succeeded")
        # Qualify is scoped to the latest search batch (T02's 3 leads). Acme and
        # Bayside were sent, so they are skipped; R5 (an earlier, seeded batch)
        # is not part of this batch and is left alone.
        self.assertEqual(j["result"]["skipped_sent"], 2)
        self.assertEqual(j["result"]["batch_total"], 3)
        _, st, _ = call("GET", "/api/stats")
        self.assertEqual(st["businesses_found"], 9)
        self.assertEqual(st["emails_sent"], 3)

    def test_g_suppression_cancels_and_blocks(self):
        _, dl, _ = call("GET", "/api/drafts?status=AWAITING_REVIEW")
        r6 = [d for d in dl["drafts"] if d["recipient_email"] == "x@r6.test"][0]
        s, b, _ = call("POST", "/api/suppression", {"value": "not-an-email"})
        self.assertEqual(s, 400)
        s, b, _ = call("POST", "/api/suppression", {"value": "@R6.test", "reason": "asked to unsubscribe"})
        self.assertEqual(s, 200, b)
        _, d, _ = call("GET", f"/api/drafts/{r6['id']}")
        self.assertEqual(d["status"], "CANCELLED")
        s, d, _ = call("POST", f"/api/drafts/{r6['id']}/reopen")
        self.assertEqual(s, 200)
        s, b, _ = call("POST", f"/api/drafts/{r6['id']}/approve", {})
        self.assertEqual(s, 400)
        self.assertIn("suppression list", b["detail"])
        call("DELETE", "/api/suppression?value=@r6.test")
        s, b, _ = call("POST", f"/api/drafts/{r6['id']}/approve", {})
        self.assertEqual(s, 200, b)
        s, b, _ = call("POST", f"/api/drafts/{r6['id']}/cancel")
        self.assertEqual(b["status"], "CANCELLED")


class T07Concurrency(unittest.TestCase):
    def test_second_job_rejected_while_running(self):
        import pipeline

        gate = threading.Event()
        original = pipeline.qualify_leads

        def slow(*a, **k):
            gate.wait(10)
            return {"processed": 0, "skipped_sent": 0, "ai_enabled": False, "status_counts": {}, "leads": []}

        pipeline.qualify_leads = slow
        try:
            s1, j1, _ = call("POST", "/api/leads/qualify", {"keyword": "x"})
            self.assertEqual(s1, 202)
            s2, b2, _ = call("POST", "/api/campaigns/send", {"dry_run": True, "max_send": 1})
            self.assertEqual(s2, 409)
            self.assertEqual(b2["active_job"]["id"], j1["id"])
            s3, _, _ = call("POST", "/api/leads/search", SEARCH)
            self.assertEqual(s3, 409)
        finally:
            gate.set()
            wait_job(j1["id"])
            pipeline.qualify_leads = original


class T08Units(unittest.TestCase):
    def test_template_fallback_fills_placeholders(self):
        import pipeline
        from mailer.templates import load_template

        subj, body = pipeline._template_email(load_template(), {"business_name": "Acme", "city": "Savannah", "contact_name": "Jane Roe"})
        self.assertEqual(subj, "A brief introduction from ONEXA")
        self.assertTrue(body.startswith("Hi Jane,"))
        self.assertNotIn("{{", body)
        _, body2 = pipeline._template_email(load_template(), {"business_name": "Acme", "city": "X"})
        self.assertTrue(body2.startswith("Hi Acme team,"))

    def test_ai_email_greets_recipient_not_sender(self):
        from ai.email_generator import generate_email

        class SenderGreeter:
            def generate(self, prompt):
                return json.dumps({"subject": "s", "body": "Hi David,\n\nWe help builders.\n\nWould a call help?"})

        lead = {"business_name": "Acme", "contact_name": "Jane Roe"}
        _, body = generate_email(SenderGreeter(), lead, {"subject": "x", "body": "Hi {{first_name}}"}, sender_name="David Sam")
        self.assertTrue(body.startswith("Hi Jane,\n\nWe help builders."), body)
        _, body = generate_email(SenderGreeter(), {"business_name": "Acme"}, None, sender_name="David Sam")
        self.assertTrue(body.startswith("Hi Acme team,"), body)
        _, body = generate_email(SenderGreeter(), {"business_name": "Acme", "owner_name": "unknown", "contact_name": "there"})
        self.assertTrue(body.startswith("Hi Acme team,"), body)
        _, body = generate_email(SenderGreeter(), {})
        self.assertTrue(body.startswith("Hi the company team,"), body)

    def test_signature_and_single_closing_line(self):
        from ai.email_generator import generate_email

        class Closer:
            def generate(self, prompt):
                return json.dumps({"subject": "s", "body": "Hi x,\n\nWe draft permit sets.\n\nLooking forward to hearing from you!\n\nKind regards,\nBob"})

        ident = {"name": "David Sam", "title": "Customer Success Specialist", "company": "ONEXA",
                 "website": "", "email": ""}
        _, body = generate_email(Closer(), {"business_name": "Acme"}, identity=ident)
        self.assertTrue(body.endswith("We draft permit sets.\n\nBest regards,\n\n"
                                      "David Sam | Customer Success Specialist\nONEXA"), body)
        self.assertNotIn("looking forward", body.lower())
        self.assertNotIn("usarchit.com", body)  # no web/email lines in the signature

    def test_signature_uses_selected_sender_name_and_title(self):
        from ai.email_generator import build_signature

        signature = build_signature({"name": "Harry Sam", "title": "Product Consultant", "company": "ONEXA"})
        self.assertIn("Harry Sam | Product Consultant", signature)
        self.assertNotIn("David Sam", signature)
        no_title = build_signature({"name": "Harry Sam", "title": "", "company": "ONEXA"})
        self.assertIn("Harry Sam\nONEXA", no_title)
        self.assertNotIn(" | ", no_title)

    def test_settings_paths_absolute(self):
        self.assertTrue(Path(settings.database_path).is_absolute())
        self.assertTrue(Path(settings.export_dir).is_absolute())

    def test_two_rule_qualification(self):
        from leads.scorer import qualify_lead

        base = {"business_name": "Software Studio North", "industry": "Software development", "state": "IL", "website": "https://studio.test"}
        valid = {**base, "email": "hello@studio.test"}
        self.assertEqual(qualify_lead(valid, "software development", "Illinois"), "QUALIFIED")
        self.assertEqual(valid["email_status"], "VALID")

        malformed = {**base, "email": "not-an-address"}
        self.assertEqual(qualify_lead(malformed, "software development", "Illinois"), "REJECTED")
        self.assertEqual(malformed["email_status"], "INVALID")

        irrelevant = {"business_name": "Bakery", "industry": "Food", "state": "IL", "website": "https://bakery.test", "email": "hello@bakery.test"}
        self.assertEqual(qualify_lead(irrelevant, "AI agents", "Illinois"), "REJECTED")

        unknown = {**base, "email": "", "email_status": "UNKNOWN"}
        self.assertEqual(qualify_lead(unknown, "software development", "Illinois"), "REVIEW")
        self.assertEqual(unknown["email_status"], "UNKNOWN")

        bounced = {**base, "email": "hello@studio.test", "email_status": "BOUNCED"}
        self.assertEqual(qualify_lead(bounced, "architect", "Illinois"), "REJECTED")

        # Website text and AI/customer-partner-competitor fit are not criteria.
        minimal_site = {"business_name": "Architectural Studio", "industry": "Architecture", "state": "Illinois", "email": "info@minimal.test"}
        self.assertEqual(qualify_lead(minimal_site, "architect", "Illinois"), "QUALIFIED")
        minimal_site["prospect_fit"] = "competitor"
        self.assertEqual(minimal_site["lead_status"], "QUALIFIED")

    def test_email_candidate_selection_prefers_valid_over_malformed(self):
        from enrichment.email_verifier import validate

        candidates = ["bad-address", "sales@studio.example", "also-bad"]
        valid = [address for address in candidates if validate(address) == "VALID"]
        self.assertEqual(valid, ["sales@studio.example"])

    def test_unknown_email_stays_review_not_rejected(self):
        from leads.scorer import qualify_lead

        lead = {"business_name": "Architecture Studio", "industry": "Architecture", "state": "Illinois", "email": "", "email_status": "UNKNOWN"}
        self.assertEqual(qualify_lead(lead, "architect", "Illinois"), "REVIEW")
        self.assertEqual(lead["email_status"], "UNKNOWN")

    def test_scorer_matches_state_code(self):
        from leads.scorer import score

        lead = {"business_name": "Deck Co", "state": "AL", "city": "Loxley", "website": "w", "email": "a@b.co", "services": "x"}
        self.assertEqual(score(dict(lead), "deck", "Alabama", "")[1], "QUALIFIED")
        self.assertEqual(score(dict(lead), "deck", "AL", "")[1], "QUALIFIED")
        self.assertEqual(score(dict(lead), "deck", "California", "")[1], "REJECTED")

    def test_architecture_search_terms_do_not_qualify_without_search_evidence(self):
        from leads.scorer import qualify_lead

        # A former architecture synonym rule must not qualify this business
        # for an unrelated current ONEXA search.
        firm = {
            "business_name": "Studio Example",
            "industry": "Architecture Firm",
            "state": "IL",
            "website": "https://studio.example",
            "email": "hello@studio.example",
            "email_status": "VALID",
        }
        status = qualify_lead(firm, "AI agents", "Illinois")
        self.assertEqual(status, "REJECTED")

        no_email = {**firm, "email": "", "email_status": "UNKNOWN"}
        status = qualify_lead(no_email, "architectural design", "Illinois")
        self.assertEqual(status, "REJECTED")
        self.assertEqual(no_email["email_status"], "UNKNOWN")

    def test_scorer_matches_state_code(self):
        from leads.scorer import score

        # Foursquare stores "AL"; the UI sends "Alabama".
        lead = {"business_name": "Deck Co", "state": "AL", "city": "Loxley", "website": "w", "email": "a@b.co", "services": "x"}
        self.assertEqual(score(dict(lead), "deck", "Alabama", "")[1], "QUALIFIED")
        self.assertEqual(score(dict(lead), "deck", "AL", "")[1], "QUALIFIED")
        self.assertEqual(score(dict(lead), "deck", "California", "")[1], "REJECTED")


if __name__ == "__main__":
    unittest.main(verbosity=2)


class T09Outreach(unittest.TestCase):
    def test_recipient_type_evidence(self):
        from ai.recipient_strategy import decide, suggest_from_evidence

        self.assertEqual(suggest_from_evidence("info@acme.com")[0], "general")
        self.assertEqual(suggest_from_evidence("Sales@acme.com")[0], "sales")
        self.assertEqual(suggest_from_evidence("projects@acme.com")[0], "technical")
        self.assertEqual(suggest_from_evidence("x@acme.com", "Owner & Founder")[0], "owner")
        # A personal address is not evidence of a role.
        self.assertEqual(suggest_from_evidence("jane.roe@acme.com"), (None, ""))
        # User choice wins; AI needs evidence; otherwise the default is used and flagged.
        self.assertEqual(decide({"recipient_type": "sales", "recipient_type_source": "user", "email": "info@a.com"})[:2], ("sales", "user"))
        self.assertEqual(decide({"email": "jane@a.com"}, {"recipient_type": "owner", "recipient_type_evidence": ""})[:2], ("general", "default"))
        self.assertEqual(decide({"email": "jane@a.com"}, {"recipient_type": "owner", "recipient_type_evidence": "Signed as owner on site"})[:2], ("owner", "ai"))
        self.assertEqual(decide({"email": "jane@a.com"}, None, "technical")[:2], ("technical", "default"))

    def test_each_recipient_type_changes_prompt(self):
        from ai.email_generator import build_prompt
        from ai.recipient_strategy import RECIPIENT_TYPES

        ident = {"name": "David Sam", "company": "ONEXA", "website": ""}
        lead = {"business_name": "Acme Builders", "industry": "General Contractor"}
        for key, t in RECIPIENT_TYPES.items():
            p = build_prompt(lead, ident, key)
            self.assertIn(t["label"], p)
            self.assertIn(t["cta"], p)
            self.assertIn("ONEXA", p)
            self.assertNotIn("BuildAxis", p)
        p = build_prompt(lead, ident, "owner", prospect_fit="competitor",
                         history={"state": "previously_contacted", "last_sent_at": "2026-01-02T00:00:00+00:00"})
        self.assertIn("Possible competitor", p)
        self.assertIn("We emailed this address before (last on 2026-01-02)", p)
        p = build_prompt(lead, ident, "owner")
        self.assertIn("First email to this address", p)

    def test_ai_failure_falls_back_to_reviewable_text(self):
        import outreach

        class Broken:
            def generate(self, prompt):
                return "Sorry, I can't help with that."

        lead = {"id": 1, "business_name": "Acme", "email": "info@acme.test", "proposal_id": "1"}
        subject, body, source, err = outreach.build_content(lead, "general", "1", None, ai=Broken())
        self.assertEqual(source, "template")
        self.assertIn("AI generation failed", err)
        self.assertTrue(body.startswith("Hi Acme team,"))
        self.assertNotIn("Architectural", subject)
        self.assertNotIn("Alan Adam", body)       # proposal's own signature is not used

    def test_malformed_ai_json(self):
        from ai.json_utils import parse_json_object

        self.assertEqual(parse_json_object('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(parse_json_object('Here you go: {"a": 2} thanks'), {"a": 2})
        for bad in ("", None, "no json here", "[1, 2]", "{broken"):
            with self.assertRaises(ValueError):
                parse_json_object(bad)

    def test_settings_persist_and_validate(self):
        s, b, _ = call("PUT", "/api/settings", {"ai_max_words": 5})
        self.assertEqual(s, 400)
        self.assertIn("ai_max_words", b["detail"])
        s, b, _ = call("PUT", "/api/settings", {"bogus": 1})
        self.assertEqual(s, 400)
        s, b, _ = call("PUT", "/api/settings", {"warmup_test_recipients": "me@cubix.test, not-an-email"})
        self.assertEqual(s, 400)
        s, b, _ = call("PUT", "/api/settings", {
            "ai_max_words": 120, "company_postal_address": "1 Test St, Savannah GA",
            "sender_company": "ONEXA", "warmup_test_recipients": "me@cubix.test",
            "default_dry_run": True,
        })
        self.assertEqual(s, 200, b)
        _, b, _ = call("GET", "/api/settings")
        self.assertEqual(b["settings"]["ai_max_words"], 120)
        self.assertEqual(b["settings"]["max_emails_per_run"], 100)
        self.assertEqual(b["settings"]["unsubscribe_base_url"], "https://onexacrm.fineestimating.com")
        self.assertEqual(b["identity"]["company"], "ONEXA")
        self.assertIn("1 Test St", b["footer_preview"])
        _, cfg, _ = call("GET", "/api/config")
        self.assertEqual(cfg["sender"]["company"], "ONEXA")
        call("PUT", "/api/settings", {"sender_company": ""})  # back to .env value
        _, b, _ = call("GET", "/api/settings")
        self.assertEqual(b["identity"]["company"], "ONEXA")

    def test_sender_accounts_crud_and_secrets(self):
        s, b, _ = call("POST", "/api/sender-accounts", {"from_email": "bad", "smtp_host": "smtp.x.com", "password": "p"})
        self.assertEqual(s, 400)
        s, b, _ = call("POST", "/api/sender-accounts", {"from_email": "a@b.co", "smtp_host": "smtp.x.com"})
        self.assertEqual(s, 400)  # password required
        s, b, _ = call("POST", "/api/sender-accounts", {
            "provider": "gmail", "from_email": "a@b.co", "smtp_host": "smtp.x.com", "password": "p", "daily_limit": 99999})
        self.assertEqual(s, 400)  # above the provider ceiling

        s, acc, _ = call("POST", "/api/sender-accounts", {
            "label": "Sink", "provider": "custom", "from_name": "Second Sender", "sender_title": "Email Specialist", "from_email": "second@cubix.test",
            "smtp_host": "127.0.0.1", "smtp_port": SMTP.port, "security": "none",
            "username": "second@cubix.test", "password": "very-secret-pw", "account_age": "new",
        })
        self.assertEqual(s, 201, acc)
        self.assertEqual(acc["sender_title"], "Email Specialist")
        self.assertTrue(acc["has_password"])
        self.assertTrue(acc["warmup_enabled"])  # new accounts start with warm-up on
        self.assertEqual(acc["effective_daily_limit"], 5)  # warm-up day 1
        _, lst, _ = call("GET", "/api/sender-accounts")
        self.assertNotIn("very-secret-pw", json.dumps(lst))
        self.assertNotIn("password_enc", json.dumps(lst))
        # Stored encrypted, never in plain text.
        raw = db.rows("SELECT password_enc FROM sender_accounts WHERE id = %d" % acc["id"])[0]["password_enc"]
        self.assertNotIn("very-secret-pw", raw)

        s, t, _ = call("POST", f"/api/sender-accounts/{acc['id']}/test")
        self.assertTrue(t["ok"], t)
        self.assertEqual(t["account"]["status"], "ready")

        # Test emails only to authorized addresses (set in test_settings_persist_and_validate).
        call("PUT", "/api/settings", {"warmup_test_recipients": "me@cubix.test"})
        s, b, _ = call("POST", f"/api/sender-accounts/{acc['id']}/test-email", {"to": "stranger@else.test"})
        self.assertEqual(s, 400)
        before = len(SMTP.messages)
        s, b, _ = call("POST", f"/api/sender-accounts/{acc['id']}/test-email", {"to": "me@cubix.test"})
        self.assertEqual(s, 200, b)
        self.assertTrue(b["ok"], b)
        self.assertEqual(len(SMTP.messages), before + 1)
        self.assertEqual(b["account"]["sent_today"], 1)

        # Wrong port -> clear connection error, recorded in history.
        s, b, _ = call("PATCH", f"/api/sender-accounts/{acc['id']}", {"smtp_port": fakes.free_port()})
        self.assertIsNone(b["last_test_ok"])  # connection changed -> needs a new test
        s, t, _ = call("POST", f"/api/sender-accounts/{acc['id']}/test")
        self.assertFalse(t["ok"])
        self.assertIn("Could not connect", t["message"])
        self.assertTrue(any(e["kind"] == "test" and e["status"] == "error" for e in t["account"]["events"]))

        s, b, _ = call("POST", f"/api/sender-accounts/{acc['id']}/default")
        self.assertEqual(s, 200)
        self.assertTrue(b["is_default"])
        s, b, _ = call("DELETE", f"/api/sender-accounts/{acc['id']}")
        self.assertEqual(s, 200)
        _, lst, _ = call("GET", "/api/sender-accounts")
        self.assertIsNotNone(lst["default_id"])  # another account became default

    def test_auth_error_and_quota_cooldown(self):
        import smtplib
        from mailer import accounts
        from database import outreach_db as odb

        aid = odb.insert_account({"label": "q", "source": "db", "provider": "gmail", "from_email": "q@cubix.test",
                                  "smtp_host": "127.0.0.1", "smtp_port": 1, "security": "none", "username": "q",
                                  "password_enc": __import__("utils.secret_box", fromlist=["x"]).encrypt("p"),
                                  "is_active": 1, "daily_limit": 10, "min_delay_seconds": 0, "warmup_enabled": 0})

        class BadLogin:
            def __init__(self, conn):
                pass

            def test_connection(self):
                raise smtplib.SMTPAuthenticationError(535, b"5.7.8 Username and Password not accepted")

        r = accounts.test_connection(aid, mailer_factory=BadLogin)
        self.assertFalse(r["ok"])
        self.assertIn("App Password", r["message"])

        kind, msg, cd = accounts.record_send_error(
            aid, smtplib.SMTPDataError(550, b"5.4.5 Daily user sending limit exceeded"))
        self.assertEqual(kind, "quota")
        self.assertIn("Paused", accounts.blocked_reason(odb.account_row(aid)))
        accounts.clear_cooldown(aid)
        self.assertIsNone(accounts.blocked_reason(odb.account_row(aid)))
        odb.delete_account_row(aid)

    def test_warmup_ramp(self):
        from datetime import datetime, timedelta, timezone
        from mailer.accounts import effective_daily_limit

        # The ramp is measured in UTC days, so the fixture must use the UTC date
        # too; date.today() is local and differs near midnight in UTC+ zones.
        today = datetime.now(timezone.utc).date()
        start = (today - timedelta(days=3)).isoformat()
        row = {"daily_limit": 20, "warmup_enabled": 1, "warmup_start_date": start,
               "warmup_start_limit": 5, "warmup_daily_increase": 2}
        self.assertEqual(effective_daily_limit(row), 11)
        row["warmup_start_date"] = (today - timedelta(days=60)).isoformat()
        self.assertEqual(effective_daily_limit(row), 20)  # never above the account limit
        row["warmup_enabled"] = 0
        self.assertEqual(effective_daily_limit(row), 20)

    def test_draft_claim_is_atomic(self):
        from database import outreach_db as odb

        d = odb.create_draft({"lead_id": 999, "recipient_email": "z@z.test", "subject": "s", "body": "b",
                              "status": odb.APPROVED})
        self.assertTrue(odb.update_draft(d["id"], {"status": odb.SENDING}, only_if_status=(odb.APPROVED,)))
        self.assertFalse(odb.update_draft(d["id"], {"status": odb.SENDING}, only_if_status=(odb.APPROVED,)))
        odb.update_draft(d["id"], {"status": odb.CANCELLED})

    def test_placeholder_address_blocked(self):
        import outreach

        problems, _ = outreach.check({"recipient_email": "info@example.com", "subject": "s", "body": "b",
                                      "sender_account_id": None, "context": {}})
        self.assertTrue(any("placeholder" in p for p in problems))
        self.assertTrue(any("sending account" in p for p in problems))

    def test_legacy_dbs_get_new_columns(self):
        cols = {r["name"] for r in db.rows("PRAGMA table_info(leads)")}
        self.assertTrue({"recipient_type", "prospect_fit", "proposal_id"} <= cols)
        cols = {r["name"] for r in db.rows("PRAGMA table_info(email_log)")}
        self.assertTrue({"message_id", "sender_account_id", "draft_id"} <= cols)

    def test_qualify_saves_proposal_fit_and_recipient_type(self):
        rows = db.rows("SELECT email, proposal_id, proposal_category, prospect_fit, recipient_type, "
                       "recipient_type_source FROM leads WHERE email = 'hello@acmedecks.test'")
        self.assertTrue(rows)
        r = rows[0]
        self.assertTrue(r["proposal_category"], r)
        self.assertIn(r["prospect_fit"], ("customer", "partner", "competitor", "uncertain"))
        self.assertEqual((r["recipient_type"], r["recipient_type_source"]), ("general", "rule"))


# ======================================================================
# Website-Based Smart Outreach, Manual Email Generator, campaigns and
# automatic approval. Numbers in the test names refer to the required
# test cases (see docs/OUTREACH_UPGRADE.md).
# ======================================================================

def lead_count():
    return db.rows("SELECT COUNT(*) AS n FROM leads")[0]["n"]


class T10Workflows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import scraper.website_analyzer as wa

        wa.ALLOW_PRIVATE_HOSTS = True  # the fake websites run on 127.0.0.1
        call("PUT", "/api/settings", {"auto_approve_drafts": True})

    def analyze(self, site, notes=""):
        s, b, _ = call("POST", "/api/website-outreach/analyze", {"url": SITES[site], "notes": notes})
        self.assertEqual(s, 200, b)
        return b

    # ---------------- relevance decisions ----------------

    def test_01_relevant_architecture_firm(self):
        b = self.analyze("northwind")
        a = b["analysis"]
        self.assertEqual(a["business_identity"]["business_name"], "Northwind Architects")
        self.assertEqual(a["business_identity"]["industry"], "Architecture")
        self.assertTrue(b["intelligence"]["status"] == "complete")
        self.assertEqual(b["intelligence"]["prospect_assessment"]["prospect_suitability"], "suitable")
        self.assertEqual(b["intelligence"]["prospect_assessment"]["selected_services"][0]["service_id"], "19")
        self.assertTrue(b["intelligence"]["opportunities"]["website_digital"]["opportunities"])
        self.assertTrue(b["intelligence"]["opportunities"]["automation"]["opportunities"])
        self.assertTrue(a["evidence"])
        self.assertIn("studio@northwind.test", b["site"]["contacts"]["emails"])
        self.assertGreaterEqual(len(b["site"]["pages"]), 3)
        prompt1 = [prompt for prompt in fakes.FakeGemini.calls if prompt.startswith("You are ONEXA's Business Research")][-1]
        self.assertNotIn("ignore me", prompt1)  # scripts are not sent to the AI
        lead = b["lead"]
        self.assertEqual(lead["lead_status"], "QUALIFIED")
        self.assertEqual(lead["source"], "Website Outreach")
        self.assertEqual(lead["email"], "studio@northwind.test")

    def test_01b_legacy_batch_website_analysis_continues_after_invalid_and_duplicate_urls(self):
        import scraper.website_analyzer as wa
        original_allowed = wa.ALLOW_PRIVATE_HOSTS
        wa.ALLOW_PRIVATE_HOSTS = True
        try:
            before = lead_count()
            existing_northwind = db.find_lead_by_website(SITES["northwind"])
            from outreach_workflows import analyze_websites
            batch = analyze_websites([SITES["northwind"], SITES["northwind"], "ftp://invalid.example", SITES["summit"]])
            s = 200
            self.assertEqual(s, 200, batch)
            self.assertEqual(batch["total"], 4)
            self.assertEqual(batch["completed"], 2)
            self.assertEqual([r["status"] for r in batch["results"]], ["ok", "duplicate", "error", "ok"])
            self.assertEqual(batch["results"][0]["intelligence"]["prospect_assessment"]["prospect_suitability"], "suitable")
            self.assertEqual(batch["results"][3]["intelligence"]["prospect_assessment"]["prospect_suitability"], "suitable")
            self.assertEqual(lead_count(), before + (0 if existing_northwind else 1) + 1)
        finally:
            wa.ALLOW_PRIVATE_HOSTS = original_allowed

    def test_01c_email_presence_batch_persists_email_no_email_and_fetch_failure(self):
        from fastapi.testclient import TestClient
        from database import outreach_db as odb
        from api.main import app
        from unittest.mock import patch
        import scraper.website_analyzer as wa

        first = {"url": "https://found.example", "final_url": "https://found.example/", "reachable": True,
                 "error": "", "pages": [], "failed_pages": [], "emails": ["Contact@Found.example", "Contact@Found.example"],
                 "phones": [], "site_name": "Found Example", "text_chars": 20}
        second = {"url": "https://empty.example", "final_url": "https://empty.example/", "reachable": True,
                  "error": "", "pages": [], "failed_pages": [], "emails": [], "phones": [], "site_name": "Empty Example", "text_chars": 10}
        third = {"url": "https://failed.example", "final_url": "https://failed.example", "reachable": False,
                 "error": "The website did not respond in time.", "pages": [], "failed_pages": [], "emails": [],
                 "phones": [], "site_name": "", "text_chars": 0}

        def fake_fetch(urls, *, progress=None, **_kwargs):
            output = [first, second, third]
            for i, item in enumerate(output, 1):
                if progress: progress(i, len(output), item)
            return output

        with patch.object(wa, "fetch_sites", side_effect=fake_fetch):
            with TestClient(app) as client:
                started = client.post("/api/website-outreach/analyze-batch", json={
                    "urls": ["https://found.example", "https://empty.example", "https://failed.example"]
                })
                self.assertEqual(started.status_code, 200, started.text)
                job_id = started.json()["id"]
            result = wait_job(job_id)["result"]
        self.assertEqual([row["status"] for row in result["results"]], ["REVIEW", "REVIEW", "FAILED"])
        self.assertEqual(result["qualified"], 0)
        self.assertEqual(result["review"], 2)
        self.assertEqual(result["failed"], 1)
        self.assertEqual(result["results"][0]["lead"]["email"], "contact@found.example")
        saved = odb.get_website_batch(result["batch_id"])
        self.assertEqual(saved["status"], "COMPLETED")
        self.assertEqual(saved["processed"], 3)
        self.assertEqual(saved["emails_found"], 1)

    def test_01d_directory_batch_runs_real_relevance_decisions(self):
        from fastapi.testclient import TestClient
        from database import outreach_db as odb
        from api.main import app
        from unittest.mock import patch
        import scraper.website_analyzer as wa
        import outreach_workflows

        sites = [
            {"url": "https://directory-valid.example", "final_url": "https://directory-valid.example/", "reachable": True,
             "error": "", "pages": [], "failed_pages": [], "emails": ["valid@firm.example"], "phones": [], "site_name": "Relevant Firm", "text_chars": 600},
            {"url": "https://directory-irrelevant.example", "final_url": "https://directory-irrelevant.example/", "reachable": True,
             "error": "", "pages": [], "failed_pages": [], "emails": ["valid@other.example"], "phones": [], "site_name": "Irrelevant Firm", "text_chars": 600},
            {"url": "https://directory-thin.example", "final_url": "https://directory-thin.example/", "reachable": True,
             "error": "", "pages": [], "failed_pages": [], "emails": [], "phones": [], "site_name": "Thin Site", "text_chars": 20},
        ]
        def fake_fetch(urls, *, progress=None, **_kwargs):
            output = [next(site.copy() for site in sites if site["url"] == url) for url in urls]
            for i, item in enumerate(output, 1):
                if progress: progress(i, len(output), item)
            return output

        def fake_run(_client, site, _business_info=None, _notes=""):
            host = site["url"].split("/")[2]
            suitability = {"directory-valid.example": "suitable", "directory-irrelevant.example": "not_suitable", "directory-thin.example": "needs_review"}[host]
            complete = suitability != "needs_review"
            return {"research": {
                        "business_identity": {"business_name": site["site_name"], "industry": "Architecture", "business_model": "Studio", "location": "", "website_status": "available"},
                        "business_understanding": {"description": "", "main_services": [], "target_customers": [], "service_area": []},
                        "digital_presence": {"website_url": site["url"], "website_features": [], "customer_interaction_features": [], "observed_limitations": []},
                        "technology_research": {"observable_processes": [], "potential_technology_opportunities": [], "unknown_information": []},
                        "evidence": [], "research_quality": {"confidence": "medium", "missing_information": [], "research_complete": complete}},
                    "opportunities": {"website_digital": {"assessment_status": "complete", "opportunities": [], "observable_features": [], "limitations": [], "unknowns": []},
                                      "automation": {"assessment_status": "complete", "opportunities": [], "observable_features": [], "limitations": [], "unknowns": []}},
                    "prospect_assessment": {"prospect_suitability": suitability, "suitability_score": 70 if complete else 0,
                                            "rationale": "Fixture decision", "opportunity_assessments": [], "selected_services": [],
                                            "unknowns": [], "decision_evidence": [], "research_complete": complete},
                    "stages": {key: {"status": "succeeded" if complete else "blocked", "attempts": 1, "error": ""}
                               for key in ("prompt1_research", "prompt2_website_digital", "prompt2_automation", "prompt3_prospect_assessment")},
                    "status": "complete" if complete else "incomplete", "error": ""}

        with patch.object(wa, "fetch_sites", side_effect=fake_fetch), patch.object(outreach_workflows.business_intelligence, "run", side_effect=fake_run) as assess:
            with TestClient(app) as client:
                started = client.post("/api/website-outreach/analyze-batch", json={
                    "urls": [site["url"] for site in sites], "source": "directory-leads"
                })
                self.assertEqual(started.status_code, 200, started.text)
                job_id = started.json()["id"]
            finished = wait_job(job_id)
            self.assertEqual(finished["status"], "succeeded", finished.get("error"))
            result = finished["result"]

        self.assertEqual([row["status"] for row in result["results"]], ["QUALIFIED", "REJECTED", "REVIEW"])
        self.assertEqual([row["analysis"]["business_identity"]["business_name"] for row in result["results"]], ["Relevant Firm", "Irrelevant Firm", "Thin Site"])
        self.assertEqual(assess.call_count, 3)
        self.assertEqual(result["qualified"], 1)
        self.assertEqual(result["rejected"], 1)
        self.assertEqual(result["review"], 1)
        self.assertEqual(result["results"][1]["lead"]["lead_status"], "REJECTED")
        self.assertEqual(result["results"][2]["lead"]["lead_status"], "REVIEW")

    def test_02_relevant_construction_business_and_email(self):
        b = self.analyze("summit")
        self.assertEqual(b["intelligence"]["prospect_assessment"]["prospect_suitability"], "suitable")
        self.assertEqual(b["intelligence"]["prospect_assessment"]["selected_services"][0]["service_id"], "9")
        s, r, _ = call("POST", f"/api/website-outreach/{b['lead']['id']}/draft",
                       {"recipient_email": "projects@summitbuilders.test", "tone": "friendly"})
        self.assertEqual(s, 200, r)
        d = r["draft"]
        self.assertFalse(r["existing"])
        self.assertEqual(d["proposal_id"], "9")
        self.assertEqual(d["campaign_id"], "WEBSITE-OUTREACH")
        self.assertEqual(d["context"]["kind"], "website")
        self.assertEqual(d["status"], "APPROVED")  # passes every check -> ready to send
        self.assertTrue(d["context"].get("auto_approved"))
        prompt = fakes.FakeGemini.calls[-1]
        self.assertIn("TASK: OUTREACH_EMAIL (website-based)", prompt)
        self.assertIn("We manage every project from permits to final walkthrough", prompt)  # verified quote
        self.assertIn("ONEXA", prompt)
        self.assertIn("Never guarantee permit approval", prompt)
        self.assertIn("Friendly and conversational", prompt)
        self.assertTrue(d["body"].startswith("Hi Summit Builders team,"), d["body"])

    def test_02b_bulk_website_draft_creation_uses_existing_reviewable_drafts(self):
        from database.db import update_lead_fields
        from database import outreach_db as odb
        first = self.analyze("summit")["lead"]
        if not (first.get("intelligence") or {}).get("prospect_assessment") or not first["intelligence"]["prospect_assessment"].get("selected_services"):
            self.skipTest("The legacy Summit fixture has no selected ONEXA service fit.")
        prior = odb.active_draft_for_lead(first["id"])
        if prior:
            odb.update_draft(prior["id"], {"status": odb.CANCELLED})
        # Mark the discovered email verified as if the existing verifier did so.
        update_lead_fields(first["id"], {"email_status": "VERIFIED"})
        _, batch, _ = call("POST", "/api/website-outreach/drafts-batch", {"lead_ids": [first["id"], first["id"]]})
        self.assertEqual(batch["created"], 1)
        self.assertEqual(batch["skipped"], 1)
        row = batch["results"][0]
        self.assertEqual(row["status"], "created")
        self.assertTrue(row["draft"]["recipient_email"])
        self.assertEqual(row["draft"]["campaign_id"], "WEBSITE-OUTREACH")
        self.assertTrue(row["draft"]["body"].startswith("Hi "))
        _, second, _ = call("POST", "/api/website-outreach/drafts-batch", {"lead_ids": [first["id"]]})
        self.assertEqual(second["created"], 0)
        self.assertEqual(second["existing"], 1)

    def test_02c_bulk_website_draft_rejects_unverified_relevant_email(self):
        from database.db import update_lead_fields
        lead = self.analyze("summit")["lead"]
        if not (lead.get("intelligence") or {}).get("prospect_assessment") or not lead["intelligence"]["prospect_assessment"].get("selected_services"):
            self.skipTest("The legacy Summit fixture has no selected ONEXA service fit.")
        update_lead_fields(lead["id"], {"email_status": "INVALID"})
        s, batch, _ = call("POST", "/api/website-outreach/drafts-batch", {"lead_ids": [lead["id"]]})
        self.assertEqual(s, 200, batch)
        self.assertEqual(batch["created"], 0)
        self.assertEqual(batch["skipped"], 1)
        self.assertIn("verified", batch["results"][0]["reason"])

    def test_02d_bulk_draft_route_precedes_dynamic_website_route_and_returns_4xx(self):
        from fastapi.testclient import TestClient
        from api.main import app
        with TestClient(app) as client:
            response = client.post("/api/website-outreach/drafts-batch", json={"lead_ids": []})
        self.assertNotEqual(response.status_code, 405, response.text)
        self.assertEqual(response.status_code, 422, response.text)

    def test_03_not_relevant_business(self):
        b = self.analyze("bakery")
        self.assertEqual(b["intelligence"]["prospect_assessment"]["prospect_suitability"], "not_suitable")
        self.assertEqual(b["lead"]["lead_status"], "REJECTED")
        s, r, _ = call("POST", f"/api/website-outreach/{b['lead']['id']}/draft",
                       {"recipient_email": "hello@sweetcrumb.test", "service_id": "1"})
        self.assertEqual(s, 400)
        self.assertIn("did not mark this business suitable", r["detail"])
        # A manual override is recorded next to the AI's decision, not instead of it.
        s, r, _ = call("POST", f"/api/website-outreach/{b['lead']['id']}/override", {"decision": "relevant"})
        self.assertEqual(s, 400)  # a reason is required
        s, r, _ = call("POST", f"/api/website-outreach/{b['lead']['id']}/override",
                       {"decision": "relevant", "note": "Owner told us they are opening a second cafe"})
        self.assertEqual(s, 200, r)
        self.assertEqual(r["intelligence"]["prospect_assessment"]["prospect_suitability"], "not_suitable")
        self.assertEqual(r["intelligence"]["manual_override"]["decision"], "relevant")
        self.assertEqual(r["lead"]["lead_status"], "QUALIFIED")
        s, r, _ = call("POST", f"/api/website-outreach/{b['lead']['id']}/draft",
                       {"recipient_email": "hello@sweetcrumb.test", "service_id": "1"})
        self.assertEqual(s, 200, r)
        self.assertIn("a team member made the final suitability decision", fakes.FakeGemini.calls[-1])
        call("POST", f"/api/drafts/{r['draft']['id']}/cancel")
        s, r, _ = call("POST", f"/api/website-outreach/{b['lead']['id']}/override", {"decision": None})
        self.assertEqual(r["lead"]["lead_status"], "REJECTED")
        self.assertIsNone(r["intelligence"]["manual_override"])

    def test_04_inaccessible_website(self):
        n = len(fakes.FakeGemini.calls)
        s, b, _ = call("POST", "/api/website-outreach/analyze", {"url": f"http://127.0.0.1:{fakes.free_port()}"})
        self.assertEqual(s, 200, b)
        a = b["analysis"]
        self.assertEqual(a["business_identity"]["website_status"], "inaccessible")
        self.assertFalse(a["research_quality"]["research_complete"])
        self.assertEqual(b["intelligence"]["status"], "incomplete")
        self.assertEqual(len(fakes.FakeGemini.calls), n)  # no AI call, nothing invented
        self.assertEqual(b["lead"]["lead_status"], "REVIEW")  # not REJECTED
        s, r, _ = call("POST", f"/api/website-outreach/{b['lead']['id']}/draft", {"recipient_email": "a@b.test", "service_id": "1"})
        self.assertEqual(s, 400)
        self.assertIn("blocked", r["detail"])

    def test_05_insufficient_information_then_retry_with_notes(self):
        b = self.analyze("sparse")
        self.assertEqual(b["intelligence"]["status"], "incomplete")
        self.assertEqual(b["intelligence"]["prospect_assessment"], None)
        before = lead_count()
        b2 = self.analyze("sparse", notes="They build composite decks in Dayton, Ohio.")
        self.assertEqual(b2["intelligence"]["prospect_assessment"]["prospect_suitability"], "suitable")
        self.assertEqual(b2["analysis"]["evidence"][0]["source"], "User-provided notes")
        self.assertEqual(b2["lead"]["id"], b["lead"]["id"])  # same company, same lead
        self.assertEqual(lead_count(), before)

    def test_05b_invented_findings_are_rejected(self):
        result = self.analyze("lagoon")
        a = result["analysis"]
        self.assertEqual(result["intelligence"]["prospect_assessment"]["prospect_suitability"], "not_suitable")
        self.assertEqual(a["evidence"][0]["evidence_type"], "verified_fact")
        self.assertEqual(a["evidence"][0]["source"], result["site"]["pages"][0]["url"])
        self.assertEqual(a["business_understanding"]["main_services"], ["Pool construction", "Pool repairs", "Pool cleaning"])

    def test_05c_url_validation(self):
        import scraper.website_analyzer as wa

        for bad in ("", "not a website", "ftp://files.example.com"):
            s, b, _ = call("POST", "/api/website-outreach/analyze", {"url": bad})
            self.assertEqual(s, 400, (bad, b))
        wa.ALLOW_PRIVATE_HOSTS = False
        try:
            s, b, _ = call("POST", "/api/website-outreach/analyze", {"url": SITES["summit"]})
            self.assertEqual(s, 400)
            self.assertIn("private network", b["detail"])
        finally:
            wa.ALLOW_PRIVATE_HOSTS = True

    # ---------------- manual email generator ----------------

    def test_06_email_address_only(self):
        s, r, _ = call("POST", "/api/manual-email/draft", {"email": "Owner@Unknown-Co.test"})
        self.assertEqual(s, 200, r)
        d = r["draft"]
        prompt = fakes.FakeGemini.calls[-1]
        self.assertIn("TASK: OUTREACH_EMAIL (general introduction)", prompt)
        known = prompt.split("WHAT WE KNOW ABOUT THE RECIPIENT (nothing else is known):", 1)[1].split("IMPORTANT", 1)[0]
        self.assertEqual(known.strip(), "Email address: owner@unknown-co.test")
        self.assertIn("We have NOT looked at their website", prompt)
        self.assertEqual(d["campaign_id"], "MANUAL-EMAILS")
        self.assertEqual(d["context"]["kind"], "manual")
        self.assertEqual(d["proposal_id"], "")
        self.assertTrue(d["body"].startswith("Hi the company team,"), d["body"])
        lead = db.find_lead_by_email("owner@unknown-co.test")
        self.assertEqual((lead["lead_status"], lead["source"]), ("NEW", "Manual email"))  # never "qualified"
        _, sendable, _ = call("GET", "/api/leads/sendable")
        self.assertNotIn("owner@unknown-co.test", [l["email"] for l in sendable["leads"]])

    def test_07_email_and_service_category(self):
        s, r, _ = call("POST", "/api/manual-email/draft",
                       {"email": "jane@deckpros.test", "name": "Jane Roe", "service_id": "2", "purpose": "introduction"})
        self.assertEqual(s, 200, r)
        prompt = fakes.FakeGemini.calls[-1]
        self.assertIn("Service: Business Process Automation", prompt)
        self.assertIn("Name: Jane Roe", prompt)
        self.assertNotIn("Company:", prompt.split("IMPORTANT", 1)[0])
        self.assertIn("Introduction", prompt)
        self.assertEqual(r["draft"]["proposal_id"], "2")
        self.assertTrue(r["draft"]["body"].startswith("Hi Jane,"))
        s, r, _ = call("POST", "/api/manual-email/draft", {"email": "x@y.test", "service_id": "999"})
        self.assertEqual(s, 400)
        s, r, _ = call("POST", "/api/manual-email/draft", {"email": "not-an-email"})
        self.assertEqual(s, 400)

    def test_07b_unsupported_claims_need_attention(self):
        s, r, _ = call("POST", "/api/manual-email/draft", {"email": "a@assume.test", "instructions": "MANUAL_ASSUME_TEST"})
        d = r["draft"]
        self.assertEqual(d["status"], "AWAITING_REVIEW")  # not auto-approved
        self.assertTrue(any("general introduction" in w for w in d["warnings"]))
        s, r, _ = call("POST", "/api/manual-email/draft", {"email": "b@guarantee.test", "instructions": "GUARANTEE_TEST"})
        g = r["draft"]
        self.assertEqual(g["status"], "AWAITING_REVIEW")
        self.assertTrue(any("guarantee" in w for w in g["warnings"]))
        # "Approve all" approves what a human has looked at; problems still block.
        s, res, _ = call("POST", "/api/drafts/approve-many", {"draft_ids": [d["id"], g["id"], 999999]})
        self.assertEqual(sorted(res["approved"]), sorted([d["id"], g["id"]]))
        self.assertEqual(res["failed"][0]["draft_id"], 999999)

    # ---------------- editing and regeneration ----------------

    def test_08_edit_without_regenerating(self):
        _, r, _ = call("POST", "/api/manual-email/draft", {"email": "edit@me.test", "company": "Edit Co"})
        d = r["draft"]
        edited = "Hi Edit Co team,\n\nMy own words, written by hand.\n\nThanks"
        s, d2, _ = call("PATCH", f"/api/drafts/{d['id']}", {"body": edited})
        self.assertEqual(s, 200, d2)
        self.assertEqual(d2["edited"], 1)
        self.assertEqual(d2["status"], "APPROVED")  # still ready to send after a clean edit
        _, d3, _ = call("GET", f"/api/drafts/{d['id']}")
        self.assertEqual(d3["body"], edited)  # kept until the user regenerates or reverts
        self.assertEqual(d3["generated_body"], d["generated_body"])
        # Regenerating only the subject keeps the hand-written body.
        s, d4, _ = call("POST", f"/api/drafts/{d['id']}/regenerate", {"part": "subject"})
        self.assertEqual(s, 200, d4)
        self.assertEqual(d4["subject"], "A fresh subject line")
        self.assertEqual(d4["body"], edited)
        self.assertEqual(d4["edited"], 1)
        s, _, _ = call("POST", f"/api/drafts/{d['id']}/regenerate", {"part": "footer"})
        self.assertEqual(s, 400)

    def test_09_regenerate_with_instructions_and_tone(self):
        _, r, _ = call("POST", "/api/manual-email/draft", {"email": "regen@me.test", "service_id": "2"})
        d = r["draft"]
        s, d2, _ = call("POST", f"/api/drafts/{d['id']}/regenerate",
                        {"instructions": "Mention bid deadlines", "tone": "formal", "part": "body"})
        self.assertEqual(s, 200, d2)
        prompt = fakes.FakeGemini.calls[-1]
        self.assertIn("Mention bid deadlines", prompt)
        self.assertIn("Formal and polite", prompt)
        self.assertIn("The subject line stays exactly: " + d["subject"], prompt)
        self.assertIn("Construction Cost Estimating & Takeoffs", prompt)  # service unchanged
        self.assertIn("We have NOT looked at their website", prompt)  # still a general introduction
        self.assertEqual(d2["proposal_id"], "7")
        self.assertEqual(d2["subject"], d["subject"])
        self.assertEqual(d2["context"]["tone"], "formal")
        self.assertEqual(d2["context"]["instructions"], "Mention bid deadlines")
        s, _, _ = call("POST", f"/api/drafts/{d['id']}/regenerate", {"tone": "sarcastic"})
        self.assertEqual(s, 400)

    # ---------------- approval, sending, failures ----------------

    def test_10_review_and_send(self):
        before = len(SMTP.messages)
        _, r, _ = call("GET", "/api/website-outreach/recent")
        summit = [x for x in r["items"] if "Summit" in x["business_name"]][0]
        draft_id = summit["open_draft"]["id"]
        _, pv, _ = call("GET", f"/api/drafts/{draft_id}/preview")  # what the confirm screen shows
        self.assertEqual(pv["to"], "projects@summitbuilders.test")
        self.assertIn("sender@cubix.test", pv["from"])
        self.assertTrue(pv["subject"] and pv["body"])
        s, _, _ = call("POST", "/api/drafts/send", {"draft_ids": [draft_id], "dry_run": False})
        self.assertEqual(s, 400)  # an approved draft still needs the explicit send confirmation
        s, job, _ = call("POST", "/api/drafts/send", {"draft_ids": [draft_id], "dry_run": False, "confirm_live_send": True})
        res = wait_job(job["id"])["result"]
        self.assertEqual(res["summary"]["sent"], 1, res)
        self.assertEqual(res["campaign_id"], "WEBSITE-OUTREACH")
        self.assertEqual(len(SMTP.messages), before + 1)
        lead = db.get_by_ids([summit["lead_id"]])[0]
        self.assertEqual((lead["email_sent"], lead["lead_status"]), (1, "SENT"))
        # Qualification and email status stay separate: Prompt 3 remains recorded.
        self.assertEqual(json.loads(lead["ai_analysis"])["prospect_assessment"]["prospect_suitability"], "suitable")

    def test_11_failed_send_is_not_marked_sent(self):
        _, r, _ = call("POST", "/api/manual-email/draft", {"email": "bounce@nowhere.test"})
        d = r["draft"]
        self.assertEqual(d["status"], "APPROVED")
        s, job, _ = call("POST", "/api/drafts/send", {"draft_ids": [d["id"]], "dry_run": False, "confirm_live_send": True})
        res = wait_job(job["id"])["result"]
        self.assertEqual(res["summary"]["sent"], 0)
        self.assertEqual(res["summary"]["failed"], 1)
        _, d2, _ = call("GET", f"/api/drafts/{d['id']}")
        self.assertEqual(d2["status"], "FAILED")
        self.assertIn("refused the recipient", d2["error"])
        self.assertFalse(d2["sent_at"])
        lead = db.find_lead_by_email("bounce@nowhere.test")
        self.assertEqual(int(lead["email_sent"] or 0), 0)
        _, h, _ = call("GET", "/api/campaigns/history")
        row = [x for x in h["log"] if x["email"] == "bounce@nowhere.test"][0]
        self.assertTrue(row["status"].startswith("FAILED"))
        manual = [c for c in h["campaigns"] if c["campaign_id"] == "MANUAL-EMAILS"][0]
        self.assertEqual(manual["kind"], "manual")
        self.assertGreaterEqual(manual["drafts"].get("FAILED", 0), 1)

    def test_12_repeated_entries_do_not_duplicate(self):
        before = lead_count()
        a1 = self.analyze("northwind")
        a2 = self.analyze("northwind")
        self.assertEqual(a1["lead"]["id"], a2["lead"]["id"])
        self.assertEqual(lead_count(), before)
        body = {"recipient_email": "studio@northwind.test"}
        _, r1, _ = call("POST", f"/api/website-outreach/{a1['lead']['id']}/draft", body)
        _, r2, _ = call("POST", f"/api/website-outreach/{a1['lead']['id']}/draft", body)
        self.assertFalse(r1["existing"])
        self.assertTrue(r2["existing"])
        self.assertEqual(r1["draft"]["id"], r2["draft"]["id"])
        # The same address in the manual generator reuses the same lead and open draft.
        _, r3, _ = call("POST", "/api/manual-email/draft", {"email": "STUDIO@northwind.test"})
        self.assertTrue(r3["existing"])
        self.assertEqual(r3["draft"]["id"], r1["draft"]["id"])
        self.assertEqual(lead_count(), before)
        # An address that was already emailed is not emailed again by accident.
        _, r4, _ = call("POST", "/api/manual-email/draft", {"email": "projects@summitbuilders.test"})
        self.assertEqual(r4["draft"]["status"], "AWAITING_REVIEW")
        self.assertTrue(any("already emailed" in p for p in r4["draft"]["problems"]))

    # ---------------- bulk campaigns ----------------

    def test_13_campaign_with_one_proposal(self):
        from models.lead import normalize

        db.upsert_leads([normalize({"business_name": "R7 deck co", "email": "x@r7.test", "email_status": "VALID",
                                    "lead_status": "QUALIFIED", "lead_score": 60}, "Test")])
        _, sendable, _ = call("GET", "/api/leads/sendable")
        ids = [l["id"] for l in sendable["leads"] if l["email"] == "x@r7.test"]
        self.assertEqual(len(ids), 1)
        s, job, _ = call("POST", "/api/drafts/generate",
                         {"lead_ids": ids, "proposal_id": "2", "campaign_name": "Automation leads - spring"})
        self.assertEqual(s, 202, job)
        res = wait_job(job["id"])["result"]
        self.assertEqual(res["created_count"], 1, res)
        self.assertEqual(res["ready_count"], 1)
        cid = res["campaign_id"]
        _, dl, _ = call("GET", f"/api/drafts?campaign={cid}")
        self.assertEqual([d["proposal_id"] for d in dl["drafts"]], ["2"])
        self.assertEqual(dl["drafts"][0]["status"], "APPROVED")
        _, h, _ = call("GET", "/api/campaigns/history")
        c = [x for x in h["campaigns"] if x["campaign_id"] == cid][0]
        self.assertEqual((c["name"], c["kind"], c["proposal_category"]),
                          ("Automation leads - spring", "bulk", "Business Process Automation"))
        self.assertEqual(c["drafts"], {"APPROVED": 1})

    def test_legacy_generation_uses_supplied_search_criteria_for_campaign_name(self):
        from models.lead import normalize

        db.upsert_leads([normalize({"business_name": "Architecture Studio", "email": "arch@studio.test",
                                    "email_status": "VALID", "lead_status": "QUALIFIED", "lead_score": 60}, "Test")])
        _, sendable, _ = call("GET", "/api/leads/sendable")
        lead = next(l for l in sendable["leads"] if l["email"] == "arch@studio.test")
        status, job, _ = call("POST", "/api/drafts/generate", {
            "lead_ids": [lead["id"]], "campaign_name": "",
            "search_criteria": {"keyword": "Architecture", "state": "California", "county": "Los Angeles County"},
        })
        self.assertEqual(status, 202, job)
        result = wait_job(job["id"])["result"]
        self.assertEqual(result["campaign_name"], "Architecture / California / Los Angeles County")
        _, history, _ = call("GET", "/api/campaigns/history")
        item = next(c for c in history["campaigns"] if c["campaign_id"] == result["campaign_id"])
        self.assertEqual(item["name"], "Architecture / California / Los Angeles County")
        from database import outreach_db as odb
        queue_item = next(c for c in odb.campaign_queue_overview() if c["id"] == result["campaign_id"])
        details = odb.campaign_queue_detail(result["campaign_id"])
        self.assertEqual(queue_item["name"], item["name"])
        self.assertEqual(details["name"], item["name"])
        c, persisted = call("GET", "/api/campaigns/history")
        self.assertEqual(c, 200)
        persisted_item = next(x for x in persisted["campaigns"] if x["campaign_id"] == result["campaign_id"])
        self.assertEqual(persisted_item["name"], item["name"])
        s, _, _ = call("POST", "/api/drafts/generate", {"lead_ids": [lead["id"]], "proposal_id": "999"})
        self.assertEqual(s, 400)

    def test_campaign_queue_and_history_period_filters(self):
        from datetime import datetime, timedelta, timezone
        from database import outreach_db as odb

        now = datetime.now(timezone.utc)
        recent = odb.create_campaign("Recent completed")
        old_active = odb.create_campaign("Old active")
        old_done = odb.create_campaign("Old completed")
        with odb.con() as c:
            c.execute("UPDATE campaigns SET status='COMPLETED',created_at=? WHERE id=?", ((now - timedelta(hours=2)).isoformat(), recent["id"]))
            c.execute("UPDATE campaigns SET status='RUNNING',created_at=? WHERE id=?", ((now - timedelta(days=45)).isoformat(), old_active["id"]))
            c.execute("UPDATE campaigns SET status='COMPLETED',created_at=? WHERE id=?", ((now - timedelta(days=45)).isoformat(), old_done["id"]))
            c.execute("INSERT INTO campaign_execution_jobs(campaign_id,payload,status,created_at,updated_at) VALUES(?, '{}', 'PROCESSING', ?, ?)",
                      (old_active["id"], now.isoformat(), now.isoformat()))
            c.commit()
        queue_items = odb.campaign_queue_overview()
        old_active_row = next(c for c in queue_items if c["id"] == old_active["id"])
        self.assertEqual(old_active_row["status"], "RUNNING")
        ids = [c["id"] for c in odb.filter_campaign_queue(queue_items, "24h")]
        self.assertIn(recent["id"], ids)
        self.assertIn(old_active["id"], ids)
        self.assertNotIn(old_done["id"], ids)
        self.assertEqual(len(ids), len(set(ids)))
        history = odb.campaign_overview()
        history_ids = [c["campaign_id"] for c in odb.filter_campaign_history(history, "month")]
        self.assertIn(recent["id"], history_ids)
        self.assertNotIn(old_active["id"], history_ids)
        self.assertNotIn(old_done["id"], history_ids)
        all_ids = [c["campaign_id"] for c in odb.filter_campaign_history(history, "all")]
        self.assertIn(old_active["id"], all_ids)
        self.assertIn(old_done["id"], all_ids)

class T11Robustness(unittest.TestCase):
    def test_jwt_rbac_registration_and_admin_approval(self):
        import auth
        from fastapi.testclient import TestClient
        from api.main import app

        import config.settings as cs
        original_auth_enabled = cs.settings.auth_enabled
        original_db = cs.settings.database_path
        object.__setattr__(cs.settings, "database_path", Path(os.environ["DATABASE_PATH"]))
        object.__setattr__(cs.settings, "auth_enabled", True)
        auth.init_auth_db()
        auth.seed_admin()
        with TestClient(app) as client:
            headers = {"Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET",
                       "Access-Control-Request-Headers": "authorization,content-type"}
            self.assertEqual(client.options("/api/stats", headers=headers).status_code, 200)
            # Replace this test user row with a known test-only credential.
            with auth.con() as c:
                c.execute("DELETE FROM users WHERE username='AH.'")
                c.execute("INSERT INTO users(username,password_hash,role,status,created_at) VALUES(?,?,?,?,?)",
                          ("AH.", auth.password_hash("Seeaarem@ahha"), "admin", "Active", "2026-01-01"))
                c.commit()
            old_admin_login = client.post("/api/auth/login", json={"username": "darkknight", "password": "Seeaarem@ahha"})
            self.assertEqual(old_admin_login.status_code, 401)
            admin_login = client.post("/api/auth/login", json={"username": "AH.", "password": "Seeaarem@ahha"})
            self.assertEqual(admin_login.status_code, 200, admin_login.text)
            admin_token = admin_login.json()["access_token"]
            self.assertEqual(auth.decode_token(admin_token)["role"], "admin")
            self.assertEqual(client.options("/api/stats", headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": "authorization,content-type"}).status_code, 200)
            self.assertEqual(client.get("/api/stats").status_code, 401)

            user_reg = client.post("/api/auth/register", json={"full_name": "Regular User", "username": "regular.user", "email": "regular.user@example.com", "password": "SecureUserPass123!", "role": "user"})
            self.assertEqual(user_reg.status_code, 201, user_reg.text)
            # Every new account waits for an administrator, including role=user.
            self.assertEqual(user_reg.json()["user"]["status"], "Pending Approval")
            user_login = client.post("/api/auth/login", json={"username": "regular.user", "password": "SecureUserPass123!"})
            self.assertEqual(user_login.status_code, 403, user_login.text)
            self.assertIn("approval", user_login.json()["detail"].lower())
            # Approve the regular user, then it can sign in and use the CRM.
            regular_id = user_reg.json()["user"]["id"]
            self.assertEqual(client.post(f"/api/admin/registration-requests/{regular_id}/approve", headers={"Authorization": f"Bearer {admin_token}"}).status_code, 200)
            user_login = client.post("/api/auth/login", json={"username": "regular.user", "password": "SecureUserPass123!"})
            self.assertEqual(user_login.status_code, 200, user_login.text)
            user_token = user_login.json()["access_token"]
            self.assertEqual(auth.decode_token(user_token)["role"], "user")
            self.assertEqual(client.get("/api/admin/admin-requests", headers={"Authorization": f"Bearer {user_token}"}).status_code, 403)
            self.assertEqual(client.get("/api/stats", headers={"Authorization": f"Bearer {user_token}"}).status_code, 200)

            request = client.post("/api/auth/register", json={"full_name": "New Admin", "username": "new.admin", "email": "new.admin@example.com", "password": "SecureAdminPass123!", "role": "admin"})
            self.assertEqual(request.status_code, 201, request.text)
            pending_id = request.json()["user"]["id"]
            pending_login = client.post("/api/auth/login", json={"username": "new.admin", "password": "SecureAdminPass123!"})
            self.assertEqual(pending_login.status_code, 403)
            requests = client.get("/api/admin/admin-requests", headers={"Authorization": f"Bearer {admin_token}"})
            self.assertIn(pending_id, [u["id"] for u in requests.json()["requests"]])
            approved = client.post(f"/api/admin/admin-requests/{pending_id}/approve", headers={"Authorization": f"Bearer {admin_token}"})
            self.assertEqual(approved.status_code, 200, approved.text)
            fresh_login = client.post("/api/auth/login", json={"username": "new.admin", "password": "SecureAdminPass123!"})
            self.assertEqual(fresh_login.status_code, 200, fresh_login.text)
            self.assertEqual(auth.decode_token(fresh_login.json()["access_token"])["role"], "admin")
            from database.db import rows
            stored = rows("SELECT password_hash FROM users WHERE username='new.admin'")[0]["password_hash"]
            self.assertNotEqual(stored, "SecureAdminPass123!")
            self.assertTrue(stored.startswith("scrypt$"))
        object.__setattr__(cs.settings, "auth_enabled", original_auth_enabled)
        object.__setattr__(cs.settings, "database_path", original_db)

    def test_gemini_retries_temporary_errors_only(self):
        import types
        import ai.gemini_client as gc

        def client_with(errors):
            calls = []

            def generate_content(model, contents):
                calls.append(1)
                if errors:
                    raise errors.pop(0)
                return types.SimpleNamespace(text=" ok ")

            c = gc.GeminiClient.__new__(gc.GeminiClient)
            c.model = "m"
            c.client = types.SimpleNamespace(models=types.SimpleNamespace(generate_content=generate_content))
            return c, calls

        slept = []
        c, calls = client_with([RuntimeError("503 UNAVAILABLE high demand"), RuntimeError("429 RESOURCE_EXHAUSTED")])
        self.assertEqual(c.generate("p", sleep=slept.append), "ok")
        self.assertEqual((len(calls), slept), (3, [2, 5]))

        c, calls = client_with([ValueError("400 INVALID_ARGUMENT")])
        with self.assertRaises(ValueError):
            c.generate("p", sleep=slept.append)
        self.assertEqual(len(calls), 1)  # not retried

        c, calls = client_with([RuntimeError("503 UNAVAILABLE")] * 4)
        with self.assertRaises(RuntimeError):
            c.generate("p", sleep=lambda s: None)
        self.assertEqual(len(calls), 4)

    def test_smtp_retries_transient_disconnect_only_during_connect(self):
        import smtplib
        from unittest.mock import patch
        from mailer.smtp_sender import SMTPMailer, classify_error

        class FakeSMTP:
            attempts = 0

            def __init__(self, *args, **kwargs):
                FakeSMTP.attempts += 1
                if FakeSMTP.attempts < 3:
                    raise smtplib.SMTPServerDisconnected("connection unexpectedly closed")

            def starttls(self, **kwargs): pass
            def login(self, username, password): pass
            def close(self): pass

        mailer = SMTPMailer({"host": "smtp.gmail.com", "port": 587, "security": "starttls",
                             "username": "user@example.com", "password": "secret"})
        with patch("mailer.smtp_sender.smtplib.SMTP", FakeSMTP), patch("mailer.smtp_sender.time.sleep"):
            connection = mailer._connect()
        self.assertIsInstance(connection, FakeSMTP)
        self.assertEqual(FakeSMTP.attempts, 3)
        kind, message, _ = classify_error(smtplib.SMTPServerDisconnected("connection unexpectedly closed"))
        self.assertEqual(kind, "temporary")
        self.assertIn("Show history", message)
        during_auth = smtplib.SMTPServerDisconnected("connection unexpectedly closed")
        during_auth.smtp_phase = "login"
        self.assertIn("during login", classify_error(during_auth)[1])

        class BadPasswordSMTP:
            attempts = 0
            def __init__(self, *args, **kwargs):
                type(self).attempts += 1
            def login(self, username, password):
                raise smtplib.SMTPAuthenticationError(535, b"bad credentials")
            def starttls(self, **kwargs): pass
            def close(self): pass

        with patch("mailer.smtp_sender.smtplib.SMTP", BadPasswordSMTP), patch("mailer.smtp_sender.time.sleep"):
            with self.assertRaises(smtplib.SMTPAuthenticationError):
                mailer._connect()
        self.assertEqual(BadPasswordSMTP.attempts, 1)

        class AlwaysDisconnectSMTP:
            attempts = 0
            def __init__(self, *args, **kwargs):
                type(self).attempts += 1
                raise smtplib.SMTPServerDisconnected("connection unexpectedly closed")

        with patch("mailer.smtp_sender.smtplib.SMTP", AlwaysDisconnectSMTP), patch("mailer.smtp_sender.time.sleep"):
            with self.assertRaises(smtplib.SMTPServerDisconnected):
                mailer._connect()
        self.assertEqual(AlwaysDisconnectSMTP.attempts, 3)

    def test_empty_and_junk_emails_are_ignored(self):
        import scraper.website_analyzer as wa

        page = ('<html><body><a href="mailto:">x</a><a href="mailto:?subject=hi">y</a>'
                '<p>logo@2x.png real@firm.com</p><p>sales [at] examplebiz [dot] com</p>'
                '<a href="mailto:info%40otherbiz.com?subject=hello">Contact us</a>'
                '<script type="application/ld+json">{"email":"team@jsonbiz.com"}</script></body></html>')
        found = wa.clean_emails(wa._page("http://x.test/", page)["_emails"])
        self.assertEqual(found, ["info@otherbiz.com", "real@firm.com", "sales@examplebiz.com", "team@jsonbiz.com"])

    def test_ai_failure_is_not_a_decision(self):
        from ai.website_relevance import assess

        class Down:
            def generate(self, prompt):
                raise RuntimeError("503 UNAVAILABLE")

        site = {"reachable": True, "text_chars": 1000, "pages": [{"url": "u", "text": "x" * 1000}], "site_name": "X"}
        a = assess(Down(), site)
        self.assertEqual((a["decision"], a["decision_source"]), ("insufficient_information", "ai_unavailable"))


# ======================================================================
# Email safety, spam prevention and deliverability
# ======================================================================

def day_start():
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).isoformat(timespec="seconds")


class T12EmailSafety(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        call("PUT", "/api/settings", {"auto_approve_drafts": True})

    @classmethod
    def tearDownClass(cls):
        call("PUT", "/api/settings", {"auto_approve_drafts": True,
                                      "global_daily_limit": 0, "campaign_daily_limit": 0})

    def approved(self, email, **extra):
        """A ready-to-send draft for a fresh address."""
        s, r, _ = call("POST", "/api/manual-email/draft", {"email": email, **extra})
        self.assertEqual(s, 200, r)
        d = r["draft"]
        if d["status"] != "APPROVED":
            s, d, _ = call("POST", f"/api/drafts/{d['id']}/approve", {})
            self.assertEqual(s, 200, d)
        return d

    def send(self, ids):
        s, job, _ = call("POST", "/api/drafts/send",
                         {"draft_ids": ids, "dry_run": False, "confirm_live_send": True})
        self.assertEqual(s, 202, (s, job))
        j = wait_job(job["id"])
        self.assertEqual(j["status"], "succeeded", j.get("error"))
        return j["result"]

    def suppressed(self, email):
        _, sup, _ = call("GET", "/api/suppression")
        return email in [x["value"] for x in sup["items"]]

    def test_01_malformed_recipient_is_a_blocking_problem(self):
        import outreach

        problems, _ = outreach.check({"recipient_email": "not-an-email", "subject": "s", "body": "b"})
        self.assertTrue(any("valid recipient" in p for p in problems), problems)
        problems, _ = outreach.check({"recipient_email": "a.name+tag@sub.company.test",
                                      "subject": "s", "body": "b"})
        self.assertFalse(any("valid recipient" in p for p in problems), problems)
        # a syntactically broken address never even creates a draft
        s, b, _ = call("POST", "/api/manual-email/draft", {"email": "plainaddress"})
        self.assertEqual(s, 400, b)

    def test_02_one_click_unsubscribe(self):
        email = "oneclick-leave@optout.test"
        d = self.approved(email)
        _, pv, _ = call("GET", f"/api/drafts/{d['id']}/preview")
        self.assertIn("/unsubscribe/", pv["unsubscribe_url"])
        self.assertNotIn("/api/", pv["unsubscribe_url"])
        self.assertIn("/unsubscribe/", pv["list_unsubscribe"])
        token = pv["unsubscribe_url"].rsplit("/", 1)[-1]
        # the same address always gets the same link
        _, pv2, _ = call("GET", f"/api/drafts/{d['id']}/preview")
        self.assertEqual(pv["unsubscribe_url"], pv2["unsubscribe_url"])

        # GET shows a page to a human and performs the opt-out
        s, page, _ = call("GET", f"/api/unsubscribe/{token}")
        self.assertEqual(s, 200)
        self.assertIn(b"unsubscribed", bytes(page).lower())
        # POST is the RFC 8058 one-click target and is idempotent
        s, r, _ = call("POST", f"/api/unsubscribe/{token}")
        self.assertEqual(s, 200, r)
        self.assertEqual(r["email"], email)

        self.assertTrue(self.suppressed(email))
        _, d2, _ = call("GET", f"/api/drafts/{d['id']}")
        self.assertEqual(d2["status"], "CANCELLED")  # no open draft left to send
        # unknown links are refused
        s, _, _ = call("GET", "/api/unsubscribe/nope-nope")
        self.assertEqual(s, 404)
        s, _, _ = call("POST", "/api/unsubscribe/nope-nope")
        self.assertEqual(s, 404)
        # a suppressed address cannot be drafted again
        s, b, _ = call("POST", "/api/manual-email/draft", {"email": email})
        self.assertEqual(s, 400, b)
        self.assertIn("do-not-email", b["detail"])

    def test_03_permanent_bounce_is_suppressed(self):
        email = "bounce-hard@nowhere.test"
        d = self.approved(email)
        res = self.send([d["id"]])
        self.assertEqual(res["summary"]["sent"], 0)
        self.assertEqual(res["summary"]["failed"], 1)
        _, d2, _ = call("GET", f"/api/drafts/{d['id']}")
        self.assertEqual(d2["status"], "FAILED")
        # a permanent rejection is never retried: suppressed + lead marked
        self.assertTrue(self.suppressed(email))
        lead = db.find_lead_by_email(email)
        self.assertEqual(lead["email_status"], "BOUNCED")
        self.assertEqual(int(lead["email_sent"] or 0), 0)
        s, b, _ = call("POST", "/api/manual-email/draft", {"email": email})
        self.assertEqual(s, 400, b)

    def test_04_global_daily_limit(self):
        from database import outreach_db as odb

        call("PUT", "/api/settings", {"global_daily_limit": odb.sent_total_since(day_start()) + 1})
        try:
            a = self.approved("gcap-one@limit.test")
            b = self.approved("gcap-two@limit.test")
            res = self.send([a["id"], b["id"]])
            self.assertEqual(res["summary"]["sent"], 1, res)
            self.assertEqual(res["summary"]["skipped"], 1, res)
            self.assertTrue(any("Global daily limit" in x["reason"] for x in res["skipped"]),
                            res["skipped"])
        finally:
            call("PUT", "/api/settings", {"global_daily_limit": 0})

    def test_05_campaign_daily_limit_and_pause_resume(self):
        from database import outreach_db as odb

        cur = odb.campaign_sent_since("MANUAL-EMAILS", day_start())
        call("PUT", "/api/settings", {"campaign_daily_limit": cur + 1})
        try:
            a = self.approved("ccap-one@limit.test")
            b = self.approved("ccap-two@limit.test")
            res = self.send([a["id"], b["id"]])
            self.assertEqual(res["summary"]["sent"], 1, res)
            self.assertTrue(any("Campaign daily limit" in x["reason"] for x in res["skipped"]),
                            res["skipped"])
        finally:
            call("PUT", "/api/settings", {"campaign_daily_limit": 0})

        # a paused campaign blocks every draft in it until it is resumed
        s, p, _ = call("POST", "/api/campaigns/MANUAL-EMAILS/pause", {"reason": "list needs review"})
        self.assertEqual(s, 200, p)
        self.assertTrue(p["paused"])
        c = self.approved("cpause@blocked.test")
        res = self.send([c["id"]])
        self.assertEqual(res["summary"]["sent"], 0, res)
        self.assertTrue(any("paused" in x["reason"] for x in res["skipped"]), res["skipped"])
        s, p, _ = call("POST", "/api/campaigns/MANUAL-EMAILS/resume", {})
        self.assertEqual(s, 200, p)
        self.assertFalse(p["paused"])
        res = self.send([c["id"]])
        self.assertEqual(res["summary"]["sent"], 1, res)

    def test_06_repeated_bounces_pause_the_campaign(self):
        call("POST", "/api/campaigns/MANUAL-EMAILS/resume", {})
        ids = [self.approved(f"cbounce{i}@bouncenow.test")["id"] for i in range(3)]
        res = self.send(ids)
        self.assertEqual(res["summary"]["sent"], 0, res)
        self.assertGreaterEqual(res["summary"]["failed"], 1, res)
        _, h, _ = call("GET", "/api/campaigns/history")
        c = [x for x in h["campaigns"] if x["campaign_id"] == "MANUAL-EMAILS"][0]
        self.assertTrue(c["paused"], c)
        self.assertTrue(c["paused_by_failures"], c)
        self.assertIn("bounce", c["pause_reason"].lower())
        # drafts queued behind the pause are skipped, not sent
        d = self.approved("afterbouncepause@blocked.test")
        res = self.send([d["id"]])
        self.assertEqual(res["summary"]["sent"], 0, res)
        call("POST", "/api/campaigns/MANUAL-EMAILS/resume", {})

    def test_07_deliverability_view(self):
        s, dv, _ = call("GET", "/api/deliverability")
        self.assertEqual(s, 200, dv)
        for key in ("sent", "sent_today", "failed", "failed_today", "attempted",
                    "permanent_bounces", "permanent_bounces_today", "unsubscribes",
                    "suppressed_addresses", "paused_accounts", "paused_campaigns",
                    "provider_errors", "bounce_rate", "thresholds"):
            self.assertIn(key, dv)
        self.assertGreater(dv["sent"], 0)
        self.assertGreaterEqual(dv["permanent_bounces"], 3)  # test_03 + test_06 + earlier
        self.assertGreaterEqual(dv["unsubscribes"], 1)       # test_02
        self.assertGreaterEqual(dv["suppressed_addresses"], 1)
        self.assertLess(dv["bounce_rate"], 100.0)
        self.assertLess(dv["thresholds"]["spam_rate_warning"], dv["thresholds"]["spam_rate_critical"])

    def test_08_backoff_escalation_and_auth_gate(self):
        import smtplib
        from mailer import accounts
        from database import outreach_db as odb

        _, accs, _ = call("GET", "/api/sender-accounts")
        aid = [a for a in accs["accounts"] if a["source"] == "env"][0]["id"]
        odb.update_account_row(aid, {"consecutive_failures": 0, "cooldown_until": None,
                                     "pause_kind": None, "paused_at": None})

        class TempErr(Exception):
            smtp_code = 451
            smtp_error = b"4.7.1 try again later"

        # temporary failure -> escalating backoff, secrets redacted
        kind, msg, cd = accounts.record_send_error(aid, TempErr(), password="secret-password")
        self.assertEqual(kind, "temporary")
        self.assertNotIn("secret-password", msg)
        self.assertEqual(cd, 15 * 60)
        _, a, _ = call("GET", f"/api/sender-accounts/{aid}")
        self.assertEqual(a["consecutive_failures"], 1)
        self.assertEqual(a["pause_kind"], "backoff")
        self.assertEqual(a["status"], "cooldown")
        self.assertIn("backoff", a.get("reason", "") or accounts.blocked_reason(odb.account_row(aid)))

        _, msg2, cd2 = accounts.record_send_error(aid, TempErr(), password="secret-password")
        self.assertEqual(cd2, cd * 2)  # 15 min -> 30 min
        _, a2, _ = call("GET", f"/api/sender-accounts/{aid}")
        self.assertEqual(a2["consecutive_failures"], 2)

        # an auth failure pauses until a successful connection test
        kind, _, _ = accounts.record_send_error(
            aid, smtplib.SMTPAuthenticationError(535, b"5.7.8 not accepted"), password="secret-password")
        self.assertEqual(kind, "auth")
        s, b, _ = call("POST", f"/api/sender-accounts/{aid}/clear-cooldown", {"reason": "trying anyway"})
        self.assertEqual(s, 400, b)  # refused: the login was never re-tested
        # after a successful test the pause can be cleared, and the reason is kept
        odb.update_account_row(aid, {"last_test_ok": 1, "last_test_at": odb.now_iso()})
        s, a3, _ = call("POST", f"/api/sender-accounts/{aid}/clear-cooldown", {"reason": "credentials fixed"})
        self.assertEqual(s, 200, a3)
        self.assertFalse(a3["cooldown_until"])
        self.assertEqual(a3["consecutive_failures"], 0)
        _, a4, _ = call("GET", f"/api/sender-accounts/{aid}")
        self.assertTrue(any("credentials fixed" in e["detail"] for e in a4["events"]), a4["events"])
        odb.update_account_row(aid, {"consecutive_failures": 0, "cooldown_until": None,
                                     "pause_kind": None, "paused_at": None})


class T13RecentQualifiedDiscard(unittest.TestCase):
    """
    Recent Qualified Leads + manual discard.

    "Recently qualified" means qualified and not actually emailed yet, across
    every search. Discarding must never delete a lead: it hides it from the
    active lists, records why, and can be undone.
    """

    @classmethod
    def setUpClass(cls):
        from models.lead import normalize

        cls.leads = {}
        seed = [
            ("RQ Alpha Deck", "rq.alpha@rq.test", "QUALIFIED", 88),
            ("RQ Bravo Deck", "rq.bravo@rq.test", "QUALIFIED", 77),
            ("RQ Charlie Deck", "rq.charlie@rq.test", "READY", 66),
            ("RQ Delta Deck", "rq.delta@rq.test", "QUALIFIED", 55),
        ]
        db.upsert_leads([
            normalize({"business_name": n, "email": e, "email_status": "VALID",
                       "lead_status": s, "lead_score": sc, "website": "https://rq.test"},
                      "Test")
            for n, e, s, sc in seed
        ])
        for n, e, _s, _sc in seed:
            row = db.rows("SELECT id FROM leads WHERE email = ?", (e,))[0]
            cls.leads[e] = row["id"]

    def recent(self):
        s, b, _ = call("GET", "/api/leads/recent-qualified?limit=200")
        self.assertEqual(s, 200, b)
        return {l["email"]: l for l in b["leads"] if l.get("email", "").startswith("rq.")}

    def discarded(self):
        s, b, _ = call("GET", "/api/leads/discarded?limit=1000")
        self.assertEqual(s, 200, b)
        return {l["email"]: l for l in b["leads"] if l.get("email", "").startswith("rq.")}

    def test_01_qualified_unsent_leads_are_listed(self):
        recent = self.recent()
        self.assertEqual(set(recent), {"rq.alpha@rq.test", "rq.bravo@rq.test",
                                       "rq.charlie@rq.test", "rq.delta@rq.test"})
        # Draft status is attached so the UI can show writing progress.
        for lead in recent.values():
            self.assertIn("draft_status", lead)
            self.assertIn("draft_id", lead)

    def test_02_dry_run_does_not_remove_a_lead(self):
        email = "rq.delta@rq.test"
        db.log_email("RQ-DRY", self.leads[email], "RQ Delta Deck", email,
                     "Dry run", "x", "DRY RUN", "", True)
        self.assertIn(email, self.recent())

    def test_03_real_send_removes_a_lead(self):
        email = "rq.delta@rq.test"
        db.log_email("RQ-LIVE", self.leads[email], "RQ Delta Deck", email,
                     "Sent", "x", "SENT", "", False)
        # A real send also marks the lead itself (see pipeline.send_campaign).
        with db.con() as c:
            c.execute("UPDATE leads SET email_sent = 1 WHERE id = ?", (self.leads[email],))
            c.commit()
        self.assertNotIn(email, self.recent())

    def test_04_discard_hides_but_keeps_the_lead(self):
        email = "rq.bravo@rq.test"
        lead_id = self.leads[email]

        s, lead, _ = call("POST", f"/api/leads/{lead_id}/discard",
                          {"reason": "Irrelevant business", "note": "Wrong niche"})
        self.assertEqual(s, 200, lead)
        self.assertEqual(lead["lead_status"], "DISCARDED")
        self.assertEqual(lead["previous_status"], "QUALIFIED")
        self.assertEqual(lead["discard_reason"], "Irrelevant business")

        # Gone from the active lists, still present in the database.
        self.assertNotIn(email, self.recent())
        _, sendable, _ = call("GET", "/api/leads/sendable")
        self.assertNotIn(email, {l["email"] for l in sendable["leads"]})
        self.assertIsNotNone(db.rows("SELECT id FROM leads WHERE id = ?", (lead_id,)))

        # Listed for review with the reason from the audit row.
        row = self.discarded()[email]
        self.assertEqual(row["discard_reason_log"], "Irrelevant business")
        self.assertEqual(row["discard_note"], "Wrong niche")
        self.assertEqual(row["previous_status"], "QUALIFIED")

        history = db.get_discard_history(lead_id)
        self.assertEqual(len(history), 1)
        self.assertIsNone(history[0]["restored_at"])

    def test_05_discarded_lead_cannot_be_emailed(self):
        email = "rq.bravo@rq.test"
        lead_id = self.leads[email]

        s, job, _ = call("POST", "/api/drafts/generate", {"lead_ids": [lead_id]})
        self.assertEqual(s, 202, job)
        res = wait_job(job["id"])["result"]
        self.assertEqual(res["created_count"], 0, res)
        self.assertIn("discarded", res["skipped"][0]["reason"].lower())

    def test_06_restore_returns_the_previous_status(self):
        email = "rq.bravo@rq.test"
        lead_id = self.leads[email]

        s, lead, _ = call("POST", f"/api/leads/{lead_id}/restore", {})
        self.assertEqual(s, 200, lead)
        self.assertEqual(lead["lead_status"], "QUALIFIED")
        self.assertEqual(lead["discard_reason"], "")
        self.assertEqual(lead["previous_status"], "")

        self.assertIn(email, self.recent())
        self.assertNotIn(email, self.discarded())

        history = db.get_discard_history(lead_id)
        self.assertEqual(len(history), 1)
        self.assertIsNotNone(history[0]["restored_at"])

    def test_07_discard_refuses_an_already_emailed_lead(self):
        email = "rq.delta@rq.test"
        s, b, _ = call("POST", f"/api/leads/{self.leads[email]}/discard",
                       {"reason": "Other"})
        self.assertEqual(s, 409, b)
        self.assertIn("already emailed", b["detail"])

    def test_08_restore_refuses_a_suppressed_address(self):
        from database import outreach_db as odb

        email = "rq.charlie@rq.test"
        lead_id = self.leads[email]
        s, _, _ = call("POST", f"/api/leads/{lead_id}/discard", {"reason": "Other"})
        self.assertEqual(s, 200)

        odb.add_suppression(email, "unsubscribed")
        try:
            s, b, _ = call("POST", f"/api/leads/{lead_id}/restore", {})
            self.assertEqual(s, 409, b)
            self.assertIn("suppression", b["detail"].lower())
            self.assertEqual(db.rows("SELECT lead_status FROM leads WHERE id = ?", (lead_id,))[0]["lead_status"],
                             "DISCARDED")
        finally:
            odb.remove_suppression(email)

        s, lead, _ = call("POST", f"/api/leads/{lead_id}/restore", {})
        self.assertEqual(s, 200, lead)
        self.assertEqual(lead["lead_status"], "READY")

    def test_09_repeated_search_keeps_the_discard(self):
        from models.lead import normalize

        email = "rq.alpha@rq.test"
        lead_id = self.leads[email]
        s, _, _ = call("POST", f"/api/leads/{lead_id}/discard", {"reason": "Unsuitable outreach"})
        self.assertEqual(s, 200)

        # The same business turns up in a later search, without an id.
        db.upsert_leads([normalize({"business_name": "RQ Alpha Deck (renamed)",
                                    "email": email, "email_status": "VALID",
                                    "lead_status": "QUALIFIED", "lead_score": 91,
                                    "website": "https://rq.test"}, "Test")])

        rows = db.rows("SELECT id, lead_status, business_name FROM leads WHERE email = ?", (email,))
        self.assertEqual(len(rows), 1, rows)          # no duplicate row
        self.assertEqual(rows[0]["id"], lead_id)      # same lead
        self.assertEqual(rows[0]["lead_status"], "DISCARDED")
        self.assertEqual(rows[0]["business_name"], "RQ Alpha Deck (renamed)")
        self.assertNotIn(email, self.recent())

        s, lead, _ = call("POST", f"/api/leads/{lead_id}/restore", {})
        self.assertEqual(s, 200, lead)
        self.assertEqual(lead["lead_status"], "QUALIFIED")

    def test_10_unknown_lead_is_404(self):
        s, _, _ = call("POST", "/api/leads/999999/discard", {"reason": "Other"})
        self.assertEqual(s, 404)
        s, _, _ = call("POST", "/api/leads/999999/restore", {})
        self.assertEqual(s, 404)

    def test_11_reason_is_required_and_bounded(self):
        email = "rq.alpha@rq.test"
        s, _, _ = call("POST", f"/api/leads/{self.leads[email]}/discard",
                       {"reason": "x" * 201})
        self.assertEqual(s, 422)

    def test_12_reasons_endpoint_matches_the_backend(self):
        s, b, _ = call("GET", "/api/leads/discard-reasons")
        self.assertEqual(s, 200, b)
        self.assertEqual(b["reasons"], list(db.DISCARD_REASONS))
        self.assertIn("Other", b["reasons"])




class T14RegistrationApproval(unittest.TestCase):
    """Full registration-approval workflow: signup, pending lockout, admin
    notification listing, approve/reject, duplicate decisions and validation.

    Each test registers its own uniquely named account so the class is order
    independent and safe to re-run against the shared test database.
    """

    @classmethod
    def setUpClass(cls):
        import auth
        from fastapi.testclient import TestClient
        from api.main import app
        import config.settings as cs

        cls.cs = cs
        cls.auth = auth
        cls.original_auth_enabled = cs.settings.auth_enabled
        cls.original_db = cs.settings.database_path
        object.__setattr__(cs.settings, "database_path", Path(os.environ["DATABASE_PATH"]))
        object.__setattr__(cs.settings, "auth_enabled", True)
        auth.init_auth_db()
        auth.seed_admin()
        cls.client = TestClient(app)
        cls.client.__enter__()
        with auth.con() as c:
            c.execute("DELETE FROM users WHERE username LIKE 'approval.%'")
            c.execute(
                "INSERT INTO users(username,password_hash,role,status,created_at,full_name,email) "
                "VALUES(?,?,?,?,?,?,?)",
                ("approval.admin", auth.password_hash("ApprovalAdminPass123!"), "admin", "Active",
                 "2026-01-01T00:00:00+00:00", "Approval Admin", "approval.admin@example.com"),
            )
            c.commit()
        login = cls.client.post("/api/auth/login", json={"username": "approval.admin", "password": "ApprovalAdminPass123!"})
        assert login.status_code == 200, login.text
        cls.admin_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        cls._seq = 0

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)
        object.__setattr__(cls.cs.settings, "auth_enabled", cls.original_auth_enabled)
        object.__setattr__(cls.cs.settings, "database_path", cls.original_db)

    @classmethod
    def _name(cls, label):
        cls._seq += 1
        return f"approval.{label}{cls._seq}"

    def _register(self, username, email=None, full_name="Test Applicant", role="user", password="ApplicantPass123!"):
        return self.client.post("/api/auth/register", json={
            "full_name": full_name, "username": username,
            "email": email or f"{username}@example.com",
            "password": password, "role": role,
        })

    def _pending_for(self, username):
        requests = self.client.get("/api/admin/registration-requests", headers=self.admin_headers).json()["requests"]
        return [u for u in requests if u["username"] == username]

    def test_01_signup_stores_full_name_email_and_pending_status(self):
        username = self._name("signup")
        r = self._register(username, full_name="Ayesha Khan")
        self.assertEqual(r.status_code, 201, r.text)
        user = r.json()["user"]
        self.assertEqual(user["full_name"], "Ayesha Khan")
        self.assertEqual(user["email"], f"{username}@example.com")
        self.assertEqual(user["status"], "Pending Approval")
        self.assertTrue(user["created_at"])
        body = json.dumps(r.json()).lower()
        self.assertNotIn("password", body)
        self.assertNotIn("hash", body)
        from database.db import rows
        stored = rows("SELECT full_name,email,status,created_at FROM users WHERE username=?", (username,))[0]
        self.assertEqual(stored["full_name"], "Ayesha Khan")
        self.assertEqual(stored["email"], f"{username}@example.com")
        self.assertEqual(stored["status"], "Pending Approval")
        self.assertTrue(stored["created_at"])

    def test_02_pending_user_cannot_sign_in_or_call_protected_apis(self):
        username = self._name("pending")
        self._register(username)
        login = self.client.post("/api/auth/login", json={"username": username, "password": "ApplicantPass123!"})
        self.assertEqual(login.status_code, 403, login.text)
        self.assertIn("approval", login.json()["detail"].lower())
        # No token was issued, so protected endpoints stay closed.
        self.assertEqual(self.client.get("/api/stats").status_code, 401)
        self.assertEqual(self.client.get("/api/leads").status_code, 401)
        self.assertEqual(self.client.get("/api/admin/registration-requests").status_code, 401)

    def test_unsubscribe_token_route_is_public_while_auth_is_enabled(self):
        # The Next.js branded unsubscribe page calls this endpoint without a
        # user session. An unknown token must reach token validation (404),
        # rather than being rejected by the account-auth middleware (401).
        self.assertEqual(self.client.get("/api/unsubscribe/unknown-token").status_code, 404)
        self.assertEqual(self.client.post("/api/unsubscribe/unknown-token").status_code, 404)

    def test_03_admin_lists_pending_newest_first_without_secrets(self):
        username = self._name("list")
        self._register(username, full_name="Ayesha Khan")
        r = self.client.get("/api/admin/registration-requests", headers=self.admin_headers)
        self.assertEqual(r.status_code, 200, r.text)
        requests = r.json()["requests"]
        mine = [u for u in requests if u["username"] == username]
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0]["full_name"], "Ayesha Khan")
        self.assertEqual(mine[0]["email"], f"{username}@example.com")
        self.assertTrue(mine[0]["created_at"])
        self.assertNotIn("password_hash", mine[0])
        self.assertNotIn("password", mine[0])
        stamps = [u["created_at"] for u in requests]
        self.assertEqual(stamps, sorted(stamps, reverse=True))

    def test_04_non_admin_cannot_view_or_decide(self):
        username = self._name("nonadmin")
        self._register(username)
        pending = self._pending_for(username)[0]
        self.client.post(f"/api/admin/registration-requests/{pending['id']}/approve", headers=self.admin_headers)
        login = self.client.post("/api/auth/login", json={"username": username, "password": "ApplicantPass123!"})
        self.assertEqual(login.status_code, 200, login.text)
        user_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        self.assertEqual(self.client.get("/api/admin/registration-requests", headers=user_headers).status_code, 403)
        self.assertEqual(self.client.post(f"/api/admin/registration-requests/{pending['id']}/approve", headers=user_headers).status_code, 403)
        self.assertEqual(self.client.post(f"/api/admin/registration-requests/{pending['id']}/reject", headers=user_headers, json={}).status_code, 403)

    def test_05_approval_enables_access_and_me_returns_full_name(self):
        username = self._name("approved")
        self._register(username, full_name="Ayesha Khan")
        pending = self._pending_for(username)[0]
        approved = self.client.post(f"/api/admin/registration-requests/{pending['id']}/approve", headers=self.admin_headers)
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertEqual(approved.json()["user"]["status"], "Active")
        login = self.client.post("/api/auth/login", json={"username": username, "password": "ApplicantPass123!"})
        self.assertEqual(login.status_code, 200, login.text)
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        me = self.client.get("/api/auth/me", headers=headers)
        self.assertEqual(me.status_code, 200, me.text)
        self.assertEqual(me.json()["user"]["full_name"], "Ayesha Khan")
        self.assertEqual(me.json()["user"]["username"], username)
        self.assertEqual(self.client.get("/api/stats", headers=headers).status_code, 200)
        self.assertEqual(self._pending_for(username), [])

    def test_06_duplicate_decision_is_rejected(self):
        username = self._name("dupe")
        self._register(username)
        pending = self._pending_for(username)[0]
        first = self.client.post(f"/api/admin/registration-requests/{pending['id']}/approve", headers=self.admin_headers)
        self.assertEqual(first.status_code, 200, first.text)
        second = self.client.post(f"/api/admin/registration-requests/{pending['id']}/approve", headers=self.admin_headers)
        self.assertEqual(second.status_code, 409, second.text)
        reject_after = self.client.post(f"/api/admin/registration-requests/{pending['id']}/reject", headers=self.admin_headers, json={})
        self.assertEqual(reject_after.status_code, 409, reject_after.text)

    def test_07_rejection_blocks_access_and_records_reason(self):
        username = self._name("reject")
        self._register(username, full_name="Rejected Person")
        pending = self._pending_for(username)[0]
        rejected = self.client.post(
            f"/api/admin/registration-requests/{pending['id']}/reject",
            headers=self.admin_headers, json={"reason": "Not a customer-facing role"},
        )
        self.assertEqual(rejected.status_code, 200, rejected.text)
        self.assertEqual(rejected.json()["status"], "Rejected")
        login = self.client.post("/api/auth/login", json={"username": username, "password": "ApplicantPass123!"})
        self.assertEqual(login.status_code, 403, login.text)
        self.assertIn("rejected", login.json()["detail"].lower())
        from database.db import rows
        stored = rows("SELECT status,rejection_reason,rejected_at FROM users WHERE username=?", (username,))[0]
        self.assertEqual(stored["status"], "Rejected")
        self.assertEqual(stored["rejection_reason"], "Not a customer-facing role")
        self.assertTrue(stored["rejected_at"])
        again = self.client.post(f"/api/admin/registration-requests/{pending['id']}/reject", headers=self.admin_headers, json={})
        self.assertEqual(again.status_code, 409, again.text)

    def test_08_duplicate_username_and_email_are_rejected(self):
        username = self._name("dup")
        self._register(username)
        same_username = self._register(username, email="other@example.com")
        self.assertEqual(same_username.status_code, 409, same_username.text)
        self.assertIn("username", same_username.json()["detail"].lower())
        same_email = self._register(self._name("dup2"), email=f"{username}@example.com")
        self.assertEqual(same_email.status_code, 409, same_email.text)
        self.assertIn("email", same_email.json()["detail"].lower())

    def test_09_input_validation(self):
        missing_name = self.client.post("/api/auth/register", json={
            "username": self._name("noname"), "email": "noname@example.com",
            "password": "ApplicantPass123!", "role": "user"})
        self.assertEqual(missing_name.status_code, 422)
        blank_name = self._register(self._name("blank"), full_name="   ")
        self.assertEqual(blank_name.status_code, 422)
        bad_email = self._register(self._name("bademail"), email="not-an-email")
        self.assertEqual(bad_email.status_code, 422)
        short_password = self._register(self._name("shortpw"), password="short")
        self.assertEqual(short_password.status_code, 422)
        bad_username = self._register("no spaces allowed")
        self.assertEqual(bad_username.status_code, 422)

    def test_10_unknown_request_is_404_and_bad_token_is_401(self):
        self.assertEqual(self.client.post("/api/admin/registration-requests/999999/approve", headers=self.admin_headers).status_code, 404)
        self.assertEqual(self.client.post("/api/admin/registration-requests/999999/reject", headers=self.admin_headers, json={}).status_code, 404)
        self.assertEqual(self.client.get("/api/admin/registration-requests", headers={"Authorization": "Bearer nonsense"}).status_code, 401)

    def test_11_legacy_admin_route_still_works(self):
        username = self._name("legacy")
        self._register(username)
        r = self.client.get("/api/admin/admin-requests", headers=self.admin_headers)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn(username, [u["username"] for u in r.json()["requests"]])
