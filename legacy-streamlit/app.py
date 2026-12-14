import os
import json
import re
import requests
import streamlit as st
import pandas as pd
import traceback

from config.settings import settings

from database.db import (
    init_db,
    upsert_leads,
    get_all,
    get_sendable,
    stats,
)

from scraper.website_scraper import WebsiteScraper

from leads.cleaner import deduplicate
from leads.scorer import score
from leads.selector import select_top

from ai.gemini_client import GeminiClient
from ai.email_generator import generate_email
from ai.qualifier import qualify

from mailer.smtp_sender import SMTPMailer
from mailer.templates import load_template

from exports.excel_exporter import export_xlsx

from models.lead import normalize

from utils.helpers import campaign_id, now_iso

from proposal_engine import analyze_lead


# ============================================================
# PAGE CONFIG
# ============================================================

st.set_page_config(
    page_title="ONEXA CRM",
    page_icon="📧",
    layout="wide",
)


# ============================================================
# DATABASE
# ============================================================

init_db()


# ============================================================
# HELPER: SAFE DATAFRAME DISPLAY
# ============================================================

def display_safe_df(data):
    """
    Convert dictionaries/lists to JSON strings so Streamlit
    can safely display them in a dataframe.
    """

    df = pd.DataFrame(data).copy()

    for col in df.columns:

        df[col] = df[col].apply(
            lambda x: json.dumps(
                x,
                ensure_ascii=False
            )
            if isinstance(x, (dict, list))
            else x
        )

    return df


# ============================================================
# COUNTY DATA
# ============================================================

COUNTIES_FILE = os.path.join(
    os.path.dirname(__file__),
    "counties.json",
)

try:

    with open(
        COUNTIES_FILE,
        "r",
        encoding="utf-8"
    ) as f:

        COUNTIES_BY_STATE = json.load(f)

except Exception as e:

    COUNTIES_BY_STATE = {}

    st.error(
        f"Could not load counties.json: {e}"
    )


@st.cache_data
def get_counties(state_name):

    if not state_name:
        return []

    return COUNTIES_BY_STATE.get(
        state_name,
        []
    )


# ============================================================
# OFFICIAL SERVICES + AUTOCOMPLETE
# ============================================================

OFFICIAL_SERVICES = [
    "AI Agents & Intelligent Automation",
    "Business Process Automation",
    "Custom Software Development",
    "Web Development & Full-Stack Development",
    "AI-Powered Business Solutions",
]


SERVICE_KNOWLEDGE = {
    "AI Agents & Intelligent Automation": ["AI agent", "AI assistant", "customer inquiry", "LLM application", "AI integration"],
    "Business Process Automation": ["workflow automation", "repetitive task", "CRM automation", "email automation", "API integration", "data processing"],
    "Custom Software Development": ["business application", "REST API", "backend development", "internal tool", "database application", "software integration"],
    "Web Development & Full-Stack Development": ["business website", "web application", "website redesign", "frontend", "backend", "responsive website"],
    "AI-Powered Business Solutions": ["AI-powered CRM", "document processing", "RAG application", "data-driven AI", "intelligent business tool", "AI integration"],

    "House Plans": [
        "house",
        "houses",
        "home plans",
        "house plans",
        "floor plans",
        "custom house",
        "custom home",
        "home design",
        "residential plans",
        "residential design",
        "elevations",
        "building sections",
        "foundation",
        "framing",
        "permit package",
        "3d home",
    ],

    "New Home Construction": [
        "new home",
        "new house",
        "new construction",
        "new home construction",
        "home construction",
        "house construction",
        "residential construction",
        "construction company",
        "builders",
        "home builder",
        "general contractor",
        "construction documents",
        "foundation",
        "framing",
        "permit",
        "construction drawings",
    ],

    "Basement Design": [
        "basement",
        "basement design",
        "basement remodeling",
        "basement remodel",
        "basement renovation",
        "egress",
        "basement framing",
        "basement plans",
        "basement bathroom",
        "basement kitchen",
    ],

    "Garage Design": [
        "garage",
        "garage design",
        "garage plans",
        "garage builder",
        "garage addition",
        "garage conversion",
        "attached garage",
        "detached garage",
        "carport",
        "workshop",
        "storage",
    ],

    "Deck Design": [
        "deck",
        "decks",
        "deck design",
        "deck plans",
        "deck builder",
        "deck contractor",
        "decking",
        "deck framing",
        "deck footing",
        "deck stairs",
        "deck railing",
        "outdoor deck",
        "composite deck",
        "wood deck",
        "outdoor living",
    ],

    "Dock Design": [
        "dock",
        "docks",
        "dock design",
        "dock plans",
        "dock builder",
        "dock contractor",
        "boat dock",
        "marine contractor",
        "waterfront",
        "seawall",
        "dock construction",
        "dock framing",
    ],

    "Swimming Pool Design": [
        "pool",
        "pools",
        "swimming pool",
        "pool design",
        "pool plans",
        "pool builder",
        "pool contractor",
        "pool house",
        "pool deck",
        "pool remodeling",
        "pool renovation",
        "outdoor pool",
    ],

    "Landscape Design": [
        "landscape",
        "landscaping",
        "landscape design",
        "landscape contractor",
        "landscape architect",
        "hardscape",
        "garden",
        "walkways",
        "retaining wall",
        "pergola",
        "gazebo",
        "water feature",
        "outdoor kitchen",
        "outdoor living",
    ],

    "Interior Design": [
        "interior",
        "interior design",
        "kitchen",
        "bathroom",
        "bath",
        "living room",
        "bedroom",
        "furniture",
        "space planning",
        "cabinet",
        "cabinets",
        "millwork",
        "lighting",
        "finishes",
        "3d interior",
        "remodeling",
    ],

    "Exterior Design": [
        "exterior",
        "exterior design",
        "facade",
        "facade design",
        "elevation",
        "siding",
        "windows",
        "doors",
        "roofing",
        "porch",
        "patio",
        "balcony",
        "exterior remodeling",
        "exterior renovation",
        "3d exterior",
    ],

    "Wood / Timber Design": [
        "wood",
        "timber",
        "wood design",
        "timber design",
        "wood framing",
        "timber framing",
        "wood beams",
        "wood columns",
        "roof framing",
        "wood deck",
        "pergola",
        "gazebo",
        "wood connections",
        "wood shop drawings",
        "fabrication",
    ],

    "Shop Drawings": [
        "shop",
        "shop drawings",
        "shop drawing",
        "fabrication",
        "fabrication drawings",
        "architectural shop",
        "structural shop",
        "steel shop drawings",
        "concrete shop drawings",
        "rebar",
        "wood framing drawings",
        "millwork drawings",
        "cabinet drawings",
        "installation drawings",
        "as built",
        "as-built",
    ],

    "Cabinet & Millwork Design": [
        "cabinet",
        "cabinets",
        "cabinet design",
        "cabinet drawings",
        "millwork",
        "millwork design",
        "millwork drawings",
        "kitchen cabinet",
        "bathroom vanity",
        "vanity",
        "joinery",
        "built ins",
        "built-ins",
        "furniture",
        "fabrication",
        "installation",
    ],

    "General Contractor Support": [
        "general contractor",
        "general contractors",
        "gc",
        "contractor support",
        "construction support",
        "permit support",
        "construction documents",
        "drafting",
        "architectural drafting",
        "structural drafting",
        "shop drawings",
        "as built",
        "as-built",
        "revisions",
        "construction details",
        "3d coordination",
    ],

    "Renovation & Remodeling": [
        "renovation",
        "renovations",
        "remodel",
        "remodeling",
        "remodeler",
        "renovation company",
        "kitchen remodel",
        "bathroom remodel",
        "basement remodel",
        "garage conversion",
        "addition",
        "home addition",
        "existing building",
        "as built",
        "as-built",
        "permit",
    ],

    "Commercial Design & Construction": [
        "commercial",
        "commercial design",
        "commercial construction",
        "office",
        "retail",
        "restaurant",
        "hospitality",
        "warehouse",
        "industrial",
        "tenant improvement",
        "commercial architect",
        "commercial contractor",
        "developer",
        "bim",
        "revit",
        "construction plans",
    ],

    "Roofing Design": [
        "roof",
        "roofs",
        "roofing",
        "roof design",
        "roof plans",
        "roof framing",
        "roof replacement",
        "roof renovation",
        "roof contractor",
        "roofing contractor",
        "structural roof",
        "roof details",
        "roof construction",
    ],

    "Patio, Porch & Pergola Design": [
        "patio",
        "porch",
        "pergola",
        "gazebo",
        "outdoor",
        "outdoor living",
        "outdoor kitchen",
        "patio design",
        "porch design",
        "pergola design",
        "gazebo design",
        "patio plans",
        "porch plans",
        "outdoor design",
    ],
}


def normalize_search_text(text):

    text = str(text or "").lower().strip()

    text = text.replace("-", " ")
    text = text.replace("/", " ")

    text = re.sub(
        r"[^a-z0-9\s]",
        " ",
        text,
    )

    text = re.sub(
        r"\s+",
        " ",
        text,
    )

    return text


def get_matching_services(query):

    query = normalize_search_text(query)

    if not query:
        return []

    query_words = query.split()

    results = []

    for service in OFFICIAL_SERVICES:

        service_normalized = normalize_search_text(
            service
        )

        knowledge_items = [
            normalize_search_text(x)
            for x in SERVICE_KNOWLEDGE.get(
                service,
                []
            )
        ]

        score_value = 0

        if query == service_normalized:
            score_value += 1000

        if service_normalized.startswith(query):
            score_value += 500

        if query in service_normalized:
            score_value += 300

        for word in query_words:

            if word in service_normalized:
                score_value += 150

            for item in knowledge_items:

                if word == item:
                    score_value += 250

                elif item.startswith(word):
                    score_value += 180

                elif word in item:
                    score_value += 100

        for item in knowledge_items:

            if query == item:
                score_value += 400

            elif query in item:
                score_value += 250

        if score_value > 0:

            results.append(
                (
                    service,
                    score_value,
                )
            )

    results.sort(
        key=lambda x: (
            -x[1],
            OFFICIAL_SERVICES.index(x[0]),
        )
    )

    return [
        service
        for service, _
        in results
    ]


def select_service(service):

    st.session_state[
        "keyword_input"
    ] = service


# ============================================================
# FOURSQUARE BUSINESS SEARCH
# ============================================================

def search_foursquare(
    keyword,
    country,
    state,
    county,
    city,
    zip_code,
    limit,
):
    """
    Search businesses using the Foursquare Places API.

    County is included in the Foursquare `near` location hint
    so the search is more geographically specific.
    """

    # --------------------------------------------------------
    # API KEY
    # --------------------------------------------------------

    api_key = os.getenv(
        "FOURSQUARE_API_KEY"
    )

    if not api_key:

        api_key = getattr(
            settings,
            "foursquare_api_key",
            "",
        )

    if not api_key:

        raise RuntimeError(
            "FOURSQUARE_API_KEY was not found. "
            "Make sure it exists in your .env file."
        )

    # --------------------------------------------------------
    # LOCATION
    # --------------------------------------------------------

    location_parts = []

    if city:
        location_parts.append(
            city.strip()
        )

    if county:
        location_parts.append(
            county.strip()
        )

    if state:
        location_parts.append(
            state.strip()
        )

    if country:
        location_parts.append(
            country.strip()
        )

    near = ", ".join(
        location_parts
    )

    if not near:

        raise RuntimeError(
            "Please provide at least a county, state, or country."
        )

    # --------------------------------------------------------
    # LIMIT
    # --------------------------------------------------------

    limit = max(
        1,
        min(
            int(limit),
            50,
        ),
    )

    # --------------------------------------------------------
    # FOURSQUARE API
    # --------------------------------------------------------

    url = (
        "https://places-api.foursquare.com/"
        "places/search"
    )

    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {api_key}",
        "X-Places-Api-Version": "2025-06-17",
    }

    params = {
        "query": keyword,
        "near": near,
        "limit": limit,
        "sort": "RELEVANCE",
        "fields": (
            "fsq_place_id,"
            "name,"
            "categories,"
            "location,"
            "tel,"
            "website,"
            "email"
        ),
    }

    # --------------------------------------------------------
    # REQUEST
    # --------------------------------------------------------

    try:

        response = requests.get(
            url,
            headers=headers,
            params=params,
            timeout=30,
        )

    except requests.RequestException as e:

        raise RuntimeError(
            f"Foursquare connection failed: {e}"
        )

    # --------------------------------------------------------
    # HTTP ERROR
    # --------------------------------------------------------

    if response.status_code != 200:

        try:

            error_data = response.json()

        except Exception:

            error_data = response.text

        raise RuntimeError(
            f"Foursquare API failed "
            f"(HTTP {response.status_code}): "
            f"{error_data}"
        )

    # --------------------------------------------------------
    # JSON
    # --------------------------------------------------------

    try:

        data = response.json()

    except Exception as e:

        raise RuntimeError(
            f"Foursquare returned invalid JSON: {e}"
        )

    places = data.get(
        "results",
        []
    )

    results = []

    # --------------------------------------------------------
    # CONVERT TO LEAD FORMAT
    # --------------------------------------------------------

    for place in places:

        location = (
            place.get("location")
            or {}
        )

        categories = (
            place.get("categories")
            or []
        )

        category_names = []

        for category in categories:

            category_name = category.get(
                "name"
            )

            if category_name:

                category_names.append(
                    category_name
                )

        address = location.get(
            "formatted_address",
            "",
        )

        if not address:

            address_parts = []

            if location.get("address"):
                address_parts.append(
                    location.get("address")
                )

            if location.get("locality"):
                address_parts.append(
                    location.get("locality")
                )

            if location.get("region"):
                address_parts.append(
                    location.get("region")
                )

            if location.get("postcode"):
                address_parts.append(
                    location.get("postcode")
                )

            address = ", ".join(
                str(x)
                for x in address_parts
                if x
            )

        result = {

            "business_name":
                place.get(
                    "name",
                    "",
                ),

            "website":
                place.get(
                    "website",
                    "",
                ),

            "industry":
                (
                    ", ".join(
                        category_names
                    )
                    if category_names
                    else keyword
                ),

            "description":
                "",

            "contact_name":
                "",

            "job_title":
                "",

            "email":
                place.get(
                    "email",
                    "",
                ),

            "phone":
                place.get(
                    "tel",
                    "",
                ),

            "address":
                address,

            "city":
                location.get(
                    "locality",
                    "",
                ),

            "county":
                county or "",

            "state":
                location.get(
                    "region",
                    state or "",
                ),

            "country":
                location.get(
                    "country",
                    country or "",
                ),

            "zip_code":
                location.get(
                    "postcode",
                    zip_code or "",
                ),

            "linkedin_url":
                "",

            "source":
                "Foursquare",

            "lead_score":
                0,

            "lead_status":
                "NEW",

            "email_status":
                "UNKNOWN",

            "email_sent":
                0,

            "sender_name":
                "",

            "campaign_id":
                "",

            "created_at":
                "",

            "updated_at":
                "",

            "sent_at":
                "",

            "ai_analysis":
                "",

            "services":
                ", ".join(
                    category_names
                ),
        }

        results.append(
            result
        )

    return results


# ============================================================
# HEADER
# ============================================================

st.title(
    "🤖 ONEXA CRM"
)

st.caption(
    "Lead Management & Email Automation"
)


# ============================================================
# SIDEBAR
# ============================================================

with st.sidebar:

    st.header("Search")

    if "keyword_input" not in st.session_state:

        st.session_state[
            "keyword_input"
        ] = ""

    keyword = st.text_input(
        "Service / Keyword",
        key="keyword_input",
        placeholder=(
            "Type a service, e.g. "
            "deck, structural, kitchen..."
        ),
    )

    if keyword.strip():

        matching_services = get_matching_services(
            keyword
        )

        if matching_services:

            st.caption(
                "Related ONEXA services:"
            )

            for index, service in enumerate(
                matching_services[:10]
            ):

                st.button(
                    f"➜ {service}",
                    key=(
                        f"service_"
                        f"{index}_"
                        f"{service}"
                    ),
                    width="stretch",
                    on_click=select_service,
                    args=(service,),
                )

        else:

            st.caption(
                "No related official service found."
            )

    country = st.text_input(
        "Country",
        "United States",
    )

    state_options = list(
        COUNTIES_BY_STATE.keys()
    )

    state = st.selectbox(
        "State",
        state_options,
        index=None,
        placeholder="Select a State",
    )

    if state:

        county_options = get_counties(
            state
        )

        county = st.selectbox(
            "County",
            county_options,
            index=None,
            placeholder="Select a County",
        )

    else:

        county = ""

        st.selectbox(
            "County",
            ["Select a State First"],
            disabled=True,
        )

    city = st.text_input(
        "City (Optional)",
        "",
        placeholder="e.g. Savannah",
    )

    zip_code = st.text_input(
        "ZIP Code",
        "",
    )

    limit = st.number_input(
        "Search limit",
        min_value=1,
        max_value=50,
        value=20,
    )

    st.divider()

    dry = st.checkbox(
        "Dry Run",
        settings.dry_run,
    )

    max_send = st.number_input(
        "Max emails/run",
        min_value=1,
        max_value=10,
        value=min(
            settings.max_emails_per_run,
            10,
        ),
    )


# ============================================================
# DASHBOARD STATS
# ============================================================

s = stats()

cols = st.columns(7)

for c, (k, v) in zip(
    cols,
    s.items(),
):

    c.metric(
        k.replace(
            "_",
            " ",
        ).title(),
        v,
    )


# ============================================================
# ACTION BUTTONS
# ============================================================

c1, c2, c3, c4 = st.columns(4)


# ============================================================
# FIND BUSINESSES
# ============================================================

if c1.button(
    "🔎 FIND BUSINESSES",
    width="stretch",
):

    if not keyword.strip():

        st.warning(
            "Please enter a business keyword."
        )

    elif not state:

        st.warning(
            "Please select a U.S. State."
        )

    elif not county:

        st.warning(
            "Please select a County."
        )

    else:

        with st.spinner(
            "Searching businesses with Foursquare..."
        ):

            try:

                raw = search_foursquare(
                    keyword=keyword,
                    country=country,
                    state=state,
                    county=county,
                    city=city,
                    zip_code=zip_code,
                    limit=int(limit),
                )

                normalized = [
                    normalize(
                        x,
                        "Foursquare",
                    )
                    for x in raw
                ]

                leads = deduplicate(
                    normalized
                )

                upsert_leads(
                    leads
                )

                st.success(
                    f"Found {len(leads)} unique businesses."
                )

                if leads:

                    st.dataframe(
                        display_safe_df(
                            leads
                        ),
                        width="stretch",
                    )

                else:

                    st.info(
                        "Foursquare returned no businesses "
                        "for this search."
                    )

            except Exception as e:

                st.error(
                    f"Business search failed: {e}"
                )


# ============================================================
# QUALIFY LEADS
# ============================================================

if c2.button(
    "🎯 QUALIFY LEADS",
    width="stretch",
):

    with st.spinner(
        "Enriching, analyzing proposals, and scoring leads..."
    ):

        leads = get_all()

        scraper = WebsiteScraper()

        ai = (
            GeminiClient()
            if settings.gemini_api_key
            else None
        )

        for lead in leads:

            # ------------------------------------------------
            # WEBSITE ENRICHMENT
            # ------------------------------------------------

            if lead.get("website"):

                try:

                    enriched = scraper.enrich(
                        lead["website"]
                    )

                    lead.update(
                        {
                            k: v
                            for k, v in enriched.items()
                            if v
                        }
                    )

                except Exception as e:

                    lead["last_error"] = str(e)

            # ------------------------------------------------
            # PROPOSAL ENGINE ANALYSIS
            # ------------------------------------------------

            try:

                proposal_analysis = analyze_lead(

                    company_name=lead.get(
                        "business_name",
                        "",
                    ),

                    category=lead.get(
                        "industry",
                        "",
                    ),

                    description=lead.get(
                        "description",
                        "",
                    ),

                    website=lead.get(
                        "website",
                        "",
                    ),

                    website_text=lead.get(
                        "website_text",
                        "",
                    ),
                )

                # --------------------------------------------
                # LEAD QUALITY
                # --------------------------------------------

                lead[
                    "proposal_lead_quality"
                ] = proposal_analysis.get(
                    "lead_quality",
                    "",
                )

                lead[
                    "proposal_lead_quality_score"
                ] = proposal_analysis.get(
                    "lead_quality_score",
                    0,
                )

                lead[
                    "proposal_lead_quality_reasons"
                ] = proposal_analysis.get(
                    "lead_quality_reasons",
                    [],
                )

                # --------------------------------------------
                # RECOMMENDED PROPOSAL
                # --------------------------------------------

                lead[
                    "recommended_proposal"
                ] = proposal_analysis.get(
                    "recommended_proposal",
                    "",
                )

                lead[
                    "recommended_proposal_id"
                ] = proposal_analysis.get(
                    "recommended_proposal_id",
                    "",
                )

                lead[
                    "proposal_relevance_score"
                ] = proposal_analysis.get(
                    "proposal_relevance_score",
                    0,
                )

                # --------------------------------------------
                # RELEVANT PROPOSAL LINES
                # --------------------------------------------

                lead[
                    "relevant_proposal_lines"
                ] = proposal_analysis.get(
                    "relevant_proposal_lines",
                    [],
                )

                # --------------------------------------------
                # COMPETITOR SIGNALS
                # --------------------------------------------

                lead[
                    "competitor_signals"
                ] = proposal_analysis.get(
                    "competitor_signals",
                    [],
                )

                # --------------------------------------------
                # ALL PROPOSAL MATCHES
                # --------------------------------------------

                lead[
                    "proposal_matches"
                ] = proposal_analysis.get(
                    "all_proposal_matches",
                    [],
                )

            except Exception as e:

                lead[
                    "proposal_analysis_error"
                ] = str(e)

            # ------------------------------------------------
            # LEAD SCORING
            # ------------------------------------------------

            lead[
                "lead_score"
            ], lead[
                "lead_status"
            ] = score(
                lead,
                keyword,
                state,
                city,
            )

            # ------------------------------------------------
            # AI QUALIFICATION
            # ------------------------------------------------

            if (
                ai
                and lead["lead_score"] >= 60
            ):

                try:

                    lead[
                        "ai_analysis"
                    ] = qualify(
                        ai,
                        lead,
                        keyword,
                    )

                except Exception as e:

                    lead[
                        "ai_analysis"
                    ] = {
                        "error": str(e)
                    }

        # ----------------------------------------------------
        # SAVE ALL UPDATED LEADS
        # ----------------------------------------------------

        upsert_leads(
            leads
        )

        st.success(
            "Qualification complete."
        )

        # ----------------------------------------------------
        # DISPLAY RESULTS
        # ----------------------------------------------------

        st.dataframe(
            display_safe_df(
                leads
            ),
            width="stretch",
        )


# ============================================================
# EXPORT TO EXCEL
# ============================================================

if c3.button(
    "📊 EXPORT TO EXCEL",
    width="stretch",
):

    try:

        p = export_xlsx()

        st.success(
            f"Excel exported: {p}"
        )

        with open(
            p,
            "rb",
        ) as file:

            st.download_button(
                "Download Excel",
                file,
                file_name="qualified_leads.xlsx",
                width="stretch",
            )

    except Exception as e:

        st.error(
            f"Excel export failed: {e}"
        )


# ============================================================
# SEND EMAILS
# ============================================================

if c4.button(
    "📧 SEND 10 QUALITY EMAILS",
    width="stretch",
):

    # ========================================================
    # DEBUG INFORMATION
    # ========================================================

    all_leads = get_all()

    st.write(
        "### SEND DEBUG"
    )

    st.write(
        "Total leads:",
        len(all_leads),
    )

    debug_data = []

    for lead in all_leads:

        debug_data.append(
            {
                "Business":
                    lead.get(
                        "business_name",
                        "",
                    ),

                "Email":
                    lead.get(
                        "email",
                        "",
                    ),

                "Email Status":
                    lead.get(
                        "email_status",
                        "",
                    ),

                "Lead Status":
                    lead.get(
                        "lead_status",
                        "",
                    ),

                "Lead Score":
                    lead.get(
                        "lead_score",
                        0,
                    ),

                "Email Sent":
                    lead.get(
                        "email_sent",
                        0,
                    ),
            }
        )

    if debug_data:

        st.dataframe(
            pd.DataFrame(
                debug_data
            ),
            width="stretch",
        )

    else:

        st.info(
            "There are currently no leads in the database."
        )

    # ========================================================
    # GET SENDABLE LEADS
    # ========================================================

    sendable_debug = get_sendable()

    st.write(
        "Sendable leads:",
        len(sendable_debug),
    )

    # ========================================================
    # TEMPORARY TEST
    # ========================================================
    # We intentionally do not use select_top() here because
    # we are testing get_sendable() directly.

    leads = sendable_debug[
        :int(max_send)
    ]

    # ========================================================
    # NO LEADS
    # ========================================================

    if not leads:

        st.warning(
            "No eligible leads are currently available."
        )

    # ========================================================
    # FEWER THAN REQUESTED
    # ========================================================

    elif len(leads) < int(max_send):

        st.warning(
            f"Only {len(leads)} leads are currently available."
        )

    # ========================================================
    # SEND EMAILS
    # ========================================================

    else:

        cid = campaign_id()

        st.info(
            f"Starting campaign: {cid}"
        )

        template = load_template()

        # ----------------------------------------------------
        # AI CLIENT
        # ----------------------------------------------------

        ai = (
            GeminiClient()
            if settings.gemini_api_key
            else None
        )

        # ----------------------------------------------------
        # SMTP MAILER
        # ----------------------------------------------------

        mailer = None

        if not dry:

            try:

                mailer = SMTPMailer()

                st.info(
                    "SMTP mailer initialized."
                )

            except Exception as e:

                st.error(
                    f"SMTP initialization failed: {e}"
                )

                st.code(
                    traceback.format_exc()
                )

                st.stop()

        # ----------------------------------------------------
        # RESULTS
        # ----------------------------------------------------

        results = []

        # ====================================================
        # PROCESS EACH LEAD
        # ====================================================

        for index, lead in enumerate(
            leads,
            start=1,
        ):

            business_name = lead.get(
                "business_name",
                "",
            )

            email = lead.get(
                "email",
                "",
            )

            st.write(
                f"Processing {index}/{len(leads)}: "
                f"{business_name} → {email}"
            )

            try:

                # --------------------------------------------
                # VALIDATE EMAIL
                # --------------------------------------------

                if not email:

                    raise RuntimeError(
                        "Lead has no email address."
                    )

                # --------------------------------------------
                # GENERATE EMAIL
                # --------------------------------------------

                if ai:

                    st.write(
                        "Generating AI email..."
                    )

                    subject, body = generate_email(
                        ai,
                        lead,
                        template,
                    )

                else:

                    st.write(
                        "Using template email..."
                    )

                    subject = (
                        template["subject"]
                        .replace(
                            "{{business_name}}",
                            business_name,
                        )
                    )

                    body = (
                        template["body"]
                        .replace(
                            "{{business_name}}",
                            business_name,
                        )
                        .replace(
                            "{{city}}",
                            lead.get(
                                "city",
                                "",
                            ),
                        )
                        .replace(
                            "{{sender_name}}",
                            settings.sender_name,
                        )
                    )

                # --------------------------------------------
                # CHECK GENERATED EMAIL
                # --------------------------------------------

                if not subject:

                    raise RuntimeError(
                        "Generated email subject is empty."
                    )

                if not body:

                    raise RuntimeError(
                        "Generated email body is empty."
                    )

                # --------------------------------------------
                # DRY RUN
                # --------------------------------------------

                if dry:

                    status = "DRY RUN"

                    st.warning(
                        f"DRY RUN — not sending to {email}"
                    )

                # --------------------------------------------
                # REAL SMTP SEND
                # --------------------------------------------

                else:

                    st.write(
                        f"Sending email to {email}..."
                    )

                    mailer.send(
                        email,
                        subject,
                        body,
                        sender_name=settings.sender_name,
                    )

                    # ----------------------------------------
                    # MARK SENT
                    # ----------------------------------------

                    lead.update(
                        email_sent=1,
                        lead_status="SENT",
                        email_status="SENT",
                        sent_at=now_iso(),
                        campaign_id=cid,
                    )

                    upsert_leads(
                        [lead]
                    )

                    status = "SENT"

                    st.success(
                        f"Email sent successfully to {email}"
                    )

                # --------------------------------------------
                # RESULT
                # --------------------------------------------

                results.append(
                    {
                        "business":
                            business_name,

                        "email":
                            email,

                        "subject":
                            subject,

                        "status":
                            status,
                    }
                )

            except Exception as e:

                # --------------------------------------------
                # FULL ERROR
                # --------------------------------------------

                error_details = traceback.format_exc()

                st.error(
                    f"FAILED: {business_name}"
                )

                st.code(
                    error_details
                )

                results.append(
                    {
                        "business":
                            business_name,

                        "email":
                            email,

                        "subject":
                            "",

                        "status":
                            f"FAILED: {e}",
                    }
                )

        # ====================================================
        # SEND RESULTS
        # ====================================================

        st.subheader(
            f"Campaign: {cid}"
        )

        if results:

            st.dataframe(
                pd.DataFrame(
                    results
                ),
                width="stretch",
            )

        # ----------------------------------------------------
        # SUMMARY
        # ----------------------------------------------------

        sent_count = sum(
            1
            for result in results
            if result["status"] == "SENT"
        )

        dry_count = sum(
            1
            for result in results
            if result["status"] == "DRY RUN"
        )

        failed_count = sum(
            1
            for result in results
            if result["status"].startswith(
                "FAILED"
            )
        )

        st.divider()

        st.write(
            "### SEND SUMMARY"
        )

        summary_cols = st.columns(3)

        summary_cols[0].metric(
            "Successfully Sent",
            sent_count,
        )

        summary_cols[1].metric(
            "Dry Run",
            dry_count,
        )

        summary_cols[2].metric(
            "Failed",
            failed_count,
        )


# ============================================================
# ALL LEADS
# ============================================================

st.divider()

st.subheader(
    "Qualified Leads"
)

all_leads = get_all()

if all_leads:

    st.dataframe(
        display_safe_df(
            all_leads
        ),
        width="stretch",
    )

else:

    st.info(
        "No leads found yet. "
        "Use FIND BUSINESSES to start."
    )
