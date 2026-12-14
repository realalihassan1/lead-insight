"""Orchestrate the single Prompt 1 -> independent Prompt 2 -> Prompt 3 flow."""

import logging

from ai import business_opportunities, business_research, prospect_assessment


logger = logging.getLogger(__name__)


def run(client, site, business_info=None, user_notes="", *, attempts=2):
    stages = {}
    prompt1 = business_research.run_stage(client, site, business_info, user_notes, attempts=attempts)
    stages["prompt1_research"] = {key: prompt1[key] for key in ("status", "attempts", "error")}
    logger.info("Prompt 1 research status=%s attempts=%s", prompt1["status"], prompt1["attempts"])
    research = prompt1["result"]
    if prompt1["status"] != "succeeded":
        logger.warning("Prompt 2 and Prompt 3 blocked because Prompt 1 failed: %s", prompt1["error"])
        stages["prompt2_website_digital"] = {"status": "blocked", "attempts": 0, "error": "Prompt 1 research failed."}
        stages["prompt2_automation"] = {"status": "blocked", "attempts": 0, "error": "Prompt 1 research failed."}
        stages["prompt3_prospect_assessment"] = {"status": "blocked", "attempts": 0, "error": "Required research is incomplete."}
        return {"research": research, "opportunities": None, "prospect_assessment": None, "stages": stages,
                "status": "incomplete", "error": prompt1["error"]}

    website = business_opportunities.assess_one(client, "website_digital", research, site, attempts=attempts)
    stages["prompt2_website_digital"] = {key: website[key] for key in ("status", "attempts", "error")}
    logger.info("Prompt 2 website/digital status=%s attempts=%s", website["status"], website["attempts"])
    automation = business_opportunities.assess_one(client, "automation", research, site, attempts=attempts)
    stages["prompt2_automation"] = {key: automation[key] for key in ("status", "attempts", "error")}
    logger.info("Prompt 2 automation status=%s attempts=%s", automation["status"], automation["attempts"])
    opportunities = {"website_digital": website["result"], "automation": automation["result"]}
    p2_complete = all(
        stage["status"] == "succeeded" and stage["result"]["assessment_status"] == "complete"
        for stage in (website, automation)
    )
    if not p2_complete:
        logger.warning("Prompt 3 blocked because Prompt 2 stages are incomplete: digital=%s automation=%s",
                       website["status"], automation["status"])
        stages["prompt3_prospect_assessment"] = {
            "status": "blocked", "attempts": 0,
            "error": "Prompt 3 was withheld because one or both independent Prompt 2 assessments did not complete.",
        }
        details = " ".join(x["error"] for x in (website, automation) if x["error"])
        return {"research": research, "opportunities": opportunities, "prospect_assessment": None,
                "stages": stages, "status": "incomplete", "error": details}

    page_sources = {str(page.get("url") or "") for page in site.get("pages", []) if page.get("url")}
    allowed_sources = page_sources | {"Provided business information", "Prompt 1 research",
                                      "Prompt 2 website_digital", "Prompt 2 automation"}
    final = prospect_assessment.assess(client, research, opportunities, allowed_sources, attempts=attempts)
    stages["prompt3_prospect_assessment"] = {key: final[key] for key in ("status", "attempts", "error")}
    status = "complete" if final["status"] == "succeeded" else "incomplete"
    logger.info("Business intelligence pipeline finished with status=%s stages=%s", status, stages)
    return {"research": research, "opportunities": opportunities, "prospect_assessment": final["result"],
            "stages": stages, "status": status, "error": final["error"]}
