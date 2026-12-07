"""Password hashing and server-side sessions (the `sessions` table, referenced by an HttpOnly cookie)."""

import hashlib
import secrets
import uuid

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import SystemSession

_hasher = PasswordHasher()
# Sliding expiry is pushed forward at most once a minute per browser, not on every click.
SESSION_TOUCH_SECONDS = 60


# ---------------------------------------------------------------- passwords
def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


# A real hash, verified when the email is unknown, so response time doesn't reveal which emails exist.
_DUMMY_HASH = _hasher.hash("not-a-real-password")


def burn_password_check(password: str) -> None:
    verify_password(_DUMMY_HASH, password)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ---------------------------------------------------------------- sessions
# Only a hash of the cookie value is stored, so a database copy can't be replayed as cookies.
# Every query here runs on the owner role: the restricted app role has no access to `sessions`.

_INSERT_SESSION = text(
    "INSERT INTO sessions (id_hash, user_id, org_id, expires_at) "
    "VALUES (:h, :u, :o, now() + make_interval(secs => :ttl))"
)


async def create_session(user_id: uuid.UUID, org_id: uuid.UUID, db: AsyncSession | None = None) -> str:
    """Pass `db` (an owner-role session) when the user was created in that same transaction
    (sign-up, accepting an invite): a separate connection would wait on the uncommitted user row."""
    sid = secrets.token_urlsafe(32)
    params = {"h": hash_token(sid), "u": user_id, "o": org_id, "ttl": settings.session_ttl_seconds}
    if db is not None:
        await db.execute(_INSERT_SESSION, params)
    else:
        async with SystemSession() as sysdb, sysdb.begin():
            await sysdb.execute(_INSERT_SESSION, params)
    return sid


async def load_session(sid: str) -> dict[str, str] | None:
    h = hash_token(sid)
    async with SystemSession() as sysdb, sysdb.begin():
        row = (
            await sysdb.execute(
                text(
                    "SELECT user_id, org_id, last_seen_at < now() - make_interval(secs => :touch) AS stale "
                    "FROM sessions WHERE id_hash = :h AND expires_at > now()"
                ),
                {"h": h, "touch": SESSION_TOUCH_SECONDS},
            )
        ).first()
        if row is None:
            return None
        if row.stale:  # sliding expiry, written at most once a minute
            await sysdb.execute(
                text(
                    "UPDATE sessions SET last_seen_at = now(), expires_at = now() + make_interval(secs => :ttl) "
                    "WHERE id_hash = :h"
                ),
                {"h": h, "ttl": settings.session_ttl_seconds},
            )
    return {"user_id": str(row.user_id), "org_id": str(row.org_id)}


async def destroy_session(sid: str) -> None:
    async with SystemSession() as sysdb, sysdb.begin():
        await sysdb.execute(text("DELETE FROM sessions WHERE id_hash = :h"), {"h": hash_token(sid)})


async def destroy_user_sessions(user_id: uuid.UUID) -> None:
    """Sign a user out everywhere (password change, deactivation)."""
    async with SystemSession() as sysdb, sysdb.begin():
        await sysdb.execute(text("DELETE FROM sessions WHERE user_id = :u"), {"u": user_id})


async def expire_sessions() -> int:
    """Delete expired sign-ins. The worker runs this hourly."""
    async with SystemSession() as sysdb, sysdb.begin():
        result = await sysdb.execute(text("DELETE FROM sessions WHERE expires_at <= now()"))
    return result.rowcount or 0


def set_session_cookie(response: Response, sid: str) -> None:
    response.set_cookie(
        settings.cookie_name,
        sid,
        max_age=settings.session_ttl_seconds,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(settings.cookie_name, path="/")
