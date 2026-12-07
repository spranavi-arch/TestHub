"""Per-request authentication and tenant-scoped database sessions.

Every authenticated request runs in one transaction on the restricted DB role, with
`app.org_id` set via SET LOCAL. Row-level security then limits every query to that org.
"""

import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.security import destroy_session, hash_token, load_session
from app.db import AppSession, SystemSession
from app.models import ApiToken, User

TOKEN_PREFIX = "thp_"
READ_METHODS = {"GET", "HEAD", "OPTIONS"}

_COUNT_TOKEN_REQUEST = text(
    """
    UPDATE api_tokens SET
        rate_count   = CASE WHEN rate_window = :w THEN rate_count + 1 ELSE 1 END,
        rate_window  = :w,
        last_used_at = CASE WHEN last_used_at IS NULL OR last_used_at < now() - interval '60 seconds'
                            THEN now() ELSE last_used_at END
    WHERE id = :id
    RETURNING rate_count
    """
)


@dataclass(frozen=True)
class AuthContext:
    user_id: uuid.UUID
    org_id: uuid.UUID
    sid: str | None = None  # browser session
    token_id: uuid.UUID | None = None  # personal API token (Phase 3A)
    scope: str | None = None  # the token's scope: "read" or "write"


def _unauthorized(detail: str = "Not signed in") -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail, headers={"WWW-Authenticate": "Bearer"})


def bearer_token(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer" or not value.strip():
        return None
    return value.strip()


async def _token_auth(request: Request, value: str) -> AuthContext:
    if not value.startswith(TOKEN_PREFIX):
        raise _unauthorized("Invalid API token")
    # The org isn't known yet, so look the token up outside row-level security.
    async with SystemSession() as sysdb:
        token = await sysdb.scalar(select(ApiToken).where(ApiToken.token_hash == hash_token(value)))
    now = datetime.now(UTC)
    if token is None or token.revoked_at is not None or token.expires_at <= now:
        raise _unauthorized("Invalid, expired or revoked API token")
    if token.scope == "read" and request.method not in READ_METHODS:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This token is read-only")

    # One atomic statement counts this request in the current minute (the row lock keeps the
    # count exact across API replicas) and writes "last used" at most once a minute.
    window = int(time.time() // 60)
    async with SystemSession() as sysdb, sysdb.begin():
        count = await sysdb.scalar(_COUNT_TOKEN_REQUEST, {"id": token.id, "w": window})
    if count > settings.token_rate_limit_per_minute:
        retry = str(60 - int(time.time()) % 60)
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests for this token", {"Retry-After": retry})
    return AuthContext(user_id=token.user_id, org_id=token.org_id, token_id=token.id, scope=token.scope)


async def get_auth(request: Request) -> AuthContext:
    value = bearer_token(request)
    if value is not None:
        return await _token_auth(request, value)
    sid = request.cookies.get(settings.cookie_name)
    if not sid:
        raise _unauthorized()
    data = await load_session(sid)
    if data is None:
        raise _unauthorized()
    return AuthContext(sid=sid, user_id=uuid.UUID(data["user_id"]), org_id=uuid.UUID(data["org_id"]))


async def require_session(auth: AuthContext = Depends(get_auth)) -> AuthContext:
    """For account-level actions an API token must not do (managing tokens, changing the password)."""
    if auth.sid is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Sign in to TestHub to do this; API tokens can't")
    return auth


async def set_tenant(session: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID | None = None) -> None:
    await session.execute(
        text("SELECT set_config('app.org_id', :org, true), set_config('app.user_id', :user, true)"),
        {"org": str(org_id), "user": str(user_id) if user_id else ""},
    )


async def get_db(auth: AuthContext = Depends(get_auth)) -> AsyncIterator[AsyncSession]:
    async with AppSession() as session:
        async with session.begin():
            await set_tenant(session, auth.org_id, auth.user_id)
            yield session


async def get_current_user(
    auth: AuthContext = Depends(get_auth), db: AsyncSession = Depends(get_db)
) -> User:
    user = await db.get(User, auth.user_id)
    if user is None or not user.is_active:
        if auth.sid:
            await destroy_session(auth.sid)
        raise _unauthorized()
    return user


async def require_admin(user: User = Depends(get_current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Administrator access required")
    return user
