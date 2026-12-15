"""Reports (4F): the one place to download numbers, as PDF or CSV.

A report is asked for with POST /reports and built by the worker (job kind KIND). Who may ask:
admins, and people whose role has Reports › View in the project (for reports across projects, only
the projects where they have it count). What a report shows follows the same rules as the screens it
comes from: issues only with Issues › View, other people's time only with Dashboard › View, and
without Test cases › View only your own cases.

Every builder returns a Report (title, scope, summary figures, tables). PDF renders it with one
template; CSV is one file per table, zipped when there is more than one. The run report keeps its
own richer PDF (core/run_report.py); its CSV comes from here.
"""

import asyncio
import csv
import io
import uuid
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import HTTPException, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import storage
from app.core.cases import case_key
from app.core.csv_export import safe_cell
from app.core.jobs import JobFailed, handler
from app.core.permissions import Access, check_access, projects_with_permissions
from app.core.run_report import TEMPLATES, collect, render_pdf
from app.core.runs import run_key, statuses_by_id
from app.core.tracking import issue_key, linked_cases, requirement_key
from app.models import Issue, Job, Organization, Requirement, Result, ResultIssue, RunCase, TestCase, TestRun, User

KIND = "report.build"
PERMISSION = "report.view"

ReportType = Literal[
    "run", "project_summary", "execution_history", "traceability", "defects", "team_activity", "project_comparison"
]
ReportFormat = Literal["pdf", "csv"]

# What each report needs: a run, a project, or neither (across the projects you have Reports access to).
SCOPE: dict[str, str] = {
    "run": "run",
    "project_summary": "project",
    "execution_history": "project",
    "traceability": "project",
    "defects": "project",
    "team_activity": "projects",
    "project_comparison": "projects",
}
TITLES = {
    "run": "Run report",
    "project_summary": "Project summary",
    "execution_history": "Execution history",
    "traceability": "Requirement traceability",
    "defects": "Defects",
    "team_activity": "Team activity",
    "project_comparison": "Project comparison",
}
ISSUE_STATUS_LABELS = {
    "new": "New", "in_progress": "In progress", "resolved": "Resolved", "blocked": "Blocked", "closed": "Closed",
}
REQUIREMENT_STATUS_LABELS = {
    "not_tested": "Not tested", "in_progress": "In progress", "passed": "Passed", "failed": "Failed",
    "blocked": "Blocked",
}
MAX_ROWS = 20_000  # per table; a PDF this long is already more than anyone reads
# PDFs are laid out in memory, about 0.25 MB per table row: 2,000 rows ran the worker (0.5 GB in
# Azure) out of memory in the load test (5D-L). The CSV of the same report keeps every row.
PDF_MAX_ROWS = 500


class ReportRequest(BaseModel):
    type: ReportType
    format: ReportFormat = "pdf"
    project_id: uuid.UUID | None = None
    run_id: uuid.UUID | None = None
    days: int = Field(30, ge=1, le=366, description="The period: the last N days, today included")
    runs: int = Field(10, ge=1, le=20, description="Execution history: how many recent runs")
    suite_id: uuid.UUID | None = None
    failing_only: bool = False
    flaky_only: bool = False

    @model_validator(mode="after")
    def _scope(self):
        need = SCOPE[self.type]
        if need == "run" and not self.run_id:
            raise ValueError("Choose a test run")
        if need == "project" and not self.project_id:
            raise ValueError("Choose a project")
        return self


@dataclass
class Table:
    title: str
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool = False


@dataclass
class Report:
    title: str
    scope: str
    filename: str  # without extension
    summary: list[tuple[str, Any]] = field(default_factory=list)
    tables: list[Table] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _table(title: str, columns: list[str], rows) -> Table:
    rows = list(rows)
    return Table(title, columns, rows[:MAX_ROWS], truncated=len(rows) > MAX_ROWS)


def _period(days: int) -> str:
    return "Today" if days == 1 else f"Last {days} days"


def _slug(text: str) -> str:
    return "".join(c if c.isalnum() else "-" for c in text.lower()).strip("-")


# ---------------------------------------------------------------- who may ask for what


async def project_access(db: AsyncSession, user: User, project_id: uuid.UUID) -> Access:
    """Reports › View on the project (404 when it isn't yours to see, 403 without the permission)."""
    return await check_access(db, user, project_id, PERMISSION)


async def report_projects(db: AsyncSession, user: User) -> list:
    """Every live project where the user may create reports, in project order."""
    return [p for p, perms in await projects_with_permissions(db, user) if PERMISSION in perms]


async def check_request(db: AsyncSession, user: User, req: ReportRequest) -> uuid.UUID | None:
    """Raises 403/404 when the user may not create this report. Returns the project it is about, if one."""
    need = SCOPE[req.type]
    if need == "run":
        from app.routers.runs import load_run  # routers import core, not the other way round

        run, _ = await load_run(db, user, req.run_id, "test_run.view")
        await project_access(db, user, run.project_id)
        return run.project_id
    if need == "project":
        await project_access(db, user, req.project_id)
        return req.project_id
    if not await report_projects(db, user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Missing permission: {PERMISSION}")
    return None


# ---------------------------------------------------------------- the reports


async def run_report(db: AsyncSession, user: User, req: ReportRequest) -> Report:
    """The run report's tables (the CSV; the PDF is drawn from the run report template)."""
    data = await collect(db, user, req.run_id, max_cases=MAX_ROWS)
    s, statuses = data["run"], data["statuses"]
    minutes = data["minutes"]
    ordered = sorted(statuses.values(), key=lambda x: x.position)
    report = Report(
        title=f"{s.key} {s.name}",
        scope=f"{data['project'].name} · test run",
        filename=f"{s.key}-run-report",
        summary=[
            ("Cases", s.total), ("Completed", s.completed), ("Remaining", data["remaining"]),
            ("Passed", f"{data['percent_passed']}%" if data["percent_passed"] is not None else "—"),
        ],
    )
    report.tables.append(_table(
        "Cases",
        ["Case", "Title", "Suite", "Section", "Priority", "Status", "Assignee", "Last result"],
        ([c.key, c.title, c.suite_name, c.section_name, c.priority, statuses[c.status_id].name,
          c.assignee_name or "", c.last_result_at.astimezone(data["zone"]).strftime("%Y-%m-%d %H:%M") if c.last_result_at else ""]
         for c in data["cases"]),
    ))
    report.tables.append(_table(
        "By section",
        ["Suite", "Section", *[x.name for x in ordered], "Total"],
        ([b.suite_name, b.section_name, *[{c.status_id: c.count for c in b.counts}.get(x.id, 0) for x in ordered], b.total]
         for b in data["sections"]),
    ))
    report.tables.append(_table(
        "Workload",
        ["Person", "Cases", "Completed", "Estimate", "Time spent"],
        ([w.name, w.cases, w.completed, minutes(w.estimate_minutes),
          minutes(w.time_spent_minutes) if w.time_spent_minutes is not None else "hidden"] for w in data["workload"]),
    ))
    report.tables.append(_table(
        "Failed and blocked",
        ["Case", "Title", "Status", "Comment", "By", "Issues"],
        ([f["case"].key, f["case"].title, f["status"].name, f["comment"], f["by"] or "", "; ".join(f["issues"])]
         for f in data["failures"]),
    ))
    if data["only_mine"]:
        report.notes.append("Only your own cases: you can't see this project's test cases.")
    if data["cases_capped"]:
        report.notes.append(f"The case list stops at {MAX_ROWS:,} cases.")
    return report


async def project_summary(db: AsyncSession, user: User, req: ReportRequest) -> Report:
    from app.routers.project_dashboard import _pct, project_dashboard

    access = await project_access(db, user, req.project_id)
    d = await project_dashboard(req.days, access, user, db)
    statuses = await statuses_by_id(db)
    ordered = sorted(statuses.values(), key=lambda x: x.position)
    name = lambda sid: statuses[sid].name if sid in statuses else ""  # noqa: E731
    t = d.tiles
    p = access.project
    report = Report(
        title=f"{p.key} {p.name}",
        scope=f"Project summary · {_period(req.days)} (since {d.since.isoformat()})",
        filename=f"{p.key}-project-summary",
        summary=[
            ("Test cases", t.cases), ("Active runs", t.active_runs), ("Complete", f"{t.percent_complete}%"),
            ("Results", t.results),
            ("Passed", f"{t.percent_passed}%" if t.percent_passed is not None else "—"),
            ("Open issues", t.open_issues), ("Overdue runs", t.overdue_runs),
        ],
    )
    report.tables.append(_table(
        "Results per day",
        ["Date", *[x.name for x in ordered], "Total"],
        ([day.date.isoformat(), *[counts.get(x.id, 0) for x in ordered], sum(counts.values())]
         for day, counts in ((day, {c.status_id: c.count for c in day.counts}) for day in d.daily)),
    ))
    report.tables.append(_table(
        "Status of active runs", ["Status", "Cases"], ([name(c.status_id), c.count] for c in d.status_breakdown)
    ))
    report.tables.append(_table(
        "Failure rate by suite", ["Suite", "Failed", "Results", "Failure rate (%)"],
        ([f.suite_name, f.failed, f.total, f.rate] for f in d.failure_by_suite),
    ))
    report.tables.append(_table(
        "Workload",
        ["Person", "Assigned", "Completed", "Results", "Estimate (min)", "Time spent (min)"],
        ([w.name, w.assigned, w.completed, w.results, w.estimate_minutes, w.time_spent_minutes] for w in d.workload),
    ))
    repo = d.repository
    if repo is not None:
        rows = [[s.suite_name, s.cases, s.automated, s.cases - s.automated, _pct(s.automated, s.cases)] for s in repo.by_suite]
        rows.append(["All suites", repo.cases, repo.automated, repo.cases - repo.automated, repo.percent_automated])
        report.tables.append(_table("Automation by suite", ["Suite", "Cases", "Automated", "Manual", "Automated (%)"], rows))
        report.tables.append(_table(
            "Cases by priority and type", ["Group", "Value", "Cases"],
            [["Priority", x.label.capitalize(), x.count] for x in repo.by_priority]
            + [["Type", x.label, x.count] for x in repo.by_type],
        ))
        if repo.requirements is not None:
            report.summary.append(("Requirements", repo.requirements))
            report.summary.append(("Without cases", repo.uncovered_requirements))
    return report


async def execution_history(db: AsyncSession, user: User, req: ReportRequest) -> Report:
    from app.routers.project_dashboard import execution_matrix

    access = await project_access(db, user, req.project_id)
    m = await execution_matrix(req.runs, req.suite_id, req.failing_only, req.flaky_only, access, user, db)
    statuses = await statuses_by_id(db)
    name = lambda sid: statuses[sid].name if sid in statuses else ""  # noqa: E731
    p = access.project
    which = ", ".join(w for w, on in (("failing only", req.failing_only), ("flaky only", req.flaky_only)) if on)
    report = Report(
        title=f"{p.key} {p.name}",
        scope=f"Execution history · last {len(m.runs)} runs" + (f" · {which}" if which else ""),
        filename=f"{p.key}-execution-history",
        summary=[("Cases", m.total_cases), ("Flaky", m.flaky_cases), ("Runs", len(m.runs))],
    )
    report.tables.append(_table(
        "Cases by run (oldest run first)",
        ["Case", "Title", "Suite", *[r.key for r in m.runs], "Failures", "Flaky"],
        ([r.key, r.title, r.suite_name, *[name(c) if c else "" for c in r.cells], r.failures, r.flaky] for r in m.rows),
    ))
    if m.limited:
        report.notes.append(f"Shows the first {len(m.rows)} of {m.total_cases} cases.")
    return report


async def traceability(db: AsyncSession, user: User, req: ReportRequest) -> Report:
    from app.routers.requirements import statuses_for

    access = await project_access(db, user, req.project_id)
    if not access.can("requirement.view"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing permission: requirement.view")
    p = access.project
    reqs = list((await db.scalars(
        select(Requirement).where(Requirement.project_id == p.id, Requirement.deleted_at.is_(None))
        .order_by(Requirement.number)
    )).all())
    links = await linked_cases(db, p.id, p.key, reqs)
    derived, trends = await statuses_for(db, links)
    statuses = await statuses_by_id(db)
    case_ids = list({c for cases in links.values() for c in cases})
    cases = {
        cid: (number, title)
        for cid, number, title in (await db.execute(
            select(TestCase.id, TestCase.number, TestCase.title).where(TestCase.id.in_(case_ids))
        )).all()
    } if case_ids else {}

    # Open issues found on each case's results (only with Issues › View).
    issues: dict[uuid.UUID, set[str]] = defaultdict(set)
    if case_ids and access.can("issue.view"):
        for cid, number in (await db.execute(
            select(RunCase.case_id, Issue.number)
            .join(Result, Result.run_case_id == RunCase.id)
            .join(ResultIssue, ResultIssue.result_id == Result.id)
            .join(Issue, Issue.id == ResultIssue.issue_id)
            .where(RunCase.case_id.in_(case_ids), Issue.deleted_at.is_(None))
        )).all():
            issues[cid].add(issue_key(p.key, number))

    rows = []
    for r in reqs:
        linked = links[r.id]
        if not linked:
            rows.append([requirement_key(p.key, r.number), r.name, r.external_id or "", "Not tested", "", "", "", "",
                         "No test cases"])
            continue
        for cid in sorted(linked, key=lambda c: cases.get(c, (0, ""))[0]):
            number, title = cases.get(cid, (0, ""))
            trend = trends.get(cid, [])
            latest = statuses[trend[-1]].name if trend and trend[-1] in statuses else "Untested"
            rows.append([
                requirement_key(p.key, r.number), r.name, r.external_id or "",
                REQUIREMENT_STATUS_LABELS.get(derived[r.id], derived[r.id]),
                case_key(p.key, number), title, latest, ", ".join(sorted(issues.get(cid, set()))),
                "Linked" if linked[cid] == "link" else "By reference",
            ])
    by_status = defaultdict(int)
    for r in reqs:
        by_status[derived[r.id]] += 1
    report = Report(
        title=f"{p.key} {p.name}",
        scope="Requirement traceability",
        filename=f"{p.key}-traceability",
        summary=[("Requirements", len(reqs)), ("Without cases", sum(1 for r in reqs if not links[r.id]))]
        + [(REQUIREMENT_STATUS_LABELS[k], by_status[k]) for k in REQUIREMENT_STATUS_LABELS if by_status[k]],
    )
    report.tables.append(_table(
        "Requirements and their test cases",
        ["Requirement", "Name", "External ID", "Status", "Case", "Case title", "Latest result", "Issues", "How"],
        rows,
    ))
    if not access.can("issue.view"):
        report.notes.append("Issues are left out: you can't see this project's issues.")
    return report


async def defects(db: AsyncSession, user: User, req: ReportRequest) -> Report:
    from app.routers.project_dashboard import _zone

    access = await project_access(db, user, req.project_id)
    if not access.can("issue.view"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing permission: issue.view")
    p = access.project
    zone = _zone(user)
    since = datetime.now(zone).date() - timedelta(days=req.days - 1)
    since_at = datetime.combine(since, datetime.min.time(), tzinfo=zone).astimezone(UTC)
    found = (await db.execute(
        select(Issue, User.name)
        .outerjoin(User, User.id == Issue.assignee_id)
        .where(Issue.project_id == p.id, Issue.deleted_at.is_(None), Issue.created_at >= since_at)
        .order_by(Issue.number)
    )).all()
    reporters = dict((await db.execute(
        select(User.id, User.name).where(User.id.in_([i.reporter_id for i, _ in found if i.reporter_id]))
    )).all()) if found else {}
    # Where each issue was found: the runs and cases of the results it is linked to.
    where: dict[uuid.UUID, set[str]] = defaultdict(set)
    if found:
        for iid, rnum, cnum in (await db.execute(
            select(ResultIssue.issue_id, TestRun.number, TestCase.number)
            .join(Result, Result.id == ResultIssue.result_id)
            .join(RunCase, RunCase.id == Result.run_case_id)
            .join(TestRun, TestRun.id == RunCase.run_id)
            .join(TestCase, TestCase.id == RunCase.case_id)
            .where(ResultIssue.issue_id.in_([i.id for i, _ in found]))
        )).all():
            where[iid].add(f"{run_key(p.key, rnum)} {case_key(p.key, cnum)}")
    by_status = defaultdict(int)
    for i, _ in found:
        by_status[i.status] += 1
    report = Report(
        title=f"{p.key} {p.name}",
        scope=f"Defects · raised in the {_period(req.days).lower()} (since {since.isoformat()})",
        filename=f"{p.key}-defects",
        summary=[("Raised", len(found))]
        + [(ISSUE_STATUS_LABELS.get(k, k), by_status[k]) for k in ISSUE_STATUS_LABELS if by_status[k]],
    )
    report.tables.append(_table(
        "Issues",
        ["Issue", "Title", "Status", "Priority", "Assignee", "Reported by", "Raised", "Found in"],
        ([issue_key(p.key, i.number), i.title, ISSUE_STATUS_LABELS.get(i.status, i.status), i.priority.capitalize(),
          assignee or "", reporters.get(i.reporter_id, ""), i.created_at.astimezone(zone).date().isoformat(),
          "; ".join(sorted(where.get(i.id, set())))] for i, assignee in found),
    ))
    return report


async def team_activity(db: AsyncSession, user: User, req: ReportRequest) -> Report:
    from app.routers.overview import overview_for

    o = await overview_for(req.days, user, db, PERMISSION)
    report = Report(
        title="Team activity",
        scope=f"{_period(req.days)} (since {o.since.isoformat()}) · {len(o.projects)} projects",
        filename=f"team-activity-last-{req.days}-days",
        summary=[("People", len(o.people)), ("Results", sum(r.results for r in o.people)),
                 ("Cases waiting", sum(r.remaining for r in o.people))],
    )
    report.tables.append(_table(
        "People",
        ["Person", "Results", "Remaining cases", "Remaining estimate (min)", "Projects"],
        ([r.name, r.results, r.remaining, r.remaining_estimate_minutes, r.projects] for r in o.people),
    ))
    return report


async def project_comparison(db: AsyncSession, user: User, req: ReportRequest) -> Report:
    from app.routers.overview import overview_for

    o = await overview_for(req.days, user, db, PERMISSION)
    report = Report(
        title="Project comparison",
        scope=f"{_period(req.days)} (since {o.since.isoformat()})",
        filename=f"projects-last-{req.days}-days",
        summary=[("Projects", len(o.projects)), ("Results", sum(r.results for r in o.projects)),
                 ("Open issues", sum(r.open_issues for r in o.projects))],
    )
    report.tables.append(_table(
        "Projects",
        ["Key", "Project", "Cases", "Automated", "Automated (%)", "Active runs", "Overdue runs", "Results", "Passed",
         "Failed", "Passed (%)", "Open issues"],
        ([r.key, r.name, r.cases, r.automated, r.percent_automated, r.active_runs, r.overdue_runs, r.results,
          r.passed, r.failed, r.percent_passed, r.open_issues] for r in o.projects),
    ))
    return report


BUILDERS = {
    "run": run_report,
    "project_summary": project_summary,
    "execution_history": execution_history,
    "traceability": traceability,
    "defects": defects,
    "team_activity": team_activity,
    "project_comparison": project_comparison,
}


# ---------------------------------------------------------------- files


def to_csv(table: Table) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([safe_cell(c) for c in table.columns])
    for row in table.rows:
        writer.writerow([safe_cell(v) for v in row])
    return ("﻿" + out.getvalue()).encode("utf-8")


def to_csv_file(report: Report, day: str) -> tuple[bytes, str, str]:
    """(bytes, filename, content type): one CSV, or a zip of one CSV per table."""
    base = f"{report.filename}-{day}"
    if len(report.tables) == 1:
        return to_csv(report.tables[0]), f"{base}.csv", "text/csv"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for i, t in enumerate(report.tables, 1):
            z.writestr(f"{i:02d}-{_slug(t.title)}.csv", to_csv(t))
    return buf.getvalue(), f"{base}.zip", "application/zip"


def render_report_html(report: Report, org: str, by: str, when: datetime) -> str:
    return TEMPLATES.get_template("report.html").render(report=report, org=org, generated_by=by, generated_at=when)


@handler(KIND)
async def build_report(db: AsyncSession, job: Job, user: User) -> dict[str, Any]:
    from app.routers.project_dashboard import _zone

    req = ReportRequest.model_validate(job.payload)
    try:
        if req.type == "run" and req.format == "pdf":
            from app.core.run_report import render_html as run_html

            data = await collect(db, user, req.run_id)
            await project_access(db, user, data["project"].id)
            content, filename, mime = (
                await asyncio.to_thread(render_pdf, run_html(data)),
                f"{data['run'].key}-run-report-{data['generated_at'].date().isoformat()}.pdf",
                "application/pdf",
            )
        else:
            report = await BUILDERS[req.type](db, user, req)
            now = datetime.now(_zone(user))
            if req.format == "csv":
                content, filename, mime = to_csv_file(report, now.date().isoformat())
            else:
                for t in report.tables:
                    if len(t.rows) > PDF_MAX_ROWS:
                        t.rows, t.truncated = t.rows[:PDF_MAX_ROWS], True
                org = await db.get(Organization, user.org_id)
                html = render_report_html(report, org.name if org else "", user.name, now)
                content = await asyncio.to_thread(render_pdf, html)
                filename, mime = f"{report.filename}-{now.date().isoformat()}.pdf", "application/pdf"
    except HTTPException as exc:
        raise JobFailed(
            "You can no longer create this report." if exc.status_code == 403 else "You can no longer see this."
        ) from None
    ext = filename.rsplit(".", 1)[-1]
    blob = f"{user.org_id}/reports/{job.id}.{ext}"
    await storage.put_bytes(blob, content)
    return {"blob": blob, "filename": filename, "content_type": mime, "size": len(content), "title": TITLES[req.type]}
