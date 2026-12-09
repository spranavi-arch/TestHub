"""Per-request authentication and tenant-scoped database sessions.

Every authenticated request runs in one transaction on the restricted DB role, with
`app.org_id` set via SET LOCAL. Row-level security then limits every query to that org.
"""

import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.security import destroy_session, hash_token, load_session
from app.db import AppSession, SystemSession
from app.models import ApiToken, Organization, User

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


TOKENS_OFF = "API tokens are turned off for your organisation"
MCP_OFF = "Claude access is turned off for your organisation"
EXTENSION_OFF = "The browser extension is turned off for your organisation"


def token_policy(org_settings: dict | None) -> dict:
    """The organisation's rules for API tokens (Admin › Settings, 5A)."""
    s = org_settings or {}
    return {
        "api_tokens_enabled": s.get("api_tokens_enabled", True) is not False,
        "mcp_enabled": s.get("mcp_enabled", True) is not False,
        "tokens_read_only": bool(s.get("tokens_read_only", False)),
        "max_token_days": int(s.get("max_token_days") or 365),
        "extension_enabled": s.get("extension_enabled", True) is not False,  # browser extension (5C)
    }


async def lookup_token(value: str) -> tuple[ApiToken, dict, bool, str | None] | None:
    """The token, its organisation's token rules, whether its owner is active, and the kind of
    OAuth connection it belongs to ("mcp", "extension", or None for a personal token).
    The org isn't known yet, so this runs outside row-level security."""
    from app.models import OAuthGrant

    async with SystemSession() as sysdb:
        row = (
            await sysdb.execute(
                select(ApiToken, Organization.settings, User.is_active, OAuthGrant.kind)
                .join(Organization, Organization.id == ApiToken.org_id)
                .join(User, User.id == ApiToken.user_id)
                .outerjoin(OAuthGrant, OAuthGrant.id == ApiToken.grant_id)
                .where(ApiToken.token_hash == hash_token(value))
            )
        ).first()
    return (row[0], token_policy(row[1]), row[2], row[3]) if row else None


async def _token_auth(request: Request, value: str) -> AuthContext:
    if not value.startswith(TOKEN_PREFIX):
        raise _unauthorized("Invalid API token")
    found = await lookup_token(value)
    now = datetime.now(UTC)
    token, policy, owner_active, kind = found if found else (None, {}, False, None)
    if token is None or not owner_active or token.revoked_at is not None or token.expires_at <= now:
        raise _unauthorized("Invalid, expired or revoked API token")
    if kind == "extension":
        # TestHub's own browser extension (5C) has its own switch; the token and Claude rules are
        # about scripts and AI apps.
        if not policy["extension_enabled"]:
            raise _unauthorized(EXTENSION_OFF)
        scope = token.scope
    else:
        if not policy["api_tokens_enabled"]:
            raise _unauthorized(TOKENS_OFF)
        if token.created_at + timedelta(days=policy["max_token_days"]) <= now:
            raise _unauthorized("Invalid, expired or revoked API token")
        if kind == "mcp" and not policy["mcp_enabled"]:
            # An OAuth connection exists for Claude or ChatGPT, so it stops with them (5B).
            raise _unauthorized(MCP_OFF)
        scope = "read" if policy["tokens_read_only"] else token.scope
    if scope == "read" and request.method not in READ_METHODS:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This token is read-only")

    # One atomic statement counts this request in the current minute (the row lock keeps the
    # count exact across API replicas) and writes "last used" at most once a minute.
    window = int(time.time() // 60)
    async with SystemSession() as sysdb, sysdb.begin():
        count = await sysdb.scalar(_COUNT_TOKEN_REQUEST, {"id": token.id, "w": window})
    if count > settings.token_rate_limit_per_minute:
        retry = str(60 - int(time.time()) % 60)
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests for this token", {"Retry-After": retry})
    return AuthContext(user_id=token.user_id, org_id=token.org_id, token_id=token.id, scope=scope)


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


# While a password must be changed (a built-in admin's first sign-in, or after a server reset),
# only these requests work.
PASSWORD_CHANGE_ALLOWED = {("GET", "/api/v1/me"), ("POST", "/api/v1/me/password")}


async def get_current_user(
    request: Request, auth: AuthContext = Depends(get_auth), db: AsyncSession = Depends(get_db)
) -> User:
    user = await db.get(User, auth.user_id)
    if user is None or not user.is_active:
        if auth.sid:
            await destroy_session(auth.sid)
        raise _unauthorized()
    if user.must_change_password and (request.method, request.url.path) not in PASSWORD_CHANGE_ALLOWED:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Change your password to continue")
    return user


async def require_admin(user: User = Depends(get_current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Administrator access required")
    return user
