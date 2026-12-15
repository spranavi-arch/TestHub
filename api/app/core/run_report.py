"""PDF run status report (4D), built by the worker with WeasyPrint.

The report shows what the run dashboard shows, with the same rules: time spent by other people only
with Dashboard › View (rule 5), and without Test Case › View only your own assigned cases (rule 6).
Files are kept for REPORT_DAYS days, then the worker deletes them and the download says so.
"""

import asyncio
import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from jinja2 import Environment, FileSystemLoader, select_autoescape
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import storage
from app.core.jobs import JobFailed, handler
from app.core.richtext import html_to_plain
from app.core.runs import statuses_by_id
from app.core.tracking import issue_key
from app.db import SystemSession
from app.models import Issue, Job, Organization, Result, ResultIssue, RunCase, User

KIND = "run.report_pdf"
REPORT_KINDS = (KIND, "report.build")  # every job that leaves a downloadable report (4F adds report.build)
REPORT_DAYS = 1
MAX_CASES = 500  # the PDF is laid out in memory; more ran the 0.5 GB worker out of memory (5D-L)
TEMPLATES = Environment(
    loader=FileSystemLoader(Path(__file__).resolve().parent.parent / "templates"),
    autoescape=select_autoescape(["html"]),
)


def _minutes(m: int | None) -> str:
    if not m:
        return "—"
    h, rest = divmod(int(m), 60)
    return f"{h}h {rest}m" if h and rest else f"{h}h" if h else f"{rest}m"


def _burndown_svg(points: list, width: int = 640, height: int = 170) -> dict | None:
    """Remaining vs ideal as SVG polylines. None when the run is too young to draw a line."""
    if len(points) < 2:
        return None
    top = max([p.remaining or 0 for p in points] + [p.ideal or 0 for p in points] + [1])
    pad_l, pad_b, pad_t = 34, 20, 8
    w, h = width - pad_l - 8, height - pad_b - pad_t
    step = w / (len(points) - 1)

    def xy(i: int, v: float) -> str:
        return f"{pad_l + i * step:.1f},{pad_t + h - h * v / top:.1f}"

    remaining = " ".join(xy(i, p.remaining) for i, p in enumerate(points) if p.remaining is not None)
    ideal = " ".join(xy(i, p.ideal) for i, p in enumerate(points) if p.ideal is not None)
    return {
        "width": width, "height": height, "remaining": remaining, "ideal": ideal, "top": top,
        "x0": pad_l, "y0": pad_t + h, "x1": pad_l + w, "yt": pad_t,
        "first": points[0].date, "last": points[-1].date,
    }


async def collect(db: AsyncSession, user: User, run_id: uuid.UUID, max_cases: int = MAX_CASES) -> dict[str, Any]:
    """Everything the report shows. Raises HTTPException (404/403) if the user can't see the run.
    max_cases: the PDF lists at most MAX_CASES; the CSV can list more."""
    from app.routers.dashboard import run_dashboard  # routers import core, not the other way round
    from app.routers.project_dashboard import _zone
    from app.routers.runs import _run_case_out, _run_case_query, load_run

    run, access = await load_run(db, user, run_id, "test_run.view")
    dash = await run_dashboard(run_id, user, db)
    statuses = await statuses_by_id(db)
    zone = _zone(user)
    org = await db.get(Organization, user.org_id)

    query = _run_case_query().where(RunCase.run_id == run.id)
    if not access.can("test_case.view"):  # rule 6
        query = query.where(RunCase.assignee_id == user.id)
    rows = (await db.execute(query.order_by(RunCase.position).limit(max_cases + 1))).all()
    cases = [_run_case_out(r, access.project.key) for r in rows[:max_cases]]

    # Failed and blocked cases, with their latest result's comment and linked issues.
    trouble = [c for c in cases if statuses[c.status_id].system_key in ("failed", "blocked")]
    latest: dict[uuid.UUID, tuple] = {}
    if trouble:
        for rc_id, rid, comment, at, by in (
            await db.execute(
                select(Result.run_case_id, Result.id, Result.comment, Result.created_at, User.name)
                .outerjoin(User, User.id == Result.created_by)
                .where(Result.run_case_id.in_([c.id for c in trouble]))
                .order_by(Result.created_at.desc(), Result.id.desc())
            )
        ).all():
            latest.setdefault(rc_id, (rid, comment, at, by))
    issues: dict[uuid.UUID, list[str]] = defaultdict(list)
    if latest and access.can("issue.view"):
        for rid, number, title in (
            await db.execute(
                select(ResultIssue.result_id, Issue.number, Issue.title)
                .join(Issue, Issue.id == ResultIssue.issue_id)
                .where(ResultIssue.result_id.in_([v[0] for v in latest.values()]), Issue.deleted_at.is_(None))
                .order_by(Issue.number)
            )
        ).all():
            issues[rid].append(f"{issue_key(access.project.key, number)} {title}")
    failures = []
    for c in trouble:
        rid, comment, at, by = latest.get(c.id, (None, "", None, None))
        failures.append({
            "case": c, "status": statuses[c.status_id], "comment": html_to_plain(comment or ""),
            "by": by, "at": at.astimezone(zone) if at else None, "issues": issues.get(rid, []),
        })

    s = dash.run
    passed = sum(c.count for c in s.counts if statuses[c.status_id].system_key == "passed")
    tested = sum(c.count for c in s.counts if statuses[c.status_id].system_key != "untested")
    today = datetime.now(zone).date()
    now = datetime.now(zone)
    return {
        "org": org.name if org else "",
        "project": access.project,
        "run": s,
        "details": dash.details,
        "generated_at": now,
        "generated_by": user.name,
        "percent_passed": round(100 * passed / tested) if tested else None,
        "remaining": s.total - s.completed,
        "overdue": bool(s.deadline and s.deadline < today and s.completed < s.total),
        "status_rows": [
            {"status": statuses[c.status_id], "count": c.count, "pct": 100 * c.count / s.total if s.total else 0}
            for c in s.counts
        ],
        "statuses": statuses,
        "burndown": _burndown_svg(dash.burndown) if (today - s.created_at.astimezone(zone).date()).days >= 2 else None,
        "sections": dash.breakdown_by_section,
        "suites": dash.failure_by_suite,
        "workload": dash.workload,
        "total_estimate": dash.total_estimate_minutes,
        "total_time": dash.total_time_spent_minutes,
        "can_see_time": dash.can_see_everyones_time,
        "failures": failures,
        "cases": cases,
        "cases_capped": len(rows) > max_cases,
        "only_mine": not access.can("test_case.view"),
        "zone": zone,
        "minutes": _minutes,
    }


def render_html(data: dict[str, Any]) -> str:
    return TEMPLATES.get_template("run_report.html").render(**data)


def render_pdf(html: str) -> bytes:
    from weasyprint import HTML  # heavy import: only in the worker, only when needed

    return HTML(string=html).write_pdf()


def report_filename(run_key: str, when: datetime) -> str:
    return f"{run_key}-run-report-{when.date().isoformat()}.pdf"


@handler(KIND)
async def build_run_report(db: AsyncSession, job: Job, user: User) -> dict[str, Any]:
    try:
        data = await collect(db, user, uuid.UUID(job.payload["run_id"]))
    except HTTPException:
        raise JobFailed("You can no longer see this test run.") from None
    pdf = await asyncio.to_thread(render_pdf, render_html(data))
    blob = f"{user.org_id}/reports/{job.id}.pdf"
    await storage.put_bytes(blob, pdf)
    return {"blob": blob, "filename": report_filename(data["run"].key, data["generated_at"]), "size": len(pdf)}


async def expire_reports(now: datetime | None = None) -> int:
    """Delete report files (PDF, CSV, zip) older than REPORT_DAYS. The job stays, marked expired. Returns how many."""
    cutoff = (now or datetime.now(UTC)) - timedelta(days=REPORT_DAYS)
    async with SystemSession() as s, s.begin():
        jobs = (
            await s.scalars(
                select(Job).where(Job.kind.in_(REPORT_KINDS), Job.status == "done", Job.finished_at < cutoff).with_for_update()
            )
        ).all()
        count = 0
        for job in jobs:
            blob = (job.result or {}).get("blob")
            if not blob:
                continue
            await storage.delete_blob(blob)
            job.result = {k: v for k, v in job.result.items() if k != "blob"} | {"expired": True}
            count += 1
        return count
