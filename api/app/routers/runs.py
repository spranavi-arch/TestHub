"""Test runs, the cases inside them, and results.

Permissions (rule 4, changed 2026-12-08): with Test Run › View a tester records results only on cases
assigned to them; Test Run › Edit (Leads, admins) records on any case. Creating a run, changing its
selection, assigning and locking need Test Run › Edit; deleting needs Test Run › Delete.
"""

import uuid
from collections import Counter
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import delete, distinct, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.activity import log_activity
from app.core.cases import case_key
from app.core.custom_fields import applicable_fields, clean_values
from app.core.keys import next_number
from app.core.mentions import notify_mentions
from app.core.notify import notify
from app.core.permissions import Access, load_for, require_access
from app.core.richtext import clean_html
from app.core.runs import (
    check_assignee,
    ensure_unlocked,
    refresh_status,
    insert_run_cases,
    refresh_statuses_after_results,
    resolve_selection,
    result_status,
    run_key,
    statuses_by_id,
    untested_status_id,
)
from app.core.tenancy import get_current_user, get_db
from app.core.text_search import key_number, like
from app.core.tracking import create_issue, issue_key, plan_for_new_run, plan_key
from app.models import (
    Attachment,
    Issue,
    Organization,
    ProjectMember,
    Result,
    ResultIssue,
    ResultStatus,
    Role,
    RunCase,
    Section,
    TestCase,
    TestCaseType,
    TestCaseVersion,
    TestPlan,
    TestRun,
    TestSuite,
    User,
)
from app.schemas.attachments import AttachmentOut
from app.schemas.common import make_initials
from app.schemas.repository import Step
from app.schemas.runs import (
    Assign,
    AssigneeOut,
    IssueRef,
    BulkResultIn,
    BulkResultItem,
    BulkResultOut,
    ResultEdit,
    ResultIn,
    ResultOut,
    RunCaseDetail,
    RunCaseOut,
    RunCasePage,
    RunCreate,
    RunOut,
    RunUpdate,
    Selection,
    SelectionPreview,
    StatusCount,
)

router = APIRouter(tags=["test runs"])

Creator = aliased(User)
Locker = aliased(User)
Assignee = aliased(User)


# ------------------------------------------------------------------ loading
async def _run(db: AsyncSession, run_id: uuid.UUID):
    r = await db.scalar(select(TestRun).where(TestRun.id == run_id, TestRun.deleted_at.is_(None)))
    return (r, r.project_id) if r else None


async def load_run(db, user, run_id, permission) -> tuple[TestRun, Access]:
    return await load_for(db, user, _run, run_id, permission, "Test run not found")


async def _run_case(db: AsyncSession, run_case_id: uuid.UUID):
    row = (
        await db.execute(
            select(RunCase, TestRun)
            .join(TestRun, TestRun.id == RunCase.run_id)
            .where(RunCase.id == run_case_id, TestRun.deleted_at.is_(None))
        )
    ).first()
    return ((row[0], row[1]), row[1].project_id) if row else None


async def load_run_case(db, user, run_case_id, permission) -> tuple[RunCase, TestRun, Access]:
    (rc, run), access = await load_for(db, user, _run_case, run_case_id, permission, "Test case not found in this run")
    _need_to_know(access, user, [rc])
    return rc, run, access


NOT_YOURS = "You can record results only on test cases assigned to you. Ask a Lead to assign it to you."


def _may_record(access: Access, user: User, run_cases: list[RunCase]) -> None:
    """Rule 4: testers record results on their own cases; Test Run › Edit records on any case."""
    if access.can("test_run.edit"):
        return
    if any(rc.assignee_id != user.id for rc in run_cases):
        raise HTTPException(status.HTTP_403_FORBIDDEN, NOT_YOURS)


def _need_to_know(access: Access, user: User, run_cases: list[RunCase]) -> None:
    """Rule 6: without Test Case › View, a tester sees and works only on cases assigned to them."""
    if access.can("test_case.view"):
        return
    if any(rc.assignee_id != user.id for rc in run_cases):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Test case not found in this run")


async def _result(db: AsyncSession, result_id: uuid.UUID):
    row = (
        await db.execute(
            select(Result, RunCase, TestRun)
            .join(RunCase, RunCase.id == Result.run_case_id)
            .join(TestRun, TestRun.id == RunCase.run_id)
            .where(Result.id == result_id, TestRun.deleted_at.is_(None))
        )
    ).first()
    return ((row[0], row[1], row[2]), row[2].project_id) if row else None


async def load_result(db, user, result_id) -> tuple[Result, RunCase, TestRun, Access]:
    (result, rc, run), access = await load_for(db, user, _result, result_id, "test_run.view", "Result not found")
    _need_to_know(access, user, [rc])
    if result.created_by != user.id:
        # Rule 3: only the author may change or delete a result, administrators included.
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the person who added a result can change or delete it")
    ensure_unlocked(run)
    return result, rc, run, access


# ------------------------------------------------------------------ run summaries
async def _summaries(db: AsyncSession, runs: list[TestRun], project_key: str) -> list[RunOut]:
    if not runs:
        return []
    ids = [r.id for r in runs]
    statuses = await statuses_by_id(db)
    counts: dict[uuid.UUID, dict[uuid.UUID, int]] = {}
    for run_id, status_id, n in (
        await db.execute(
            select(RunCase.run_id, RunCase.status_id, func.count()).where(RunCase.run_id.in_(ids)).group_by(RunCase.run_id, RunCase.status_id)
        )
    ).all():
        counts.setdefault(run_id, {})[status_id] = n
    assignees = dict(
        (
            await db.execute(
                select(RunCase.run_id, func.count(distinct(RunCase.assignee_id))).where(RunCase.run_id.in_(ids)).group_by(RunCase.run_id)
            )
        ).all()
    )
    people = dict(
        (
            await db.execute(
                select(User.id, User.name).where(User.id.in_({r.created_by for r in runs} | {r.locked_by for r in runs}))
            )
        ).all()
    )
    plan_ids = {r.plan_id for r in runs if r.plan_id}
    plans = (
        {p.id: p for p in (await db.scalars(select(TestPlan).where(TestPlan.id.in_(plan_ids), TestPlan.deleted_at.is_(None)))).all()}
        if plan_ids
        else {}
    )
    out = []
    for r in runs:
        by_status = counts.get(r.id, {})
        total = sum(by_status.values())
        # Rule 7: "complete" means the current status is flagged final, whatever it is called.
        completed = sum(n for sid, n in by_status.items() if statuses.get(sid) and statuses[sid].is_final)
        order = sorted(by_status, key=lambda sid: statuses[sid].position if sid in statuses else 99)
        out.append(
            RunOut(
                id=r.id, key=run_key(project_key, r.number), number=r.number, project_id=r.project_id, name=r.name,
                description=r.description, deadline=r.deadline, selection_mode=r.selection_mode,
                selection_filter=r.selection_filter or {}, is_locked=r.is_locked,
                locked_by_name=people.get(r.locked_by), locked_at=r.locked_at,
                created_by_name=people.get(r.created_by), created_at=r.created_at, total=total, completed=completed,
                percent_complete=round(100 * completed / total) if total else 0,
                counts=[StatusCount(status_id=sid, count=by_status[sid]) for sid in order],
                assignee_count=assignees.get(r.id, 0),
                plan_id=r.plan_id if r.plan_id in plans else None,
                plan_key=plan_key(project_key, plans[r.plan_id].number) if r.plan_id in plans else None,
                plan_name=plans[r.plan_id].name if r.plan_id in plans else None,
            )
        )
    return out


async def _summary(db: AsyncSession, run: TestRun, access: Access) -> RunOut:
    await db.refresh(run)
    return (await _summaries(db, [run], access.project.key))[0]


async def _log(db, user, project_id, action, run: TestRun, diff=None):
    await log_activity(
        db, org_id=user.org_id, actor_id=user.id, action=action, entity_type="test_run", entity_id=run.id,
        project_id=project_id, diff={"number": run.number, "name": run.name} | (diff or {}),
    )


# ------------------------------------------------------------------ runs
@router.get("/projects/{project_id}/runs", response_model=list[RunOut])
async def list_runs(
    access: Access = Depends(require_access("test_run.view")), db: AsyncSession = Depends(get_db)
) -> list[RunOut]:
    runs = (
        await db.scalars(
            select(TestRun)
            .where(TestRun.project_id == access.project.id, TestRun.deleted_at.is_(None))
            .order_by(TestRun.is_locked, TestRun.created_at.desc())
        )
    ).all()
    return await _summaries(db, list(runs), access.project.key)


async def _result_mentions(
    db: AsyncSession, user: User, run: TestRun, access: Access, cases: list[RunCase], html: str, before: str = ""
) -> None:
    """@mentions in a result comment notify (bell and email) with a link to the result (5C)."""
    if "mention" not in (html or ""):
        return
    where = f"{run_key(access.project.key, run.number)} {run.name}"
    if len(cases) == 1:
        tc = await db.get(TestCase, cases[0].case_id)
        what, path = f"{case_key(access.project.key, tc.number)} {tc.title} in {where}", f"/projects/{run.project_id}/runs/{run.id}?case={cases[0].id}"
    else:
        what, path = f"{len(cases)} results in {where}", f"/projects/{run.project_id}/runs/{run.id}"
    await notify_mentions(
        db, actor=user, project_id=run.project_id, html=html, before=before,
        title=f"{user.name} mentioned you on {what}", path=path,
    )


async def notify_assigned(db: AsyncSession, user: User, run: TestRun, access: Access, assignee_id, count: int) -> None:
    """One notification per assignment action (not one per case)."""
    if not assignee_id or not count:
        return
    await notify(
        db, actor=user, user_ids=[assignee_id], kind="run_assigned", project_id=run.project_id,
        title=f"{user.name} assigned you {count} test case{'' if count == 1 else 's'} in {run_key(access.project.key, run.number)} {run.name}",
        text=f"Deadline: {run.deadline.isoformat()}" if run.deadline else "",
        path=f"/projects/{run.project_id}/runs/{run.id}?mine=1",
    )


@router.post("/projects/{project_id}/runs/preview", response_model=SelectionPreview)
async def preview_selection(
    body: Selection, access: Access = Depends(require_access("test_run.edit")), db: AsyncSession = Depends(get_db)
) -> SelectionPreview:
    chosen = await resolve_selection(db, access.project.id, body)
    return SelectionPreview(count=len(chosen), case_ids=[case_id for case_id, _ in chosen])


@router.get("/projects/{project_id}/assignees", response_model=list[AssigneeOut])
async def list_assignees(
    access: Access = Depends(require_access("test_run.view")), db: AsyncSession = Depends(get_db)
) -> list[AssigneeOut]:
    """People who can be assigned cases: project members whose role can see runs, plus administrators."""
    members = (
        await db.execute(
            select(User.id, User.name)
            .join(ProjectMember, ProjectMember.user_id == User.id)
            .join(Role, Role.id == ProjectMember.role_id)
            .where(ProjectMember.project_id == access.project.id, User.is_active, Role.permissions.any("test_run.view"))
        )
    ).all()
    admins = (await db.execute(select(User.id, User.name).where(User.is_admin, User.is_active))).all()
    people = {uid: name for uid, name in [*members, *admins]}
    return sorted(
        (AssigneeOut(user_id=uid, name=name, initials=make_initials(name)) for uid, name in people.items()),
        key=lambda a: a.name.lower(),
    )


PAST_DEADLINE = "The deadline can't be in the past"


def check_deadline(user: User, deadline: date | None) -> None:
    """A new deadline must be today or later, where "today" is in the user's own time zone."""
    if deadline is None:
        return
    try:
        zone = ZoneInfo(user.timezone or "UTC")
    except Exception:
        zone = UTC
    if deadline < datetime.now(zone).date():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, PAST_DEADLINE)


@router.post("/projects/{project_id}/runs", response_model=RunOut, status_code=status.HTTP_201_CREATED)
async def create_run(
    body: RunCreate,
    access: Access = Depends(require_access("test_run.edit")),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> RunOut:
    check_deadline(user, body.deadline)
    await check_assignee(db, access.project.id, body.assignee_id)
    per_case = {a.case_id: a.assignee_id for a in body.assignments}
    for person in {p for p in per_case.values() if p}:
        await check_assignee(db, access.project.id, person)
    plan = await plan_for_new_run(db, access.project.id, body.plan_id)
    chosen = await resolve_selection(db, access.project.id, body.selection)
    if not chosen:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "No test cases match this selection")
    if set(per_case) - {case_id for case_id, _ in chosen}:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Some assigned test cases aren't in this run's selection"
        )
    run = TestRun(
        id=uuid.uuid4(), org_id=user.org_id, project_id=access.project.id,
        number=await next_number(db, user.org_id, "run", scope_id=access.project.id),
        name=body.name, description=body.description, deadline=body.deadline,
        selection_mode=body.selection.mode,
        selection_filter=body.selection.filter.model_dump(mode="json") if body.selection.mode == "filter" else {},
        created_by=user.id, plan_id=plan.id if plan else None,
    )
    db.add(run)
    await db.flush()
    untested = await untested_status_id(db)
    who = {case_id: per_case.get(case_id, body.assignee_id) for case_id, _ in chosen}
    await insert_run_cases(db, [
        dict(
            org_id=user.org_id, run_id=run.id, case_id=case_id, case_version_id=version_id,
            assignee_id=who[case_id], status_id=untested, position=i,
        )
        for i, (case_id, version_id) in enumerate(chosen, start=1)
    ])
    counts = Counter(p for p in who.values() if p)
    await _log(db, user, access.project.id, "run.created", run, {"cases": len(chosen), "assigned": sum(counts.values())})
    for person, count in counts.items():  # one notification per person, with their own count
        await notify_assigned(db, user, run, access, person, count)
    return await _summary(db, run, access)


@router.get("/runs/{run_id}", response_model=RunOut)
async def get_run(run_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> RunOut:
    run, access = await load_run(db, user, run_id, "test_run.view")
    return await _summary(db, run, access)


@router.patch("/runs/{run_id}", response_model=RunOut)
async def update_run(
    run_id: uuid.UUID, body: RunUpdate, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> RunOut:
    run, access = await load_run(db, user, run_id, "test_run.edit")
    ensure_unlocked(run)
    data = body.model_dump(exclude_unset=True)
    if "name" in data and data["name"] is None:
        data.pop("name")
    if "description" in data and data["description"] is None:
        data["description"] = ""
    # An overdue run can keep its deadline; only a newly chosen date must not be in the past.
    if "deadline" in data and data["deadline"] != run.deadline:
        check_deadline(user, data["deadline"])
    changed = sorted(k for k, v in data.items() if getattr(run, k) != v)
    for k, v in data.items():
        setattr(run, k, v)
    if changed:
        await db.flush()
        await _log(db, user, access.project.id, "run.updated", run, {"fields": changed})
    return await _summary(db, run, access)


@router.delete("/runs/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_run(run_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> Response:
    run, access = await load_run(db, user, run_id, "test_run.delete")
    ensure_unlocked(run)
    run.deleted_at = datetime.now(UTC)
    await _log(db, user, access.project.id, "run.deleted", run)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/runs/{run_id}/lock", response_model=RunOut)
async def lock_run(run_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> RunOut:
    run, access = await load_run(db, user, run_id, "test_run.edit")
    if not run.is_locked:
        run.is_locked, run.locked_by, run.locked_at = True, user.id, datetime.now(UTC)
        await _log(db, user, access.project.id, "run.locked", run)
    return await _summary(db, run, access)


@router.post("/runs/{run_id}/unlock", response_model=RunOut)
async def unlock_run(run_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> RunOut:
    run, access = await load_run(db, user, run_id, "test_run.edit")
    if run.is_locked:
        run.is_locked, run.locked_by, run.locked_at = False, None, None
        await _log(db, user, access.project.id, "run.unlocked", run)
    return await _summary(db, run, access)


@router.post("/runs/{run_id}/selection", response_model=RunOut)
async def change_selection(
    run_id: uuid.UUID, body: Selection, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> RunOut:
    run, access = await load_run(db, user, run_id, "test_run.edit")
    ensure_unlocked(run)
    wanted = await resolve_selection(db, access.project.id, body)
    latest = dict(wanted)
    existing = (await db.scalars(select(RunCase).where(RunCase.run_id == run.id))).all()
    with_results = set(
        (await db.scalars(select(distinct(Result.run_case_id)).join(RunCase).where(RunCase.run_id == run.id))).all()
    )
    deleted_cases = set(
        (
            await db.scalars(
                select(TestCase.id).where(TestCase.id.in_([rc.case_id for rc in existing]), TestCase.deleted_at.is_not(None))
            )
        ).all()
    )

    dropped = [rc for rc in existing if rc.case_id not in latest]
    # Rule 2: a case that has results stays in the run. Deleted cases with results are kept quietly.
    blocked = [rc for rc in dropped if rc.id in with_results and rc.case_id not in deleted_cases]
    if blocked:
        numbers = (await db.scalars(select(TestCase.number).where(TestCase.id.in_([rc.case_id for rc in blocked])).order_by(TestCase.number))).all()
        keys = ", ".join(case_key(access.project.key, n) for n in numbers[:20]) + (" …" if len(numbers) > 20 else "")
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{len(blocked)} test case{'s' if len(blocked) != 1 else ''} already {'have' if len(blocked) != 1 else 'has'} "
            f"results and can't be removed from the run: {keys}",
        )
    removed = [rc for rc in dropped if rc.id not in with_results]
    if removed:
        await db.execute(delete(RunCase).where(RunCase.id.in_([rc.id for rc in removed])))

    kept = {rc.case_id: rc for rc in existing if rc not in removed}
    updated = 0
    for rc in kept.values():
        # Rule 9: untested cases move to the latest version; cases with results keep the one they ran.
        if rc.id not in with_results and rc.case_id in latest and rc.case_version_id != latest[rc.case_id]:
            rc.case_version_id = latest[rc.case_id]
            updated += 1
    untested = await untested_status_id(db)
    position = 0
    added = 0
    for case_id, version_id in wanted:
        position += 1
        if case_id in kept:
            kept[case_id].position = position
        else:
            db.add(RunCase(org_id=user.org_id, run_id=run.id, case_id=case_id, case_version_id=version_id, status_id=untested, position=position))
            added += 1
    for rc in kept.values():  # kept cases outside the new selection go to the end
        if rc.case_id not in latest:
            position += 1
            rc.position = position

    run.selection_mode = body.mode
    run.selection_filter = body.filter.model_dump(mode="json") if body.mode == "filter" else {}
    run.updated_at = datetime.now(UTC)
    await db.flush()
    await _log(db, user, access.project.id, "run.selection_changed", run, {"added": added, "removed": len(removed), "updated": updated})
    return await _summary(db, run, access)


@router.post("/runs/{run_id}/assign", response_model=BulkResultOut)
async def assign(
    run_id: uuid.UUID, body: Assign, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> BulkResultOut:
    run, access = await load_run(db, user, run_id, "test_run.edit")
    ensure_unlocked(run)
    await check_assignee(db, access.project.id, body.assignee_id)
    cases = (await db.scalars(select(RunCase).where(RunCase.run_id == run.id, RunCase.id.in_(body.run_case_ids)))).all()
    if len(cases) != len(set(body.run_case_ids)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Some test cases were not found in this run")
    newly = sum(1 for rc in cases if rc.assignee_id != body.assignee_id)
    for rc in cases:
        rc.assignee_id = body.assignee_id
    name = (await db.get(User, body.assignee_id)).name if body.assignee_id else None
    await _log(db, user, access.project.id, "run.assigned", run, {"count": len(cases), "assignee": name})
    await notify_assigned(db, user, run, access, body.assignee_id, newly)
    return BulkResultOut(count=len(cases))


# ------------------------------------------------------------------ cases in a run
def _run_case_query():
    return (
        select(
            RunCase, TestCase.number, TestCase.version_no, TestCase.deleted_at, TestCaseVersion,
            Section.name, TestSuite.name, TestCaseType.name, Assignee.name, Section.id, Section.suite_id,
        )
        .join(TestCase, TestCase.id == RunCase.case_id)
        .join(TestCaseVersion, TestCaseVersion.id == RunCase.case_version_id)
        .join(Section, Section.id == TestCase.section_id)
        .join(TestSuite, TestSuite.id == Section.suite_id)
        .outerjoin(TestCaseType, TestCaseType.id == TestCaseVersion.type_id)
        .outerjoin(Assignee, Assignee.id == RunCase.assignee_id)
    )


def _run_case_out(row, project_key: str) -> RunCaseOut:
    rc, number, latest_no, deleted_at, v, section, suite, type_name, assignee, section_id, suite_id = row
    return RunCaseOut(
        id=rc.id, case_id=rc.case_id, key=case_key(project_key, number), title=v.title, suite_id=suite_id,
        section_id=section_id, suite_name=suite,
        section_name=section, priority=v.priority, type_name=type_name, estimate_minutes=v.estimate_minutes,
        assignee_id=rc.assignee_id, assignee_name=assignee, status_id=rc.status_id, last_result_at=rc.last_result_at,
        version_no=v.version_no, latest_version_no=latest_no, case_deleted=deleted_at is not None,
    )


@router.get("/runs/{run_id}/cases", response_model=RunCasePage)
async def list_run_cases(
    run_id: uuid.UUID,
    status_id: list[uuid.UUID] = Query(default=[]),
    section_id: list[uuid.UUID] = Query(default=[]),
    assignee_id: str | None = Query(default=None, description="A user id, or 'none' for unassigned"),
    mine: bool = False,
    q: str | None = Query(default=None, max_length=200),
    offset: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=1000),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> RunCasePage:
    run, access = await load_run(db, user, run_id, "test_run.view")
    query = _run_case_query().where(RunCase.run_id == run.id)
    if mine or not access.can("test_case.view"):  # rule 6
        query = query.where(RunCase.assignee_id == user.id)
    if section_id:
        query = query.where(TestCase.section_id.in_(section_id))
    if status_id:
        query = query.where(RunCase.status_id.in_(status_id))
    if assignee_id == "none":
        query = query.where(RunCase.assignee_id.is_(None))
    elif assignee_id:
        try:
            query = query.where(RunCase.assignee_id == uuid.UUID(assignee_id))
        except ValueError:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "assignee_id must be a user id or 'none'") from None
    if q and q.strip():
        term = q.strip()
        number = key_number(term, access.project.key)
        conditions = [TestCaseVersion.title.ilike(like(term))]
        if number is not None:
            conditions.append(TestCase.number == number)
        query = query.where(or_(*conditions))
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = (await db.execute(query.order_by(RunCase.position).offset(offset).limit(limit))).all()
    return RunCasePage(items=[_run_case_out(r, access.project.key) for r in rows], total=total)


async def _results_out(db: AsyncSession, run_case: RunCase, user: User, locked: bool, access: Access) -> list[ResultOut]:
    rows = (
        await db.execute(
            select(Result, User.name)
            .outerjoin(User, User.id == Result.created_by)
            .where(Result.run_case_id == run_case.id)
            .order_by(Result.created_at.desc(), Result.id.desc())
        )
    ).all()
    files: dict[uuid.UUID, list[AttachmentOut]] = {}
    if rows:
        attachments = await db.scalars(
            select(Attachment)
            .where(
                Attachment.owner_type == "result",
                Attachment.owner_id.in_([r.id for r, _ in rows]),
                Attachment.deleted_at.is_(None),
            )
            .order_by(Attachment.created_at)
        )
        for a in attachments.all():
            files.setdefault(a.owner_id, []).append(
                AttachmentOut(id=a.id, owner_type=a.owner_type, owner_id=a.owner_id, filename=a.filename, size=a.size, mime=a.mime, created_at=a.created_at)
            )
    issues: dict[uuid.UUID, list[IssueRef]] = {}
    if rows and access.can("issue.view"):
        linked = await db.execute(
            select(ResultIssue.result_id, Issue)
            .join(Issue, Issue.id == ResultIssue.issue_id)
            .where(ResultIssue.result_id.in_([r.id for r, _ in rows]), Issue.deleted_at.is_(None))
            .order_by(Issue.number)
        )
        for result_id, issue in linked.all():
            issues.setdefault(result_id, []).append(
                IssueRef(id=issue.id, key=issue_key(access.project.key, issue.number), title=issue.title, status=issue.status)
            )
    return [
        ResultOut(
            id=r.id, run_case_id=r.run_case_id, status_id=r.status_id, comment=r.comment, time_spent_min=r.time_spent_min,
            created_by=r.created_by, created_by_name=name, created_at=r.created_at, updated_at=r.updated_at,
            can_edit=r.created_by == user.id and not locked, files=files.get(r.id, []),
            custom_values=r.custom_values or {}, issues=issues.get(r.id, []),
        )
        for r, name in rows
    ]


async def _detail(db: AsyncSession, rc: RunCase, run: TestRun, access: Access, user: User) -> RunCaseDetail:
    await db.flush()
    row = (await db.execute(_run_case_query().where(RunCase.id == rc.id))).one()
    version = row[4]
    return RunCaseDetail(
        **_run_case_out(row, access.project.key).model_dump(),
        run_id=run.id, run_key=run_key(access.project.key, run.number), run_name=run.name, run_locked=run.is_locked,
        preconditions=version.preconditions, steps=[Step(**s) for s in version.steps],
        case_custom_values=version.custom_values or {},
        results=await _results_out(db, rc, user, run.is_locked, access),
    )


@router.get("/run-cases/{run_case_id}", response_model=RunCaseDetail)
async def get_run_case(
    run_case_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> RunCaseDetail:
    rc, run, access = await load_run_case(db, user, run_case_id, "test_run.view")
    return await _detail(db, rc, run, access, user)


# ------------------------------------------------------------------ results
async def auto_issues(db: AsyncSession, user: User, run: TestRun, access: Access, recorded: ResultStatus, made: list[tuple[RunCase, Result]]) -> None:
    """With the org setting on, every Failed result gets its own new issue, reported by the tester."""
    if recorded.system_key != "failed" or not made:
        return
    settings = await db.scalar(select(Organization.settings).where(Organization.id == user.org_id)) or {}
    if not settings.get("auto_issue_on_failed"):
        return
    rows = dict(
        (
            await db.execute(
                select(RunCase.id, TestCase.number)
                .join(TestCase, TestCase.id == RunCase.case_id)
                .where(RunCase.id.in_([rc.id for rc, _ in made]))
            )
        ).all()
    )
    versions = dict(
        (
            await db.execute(
                select(RunCase.id, TestCaseVersion.priority)
                .join(TestCaseVersion, TestCaseVersion.id == RunCase.case_version_id)
                .where(RunCase.id.in_([rc.id for rc, _ in made]))
            )
        ).all()
    )
    rkey = run_key(access.project.key, run.number)
    for rc, result in made:
        await create_issue(
            db, user=user, project_id=access.project.id,
            title=f"{case_key(access.project.key, rows[rc.id])} failed in {rkey}",
            description=result.comment, priority=versions.get(rc.id, "medium"),
            result_ids=[result.id], automatic=True,
        )


def _new_result(user: User, run: TestRun, rc: RunCase, body: ResultIn, comment: str, values: dict) -> Result:
    return Result(
        id=uuid.uuid4(), org_id=user.org_id, run_case_id=rc.id, run_id=run.id, project_id=run.project_id,
        status_id=body.status_id, comment=comment,
        time_spent_min=body.time_spent_min, custom_values=values, created_by=user.id,
    )


async def result_values(db: AsyncSession, project_id: uuid.UUID, values, *, check_required: bool = True) -> dict:
    fields = await applicable_fields(db, "result", project_id)
    return await clean_values(db, fields, values, project_id, check_required=check_required)


@router.post("/run-cases/{run_case_id}/results", response_model=RunCaseDetail, status_code=status.HTTP_201_CREATED)
async def add_result(
    run_case_id: uuid.UUID, body: ResultIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> RunCaseDetail:
    rc, run, access = await load_run_case(db, user, run_case_id, "test_run.view")
    ensure_unlocked(run)
    _may_record(access, user, [rc])
    chosen = await result_status(db, body.status_id)
    values = await result_values(db, access.project.id, body.custom_values)
    result = _new_result(user, run, rc, body, clean_html(body.comment), values)
    db.add(result)
    await db.flush()
    await auto_issues(db, user, run, access, chosen, [(rc, result)])
    await _result_mentions(db, user, run, access, [rc], result.comment)
    await refresh_status(db, rc)
    run.updated_at = datetime.now(UTC)
    return await _detail(db, rc, run, access, user)


@router.post("/runs/{run_id}/results/bulk", response_model=BulkResultOut)
async def bulk_results(
    run_id: uuid.UUID, body: BulkResultIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> BulkResultOut:
    run, access = await load_run(db, user, run_id, "test_run.view")
    ensure_unlocked(run)
    chosen = await result_status(db, body.status_id)
    cases = (await db.scalars(select(RunCase).where(RunCase.run_id == run.id, RunCase.id.in_(body.run_case_ids)))).all()
    if len(cases) != len(set(body.run_case_ids)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Some test cases were not found in this run")
    _need_to_know(access, user, list(cases))
    _may_record(access, user, list(cases))
    comment = clean_html(body.comment)
    # Bulk results skip required result fields: one form can't sensibly fill them for every case.
    values = await result_values(db, access.project.id, body.custom_values, check_required=False)
    made = [(rc, _new_result(user, run, rc, body, comment, values)) for rc in cases]
    db.add_all(result for _, result in made)
    await db.flush()
    await auto_issues(db, user, run, access, chosen, made)
    await _result_mentions(db, user, run, access, list(cases), comment)
    await refresh_statuses_after_results(db, list(cases))
    run.updated_at = datetime.now(UTC)
    # The ids let a client attach files to each new result (the browser extension, 5C).
    return BulkResultOut(
        count=len(cases), results=[BulkResultItem(run_case_id=rc.id, result_id=r.id) for rc, r in made]
    )


@router.patch("/results/{result_id}", response_model=RunCaseDetail)
async def edit_result(
    result_id: uuid.UUID, body: ResultEdit, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> RunCaseDetail:
    result, rc, run, access = await load_result(db, user, result_id)
    data = body.model_dump(exclude_unset=True)
    if data.get("status_id"):
        await result_status(db, data["status_id"])
        result.status_id = data["status_id"]
    if "comment" in data and data["comment"] is not None:
        before, result.comment = result.comment, clean_html(data["comment"])
        await _result_mentions(db, user, run, access, [rc], result.comment, before)
    if "time_spent_min" in data:
        result.time_spent_min = data["time_spent_min"]
    if data.get("custom_values") is not None:
        result.custom_values = await result_values(db, access.project.id, data["custom_values"])
    result.updated_at = datetime.now(UTC)
    await db.flush()
    await refresh_status(db, rc)
    return await _detail(db, rc, run, access, user)


@router.delete("/results/{result_id}", response_model=RunCaseDetail)
async def delete_result(
    result_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> RunCaseDetail:
    result, rc, run, access = await load_result(db, user, result_id)
    await db.execute(
        Attachment.__table__.update()
        .where(Attachment.owner_type == "result", Attachment.owner_id == result.id)
        .values(deleted_at=datetime.now(UTC))
    )
    await db.delete(result)
    await db.flush()
    await refresh_status(db, rc)
    return await _detail(db, rc, run, access, user)
