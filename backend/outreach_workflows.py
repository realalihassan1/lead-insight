"""
The two manual email workflows. They are separate on purpose:

Website-Based Smart Outreach
    URL -> read the public website -> AI relevance decision with verified
    evidence -> (only if relevant, or if a team member overrides) a
    context-based email draft.

Manual Email Generator
    email address (+ optional details) -> a GENERAL introduction to US
    Archit. No website, no qualification, nothing assumed about the
    recipient.

Both reuse the existing data instead of parallel systems:
* the company / address is one row in `leads` (found again by website
  domain or email address, never duplicated), so the do-not-email list,
  contact history and "already emailed" checks keep working;
* the email is a normal row in `email_drafts` (edit, regenerate, preview,
  send exactly like campaign emails), in the standing campaign of its
  workflow (WEBSITE-OUTREACH or MANUAL-EMAILS).

The AI qualification (decision) is stored on the lead (ai_analysis) and is
independent of the email status (draft status). A manual override is
stored next to the AI's decision, never instead of it.
"""

import json
import uuid

import outreach
from ai import business_intelligence, service_knowledge
from ai.email_generator import MANUAL_PURPOSES, TONES
from ai.recipient_strategy import suggest_from_evidence
from database import outreach_db as odb
from database.db import (
    find_lead_by_email,
    find_lead_by_website,
    get_by_ids,
    get_website_analyzed,
    insert_lead,
    site_key,
    update_lead_fields,
)
from enrichment.email_verifier import validate
from mailer import accounts
from outreach import OutreachError
from scraper import website_analyzer
from utils.helpers import now_iso

LEAD_STATUS = {"suitable": "QUALIFIED", "not_suitable": "REJECTED", "needs_review": "REVIEW"}


def _lead(lead_id):
    rows = get_by_ids([int(lead_id)])
    if not rows:
        raise LookupError("Lead not found.")
    return rows[0]


def _analysis(lead):
    a = lead.get("ai_analysis")
    if isinstance(a, str):
        try:
            a = json.loads(a or "{}")
        except ValueError:
            a = {}
    if not isinstance(a, dict) or a.get("workflow") not in {"website", "business_research_intelligence"}:
        raise OutreachError("This company has not been analysed with Website-Based Smart Outreach.")
    if a.get("workflow") == "business_research_intelligence":
        return a
    # Historical analyses are retained and adapted for display. They are not
    # treated as if Prompt 2/3 had run, so new email drafts still need a fresh
    # complete assessment.
    site = a.get("site") or {}
    status = "available" if site.get("reachable") else "inaccessible" if site.get("url") else "unknown"
    research = {
        "business_identity": {"business_name": a.get("company_name", ""), "industry": a.get("business_type", ""),
                              "business_model": "", "location": "", "website_status": status},
        "business_understanding": {"description": a.get("explanation", ""), "main_services": a.get("services_offered", []),
                                   "target_customers": [a.get("target_customers")] if a.get("target_customers") else [], "service_area": []},
        "digital_presence": {"website_url": site.get("final_url") or site.get("url", ""), "website_features": [],
                             "customer_interaction_features": [], "observed_limitations": []},
        "technology_research": {"observable_processes": [], "potential_technology_opportunities": [],
                                 "unknown_information": [a.get("missing_information")] if a.get("missing_information") else []},
        "evidence": [{"finding": item.get("quote", ""), "source": item.get("url", ""), "evidence_type": "verified_fact"}
                     for item in a.get("evidence", []) if isinstance(item, dict) and item.get("quote")],
        "research_quality": {"confidence": a.get("confidence", "low"), "missing_information": [],
                             "research_complete": bool(site.get("reachable") and a.get("confidence") in {"high", "medium"})},
    }
    legacy_suitability = {"relevant": "suitable", "not_relevant": "not_suitable"}.get(a.get("decision"), "needs_review")
    services = []
    if a.get("recommended_service_id"):
        services.append({"service_id": str(a["recommended_service_id"]), "reason": a.get("service_fit_reason", ""),
                         "supporting_opportunities": []})
    return {
        "workflow": "business_research_intelligence", "version": 0, "analyzed_at": a.get("analyzed_at", ""),
        "site": site, "research": research, "opportunities": None,
        "prospect_assessment": {"prospect_suitability": legacy_suitability, "suitability_score": 0,
                                "rationale": a.get("explanation", ""), "opportunity_assessments": [],
                                "selected_services": services, "unknowns": [], "decision_evidence": research["evidence"],
                                "research_complete": False},
        "stages": {"prompt1_research": {"status": "legacy", "attempts": 0, "error": "Historical analysis; Prompts 2 and 3 have not run."},
                   "prompt2_website_digital": {"status": "legacy", "attempts": 0, "error": ""},
                   "prompt2_automation": {"status": "legacy", "attempts": 0, "error": ""},
                   "prompt3_prospect_assessment": {"status": "legacy", "attempts": 0, "error": ""}},
        "status": "legacy", "error": "", "manual_override": a.get("override"), "legacy_analysis": a,
        "user_notes": a.get("user_notes", ""),
    }


def _check_tone(tone):
    if tone and tone not in TONES:
        raise OutreachError(f"Tone must be one of: {', '.join(TONES)}.")
    return tone or ""


def _check_email(email):
    e = str(email or "").strip().lower()
    if validate(e) != "VALID":
        raise OutreachError("Enter a valid recipient email address (name@company.com).")
    domain = e.split("@", 1)[1]
    if domain in outreach.PLACEHOLDER_DOMAINS:
        raise OutreachError(f"{e} looks like a placeholder address, not a real recipient.")
    sup = odb.is_suppressed(e)
    if sup:
        raise OutreachError(f"{e} is on the do-not-email list ({sup['value']}).")
    return e


def _check_service(service_id, required=False):
    sid = str(service_id or "").strip()
    if not sid:
        if required:
            raise OutreachError("Choose the ONEXA service to offer.")
        return "", ""
    s = service_knowledge.get(sid)
    if not s:
        raise OutreachError("Unknown service.")
    return sid, s["category"]


def _account(sender_account_id):
    if sender_account_id:
        accounts.get_account(int(sender_account_id), with_events=False)  # raises if unknown
        return int(sender_account_id)
    return accounts.default_account_id()


def _open_draft(lead_id):
    d = odb.active_draft_for_lead(lead_id)
    return {"id": d["id"], "status": d["status"]} if d else None


def _business_context(lead):
    if not lead:
        return {}
    location = ", ".join(str(lead.get(key) or "").strip() for key in ("city", "state", "country")
                          if str(lead.get(key) or "").strip())
    return {key: value for key, value in {
        "business_name": lead.get("business_name"), "industry": lead.get("industry"),
        "business_description": lead.get("description"), "location": location,
        "email": lead.get("email"), "phone": lead.get("phone"), "website": lead.get("website"),
        "directory_source": lead.get("source"),
    }.items() if str(value or "").strip()}


def _public_result(lead, wrapper):
    return {
        "lead": lead,
        "analysis": wrapper.get("research", {}),
        "intelligence": {key: wrapper.get(key) for key in (
            "version", "opportunities", "prospect_assessment", "stages", "status", "error", "manual_override", "legacy_analysis"
        )},
        "site": wrapper.get("site", {}),
        "analyzed_at": wrapper.get("analyzed_at", ""),
        "open_draft": _open_draft(lead["id"]),
    }


def _site_metadata(site):
    return {
        "url": site.get("url", ""), "final_url": site.get("final_url") or site.get("url", ""),
        "reachable": bool(site.get("reachable")), "fetch_error": site.get("error", ""),
        "pages": [{"url": page.get("url", ""), "title": page.get("title", "")} for page in site.get("pages", [])],
        "failed_pages": site.get("failed_pages", []), "text_chars": site.get("text_chars", 0),
        "contacts": {"emails": site.get("emails", []), "phones": site.get("phones", [])},
    }


# ============================================================
# WEBSITE-BASED SMART OUTREACH
# ============================================================

def analyze_website(url, notes="", ai_factory=None, session=None):
    """Fetch a website, run Prompts 1-3, and save the staged analysis."""
    try:
        site = website_analyzer.fetch_site(url, session=session)
    except website_analyzer.UrlError as e:
        raise OutreachError(str(e))
    existing = find_lead_by_website(site.get("final_url")) or find_lead_by_website(site.get("url"))
    result = business_intelligence.run(outreach._ai_client(ai_factory), site, _business_context(existing), notes)
    lead = _save_analysis(site, result, _business_context(existing), notes)
    return _public_result(lead, _analysis(lead))


def analyze_websites(urls, ai_factory=None, session_factory=None):
    """Analyze many submitted URLs independently; one bad site never aborts the batch."""
    results, seen = [], set()
    for raw in urls:
        raw = str(raw or "").strip()
        try:
            normalized = website_analyzer.normalize_url(raw)
        except website_analyzer.UrlError:
            normalized = str(raw or "").strip()
        key = site_key(normalized) or normalized.strip().lower()
        try:
            if key in seen:
                results.append({"url": normalized, "status": "duplicate", "error": "Duplicate website URL in this batch."})
                continue
            seen.add(key)
            session = session_factory() if session_factory else None
            try:
                site = website_analyzer.fetch_site(normalized, session=session)
            finally:
                if session is not None:
                    session.close()
            existing = find_lead_by_website(site.get("final_url")) or find_lead_by_website(site.get("url"))
            intelligence = business_intelligence.run(outreach._ai_client(ai_factory), site, _business_context(existing))
            lead = _save_analysis(site, intelligence, _business_context(existing))
            result = _public_result(lead, _analysis(lead))
            results.append({"url": normalized, "status": "ok" if intelligence["status"] == "complete" else "review", **result})
        except website_analyzer.UrlError as exc:
            results.append({"url": raw, "status": "error", "error": str(exc)})
        except Exception as exc:  # independent websites should fail independently
            results.append({"url": raw, "status": "error", "error": str(exc)[:300] or type(exc).__name__})
    return {"results": results, "total": len(results),
            "completed": sum(1 for r in results if r.get("status") == "ok"),
            "needs_review": sum(1 for r in results if r.get("status") == "review")}


def process_website_batch(urls, *, source="manual", source_lead_ids=None, original_sources=None, source_campaign_ids=None, source_statuses=None, progress=None, batch_id=None):
    """Process websites independently; directory imports also get real relevance assessment."""
    from scraper.website_analyzer import fetch_sites
    import threading

    def progress_state(done, row):
        if progress:
            current = sum(item is not None for item in results)
            if isinstance(row, dict):
                progress(current, len(normalized_urls),
                         f"{current}/{len(normalized_urls)} processed · {sum(bool(x and x.get('status') == 'QUALIFIED') for x in results)} qualified · {sum(bool(x and x.get('status') == 'REVIEW') for x in results)} need review · {sum(bool(x and x.get('status') in ('NO_EMAIL', 'FAILED')) for x in results)} no email/failed")

    normalized_urls = []
    source_ids = []
    original_values = []
    seen = set()
    incoming_ids = list(source_lead_ids or [])
    incoming_sources = list(original_sources or [])
    incoming_campaigns = list(source_campaign_ids or [])
    incoming_statuses = list(source_statuses or [])
    source_campaigns = []
    saved_statuses = []
    for input_index, raw in enumerate(urls):
        try:
            normalized = website_analyzer.normalize_url(raw)
        except website_analyzer.UrlError:
            normalized = str(raw or "").strip()
        key = site_key(normalized) or normalized.strip().lower()
        if key not in seen:
            seen.add(key)
            normalized_urls.append(normalized)
            source_ids.append(incoming_ids[input_index] if input_index < len(incoming_ids) else None)
            original_values.append(incoming_sources[input_index] if input_index < len(incoming_sources) else str(raw or ""))
            source_campaigns.append(incoming_campaigns[input_index] if input_index < len(incoming_campaigns) else "")
            saved_statuses.append(incoming_statuses[input_index] if input_index < len(incoming_statuses) else "")
    batch_id = batch_id or uuid.uuid4().hex[:16]
    odb.create_website_batch(batch_id, normalized_urls, source, source_ids, original_values, source_campaigns, saved_statuses)
    results = [None] * len(normalized_urls)
    position_lookup = {}
    valid_urls = []
    result_lock = threading.Lock()
    processed = 0

    def on_site_complete(current, total, site):
        nonlocal processed
        index = position_lookup.get(site.get("url"))
        if index is None:
            return
        if not site.get("reachable"):
            row = {"url": normalized_urls[index], "status": "FAILED", "error": site.get("error") or "The website could not be opened."}
            odb.update_website_batch_item(batch_id, index, status="FAILED", error=row["error"])
            if source_ids[index] is not None:
                try:
                    lead = _lead(source_ids[index])
                    context = _business_context(lead)
                    intelligence = business_intelligence.run(outreach._ai_client(), site, context)
                    saved = _save_analysis(site, intelligence, context, existing_lead=lead)
                    row.update({"lead": saved, "analysis": intelligence["research"], "intelligence": intelligence})
                except Exception:
                    pass
        else:
            emails = website_analyzer.clean_emails(site.get("emails") or [])
            site["emails"] = list(dict.fromkeys(emails))
            existing = _lead(source_ids[index]) if source_ids[index] is not None else (
                find_lead_by_website(site.get("final_url")) or find_lead_by_website(site.get("url")))
            context = _business_context(existing)
            intelligence = business_intelligence.run(outreach._ai_client(), site, context)
            lead = _save_analysis(site, intelligence, context, existing_lead=existing)
            if intelligence.get("status") != "complete":
                status = "REVIEW"
            elif _effective_suitability(_analysis(lead)) == "suitable":
                status = "QUALIFIED" if lead.get("email") else "NO_EMAIL"
            elif _effective_suitability(_analysis(lead)) == "not_suitable":
                status = "REJECTED"
            else:
                status = "REVIEW"
            row = {"url": normalized_urls[index], "status": status, "lead": lead,
                   "analysis": intelligence["research"], "intelligence": intelligence,
                   "open_draft": _open_draft(lead["id"])}
            odb.update_website_batch_item(batch_id, index, status=status, lead_id=lead["id"], email=lead.get("email", ""))
        with result_lock:
            results[index] = row
            processed += 1
            progress_state(processed, row)

    for index, raw in enumerate(normalized_urls):
        try:
            valid_urls.append((index, website_analyzer.normalize_url(raw)))
        except website_analyzer.UrlError as exc:
            row = {"url": raw, "status": "FAILED", "error": str(exc)}
            with result_lock:
                results[index] = row
                odb.update_website_batch_item(batch_id, index, status="FAILED", error=row["error"])
                processed += 1
                progress_state(processed, row)

    for index, url in valid_urls:
        position_lookup[url] = index
    def site_progress(_current, _total, site):
        on_site_complete(_current, _total, site)
    sites = website_analyzer.fetch_sites([url for _, url in valid_urls], progress=site_progress)
    # Defensive completion: guarantees a persisted terminal state if a fetch worker failed before callback.
    for i, row in enumerate(results):
        if row is None:
            site_position = next((j for j, (original_index, _url) in enumerate(valid_urls) if original_index == i), None)
            site = (sites[site_position] if site_position is not None and site_position < len(sites) else None) or {"error": "Website processing failed."}
            row = {"url": normalized_urls[i], "status": "FAILED", "error": site.get("error", "Website processing failed.")}
            results[i] = row
            odb.update_website_batch_item(batch_id, i, status="FAILED", error=row["error"])
    return {"batch_id": batch_id, "results": results, "total": len(results),
            "processed": sum(r is not None for r in results),
            "qualified": sum(bool(r and r.get("status") == "QUALIFIED") for r in results),
            "no_email": sum(bool(r and r.get("status") == "NO_EMAIL") for r in results),
            "rejected": sum(bool(r and r.get("status") == "REJECTED") for r in results),
            "review": sum(bool(r and r.get("status") == "REVIEW") for r in results),
            "failed": sum(bool(r and r.get("status") == "FAILED") for r in results)}


def _save_analysis(site, result, business_info=None, user_notes="", existing_lead=None):
    lead = existing_lead or find_lead_by_website(site.get("final_url")) or find_lead_by_website(site.get("url"))
    email = (site.get("emails") or [""])[0]
    previous = lead.get("ai_analysis") if lead else None
    if isinstance(previous, str):
        try:
            previous = json.loads(previous or "{}")
        except ValueError:
            previous = {}
    historical = list(previous.get("historical_analyses") or []) if isinstance(previous, dict) else []
    if isinstance(previous, dict) and previous:
        current = {key: value for key, value in previous.items() if key != "historical_analyses"}
        historical.append(current)
    old_override = None
    if isinstance(previous, dict):
        old_override = previous.get("manual_override")
        if not old_override and previous.get("workflow") == "website":
            old_override = previous.get("override")
    wrapper = {
        "workflow": "business_research_intelligence",
        "version": 1,
        "analyzed_at": now_iso(),
        "site": _site_metadata(site),
        "research": result.get("research") or {},
        "opportunities": result.get("opportunities"),
        "prospect_assessment": result.get("prospect_assessment"),
        "stages": result.get("stages") or {},
        "status": result.get("status", "incomplete"),
        "error": result.get("error", ""),
        "manual_override": old_override,
        "user_notes": str(user_notes or "").strip()[:2000],
        "historical_analyses": historical,
    }
    assessment = wrapper.get("prospect_assessment") or {}
    suitability = assessment.get("prospect_suitability") if wrapper["status"] == "complete" else None
    overridden_suitability = {"relevant": "suitable", "not_relevant": "not_suitable"}.get((old_override or {}).get("decision"))
    lead_status = None
    if wrapper["status"] == "complete":
        lead_status = LEAD_STATUS.get(overridden_suitability or suitability, "REVIEW")
    elif overridden_suitability:
        # A human override is an explicit decision; otherwise incomplete new
        # research must not erase an existing lead classification.
        lead_status = LEAD_STATUS[overridden_suitability]
    elif lead is None:
        lead_status = "REVIEW"
    fields = {"ai_analysis": wrapper}
    if wrapper["status"] == "complete" and suitability:
        fields["fit_reason"] = str(assessment.get("rationale") or "")[:500]

    if lead is None:
        info = wrapper["research"].get("business_identity", {})
        business = wrapper["research"].get("business_understanding", {})
        new_id = insert_lead({
            **fields,
            "business_name": info.get("business_name") or site_key(site.get("final_url") or site.get("url")),
            "website": site.get("final_url") or site.get("url"),
            "industry": info.get("industry", ""),
            "services": ", ".join(business.get("main_services", []))[:1000],
            "email": email,
            "email_status": validate(email),
            "phone": (site.get("phones") or [""])[0],
            "source": "Website Outreach",
            "lead_status": lead_status or "REVIEW",
            "lead_score": 0,
            "email_sent": 0,
        })
        return _lead(new_id)

    if int(lead.get("email_sent") or 0) != 1 and lead_status:
        fields["lead_status"] = lead_status
    # Fill empty enrichment fields only; do not overwrite user-entered values.
    info = wrapper["research"].get("business_identity", {})
    business = wrapper["research"].get("business_understanding", {})
    for key, value in (("business_name", info.get("business_name")), ("industry", info.get("industry")),
                       ("services", ", ".join(business.get("main_services", []))[:1000]),
                       ("phone", (site.get("phones") or [""])[0])):
        if value and not str(lead.get(key) or "").strip():
            fields[key] = value
    if email and not str(lead.get("email") or "").strip():
        fields.update(email=email, email_status=validate(email))
    update_lead_fields(lead["id"], fields)
    return _lead(lead["id"])


def get_website_lead(lead_id):
    lead = _lead(lead_id)
    return _public_result(lead, _analysis(lead))


def override_decision(lead_id, decision, note=""):
    """
    Record a team member's decision next to the AI's. decision=None removes
    the override and the AI's decision applies again.
    """
    lead = _lead(lead_id)
    a = _analysis(lead)
    if decision in (None, ""):
        a["manual_override"] = None
    else:
        if decision not in ("relevant", "not_relevant"):
            raise OutreachError("Override must be 'relevant' or 'not_relevant'.")
        note = str(note or "").strip()
        if len(note) < 3:
            raise OutreachError("Add a short reason for the override (for example what you know about the company).")
        a["manual_override"] = {"decision": decision, "note": note[:500], "at": now_iso(), "by": "team member"}
    fields = {"ai_analysis": a}
    if int(lead.get("email_sent") or 0) != 1 and _stages_complete(a):
        mapped = {"relevant": "suitable", "not_relevant": "not_suitable"}.get(decision)
        fields["lead_status"] = LEAD_STATUS.get(mapped or _effective_suitability(a), "REVIEW")
    update_lead_fields(lead["id"], fields)
    return get_website_lead(lead["id"])


def _snapshot(a):
    """Keep research, opportunity analysis, and decision evidence with each draft."""
    return {key: a.get(key) for key in ("research", "opportunities", "prospect_assessment", "manual_override", "analyzed_at")}


def _stages_complete(a):
    if not isinstance(a, dict) or a.get("workflow") != "business_research_intelligence" or a.get("status") != "complete":
        return False
    stages = a.get("stages") or {}
    required = ("prompt1_research", "prompt2_website_digital", "prompt2_automation", "prompt3_prospect_assessment")
    return all((stages.get(name) or {}).get("status") == "succeeded" for name in required)


def _effective_suitability(a):
    manual = (a.get("manual_override") or {}).get("decision")
    if manual in {"relevant", "not_relevant"}:
        return {"relevant": "suitable", "not_relevant": "not_suitable"}[manual]
    return (a.get("prospect_assessment") or {}).get("prospect_suitability")


def _recommended_service_id(a):
    selected = (a.get("prospect_assessment") or {}).get("selected_services") or []
    if not selected or not selected[0].get("service_id"):
        return ""
    sid = str(selected[0]["service_id"])
    return sid if service_knowledge.get(sid) else ""


def create_website_draft(lead_id, recipient_email, service_id=None, tone="", instructions="",
                         sender_account_id=None, ai_factory=None):
    lead = _lead(lead_id)
    a = _analysis(lead)
    if not _stages_complete(a):
        detail = a.get("error") or "One or more research stages are incomplete."
        raise OutreachError(f"Email generation is blocked until Prompt 1, both Prompt 2 assessments, and Prompt 3 complete. {detail}")
    effective = _effective_suitability(a)
    if effective != "suitable":
        raise OutreachError("Prompt 3 did not mark this business suitable. Review the evidence or save a manual suitability decision before drafting.")
    email = _check_email(recipient_email)
    sid, category = _check_service(service_id or _recommended_service_id(a))
    tone = _check_tone(tone)
    account_id = _account(sender_account_id)

    existing = odb.active_draft_for_lead(lead["id"])
    if existing:
        return {"draft": outreach.get_draft(existing["id"]), "existing": True}

    if not str(lead.get("email") or "").strip():
        update_lead_fields(lead["id"], {"email": email, "email_status": validate(email)})
        lead = _lead(lead["id"])

    instructions = str(instructions or "").strip()[:1000]
    history = odb.contact_history([email]).get(email)
    ctx = {
        "kind": "website",
        "website": _snapshot(a),
        "tone": tone,
        "instructions": instructions,
        "prospect_suitability": effective,
        "fit_reason": (a.get("prospect_assessment") or {}).get("rationale", ""),
        "proposal_category": category,
        "industry": (a.get("research") or {}).get("business_identity", {}).get("industry", ""),
        "contact_history": history,
    }
    rtype, evidence = suggest_from_evidence(email, lead.get("job_title"))
    ctx.update(recipient_type_source="rule" if rtype else "default", recipient_type_evidence=evidence)
    subject, body, source, ai_error = outreach.build_content(
        lead, rtype or "general", sid, account_id, outreach._ai_client(ai_factory), None, instructions,
        kind="website", ctx=ctx, tone=tone, recipient_email=email)
    draft = outreach.new_draft({
        "lead_id": lead["id"],
        "recipient_email": email,
        "recipient_name": outreach.recipient_name(lead),
        "business_name": a.get("company_name") or lead.get("business_name", ""),
        "website": lead.get("website") or "",
        "recipient_type": rtype or "general",
        "proposal_id": sid,
        "proposal_category": category,
        "sender_account_id": account_id,
        "campaign_id": odb.standing_campaign("website")["id"],
        "generated_subject": subject,
        "generated_body": body,
        "subject": subject,
        "body": body,
        "source": source,
        "error": ai_error,
        "context": ctx,
    })
    return {"draft": outreach.get_draft(draft["id"]), "existing": False}


def create_verified_website_draft(lead_id, tone="", instructions="", sender_account_id=None, ai_factory=None, service_id=None):
    """Bulk helper: use only a website-found address validated as VALID."""
    lead = _lead(lead_id)
    a = _analysis(lead)
    if not _stages_complete(a):
        raise OutreachError("Website research and all opportunity/suitability stages must complete before email drafting.")
    if _effective_suitability(a) != "suitable":
        raise OutreachError("Prompt 3 has not marked this business suitable for outreach.")
    raw_email = str(lead.get("email") or "").strip().lower()
    if not raw_email or str(lead.get("email_status") or "").upper() not in ("VALID", "VERIFIED"):
        raise OutreachError("No verified website email address is available.")
    email = _check_email(raw_email)
    return create_website_draft(lead_id, email, service_id or _recommended_service_id(a), tone,
                                instructions, sender_account_id, ai_factory)


def create_verified_website_drafts_batch(lead_ids, tone="", instructions="", sender_account_id=None, service_id=None):
    """Create one standard reviewable draft per eligible lead; isolate errors per row."""
    if len(lead_ids) > 50:
        raise OutreachError("At most 50 websites can be drafted in one batch.")
    tone = _check_tone(tone)
    results, seen = [], set()
    for lead_id in lead_ids:
        try:
            lid = int(lead_id)
            if lid in seen:
                results.append({"lead_id": lid, "status": "skipped", "reason": "Duplicate lead selection."})
                continue
            seen.add(lid)
            lead = _lead(lid)
            batch_analysis = _analysis(lead)
            batch_email = str(lead.get("email") or "").strip().lower()
            email_error = ""
            if not batch_email or str(lead.get("email_status") or "").upper() not in ("VALID", "VERIFIED"):
                email_error = "No verified website email address is available."
            else:
                try:
                    _check_email(batch_email)
                except OutreachError as exc:
                    email_error = str(exc)
            if not _stages_complete(batch_analysis):
                results.append({"lead_id": lid, "status": "skipped", "reason": "Research and all opportunity/suitability stages must complete before email drafting."})
                continue
            if _effective_suitability(batch_analysis) != "suitable":
                results.append({"lead_id": lid, "status": "skipped", "reason": "Prompt 3 has not marked this business suitable for outreach."})
                continue
            if email_error:
                results.append({"lead_id": lid, "status": "skipped", "reason": email_error})
                continue
            existing = odb.active_draft_for_lead(lid)
            if existing:
                if existing.get("source") in ("ai", "template") and (existing.get("context") or {}).get("kind") == "website":
                    results.append({"lead_id": lid, "status": "existing", "draft": outreach.get_draft(existing["id"])})
                else:
                    results.append({"lead_id": lid, "status": "skipped", "reason": "This lead already has an active draft from another workflow."})
                continue
            result = create_verified_website_draft(lid, tone, instructions, sender_account_id, service_id=service_id)
            results.append({"lead_id": lid, "status": "existing" if result["existing"] else "created",
                            "draft": result["draft"]})
        except Exception as exc:  # continue to other selected websites
            results.append({"lead_id": lead_id, "status": "skipped", "reason": str(exc)[:400]})
    return {"results": results,
            "created": sum(r["status"] == "created" for r in results),
            "existing": sum(r["status"] == "existing" for r in results),
            "skipped": sum(r["status"] == "skipped" for r in results)}


def recent_website(limit=50):
    out = []
    for lead in get_website_analyzed(limit):
        try:
            a = _analysis(lead)
        except OutreachError:
            continue
        out.append({
            "lead_id": lead["id"],
            "business_name": lead.get("business_name", ""),
            "website": lead.get("website", ""),
            "email": lead.get("email", ""),
            "decision": (a.get("prospect_assessment") or {}).get("prospect_suitability", "needs_review"),
            "effective_decision": _effective_suitability(a) or "needs_review",
            "overridden": bool(a.get("manual_override")),
            "recommended_service": _recommended_service_id(a),
            "stage_status": a.get("status", "incomplete"),
            "analyzed_at": a.get("analyzed_at"),
            "email_sent": int(lead.get("email_sent") or 0),
            "open_draft": _open_draft(lead["id"]),
        })
    return out


# ============================================================
# MANUAL EMAIL GENERATOR
# ============================================================

def create_manual_draft(data, ai_factory=None):
    """
    data: email (required), name, company, industry, notes, service_id,
    purpose, tone, instructions, sender_account_id.
    """
    email = _check_email(data.get("email"))
    sid, category = _check_service(data.get("service_id"))
    tone = _check_tone(data.get("tone"))
    purpose = data.get("purpose") or "introduction"
    if purpose not in MANUAL_PURPOSES:
        raise OutreachError(f"Purpose must be one of: {', '.join(MANUAL_PURPOSES)}.")
    account_id = _account(data.get("sender_account_id"))
    known = {k: str(data.get(k) or "").strip()[:limit] for k, limit in
             (("name", 100), ("company", 120), ("industry", 120), ("notes", 1000))}

    lead = find_lead_by_email(email)
    if lead is None:
        lead = _lead(insert_lead({
            "business_name": known["company"],
            "contact_name": known["name"],
            "industry": known["industry"],
            "email": email,
            "email_status": "VALID",
            "source": "Manual email",
            "lead_status": "NEW",  # never "qualified": nothing was assessed
            "lead_score": 0,
            "email_sent": 0,
        }))
    else:
        fill = {k: v for k, v in (("contact_name", known["name"]), ("business_name", known["company"]),
                                   ("industry", known["industry"])) if v and not str(lead.get(k) or "").strip()}
        if fill:
            update_lead_fields(lead["id"], fill)
            lead = _lead(lead["id"])

    existing = odb.active_draft_for_lead(lead["id"])
    if existing:
        return {"draft": outreach.get_draft(existing["id"]), "existing": True}

    instructions = str(data.get("instructions") or "").strip()[:1000]
    history = odb.contact_history([email]).get(email)
    ctx = {
        "kind": "manual",
        "manual": {**known, "purpose": purpose},
        "tone": tone,
        "instructions": instructions,
        "proposal_category": category,
        "contact_history": history,
        "contact_name": known["name"],
    }
    rtype, evidence = suggest_from_evidence(email)
    ctx.update(recipient_type_source="rule" if rtype else "default", recipient_type_evidence=evidence)
    greet = {"contact_name": known["name"], "business_name": known["company"]}
    subject, body, source, ai_error = outreach.build_content(
        greet, rtype or "general", sid, account_id, outreach._ai_client(ai_factory), None, instructions,
        kind="manual", ctx=ctx, tone=tone, recipient_email=email)
    draft = outreach.new_draft({
        "lead_id": lead["id"],
        "recipient_email": email,
        "recipient_name": outreach.recipient_name(greet),
        "business_name": known["company"],
        "website": "",
        "recipient_type": rtype or "general",
        "proposal_id": sid,
        "proposal_category": category,
        "sender_account_id": account_id,
        "campaign_id": odb.standing_campaign("manual")["id"],
        "generated_subject": subject,
        "generated_body": body,
        "subject": subject,
        "body": body,
        "source": source,
        "error": ai_error,
        "context": ctx,
    })
    return {"draft": outreach.get_draft(draft["id"]), "existing": False}


def recent_manual(limit=50):
    return outreach.list_drafts(campaign_id=odb.STANDING_CAMPAIGNS["manual"][0])[:limit]
