from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
import csv
import io
import uuid

from api import jobs
from extractor import database as db
from extractor.adapters import DirectoryAccessNotEnabled, UnsupportedDirectory
from extractor.service import run_extraction, validate_search_url

router = APIRouter()


class ExtractIn(BaseModel):
    url: str = Field(..., min_length=1, max_length=2000)


@router.post("/api/business-website-extractor/jobs", status_code=202)
def start_extraction(req: ExtractIn):
    try:
        url, adapter = validate_search_url(req.url)
    except DirectoryAccessNotEnabled as exc:
        raise HTTPException(403, str(exc))
    except (UnsupportedDirectory, ValueError) as exc:
        raise HTTPException(422, str(exc))
    run_id = uuid.uuid4().hex[:16]
    db.create_run(run_id, adapter.name, url)
    try:
        job = jobs.start_job("website_extractor", {"run_id": run_id},
                             lambda progress, log: run_extraction(url, run_id, progress, log, db))
    except jobs.JobBusy as exc:
        db.finish_run(run_id, "failed")
        from api.main import _busy_response
        return _busy_response(exc)
    return {**job, "run_id": run_id, "stats": db.run_stats(run_id)}


@router.get("/api/business-website-extractor/jobs/{job_id}")
def extractor_job(job_id: str):
    job = jobs.get_job(job_id)
    if not job or job.get("type") != "website_extractor":
        raise HTTPException(404, "Extractor job not found.")
    run_id = job.get("params", {}).get("run_id")
    # Keep the shared runner's tracebacks server-side; expose only job status.
    public = {key: value for key, value in job.items() if key not in {"logs", "params", "result"}}
    return {**public, "run_id": run_id, "stats": db.run_stats(run_id) if run_id else None}


@router.get("/api/business-website-extractor/history")
def extractor_history():
    return {"items": db.all_history()}


@router.get("/api/business-website-extractor/export.csv")
def extractor_export(run_id: str | None = Query(None)):
    items = db.run_stats(run_id)["results"] if run_id else db.all_history()
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=["company_url", "extraction_status", "outreach_status", "first_seen_at"])
    writer.writeheader()
    for item in items:
        writer.writerow({k: item.get(k, "") for k in writer.fieldnames})
    data = io.BytesIO(out.getvalue().encode("utf-8-sig"))
    return StreamingResponse(data, media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": 'attachment; filename="onexa_extracted_company_urls.csv"'})

class HandoffIn(BaseModel):
    urls: list[str] = Field(..., min_length=1, max_length=50)


@router.post("/api/business-website-extractor/handoff")
def extractor_handoff(req: HandoffIn):
    # Only mark known, normalized extractor results as handed off.
    known = {row["company_url"] for row in db.all_history()}
    urls = list(dict.fromkeys(url for url in req.urls if url in known))
    db.mark_outreach(urls)
    return {"count": len(urls)}
