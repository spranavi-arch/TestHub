"""Test plans: a named group of up to 50 test runs, with combined progress.

Plans use the Test Run permissions: View to see, Edit to create and change, Delete to delete.
"""

import uuid
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.activity import log_activity
from app.core.keys import next_number
from app.core.permissions import Access, load_for, require_access
from app.core.runs import insert_run_cases, resolve_selection, statuses_by_id, untested_status_id
from app.core.tenancy import get_current_user, get_db
from app.core.tracking import check_plan_capacity, plan_key
from app.models import RunCase, TestCase, TestPlan, TestRun, User
from app.routers.runs import _summaries
from app.schemas.runs import Selection, SelectionFilter, StatusCount
from app.schemas.tracking import (
    PlanCreate,
    PlanDetail,
    PlanDuplicated,
    PlanOut,
    PlanRuns,
    PlanUpdate,
)

router = APIRouter(tags=["test plans"])


async def _plan(db: AsyncSession, plan_id: uuid.UUID):
    p = await db.scalar(select(TestPlan).where(TestPlan.id == plan_id, TestPlan.deleted_at.is_(None)))
    return (p, p.project_id) if p else None


async def load_plan(db, user, plan_id, permission) -> tuple[TestPlan, Access]:
    return await load_for(db, user, _plan, plan_id, permission, "Test plan not found")


def _today(user: User) -> date:
    try:
        return datetime.now(ZoneInfo(user.timezone or "UTC")).date()
    except Exception:
        return datetime.now(UTC).date()


async def _plan_runs(db: AsyncSession, plan_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[TestRun]]:
    out: dict[uuid.UUID, list[TestRun]] = {pid: [] for pid in plan_ids}
    if plan_ids:
        runs = await db.scalars(
            select(TestRun)
            .where(TestRun.plan_id.in_(plan_ids), TestRun.deleted_at.is_(None))
            .order_by(TestRun.created_at, TestRun.number)
        )
        for r in runs.all():
            out[r.plan_id].append(r)
    return out


async def _overviews(db: AsyncSession, plans: list[TestPlan], access: Access, user: User, with_runs: bool):
    runs_by_plan = await _plan_runs(db, [p.id for p in plans])
    all_runs = [r for rs in runs_by_plan.values() for r in rs]
    summaries = {s.id: s for s in await _summaries(db, all_runs, access.project.key)}
    statuses = await statuses_by_id(db)
    people = dict((await db.execute(select(User.id, User.name).where(User.id.in_({p.created_by for p in plans})))).all())
    today = _today(user)
    out = []
    for p in plans:
        runs = [summaries[r.id] for r in runs_by_plan[p.id]]
        counts: dict[uuid.UUID, int] = {}
        for r in runs:
            for c in r.counts:
                counts[c.status_id] = counts.get(c.status_id, 0) + c.count
        total = sum(r.total for r in runs)
        completed = sum(r.completed for r in runs)
        passed = sum(n for sid, n in counts.items() if sid in statuses and statuses[sid].system_key == "passed")
        order = sorted(counts, key=lambda sid: statuses[sid].position if sid in statuses else 99)
        fields = dict(
            id=p.id, key=plan_key(access.project.key, p.number), number=p.number, project_id=p.project_id,
            name=p.name, description=p.description, created_by_name=people.get(p.created_by), created_at=p.created_at,
            run_count=len(runs), total=total, completed=completed,
            percent_complete=round(100 * completed / total) if total else 0,
            passed=passed, percent_passed=round(100 * passed / total) if total else 0,
            overdue_runs=sum(1 for r in runs if r.deadline and r.deadline < today and r.percent_complete < 100),
            counts=[StatusCount(status_id=sid, count=counts[sid]) for sid in order],
        )
        out.append(PlanDetail(**fields, runs=runs) if with_runs else PlanOut(**fields))
    return out


async def _detail(db: AsyncSession, plan: TestPlan, access: Access, user: User) -> PlanDetail:
    await db.flush()
    await db.refresh(plan)
    return (await _overviews(db, [plan], access, user, with_runs=True))[0]


async def _log(db, user, project_id, action, plan: TestPlan, diff=None):
    await log_activity(
        db, org_id=user.org_id, actor_id=user.id, action=action, entity_type="test_plan", entity_id=plan.id,
        project_id=project_id, diff={"number": plan.number, "name": plan.name} | (diff or {}),
    )


# ------------------------------------------------------------------ plans
@router.get("/projects/{project_id}/plans", response_model=list[PlanOut])
async def list_plans(
    access: Access = Depends(require_access("test_run.view")),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[PlanOut]:
    plans = (
        await db.scalars(
            select(TestPlan)
            .where(TestPlan.project_id == access.project.id, TestPlan.deleted_at.is_(None))
            .order_by(TestPlan.created_at.desc())
        )
    ).all()
    return await _overviews(db, list(plans), access, user, with_runs=False)


@router.post("/projects/{project_id}/plans", response_model=PlanDetail, status_code=status.HTTP_201_CREATED)
async def create_plan(
    body: PlanCreate,
    access: Access = Depends(require_access("test_run.edit")),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PlanDetail:
    plan = TestPlan(
        id=uuid.uuid4(), org_id=user.org_id, project_id=access.project.id,
        number=await next_number(db, user.org_id, "plan", scope_id=access.project.id),
        name=body.name, description=body.description, created_by=user.id,
    )
    db.add(plan)
    await db.flush()
    await _log(db, user, access.project.id, "plan.created", plan)
    return await _detail(db, plan, access, user)


@router.get("/plans/{plan_id}", response_model=PlanDetail)
async def get_plan(plan_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> PlanDetail:
    plan, access = await load_plan(db, user, plan_id, "test_run.view")
    return await _detail(db, plan, access, user)


@router.patch("/plans/{plan_id}", response_model=PlanDetail)
async def update_plan(
    plan_id: uuid.UUID, body: PlanUpdate, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> PlanDetail:
    plan, access = await load_plan(db, user, plan_id, "test_run.edit")
    data = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    changed = sorted(k for k, v in data.items() if getattr(plan, k) != v)
    for k in changed:
        setattr(plan, k, data[k])
    if changed:
        plan.updated_at = datetime.now(UTC)
        await _log(db, user, access.project.id, "plan.updated", plan, {"fields": changed})
    return await _detail(db, plan, access, user)


@router.delete("/plans/{plan_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_plan(plan_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> Response:
    """Deleting a plan keeps its runs; they become runs without a plan."""
    plan, access = await load_plan(db, user, plan_id, "test_run.delete")
    run_ids = (await db.scalars(select(TestRun.id).where(TestRun.plan_id == plan.id))).all()
    await db.execute(update(TestRun).where(TestRun.plan_id == plan.id).values(plan_id=None))
    plan.deleted_at = datetime.now(UTC)
    await _log(db, user, access.project.id, "plan.deleted", plan, {"run_ids": [str(r) for r in run_ids]})
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/plans/{plan_id}/runs", response_model=PlanDetail)
async def change_plan_runs(
    plan_id: uuid.UUID, body: PlanRuns, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> PlanDetail:
    plan, access = await load_plan(db, user, plan_id, "test_run.edit")
    if set(body.add) & set(body.remove):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "A run can't be both added and removed")
    removed = 0
    if body.remove:
        result = await db.execute(
            update(TestRun).where(TestRun.plan_id == plan.id, TestRun.id.in_(body.remove)).values(plan_id=None)
        )
        removed = result.rowcount or 0
    adding = (
        await db.scalars(
            select(TestRun).where(
                TestRun.id.in_(body.add), TestRun.project_id == plan.project_id, TestRun.deleted_at.is_(None)
            )
        )
    ).all()
    if len(adding) != len(set(body.add)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Some test runs were not found in this project")
    elsewhere = [r for r in adding if r.plan_id and r.plan_id != plan.id]
    if elsewhere:
        names = ", ".join(sorted(r.name for r in elsewhere)[:10])
        raise HTTPException(status.HTTP_409_CONFLICT, f"Already in another test plan: {names}")
    new = [r for r in adding if r.plan_id != plan.id]
    await db.flush()
    await check_plan_capacity(db, plan, len(new))
    for r in new:
        r.plan_id = plan.id
    if new or removed:
        await _log(db, user, access.project.id, "plan.runs_changed", plan, {"added": len(new), "removed": removed})
    return await _detail(db, plan, access, user)


@router.post("/plans/{plan_id}/duplicate", response_model=PlanDuplicated, status_code=status.HTTP_201_CREATED)
async def duplicate_plan(
    plan_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> PlanDuplicated:
    """A fresh copy for the next cycle: each run's selection is applied again to today's test cases,
    people keep the cases they had, and every case starts Untested."""
    source, access = await load_plan(db, user, plan_id, "test_run.edit")
    plan = TestPlan(
        id=uuid.uuid4(), org_id=user.org_id, project_id=source.project_id,
        number=await next_number(db, user.org_id, "plan", scope_id=source.project_id),
        name=f"{source.name} (copy)"[:200], description=source.description, created_by=user.id,
    )
    db.add(plan)
    await db.flush()
    untested = await untested_status_id(db)
    today = _today(user)
    skipped: list[str] = []
    runs = (await _plan_runs(db, [source.id]))[source.id]
    for old in runs:
        old_cases = (await db.execute(select(RunCase.case_id, RunCase.assignee_id).where(RunCase.run_id == old.id))).all()
        assignees = dict(old_cases)
        if old.selection_mode == "manual":
            live = (
                await db.scalars(
                    select(TestCase.id).where(TestCase.id.in_(list(assignees)), TestCase.deleted_at.is_(None))
                )
            ).all()
            selection = Selection(mode="manual", case_ids=list(live)) if live else None
        else:
            selection = Selection(mode=old.selection_mode, filter=SelectionFilter(**(old.selection_filter or {})))
        chosen = await resolve_selection(db, source.project_id, selection) if selection else []
        if not chosen:
            skipped.append(old.name)
            continue
        run = TestRun(
            id=uuid.uuid4(), org_id=user.org_id, project_id=source.project_id, plan_id=plan.id,
            number=await next_number(db, user.org_id, "run", scope_id=source.project_id),
            name=old.name, description=old.description,
            deadline=old.deadline if old.deadline and old.deadline >= today else None,
            selection_mode=old.selection_mode, selection_filter=old.selection_filter or {}, created_by=user.id,
        )
        db.add(run)
        await db.flush()
        await insert_run_cases(db, [
            dict(
                org_id=user.org_id, run_id=run.id, case_id=case_id, case_version_id=version_id,
                assignee_id=assignees.get(case_id), status_id=untested, position=i,
            )
            for i, (case_id, version_id) in enumerate(chosen, start=1)
        ])
        await log_activity(
            db, org_id=user.org_id, actor_id=user.id, action="run.created", entity_type="test_run", entity_id=run.id,
            project_id=source.project_id, diff={"number": run.number, "name": run.name, "cases": len(chosen)},
        )
    await _log(db, user, access.project.id, "plan.duplicated", plan, {"from": plan_key(access.project.key, source.number)})
    detail = await _detail(db, plan, access, user)
    return PlanDuplicated(**detail.model_dump(), skipped_runs=skipped)
