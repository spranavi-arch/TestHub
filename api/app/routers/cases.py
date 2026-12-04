"""Test cases: create, edit (every save is a new immutable version), list, bulk actions."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.activity import log_activity
from app.core.custom_fields import applicable_fields, clean_values
from app.core.cases import (
    VERSIONED_FIELDS,
    add_version,
    case_key,
    check_type,
    clean_steps,
    default_estimate,
    latest_version,
    new_case,
    next_case_position,
)
from app.core.keys import next_number
from app.core.permissions import Access, load_for, require_access
from app.core.richtext import clean_html
from app.core.tenancy import get_current_user, get_db
from app.core.text_search import key_number, like
from app.core.tracking import clean_references, requirement_key, requirements_for_case
from app.models import CustomField, FieldSet, Result, RunCase, Section, TestCase, TestCaseType, TestCaseVersion, TestRun, TestSuite, User
from app.routers.repository import load_section
from app.schemas.repository import (
    BulkResult,
    CaseBulk,
    CaseCreate,
    CaseDetail,
    LinkedRequirement,
    CaseOut,
    CasePage,
    CaseUpdate,
    ReorderIn,
    Step,
    VersionDetail,
    VersionSummary,
)

router = APIRouter(tags=["test cases"])

Creator = aliased(User)
Updater = aliased(User)


async def _case(db: AsyncSession, case_id: uuid.UUID):
    c = await db.scalar(select(TestCase).where(TestCase.id == case_id, TestCase.deleted_at.is_(None)))
    return (c, c.project_id) if c else None


async def load_case(db, user, case_id, permission) -> tuple[TestCase, Access]:
    return await load_for(db, user, _case, case_id, permission, "Test case not found")


ID_FIELDS = ("external_id", "automation_id")
ID_LABELS = {"external_id": "External ID", "automation_id": "Automation ID"}


async def check_ids(db: AsyncSession, project_id: uuid.UUID, ids: dict, exclude: uuid.UUID | None = None) -> None:
    """External and Automation IDs are unique within a project (ignoring case and deleted cases)."""
    for field, value in ids.items():
        if not value:
            continue
        column = getattr(TestCase, field)
        query = select(TestCase.number).where(
            TestCase.project_id == project_id, TestCase.deleted_at.is_(None), func.lower(column) == value.lower()
        )
        if exclude:
            query = query.where(TestCase.id != exclude)
        taken = await db.scalar(query.limit(1))
        if taken is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"{ID_LABELS[field]} \"{value}\" is already used by another test case in this project"
            )


async def check_field_set(db: AsyncSession, field_set_id: uuid.UUID | None) -> None:
    if field_set_id is not None and not await db.scalar(
        select(FieldSet.id).where(FieldSet.id == field_set_id, FieldSet.deleted_at.is_(None))
    ):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown field set")


async def case_values(db: AsyncSession, project_id: uuid.UUID, field_set_id: uuid.UUID | None, values) -> dict:
    """Validate a case's custom values against the fields that apply to it."""
    await check_field_set(db, field_set_id)
    fields = await applicable_fields(db, "case", project_id, field_set_id)
    return await clean_values(db, fields, values, project_id)


async def custom_filters(db: AsyncSession, filters: list[str]) -> list:
    """`cf=<field id>:<value>` -> conditions. Multi-select matches cases that include the choice."""
    conditions = []
    for raw in filters:
        field_id, _, value = raw.partition(":")
        try:
            fid = uuid.UUID(field_id)
        except ValueError:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "cf must look like <field id>:<value>") from None
        field = await db.scalar(select(CustomField).where(CustomField.id == fid, CustomField.entity == "case"))
        if field is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown custom field in filter")
        key = str(fid)
        if field.type == "multiselect":
            conditions.append(TestCase.custom_values.contains({key: [value]}))
        elif field.type == "checkbox":
            if value.lower() in ("true", "yes", "1"):
                conditions.append(TestCase.custom_values.contains({key: True}))
            else:
                conditions.append(~TestCase.custom_values.contains({key: True}))
        elif field.type in ("text", "textarea", "url"):
            conditions.append(TestCase.custom_values[key].astext.ilike(like(value)))
        elif field.type == "integer":
            try:
                conditions.append(TestCase.custom_values.contains({key: int(value)}))
            except ValueError:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{field.name} filter must be a number") from None
        else:  # dropdown, user, date, steps (steps: exact match is meaningless but harmless)
            conditions.append(TestCase.custom_values.contains({key: value}))
    return conditions


def _list_query():
    return (
        select(TestCase, Section.suite_id, TestCaseType.name)
        .join(Section, Section.id == TestCase.section_id)
        .join(TestSuite, TestSuite.id == Section.suite_id)
        .outerjoin(TestCaseType, TestCaseType.id == TestCase.type_id)
        .where(TestCase.deleted_at.is_(None))
    )


def _out(case: TestCase, suite_id: uuid.UUID, type_name: str | None, project_key: str) -> CaseOut:
    return CaseOut(
        id=case.id, key=case_key(project_key, case.number), number=case.number, title=case.title,
        suite_id=suite_id, section_id=case.section_id, type_id=case.type_id, type_name=type_name,
        priority=case.priority, estimate_minutes=case.estimate_minutes, is_automated=case.is_automated,
        user_story=case.user_story, position=case.position,
        version_no=case.version_no, updated_at=case.updated_at,
    )


async def _detail(db: AsyncSession, case: TestCase, access: Access) -> CaseDetail:
    project_key = access.project.key
    row = (
        await db.execute(
            select(Section.suite_id, TestCaseType.name, Creator.name, Updater.name)
            .select_from(TestCase)
            .join(Section, Section.id == TestCase.section_id)
            .outerjoin(TestCaseType, TestCaseType.id == TestCase.type_id)
            .outerjoin(Creator, Creator.id == TestCase.created_by)
            .outerjoin(Updater, Updater.id == TestCase.updated_by)
            .where(TestCase.id == case.id)
        )
    ).one()
    suite_id, type_name, created_by, updated_by = row
    version = await latest_version(db, case)
    return CaseDetail(
        **_out(case, suite_id, type_name, project_key).model_dump(),
        external_id=case.external_id,
        automation_id=case.automation_id,
        field_set_id=case.field_set_id,
        custom_values=version.custom_values or {},
        references=list(case.refs or []),
        requirements=[
            LinkedRequirement(id=r.id, key=requirement_key(project_key, r.number), name=r.name)
            for r in await requirements_for_case(db, case, project_key)
        ]
        if access.can("requirement.view")
        else [],
        preconditions=version.preconditions,
        steps=[Step(**s) for s in version.steps],
        created_at=case.created_at,
        created_by_name=created_by,
        updated_by_name=updated_by,
    )


async def _log(db, user, project_id, action, case: TestCase, diff=None):
    await log_activity(
        db, org_id=user.org_id, actor_id=user.id, action=action, entity_type="test_case",
        entity_id=case.id, project_id=project_id, diff={"number": case.number, "title": case.title} | (diff or {}),
    )


# ------------------------------------------------------------------ list / create
@router.get("/projects/{project_id}/cases", response_model=CasePage)
async def list_cases(
    access: Access = Depends(require_access("test_case.view")),
    db: AsyncSession = Depends(get_db),
    suite_id: uuid.UUID | None = None,
    section_id: uuid.UUID | None = None,
    type_id: list[uuid.UUID] = Query(default=[]),
    priority: list[str] = Query(default=[]),
    q: str | None = Query(default=None, max_length=200),
    cf: list[str] = Query(default=[], description="Custom field filters: <field id>:<value>"),
    automated: bool | None = Query(default=None, description="Only automated (true) or manual (false) cases"),
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
) -> CasePage:
    query = await case_list_query(db, access.project.id, suite_id, section_id, type_id, priority, q, cf, automated, access.project.key)
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = (
        await db.execute(
            query.order_by(TestSuite.position, Section.position, TestCase.position, TestCase.number)
            .offset(offset)
            .limit(limit)
        )
    ).all()
    items = [_out(c, s, t, access.project.key) for c, s, t in rows]
    trends = await case_trends(db, [i.id for i in items])
    for item in items:
        item.trend = trends.get(item.id, [])
    return CasePage(items=items, total=total)


async def case_list_query(db, project_id, suite_id, section_id, type_id, priority, q, cf, automated=None, project_key=None):
    """The case list's filters; shared with the CSV export."""
    query = _list_query().where(TestCase.project_id == project_id)
    if automated is not None:
        query = query.where(TestCase.is_automated.is_(automated))
    if suite_id:
        query = query.where(Section.suite_id == suite_id)
    if section_id:
        query = query.where(TestCase.section_id == section_id)
    if type_id:
        query = query.where(TestCase.type_id.in_(type_id))
    if priority:
        query = query.where(TestCase.priority.in_(priority))
    if q and q.strip():
        term = q.strip()
        number = key_number(term, project_key) if project_key else None
        conditions = [
            TestCase.title.ilike(like(term)),
            func.lower(TestCase.external_id) == term.lower(),
            func.lower(TestCase.automation_id) == term.lower(),
            func.lower(TestCase.user_story) == term.lower(),
        ]
        if number is not None:
            conditions.append(TestCase.number == number)
        query = query.where(or_(*conditions))
    for condition in await custom_filters(db, cf):
        query = query.where(condition)
    return query


TREND_LENGTH = 5


async def case_trends(db: AsyncSession, case_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[uuid.UUID]]:
    """The statuses of each case's latest results across all live runs, oldest first."""
    if not case_ids:
        return {}
    ranked = (
        select(
            RunCase.case_id.label("case_id"),
            Result.status_id.label("status_id"),
            Result.created_at.label("at"),
            func.row_number()
            .over(partition_by=RunCase.case_id, order_by=(Result.created_at.desc(), Result.id.desc()))
            .label("n"),
        )
        .join(RunCase, RunCase.id == Result.run_case_id)
        .join(TestRun, TestRun.id == RunCase.run_id)
        .where(RunCase.case_id.in_(case_ids), TestRun.deleted_at.is_(None))
        .subquery()
    )
    rows = await db.execute(
        select(ranked.c.case_id, ranked.c.status_id).where(ranked.c.n <= TREND_LENGTH).order_by(ranked.c.case_id, ranked.c.at)
    )
    trends: dict[uuid.UUID, list[uuid.UUID]] = {}
    for case_id, status_id in rows.all():
        trends.setdefault(case_id, []).append(status_id)
    return trends


@router.post("/projects/{project_id}/cases", response_model=CaseDetail, status_code=status.HTTP_201_CREATED)
async def create_case(
    body: CaseCreate,
    access: Access = Depends(require_access("test_case.edit")),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CaseDetail:
    section, _ = await load_section(db, user, body.section_id, "test_case.edit")
    if section.project_id != access.project.id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Section belongs to another project")
    await check_type(db, body.type_id)
    ids = {f: getattr(body, f) for f in ID_FIELDS}
    await check_ids(db, access.project.id, ids)
    content = body.model_dump(exclude={"section_id", "references", "is_automated", "user_story", *ID_FIELDS})
    content["custom_values"] = await case_values(db, access.project.id, body.field_set_id, body.custom_values)
    if content["estimate_minutes"] is None:
        content["estimate_minutes"] = await default_estimate(db, user.org_id)
    case, content = new_case(
        user=user, section=section,
        number=await next_number(db, user.org_id, "case", scope_id=access.project.id),
        position=await next_case_position(db, section.id), content=content,
    )
    case.external_id, case.automation_id = ids["external_id"], ids["automation_id"]
    case.is_automated, case.user_story = body.is_automated, body.user_story
    case.refs = clean_references(body.references)
    db.add(case)
    await db.flush()
    add_version(db, case, content, user)
    await db.flush()
    await db.refresh(case)
    await _log(db, user, access.project.id, "case.created", case)
    return await _detail(db, case, access)


# ------------------------------------------------------------------ one case
@router.get("/cases/{case_id}", response_model=CaseDetail)
async def get_case(
    case_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> CaseDetail:
    case, access = await load_case(db, user, case_id, "test_case.view")
    return await _detail(db, case, access)


@router.patch("/cases/{case_id}", response_model=CaseDetail)
async def update_case(
    case_id: uuid.UUID,
    body: CaseUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CaseDetail:
    case, access = await load_case(db, user, case_id, "test_case.edit")
    # Lock the row so two saves can't both become version N+1.
    await db.execute(select(TestCase.id).where(TestCase.id == case.id).with_for_update())
    await db.refresh(case)
    if body.version_no != case.version_no:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"This case was changed by someone else (now version {case.version_no}). Reload it and apply your changes again.",
        )
    data = body.model_dump(exclude_unset=True, exclude={"version_no"})

    if "section_id" in data:
        section_id = data.pop("section_id")
        if section_id is not None and section_id != case.section_id:
            section, _ = await load_section(db, user, section_id, "test_case.edit")
            if section.project_id != case.project_id:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Section belongs to another project")
            case.section_id = section.id
            case.position = await next_case_position(db, section.id)
            await _log(db, user, access.project.id, "case.moved", case, {"section": section.name})

    refs = data.pop("references", None)
    refs_changed = refs is not None and clean_references(refs) != list(case.refs or [])
    if refs_changed:
        case.refs = clean_references(refs)
        case.updated_by, case.updated_at = user.id, datetime.now(UTC)
    # Automated and User story describe the case, like its ids: saved without a new version.
    meta = {f: data.pop(f) for f in ("is_automated", "user_story") if f in data}
    if meta.get("is_automated", True) is None:
        meta.pop("is_automated")
    meta = {f: v for f, v in meta.items() if v != getattr(case, f)}
    for f, v in meta.items():
        setattr(case, f, v)
    if meta:
        case.updated_by, case.updated_at = user.id, datetime.now(UTC)
    ids = {f: data.pop(f) for f in ID_FIELDS if f in data}
    ids = {f: v for f, v in ids.items() if v != getattr(case, f)}
    if ids:
        await check_ids(db, case.project_id, ids, exclude=case.id)
        for f, v in ids.items():
            setattr(case, f, v)
        case.updated_by, case.updated_at = user.id, datetime.now(UTC)

    current = await latest_version(db, case)
    content = {f: getattr(current, f) for f in VERSIONED_FIELDS}
    set_changed = False
    if "field_set_id" in data or data.get("custom_values") is not None:
        field_set_id = data.pop("field_set_id", case.field_set_id)
        set_changed = field_set_id != case.field_set_id
        values = data.get("custom_values")
        data["custom_values"] = await case_values(
            db, case.project_id, field_set_id, content["custom_values"] if values is None else values
        )
        if set_changed:
            case.field_set_id = field_set_id
            case.updated_by, case.updated_at = user.id, datetime.now(UTC)
    if data.get("custom_values") is None:  # null means "keep the current values"
        data.pop("custom_values", None)
    if "title" in data and data["title"] is None:
        data.pop("title")
    if "priority" in data and data["priority"] is None:
        data.pop("priority")
    if "type_id" in data:
        await check_type(db, data["type_id"])
    if "preconditions" in data:
        data["preconditions"] = clean_html(data["preconditions"])
    if "steps" in data:
        data["steps"] = clean_steps(data["steps"] or [])
    new_content = content | data
    changed = [f for f in VERSIONED_FIELDS if new_content[f] != content[f]]

    if changed:
        case.version_no += 1
        for f in ("title", "type_id", "priority", "estimate_minutes"):
            setattr(case, f, new_content[f])
        case.updated_by = user.id
        case.updated_at = datetime.now(UTC)
        add_version(db, case, new_content, user)
        extra = sorted(ids) + sorted(meta) + (["field_set"] if set_changed else []) + (["references"] if refs_changed else [])
        await _log(db, user, access.project.id, "case.updated", case, {"version": case.version_no, "fields": changed + extra})
    elif ids or meta or set_changed or refs_changed:
        extra = sorted(ids) + sorted(meta) + (["field_set"] if set_changed else []) + (["references"] if refs_changed else [])
        await _log(db, user, access.project.id, "case.updated", case, {"version": case.version_no, "fields": extra})
    await db.flush()
    await db.refresh(case)
    return await _detail(db, case, access)


@router.delete("/cases/{case_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_case(
    case_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> None:
    case, access = await load_case(db, user, case_id, "test_case.delete")
    case.deleted_at, case.deleted_batch = datetime.now(UTC), uuid.uuid4()
    await _log(db, user, access.project.id, "case.deleted", case)


# ------------------------------------------------------------------ versions
@router.get("/cases/{case_id}/versions", response_model=list[VersionSummary])
async def list_versions(
    case_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> list[VersionSummary]:
    case, _ = await load_case(db, user, case_id, "test_case.view")
    rows = await db.execute(
        select(TestCaseVersion, User.name)
        .outerjoin(User, User.id == TestCaseVersion.created_by)
        .where(TestCaseVersion.case_id == case.id)
        .order_by(TestCaseVersion.version_no.desc())
    )
    return [
        VersionSummary(version_no=v.version_no, title=v.title, created_at=v.created_at, created_by_name=name)
        for v, name in rows.all()
    ]


@router.get("/cases/{case_id}/versions/{version_no}", response_model=VersionDetail)
async def get_version(
    case_id: uuid.UUID, version_no: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> VersionDetail:
    case, _ = await load_case(db, user, case_id, "test_case.view")
    row = (
        await db.execute(
            select(TestCaseVersion, User.name, TestCaseType.name)
            .outerjoin(User, User.id == TestCaseVersion.created_by)
            .outerjoin(TestCaseType, TestCaseType.id == TestCaseVersion.type_id)
            .where(TestCaseVersion.case_id == case.id, TestCaseVersion.version_no == version_no)
        )
    ).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Version not found")
    v, author, type_name = row
    return version_detail(v, author, type_name)


def version_detail(v: TestCaseVersion, author: str | None, type_name: str | None) -> VersionDetail:
    return VersionDetail(
        id=v.id, version_no=v.version_no, title=v.title, created_at=v.created_at, created_by_name=author,
        preconditions=v.preconditions, steps=[Step(**s) for s in v.steps], type_id=v.type_id,
        type_name=type_name, priority=v.priority, estimate_minutes=v.estimate_minutes,
        custom_values=v.custom_values or {},
    )


# ------------------------------------------------------------------ bulk and reorder
@router.post("/projects/{project_id}/cases/bulk", response_model=BulkResult)
async def bulk_cases(
    body: CaseBulk,
    access: Access = Depends(require_access("test_case.view")),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> BulkResult:
    needed = "test_case.delete" if body.action == "delete" else "test_case.edit"
    if not access.can(needed):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Missing permission: {needed}")
    cases = (
        await db.scalars(
            select(TestCase)
            .where(TestCase.id.in_(body.ids), TestCase.project_id == access.project.id, TestCase.deleted_at.is_(None))
            .order_by(TestCase.position)
            .with_for_update()
        )
    ).all()
    if len(cases) != len(set(body.ids)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Some test cases were not found")

    if body.action == "delete":
        now, batch = datetime.now(UTC), uuid.uuid4()
        for c in cases:
            c.deleted_at, c.deleted_batch = now, batch
        await log_activity(
            db, org_id=user.org_id, actor_id=user.id, action="cases.deleted", entity_type="test_case",
            entity_id=None, project_id=access.project.id, diff={"count": len(cases)},
        )
    elif body.action == "move":
        if body.section_id is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "section_id is required to move")
        section, _ = await load_section(db, user, body.section_id, "test_case.edit")
        if section.project_id != access.project.id:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Section belongs to another project")
        position = await next_case_position(db, section.id)
        for c in cases:
            if c.section_id != section.id:
                c.section_id, c.position = section.id, position
                position += 1
        await log_activity(
            db, org_id=user.org_id, actor_id=user.id, action="cases.moved", entity_type="test_case",
            entity_id=None, project_id=access.project.id, diff={"count": len(cases), "section": section.name},
        )
    else:
        fields = body.model_dump(include={"priority", "type_id"}, exclude_none=True)
        automated = body.is_automated
        if not fields and automated is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Nothing to update")
        await check_type(db, fields.get("type_id"))
        for c in cases:
            if automated is not None and c.is_automated != automated:
                c.is_automated = automated
                c.updated_by, c.updated_at = user.id, datetime.now(UTC)
            if not fields:
                continue
            current = await latest_version(db, c)
            content = {f: getattr(current, f) for f in VERSIONED_FIELDS}
            if all(content[k] == v for k, v in fields.items()):
                continue
            content |= fields
            c.version_no += 1
            for k, v in fields.items():
                setattr(c, k, v)
            c.updated_by, c.updated_at = user.id, datetime.now(UTC)
            add_version(db, c, content, user)
        await log_activity(
            db, org_id=user.org_id, actor_id=user.id, action="cases.updated", entity_type="test_case",
            entity_id=None, project_id=access.project.id, diff={"count": len(cases), "fields": sorted(fields) + (["is_automated"] if automated is not None else [])},
        )
    await db.flush()
    return BulkResult(count=len(cases))


@router.post("/sections/{section_id}/cases/reorder", status_code=status.HTTP_204_NO_CONTENT)
async def reorder_cases(
    section_id: uuid.UUID, body: ReorderIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> None:
    section, _ = await load_section(db, user, section_id, "test_case.edit")
    live = set(
        (
            await db.scalars(
                select(TestCase.id).where(TestCase.section_id == section.id, TestCase.deleted_at.is_(None))
            )
        ).all()
    )
    if set(body.ids) != live or len(body.ids) != len(live):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The list must contain every case in the section exactly once")
    for position, case_id in enumerate(body.ids, start=1):
        await db.execute(update(TestCase).where(TestCase.id == case_id).values(position=position))
