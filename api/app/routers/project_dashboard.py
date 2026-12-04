"""Project dashboard (Dashboard › View) and the execution matrix.

"Active runs" are runs that are neither locked nor deleted (locking is how a lead closes a run).
"Complete" means the case's current status is flagged final. Days are counted in the viewer's
time zone.
"""

import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cases import case_key
from app.core.csv_export import csv_response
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
    """rows: (suite_id, suite_name, status system_key) per result. Worst suites first."""
    per: dict[uuid.UUID, list] = {}
    for suite_id, name, key in rows:
        entry = per.setdefault(suite_id, [name, 0, 0])
        entry[2] += 1
        entry[1] += key == "failed"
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
    pid = access.project.id
    zone = _zone(user)
    today = datetime.now(zone).date()
    since = today - timedelta(days=days - 1)
    since_at = datetime.combine(since, datetime.min.time(), tzinfo=zone).astimezone(UTC)
    statuses = await statuses_by_id(db)
    final = {sid for sid, s in statuses.items() if s.is_final}
    keys = {sid: s.system_key for sid, s in statuses.items()}

    # ---- cases in active runs (current status, assignee, estimate)
    active = (
        await db.execute(
            select(TestRun.id, TestRun.deadline, RunCase.status_id, RunCase.assignee_id, TestCaseVersion.estimate_minutes)
            .join(RunCase, RunCase.run_id == TestRun.id)
            .join(TestCaseVersion, TestCaseVersion.id == RunCase.case_version_id)
            .where(TestRun.project_id == pid, TestRun.deleted_at.is_(None), TestRun.is_locked.is_(False))
        )
    ).all()
    active_runs = set(
        (
            await db.scalars(
                select(TestRun.id).where(TestRun.project_id == pid, TestRun.deleted_at.is_(None), TestRun.is_locked.is_(False))
            )
        ).all()
    )
    per_run: dict[uuid.UUID, list] = defaultdict(lambda: [0, 0, None])  # total, done, deadline
    breakdown: dict[uuid.UUID, int] = defaultdict(int)
    work: dict[uuid.UUID | None, dict] = defaultdict(
        lambda: {"assigned": 0, "completed": 0, "results": 0, "estimate": 0, "time": 0}
    )
    for run_id, deadline, status_id, assignee, estimate in active:
        r = per_run[run_id]
        r[0] += 1
        r[1] += status_id in final
        r[2] = deadline
        breakdown[status_id] += 1
        w = work[assignee]
        w["assigned"] += 1
        w["completed"] += status_id in final
        w["estimate"] += estimate or 0
    active_total = sum(r[0] for r in per_run.values())
    active_done = sum(r[1] for r in per_run.values())
    overdue = sum(1 for total, done, deadline in per_run.values() if deadline and deadline < today and done < total)

    # ---- results in the range
    day_col = func.date(func.timezone(str(zone), Result.created_at))
    results = (
        await db.execute(
            select(day_col, Result.status_id, Result.created_by, Result.time_spent_min, TestSuite.id, TestSuite.name)
            .join(RunCase, RunCase.id == Result.run_case_id)
            .join(TestRun, TestRun.id == RunCase.run_id)
            .join(TestCase, TestCase.id == RunCase.case_id)
            .join(Section, Section.id == TestCase.section_id)
            .join(TestSuite, TestSuite.id == Section.suite_id)
            .where(TestRun.project_id == pid, TestRun.deleted_at.is_(None), Result.created_at >= since_at)
        )
    ).all()
    daily: dict[date, dict[uuid.UUID, int]] = defaultdict(lambda: defaultdict(int))
    passed = 0
    for day, status_id, author, minutes, _sid, _sname in results:
        daily[day][status_id] += 1
        passed += keys.get(status_id) == "passed"
        if author is not None:
            work[author]["results"] += 1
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
            percent_complete=_pct(active_done, active_total), results=len(results), passed=passed,
            percent_passed=_pct(passed, len(results)) if results else None, open_issues=open_issues or 0,
            overdue_runs=overdue,
        ),
        daily=[
            DailyStatus(date=since + timedelta(days=i), counts=counts(daily.get(since + timedelta(days=i), {})))
            for i in range(days)
        ],
        status_breakdown=counts(breakdown),
        workload=workload,
        failure_by_suite=failure_rates((sid, sname, keys.get(st)) for _d, st, _a, _m, sid, sname in results),
        repository=await repository_stats(db, access),
    )


@router.get("/projects/{project_id}/dashboard/matrix", response_model=ExecutionMatrix)
async def execution_matrix(
    runs: int = Query(10, ge=1, le=20),
    suite_id: uuid.UUID | None = None,
    failing_only: bool = False,
    flaky_only: bool = Query(False, description="Only cases that both passed and failed in the shown runs"),
    access: Access = Depends(require_access("dashboard.view")),
    db: AsyncSession = Depends(get_db),
) -> ExecutionMatrix:
    """Test cases against the latest runs: each cell is the case's current status in that run."""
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
    rows: dict[uuid.UUID, MatrixRow] = {}
    for run_id, status_id, cid, number, title, suite in (await db.execute(query)).all():
        row = rows.get(cid)
        if row is None:
            row = rows[cid] = MatrixRow(
                case_id=cid, key=case_key(pkey, number), title=title, suite_name=suite,
                cells=[None] * len(recent), failures=0,
            )
        row.cells[column[run_id]] = status_id
        row.failures += status_id in failed
    for row in rows.values():
        row.flaky = row.failures > 0 and any(c in passed for c in row.cells)
    found = [r for r in rows.values() if (r.failures or not failing_only) and (r.flaky or not flaky_only)]
    found.sort(key=lambda r: (-r.failures, int(r.key.rsplit("-", 1)[1])))
    return ExecutionMatrix(
        runs=[MatrixRun(id=r.id, key=run_key(pkey, r.number), name=r.name, created_at=r.created_at) for r in recent],
        rows=found[:MATRIX_ROWS],
        total_cases=len(found),
        limited=len(found) > MATRIX_ROWS,
        flaky_cases=sum(1 for r in rows.values() if r.flaky),
    )


DashboardCard = Literal["daily", "status", "people", "suites", "automation", "matrix"]


@router.get("/projects/{project_id}/dashboard/export.csv")
async def dashboard_csv(
    card: DashboardCard,
    days: int = Query(30, ge=1, le=366),
    runs: int = Query(10, ge=1, le=20),
    suite_id: uuid.UUID | None = None,
    failing_only: bool = False,
    flaky_only: bool = False,
    access: Access = Depends(require_access("dashboard.view")),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """One dashboard card as CSV, with the same numbers the card shows."""
    pkey = access.project.key
    statuses = await statuses_by_id(db)
    ordered = sorted(statuses.values(), key=lambda s: s.position)
    name = lambda sid: statuses[sid].name if sid in statuses else ""  # noqa: E731
    if card == "matrix":
        m = await execution_matrix(runs, suite_id, failing_only, flaky_only, access, db)
        return csv_response(
            f"{pkey}-execution-matrix",
            ["Case", "Title", "Suite", *[r.key for r in m.runs], "Failures", "Flaky"],
            ([r.key, r.title, r.suite_name, *[name(c) if c else "" for c in r.cells], r.failures, r.flaky] for r in m.rows),
        )
    d = await project_dashboard(days, access, user, db)
    if card == "daily":
        by_day = [{c.status_id: c.count for c in day.counts} for day in d.daily]
        return csv_response(
            f"{pkey}-results-per-day",
            ["Date", *[s.name for s in ordered], "Total"],
            ([day.date.isoformat(), *[counts.get(s.id, 0) for s in ordered], sum(counts.values())]
             for day, counts in zip(d.daily, by_day, strict=True)),
        )
    if card == "status":
        return csv_response(
            f"{pkey}-active-runs-by-status", ["Status", "Cases"], ([name(c.status_id), c.count] for c in d.status_breakdown)
        )
    if card == "people":
        return csv_response(
            f"{pkey}-workload",
            ["Person", "Assigned", "Completed", "Results", "Estimate (min)", "Time spent (min)"],
            ([w.name, w.assigned, w.completed, w.results, w.estimate_minutes, w.time_spent_minutes] for w in d.workload),
        )
    if card == "suites":
        return csv_response(
            f"{pkey}-failure-rate-by-suite",
            ["Suite", "Failed", "Results", "Failure rate (%)"],
            ([f.suite_name, f.failed, f.total, f.rate] for f in d.failure_by_suite),
        )
    repo = d.repository
    assert repo is not None
    rows = [[s.suite_name, s.cases, s.automated, s.cases - s.automated, _pct(s.automated, s.cases)] for s in repo.by_suite]
    rows.append(["All suites", repo.cases, repo.automated, repo.cases - repo.automated, repo.percent_automated])
    return csv_response(f"{pkey}-automation", ["Suite", "Cases", "Automated", "Manual", "Automated (%)"], rows)
