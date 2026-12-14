import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.activity import changes, log_activity
from app.core.permissions import ACTIONS, ALL_PERMISSIONS, AREAS, IMPLIES, validate_permissions
from app.core.tenancy import get_current_user, get_db, require_admin
from app.models import ProjectMember, Role, User
from app.schemas.admin import PermissionCatalog, RoleIn, RoleOut, RoleUpdate

router = APIRouter(tags=["roles"])


async def _counts(db: AsyncSession) -> dict[uuid.UUID, int]:
    result = await db.execute(select(ProjectMember.role_id, func.count()).group_by(ProjectMember.role_id))
    return dict(result.all())


def _out(role: Role, count: int) -> RoleOut:
    out = RoleOut.model_validate(role)
    out.member_count = count
    return out


async def _ensure_name_free(db: AsyncSession, name: str, exclude: uuid.UUID | None = None) -> None:
    query = select(Role.id).where(func.lower(Role.name) == name.lower())
    if exclude:
        query = query.where(Role.id != exclude)
    if await db.scalar(query):
        raise HTTPException(status.HTTP_409_CONFLICT, f"A role named {name} already exists")


@router.get("/permissions", response_model=PermissionCatalog)
async def permission_catalog(_: User = Depends(get_current_user)) -> PermissionCatalog:
    return PermissionCatalog(areas=AREAS, actions=ACTIONS, permissions=ALL_PERMISSIONS, implies=IMPLIES)


@router.get("/roles", response_model=list[RoleOut])
async def list_roles(_: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> list[RoleOut]:
    counts = await _counts(db)
    rows = await db.scalars(select(Role).order_by(Role.name))
    return [_out(r, counts.get(r.id, 0)) for r in rows.all()]


@router.post("/admin/roles", response_model=RoleOut, status_code=status.HTTP_201_CREATED)
async def create_role(body: RoleIn, admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)) -> RoleOut:
    await _ensure_name_free(db, body.name)
    role = Role(org_id=admin.org_id, name=body.name, permissions=validate_permissions(body.permissions))
    db.add(role)
    await db.flush()
    await log_activity(
        db, org_id=admin.org_id, actor_id=admin.id, action="role.created", entity_type="role",
        entity_id=role.id, diff={"name": role.name, "permissions": role.permissions},
    )
    return _out(role, 0)


@router.patch("/admin/roles/{role_id}", response_model=RoleOut)
async def update_role(
    role_id: uuid.UUID, body: RoleUpdate, admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)
) -> RoleOut:
    role = await db.get(Role, role_id)
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Role not found")
    data = body.model_dump(exclude_unset=True, exclude_none=True)
    if "name" in data and data["name"].lower() != role.name.lower():
        await _ensure_name_free(db, data["name"], exclude=role.id)
    if "permissions" in data:
        data["permissions"] = validate_permissions(data["permissions"])
    diff = changes({k: getattr(role, k) for k in data}, data)
    for field, value in data.items():
        setattr(role, field, value)
    if diff:
        await log_activity(
            db, org_id=admin.org_id, actor_id=admin.id, action="role.updated", entity_type="role",
            entity_id=role.id, diff={"role": role.name, **diff},
        )
    await db.flush()
    return _out(role, (await _counts(db)).get(role.id, 0))


@router.delete("/admin/roles/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_role(
    role_id: uuid.UUID, admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)
) -> None:
    role = await db.get(Role, role_id)
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Role not found")
    if role.is_system:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Built-in roles can be edited but not deleted")
    in_use = (await _counts(db)).get(role.id, 0)
    if in_use:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"This role is assigned to {in_use} project member(s). Reassign them first."
        )
    await log_activity(
        db, org_id=admin.org_id, actor_id=admin.id, action="role.deleted", entity_type="role",
        entity_id=role.id, diff={"name": role.name},
    )
    await db.delete(role)
