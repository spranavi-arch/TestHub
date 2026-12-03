"""Run dashboard (burndown, workload) and My Work.

Rule 5: time spent by other people is only shown with Dashboard › View. Without it you see your own.
Rule 7: "complete" means the current status is flagged final.
"""

import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cases import case_key
from app.core.permissions import effective_permissions
from app.core.runs import run_key, statuses_by_id
from app.core.tenancy import get_current_user, get_db
from app.models import Project, Result, RunCase, TestCase, TestCaseVersion, TestRun, User
from app.routers.runs import _summary, load_run
from app.schemas.dashboard import (
    BurndownPoint,
    MyQueueItem,
    MyRun,
    MyWorkOut,
    RunDashboard,
    WorkloadRow,
)

router = APIRouter(tags=["dashboards"])

MAX_BURNDOWN_DAYS = 366


def _day_end(d: date) -> datetime:
    return datetime.combine(d, time.max, tzinfo=UTC)


@router.get("/runs/{run_id}/dashboard", response_model=RunDashboard)
async def run_dashboard(
    run_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> RunDashboard:
    run, access = await load_run(db, user, run_id, "test_run.view")
    summary = await _summary(db, run, access)
    statuses = await statuses_by_id(db)
    final = {sid for sid, s in statuses.items() if s.is_final}
    see_everyone = access.can("dashboard.view")

    rows = (
        await db.execute(
            select(RunCase.id, RunCase.assignee_id, RunCase.status_id, TestCaseVersion.estimate_minutes)
            .join(TestCaseVersion, TestCaseVersion.id == RunCase.case_version_id)
            .where(RunCase.run_id == run.id)
        )
    ).all()
    results = (
        await db.execute(
            select(Result.run_case_id, Result.status_id, Result.created_at, Result.created_by, Result.time_spent_min)
            .join(RunCase, RunCase.id == Result.run_case_id)
            .where(RunCase.run_id == run.id)
            .order_by(Result.created_at, Result.id)
        )
    ).all()

    # ---- workload: per assignee (cases, done, estimate) plus time each person logged in this run
    per: dict[uuid.UUID | None, dict] = defaultdict(lambda: {"cases": 0, "completed": 0, "estimate": 0, "time": 0})
    for _, assignee, status_id, estimate in rows:
        w = per[assignee]
        w["cases"] += 1
        w["completed"] += status_id in final
        w["estimate"] += estimate or 0
    for _, _, _, author, minutes in results:
        if author is not None and minutes:
            per[author]["time"] += minutes
    names = dict((await db.execute(select(User.id, User.name).where(User.id.in_([k for k in per if k])))).all())
    workload = []
    for uid, w in per.items():
        visible = see_everyone or uid == user.id
        workload.append(
            WorkloadRow(
                user_id=uid, name=names.get(uid, "Unassigned") if uid else "Unassigned", cases=w["cases"],
                completed=w["completed"], estimate_minutes=w["estimate"],
                time_spent_minutes=w["time"] if visible else None,
            )
        )
    workload.sort(key=lambda r: (r.user_id is None, -r.cases, r.name.lower()))

    # ---- burndown: cases not yet final at the end of each day, against a straight line to the deadline
    start = run.created_at.astimezone(UTC).date()
    today = datetime.now(UTC).date()
    end = max(run.deadline or today, today)
    end = min(end, start + timedelta(days=MAX_BURNDOWN_DAYS))
    total = len(rows)
    latest: dict[uuid.UUID, uuid.UUID] = {}
    i = 0
    points = []
    span = (run.deadline - start).days if run.deadline and run.deadline > start else None
    day = start
    while day <= end:
        cutoff = _day_end(day)
        while i < len(results) and results[i][2] <= cutoff:
            latest[results[i][0]] = results[i][1]
            i += 1
        remaining = None
        if day <= today:
            remaining = total - sum(1 for rc_id, *_ in rows if latest.get(rc_id) in final)
        ideal = None
        if span:
            elapsed = (day - start).days
            ideal = round(max(total * (1 - elapsed / span), 0), 2) if day <= run.deadline else 0
        points.append(BurndownPoint(date=day, remaining=remaining, ideal=ideal))
        day += timedelta(days=1)

    total_time = sum(w["time"] for w in per.values()) if see_everyone else None
    return RunDashboard(
        run=summary,
        burndown=points,
        workload=workload,
        total_estimate_minutes=sum(w["estimate"] for w in per.values()),
        total_time_spent_minutes=total_time,
        can_see_everyones_time=see_everyone,
    )


@router.get("/me/work", response_model=MyWorkOut)
async def my_work(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> MyWorkOut:
    """Runs where I have cases assigned, and my queue of cases that aren't final yet, across projects."""
    statuses = await statuses_by_id(db)
    final = [sid for sid, s in statuses.items() if s.is_final]

    projects = (await db.scalars(select(Project).where(Project.deleted_at.is_(None)))).all()
    visible = {}
    for p in projects:
        perms = await effective_permissions(db, user, p.id)
        if perms and "test_run.view" in perms:
            visible[p.id] = p
    if not visible:
        return MyWorkOut(runs=[], queue=[])

    mine = (
        select(RunCase.run_id, func.count().label("total"), func.count().filter(RunCase.status_id.in_(final)).label("done"))
        .where(RunCase.assignee_id == user.id)
        .group_by(RunCase.run_id)
        .subquery()
    )
    run_rows = (
        await db.execute(
            select(TestRun, mine.c.total, mine.c.done)
            .join(mine, mine.c.run_id == TestRun.id)
            # Active = not locked. Locking a run is how a lead closes it.
            .where(TestRun.deleted_at.is_(None), TestRun.is_locked.is_(False), TestRun.project_id.in_(list(visible)))
            .order_by(TestRun.deadline.asc().nulls_last(), TestRun.created_at.desc())
        )
    ).all()
    runs = [
        MyRun(
            id=r.id, key=run_key(visible[r.project_id].key, r.number), name=r.name, project_id=r.project_id,
            project_name=visible[r.project_id].name, deadline=r.deadline,
            my_total=total, my_completed=done,
        )
        for r, total, done in run_rows
    ]

    queue_rows = (
        await db.execute(
            select(RunCase, TestRun, TestCase.number, TestCaseVersion.title, TestCaseVersion.priority)
            .join(TestRun, TestRun.id == RunCase.run_id)
            .join(TestCase, TestCase.id == RunCase.case_id)
            .join(TestCaseVersion, TestCaseVersion.id == RunCase.case_version_id)
            .where(
                RunCase.assignee_id == user.id,
                RunCase.status_id.not_in(final),
                TestRun.deleted_at.is_(None),
                TestRun.is_locked.is_(False),
                TestRun.project_id.in_(list(visible)),
            )
            .order_by(TestRun.deadline.asc().nulls_last(), TestRun.created_at, RunCase.position)
            .limit(500)
        )
    ).all()
    queue = [
        MyQueueItem(
            run_case_id=rc.id, run_id=run.id, run_key=run_key(visible[run.project_id].key, run.number),
            run_name=run.name, project_id=run.project_id, key=case_key(visible[run.project_id].key, number),
            title=title, priority=priority, status_id=rc.status_id, deadline=run.deadline,
        )
        for rc, run, number, title, priority in queue_rows
    ]
    return MyWorkOut(runs=runs, queue=queue)

