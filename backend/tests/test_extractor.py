"""Extractor safety and adapter tests. All browser navigation is mocked or local HTML."""
import os
import socket
import sys
import unittest
from unittest.mock import patch
from pathlib import Path
from urllib.parse import urlsplit

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from bs4 import BeautifulSoup
from fastapi import HTTPException
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from extractor.adapters import (
    ADAPTERS,
    DEMO_ADAPTER,
    DirectoryAccessNotEnabled,
    DirectoryAdapter,
    DirectoryLimits,
    MissingDirectorySelectors,
    UnsupportedDirectory,
)
from api.extractor_routes import ExtractIn, extractor_job, start_extraction
from extractor.service import (
    DirectoryBlocked,
    DirectoryExtractionError,
    normalize_company_url,
    run_extraction,
    validate_navigation_url,
    validate_search_url,
)


class FakeLocator:
    def __init__(self, page, selector):
        self.page = page
        self.selector = selector

    def evaluate_all(self, _script):
        return [node.get("href") for node in self.page.soup.select(self.selector) if node.get("href")]


class FakePage:
    """A tiny DOM/page double. goto records URLs but never makes network requests."""
    def __init__(self, pages=None):
        self.pages = pages or {}
        self.url = "about:blank"
        self.soup = BeautifulSoup("", "html.parser")
        self.navigations = []

    def set_content(self, html):
        self.soup = BeautifulSoup(html, "html.parser")

    def locator(self, selector):
        return FakeLocator(self, selector)

    def goto(self, url, **_kwargs):
        self.navigations.append(url)
        content, status = self.pages[url]
        self.url = url
        self.set_content(content)
        return type("Response", (), {"status": status})()


class MemoryDB:
    def __init__(self):
        self.events = {}
        self.urls = {}
        self.finished = None
        self.inspected_urls = set()

    def record_profile(self, run_id, url=None, event="inspected"):
        row = self.events.setdefault(run_id, {"inspected": 0, "no_website": 0, "failed": 0, "duplicate_url": 0})
        row["inspected"] += 1
        if event != "inspected":
            row[event] = row.get(event, 0) + 1
        if not url:
            return False
        duplicate = url in self.urls or url in self.inspected_urls
        if duplicate:
            row["duplicate_url"] += 1
        self.inspected_urls.add(url)
        self.urls.setdefault(url, {"company_url": url, "is_duplicate": int(duplicate)})
        return not duplicate

    def finish_run(self, _run_id, status):
        self.finished = status

    def run_stats(self, run_id):
        row = self.events.get(run_id, {})
        results = [dict(item) for item in self.urls.values()]
        return {
            "profiles_inspected": row.get("inspected", 0),
            "eligible_urls_found": sum(not item["is_duplicate"] for item in results),
            "duplicate_urls_skipped": row.get("duplicate_url", 0),
            "profiles_without_website": row.get("no_website", 0),
            "failed_profiles": row.get("failed", 0),
            "results": results,
        }


class FixtureWithTimeout(DEMO_ADAPTER.__class__):
    name = "fixture_timeout"
    domains = ("timeout.directory.test",)

    def open_profile_page(self, page, url, timeout_ms):
        if url.endswith("/profile/1"):
            raise PlaywrightTimeoutError("simulated timeout")
        return super().open_profile_page(page, url, timeout_ms)


class FixtureBlocked(DEMO_ADAPTER.__class__):
    name = "fixture_blocked"
    domains = ("blocked.directory.test",)

    def open_search_page(self, page, url, timeout_ms):
        raise DirectoryBlocked("The directory denied automated access (HTTP 403).")


class FixtureMissingSelectors(DEMO_ADAPTER.__class__):
    name = "fixture_missing"
    domains = ("missing.directory.test",)

    def profile_links(self, _page):
        return []


class MockLiveAdapter(DirectoryAdapter):
    name = "mock_live"
    domains = ("mock-directory.example",)
    access_authorized = True
    profile_selector = "a[data-profile]"
    website_selector = "a[data-company-website]"
    next_page_selector = "a[data-next-page]"

    def open_search_page(self, page, url, timeout_ms):
        return page.goto(url, timeout=timeout_ms)

    def open_profile_page(self, page, url, timeout_ms):
        return page.goto(url, timeout=timeout_ms)


def public_resolver(_host, _port, type=None):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]


class ExtractorValidationTests(unittest.TestCase):
    def test_demo_url_is_registered_and_normalized(self):
        url, adapter = validate_search_url("https://directory.onexa.test/search?q=sample")
        self.assertEqual(url, "https://directory.onexa.test/search?q=sample")
        self.assertEqual(adapter.name, "demo")

    def test_unsupported_and_lookalike_domains_are_rejected(self):
        for url in (
            "https://yellowpages.com/search?q=plumbers",
            "https://directory.onexa.test.attacker.invalid/search?q=x",
        ):
            with self.subTest(url=url), self.assertRaises(UnsupportedDirectory):
                validate_search_url(url)

    def test_api_returns_actionable_422_for_unregistered_source(self):
        with self.assertRaises(HTTPException) as raised:
            start_extraction(ExtractIn(url="https://yellowpages.com/search?q=plumbers"))
        self.assertEqual(raised.exception.status_code, 422)
        self.assertIn("no enabled adapter", raised.exception.detail)

    def test_extractor_job_response_hides_internal_traceback_logs(self):
        job = {
            "id": "test-job",
            "type": "website_extractor",
            "status": "failed",
            "params": {"run_id": "run"},
            "logs": [{"msg": "INTERNAL TRACEBACK"}],
            "error": "Extraction failed.",
        }
        with patch("api.extractor_routes.jobs.get_job", return_value=job), patch(
            "api.extractor_routes.db.run_stats", return_value={}
        ):
            public = extractor_job("test-job")
        self.assertNotIn("logs", public)
        self.assertNotIn("params", public)
        self.assertNotIn("INTERNAL TRACEBACK", str(public))

    def test_invalid_schemes_credentials_and_local_hosts_are_rejected(self):
        for url in (
            "javascript:alert(1)",
            "file:///etc/passwd",
            "https://user:secret@directory.onexa.test/search?q=x",
            "http://localhost/search?q=x",
            "http://127.0.0.1/search?q=x",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                validate_search_url(url)

    def test_houzz_stays_explicitly_disabled(self):
        with self.assertRaises(DirectoryAccessNotEnabled):
            validate_search_url("https://www.houzz.com/professionals/search")

    def test_registered_live_domain_resolving_private_is_rejected(self):
        adapter = MockLiveAdapter()
        resolver = lambda *_args, **_kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.8", 0))
        ]
        with patch.dict(ADAPTERS, {adapter.name: adapter}), patch.dict(
            os.environ, {"EXTRACTOR_ENABLED_ADAPTERS": adapter.name}
        ):
            with self.assertRaisesRegex(ValueError, "private or reserved"):
                validate_search_url(
                    "https://mock-directory.example/search?q=x", resolver=resolver
                )

    def test_navigation_redirect_to_unlisted_host_is_rejected(self):
        adapter = MockLiveAdapter()
        with self.assertRaises(DirectoryBlocked):
            validate_navigation_url(
                "https://outside.example/search", adapter, resolver=public_resolver
            )

    def test_company_url_filter_rejects_social_directory_and_private_links(self):
        self.assertIsNone(normalize_company_url("https://facebook.com/business"))
        self.assertIsNone(normalize_company_url("https://directory.onexa.test/profile/1"))
        self.assertIsNone(normalize_company_url("http://192.168.1.2/site"))
        self.assertEqual(
            normalize_company_url(
                "HTTPS://Example.com/path/?utm_source=directory",
                resolve_dns=False,
            ),
            "https://example.com/path",
        )


class ExtractorRunTests(unittest.TestCase):
    def run_fixture(self, adapter=DEMO_ADAPTER, url=None, limits=None):
        run_id = "test-run"
        page = FakePage()
        db = MemoryDB()
        logs = []
        progress = []
        url = url or f"https://{adapter.domains[0]}/search?q=sample"
        with patch.dict(ADAPTERS, {adapter.name: adapter}), patch.dict(
            os.environ, {"EXTRACTOR_ENABLED_ADAPTERS": adapter.name}
        ):
            result = run_extraction(
                url,
                run_id,
                lambda current, total, message: progress.append((current, total, message)),
                logs.append,
                db,
                page_factory=lambda _adapter: page,
                limits=limits or DirectoryLimits(max_pages=5, max_profiles=25, navigation_timeout_ms=1000),
                resolver=public_resolver,
            )
        return result, db, page, logs, progress

    def test_demo_fixture_extracts_only_urls_and_deduplicates(self):
        result, db, page, _logs, _progress = self.run_fixture()
        self.assertEqual(result["profiles_inspected"], 5)
        self.assertEqual(result["eligible_urls_found"], 1)
        self.assertEqual(result["duplicate_urls_skipped"], 1)
        self.assertEqual(result["profiles_without_website"], 3)
        self.assertEqual([r["company_url"] for r in result["results"]], ["https://example.com"])
        self.assertEqual(page.navigations, [])  # No network navigation in fixture mode.
        self.assertEqual(db.finished, "succeeded")

    def test_page_limit_bounds_pagination(self):
        result, _db, _page, _logs, _progress = self.run_fixture(
            limits=DirectoryLimits(max_pages=1, max_profiles=25, navigation_timeout_ms=1000)
        )
        self.assertEqual(result["profiles_inspected"], 2)

    def test_profile_timeout_is_counted_and_other_profiles_continue(self):
        result, db, _page, logs, _progress = self.run_fixture(FixtureWithTimeout())
        self.assertEqual(result["failed_profiles"], 1)
        self.assertGreater(result["profiles_inspected"], 1)
        self.assertTrue(any("timed out" in entry for entry in logs))
        self.assertEqual(db.finished, "succeeded")

    def test_search_access_denial_fails_without_bypass(self):
        adapter = FixtureBlocked()
        with self.assertRaisesRegex(DirectoryExtractionError, "denied automated access"):
            self.run_fixture(adapter)
        # Job failure is recorded rather than retrying around the denial.

    def test_missing_search_selector_returns_actionable_failure(self):
        with self.assertRaisesRegex(DirectoryExtractionError, "No business profiles"):
            self.run_fixture(FixtureMissingSelectors())


class MockedLiveNavigationTests(unittest.TestCase):
    def test_registered_adapter_uses_mock_pages_and_never_contacts_network(self):
        adapter = MockLiveAdapter()
        base = "https://mock-directory.example"
        search = f"{base}/search?q=sample"
        profile = f"{base}/business/1"
        page = FakePage({
            search: ('<a data-profile href="/business/1">Profile</a>', 200),
            profile: ('<a data-company-website href="https://company.example/">Website</a>', 200),
        })
        db = MemoryDB()
        with patch.dict(ADAPTERS, {adapter.name: adapter}), patch.dict(
            os.environ, {"EXTRACTOR_ENABLED_ADAPTERS": adapter.name}
        ):
            result = run_extraction(
                search, "mock-run", lambda *_: None, lambda _msg: None, db,
                page_factory=lambda _adapter: page, resolver=public_resolver,
                limits=DirectoryLimits(max_pages=2, max_profiles=5, navigation_timeout_ms=1000),
            )
        self.assertEqual(result["eligible_urls_found"], 1)
        self.assertEqual(page.navigations, [search, profile])
        self.assertTrue(all(urlsplit(url).hostname == adapter.domains[0] for url in page.navigations))


if __name__ == "__main__":
    unittest.main()