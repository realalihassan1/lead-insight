"""Minimal JWT authentication and password hashing for the CRM API.

Uses stdlib scrypt and HMAC-SHA256 so credentials and tokens need no extra
runtime packages. API authentication is enforced by the middleware in api/main.py.
"""

import base64
import hashlib
import hmac
import json
import os
import secrets
import time

from fastapi import HTTPException, Request

from config.settings import settings
from database.db import con

ROLES = {"admin", "user"}
STATUSES = {"Active", "Pending Approval", "Rejected", "Inactive"}
_SALT_BYTES = 16


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def password_hash(password: str) -> str:
    salt = secrets.token_bytes(_SALT_BYTES)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, salt, expected = stored.split("$", 2)
        if algorithm != "scrypt":
            return False
        actual = hashlib.scrypt(password.encode("utf-8"), salt=_unb64(salt), n=2**14, r=8, p=1, dklen=32)
        return hmac.compare_digest(actual, _unb64(expected))
    except (ValueError, TypeError):
        return False


def _secret() -> bytes:
    secret = settings.jwt_secret
    if not secret:
        # Stable private secret file beside SQLite, created with restrictive
        # permissions where supported; never add it to source control.
        path = settings.database_path.parent / ".jwt_secret"
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            secret = path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            secret = secrets.token_urlsafe(48)
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(secret)
            except FileExistsError:
                secret = path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise RuntimeError("JWT_SECRET must be configured when a private secret file cannot be created") from exc
    if len(secret) < 32:
        raise RuntimeError("JWT_SECRET must be at least 32 characters")
    return secret.encode("utf-8")


def create_token(user: dict) -> str:
    now = int(time.time())
    header = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64(json.dumps({
        "sub": str(user["id"]), "username": user["username"], "role": user["role"],
        "iat": now, "exp": now + settings.jwt_expiry_minutes * 60,
    }, separators=(",", ":")).encode())
    signing = f"{header}.{payload}".encode("ascii")
    signature = _b64(hmac.new(_secret(), signing, hashlib.sha256).digest())
    return f"{header}.{payload}.{signature}"


def decode_token(token: str) -> dict:
    try:
        header, payload, signature = token.split(".")
        if json.loads(_unb64(header)).get("alg") != "HS256":
            raise ValueError("unsupported algorithm")
        signing = f"{header}.{payload}".encode("ascii")
        expected = hmac.new(_secret(), signing, hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _unb64(signature)):
            raise ValueError("bad signature")
        claims = json.loads(_unb64(payload))
        if int(claims.get("exp", 0)) <= int(time.time()):
            raise ValueError("expired")
        if claims.get("role") not in ROLES or not claims.get("sub"):
            raise ValueError("invalid claims")
        return claims
    except Exception as exc:  # all malformed tokens have one public response
        raise HTTPException(401, "Invalid or expired access token.") from exc


def init_auth_db():
    with con() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL COLLATE NOCASE UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('admin','user')),
            status TEXT NOT NULL CHECK(status IN ('Active','Pending Approval','Rejected','Inactive')),
            created_at TEXT NOT NULL,
            approved_at TEXT,
            approved_by INTEGER,
            full_name TEXT,
            email TEXT,
            rejected_at TEXT,
            rejected_by INTEGER,
            rejection_reason TEXT
        )""")
        # Safe in-place migration for databases created before registration
        # approval existed. Existing accounts keep their data and status.
        existing = {row[1] for row in db.execute("PRAGMA table_info(users)")}
        for column, ddl in (
            ("full_name", "TEXT"),
            ("email", "TEXT"),
            ("rejected_at", "TEXT"),
            ("rejected_by", "INTEGER"),
            ("rejection_reason", "TEXT"),
        ):
            if column not in existing:
                db.execute(f"ALTER TABLE users ADD COLUMN {column} {ddl}")
        # One account per email address. Partial index so legacy rows without an
        # email (and the bootstrap admin) are unaffected.
        db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_users_email "
            "ON users(email COLLATE NOCASE) WHERE email IS NOT NULL AND email <> ''"
        )
        db.commit()


def seed_admin():
    """Ensure bootstrap account exists as active admin; never overwrite it."""
    init_auth_db()
    username = settings.bootstrap_admin_username.strip()
    password = settings.bootstrap_admin_password
    if not username:
        return
    with con() as db:
        row = db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
        if row:
            return
        if not password:
            # Installation should set BOOTSTRAP_ADMIN_PASSWORD via environment.
            # An empty default is intentionally not seeded.
            return
        from utils.helpers import now_iso
        db.execute("INSERT INTO users(username,password_hash,role,status,created_at) VALUES(?,?, 'admin','Active',?)",
                   (username, password_hash(password), now_iso()))
        db.commit()


def current_user(request: Request, *, required=True, admin=False):
    if not settings.auth_enabled:
        return {"id": "local", "username": "local", "full_name": "Local User", "email": None,
                "role": "admin", "status": "Active"}
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        if required:
            raise HTTPException(401, "Authentication required.")
        return None
    claims = decode_token(auth.split(None, 1)[1].strip())
    with con() as db:
        db.row_factory = __import__("sqlite3").Row
        row = db.execute(
            "SELECT id, username, full_name, email, role, status, created_at FROM users WHERE id = ?",
            (claims["sub"],),
        ).fetchone()
    if not row or row["status"] != "Active" or row["role"] != claims.get("role"):
        raise HTTPException(403, "This account is not active or its role has changed. Please log in again.")
    user = dict(row)
    if admin and user["role"] != "admin":
        raise HTTPException(403, "Administrator privileges are required.")
    return user
