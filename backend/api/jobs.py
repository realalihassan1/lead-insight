"""
Minimal in-process background job runner.

Qualification (website scraping + AI) and sending can take minutes, so
they run in a worker thread and the UI polls GET /api/jobs/{id}.

A single write lock ensures only one database-mutating pipeline job
(search, qualify, send) runs at a time. This prevents concurrent
qualify/send races and double-clicks starting two send campaigns.
"""

import inspect
import threading
import time
import traceback
import uuid
from typing import Any, Callable, Dict, Optional

from utils.helpers import now_iso

MAX_LOG_LINES = 2000
MAX_JOBS = 50

_jobs: Dict[str, Dict[str, Any]] = {}
_jobs_lock = threading.Lock()
_write_lock = threading.Lock()
_active_job_id: Optional[str] = None


class JobBusy(RuntimeError):
    def __init__(self, job):
        super().__init__("Another operation is already running.")
        self.job = job


def _public(job):
    return {k: v for k, v in job.items() if not k.startswith("_")}


def get_job(job_id):
    with _jobs_lock:
        job = _jobs.get(job_id)
        return _public(job) if job else None


def list_jobs():
    with _jobs_lock:
        return [
            {k: v for k, v in _public(j).items() if k not in ("result", "logs")}
            for j in sorted(_jobs.values(), key=lambda x: x["created_at"], reverse=True)
        ]


def active_job():
    with _jobs_lock:
        if _active_job_id and _active_job_id in _jobs:
            j = _jobs[_active_job_id]
            if j["status"] in ("queued", "running"):
                return {k: v for k, v in _public(j).items() if k not in ("result",)}
    return None


def _trim():
    if len(_jobs) <= MAX_JOBS:
        return
    done = sorted(
        (j for j in _jobs.values() if j["status"] in ("succeeded", "failed")),
        key=lambda x: x["created_at"],
    )
    for j in done[: len(_jobs) - MAX_JOBS]:
        _jobs.pop(j["id"], None)


def start_job(kind: str, params: dict, fn: Callable, sync: bool = False):
    """
    Start `fn(progress, log)` under the global write lock.

    Raises JobBusy if another write job is running.
    If sync=True the job runs in the calling thread and the finished job
    is returned (used for the fast business search).
    """
    global _active_job_id

    if not _write_lock.acquire(blocking=False):
        raise JobBusy(active_job())

    job_id = uuid.uuid4().hex[:12]
    job = {
        "id": job_id,
        "type": kind,
        "params": params,
        "status": "queued",
        "progress": {"current": 0, "total": 0, "message": ""},
        "logs": [],
        "result": None,
        "error": None,
        "error_type": None,
        "created_at": now_iso(),
        "started_at": None,
        "finished_at": None,
    }

    with _jobs_lock:
        _jobs[job_id] = job
        _active_job_id = job_id
        _trim()

    def log(msg):
        with _jobs_lock:
            job["logs"].append({"t": now_iso(), "msg": str(msg)})
            if len(job["logs"]) > MAX_LOG_LINES:
                del job["logs"][: len(job["logs"]) - MAX_LOG_LINES]

    def progress(current, total, message=""):
        with _jobs_lock:
            job["progress"] = {"current": current, "total": total, "message": message}

    def partial(data):
        """Intermediate results a job can publish while it is still running
        (business discovery uses this to show results progressively)."""
        with _jobs_lock:
            job["partial"] = data

    def run():
        global _active_job_id
        try:
            with _jobs_lock:
                job["status"] = "running"
                job["started_at"] = now_iso()
            try:
                accepts_partial = len(inspect.signature(fn).parameters) >= 3
            except (TypeError, ValueError):
                accepts_partial = False
            result = fn(progress, log, partial) if accepts_partial else fn(progress, log)
            with _jobs_lock:
                job["result"] = result
                job["partial"] = None
                job["status"] = "succeeded"
        except Exception as e:
            with _jobs_lock:
                job["status"] = "failed"
                job["error"] = str(e)
                job["error_type"] = type(e).__name__
                job["logs"].append({"t": now_iso(), "msg": traceback.format_exc()})
        finally:
            with _jobs_lock:
                job["finished_at"] = now_iso()
                if _active_job_id == job_id:
                    _active_job_id = None
            _write_lock.release()

    if sync:
        run()
    else:
        threading.Thread(target=run, name=f"job-{kind}-{job_id}", daemon=True).start()
        # give the thread a moment so the first poll shows "running"
        time.sleep(0.01)

    return get_job(job_id)
