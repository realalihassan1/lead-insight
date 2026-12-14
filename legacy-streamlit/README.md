# Original Streamlit app (reference only)

`app.py` is the original Streamlit UI, kept unchanged as the specification the
Next.js + FastAPI version was checked against (see `../PARITY.md`).

Its logic now lives in:
- `backend/pipeline.py` — FIND BUSINESSES, QUALIFY LEADS, SEND 10 QUALITY EMAILS
- `backend/providers/foursquare_provider.py` — `search_foursquare()`
- `backend/services_catalog.py` — OFFICIAL_SERVICES, SERVICE_KNOWLEDGE, autocomplete, counties

It is not meant to be run from this folder: the modules it imports are in `backend/`.
`requirements.txt` here is the original dependency list (it includes Streamlit).
