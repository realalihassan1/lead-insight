"""Secure URL policy and Playwright runner for explicitly registered adapters."""
import ipaddress
import os
import re
import socket
from urllib.parse import urljoin, urlsplit, urlunsplit
from pathlib import Path

if os.name == "nt":
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(Path(__file__).resolve().parents[1] / ".playwright-browsers"))

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from extractor.adapters import (
    ADAPTERS,
    DEMO_ADAPTER,
    DirectoryAccessNotEnabled,
    DirectoryLimits,
    MissingDirectorySelectors,
    UnsupportedDirectory,
)

SOCIAL_HOSTS = {
    "facebook.com", "instagram.com", "linkedin.com", "x.com", "twitter.com",
    "youtube.com", "pinterest.com", "tiktok.com", "threads.net",
}


class DirectoryTimeout(RuntimeError):
    pass


class DirectoryBlocked(RuntimeError):
    pass


class DirectoryExtractionError(RuntimeError):
    pass


def _enabled_names():
    raw = os.getenv("EXTRACTOR_ENABLED_ADAPTERS", "demo")
    return {part.strip().lower() for part in raw.split(",") if part.strip()}


def _normal_host(host):
    try:
        return (host or "").rstrip(".").encode("idna").decode("ascii").lower()
    except (UnicodeError, AttributeError):
        raise ValueError("Enter a valid directory URL.")


def _is_global_address(address):
    try:
        return ipaddress.ip_address(address).is_global
    except ValueError:
        return False


def _resolve_public(host, resolver=socket.getaddrinfo):
    """Reject a host if any resolved address is private, local, or reserved."""
    try:
        addresses = resolver(host, None, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValueError("The directory host could not be resolved safely.") from exc
    if not addresses or any(not _is_global_address(item[4][0]) for item in addresses):
        raise ValueError("The directory URL resolves to a private or reserved network address.")
    return addresses


def _adapter_for_host(host, adapters=None):
    adapters = adapters if adapters is not None else ADAPTERS
    found = []
    for adapter in adapters.values():
        if host in {_normal_host(domain) for domain in adapter.domains}:
            found.append(adapter)
    if len(found) > 1:
        raise DirectoryExtractionError("More than one adapter claims this directory host.")
    return found[0] if found else None


def _validate_url(raw, *, adapters=None, enabled_names=None, resolver=socket.getaddrinfo, for_navigation=False):
    value = str(raw or "").strip()
    if not value or len(value) > 2000:
        raise ValueError("Enter a directory search URL up to 2,000 characters.")
    try:
        parsed = urlsplit(value)
        host = _normal_host(parsed.hostname)
        port = parsed.port
    except (ValueError, TypeError) as exc:
        raise ValueError("Enter a valid directory URL.") from exc

    if parsed.scheme.lower() not in {"http", "https"} or not host or parsed.username is not None or parsed.password is not None:
        raise ValueError("Directory URLs must use HTTP or HTTPS and must not contain credentials.")
    if parsed.fragment:
        parsed = parsed._replace(fragment="")
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise ValueError("Local and internal network URLs are not allowed.")

    # Houzz remains explicitly blocked unless a future, reviewed adapter is
    # registered after permission is verified. Merely enabling a name is not enough.
    if host == "houzz.com" or host.endswith(".houzz.com"):
        raise DirectoryAccessNotEnabled(
            "Houzz extraction is disabled until explicit authorization for automated access is verified."
        )

    adapter = _adapter_for_host(host, adapters)
    if adapter is None:
        allowed = sorted(
            domain
            for item in (adapters if adapters is not None else ADAPTERS).values()
            for domain in item.domains
            if item.name in (enabled_names if enabled_names is not None else _enabled_names())
            and item.access_authorized
        )
        suffix = f" Enabled source host(s): {', '.join(allowed)}." if allowed else " No real directory adapter is enabled."
        raise UnsupportedDirectory("This directory domain has no enabled adapter." + suffix)

    enabled = enabled_names if enabled_names is not None else _enabled_names()
    if adapter.name not in enabled or not adapter.access_authorized:
        raise DirectoryAccessNotEnabled(
            f"The {adapter.name} directory adapter is not enabled for automated access."
        )

    if port not in (None, 80, 443):
        raise ValueError("Non-standard URL ports are not allowed.")
    if not adapter.is_local_fixture:
        _resolve_public(host, resolver)

    if not for_navigation:
        adapter.validate_search_path(parsed)
    canonical_netloc = host
    if port and port not in (80 if parsed.scheme.lower() == "http" else 443,):
        canonical_netloc = f"{host}:{port}"
    canonical = urlunsplit((parsed.scheme.lower(), canonical_netloc, parsed.path or "/", parsed.query, ""))
    return canonical, adapter


def validate_search_url(raw, **kwargs):
    """Return a normalized URL for a registered, enabled adapter only."""
    return _validate_url(raw, **kwargs)


def validate_navigation_url(raw, adapter, resolver=socket.getaddrinfo):
    """Validate every requested destination and redirect before browser access."""
    try:
        canonical, actual = _validate_url(
            raw,
            adapters={adapter.name: adapter},
            enabled_names={adapter.name},
            resolver=resolver,
            for_navigation=True,
        )
    except (ValueError, PermissionError) as exc:
        raise DirectoryBlocked("Navigation left the configured directory host or resolved to an unsafe address.") from exc
    if actual is not adapter:
        raise DirectoryBlocked("Navigation left the configured directory adapter.")
    return canonical


def normalize_company_url(raw, *, directory_domains=(), resolver=socket.getaddrinfo, resolve_dns=True):
    """Normalize only public HTTP(S) company URLs; never navigate to the result."""
    try:
        parsed = urlsplit(str(raw or "").strip())
        host = _normal_host(parsed.hostname)
        port = parsed.port
        if parsed.scheme.lower() not in {"http", "https"} or not host or parsed.username is not None or parsed.password is not None:
            return None
        if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
            return None
        if port not in (None, 80, 443):
            return None
        if any(host == domain or host.endswith("." + domain) for domain in directory_domains):
            return None
        if any(host == social or host.endswith("." + social) for social in SOCIAL_HOSTS):
            return None
        if host == "houzz.com" or host.endswith(".houzz.com"):
            return None
        try:
            ipaddress.ip_address(host)
            if not _is_global_address(host):
                return None
        except ValueError:
            if "." not in host:
                return None
            if resolve_dns:
                _resolve_public(host, resolver)
        path = re.sub(r"/{2,}", "/", parsed.path or "/").rstrip("/")
        netloc = host
        if port:
            netloc = f"{host}:{port}"
        return urlunsplit((parsed.scheme.lower(), netloc, path, "", ""))
    except (ValueError, TypeError, OSError):
        return None


def _safe_route(route, adapter):
    try:
        validate_navigation_url(route.request.url, adapter)
        route.continue_()
    except Exception:
        route.abort("blockedbyclient")


def _open(adapter, page, url, timeout_ms, *, search, resolver=socket.getaddrinfo):
    # Local fixtures implement their open methods with set_content and never navigate.
    operation = adapter.open_search_page if search else adapter.open_profile_page
    if adapter.is_local_fixture:
        try:
            operation(page, url, timeout_ms)
            return
        except PlaywrightTimeoutError as exc:
            raise DirectoryTimeout("Timed out while loading a directory page. Check access and retry.") from exc
        except (DirectoryBlocked, DirectoryTimeout):
            raise
        except Exception as exc:
            raise DirectoryBlocked("The directory blocked navigation or redirected outside its allowed host.") from exc

    safe_url = validate_navigation_url(url, adapter, resolver=resolver)
    try:
        response = operation(page, safe_url, timeout_ms)
    except PlaywrightTimeoutError as exc:
        raise DirectoryTimeout("Timed out while loading a directory page. Check access and retry.") from exc
    except (DirectoryBlocked, DirectoryTimeout):
        raise
    except Exception as exc:
        raise DirectoryBlocked("The directory blocked navigation or redirected outside its allowed host.") from exc
    validate_navigation_url(page.url, adapter, resolver=resolver)
    if response is not None and response.status in (401, 403, 429):
        raise DirectoryBlocked(
            f"The directory denied automated access (HTTP {response.status}). No access controls were bypassed."
        )
    if response is not None and response.status >= 400:
        raise DirectoryBlocked(
            f"The directory page returned HTTP {response.status}. Check the URL and source access."
        )


def _config_int(name, default, minimum, maximum):
    try:
        value = int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        value = default
    return min(maximum, max(minimum, value))


def extraction_limits():
    return DirectoryLimits(
        max_pages=_config_int("EXTRACTOR_MAX_PAGES", 5, 1, 50),
        max_profiles=_config_int("EXTRACTOR_MAX_PROFILES", 25, 1, 500),
        navigation_timeout_ms=_config_int("EXTRACTOR_PAGE_TIMEOUT_MS", 15000, 1000, 60000),
    )


def run_extraction(search_url, run_id, progress, log, db, *, page_factory=None, limits=None, resolver=socket.getaddrinfo):
    """Run the selected adapter with bounded pagination and profile visits."""
    normalized_url, adapter = validate_search_url(search_url, resolver=resolver)
    limits = limits or extraction_limits()
    seen_profiles = set()
    profiles_inspected = 0
    current_url = normalized_url

    def collect(page):
        nonlocal current_url, profiles_inspected
        page_number = 0
        while current_url and page_number < limits.max_pages and profiles_inspected < limits.max_profiles:
            page_number += 1
            try:
                _open(adapter, page, current_url, limits.navigation_timeout_ms, search=True, resolver=resolver)
                links = adapter.profile_links(page)
            except DirectoryTimeout:
                raise
            except DirectoryBlocked:
                raise
            except Exception as exc:
                raise MissingDirectorySelectors(
                    "Could not read this directory's search results. Its configured selectors may have changed."
                ) from exc
            if not links and page_number == 1:
                raise MissingDirectorySelectors(
                    "No business profiles matched the configured selector. Check the adapter's search-results selector."
                )
            page_base = page.url if not adapter.is_local_fixture else current_url
            next_href = None
            try:
                next_href = adapter.next_page(page)
            except Exception as exc:
                raise MissingDirectorySelectors(
                    "Could not read the configured pagination selector for this directory."
                ) from exc
            for href in links:
                if profiles_inspected >= limits.max_profiles:
                    break
                profile_url = urljoin(page_base, str(href))
                try:
                    profile_url = validate_navigation_url(profile_url, adapter, resolver=resolver)
                except Exception:
                    log("Skipped a profile link outside the configured directory host.")
                    continue
                if profile_url in seen_profiles:
                    continue
                seen_profiles.add(profile_url)
                profiles_inspected += 1
                try:
                    _open(adapter, page, profile_url, limits.navigation_timeout_ms, search=False, resolver=resolver)
                    page_base = page.url if not adapter.is_local_fixture else profile_url
                    website_hrefs = adapter.website_links(page)
                    company_url = None
                    for website_href in website_hrefs:
                        candidate = urljoin(page_base, str(website_href))
                        normalized = normalize_company_url(
                            candidate,
                            directory_domains=tuple(_normal_host(d) for d in adapter.domains),
                            resolver=resolver,
                            resolve_dns=not adapter.is_local_fixture,
                        )
                        if normalized:
                            company_url = normalized
                            break
                    if company_url:
                        db.record_profile(run_id, company_url, "inspected")
                    else:
                        db.record_profile(run_id, event="no_website")
                except DirectoryTimeout:
                    db.record_profile(run_id, event="failed")
                    log(f"Profile {profiles_inspected} timed out; continuing.")
                except DirectoryBlocked as exc:
                    db.record_profile(run_id, event="failed")
                    log(f"Profile {profiles_inspected} could not be accessed: {exc}")
                except Exception:
                    db.record_profile(run_id, event="failed")
                    log(f"Profile {profiles_inspected} could not be parsed; continuing.")
                progress(profiles_inspected, limits.max_profiles,
                         f"Inspected {profiles_inspected} profiles across {page_number} search page(s)")
            if not next_href or page_number >= limits.max_pages:
                break
            next_url = urljoin(current_url, str(next_href))
            try:
                current_url = validate_navigation_url(next_url, adapter, resolver=resolver)
            except Exception as exc:
                raise DirectoryBlocked("The pagination link leaves the configured directory host.") from exc

    try:
        if page_factory is not None:
            collect(page_factory(adapter))
        else:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                context = browser.new_context()
                context.route("**/*", lambda route: _safe_route(route, adapter))
                page = context.new_page()
                try:
                    collect(page)
                finally:
                    browser.close()
        db.finish_run(run_id, "succeeded")
        return db.run_stats(run_id)
    except (DirectoryTimeout, DirectoryBlocked, MissingDirectorySelectors) as exc:
        db.finish_run(run_id, "failed")
        raise DirectoryExtractionError(str(exc)) from None
    except Exception as exc:
        db.finish_run(run_id, "failed")
        raise DirectoryExtractionError("Extraction failed unexpectedly. Check the adapter configuration and retry.") from None


# Backward-compatible alias for the original route during transition.
run_demo = run_extraction