import requests
from config.settings import settings
from scraper import website_analyzer


class WebsiteScraper:
    def __init__(self):
        self.s = requests.Session()
        self.s.headers["User-Agent"] = settings.user_agent

    def enrich(self, website):
        # Reuse the richer crawler used by Website Outreach: it follows actual
        # same-site contact/about links, honors the page limit, and filters
        # placeholder addresses consistently.
        site = website_analyzer.fetch_site(website, session=self.s)
        emails = website_analyzer.clean_emails(site.get("emails") or [])
        phones = site.get("phones") or []
        headings = [heading for page in site.get("pages") or [] for heading in page.get("headings") or []]
        candidates = list(dict.fromkeys(emails))
        return {
            "email": candidates[0] if candidates else "",
            "emails": candidates,
            "phone": phones[0] if phones else "",
            "services": ", ".join(dict.fromkeys(headings))[:1000],
        }
