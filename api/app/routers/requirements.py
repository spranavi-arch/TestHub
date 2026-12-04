"""Requirements: what the product must do, linked to the test cases that check it.

A requirement's status is derived from the latest result of each linked case (core/tracking.py:
requirement_status). Requirements › View to see, Edit to create, change and link, Delete to delete.
"""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import delete, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.activity import log_activity
from app.core.cases import case_key
from app.core.keys import next_number
from app.core.permissions import Access, load_for, require_access
from app.core.richtext import clean_html
from app.core.runs import statuses_by_id
from app.core.tenancy import get_current_user, get_db
from app.core.text_search import html_text, key_number, like
from app.core.tracking import linked_cases, requirement_key, requirement_status
from app.models import Requirement, RequirementCase, TestCase, User
from app.routers.cases import case_trends
from app.schemas.tracking import (
    RequirementCase as RequirementCaseOut,
)
from app.schemas.tracking import (
    RequirementCases,
    RequirementCreate,
    RequirementDetail,
    RequirementOut,
    RequirementUpdate,
)

router = APIRouter(tags=["requirements"])


async def _requirement(db: AsyncSession, requirement_id: uuid.UUID):
    r = await db.scalar(select(Requirement).where(Requirement.id == requirement_id, Requirement.deleted_at.is_(None)))
    return (r, r.project_id) if r else None


async def load_requirement(db, user, requirement_id, permission) -> tuple[Requirement, Access]:
    return await load_for(db, user, _requirement, requirement_id, permission, "Requirement not found")


def _clean_tags(tags: list[str]) -> list[str]:
    out: list[str] = []
    for t in tags:
        if t.lower() not in {x.lower() for x in out}:
            out.append(t)
    return out


async def _check_external_id(db: AsyncSession, project_id: uuid.UUID, external_id: str | None, exclude: uuid.UUID | None = None) -> None:
    if not external_id:
        return
    query = select(Requirement.number).where(
        Requirement.project_id == project_id,
        Requirement.deleted_at.is_(None),
        func.lower(Requirement.external_id) == external_id.lower(),
    )
    if exclude:
        query = query.where(Requirement.id != exclude)
    if await db.scalar(query) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Another requirement already uses the External ID {external_id}")


async def statuses_for(
    db: AsyncSession, links: dict[uuid.UUID, dict[uuid.UUID, str]]
) -> tuple[dict[uuid.UUID, str], dict[uuid.UUID, list[uuid.UUID]]]:
    """(requirement id -> derived status, case id -> trend) for the given links."""
    case_ids = list({c for cases in links.values() for c in cases})
    trends = await case_trends(db, case_ids)
    statuses = await statuses_by_id(db)

    def latest_key(case_id: uuid.UUID) -> str | None:
        trend = trends.get(case_id)
        return statuses[trend[-1]].system_key if trend and trend[-1] in statuses else None

    return {rid: requirement_status(latest_key(c) for c in cases) for rid, cases in links.items()}, trends


def _out(r: Requirement, project_key: str, derived: str, count: int) -> RequirementOut:
    return RequirementOut(
        id=r.id, key=requirement_key(project_key, r.number), number=r.number, project_id=r.project_id, name=r.name,
        external_id=r.external_id, tags=list(r.tags or []), status=derived, case_count=count,
        created_at=r.created_at, updated_at=r.updated_at,
    )


async def _detail(db: AsyncSession, r: Requirement, access: Access) -> RequirementDetail:
    await db.flush()
    await db.refresh(r)
    links = await linked_cases(db, r.project_id, access.project.key, [r])
    derived, trends = await statuses_for(db, links)
    cases: list[RequirementCaseOut] = []
    if links[r.id]:
        rows = (
            await db.execute(
                select(TestCase.id, TestCase.number, TestCase.title, TestCase.priority)
                .where(TestCase.id.in_(list(links[r.id])))
                .order_by(TestCase.number)
            )
        ).all()
        for cid, number, title, priority in rows:
            trend = trends.get(cid, [])
            cases.append(
                RequirementCaseOut(
                    id=cid, key=case_key(access.project.key, number), title=title, priority=priority,
                    via=links[r.id][cid], status_id=trend[-1] if trend else None, trend=trend,
                )
            )
    creator = await db.scalar(select(User.name).where(User.id == r.created_by)) if r.created_by else None
    return RequirementDetail(
        **_out(r, access.project.key, derived[r.id], len(cases)).model_dump(),
        description=r.description, created_by_name=creator, cases=cases,
    )


async def _log(db, user, project_id, action, r: Requirement, diff=None):
    await log_activity(
        db, org_id=user.org_id, actor_id=user.id, action=action, entity_type="requirement", entity_id=r.id,
        project_id=project_id, diff={"number": r.number, "name": r.name} | (diff or {}),
    )


@router.get("/projects/{project_id}/requirements", response_model=list[RequirementOut])
async def list_requirements(
    q: str | None = Query(default=None, max_length=200),
    tag: list[str] = Query(default=[], description="Every chosen tag must match"),
    uncovered: bool = Query(default=False, description="Only requirements with no linked test cases"),
    access: Access = Depends(require_access("requirement.view")),
    db: AsyncSession = Depends(get_db),
) -> list[RequirementOut]:
    query = select(Requirement).where(Requirement.project_id == access.project.id, Requirement.deleted_at.is_(None))
    if q and q.strip():
        term = q.strip()
        number = key_number(term, access.project.key, "Q")
        conditions = [
            Requirement.name.ilike(like(term)),
            html_text(Requirement.description).ilike(like(term)),
            func.lower(Requirement.external_id) == term.lower(),
        ]
        if number is not None:
            conditions.append(Requirement.number == number)
        query = query.where(or_(*conditions))
    for i, t in enumerate(tag):  # every chosen tag must match, ignoring case
        query = query.where(
            text(f"EXISTS (SELECT 1 FROM unnest(requirements.tags) AS t(tag) WHERE lower(t.tag) = :tag{i})").bindparams(
                **{f"tag{i}": t.strip().lower()}
            )
        )
    reqs = list((await db.scalars(query.order_by(Requirement.number.desc()))).all())
    links = await linked_cases(db, access.project.id, access.project.key, reqs)
    if uncovered:
        reqs = [r for r in reqs if not links[r.id]]
    derived, _ = await statuses_for(db, links)
    return [_out(r, access.project.key, derived[r.id], len(links[r.id])) for r in reqs]


@router.post("/projects/{project_id}/requirements", response_model=RequirementDetail, status_code=status.HTTP_201_CREATED)
async def create_requirement(
    body: RequirementCreate,
    access: Access = Depends(require_access("requirement.edit")),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> RequirementDetail:
    await _check_external_id(db, access.project.id, body.external_id)
    r = Requirement(
        id=uuid.uuid4(), org_id=user.org_id, project_id=access.project.id,
        number=await next_number(db, user.org_id, "requirement", scope_id=access.project.id),
        name=body.name, description=clean_html(body.description), external_id=body.external_id,
        tags=_clean_tags(body.tags), created_by=user.id,
    )
    db.add(r)
    await db.flush()
    await _log(db, user, access.project.id, "requirement.created", r)
    return await _detail(db, r, access)


@router.get("/requirements/{requirement_id}", response_model=RequirementDetail)
async def get_requirement(
    requirement_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> RequirementDetail:
    r, access = await load_requirement(db, user, requirement_id, "requirement.view")
    return await _detail(db, r, access)


@router.patch("/requirements/{requirement_id}", response_model=RequirementDetail)
async def update_requirement(
    requirement_id: uuid.UUID, body: RequirementUpdate, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> RequirementDetail:
    r, access = await load_requirement(db, user, requirement_id, "requirement.edit")
    data = body.model_dump(exclude_unset=True)
    for f in ("name", "description", "tags"):
        if f in data and data[f] is None:
            data.pop(f)
    if "description" in data:
        data["description"] = clean_html(data["description"])
    if "tags" in data:
        data["tags"] = _clean_tags(data["tags"])
    if "external_id" in data and (data["external_id"] or "").lower() != (r.external_id or "").lower():
        await _check_external_id(db, r.project_id, data["external_id"], exclude=r.id)
    changed = sorted(k for k, v in data.items() if (list(getattr(r, k) or []) if k == "tags" else getattr(r, k)) != v)
    for k in changed:
        setattr(r, k, data[k])
    if changed:
        r.updated_at = datetime.now(UTC)
        await _log(db, user, r.project_id, "requirement.updated", r, {"fields": changed})
    return await _detail(db, r, access)


@router.delete("/requirements/{requirement_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_requirement(
    requirement_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> Response:
    r, _ = await load_requirement(db, user, requirement_id, "requirement.delete")
    r.deleted_at = datetime.now(UTC)
    await _log(db, user, r.project_id, "requirement.deleted", r)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/requirements/{requirement_id}/cases", response_model=RequirementDetail)
async def set_cases(
    requirement_id: uuid.UUID, body: RequirementCases, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> RequirementDetail:
    """Set the explicitly linked cases. Cases linked through their References stay linked."""
    r, access = await load_requirement(db, user, requirement_id, "requirement.edit")
    wanted = set(body.case_ids)
    found = set(
        (
            await db.scalars(
                select(TestCase.id).where(
                    TestCase.id.in_(wanted), TestCase.project_id == r.project_id, TestCase.deleted_at.is_(None)
                )
            )
        ).all()
    )
    if found != wanted:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Some of the chosen test cases were not found")
    current = set(
        (await db.scalars(select(RequirementCase.case_id).where(RequirementCase.requirement_id == r.id))).all()
    )
    if current - wanted:
        await db.execute(
            delete(RequirementCase).where(
                RequirementCase.requirement_id == r.id, RequirementCase.case_id.in_(current - wanted)
            )
        )
    db.add_all(RequirementCase(requirement_id=r.id, case_id=c, org_id=user.org_id) for c in wanted - current)
    if wanted != current:
        await _log(
            db, user, r.project_id, "requirement.cases_changed", r,
            {"added": len(wanted - current), "removed": len(current - wanted)},
        )
    return await _detail(db, r, access)
