"""The consent page's API and connected apps (5B).

- `/oauth/requests/{id}`: what the consent page shows, and the person's decision. Allowing creates
  the one-time code the app exchanges at /token (see core/oauth.py).
- `/me/connections` and `/admin/connections`: apps (Claude, ChatGPT...) acting as people, with
  Disconnect.

The consent routes need a browser sign-in: an API token can't approve a new connection.
"""

import secrets
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.oauth import (
    _owner_and_policy,
    app_identity,
    connection_scope,
    consent_redirect,
    end_grant,
    grant_kind,
    refusal,
)
from app.core.security import hash_token
from app.core.tenancy import AuthContext, get_current_user, get_db, require_admin, require_session
from app.db import SystemSession
from app.models import OAuthClient, OAuthGrant, OAuthRequest, Organization, User
from app.schemas.oauth import AdminConnectionOut, ConnectionOut, ConsentIn, ConsentOut, ConsentRequestOut

router = APIRouter(tags=["connected apps"])


def _state(req: OAuthRequest | None, now: datetime) -> str:
    if req is None:
        return "invalid"
    if req.used_at is not None or req.user_id is not None:
        return "used"
    return "expired" if req.expires_at <= now else "valid"


@router.get("/oauth/requests/{request_id}", response_model=ConsentRequestOut, summary="A pending app connection")
async def get_request(
    request_id: uuid.UUID,
    _: AuthContext = Depends(require_session),
    user: User = Depends(get_current_user),
) -> ConsentRequestOut:
    now = datetime.now(UTC)
    async with SystemSession() as db:  # not tied to an organisation until someone approves it
        req = await db.get(OAuthRequest, request_id)
        state = _state(req, now)
        if state != "valid":
            return ConsentRequestOut(status=state)
        client = await db.get(OAuthClient, req.client_id)
        org_name = await db.scalar(select(Organization.name).where(Organization.id == user.org_id))
        _, policy = await _owner_and_policy(db, user.id)
    app_name, app_host = app_identity(req.redirect_uri, client.client_name if client else None)
    kind = grant_kind(req.redirect_uri)
    return ConsentRequestOut(
        status="valid", kind=kind, app_name=app_name, app_host=app_host, user_name=user.name,
        user_email=user.email, org_name=org_name,
        write_allowed=kind == "extension" or not policy["tokens_read_only"], refused=refusal(user, policy, kind),
    )


@router.post("/oauth/requests/{request_id}", response_model=ConsentOut, summary="Allow or deny an app connection")
async def decide(
    request_id: uuid.UUID,
    body: ConsentIn,
    _: AuthContext = Depends(require_session),
    user: User = Depends(get_current_user),
) -> ConsentOut:
    now = datetime.now(UTC)
    async with SystemSession() as db, db.begin():
        req = await db.scalar(select(OAuthRequest).where(OAuthRequest.id == request_id).with_for_update())
        state = _state(req, now)
        if state == "invalid":
            raise HTTPException(status.HTTP_404_NOT_FOUND, "This connection request doesn't exist")
        if state != "valid":
            raise HTTPException(status.HTTP_410_GONE, f"This connection request has {state if state == 'expired' else 'already been used'}. Start again from the app.")
        if body.decision == "deny":
            req.used_at = now
            return ConsentOut(
                redirect_url=consent_redirect(req, error="access_denied", error_description="The person declined")
            )
        _, policy = await _owner_and_policy(db, user.id)
        kind = grant_kind(req.redirect_uri)
        if (reason := refusal(user, policy, kind)) is not None:
            raise HTTPException(status.HTTP_403_FORBIDDEN, reason)
        code = secrets.token_urlsafe(32)
        req.user_id, req.org_id = user.id, user.org_id
        req.scope = connection_scope(kind, body.scope, policy)
        req.code_hash = hash_token(code)
        req.code_expires_at = now + timedelta(minutes=settings.oauth_code_minutes)
        return ConsentOut(redirect_url=consent_redirect(req, code=code))


# ------------------------------------------------------------------ connected apps
@router.get("/me/connections", response_model=list[ConnectionOut], summary="Apps connected as you")
async def my_connections(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> list[OAuthGrant]:
    rows = await db.scalars(
        select(OAuthGrant)
        .where(OAuthGrant.user_id == user.id, OAuthGrant.revoked_at.is_(None))
        .order_by(OAuthGrant.created_at.desc())
    )
    return list(rows)


@router.delete("/me/connections/{grant_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Disconnect an app")
async def disconnect_mine(
    grant_id: uuid.UUID,
    _: AuthContext = Depends(require_session),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    grant = await db.get(OAuthGrant, grant_id)
    if grant is None or grant.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Connection not found")
    await end_grant(db, grant, actor_id=user.id, by="owner")


@router.get("/admin/connections", response_model=list[AdminConnectionOut], summary="Everyone's connected apps")
async def all_connections(_: User = Depends(require_admin), db: AsyncSession = Depends(get_db)) -> list[AdminConnectionOut]:
    rows = (
        await db.execute(
            select(OAuthGrant, User)
            .join(User, User.id == OAuthGrant.user_id)
            .where(OAuthGrant.revoked_at.is_(None))
            .order_by(User.name, OAuthGrant.created_at.desc())
        )
    ).all()
    return [
        AdminConnectionOut(
            **ConnectionOut.model_validate(g).model_dump(), user_id=u.id, user_name=u.name, user_email=u.email
        )
        for g, u in rows
    ]


@router.delete("/admin/connections/{grant_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Disconnect anyone's app")
async def disconnect_any(
    grant_id: uuid.UUID, admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)
) -> None:
    grant = await db.get(OAuthGrant, grant_id)
    if grant is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Connection not found")
    await end_grant(db, grant, actor_id=admin.id, by="admin")
