import sqlite3
import json
from pathlib import Path

from utils.helpers import now_iso
from config.settings import settings


# Database location
# (originally Path("data/leads.db") relative to the CWD; now resolved
#  absolutely from DATABASE_PATH, defaulting to backend/data/leads.db)
DB = Path(settings.database_path)


# All lead fields stored in the database
FIELDS = (
    "business_name website industry description contact_name job_title "
    "email phone address city county state country zip_code linkedin_url "
    "source lead_score lead_status email_status email_sent sender_name "
    "campaign_id created_at updated_at sent_at ai_analysis services"
).split()

# Columns added after the original schema. Existing databases get them via
# ALTER TABLE in init_db() (no data is changed).
#   recipient_type          owner | technical | general | sales
#   recipient_type_source   user | rule | ai | default
#   recipient_type_evidence why that type was chosen
#   prospect_fit            customer | partner | competitor | uncertain
#   proposal_id / proposal_category / proposal_lines   matched proposal
EXTRA_FIELDS = (
    "recipient_type recipient_type_source recipient_type_evidence "
    "prospect_fit fit_reason proposal_id proposal_category proposal_lines "
    "search_batch "
    # Recent-qualified list + manual discard (see lead_discards below).
    "qualified_at discard_reason discarded_at previous_status "
    # Multi-source discovery: provenance and location of the physical place.
    "street latitude longitude sources provider_ids field_sources "
    "first_discovered_at last_discovered_at discovery_count "
    "business_lead_type website_status email_confidence email_confidence_reason "
    "research_summary verified_facts inferred_opportunities unknowns research_updated_at "
    "source_metadata_by_source"
).split()

FIELDS = FIELDS + EXTRA_FIELDS

_migrated = set()


def con():
    """Create and return a SQLite database connection."""
    DB.parent.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(DB)


def init_db():
    """Create the leads table if it doesn't already exist."""
    with con() as c:
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS leads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_name TEXT,
                website TEXT,
                industry TEXT,
                description TEXT,
                contact_name TEXT,
                job_title TEXT,
                email TEXT,
                phone TEXT,
                address TEXT,
                city TEXT,
                county TEXT,
                state TEXT,
                country TEXT,
                zip_code TEXT,
                linkedin_url TEXT,
                source TEXT,
                lead_score INTEGER DEFAULT 0,
                lead_status TEXT DEFAULT 'NEW',
                email_status TEXT DEFAULT 'UNKNOWN',
                email_sent INTEGER DEFAULT 0,
                sender_name TEXT,
                campaign_id TEXT,
                created_at TEXT,
                updated_at TEXT,
                sent_at TEXT,
                ai_analysis TEXT,
                services TEXT
            )
            """
        )

        if str(DB) not in _migrated:
            existing = {r[1] for r in c.execute("PRAGMA table_info(leads)")}
            for col in EXTRA_FIELDS:
                if col not in existing:
                    c.execute(f"ALTER TABLE leads ADD COLUMN {col} TEXT")
            _migrated.add(str(DB))

        # Append-only audit of manual discards. A lead is never deleted; its
        # lead_status becomes DISCARDED and this table keeps why, when and
        # what it was before, so it can be reviewed and restored.
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS lead_discards (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lead_id INTEGER,
                business_name TEXT,
                email TEXT,
                reason TEXT,
                note TEXT,
                previous_status TEXT,
                created_at TEXT,
                restored_at TEXT
            )
            """
        )
        c.execute("CREATE INDEX IF NOT EXISTS ix_discards_lead ON lead_discards(lead_id)")

        # Provider record ids (foursquare:..., osm:node/..., overture:...) of
        # every discovered business, so a business found again is matched to
        # its existing row instead of being stored twice.
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS lead_provider_ids (
                provider_id TEXT PRIMARY KEY,
                lead_id INTEGER NOT NULL
            )
            """
        )
        c.execute("CREATE INDEX IF NOT EXISTS ix_provider_ids_lead ON lead_provider_ids(lead_id)")
        c.execute("CREATE INDEX IF NOT EXISTS ix_leads_search_batch ON leads(search_batch)")

        c.commit()


def upsert_leads(leads):
    """
    Insert leads into the database.

    Existing unsent leads with the same email are removed before
    inserting the new version.
    """

    init_db()

    with con() as c:

        for lead in leads:

            # Make sure lead is a dictionary
            if not isinstance(lead, dict):
                continue

            # FIX (migration): leads loaded from the database carry their
            # row id. Once website enrichment finds a new email, the
            # email-based duplicate check below no longer matches the old
            # row, which created a duplicate. Replace the row by id instead
            # (only if unsent) and keep the same id.
            lead_id = lead.get("id")
            replaced_id = None

            # A manual discard is a decision about the business, not about one
            # search. If the same address is found again, keep the discard and
            # refresh the stored details in place (same row id, so the audit
            # trail in lead_discards still points at it).
            if not lead_id:
                email_key = str(lead.get("email") or "").strip().lower()
                if email_key:
                    kept = c.execute(
                        """
                        SELECT id, discard_reason, discarded_at, previous_status
                        FROM leads
                        WHERE lower(trim(email)) = ?
                        AND UPPER(COALESCE(lead_status, '')) = 'DISCARDED'
                        ORDER BY id DESC LIMIT 1
                        """,
                        (email_key,),
                    ).fetchone()
                    if kept:
                        lead_id = kept[0]
                        lead["lead_status"] = "DISCARDED"
                        lead["discard_reason"] = kept[1] or ""
                        lead["discarded_at"] = kept[2] or ""
                        lead["previous_status"] = kept[3] or ""

            if lead_id:
                cur = c.execute(
                    "DELETE FROM leads WHERE id = ? AND COALESCE(email_sent, 0) = 0",
                    (lead_id,),
                )
                if cur.rowcount:
                    replaced_id = lead_id

            # Keep only fields defined in FIELDS
            lead = {
                key: lead.get(key, "")
                for key in FIELDS
            }

            # Timestamps
            current_time = now_iso()

            lead["updated_at"] = current_time

            if not lead["created_at"]:
                lead["created_at"] = current_time

            # Convert dictionaries/lists (AI analysis, proposal lines)
            # into JSON strings
            for key, value in lead.items():
                if isinstance(value, (dict, list)):
                    lead[key] = json.dumps(value, ensure_ascii=False)

            # Normalize email
            email = (
                lead.get("email") or ""
            ).strip().lower()

            # Normalize business name
            name = (
                lead.get("business_name") or ""
            ).strip().lower()

            # Normalize website
            website = (
                lead.get("website") or ""
            ).strip().lower().rstrip("/")

            # ---------------------------------------------------------
            # Duplicate protection
            # ---------------------------------------------------------

            # If email exists, remove an older UNSENT record
            # with the same email.
            # Rows created by multi-source discovery carry provider ids and
            # represent one physical place each; branches of a chain often
            # share an email/website, so they are never removed by this
            # email / website based cleanup (they are matched by id instead).
            if email:
                c.execute(
                    """
                    DELETE FROM leads
                    WHERE lower(trim(email)) = ?
                    AND email_sent = 0
                    AND COALESCE(provider_ids, '') IN ('', '[]')
                    """,
                    (email,)
                )

            # Otherwise use business name + website
            elif name:
                c.execute(
                    """
                    DELETE FROM leads
                    WHERE lower(trim(business_name)) = ?
                    AND lower(trim(website)) = ?
                    AND email_sent = 0
                    AND COALESCE(provider_ids, '') IN ('', '[]')
                    """,
                    (name, website)
                )

            # ---------------------------------------------------------
            # Insert lead
            # ---------------------------------------------------------

            fields = list(FIELDS)

            values = [
                lead[field]
                for field in FIELDS
            ]

            if replaced_id:
                fields = ["id"] + fields
                values = [replaced_id] + values

            columns = ",".join(fields)
            placeholders = ",".join("?" for _ in fields)

            c.execute(
                f"""
                INSERT INTO leads ({columns})
                VALUES ({placeholders})
                """,
                values
            )

        c.commit()


# -------------------------------------------------------------
# Backward compatibility
# -------------------------------------------------------------
#
# If any other file in the project still uses:
#
#     upsert(leads)
#
# it will continue to work.
#
# Your app.py can use:
#
#     upsert_leads(leads)
#
# -------------------------------------------------------------

def upsert(leads):
    """Backward-compatible alias for upsert_leads()."""
    return upsert_leads(leads)


def rows(query, params=None):
    """Execute a SELECT query and return rows as dictionaries."""

    with con() as c:

        c.row_factory = sqlite3.Row

        result = c.execute(query, params or ()).fetchall()

        return [
            dict(row)
            for row in result
        ]


def get_all():
    """Return all leads ordered by score."""

    init_db()

    return rows(
        """
        SELECT *
        FROM leads
        ORDER BY lead_score DESC, id DESC
        """
    )


def clear_website_only_leads():
    """Permanently remove saved leads with a valid website and no email."""
    from leads.discovery import usable_website

    init_db()
    with con() as c:
        c.execute("BEGIN IMMEDIATE")
        rows = c.execute("SELECT id, website, email FROM leads").fetchall()
        ids = [
            int(row[0]) for row in rows
            if usable_website(row[1]) and not str(row[2] or "").strip()
        ]
        if not ids:
            return 0
        placeholders = ",".join("?" for _ in ids)
        deleted = c.execute(
            f"DELETE FROM leads WHERE id IN ({placeholders}) AND trim(COALESCE(email, '')) = ''",
            ids,
        )
        return int(deleted.rowcount)

def get_sendable(limit=100):
    """
    Return leads that are eligible for email sending.

    Requirements (original strict rules, restored from the commented-out
    production version; the "TEMPORARY TEST MODE" version that ignored
    lead_status has been retired):
    - Must have a non-empty email
    - Email must be VALID or VERIFIED
    - Lead must be QUALIFIED or READY
    - Email must not have already been sent

    The default list cap is 100, matching the maximum send run size.
    Pass limit=None to list every eligible lead (used so the UI can let
    the user pick which ones to send).
    """

    init_db()

    return rows(
        """
        SELECT *
        FROM leads
        WHERE TRIM(COALESCE(email, '')) != ''
        AND UPPER(COALESCE(email_status, 'UNKNOWN')) IN ('VALID', 'VERIFIED')
        AND UPPER(COALESCE(lead_status, 'NEW')) IN ('QUALIFIED', 'READY')
        AND COALESCE(email_sent, 0) = 0
        ORDER BY COALESCE(lead_score, 0) DESC
        """
        + (f"LIMIT {int(limit)}" if limit is not None else "")
    )


def get_by_status(statuses):
    """Return leads whose lead_status is in `statuses`, ordered like get_all()."""

    init_db()

    statuses = [str(x).upper() for x in statuses]

    if not statuses:
        return []

    with con() as c:
        c.row_factory = sqlite3.Row
        q = ",".join("?" for _ in statuses)
        result = c.execute(
            f"""
            SELECT *
            FROM leads
            WHERE UPPER(COALESCE(lead_status, 'NEW')) IN ({q})
            ORDER BY lead_score DESC, id DESC
            """,
            statuses,
        ).fetchall()
        return [dict(r) for r in result]


def get_by_ids(ids):
    """Return leads with the given ids, ordered like get_all()."""

    init_db()

    ids = [int(x) for x in ids]

    if not ids:
        return []

    with con() as c:
        c.row_factory = sqlite3.Row
        q = ",".join("?" for _ in ids)
        result = c.execute(
            f"SELECT * FROM leads WHERE id IN ({q}) ORDER BY lead_score DESC, id DESC",
            ids,
        ).fetchall()
        return [dict(r) for r in result]


def get_by_search_batch(batch):
    """Return leads stamped with the given search batch, ordered like get_all()."""
    init_db()
    if batch is None or str(batch) == "":
        return []
    return rows(
        "SELECT * FROM leads WHERE search_batch = ? ORDER BY lead_score DESC, id DESC",
        (str(batch),),
    )


# -------------------------------------------------------------
# Search runs: one row per FIND BUSINESSES action.
#
# Each run gets an auto-increment id, which is written to
# leads.search_batch for every lead it produced. QUALIFY only touches the
# most recent run's leads, so a new search starts a clean pipeline stage
# instead of re-processing everything already in the database.
# -------------------------------------------------------------


def init_search_runs():
    with con() as c:
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS search_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                keyword TEXT,
                country TEXT,
                state TEXT,
                county TEXT,
                city TEXT,
                zip_code TEXT,
                limit_n INTEGER,
                raw_count INTEGER DEFAULT 0,
                unique_count INTEGER DEFAULT 0,
                created_at TEXT
            )
            """
        )
        c.commit()


def start_search_run(keyword, country, state, county, city, zip_code, limit):
    """Insert a search-run row and return its id."""
    init_search_runs()
    with con() as c:
        cur = c.execute(
            """
            INSERT INTO search_runs
            (keyword, country, state, county, city, zip_code, limit_n, raw_count, unique_count, created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?)
            """,
            (str(keyword or ""), str(country or ""), str(state or ""), str(county or ""),
             str(city or ""), str(zip_code or ""), int(limit or 0), 0, 0, now_iso()),
        )
        c.commit()
        return int(cur.lastrowid)


def finish_search_run(run_id, raw_count, unique_count):
    """Record the counts a search produced."""
    init_search_runs()
    with con() as c:
        c.execute(
            "UPDATE search_runs SET raw_count = ?, unique_count = ? WHERE id = ?",
            (int(raw_count), int(unique_count), int(run_id)),
        )
        c.commit()


def latest_search_run():
    """The most recent search run as a dict, or None."""
    init_search_runs()
    found = rows("SELECT * FROM search_runs ORDER BY id DESC LIMIT 1")
    return found[0] if found else None


# -------------------------------------------------------------
# Email sending log (new, additive table — the original leads
# table and its columns are untouched)
# -------------------------------------------------------------

def init_email_log():
    with con() as c:
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS email_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                campaign_id TEXT,
                lead_id INTEGER,
                business_name TEXT,
                email TEXT,
                subject TEXT,
                body TEXT,
                status TEXT,
                error TEXT,
                dry_run INTEGER,
                created_at TEXT
            )
            """
        )
        # Added with the review workflow / sending accounts.
        existing = {r[1] for r in c.execute("PRAGMA table_info(email_log)")}
        for col, typ in (("draft_id", "INTEGER"), ("sender_account_id", "INTEGER"),
                         ("sender_email", "TEXT"), ("message_id", "TEXT")):
            if col not in existing:
                c.execute(f"ALTER TABLE email_log ADD COLUMN {col} {typ}")
        c.commit()


def log_email(campaign_id, lead_id, business_name, email, subject, body,
              status, error, dry_run, draft_id=None, sender_account_id=None,
              sender_email=None, message_id=None):
    init_email_log()
    with con() as c:
        c.execute(
            """
            INSERT INTO email_log
            (campaign_id, lead_id, business_name, email, subject, body,
             status, error, dry_run, created_at,
             draft_id, sender_account_id, sender_email, message_id)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (campaign_id, lead_id, business_name, email, subject, body,
             status, error, 1 if dry_run else 0, now_iso(),
             draft_id, sender_account_id, sender_email, message_id),
        )
        c.commit()


def get_email_log(campaign=None, limit=500):
    init_email_log()
    with con() as c:
        c.row_factory = sqlite3.Row
        if campaign:
            r = c.execute(
                "SELECT * FROM email_log WHERE campaign_id = ? ORDER BY id DESC LIMIT ?",
                (campaign, int(limit)),
            ).fetchall()
        else:
            r = c.execute(
                "SELECT * FROM email_log ORDER BY id DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [dict(x) for x in r]


def get_campaigns():
    """
    Campaign summary.

    Combines the new email_log table with campaigns that only exist in the
    original leads table (campaign_id / sent_at set by earlier Streamlit
    runs), so pre-migration history is still visible.
    """
    init_db()
    init_email_log()

    out = {}

    for r in rows(
        """
        SELECT campaign_id,
               MIN(created_at) AS started_at,
               SUM(CASE WHEN status = 'SENT' THEN 1 ELSE 0 END) AS sent,
               SUM(CASE WHEN status = 'DRY RUN' THEN 1 ELSE 0 END) AS dry_run,
               SUM(CASE WHEN status LIKE 'FAILED%' THEN 1 ELSE 0 END) AS failed,
               COUNT(*) AS total
        FROM email_log
        GROUP BY campaign_id
        """
    ):
        r["source"] = "email_log"
        out[r["campaign_id"]] = r

    for r in rows(
        """
        SELECT campaign_id,
               MIN(sent_at) AS started_at,
               COUNT(*) AS sent
        FROM leads
        WHERE email_sent = 1 AND COALESCE(campaign_id, '') != ''
        GROUP BY campaign_id
        """
    ):
        if r["campaign_id"] not in out:
            out[r["campaign_id"]] = {
                "campaign_id": r["campaign_id"],
                "started_at": r["started_at"],
                "sent": r["sent"],
                "dry_run": 0,
                "failed": 0,
                "total": r["sent"],
                "source": "leads",
            }

    return sorted(
        out.values(),
        key=lambda x: str(x.get("started_at") or ""),
        reverse=True,
    )


def campaign_exists(cid):
    init_db()
    init_email_log()
    with con() as c:
        a = c.execute("SELECT 1 FROM email_log WHERE campaign_id = ? LIMIT 1", (cid,)).fetchone()
        b = c.execute("SELECT 1 FROM leads WHERE campaign_id = ? LIMIT 1", (cid,)).fetchone()
        return bool(a or b)


def get_sent_leads():
    init_db()
    return rows(
        """
        SELECT *
        FROM leads
        WHERE email_sent = 1
        ORDER BY sent_at DESC, id DESC
        """
    )


def stats():
    """Return dashboard statistics."""

    init_db()

    result = rows(
        """
        SELECT
            COUNT(*) AS businesses_found,

            COUNT(
                DISTINCT lower(trim(business_name))
            ) AS unique_businesses,

            SUM(
                CASE
                    WHEN email != '' THEN 1
                    ELSE 0
                END
            ) AS emails_found,

            SUM(
                CASE
                    WHEN email_status IN ('VALID', 'VERIFIED')
                    THEN 1
                    ELSE 0
                END
            ) AS verified_emails,

            SUM(
                CASE
                    WHEN lead_status = 'QUALIFIED'
                    THEN 1
                    ELSE 0
                END
            ) AS quality_leads,

            SUM(
                CASE
                    WHEN lead_status IN ('QUALIFIED', 'READY')
                    AND email_status IN ('VALID', 'VERIFIED')
                    AND email != ''
                    AND email_sent = 0
                    THEN 1
                    ELSE 0
                END
            ) AS ready_to_send,

            SUM(
                CASE
                    WHEN email_sent = 1
                    THEN 1
                    ELSE 0
                END
            ) AS emails_sent

        FROM leads
        """
    )

    if not result:
        return {
            "businesses_found": 0,
            "unique_businesses": 0,
            "emails_found": 0,
            "verified_emails": 0,
            "quality_leads": 0,
            "ready_to_send": 0,
            "emails_sent": 0,
        }

    return {
        key: int(value or 0)
        for key, value in result[0].items()
    }

def site_key(url):
    """'https://www.Acme.com/about' -> 'acme.com' (used to find the same company again)."""
    u = str(url or "").strip().lower()
    u = u.split("://", 1)[-1].split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    return u[4:] if u.startswith("www.") else u


def find_lead_by_website(url):
    """The existing lead for this website's domain, or None (oldest row wins)."""
    key = site_key(url)
    if not key:
        return None
    init_db()
    with con() as c:
        c.row_factory = sqlite3.Row
        candidates = c.execute(
            "SELECT * FROM leads WHERE lower(website) LIKE ? ORDER BY id", (f"%{key}%",)
        ).fetchall()
    for r in candidates:
        if site_key(r["website"]) == key:
            return dict(r)
    return None


def find_lead_by_email(email):
    e = str(email or "").strip().lower()
    if not e:
        return None
    init_db()
    with con() as c:
        c.row_factory = sqlite3.Row
        r = c.execute("SELECT * FROM leads WHERE lower(trim(email)) = ? ORDER BY id LIMIT 1", (e,)).fetchone()
    return dict(r) if r else None


def insert_lead(fields):
    """Insert one lead and return its id (no duplicate check; callers look up first)."""
    init_db()
    now = now_iso()
    row = {k: fields.get(k, "") for k in FIELDS}
    row["created_at"] = row["created_at"] or now
    row["updated_at"] = now
    for k, v in list(row.items()):
        if isinstance(v, (dict, list)):
            row[k] = json.dumps(v, ensure_ascii=False)
    with con() as c:
        cur = c.execute(
            f"INSERT INTO leads ({','.join(row)}) VALUES ({','.join('?' for _ in row)})",
            tuple(row.values()),
        )
        c.commit()
        return cur.lastrowid


def get_website_analyzed(limit=100):
    """Leads analysed by Website-Based Smart Outreach, newest first."""
    init_db()
    with con() as c:
        c.row_factory = sqlite3.Row
        r = c.execute(
            "SELECT * FROM leads WHERE ai_analysis LIKE ? OR ai_analysis LIKE ? ORDER BY updated_at DESC, id DESC LIMIT ?",
            ('%"workflow": "website"%', '%"workflow": "business_research_intelligence"%', int(limit)),
        ).fetchall()
    return [dict(x) for x in r]


def update_lead_fields(lead_id, fields):
    """Update a few columns of one lead (no delete/re-insert)."""
    init_db()
    fields = {k: v for k, v in fields.items() if k in FIELDS}
    if not fields:
        return
    for k, v in list(fields.items()):
        if isinstance(v, (dict, list)):
            fields[k] = json.dumps(v, ensure_ascii=False)
    fields["updated_at"] = now_iso()
    with con() as c:
        c.execute(
            f"UPDATE leads SET {', '.join(f'{k} = ?' for k in fields)} WHERE id = ?",
            (*fields.values(), int(lead_id)),
        )
        c.commit()


# -------------------------------------------------------------
# RECENT QUALIFIED LEADS
#
# Qualified leads that have not actually been emailed yet, across every
# search (not just the latest batch). "Emailed" is decided from persisted
# history: leads.email_sent, or a SENT row in email_log for the same lead or
# address. Dry runs never count. Discarded leads are excluded.
# -------------------------------------------------------------

def get_recent_qualified(limit=50):
    """Qualified, not-yet-emailed leads, most recently qualified first."""
    init_db()
    init_email_log()
    return rows(
        """
        SELECT l.*
        FROM leads l
        WHERE UPPER(COALESCE(l.lead_status, '')) IN ('QUALIFIED', 'READY')
        AND COALESCE(NULLIF(l.email_sent, ''), 0) = 0
        AND NOT EXISTS (
            SELECT 1 FROM email_log e
            WHERE e.status = 'SENT'
            AND (
                e.lead_id = l.id
                OR (
                    TRIM(COALESCE(l.email, '')) != ''
                    AND lower(trim(e.email)) = lower(trim(l.email))
                )
            )
        )
        ORDER BY COALESCE(NULLIF(l.qualified_at, ''), l.updated_at, l.created_at) DESC,
                 l.id DESC
        LIMIT ?
        """,
        (int(limit),),
    )


# -------------------------------------------------------------
# MANUAL DISCARD / RESTORE
#
# Discarding never deletes a lead. It sets lead_status = DISCARDED (which
# every active list already filters out) and records an audit row.
# -------------------------------------------------------------

DISCARD_REASONS = (
    "Irrelevant business",
    "Poor-quality contact",
    "Incorrect information",
    "Unsuitable outreach",
    "Other",
)


def discard_lead(lead_id, reason="", note=""):
    """Mark a lead as discarded (kept, not deleted) and record why."""
    init_db()
    lead_id = int(lead_id)
    with con() as c:
        c.row_factory = sqlite3.Row
        lead = c.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
        if not lead:
            raise LookupError("Lead not found")
        if int(lead["email_sent"] or 0) == 1:
            raise ValueError("This lead was already emailed, so it is no longer in the active lists.")
        if str(lead["lead_status"] or "").upper() == "DISCARDED":
            return dict(lead)

        previous = lead["lead_status"] or ""
        now = now_iso()
        c.execute(
            "UPDATE leads SET lead_status = 'DISCARDED', discard_reason = ?, "
            "discarded_at = ?, previous_status = ?, updated_at = ? WHERE id = ?",
            (str(reason or "")[:200], now, previous, now, lead_id),
        )
        c.execute(
            "INSERT INTO lead_discards "
            "(lead_id, business_name, email, reason, note, previous_status, created_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (lead_id, lead["business_name"] or "", lead["email"] or "",
             str(reason or "")[:200], str(note or "")[:1000], previous, now),
        )
        c.commit()
        return dict(c.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone())


def restore_lead(lead_id):
    """Undo a discard, unless the address is suppressed."""
    init_db()
    lead_id = int(lead_id)
    with con() as c:
        c.row_factory = sqlite3.Row
        lead = c.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
        if not lead:
            raise LookupError("Lead not found")
        if str(lead["lead_status"] or "").upper() != "DISCARDED":
            raise ValueError("This lead is not discarded.")

        email = str(lead["email"] or "").strip().lower()
        # The suppression table belongs to the outreach schema; it may not
        # exist yet on a fresh database, so only check it when present.
        has_suppression = c.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'suppression'"
        ).fetchone()
        if email and has_suppression:
            domain = "@" + email.split("@", 1)[1] if "@" in email else email
            sup = c.execute(
                "SELECT value FROM suppression WHERE value = ? OR value = ? LIMIT 1",
                (email, domain),
            ).fetchone()
            if sup:
                raise ValueError(
                    f"This address is on the suppression list ({sup['value']}), so it cannot be restored."
                )

        previous = str(lead["previous_status"] or "").upper()
        if previous not in ("QUALIFIED", "READY", "REVIEW", "NEW", "REJECTED"):
            previous = "QUALIFIED"

        now = now_iso()
        c.execute(
            "UPDATE leads SET lead_status = ?, discard_reason = '', discarded_at = '', "
            "previous_status = '', updated_at = ? WHERE id = ?",
            (previous, now, lead_id),
        )
        c.execute(
            "UPDATE lead_discards SET restored_at = ? "
            "WHERE lead_id = ? AND restored_at IS NULL",
            (now, lead_id),
        )
        c.commit()
        return dict(c.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone())


def get_discarded(limit=200):
    """Discarded leads, most recently discarded first, with their reason."""
    init_db()
    return rows(
        """
        SELECT l.*, d.reason AS discard_reason_log, d.note AS discard_note,
               d.created_at AS discard_logged_at
        FROM leads l
        LEFT JOIN lead_discards d
          ON d.id = (
              SELECT id FROM lead_discards
              WHERE lead_id = l.id AND restored_at IS NULL
              ORDER BY id DESC LIMIT 1
          )
        WHERE UPPER(COALESCE(l.lead_status, '')) = 'DISCARDED'
        ORDER BY COALESCE(NULLIF(l.discarded_at, ''), l.updated_at) DESC, l.id DESC
        LIMIT ?
        """,
        (int(limit),),
    )


def get_discard_history(lead_id):
    """Every discard/restore event for one lead, newest first."""
    init_db()
    return rows(
        "SELECT * FROM lead_discards WHERE lead_id = ? ORDER BY id DESC",
        (int(lead_id),),
    )
