import unittest
from unittest.mock import patch
import json

from ai import business_intelligence
from ai import service_knowledge
from ai.email_generator import build_website_prompt


class BusinessIntelligencePipelineTests(unittest.TestCase):
    def setUp(self):
        self.research = {
            "business_identity": {"business_name": "Northwind"},
            "research_quality": {"research_complete": True},
        }
        self.site = {"reachable": True, "pages": [{"url": "https://northwind.example/contact"}]}
        self.completed = {"assessment_status": "complete", "opportunities": []}

    def test_prompt3_is_blocked_if_prompt1_fails(self):
        failed = {"result": self.research, "status": "failed", "attempts": 2, "error": "malformed response"}
        with patch.object(business_intelligence.business_research, "run_stage", return_value=failed), \
             patch.object(business_intelligence.prospect_assessment, "assess") as prompt3:
            result = business_intelligence.run(object(), self.site)
        prompt3.assert_not_called()
        self.assertIsNone(result["prospect_assessment"])
        self.assertEqual(result["stages"]["prompt3_prospect_assessment"]["status"], "blocked")

    def test_both_prompt2_assessments_run_independently_and_failure_blocks_prompt3(self):
        good = {"result": self.completed, "status": "succeeded", "attempts": 1, "error": ""}
        bad = {"result": {**self.completed, "assessment_status": "incomplete"}, "status": "failed", "attempts": 2, "error": "site pass failed"}
        with patch.object(business_intelligence.business_research, "run_stage", return_value={"result": self.research, "status": "succeeded", "attempts": 1, "error": ""}), \
             patch.object(business_intelligence.business_opportunities, "assess_one", side_effect=[bad, good]) as prompt2, \
             patch.object(business_intelligence.prospect_assessment, "assess") as prompt3:
            result = business_intelligence.run(object(), self.site)
        self.assertEqual(prompt2.call_count, 2)
        prompt3.assert_not_called()
        self.assertEqual(result["opportunities"]["website_digital"]["assessment_status"], "incomplete")
        self.assertEqual(result["opportunities"]["automation"]["assessment_status"], "complete")

    def test_prompt3_receives_both_prompt2_outputs(self):
        good = {"result": self.completed, "status": "succeeded", "attempts": 1, "error": ""}
        final = {"result": {"prospect_suitability": "needs_review"}, "status": "succeeded", "attempts": 1, "error": ""}
        with patch.object(business_intelligence.business_research, "run_stage", return_value={"result": self.research, "status": "succeeded", "attempts": 1, "error": ""}), \
             patch.object(business_intelligence.business_opportunities, "assess_one", side_effect=[good, good]), \
             patch.object(business_intelligence.prospect_assessment, "assess", return_value=final) as prompt3:
            result = business_intelligence.run(object(), self.site)
        args = prompt3.call_args.args
        self.assertEqual(args[1], self.research)
        self.assertEqual(set(args[2]), {"website_digital", "automation"})
        self.assertEqual(result["status"], "complete")

    def test_no_website_directory_profile_can_complete_all_stages(self):
        service_id = str(service_knowledge.services()[0]["id"])
        research = {
            "business_identity": {"business_name": "Maple Cabinet Works", "industry": "Custom cabinetry",
                                  "business_model": "Fabricator", "location": "Columbus", "website_status": "unavailable"},
            "business_understanding": {"description": "Custom cabinet fabricator.", "main_services": ["Custom cabinet fabrication"],
                                       "target_customers": ["Homeowners"], "service_area": ["Columbus"]},
            "digital_presence": {"website_url": "", "website_features": [], "customer_interaction_features": [], "observed_limitations": []},
            "technology_research": {"observable_processes": [], "potential_technology_opportunities": [], "unknown_information": ["Website features"]},
            "evidence": [{"finding": "Custom cabinet fabrication", "source": "Provided business information", "evidence_type": "verified_fact"}],
            "research_quality": {"confidence": "medium", "missing_information": [], "research_complete": True},
        }
        p2_web = {"assessment_status": "complete", "observable_features": [], "opportunities": [],
                  "limitations": [], "unknowns": ["No official website was supplied for review."]}
        p2_auto = {"assessment_status": "complete", "observable_features": [], "opportunities": [{
            "opportunity": "Job intake workflow", "basis": "A project-based fabricator may benefit from structured job intake.",
            "evidence": [{"finding": "Custom cabinet fabrication", "source": "Prompt 1 research", "evidence_type": "reasonable_possibility"}],
        }], "limitations": [], "unknowns": []}
        p3 = {"prospect_suitability": "suitable", "suitability_score": 72,
              "rationale": "Directory details support a project intake opportunity.",
              "opportunity_assessments": [{"opportunity": "Job intake workflow", "score": 72, "decision": "pursue",
                  "evidence": [{"finding": "Project-based custom fabrication", "source": "Prompt 2 automation", "evidence_type": "reasonable_possibility"}]}],
              "selected_services": [{"service_id": service_id, "reason": "Matches the project intake opportunity.",
                                     "supporting_opportunities": ["Job intake workflow"]}],
              "unknowns": ["The company’s current intake system is unknown."],
              "decision_evidence": [{"finding": "Project-based custom fabrication", "source": "Prompt 2 automation", "evidence_type": "reasonable_possibility"}],
              "research_complete": True}

        class Client:
            def __init__(self):
                self.responses = [research, p2_web, p2_auto, p3]
                self.prompts = []

            def generate(self, prompt):
                self.prompts.append(prompt)
                return json.dumps(self.responses.pop(0))

        client = Client()
        site = {"url": "", "final_url": "", "reachable": False, "pages": [], "emails": [], "phones": []}
        directory = {"business_name": "Maple Cabinet Works", "industry": "Custom cabinetry",
                     "business_description": "Custom cabinet fabrication", "location": "Columbus"}
        result = business_intelligence.run(client, site, directory)
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["research"]["business_identity"]["website_status"], "unavailable")
        self.assertFalse(result["opportunities"]["website_digital"]["opportunities"])
        self.assertEqual(result["prospect_assessment"]["prospect_suitability"], "suitable")
        self.assertEqual(result["prospect_assessment"]["selected_services"][0]["supporting_opportunities"], ["Job intake workflow"])
        self.assertEqual(len(client.prompts), 4)
        selected_service = result["prospect_assessment"]["selected_services"][0]["service_id"]
        email_prompt = build_website_prompt(
            {"research": result["research"], "opportunities": result["opportunities"],
             "prospect_assessment": result["prospect_assessment"]},
            {"business_name": "Maple Cabinet Works", "website": ""},
            {"company": "ONEXA", "name": "Alex", "website": "onexa.example"}, selected_service,
        )
        self.assertIn("Maple Cabinet Works", email_prompt)
        self.assertIn("Job intake workflow", email_prompt)
        self.assertIn("reasonable_possibility", email_prompt)


if __name__ == "__main__":
    unittest.main()
