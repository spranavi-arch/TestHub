"""Admin › API tokens (5A): everyone's active tokens in the organisation, with revoke."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.activity import log_activity
from app.core.tenancy import get_db, require_admin
from app.models import ApiToken, User
from app.routers.tokens import _out
from app.schemas.tokens import AdminTokenOut

router = APIRouter(prefix="/admin/tokens", tags=["api tokens"])


@router.get("", response_model=list[AdminTokenOut], summary="Everyone's active API tokens")
async def list_all_tokens(_: User = Depends(require_admin), db: AsyncSession = Depends(get_db)) -> list[AdminTokenOut]:
    now = datetime.now(UTC)
    rows = (
        await db.execute(
            select(ApiToken, User)
            .join(User, User.id == ApiToken.user_id)
            .where(ApiToken.revoked_at.is_(None), ApiToken.expires_at > now, ApiToken.grant_id.is_(None))
            .order_by(User.name, ApiToken.created_at.desc())
        )
    ).all()
    return [
        AdminTokenOut(**_out(t, now).model_dump(), user_id=u.id, user_name=u.name, user_email=u.email) for t, u in rows
    ]


@router.delete("/{token_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Revoke anyone's API token")
async def revoke_any_token(
    token_id: uuid.UUID, admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)
) -> None:
    token = await db.get(ApiToken, token_id)
    if token is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Token not found")
    if token.revoked_at is None:
        token.revoked_at = datetime.now(UTC)
        owner = await db.get(User, token.user_id)
        await log_activity(
            db, org_id=admin.org_id, actor_id=admin.id, action="token.revoked", entity_type="user",
            entity_id=token.user_id, diff={"name": token.name, "owner": owner.name if owner else None, "by": "admin"},
        )
