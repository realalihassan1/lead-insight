"""
Read a company's public website for Website-Based Smart Outreach.

fetch_site(url) returns the readable text of the home page and up to five
related pages (about, services, projects, contact...), plus any email
addresses and phone numbers printed on them. It never guesses: when the
site can't be reached the result says so (reachable=False) and why.

Only public http(s) addresses are fetched; addresses that point to this
computer or a private network are refused.
"""

import ipaddress
import re
import socket
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from config.settings import settings
from scraper.contact_extractor import extract

# Tests point the analyzer at local web servers.
ALLOW_PRIVATE_HOSTS = False

MAX_PAGES = 6
PAGE_TEXT_LIMIT = 4000
TIMEOUT = (5, 12)
MAX_CONCURRENT_SITES = 6
LINK_WORDS = ("about", "service", "what-we-do", "project", "portfolio", "our-work", "work",
              "capabilit", "contact", "team", "gallery", "solutions")
FALLBACK_PATHS = ("about", "services", "projects", "contact")
_EMAIL = re.compile(r"^[^@\s<>(),;:\"\[\]]+@[^@\s<>(),;:\"\[\]]+\.[a-z]{2,}$", re.I)
JUNK_EMAIL = re.compile(r"\.(png|jpe?g|gif|svg|webp)$|@(example|domain|email|yourdomain|sentry|wixpress)\.", re.I)


def clean_emails(found):
    """Real-looking addresses only (no empty mailto:, image names or placeholders)."""
    cleaned = []
    for raw in found:
        email = re.sub(r"^(?:mailto:)+", "", str(raw or "").strip(), flags=re.I)
        email = email.split("?", 1)[0].strip(" \t\r\n<>\"'.,;()[]{}")
        email = email.lower()
        if _EMAIL.fullmatch(email) and not JUNK_EMAIL.search(email):
            cleaned.append(email)
    return list(dict.fromkeys(cleaned))


class UrlError(ValueError):
    """The address the user typed can't be used."""


def normalize_url(raw):
    url = str(raw or "").strip()
    if not url:
        raise UrlError("Enter a website address, for example www.company.com.")
    if not re.match(r"^https?://", url, re.I):
        if "://" in url:
            raise UrlError("Only http:// and https:// website addresses are supported.")
        url = "https://" + url
    p = urlparse(url)
    host = (p.hostname or "").lower()
    if not host or (" " in host) or ("." not in host and host != "localhost"):
        raise UrlError(f'"{raw}" doesn\'t look like a website address.')
    return url


def _check_public(url):
    if ALLOW_PRIVATE_HOSTS:
        return
    host = urlparse(url).hostname or ""
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return  # reported as "could not find this website" by the request
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise UrlError("This address points to a private network or this computer, so it can't be analysed.")


def _friendly_error(exc):
    text = str(exc)
    if isinstance(exc, requests.exceptions.Timeout):
        return "The website did not respond in time."
    if isinstance(exc, requests.exceptions.SSLError):
        return "The website's security certificate could not be verified."
    if isinstance(exc, requests.exceptions.ConnectionError):
        if "NameResolution" in text or "getaddrinfo" in text or "Name or service not known" in text:
            return "This website address could not be found (check the spelling)."
        return "Could not connect to the website."
    return f"The website could not be read ({type(exc).__name__})."


def _page(url, html):
    soup = BeautifulSoup(html, "html.parser")
    contacts = extract(html)
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    meta = soup.find("meta", attrs={"name": re.compile("^description$", re.I)})
    og_name = soup.find("meta", attrs={"property": "og:site_name"})
    headings = [h.get_text(" ", strip=True) for h in soup.find_all(["h1", "h2", "h3"])][:25]
    links = [a.get("href", "") for a in soup.find_all("a", href=True)]
    for tag in soup(["script", "style", "noscript", "svg", "iframe", "template"]):
        tag.decompose()
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True)).strip()
    return {
        "url": url,
        "title": title[:200],
        "description": (meta.get("content", "") if meta else "")[:400],
        "site_name": (og_name.get("content", "") if og_name else "")[:120],
        "headings": [h for h in dict.fromkeys(headings) if h][:25],
        "text": text[:PAGE_TEXT_LIMIT],
        "_links": links,
        "_emails": contacts["emails"],
        "_phones": contacts["phones"],
    }


def _related_links(base, links):
    root = urlparse(base)
    host = (root.hostname or "").removeprefix("www.")
    found = []
    for href in links:
        u = urljoin(base, href.split("#", 1)[0])
        p = urlparse(u)
        if p.scheme not in ("http", "https") or (p.hostname or "").removeprefix("www.") != host:
            continue
        path = p.path.lower()
        if path.strip("/") and any(w in path for w in LINK_WORDS) and not re.search(r"\.(pdf|jpe?g|png|zip)$", path):
            found.append(f"{p.scheme}://{p.netloc}{p.path}")
    for x in FALLBACK_PATHS:
        found.append(urljoin(f"{root.scheme}://{root.netloc}/", x))
    return list(dict.fromkeys(found))


def fetch_site(raw_url, session=None):
    url = normalize_url(raw_url)
    _check_public(url)
    s = session or requests.Session()
    s.headers.setdefault("User-Agent", settings.user_agent)
    result = {"url": url, "final_url": url, "reachable": False, "error": "", "pages": [],
              "failed_pages": [], "emails": [], "phones": [], "site_name": "", "text_chars": 0}

    def get(u):
        r = s.get(u, timeout=TIMEOUT, allow_redirects=True)
        if r.status_code >= 400:
            raise RuntimeError(f"HTTP {r.status_code}")
        if "html" not in r.headers.get("content-type", "").lower():
            raise RuntimeError("not a web page")
        return r

    try:
        home = get(url)
    except requests.RequestException as e:
        result["error"] = _friendly_error(e)
        return result
    except RuntimeError as e:
        result["error"] = f"The website answered with an error ({e})."
        return result

    result["reachable"] = True
    result["final_url"] = home.url or url
    first = _page(result["final_url"], home.text)
    pages = [first]
    seen = {result["final_url"].rstrip("/"), url.rstrip("/")}
    # Visit email-specific contact pages early; a page limit or unrelated
    # project links must not crowd out the site's primary contact page.
    related = _related_links(result["final_url"], first["_links"])
    priority = lambda link: 0 if any(word in urlparse(link).path.lower() for word in ("contact", "about", "team")) else 1
    related = [link for _, link in sorted(enumerate(related), key=lambda pair: (priority(pair[1]), pair[0]))]
    for link in related:
        if len(pages) >= MAX_PAGES:
            break
        if link.rstrip("/") in seen:
            continue
        seen.add(link.rstrip("/"))
        try:
            pages.append(_page(link, get(link).text))
        except (requests.RequestException, RuntimeError) as e:
            result["failed_pages"].append({"url": link, "error": str(e)[:120]})

    emails, phones = [], []
    for p in pages:
        emails += clean_emails(p.pop("_emails"))
        phones += p.pop("_phones")
        p.pop("_links", None)
    result["pages"] = pages
    result["emails"] = list(dict.fromkeys(emails))[:10]
    result["phones"] = list(dict.fromkeys(phones))[:5]
    result["site_name"] = first["site_name"] or re.split(r"\s[|\-–—:]\s", first["title"])[0].strip()
    result["text_chars"] = sum(len(p["text"]) for p in pages)
    return result


def fetch_sites(urls, *, max_workers=MAX_CONCURRENT_SITES, progress=None):
    """Fetch independent websites concurrently with a bounded worker pool."""
    results = [None] * len(urls)
    workers = max(1, min(int(max_workers or 1), MAX_CONCURRENT_SITES, len(urls) or 1))
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="website-check") as pool:
        futures = {pool.submit(fetch_site, url): i for i, url in enumerate(urls)}
        completed = 0
        for future in as_completed(futures):
            index = futures[future]
            try:
                results[index] = future.result()
            except Exception as exc:  # isolate unexpected per-site exceptions
                results[index] = {"url": urls[index], "final_url": urls[index], "reachable": False,
                                  "error": _friendly_error(exc), "pages": [], "failed_pages": [],
                                  "emails": [], "phones": [], "site_name": "", "text_chars": 0}
            completed += 1
            if progress:
                progress(completed, len(urls), results[index])
    return results


def corpus(site):
    """All text the AI was shown (used to verify its quotes)."""
    parts = []
    for p in site.get("pages", []):
        parts += [p.get("title", ""), p.get("description", ""), " ".join(p.get("headings", [])), p.get("text", "")]
    return " ".join(parts)
