import html
import re
from urllib.parse import unquote

from bs4 import BeautifulSoup

# Also allow common obfuscations such as "name [at] domain [dot] com" and
# address characters encoded as HTML entities. These are transformations of
# displayed website content, not guessed addresses.
EMAIL = re.compile(r"(?<![A-Z0-9._%+-])[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}(?![A-Z0-9.-])", re.I)
OBFUSCATED_EMAIL = re.compile(
    r"(?<![A-Z0-9._%+-])([A-Z0-9._%+-]+)\s*(?:\[at\]|\(at\)|\s+at\s+)\s*"
    r"([A-Z0-9.-]+)\s*(?:\[dot\]|\(dot\)|\s+dot\s+)\s*([A-Z]{2,})(?![A-Z0-9.-])",
    re.I,
)
PHONE = re.compile(r"(?:\+?1[\s.-]?)?(?:\(?\d{3}\)?[\s.-]?)\d{3}[\s.-]\d{4}")


def extract(html_content):
    soup = BeautifulSoup(html_content or "", "html.parser")
    visible_text = soup.get_text(" ", strip=True)
    # Some websites render contact info in attributes or JSON-LD rather than
    # visible text. Inspect relevant HTML attributes and raw JSON-LD too.
    sources = [visible_text, html.unescape(html_content or "")]
    for tag in soup.find_all(True):
        for attr in ("content", "data-email", "href", "aria-label", "title"):
            value = tag.get(attr)
            if isinstance(value, str):
                sources.append(unquote(html.unescape(value)))

    found = set()
    for source in sources:
        found.update(EMAIL.findall(source))
        found.update(f"{name}@{domain}.{tld}" for name, domain, tld in OBFUSCATED_EMAIL.findall(source))

    mailto = []
    for anchor in soup.find_all("a", href=True):
        href = unquote(html.unescape(str(anchor.get("href") or ""))).strip()
        if href.lower().startswith("mailto:"):
            address = unquote(href[7:].split("?", 1)[0].strip())
            if address:
                mailto.append(address)
    found.update(mailto)
    return {
        "emails": sorted({email.strip().lower() for email in found if email.strip()}),
        "phones": sorted(set(PHONE.findall(visible_text))),
        "text": visible_text[:12000],
    }
