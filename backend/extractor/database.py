import sqlite3
from database.db import con
from utils.helpers import now_iso


def init_extractor():
    with con() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS extractor_runs (id TEXT PRIMARY KEY, source TEXT NOT NULL, search_url TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL, finished_at TEXT);
        CREATE TABLE IF NOT EXISTS extracted_company_urls (company_url TEXT PRIMARY KEY, first_seen_at TEXT NOT NULL, extraction_status TEXT NOT NULL DEFAULT 'found', outreach_status TEXT NOT NULL DEFAULT 'not_started');
        CREATE TABLE IF NOT EXISTS extractor_run_urls (run_id TEXT NOT NULL, company_url TEXT NOT NULL, is_duplicate INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (run_id, company_url));
        CREATE TABLE IF NOT EXISTS extractor_run_events (id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, kind TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS ix_extractor_events_run ON extractor_run_events(run_id);
        """)


def _rows(sql, params=()):
    with con() as c:
        c.row_factory = sqlite3.Row
        return [dict(r) for r in c.execute(sql, params).fetchall()]


def create_run(run_id, source, search_url):
    with con() as c:
        c.execute("INSERT INTO extractor_runs VALUES (?,?,?,?,?,NULL)", (run_id, source, search_url, "running", now_iso()))


def finish_run(run_id, status):
    with con() as c:
        c.execute("UPDATE extractor_runs SET status=?, finished_at=? WHERE id=?", (status, now_iso(), run_id))


def record_profile(run_id, url=None, event="inspected"):
    with con() as c:
        c.execute("INSERT INTO extractor_run_events(run_id,kind,created_at) VALUES(?,?,?)", (run_id, "inspected", now_iso()))
        if event != "inspected":
            c.execute("INSERT INTO extractor_run_events(run_id,kind,created_at) VALUES(?,?,?)", (run_id, event, now_iso()))
        if not url:
            return False
        known = c.execute("SELECT 1 FROM extracted_company_urls WHERE company_url=?", (url,)).fetchone() is not None
        seen_in_run = c.execute("SELECT 1 FROM extractor_run_urls WHERE run_id=? AND company_url=?", (run_id, url)).fetchone() is not None
        duplicate = known or seen_in_run
        if duplicate:
            c.execute("INSERT INTO extractor_run_events(run_id,kind,created_at) VALUES(?,?,?)", (run_id, "duplicate_url", now_iso()))
        c.execute("INSERT OR IGNORE INTO extracted_company_urls(company_url,first_seen_at) VALUES(?,?)", (url, now_iso()))
        c.execute("INSERT OR IGNORE INTO extractor_run_urls(run_id,company_url,is_duplicate) VALUES(?,?,?)", (run_id, url, int(duplicate)))
        return not duplicate


def run_stats(run_id):
    events = _rows("SELECT kind,COUNT(*) n FROM extractor_run_events WHERE run_id=? GROUP BY kind", (run_id,))
    counts = {x["kind"]: x["n"] for x in events}
    urls = _rows("SELECT u.company_url,u.extraction_status,u.outreach_status,ru.is_duplicate FROM extractor_run_urls ru JOIN extracted_company_urls u USING(company_url) WHERE ru.run_id=? ORDER BY u.first_seen_at", (run_id,))
    return {"profiles_inspected": counts.get("inspected", 0), "eligible_urls_found": sum(not r["is_duplicate"] for r in urls), "duplicate_urls_skipped": counts.get("duplicate_url", 0), "profiles_without_website": counts.get("no_website", 0), "failed_profiles": counts.get("failed", 0), "results": urls}


def all_history():
    return _rows("SELECT company_url,first_seen_at,extraction_status,outreach_status FROM extracted_company_urls ORDER BY first_seen_at DESC")


def mark_outreach(urls):
    with con() as c:
        for url in urls:
            c.execute("UPDATE extracted_company_urls SET outreach_status='passed_to_outreach' WHERE company_url=?", (url,))
