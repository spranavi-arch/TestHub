"""Permission catalog and the `require("area.action")` route dependency.

A user gets ONE role per project. Org administrators (users.is_admin) pass every check.
A non-member gets 404 (the project's existence isn't revealed); a member without the
permission gets 403.
"""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TypeVar

from fastapi import Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import get_current_user, get_db
from app.models import Project, ProjectMember, Role, User

T = TypeVar("T")

AREAS = ["project", "test_case", "test_run", "dashboard", "issue", "requirement", "report"]
ACTIONS = ["view", "edit", "delete"]
# Reports (4F) are created and downloaded, never edited: only View exists there.
VIEW_ONLY_AREAS = {"report"}
ALL_PERMISSIONS = [
    f"{area}.{action}" for area in AREAS for action in ACTIONS if action == "view" or area not in VIEW_ONLY_AREAS
]
# Names an older catalog had; dropped quietly when a role is saved.
RETIRED_PERMISSIONS = {"report.edit", "report.delete"}
# A permission that needs another to make sense: reports show dashboard numbers.
IMPLIES = {"report.view": "dashboard.view"}

# Roles seeded for every new organization.
# Testers can report bugs (Issues › View and Edit), added in Phase 2B.
TESTER_PERMISSIONS = ["project.view", "test_case.view", "test_run.view", "issue.view", "issue.edit"]
# Reports are admin-only by default (4F): Lead gets View and Edit everywhere else.
LEAD_PERMISSIONS = [
    f"{area}.{action}" for area in AREAS if area not in VIEW_ONLY_AREAS for action in ("view", "edit")
]
SEED_ROLES = {"Tester": TESTER_PERMISSIONS, "Lead": LEAD_PERMISSIONS}


def validate_permissions(perms: list[str]) -> list[str]:
    perms = [p for p in perms if p not in RETIRED_PERMISSIONS]
    unknown = sorted(set(perms) - set(ALL_PERMISSIONS))
    if unknown:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Unknown permissions: {', '.join(unknown)}")
    wanted = set(perms)
    # Editing or deleting in an area means you can see it: add the area's View.
    wanted |= {f"{p.split('.')[0]}.view" for p in perms if not p.endswith(".view")}
    wanted |= {IMPLIES[p] for p in wanted if p in IMPLIES}
    # Keep catalog order; drop duplicates.
    return [p for p in ALL_PERMISSIONS if p in wanted]


async def get_live_project(db: AsyncSession, project_id: uuid.UUID) -> Project:
    project = await db.scalar(select(Project).where(Project.id == project_id, Project.deleted_at.is_(None)))
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")
    return project


async def member_permissions(db: AsyncSession, user_id: uuid.UUID, project_id: uuid.UUID) -> list[str] | None:
    """The user's permissions in a project, or None if they are not a member."""
    row = await db.execute(
        select(Role.permissions)
        .join(ProjectMember, ProjectMember.role_id == Role.id)
        .where(ProjectMember.project_id == project_id, ProjectMember.user_id == user_id)
    )
    perms = row.scalar_one_or_none()
    return list(perms) if perms is not None else None


async def projects_with_permissions(db: AsyncSession, user: User) -> list[tuple[Project, list[str]]]:
    """Every live project the user can open, with their permissions there, in project order.
    Explicit org filter, so this is also safe on the owner-role session."""
    live = (Project.org_id == user.org_id, Project.deleted_at.is_(None))
    if user.is_admin:
        rows = (await db.scalars(select(Project).where(*live).order_by(Project.number))).all()
        return [(p, list(ALL_PERMISSIONS)) for p in rows]
    result = await db.execute(
        select(Project, Role.permissions)
        .join(ProjectMember, ProjectMember.project_id == Project.id)
        .join(Role, Role.id == ProjectMember.role_id)
        .where(*live, ProjectMember.user_id == user.id)
        .order_by(Project.number)
    )
    return [(p, list(perms)) for p, perms in result.all()]


async def effective_permissions(db: AsyncSession, user: User, project_id: uuid.UUID) -> list[str] | None:
    if user.is_admin:
        return list(ALL_PERMISSIONS)
    return await member_permissions(db, user.id, project_id)


async def check_project_permission(db: AsyncSession, user: User, project_id: uuid.UUID, permission: str) -> Project:
    if permission not in ALL_PERMISSIONS:
        raise RuntimeError(f"Unknown permission in code: {permission}")
    project = await get_live_project(db, project_id)
    perms = await effective_permissions(db, user, project_id)
    if perms is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")
    if permission not in perms:
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Missing permission: {permission}")
    return project


@dataclass
class Access:
    """What a route needs after an access check: the project and the caller's permissions in it."""

    project: Project
    permissions: list[str]

    def can(self, permission: str) -> bool:
        return permission in self.permissions


async def check_access(db: AsyncSession, user: User, project_id: uuid.UUID, permission: str) -> Access:
    project = await check_project_permission(db, user, project_id, permission)
    perms = await effective_permissions(db, user, project_id) or []
    return Access(project=project, permissions=perms)


def require_access(permission: str):
    """Like require(), for {project_id} paths, but returns Access (project + permissions)."""
    if permission not in ALL_PERMISSIONS:
        raise RuntimeError(f"Unknown permission in code: {permission}")

    async def dependency(
        project_id: uuid.UUID,
        user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db),
    ) -> Access:
        return await check_access(db, user, project_id, permission)

    return dependency


async def load_for(
    db: AsyncSession,
    user: User,
    loader: Callable[[AsyncSession, uuid.UUID], Awaitable[tuple[T, uuid.UUID] | None]],
    obj_id: uuid.UUID,
    permission: str,
    not_found: str,
) -> tuple[T, Access]:
    """For paths like /cases/{id} that carry no project id: load the row (RLS-scoped),
    then check the permission on the project it belongs to. A missing row and a project
    the caller can't see both answer 404, so ids can't be probed."""
    found = await loader(db, obj_id)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, not_found)
    obj, project_id = found
    try:
        access = await check_access(db, user, project_id, permission)
    except HTTPException as exc:
        if exc.status_code == status.HTTP_404_NOT_FOUND:
            raise HTTPException(status.HTTP_404_NOT_FOUND, not_found) from None
        raise
    return obj, access


def require(permission: str):
    """Route dependency for paths with a {project_id} parameter. Returns the Project."""
    if permission not in ALL_PERMISSIONS:
        raise RuntimeError(f"Unknown permission in code: {permission}")

    async def dependency(
        project_id: uuid.UUID,
        user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db),
    ) -> Project:
        return await check_project_permission(db, user, project_id, permission)

    return dependency
