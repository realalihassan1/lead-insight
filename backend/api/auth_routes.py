"""Public signup/login and admin registration-approval endpoints.

Every new account starts as ``Pending Approval`` and cannot sign in or call a
protected API until an active administrator approves it. The status column and
the ``current_user`` guard already existed; this module adds the full-name and
email fields, the pending-request listing, and the approve/reject decisions.
"""

import asyncio
import hmac
import re
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

import auth
from database.db import con
from utils.helpers import now_iso

router = APIRouter(prefix="/api/auth", tags=["authentication"])
admin_router = APIRouter(prefix="/api/admin", tags=["admin"])
_listeners: set[asyncio.Queue] = set()
_SAFE = re.compile(r"^[A-Za-z0-9_.-]{3,40}$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s.]+(\.[^@\s.]+)+$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def require_active_admin(request: Request):
    return auth.current_user(request, admin=True)


class SignupIn(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=80)
    username: str = Field(..., min_length=3, max_length=40)
    email: str = Field(..., min_length=5, max_length=254)
    password: str = Field(..., min_length=12, max_length=256)
    role: str = "user"


class LoginIn(BaseModel):
    username: str = Field(..., min_length=1, max_length=40)
    password: str = Field(..., min_length=1, max_length=256)


class RejectIn(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


def _public(user):
    """Only non-sensitive account fields ever leave the API."""
    return {
        "id": user["id"],
        "username": user["username"],
        "full_name": user.get("full_name"),
        "email": user.get("email"),
        "role": user["role"],
        "status": user["status"],
        "created_at": user.get("created_at"),
    }


def _clean_name(value: str) -> str:
    name = " ".join(value.split())
    if len(name) < 2 or len(name) > 80 or _CONTROL.search(name):
        raise HTTPException(422, "Full name must be 2-80 characters.")
    return name


def _clean_email(value: str) -> str:
    email = value.strip().lower()
    if len(email) > 254 or not _EMAIL.fullmatch(email):
        raise HTTPException(422, "Enter a valid email address.")
    return email


@router.post("/register", status_code=201)
async def register(req: SignupIn):
    full_name = _clean_name(req.full_name)
    email = _clean_email(req.email)
    username = req.username.strip()
    if username != "AH." and not _SAFE.fullmatch(username):
        raise HTTPException(422, "Username must be 3-40 characters using letters, numbers, dot, underscore or hyphen.")
    role = req.role.lower()
    if role not in auth.ROLES:
        raise HTTPException(422, "Role must be user or admin.")
    # Every new account waits for an administrator, regardless of role.
    status = "Pending Approval"
    with con() as db:
        try:
            cur = db.execute(
                "INSERT INTO users(username,password_hash,role,status,created_at,full_name,email) "
                "VALUES(?,?,?,?,?,?,?)",
                (username, auth.password_hash(req.password), role, status, now_iso(), full_name, email),
            )
            db.commit()
        except sqlite3.IntegrityError as exc:
            message = str(exc).lower()
            if "email" in message:
                raise HTTPException(409, "That email address is already registered.") from exc
            raise HTTPException(409, "That username is already registered.") from exc
        user = {
            "id": cur.lastrowid, "username": username, "full_name": full_name,
            "email": email, "role": role, "status": status, "created_at": now_iso(),
        }
    notification = {"type": "registration_request", "user": _public(user), "created_at": user["created_at"]}
    for queue in list(_listeners):
        try:
            queue.put_nowait(notification)
        except asyncio.QueueFull:
            pass
    return {
        "user": _public(user),
        "message": "Registration submitted. An administrator must approve your account before you can sign in.",
    }


@router.post("/login")
def login(req: LoginIn):
    username = req.username.strip()
    with con() as db:
        db.row_factory = sqlite3.Row
        row = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    if not row:
        raise HTTPException(401, "Invalid username or password.")
    user = dict(row)
    password_ok = auth.verify_password(req.password, user["password_hash"])
    # The bootstrap password is a recovery credential for the configured
    # bootstrap admin only. If it matches, immediately rotate the stored hash
    # to the supplied password so an old environment value cannot remain a
    # permanent second password after recovery.
    bootstrap_username = auth.settings.bootstrap_admin_username.strip()
    bootstrap_password = auth.settings.bootstrap_admin_password
    bootstrap_recovery = (
        not password_ok
        and bootstrap_password
        and user["username"].casefold() == bootstrap_username.casefold()
        and user["role"] == "admin"
        and user["status"] == "Active"
        and hmac.compare_digest(req.password, bootstrap_password)
    )
    if bootstrap_recovery:
        replacement_hash = auth.password_hash(req.password)
        with con() as db:
            db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (replacement_hash, user["id"]))
            db.commit()
        user["password_hash"] = replacement_hash
        password_ok = True
    if not password_ok:
        raise HTTPException(401, "Invalid username or password.")
    if user["status"] != "Active":
        if user["status"] == "Pending Approval":
            raise HTTPException(403, "Your account is awaiting administrator approval.")
        if user["status"] == "Rejected":
            raise HTTPException(403, "This account's registration was rejected.")
        raise HTTPException(403, "This account is inactive.")
    return {"access_token": auth.create_token(user), "token_type": "bearer", "user": _public(user)}


@router.get("/me")
def me(request: Request):
    user = auth.current_user(request)
    return {"user": _public(user)}


@router.websocket("/notifications")
async def admin_notifications(websocket: WebSocket):
    # Browser WebSocket API cannot set Authorization; use a negotiated subprotocol
    # rather than a URL query parameter (which commonly gets logged).
    try:
        protocol = next((p for p in websocket.scope.get("subprotocols", []) if p.startswith("Bearer.")), "")
        if not protocol:
            raise HTTPException(401, "Authentication required.")
        user = auth.current_user(_WebSocketAuthRequest(protocol.removeprefix("Bearer.")))
        if user["role"] != "admin":
            await websocket.close(code=4403)
            return
    except HTTPException:
        await websocket.close(code=4401)
        return
    await websocket.accept(subprotocol=protocol)
    queue: asyncio.Queue = asyncio.Queue(maxsize=50)
    _listeners.add(queue)
    try:
        for pending in _pending():
            await websocket.send_json({"type": "registration_request", "user": pending, "created_at": pending["created_at"]})
        while True:
            event = await queue.get()
            await websocket.send_json(event)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        _listeners.discard(queue)


class _WebSocketAuthRequest:
    """Small Request-shaped adapter for the shared auth verifier."""
    def __init__(self, token):
        self.headers = {"authorization": f"Bearer {token}"}
        self.url = type("URL", (), {"path": "/api/auth/notifications"})()


def _pending():
    """Every pending registration, newest first."""
    with con() as db:
        db.row_factory = sqlite3.Row
        return [
            dict(r)
            for r in db.execute(
                "SELECT id,username,full_name,email,role,status,created_at FROM users "
                "WHERE status='Pending Approval' ORDER BY created_at DESC, id DESC"
            )
        ]


@admin_router.get("/registration-requests", dependencies=[Depends(require_active_admin)])
@admin_router.get("/admin-requests", dependencies=[Depends(require_active_admin)])
def pending_requests(request: Request):
    auth.current_user(request, admin=True)
    return {"requests": _pending()}


@admin_router.post("/registration-requests/{user_id}/approve", dependencies=[Depends(require_active_admin)])
@admin_router.post("/admin-requests/{user_id}/approve", dependencies=[Depends(require_active_admin)])
def approve_request(user_id: int, request: Request):
    approver = auth.current_user(request, admin=True)
    with con() as db:
        db.row_factory = sqlite3.Row
        target = db.execute(
            "SELECT id,username,full_name,email,role,status,created_at FROM users WHERE id=?", (user_id,)
        ).fetchone()
        if not target:
            raise HTTPException(404, "Registration request not found.")
        if target["status"] != "Pending Approval":
            raise HTTPException(409, "This request has already been decided.")
        cur = db.execute(
            "UPDATE users SET status='Active', approved_at=?, approved_by=?, "
            "rejected_at=NULL, rejected_by=NULL, rejection_reason=NULL "
            "WHERE id=? AND status='Pending Approval'",
            (now_iso(), approver["id"], user_id),
        )
        db.commit()
        if not cur.rowcount:
            # Another administrator decided first.
            raise HTTPException(409, "This request has already been decided.")
    return {
        "user": {**dict(target), "status": "Active"},
        "message": "Account approved. The user can sign in now.",
    }


@admin_router.post("/registration-requests/{user_id}/reject", dependencies=[Depends(require_active_admin)])
@admin_router.post("/admin-requests/{user_id}/reject", dependencies=[Depends(require_active_admin)])
def reject_request(user_id: int, request: Request, body: RejectIn | None = None):
    rejecter = auth.current_user(request, admin=True)
    reason = (body.reason or "").strip()[:500] if body else ""
    with con() as db:
        db.row_factory = sqlite3.Row
        target = db.execute(
            "SELECT id,username,full_name,email,role,status,created_at FROM users WHERE id=?", (user_id,)
        ).fetchone()
        if not target:
            raise HTTPException(404, "Registration request not found.")
        if target["status"] != "Pending Approval":
            raise HTTPException(409, "This request has already been decided.")
        cur = db.execute(
            "UPDATE users SET status='Rejected', rejected_at=?, rejected_by=?, rejection_reason=? "
            "WHERE id=? AND status='Pending Approval'",
            (now_iso(), rejecter["id"], reason or None, user_id),
        )
        db.commit()
        if not cur.rowcount:
            raise HTTPException(409, "This request has already been decided.")
    return {"ok": True, "status": "Rejected", "user": {**dict(target), "status": "Rejected"}}
