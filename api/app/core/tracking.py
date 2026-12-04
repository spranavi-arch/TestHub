"""Shared rules for test plans, issues and requirements (Phase 2B)."""

import re
import uuid
from collections.abc import Iterable

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.activity import log_activity
from app.core.keys import next_number
from app.core.permissions import effective_permissions
from app.core.richtext import clean_html
from app.core.notify import notify
from app.models import Issue, IssueEvent, Project, Requirement, RequirementCase, ResultIssue, TestCase, TestPlan, TestRun, User
from app.schemas.tracking import MAX_PLAN_RUNS


def plan_key(project_key: str, number: int) -> str:
    return f"{project_key}-P{number}"


def issue_key(project_key: str, number: int) -> str:
    return f"{project_key}-I{number}"


def requirement_key(project_key: str, number: int) -> str:
    return f"{project_key}-Q{number}"


# ------------------------------------------------------------------ plans
async def check_plan_capacity(db: AsyncSession, plan: TestPlan, adding: int) -> None:
    current = await db.scalar(
        select(func.count()).select_from(TestRun).where(TestRun.plan_id == plan.id, TestRun.deleted_at.is_(None))
    )
    if (current or 0) + adding > MAX_PLAN_RUNS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"A test plan can hold at most {MAX_PLAN_RUNS} test runs"
        )


async def plan_for_new_run(db: AsyncSession, project_id: uuid.UUID, plan_id: uuid.UUID | None) -> TestPlan | None:
    """The plan a new run joins (from the run wizard), checked for project and capacity."""
    if plan_id is None:
        return None
    plan = await db.scalar(
        select(TestPlan).where(TestPlan.id == plan_id, TestPlan.project_id == project_id, TestPlan.deleted_at.is_(None))
    )
    if plan is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Test plan not found in this project")
    await check_plan_capacity(db, plan, 1)
    return plan


# ------------------------------------------------------------------ issues
async def check_issue_assignee(db: AsyncSession, project_id: uuid.UUID, user_id: uuid.UUID | None) -> None:
    """Issues can be assigned to any active member of the project (or an administrator)."""
    if user_id is None:
        return
    person = await db.get(User, user_id)
    if not person or not person.is_active or await effective_permissions(db, person, project_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "That person isn't a member of this project")


async def add_issue_event(db: AsyncSession, issue: Issue, actor_id: uuid.UUID | None, kind: str, data: dict) -> None:
    db.add(IssueEvent(org_id=issue.org_id, issue_id=issue.id, actor_id=actor_id, kind=kind, data=data))


async def create_issue(
    db: AsyncSession,
    *,
    user: User,
    project_id: uuid.UUID,
    title: str,
    description: str = "",
    priority: str = "medium",
    assignee_id: uuid.UUID | None = None,
    due_date=None,
    estimate_minutes: int | None = None,
    time_spent_minutes: int | None = None,
    result_ids: Iterable[uuid.UUID] = (),
    automatic: bool = False,
) -> Issue:
    """Create an issue reported by `user`, optionally linked to results. Logs history and activity."""
    issue = Issue(
        id=uuid.uuid4(), org_id=user.org_id, project_id=project_id,
        number=await next_number(db, user.org_id, "issue", scope_id=project_id),
        title=title, description=clean_html(description), priority=priority,
        assignee_id=assignee_id, reporter_id=user.id, due_date=due_date,
        estimate_minutes=estimate_minutes, time_spent_minutes=time_spent_minutes,
    )
    db.add(issue)
    await db.flush()
    await add_issue_event(db, issue, user.id, "created", {"automatic": True} if automatic else {})
    for result_id in result_ids:
        db.add(ResultIssue(result_id=result_id, issue_id=issue.id, org_id=user.org_id, created_by=user.id))
    await log_activity(
        db, org_id=user.org_id, actor_id=user.id, action="issue.created", entity_type="issue", entity_id=issue.id,
        project_id=project_id, diff={"number": issue.number, "title": issue.title} | ({"automatic": True} if automatic else {}),
    )
    await notify_issue_assigned(db, user, issue)
    return issue


async def notify_issue_assigned(db: AsyncSession, user: User, issue: Issue) -> None:
    """Tell the assignee (unless they assigned it to themselves)."""
    if not issue.assignee_id:
        return
    project = await db.get(Project, issue.project_id)
    await notify(
        db, actor=user, user_ids=[issue.assignee_id], kind="issue_assigned", project_id=issue.project_id,
        title=f"{user.name} assigned you {issue_key(project.key, issue.number)} {issue.title}",
        text=f"Priority: {issue.priority}" + (f" · due {issue.due_date.isoformat()}" if issue.due_date else ""),
        path=f"/projects/{issue.project_id}/issues?issue={issue.id}",
    )


# ------------------------------------------------------------------ requirements
def requirement_status(latest: Iterable[str | None]) -> str:
    """A requirement's status from the latest result (status system key, or None) of each linked case.

    Failed if any case failed; else Blocked if any is blocked; else Passed if every case passed;
    Not tested if no case has a result (or nothing is linked); otherwise In progress.
    """
    keys = list(latest)
    if not keys or all(k is None for k in keys):
        return "not_tested"
    if "failed" in keys:
        return "failed"
    if "blocked" in keys:
        return "blocked"
    if all(k == "passed" for k in keys):
        return "passed"
    return "in_progress"


REF_SPLIT = re.compile(r"[,;\n]")


def clean_references(values: Iterable[str]) -> list[str]:
    """Trim, split on commas, drop blanks and case-insensitive duplicates; keep the first spelling."""
    out: list[str] = []
    seen: set[str] = set()
    for value in values:
        for part in REF_SPLIT.split(value or ""):
            ref = part.strip()
            if ref and ref.lower() not in seen:
                if len(ref) > 100:
                    raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "A reference can be at most 100 characters")
                seen.add(ref.lower())
                out.append(ref)
    if len(out) > 50:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "A test case can have at most 50 references")
    return out


def _ref_names(req: Requirement, project_key: str) -> set[str]:
    names = {requirement_key(project_key, req.number).lower()}
    if req.external_id:
        names.add(req.external_id.lower())
    return names


async def linked_cases(
    db: AsyncSession, project_id: uuid.UUID, project_key: str, reqs: list[Requirement]
) -> dict[uuid.UUID, dict[uuid.UUID, str]]:
    """For each requirement: {case id: "link" | "reference"} over live cases.

    A case is linked when someone linked it on the requirement, or when the case's References
    name the requirement's key (MM-Q4) or its External ID (case-insensitive)."""
    out: dict[uuid.UUID, dict[uuid.UUID, str]] = {r.id: {} for r in reqs}
    if not reqs:
        return out
    by_name: dict[str, list[uuid.UUID]] = {}
    for r in reqs:
        for name in _ref_names(r, project_key):
            by_name.setdefault(name, []).append(r.id)
    rows = await db.execute(
        select(TestCase.id, TestCase.refs).where(
            TestCase.project_id == project_id, TestCase.deleted_at.is_(None), func.cardinality(TestCase.refs) > 0
        )
    )
    for case_id, refs in rows.all():
        for ref in refs or []:
            for req_id in by_name.get(ref.lower(), []):
                out[req_id][case_id] = "reference"
    explicit = await db.execute(
        select(RequirementCase.requirement_id, RequirementCase.case_id)
        .join(TestCase, TestCase.id == RequirementCase.case_id)
        .where(RequirementCase.requirement_id.in_(list(out)), TestCase.deleted_at.is_(None))
    )
    for req_id, case_id in explicit.all():
        out[req_id][case_id] = "link"  # an explicit link wins over a reference
    return out


async def requirements_for_case(
    db: AsyncSession, case: TestCase, project_key: str
) -> list[Requirement]:
    """Live requirements a case is linked to (explicitly or through its References), in key order."""
    explicit = set(
        (await db.scalars(select(RequirementCase.requirement_id).where(RequirementCase.case_id == case.id))).all()
    )
    refs = {r.lower() for r in case.refs or []}
    if not explicit and not refs:
        return []
    reqs = (
        await db.scalars(
            select(Requirement)
            .where(Requirement.project_id == case.project_id, Requirement.deleted_at.is_(None))
            .order_by(Requirement.number)
        )
    ).all()
    return [r for r in reqs if r.id in explicit or _ref_names(r, project_key) & refs]
