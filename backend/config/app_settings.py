"""
Settings edited on the Settings page (stored in the app_settings table).

.env stays the source of secrets and of the starting values. A value
saved on the Settings page overrides the .env default; saving an empty
value for a sender-identity field goes back to the .env value.
"""

import html as _html
import re

from ai.recipient_strategy import RECIPIENT_TYPE_KEYS
from config.settings import settings
from database import outreach_db

DEFAULT_OPT_OUT = (
    "If you'd prefer not to receive emails from us, just reply \"unsubscribe\" "
    "and we won't contact you again."
)

# key: (default, validator)
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _str(max_len):
    def v(x):
        x = "" if x is None else str(x).strip()
        if len(x) > max_len:
            raise ValueError(f"must be at most {max_len} characters")
        return x
    return v


def _int(lo, hi):
    def v(x):
        try:
            x = int(x)
        except (TypeError, ValueError):
            raise ValueError("must be a whole number")
        if not lo <= x <= hi:
            raise ValueError(f"must be between {lo} and {hi}")
        return x
    return v


def _bool(x):
    if isinstance(x, bool):
        return x
    if str(x).lower() in {"1", "true", "yes", "on"}:
        return True
    if str(x).lower() in {"0", "false", "no", "off"}:
        return False
    raise ValueError("must be true or false")


def _recipient_default(x):
    x = str(x or "").strip().lower()
    if x != "auto" and x not in RECIPIENT_TYPE_KEYS:
        raise ValueError(f"must be auto or one of {', '.join(RECIPIENT_TYPE_KEYS)}")
    return x


def _email_list(x):
    if isinstance(x, str):
        x = re.split(r"[\s,;]+", x)
    out = []
    for e in x or []:
        e = str(e).strip().lower()
        if not e:
            continue
        if not _EMAIL_RE.match(e):
            raise ValueError(f'"{e}" is not a valid email address')
        if e not in out:
            out.append(e)
    if len(out) > 20:
        raise ValueError("at most 20 addresses")
    return out


SCHEMA = {
    # Sender identity used in the AI prompt and signature ("" = use .env)
    "sender_name": ("", _str(100)),
    "sender_title": ("", _str(100)),
    "sender_company": ("", _str(120)),
    "sender_website": ("", _str(200)),
    "sender_email": ("", _str(200)),
    # Compliance footer added to every sent email
    "company_postal_address": ("", _str(300)),
    "include_opt_out_line": (True, _bool),
    "opt_out_text": (DEFAULT_OPT_OUT, _str(400)),
    # AI generation
    "default_recipient_type": ("auto", _recipient_default),
    "ai_extra_instructions": ("", _str(1500)),
    "ai_max_words": (170, _int(60, 400)),
    # Sending
    "default_dry_run": (None, _bool),
    "max_emails_per_run": (None, _int(1, 100)),
    "block_previously_contacted": (True, _bool),
    # Safety limits shared across accounts / per campaign (0 = limit off).
    "global_daily_limit": (0, _int(0, 10000)),
    "campaign_daily_limit": (0, _int(0, 10000)),
    # Public base URL of the branded unsubscribe page (the web app, not the
    # API), e.g. https://crm.example.com. Emails link to
    # {base}/unsubscribe/<token>, so the API host is never shown to recipients.
    "unsubscribe_base_url": ("https://onexacrm.fineestimating.com", _str(300)),
    # Drafts that pass every check are created ready to send; you still
    # confirm each send. Off = every draft needs its own Approve click.
    "auto_approve_drafts": (False, _bool),
    # Warm-up / test emails may only go to these (your own) addresses
    "warmup_test_recipients": ([], _email_list),
}


def get_all():
    """Effective settings: saved values over defaults over .env."""
    saved = outreach_db.read_settings()
    out = {}
    for key, (default, _) in SCHEMA.items():
        out[key] = saved.get(key, default)
    if out["default_dry_run"] is None:
        out["default_dry_run"] = settings.dry_run
    if out["max_emails_per_run"] is None:
        out["max_emails_per_run"] = min(settings.max_emails_per_run, 100)
    else:
        # A previously saved cap of 10 is the legacy default, not an intentional
        # opt-in to the old hard limit. Keep explicit lower user choices intact.
        try:
            if int(out["max_emails_per_run"]) == 10:
                out["max_emails_per_run"] = 100
        except (TypeError, ValueError):
            out["max_emails_per_run"] = min(settings.max_emails_per_run, 100)
    return out


def update(patch):
    """Validate and save. Raises ValueError("field: message")."""
    clean = {}
    for key, value in (patch or {}).items():
        if key not in SCHEMA:
            raise ValueError(f"{key}: unknown setting")
        try:
            clean[key] = SCHEMA[key][1](value)
        except ValueError as e:
            raise ValueError(f"{key}: {e}")
    if clean.get("sender_email") and not _EMAIL_RE.match(clean["sender_email"]):
        raise ValueError("sender_email: not a valid email address")
    outreach_db.write_settings(clean)
    return get_all()


def identity():
    """Sender identity for prompts and signatures."""
    s = get_all()
    configured_company = str(s["sender_company"] or settings.sender_company or "").strip()
    if configured_company.casefold() in {"us archit llc", "fine estimating llc", "fine estimating llc / us archit llc"}:
        configured_company = "ONEXA"
    configured_name = str(s["sender_name"] or settings.sender_name or "").strip()
    if not configured_name:
        configured_name = "ONEXA Team"
    configured_title = str(s["sender_title"] or settings.sender_title or "").strip()
    sender_website = str(s["sender_website"] or settings.sender_website or "").strip()
    if any(token in sender_website.casefold() for token in ("usarchit", "fineestimating")):
        sender_website = ""
    sender_email = str(s["sender_email"] or settings.sender_email or "").strip()
    if any(token in sender_email.casefold() for token in ("usarchit", "fineestimating")):
        sender_email = ""
    return {
        "name": configured_name,
        "title": configured_title,
        "company": configured_company or "ONEXA",
        "website": sender_website,
        "email": sender_email,
    }


def unsubscribe_url(email):
    """Branded one-click unsubscribe link for a recipient (stable per address)."""
    from database import outreach_db

    token = outreach_db.get_or_create_token(email)
    if not token:
        return ""
    base = str(get_all()["unsubscribe_base_url"] or "https://onexacrm.fineestimating.com").rstrip("/")
    return f"{base}/unsubscribe/{token}"


def compliance_footer(unsubscribe_url=""):
    """Opt-out line + postal address appended to every real email (plain text)."""
    s = get_all()
    parts = []
    if s["company_postal_address"]:
        parts.append(s["company_postal_address"])
    if s["include_opt_out_line"] and s["opt_out_text"]:
        parts.append(s["opt_out_text"])
    if unsubscribe_url:
        parts.append(f"Unsubscribe here: {unsubscribe_url}")
    return ("\n\n--\n" + "\n".join(parts)) if parts else ""


def html_footer(unsubscribe_url=""):
    """Minimal HTML compliance footer."""
    s = get_all()
    parts = []
    if s["company_postal_address"]:
        parts.append(_html.escape(str(s["company_postal_address"])))
    if s["include_opt_out_line"] and s["opt_out_text"]:
        parts.append(_html.escape(str(s["opt_out_text"])))
    if unsubscribe_url:
        href = _html.escape(str(unsubscribe_url), quote=True)
        parts.append(f'<a href="{href}">Unsubscribe here</a>')
    if not parts:
        return ""
    return "<p>" + "<br>".join(parts) + "</p>"


def html_email(body, unsubscribe_url=""):
    """A minimal HTML alternative for a plain-text email body."""
    text = _html.escape(str(body or "")).replace("\n", "<br>")
    return (
        "<!doctype html><html><head>"
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta http-equiv="Content-Type" content="text/html; charset=utf-8">'
        '</head><body style="margin:0;background:#fff;color:#111;">'
        '<div style="font-family:Arial,Helvetica,sans-serif;font-size:15px;line-height:1.5;">'
        f"{text}{html_footer(unsubscribe_url)}"
        "</div></body></html>"
    )
