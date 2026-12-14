import unittest
from unittest.mock import patch

from scraper import contact_extractor, website_analyzer


class WebsiteEmailExtractionTests(unittest.TestCase):
    def test_extracts_visible_encoded_mailto_and_obfuscated_addresses(self):
        page = """<html><body>
        <a href="mailto:">empty</a>
        <a href="mailto:?subject=hello">empty query</a>
        <p>logo@2x.png real@firm.com</p>
        <p>sales [at] examplebiz [dot] com</p>
        <a href="mailto:info%40otherbiz.com?subject=hello">Contact</a>
        <script type="application/ld+json">{"email":"team@jsonbiz.com"}</script>
        </body></html>"""
        emails = website_analyzer.clean_emails(contact_extractor.extract(page)["emails"])
        self.assertEqual(emails, ["info@otherbiz.com", "real@firm.com", "sales@examplebiz.com", "team@jsonbiz.com"])

    def test_fetch_sites_collects_each_concurrent_result_and_callback(self):
        sites = [
            {"url": "https://one.example", "reachable": True, "emails": ["a@one.example"]},
            {"url": "https://two.example", "reachable": True, "emails": ["b@two.example"]},
            {"url": "https://three.example", "reachable": False, "error": "timeout"},
        ]
        with patch.object(website_analyzer, "fetch_site", side_effect=sites):
            progress = []
            results = website_analyzer.fetch_sites([site["url"] for site in sites], progress=lambda *args: progress.append(args))
        self.assertEqual([site["url"] for site in results], [site["url"] for site in sites])
        self.assertEqual(len(progress), 3)
        self.assertEqual(progress[-1][1], 3)


if __name__ == "__main__":
    unittest.main()
