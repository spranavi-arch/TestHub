"""Project dashboard (Dashboard › View) and the execution matrix.

"Active runs" are runs that are neither locked nor deleted (locking is how a lead closes a run).
"Complete" means the case's current status is flagged final. Days are counted in the viewer's
time zone.
"""

import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo


from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import cached, in_tenant
from app.core.cases import case_key
from app.core.permissions import Access, require_access
from app.core.runs import run_key, statuses_by_id
from app.core.tenancy import get_current_user, get_db
from app.core.tracking import linked_cases
from app.models import (
    Issue,
    Requirement,
    Result,
    RunCase,
    Section,
    TestCase,
    TestCaseType,
    TestCaseVersion,
    TestRun,
    TestSuite,
    User,
)
from app.schemas.dashboard import (
    DailyStatus,
    ExecutionMatrix,
    LabelCount,
    MatrixRow,
    MatrixRun,
    PersonWork,
    ProjectDashboard,
    ProjectTiles,
    RepositoryStats,
    StatusCount,
    SuiteAutomation,
    SuiteFailure,
)

router = APIRouter(tags=["dashboards"])

MATRIX_ROWS = 200
CLOSED_ISSUES = ("resolved", "closed")
PRIORITIES = ("critical", "high", "medium", "low")


def _zone(user: User) -> ZoneInfo:
    try:
        return ZoneInfo(user.timezone or "UTC")
    except Exception:  # noqa: BLE001 - an unknown zone name falls back to UTC
        return ZoneInfo("UTC")


def _pct(part: int, whole: int) -> int:
    return round(100 * part / whole) if whole else 0


def failure_rates(rows) -> list[SuiteFailure]:
    """rows: (suite_id, suite_name, status system_key, count). Worst suites first."""
    per: dict[uuid.UUID, list] = {}
    for suite_id, name, key, n in rows:
        entry = per.setdefault(suite_id, [name, 0, 0])
        entry[2] += n
        entry[1] += n if key == "failed" else 0
    out = [
        SuiteFailure(suite_id=sid, suite_name=name, failed=failed, total=total, rate=round(100 * failed / total, 1))
        for sid, (name, failed, total) in per.items()
    ]
    out.sort(key=lambda s: (-s.rate, -s.failed, s.suite_name.lower()))
    return out


async def repository_stats(db: AsyncSession, access: Access) -> RepositoryStats:
    """Live cases by priority, type, suite and automation; requirement coverage when visible."""
    pid = access.project.id
    rows = (
        await db.execute(
            select(TestCase.priority, TestCase.type_id, TestCase.is_automated, TestSuite.id, func.count())
            .join(Section, Section.id == TestCase.section_id)
            .join(TestSuite, TestSuite.id == Section.suite_id)
            .where(TestCase.project_id == pid, TestCase.deleted_at.is_(None))
            .group_by(TestCase.priority, TestCase.type_id, TestCase.is_automated, TestSuite.id)
        )
    ).all()
    suites = (
        await db.execute(
            select(TestSuite.id, TestSuite.name)
            .where(TestSuite.project_id == pid, TestSuite.deleted_at.is_(None))
            .order_by(TestSuite.position, TestSuite.name)
        )
    ).all()
    type_names = dict((await db.execute(select(TestCaseType.id, TestCaseType.name))).all())
    priority: dict[str, int] = dict.fromkeys(PRIORITIES, 0)
    types: dict[str, int] = defaultdict(int)
    per_suite: dict[uuid.UUID, list[int]] = defaultdict(lambda: [0, 0])
    total = automated = 0
    for prio, type_id, is_auto, suite_id, n in rows:
        total += n
        automated += n if is_auto else 0
        priority[prio] = priority.get(prio, 0) + n
        types[type_names.get(type_id, "No type") if type_id else "No type"] += n
        per_suite[suite_id][0] += n
        per_suite[suite_id][1] += n if is_auto else 0
    stats = RepositoryStats(
        cases=total, automated=automated, percent_automated=_pct(automated, total),
        by_priority=[LabelCount(label=p, count=priority[p]) for p in PRIORITIES],
        by_type=[LabelCount(label=k, count=v) for k, v in sorted(types.items(), key=lambda x: (-x[1], x[0].lower()))],
        by_suite=[
            SuiteAutomation(suite_id=sid, suite_name=name, cases=per_suite[sid][0], automated=per_suite[sid][1])
            for sid, name in suites
        ],
    )
    if access.can("requirement.view"):
        reqs = list(
            (await db.scalars(select(Requirement).where(Requirement.project_id == pid, Requirement.deleted_at.is_(None)))).all()
        )
        links = await linked_cases(db, pid, access.project.key, reqs)
        stats.requirements = len(reqs)
        stats.uncovered_requirements = sum(1 for r in reqs if not links[r.id])
    return stats


@router.get("/projects/{project_id}/dashboard", response_model=ProjectDashboard)
async def project_dashboard(
    days: int = Query(30, description="7, 30 or 90", ge=1, le=366),
    access: Access = Depends(require_access("dashboard.view")),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ProjectDashboard:
    """Kept for up to a minute (app.core.cache): the same for everyone in the same time zone."""
    key = ("dashboard", access.project.id, days, str(_zone(user)), access.can("requirement.view"))
    return await cached(
        key, lambda: _project_dashboard(days, access, user, db),
        refresh=lambda: in_tenant(user.org_id, user.id, lambda s: _project_dashboard(days, access, user, s)),
    )


async def _project_dashboard(days: int, access: Access, user: User, db: AsyncSession) -> ProjectDashboard:
    pid = access.project.id
    zone = _zone(user)
    today = datetime.now(zone).date()
    since = today - timedelta(days=days - 1)
    since_at = datetime.combine(since, datetime.min.time(), tzinfo=zone).astimezone(UTC)
    statuses = await statuses_by_id(db)
    final = {sid for sid, s in statuses.items() if s.is_final}
    keys = {sid: s.system_key for sid, s in statuses.items()}

    # ---- cases in active runs (current status, assignee, estimate), counted in the database:
    # a project can have hundreds of thousands of run cases.
    active_runs = dict(
        (
            await db.execute(
                select(TestRun.id, TestRun.deadline)
                .where(TestRun.project_id == pid, TestRun.deleted_at.is_(None), TestRun.is_locked.is_(False))
            )
        ).all()
    )
    active = (
        await db.execute(
            select(
                RunCase.run_id, RunCase.status_id, RunCase.assignee_id, func.count(),
                func.coalesce(func.sum(TestCaseVersion.estimate_minutes), 0),
            )
            .join(TestRun, TestRun.id == RunCase.run_id)
            .join(TestCaseVersion, TestCaseVersion.id == RunCase.case_version_id)
            .where(TestRun.project_id == pid, TestRun.deleted_at.is_(None), TestRun.is_locked.is_(False))
            .group_by(RunCase.run_id, RunCase.status_id, RunCase.assignee_id)
        )
    ).all()
    per_run: dict[uuid.UUID, list] = defaultdict(lambda: [0, 0, None])  # total, done, deadline
    breakdown: dict[uuid.UUID, int] = defaultdict(int)
    work: dict[uuid.UUID | None, dict] = defaultdict(
        lambda: {"assigned": 0, "completed": 0, "results": 0, "estimate": 0, "time": 0}
    )
    for run_id, status_id, assignee, n, estimate in active:
        done = n if status_id in final else 0
        r = per_run[run_id]
        r[0] += n
        r[1] += done
        r[2] = active_runs.get(run_id)
        breakdown[status_id] += n
        w = work[assignee]
        w["assigned"] += n
        w["completed"] += done
        w["estimate"] += estimate or 0
    active_total = sum(r[0] for r in per_run.values())
    active_done = sum(r[1] for r in per_run.values())
    overdue = sum(1 for total, done, deadline in per_run.values() if deadline and deadline < today and done < total)

    # ---- results in the range (counted in the database)
    day_col = func.date(func.timezone(str(zone), Result.created_at))
    in_range = (
        select()
        .select_from(Result)
        .join(TestRun, TestRun.id == Result.run_id)
        .where(Result.project_id == pid, TestRun.deleted_at.is_(None), Result.created_at >= since_at)
    )
    per_day = (
        await db.execute(
            in_range.add_columns(
                day_col, Result.status_id, Result.created_by, func.count(),
                func.coalesce(func.sum(Result.time_spent_min), 0),
            ).group_by(day_col, Result.status_id, Result.created_by)
        )
    ).all()
    per_suite = (
        await db.execute(
            in_range.add_columns(TestSuite.id, TestSuite.name, Result.status_id, func.count())
            .join(RunCase, RunCase.id == Result.run_case_id)
            .join(TestCase, TestCase.id == RunCase.case_id)
            .join(Section, Section.id == TestCase.section_id)
            .join(TestSuite, TestSuite.id == Section.suite_id)
            .group_by(TestSuite.id, TestSuite.name, Result.status_id)
        )
    ).all()
    daily: dict[date, dict[uuid.UUID, int]] = defaultdict(lambda: defaultdict(int))
    passed = n_results = 0
    for day, status_id, author, n, minutes in per_day:
        daily[day][status_id] += n
        n_results += n
        passed += n if keys.get(status_id) == "passed" else 0
        if author is not None:
            work[author]["results"] += n
            work[author]["time"] += minutes or 0

    cases = await db.scalar(
        select(func.count()).select_from(TestCase).where(TestCase.project_id == pid, TestCase.deleted_at.is_(None))
    )
    open_issues = await db.scalar(
        select(func.count())
        .select_from(Issue)
        .where(Issue.project_id == pid, Issue.deleted_at.is_(None), Issue.status.not_in(CLOSED_ISSUES))
    )

    names = dict((await db.execute(select(User.id, User.name).where(User.id.in_([k for k in work if k])))).all())
    workload = [
        PersonWork(
            user_id=uid, name=names.get(uid, "Former member") if uid else "Unassigned", assigned=w["assigned"],
            completed=w["completed"], results=w["results"], estimate_minutes=w["estimate"], time_spent_minutes=w["time"],
        )
        for uid, w in work.items()
        if uid is not None or w["assigned"]
    ]
    workload.sort(key=lambda r: (r.user_id is None, -r.assigned, -r.results, r.name.lower()))

    order = {sid: s.position for sid, s in statuses.items()}

    def counts(d: dict[uuid.UUID, int]) -> list[StatusCount]:
        return [StatusCount(status_id=sid, count=n) for sid, n in sorted(d.items(), key=lambda x: order.get(x[0], 99)) if n]

    return ProjectDashboard(
        days=days,
        since=since,
        tiles=ProjectTiles(
            cases=cases or 0, active_runs=len(active_runs), active_total=active_total, active_completed=active_done,
            percent_complete=_pct(active_done, active_total), results=n_results, passed=passed,
            percent_passed=_pct(passed, n_results) if n_results else None, open_issues=open_issues or 0,
            overdue_runs=overdue,
        ),
        daily=[
            DailyStatus(date=since + timedelta(days=i), counts=counts(daily.get(since + timedelta(days=i), {})))
            for i in range(days)
        ],
        status_breakdown=counts(breakdown),
        workload=workload,
        failure_by_suite=failure_rates((sid, sname, keys.get(st), n) for sid, sname, st, n in per_suite),
        repository=await repository_stats(db, access),
    )


@router.get("/projects/{project_id}/dashboard/matrix", response_model=ExecutionMatrix)
async def execution_matrix(
    runs: int = Query(10, ge=1, le=20),
    suite_id: uuid.UUID | None = None,
    failing_only: bool = False,
    flaky_only: bool = Query(False, description="Only cases that both passed and failed in the shown runs"),
    access: Access = Depends(require_access("dashboard.view")),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ExecutionMatrix:
    """Test cases against the latest runs: each cell is the case's current status in that run."""
    key = ("matrix", access.project.id, runs, suite_id, failing_only, flaky_only)
    return await cached(
        key, lambda: _execution_matrix(runs, suite_id, failing_only, flaky_only, access, db),
        refresh=lambda: in_tenant(
            user.org_id, user.id, lambda s: _execution_matrix(runs, suite_id, failing_only, flaky_only, access, s)
        ),
    )


async def _execution_matrix(
    runs: int, suite_id: uuid.UUID | None, failing_only: bool, flaky_only: bool, access: Access, db: AsyncSession
) -> ExecutionMatrix:
    pid, pkey = access.project.id, access.project.key
    recent = list(
        (
            await db.scalars(
                select(TestRun)
                .where(TestRun.project_id == pid, TestRun.deleted_at.is_(None))
                .order_by(TestRun.created_at.desc())
                .limit(runs)
            )
        ).all()
    )
    recent.reverse()  # oldest on the left
    if not recent:
        return ExecutionMatrix(runs=[], rows=[], total_cases=0, limited=False)
    column = {r.id: i for i, r in enumerate(recent)}
    statuses = await statuses_by_id(db)
    failed = {sid for sid, s in statuses.items() if s.system_key == "failed"}
    passed = {sid for sid, s in statuses.items() if s.system_key == "passed"}

    query = (
        select(RunCase.run_id, RunCase.status_id, TestCase.id, TestCase.number, TestCase.title, TestSuite.name)
        .join(TestCase, TestCase.id == RunCase.case_id)
        .join(Section, Section.id == TestCase.section_id)
        .join(TestSuite, TestSuite.id == Section.suite_id)
        .where(RunCase.run_id.in_(list(column)), TestCase.deleted_at.is_(None))
    )
    if suite_id:
        query = query.where(TestSuite.id == suite_id)
    # Plain lists while counting: the latest runs can hold tens of thousands of cases, and only
    # MATRIX_ROWS of them are returned (load test, 5D-L).
    rows: dict[uuid.UUID, list] = {}  # case id -> [number, title, suite, cells, failures, flaky]
    for run_id, status_id, cid, number, title, suite in (await db.execute(query)).all():
        row = rows.get(cid)
        if row is None:
            row = rows[cid] = [number, title, suite, [None] * len(recent), 0, False]
        row[3][column[run_id]] = status_id
        row[4] += status_id in failed
    for row in rows.values():
        row[5] = row[4] > 0 and any(c in passed for c in row[3])
    found = [(cid, r) for cid, r in rows.items() if (r[4] or not failing_only) and (r[5] or not flaky_only)]
    found.sort(key=lambda x: (-x[1][4], x[1][0]))
    return ExecutionMatrix(
        runs=[MatrixRun(id=r.id, key=run_key(pkey, r.number), name=r.name, created_at=r.created_at) for r in recent],
        rows=[
            MatrixRow(
                case_id=cid, key=case_key(pkey, number), title=title, suite_name=suite, cells=cells,
                failures=failures, flaky=flaky,
            )
            for cid, (number, title, suite, cells, failures, flaky) in found[:MATRIX_ROWS]
        ],
        total_cases=len(found),
        limited=len(found) > MATRIX_ROWS,
        flaky_cases=sum(1 for r in rows.values() if r[5]),
    )
