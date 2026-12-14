"""
ONEXA CRM — FastAPI backend.

Run from the backend/ directory:
    uvicorn api.main:app --reload --port 8000
"""

import sys
import threading
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import List, Optional

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi import FastAPI, HTTPException, Query, Request  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import JSONResponse, Response  # noqa: E402

from config.settings import settings  # noqa: E402
from database.db import (  # noqa: E402
    DISCARD_REASONS,
    get_all,
    get_by_ids,
    get_by_status,
    get_by_search_batch,
    get_discarded,
    get_email_log,
    get_recent_qualified,
    get_sendable,
    get_sent_leads,
    init_db,
    init_email_log,
    init_search_runs,
    latest_search_run,
    discard_lead,
    restore_lead,
    stats,
)
from exports.excel_exporter import SCOPES, export_xlsx  # noqa: E402
import pipeline
from discovery import status as discovery_status  # noqa: E402
import services_catalog  # noqa: E402

from api import jobs  # noqa: E402
from api.crm_routes import router as crm_router  # noqa: E402
from api.outreach_routes import router as outreach_router  # noqa: E402
from api.workflow_routes import router as workflow_router  # noqa: E402
from api.extractor_routes import router as extractor_router  # noqa: E402
from api.schemas import DiscardRequest, QualifyRequest, SearchRequest, SendRequest  # noqa: E402
from config import app_settings  # noqa: E402
from database.crm_db import init_crm  # noqa: E402
from database import outreach_db
from database.outreach_db import (campaign_overview, drafts_for_leads, init_outreach,
                                  recover_campaign_executions, recover_queue_jobs)  # noqa: E402
from mailer import accounts  # noqa: E402
import auth  # noqa: E402
from api.auth_routes import router as auth_router, admin_router  # noqa: E402
from api.auth_routes import require_active_admin  # noqa: E402

@asynccontextmanager
async def lifespan(_app):
    init_db()
    init_email_log()
    init_search_runs()
    init_outreach()
    init_crm()
    from extractor.database import init_extractor
    init_extractor()
    accounts.ensure_env_account()
    auth.seed_admin()
    from campaign_queue import start_workers, stop_workers
    recover_campaign_executions()
    recover_queue_jobs()
    start_workers()
    try:
        yield
    finally:
        stop_workers()


app = FastAPI(
    lifespan=lifespan,
    title="ONEXA CRM API",
    description="Lead Management & Email Automation",
    version="2.0.0",
)

app.include_router(outreach_router)
app.include_router(workflow_router)
app.include_router(extractor_router)
app.include_router(crm_router)
app.include_router(auth_router)
app.include_router(admin_router)

# Install CORS as the outermost ASGI middleware. Starlette's decorator-style
# HTTP middleware can otherwise receive OPTIONS first and authenticate it.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "X-Export-Rows", "X-Export-Scope"],
)

@app.middleware("http")
async def require_login(request: Request, call_next):
    """Require active accounts on CRM APIs, leaving health/config/signup public."""
    public = {"/api/health", "/api/config", "/api/auth/register", "/api/auth/login", "/openapi.json", "/docs", "/redoc"}
    path_parts = request.url.path.strip("/").split("/")
    # Unsubscribe tokens are bearer credentials in the URL and must work for
    # recipients who do not have an ONEXA account (RFC 8058 one-click POST).
    public_unsubscribe = len(path_parts) == 3 and path_parts[:2] == ["api", "unsubscribe"] and bool(path_parts[2])
    if settings.auth_enabled and request.method == "OPTIONS":
        return await call_next(request)
    if settings.auth_enabled and request.url.path.startswith("/api/admin/"):
        try:
            require_active_admin(request)
        except HTTPException as exc:
            return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
    if settings.auth_enabled and request.url.path.startswith("/api/") and request.url.path not in public and not public_unsubscribe:
        try:
            auth.current_user(request)
        except HTTPException as exc:
            return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
    return await call_next(request)


_export_lock = threading.Lock()


def _busy_response(e: jobs.JobBusy):
    return JSONResponse(
        status_code=409,
        content={
            "detail": "Another operation is already running. Wait for it to finish.",
            "active_job": e.job,
        },
    )


# ============================================================
# HEALTH / CONFIG / STATS
# ============================================================

@app.get("/api/health")
def health():
    try:
        s = stats()
        db_ok = True
        db_error = ""
    except Exception as e:  # pragma: no cover
        s, db_ok, db_error = None, False, str(e)
    return {
        "status": "ok" if db_ok else "degraded",
        "database": {"ok": db_ok, "error": db_error, "path": str(settings.database_path)},
        "active_job": jobs.active_job(),
        "time": datetime.now().isoformat(timespec="seconds"),
    }


@app.get("/api/config")
def public_config():
    """Non-secret configuration for the UI. Secrets are never returned."""
    s = app_settings.get_all()
    ident = app_settings.identity()
    return {
        "dry_run_default": s["default_dry_run"],
        "max_emails_per_run": s["max_emails_per_run"],
        "gemini_model": settings.gemini_model,
        "sender": {
            "name": ident["name"],
            "title": ident["title"],
            "company": ident["company"],
            "website": ident["website"],
            "email": ident["email"],
            "from_address": settings.smtp_username,
        },
        "configured": {
            "gemini": bool(settings.gemini_api_key),
            "foursquare": bool(settings.foursquare_api_key),
            "smtp": bool(settings.smtp_host and settings.smtp_username and settings.smtp_password),
            "email_finder": bool(settings.email_finder_api_key),
            "email_verification": bool(settings.email_verification_api_key),
            "osm": discovery_status.osm_status()["ok"],
            "overture": discovery_status.overture_status()["ok"],
        },
        # Ordered list for the integrations panel (ONEXA Personalized
        # Intelligence first). Status only - never secrets.
        "integrations": discovery_status.integrations(),
        "smtp": {"host": settings.smtp_host, "port": settings.smtp_port, "tls": settings.smtp_use_tls},
        "counties_error": services_catalog.COUNTIES_ERROR,
    }


@app.post("/api/integrations/{key}/check")
def check_integration(key: str):
    """Live connectivity check for OpenStreetMap or Overture (authenticated)."""
    try:
        return discovery_status.check(key)
    except KeyError:
        raise HTTPException(404, "Live checks are available for 'osm' and 'overture'.")


@app.get("/api/stats")
def get_stats():
    return stats()


# ============================================================
# SERVICES / LOCATIONS
# ============================================================

@app.get("/api/services")
def list_services():
    return {"services": services_catalog.OFFICIAL_SERVICES}


@app.get("/api/services/suggest")
def suggest_services(q: str = "", limit: int = Query(10, ge=1, le=20)):
    return {"query": q, "suggestions": services_catalog.get_matching_services(q)[:limit]}


@app.get("/api/locations/states")
def list_states():
    return {
        "states": list(services_catalog.COUNTIES_BY_STATE.keys()),
        "error": services_catalog.COUNTIES_ERROR,
    }


@app.get("/api/locations/regions")
def list_regions(country: str):
    """Return the region list for the selected country identifier."""
    normalized = " ".join(country.casefold().replace("_", " ").replace("-", " ").split())
    aliases = {
        "united states": "United States", "us": "United States", "usa": "United States",
        "canada": "Canada", "ca": "Canada",
        "united arab emirates": "United Arab Emirates", "uae": "United Arab Emirates", "ae": "United Arab Emirates",
        "pakistan": "Pakistan", "pk": "Pakistan",
    }
    canonical = aliases.get(normalized)
    if not canonical:
        raise HTTPException(422, f"Unsupported country: {country}")
    if canonical == "United States":
        regions = [{"name": state, "code": ""} for state in services_catalog.COUNTIES_BY_STATE]
        error = services_catalog.COUNTIES_ERROR
    elif canonical == "Canada":
        regions = [{"name": name, "code": code} for name, code in services_catalog.CANADIAN_PROVINCES]
        error = ""
    elif canonical == "United Arab Emirates":
        regions = [{"name": name, "code": code} for name, code in services_catalog.UAE_EMIRATES]
        error = ""
    else:
        regions = [{"name": name, "code": code} for name, code in services_catalog.PAKISTAN_REGIONS]
        error = ""
    return {"country": canonical, "regions": regions, "error": error}


@app.get("/api/locations/regions/{country}")
def list_regions_by_path(country: str):
    return list_regions(country)


@app.get("/api/locations/provinces")
def list_provinces():
    return {"provinces": [{"name": name, "code": code} for name, code in services_catalog.CANADIAN_PROVINCES]}


@app.get("/api/locations/emirates")
def list_emirates():
    return {"emirates": [{"name": name, "code": code} for name, code in services_catalog.UAE_EMIRATES]}


@app.get("/api/locations/provinces/uae")
def list_uae_provinces():
    return {"provinces": [{"name": name, "code": code} for name, code in services_catalog.UAE_EMIRATES]}


@app.get("/api/locations/provinces/pakistan")
def list_pakistan_regions():
    return {"provinces": [{"name": name, "code": code} for name, code in services_catalog.PAKISTAN_REGIONS]}


@app.get("/api/locations/counties")
def list_counties(state: str):
    if state not in services_catalog.COUNTIES_BY_STATE:
        raise HTTPException(404, f"Unknown state: {state}")
    return {"state": state, "counties": services_catalog.get_counties(state)}


# ============================================================
# LEADS
# ============================================================

STATUS_GROUPS = {
    "qualified": ["QUALIFIED", "READY"],
    "review": ["REVIEW"],
    "rejected": ["REJECTED"],
    "new": ["NEW"],
    "sent": ["SENT"],
    "discarded": ["DISCARDED"],
}


@app.get("/api/leads")
def list_leads(status: Optional[str] = None):
    """All leads (ordered by score, like the original 'Qualified Leads' table),
    optionally filtered by lead_status (comma separated)."""
    if status:
        return {"leads": get_by_status([s.strip() for s in status.split(",") if s.strip()])}
    return {"leads": get_all()}


@app.get("/api/leads/qualified")
def list_qualified():
    return {"leads": get_by_status(STATUS_GROUPS["qualified"])}


@app.get("/api/leads/sendable")
def list_sendable():
    """Leads that pass the original get_sendable() rules."""
    return {"leads": get_sendable(limit=None)}


@app.get("/api/leads/sent")
def list_sent():
    return {"leads": get_sent_leads()}


# ------------------------------------------------------------
# Recent qualified leads + manual discard
#
# Declared before /api/leads/{lead_id} so the static paths win.
# ------------------------------------------------------------

@app.get("/api/leads/recent-qualified")
def recent_qualified(limit: int = Query(50, ge=1, le=200)):
    """
    Qualified leads that have not actually been emailed yet, across every
    search. Each row carries the status of its latest email draft so the UI
    can show writing/sending progress without a second request.
    """
    leads = get_recent_qualified(limit=limit)

    # One row per business: repeated searches can leave the same address in
    # more than one row, and the list must not show it twice.
    seen, unique = set(), []
    for l in leads:
        key = (str(l.get("email") or "").strip().lower()
               or f"{str(l.get('business_name') or '').strip().lower()}|{str(l.get('website') or '').strip().lower()}")
        if key in seen:
            continue
        seen.add(key)
        unique.append(l)

    drafts = drafts_for_leads([l["id"] for l in unique])
    for l in unique:
        d = drafts.get(l["id"])
        l["draft_id"] = d["id"] if d else None
        l["draft_status"] = d["status"] if d else None
        l["draft_campaign_id"] = d.get("campaign_id") if d else None
    return {"leads": unique}


@app.get("/api/leads/discarded")
def list_discarded(limit: int = Query(200, ge=1, le=1000)):
    """Discarded leads (kept, not deleted) so they can be reviewed or restored."""
    return {"leads": get_discarded(limit=limit)}


@app.get("/api/leads/discard-reasons")
def discard_reasons():
    """The canonical discard reasons, so the UI never drifts from the backend."""
    return {"reasons": list(DISCARD_REASONS)}


@app.post("/api/leads/{lead_id}/discard")
def discard(lead_id: int, req: DiscardRequest):
    try:
        return discard_lead(lead_id, reason=req.reason, note=req.note)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(409, str(e))


@app.post("/api/leads/{lead_id}/restore")
def restore(lead_id: int):
    try:
        return restore_lead(lead_id)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(409, str(e))


def _validate_search_location(req: SearchRequest):
    """Existing country / region / county rules (USA, Canada, UAE, Pakistan)."""
    if req.country == "Pakistan":
        region = req.administrative_region or req.state
        if region not in {name for name, _ in services_catalog.PAKISTAN_REGIONS}:
            raise HTTPException(422, "Please select a Pakistan Province / Administrative Region.")
        if req.district:
            req.district = req.district.strip()
        req.administrative_region = region
        req.state = region
        req.county = req.district
    elif req.country == "United Arab Emirates":
        emirate = req.emirate or req.state
        if emirate not in {name for name, _ in services_catalog.UAE_EMIRATES}:
            raise HTTPException(422, "Please select a UAE Emirate.")
        req.emirate = emirate
        req.state = emirate
        req.county = ""
    elif req.country == "Canada":
        province = req.province or req.state
        if province not in {name for name, _ in services_catalog.CANADIAN_PROVINCES}:
            raise HTTPException(422, "Please select a Canadian Province.")
        req.state = province
        req.province = province
    else:
        if req.state not in services_catalog.COUNTIES_BY_STATE:
            raise HTTPException(422, "Please select a U.S. State.")
        if req.county not in services_catalog.get_counties(req.state):
            raise HTTPException(422, "Please select a County.")


def _discovery_job(req: SearchRequest):
    def run(progress, log, partial=None):
        return pipeline.find_businesses(
            req.keyword, req.country, req.state, req.county,
            req.city, req.zip_code, req.limit, log=log,
            quantity_enabled=bool(req.quantity_enabled and req.limit),
            sources=req.search_sources, progress=progress, partial=partial,
        )
    return run


@app.post("/api/leads/discover", status_code=202)
def discover_businesses(req: SearchRequest):
    """
    Multi-source business discovery as a background job (the UI polls
    GET /api/jobs/{id}). Searches Foursquare, OpenStreetMap and Overture,
    expands geographically, merges duplicates and returns every matching
    business. No qualification runs here.
    """
    _validate_search_location(req)
    try:
        job = jobs.start_job("search", req.model_dump(), _discovery_job(req))
    except jobs.JobBusy as e:
        return _busy_response(e)
    return job


@app.post("/api/leads/search")
def search_leads(req: SearchRequest):
    _validate_search_location(req)

    params = req.model_dump()
    try:
        job = jobs.start_job(
            "search",
            params,
            _discovery_job(req),
            sync=True,
        )
    except jobs.JobBusy as e:
        return _busy_response(e)

    if job["status"] == "failed":
        code = 400 if job["error_type"] == "PipelineError" else 502
        raise HTTPException(code, f"Business search failed: {job['error']}")

    return {**job["result"], "job_id": job["id"], "stats": stats()}


@app.get("/api/leads/last-search")
def last_search():
    """
    The most recent FIND BUSINESSES run and the leads it produced.

    This is exactly the set QUALIFY will process, so the UI can say what is
    about to be qualified before it starts. (Declared before
    /api/leads/{lead_id} so the id matcher does not swallow it.)
    """
    run = latest_search_run()
    if not run:
        return {"run": None, "leads": []}
    return {"run": run, "leads": get_by_search_batch(str(run["id"]))}


@app.post("/api/leads/qualify", status_code=202)
def qualify_leads(req: QualifyRequest):
    # Scoped by design: qualify only the latest search's businesses.
    run = latest_search_run()
    if not run:
        raise HTTPException(
            400,
            "No recent search found. Run FIND BUSINESSES first — "
            "Qualify only processes the businesses from your latest search.",
        )

    try:
        job = jobs.start_job(
            "qualify",
            req.model_dump(),
            lambda progress, log: pipeline.qualify_leads(
                req.keyword, req.state or "", req.city, progress=progress, log=log,
            ),
        )
    except jobs.JobBusy as e:
        return _busy_response(e)
    return {**job, "batch": str(run["id"]), "batch_run": run}


@app.post("/api/leads/find-and-qualify", status_code=202)
def find_and_qualify(req: SearchRequest):
    """
    One-click lead generation: search, then qualify exactly that batch.

    Runs as a single background job so the single-page UI can show real
    progress. The two underlying steps are the same functions the separate
    FIND BUSINESSES and QUALIFY LEADS endpoints use.
    """
    _validate_search_location(req)

    try:
        job = jobs.start_job(
            "find_qualify",
            req.model_dump(),
            lambda progress, log: pipeline.find_and_qualify(
                req.keyword, req.country, req.state, req.county,
                req.city, req.zip_code, req.limit,
                progress=progress, log=log,
                quantity_enabled=bool(req.quantity_enabled and req.limit),
                sources=req.search_sources,
            ),
        )
    except jobs.JobBusy as e:
        return _busy_response(e)

    return {**job, "stats": stats()}


@app.get("/api/leads/export")
def export_leads(
    scope: str = Query("qualified", description="all | qualified | sendable | sent"),
    ids: Optional[List[int]] = Query(None, description="Export only these lead ids"),
):
    if scope not in SCOPES:
        raise HTTPException(422, f"scope must be one of {', '.join(SCOPES)}")

    with _export_lock:
        try:
            if scope == "all" and not ids:
                # Original export: all leads -> exports/qualified_leads.xlsx
                path = export_xlsx()
            else:
                name = "selected" if ids else scope
                path = export_xlsx(
                    scope=scope,
                    ids=ids,
                    path=Path(settings.export_dir) / f"{name}_leads.xlsx",
                )
        except Exception as e:
            raise HTTPException(500, f"Excel export failed: {e}")

        import openpyxl

        wb = openpyxl.load_workbook(path, read_only=True)
        n_rows = max(0, wb.active.max_row - 1)
        wb.close()

        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        label = "selected" if ids else scope
        filename = f"onexa_{label}_leads_{ts}.xlsx"

        # Read into memory so a concurrent export can't swap the file mid-send.
        data = Path(path).read_bytes()

    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Export-Rows": str(n_rows),
            "X-Export-Scope": label,
        },
    )


@app.get("/api/leads/{lead_id}")
def get_lead(lead_id: int):
    r = get_by_ids([lead_id])
    if not r:
        raise HTTPException(404, "Lead not found")
    return r[0]


# ============================================================
# CAMPAIGNS
# ============================================================

@app.post("/api/campaigns/send", status_code=202)
def send_campaign(req: SendRequest):
    """
    Legacy one-step send. Dry runs (preview only) still work. Real sending
    always goes through review: POST /api/drafts/generate, approve each
    draft, then POST /api/drafts/send.
    """
    if not req.dry_run:
        raise HTTPException(
            400,
            "Live sending now requires review: generate drafts, review and approve them "
            "on the Review & Send page, then send the approved drafts.",
        )

    try:
        job = jobs.start_job(
            "send",
            req.model_dump(),
            lambda progress, log: pipeline.send_campaign(
                req.dry_run, req.max_send, progress=progress, log=log,
                lead_ids=req.lead_ids,
            ),
        )
    except jobs.JobBusy as e:
        return _busy_response(e)
    return job


@app.get("/api/campaigns/history")
def campaign_history(limit: int = Query(500, ge=1, le=5000), period: str = Query("all", pattern="^(hour|24h|month|all)$")):
    campaigns = campaign_overview()
    return {
        "campaigns": outreach_db.filter_campaign_history(campaigns, period),
        "log": get_email_log(limit=limit),
        "sent_leads": get_sent_leads(),
        "period": period,
    }


@app.get("/api/campaigns/{cid}/log")
def campaign_log(cid: str):
    return {"campaign_id": cid, "log": get_email_log(campaign=cid, limit=5000)}


# ============================================================
# JOBS
# ============================================================

@app.get("/api/jobs")
def list_jobs():
    return {"jobs": jobs.list_jobs(), "active": jobs.active_job()}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    j = jobs.get_job(job_id)
    if not j:
        raise HTTPException(404, "Job not found (the backend may have restarted).")
    if j.get("type") == "website_extractor":
        # Extractor failures are summarized in the public error field; do not
        # return the shared runner's traceback logs for this job type.
        return {key: value for key, value in j.items() if key not in {"logs", "params", "result"}}
    return j


# Wrap only after route registration so CORS responds before auth middleware
# on browser preflight requests.
app = CORSMiddleware(
    app=app,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "X-Export-Rows", "X-Export-Scope"],
)
