"""
Sending accounts: add / edit / test / switch SMTP accounts, with
per-account limits, cooldowns and an opt-in warm-up ramp.

* Passwords are encrypted in the database (utils/secret_box.py) and are
  never returned by the API.
* The SMTP account in .env appears as an account with source "env": its
  host, username and password are always read from .env, never copied
  into the database. Only its limits / label / status can be edited.
* Limits are per account and are never bypassed: when one account is
  paused or at its limit, emails assigned to it are NOT moved to another
  account automatically.
"""

import re
from datetime import datetime, timedelta, timezone

import requests

from config.settings import settings
from database import outreach_db as odb
from mailer.smtp_sender import SMTPMailer, classify_error, env_account, redact
from utils.helpers import now_iso
from utils.secret_box import SecretError, decrypt, encrypt

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
SECURITY = ("starttls", "ssl", "none")
ACCOUNT_AGES = ("new", "existing")

# Conservative defaults. "max_daily" is the provider's published ceiling
# (approximate); we never allow a limit above it.
PROVIDERS = {
    "gmail": {
        "label": "Gmail / Google Workspace",
        "host": "smtp.gmail.com", "port": 587, "security": "starttls",
        "max_daily": 2000,
        "notes": [
            "Turn on 2-Step Verification, then create an App Password "
            "(Google Account > Security > App passwords) and use it as the password.",
            "Personal Gmail allows roughly 500 messages a day, Google Workspace roughly 2,000. "
            "Cold outreach close to those limits often gets accounts restricted, so keep limits low.",
            "Use the full Gmail address as the username.",
        ],
    },
    "microsoft": {
        "label": "Microsoft 365 / Outlook",
        "host": "smtp.office365.com", "port": 587, "security": "starttls",
        "max_daily": 10000,
        "notes": [
            "Your Microsoft 365 admin must allow 'Authenticated SMTP' for this mailbox.",
            "Microsoft is phasing out password (basic) authentication for SMTP. If login keeps "
            "failing, this account may need OAuth, which this app does not support yet.",
        ],
    },
    "zoho": {
        "label": "Zoho Mail",
        "host": "smtp.zoho.com", "port": 587, "security": "starttls",
        "max_daily": 500,
        "notes": ["Use an application-specific password if two-factor authentication is on."],
    },
    "custom": {
        "label": "Other SMTP server",
        "host": "", "port": 587, "security": "starttls",
        "max_daily": 2000,
        "notes": ["Ask your email host for the SMTP server name, port and encryption type."],
    },
}

DEFAULTS = {
    "new": {"daily_limit": 20, "min_delay_seconds": 10, "warmup_enabled": 1,
            "warmup_start_limit": 5, "warmup_daily_increase": 2},
    "existing": {"daily_limit": 50, "min_delay_seconds": 10, "warmup_enabled": 0,
                 "warmup_start_limit": 10, "warmup_daily_increase": 5},
}

FREE_MAIL_DOMAINS = {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com",
                     "yahoo.com", "icloud.com", "aol.com", "zoho.com"}


class AccountError(ValueError):
    pass


def _utcnow():
    return datetime.now(timezone.utc)


def _day_start_iso():
    n = _utcnow()
    return n.replace(hour=0, minute=0, second=0, microsecond=0).isoformat(timespec="seconds")


def next_daily_reset_at(now=None):
    """Return the next UTC midnight, which starts a fresh daily send window."""
    current = now or _utcnow()
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc)
    return (current.replace(hour=0, minute=0, second=0, microsecond=0)
            + timedelta(days=1)).isoformat(timespec="seconds")


def _env_configured():
    return bool(settings.smtp_host and settings.smtp_username and settings.smtp_password)


def ensure_env_account():
    """Create the 'From .env' account row once, if .env has SMTP settings."""
    if not _env_configured():
        return
    rows = odb.account_rows()
    existing_env = next((r for r in rows if r.get("source") == "env"), None)
    if existing_env:
        if not existing_env.get("from_name"):
            odb.update_account_row(existing_env["id"], {"from_name": settings.sender_name})
        return
    has_default = any(r.get("is_default") for r in rows)
    d = DEFAULTS["existing"]
    odb.insert_account({
        "label": "From .env (SMTP_USERNAME)",
        "source": "env",
        "provider": "gmail" if "gmail" in settings.smtp_host else "custom",
        "from_name": settings.sender_name,
        "sender_title": settings.sender_title,
        "account_age": "existing",
        "is_active": 1,
        "is_default": 0 if has_default else 1,
        "daily_limit": d["daily_limit"],
        "min_delay_seconds": d["min_delay_seconds"],
        "warmup_enabled": 0,
        "warmup_start_limit": d["warmup_start_limit"],
        "warmup_daily_increase": d["warmup_daily_increase"],
    })


def _connection(row):
    """Host/port/credentials for a row (env rows read .env live)."""
    if row.get("source") == "env":
        a = env_account()
        return {**a, "from_name": row.get("from_name") or settings.sender_name,
                "sender_title": row.get("sender_title") or settings.sender_title}
    return {
        "host": row.get("smtp_host") or "",
        "port": int(row.get("smtp_port") or 587),
        "security": row.get("security") or "starttls",
        "username": row.get("username") or "",
        "password": None,  # decrypted only in resolve()
        "from_email": row.get("from_email") or "",
        "from_name": row.get("from_name") or "",
        "sender_title": row.get("sender_title") or "",
    }


# ------------------------------------------------------------
# Limits / health
# ------------------------------------------------------------

def effective_daily_limit(row):
    base = int(row.get("daily_limit") or 0)
    if not row.get("warmup_enabled"):
        return base
    start = row.get("warmup_start_date") or (row.get("created_at") or now_iso())[:10]
    try:
        days = (_utcnow().date() - datetime.fromisoformat(start[:10]).date()).days
    except ValueError:
        days = 0
    ramp = int(row.get("warmup_start_limit") or 1) + max(0, days) * int(row.get("warmup_daily_increase") or 0)
    return max(1, min(base, ramp))


def sent_today(row):
    return odb.sent_since(row["id"], _day_start_iso(), include_legacy=row.get("source") == "env")


def blocked_reason(row):
    """Why this account cannot send right now, or None."""
    if not row:
        return "Sending account not found."
    if not row.get("is_active"):
        return "This sending account is turned off."
    if row.get("source") == "env" and not _env_configured():
        return "SMTP settings in .env are incomplete."
    if row.get("source") != "env" and not row.get("password_enc"):
        return "No password saved for this account."
    cd = row.get("cooldown_until")
    if cd and cd > now_iso():
        kind = row.get("pause_kind") or ""
        base = f"Paused until {cd} (provider limit or temporary error)."
        if kind == "auth":
            return (f"Paused until {cd}: SMTP login failed. Fix the credentials (for Gmail: App "
                    f"Password), run a successful connection test, then clear the pause.")
        if kind == "quota":
            base = f"Paused until {cd}: the provider reported a sending limit."
        if kind == "backoff":
            n = int(row.get("consecutive_failures") or 1)
            base = f"Paused until {cd} after {n} consecutive connection/temporary failures (backoff)."
        return base
    if sent_today(row) >= effective_daily_limit(row):
        return f"Daily limit reached ({effective_daily_limit(row)} today)."
    return None


def public(row, with_events=False):
    conn = _connection(row)
    limit = effective_daily_limit(row)
    sent = sent_today(row)
    reason = blocked_reason(row)
    status = "ready"
    if not row.get("is_active"):
        status = "inactive"
    elif reason and "Paused" in reason:
        status = "cooldown"
    elif reason and "limit" in reason:
        status = "limit_reached"
    elif reason:
        status = "error"
    elif not row.get("last_test_at"):
        status = "untested"
    elif not row.get("last_test_ok"):
        status = "error"

    out = {
        "id": row["id"],
        "label": row.get("label") or conn["from_email"],
        "source": row.get("source") or "db",
        "provider": row.get("provider") or "custom",
        "from_name": conn["from_name"],
        "sender_title": conn.get("sender_title") or "",
        "from_email": conn["from_email"],
        "smtp_host": conn["host"],
        "smtp_port": conn["port"],
        "security": conn["security"],
        "username": conn["username"],
        "has_password": bool(row.get("password_enc")) if row.get("source") != "env" else _env_configured(),
        "account_age": row.get("account_age") or "existing",
        "is_active": bool(row.get("is_active")),
        "is_default": bool(row.get("is_default")),
        "daily_limit": int(row.get("daily_limit") or 0),
        "effective_daily_limit": limit,
        "sent_today": sent,
        "remaining_today": max(0, limit - sent),
        "min_delay_seconds": int(row.get("min_delay_seconds") or 0),
        "warmup_enabled": bool(row.get("warmup_enabled")),
        "warmup_start_date": row.get("warmup_start_date"),
        "warmup_start_limit": int(row.get("warmup_start_limit") or 0),
        "warmup_daily_increase": int(row.get("warmup_daily_increase") or 0),
        "dkim_selector": row.get("dkim_selector") or "",
        "last_test_at": row.get("last_test_at"),
        "last_test_ok": None if row.get("last_test_ok") is None else bool(row.get("last_test_ok")),
        "last_test_error": row.get("last_test_error") or "",
        "cooldown_until": row.get("cooldown_until"),
        "pause_kind": row.get("pause_kind") or "",
        "consecutive_failures": int(row.get("consecutive_failures") or 0),
        "last_send_at": odb.last_send_at(row["id"], include_legacy=row.get("source") == "env"),
        "status": status,
        "blocked_reason": reason,
        "provider_notes": PROVIDERS.get(row.get("provider") or "custom", PROVIDERS["custom"])["notes"],
    }
    if with_events:
        out["events"] = odb.events(row["id"])
    return out


def list_accounts():
    ensure_env_account()
    return [public(r) for r in odb.account_rows()]


def get_account(account_id, with_events=True):
    ensure_env_account()
    row = odb.account_row(account_id)
    if not row:
        raise AccountError("Sending account not found.")
    return public(row, with_events=with_events)


def default_account_id():
    ensure_env_account()
    rows = odb.account_rows()
    for r in rows:
        if r.get("is_default") and r.get("is_active"):
            return r["id"]
    for r in rows:
        if r.get("is_active"):
            return r["id"]
    return None


def resolve(account_id):
    """Full connection details INCLUDING the password. Internal use only."""
    ensure_env_account()
    row = odb.account_row(account_id) if account_id else None
    if not row:
        raise AccountError("Sending account not found.")
    conn = _connection(row)
    if row.get("source") != "env":
        conn["password"] = decrypt(row.get("password_enc") or "")
    conn["id"] = row["id"]
    conn["row"] = row
    return conn


# ------------------------------------------------------------
# Create / update
# ------------------------------------------------------------

def _validate(data, existing=None):
    is_env = bool(existing and existing.get("source") == "env")
    out = {}

    def put(key, value):
        out[key] = value

    if "label" in data:
        put("label", str(data["label"] or "").strip()[:80])

    if not is_env:
        provider = str(data.get("provider", (existing or {}).get("provider") or "custom")).strip().lower()
        if provider not in PROVIDERS:
            raise AccountError(f"provider must be one of {', '.join(PROVIDERS)}")
        put("provider", provider)
        for key in ("from_name", "from_email", "smtp_host", "username"):
            if key in data or not existing:
                put(key, str(data.get(key) or "").strip())
        if "sender_title" in data or not existing:
            put("sender_title", str(data.get("sender_title") or "").strip()[:100])
        if "from_email" in out and not EMAIL_RE.match(out["from_email"]):
            raise AccountError("From email address is not valid.")
        if "smtp_host" in out and not re.match(r"^[A-Za-z0-9.\-]+$", out["smtp_host"] or ""):
            raise AccountError("SMTP server must be a host name like smtp.gmail.com.")
        if "username" in out and not out["username"]:
            out["username"] = out.get("from_email") or (existing or {}).get("from_email") or ""
        if "smtp_port" in data or not existing:
            try:
                port = int(data.get("smtp_port") or 587)
            except (TypeError, ValueError):
                raise AccountError("Port must be a number.")
            if not 1 <= port <= 65535:
                raise AccountError("Port must be between 1 and 65535.")
            put("smtp_port", port)
        if "security" in data or not existing:
            sec = str(data.get("security") or "starttls").lower()
            if sec not in SECURITY:
                raise AccountError("Encryption must be starttls, ssl or none.")
            put("security", sec)
        if data.get("password"):
            put("password_enc", encrypt(str(data["password"])))
        elif not existing:
            raise AccountError("Enter the password (or App Password) for this account.")
    elif any(k in data and data[k] not in (None, "") for k in
             ("smtp_host", "smtp_port", "username", "password", "from_email", "from_name", "sender_title")):
        raise AccountError("The .env account's connection settings come from .env. "
                           "Edit .env, or add a new account here instead.")

    age = str(data.get("account_age") or (existing or {}).get("account_age") or "existing").lower()
    if age not in ACCOUNT_AGES:
        raise AccountError("Account age must be 'new' or 'existing'.")
    if "account_age" in data or not existing:
        put("account_age", age)

    defaults = DEFAULTS[age]
    provider = out.get("provider") or (existing or {}).get("provider") or "custom"
    max_daily = PROVIDERS.get(provider, PROVIDERS["custom"])["max_daily"]

    def int_field(key, lo, hi):
        if key in data or not existing:
            raw = data.get(key, defaults.get(key))
            try:
                v = int(raw)
            except (TypeError, ValueError):
                raise AccountError(f"{key.replace('_', ' ')} must be a number.")
            if not lo <= v <= hi:
                raise AccountError(f"{key.replace('_', ' ')} must be between {lo} and {hi}.")
            put(key, v)

    int_field("daily_limit", 1, max_daily)
    int_field("min_delay_seconds", 0, 3600)
    int_field("warmup_start_limit", 1, 100)
    int_field("warmup_daily_increase", 0, 50)

    if "warmup_enabled" in data or not existing:
        put("warmup_enabled", 1 if data.get("warmup_enabled", defaults["warmup_enabled"]) else 0)
        if out["warmup_enabled"] and not (existing or {}).get("warmup_start_date"):
            put("warmup_start_date", now_iso()[:10])
    if "is_active" in data:
        put("is_active", 1 if data["is_active"] else 0)
    if "dkim_selector" in data:
        sel = str(data["dkim_selector"] or "").strip()
        if sel and not re.match(r"^[A-Za-z0-9._\-]{1,63}$", sel):
            raise AccountError("DKIM selector may only contain letters, numbers, dots and dashes.")
        put("dkim_selector", sel)
    return out


def create_account(data):
    clean = _validate(data)
    clean.setdefault("label", clean.get("from_email"))
    clean["source"] = "db"
    clean["is_active"] = clean.get("is_active", 1)
    clean["is_default"] = 0 if default_account_id() else 1
    new_id = odb.insert_account(clean)
    odb.add_event(new_id, "config", "ok", "Account added.")
    return get_account(new_id)


def update_account(account_id, data):
    row = odb.account_row(account_id)
    if not row:
        raise AccountError("Sending account not found.")
    clean = _validate(data, existing=row)
    connection_changed = any(k in clean for k in ("smtp_host", "smtp_port", "security", "username", "password_enc"))
    if connection_changed:
        clean.update(last_test_at=None, last_test_ok=None, last_test_error=None)
    if clean:
        odb.update_account_row(account_id, clean)
        odb.add_event(account_id, "config", "ok",
                      "Settings updated" + (" (connection changed, please test again)." if connection_changed else "."))
    return get_account(account_id)


def set_default(account_id):
    row = odb.account_row(account_id)
    if not row:
        raise AccountError("Sending account not found.")
    if not row.get("is_active"):
        raise AccountError("Turn the account on before making it the default.")
    odb.clear_default_accounts()
    odb.update_account_row(account_id, {"is_default": 1})
    return get_account(account_id)


def delete_account(account_id):
    row = odb.account_row(account_id)
    if not row:
        raise AccountError("Sending account not found.")
    if row.get("source") == "env":
        raise AccountError("The .env account can't be deleted; turn it off instead.")
    if any(d["sender_account_id"] == row["id"] for d in odb.list_drafts([odb.SENDING])):
        raise AccountError("This account is sending right now.")
    odb.delete_account_row(account_id)
    if row.get("is_default"):
        nxt = default_account_id()
        if nxt:
            odb.update_account_row(nxt, {"is_default": 1})


def clear_cooldown(account_id, reason=""):
    """
    Lift a safety pause. The reason is recorded in the account's event
    history. An authentication pause can only be cleared after a
    successful connection test (the underlying issue must be resolved).
    """
    row = odb.account_row(account_id)
    if not row:
        raise AccountError("Sending account not found.")
    if row.get("pause_kind") == "auth":
        tested_ok = row.get("last_test_ok") and row.get("last_test_at") and row.get("paused_at") \
            and row["last_test_at"] >= row["paused_at"]
        if not tested_ok:
            raise AccountError(
                "This account is paused because SMTP login failed. Fix the credentials, run a "
                "successful 'Test connection', then clear the pause."
            )
    text = str(reason or "").strip()[:300]
    odb.update_account_row(account_id, {"cooldown_until": None, "pause_kind": None, "paused_at": None,
                                        "consecutive_failures": 0})
    odb.add_event(account_id, "config", "ok",
                  "Pause cleared by user" + (f": {text}" if text else " (no reason given)."))
    return get_account(account_id)


# ------------------------------------------------------------
# Test / errors
# ------------------------------------------------------------

# Backoff schedule for repeated connection / temporary provider failures.
_BACKOFF_BASE_SECONDS = 15 * 60   # first failure pauses 15 minutes
_BACKOFF_MAX_SECONDS = 24 * 3600  # never longer than a day


def record_send_error(account_id, exc, password=None):
    """
    Log an SMTP error and pause the account when needed.

    * auth            -> paused until a successful connection test + clear
    * quota           -> paused 24 h (provider sending limit)
    * temporary / connection -> escalating backoff (15m, 30m, 1h, ... up to 24h)
    * recipient       -> no account pause; the address is handled by the caller
    """
    kind, message, cooldown = classify_error(exc)
    message = redact(message, password)
    row = odb.account_row(account_id) or {}
    failures = int(row.get("consecutive_failures") or 0)
    # Only account-level problems count towards the backoff; a bad
    # recipient address says nothing about this sending account.
    if kind in ("auth", "quota", "temporary", "connection"):
        failures += 1
    fields = {"consecutive_failures": failures}
    pause_kind = None

    if kind == "auth":
        pause_kind = "auth"
        cooldown = 24 * 3600
    elif kind == "quota":
        pause_kind = "quota"
        cooldown = cooldown or 24 * 3600
    elif kind in ("temporary", "connection"):
        pause_kind = "backoff"
        cooldown = min(_BACKOFF_BASE_SECONDS * (2 ** (failures - 1)), _BACKOFF_MAX_SECONDS)
        message = (f"{message} Paused for {cooldown // 60} minute(s) "
                   f"(failure #{failures}; retry {(_utcnow() + timedelta(seconds=cooldown)).isoformat(timespec='seconds')}).")
    else:
        cooldown = cooldown or 0

    odb.add_event(account_id, "send", "error", message)
    if pause_kind and cooldown:
        until = (_utcnow() + timedelta(seconds=cooldown)).isoformat(timespec="seconds")
        fields.update(cooldown_until=until, pause_kind=pause_kind, paused_at=now_iso())
    odb.update_account_row(account_id, fields)
    return kind, message, cooldown


def record_send_ok(account_id):
    """A message was accepted: clear the consecutive-failure counter."""
    odb.update_account_row(account_id, {"consecutive_failures": 0})


def test_connection(account_id, mailer_factory=None):
    """Connect + log in without sending. Records the result."""
    try:
        conn = resolve(account_id)
    except (AccountError, SecretError) as e:
        return {"ok": False, "message": str(e)}
    try:
        (mailer_factory or SMTPMailer)(conn).test_connection()
    except Exception as e:  # noqa: BLE001 - every failure is reported to the user
        kind, message, _ = classify_error(e)
        odb.update_account_row(account_id, {"last_test_at": now_iso(), "last_test_ok": 0, "last_test_error": message})
        odb.add_event(account_id, "test", "error", message)
        if kind in ("temporary", "connection", "quota"):
            record_send_error(account_id, e)
            row = odb.account_row(account_id) or {}
            if row.get("pause_kind") == "backoff":
                until = row.get("cooldown_until") or ""
                message = f"{message} The account is paused until {until} after a temporary SMTP failure."
        return {"ok": False, "message": message}
    odb.update_account_row(account_id, {"last_test_at": now_iso(), "last_test_ok": 1, "last_test_error": ""})
    odb.add_event(account_id, "test", "ok", "Connected and logged in.")
    return {"ok": True, "message": "Connected and logged in successfully. No email was sent."}


def send_test_email(account_id, to_email, authorized, mailer_factory=None):
    """
    Send one plain test message to an address on the authorized list
    (Settings > Warm-up test recipients). Counts toward the daily limit.
    """
    to_email = str(to_email or "").strip().lower()
    if to_email not in authorized:
        raise AccountError("Test emails can only go to addresses listed under "
                           "Settings > Warm-up test recipients (your own inboxes).")
    row = odb.account_row(account_id)
    reason = blocked_reason(row)
    if reason:
        raise AccountError(reason)
    conn = resolve(account_id)
    body = (
        "This is a test message from your ONEXA CRM sending account setup.\n\n"
        f"Sent from: {conn['from_email']}\nTime (UTC): {now_iso()}\n\n"
        "If it landed in spam, mark it as 'Not spam' and review your SPF/DKIM/DMARC records."
    )
    try:
        mid = (mailer_factory or SMTPMailer)(conn).send(to_email, "ONEXA CRM test message", body)
    except Exception as e:  # noqa: BLE001
        kind, message, _ = record_send_error(account_id, e)
        return {"ok": False, "message": message}
    odb.add_event(account_id, "test_email", "ok", f"Test email accepted by the server for {to_email}.")
    return {"ok": True, "message": f"Test email accepted by the SMTP server for {to_email}.", "message_id": mid}


# ------------------------------------------------------------
# DNS (SPF / DKIM / DMARC) - read-only lookup via public DNS-over-HTTPS
# ------------------------------------------------------------

def _txt(name):
    r = requests.get("https://dns.google/resolve", params={"name": name, "type": "TXT"}, timeout=8)
    r.raise_for_status()
    data = r.json()
    return [a.get("data", "").replace('" "', "").strip('"') for a in data.get("Answer", []) if a.get("type") == 16]


def dns_check(account_id):
    acc = get_account(account_id, with_events=False)
    email = acc["from_email"]
    domain = email.split("@", 1)[1].lower() if "@" in email else ""
    out = {"domain": domain, "checked_at": now_iso(), "free_provider": domain in FREE_MAIL_DOMAINS,
           "spf": None, "dmarc": None, "dkim": None, "tls": None, "notes": []}
    # TLS in use for the SMTP connection itself (not a DNS record).
    out["tls"] = {
        "mode": acc.get("security") or "starttls",
        "used": (acc.get("security") or "starttls") != "none",
        "note": ("Connection is encrypted (SSL/TLS)."
                 if (acc.get("security") or "starttls") != "none" else
                 "WARNING: this account sends without transport encryption; use starttls or ssl."),
    }
    if not domain:
        out["notes"].append("The account has no valid From address.")
        return out
    if out["free_provider"]:
        out["notes"].append(
            f"{domain} is a public mailbox domain. Its SPF/DKIM/DMARC are run by the provider and "
            "you can't change them. For serious outreach, a mailbox on your own domain (e.g. "
            "name@usarchit.com) lets you set these records yourself.")
    try:
        spf = [t for t in _txt(domain) if t.lower().startswith("v=spf1")]
        out["spf"] = {"found": bool(spf), "record": spf[0] if spf else ""}
        dmarc = [t for t in _txt(f"_dmarc.{domain}") if t.lower().startswith("v=dmarc1")]
        out["dmarc"] = {"found": bool(dmarc), "record": dmarc[0] if dmarc else ""}
        sel = acc.get("dkim_selector")
        if sel:
            dkim = [t for t in _txt(f"{sel}._domainkey.{domain}") if "p=" in t]
            out["dkim"] = {"found": bool(dkim), "selector": sel, "record": (dkim[0][:120] + "...") if dkim else ""}
        else:
            out["notes"].append("DKIM not checked: enter the DKIM selector your provider gave you "
                                "(Google Workspace usually uses 'google').")
    except requests.RequestException as e:
        out["notes"].append(f"DNS lookup failed: {e}")
    out["notes"].append("This only shows whether the records exist in public DNS. It does not prove "
                        "that messages pass authentication; check a received message's headers for that.")
    return out


def provider_presets():
    return {k: {kk: vv for kk, vv in v.items()} for k, v in PROVIDERS.items()}
