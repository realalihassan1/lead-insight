"""
SMTP sending.

SMTPMailer() with no argument uses the SMTP_* values from .env (the
original behaviour). SMTPMailer(account) uses a sending account from
mailer/accounts.py (a dict with host/port/security/username/password/
from_email/from_name).

send() returns the Message-ID. It only returns when the SMTP server has
accepted the message for the recipient; anything else raises.
"""

import smtplib
import socket
import ssl
import time
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

from config.settings import settings


def env_account():
    """The .env SMTP settings, in the same shape as a saved account."""
    port = settings.smtp_port
    return {
        "id": 0,
        "host": settings.smtp_host,
        "port": port,
        "security": "ssl" if port == 465 else ("starttls" if settings.smtp_use_tls else "none"),
        "username": settings.smtp_username,
        "password": settings.smtp_password,
        "from_email": settings.smtp_username,
        "from_name": settings.sender_name,
    }


class SMTPMailer:
    def __init__(self, account=None):
        self.account = account or env_account()
        a = self.account
        if not all([a.get("host"), a.get("username"), a.get("password")]):
            raise RuntimeError("SMTP settings are incomplete")

    def _connect(self):
        a = self.account
        timeout = 30
        last_error = None
        s = None
        phase = "connect"
        # Gmail can occasionally close the greeting socket during transient
        # service/network blips. Retry only connection establishment; never
        # retry an SMTP transaction or login rejection.
        for attempt in range(3):
            try:
                if a.get("security") == "ssl":
                    s = smtplib.SMTP_SSL(a["host"], int(a["port"]), timeout=timeout,
                                         context=ssl.create_default_context())
                else:
                    s = smtplib.SMTP(a["host"], int(a["port"]), timeout=timeout)
                    if a.get("security") == "starttls":
                        phase = "starttls"
                        s.starttls(context=ssl.create_default_context())
                phase = "login"
                s.login(a["username"], a["password"])
                return s
            except smtplib.SMTPAuthenticationError:
                try:
                    s.close()
                except (UnboundLocalError, AttributeError, OSError):
                    pass
                raise
            except smtplib.SMTPServerDisconnected as exc:
                last_error = exc
                # smtplib raises this both while reading the server greeting
                # and during later SMTP commands. Retry only the initial
                # connection/greeting, not an interrupted TLS/login exchange.
                connection = s or getattr(exc, "smtp", None)
                try:
                    if connection:
                        connection.close()
                except (AttributeError, OSError):
                    pass
                if phase != "connect":
                    raise
                if attempt == 2:
                    break
                time.sleep(0.5 * (attempt + 1))
            except (socket.timeout, TimeoutError, ConnectionError, OSError) as exc:
                last_error = exc
                try:
                    s.close()
                except (UnboundLocalError, AttributeError, OSError):
                    pass
                if attempt == 2:
                    break
                time.sleep(0.5 * (attempt + 1))
            except Exception:
                try:
                    s.close()
                except (UnboundLocalError, AttributeError, OSError):
                    pass
                raise
        if last_error is not None:
            try:
                last_error.smtp_phase = phase
            except (AttributeError, TypeError):
                pass
            raise last_error
        raise RuntimeError("SMTP connection failed without an exception")

    def test_connection(self):
        """Connect, encrypt and log in, without sending anything."""
        s = self._connect()
        try:
            s.noop()
        finally:
            try:
                s.quit()
            except smtplib.SMTPException:
                pass

    def send(self, to_email, subject, body, sender_name=None, unsubscribe_mailto=None,
             unsubscribe_url=None, html_body=None):
        a = self.account
        from_email = a.get("from_email") or a["username"]
        m = EmailMessage()
        m["From"] = formataddr((sender_name or a.get("from_name") or "", from_email))
        m["To"] = to_email
        m["Subject"] = subject
        domain = from_email.split("@", 1)[1] if "@" in from_email else None
        m["Message-ID"] = make_msgid(domain=domain)
        targets = []
        if unsubscribe_url:
            targets.append(f"<{unsubscribe_url}>")
        if unsubscribe_mailto:
            targets.append(f"<mailto:{unsubscribe_mailto}?subject=unsubscribe>")
        if targets:
            m["List-Unsubscribe"] = ", ".join(targets)
            if unsubscribe_url:
                # RFC 8058 one-click unsubscribe (Gmail, Outlook...).
                m["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
        m.set_content(body)
        if html_body:
            # Branded HTML alternative (multipart/alternative). The visible
            # "Unsubscribe here" link lives here; the plain-text part is kept
            # unchanged for clients that do not render HTML.
            m.add_alternative(html_body, subtype="html")

        with self._connect() as s:
            refused = s.send_message(m)
        if refused and to_email in refused:
            code, msg = refused[to_email]
            raise smtplib.SMTPRecipientsRefused({to_email: (code, msg)})
        return m["Message-ID"]


def redact(text, *secrets_):
    """Remove known secrets (passwords) from text before it is logged or shown."""
    out = str(text or "")
    for s in secrets_:
        if s and str(s) in out:
            out = out.replace(str(s), "***")
    return out


def _smtp_codes(exc):
    """Every SMTP status code an exception carries."""
    codes = []
    code = getattr(exc, "smtp_code", None)
    if isinstance(code, int):
        codes.append(code)
    errors = getattr(exc, "smtp_errors", None)
    if isinstance(errors, dict):
        for v in errors.values():
            if isinstance(v, tuple) and isinstance(v[0], int):
                codes.append(v[0])
    # smtplib.SMTPRecipientsRefused stores recipient refusals in `recipients`.
    # Its exception does not expose them through `smtp_errors`.
    recipients = getattr(exc, "recipients", None)
    if isinstance(recipients, dict):
        for value in recipients.values():
            if isinstance(value, tuple) and value and isinstance(value[0], int):
                codes.append(value[0])
    return codes


def is_permanent_recipient_error(exc):
    """
    True when the server permanently rejected the recipient address
    (5xx on RCPT). Those addresses must never be retried.
    """
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        codes = _smtp_codes(exc)
        return bool(codes) and any(c >= 500 for c in codes)
    return False


def is_safe_temporary_rejection(exc):
    """An explicit temporary SMTP refusal means the server did not accept the message."""
    codes = _smtp_codes(exc)
    if codes and all(400 <= code < 500 for code in codes) and isinstance(
        exc, (smtplib.SMTPRecipientsRefused, smtplib.SMTPDataError)
    ):
        return True
    # The connection helper tags errors raised before the SMTP transaction
    # starts. A disconnect after DATA has no such tag and remains ambiguous.
    phase = getattr(exc, "smtp_phase", "")
    return phase in ("connect", "login", "starttls") and isinstance(
        exc, (smtplib.SMTPConnectError, smtplib.SMTPServerDisconnected,
              socket.timeout, TimeoutError, ConnectionError, OSError)
    )


def classify_error(exc):
    """
    Turn an SMTP exception into (kind, user_message, cooldown_seconds).

    kind: auth | quota | temporary | recipient | connection | other
    Secrets are never included in the message. Cooldowns here are the
    fixed provider-driven ones; escalating backoff for repeated
    connection/temporary failures is applied in mailer/accounts.py.
    """
    text = str(exc)
    code = getattr(exc, "smtp_code", None)
    low = text.lower()

    if isinstance(exc, smtplib.SMTPAuthenticationError):
        hint = ""
        if "gmail" in low or "google" in low or code in (534, 535):
            hint = (" For Gmail you need an App Password (Google Account > Security > "
                    "2-Step Verification > App passwords), not your normal password.")
        return "auth", f"Login rejected by the SMTP server ({code}).{hint}", 0

    if isinstance(exc, smtplib.SMTPServerDisconnected):
        detail = str(exc).strip()
        phase = getattr(exc, "smtp_phase", "unknown")
        if detail and "connection unexpectedly closed" in detail.lower():
            return "temporary", f"SMTP server disconnected during {phase} ({detail[:120]}). Check the account's Show history for this event.", 0
        return "temporary", f"SMTP disconnected during {phase} ({detail[:180] or 'no server response'}). Check the account's Show history for details.", 0

    if ("5.4.5" in text or "quota" in low or "daily user sending limit" in low
            or "sending limit" in low or "too many" in low):
        return "quota", ("The provider says this account hit a sending limit. "
                         "Sending from it is paused for 24 hours."), 24 * 3600

    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return "recipient", f"The server refused the recipient address: {text[:300]}", 0

    if code in (421, 450, 451, 452):
        return "temporary", (f"Temporary server error ({code or 'disconnected'}). "
                             "Sending from this account pauses with a backoff."), 0

    # smtplib.SMTPException subclasses OSError, so check it isn't one first.
    if isinstance(exc, smtplib.SMTPConnectError) or (
        isinstance(exc, (socket.timeout, ConnectionError, OSError))
        and not isinstance(exc, smtplib.SMTPException)
    ):
        return "connection", f"Could not connect to the SMTP server: {text[:300]}", 0

    return "other", f"SMTP error: {text[:300]}", 0
