import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.activity import changes, log_activity
from app.core.security import destroy_user_sessions
from app.core.tenancy import get_current_user, get_db, require_admin
from app.models import User
from app.schemas.admin import AdminUserOut, AdminUserUpdate, DirectoryUser

router = APIRouter(tags=["users"])


@router.get("/users", response_model=list[DirectoryUser])
async def directory(_: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> list[DirectoryUser]:
    """Everyone in the org (name, email, initials): used by member pickers."""
    rows = await db.scalars(select(User).order_by(User.name))
    return [DirectoryUser.model_validate(u) for u in rows.all()]


@router.get("/admin/users", response_model=list[AdminUserOut])
async def list_users(_: User = Depends(require_admin), db: AsyncSession = Depends(get_db)) -> list[AdminUserOut]:
    rows = await db.scalars(select(User).order_by(User.name))
    return [AdminUserOut.model_validate(u) for u in rows.all()]


@router.patch("/admin/users/{user_id}", response_model=AdminUserOut)
async def update_user(
    user_id: uuid.UUID,
    body: AdminUserUpdate,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminUserOut:
    target = await db.get(User, user_id)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    data = body.model_dump(exclude_unset=True, exclude_none=True)
    if target.id == admin.id and (data.get("is_admin") is False or data.get("is_active") is False):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "You can't remove your own admin rights or deactivate yourself"
        )
    diff = changes({k: getattr(target, k) for k in data}, data)
    for field, value in data.items():
        setattr(target, field, value)
    if diff:
        await log_activity(
            db, org_id=admin.org_id, actor_id=admin.id, action="user.updated", entity_type="user",
            entity_id=target.id, diff={"user": target.name, **diff},
        )
    if data.get("is_active") is False:
        await destroy_user_sessions(target.id)
    await db.flush()
    await db.refresh(target)
    return AdminUserOut.model_validate(target)
