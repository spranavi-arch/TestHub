import uuid
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.activity import changes, log_activity
from app.config import settings
from app.core.login_limits import is_locked
from app.core.password_reset import send_reset_link
from app.core.security import destroy_user_sessions
from app.db import SystemSession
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
    if target.is_builtin and (data.get("is_admin") is False or data.get("is_active") is False):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The built-in admin can't be changed")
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


async def _target(db: AsyncSession, user_id: uuid.UUID) -> User:
    target = await db.get(User, user_id)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    return target


@router.post("/admin/users/{user_id}/unlock", response_model=AdminUserOut)
async def unlock_user(
    user_id: uuid.UUID, admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)
) -> AdminUserOut:
    """Lift a lock from too many wrong passwords before the 15 minutes are up."""
    target = await _target(db, user_id)
    if is_locked(target) or target.failed_logins:
        was_locked = is_locked(target)
        target.locked_until = None
        target.failed_logins = 0
        if was_locked:
            await log_activity(
                db, org_id=admin.org_id, actor_id=admin.id, action="user.unlocked", entity_type="user",
                entity_id=target.id, diff={"user": target.name},
            )
    await db.flush()
    await db.refresh(target)
    return AdminUserOut.model_validate(target)


@router.post("/admin/users/{user_id}/reset-link", status_code=status.HTTP_202_ACCEPTED)
async def send_user_reset_link(
    user_id: uuid.UUID, admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)
) -> dict:
    """Email someone a link to set a new password. The link is never shown to the admin."""
    target = await _target(db, user_id)
    if target.id == admin.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Change your own password in your profile")
    if target.is_builtin:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "The built-in admin has no mailbox; its password is reset on the server"
        )
    if not target.is_active:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Reactivate this person first")
    hours = settings.admin_reset_ttl_hours
    # password_resets is reached through the owner connection only (the app role has no access).
    async with SystemSession() as sysdb, sysdb.begin():
        by = await sysdb.get(User, admin.id)
        person = await sysdb.get(User, target.id)
        await send_reset_link(sysdb, person, by=by, ttl=timedelta(hours=hours))
    await log_activity(
        db, org_id=admin.org_id, actor_id=admin.id, action="user.reset_link_sent", entity_type="user",
        entity_id=target.id, diff={"user": target.name, "hours": hours},
    )
    return {"detail": f"Sent {target.name} a link to set a new password. It works for {hours} hours."}
