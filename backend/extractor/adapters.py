"""Directory adapter contracts and a local, non-networked test adapter."""
from abc import ABC
from dataclasses import dataclass
from html import escape
from urllib.parse import parse_qs, urlparse


class DirectoryAccessNotEnabled(PermissionError):
    pass


class UnsupportedDirectory(ValueError):
    pass


class MissingDirectorySelectors(RuntimeError):
    pass


@dataclass(frozen=True)
class DirectoryLimits:
    max_pages: int = 5
    max_profiles: int = 25
    navigation_timeout_ms: int = 15000


class DirectoryAdapter(ABC):
    """Per-directory selectors and navigation behavior for a permitted source."""
    name: str
    domains: tuple[str, ...]
    access_authorized: bool = False
    is_local_fixture: bool = False
    profile_selector: str
    website_selector: str
    next_page_selector: str

    def validate_search_path(self, parsed_url):
        if parsed_url.path.rstrip("/") != "/search":
            raise ValueError("Enter a search-results URL for the supported directory.")

    def open_search_page(self, page, url: str, timeout_ms: int):
        page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)

    def open_profile_page(self, page, url: str, timeout_ms: int):
        page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)

    def profile_links(self, page):
        return _hrefs(page, self.profile_selector)

    def website_links(self, page):
        return _hrefs(page, self.website_selector)

    def next_page(self, page):
        links = _hrefs(page, self.next_page_selector)
        return links[0] if links else None


def _hrefs(page, selector):
    return page.locator(selector).evaluate_all(
        "els => els.map(a => a.getAttribute('href')).filter(Boolean)"
    )


class DemoDirectoryAdapter(DirectoryAdapter):
    """Local HTML fixtures. It never opens a network connection."""
    name = "demo"
    domains = ("directory.onexa.test",)
    access_authorized = True  # Local fixture only; not a real directory.
    is_local_fixture = True
    profile_selector = "a[data-profile]"
    website_selector = "a[data-company-website]"
    next_page_selector = "a[data-next-page]"
    PROFILES = (
        ("https://example.com/",),
        ("https://example.com/", "https://facebook.com/northstar"),
        ("https://linkedin.com/company/no-site",),
        (),
        ("not a url",),
    )
    PROFILES_PER_PAGE = 2

    def validate_search_path(self, parsed_url):
        super().validate_search_path(parsed_url)
        if not parse_qs(parsed_url.query):
            raise ValueError("The demo search URL must include a query (for example, ?q=sample).")

    def _page_number(self, url):
        try:
            return max(1, int(parse_qs(urlparse(url).query).get("page", ["1"])[0]))
        except (TypeError, ValueError):
            return 1

    def open_search_page(self, page, url: str, timeout_ms: int):
        page_number = self._page_number(url)
        start = (page_number - 1) * self.PROFILES_PER_PAGE
        end = min(start + self.PROFILES_PER_PAGE, len(self.PROFILES))
        cards = "".join(
            f'<a data-profile href="/profile/{index + 1}">Profile {index + 1}</a>'
            for index in range(start, end)
        )
        next_link = (
            f'<a data-next-page href="/search?q=sample&page={page_number + 1}">Next</a>'
            if end < len(self.PROFILES) else ""
        )
        page.set_content(f"<main>{cards}{next_link}</main>")

    def open_profile_page(self, page, url: str, timeout_ms: int):
        try:
            index = int(urlparse(url).path.rsplit("/", 1)[-1]) - 1
            links = self.PROFILES[index]
        except (ValueError, IndexError):
            links = ()
        anchors = "".join(
            f'<a data-company-website href="{escape(href, quote=True)}">Website</a>'
            for href in links
        )
        page.set_content(f"<main>{anchors}</main>")


DEMO_ADAPTER = DemoDirectoryAdapter()

# Environment settings may enable registered adapters, but cannot add domains
# or create adapters implicitly.
ADAPTERS: dict[str, DirectoryAdapter] = {DEMO_ADAPTER.name: DEMO_ADAPTER}


def registered_adapters():
    return dict(ADAPTERS)