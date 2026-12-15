"""
Tables for the review-before-send workflow, sending accounts, suppression
list and app settings. Lives in the same SQLite file as the leads.

Tables (created automatically, existing data is never changed):
    email_drafts     one generated email per lead, reviewed before sending
    suppression      addresses / @domains that must never be emailed
    sender_accounts  SMTP accounts (passwords encrypted, see utils/secret_box)
    sender_events    connection tests, sends and errors per account
    app_settings     key/value settings edited on the Settings page
"""

import json
import sqlite3
from datetime import datetime, timedelta, timezone

from database.db import con, init_db, init_email_log
from utils.helpers import now_iso

# Draft states
DRAFT = "DRAFT"                      # created, but generation failed / empty
AWAITING_REVIEW = "AWAITING_REVIEW"  # generated, waiting for the user
APPROVED = "APPROVED"                # user approved, can be sent
SENDING = "SENDING"                  # claimed by a send job
SENT = "SENT"                        # SMTP server accepted the message
FAILED = "FAILED"                    # SMTP / generation error
CANCELLED = "CANCELLED"              # user cancelled

ACTIVE_STATES = (DRAFT, AWAITING_REVIEW, APPROVED, SENDING)
EDITABLE_STATES = (DRAFT, AWAITING_REVIEW, APPROVED)
ALL_STATES = (DRAFT, AWAITING_REVIEW, APPROVED, SENDING, SENT, FAILED, CANCELLED)

_ready = set()


def init_outreach():
    from database.db import DB

    if str(DB) in _ready:
        return
    init_db()
    init_email_log()
    with con() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS email_drafts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lead_id INTEGER,
                recipient_email TEXT,
                recipient_name TEXT,
                business_name TEXT,
                website TEXT,
                recipient_type TEXT,
                proposal_id TEXT,
                proposal_category TEXT,
                sender_account_id INTEGER,
                generated_subject TEXT,
                generated_body TEXT,
                subject TEXT,
                body TEXT,
                status TEXT,
                source TEXT,
                variant INTEGER DEFAULT 1,
                edited INTEGER DEFAULT 0,
                allow_repeat INTEGER DEFAULT 0,
                context TEXT,
                error TEXT,
                message_id TEXT,
                campaign_id TEXT,
                review_session_id TEXT,
                information_confidence TEXT,
                classification TEXT,
                whatsapp_message TEXT,
                approved_by TEXT,
                created_at TEXT,
                updated_at TEXT,
                approved_at TEXT,
                sent_at TEXT
            );
            CREATE TABLE IF NOT EXISTS email_draft_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                draft_id INTEGER NOT NULL,
                actor TEXT,
                action TEXT NOT NULL,
                snapshot TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS ix_draft_history_draft ON email_draft_history(draft_id,created_at);
            CREATE INDEX IF NOT EXISTS ix_drafts_status ON email_drafts(status);
            CREATE INDEX IF NOT EXISTS ix_drafts_lead ON email_drafts(lead_id);

            CREATE TABLE IF NOT EXISTS suppression (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                value TEXT UNIQUE,
                reason TEXT,
                created_at TEXT
            );

            -- Stable per-recipient token used in one-click unsubscribe links
            -- (List-Unsubscribe header and the email footer).
            CREATE TABLE IF NOT EXISTS unsubscribe_tokens (
                email TEXT PRIMARY KEY,
                token TEXT UNIQUE,
                created_at TEXT
            );

            CREATE TABLE IF NOT EXISTS sender_accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                label TEXT,
                source TEXT,
                provider TEXT,
                from_name TEXT,
                sender_title TEXT,
                from_email TEXT,
                smtp_host TEXT,
                smtp_port INTEGER,
                security TEXT,
                username TEXT,
                password_enc TEXT,
                account_age TEXT,
                is_active INTEGER DEFAULT 1,
                is_default INTEGER DEFAULT 0,
                daily_limit INTEGER,
                min_delay_seconds INTEGER,
                warmup_enabled INTEGER DEFAULT 0,
                warmup_start_date TEXT,
                warmup_start_limit INTEGER,
                warmup_daily_increase INTEGER,
                dkim_selector TEXT,
                last_test_at TEXT,
                last_test_ok INTEGER,
                last_test_error TEXT,
                cooldown_until TEXT,
                created_at TEXT,
                updated_at TEXT
            );

            CREATE TABLE IF NOT EXISTS sender_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_id INTEGER,
                kind TEXT,
                status TEXT,
                detail TEXT,
                created_at TEXT
            );
            CREATE INDEX IF NOT EXISTS ix_events_account ON sender_events(account_id, created_at);

            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT,
                updated_at TEXT
            );

            -- Name, type and proposal of a campaign. Its emails are the rows
            -- of email_drafts / email_log with the same campaign_id.
            CREATE TABLE IF NOT EXISTS campaigns (
                id TEXT PRIMARY KEY,
                name TEXT,
                kind TEXT,
                proposal_id TEXT,
                proposal_category TEXT,
                created_at TEXT,
                status TEXT DEFAULT 'DRAFT',
                started_at TEXT,
                completed_at TEXT,
                cancelled INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS campaign_queue_jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                campaign_id TEXT NOT NULL,
                draft_id INTEGER NOT NULL,
                recipient_email TEXT NOT NULL,
                recipient_key TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'PENDING',
                dry_run INTEGER NOT NULL DEFAULT 0,
                attempts INTEGER NOT NULL DEFAULT 0,
                available_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                claimed_at TEXT,
                claim_token TEXT,
                accepted_at TEXT,
                error TEXT,
                UNIQUE(campaign_id, draft_id),
                UNIQUE(campaign_id, recipient_key)
            );
            CREATE INDEX IF NOT EXISTS ix_queue_ready ON campaign_queue_jobs(status, available_at, id);
            CREATE INDEX IF NOT EXISTS ix_queue_campaign ON campaign_queue_jobs(campaign_id, status);
            CREATE TABLE IF NOT EXISTS campaign_execution_jobs (
                campaign_id TEXT PRIMARY KEY,
                payload TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'PENDING',
                attempts INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                claimed_at TEXT,
                claim_token TEXT,
                progress_current INTEGER NOT NULL DEFAULT 0,
                progress_total INTEGER NOT NULL DEFAULT 0,
                progress_message TEXT NOT NULL DEFAULT '',
                error TEXT,
                FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS ix_campaign_execution_ready
                ON campaign_execution_jobs(status, updated_at, campaign_id);
            CREATE TABLE IF NOT EXISTS draft_generation_claims (
                lead_id INTEGER PRIMARY KEY,
                campaign_id TEXT NOT NULL,
                claim_token TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS campaign_send_limits (
                scope TEXT PRIMARY KEY,
                next_allowed_at TEXT NOT NULL,
                lease_token TEXT,
                lease_until TEXT
            );
            CREATE INDEX IF NOT EXISTS ix_drafts_campaign ON email_drafts(campaign_id);
            CREATE TABLE IF NOT EXISTS website_outreach_batches (
                id TEXT PRIMARY KEY,
                source TEXT NOT NULL DEFAULT 'manual',
                created_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'QUEUED',
                total INTEGER NOT NULL DEFAULT 0,
                processed INTEGER NOT NULL DEFAULT 0,
                emails_found INTEGER NOT NULL DEFAULT 0,
                no_email INTEGER NOT NULL DEFAULT 0,
                failed INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS website_outreach_batch_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                batch_id TEXT NOT NULL,
                position INTEGER NOT NULL,
                url TEXT NOT NULL,
                source_lead_id INTEGER,
                original_source TEXT NOT NULL DEFAULT '',
                source_campaign_id TEXT NOT NULL DEFAULT '',
                source_status TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'PENDING',
                lead_id INTEGER,
                email TEXT NOT NULL DEFAULT '',
                error TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL,
                UNIQUE(batch_id, position),
                FOREIGN KEY(batch_id) REFERENCES website_outreach_batches(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS ix_website_batch_items_batch ON website_outreach_batch_items(batch_id, position);
            """
        )
        draft_columns = {row[1] for row in c.execute("PRAGMA table_info(email_drafts)")}
        for column in ("review_session_id", "information_confidence", "classification", "whatsapp_message", "approved_by"):
            if column not in draft_columns:
                c.execute(f"ALTER TABLE email_drafts ADD COLUMN {column} TEXT")
        c.execute("""CREATE TABLE IF NOT EXISTS whatsapp_drafts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lead_id INTEGER,
            phone TEXT NOT NULL,
            body TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'AWAITING_REVIEW',
            context TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(lead_id, phone)
        )""")
        c.execute("CREATE INDEX IF NOT EXISTS ix_whatsapp_drafts_status ON whatsapp_drafts(status)")
        # Columns added by later versions; existing databases get them
        # without any data being changed.
        for table, cols in (
            ("campaigns", (("paused", "INTEGER DEFAULT 0"), ("pause_reason", "TEXT"),
                           ("paused_at", "TEXT"), ("paused_by_failures", "INTEGER DEFAULT 0"),
                           ("status", "TEXT DEFAULT 'DRAFT'"), ("started_at", "TEXT"),
                           ("completed_at", "TEXT"), ("cancelled", "INTEGER DEFAULT 0"),
                           ("last_send_claim_at", "TEXT"))),
            ("sender_accounts", (("sender_title", "TEXT"),
                                  ("consecutive_failures", "INTEGER DEFAULT 0"),
                                  ("pause_kind", "TEXT"), ("paused_at", "TEXT"))),
        ):
            existing = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
            for col, typ in cols:
                if col not in existing:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")

        item_cols = {r[1] for r in c.execute("PRAGMA table_info(website_outreach_batch_items)")}
        if "original_source" not in item_cols:
            c.execute("ALTER TABLE website_outreach_batch_items ADD COLUMN original_source TEXT NOT NULL DEFAULT ''")
        if "source_campaign_id" not in item_cols:
            c.execute("ALTER TABLE website_outreach_batch_items ADD COLUMN source_campaign_id TEXT NOT NULL DEFAULT ''")
        if "source_status" not in item_cols:
            c.execute("ALTER TABLE website_outreach_batch_items ADD COLUMN source_status TEXT NOT NULL DEFAULT ''")

        # A send job that died mid-send leaves drafts in SENDING. We cannot
        # know whether the SMTP server accepted them, so never auto-retry.
        c.execute(
            "UPDATE email_drafts SET status = ?, error = ?, updated_at = ? WHERE status = ?",
            (FAILED, "Sending was interrupted (backend restarted). Check your mailbox's "
                     "Sent folder before sending this again.", now_iso(), SENDING),
        )
        c.commit()
    _ready.add(str(DB))


def _rows(sql, params=()):
    init_outreach()
    with con() as c:
        c.row_factory = sqlite3.Row
        return [dict(r) for r in c.execute(sql, params).fetchall()]


def _exec(sql, params=()):
    init_outreach()
    with con() as c:
        cur = c.execute(sql, params)
        c.commit()
        return cur


# ============================================================
# DRAFTS
# ============================================================

def _decode_draft(d):
    if d is None:
        return None
    try:
        d["context"] = json.loads(d.get("context") or "{}")
    except (TypeError, ValueError):
        d["context"] = {}
    return d


def create_draft(data):
    now = now_iso()
    data = dict(data)
    data.setdefault("status", AWAITING_REVIEW)
    data["created_at"] = data["updated_at"] = now
    if isinstance(data.get("context"), (dict, list)):
        data["context"] = json.dumps(data["context"], ensure_ascii=False)
    cols = ",".join(data)
    cur = _exec(
        f"INSERT INTO email_drafts ({cols}) VALUES ({','.join('?' for _ in data)})",
        tuple(data.values()),
    )
    return get_draft(cur.lastrowid)


def get_draft(draft_id):
    r = _rows("SELECT * FROM email_drafts WHERE id = ?", (int(draft_id),))
    return _decode_draft(r[0]) if r else None


def list_drafts(statuses=None, limit=500, campaign_id=None):
    where, params = [], []
    if statuses:
        where.append(f"status IN ({','.join('?' for _ in statuses)})")
        params += list(statuses)
    if campaign_id:
        where.append("campaign_id = ?")
        params.append(campaign_id)
    sql = "SELECT * FROM email_drafts" + (f" WHERE {' AND '.join(where)}" if where else "")
    rows = _rows(sql + " ORDER BY id DESC LIMIT ?", (*params, int(limit)))
    return [_decode_draft(r) for r in rows]


def active_draft_for_lead(lead_id):
    marks = ",".join("?" for _ in ACTIVE_STATES)
    r = _rows(
        f"SELECT * FROM email_drafts WHERE lead_id = ? AND status IN ({marks}) ORDER BY id DESC LIMIT 1",
        (int(lead_id), *ACTIVE_STATES),
    )
    return _decode_draft(r[0]) if r else None


def claim_draft_generation(lead_id, campaign_id):
    """Reserve a lead across campaign workers to prevent overlapping drafts."""
    import uuid

    now = now_iso()
    token = uuid.uuid4().hex
    marks = ",".join("?" for _ in ACTIVE_STATES)
    with con() as c:
        c.execute("BEGIN IMMEDIATE")
        active = c.execute(
            f"SELECT 1 FROM email_drafts WHERE lead_id=? AND status IN ({marks}) LIMIT 1",
            (int(lead_id), *ACTIVE_STATES),
        ).fetchone()
        if active:
            c.rollback()
            return None
        cutoff = (_utc_from_iso(now) - timedelta(minutes=30)).isoformat(timespec="seconds")
        c.execute("DELETE FROM draft_generation_claims WHERE created_at < ?", (cutoff,))
        existing = c.execute("SELECT 1 FROM draft_generation_claims WHERE lead_id=?", (int(lead_id),)).fetchone()
        if existing:
            c.rollback()
            return None
        c.execute("INSERT INTO draft_generation_claims(lead_id,campaign_id,claim_token,created_at) VALUES(?,?,?,?)",
                  (int(lead_id), str(campaign_id), token, now))
        c.commit()
    return token


def release_draft_generation(claim_token):
    return _exec("DELETE FROM draft_generation_claims WHERE claim_token=?", (str(claim_token),)).rowcount == 1


def drafts_for_leads(lead_ids):
    """{lead_id: latest draft} for the given leads (any status)."""
    ids = [int(i) for i in lead_ids if i is not None]
    if not ids:
        return {}
    marks = ",".join("?" for _ in ids)
    found = _rows(
        f"SELECT * FROM email_drafts WHERE lead_id IN ({marks}) ORDER BY id DESC",
        ids,
    )
    out = {}
    for d in found:
        out.setdefault(d["lead_id"], _decode_draft(d))
    return out


def update_draft(draft_id, fields, only_if_status=None):
    """
    Update a draft. With only_if_status, the update only happens when the
    draft is currently in one of those states (atomic check). Returns True
    when a row was changed.
    """
    fields = dict(fields)
    if isinstance(fields.get("context"), (dict, list)):
        fields["context"] = json.dumps(fields["context"], ensure_ascii=False)
    fields["updated_at"] = now_iso()
    sets = ",".join(f"{k} = ?" for k in fields)
    params = list(fields.values()) + [int(draft_id)]
    sql = f"UPDATE email_drafts SET {sets} WHERE id = ?"
    if only_if_status:
        sql += f" AND status IN ({','.join('?' for _ in only_if_status)})"
        params += list(only_if_status)
    return _exec(sql, params).rowcount > 0


def cancel_draft(draft_id):
    """Atomically cancel an unsent draft and its pending campaign queue job."""
    now = now_iso()
    init_outreach()
    with con() as c:
        c.row_factory = sqlite3.Row
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT status FROM email_drafts WHERE id=?", (int(draft_id),)).fetchone()
        if not row:
            c.rollback()
            raise LookupError(f"Draft {draft_id} not found.")
        if row["status"] in (SENT, SENDING):
            c.rollback()
            raise ValueError(f"A {row['status'].lower()} draft can't be cancelled.")
        changed = c.execute(
            "UPDATE email_drafts SET status=?,error='Cancelled by user.',updated_at=? "
            "WHERE id=? AND status IN (?,?,?,?,?)",
            (CANCELLED, now, int(draft_id), DRAFT, AWAITING_REVIEW, APPROVED, FAILED, CANCELLED),
        ).rowcount
        if not changed:
            c.rollback()
            raise ValueError("Draft changed while it was being cancelled. Refresh and try again.")
        c.execute(
            "UPDATE campaign_queue_jobs SET status='CANCELLED',error='Draft cancelled by user.', "
            "updated_at=?,claim_token=NULL,claimed_at=NULL WHERE draft_id=? AND status IN ('PENDING','RETRYING')",
            (now, int(draft_id)),
        )
        c.commit()
    return get_draft(draft_id)


def add_draft_history(draft_id, action, snapshot, actor=None):
    init_outreach()
    _exec("INSERT INTO email_draft_history(draft_id,actor,action,snapshot,created_at) VALUES(?,?,?,?,?)",
          (int(draft_id), str(actor or ""), str(action), json.dumps(snapshot or {}, ensure_ascii=False), now_iso()))


def draft_history(draft_id):
    init_outreach()
    rows = _rows("SELECT actor,action,snapshot,created_at FROM email_draft_history WHERE draft_id=? ORDER BY id", (int(draft_id),))
    for row in rows:
        try:
            row["snapshot"] = json.loads(row.get("snapshot") or "{}")
        except (TypeError, ValueError):
            row["snapshot"] = {}
    return rows


def draft_counts():
    out = {s: 0 for s in ALL_STATES}
    for r in _rows("SELECT status, COUNT(*) AS n FROM email_drafts GROUP BY status"):
        out[r["status"]] = r["n"]
    return out


def whatsapp_drafts():
    init_outreach()
    items = _rows("SELECT * FROM whatsapp_drafts ORDER BY updated_at DESC,id DESC")
    for item in items:
        try:
            item["context"] = json.loads(item.get("context") or "{}")
        except (TypeError, ValueError):
            item["context"] = {}
    return items


def create_whatsapp_draft(data):
    init_outreach()
    now = now_iso()
    _exec(
        "INSERT INTO whatsapp_drafts(lead_id,phone,body,status,context,created_at,updated_at) VALUES(?,?,?,'AWAITING_REVIEW',?,?,?) "
        "ON CONFLICT(lead_id,phone) DO UPDATE SET body=excluded.body,status='AWAITING_REVIEW',context=excluded.context,updated_at=excluded.updated_at",
        (int(data["lead_id"]), str(data["phone"]), str(data["body"]), json.dumps(data.get("context") or {}), now, now),
    )
    return next(item for item in whatsapp_drafts() if item["lead_id"] == int(data["lead_id"]) and item["phone"] == str(data["phone"]))


def create_discovery_review_session(draft_ids, sender_account_id):
    """Atomically pin editable drafts to one account/session for sequential human review."""
    import uuid
    init_outreach()
    session_id = f"review-{uuid.uuid4().hex[:16]}"
    with con() as connection:
        connection.execute("BEGIN IMMEDIATE")
        for draft_id in dict.fromkeys(int(value) for value in draft_ids):
            row = connection.execute("SELECT status,context FROM email_drafts WHERE id=?", (draft_id,)).fetchone()
            if not row:
                raise ValueError(f"Draft {draft_id} was not found.")
            if row[0] not in (DRAFT, AWAITING_REVIEW, APPROVED):
                raise ValueError(f"Draft {draft_id} is no longer editable.")
            try:
                context = json.loads(row[1] or "{}")
            except (TypeError, ValueError):
                context = {}
            if not context.get("discovery_channel"):
                raise ValueError(f"Draft {draft_id} is not a discovery draft.")
            context["review_session_id"] = session_id
            connection.execute("UPDATE email_drafts SET sender_account_id=?, status=?, approved_at=NULL, context=?, updated_at=? WHERE id=?",
                               (int(sender_account_id), AWAITING_REVIEW, json.dumps(context, ensure_ascii=False), now_iso(), draft_id))
        connection.commit()
    return session_id


# ============================================================
# CAMPAIGNS
# ============================================================

# kind: bulk (Campaigns page) | website | manual. The two manual workflows
# each collect their emails in one standing campaign.
STANDING_CAMPAIGNS = {
    "website": ("WEBSITE-OUTREACH", "Website-Based Smart Outreach"),
    "manual": ("MANUAL-EMAILS", "Manual Email Generator"),
}


def create_campaign(name, kind="bulk", proposal_id="", proposal_category=""):
    from database.db import campaign_exists
    from utils.helpers import campaign_id as new_campaign_id

    cid = base = new_campaign_id()
    n = 2
    while get_campaign(cid) or campaign_exists(cid):
        cid = f"{base}-{n}"
        n += 1
    _exec(
        "INSERT INTO campaigns (id, name, kind, proposal_id, proposal_category, created_at) VALUES (?,?,?,?,?,?)",
        (cid, str(name or cid)[:120], kind, str(proposal_id or ""), proposal_category or "", now_iso()),
    )
    return get_campaign(cid)


def create_campaign_execution(name, payload, proposal_id="", proposal_category=""):
    """Create one campaign and one durable job for its complete preparation workflow."""
    import uuid
    import outreach

    cid = uuid.uuid4().hex[:12]
    now = now_iso()
    campaign_name = str(name or "").strip() or outreach.campaign_name_from_criteria(payload.get("search_criteria")) or "Campaign"
    init_outreach()
    with con() as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute(
            "INSERT INTO campaigns (id,name,kind,proposal_id,proposal_category,created_at,status) "
            "VALUES (?,?,?,?,?,?, 'QUEUED')",
            (cid, campaign_name[:120], "bulk", str(proposal_id or ""),
             str(proposal_category or ""), now),
        )
        c.execute(
            "INSERT INTO campaign_execution_jobs "
            "(campaign_id,payload,status,created_at,updated_at,progress_total) "
            "VALUES (?,?, 'PENDING',?,?,?)",
            (cid, json.dumps(payload, ensure_ascii=False), now, now,
             len(payload.get("lead_ids") or [])),
        )
        c.commit()
    return campaign_queue_detail(cid)


def claim_campaign_execution():
    """Claim one entire campaign preparation atomically; separate workers can claim other campaigns."""
    import uuid

    init_outreach()
    now = now_iso()
    token = uuid.uuid4().hex
    with con() as c:
        c.row_factory = sqlite3.Row
        c.execute("BEGIN IMMEDIATE")
        row = c.execute(
            """SELECT e.* FROM campaign_execution_jobs e JOIN campaigns p ON p.id=e.campaign_id
               WHERE e.status='PENDING' AND p.paused=0 AND COALESCE(p.cancelled,0)=0
               ORDER BY e.created_at,e.campaign_id LIMIT 1"""
        ).fetchone()
        if not row:
            c.commit()
            return None
        updated = c.execute(
            """UPDATE campaign_execution_jobs SET status='PROCESSING',attempts=attempts+1,
               claimed_at=?,claim_token=?,updated_at=?,error=NULL
               WHERE campaign_id=? AND status='PENDING'""",
            (now, token, now, row["campaign_id"]),
        ).rowcount
        if not updated:
            c.rollback()
            return None
        c.execute("UPDATE campaigns SET status='PREPARING',started_at=COALESCE(started_at,?) WHERE id=?",
                  (now, row["campaign_id"]))
        c.commit()
    result = dict(row)
    result.update(claim_token=token, attempts=int(row["attempts"] or 0) + 1)
    result["payload"] = json.loads(result["payload"] or "{}")
    return result


def update_campaign_execution_progress(cid, token, current, total, message):
    now = now_iso()
    with con() as c:
        cur = c.execute(
            """UPDATE campaign_execution_jobs SET progress_current=?,progress_total=?,
               progress_message=?,updated_at=? WHERE campaign_id=? AND status='PROCESSING' AND claim_token=?""",
            (int(current), int(total), str(message or "")[:500], now, str(cid), str(token)),
        )
        c.commit()
    return cur.rowcount == 1


def finish_campaign_execution(cid, token, status, error=""):
    """Finalize a campaign-generation job and derive the campaign state from its own draft records."""
    now = now_iso()
    cid = str(cid)
    final = str(status).upper()
    with con() as c:
        c.row_factory = sqlite3.Row
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT campaign_id FROM campaign_execution_jobs WHERE campaign_id=? AND claim_token=?",
                        (cid, str(token))).fetchone()
        if not row:
            c.rollback()
            return False
        c.execute(
            """UPDATE campaign_execution_jobs SET status=?,updated_at=?,claim_token=NULL,claimed_at=NULL,
               progress_message=?,error=? WHERE campaign_id=? AND claim_token=?""",
            (final, now, "Email preparation complete." if final == "COMPLETED" else str(error or "")[:500],
             str(error or "")[:1000], cid, str(token)),
        )
        if final == "CANCELLED":
            campaign_status = "CANCELLED"
        elif final == "PENDING":
            current = c.execute("SELECT paused FROM campaigns WHERE id=?", (cid,)).fetchone()
            campaign_status = "PAUSED" if current and current["paused"] else "QUEUED"
        elif final == "FAILED":
            campaign_status = "FAILED"
        else:
            counts = c.execute(
                "SELECT status,COUNT(*) AS n FROM email_drafts WHERE campaign_id=? GROUP BY status", (cid,)
            ).fetchall()
            by_status = {r["status"]: int(r["n"]) for r in counts}
            if by_status.get(AWAITING_REVIEW, 0) or by_status.get(DRAFT, 0):
                campaign_status = "AWAITING_REVIEW"
            elif by_status.get(APPROVED, 0):
                campaign_status = "READY_TO_SEND"
            elif by_status.get(SENT, 0):
                campaign_status = "COMPLETED"
            else:
                campaign_status = "COMPLETED_WITH_ERRORS"
        c.execute("UPDATE campaigns SET status=?,completed_at=? WHERE id=? AND cancelled=0",
                  (campaign_status, now if campaign_status.startswith("COMPLETED") else None, cid))
        c.commit()
    return True


def recover_campaign_executions(stale_after_seconds=900):
    """Requeue abandoned preparation jobs; generation skips drafts already created for this campaign."""
    init_outreach()
    cutoff = (_utc_from_iso(now_iso()) - timedelta(seconds=max(60, int(stale_after_seconds)))).isoformat(timespec="seconds")
    now = now_iso()
    with con() as c:
        c.row_factory = sqlite3.Row
        c.execute("BEGIN IMMEDIATE")
        rows = c.execute(
            """SELECT e.campaign_id FROM campaign_execution_jobs e JOIN campaigns p ON p.id=e.campaign_id
               WHERE e.status='PROCESSING' AND e.updated_at < ? AND p.paused=0 AND p.cancelled=0""", (cutoff,)
        ).fetchall()
        for row in rows:
            c.execute(
                """UPDATE campaign_execution_jobs SET status='PENDING',claim_token=NULL,claimed_at=NULL,
                   updated_at=?,error='Recovered after worker restart.' WHERE campaign_id=? AND status='PROCESSING'""",
                (now, row["campaign_id"]),
            )
            c.execute("UPDATE campaigns SET status='QUEUED' WHERE id=? AND status='PREPARING'", (row["campaign_id"],))
        c.commit()


def standing_campaign(kind):
    cid, name = STANDING_CAMPAIGNS[kind]
    _exec(
        "INSERT OR IGNORE INTO campaigns (id, name, kind, proposal_id, proposal_category, created_at) "
        "VALUES (?,?,?,?,?,?)",
        (cid, name, kind, "", "", now_iso()),
    )
    return get_campaign(cid)


def get_campaign(cid):
    r = _rows("SELECT * FROM campaigns WHERE id = ?", (str(cid),))
    return r[0] if r else None


QUEUE_TERMINAL = ("ACCEPTED", "DRY_RUN", "FAILED", "CANCELLED")


def queue_campaign(cid, dry_run=False, draft_ids=None, allow_paused=False):
    """Persist one job per eligible, approved recipient; safe to call twice."""
    cid = str(cid)
    now = now_iso()
    init_outreach()
    with con() as c:
        c.row_factory = sqlite3.Row
        c.execute("BEGIN IMMEDIATE")
        campaign = c.execute("SELECT * FROM campaigns WHERE id = ?", (cid,)).fetchone()
        if not campaign:
            raise LookupError("Campaign not found.")
        if campaign["cancelled"]:
            raise ValueError("A cancelled campaign cannot be started.")
        if campaign["paused"] and not allow_paused:
            raise ValueError("Resume this campaign before starting it.")
        sql = "SELECT id, recipient_email FROM email_drafts WHERE campaign_id = ? AND status = ?"
        params = [cid, APPROVED]
        if draft_ids is not None:
            ids = list(dict.fromkeys(int(i) for i in draft_ids))
            if not ids:
                raise ValueError("Select at least one approved draft.")
            sql += f" AND id IN ({','.join('?' for _ in ids)})"
            params.extend(ids)
        drafts = c.execute(sql + " ORDER BY id", params).fetchall()
        for draft in drafts:
            email = str(draft["recipient_email"] or "").strip()
            if not email:
                continue
            c.execute(
                """INSERT OR IGNORE INTO campaign_queue_jobs
                   (campaign_id,draft_id,recipient_email,recipient_key,status,dry_run,attempts,
                    available_at,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,0,?,?,?)""",
                (cid, int(draft["id"]), email, email.lower(), "PENDING", int(bool(dry_run)), now, now, now),
            )
            c.execute("""UPDATE campaign_queue_jobs SET status='PENDING',dry_run=?,available_at=?,
                       attempts=0,accepted_at=NULL,updated_at=?,error=NULL
                       WHERE campaign_id=? AND draft_id=? AND status IN ('DRY_RUN','FAILED')""",
                      (int(bool(dry_run)), now, now, cid, int(draft["id"])))
        count = c.execute(
            "SELECT COUNT(*) FROM campaign_queue_jobs WHERE campaign_id = ?", (cid,)
        ).fetchone()[0]
        if not count:
            raise ValueError("This campaign has no approved drafts to queue.")
        active = c.execute("SELECT COUNT(*) FROM campaign_queue_jobs WHERE campaign_id=? AND status NOT IN ('ACCEPTED','DRY_RUN','FAILED','CANCELLED')", (cid,)).fetchone()[0]
        if not active:
            raise ValueError("This campaign has no pending recipients to start.")
        c.execute(
            """UPDATE campaigns SET status = CASE WHEN paused = 1 THEN 'PAUSED' ELSE 'QUEUED' END,
               started_at = COALESCE(started_at, ?), completed_at = NULL WHERE id = ?""",
            (now, cid),
        )
        c.commit()
    return campaign_queue_detail(cid)


def queue_selected_drafts(draft_ids, dry_run=False):
    """Queue selected approved drafts, grouping them by their existing campaign."""
    ids = list(dict.fromkeys(int(i) for i in draft_ids))
    if not ids:
        raise ValueError("Select at least one approved draft.")
    drafts = [get_draft(i) for i in ids]
    groups = {}
    skipped = []
    queued_ids = []
    for d in drafts:
        if not d:
            raise LookupError("A selected draft no longer exists.")
        if d.get("status") != APPROVED:
            skipped.append({"draft_id": d["id"], "business": d.get("business_name") or "",
                            "email": d.get("recipient_email") or "",
                            "reason": f"Draft is {d.get('status')}, not APPROVED."})
            continue
        cid = d.get("campaign_id")
        if not cid:
            c = create_campaign("Queued campaign", kind="bulk")
            cid = c["id"]
            update_draft(d["id"], {"campaign_id": cid})
        groups.setdefault(str(cid), []).append(int(d["id"]))
        queued_ids.append(int(d["id"]))
    results = []
    for cid, group in groups.items():
        results.append(queue_campaign(cid, dry_run=dry_run, draft_ids=group, allow_paused=True))
    return {"campaigns": results, "queued_draft_ids": queued_ids, "skipped": skipped}


def claim_queue_job():
    """Atomically claim one due job; safe across threads/processes sharing the DB."""
    import uuid
    now = now_iso()
    token = uuid.uuid4().hex
    init_outreach()
    with con() as c:
        c.row_factory = sqlite3.Row
        c.execute("BEGIN IMMEDIATE")
        row = c.execute(
            """SELECT q.* FROM campaign_queue_jobs q JOIN campaigns p ON p.id=q.campaign_id
               WHERE q.status IN ('PENDING','RETRYING') AND q.available_at <= ?
                 AND p.paused=0 AND COALESCE(p.cancelled,0)=0 AND COALESCE(p.status,'')!='FAILED'
               ORDER BY COALESCE(p.last_send_claim_at,'') ASC,q.available_at,q.id LIMIT 1""", (now,),
        ).fetchone()
        if not row:
            c.commit()
            return None
        changed = c.execute(
            """UPDATE campaign_queue_jobs SET status='PROCESSING',attempts=attempts+1,
               claimed_at=?,claim_token=?,updated_at=?,error=NULL WHERE id=?
               AND status IN ('PENDING','RETRYING')""",
            (now, token, now, row["id"]),
        ).rowcount
        if not changed:
            c.rollback()
            return None
        c.execute("UPDATE campaigns SET status='RUNNING',last_send_claim_at=? WHERE id=? AND paused=0",
                  (now, row["campaign_id"]))
        c.commit()
    result = dict(row)
    result.update(claim_token=token, attempts=int(row["attempts"] or 0) + 1)
    return result


def finish_queue_job(job_id, claim_token, status, error="", accepted=False, retry_after=None):
    """Complete or reschedule a claimed job only when the claim token matches."""
    now = now_iso()
    init_outreach()
    with con() as c:
        c.row_factory = sqlite3.Row
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT campaign_id FROM campaign_queue_jobs WHERE id=? AND claim_token=?",
                        (int(job_id), str(claim_token))).fetchone()
        if not row:
            c.rollback()
            return False
        if retry_after:
            available = (_utc_from_iso(now) + timedelta(seconds=max(1, int(retry_after)))).isoformat(timespec="seconds")
            c.execute("""UPDATE campaign_queue_jobs SET status='RETRYING',available_at=?,updated_at=?,
                       claim_token=NULL,claimed_at=NULL,error=? WHERE id=? AND claim_token=?""",
                      (available, now, str(error)[:1000], int(job_id), str(claim_token)))
        else:
            final = str(status).upper()
            accepted_at = now if accepted else None
            c.execute("""UPDATE campaign_queue_jobs SET status=?,updated_at=?,claim_token=NULL,
                       claimed_at=NULL,accepted_at=?,error=? WHERE id=? AND claim_token=?""",
                      (final, now, accepted_at, str(error or "")[:1000], int(job_id), str(claim_token)))
        cid = row["campaign_id"]
        remaining = c.execute(
            "SELECT COUNT(*) FROM campaign_queue_jobs WHERE campaign_id=? AND status NOT IN ('ACCEPTED','DRY_RUN','FAILED','CANCELLED')",
            (cid,),
        ).fetchone()[0]
        paused = c.execute("SELECT paused,cancelled FROM campaigns WHERE id=?", (cid,)).fetchone()
        if paused and not paused["cancelled"]:
            if paused["paused"]:
                c.execute("UPDATE campaigns SET status='PAUSED' WHERE id=?", (cid,))
            elif remaining:
                processing = c.execute(
                    "SELECT COUNT(*) FROM campaign_queue_jobs WHERE campaign_id=? AND status='PROCESSING'",
                    (cid,),
                ).fetchone()[0]
                preparing = c.execute(
                    "SELECT 1 FROM campaign_execution_jobs WHERE campaign_id=? AND status IN ('PENDING','PROCESSING') LIMIT 1",
                    (cid,),
                ).fetchone()
                # Future-dated retries are still active work, but nothing is
                # currently being sent. Keep the campaign queued until a
                # worker can claim them instead of displaying a false RUNNING.
                status = "RUNNING" if processing else "PREPARING" if preparing else "QUEUED"
                c.execute("UPDATE campaigns SET status=?,completed_at=NULL WHERE id=?", (status, cid))
            else:
                failed = c.execute("SELECT COUNT(*) FROM campaign_queue_jobs WHERE campaign_id=? AND status='FAILED'", (cid,)).fetchone()[0]
                c.execute("UPDATE campaigns SET status=?,completed_at=? WHERE id=?",
                          ("COMPLETED_WITH_ERRORS" if failed else "COMPLETED", now, cid))
        c.commit()
    return True


def recover_queue_jobs():
    """Resolve claims left by a crashed process without replaying ambiguous SMTP sends."""
    init_outreach()
    now = now_iso()
    with con() as c:
        c.row_factory = sqlite3.Row
        c.execute("BEGIN IMMEDIATE")
        cutoff = (_utc_from_iso(now) - timedelta(minutes=6)).isoformat(timespec="seconds")
        rows = c.execute(
            """SELECT q.id,q.campaign_id,q.draft_id,d.status AS draft_status,d.sent_at AS draft_sent_at
               FROM campaign_queue_jobs q LEFT JOIN email_drafts d ON d.id=q.draft_id
               WHERE q.status='PROCESSING' AND q.claimed_at < ?""", (cutoff,)
        ).fetchall()
        for r in rows:
            # The existing send path claims APPROVED -> SENDING immediately before SMTP.
            # An untouched APPROVED draft is safe to return to the queue; any later state is ambiguous.
            if r["draft_status"] == SENT:
                c.execute("""UPDATE campaign_queue_jobs SET status='ACCEPTED',claim_token=NULL,
                           claimed_at=NULL,accepted_at=COALESCE(?,?),updated_at=?,error=''
                           WHERE id=?""",
                          (r["draft_sent_at"], now, now, r["id"]))
            elif r["draft_status"] == APPROVED:
                c.execute("""UPDATE campaign_queue_jobs SET status='PENDING',claim_token=NULL,
                           claimed_at=NULL,updated_at=?,error='Recovered after worker restart.' WHERE id=?""",
                          (now, r["id"]))
            else:
                c.execute("""UPDATE campaign_queue_jobs SET status='FAILED',claim_token=NULL,
                           claimed_at=NULL,updated_at=?,error=? WHERE id=?""",
                          (now, "Interrupted while sending; check the sender's Sent folder before retrying.", r["id"]))
        for campaign in c.execute("SELECT id,paused,cancelled FROM campaigns WHERE status IN ('QUEUED','RUNNING','PREPARING','READY_TO_SEND','AWAITING_REVIEW')").fetchall():
            if campaign["paused"] or campaign["cancelled"]:
                continue
            preparing = c.execute("SELECT 1 FROM campaign_execution_jobs WHERE campaign_id=? AND status IN ('PENDING','PROCESSING') LIMIT 1", (campaign["id"],)).fetchone()
            if preparing:
                continue
            pending = c.execute("SELECT COUNT(*) FROM campaign_queue_jobs WHERE campaign_id=? AND status NOT IN ('ACCEPTED','DRY_RUN','FAILED','CANCELLED')", (campaign["id"],)).fetchone()[0]
            if not pending:
                failed = c.execute("SELECT COUNT(*) FROM campaign_queue_jobs WHERE campaign_id=? AND status='FAILED'", (campaign["id"],)).fetchone()[0]
                c.execute("UPDATE campaigns SET status=?,completed_at=COALESCE(completed_at,?) WHERE id=?",
                          ("COMPLETED_WITH_ERRORS" if failed else "COMPLETED", now, campaign["id"]))
        c.execute("UPDATE campaign_send_limits SET lease_token=NULL,lease_until=NULL WHERE lease_until < ?", (now,))
        c.commit()


def reserve_send_slot(account_id, min_delay_seconds, rate_per_second, lease_seconds=300):
    """Reserve shared global/account rate slots and exclusive send leases in SQLite."""
    import uuid
    init_outreach()
    now_dt = _utc_from_iso(now_iso())
    now = now_dt.isoformat(timespec="seconds")
    token = uuid.uuid4().hex
    scopes = [("global", 1.0 / max(0.01, float(rate_per_second))),
              (f"account:{str(account_id or 0).strip().lower()}", max(0, int(min_delay_seconds)))]
    with con() as c:
        c.row_factory = sqlite3.Row
        c.execute("BEGIN IMMEDIATE")
        latest = now_dt
        for scope, _interval in scopes:
            row = c.execute("SELECT next_allowed_at,lease_until FROM campaign_send_limits WHERE scope=?", (scope,)).fetchone()
            if row:
                if scope != "global" and row["lease_until"] and _utc_from_iso(row["lease_until"]) > now_dt:
                    delay = (_utc_from_iso(row["lease_until"]) - now_dt).total_seconds()
                    c.commit()
                    return {"retry_after": max(0.1, delay)}
                latest = max(latest, _utc_from_iso(row["next_allowed_at"]))
        wait = max(0, (latest - now_dt).total_seconds())
        for scope, interval in scopes:
            next_at = latest + timedelta(seconds=interval)
            until = latest + timedelta(seconds=max(lease_seconds, interval + 60))
            c.execute("""INSERT INTO campaign_send_limits(scope,next_allowed_at,lease_token,lease_until)
                       VALUES(?,?,?,?) ON CONFLICT(scope) DO UPDATE SET next_allowed_at=excluded.next_allowed_at,
                       lease_token=excluded.lease_token,lease_until=excluded.lease_until""",
                      (scope, next_at.isoformat(timespec="seconds"), token, until.isoformat(timespec="seconds")))
        c.commit()
    return {"token": token, "send_at": latest.isoformat(timespec="seconds"), "wait": wait}


def release_send_slot(token):
    _exec("UPDATE campaign_send_limits SET lease_token=NULL,lease_until=NULL WHERE lease_token=?", (str(token),))


def cancel_campaign_queue(cid):
    now = now_iso()
    init_outreach()
    with con() as c:
        c.row_factory = sqlite3.Row
        c.execute("BEGIN IMMEDIATE")
        campaign = c.execute("SELECT id FROM campaigns WHERE id=?", (str(cid),)).fetchone()
        if not campaign:
            return None
        c.execute("UPDATE campaigns SET cancelled=1,paused=0,status='CANCELLED',completed_at=? WHERE id=?", (now, str(cid)))
        c.execute("UPDATE campaign_execution_jobs SET status='CANCELLED',updated_at=?,claim_token=NULL,claimed_at=NULL,error='Campaign cancelled.' WHERE campaign_id=? AND status='PENDING'", (now, str(cid)))
        c.execute("UPDATE campaign_queue_jobs SET status='CANCELLED',updated_at=?,claim_token=NULL WHERE campaign_id=? AND status IN ('PENDING','RETRYING')", (now, str(cid)))
        c.execute("UPDATE email_drafts SET status=?,error='Campaign cancelled.' WHERE campaign_id=? AND status=?", (CANCELLED, str(cid), APPROVED))
        c.commit()
    return campaign_queue_detail(cid)


def campaign_queue_overview():
    recover_queue_jobs()
    campaigns = _rows("""SELECT c.*,
        (SELECT e.status FROM campaign_execution_jobs e WHERE e.campaign_id=c.id) AS execution_status,
        COALESCE((SELECT e.progress_current FROM campaign_execution_jobs e WHERE e.campaign_id=c.id),0) AS generation_processed,
        COALESCE((SELECT e.progress_total FROM campaign_execution_jobs e WHERE e.campaign_id=c.id),0) AS generation_total,
        COALESCE((SELECT e.progress_message FROM campaign_execution_jobs e WHERE e.campaign_id=c.id),'') AS generation_message,
        (SELECT e.error FROM campaign_execution_jobs e WHERE e.campaign_id=c.id) AS generation_error,
        (SELECT COUNT(*) FROM email_drafts d WHERE d.campaign_id=c.id) AS drafts_total,
        (SELECT COUNT(*) FROM email_drafts d WHERE d.campaign_id=c.id AND d.status='APPROVED') AS drafts_ready,
        (SELECT COUNT(*) FROM email_drafts d WHERE d.campaign_id=c.id AND d.status IN ('DRAFT','AWAITING_REVIEW')) AS drafts_review,
        (SELECT COUNT(*) FROM campaign_queue_jobs q WHERE q.campaign_id=c.id) AS jobs_total,
        (SELECT COUNT(*) FROM campaign_queue_jobs q WHERE q.campaign_id=c.id AND q.status IN ('PENDING','RETRYING')) AS jobs_pending,
        (SELECT COUNT(*) FROM campaign_queue_jobs q WHERE q.campaign_id=c.id AND q.status='RETRYING') AS jobs_retrying,
        (SELECT MIN(q.available_at) FROM campaign_queue_jobs q WHERE q.campaign_id=c.id AND q.status='RETRYING') AS next_retry_at,
        (SELECT q.error FROM campaign_queue_jobs q WHERE q.campaign_id=c.id AND q.status='RETRYING' ORDER BY q.available_at,q.id LIMIT 1) AS next_retry_reason,
        (SELECT COUNT(*) FROM campaign_queue_jobs q WHERE q.campaign_id=c.id AND q.status='PROCESSING') AS jobs_processing,
        (SELECT COUNT(*) FROM campaign_queue_jobs q WHERE q.campaign_id=c.id AND q.status='ACCEPTED') AS accepted,
        (SELECT COUNT(*) FROM campaign_queue_jobs q WHERE q.campaign_id=c.id AND q.status='DRY_RUN') AS dry_run,
        (SELECT COUNT(*) FROM campaign_queue_jobs q WHERE q.campaign_id=c.id AND q.status='FAILED') AS failed,
        (SELECT COUNT(*) FROM campaign_queue_jobs q WHERE q.campaign_id=c.id AND q.status='CANCELLED') AS cancelled_jobs,
        (SELECT COUNT(*) FROM sender_events e WHERE e.kind='bounce' AND e.detail LIKE '%' || c.id || '%') AS bounced
        FROM campaigns c ORDER BY c.created_at DESC""")
    for c in campaigns:
        c["paused"] = bool(c.get("paused"))
        c["cancelled"] = bool(c.get("cancelled"))
        c["processed"] = int(c["accepted"] or 0) + int(c["dry_run"] or 0) + int(c["failed"] or 0) + int(c["cancelled_jobs"] or 0)
        if (c.get("status") == "RUNNING" and c.get("execution_status") not in ("PENDING", "PROCESSING")
                and c["jobs_retrying"] > 0
                and c["jobs_processing"] == 0 and not c["paused"] and not c["cancelled"]):
            # Correct the display for old campaigns that were left RUNNING
            # when their only remaining recipients were future-dated retries.
            c["status"] = "QUEUED"
        if c["execution_status"] in ("PENDING", "PROCESSING"):
            c["processed"] = int(c["generation_processed"] or 0)
            c["progress"] = round(100 * c["processed"] / c["generation_total"]) if c["generation_total"] else 0
        else:
            c["progress"] = round(100 * c["processed"] / c["jobs_total"]) if c["jobs_total"] else (100 if c["execution_status"] == "COMPLETED" else 0)
    return campaigns


ACTIVE_CAMPAIGN_STATUSES = ("QUEUED", "PREPARING", "READY_TO_SEND", "AWAITING_REVIEW", "RUNNING", "PAUSED")


def _campaign_is_active(campaign):
    if campaign.get("status") in ACTIVE_CAMPAIGN_STATUSES:
        return True
    outstanding = int(campaign.get("jobs_pending") or 0) + int(campaign.get("jobs_processing") or 0)
    return campaign.get("execution_status") in ("PENDING", "PROCESSING") or outstanding > 0


def _campaign_within_window(campaign, period, now=None):
    """Compare creation time safely; rows without valid timestamps do not match a finite window."""
    if period in (None, "all"):
        return True
    hours = {"hour": 1, "24h": 24, "month": 24 * 30}.get(period)
    if not hours:
        return False
    timestamp = campaign.get("created_at")
    if not timestamp:
        return False
    try:
        created = _utc_from_iso(timestamp)
    except (TypeError, ValueError, OverflowError):
        return False
    now = now or datetime.now(timezone.utc)
    return created >= now - timedelta(hours=hours)


def _campaign_activity_within_window(campaign, period, now=None):
    """Queue filters follow a campaign's latest run, including reused workflow campaigns."""
    if period in (None, "all"):
        return True
    hours = {"hour": 1, "24h": 24, "month": 24 * 30}.get(period)
    if not hours:
        return False
    timestamps = []
    for key in ("created_at", "started_at", "completed_at"):
        try:
            if campaign.get(key):
                timestamps.append(_utc_from_iso(campaign[key]))
        except (TypeError, ValueError, OverflowError):
            continue
    now = now or datetime.now(timezone.utc)
    return bool(timestamps) and max(timestamps) >= now - timedelta(hours=hours)


def filter_campaign_queue(campaigns, period="24h", now=None):
    """Active campaigns remain; recent completed campaigns use their latest activity time."""
    period = period or "24h"
    return [c for c in campaigns if _campaign_is_active(c) or _campaign_activity_within_window(c, period, now)]


def filter_campaign_history(campaigns, period="all", now=None):
    """History is complete by default and can be narrowed by campaign creation time."""
    return [c for c in campaigns if _campaign_within_window(c, period, now)]


def create_website_batch(batch_id, urls, source="manual", source_lead_ids=None, original_sources=None, source_campaign_ids=None, source_statuses=None):
    """Persist one independent website batch and its original URL/source associations."""
    now = now_iso()
    ids = list(source_lead_ids or [])
    init_outreach()
    with con() as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute("INSERT INTO website_outreach_batches(id,source,created_at,status,total) VALUES(?,?,?,'RUNNING',?)",
                  (str(batch_id), str(source or "manual"), now, len(urls)))
        sources = list(original_sources or [])
        campaign_ids = list(source_campaign_ids or [])
        statuses = list(source_statuses or [])
        c.executemany(
            "INSERT INTO website_outreach_batch_items(batch_id,position,url,source_lead_id,original_source,source_campaign_id,source_status,status,updated_at) VALUES(?,?,?,?,?,?,?, 'PENDING',?)",
            [(str(batch_id), i, str(url), (ids[i] if i < len(ids) else None), str(sources[i] or "") if i < len(sources) else "", str(campaign_ids[i] or "") if i < len(campaign_ids) else "", str(statuses[i] or "") if i < len(statuses) else "", now) for i, url in enumerate(urls)],
        )
        c.commit()
    return get_website_batch(batch_id)


def update_website_batch_item(batch_id, position, *, status, lead_id=None, email="", error=""):
    now = now_iso()
    init_outreach()
    with con() as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute("UPDATE website_outreach_batch_items SET status=?,lead_id=?,email=?,error=?,updated_at=? WHERE batch_id=? AND position=?",
                  (str(status), lead_id, str(email or ""), str(error or "")[:500], now, str(batch_id), int(position)))
        c.execute("""UPDATE website_outreach_batches SET
                    processed=(SELECT COUNT(*) FROM website_outreach_batch_items WHERE batch_id=? AND status!='PENDING'),
                    emails_found=(SELECT COUNT(*) FROM website_outreach_batch_items WHERE batch_id=? AND trim(COALESCE(email,''))!=''),
                    no_email=(SELECT COUNT(*) FROM website_outreach_batch_items WHERE batch_id=? AND status='NO_EMAIL'),
                    failed=(SELECT COUNT(*) FROM website_outreach_batch_items WHERE batch_id=? AND status='FAILED'),
                    status=CASE WHEN NOT EXISTS(SELECT 1 FROM website_outreach_batch_items WHERE batch_id=? AND status='PENDING') THEN 'COMPLETED' ELSE 'RUNNING' END
                    WHERE id=?""", (str(batch_id), str(batch_id), str(batch_id), str(batch_id), str(batch_id), str(batch_id)))
        c.commit()
    return get_website_batch(batch_id)


def get_website_batch(batch_id):
    rows = _rows("SELECT * FROM website_outreach_batches WHERE id=?", (str(batch_id),))
    if not rows:
        return None
    batch = rows[0]
    batch["items"] = _rows("SELECT * FROM website_outreach_batch_items WHERE batch_id=? ORDER BY position", (str(batch_id),))
    return batch


def list_website_batches(limit=100):
    return _rows("SELECT * FROM website_outreach_batches ORDER BY created_at DESC LIMIT ?", (int(limit),))


def campaign_queue_detail(cid):
    c = next((x for x in campaign_queue_overview() if x["id"] == str(cid)), None)
    if not c:
        return None
    c["jobs"] = _rows("""SELECT q.*,d.subject,d.business_name,d.recipient_name,d.message_id,d.sent_at
        FROM campaign_queue_jobs q LEFT JOIN email_drafts d ON d.id=q.draft_id
        WHERE q.campaign_id=? ORDER BY q.id""", (str(cid),))
    return c


def _utc_from_iso(value):
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def campaign_overview():
    """
    Every campaign with its draft counts, newest first. Combines the
    campaigns table, the email log and campaigns recorded only on the leads
    table by older versions (see database.db.get_campaigns).
    """
    from database.db import get_campaigns

    out = {c["campaign_id"]: dict(c) for c in get_campaigns()}
    for c in _rows("SELECT * FROM campaigns"):
        row = out.setdefault(c["id"], {"campaign_id": c["id"], "started_at": c["created_at"], "sent": 0,
                                       "dry_run": 0, "failed": 0, "total": 0, "source": "campaigns"})
        row.update(name=c["name"], kind=c["kind"], proposal_id=c["proposal_id"],
                   proposal_category=c["proposal_category"], created_at=c["created_at"],
                   paused=bool(c["paused"]), pause_reason=c["pause_reason"] or "",
                   paused_at=c["paused_at"], paused_by_failures=bool(c["paused_by_failures"]))
        if c["created_at"] and (not row.get("started_at") or c["created_at"] < row["started_at"]):
            row["started_at"] = c["created_at"]
    counts = _rows(
        "SELECT campaign_id, status, COUNT(*) AS n FROM email_drafts "
        "WHERE COALESCE(campaign_id, '') != '' GROUP BY campaign_id, status"
    )
    for r in counts:
        row = out.get(r["campaign_id"])
        if row is not None:
            row.setdefault("drafts", {})[r["status"]] = r["n"]
    for row in out.values():
        row.setdefault("name", row["campaign_id"])
        row.setdefault("kind", "bulk")
        row.setdefault("proposal_category", "")
        row.setdefault("drafts", {})
        row.setdefault("paused", False)
        row.setdefault("pause_reason", "")
        row.setdefault("paused_at", None)
        row.setdefault("paused_by_failures", False)
    return sorted(out.values(), key=lambda x: str(x.get("started_at") or ""), reverse=True)


# ============================================================
# CONTACT HISTORY (new vs previously contacted recipient)
# ============================================================

def contact_history(emails):
    """
    {email: {"state": "new" | "previously_contacted", "sent_count", "last_sent_at"}}

    Based on real records: successful sends in email_log and leads marked
    as emailed. Dry runs do not count.
    """
    emails = [str(e or "").strip().lower() for e in emails if e]
    out = {e: {"state": "new", "sent_count": 0, "last_sent_at": None} for e in emails}
    if not emails:
        return out
    marks = ",".join("?" for _ in emails)
    rows = _rows(
        f"""
        SELECT lower(trim(email)) AS e, COUNT(*) AS n, MAX(created_at) AS last
        FROM email_log WHERE status = 'SENT' AND lower(trim(email)) IN ({marks})
        GROUP BY lower(trim(email))
        """,
        emails,
    )
    rows += _rows(
        f"""
        SELECT lower(trim(email)) AS e, COUNT(*) AS n, MAX(sent_at) AS last
        FROM leads WHERE email_sent = 1 AND lower(trim(email)) IN ({marks})
        GROUP BY lower(trim(email))
        """,
        emails,
    )
    for r in rows:
        h = out[r["e"]]
        h["state"] = "previously_contacted"
        h["sent_count"] = max(h["sent_count"], r["n"])
        if r["last"] and (not h["last_sent_at"] or r["last"] > h["last_sent_at"]):
            h["last_sent_at"] = r["last"]
    return out


# ============================================================
# SUPPRESSION LIST
# ============================================================

def normalize_suppression(value):
    v = str(value or "").strip().lower()
    if v.startswith("@"):
        return v if "." in v[1:] else ""
    return v if "@" in v and "." in v.split("@", 1)[1] else ""


def add_suppression(value, reason=""):
    v = normalize_suppression(value)
    if not v:
        raise ValueError("Enter a full email address (name@company.com) or a domain starting with @ (@company.com).")
    _exec(
        "INSERT OR IGNORE INTO suppression (value, reason, created_at) VALUES (?,?,?)",
        (v, str(reason or "")[:300], now_iso()),
    )
    return v


def remove_suppression(value):
    return _exec("DELETE FROM suppression WHERE value = ?", (str(value).strip().lower(),)).rowcount > 0


def list_suppression():
    return _rows("SELECT value, reason, created_at FROM suppression ORDER BY created_at DESC")


def is_suppressed(email):
    """Returns the matching suppression entry, or None."""
    e = str(email or "").strip().lower()
    if "@" not in e:
        return None
    r = _rows(
        "SELECT value, reason FROM suppression WHERE value = ? OR value = ? LIMIT 1",
        (e, "@" + e.split("@", 1)[1]),
    )
    return r[0] if r else None


# ============================================================
# UNSUBSCRIBE TOKENS (one-click unsubscribe links)
# ============================================================

def get_or_create_token(email):
    """Stable unsubscribe token for an address (same link every time)."""
    import secrets

    e = str(email or "").strip().lower()
    if "@" not in e:
        return None
    r = _rows("SELECT token FROM unsubscribe_tokens WHERE email = ?", (e,))
    if r:
        return r[0]["token"]
    token = secrets.token_urlsafe(16)
    _exec(
        "INSERT OR IGNORE INTO unsubscribe_tokens (email, token, created_at) VALUES (?,?,?)",
        (e, token, now_iso()),
    )
    r = _rows("SELECT token FROM unsubscribe_tokens WHERE email = ?", (e,))
    return r[0]["token"] if r else token


def token_email(token):
    """The address a one-click unsubscribe token belongs to, or None."""
    t = str(token or "").strip()
    if not t:
        return None
    r = _rows("SELECT email FROM unsubscribe_tokens WHERE token = ?", (t,))
    return r[0]["email"] if r else None


# ============================================================
# CAMPAIGN PAUSE (safety stop per campaign)
# ============================================================

def pause_campaign(cid, reason="", by_failures=False):
    _exec(
        "UPDATE campaigns SET paused = 1, status='PAUSED', pause_reason = ?, paused_at = ?, paused_by_failures = ? WHERE id = ?",
        (str(reason or "")[:300], now_iso(), 1 if by_failures else 0, str(cid)),
    )
    return get_campaign(cid)


def resume_campaign(cid):
    _exec(
        "UPDATE campaigns SET paused = 0, status=CASE WHEN EXISTS (SELECT 1 FROM campaign_execution_jobs e WHERE e.campaign_id=campaigns.id AND e.status IN ('PENDING','PROCESSING')) THEN 'QUEUED' WHEN EXISTS (SELECT 1 FROM campaign_queue_jobs q WHERE q.campaign_id=campaigns.id AND q.status IN ('PENDING','RETRYING','PROCESSING')) THEN 'QUEUED' ELSE status END, pause_reason = NULL, paused_at = NULL, paused_by_failures = 0 WHERE id = ?",
        (str(cid),),
    )
    return get_campaign(cid)


def campaign_pause_reason(cid):
    """Why this campaign is paused, or None when it is not paused."""
    c = get_campaign(cid)
    if not c or not c.get("paused"):
        return None
    return c.get("pause_reason") or "Campaign is paused."


def count_permanent_bounces(cid, since_iso):
    """Permanent recipient rejections in this campaign since a timestamp."""
    r = _rows(
        "SELECT COUNT(*) AS n FROM sender_events WHERE kind = 'bounce' AND status = 'permanent' "
        "AND created_at >= ? AND detail LIKE ?",
        (since_iso, f"%campaign {cid}:%"),
    )
    return int(r[0]["n"])


# ============================================================
# APP SETTINGS (raw key/value; see config/app_settings.py)
# ============================================================

def read_settings():
    out = {}
    for r in _rows("SELECT key, value FROM app_settings"):
        try:
            out[r["key"]] = json.loads(r["value"])
        except (TypeError, ValueError):
            pass
    return out


def write_settings(values):
    now = now_iso()
    init_outreach()
    with con() as c:
        for k, v in values.items():
            c.execute(
                "INSERT INTO app_settings (key, value, updated_at) VALUES (?,?,?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                (k, json.dumps(v), now),
            )
        c.commit()


# ============================================================
# SENDER ACCOUNTS (raw rows; see mailer/accounts.py)
# ============================================================

def account_rows():
    return _rows("SELECT * FROM sender_accounts ORDER BY id")


def account_row(account_id):
    r = _rows("SELECT * FROM sender_accounts WHERE id = ?", (int(account_id),))
    return r[0] if r else None


def insert_account(data):
    now = now_iso()
    data = dict(data, created_at=now, updated_at=now)
    cur = _exec(
        f"INSERT INTO sender_accounts ({','.join(data)}) VALUES ({','.join('?' for _ in data)})",
        tuple(data.values()),
    )
    return cur.lastrowid


def update_account_row(account_id, fields):
    fields = dict(fields, updated_at=now_iso())
    _exec(
        f"UPDATE sender_accounts SET {','.join(f'{k} = ?' for k in fields)} WHERE id = ?",
        (*fields.values(), int(account_id)),
    )


def delete_account_row(account_id):
    _exec("DELETE FROM sender_accounts WHERE id = ?", (int(account_id),))


def clear_default_accounts():
    _exec("UPDATE sender_accounts SET is_default = 0")


def add_event(account_id, kind, status, detail=""):
    _exec(
        "INSERT INTO sender_events (account_id, kind, status, detail, created_at) VALUES (?,?,?,?,?)",
        (int(account_id), kind, status, str(detail or "")[:1000], now_iso()),
    )


def events(account_id, limit=50):
    return _rows(
        "SELECT kind, status, detail, created_at FROM sender_events WHERE account_id = ? "
        "ORDER BY id DESC LIMIT ?",
        (int(account_id), int(limit)),
    )


def _account_match(account_id, include_legacy):
    # Sends made before sending accounts existed have no account id; they
    # went through the .env account.
    if include_legacy:
        return "(sender_account_id = ? OR sender_account_id IS NULL)"
    return "sender_account_id = ?"


def sent_since(account_id, since_iso, include_legacy=False):
    """Real messages sent by this account since a timestamp (sends + test emails)."""
    r = _rows(
        "SELECT COUNT(*) AS n FROM email_log WHERE status = 'SENT' "
        f"AND {_account_match(account_id, include_legacy)} AND created_at >= ?",
        (int(account_id), since_iso),
    )
    t = _rows(
        "SELECT COUNT(*) AS n FROM sender_events WHERE account_id = ? AND kind = 'test_email' "
        "AND status = 'ok' AND created_at >= ?",
        (int(account_id), since_iso),
    )
    return int(r[0]["n"]) + int(t[0]["n"])


def last_send_at(account_id, include_legacy=False):
    r = _rows(
        "SELECT MAX(created_at) AS t FROM email_log WHERE status = 'SENT' "
        f"AND {_account_match(account_id, include_legacy)}",
        (int(account_id),),
    )
    return r[0]["t"] if r else None


# ============================================================
# LIMITS & DELIVERABILITY AGGREGATES
# ============================================================

def sent_total_since(since_iso):
    """Real messages accepted by any account since a timestamp."""
    r = _rows("SELECT COUNT(*) AS n FROM email_log WHERE status = 'SENT' AND created_at >= ?", (since_iso,))
    return int(r[0]["n"])


def campaign_sent_since(cid, since_iso):
    r = _rows(
        "SELECT COUNT(*) AS n FROM email_log WHERE status = 'SENT' AND campaign_id = ? AND created_at >= ?",
        (str(cid), since_iso),
    )
    return int(r[0]["n"])


def deliverability_stats(day_start_iso):
    """
    Counts behind the Deliverability view: attempts, accepted, failures,
    bounces, unsubscribes, suppressed, pauses. "Spam complaints" is only
    reported when a signal exists (SMTP cannot see them).
    """
    log = _rows(
        """
        SELECT
            SUM(CASE WHEN status = 'SENT' THEN 1 ELSE 0 END) AS sent,
            SUM(CASE WHEN status = 'DRY RUN' THEN 1 ELSE 0 END) AS dry_run,
            SUM(CASE WHEN status LIKE 'FAILED%' THEN 1 ELSE 0 END) AS failed,
            COUNT(*) AS total
        FROM email_log WHERE COALESCE(dry_run, 0) = 0
        """
    )[0]
    today = _rows(
        """
        SELECT
            SUM(CASE WHEN status = 'SENT' THEN 1 ELSE 0 END) AS sent,
            SUM(CASE WHEN status LIKE 'FAILED%' THEN 1 ELSE 0 END) AS failed
        FROM email_log WHERE COALESCE(dry_run, 0) = 0 AND created_at >= ?
        """,
        (day_start_iso,),
    )[0]
    bounces = _rows(
        "SELECT COUNT(*) AS n FROM sender_events WHERE kind = 'bounce' AND status = 'permanent'"
    )[0]
    bounces_today = _rows(
        "SELECT COUNT(*) AS n FROM sender_events WHERE kind = 'bounce' AND status = 'permanent' AND created_at >= ?",
        (day_start_iso,),
    )[0]
    unsub = _rows(
        "SELECT COUNT(*) AS n FROM suppression WHERE lower(reason) LIKE 'unsubscribed%'"
    )[0]
    suppressed = _rows("SELECT COUNT(*) AS n FROM suppression")[0]
    pauses = _rows(
        "SELECT COUNT(*) AS n FROM sender_accounts WHERE cooldown_until IS NOT NULL AND cooldown_until > ?",
        (now_iso(),),
    )[0]
    campaign_pauses = _rows("SELECT COUNT(*) AS n FROM campaigns WHERE paused = 1")[0]
    provider_errors = _rows(
        "SELECT COUNT(*) AS n FROM sender_events WHERE kind = 'send' AND status = 'error'"
    )[0]
    return {
        "sent": int(log["sent"] or 0),
        "dry_run": int(log["dry_run"] or 0),
        "failed": int(log["failed"] or 0),
        "attempted": int(log["total"] or 0),
        "sent_today": int(today["sent"] or 0),
        "failed_today": int(today["failed"] or 0),
        "permanent_bounces": int(bounces["n"] or 0),
        "permanent_bounces_today": int(bounces_today["n"] or 0),
        "unsubscribes": int(unsub["n"] or 0),
        "suppressed_addresses": int(suppressed["n"] or 0),
        "paused_accounts": int(pauses["n"] or 0),
        "paused_campaigns": int(campaign_pauses["n"] or 0),
        "provider_errors": int(provider_errors["n"] or 0),
    }
