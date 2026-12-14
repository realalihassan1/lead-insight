import json
import unittest

from ai import business_opportunities


class FakeClient:
    def __init__(self, values):
        self.values = list(values)
        self.calls = 0

    def generate(self, prompt):
        self.calls += 1
        value = self.values.pop(0)
        if isinstance(value, Exception):
            raise value
        return json.dumps(value)


class BusinessOpportunityTests(unittest.TestCase):
    def setUp(self):
        self.research = {"business_identity": {"business_name": "Northwind"}, "technology_research": {}}
        self.site = {"reachable": True, "pages": [{"url": "https://northwind.example/contact", "title": "Contact", "text": "Call Northwind at 555-0100."}]}
        self.complete_empty = {"assessment_status": "complete", "observable_features": [], "opportunities": [], "limitations": [], "unknowns": []}

    def test_assessments_are_independent_and_receive_prompt1_research(self):
        web_prompt = business_opportunities.build_prompt("website_digital", self.research, self.site)
        auto_prompt = business_opportunities.build_prompt("automation", self.research, self.site)
        self.assertIn('"business_name": "Northwind"', web_prompt)
        self.assertIn("website and customer-facing digital experience", web_prompt)
        self.assertIn("appointment handling", auto_prompt)
        self.assertIn("independent", web_prompt)

    def test_empty_assessment_is_valid_and_does_not_suppress_other_type(self):
        first = business_opportunities.assess_one(FakeClient([self.complete_empty]), "website_digital", self.research, self.site)
        second = business_opportunities.assess_one(FakeClient([self.complete_empty]), "automation", self.research, self.site)
        self.assertEqual(first["status"], "succeeded")
        self.assertEqual(second["status"], "succeeded")
        self.assertEqual(first["result"]["opportunities"], [])
        self.assertEqual(second["result"]["opportunities"], [])

    def test_stage_retries_invalid_response(self):
        client = FakeClient([ValueError("bad JSON"), self.complete_empty])
        result = business_opportunities.assess_one(client, "automation", self.research, self.site, attempts=2)
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(client.calls, 2)

    def test_verified_evidence_must_match_the_named_source(self):
        raw = {**self.complete_empty, "opportunities": [{
            "opportunity": "Customer inquiry form", "basis": "No form is visible.",
            "evidence": [{"finding": "no phone number on this page", "source": "https://northwind.example/contact", "evidence_type": "verified_fact"}],
        }]}
        self.assertEqual(business_opportunities.verify(raw, self.site)["opportunities"][0]["evidence"], [])


if __name__ == "__main__":
    unittest.main()
