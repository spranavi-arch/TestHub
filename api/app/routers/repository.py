"""Suites and sections: the folders of the test case repository."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.activity import changes, log_activity
from app.core.permissions import Access, load_for, require_access
from app.core.tenancy import get_current_user, get_db
from app.models import Section, TestCase, TestCaseType, TestSuite, User
from app.schemas.repository import (
    CaseTypeOut,
    ReorderIn,
    SectionCreate,
    SectionOut,
    SectionUpdate,
    SuiteCreate,
    SuiteOut,
    SuiteUpdate,
)

router = APIRouter(tags=["repository"])


# ------------------------------------------------------------------ loaders
async def _suite(db: AsyncSession, suite_id: uuid.UUID):
    s = await db.scalar(select(TestSuite).where(TestSuite.id == suite_id, TestSuite.deleted_at.is_(None)))
    return (s, s.project_id) if s else None


async def _section(db: AsyncSession, section_id: uuid.UUID):
    s = await db.scalar(select(Section).where(Section.id == section_id, Section.deleted_at.is_(None)))
    return (s, s.project_id) if s else None


async def load_suite(db, user, suite_id, permission) -> tuple[TestSuite, Access]:
    return await load_for(db, user, _suite, suite_id, permission, "Suite not found")


async def load_section(db, user, section_id, permission) -> tuple[Section, Access]:
    return await load_for(db, user, _section, section_id, permission, "Section not found")


async def _next_position(db: AsyncSession, column, *where) -> int:
    return int(await db.scalar(select(func.coalesce(func.max(column), 0)).where(*where)) or 0) + 1


async def _log(db, user, access: Access, action: str, entity_type: str, entity_id, diff=None):
    await log_activity(
        db, org_id=user.org_id, actor_id=user.id, action=action, entity_type=entity_type,
        entity_id=entity_id, project_id=access.project.id, diff=diff or {},
    )


# ------------------------------------------------------------------ tree
async def build_tree(db: AsyncSession, project_id: uuid.UUID) -> list[SuiteOut]:
    suites = (
        await db.scalars(
            select(TestSuite)
            .where(TestSuite.project_id == project_id, TestSuite.deleted_at.is_(None))
            .order_by(TestSuite.position, TestSuite.created_at)
        )
    ).all()
    sections = (
        await db.scalars(
            select(Section)
            .where(Section.project_id == project_id, Section.deleted_at.is_(None))
            .order_by(Section.position, Section.created_at)
        )
    ).all()
    counts = dict(
        (
            await db.execute(
                select(TestCase.section_id, func.count())
                .where(TestCase.project_id == project_id, TestCase.deleted_at.is_(None))
                .group_by(TestCase.section_id)
            )
        ).all()
    )
    out = {s.id: SuiteOut.model_validate(s) for s in suites}
    for sec in sections:
        suite = out.get(sec.suite_id)
        if suite is None:
            continue
        item = SectionOut.model_validate(sec)
        item.case_count = counts.get(sec.id, 0)
        suite.sections.append(item)
        suite.case_count += item.case_count
    return list(out.values())


@router.get("/projects/{project_id}/suites", response_model=list[SuiteOut])
async def list_suites(
    access: Access = Depends(require_access("test_case.view")), db: AsyncSession = Depends(get_db)
) -> list[SuiteOut]:
    return await build_tree(db, access.project.id)


@router.get("/case-types", response_model=list[CaseTypeOut])
async def list_case_types(
    _: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> list[TestCaseType]:
    return list(
        (
            await db.scalars(select(TestCaseType).where(TestCaseType.is_active).order_by(TestCaseType.position))
        ).all()
    )


# ------------------------------------------------------------------ suites
@router.post("/projects/{project_id}/suites", response_model=SuiteOut, status_code=status.HTTP_201_CREATED)
async def create_suite(
    body: SuiteCreate,
    access: Access = Depends(require_access("test_case.edit")),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SuiteOut:
    suite = TestSuite(
        org_id=user.org_id, project_id=access.project.id, name=body.name, description=body.description,
        position=await _next_position(
            db, TestSuite.position, TestSuite.project_id == access.project.id, TestSuite.deleted_at.is_(None)
        ),
        created_by=user.id,
    )
    db.add(suite)
    await db.flush()
    await _log(db, user, access, "suite.created", "suite", suite.id, {"name": suite.name})
    return SuiteOut.model_validate(suite)


@router.patch("/suites/{suite_id}", response_model=SuiteOut)
async def update_suite(
    suite_id: uuid.UUID,
    body: SuiteUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SuiteOut:
    suite, access = await load_suite(db, user, suite_id, "test_case.edit")
    data = body.model_dump(exclude_unset=True, exclude_none=True)
    diff = changes({k: getattr(suite, k) for k in data}, data)
    for k, v in data.items():
        setattr(suite, k, v)
    if diff:
        await _log(db, user, access, "suite.updated", "suite", suite.id, diff)
    await db.flush()
    tree = await build_tree(db, access.project.id)
    return next(s for s in tree if s.id == suite.id)


@router.delete("/suites/{suite_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_suite(
    suite_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> None:
    suite, access = await load_suite(db, user, suite_id, "test_case.delete")
    now, batch = datetime.now(UTC), uuid.uuid4()
    section_ids = select(Section.id).where(Section.suite_id == suite.id, Section.deleted_at.is_(None))
    cases = await db.execute(
        update(TestCase)
        .where(TestCase.section_id.in_(section_ids), TestCase.deleted_at.is_(None))
        .values(deleted_at=now, deleted_batch=batch)
    )
    await db.execute(
        update(Section)
        .where(Section.suite_id == suite.id, Section.deleted_at.is_(None))
        .values(deleted_at=now, deleted_batch=batch)
    )
    suite.deleted_at, suite.deleted_batch = now, batch
    await _log(db, user, access, "suite.deleted", "suite", suite.id, {"name": suite.name, "cases": cases.rowcount})


@router.post("/projects/{project_id}/suites/reorder", status_code=status.HTTP_204_NO_CONTENT)
async def reorder_suites(
    body: ReorderIn,
    access: Access = Depends(require_access("test_case.edit")),
    db: AsyncSession = Depends(get_db),
) -> None:
    await _reorder(db, TestSuite, body.ids, TestSuite.project_id == access.project.id)


async def _reorder(db: AsyncSession, model, ids: list[uuid.UUID], scope) -> None:
    """Positions follow the given order. The list must hold exactly the live rows in scope."""
    live = set((await db.scalars(select(model.id).where(scope, model.deleted_at.is_(None)))).all())
    if set(ids) != live or len(ids) != len(live):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The list must contain every item exactly once")
    for position, item_id in enumerate(ids, start=1):
        await db.execute(update(model).where(model.id == item_id).values(position=position))


# ------------------------------------------------------------------ sections
@router.post("/suites/{suite_id}/sections", response_model=SectionOut, status_code=status.HTTP_201_CREATED)
async def create_section(
    suite_id: uuid.UUID,
    body: SectionCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SectionOut:
    suite, access = await load_suite(db, user, suite_id, "test_case.edit")
    section = Section(
        org_id=user.org_id, project_id=suite.project_id, suite_id=suite.id, name=body.name,
        description=body.description,
        position=await _next_position(db, Section.position, Section.suite_id == suite.id, Section.deleted_at.is_(None)),
        created_by=user.id,
    )
    db.add(section)
    await db.flush()
    await _log(db, user, access, "section.created", "section", section.id, {"name": section.name, "suite": suite.name})
    return SectionOut.model_validate(section)


@router.patch("/sections/{section_id}", response_model=SectionOut)
async def update_section(
    section_id: uuid.UUID,
    body: SectionUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SectionOut:
    section, access = await load_section(db, user, section_id, "test_case.edit")
    data = body.model_dump(exclude_unset=True, exclude_none=True)
    target_suite_id = data.pop("suite_id", section.suite_id)
    diff = changes({k: getattr(section, k) for k in data}, data)
    if target_suite_id != section.suite_id:
        target, _ = await load_suite(db, user, target_suite_id, "test_case.edit")
        if target.project_id != section.project_id:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Sections can only move within a project")
        section.position = await _next_position(
            db, Section.position, Section.suite_id == target.id, Section.deleted_at.is_(None)
        )
        section.suite_id = target.id
        diff["suite"] = {"to": target.name}
    for k, v in data.items():
        setattr(section, k, v)
    if diff:
        await _log(db, user, access, "section.updated", "section", section.id, diff)
    await db.flush()
    out = SectionOut.model_validate(section)
    out.case_count = await db.scalar(
        select(func.count()).select_from(TestCase).where(TestCase.section_id == section.id, TestCase.deleted_at.is_(None))
    ) or 0
    return out


@router.delete("/sections/{section_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_section(
    section_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> None:
    section, access = await load_section(db, user, section_id, "test_case.delete")
    now, batch = datetime.now(UTC), uuid.uuid4()
    cases = await db.execute(
        update(TestCase)
        .where(TestCase.section_id == section.id, TestCase.deleted_at.is_(None))
        .values(deleted_at=now, deleted_batch=batch)
    )
    section.deleted_at, section.deleted_batch = now, batch
    await _log(db, user, access, "section.deleted", "section", section.id, {"name": section.name, "cases": cases.rowcount})


@router.post("/suites/{suite_id}/sections/reorder", status_code=status.HTTP_204_NO_CONTENT)
async def reorder_sections(
    suite_id: uuid.UUID, body: ReorderIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> None:
    suite, _ = await load_suite(db, user, suite_id, "test_case.edit")
    await _reorder(db, Section, body.ids, Section.suite_id == suite.id)
