"""Search across every project the person can see (the Ctrl K box and Claude's search tool).

Each kind of item is searched only in projects where the person may see that kind: cases need
Test cases › View, runs and plans Test runs › View, issues Issues › View, requirements
Requirements › View. A query that looks like a key (MM-12, MM-R3, MM-I4, MM-Q2, MM-P1) finds
exactly that item first.
"""

import re
import uuid
from collections.abc import Callable
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cases import case_key
from app.core.permissions import projects_with_permissions
from app.core.runs import run_key
from app.core.tenancy import get_current_user, get_db
from app.core.tracking import issue_key, plan_key, requirement_key
from app.models import Issue, Project, Requirement, Section, TestCase, TestPlan, TestRun, TestSuite, User

router = APIRouter(tags=["search"])

Kind = Literal["case", "run", "plan", "issue", "requirement", "project"]
KEY_RE = re.compile(r"^([A-Za-z][A-Za-z0-9]{1,9})-([RIPQripq]?)(\d{1,9})$")
MIN_LENGTH = 2


class SearchItem(BaseModel):
    kind: Kind
    id: uuid.UUID
    key: str
    title: str
    project_id: uuid.UUID
    project_key: str
    path: str  # where the web app opens it


class SearchGroup(BaseModel):
    kind: Kind
    items: list[SearchItem]


class SearchOut(BaseModel):
    query: str
    groups: list[SearchGroup]


def _like(term: str) -> str:
    """ILIKE pattern for the literal text (Postgres escapes with a backslash by default)."""
    escaped = term.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
    return f"%{escaped}%"


@router.get("/search", response_model=SearchOut)
async def search(
    q: str = Query("", max_length=200),
    limit: int = Query(5, ge=1, le=20),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SearchOut:
    term = q.strip()
    if len(term) < MIN_LENGTH:
        return SearchOut(query=term, groups=[])
    projects = await projects_with_permissions(db, user)
    by_id = {p.id: p for p, _ in projects}

    def allowed(permission: str) -> list[uuid.UUID]:
        return [p.id for p, perms in projects if permission in perms]

    key = KEY_RE.match(term)
    key_kind = key.group(2).upper() if key else None
    key_project = next((p.id for p, _ in projects if key and p.key.upper() == key.group(1).upper()), None)
    key_number = int(key.group(3)) if key else None
    like = _like(term)
    lower = term.lower()

    async def run_query(
        kind: Kind, model, permission: str, letter: str, text_cols: list, exact_cols: list,
        label: Callable[[Any], str], make_key: Callable[[str, int], str], path: Callable[[Any], str],
        joins: Callable | None = None,
    ) -> SearchGroup | None:
        project_ids = allowed(permission)
        if not project_ids:
            return None
        conditions = [col.ilike(like) for col in text_cols] + [func.lower(col) == lower for col in exact_cols]
        is_key = None
        if key_kind == letter and key_project in project_ids:
            is_key = (model.project_id == key_project) & (model.number == key_number)
            conditions.append(is_key)
        query = select(model).where(model.project_id.in_(project_ids), model.deleted_at.is_(None), or_(*conditions))
        if joins is not None:
            query = joins(query)
        order = [model.number.desc()]
        if is_key is not None:
            order.insert(0, is_key.desc())
        rows = (await db.scalars(query.order_by(*order).limit(limit))).all()
        if not rows:
            return None
        items = []
        for row in rows:
            project = by_id[row.project_id]
            items.append(SearchItem(
                kind=kind, id=row.id, key=make_key(project.key, row.number), title=label(row),
                project_id=project.id, project_key=project.key, path=path(row),
            ))
        return SearchGroup(kind=kind, items=items)

    def live_tree(query):
        return (
            query.join(Section, Section.id == TestCase.section_id)
            .join(TestSuite, TestSuite.id == Section.suite_id)
            .where(Section.deleted_at.is_(None), TestSuite.deleted_at.is_(None))
        )

    groups = [
        await run_query(
            "case", TestCase, "test_case.view", "", [TestCase.title],
            [TestCase.external_id, TestCase.automation_id, TestCase.user_story],
            lambda c: c.title, case_key, lambda c: f"/projects/{c.project_id}/cases?case={c.id}", live_tree,
        ),
        await run_query(
            "run", TestRun, "test_run.view", "R", [TestRun.name], [],
            lambda r: r.name, run_key, lambda r: f"/projects/{r.project_id}/runs/{r.id}",
        ),
        await run_query(
            "plan", TestPlan, "test_run.view", "P", [TestPlan.name], [],
            lambda p: p.name, plan_key, lambda p: f"/projects/{p.project_id}/plans/{p.id}",
        ),
        await run_query(
            "issue", Issue, "issue.view", "I", [Issue.title], [],
            lambda i: i.title, issue_key, lambda i: f"/projects/{i.project_id}/issues?issue={i.id}",
        ),
        await run_query(
            "requirement", Requirement, "requirement.view", "Q", [Requirement.name], [Requirement.external_id],
            lambda r: r.name, requirement_key,
            lambda r: f"/projects/{r.project_id}/requirements?requirement={r.id}",
        ),
    ]
    matched = [p for p, _ in projects if lower in p.name.lower() or lower == p.key.lower()][:limit]
    if matched:
        groups.append(SearchGroup(kind="project", items=[
            SearchItem(kind="project", id=p.id, key=p.key, title=p.name, project_id=p.id, project_key=p.key,
                       path=f"/projects/{p.id}")
            for p in matched
        ]))
    return SearchOut(query=term, groups=[g for g in groups if g is not None])
