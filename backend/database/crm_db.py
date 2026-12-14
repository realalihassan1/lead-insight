"""
CRM analytics data layer (Custom CRM Part-II).

Adds reporting tables on top of the existing send pipeline:
    spam_reports  opt-in record of spam complaints (SMTP cannot see them)
    crm_reports   saved report snapshots (the "Save Today's Report" action)

Nothing here writes to leads / email_log / email_drafts, so the send
workflow is untouched. Every query is additive and degrades to zeros on a
brand-new database.

Conventions
-----------
* Timestamps are UTC ISO strings from utils.helpers.now_iso(), e.g.
  "2026-10-16T18:47:12+00:00". The date part is therefore the first 10
  characters, and SQLite's substr(created_at, 1, 10) is a safe day key.
* A rate is a percentage out of 100 (0.0 - 100.0).
* "sent" always means a real, accepted send (status = 'SENT' and not a
  dry run). Dry runs are counted separately and never feed a rate.
"""

import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone

from database.db import con, init_db, init_email_log
from utils.helpers import now_iso

# Thresholds used to grade a campaign / period. The spam numbers mirror the
# Google / Yahoo bulk-sender guidance already used by /api/deliverability.
SPAM_RATE_WARNING = 0.10   # %
SPAM_RATE_CRITICAL = 0.30  # %
BOUNCE_RATE_WARNING = 2.0  # %
BOUNCE_RATE_CRITICAL = 5.0 # %

_ready = set()

# "… campaign CAMPAIGN-20261016-180000: recipient rejected …" — the detail
# text written by the send pipeline when an SMTP bounce comes back.
_BOUNCE_CAMPAIGN = re.compile(r"campaign\s+([A-Za-z0-9_.-]+):", re.I)


def init_crm():
    """Create the reporting tables if they are missing (idempotent)."""
    from database.db import DB

    if str(DB) in _ready:
        return
    init_db()
    init_email_log()
    with con() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS spam_reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT,
                campaign_id TEXT,
                lead_id INTEGER,
                source TEXT,
                note TEXT,
                created_at TEXT
            );
            CREATE INDEX IF NOT EXISTS ix_spam_created ON spam_reports(created_at);
            CREATE INDEX IF NOT EXISTS ix_spam_campaign ON spam_reports(campaign_id);

            CREATE TABLE IF NOT EXISTS crm_reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT,
                period_from TEXT,
                period_to TEXT,
                snapshot TEXT,
                created_at TEXT
            );
            """
        )
        c.commit()
    _ready.add(str(DB))


def _rows(sql, params=()):
    init_crm()
    with con() as c:
        c.row_factory = sqlite3.Row
        return [dict(r) for r in c.execute(sql, params).fetchall()]


def _one(sql, params=()):
    r = _rows(sql, params)
    return r[0] if r else None


def _exec(sql, params=()):
    init_crm()
    with con() as c:
        cur = c.execute(sql, params)
        c.commit()
        return cur


# ============================================================
# DATE HELPERS
# ============================================================

def today_iso():
    """Today's date (UTC), 'YYYY-MM-DD'. Timestamps are stored in UTC."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def yesterday_iso():
    return (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")


def days_ago_iso(n):
    return (datetime.now(timezone.utc) - timedelta(days=int(n))).strftime("%Y-%m-%d")


def normalize_date(value, field="date"):
    """Accept 'YYYY-MM-DD' (or a full ISO timestamp) and return 'YYYY-MM-DD'."""
    if value in (None, ""):
        return None
    s = str(value).strip()
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).strftime("%Y-%m-%d")
    except ValueError:
        raise ValueError(f"{field} must be a date like 2026-10-16, got {value!r}")


def resolve_range(from_date=None, to_date=None, default_days=None):
    """
    Normalise an optional From/To filter.

    Returns (start, end) as inclusive 'YYYY-MM-DD' strings, or None for
    "no bound" (all time / up to today).
    """
    start = normalize_date(from_date, "from")
    end = normalize_date(to_date, "to")
    if start and end and start > end:
        raise ValueError("The 'from' date must be on or before the 'to' date.")
    if end is None:
        end = today_iso()
    if start is None and default_days is not None:
        start = days_ago_iso(int(default_days))
    return start, end


def _day(col, start=None, end=None):
    """Build a (sql_fragment, params) day filter on an ISO timestamp column."""
    where, params = [], []
    if start:
        where.append(f"substr({col}, 1, 10) >= ?")
        params.append(start)
    if end:
        where.append(f"substr({col}, 1, 10) <= ?")
        params.append(end)
    return (" AND ".join(where), params)


def _pct(part, whole):
    """Percentage of part in whole, rounded to 2dp. 0 when whole is 0."""
    whole = int(whole or 0)
    if whole <= 0:
        return 0.0
    return round((int(part or 0) / whole) * 100, 2)


def _rate_tone(spam_rate, bounce_rate, sent):
    """Grade a period or campaign: healthy | warning | critical | inactive."""
    if not sent:
        return "inactive"
    if spam_rate >= SPAM_RATE_CRITICAL or bounce_rate >= BOUNCE_RATE_CRITICAL:
        return "critical"
    if spam_rate >= SPAM_RATE_WARNING or bounce_rate >= BOUNCE_RATE_WARNING:
        return "warning"
    return "healthy"


# ============================================================
# SPAM COMPLAINTS
# ============================================================

SPAM_SOURCES = ("manual", "feedback_loop", "import")


def record_spam_report(email, campaign_id="", lead_id=None, source="manual", note=""):
    """Record one spam complaint. Returns the inserted row."""
    email = str(email or "").strip().lower()
    if "@" not in email:
        raise ValueError("Enter the recipient address that marked the email as spam.")
    source = str(source or "manual").strip().lower()
    if source not in SPAM_SOURCES:
        raise ValueError(f"source must be one of {', '.join(SPAM_SOURCES)}")
    _exec(
        "INSERT INTO spam_reports (email, campaign_id, lead_id, source, note, created_at) VALUES (?,?,?,?,?,?)",
        (email, str(campaign_id or ""), int(lead_id) if lead_id not in (None, "") else None,
         source, str(note or "")[:500], now_iso()),
    )
    r = _rows("SELECT * FROM spam_reports WHERE email = ? ORDER BY id DESC LIMIT 1", (email,))
    return r[0] if r else None


def remove_spam_report(report_id):
    return _exec("DELETE FROM spam_reports WHERE id = ?", (int(report_id),)).rowcount > 0


def list_spam_reports(start=None, end=None, limit=500):
    where, params = _day("created_at", start, end)
    sql = "SELECT * FROM spam_reports" + (f" WHERE {where}" if where else "")
    return _rows(sql + " ORDER BY id DESC LIMIT ?", (*params, int(limit)))


# ============================================================
# CORE AGGREGATES
# ============================================================

def _log_totals(start=None, end=None, campaign_id=None, since=None):
    """
    Sent / dry-run / failed / attempted counts from the email log.

    `start`/`end` are inclusive YYYY-MM-DD day bounds; `since` is a full ISO
    timestamp used instead when a rolling window (e.g. "last 24 hours") is
    wanted. Mixing the two is not supported.
    """
    if since:
        where, params = "created_at >= ?", [since]
    else:
        where, params = _day("created_at", start, end)
    extra, extra_params = "", []
    if campaign_id:
        extra = " AND campaign_id = ?"
        extra_params = [str(campaign_id)]

    # Real sends only — dry runs are counted separately and never feed a rate.
    real = f"COALESCE(dry_run, 0) = 0" + (f" AND {where}" if where else "") + extra
    r = _one(
        f"""
        SELECT
            SUM(CASE WHEN status = 'SENT' THEN 1 ELSE 0 END)       AS sent,
            SUM(CASE WHEN status LIKE 'FAILED%' THEN 1 ELSE 0 END) AS failed,
            COUNT(*)                                               AS attempted,
            MIN(created_at)                                        AS first_at,
            MAX(created_at)                                        AS last_at
        FROM email_log WHERE {real}
        """,
        (*params, *extra_params),
    ) or {}

    dry = _one(
        "SELECT COUNT(*) AS n FROM email_log WHERE status = 'DRY RUN'"
        + (f" AND {where}" if where else "") + extra,
        (*params, *extra_params),
    ) or {}

    return {
        "sent": int(r.get("sent") or 0),
        "dry_run": int(dry.get("n") or 0),
        "failed": int(r.get("failed") or 0),
        "attempted": int(r.get("attempted") or 0),
        "first_at": r.get("first_at"),
        "last_at": r.get("last_at"),
    }


def _bounce_totals(start=None, end=None, since=None):
    """Permanent (hard) bounces recorded by the SMTP layer."""
    if since:
        where, params = "created_at >= ?", [since]
    else:
        where, params = _day("created_at", start, end)
    sql = "SELECT COUNT(*) AS n FROM sender_events WHERE kind = 'bounce' AND status = 'permanent'"
    if where:
        sql += f" AND {where}"
    return int((_one(sql, params) or {}).get("n") or 0)


def _bounce_by_campaign(start=None, end=None, since=None):
    """{campaign_id: permanent_bounce_count} parsed from the event detail."""
    if since:
        where, params = "created_at >= ?", [since]
    else:
        where, params = _day("created_at", start, end)
    sql = "SELECT detail FROM sender_events WHERE kind = 'bounce' AND status = 'permanent'"
    if where:
        sql += f" AND {where}"
    out = {}
    for r in _rows(sql, params):
        m = _BOUNCE_CAMPAIGN.search(str(r.get("detail") or ""))
        if m:
            cid = m.group(1)
            out[cid] = out.get(cid, 0) + 1
    return out


def _spam_totals(start=None, end=None, since=None):
    if since:
        where, params = "created_at >= ?", [since]
    else:
        where, params = _day("created_at", start, end)
    sql = "SELECT COUNT(*) AS n FROM spam_reports"
    if where:
        sql += f" WHERE {where}"
    return int((_one(sql, params) or {}).get("n") or 0)


def _spam_by_campaign(start=None, end=None, since=None):
    if since:
        where, params = "created_at >= ?", [since]
    else:
        where, params = _day("created_at", start, end)
    sql = "SELECT campaign_id, COUNT(*) AS n FROM spam_reports WHERE COALESCE(campaign_id,'') != ''"
    if where:
        sql += f" AND {where}"
    return {r["campaign_id"]: int(r["n"] or 0) for r in _rows(sql, params)}


def _unsubscribes(start=None, end=None):
    """Addresses that used the one-click unsubscribe link."""
    where, params = _day("created_at", start, end)
    sql = "SELECT COUNT(*) AS n FROM suppression WHERE lower(COALESCE(reason,'')) LIKE 'unsubscribed%'"
    if where:
        sql += f" AND {where}"
    return int((_one(sql, params) or {}).get("n") or 0)


# ============================================================
# MODULE 1 — GLOBAL OVERVIEW
# ============================================================

def overview(from_date=None, to_date=None, default_days=None):
    """
    The headline KPIs behind the CRM Overview dashboard:
    totals for the selected period plus the same numbers for today.
    """
    start, end = resolve_range(from_date, to_date, default_days)
    log = _log_totals(start, end)
    bounces = _bounce_totals(start, end)
    spam = _spam_totals(start, end)
    unsub = _unsubscribes(start, end)

    today = today_iso()
    t_log = _log_totals(today, today)
    t_bounce = _bounce_totals(today, today)
    t_spam = _spam_totals(today, today)

    sent = log["sent"]
    leads = int((_one("SELECT COUNT(*) AS n FROM leads") or {}).get("n") or 0)
    leads_emailed = int((_one("SELECT COUNT(*) AS n FROM leads WHERE COALESCE(email_sent,0)=1") or {}).get("n") or 0)
    campaigns_total = int((_one(
        "SELECT COUNT(DISTINCT campaign_id) AS n FROM email_log WHERE COALESCE(campaign_id,'') != ''"
    ) or {}).get("n") or 0)
    active = len(active_campaign_ids(hours=24))

    def pack(l, b, s):
        return {
            "sent": l["sent"],
            "dry_run": l["dry_run"],
            "failed": l["failed"],
            "attempted": l["attempted"],
            "bounces": b,
            "spam_reports": s,
            "bounce_rate": _pct(b, l["sent"]),
            "spam_rate": _pct(s, l["sent"]),
            "failure_rate": _pct(l["failed"], l["attempted"]),
            "deliverability": _pct(l["sent"] - b, l["sent"]),
        }

    period = pack(log, bounces, spam)
    today_pack = pack(t_log, t_bounce, t_spam)

    return {
        "period": {
            "from": start,
            "to": end,
            "label": _period_label(start, end),
            "days": _day_count(start, end),
        },
        "totals": {
            "campaigns_total": campaigns_total,
            "campaigns_active": active,
            "leads_total": leads,
            "leads_emailed": leads_emailed,
            "unsubscribes": unsub,
        },
        "rates": {
            "bounce_rate": period["bounce_rate"],
            "spam_rate": period["spam_rate"],
            "failure_rate": period["failure_rate"],
            "deliverability": period["deliverability"],
        },
        "period_metrics": period,
        "today": {
            **today_pack,
            "date": today,
            "campaigns": len(_campaign_ids_with_activity(today, today)),
        },
        "active_24h": active,
        "thresholds": {
            "spam_rate_warning": SPAM_RATE_WARNING,
            "spam_rate_critical": SPAM_RATE_CRITICAL,
            "bounce_rate_warning": BOUNCE_RATE_WARNING,
            "bounce_rate_critical": BOUNCE_RATE_CRITICAL,
            "note": ("Spam complaints are only counted when they are recorded on the "
                     "Deliverability page or imported — SMTP servers do not report them."),
        },
        "generated_at": now_iso(),
    }


def _period_label(start, end):
    if not start:
        return "All time"
    if start == end:
        return start
    return f"{start} → {end}"


def _day_count(start, end):
    if not start or not end:
        return None
    a = datetime.strptime(start, "%Y-%m-%d")
    b = datetime.strptime(end, "%Y-%m-%d")
    return (b - a).days + 1


# ============================================================
# MODULE 2 — PER-CAMPAIGN METRICS
# ============================================================

def campaign_metrics(from_date=None, to_date=None, default_days=None):
    """
    One row per campaign with its own deliverability breakdown:
    sent, failures, bounces, spam complaints and the derived rates.
    """
    start, end = resolve_range(from_date, to_date, default_days)
    where, params = _day("created_at", start, end)
    sql = """
        SELECT campaign_id,
               MIN(created_at) AS first_at,
               MAX(created_at) AS last_at,
               SUM(CASE WHEN status = 'SENT' THEN 1 ELSE 0 END)       AS sent,
               SUM(CASE WHEN status = 'DRY RUN' THEN 1 ELSE 0 END)    AS dry_run,
               SUM(CASE WHEN status LIKE 'FAILED%' THEN 1 ELSE 0 END) AS failed,
               COUNT(*)                                               AS attempted
        FROM email_log
        WHERE COALESCE(campaign_id, '') != ''
    """
    if where:
        sql += f" AND {where}"
    sql += " GROUP BY campaign_id ORDER BY MAX(created_at) DESC"

    bounces = _bounce_by_campaign(start, end)
    spam = _spam_by_campaign(start, end)
    meta = {c["id"]: c for c in _rows("SELECT * FROM campaigns")}

    out = []
    for r in _rows(sql, params):
        cid = r["campaign_id"]
        sent = int(r["sent"] or 0)
        b = int(bounces.get(cid, 0))
        s = int(spam.get(cid, 0))
        m = meta.get(cid, {})
        bounce_rate = _pct(b, sent)
        spam_rate = _pct(s, sent)
        out.append({
            "campaign_id": cid,
            "name": m.get("name") or cid,
            "kind": m.get("kind") or "bulk",
            "proposal_category": m.get("proposal_category") or "",
            "sent": sent,
            "dry_run": int(r["dry_run"] or 0),
            "failed": int(r["failed"] or 0),
            "attempted": int(r["attempted"] or 0),
            "bounces": b,
            "spam_reports": s,
            "unsubscribes": 0,
            "bounce_rate": bounce_rate,
            "spam_rate": spam_rate,
            "failure_rate": _pct(r["failed"], r["attempted"]),
            "deliverability": _pct(sent - b, sent),
            "spam_tone": _tone(spam_rate, SPAM_RATE_WARNING, SPAM_RATE_CRITICAL),
            "bounce_tone": _tone(bounce_rate, BOUNCE_RATE_WARNING, BOUNCE_RATE_CRITICAL),
            "status": _rate_tone(spam_rate, bounce_rate, sent),
            "first_sent_at": r["first_at"],
            "last_sent_at": r["last_at"],
            "paused": bool(m.get("paused")),
            "pause_reason": m.get("pause_reason") or "",
        })
    return out


def _tone(value, warning, critical):
    if value >= critical:
        return "bad"
    if value >= warning:
        return "warn"
    return "good"


# ============================================================
# MODULE 3 — ACTIVE CAMPAIGNS & CALENDAR ARCHIVE
# ============================================================

def active_campaign_ids(hours=24):
    """Campaign ids with any real send attempt in the last N hours."""
    since = (datetime.now(timezone.utc) - timedelta(hours=int(hours))).isoformat(timespec="seconds")
    rows = _rows(
        "SELECT DISTINCT campaign_id FROM email_log "
        "WHERE COALESCE(campaign_id,'') != '' AND created_at >= ?",
        (since,),
    )
    return [r["campaign_id"] for r in rows if r["campaign_id"]]


def active_campaigns(hours=24):
    """
    The "Recent Campaigns" panel: campaigns touched in the last N hours,
    newest activity first, with their live metrics.
    """
    since = (datetime.now(timezone.utc) - timedelta(hours=int(hours))).isoformat(timespec="seconds")
    ids = active_campaign_ids(hours)
    metrics = {m["campaign_id"]: m for m in campaign_metrics()}
    log = _log_totals(since=since)
    bounces = _bounce_totals(since=since)
    spam = _spam_totals(since=since)
    win_bounces = _bounce_by_campaign(since=since)
    win_spam = _spam_by_campaign(since=since)

    campaigns = []
    for cid in ids:
        m = metrics.get(cid)
        if m:
            # Recompute every number for just this window.
            w = _log_totals(since=since, campaign_id=cid)
            b = int(win_bounces.get(cid, 0))
            s = int(win_spam.get(cid, 0))
            m = dict(m, sent=w["sent"], failed=w["failed"], dry_run=w["dry_run"],
                     attempted=w["attempted"], bounces=b, spam_reports=s,
                     first_sent_at=w["first_at"], last_sent_at=w["last_at"])
            m["bounce_rate"] = _pct(b, w["sent"])
            m["spam_rate"] = _pct(s, w["sent"])
            m["deliverability"] = _pct(w["sent"] - b, w["sent"])
            m["status"] = _rate_tone(m["spam_rate"], m["bounce_rate"], w["sent"])
            campaigns.append(m)

    campaigns.sort(key=lambda c: str(c.get("last_sent_at") or ""), reverse=True)
    return {
        "since": since,
        "hours": int(hours),
        "campaigns": campaigns,
        "summary": {
            "campaigns": len(campaigns),
            "sent": log["sent"],
            "failed": log["failed"],
            "dry_run": log["dry_run"],
            "bounces": bounces,
            "spam_reports": spam,
            "bounce_rate": _pct(bounces, log["sent"]),
            "spam_rate": _pct(spam, log["sent"]),
        },
    }


def _campaign_ids_with_activity(start, end):
    where, params = _day("created_at", start, end)
    sql = "SELECT DISTINCT campaign_id FROM email_log WHERE COALESCE(campaign_id,'') != ''"
    if where:
        sql += f" AND {where}"
    return {r["campaign_id"] for r in _rows(sql, params)}


def calendar(year, month):
    """
    One aggregated row per calendar day of a month — the data behind the
    archive calendar. Days with no activity are omitted from `days`, so the
    UI can highlight only the dates worth clicking.
    """
    year, month = int(year), int(month)
    if not 1 <= month <= 12:
        raise ValueError("month must be between 1 and 12")
    prefix = f"{year:04d}-{month:02d}-"

    log = _rows(
        """
        SELECT substr(created_at, 1, 10) AS day,
               SUM(CASE WHEN status = 'SENT' THEN 1 ELSE 0 END)       AS sent,
               SUM(CASE WHEN status = 'DRY RUN' THEN 1 ELSE 0 END)    AS dry_run,
               SUM(CASE WHEN status LIKE 'FAILED%' THEN 1 ELSE 0 END) AS failed,
               COUNT(*)                                               AS attempted,
               COUNT(DISTINCT campaign_id)                            AS campaigns
        FROM email_log
        WHERE substr(created_at, 1, 10) LIKE ?
        GROUP BY day
        """,
        (prefix + "%",),
    )
    by_day = {r["day"]: r for r in log}

    bounces = {r["day"]: int(r["n"] or 0) for r in _rows(
        "SELECT substr(created_at,1,10) AS day, COUNT(*) AS n FROM sender_events "
        "WHERE kind='bounce' AND status='permanent' AND substr(created_at,1,10) LIKE ? GROUP BY day",
        (prefix + "%",),
    )}
    spam = {r["day"]: int(r["n"] or 0) for r in _rows(
        "SELECT substr(created_at,1,10) AS day, COUNT(*) AS n FROM spam_reports "
        "WHERE substr(created_at,1,10) LIKE ? GROUP BY day",
        (prefix + "%",),
    )}
    ids = {}
    for r in _rows(
        "SELECT substr(created_at,1,10) AS day, campaign_id FROM email_log "
        "WHERE COALESCE(campaign_id,'') != '' AND substr(created_at,1,10) LIKE ?",
        (prefix + "%",),
    ):
        ids.setdefault(r["day"], set()).add(r["campaign_id"])

    days = []
    for day, r in sorted(by_day.items()):
        sent = int(r["sent"] or 0)
        b = bounces.get(day, 0)
        s = spam.get(day, 0)
        days.append({
            "date": day,
            "sent": sent,
            "dry_run": int(r["dry_run"] or 0),
            "failed": int(r["failed"] or 0),
            "attempted": int(r["attempted"] or 0),
            "bounces": b,
            "spam_reports": s,
            "campaigns": int(r["campaigns"] or 0),
            "campaign_ids": sorted(ids.get(day, set())),
            "bounce_rate": _pct(b, sent),
            "spam_rate": _pct(s, sent),
            "status": _rate_tone(_pct(s, sent), _pct(b, sent), sent),
        })

    return {
        "year": year,
        "month": month,
        "month_label": datetime(year, month, 1).strftime("%B %Y"),
        "first_weekday": datetime(year, month, 1).weekday(),  # Monday = 0
        "days_in_month": _days_in_month(year, month),
        "days": days,
        "summary": {
            "active_days": len(days),
            "sent": sum(d["sent"] for d in days),
            "failed": sum(d["failed"] for d in days),
            "bounces": sum(d["bounces"] for d in days),
            "spam_reports": sum(d["spam_reports"] for d in days),
        },
    }


def _days_in_month(year, month):
    if month == 12:
        return 31
    return (datetime(year, month + 1, 1) - datetime(year, month, 1)).days


def day_detail(date):
    """Everything that happened on one calendar date."""
    day = normalize_date(date, "date") or today_iso()
    totals = {
        **_log_totals(day, day),
        "bounces": _bounce_totals(day, day),
        "spam_reports": _spam_totals(day, day),
        "unsubscribes": _unsubscribes(day, day),
    }
    totals["bounce_rate"] = _pct(totals["bounces"], totals["sent"])
    totals["spam_rate"] = _pct(totals["spam_reports"], totals["sent"])
    totals["deliverability"] = _pct(totals["sent"] - totals["bounces"], totals["sent"])

    by_id = {m["campaign_id"]: m for m in campaign_metrics(day, day)}
    ids = sorted(_campaign_ids_with_activity(day, day))
    campaigns = [by_id[c] for c in ids if c in by_id]

    log = _rows(
        "SELECT id, campaign_id, business_name, email, subject, status, error, dry_run, created_at "
        "FROM email_log WHERE substr(created_at,1,10) = ? ORDER BY id DESC LIMIT 500",
        (day,),
    )

    return {
        "date": day,
        "totals": totals,
        "campaigns": campaigns,
        "log": log,
    }


# ============================================================
# TREND SERIES (charts)
# ============================================================

def trend(from_date=None, to_date=None, default_days=30):
    """One row per day for line/bar charts. Empty days are filled with zeros."""
    start, end = resolve_range(from_date, to_date, default_days)
    start = start or days_ago_iso(int(default_days))

    log = {r["day"]: r for r in _rows(
        """
        SELECT substr(created_at,1,10) AS day,
               SUM(CASE WHEN status = 'SENT' THEN 1 ELSE 0 END)       AS sent,
               SUM(CASE WHEN status = 'DRY RUN' THEN 1 ELSE 0 END)    AS dry_run,
               SUM(CASE WHEN status LIKE 'FAILED%' THEN 1 ELSE 0 END) AS failed
        FROM email_log
        WHERE substr(created_at,1,10) >= ? AND substr(created_at,1,10) <= ?
        GROUP BY day
        """,
        (start, end),
    )}
    bounces = {r["day"]: int(r["n"] or 0) for r in _rows(
        "SELECT substr(created_at,1,10) AS day, COUNT(*) AS n FROM sender_events "
        "WHERE kind='bounce' AND status='permanent' AND substr(created_at,1,10) >= ? "
        "AND substr(created_at,1,10) <= ? GROUP BY day",
        (start, end),
    )}
    spam = {r["day"]: int(r["n"] or 0) for r in _rows(
        "SELECT substr(created_at,1,10) AS day, COUNT(*) AS n FROM spam_reports "
        "WHERE substr(created_at,1,10) >= ? AND substr(created_at,1,10) <= ? GROUP BY day",
        (start, end),
    )}

    a = datetime.strptime(start, "%Y-%m-%d")
    b = datetime.strptime(end, "%Y-%m-%d")
    days = []
    cur = a
    while cur <= b:
        key = cur.strftime("%Y-%m-%d")
        r = log.get(key) or {}
        sent = int(r.get("sent") or 0)
        bb = bounces.get(key, 0)
        ss = spam.get(key, 0)
        days.append({
            "date": key,
            "label": cur.strftime("%b %d"),
            "sent": sent,
            "dry_run": int(r.get("dry_run") or 0),
            "failed": int(r.get("failed") or 0),
            "bounces": bb,
            "spam_reports": ss,
            "bounce_rate": _pct(bb, sent),
            "spam_rate": _pct(ss, sent),
        })
        cur += timedelta(days=1)

    return {
        "from": start,
        "to": end,
        "days": days,
        "totals": {
            "sent": sum(d["sent"] for d in days),
            "failed": sum(d["failed"] for d in days),
            "bounces": sum(d["bounces"] for d in days),
            "spam_reports": sum(d["spam_reports"] for d in days),
        },
    }


# ============================================================
# MODULE 4 — SAVED REPORTS
# ============================================================

def save_report(name="", from_date=None, to_date=None, default_days=None):
    """
    Snapshot the overview + per-campaign metrics for a period. This is the
    "Save Today's Report" action; the snapshot is stored as JSON so a saved
    report still reads correctly after more emails are sent.
    """
    start, end = resolve_range(from_date, to_date, default_days)
    ov = overview(start, end)
    campaigns = campaign_metrics(start, end)
    snapshot = {"overview": ov, "campaigns": campaigns}
    label = name or ov["period"]["label"]
    _exec(
        "INSERT INTO crm_reports (name, period_from, period_to, snapshot, created_at) VALUES (?,?,?,?,?)",
        (str(label)[:160], start, end, json.dumps(snapshot, ensure_ascii=False), now_iso()),
    )
    r = _rows("SELECT * FROM crm_reports ORDER BY id DESC LIMIT 1")
    return _decode_report(r[0])


def _decode_report(r):
    if not r:
        return None
    try:
        r["snapshot"] = json.loads(r.get("snapshot") or "{}")
    except (TypeError, ValueError):
        r["snapshot"] = {}
    return r


def list_reports(limit=100):
    return [_decode_report(r) for r in _rows(
        "SELECT * FROM crm_reports ORDER BY id DESC LIMIT ?", (int(limit),)
    )]


def get_report(report_id):
    r = _rows("SELECT * FROM crm_reports WHERE id = ?", (int(report_id),))
    return _decode_report(r[0]) if r else None


def delete_report(report_id):
    return _exec("DELETE FROM crm_reports WHERE id = ?", (int(report_id),)).rowcount > 0


# ============================================================
# CSV EXPORT
# ============================================================

def report_csv(from_date=None, to_date=None, default_days=None, kind="campaigns"):
    """
    Build a CSV string for a period. kind='campaigns' writes the
    per-campaign breakdown, kind='daily' writes the day-by-day series.
    """
    import csv
    import io

    start, end = resolve_range(from_date, to_date, default_days)

    buf = io.StringIO()
    w = csv.writer(buf)

    if kind == "daily":
        w.writerow(["date", "sent", "dry_run", "failed", "bounces", "spam_reports",
                    "bounce_rate_%", "spam_rate_%"])
        for d in trend(start, end)["days"]:
            w.writerow([d["date"], d["sent"], d["dry_run"], d["failed"], d["bounces"],
                        d["spam_reports"], d["bounce_rate"], d["spam_rate"]])
    else:
        w.writerow(["campaign_id", "name", "kind", "status", "sent", "dry_run", "failed",
                    "bounces", "spam_reports", "deliverability_%", "bounce_rate_%",
                    "spam_rate_%", "first_sent_at", "last_sent_at"])
        for c in campaign_metrics(start, end):
            w.writerow([c["campaign_id"], c["name"], c["kind"], c["status"], c["sent"],
                        c["dry_run"], c["failed"], c["bounces"], c["spam_reports"],
                        c["deliverability"], c["bounce_rate"], c["spam_rate"],
                        c["first_sent_at"], c["last_sent_at"]])

    return buf.getvalue()
