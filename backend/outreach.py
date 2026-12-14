"""
Review-before-send workflow.

    eligible lead --generate--> AWAITING_REVIEW --approve--> APPROVED --send--> SENT
                                  |  ^   edit / regenerate        |               \\-> FAILED
                                  v  |                            v
                               CANCELLED  <------ cancel ------  (edit returns it to AWAITING_REVIEW)

* With the "auto_approve_drafts" setting (default on), a newly generated
  draft that passes every check goes straight to APPROVED ("Ready to send").
  Drafts with a problem or a warning that needs a human (AI failed,
  possible competitor, a claim the AI shouldn't make...) stay in
  AWAITING_REVIEW ("Needs attention"). Sending always needs an explicit
  confirmation that lists recipient, subject, body and sending account.
* Every draft belongs to a campaign (campaigns table). A bulk campaign is
  created when drafts are generated, with one proposal chosen for all of
  them; the website and manual workflows each use one standing campaign.
* Nothing is sent without an approved draft.
* The generated version (generated_subject / generated_body) is kept next
  to the edited version (subject / body). Editing a draft never changes
  the proposals or the email template.
* Before every send the draft is re-checked (suppression list, previous
  contact, sending account limits) and atomically claimed (APPROVED ->
  SENDING) so it can never be sent twice.
* A draft is marked SENT only after the SMTP server accepted the message.
"""

import json
import re
import time
import traceback
from typing import Callable, Optional

from ai import recipient_strategy
from ai.email_generator import (
    build_manual_prompt,
    build_website_prompt,
    finish,
    general_intro_email,
    generate_email,
    recipient_name,
    template_email,
    TONES,
)
from ai.gemini_client import GeminiClient
from config import app_settings
from config.settings import settings
from database import outreach_db as odb
from database.db import campaign_exists, get_by_ids, log_email, update_lead_fields
from ai import service_knowledge
from leads.discovery import classify_lead, information_confidence, usable_email, website_accessible
from mailer import accounts
from mailer.smtp_sender import SMTPMailer, is_permanent_recipient_error, is_safe_temporary_rejection
from mailer.templates import load_template
from proposal_engine import load_proposals
from utils.helpers import campaign_id, now_iso

PLACEHOLDER_DOMAINS = {"example.com", "example.org", "example.net", "domain.com", "email.com",
                       "yourdomain.com", "test.com", "sentry.io", "wixpress.com"}

# These helpers are used by generation, API validation, and UI details.
_GENERATION_HELPERS = (classify_lead, information_confidence, usable_email, website_accessible)

# Basic RFC-ish syntax check; not a deliverability proof (see the
# email_status / verification distinction in the docs).
_EMAIL_OK = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class OutreachError(ValueError):
    """User-facing validation error."""


def _noop(*a, **k):
    pass


def _proposals_by_id():
    try:
        return {str(p.get("id")): p for p in load_proposals()}
    except Exception:  # noqa: BLE001
        return {}


def _json_list(value):
    if isinstance(value, list):
        return value
    try:
        v = json.loads(value or "[]")
        return v if isinstance(v, list) else []
    except (TypeError, ValueError):
        return []


def _identity_for(account_id):
    ident = app_settings.identity()
    if account_id:
        try:
            acc = accounts.get_account(account_id, with_events=False)
            if acc.get("from_name"):
                ident["name"] = acc["from_name"]
            ident["title"] = acc.get("sender_title") or ""
        except accounts.AccountError:
            pass
    return ident


def _ai_client(ai_factory=None):
    if not settings.gemini_api_key and ai_factory is None:
        return None
    return (ai_factory or GeminiClient)()


def build_content(lead, recipient_type, proposal_id, account_id, ai=None,
                  alternative_of=None, instructions="", *, kind="bulk", ctx=None,
                  tone="", part="all", current=None, recipient_email=None):
    """
    Returns (subject, body, source, ai_error). Falls back to the proposal's
    own wording (or a neutral introduction) when AI is off or fails, so the
    user always gets something to review.

    kind: "bulk" (Campaigns page), "website" (Website-Based Smart Outreach,
    uses ctx["website"]) or "manual" (Manual Email Generator, uses
    ctx["manual"]). part: "all", "subject" or "body".
    """
    s = app_settings.get_all()
    ctx = ctx or {}
    proposal = _proposals_by_id().get(str(proposal_id or ""))
    if proposal and not service_knowledge.get(proposal.get("id")):
        proposal = None
        proposal_id = None
    ident = _identity_for(account_id)
    email = str(recipient_email or lead.get("email") or "").strip().lower()
    history = odb.contact_history([email]).get(email)
    if (ctx or {}).get("discovery_channel"):
        history = None
    extra = "\n".join(x for x in (s["ai_extra_instructions"], instructions) if x)
    if kind == "manual":
        # Greet only with what the user typed, never with stored lead data.
        m = ctx.get("manual") or {}
        lead = {"contact_name": m.get("name", ""), "business_name": m.get("company", "")}

    def fallback():
        if kind == "manual":
            return general_intro_email(recipient_name(lead), ident, proposal_id if service_knowledge.get(proposal_id) else None)
        if ctx.get("discovery_channel") in {"WEBSITE", "EMAIL"}:
            name = str(lead.get("contact_name") or "there").strip()
            business = str(lead.get("business_name") or "your business").strip()
            facts = ctx.get("verified_facts") or []
            observation = str(facts[0])[:160] if facts else f"I came across your business listing in {lead.get('city') or lead.get('state') or lead.get('country') or 'your area'}"
            subject = f"A quick idea for {business}"
            body = (f"Hi {name},\n\n{observation}. I’m reaching out from {ident.get('company') or 'ONEXA'}. "
                    "We do not yet have enough verified context to recommend a specific service. If your team is "
                    "exploring a software, web, AI, or automation goal, would you be open to sharing a little more "
                    "about it so we can assess whether there is a fit?\n\n"
                    f"{ident.get('name') or 'ONEXA Team'}\n{ident.get('company') or 'ONEXA'}")
            return subject, body
        return template_email(lead, load_template(), ident, proposal)

    if ai is not None:
        try:
            if kind == "website":
                prompt = build_website_prompt(
                    ctx.get("website"), lead, ident, proposal_id, history, tone, extra,
                    alternative_of, s["ai_max_words"], part, current, seed=f"{email}{ctx.get('variant_seed', '')}")
                subject, body = finish(ai, prompt, recipient_name(lead), ident, part, current)
            elif kind == "manual":
                m = ctx.get("manual") or {}
                prompt = build_manual_prompt(
                    {**m, "email": email}, ident, proposal_id, tone, m.get("purpose") or "introduction", extra,
                    alternative_of, min(s["ai_max_words"], 150), part, current, seed=f"{email}{ctx.get('variant_seed', '')}")
                subject, body = finish(ai, prompt, recipient_name(lead), ident, part, current)
            elif kind == "listing" and ctx.get("discovery_channel") == "EMAIL":
                facts = "; ".join(str(value) for value in (ctx.get("verified_facts") or []) if value)
                prompt = (f"Write a concise, honest introductory email to {email}. Business: {lead.get('business_name')}. "
                          f"Verified directory facts: {facts or 'limited information available'}. Do not claim to have visited a website. "
                          "Do not invent needs, operations, or problems. Introduce ONEXA only in relevant, modest terms and invite a conversation about future goals.")
                subject = f"Introduction for {lead.get('business_name') or 'your business'}"
                body = finish(ai, prompt, recipient_name(lead), ident, part, current)[1]
            else:
                lines = _json_list(lead.get("proposal_lines")) if proposal and str(lead.get("proposal_id") or "") == str(proposal_id or "") else []
                subject, body = generate_email(
                    ai, lead, identity=ident, recipient_type=recipient_type,
                    proposal=proposal, proposal_lines=lines,
                    prospect_fit=lead.get("prospect_fit") or "uncertain",
                    history=history, alternative_of=alternative_of,
                    instructions=extra, max_words=s["ai_max_words"],
                    tone=tone, part=part, current=current,
                )
            return subject, body, "ai", ""
        except Exception as e:  # noqa: BLE001 - shown to the user in the draft
            subject, body = fallback()
            return subject, body, "template", f"AI generation failed, showing the proposal/template text instead: {e}"[:600]

    subject, body = fallback()
    return subject, body, "template", "" if settings.gemini_api_key else "GEMINI_API_KEY is not set; using proposal/template text."


def _context(lead, rtype, rsource, evidence, proposal_id, history):
    proposal = _proposals_by_id().get(str(proposal_id or ""))
    if proposal and not service_knowledge.get(proposal.get("id")):
        proposal = None
        proposal_id = ""
    return {
        "recipient_type_label": recipient_strategy.label(rtype),
        "recipient_type_source": rsource,
        "recipient_type_evidence": evidence,
        "prospect_fit": lead.get("prospect_fit") or "uncertain",
        "fit_reason": lead.get("fit_reason") or "",
        "proposal_category": proposal.get("category", "") if proposal else "",
        "proposal_lines": _json_list(lead.get("proposal_lines")) if proposal else [],
        "lead_score": lead.get("lead_score"),
        "lead_status": lead.get("lead_status"),
        "industry": lead.get("industry") or "",
        "city": lead.get("city") or "",
        "state": lead.get("state") or "",
        "contact_name": lead.get("contact_name") or "",
        "job_title": lead.get("job_title") or "",
        "contact_history": history,
        "ai_notes": _ai_notes(lead),
    }


def _ai_notes(lead):
    ai = lead.get("ai_analysis")
    if isinstance(ai, str):
        try:
            ai = json.loads(ai)
        except ValueError:
            ai = {}
    if not isinstance(ai, dict) or ai.get("error"):
        return {}
    active_names = {item["category"].casefold() for item in service_knowledge.services()}
    service_name = " ".join(str(ai.get(k) or "") for k in ("recommended_proposal", "proposal_category", "services")).casefold()
    if not active_names or (service_name and not any(name in service_name for name in active_names)):
        return {}
    return {k: ai.get(k) for k in ("relevant", "personalization", "possible_pain_point", "reason") if ai.get(k) is not None}


# ============================================================
# GENERATE
# ============================================================

def generate_drafts(lead_ids, sender_account_id=None, recipient_type=None,
                    progress: Callable = _noop, log: Callable = _noop, ai_factory=None,
                    proposal_id=None, campaign_name="", tone="", campaign_id=None,
                    search_criteria=None, channel=None):
    """
    Create one draft per lead in a new campaign.

    proposal_id: one proposal for the whole campaign (chosen once), or
    None / "auto" to use each lead's own matched proposal.
    """
    s = app_settings.get_all()
    account_id = sender_account_id or accounts.default_account_id()
    if sender_account_id:
        accounts.get_account(sender_account_id, with_events=False)  # raises if unknown
    forced_type = recipient_strategy.normalize_type(recipient_type)
    forced_proposal = None
    if proposal_id and str(proposal_id) != "auto":
        forced_proposal = _proposals_by_id().get(str(proposal_id))
        if not forced_proposal:
            raise OutreachError("Unknown proposal.")
    campaign = odb.get_campaign(campaign_id) if campaign_id else None
    if campaign_id and not campaign:
        raise OutreachError("Campaign no longer exists.")

    leads = get_by_ids([int(i) for i in lead_ids])
    found = {l["id"] for l in leads}
    skipped = [{"lead_id": i, "business": "", "reason": "Lead not found."} for i in lead_ids if int(i) not in found]
    history = odb.contact_history([l.get("email") for l in leads])
    ai = _ai_client(ai_factory)
    if ai is None:
        log("AI is not configured: drafts will use the proposal/template text.")

    created = []
    for i, lead in enumerate(leads, start=1):
        lead["ai_analysis"] = _ai_notes(lead)
        name, email = lead.get("business_name", ""), str(lead.get("email") or "").strip()
        progress(i - 1, len(leads), f"Drafting {i}/{len(leads)}: {name}")

        reason = None
        h = history.get(email.lower(), {"state": "new"})
        already = int(lead.get("email_sent") or 0) == 1 or h["state"] == "previously_contacted"
        if channel != "DISCOVERY" and str(lead.get("lead_status") or "").upper() == "DISCARDED":
            reason = "Lead was discarded. Restore it before writing an email."
        elif not email:
            reason = "No email address."
        elif odb.is_suppressed(email):
            reason = "Address is on the suppression list."
        elif channel and not usable_email(email, status=lead.get("email_status"), verified=str(lead.get("email_status") or "").upper() in {"VALID", "VERIFIED"}):
            reason = "Email is invalid; update or verify it before drafting."
        elif channel == "DISCOVERY" and not usable_email(email, status=lead.get("email_status"), verified=str(lead.get("email_status") or "").upper() in {"VALID", "VERIFIED"}):
            reason = "Email is invalid or unverified; discovery drafts require a verified address."
        elif channel != "DISCOVERY" and already and s["block_previously_contacted"]:
            reason = "This address was already emailed (turn off 'Block previously contacted' in Settings for follow-ups)."
        elif channel != "DISCOVERY" and str(lead.get("email_status") or "").upper() not in ("VALID", "VERIFIED"):
            reason = f"Email status is {lead.get('email_status') or 'UNKNOWN'}."
        else:
            existing = odb.active_draft_for_lead(lead["id"])
            if existing:
                reason = f"Already has an open draft (#{existing['id']}, {existing['status']})."
        lead_channel = channel
        if channel == "DISCOVERY":
            email_status = str(lead.get("email_status") or "").upper()
            # Campaign membership is governed by verified, usable email. Route
            # a lead with an unavailable website as EMAIL rather than dropping it.
            lead_channel = classify_lead(lead, website_accessible=None, email_verified=email_status in {"VALID", "VERIFIED"})["business_lead_type"]
            if lead_channel == "DISCARDED" and usable_email(
                email,
                status=email_status,
                verified=email_status in {"VALID", "VERIFIED"},
            ):
                lead_channel = "WEBSITE" if lead.get("website") else "EMAIL"
        if not reason and channel != "DISCOVERY" and lead_channel in {"WEBSITE", "EMAIL"}:
            email_status = str(lead.get("email_status") or "").upper()
            route = classify_lead(lead, website_accessible=None, email_verified=email_status in {"VALID", "VERIFIED"})
            expected = lead_channel
            if expected != route["business_lead_type"]:
                reason = f"Lead now routes to {route['business_lead_type']}, not {expected}."
        if reason:
            skipped.append({"lead_id": lead["id"], "business": name, "reason": reason})
            log(f"Skipped {name}: {reason}")
            continue

        if campaign is None:
            label = forced_proposal.get("category") if forced_proposal else "Matched proposal per lead"
            campaign = odb.create_campaign(
                campaign_name_from_criteria(search_criteria) or str(campaign_name or "").strip() or f"{label} - {now_iso()[:10]}", "bulk",
                str(proposal_id) if forced_proposal else "", forced_proposal.get("category", "") if forced_proposal else "")
            log(f"Campaign {campaign['id']}: {campaign['name']}")
        claim = odb.claim_draft_generation(lead["id"], campaign["id"])
        if not claim:
            skipped.append({"lead_id": lead["id"], "business": name,
                            "reason": "A draft already exists or another campaign is preparing this lead."})
            log(f"Skipped {name}: a draft already exists or is being prepared by another campaign.")
            continue
        try:
            if forced_type:
                rtype, rsource, evidence = forced_type, "user", "Chosen by you when generating drafts"
                update_lead_fields(lead["id"], {"recipient_type": rtype, "recipient_type_source": "user",
                                                "recipient_type_evidence": evidence})
            elif recipient_strategy.normalize_type(lead.get("recipient_type")):
                rtype = lead["recipient_type"]
                rsource = lead.get("recipient_type_source") or "default"
                evidence = lead.get("recipient_type_evidence") or ""
            else:
                rtype, rsource, evidence = recipient_strategy.decide(lead, lead.get("ai_analysis"), s["default_recipient_type"])
                update_lead_fields(lead["id"], {"recipient_type": rtype, "recipient_type_source": rsource,
                                                "recipient_type_evidence": evidence})
            lead["recipient_type"] = rtype

            active_services = service_knowledge.services()
            active_ids = {str(item["id"]) for item in active_services}
            candidate_id = str(proposal_id) if forced_proposal else str(lead.get("proposal_id") or "")
            if candidate_id and candidate_id not in active_ids:
                log(f"Ignoring legacy service ID {candidate_id} for {name}; selecting only from the active ONEXA catalog.")
                candidate_id = ""
            pid = candidate_id or ""
            category = (
                forced_proposal.get("category", "") if forced_proposal and pid
                else next((item["category"] for item in active_services if str(item["id"]) == pid), "")
            )
            ctx = _context(lead, rtype, rsource, evidence, pid, h)
            ctx.update(kind="bulk", tone=tone or "")
            if lead_channel in {"WEBSITE", "EMAIL"}:
                routing = classify_lead(lead)
                if lead_channel == "WEBSITE":
                    from scraper.website_scraper import WebsiteScraper
                    research = WebsiteScraper().scrape(lead.get("website") or "")
                    if not isinstance(research, dict) or research.get("error"):
                        raise OutreachError("Website research failed; this lead must be reclassified before drafting.")
                    facts = [str(research.get(key))[:500] for key in ("title", "description", "services", "products") if research.get(key)]
                    unknowns = [key for key in ("customers", "business_model", "workflow") if not research.get(key)]
                    ctx.update(kind="website", website=lead.get("website") or "", website_status="accessible", website_research=research)
                    ctx["website_summary"] = "; ".join(facts)
                else:
                    facts = [lead.get(key) for key in ("business_name", "industry", "description", "city", "state", "country", "address") if lead.get(key)]
                    unknowns = [key for key in ("business_model", "products", "customers", "website") if not lead.get(key)]
                    ctx.update(kind="listing", website_status="missing" if not lead.get("website") else "unavailable", website_research={})
                ctx.update(discovery_channel=lead_channel, business_lead_type=lead_channel,
                           information_confidence=information_confidence(lead, facts), verified_facts=facts,
                           inferred_opportunities=[], unknowns=unknowns, contact_history_informational=h)
                if ctx["information_confidence"] == "LOW":
                    ctx["low_information_warning"] = "Limited business information found. Manual review required before sending."
            log(f"Generating draft for {name} -> {email}")
            subject, body, source, ai_error = build_content(lead, rtype, pid, account_id, ai, tone=tone, ctx=ctx)
            draft = new_draft({
                "lead_id": lead["id"],
                "recipient_email": email,
                "recipient_name": recipient_name(lead),
                "business_name": name,
                "website": lead.get("website") or "",
                "recipient_type": rtype,
                "proposal_id": pid,
                "proposal_category": category,
                "sender_account_id": account_id,
                "campaign_id": campaign["id"],
                "generated_subject": subject,
                "generated_body": body,
                "subject": subject,
                "body": body,
                "source": source,
                "error": ai_error,
                "context": ctx,
            })
            created.append(draft["id"])
            if ai_error:
                log(f"  {ai_error}")
        finally:
            odb.release_draft_generation(claim)

    progress(len(leads), len(leads), "Done")
    ready = sum(1 for i in created if odb.get_draft(i)["status"] == odb.APPROVED)
    return {"created": created, "created_count": len(created), "skipped": skipped,
            "ready_count": ready, "needs_attention_count": len(created) - ready,
            "campaign_id": campaign["id"] if campaign else None,
            "campaign_name": campaign["name"] if campaign else None}


def campaign_name_from_criteria(criteria):
    """Format a campaign label from the original search fields without placeholders."""
    if not isinstance(criteria, dict):
        return ""
    parts = [str(criteria.get(key) or "").strip() for key in ("keyword", "state", "county")]
    return " / ".join(part for part in parts if part)


def new_draft(data):
    """Save a freshly generated draft; approve it right away when allowed."""
    draft = odb.create_draft({**data, "status": odb.AWAITING_REVIEW})
    if not (data.get("context") or {}).get("discovery_channel"):
        _auto_approve(draft["id"])
    return odb.get_draft(draft["id"])


def _auto_approve(draft_id):
    """
    AWAITING_REVIEW -> APPROVED when the auto-approve setting is on and the
    draft needs no human attention. Returns True when it was approved.
    """
    if not app_settings.get_all()["auto_approve_drafts"]:
        return False
    d = odb.get_draft(draft_id)
    if not d or d["status"] not in (odb.AWAITING_REVIEW, odb.DRAFT):
        return False
    problems, warnings = check(d)
    if problems or d.get("source") != "ai" or _needs_attention(d, warnings):
        return False
    ctx = dict(d.get("context") or {}, auto_approved=True)
    return odb.update_draft(draft_id, {"status": odb.APPROVED, "approved_at": now_iso(), "context": ctx},
                            only_if_status=(odb.AWAITING_REVIEW, odb.DRAFT))


# ============================================================
# EDIT / REGENERATE / APPROVE / CANCEL
# ============================================================

def _get(draft_id):
    d = odb.get_draft(draft_id)
    if not d:
        raise LookupError("Draft not found.")
    return d


PARTS = ("all", "subject", "body")


def regenerate(draft_id, alternative=False, instructions="", ai_factory=None, part="all", tone=None):
    """
    New AI text for a draft, on the user's request only.

    part="subject" keeps the current body (including the user's edits) and
    writes a new subject; part="body" keeps the subject. The draft's
    service, recipient, campaign and verified context never change here;
    tone and instructions are remembered for the next regeneration.
    """
    d = _get(draft_id)
    if d["status"] not in odb.EDITABLE_STATES:
        raise OutreachError(f"A {d['status'].lower()} draft can't be regenerated.")
    if part not in PARTS:
        raise OutreachError("part must be all, subject or body.")
    ai = _ai_client(ai_factory)
    if ai is None:
        raise OutreachError("AI is not configured (GEMINI_API_KEY is missing).")
    leads = get_by_ids([d["lead_id"]])
    if not leads:
        raise OutreachError("The lead for this draft no longer exists.")
    lead = leads[0]
    lead["recipient_type"] = d["recipient_type"]
    ctx = dict(d.get("context") or {})
    instructions = str(instructions or "").strip()[:1000]
    if tone is not None:
        if tone and tone not in TONES:
            raise OutreachError(f"tone must be one of {', '.join(TONES)}.")
        ctx["tone"] = tone
    ctx["instructions"] = instructions
    ctx["variant_seed"] = int(d.get("variant") or 1) + 1
    current = {"subject": d["subject"], "body": d["body"]}
    prev = current if alternative and part == "all" else None
    subject, body, source, ai_error = build_content(
        lead, d["recipient_type"], d["proposal_id"], d["sender_account_id"], ai, prev, instructions,
        kind=ctx.get("kind", "bulk"), ctx=ctx, tone=ctx.get("tone", ""), part=part, current=current,
        recipient_email=d["recipient_email"])
    if source != "ai":
        raise OutreachError(ai_error or "AI generation failed.")
    fields = {
        "subject": subject, "body": body, "source": "ai", "error": "", "context": ctx,
        "variant": int(d.get("variant") or 1) + 1,
        "status": odb.AWAITING_REVIEW, "approved_at": None,
    }
    if part == "all":
        fields.update(generated_subject=subject, generated_body=body, edited=0)
    else:
        # The kept part may contain the user's edits; the "generated version"
        # then records the AI's part next to it.
        fields.update(generated_subject=subject if part == "subject" else d["generated_subject"],
                      generated_body=body if part == "body" else d["generated_body"])
        fields["edited"] = 0 if (subject == fields["generated_subject"] and body == fields["generated_body"]) else 1
    odb.update_draft(draft_id, fields)
    _auto_approve(draft_id)
    return get_draft(draft_id)


def update(draft_id, patch):
    d = _get(draft_id)
    if d["status"] not in odb.EDITABLE_STATES:
        raise OutreachError(f"A {d['status'].lower()} draft can't be edited.")
    fields = {}
    if "subject" in patch:
        subject = str(patch["subject"] or "").strip()
        if not subject or len(subject) > 300:
            raise OutreachError("Subject must be 1-300 characters.")
        fields["subject"] = subject
    if "body" in patch:
        body = str(patch["body"] or "").strip()
        if not body or len(body) > 20000:
            raise OutreachError("Body must be 1-20,000 characters.")
        fields["body"] = body
    if "recipient_type" in patch:
        rtype = recipient_strategy.normalize_type(patch["recipient_type"])
        if not rtype:
            raise OutreachError("Unknown recipient type.")
        fields["recipient_type"] = rtype
        ctx = dict(d["context"])
        ctx.update(recipient_type_label=recipient_strategy.label(rtype),
                   recipient_type_source="user", recipient_type_evidence="Chosen by you")
        fields["context"] = ctx
        update_lead_fields(d["lead_id"], {"recipient_type": rtype, "recipient_type_source": "user",
                                          "recipient_type_evidence": "Chosen by you"})
    if "proposal_id" in patch:
        pid = str(patch["proposal_id"] or "")
        proposal = _proposals_by_id().get(pid)
        if pid and not proposal:
            raise OutreachError("Unknown proposal.")
        fields["proposal_id"] = pid
        fields["proposal_category"] = proposal.get("category", "") if proposal else ""
        ctx = dict(fields.get("context") or d["context"])
        ctx["proposal_category"] = fields["proposal_category"]
        fields["context"] = ctx
        update_lead_fields(d["lead_id"], {"proposal_id": pid, "proposal_category": fields["proposal_category"],
                                          "proposal_lines": []})
    if "sender_account_id" in patch:
        acc_id = patch["sender_account_id"]
        if acc_id:
            accounts.get_account(int(acc_id), with_events=False)
        fields["sender_account_id"] = int(acc_id) if acc_id else None
    if "allow_repeat" in patch:
        fields["allow_repeat"] = 1 if patch["allow_repeat"] else 0
    if not fields:
        return get_draft(draft_id)

    content_changed = any(k in fields for k in ("subject", "body"))
    if content_changed:
        new_subject = fields.get("subject", d["subject"])
        new_body = fields.get("body", d["body"])
        fields["edited"] = 0 if (new_subject == d["generated_subject"] and new_body == d["generated_body"]) else 1
    # Any change to an approved draft needs a fresh approval (given again
    # automatically below when auto-approve is on and nothing needs attention).
    if d["status"] == odb.APPROVED:
        fields["status"] = odb.AWAITING_REVIEW
        fields["approved_at"] = None
    odb.update_draft(draft_id, fields, only_if_status=odb.EDITABLE_STATES)
    if (d.get("context") or {}).get("discovery_channel"):
        odb.add_draft_history(draft_id, "edited", {"subject": fields.get("subject", d.get("subject")),
                                                     "body": fields.get("body", d.get("body")),
                                                     "recipient_email": fields.get("recipient_email", d.get("recipient_email")),
                                                     "sender_account_id": fields.get("sender_account_id", d.get("sender_account_id"))})
    if d["status"] == odb.APPROVED:
        _auto_approve(draft_id)
    return get_draft(draft_id)


def revert(draft_id):
    d = _get(draft_id)
    return update(draft_id, {"subject": d["generated_subject"], "body": d["generated_body"]})


def check(d):
    """(problems, warnings) for a draft. Problems block approval and sending."""
    s = app_settings.get_all()
    problems, warnings = [], []
    email = str(d.get("recipient_email") or "").strip().lower()
    if not d.get("subject") or not d.get("body"):
        problems.append("Subject and body must not be empty.")
    if not _EMAIL_OK.match(email or ""):
        problems.append("No valid recipient address.")
    elif email.split("@", 1)[1] in PLACEHOLDER_DOMAINS:
        problems.append(f"{email} looks like a placeholder address scraped from a website template.")
    sup = odb.is_suppressed(email)
    if sup:
        problems.append(f"Recipient is on the suppression list ({sup['value']}).")
    # A discarded lead must never be emailed, even if a draft already exists.
    if d.get("lead_id"):
        lead_rows = get_by_ids([d["lead_id"]])
        if lead_rows and str(lead_rows[0].get("lead_status") or "").upper() == "DISCARDED":
            problems.append("This lead was discarded. Restore it before sending.")
    h = odb.contact_history([email]).get(email, {"state": "new"})
    if h["state"] == "previously_contacted":
        msg = f"This address was already emailed ({h['sent_count']}x, last {str(h['last_sent_at'] or '')[:10]})."
        if s["block_previously_contacted"] and not d.get("allow_repeat"):
            problems.append(msg + " Tick 'Allow follow-up' to send anyway.")
        else:
            warnings.append(msg)
    if not d.get("sender_account_id"):
        problems.append("Choose a sending account.")
    else:
        row = odb.account_row(d["sender_account_id"])
        if not row:
            problems.append("The selected sending account no longer exists.")
        elif not row.get("is_active"):
            problems.append("The selected sending account is turned off.")
        else:
            reason = accounts.blocked_reason(row)
            if reason:
                warnings.append(f"Sending account: {reason}")
    ctx = d.get("context") or {}
    if ctx.get("prospect_fit") == "competitor":
        warnings.append("This company may be a competitor (offers similar services).")
    if ctx.get("recipient_type_source") == "default" and ctx.get("kind", "bulk") == "bulk":
        warnings.append("Recipient type was not determined from evidence; please confirm it.")
    if d.get("source") == "template":
        warnings.append("This draft was not written by AI (proposal/template text).")
    warnings += content_warnings(d.get("subject", "") + "\n" + d.get("body", ""), ctx.get("kind", "bulk"))
    return problems, warnings


# Claims the company can't make, and (for the manual generator) phrases that
# pretend we researched the recipient.
_GUARANTEE = re.compile(r"\bguarantee[ds]?\b|\bwill (definitely |surely )?be approved\b|\bapproval is assured\b", re.I)
_LEGACY_BUSINESS = re.compile(
    r"\b(us archit|fine estimating|architectural drafting|architectural plans|structural engineering|"
    r"structural drafting|cad conversion|permit drawings|building design|shop drawings|bim/revit|"
    r"alan adam|customer success specialist|structural engineering consultant|mason caldwell|buildaxis)\b",
    re.I,
)
_ASSUMED = re.compile(r"\b(i|we)('ve| have)? (noticed|saw|seen|came across|come across|was impressed|were impressed|"
                      r"reviewed|looked at)\b|\byour (website|recent projects?|portfolio|work on)\b", re.I)


def content_warnings(text, kind="bulk"):
    out = []
    if _GUARANTEE.search(text or ""):
        out.append("The email mentions a guarantee or assured outcome. ONEXA cannot guarantee business, savings, or performance outcomes; please reword it.")
    if _LEGACY_BUSINESS.search(text or ""):
        out.append("The email contains a legacy service or company reference that is not part of ONEXA's current offering. Please regenerate or reword it.")
    if kind == "manual" and _ASSUMED.search(text or ""):
        out.append("The email suggests we know the recipient's website or projects, but this is a general "
                   "introduction. Please reword that sentence.")
    return out


def _needs_attention(d, warnings):
    """Warnings a human must look at before the draft can be auto-approved."""
    ctx = d.get("context") or {}
    content = content_warnings(d.get("subject", "") + "\n" + d.get("body", ""), ctx.get("kind", "bulk"))
    return bool(content) or ctx.get("prospect_fit") == "competitor" or any(w.startswith("This draft was not written") for w in warnings)


def get_draft(draft_id):
    d = _get(draft_id)
    problems, warnings = check(d)
    d["problems"], d["warnings"] = problems, warnings
    d["recipient_type_label"] = recipient_strategy.label(d.get("recipient_type"))
    if d.get("sender_account_id"):
        try:
            d["sender_account"] = accounts.get_account(d["sender_account_id"], with_events=False)
        except accounts.AccountError:
            d["sender_account"] = None
    return d


def list_drafts(statuses=None, campaign_id=None):
    out = []
    history = None
    rows = odb.list_drafts(statuses, campaign_id=campaign_id)
    if rows:
        history = odb.contact_history([r["recipient_email"] for r in rows])
    for d in rows:
        d["recipient_type_label"] = recipient_strategy.label(d.get("recipient_type"))
        d["contact_state"] = (history or {}).get(str(d["recipient_email"] or "").lower(), {}).get("state", "new")
        out.append(d)
    return out


def approve(draft_id, allow_repeat=None):
    if allow_repeat is not None:
        update(draft_id, {"allow_repeat": allow_repeat})
    d = _get(draft_id)
    if d["status"] not in (odb.AWAITING_REVIEW, odb.DRAFT, odb.APPROVED):
        raise OutreachError(f"A {d['status'].lower()} draft can't be approved.")
    problems, _ = check(d)
    if problems:
        raise OutreachError(" ".join(problems))
    odb.update_draft(draft_id, {"status": odb.APPROVED, "approved_at": now_iso()},
                     only_if_status=(odb.AWAITING_REVIEW, odb.DRAFT, odb.APPROVED))
    if (d.get("context") or {}).get("discovery_channel"):
        odb.add_draft_history(draft_id, "approved", {"subject": d.get("subject"), "recipient_email": d.get("recipient_email"), "sender_account_id": d.get("sender_account_id")})
    return get_draft(draft_id)


def approve_many(draft_ids):
    """Approve several drafts at once; drafts with problems are reported, not approved."""
    approved, failed = [], []
    for did in dict.fromkeys(int(i) for i in draft_ids):
        try:
            approve(did)
            approved.append(did)
        except (OutreachError, LookupError) as e:
            failed.append({"draft_id": did, "reason": str(e).strip("'\"")})
    return {"approved": approved, "failed": failed}


def cancel(draft_id):
    try:
        odb.cancel_draft(draft_id)
    except ValueError as e:
        raise OutreachError(str(e)) from e
    return get_draft(draft_id)


def reopen(draft_id):
    """FAILED / CANCELLED -> AWAITING_REVIEW (needs approval again)."""
    d = _get(draft_id)
    if d["status"] not in (odb.FAILED, odb.CANCELLED):
        raise OutreachError("Only failed or cancelled drafts can be reopened.")
    other = odb.active_draft_for_lead(d["lead_id"])
    if other:
        raise OutreachError(f"This lead already has an open draft (#{other['id']}).")
    odb.update_draft(draft_id, {"status": odb.AWAITING_REVIEW, "approved_at": None},
                     only_if_status=(odb.FAILED, odb.CANCELLED))
    return get_draft(draft_id)


def preview(draft_id):
    """The exact message that would be sent."""
    d = _get(draft_id)
    acc = None
    if d.get("sender_account_id"):
        try:
            acc = accounts.get_account(d["sender_account_id"], with_events=False)
        except accounts.AccountError:
            acc = None
    from_name = (acc or {}).get("from_name") or app_settings.identity()["name"]
    from_email = (acc or {}).get("from_email") or ""
    unsub = app_settings.unsubscribe_url(d["recipient_email"])
    return {
        "from": f"{from_name} <{from_email}>" if from_email else "(choose a sending account)",
        "to": d["recipient_email"],
        "subject": d["subject"],
        "body": d["body"] + app_settings.compliance_footer(unsub),
        "list_unsubscribe": (f"<{unsub}>, <mailto:{from_email}?subject=unsubscribe>"
                             if unsub and from_email else
                             (f"<mailto:{from_email}?subject=unsubscribe>" if from_email else "")),
        "unsubscribe_url": unsub,
    }


# ============================================================
# SEND
# ============================================================

# A campaign is paused automatically after this many permanent
# recipient rejections in one day (a strong sign the list is bad).
CAMPAIGN_BOUNCE_PAUSE_THRESHOLD = 3


def _day_start_iso():
    from datetime import datetime, timezone

    n = datetime.now(timezone.utc)
    return n.replace(hour=0, minute=0, second=0, microsecond=0).isoformat(timespec="seconds")


def _maybe_pause_campaign(cid, log):
    """Pause a campaign that is producing repeated permanent bounces."""
    if not cid:
        return
    n = odb.count_permanent_bounces(cid, _day_start_iso())
    if n >= CAMPAIGN_BOUNCE_PAUSE_THRESHOLD and not odb.campaign_pause_reason(cid):
        reason = (f"Paused automatically after {n} permanent bounces today. "
                  "Check the recipient list, then resume.")
        odb.pause_campaign(cid, reason, by_failures=True)
        log(f"Campaign {cid} paused: {reason}")


def send_drafts(draft_ids, dry: bool, progress: Callable = _noop, log: Callable = _noop,
                mailer_factory: Optional[Callable] = None, sleep: Callable = time.sleep):
    s = app_settings.get_all()
    max_run = int(s["max_emails_per_run"])
    global_limit = int(s.get("global_daily_limit") or 0)
    campaign_limit = int(s.get("campaign_daily_limit") or 0)
    day_start = _day_start_iso()
    ids = list(dict.fromkeys(int(i) for i in draft_ids))
    out = {"dry_run": bool(dry), "campaign_id": None, "results": [], "skipped": [],
           "summary": {"sent": 0, "dry_run": 0, "failed": 0, "skipped": 0}, "message": ""}

    if len(ids) > max_run:
        raise OutreachError(f"At most {max_run} emails per run (Settings > Max emails per run).")

    drafts = [odb.get_draft(i) for i in ids]
    # Drafts keep the campaign they were generated in. Drafts made before
    # campaigns existed get one id for this run (the previous behaviour).
    run_cid = None

    def campaign_for(d):
        nonlocal run_cid
        if d.get("campaign_id"):
            return d["campaign_id"]
        if run_cid is None:
            run_cid = base = campaign_id()
            n = 2
            while campaign_exists(run_cid) or odb.get_campaign(run_cid):
                run_cid = f"{base}-{n}"
                n += 1
        return run_cid

    cids = list(dict.fromkeys(campaign_for(d) for d in drafts if d))
    out["campaign_id"] = cids[0] if cids else None
    out["campaign_ids"] = cids
    log(f"{'Dry run' if dry else 'Send'} of {len(ids)} draft(s), campaign(s): {', '.join(cids) or '-'}")
    mailers, last_sent = {}, {}
    sent_global = odb.sent_total_since(day_start)

    def skip(d, did, reason):
        out["skipped"].append({"draft_id": did, "business": (d or {}).get("business_name", ""),
                               "email": (d or {}).get("recipient_email", ""), "reason": reason})
        log(f"Skipped draft #{did}: {reason}")

    for index, (did, d) in enumerate(zip(ids, drafts), start=1):
        progress(index - 1, len(ids), f"{index}/{len(ids)}: {(d or {}).get('recipient_email', '')}")
        if not d:
            skip(d, did, "Draft not found.")
            continue
        if d["status"] != odb.APPROVED:
            skip(d, did, f"Draft is {d['status']}, not APPROVED.")
            continue
        cid = campaign_for(d)
        campaign = odb.get_campaign(cid)
        if campaign and campaign.get("cancelled"):
            skip(d, did, "Campaign was cancelled.")
            continue
        paused = odb.campaign_pause_reason(cid)
        if paused:
            skip(d, did, f"Campaign is paused: {paused}")
            continue
        problems, _ = check(d)
        if problems:
            skip(d, did, " ".join(problems))
            continue
        row = odb.account_row(d["sender_account_id"])
        reason = accounts.blocked_reason(row)
        if reason:
            skip(d, did, f"Sending account: {reason}")
            continue
        is_gmail = str((row or {}).get("provider") or "").lower() == "gmail" or "gmail.com" in str((row or {}).get("smtp_host") or "").lower()
        account_global_limit = min(global_limit or 500, 500) if is_gmail else global_limit
        if account_global_limit and sent_global >= account_global_limit:
            skip(d, did, f"Global daily limit reached ({account_global_limit} today).")
            continue
        if campaign_limit and odb.campaign_sent_since(cid, day_start) >= campaign_limit:
            skip(d, did, f"Campaign daily limit reached ({campaign_limit} today).")
            continue

        to, subject = d["recipient_email"], d["subject"]
        unsub = app_settings.unsubscribe_url(to)
        body = d["body"] + app_settings.compliance_footer(unsub)
        html_body = app_settings.html_email(d["body"], unsub)
        acc_id = row["id"]

        if dry:
            log_email(cid, d["lead_id"], d["business_name"], to, subject, body, "DRY RUN", "", True,
                      draft_id=did, sender_account_id=acc_id)
            out["results"].append({"draft_id": did, "lead_id": d["lead_id"], "business": d["business_name"],
                                   "email": to, "subject": subject, "body": body, "status": "DRY RUN",
                                   "unsubscribe_url": unsub})
            continue

        # Respect the account's minimum delay between messages.
        delay = int(row.get("min_delay_seconds") or 0)
        prev = last_sent.get(acc_id)
        if prev is not None and delay:
            wait = delay - (time.monotonic() - prev)
            if wait > 0:
                log(f"Waiting {int(wait)}s (minimum delay for this sending account)...")
                sleep(wait)

        try:
            conn = accounts.resolve(acc_id)
            if acc_id not in mailers:
                mailers[acc_id] = (mailer_factory or SMTPMailer)(conn)
        except Exception as e:  # noqa: BLE001 - nothing was sent; keep it approved
            skip(d, did, f"Sending account can't be used: {e}")
            continue

        # Claim the draft so a parallel/second run can never send it again.
        if not odb.update_draft(did, {"status": odb.SENDING}, only_if_status=(odb.APPROVED,)):
            skip(d, did, "Draft changed while sending.")
            continue

        try:
            log(f"Sending to {to} from {conn['from_email']}...")
            message_id = mailers[acc_id].send(to, subject, body, sender_name=conn.get("from_name") or None,
                                              unsubscribe_mailto=conn.get("from_email"),
                                              unsubscribe_url=unsub or None, html_body=html_body)
        except Exception as e:  # noqa: BLE001
            kind, message, cooldown = accounts.record_send_error(acc_id, e, password=conn.get("password"))
            permanent = is_permanent_recipient_error(e)
            retryable = is_safe_temporary_rejection(e)
            if permanent:
                # A permanent rejection must never be retried: suppress the
                # address centrally and mark the lead as bounced.
                odb.add_suppression(to, f"Permanent bounce / recipient rejected (SMTP {getattr(e, 'smtp_code', '') or '5xx'})")
                update_lead_fields(d["lead_id"], {"email_status": "BOUNCED"})
                odb.add_event(acc_id, "bounce", "permanent",
                              f"Permanent rejection for {to} in campaign {cid}: {message}")
                log(f"Permanent bounce: {to} added to the suppression list.")
                _maybe_pause_campaign(cid, log)
            odb.update_draft(did, {"status": odb.APPROVED if retryable else odb.FAILED,
                                   "error": message, "campaign_id": cid})
            log_email(cid, d["lead_id"], d["business_name"], to, subject, body, f"FAILED: {message}",
                      traceback.format_exc(), False, draft_id=did, sender_account_id=acc_id,
                      sender_email=conn.get("from_email"))
            out["results"].append({"draft_id": did, "lead_id": d["lead_id"], "business": d["business_name"],
                                   "email": to, "subject": subject, "body": body, "status": f"FAILED: {message}",
                                   "error_kind": kind, "permanent": permanent, "retryable": retryable,
                                   "retry_after": int(cooldown or 0)})
            log(f"FAILED: {message}")
            continue

        sent_at = now_iso()
        last_sent[acc_id] = time.monotonic()
        sent_global += 1
        accounts.record_send_ok(acc_id)
        odb.update_draft(did, {"status": odb.SENT, "sent_at": sent_at, "message_id": message_id,
                               "campaign_id": cid, "error": ""})
        update_lead_fields(d["lead_id"], {"email_sent": 1, "lead_status": "SENT", "email_status": "SENT",
                                          "sent_at": sent_at, "campaign_id": cid,
                                          "sender_name": conn.get("from_name") or ""})
        log_email(cid, d["lead_id"], d["business_name"], to, subject, body, "SENT", "", False,
                  draft_id=did, sender_account_id=acc_id, sender_email=conn.get("from_email"),
                  message_id=message_id)
        odb.add_event(acc_id, "send", "ok", f"Accepted by server for {to}")
        out["results"].append({"draft_id": did, "lead_id": d["lead_id"], "business": d["business_name"],
                               "email": to, "subject": subject, "body": body, "status": "SENT",
                               "message_id": message_id, "unsubscribe_url": unsub})
        log(f"Sent to {to}")

    progress(len(ids), len(ids), "Done")
    r = out["results"]
    out["summary"] = {
        "sent": sum(1 for x in r if x["status"] == "SENT"),
        "dry_run": sum(1 for x in r if x["status"] == "DRY RUN"),
        "failed": sum(1 for x in r if x["status"].startswith("FAILED")),
        "skipped": len(out["skipped"]),
    }
    out["message"] = (f"{'Dry run' if dry else 'Send'} finished ({', '.join(cids) or 'no campaign'}): "
                      f"{out['summary']['sent']} sent, {out['summary']['dry_run']} dry run, "
                      f"{out['summary']['failed']} failed, {out['summary']['skipped']} skipped.")
    return out
