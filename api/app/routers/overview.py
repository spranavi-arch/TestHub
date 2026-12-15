"""All-projects overview (4C): one row per project and one per person, across every project where
the person has Dashboard › View (admins: every project). The numbers match the project dashboards:
"active" runs are neither locked nor deleted, pass/fail come from the status meaning (system key),
and days are counted in the viewer's time zone.
"""

import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import cached, in_tenant
from app.core.permissions import projects_with_permissions
from app.core.runs import statuses_by_id
from app.core.tenancy import get_current_user, get_db
from app.models import Issue, Result, RunCase, TestCase, TestCaseVersion, TestRun, User
from app.routers.project_dashboard import CLOSED_ISSUES, _pct, _zone
from app.schemas.dashboard import OverviewOut, PersonOverviewRow, ProjectOverviewRow

router = APIRouter(tags=["dashboards"])


@router.get("/overview", response_model=OverviewOut)
async def overview(
    days: int = Query(30, description="7, 30 or 90", ge=1, le=366),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> OverviewOut:
    return await overview_for(days, user, db, "dashboard.view")


async def overview_for(days: int, user: User, db: AsyncSession, permission: str) -> OverviewOut:
    """The overview over the projects where the user has `permission` (Dashboard or, for reports, Reports › View).
    Kept for up to a minute (app.core.cache) for everyone who sees the same projects in the same time zone."""
    zone = _zone(user)
    projects = [p for p, perms in await projects_with_permissions(db, user) if permission in perms]
    if not projects:
        today = datetime.now(zone).date()
        return OverviewOut(days=days, since=today - timedelta(days=days - 1), projects=[], people=[])
    key = ("overview", tuple(sorted(str(p.id) for p in projects)), days, str(zone))
    return await cached(
        key, lambda: _overview(days, zone, projects, db),
        refresh=lambda: in_tenant(user.org_id, user.id, lambda s: _overview(days, zone, projects, s)),
    )


async def _overview(days: int, zone, projects: list, db: AsyncSession) -> OverviewOut:
    today = datetime.now(zone).date()
    since = today - timedelta(days=days - 1)
    since_at = datetime.combine(since, datetime.min.time(), tzinfo=zone).astimezone(UTC)
    pids = [p.id for p in projects]
    statuses = await statuses_by_id(db)
    final = [sid for sid, s in statuses.items() if s.is_final]
    passed = [sid for sid, s in statuses.items() if s.system_key == "passed"]
    failed = [sid for sid, s in statuses.items() if s.system_key == "failed"]
    live_run = (TestRun.project_id.in_(pids), TestRun.deleted_at.is_(None))
    active_run = (*live_run, TestRun.is_locked.is_(False))

    cases = {
        pid: (n, auto)
        for pid, n, auto in (
            await db.execute(
                select(TestCase.project_id, func.count(), func.count().filter(TestCase.is_automated.is_(True)))
                .where(TestCase.project_id.in_(pids), TestCase.deleted_at.is_(None))
                .group_by(TestCase.project_id)
            )
        ).all()
    }
    active = dict(
        (await db.execute(select(TestRun.project_id, func.count()).where(*active_run).group_by(TestRun.project_id))).all()
    )
    overdue: dict[uuid.UUID, int] = defaultdict(int)
    for pid, total, done in (
        await db.execute(
            select(TestRun.project_id, func.count(RunCase.id), func.count().filter(RunCase.status_id.in_(final)))
            .join(RunCase, RunCase.run_id == TestRun.id)
            .where(*active_run, TestRun.deadline < today)
            .group_by(TestRun.id, TestRun.project_id)
        )
    ).all():
        overdue[pid] += done < total
    results = {
        pid: (n, p, f)
        for pid, n, p, f in (
            await db.execute(
                select(
                    Result.project_id,
                    func.count(),
                    func.count().filter(Result.status_id.in_(passed)),
                    func.count().filter(Result.status_id.in_(failed)),
                )
                .select_from(Result)
                .join(TestRun, TestRun.id == Result.run_id)
                .where(Result.project_id.in_(pids), TestRun.deleted_at.is_(None), Result.created_at >= since_at)
                .group_by(Result.project_id)
            )
        ).all()
    }
    issues = dict(
        (
            await db.execute(
                select(Issue.project_id, func.count())
                .where(Issue.project_id.in_(pids), Issue.deleted_at.is_(None), Issue.status.not_in(CLOSED_ISSUES))
                .group_by(Issue.project_id)
            )
        ).all()
    )
    rows = []
    for p in sorted(projects, key=lambda p: p.name.lower()):
        n_cases, n_auto = cases.get(p.id, (0, 0))
        n_results, n_passed, n_failed = results.get(p.id, (0, 0, 0))
        rows.append(
            ProjectOverviewRow(
                project_id=p.id, key=p.key, name=p.name, cases=n_cases, automated=n_auto,
                percent_automated=_pct(n_auto, n_cases), active_runs=active.get(p.id, 0), overdue_runs=overdue[p.id],
                results=n_results, passed=n_passed, failed=n_failed,
                percent_passed=_pct(n_passed, n_results) if n_results else None, open_issues=issues.get(p.id, 0),
            )
        )

    # ---- people: results recorded in the range, and work still to do in active runs
    people: dict[uuid.UUID, dict] = defaultdict(lambda: {"results": 0, "remaining": 0, "estimate": 0, "projects": set()})
    for uid, pid, n in (
        await db.execute(
            select(Result.created_by, Result.project_id, func.count())
            .join(TestRun, TestRun.id == Result.run_id)
            .where(
                Result.project_id.in_(pids), TestRun.deleted_at.is_(None), Result.created_at >= since_at,
                Result.created_by.is_not(None),
            )
            .group_by(Result.created_by, Result.project_id)
        )
    ).all():
        people[uid]["results"] += n
        people[uid]["projects"].add(pid)
    for uid, pid, n, minutes in (
        await db.execute(
            select(RunCase.assignee_id, TestRun.project_id, func.count(), func.coalesce(func.sum(TestCaseVersion.estimate_minutes), 0))
            .join(TestRun, TestRun.id == RunCase.run_id)
            .join(TestCaseVersion, TestCaseVersion.id == RunCase.case_version_id)
            .where(*active_run, RunCase.assignee_id.is_not(None), RunCase.status_id.not_in(final))
            .group_by(RunCase.assignee_id, TestRun.project_id)
        )
    ).all():
        people[uid]["remaining"] += n
        people[uid]["estimate"] += int(minutes)
        people[uid]["projects"].add(pid)
    names = dict((await db.execute(select(User.id, User.name).where(User.id.in_(list(people))))).all()) if people else {}
    person_rows = [
        PersonOverviewRow(
            user_id=uid, name=names.get(uid, "Former member"), results=w["results"], remaining=w["remaining"],
            remaining_estimate_minutes=w["estimate"], projects=len(w["projects"]),
        )
        for uid, w in people.items()
    ]
    person_rows.sort(key=lambda r: (-r.remaining, -r.results, r.name.lower()))
    return OverviewOut(days=days, since=since, projects=rows, people=person_rows)
