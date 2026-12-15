"""Database-backed workers for approved campaign drafts."""

from __future__ import annotations

import os
import logging
import math
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import outreach
from config import app_settings
from config.settings import settings
from database import outreach_db as odb
from mailer import accounts
from utils.helpers import now_iso

POLL_SECONDS = max(0.5, float(os.getenv("CAMPAIGN_QUEUE_POLL_SECONDS", "2")))
MAX_ATTEMPTS = max(1, int(os.getenv("CAMPAIGN_QUEUE_MAX_ATTEMPTS", "5")))
SEND_RATE_PER_SECOND = min(1.0, max(0.01, float(os.getenv("CAMPAIGN_SEND_RATE_PER_SECOND", "0.1"))))
LEASE_SECONDS = max(120, int(os.getenv("CAMPAIGN_SEND_LEASE_SECONDS", "300")))

_stop = threading.Event()
_threads: list[threading.Thread] = []
_once = threading.Lock()


def _utcnow():
    return datetime.now(timezone.utc)


def _parse_time(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return _utcnow()


def _retry_delay_for_block(reason, account_row):
    """Schedule quota/cooldown retries at their next valid sending window."""
    text = str(reason or "").casefold()
    until = (account_row or {}).get("cooldown_until")
    if "paused until" in text and until:
        return max(1, math.ceil((_parse_time(until) - _utcnow()).total_seconds()))
    if "daily limit reached" in text:
        reset = _parse_time(accounts.next_daily_reset_at())
        return max(1, math.ceil((reset - _utcnow()).total_seconds()))
    if until:
        remaining = (_parse_time(until) - _utcnow()).total_seconds()
        if remaining > 0:
            return max(1, math.ceil(remaining))
    return 24 * 3600


def start_workers():
    """Start bounded DB-backed worker threads once per API process."""
    with _once:
        if _threads:
            return
        _stop.clear()
        count = max(1, min(16, int(os.getenv("CAMPAIGN_WORKER_CONCURRENCY", "4"))))
        for i in range(count):
            t = threading.Thread(target=_worker, name=f"campaign-queue-{i + 1}", daemon=True)
            _threads.append(t)
            t.start()
        prep_count = max(1, min(16, int(os.getenv("CAMPAIGN_PREP_WORKER_CONCURRENCY", "4"))))
        for i in range(prep_count):
            t = threading.Thread(target=_campaign_prep_worker, name=f"campaign-prep-{i + 1}", daemon=True)
            _threads.append(t)
            t.start()


def stop_workers():
    _stop.set()
    for t in _threads:
        t.join(timeout=5)
    _threads.clear()


def _worker():
    while not _stop.is_set():
        try:
            job = odb.claim_queue_job()
            if job:
                _process(job)
                continue
        except Exception:
            # A database/provider error should not kill the long-lived worker.
            logging.exception("Campaign queue worker could not claim/process a job")
        _stop.wait(POLL_SECONDS)


class _CampaignPaused(Exception):
    pass


class _CampaignCancelled(Exception):
    pass


def _campaign_prep_worker():
    """Run complete campaign-generation workflows concurrently, one campaign per worker."""
    while not _stop.is_set():
        try:
            job = odb.claim_campaign_execution()
            if job:
                _prepare_campaign(job)
                continue
        except Exception:
            logging.exception("Campaign preparation worker could not claim/process a campaign")
        _stop.wait(POLL_SECONDS)


def _prepare_campaign(job):
    cid = str(job["campaign_id"])
    token = job["claim_token"]
    payload = job["payload"]

    def progress(current, total, message=""):
        campaign = odb.get_campaign(cid)
        if not campaign or campaign.get("cancelled"):
            raise _CampaignCancelled("Campaign cancelled during email preparation.")
        if campaign.get("paused"):
            raise _CampaignPaused("Campaign paused during email preparation.")
        odb.update_campaign_execution_progress(cid, token, current, total, message)

    try:
        outreach.generate_drafts(
            payload["lead_ids"],
            sender_account_id=payload.get("sender_account_id"),
            recipient_type=payload.get("recipient_type"),
            progress=progress,
            log=lambda _message: None,
            proposal_id=payload.get("proposal_id"),
            campaign_name=payload.get("campaign_name", ""),
            tone=payload.get("tone", ""),
            campaign_id=cid,
            search_criteria=payload.get("search_criteria"),
        )
        odb.finish_campaign_execution(cid, token, "COMPLETED")
    except _CampaignPaused as exc:
        odb.finish_campaign_execution(cid, token, "PENDING", str(exc))
    except _CampaignCancelled as exc:
        odb.finish_campaign_execution(cid, token, "CANCELLED", str(exc))
    except Exception as exc:
        logging.exception("Campaign %s failed during email preparation", cid)
        odb.finish_campaign_execution(cid, token, "FAILED", str(exc))


def _process(job):
    job_id = int(job["id"])
    cid = str(job["campaign_id"])
    draft_id = int(job["draft_id"])
    token = job["claim_token"]
    campaign = odb.get_campaign(cid)
    draft = odb.get_draft(draft_id)
    if not campaign or not draft:
        odb.finish_queue_job(job_id, token, "FAILED", "Campaign or draft no longer exists.")
        return
    if campaign.get("cancelled") or campaign.get("paused"):
        odb.finish_queue_job(job_id, token, "CANCELLED" if campaign.get("cancelled") else "PENDING",
                             "Campaign cancelled." if campaign.get("cancelled") else "Campaign paused.")
        return
    if draft.get("status") != odb.APPROVED:
        cancelled = draft.get("status") == odb.CANCELLED
        odb.finish_queue_job(job_id, token, "CANCELLED" if cancelled else "FAILED",
                             "Draft cancelled by user." if cancelled else f"Draft is {draft.get('status')}, not APPROVED.")
        return

    dry = bool(job["dry_run"])
    lease = None
    try:
        if not dry:
            row = odb.account_row(draft.get("sender_account_id"))
            delay = int((row or {}).get("min_delay_seconds") or 0)
            account_key = ((settings.smtp_username if (row or {}).get("source") == "env" else None)
                           or (row or {}).get("username") or draft.get("sender_account_id") or 0)
            while not _stop.is_set():
                lease = odb.reserve_send_slot(account_key, delay,
                                              SEND_RATE_PER_SECOND, LEASE_SECONDS)
                if lease.get("token"):
                    wait = max(0, (_parse_time(lease["send_at"]) - _utcnow()).total_seconds())
                    if wait:
                        _stop.wait(wait)
                    break
                _stop.wait(min(1, max(0.1, lease.get("retry_after", 1))))
            if _stop.is_set():
                odb.finish_queue_job(job_id, token, "PENDING", "Worker stopping.")
                return

        # Pause/cancel can happen while a worker waits for its shared rate slot.
        campaign = odb.get_campaign(cid)
        if not campaign or campaign.get("cancelled"):
            odb.finish_queue_job(job_id, token, "CANCELLED", "Campaign cancelled.")
            return
        if campaign.get("paused"):
            odb.finish_queue_job(job_id, token, "RETRYING", "Campaign paused.", retry_after=60)
            return
        # A user may discard the draft while this worker waits for a shared
        # rate slot. Recheck immediately before handing it to the sender.
        draft = odb.get_draft(draft_id)
        if not draft or draft.get("status") != odb.APPROVED:
            cancelled = not draft or draft.get("status") == odb.CANCELLED
            odb.finish_queue_job(
                job_id, token, "CANCELLED" if cancelled else "FAILED",
                "Draft cancelled by user." if cancelled else f"Draft is {draft.get('status')}, not APPROVED.",
            )
            return

        result = outreach.send_drafts([draft_id], dry)
        row = next((r for r in result.get("results", []) if r.get("draft_id") == draft_id), None)
        if row and row.get("status") in ("SENT", "DRY RUN"):
            odb.finish_queue_job(job_id, token, "DRY_RUN" if dry else "ACCEPTED", "", accepted=not dry)
        elif row and row.get("retryable") and int(job.get("attempts") or 0) < MAX_ATTEMPTS:
            seconds = int(row.get("retry_after") or min(24 * 3600, 30 * (2 ** max(0, int(job.get("attempts") or 1) - 1))))
            odb.finish_queue_job(job_id, token, "RETRYING", row.get("status", "Temporary SMTP failure."),
                                 retry_after=seconds)
        else:
            reason = row.get("status") if row else next(
                (x.get("reason") for x in result.get("skipped", []) if x.get("draft_id") == draft_id),
                "Send attempt did not complete.",
            )
            reason = str(reason or "Send failed.")
            latest_draft = odb.get_draft(draft_id)
            if ("draft is cancelled" in reason.lower()
                    or (latest_draft and latest_draft.get("status") == odb.CANCELLED)):
                odb.finish_queue_job(job_id, token, "CANCELLED", reason)
                return
            if "limit reached" in reason.lower() or "paused until" in reason.lower():
                # Keep the job durable and retry exactly when its shared quota
                # or account cooldown next permits sending.
                cooldown = odb.account_row(draft.get("sender_account_id")) or {}
                seconds = _retry_delay_for_block(reason, cooldown)
                odb.finish_queue_job(job_id, token, "RETRYING", reason, retry_after=seconds)
            else:
                if row and row.get("retryable"):
                    odb.update_draft(draft_id, {"status": odb.FAILED, "error": reason})
                odb.finish_queue_job(job_id, token, "FAILED", reason)
    except Exception as exc:
        # Unknown failures after SENDING are ambiguous: never replay automatically.
        logging.exception("Campaign queue job %s failed before it could be finalized", job_id)
        odb.finish_queue_job(job_id, token, "FAILED", str(exc))
    finally:
        if lease and lease.get("token"):
            odb.release_send_slot(lease["token"])
