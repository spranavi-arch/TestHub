"""Issues (slim tracker) and issues linked to results.

Issues › View to see, Edit to create, change and link, Delete to delete. Linking from a result also
needs to be able to see that result (Test Run › View, and the case if the tester's role is limited).
"""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import case as sql_case
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.activity import log_activity
from app.core.cases import case_key
from app.core.permissions import Access, check_access, load_for, require_access
from app.core.richtext import clean_html
from app.core.runs import run_key
from app.core.tenancy import get_current_user, get_db
from app.core.text_search import html_text, key_number, like
from app.core.tracking import add_issue_event, check_issue_assignee, create_issue, issue_key, notify_issue_assigned
from app.models import Issue, IssueEvent, Result, ResultIssue, RunCase, TestCase, TestCaseVersion, TestRun, User
from app.routers.runs import _need_to_know, _result
from app.schemas.tracking import (
    ISSUE_STATUSES,
    IssueCreate,
    IssueDetail,
    IssueBulk,
    IssueEventOut,
    IssueOut,
    IssuePage,
    IssueTransition,
    IssueUpdate,
    LinkedResult,
    ResultIssueIn,
)

router = APIRouter(tags=["issues"])

Assignee = aliased(User)
Reporter = aliased(User)
PRIORITY_ORDER = sql_case(
    {"critical": 0, "high": 1, "medium": 2, "low": 3}, value=Issue.priority, else_=4
)
SORTS = {
    "key": (Issue.number,),
    "title": (func.lower(Issue.title), Issue.number),
    "priority": (PRIORITY_ORDER, Issue.number),
    "due_date": (Issue.due_date, Issue.number),
}


async def _issue(db: AsyncSession, issue_id: uuid.UUID):
    i = await db.scalar(select(Issue).where(Issue.id == issue_id, Issue.deleted_at.is_(None)))
    return (i, i.project_id) if i else None


async def load_issue(db, user, issue_id, permission) -> tuple[Issue, Access]:
    return await load_for(db, user, _issue, issue_id, permission, "Issue not found")


def _query():
    linked = (
        select(func.count())
        .select_from(ResultIssue)
        .where(ResultIssue.issue_id == Issue.id)
        .correlate(Issue)
        .scalar_subquery()
    )
    return (
        select(Issue, Assignee.name, Reporter.name, linked)
        .outerjoin(Assignee, Assignee.id == Issue.assignee_id)
        .outerjoin(Reporter, Reporter.id == Issue.reporter_id)
    )


def _out(row, project_key: str) -> IssueOut:
    issue, assignee, reporter, count = row
    return IssueOut(
        id=issue.id, key=issue_key(project_key, issue.number), number=issue.number, project_id=issue.project_id,
        title=issue.title, status=issue.status, priority=issue.priority, assignee_id=issue.assignee_id,
        assignee_name=assignee, reporter_id=issue.reporter_id, reporter_name=reporter, due_date=issue.due_date,
        estimate_minutes=issue.estimate_minutes, time_spent_minutes=issue.time_spent_minutes, created_at=issue.created_at, updated_at=issue.updated_at, result_count=count or 0,
    )


async def _detail(db: AsyncSession, issue: Issue, access: Access, user: User) -> IssueDetail:
    await db.flush()
    await db.refresh(issue)
    row = (await db.execute(_query().where(Issue.id == issue.id))).one()
    results: list[LinkedResult] = []
    if access.can("test_run.view"):
        Tester = aliased(User)
        query = (
            select(Result, RunCase, TestRun, TestCase.number, TestCaseVersion.title, Tester.name)
            .join(ResultIssue, ResultIssue.result_id == Result.id)
            .join(RunCase, RunCase.id == Result.run_case_id)
            .join(TestRun, TestRun.id == RunCase.run_id)
            .join(TestCase, TestCase.id == RunCase.case_id)
            .join(TestCaseVersion, TestCaseVersion.id == RunCase.case_version_id)
            .outerjoin(Tester, Tester.id == Result.created_by)
            .where(ResultIssue.issue_id == issue.id, TestRun.deleted_at.is_(None))
            .order_by(Result.created_at)
        )
        if not access.can("test_case.view"):  # rule 6: only results on cases assigned to them
            query = query.where(RunCase.assignee_id == user.id)
        for result, rc, run, number, title, tester in (await db.execute(query)).all():
            results.append(
                LinkedResult(
                    result_id=result.id, run_id=run.id, run_key=run_key(access.project.key, run.number), run_name=run.name,
                    run_case_id=rc.id, case_key=case_key(access.project.key, number), case_title=title,
                    status_id=result.status_id, created_by_name=tester, created_at=result.created_at,
                )
            )
    events = (
        await db.execute(
            select(IssueEvent, User.name)
            .outerjoin(User, User.id == IssueEvent.actor_id)
            .where(IssueEvent.issue_id == issue.id)
            .order_by(IssueEvent.created_at, IssueEvent.id)
        )
    ).all()
    return IssueDetail(
        **_out(row, access.project.key).model_dump(),
        description=issue.description,
        results=results,
        events=[IssueEventOut(id=e.id, kind=e.kind, data=e.data or {}, actor_name=name, created_at=e.created_at) for e, name in events],
    )


async def _log(db, user, project_id, action, issue: Issue, diff=None):
    await log_activity(
        db, org_id=user.org_id, actor_id=user.id, action=action, entity_type="issue", entity_id=issue.id,
        project_id=project_id, diff={"number": issue.number, "title": issue.title} | (diff or {}),
    )


# ------------------------------------------------------------------ issues
@router.get("/projects/{project_id}/issues", response_model=IssuePage)
async def list_issues(
    q: str | None = Query(default=None, max_length=200),
    status_: list[str] = Query(default=[], alias="status"),
    priority: list[str] = Query(default=[]),
    assignee_id: str | None = Query(default=None, description="A user id, or 'none' for unassigned"),
    reporter_id: uuid.UUID | None = None,
    sort: str = Query(default="key", pattern="^(key|title|priority|due_date)$"),
    direction: str = Query(default="desc", pattern="^(asc|desc)$"),
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    access: Access = Depends(require_access("issue.view")),
    db: AsyncSession = Depends(get_db),
) -> IssuePage:
    query = _query().where(Issue.project_id == access.project.id, Issue.deleted_at.is_(None))
    if status_:
        bad = set(status_) - set(ISSUE_STATUSES)
        if bad:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Unknown status: {', '.join(sorted(bad))}")
        query = query.where(Issue.status.in_(status_))
    if priority:
        query = query.where(Issue.priority.in_(priority))
    if assignee_id == "none":
        query = query.where(Issue.assignee_id.is_(None))
    elif assignee_id:
        try:
            query = query.where(Issue.assignee_id == uuid.UUID(assignee_id))
        except ValueError:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "assignee_id must be a user id or 'none'") from None
    if reporter_id:
        query = query.where(Issue.reporter_id == reporter_id)
    if q and q.strip():
        term = q.strip()
        number = key_number(term, access.project.key, "I")
        conditions = [Issue.title.ilike(like(term)), html_text(Issue.description).ilike(like(term))]
        if number is not None:
            conditions.append(Issue.number == number)
        query = query.where(or_(*conditions))
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    order = SORTS[sort]
    if direction == "desc":
        order = tuple(c.desc().nulls_last() for c in order)
    else:
        order = tuple(c.asc().nulls_last() for c in order)
    rows = (await db.execute(query.order_by(*order).offset(offset).limit(limit))).all()
    return IssuePage(items=[_out(r, access.project.key) for r in rows], total=total)


@router.post("/projects/{project_id}/issues", response_model=IssueDetail, status_code=status.HTTP_201_CREATED)
async def create(
    body: IssueCreate,
    access: Access = Depends(require_access("issue.edit")),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> IssueDetail:
    await check_issue_assignee(db, access.project.id, body.assignee_id)
    issue = await create_issue(db, user=user, project_id=access.project.id, **body.model_dump())
    return await _detail(db, issue, access, user)


@router.get("/issues/{issue_id}", response_model=IssueDetail)
async def get_issue(issue_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> IssueDetail:
    issue, access = await load_issue(db, user, issue_id, "issue.view")
    return await _detail(db, issue, access, user)


@router.patch("/issues/{issue_id}", response_model=IssueDetail)
async def update_issue(
    issue_id: uuid.UUID, body: IssueUpdate, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> IssueDetail:
    issue, access = await load_issue(db, user, issue_id, "issue.edit")
    data = body.model_dump(exclude_unset=True)
    for f in ("title", "priority", "description"):
        if f in data and data[f] is None:
            data.pop(f)
    if "description" in data:
        data["description"] = clean_html(data["description"])
    if "assignee_id" in data and data["assignee_id"] != issue.assignee_id:
        await check_issue_assignee(db, issue.project_id, data["assignee_id"])
    changed = {k: v for k, v in data.items() if getattr(issue, k) != v}
    if changed:
        event: dict = {"fields": sorted(changed)}
        if "assignee_id" in changed:
            person = await db.get(User, changed["assignee_id"]) if changed["assignee_id"] else None
            event["assignee"] = person.name if person else None
        if "priority" in changed:
            event["priority"] = {"from": issue.priority, "to": changed["priority"]}
        if "due_date" in changed:
            event["due_date"] = changed["due_date"].isoformat() if changed["due_date"] else None
        for k in ("estimate_minutes", "time_spent_minutes"):
            if k in changed:
                event[k] = changed[k]
        for k, v in changed.items():
            setattr(issue, k, v)
        issue.updated_at = datetime.now(UTC)
        await add_issue_event(db, issue, user.id, "updated", event)
        await _log(db, user, issue.project_id, "issue.updated", issue, {"fields": sorted(changed)})
        if changed.get("assignee_id"):
            await notify_issue_assigned(db, user, issue)
    return await _detail(db, issue, access, user)


@router.post("/issues/{issue_id}/transition", response_model=IssueDetail)
async def transition(
    issue_id: uuid.UUID, body: IssueTransition, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> IssueDetail:
    """Change the status, with an optional resolution comment kept in the history."""
    issue, access = await load_issue(db, user, issue_id, "issue.edit")
    comment = clean_html(body.comment)
    if body.status == issue.status and not comment:
        return await _detail(db, issue, access, user)
    previous = issue.status
    issue.status = body.status
    issue.updated_at = datetime.now(UTC)
    await add_issue_event(db, issue, user.id, "status", {"from": previous, "to": body.status, "comment": comment})
    await _log(db, user, issue.project_id, "issue.status_changed", issue, {"from": previous, "to": body.status})
    return await _detail(db, issue, access, user)


@router.delete("/issues/{issue_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_issue(issue_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> Response:
    issue, _ = await load_issue(db, user, issue_id, "issue.delete")
    issue.deleted_at = datetime.now(UTC)
    await _log(db, user, issue.project_id, "issue.deleted", issue)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/projects/{project_id}/issues/bulk")
async def bulk_issues(
    body: IssueBulk,
    access: Access = Depends(require_access("issue.delete")),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Move several issues to the recycle bin. One activity entry per issue, so the bin shows who deleted each."""
    ids = list(dict.fromkeys(body.ids))
    issues = (
        await db.scalars(
            select(Issue)
            .where(Issue.id.in_(ids), Issue.project_id == access.project.id, Issue.deleted_at.is_(None))
            .order_by(Issue.number)
            .with_for_update()
        )
    ).all()
    if len(issues) != len(ids):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Some of these issues don't exist or were already deleted")
    now = datetime.now(UTC)
    for issue in issues:
        issue.deleted_at = now
        await _log(db, user, issue.project_id, "issue.deleted", issue)
    return {"count": len(issues)}


# ------------------------------------------------------------------ issues on results
async def _load_result_for_issues(db: AsyncSession, user: User, result_id: uuid.UUID) -> tuple[Result, RunCase, TestRun, Access]:
    (result, rc, run), access = await load_for(db, user, _result, result_id, "test_run.view", "Result not found")
    _need_to_know(access, user, [rc])
    await check_access(db, user, access.project.id, "issue.edit")
    return result, rc, run, access


@router.post("/results/{result_id}/issues", response_model=IssueDetail, status_code=status.HTTP_201_CREATED)
async def link_issue(
    result_id: uuid.UUID, body: ResultIssueIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> IssueDetail:
    """Create a new issue for a result, or link an existing one. Anyone who can see the result
    and edit issues may do this; the run being locked doesn't matter (the result itself is unchanged)."""
    result, _, _, access = await _load_result_for_issues(db, user, result_id)
    if body.issue is not None:
        await check_issue_assignee(db, access.project.id, body.issue.assignee_id)
        issue = await create_issue(db, user=user, project_id=access.project.id, result_ids=[result.id], **body.issue.model_dump())
        return await _detail(db, issue, access, user)
    issue = await db.scalar(
        select(Issue).where(Issue.id == body.issue_id, Issue.project_id == access.project.id, Issue.deleted_at.is_(None))
    )
    if issue is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Issue not found in this project")
    exists = await db.get(ResultIssue, (result.id, issue.id))
    if exists is None:
        db.add(ResultIssue(result_id=result.id, issue_id=issue.id, org_id=user.org_id, created_by=user.id))
        await add_issue_event(db, issue, user.id, "linked", {"result_id": str(result.id)})
    return await _detail(db, issue, access, user)


@router.delete("/results/{result_id}/issues/{issue_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unlink_issue(
    result_id: uuid.UUID, issue_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> Response:
    result, _, _, _ = await _load_result_for_issues(db, user, result_id)
    link = await db.get(ResultIssue, (result.id, issue_id))
    if link is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That issue isn't linked to this result")
    issue = await db.get(Issue, issue_id)
    await db.delete(link)
    if issue is not None:
        await add_issue_event(db, issue, user.id, "unlinked", {"result_id": str(result.id)})
    return Response(status_code=status.HTTP_204_NO_CONTENT)
