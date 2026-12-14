"""
CRM analytics API (Custom CRM Part-II). Included by api/main.py.

Read-only reporting endpoints plus two small write actions:
    POST /api/crm/spam     record a spam complaint (SMTP cannot see them)
    POST /api/crm/reports  save a report snapshot

Nothing here sends email or changes the send pipeline.
"""

from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from database import crm_db as crm

router = APIRouter()


def _call(fn, *args, **kwargs):
    """Run a service call and turn its errors into HTTP errors."""
    try:
        return fn(*args, **kwargs)
    except LookupError as e:
        raise HTTPException(404, str(e).strip("'\""))
    except ValueError as e:
        raise HTTPException(400, str(e))


# ============================================================
# MODULE 1 — GLOBAL OVERVIEW
# ============================================================

@router.get("/api/crm/overview")
def overview(
    from_date: Optional[str] = Query(None, alias="from"),
    to_date: Optional[str] = Query(None, alias="to"),
    days: Optional[int] = Query(None, ge=1, le=3650, description="Default window when no 'from' is given"),
):
    """Headline KPIs: campaigns, leads, spam rate, bounce rate, deliverability."""
    return _call(crm.overview, from_date, to_date, days)


@router.get("/api/crm/trend")
def trend(
    from_date: Optional[str] = Query(None, alias="from"),
    to_date: Optional[str] = Query(None, alias="to"),
    days: int = Query(30, ge=1, le=3650),
):
    """One row per day for the deliverability / spam / bounce charts."""
    return _call(crm.trend, from_date, to_date, days)


# ============================================================
# MODULE 2 — PER-CAMPAIGN METRICS
# ============================================================

@router.get("/api/crm/campaigns")
def campaigns(
    from_date: Optional[str] = Query(None, alias="from"),
    to_date: Optional[str] = Query(None, alias="to"),
    days: Optional[int] = Query(None, ge=1, le=3650),
):
    """Every campaign with its own sent / bounce / spam breakdown."""
    items = _call(crm.campaign_metrics, from_date, to_date, days)
    return {"campaigns": items, "count": len(items)}


# ============================================================
# MODULE 3 — ACTIVE CAMPAIGNS & CALENDAR ARCHIVE
# ============================================================

@router.get("/api/crm/active")
def active(hours: int = Query(24, ge=1, le=720)):
    """Campaigns with activity in the last N hours (default: today / 24h)."""
    return _call(crm.active_campaigns, hours)


@router.get("/api/crm/calendar")
def calendar(
    year: int = Query(..., ge=2000, le=2100),
    month: int = Query(..., ge=1, le=12),
):
    """Per-day aggregates for one month — the archive calendar."""
    return _call(crm.calendar, year, month)


@router.get("/api/crm/day")
def day(date: str = Query(..., description="YYYY-MM-DD")):
    """Everything that happened on one calendar date."""
    return _call(crm.day_detail, date)


# ============================================================
# MODULE 4 — SAVED REPORTS & EXPORT
# ============================================================

class ReportIn(BaseModel):
    name: str = Field("", max_length=160)
    from_date: Optional[str] = Field(None, alias="from")
    to_date: Optional[str] = Field(None, alias="to")
    days: Optional[int] = Field(None, ge=1, le=3650)

    model_config = {"populate_by_name": True}


@router.get("/api/crm/reports")
def list_reports(limit: int = Query(100, ge=1, le=500)):
    items = crm.list_reports(limit)
    return {"reports": items, "count": len(items)}


@router.post("/api/crm/reports", status_code=201)
def save_report(body: ReportIn):
    """Snapshot the current period (the 'Save Today's Report' action)."""
    return _call(crm.save_report, body.name, body.from_date, body.to_date, body.days)


@router.get("/api/crm/reports/{report_id}")
def get_report(report_id: int):
    r = crm.get_report(report_id)
    if not r:
        raise HTTPException(404, "Report not found.")
    return r


@router.delete("/api/crm/reports/{report_id}")
def delete_report(report_id: int):
    if not crm.delete_report(report_id):
        raise HTTPException(404, "Report not found.")
    return {"ok": True}


@router.get("/api/crm/export")
def export(
    from_date: Optional[str] = Query(None, alias="from"),
    to_date: Optional[str] = Query(None, alias="to"),
    days: Optional[int] = Query(None, ge=1, le=3650),
    kind: str = Query("campaigns", pattern="^(campaigns|daily)$"),
):
    """Download the period as CSV (per-campaign or day-by-day)."""
    csv_text = _call(crm.report_csv, from_date, to_date, days, kind)
    label = f"{from_date or 'all'}_{to_date or crm.today_iso()}"
    filename = f"onexa_crm_{kind}_{label}.csv"
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Export-Kind": kind,
        },
    )


# ============================================================
# SPAM COMPLAINTS
# ============================================================

class SpamIn(BaseModel):
    email: str = Field(..., min_length=3, max_length=320)
    campaign_id: str = Field("", max_length=120)
    lead_id: Optional[int] = None
    source: str = Field("manual", max_length=40)
    note: str = Field("", max_length=500)


@router.get("/api/crm/spam")
def list_spam(
    from_date: Optional[str] = Query(None, alias="from"),
    to_date: Optional[str] = Query(None, alias="to"),
    limit: int = Query(500, ge=1, le=2000),
):
    start, end = _call(crm.resolve_range, from_date, to_date, None)
    items = crm.list_spam_reports(start, end, limit)
    return {"items": items, "count": len(items)}


@router.post("/api/crm/spam", status_code=201)
def add_spam(body: SpamIn):
    """Record a spam complaint against a recipient / campaign."""
    return _call(crm.record_spam_report, body.email, body.campaign_id, body.lead_id, body.source, body.note)


@router.delete("/api/crm/spam/{report_id}")
def delete_spam(report_id: int):
    if not crm.remove_spam_report(report_id):
        raise HTTPException(404, "Spam report not found.")
    return {"ok": True}
