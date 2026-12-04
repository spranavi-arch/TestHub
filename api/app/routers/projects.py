import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.activity import changes, log_activity
from app.core.keys import next_number
from app.core.permissions import ALL_PERMISSIONS, effective_permissions, require
from app.core.tenancy import get_current_user, get_db, require_admin
from app.models import ActivityLog, Project, ProjectMember, Role, User
from app.schemas.projects import (
    ProjectPerson,
    ActivityOut,
    MemberOut,
    MembersPut,
    ProjectCreate,
    ProjectOut,
    ProjectUpdate,
)

router = APIRouter(prefix="/projects", tags=["projects"])


def _member_count_subquery():
    return (
        select(ProjectMember.project_id, func.count().label("n"))
        .group_by(ProjectMember.project_id)
        .subquery()
    )


def _out(project: Project, perms: list[str], member_count: int) -> ProjectOut:
    out = ProjectOut.model_validate(project)
    out.my_permissions = list(perms)
    out.member_count = member_count
    return out


async def _member_count(db: AsyncSession, project_id: uuid.UUID) -> int:
    return (
        await db.scalar(
            select(func.count()).select_from(ProjectMember).where(ProjectMember.project_id == project_id)
        )
        or 0
    )


async def _ensure_key_free(db: AsyncSession, key: str, exclude: uuid.UUID | None = None) -> None:
    query = select(Project.id).where(Project.key == key, Project.deleted_at.is_(None))
    if exclude:
        query = query.where(Project.id != exclude)
    if await db.scalar(query):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Project key {key} is already in use")


@router.get("", response_model=list[ProjectOut])
async def list_projects(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> list[ProjectOut]:
    counts = _member_count_subquery()
    n = func.coalesce(counts.c.n, 0)
    if user.is_admin:
        result = await db.execute(
            select(Project, n)
            .outerjoin(counts, counts.c.project_id == Project.id)
            .where(Project.deleted_at.is_(None))
            .order_by(Project.number)
        )
        return [_out(p, ALL_PERMISSIONS, c) for p, c in result.all()]

    result = await db.execute(
        select(Project, Role.permissions, n)
        .join(ProjectMember, (ProjectMember.project_id == Project.id) & (ProjectMember.user_id == user.id))
        .join(Role, Role.id == ProjectMember.role_id)
        .outerjoin(counts, counts.c.project_id == Project.id)
        .where(Project.deleted_at.is_(None))
        .order_by(Project.number)
    )
    return [_out(p, perms, c) for p, perms, c in result.all()]


@router.post("", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
async def create_project(
    body: ProjectCreate, user: User = Depends(require_admin), db: AsyncSession = Depends(get_db)
) -> ProjectOut:
    await _ensure_key_free(db, body.key)
    project = Project(
        org_id=user.org_id,
        number=await next_number(db, user.org_id, "project"),
        key=body.key,
        name=body.name,
        description=body.description,
        created_by=user.id,
    )
    db.add(project)
    await db.flush()
    await log_activity(
        db, org_id=user.org_id, actor_id=user.id, action="project.created", entity_type="project",
        entity_id=project.id, project_id=project.id, diff={"name": project.name, "key": project.key},
    )
    return _out(project, ALL_PERMISSIONS, 0)


@router.get("/{project_id}", response_model=ProjectOut)
async def get_project(
    project: Project = Depends(require("project.view")),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ProjectOut:
    perms = await effective_permissions(db, user, project.id) or []
    return _out(project, perms, await _member_count(db, project.id))


@router.patch("/{project_id}", response_model=ProjectOut)
async def update_project(
    body: ProjectUpdate,
    project: Project = Depends(require("project.edit")),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ProjectOut:
    data = body.model_dump(exclude_unset=True, exclude_none=True)
    if "key" in data and data["key"] != project.key:
        await _ensure_key_free(db, data["key"], exclude=project.id)
    diff = changes({k: getattr(project, k) for k in data}, data)
    for field, value in data.items():
        setattr(project, field, value)
    if diff:
        await log_activity(
            db, org_id=user.org_id, actor_id=user.id, action="project.updated", entity_type="project",
            entity_id=project.id, project_id=project.id, diff=diff,
        )
    await db.flush()
    await db.refresh(project)
    perms = await effective_permissions(db, user, project.id) or []
    return _out(project, perms, await _member_count(db, project.id))


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(
    project: Project = Depends(require("project.delete")),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    # Soft delete: the row stays for the recycle bin (restore arrives in Phase 2).
    project.deleted_at = datetime.now(UTC)
    await log_activity(
        db, org_id=user.org_id, actor_id=user.id, action="project.deleted", entity_type="project",
        entity_id=project.id, project_id=project.id, diff={"name": project.name},
    )


# ------------------------------------------------------------------ members
async def _members(db: AsyncSession, project_id: uuid.UUID) -> list[MemberOut]:
    result = await db.execute(
        select(User, Role)
        .join(ProjectMember, ProjectMember.user_id == User.id)
        .join(Role, Role.id == ProjectMember.role_id)
        .where(ProjectMember.project_id == project_id)
        .order_by(User.name)
    )
    return [
        MemberOut(
            user_id=u.id, name=u.name, email=u.email, initials=u.initials, is_active=u.is_active,
            role_id=r.id, role_name=r.name,
        )
        for u, r in result.all()
    ]


@router.get("/{project_id}/people", response_model=list[ProjectPerson])
async def list_people(
    project: Project = Depends(require("project.view")), db: AsyncSession = Depends(get_db)
) -> list[ProjectPerson]:
    """Members plus administrators, for filters and pickers (admins report issues and act in every project)."""
    rows = (
        await db.scalars(
            select(User)
            .where(
                or_(
                    User.id.in_(select(ProjectMember.user_id).where(ProjectMember.project_id == project.id)),
                    User.is_admin,
                )
            )
            .order_by(func.lower(User.name))
        )
    ).all()
    return [ProjectPerson(user_id=u.id, name=u.name, initials=u.initials, is_active=u.is_active) for u in rows]


@router.get("/{project_id}/members", response_model=list[MemberOut])
async def list_members(
    project: Project = Depends(require("project.view")), db: AsyncSession = Depends(get_db)
) -> list[MemberOut]:
    return await _members(db, project.id)


@router.put("/{project_id}/members", response_model=list[MemberOut])
async def set_members(
    body: MembersPut,
    project: Project = Depends(require("project.edit")),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[MemberOut]:
    desired: dict[uuid.UUID, uuid.UUID] = {}
    for m in body.members:
        if m.user_id in desired:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "A user can have only one role per project")
        desired[m.user_id] = m.role_id

    users = {u.id: u for u in (await db.scalars(select(User).where(User.id.in_(list(desired))))).all()}
    if len(users) != len(desired):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown user")
    role_ids = list(set(desired.values()))
    roles = {r.id: r for r in (await db.scalars(select(Role).where(Role.id.in_(role_ids)))).all()}
    if len(roles) != len(set(desired.values())):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown role")

    current = {
        pm.user_id: pm
        for pm in (await db.scalars(select(ProjectMember).where(ProjectMember.project_id == project.id))).all()
    }
    all_role_names = {r.id: r.name for r in (await db.scalars(select(Role))).all()}

    async def log(action: str, member_id: uuid.UUID, diff: dict) -> None:
        await log_activity(
            db, org_id=user.org_id, actor_id=user.id, action=action, entity_type="user",
            entity_id=member_id, project_id=project.id, diff=diff,
        )

    removed = [uid for uid in current if uid not in desired]
    if removed:
        names = {u.id: u.name for u in (await db.scalars(select(User).where(User.id.in_(removed)))).all()}
        await db.execute(
            delete(ProjectMember).where(ProjectMember.project_id == project.id, ProjectMember.user_id.in_(removed))
        )
        for uid in removed:
            await log("member.removed", uid, {"user": names.get(uid), "role": all_role_names.get(current[uid].role_id)})

    for uid, role_id in desired.items():
        existing = current.get(uid)
        if existing is None:
            db.add(ProjectMember(org_id=user.org_id, project_id=project.id, user_id=uid, role_id=role_id))
            await log("member.added", uid, {"user": users[uid].name, "role": roles[role_id].name})
        elif existing.role_id != role_id:
            old = all_role_names.get(existing.role_id)
            existing.role_id = role_id
            await log("member.role_changed", uid, {"user": users[uid].name, "role": {"from": old, "to": roles[role_id].name}})

    await db.flush()
    return await _members(db, project.id)


# ------------------------------------------------------------------ activity
@router.get("/{project_id}/activity", response_model=list[ActivityOut])
async def project_activity(
    project: Project = Depends(require("project.view")),
    db: AsyncSession = Depends(get_db),
    limit: int = Query(50, ge=1, le=200),
    before: datetime | None = Query(None, description="Return events older than this timestamp"),
    actor_id: uuid.UUID | None = None,
    entity_type: list[str] = Query(default_factory=list, description="Kinds of item, e.g. test_case, test_run"),
    since: datetime | None = None,
    until: datetime | None = None,
) -> list[ActivityOut]:
    query = (
        select(ActivityLog, User.name)
        .outerjoin(User, User.id == ActivityLog.actor_id)
        .where(ActivityLog.project_id == project.id)
        .order_by(ActivityLog.at.desc())
        .limit(limit)
    )
    if before:
        query = query.where(ActivityLog.at < before)
    if actor_id:
        query = query.where(ActivityLog.actor_id == actor_id)
    if entity_type:
        query = query.where(ActivityLog.entity_type.in_(entity_type[:20]))
    if since:
        query = query.where(ActivityLog.at >= since)
    if until:
        query = query.where(ActivityLog.at < until)
    result = await db.execute(query)
    return [
        ActivityOut(
            id=a.id, at=a.at, action=a.action, entity_type=a.entity_type, entity_id=a.entity_id,
            actor_id=a.actor_id, actor_name=name, diff=a.diff,
        )
        for a, name in result.all()
    ]
