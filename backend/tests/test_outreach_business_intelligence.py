import unittest
from unittest.mock import patch

from outreach import OutreachError
from ai import service_knowledge
from ai.email_generator import build_website_prompt
from outreach_workflows import _analysis, _effective_suitability, _save_analysis, _stages_complete, create_website_draft


class OutreachBusinessIntelligenceGateTests(unittest.TestCase):
    def _analysis(self, *, status="incomplete", manual_override=None, failed_stage="prompt3_prospect_assessment"):
        stages = {
            "prompt1_research": {"status": "succeeded"},
            "prompt2_website_digital": {"status": "succeeded"},
            "prompt2_automation": {"status": "succeeded"},
            "prompt3_prospect_assessment": {"status": "succeeded"},
        }
        if failed_stage:
            stages[failed_stage] = {"status": "failed", "attempts": 2, "error": "invalid response"}
        return {
            "workflow": "business_research_intelligence", "status": status,
            "stages": stages, "manual_override": manual_override,
            "prospect_assessment": {"prospect_suitability": "needs_review", "selected_services": []},
        }

    def test_manual_override_takes_effect_without_mutating_ai_suitability(self):
        analysis = self._analysis(manual_override={"decision": "relevant", "note": "confirmed by team"}, failed_stage=None)
        self.assertEqual(_effective_suitability(analysis), "suitable")
        self.assertEqual(analysis["prospect_assessment"]["prospect_suitability"], "needs_review")

    def test_failed_stage_is_not_complete_even_with_human_override(self):
        analysis = self._analysis(status="complete", manual_override={"decision": "relevant"})
        self.assertFalse(_stages_complete(analysis))

    def test_email_drafting_stops_before_email_or_sender_checks_when_stage_failed(self):
        lead = {"id": 42, "email": "person@example.test", "email_status": "VERIFIED"}
        analysis = self._analysis(manual_override={"decision": "relevant"})
        with patch("outreach_workflows._lead", return_value=lead), \
             patch("outreach_workflows._analysis", return_value=analysis), \
             patch("outreach_workflows._check_email") as check_email:
            with self.assertRaisesRegex(OutreachError, "Email generation is blocked"):
                create_website_draft(42, "person@example.test")
        check_email.assert_not_called()

    def test_email_prompt_receives_selected_opportunity_and_evidence_types(self):
        service_id = str(service_knowledge.services()[0]["id"])
        snapshot = {
            "research": {
                "business_identity": {"business_name": "Northwind", "industry": "Architecture"},
                "business_understanding": {"description": "Architecture studio.", "main_services": ["Design"]},
                "digital_presence": {"website_features": ["Portfolio"]},
                "evidence": [{"finding": "Northwind designs custom homes.", "source": "https://northwind.example/", "evidence_type": "verified_fact"}],
            },
            "opportunities": {"website_digital": {"opportunities": [{
                "opportunity": "Quote request flow", "basis": "Could streamline inquiries.",
                "evidence": [{"finding": "No quote form is visible.", "source": "Prompt 2 website_digital", "evidence_type": "reasonable_possibility"}],
            }]}, "automation": {"opportunities": []}},
            "prospect_assessment": {"selected_services": [{"service_id": service_id, "reason": "Matches the quote workflow opportunity.", "supporting_opportunities": ["Quote request flow"]}]},
            "manual_override": {"decision": "relevant", "note": "Reviewed by a team member"},
        }
        prompt = build_website_prompt(snapshot, {"business_name": "Northwind", "website": "https://northwind.example"},
                                     {"company": "ONEXA", "name": "Alex", "website": "onexa.example"}, service_id)
        self.assertIn("Northwind designs custom homes", prompt)
        self.assertIn("reasonable_possibility", prompt)
        self.assertIn("Quote request flow", prompt)
        self.assertIn("Matches the quote workflow opportunity", prompt)
        self.assertIn("a team member made the final suitability decision", prompt)

    def test_reanalysis_keeps_manual_override_and_historical_analysis(self):
        import json

        existing = {"id": 7, "email_sent": 0, "ai_analysis": json.dumps({
            "workflow": "website", "decision": "not_relevant",
            "override": {"decision": "relevant", "note": "confirmed by team"},
        })}
        research = {
            "business_identity": {"business_name": "Northwind", "industry": "Architecture"},
            "business_understanding": {"main_services": []},
        }
        result = {"research": research, "opportunities": {},
                  "prospect_assessment": {"prospect_suitability": "suitable", "rationale": "Supported."},
                  "stages": {}, "status": "complete"}
        site = {"url": "https://northwind.example", "final_url": "https://northwind.example", "reachable": True, "pages": [], "emails": []}
        with patch("outreach_workflows.find_lead_by_website", return_value=existing), \
             patch("outreach_workflows.update_lead_fields") as update, \
             patch("outreach_workflows._lead", return_value=existing):
            _save_analysis(site, result)
        saved = update.call_args.args[1]["ai_analysis"]
        self.assertEqual(saved["manual_override"]["decision"], "relevant")
        self.assertEqual(saved["historical_analyses"][0]["decision"], "not_relevant")
        self.assertEqual(update.call_args.args[1]["lead_status"], "QUALIFIED")

    def test_legacy_analysis_remains_readable_but_cannot_pass_new_email_gate(self):
        legacy = _analysis({"ai_analysis": {
            "workflow": "website", "decision": "relevant", "company_name": "Legacy Studio",
            "business_type": "Architecture", "services_offered": ["Design"],
            "site": {"url": "https://legacy.example", "reachable": True, "contacts": {"emails": [], "phones": []}},
        }})
        self.assertEqual(legacy["workflow"], "business_research_intelligence")
        self.assertEqual(legacy["research"]["business_identity"]["business_name"], "Legacy Studio")
        self.assertEqual(legacy["status"], "legacy")
        self.assertFalse(_stages_complete(legacy))

    def test_incomplete_reanalysis_does_not_overwrite_existing_lead_classification(self):
        import json

        existing = {"id": 8, "email_sent": 0, "lead_status": "CUSTOM_REVIEW", "ai_analysis": json.dumps({
            "workflow": "website", "decision": "relevant",
        })}
        result = {"research": {"business_identity": {}, "business_understanding": {}},
                  "opportunities": None, "prospect_assessment": None,
                  "stages": {"prompt1_research": {"status": "failed"}}, "status": "incomplete", "error": "Prompt 1 failed"}
        site = {"url": "https://legacy.example", "final_url": "https://legacy.example", "reachable": False,
                "error": "HTTP 502", "pages": [], "emails": []}
        with patch("outreach_workflows.find_lead_by_website", return_value=existing), \
             patch("outreach_workflows.update_lead_fields") as update, \
             patch("outreach_workflows._lead", return_value=existing):
            _save_analysis(site, result)
        fields = update.call_args.args[1]
        self.assertNotIn("lead_status", fields)
        self.assertEqual(fields["ai_analysis"]["manual_override"], None)


if __name__ == "__main__":
    unittest.main()
