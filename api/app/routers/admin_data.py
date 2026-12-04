"""Admin › Recycle bin and Admin › Audit log.

Recycle bin: everything deleted in the organization, restorable until purged.
- A suite or section comes back with the sections and cases deleted together with it (one batch).
- A case or section can't come back into a deleted parent: restore the parent first.
- External and Automation IDs taken since the delete: 409.
- Purging is for good. Test cases used in a run can't be purged: the runs keep their history.
  Attachment files are removed by a background job.
"""

import csv
import io
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.activity import log_activity
from app.core.cases import case_key
from app.core.jobs import enqueue, handler
from app.core.runs import run_key
from app.core.storage import delete_blob
from app.core.tenancy import get_db, require_admin
from app.core.tracking import issue_key, plan_key, requirement_key
from app.models import (
    ActivityLog,
    Attachment,
    Comment,
    Issue,
    Job,
    Project,
    Requirement,
    Result,
    RunCase,
    Section,
    TestCase,
    TestPlan,
    TestRun,
    TestSuite,
    User,
)
from app.routers.cases import check_ids
from app.routers.requirements import _check_external_id
from app.schemas.collab import AuditOut, AuditPage, BinItem, BinKind, BinRef

router = APIRouter(prefix="/admin", tags=["admin"])

ENTITY = {  # activity_log entity_type per bin kind
    "suite": "suite", "section": "section", "case": "test_case", "run": "test_run",
    "plan": "test_plan", "issue": "issue", "requirement": "requirement",
}
MODELS: dict[str, Any] = {
    "suite": TestSuite, "section": Section, "case": TestCase, "run": TestRun,
    "plan": TestPlan, "issue": Issue, "requirement": Requirement,
}


def _n(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


# ------------------------------------------------------------------ recycle bin
@router.get("/recycle-bin", response_model=list[BinItem])
async def recycle_bin(
    kind: BinKind | None = None,
    project_id: uuid.UUID | None = None,
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> list[BinItem]:
    """Newest first. Things deleted together with a parent are listed under the parent only."""
    projects = {p.id: p for p in (await db.scalars(select(Project).where(Project.deleted_at.is_(None)))).all()}
    items: list[BinItem] = []

    def add(k: str, row, name: str, detail: str = "") -> None:
        p = projects.get(row.project_id)
        if p is None or (project_id and row.project_id != project_id) or (kind and kind != k):
            return
        items.append(
            BinItem(kind=k, id=row.id, project_id=p.id, project_name=p.name, name=name, detail=detail,
                    deleted_at=row.deleted_at, deleted_by_name=None)
        )

    if kind in (None, "suite"):
        for s in (await db.scalars(select(TestSuite).where(TestSuite.deleted_at.is_not(None)))).all():
            sections = await db.scalar(select(func.count()).select_from(Section).where(Section.deleted_batch == s.deleted_batch))
            cases = await db.scalar(select(func.count()).select_from(TestCase).where(TestCase.deleted_batch == s.deleted_batch))
            add("suite", s, s.name, f"with {_n(sections or 0, 'section')} and {_n(cases or 0, 'test case')}")
    if kind in (None, "section"):
        rows = (
            await db.execute(
                select(Section, TestSuite.name)
                .join(TestSuite, TestSuite.id == Section.suite_id)
                .where(Section.deleted_at.is_not(None))
                # not deleted along with its suite
                .where((TestSuite.deleted_batch.is_(None)) | (TestSuite.deleted_batch != Section.deleted_batch))
            )
        ).all()
        for s, suite_name in rows:
            cases = await db.scalar(select(func.count()).select_from(TestCase).where(TestCase.deleted_batch == s.deleted_batch))
            add("section", s, s.name, f"in {suite_name}, with {_n(cases or 0, 'test case')}")
    if kind in (None, "case"):
        rows = (
            await db.execute(
                select(TestCase, Section.name)
                .join(Section, Section.id == TestCase.section_id)
                .where(TestCase.deleted_at.is_not(None))
                # not deleted along with its section (or the section's suite: same batch)
                .where((Section.deleted_batch.is_(None)) | (Section.deleted_batch != TestCase.deleted_batch))
            )
        ).all()
        for c, section_name in rows:
            p = projects.get(c.project_id)
            if p:
                add("case", c, f"{case_key(p.key, c.number)} {c.title}", f"in {section_name}")
    for k, model, label in (
        ("run", TestRun, lambda p, r: f"{run_key(p.key, r.number)} {r.name}"),
        ("plan", TestPlan, lambda p, r: f"{plan_key(p.key, r.number)} {r.name}"),
        ("issue", Issue, lambda p, r: f"{issue_key(p.key, r.number)} {r.title}"),
        ("requirement", Requirement, lambda p, r: f"{requirement_key(p.key, r.number)} {r.name}"),
    ):
        if kind not in (None, k):
            continue
        for r in (await db.scalars(select(model).where(model.deleted_at.is_not(None)))).all():
            p = projects.get(r.project_id)
            if p:
                add(k, r, label(p, r))

    # Who deleted it: the latest "<x>.deleted" event for the item.
    if items:
        rows = (
            await db.execute(
                select(ActivityLog.entity_id, User.name)
                .join(User, User.id == ActivityLog.actor_id)
                .where(ActivityLog.entity_id.in_([i.id for i in items]), ActivityLog.action.like("%.deleted"))
                .order_by(ActivityLog.at)
            )
        ).all()
        by = {eid: name for eid, name in rows}
        for i in items:
            i.deleted_by_name = by.get(i.id)
    items.sort(key=lambda i: i.deleted_at, reverse=True)
    return items


async def _load_deleted(db: AsyncSession, ref: BinRef):
    model = MODELS[ref.kind]
    row = await db.scalar(select(model).where(model.id == ref.id, model.deleted_at.is_not(None)))
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not in the recycle bin")
    project = await db.scalar(select(Project).where(Project.id == row.project_id, Project.deleted_at.is_(None)))
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not in the recycle bin")
    return row, project


async def _check_case_ids(db: AsyncSession, cases: list[TestCase]) -> None:
    """Every restored case's IDs must still be free, also among the cases restored together."""
    seen: dict[tuple[str, str], int] = {}
    for c in cases:
        await check_ids(db, c.project_id, {"external_id": c.external_id, "automation_id": c.automation_id})
        for field in ("external_id", "automation_id"):
            value = getattr(c, field)
            if value:
                key = (field, value.lower())
                if key in seen:
                    raise HTTPException(status.HTTP_409_CONFLICT, f'"{value}" is used by two of the test cases being restored')
                seen[key] = c.number


@router.post("/recycle-bin/restore", response_model=dict)
async def restore(ref: BinRef, user: User = Depends(require_admin), db: AsyncSession = Depends(get_db)) -> dict:
    row, project = await _load_deleted(db, ref)
    restored: dict[str, int] = {}
    if ref.kind in ("suite", "section", "case"):
        if ref.kind == "section":
            suite = await db.get(TestSuite, row.suite_id)
            if suite.deleted_at is not None and suite.deleted_batch != row.deleted_batch:
                raise HTTPException(status.HTTP_409_CONFLICT, f'Restore the suite "{suite.name}" first')
        if ref.kind == "case":
            section = await db.get(Section, row.section_id)
            if section.deleted_at is not None:
                raise HTTPException(status.HTTP_409_CONFLICT, f'Restore the section "{section.name}" first')
        # A suite or section comes back with everything deleted together with it; a case on its own.
        batch = row.deleted_batch if ref.kind != "case" else None
        cases = (
            (await db.scalars(select(TestCase).where(TestCase.deleted_batch == batch))).all() if batch else [row]
        )
        await _check_case_ids(db, list(cases))
        if batch:
            for model in (TestSuite, Section, TestCase):
                r = await db.execute(
                    update(model).where(model.deleted_batch == batch).values(deleted_at=None, deleted_batch=None)
                )
                restored[model.__tablename__] = r.rowcount
        else:
            row.deleted_at, row.deleted_batch = None, None
    elif ref.kind == "run":
        if row.plan_id:
            plan = await db.get(TestPlan, row.plan_id)
            live = await db.scalar(
                select(func.count()).select_from(TestRun).where(TestRun.plan_id == row.plan_id, TestRun.deleted_at.is_(None))
            )
            if plan is None or plan.deleted_at is not None or (live or 0) >= 50:
                row.plan_id = None
        row.deleted_at = None
    elif ref.kind == "plan":
        row.deleted_at = None
        # Put back the runs the plan had when it was deleted, if they are still free.
        event = await db.scalar(
            select(ActivityLog)
            .where(ActivityLog.entity_id == row.id, ActivityLog.action == "plan.deleted")
            .order_by(ActivityLog.at.desc())
            .limit(1)
        )
        run_ids = [uuid.UUID(r) for r in (event.diff.get("run_ids", []) if event else [])][:50]
        if run_ids:
            r = await db.execute(
                update(TestRun)
                .where(TestRun.id.in_(run_ids), TestRun.plan_id.is_(None), TestRun.project_id == row.project_id)
                .values(plan_id=row.id)
            )
            restored["runs"] = r.rowcount
    elif ref.kind == "requirement":
        await _check_external_id(db, row.project_id, row.external_id)
        row.deleted_at = None
    else:
        row.deleted_at = None
    await log_activity(
        db, org_id=user.org_id, actor_id=user.id, action=f"{ref.kind}.restored", entity_type=ENTITY[ref.kind],
        entity_id=row.id, project_id=project.id, diff={"name": getattr(row, "title", None) or getattr(row, "name", ""), **restored},
    )
    return {"restored": ref.kind, "id": str(row.id), **restored}


async def _drop_comments(db: AsyncSession, owner_type: str, owner_ids: list[uuid.UUID]) -> None:
    if owner_ids:
        await db.execute(delete(Comment).where(Comment.owner_type == owner_type, Comment.owner_id.in_(owner_ids)))


async def _drop_attachments(db: AsyncSession, owner_type: str, owner_ids: list[uuid.UUID]) -> list[str]:
    if not owner_ids:
        return []
    paths = list(
        (await db.scalars(select(Attachment.blob_path).where(Attachment.owner_type == owner_type, Attachment.owner_id.in_(owner_ids)))).all()
    )
    await db.execute(delete(Attachment).where(Attachment.owner_type == owner_type, Attachment.owner_id.in_(owner_ids)))
    return paths


@router.delete("/recycle-bin/{kind}/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def purge(kind: BinKind, item_id: uuid.UUID, user: User = Depends(require_admin), db: AsyncSession = Depends(get_db)) -> Response:
    row, project = await _load_deleted(db, BinRef(kind=kind, id=item_id))
    name = getattr(row, "title", None) or getattr(row, "name", "")
    blobs: list[str] = []
    if kind in ("suite", "section", "case"):
        if kind == "suite":
            scope = TestCase.section_id.in_(select(Section.id).where(Section.suite_id == row.id))
        elif kind == "section":
            scope = TestCase.section_id == row.id
        else:
            scope = TestCase.id == row.id
        case_ids = list((await db.scalars(select(TestCase.id).where(scope))).all())
        used = await db.scalar(select(func.count()).select_from(RunCase).where(RunCase.case_id.in_(case_ids))) if case_ids else 0
        if used:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Some of these test cases are used in test runs, so they are kept for the runs' history. "
                "They stay in the recycle bin.",
            )
        await _drop_comments(db, "case", case_ids)
        blobs += await _drop_attachments(db, "case", case_ids)
    elif kind == "run":
        result_ids = list(
            (await db.scalars(select(Result.id).join(RunCase, RunCase.id == Result.run_case_id).where(RunCase.run_id == row.id))).all()
        )
        blobs += await _drop_attachments(db, "result", result_ids)
        await _drop_comments(db, "run", [row.id])
    elif kind in ("issue", "requirement"):
        await _drop_comments(db, kind, [row.id])
        if kind == "issue":
            blobs += await _drop_attachments(db, "issue", [row.id])
    await db.delete(row)
    await db.flush()
    if blobs:
        await enqueue(db, user=user, kind="attachments.purge", payload={"paths": blobs})
    await log_activity(
        db, org_id=user.org_id, actor_id=user.id, action=f"{kind}.purged", entity_type=ENTITY[kind],
        entity_id=None, project_id=project.id, diff={"name": name},
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@handler("attachments.purge")
async def purge_blobs(db: AsyncSession, job: Job, user: User) -> dict[str, Any]:
    removed = 0
    for path in job.payload.get("paths", []):
        try:
            await delete_blob(path)
            removed += 1
        except Exception:  # noqa: BLE001 - a missing file is already gone
            pass
    return {"removed": removed}


# ------------------------------------------------------------------ audit log
def _audit_query(actor_id, action, project_id, since, until):
    query = (
        select(ActivityLog, User.name, Project.name)
        .outerjoin(User, User.id == ActivityLog.actor_id)
        .outerjoin(Project, Project.id == ActivityLog.project_id)
        .order_by(ActivityLog.at.desc())
    )
    if actor_id:
        query = query.where(ActivityLog.actor_id == actor_id)
    if action:  # one or more comma-separated prefixes, e.g. "case.,cases." for single and bulk case actions
        prefixes = [p.strip().replace("%", "").replace("_", r"\_") for p in action.split(",") if p.strip()]
        query = query.where(or_(*(ActivityLog.action.like(f"{p}%") for p in prefixes)))
    if project_id:
        query = query.where(ActivityLog.project_id == project_id)
    if since:
        query = query.where(ActivityLog.at >= since)
    if until:
        query = query.where(ActivityLog.at < until)
    return query


def _audit_out(a: ActivityLog, actor: str | None, project: str | None) -> AuditOut:
    return AuditOut(
        id=a.id, at=a.at, action=a.action, entity_type=a.entity_type, entity_id=a.entity_id, project_id=a.project_id,
        project_name=project, actor_id=a.actor_id, actor_name=actor, diff=a.diff,
    )


@router.get("/audit-log", response_model=AuditPage)
async def audit_log(
    actor_id: uuid.UUID | None = None,
    action: str | None = Query(None, max_length=80, description="Action, or its start, e.g. 'case.' or 'run.deleted'"),
    project_id: uuid.UUID | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    before: datetime | None = Query(None, description="Paging: events older than this"),
    limit: int = Query(50, ge=1, le=200),
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> AuditPage:
    query = _audit_query(actor_id, action, project_id, since, until)
    if before:
        query = query.where(ActivityLog.at < before)
    rows = (await db.execute(query.limit(limit + 1))).all()
    more = len(rows) > limit
    items = [_audit_out(*r) for r in rows[:limit]]
    return AuditPage(items=items, next_before=items[-1].at if more and items else None)


MAX_EXPORT = 50_000


def _cell(value) -> str:
    """Text a spreadsheet won't run as a formula."""
    text = str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


@router.get("/audit-log.csv")
async def audit_log_csv(
    actor_id: uuid.UUID | None = None,
    action: str | None = Query(None, max_length=80),
    project_id: uuid.UUID | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    rows = (await db.execute(_audit_query(actor_id, action, project_id, since, until).limit(MAX_EXPORT))).all()

    async def body() -> AsyncIterator[str]:
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["Time (UTC)", "Person", "Action", "Item type", "Item id", "Project", "Details"])
        for a, actor, project in rows:
            details = "; ".join(f"{k}: {v}" for k, v in (a.diff or {}).items())
            w.writerow([_cell(x) for x in (a.at.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S"), actor or "", a.action,
                                           a.entity_type, a.entity_id or "", project or "", details)])
            if buf.tell() > 64_000:
                yield buf.getvalue()
                buf.seek(0)
                buf.truncate()
        yield buf.getvalue()

    stamp = datetime.now(UTC).strftime("%Y-%m-%d")
    return StreamingResponse(
        body(), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="audit-log-{stamp}.csv"'},
    )
