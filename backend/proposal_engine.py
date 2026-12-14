import json
import re
from pathlib import Path
from typing import Dict, List, Any, Optional


# ============================================================
# CONFIGURATION
# ============================================================

BASE_DIR = Path(__file__).resolve().parent
PROPOSALS_FILE = BASE_DIR / "proposals" / "proposals.json"


# ============================================================
# TEXT HELPERS
# ============================================================

def normalize_text(text: Any) -> str:
    """
    Convert text into a normalized lowercase string.
    """
    if text is None:
        return ""

    text = str(text)

    # Fix common encoding issue from copied JSON/text
    text = text.replace("â€™", "'")
    text = text.replace("â€“", "-")
    text = text.replace("â€”", "-")
    text = text.replace("â€œ", '"')
    text = text.replace("â€", '"')

    text = text.lower()
    text = re.sub(r"\s+", " ", text)

    return text.strip()


def phrase_exists(text: str, phrase: str) -> bool:
    """
    Check whether a keyword/phrase exists in text.

    Multi-word phrases are matched directly.
    Single words use word boundaries to avoid accidental matches.
    """
    text = normalize_text(text)
    phrase = normalize_text(phrase)

    if not phrase:
        return False

    if " " in phrase:
        return phrase in text

    return bool(re.search(rf"\b{re.escape(phrase)}\b", text))


# ============================================================
# LOAD PROPOSALS
# ============================================================

def load_proposals() -> List[Dict[str, Any]]:
    """
    Load all proposals from proposals.json.

    The JSON contains the active ONEXA catalog. Historical database IDs are
    not included unless they are explicitly present in the current catalog.
    """
    if not PROPOSALS_FILE.exists():
        raise FileNotFoundError(
            f"Proposal file not found: {PROPOSALS_FILE}"
        )

    with open(PROPOSALS_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)

    proposals = data.get("proposals", [])

    if not isinstance(proposals, list):
        raise ValueError(
            "Invalid proposals.json: 'proposals' must be a list."
        )

    from ai import service_knowledge
    proposals = service_knowledge.active_proposals(proposals)

    # Keywords remain a separate active configuration file, keyed by service ID.
    keywords_file = PROPOSALS_FILE.parent / "proposal_keywords.json"
    if keywords_file.exists():
        with open(keywords_file, "r", encoding="utf-8") as f:
            extra = json.load(f)
        for proposal in proposals:
            if not proposal.get("keywords"):
                proposal["keywords"] = extra.get(str(proposal.get("id")), [])

    return proposals


# ============================================================
# LEAD QUALITY SIGNALS
# ============================================================

# Business-context signals for ONEXA's AI, software, and automation services.
BUSINESS_SIGNALS = [
    "business process", "customer support", "customer inquiries", "repetitive workflow",
    "manual data entry", "internal software", "business application", "CRM", "website",
    "web application", "document processing", "API integration", "AI assistant", "AI agent",
]


# Low-quality or non-business results; these signals are not proof that a
# business is unsuitable for ONEXA.
LOW_QUALITY_SIGNALS = [
    "job posting",
    "job openings",
    "jobs",
    "careers",
    "career",
    "employment",
    "resume",
    "cv",
    "course",
    "courses",
    "training",
    "school",
    "university",
    "college",
    "student",
    "tutorial",
    "blog",
    "news",
    "magazine",
    "directory",
    "yellow pages",
    "real estate listing",
    "property listing",
    "apartment listing",
    "for sale",
    "for rent",
]


# Signals that the company may itself sell similar software services.
#
# IMPORTANT:
# These do NOT automatically reject a lead.
# They reduce prospect quality because the company
# may be a competitor or service provider itself.
COMPETITOR_SIGNALS = [
    "custom software development", "software development agency", "AI automation company",
    "AI agent development", "web application development", "workflow automation services",
]


# Signals that can indicate a possible workflow or software use case.
PROSPECT_SIGNALS = [
    "customer support team", "multiple locations", "online booking", "online ordering",
    "customer inquiries", "repetitive workflow", "manual processing", "internal system",
    "business software", "document workflow", "CRM system", "digital transformation",
]


# ============================================================
# SERVICE MATCHING
# ============================================================

def keyword_weight(keyword: str) -> int:
    """
    Give stronger weight to specific multi-word phrases.
    """
    keyword = normalize_text(keyword)

    if not keyword:
        return 0

    words = keyword.split()

    # Very specific phrases
    if len(words) >= 3:
        return 7

    # Useful two-word phrases
    if len(words) == 2:
        return 5

    # Single words are weaker because they can create
    # false positives.
    return 2


def get_service_matches(
    text: str,
    proposals: Optional[List[Dict[str, Any]]] = None
) -> List[Dict[str, Any]]:
    """
    Compare lead text against all proposal keywords.

    Returns proposals sorted from strongest to weakest.
    """
    if proposals is None:
        proposals = load_proposals()

    normalized = normalize_text(text)
    results = []

    for proposal in proposals:
        score = 0
        matched_keywords = []

        keywords = proposal.get("keywords", [])

        for keyword in keywords:
            if phrase_exists(normalized, keyword):
                weight = keyword_weight(keyword)

                score += weight
                matched_keywords.append(keyword)

        # Services are also useful evidence.
        matched_services = []

        for service in proposal.get("services", []):
            if phrase_exists(normalized, service):
                score += 3
                matched_services.append(service)

        if score > 0:
            results.append(
                {
                    "proposal_id": proposal.get("id"),
                    "proposal_name": proposal.get("category")
                    or proposal.get("name", ""),
                    "score": score,
                    "matched_keywords": matched_keywords,
                    "matched_services": matched_services,
                    "proposal": proposal,
                }
            )

    results.sort(
        key=lambda x: x["score"],
        reverse=True
    )

    return results


# ============================================================
# LEAD QUALITY
# ============================================================

def calculate_lead_quality(
    company_name: str,
    category: str,
    description: str,
    website: str,
    website_text: str,
    service_matches: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Determine whether the company appears to be a worthwhile lead.

    This is deliberately separate from proposal selection.
    """

    combined = normalize_text(
        " ".join(
            [
                company_name or "",
                category or "",
                description or "",
                website or "",
                website_text or "",
            ]
        )
    )

    score = 0
    reasons = []

    # --------------------------------------------------------
    # REAL BUSINESS SIGNAL
    # --------------------------------------------------------

    business_matches = []

    for signal in BUSINESS_SIGNALS:
        if phrase_exists(combined, signal):
            business_matches.append(signal)

    if business_matches:
        score += 20
        reasons.append(
            "Website/company information indicates a relevant business."
        )

    # --------------------------------------------------------
    # PROSPECT SIGNALS
    # --------------------------------------------------------

    prospect_matches = []

    for signal in PROSPECT_SIGNALS:
        if phrase_exists(combined, signal):
            prospect_matches.append(signal)

    if prospect_matches:
        score += 15
        reasons.append(
            "Company appears to perform construction/design work "
            "that may require outside support."
        )

    # --------------------------------------------------------
    # SERVICE MATCH
    # --------------------------------------------------------

    if service_matches:
        best_score = service_matches[0]["score"]

        if best_score >= 15:
            score += 45
            reasons.append(
            "Strong keyword match to an ONEXA service; verify the use case."
            )

        elif best_score >= 9:
            score += 35
            reasons.append(
                "Possible keyword match to an ONEXA service; verify the use case."
            )

        elif best_score >= 5:
            score += 25
            reasons.append(
                "Weak potential match to an ONEXA service; verify the use case."
            )

        elif best_score >= 2:
            score += 10
            reasons.append(
                "Weak service match detected."
            )

    # --------------------------------------------------------
    # MULTIPLE SERVICE MATCHES
    # --------------------------------------------------------

    strong_matches = [
        x for x in service_matches
        if x["score"] >= 5
    ]

    if len(strong_matches) >= 2:
        score += 10
        reasons.append(
            "Website indicates multiple potentially relevant needs."
        )

    # --------------------------------------------------------
    # LOW QUALITY
    # --------------------------------------------------------

    low_quality_matches = []

    for signal in LOW_QUALITY_SIGNALS:
        if phrase_exists(combined, signal):
            low_quality_matches.append(signal)

    if low_quality_matches:
        score -= 40
        reasons.append(
            "Website contains signals suggesting it may not be "
            "a suitable business lead."
        )

    # --------------------------------------------------------
    # COMPETITOR
    # --------------------------------------------------------

    competitor_matches = []

    for signal in COMPETITOR_SIGNALS:
        if phrase_exists(combined, signal):
            competitor_matches.append(signal)

    if competitor_matches:
        score -= 25
        reasons.append(
            "Company appears to offer similar software services and may be a competitor."
        )

    # --------------------------------------------------------
    # SCORE LIMIT
    # --------------------------------------------------------

    score = max(0, min(100, score))

    # --------------------------------------------------------
    # LABEL
    # --------------------------------------------------------

    if score >= 70:
        label = "HIGH"
    elif score >= 50:
        label = "GOOD"
    elif score >= 30:
        label = "POSSIBLE"
    else:
        label = "LOW"

    return {
        "score": score,
        "label": label,
        "reasons": reasons,
        "business_matches": business_matches,
        "prospect_matches": prospect_matches,
        "competitor_matches": competitor_matches,
        "low_quality_matches": low_quality_matches,
    }


# ============================================================
# PROPOSAL SELECTION
# ============================================================

def select_best_proposal(
    service_matches: List[Dict[str, Any]]
) -> Optional[Dict[str, Any]]:
    """
    Select the strongest proposal.

    Requires a meaningful match.
    """
    if not service_matches:
        return None

    best = service_matches[0]

    if best["score"] < 5:
        return None

    return best


# ============================================================
# RELEVANT PROPOSAL LINES
# ============================================================

def score_proposal_line(
    line: str,
    matched_keywords: List[str],
    matched_services: List[str],
    all_lead_text: str,
) -> int:
    """
    Score an individual proposal line.

    Lines are selected according to what the lead appears
    to need rather than simply taking the first 2-3 lines.
    """

    normalized_line = normalize_text(line)
    score = 0

    # --------------------------------------------------------
    # Keyword overlap
    # --------------------------------------------------------

    for keyword in matched_keywords:
        if phrase_exists(normalized_line, keyword):
            score += 10

    # --------------------------------------------------------
    # Service overlap
    # --------------------------------------------------------

    for service in matched_services:
        service_words = normalize_text(service).split()

        # Count meaningful words from the service
        # appearing in the line.
        for word in service_words:
            if len(word) >= 4 and phrase_exists(
                normalized_line, word
            ):
                score += 3

    # --------------------------------------------------------
    # General relevance signals
    # --------------------------------------------------------

    relevance_words = [
        "plans",
        "drawings",
        "design",
        "drafting",
        "rendering",
        "modeling",
        "permit",
        "construction",
        "estimate",
        "takeoff",
        "cad",
        "revit",
        "structural",
        "foundation",
        "framing",
        "interior",
        "exterior",
        "deck",
        "patio",
        "pool",
        "kitchen",
        "bathroom",
        "landscape",
        "mep",
        "electrical",
        "plumbing",
        "bim",
        "cabinet",
        "millwork",
        "roofing",
        "restoration",
        "xactimate",
    ]

    for word in relevance_words:
        if phrase_exists(normalized_line, word):
            score += 1

    # --------------------------------------------------------
    # Avoid weak introductory sentences
    # --------------------------------------------------------

    weak_phrases = [
        "we are pleased to present",
        "let us know",
        "contact us today",
        "best regards",
        "warm regards",
        "we offer flexible",
        "we offer revisions",
    ]

    for phrase in weak_phrases:
        if phrase in normalized_line:
            score -= 5

    return score


def select_relevant_lines(
    proposal_match: Dict[str, Any],
    lead_text: str,
    max_lines: int = 3,
) -> List[str]:
    """
    Select up to 3 relevant proposal lines.
    """

    proposal = proposal_match.get("proposal", {})

    lines = proposal.get("body", [])

    # New 25-proposal format uses one full body string.
    if isinstance(lines, str):
        # Split paragraphs first.
        lines = [
            part.strip()
            for part in re.split(r"\n\s*\n", lines)
            if part.strip()
        ]

        # Also handle bullet-heavy paragraphs.
        expanded = []

        for part in lines:
            bullet_lines = re.split(r"\n", part)

            for item in bullet_lines:
                item = item.strip()

                if item:
                    expanded.append(item)

        lines = expanded

    # Old proposal format compatibility.
    if not lines:
        lines = proposal.get("selectable_lines", [])

    if not isinstance(lines, list):
        return []

    scored_lines = []

    for index, line in enumerate(lines):
        if not isinstance(line, str):
            continue

        score = score_proposal_line(
            line=line,
            matched_keywords=proposal_match.get(
                "matched_keywords", []
            ),
            matched_services=proposal_match.get(
                "matched_services", []
            ),
            all_lead_text=lead_text,
        )

        scored_lines.append(
            {
                "line": line,
                "score": score,
                "index": index,
            }
        )

    scored_lines.sort(
        key=lambda x: (x["score"], -x["index"]),
        reverse=True,
    )

    selected = [
        item["line"]
        for item in scored_lines[:max_lines]
        if item["score"] > 0
    ]

    # If scoring cannot identify lines, use the first
    # meaningful lines as a safe fallback.
    if not selected:
        selected = [
            line
            for line in lines
            if isinstance(line, str)
        ][:max_lines]

    return selected


# ============================================================
# MAIN ANALYSIS
# ============================================================

def analyze_lead(
    company_name: str,
    category: str = "",
    description: str = "",
    website: str = "",
    website_text: str = "",
) -> Dict[str, Any]:
    """
    Complete lead analysis.

    Returns:
        - lead quality
        - proposal recommendation
        - proposal relevance
        - matched keywords
        - competitor signals
        - relevant proposal lines
    """

    proposals = load_proposals()

    combined_text = " ".join(
        [
            company_name or "",
            category or "",
            description or "",
            website or "",
            website_text or "",
        ]
    )

    # --------------------------------------------------------
    # Match proposals
    # --------------------------------------------------------

    service_matches = get_service_matches(
        combined_text,
        proposals,
    )

    # --------------------------------------------------------
    # Quality
    # --------------------------------------------------------

    quality = calculate_lead_quality(
        company_name=company_name,
        category=category,
        description=description,
        website=website,
        website_text=website_text,
        service_matches=service_matches,
    )

    # --------------------------------------------------------
    # Best proposal
    # --------------------------------------------------------

    best_proposal = select_best_proposal(
        service_matches
    )

    relevant_lines = []

    if best_proposal:
        relevant_lines = select_relevant_lines(
            proposal_match=best_proposal,
            lead_text=combined_text,
            max_lines=3,
        )

    # --------------------------------------------------------
    # Output
    # --------------------------------------------------------

    return {
        "company_name": company_name,
        "lead_quality": quality["label"],
        "lead_quality_score": quality["score"],
        "lead_quality_reasons": quality["reasons"],

        "recommended_proposal": (
            best_proposal["proposal_name"]
            if best_proposal
            else None
        ),

        "recommended_proposal_id": (
            best_proposal["proposal_id"]
            if best_proposal
            else None
        ),

        "proposal_relevance_score": (
            best_proposal["score"]
            if best_proposal
            else 0
        ),

        "matched_keywords": (
            best_proposal["matched_keywords"]
            if best_proposal
            else []
        ),

        "matched_services": (
            best_proposal["matched_services"]
            if best_proposal
            else []
        ),

        "relevant_proposal_lines": relevant_lines,

        "competitor_signals": quality[
            "competitor_matches"
        ],

        "all_proposal_matches": [
            {
                "id": match["proposal_id"],
                "name": match["proposal_name"],
                "score": match["score"],
                "matched_keywords": match[
                    "matched_keywords"
                ],
                "matched_services": match[
                    "matched_services"
                ],
            }
            for match in service_matches
        ],
    }


# ============================================================
# TEST CASES
# ============================================================

def print_result(result: Dict[str, Any]) -> None:
    print("\n" + "=" * 75)
    print(f"COMPANY: {result['company_name']}")
    print("=" * 75)

    print(
        f"Lead Quality: "
        f"{result['lead_quality']} "
        f"({result['lead_quality_score']}/100)"
    )

    print(
        f"Recommended Proposal: "
        f"{result['recommended_proposal']}"
    )

    print(
        f"Proposal Relevance: "
        f"{result['proposal_relevance_score']}"
    )

    print("\nMatched Keywords:")

    for keyword in result["matched_keywords"]:
        print(f"  - {keyword}")

    print("\nMatched Services:")

    for service in result["matched_services"]:
        print(f"  - {service}")

    print("\nCompetitor Signals:")

    for signal in result["competitor_signals"]:
        print(f"  - {signal}")

    print("\nRelevant Proposal Points:")

    for line in result["relevant_proposal_lines"]:
        print(f"  - {line}")

    print("\nWhy:")

    for reason in result["lead_quality_reasons"]:
        print(f"  - {reason}")

    print("\nAll Proposal Matches:")

    for match in result["all_proposal_matches"][:5]:
        print(
            f"  - {match['name']} "
            f"(score: {match['score']})"
        )


def run_tests() -> None:
    """Smoke-check representative modern business types; never call AI or send."""
    test_cases = [
        {"company_name": "Sample Service Business", "category": "Restaurant", "description": "Restaurant with online bookings and customer inquiries", "website": "", "website_text": ""},
        {"company_name": "Sample Software Studio", "category": "Software", "description": "Builds custom web applications and API integrations", "website": "", "website_text": ""},
        {"company_name": "Sample Retailer", "category": "Retail", "description": "Local retailer; no additional process information supplied", "website": "", "website_text": ""},
    ]
    print("ONEXA keyword-matching smoke tests")
    for case in test_cases:
        print_result(analyze_lead(**case))


# ============================================================
# RUN DIRECTLY
# ============================================================

if __name__ == "__main__":
    run_tests()
