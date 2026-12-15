"""Shared rules for test runs and results (PLAN §4, rules 1, 2, 6, 7, 8, 9)."""

import uuid

from fastapi import HTTPException, status
from sqlalchemy import insert, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import effective_permissions
from app.models import Result, ResultStatus, RunCase, Section, TestCase, TestCaseVersion, TestRun, TestSuite, User
from app.schemas.runs import Selection


def run_key(project_key: str, number: int) -> str:
    return f"{project_key}-R{number}"


def ensure_unlocked(run: TestRun) -> None:
    """Rule 8: a locked run refuses every write until it is unlocked."""
    if run.is_locked:
        raise HTTPException(status.HTTP_409_CONFLICT, "This test run is locked. Unlock it to make changes.")


async def statuses_by_id(db: AsyncSession) -> dict[uuid.UUID, ResultStatus]:
    return {s.id: s for s in (await db.scalars(select(ResultStatus))).all()}


async def untested_status_id(db: AsyncSession) -> uuid.UUID:
    found = await db.scalar(select(ResultStatus.id).where(ResultStatus.system_key == "untested"))
    if found is None:
        raise RuntimeError("Organization has no Untested status")
    return found


async def result_status(db: AsyncSession, status_id: uuid.UUID) -> ResultStatus:
    """A status that can be recorded as a result: active, and not Untested."""
    s = await db.scalar(select(ResultStatus).where(ResultStatus.id == status_id, ResultStatus.is_active))
    if s is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown result status")
    if s.system_key == "untested":
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Untested can't be recorded as a result")
    return s


async def resolve_selection(db: AsyncSession, project_id: uuid.UUID, selection: Selection) -> list[tuple[uuid.UUID, uuid.UUID]]:
    """Rule 1: the cases a selection means *right now*, as (case id, latest version id), in tree order.
    The result is stored as a snapshot; later cases never join on their own."""
    query = (
        select(TestCase.id, TestCaseVersion.id)
        .join(Section, Section.id == TestCase.section_id)
        .join(TestSuite, TestSuite.id == Section.suite_id)
        .join(
            TestCaseVersion,
            (TestCaseVersion.case_id == TestCase.id) & (TestCaseVersion.version_no == TestCase.version_no),
        )
        .where(TestCase.project_id == project_id, TestCase.deleted_at.is_(None))
        .order_by(TestSuite.position, Section.position, TestCase.position, TestCase.number)
    )
    if selection.mode == "filter":
        f = selection.filter
        if f.suite_ids or f.section_ids:
            query = query.where(or_(Section.suite_id.in_(f.suite_ids), TestCase.section_id.in_(f.section_ids)))
        if f.type_ids:
            query = query.where(TestCase.type_id.in_(f.type_ids))
        if f.priorities:
            query = query.where(TestCase.priority.in_(f.priorities))
    elif selection.mode == "manual":
        query = query.where(TestCase.id.in_(selection.case_ids))
    rows = [(c, v) for c, v in (await db.execute(query)).all()]
    if selection.mode == "manual" and len(rows) != len(set(selection.case_ids)):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Some of the chosen test cases were not found")
    return rows


async def check_assignee(db: AsyncSession, project_id: uuid.UUID, user_id: uuid.UUID | None) -> None:
    """Cases can be assigned to anyone who can see test runs in the project."""
    if user_id is None:
        return
    assignee = await db.get(User, user_id)
    perms = await effective_permissions(db, assignee, project_id) if assignee and assignee.is_active else None
    if not perms or "test_run.view" not in perms:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "That person can't be assigned in this project")


async def insert_run_cases(db: AsyncSession, rows: list[dict]) -> None:
    """Add a new run's cases in bulk. Creating them one object at a time took ~4 s for a
    20,000-case run in the load test (5D-L)."""
    for i in range(0, len(rows), 5_000):
        await db.execute(insert(RunCase), rows[i:i + 5_000])


async def refresh_statuses_after_results(db: AsyncSession, run_cases: list[RunCase]) -> None:
    """refresh_status for many run cases that all have results, in one statement (bulk results:
    one query per case took over a second for 500 cases in the load test)."""
    if not run_cases:
        return
    latest = (
        select(Result.run_case_id, Result.status_id, Result.created_at)
        .where(Result.run_case_id.in_([rc.id for rc in run_cases]))
        .distinct(Result.run_case_id)
        .order_by(Result.run_case_id, Result.created_at.desc(), Result.id.desc())
        .subquery()
    )
    await db.execute(
        update(RunCase)
        .where(RunCase.id == latest.c.run_case_id)
        .values(status_id=latest.c.status_id, last_result_at=latest.c.created_at)
        .execution_options(synchronize_session=False)
    )
    for rc in run_cases:
        db.expire(rc, ["status_id", "last_result_at"])


async def refresh_status(db: AsyncSession, run_case: RunCase) -> None:
    """The latest result decides a run case's status; with no results it is Untested."""
    latest = (
        await db.execute(
            select(Result.status_id, Result.created_at)
            .where(Result.run_case_id == run_case.id)
            .order_by(Result.created_at.desc(), Result.id.desc())
            .limit(1)
        )
    ).first()
    if latest:
        run_case.status_id, run_case.last_result_at = latest
    else:
        run_case.status_id, run_case.last_result_at = await untested_status_id(db), None
