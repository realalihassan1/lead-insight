from enrichment.email_verifier import validate
# Foursquare stores US states as 2-letter codes ("AL"), the UI sends full names ("Alabama").
STATE_CODES={'alabama':'al','alaska':'ak','arizona':'az','arkansas':'ar','california':'ca','colorado':'co','connecticut':'ct','delaware':'de','district of columbia':'dc','florida':'fl','georgia':'ga','hawaii':'hi','idaho':'id','illinois':'il','indiana':'in','iowa':'ia','kansas':'ks','kentucky':'ky','louisiana':'la','maine':'me','maryland':'md','massachusetts':'ma','michigan':'mi','minnesota':'mn','mississippi':'ms','missouri':'mo','montana':'mt','nebraska':'ne','nevada':'nv','new hampshire':'nh','new jersey':'nj','new mexico':'nm','new york':'ny','north carolina':'nc','north dakota':'nd','ohio':'oh','oklahoma':'ok','oregon':'or','pennsylvania':'pa','rhode island':'ri','south carolina':'sc','south dakota':'sd','tennessee':'tn','texas':'tx','utah':'ut','vermont':'vt','virginia':'va','washington':'wa','west virginia':'wv','wisconsin':'wi','wyoming':'wy'}
def state_matches(l,state):
 lead_state=str(l.get('state','')).strip().lower(); want=state.strip().lower()
 return want in ' '.join(str(l.get(k,'')) for k in ['state','city','country']).lower() or lead_state==STATE_CODES.get(want,want) or STATE_CODES.get(lead_state,lead_state)==STATE_CODES.get(want,want)
QUALIFY_THRESHOLD=40

# Keep broad category matching disabled: active qualification requires a match
# to the search term rather than inheriting the retired architecture lead pool.
SEARCH_RELEVANCE_GROUPS = ()


def _search_matches(text, keyword):
    text = str(text or "").lower()
    phrase = str(keyword or "").strip().lower()
    if phrase and phrase in text:
        return True
    tokens = [token for token in phrase.split() if len(token) > 2]
    # Ignore generic tokens that create unrelated matches such as "AI" or
    # "web"; use the whole phrase or sufficiently specific tokens only.
    specific = [token for token in tokens if len(token) >= 4 and token not in {"with", "from", "into", "business", "company", "service", "services"}]
    if specific and all(token in text for token in specific):
        return True
    return any(any(alias in text for alias in group) and any(alias in phrase for alias in group)
               for group in SEARCH_RELEVANCE_GROUPS)


def email_validity(lead):
    """Return VALID, INVALID, or UNKNOWN without conflating unavailable verification with failure."""
    current = str(lead.get("email_status") or "").strip().upper()
    email = str(lead.get("email") or "").strip()
    if not email:
        return "UNKNOWN"
    syntax = validate(email)
    if syntax == "INVALID":
        return "INVALID"
    if current == "BOUNCED":
        return "INVALID"
    # A prior syntactic result is safe to reuse. UNKNOWN is not a negative.
    return "VALID" if current in {"VALID", "VERIFIED"} or syntax == "VALID" else "UNKNOWN"


def business_relevant(lead, keyword, state="", city=""):
    """Lightweight relevance from existing business/search fields only."""
    text = " ".join(str(lead.get(k, "")) for k in ("business_name", "industry", "description", "services")).lower()
    matches_target = _search_matches(text, keyword)
    location_present = bool(state or city)
    matches_location = state_matches(lead, state) if state else (city.lower() in " ".join(str(lead.get(k, "")) for k in ("city", "state", "country")).lower() if city else True)
    # If the provider omitted location data, keep a target-matching business
    # for review rather than falsely classifying it as irrelevant.
    location_unknown = location_present and not any(str(lead.get(k) or "").strip() for k in ("state", "city", "country"))
    return matches_target and (matches_location or location_unknown), matches_target, matches_location, location_unknown


def qualify_lead(lead, keyword, state="", city=""):
    """Apply exactly two rules: business relevance and suitable email status."""
    validity = email_validity(lead)
    relevant, matches_target, matches_location, location_unknown = business_relevant(lead, keyword, state, city)
    lead["email_status"] = validity
    lead["lead_score"] = 0
    lead["qualification_reason"] = ""

    if not relevant:
        lead["lead_status"] = "REJECTED"
        lead["qualification_reason"] = "Business does not match the requested business type or location."
    elif validity == "INVALID":
        lead["lead_status"] = "REJECTED"
        lead["qualification_reason"] = "No suitable syntactically valid email address is available."
    elif validity == "UNKNOWN" or location_unknown:
        lead["lead_status"] = "REVIEW"
        lead["qualification_reason"] = "Business appears relevant, but email validity or location is unknown."
    else:
        lead["lead_status"] = "QUALIFIED"
        lead["qualification_reason"] = "Business matches the target and has a syntactically valid email."
    return lead["lead_status"]


def score(l, keyword, state="", city=""):
    """Backward-compatible wrapper returning legacy (score,status) shape."""
    status = qualify_lead(l, keyword, state, city)
    return int(l.get("lead_score") or 0), status
