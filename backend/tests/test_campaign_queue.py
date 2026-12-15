"""Queue safety tests; all send execution uses a fake and never contacts SMTP."""

import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import campaign_queue
import database.db as db
from database import outreach_db as odb
from mailer import accounts


class CampaignQueueTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(ignore_cleanup_errors=True)
        self.previous_db = db.DB
        db.DB = Path(self.temp.name) / "queue.sqlite3"
        odb.init_outreach()
        self.campaign = odb.create_campaign("Queue test", kind="bulk")

    def tearDown(self):
        db.DB = self.previous_db
        self.temp.cleanup()

    def add_draft(self, email="person@example.org", cid=None, sender_account_id=None):
        return odb.create_draft({
            "recipient_email": email,
            "recipient_name": "Test Person",
            "business_name": "Example Co",
            "subject": "Test subject",
            "body": "Test body",
            "status": odb.APPROVED,
            "campaign_id": cid or self.campaign["id"],
            "sender_account_id": sender_account_id,
            "source": "template",
        })

    def test_enqueue_is_idempotent_per_campaign_and_recipient(self):
        self.add_draft("person@example.org")
        self.add_draft("PERSON@example.org")
        odb.queue_campaign(self.campaign["id"], dry_run=True)
        detail = odb.queue_campaign(self.campaign["id"], dry_run=True)
        self.assertEqual(detail["jobs_total"], 1)
        self.assertEqual(detail["jobs_pending"], 1)

    def test_queue_time_filter_keeps_old_active_and_recent_completed_once(self):
        from datetime import datetime, timedelta, timezone

        now = datetime(2026, 10, 28, tzinfo=timezone.utc)
        old_active = odb.create_campaign("Old active")
        recent_done = odb.create_campaign("Recent done")
        old_recently_sent = odb.create_campaign("Old campaign recently sent")
        old_done = odb.create_campaign("Old done")
        missing_time = odb.create_campaign("Missing time")
        with odb.con() as c:
            c.execute("UPDATE campaigns SET created_at=? WHERE id=?", ((now - timedelta(days=40)).isoformat(), old_active["id"]))
            c.execute("UPDATE campaigns SET status='RUNNING',started_at=? WHERE id=?", ((now - timedelta(days=40)).isoformat(), old_active["id"]))
            c.execute("INSERT INTO campaign_execution_jobs(campaign_id,payload,status,created_at,updated_at) VALUES(?, '{}', 'PROCESSING', ?, ?)",
                      (old_active["id"], now.isoformat(), now.isoformat()))
            c.execute("UPDATE campaigns SET status='COMPLETED',created_at=? WHERE id=?", ((now - timedelta(hours=2)).isoformat(), recent_done["id"]))
            c.execute("UPDATE campaigns SET status='COMPLETED',created_at=?,completed_at=? WHERE id=?",
                      ((now - timedelta(days=40)).isoformat(), (now - timedelta(hours=1)).isoformat(), old_recently_sent["id"]))
            c.execute("UPDATE campaigns SET status='COMPLETED',created_at=? WHERE id=?", ((now - timedelta(days=40)).isoformat(), old_done["id"]))
            c.execute("UPDATE campaigns SET created_at=NULL WHERE id=?", (missing_time["id"],))
            c.commit()
        items = odb.campaign_queue_overview()
        active_row = next(c for c in items if c["id"] == old_active["id"])
        self.assertEqual(active_row["status"], "RUNNING")
        filtered = odb.filter_campaign_queue(items, "24h", now)
        ids = [c["id"] for c in filtered]
        self.assertIn(old_active["id"], ids)
        self.assertIn(recent_done["id"], ids)
        self.assertIn(old_recently_sent["id"], ids)
        self.assertNotIn(old_done["id"], ids)
        self.assertNotIn(missing_time["id"], ids)
        self.assertEqual(len(ids), len(set(ids)))
        month = odb.filter_campaign_queue(items, "month", now)
        self.assertIn(old_active["id"], [c["id"] for c in month])
        self.assertNotIn(old_done["id"], [c["id"] for c in month])

    def test_history_time_filters_keep_all_records_and_handle_missing_dates(self):
        from datetime import datetime, timedelta, timezone

        now = datetime.now(timezone.utc)
        recent = odb.create_campaign("Recent")
        old = odb.create_campaign("Old")
        missing = odb.create_campaign("No date")
        with odb.con() as c:
            c.execute("UPDATE campaigns SET created_at=? WHERE id=?", ((now - timedelta(hours=2)).isoformat(), recent["id"]))
            c.execute("UPDATE campaigns SET created_at=? WHERE id=?", ((now - timedelta(days=40)).isoformat(), old["id"]))
            c.execute("UPDATE campaigns SET created_at=NULL WHERE id=?", (missing["id"],))
            c.commit()
        rows = odb.campaign_overview()
        all_ids = {c["campaign_id"] for c in odb.filter_campaign_history(rows, "all", now)}
        self.assertTrue({recent["id"], old["id"], missing["id"]}.issubset(all_ids))
        self.assertIn(recent["id"], [c["campaign_id"] for c in odb.filter_campaign_history(rows, "24h", now)])
        self.assertIn(recent["id"], [c["campaign_id"] for c in odb.filter_campaign_history(rows, "month", now)])
        self.assertEqual(odb.filter_campaign_history([], "all", now), [])
        self.assertEqual(odb.filter_campaign_queue([], "24h", now), [])

    def test_activity_detection_uses_status_and_pending_work(self):
        self.assertTrue(odb._campaign_is_active({"status": "RUNNING"}))
        self.assertTrue(odb._campaign_is_active({"status": "COMPLETED", "execution_status": "PROCESSING"}))
        self.assertTrue(odb._campaign_is_active({"status": "COMPLETED", "jobs_pending": 1}))
        self.assertFalse(odb._campaign_is_active({"status": "COMPLETED", "jobs_pending": 0, "jobs_processing": 0}))

    def test_website_batch_persistence_keeps_urls_and_source_associations(self):
        batch = odb.create_website_batch(
            "website-test-batch", ["https://one.example", "https://two.example"],
            source="directory-leads", source_lead_ids=[31, None],
            original_sources=["https://directory.example/listing/31", "https://directory.example/listing/32"],
            source_campaign_ids=["2026-10-28", "2026-10-28"],
            source_statuses=["passed_to_outreach", "not_started"],
        )
        self.assertEqual(batch["total"], 2)
        self.assertEqual(batch["items"][0]["source_lead_id"], 31)
        self.assertEqual(batch["items"][0]["original_source"], "https://directory.example/listing/31")
        self.assertEqual(batch["items"][0]["source_campaign_id"], "2026-10-28")
        self.assertEqual(batch["items"][0]["source_status"], "passed_to_outreach")
        odb.update_website_batch_item(batch["id"], 0, status="QUALIFIED", lead_id=31, email="contact@one.example")
        loaded = odb.get_website_batch(batch["id"])
        self.assertEqual(loaded["processed"], 1)
        self.assertEqual(loaded["emails_found"], 1)
        self.assertEqual(loaded["items"][0]["email"], "contact@one.example")

    def test_failed_job_requires_reapproval_before_manual_retry(self):
        draft = self.add_draft()
        odb.queue_campaign(self.campaign["id"], dry_run=True)
        job = odb.claim_queue_job()
        odb.finish_queue_job(job["id"], job["claim_token"], "FAILED", "SMTP rejected the message.")
        odb.update_draft(draft["id"], {"status": odb.FAILED})
        with self.assertRaises(ValueError):
            odb.queue_campaign(self.campaign["id"], dry_run=False)
        odb.update_draft(draft["id"], {"status": odb.APPROVED})
        detail = odb.queue_campaign(self.campaign["id"], dry_run=False)
        self.assertEqual(detail["jobs"][0]["status"], "PENDING")
        self.assertEqual(detail["jobs"][0]["attempts"], 0)

    def test_multiple_workers_claim_distinct_jobs(self):
        for i in range(12):
            self.add_draft(f"person{i}@example.org")
        odb.queue_campaign(self.campaign["id"], dry_run=True)
        claims = []
        lock = threading.Lock()

        def claim_all():
            while True:
                job = odb.claim_queue_job()
                if not job:
                    return
                with lock:
                    claims.append(job["id"])

        workers = [threading.Thread(target=claim_all) for _ in range(4)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join()
        self.assertEqual(len(claims), 12)
        self.assertEqual(len(set(claims)), 12)

    def test_pause_holds_claims_and_resume_releases_them(self):
        self.add_draft()
        odb.queue_campaign(self.campaign["id"], dry_run=True)
        odb.pause_campaign(self.campaign["id"], "test pause")
        self.assertIsNone(odb.claim_queue_job())
        odb.resume_campaign(self.campaign["id"])
        self.assertIsNotNone(odb.claim_queue_job())

    def test_three_complete_campaign_preparations_progress_concurrently(self):
        campaigns = []
        for label, ids in (("A", list(range(1, 9))), ("B", [21, 22]), ("C", [31])):
            campaigns.append(odb.create_campaign_execution(label, {
                "lead_ids": ids,
                "campaign_name": label,
                "recipient_type": "auto",
            }))
        claims = [odb.claim_campaign_execution() for _ in campaigns]
        self.assertEqual({j["campaign_id"] for j in claims}, {c["id"] for c in campaigns})
        barrier = threading.Barrier(3)
        observed = {}

        def fake_generate(lead_ids, *, campaign_id, progress, **_kwargs):
            observed[campaign_id] = list(lead_ids)
            barrier.wait(timeout=5)
            progress(len(lead_ids), len(lead_ids), f"Prepared {len(lead_ids)}")
            return {"created_count": len(lead_ids)}

        with patch.object(campaign_queue.outreach, "generate_drafts", side_effect=fake_generate):
            workers = [threading.Thread(target=campaign_queue._prepare_campaign, args=(claim,)) for claim in claims]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join(timeout=8)
        self.assertTrue(all(not worker.is_alive() for worker in workers))
        expected = {c["id"]: c["generation_total"] for c in campaigns}
        self.assertEqual(observed, {campaigns[0]["id"]: list(range(1, 9)),
                                    campaigns[1]["id"]: [21, 22], campaigns[2]["id"]: [31]})
        for campaign in campaigns:
            detail = odb.campaign_queue_detail(campaign["id"])
            self.assertEqual(detail["execution_status"], "COMPLETED")
            self.assertEqual(detail["generation_processed"], expected[campaign["id"]])

    def test_campaign_start_is_persistent_and_not_blocked_by_legacy_job_lock(self):
        from api import jobs
        from api.outreach_routes import GenerateIn, campaign_prepare

        request = GenerateIn(lead_ids=list(range(1, 9)), campaign_name="All eight", proposal_id="auto")
        self.assertTrue(jobs._write_lock.acquire(blocking=False))
        try:
            result = campaign_prepare(request)
        finally:
            jobs._write_lock.release()
        detail = odb.campaign_queue_detail(result["campaign_id"])
        self.assertEqual(result["status"], "QUEUED")
        self.assertEqual(detail["generation_total"], 8)
        self.assertEqual(detail["execution_status"], "PENDING")
        claim = odb.claim_campaign_execution()
        self.assertEqual(claim["campaign_id"], result["campaign_id"])
        self.assertEqual(claim["payload"]["lead_ids"], list(range(1, 9)))

    def test_campaign_name_uses_search_criteria_and_persists(self):
        from api.outreach_routes import GenerateIn, campaign_prepare

        request = GenerateIn(
            lead_ids=[1],
            campaign_name="",
            search_criteria={"keyword": "Structural Engineering", "state": "Texas", "county": "Travis County"},
        )
        result = campaign_prepare(request)
        self.assertEqual(odb.get_campaign(result["campaign_id"])["name"], "Structural Engineering / Texas / Travis County")
        self.assertEqual(odb.campaign_queue_detail(result["campaign_id"])["name"],
                         "Structural Engineering / Texas / Travis County")
        history_campaign = next(c for c in odb.campaign_overview() if c["campaign_id"] == result["campaign_id"])
        self.assertEqual(history_campaign["name"], "Structural Engineering / Texas / Travis County")

    def test_campaign_name_omits_missing_criteria_and_preserves_manual_name(self):
        from api.outreach_routes import GenerateIn, campaign_prepare

        missing = campaign_prepare(GenerateIn(lead_ids=[1], search_criteria={"keyword": "Architecture", "state": "", "county": None}))
        self.assertEqual(odb.get_campaign(missing["campaign_id"])["name"], "Architecture")
        manual = campaign_prepare(GenerateIn(lead_ids=[1], campaign_name="My Existing Label",
                                             search_criteria={"keyword": "Ignored", "state": "CA", "county": "LA"}))
        self.assertEqual(odb.get_campaign(manual["campaign_id"])["name"], "My Existing Label")

    def test_old_client_criteria_resolved_from_leads_search_batch(self):
        from api.outreach_routes import GenerateIn, campaign_prepare
        from database.db import start_search_run, upsert_leads

        batch = start_search_run("Architecture", "United States", "California", "Los Angeles County", "", "", 10)
        upsert_leads([{"business_name": "Search batch lead", "email": "batch@example.org",
                       "search_batch": str(batch), "lead_status": "QUALIFIED", "email_status": "VALID"}])
        from database.db import get_all
        lead = next(row for row in get_all() if row["email"] == "batch@example.org")
        result = campaign_prepare(GenerateIn(lead_ids=[lead["id"]], campaign_name=""))
        self.assertEqual(odb.get_campaign(result["campaign_id"])["name"],
                         "Architecture / California / Los Angeles County")

    def test_paused_or_cancelled_preparation_does_not_block_other_campaigns(self):
        a = odb.create_campaign_execution("A", {"lead_ids": [1]})
        b = odb.create_campaign_execution("B", {"lead_ids": [2]})
        c = odb.create_campaign_execution("C", {"lead_ids": [3]})
        odb.pause_campaign(a["id"], "user pause")
        odb.cancel_campaign_queue(c["id"])
        claim = odb.claim_campaign_execution()
        self.assertEqual(claim["campaign_id"], b["id"])
        self.assertIsNone(odb.claim_campaign_execution())
        odb.resume_campaign(a["id"])
        claim2 = odb.claim_campaign_execution()
        self.assertEqual(claim2["campaign_id"], a["id"])

    def test_pause_during_generation_releases_worker_for_another_campaign(self):
        a = odb.create_campaign_execution("A", {"lead_ids": [1, 2]})
        b = odb.create_campaign_execution("B", {"lead_ids": [3]})
        claims = [odb.claim_campaign_execution(), odb.claim_campaign_execution()]
        claim_a = next(claim for claim in claims if claim["campaign_id"] == a["id"])
        claim_b = next(claim for claim in claims if claim["campaign_id"] == b["id"])
        entered = threading.Event()
        continue_a = threading.Event()

        def fake_generate(lead_ids, *, campaign_id, progress, **_kwargs):
            progress(0, len(lead_ids), "Started")
            if campaign_id == a["id"]:
                entered.set()
                continue_a.wait(timeout=5)
            progress(len(lead_ids), len(lead_ids), "Finished")

        with patch.object(campaign_queue.outreach, "generate_drafts", side_effect=fake_generate):
            worker_a = threading.Thread(target=campaign_queue._prepare_campaign, args=(claim_a,))
            worker_a.start()
            self.assertTrue(entered.wait(timeout=3))
            odb.pause_campaign(a["id"], "pause this one")
            continue_a.set()
            worker_a.join(timeout=3)
            campaign_queue._prepare_campaign(claim_b)
        self.assertFalse(worker_a.is_alive())
        self.assertEqual(odb.campaign_queue_detail(a["id"])["execution_status"], "PENDING")
        self.assertEqual(odb.campaign_queue_detail(a["id"])["status"], "PAUSED")
        self.assertEqual(odb.campaign_queue_detail(b["id"])["execution_status"], "COMPLETED")

    def test_worker_completes_dry_run_without_smtp(self):
        draft = self.add_draft()
        odb.queue_campaign(self.campaign["id"], dry_run=True)
        job = odb.claim_queue_job()
        fake = {"results": [{"draft_id": draft["id"], "status": "DRY RUN"}], "skipped": []}
        with patch.object(campaign_queue.outreach, "send_drafts", return_value=fake):
            campaign_queue._process(job)
        detail = odb.campaign_queue_detail(self.campaign["id"])
        self.assertEqual(detail["dry_run"], 1)
        self.assertEqual(detail["status"], "COMPLETED")

    def test_discarding_draft_cancels_its_queue_job_and_worker_skips_it(self):
        draft = self.add_draft()
        odb.queue_campaign(self.campaign["id"], dry_run=True)
        job = odb.claim_queue_job()
        self.assertIsNotNone(job)

        import outreach
        cancelled = outreach.cancel(draft["id"])
        self.assertEqual(cancelled["status"], odb.CANCELLED)
        with patch.object(campaign_queue.outreach, "send_drafts") as send:
            campaign_queue._process(job)
        send.assert_not_called()
        detail = odb.campaign_queue_detail(self.campaign["id"])
        self.assertEqual(detail["jobs"][0]["status"], "CANCELLED")

    def test_discarding_unclaimed_approved_draft_removes_it_from_pending_queue(self):
        draft = self.add_draft()
        odb.queue_campaign(self.campaign["id"], dry_run=False)

        import outreach
        outreach.cancel(draft["id"])

        self.assertIsNone(odb.claim_queue_job())
        detail = odb.campaign_queue_detail(self.campaign["id"])
        self.assertEqual(detail["jobs"][0]["status"], "CANCELLED")

    def test_temporary_refusal_is_scheduled_for_retry(self):
        draft = self.add_draft()
        odb.queue_campaign(self.campaign["id"], dry_run=True)
        job = odb.claim_queue_job()
        fake = {"results": [{"draft_id": draft["id"], "status": "FAILED: temporary",
                             "retryable": True, "retry_after": 60}], "skipped": []}
        with patch.object(campaign_queue.outreach, "send_drafts", return_value=fake):
            campaign_queue._process(job)
        detail = odb.campaign_queue_detail(self.campaign["id"])
        self.assertEqual(detail["jobs"][0]["status"], "RETRYING")
        self.assertEqual(detail["jobs"][0]["attempts"], 1)
        self.assertEqual(detail["status"], "QUEUED")
        self.assertEqual(detail["jobs_retrying"], 1)
        self.assertEqual(detail["next_retry_at"], detail["jobs"][0]["available_at"])
        self.assertEqual(detail["progress"], 0)
        with odb.con() as c:
            c.execute("UPDATE campaigns SET status='RUNNING' WHERE id=?", (self.campaign["id"],))
            c.commit()
        # Existing campaigns recorded by older code get an accurate read-time status too.
        self.assertEqual(odb.campaign_queue_detail(self.campaign["id"])["status"], "QUEUED")

    def test_daily_limit_retries_at_utc_reset_and_worker_resumes_once(self):
        draft = self.add_draft(sender_account_id=71)
        reset_at = accounts.next_daily_reset_at()
        odb.queue_campaign(self.campaign["id"], dry_run=False)
        job = odb.claim_queue_job()
        blocked = {"results": [], "skipped": [{"draft_id": draft["id"],
                    "reason": "Sending account: Daily limit reached (7 today)."}]}
        with patch.object(campaign_queue.outreach, "send_drafts", return_value=blocked):
            campaign_queue._process(job)

        detail = odb.campaign_queue_detail(self.campaign["id"])
        self.assertEqual(detail["jobs"][0]["status"], "RETRYING")
        self.assertEqual(detail["jobs"][0]["available_at"], reset_at)
        self.assertEqual(detail["next_retry_at"], reset_at)
        self.assertIn("Daily limit reached", detail["next_retry_reason"])
        self.assertEqual(detail["status"], "QUEUED")
        self.assertEqual(detail["progress"], 0)

        # Scheduled retries persist across recovery and become claimable at the window.
        odb.recover_queue_jobs()
        with odb.con() as c:
            c.execute("UPDATE campaign_queue_jobs SET available_at='2000-01-01T00:00:00+00:00' WHERE id=?", (job["id"],))
            c.commit()
        sent = {"results": [{"draft_id": draft["id"], "status": "SENT"}], "skipped": []}
        send_calls = []

        def fake_send(draft_ids, dry_run):
            send_calls.append((list(draft_ids), dry_run))
            return sent

        campaign_queue._stop.clear()
        worker = threading.Thread(target=campaign_queue._worker, daemon=True)
        try:
            with patch.object(campaign_queue.outreach, "send_drafts", side_effect=fake_send), \
                    patch.object(odb, "reserve_send_slot", return_value={"token": "test-lease", "send_at": "2000-01-01T00:00:00+00:00"}), \
                    patch.object(odb, "release_send_slot"):
                worker.start()
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    current = odb.campaign_queue_detail(self.campaign["id"])
                    if current["accepted"] == 1:
                        break
                    time.sleep(0.02)
        finally:
            campaign_queue._stop.set()
            worker.join(timeout=2)
        detail = odb.campaign_queue_detail(self.campaign["id"])
        self.assertEqual(send_calls, [([draft["id"]], False)])
        self.assertEqual(detail["accepted"], 1)
        self.assertEqual(detail["status"], "COMPLETED")
        self.assertIsNone(odb.claim_queue_job())

    def test_daily_limit_in_separate_campaigns_shares_the_same_reset_time(self):
        second = odb.create_campaign("Other account campaign", kind="bulk")
        first_draft = self.add_draft("first@shared.test", sender_account_id=72)
        second_draft = self.add_draft("second@shared.test", cid=second["id"], sender_account_id=72)
        fixed_reset = "2099-01-02T00:00:00+00:00"
        for cid, draft in ((self.campaign["id"], first_draft), (second["id"], second_draft)):
            odb.queue_campaign(cid, dry_run=False)
            job = odb.claim_queue_job()
            blocked = {"results": [], "skipped": [{"draft_id": draft["id"],
                        "reason": "Sending account: Daily limit reached (7 today)."}]}
            with patch.object(campaign_queue.accounts, "next_daily_reset_at", return_value=fixed_reset), \
                    patch.object(campaign_queue.outreach, "send_drafts", return_value=blocked):
                campaign_queue._process(job)
        self.assertEqual(odb.campaign_queue_detail(self.campaign["id"])["next_retry_at"], fixed_reset)
        self.assertEqual(odb.campaign_queue_detail(second["id"])["next_retry_at"], fixed_reset)

    def test_campaign_preparation_failure_has_failed_campaign_status(self):
        campaign = odb.create_campaign_execution("Generation failure", {
            "lead_ids": [], "campaign_name": "Generation failure", "recipient_type": "auto",
        })
        job = odb.claim_campaign_execution()
        self.assertEqual(job["campaign_id"], campaign["id"])
        odb.finish_campaign_execution(campaign["id"], job["claim_token"], "FAILED", "Test campaign-level failure.")
        self.assertEqual(odb.get_campaign(campaign["id"])["status"], "FAILED")

    def test_crash_recovery_requeues_unsent_draft_but_never_replays_sending(self):
        first = self.add_draft("safe@example.org")
        second = self.add_draft("ambiguous@example.org")
        odb.queue_campaign(self.campaign["id"], dry_run=True)
        claimed = odb.claim_queue_job()
        with odb.con() as c:
            c.execute("UPDATE campaign_queue_jobs SET claimed_at='2000-01-01T00:00:00+00:00' WHERE id=?", (claimed["id"],))
        c.close()
        odb.recover_queue_jobs()
        self.assertEqual(odb.campaign_queue_detail(self.campaign["id"])["jobs"][0]["status"], "PENDING")

        job = odb.claim_queue_job()
        odb.update_draft(first["id"], {"status": odb.SENDING})
        with odb.con() as c:
            c.execute("UPDATE campaign_queue_jobs SET claimed_at='2000-01-01T00:00:00+00:00' WHERE id=?", (job["id"],))
        c.close()
        odb.recover_queue_jobs()
        statuses = {j["draft_id"]: j["status"] for j in odb.campaign_queue_detail(self.campaign["id"])["jobs"]}
        self.assertEqual(statuses[first["id"]], "FAILED")
        self.assertEqual(statuses[second["id"]], "PENDING")


if __name__ == "__main__":
    unittest.main()
