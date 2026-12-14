"""
ONEXA service knowledge, in one place, for every AI prompt.

Three active files are combined (none of them is duplicated):
* proposals/proposals.json          what each service is (category, subject, body)
* proposals/proposal_keywords.json  words a matching PROSPECT uses
* proposals/service_knowledge.json  who each service suits, cautions about
                                    claims, company facts and email rules

The proposal id is the service id everywhere (drafts store it as
proposal_id), so the website workflow, the manual email generator and the
bulk campaigns all talk about services the same way.
"""

import json
import re
from functools import lru_cache
from pathlib import Path

_DIR = Path(__file__).resolve().parent.parent / "proposals"


def _read(name):
    try:
        return json.loads((_DIR / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def clear_cache():
    """Clear the parsed business-knowledge cache after configuration updates."""
    _knowledge.cache_clear()


@lru_cache(maxsize=1)
def _knowledge():
    return _read("service_knowledge.json")


def _is_current_service_text(value):
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, (list, tuple, set)):
        return all(_is_current_service_text(item) for item in value)
    text = str(value or "").casefold()
    return not any(term in text for term in (
        "us archit", "fine estimating", "architectural drafting", "architectural plans",
        "structural engineering", "structural drafting", "cad conversion", "permit drawings",
        "building design", "shop drawings", "bim/revit",
    ))


def _valid_service_record(proposal, metadata, keywords):
    combined = " ".join(str(proposal.get(key) or "") for key in ("category", "subject", "body"))
    metadata_text = " ".join(
        str(value)
        for key in ("prospect_types", "use_cases", "cautions")
        for value in (metadata.get(key, []) if isinstance(metadata.get(key, []), list) else [metadata.get(key, "")])
    )
    return (
        _is_current_service_text(combined)
        and _is_current_service_text(metadata_text)
        and _is_current_service_text(keywords)
    )


def company():
    source = _knowledge().get("company", {})
    good_fit = source.get("good_fit_signals", [])
    poor_fit = source.get("poor_fit_signals", [])
    if not _is_current_service_text(good_fit):
        good_fit = []
    if not _is_current_service_text(poor_fit):
        poor_fit = []
    return {
        "name": "ONEXA",
        "summary": "ONEXA is an AI & Automation and Software Development company that helps businesses transform ideas and processes into intelligent digital solutions.",
        "how_we_work": source.get("how_we_work") if _is_current_service_text(source.get("how_we_work")) else "We first understand stated business requirements and recommend only a relevant solution.",
        "good_fit_signals": good_fit,
        "poor_fit_signals": poor_fit,
        "services": [item["category"] for item in services()],
    }


def email_rules():
    return [rule for rule in _knowledge().get("email_rules", []) if _is_current_service_text(rule)]


def _split_body(body):
    """(summary paragraph, deliverable bullet lines) from a proposal body."""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", str(body or "")) if p.strip()]
    summary = paragraphs[0] if paragraphs else ""
    bullets = [re.sub(r"^[\-•*]\s*", "", line).strip()
               for line in str(body or "").splitlines() if re.match(r"^\s*[\-•*]", line)]
    return summary, bullets


def services():
    """Every service with its description, fit and cautions."""
    keywords = _read("proposal_keywords.json")
    extra = _knowledge().get("services", {})
    out = []
    try:
        from proposal_engine import PROPOSALS_FILE
        with open(PROPOSALS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        proposals = data.get("proposals", [])
    except Exception:  # noqa: BLE001 - a broken file must not break the UI
        proposals = []
    approved_ids = set(extra)
    for p in proposals:
        sid = str(p.get("id"))
        if sid not in approved_ids:
            continue
        summary, bullets = _split_body(p.get("body"))
        k = extra.get(sid, {})
        keywords_for_service = keywords.get(sid, []) if isinstance(keywords.get(sid), list) else []
        if not _valid_service_record(p, k, keywords_for_service):
            continue
        out.append({
            "id": sid,
            "category": p.get("category", ""),
            "subject": p.get("subject", ""),
            "summary": summary,
            "deliverables": bullets,
            "prospect_types": k.get("prospect_types", []),
            "use_cases": k.get("use_cases", []),
            "cautions": k.get("cautions", []),
            "keywords": keywords_for_service,
        })
    return out


def get(service_id):
    sid = str(service_id or "").strip()
    return next((s for s in services() if s["id"] == sid), None)


def active_proposals(proposals=None):
    """Return only proposal records that pass the current ONEXA catalog gate."""
    if proposals is None:
        try:
            from proposal_engine import PROPOSALS_FILE
            with open(PROPOSALS_FILE, "r", encoding="utf-8") as f:
                proposals = json.load(f).get("proposals", [])
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError("The ONEXA service catalog is unavailable.") from exc
    keywords = _read("proposal_keywords.json")
    metadata = _knowledge().get("services", {})
    result = []
    for proposal in proposals:
        sid = str(proposal.get("id") or "")
        service_metadata = metadata.get(sid)
        if not isinstance(service_metadata, dict):
            continue
        service_keywords = keywords.get(sid, [])
        if not isinstance(service_keywords, list):
            service_keywords = []
        if _valid_service_record(proposal, service_metadata, service_keywords):
            result.append(proposal)
    return result


def catalogue_text():
    """Compact list for the relevance prompt: id, name and who it suits."""
    lines = []
    for s in services():
        suits = ", ".join(s["prospect_types"][:4]) or ", ".join(s["keywords"][:4])
        lines.append(f"{s['id']}: {s['category']} (suits: {suits})")
    return "\n".join(lines)


def service_block(service_id):
    """What the email may say about one service, including its cautions."""
    s = get(service_id)
    if not s:
        return None
    if not _is_current_service_text(s["category"]) or not _is_current_service_text(s["summary"]):
        return None
    lines = [f"Service: {s['category']}", f"What it is: {s['summary']}"]
    if s["deliverables"]:
        lines.append("Deliverables you may mention (pick 1-3 that fit; rephrase):")
        lines += [f"- {b}" for b in s["deliverables"][:5]]
    if s["use_cases"]:
        lines.append("Typical use: " + "; ".join(s["use_cases"]))
    if s["cautions"]:
        lines.append("Cautions for this service: " + " ".join(s["cautions"]))
    return "\n".join(lines)


def public_list():
    """For the UI dropdowns."""
    return [{"id": s["id"], "category": s["category"], "summary": s["summary"],
             "prospect_types": s["prospect_types"]} for s in services()]
