"""Personal API tokens: create, list and revoke your own (Phase 3A).

Every route here needs a signed-in browser session, so a leaked token can't mint more tokens.
"""

import secrets
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.activity import log_activity
from app.core.security import hash_token
from app.core.tenancy import (
    TOKEN_PREFIX,
    TOKENS_OFF,
    AuthContext,
    get_current_user,
    get_db,
    require_session,
    token_policy,
)
from app.models import ApiToken, Organization, User
from app.schemas.tokens import TokenCreated, TokenIn, TokenOut, TokenPolicy

router = APIRouter(tags=["api tokens"])

MAX_ACTIVE_TOKENS = 20


def _status(t: ApiToken, now: datetime) -> str:
    if t.revoked_at is not None:
        return "revoked"
    return "expired" if t.expires_at <= now else "active"


def _out(t: ApiToken, now: datetime) -> TokenOut:
    return TokenOut(
        id=t.id, name=t.name, prefix=t.prefix, scope=t.scope, created_at=t.created_at, expires_at=t.expires_at,
        last_used_at=t.last_used_at, revoked_at=t.revoked_at, status=_status(t, now),
    )


@router.get("/me/tokens", response_model=list[TokenOut], summary="List your API tokens")
async def list_tokens(
    _: AuthContext = Depends(require_session),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[TokenOut]:
    now = datetime.now(UTC)
    rows = await db.scalars(select(ApiToken)
        .where(ApiToken.user_id == user.id, ApiToken.grant_id.is_(None))  # OAuth tokens show as connections
        .order_by(ApiToken.created_at.desc()))
    return [_out(t, now) for t in rows]


async def _policy(db: AsyncSession, user: User) -> dict:
    return token_policy(await db.scalar(select(Organization.settings).where(Organization.id == user.org_id)))


@router.get("/me/tokens/policy", response_model=TokenPolicy, summary="Your organisation's rules for API tokens")
async def get_token_policy(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> TokenPolicy:
    return TokenPolicy(**await _policy(db, user))


@router.post(
    "/me/tokens", response_model=TokenCreated, status_code=status.HTTP_201_CREATED, summary="Create an API token"
)
async def create_token(
    body: TokenIn,
    _: AuthContext = Depends(require_session),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TokenCreated:
    policy = await _policy(db, user)
    if not policy["api_tokens_enabled"]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, TOKENS_OFF)
    if body.scope == "write" and policy["tokens_read_only"]:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Your organisation allows read-only tokens only")
    if body.expires_in_days > policy["max_token_days"]:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Your organisation allows tokens for at most {policy['max_token_days']} days",
        )
    now = datetime.now(UTC)
    active = [
        t
        for t in await db.scalars(select(ApiToken).where(
                ApiToken.user_id == user.id, ApiToken.revoked_at.is_(None), ApiToken.grant_id.is_(None)
            ))
        if t.expires_at > now
    ]
    if len(active) >= MAX_ACTIVE_TOKENS:
        raise HTTPException(status.HTTP_409_CONFLICT, f"You can have at most {MAX_ACTIVE_TOKENS} active tokens")
    value = TOKEN_PREFIX + secrets.token_urlsafe(32)
    token = ApiToken(
        org_id=user.org_id, user_id=user.id, name=body.name.strip(), prefix=value[:8], token_hash=hash_token(value),
        scope=body.scope, expires_at=now + timedelta(days=body.expires_in_days),
    )
    db.add(token)
    await db.flush()
    await db.refresh(token)
    await log_activity(
        db, org_id=user.org_id, actor_id=user.id, action="token.created", entity_type="user", entity_id=user.id,
        diff={"name": token.name, "scope": token.scope, "expires": token.expires_at.date().isoformat()},
    )
    return TokenCreated(**_out(token, now).model_dump(), token=value)


@router.delete("/me/tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Revoke an API token")
async def revoke_token(
    token_id: uuid.UUID,
    _: AuthContext = Depends(require_session),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    token = await db.scalar(select(ApiToken).where(ApiToken.id == token_id, ApiToken.user_id == user.id))
    if token is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Token not found")
    if token.revoked_at is None:
        token.revoked_at = datetime.now(UTC)
        await log_activity(
            db, org_id=user.org_id, actor_id=user.id, action="token.revoked", entity_type="user", entity_id=user.id,
            diff={"name": token.name},
        )
