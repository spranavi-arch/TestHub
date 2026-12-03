"""Custom fields, field sets, test case types and background jobs (mostly Admin screens)."""

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.activity import log_activity
from app.core.cases import VERSIONED_FIELDS, add_version, latest_version
from app.core.custom_fields import clean_options
from app.core.tenancy import get_current_user, get_db, require_admin
from app.models import CustomField, FieldSet, FieldSetField, Job, Project, TestCase, TestCaseType, User
from app.schemas.fields import (
    CaseTypeAdminOut,
    CaseTypeIn,
    CaseTypeReorder,
    CaseTypeUpdate,
    CustomFieldIn,
    CustomFieldOut,
    CustomFieldUpdate,
    FieldReorder,
    FieldSetIn,
    FieldSetOut,
    FieldSetUpdate,
    JobOut,
)

router = APIRouter(tags=["custom fields"])


def _conflict(message: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, message)


def _unprocessable(message: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, message)


async def _log(db: AsyncSession, user: User, action: str, entity_type: str, entity_id, diff: dict) -> None:
    await log_activity(
        db, org_id=user.org_id, actor_id=user.id, action=action, entity_type=entity_type, entity_id=entity_id, diff=diff
    )


# ------------------------------------------------------------------ custom fields
async def _set_memberships(db: AsyncSession) -> dict[uuid.UUID, list[uuid.UUID]]:
    rows = await db.execute(
        select(FieldSetField.field_id, FieldSetField.field_set_id)
        .join(FieldSet, FieldSet.id == FieldSetField.field_set_id)
        .where(FieldSet.deleted_at.is_(None))
    )
    out: dict[uuid.UUID, list[uuid.UUID]] = {}
    for field_id, set_id in rows.all():
        out.setdefault(field_id, []).append(set_id)
    return out


def _field_out(f: CustomField, sets: dict[uuid.UUID, list[uuid.UUID]]) -> CustomFieldOut:
    out = CustomFieldOut.model_validate(f)
    out.field_set_ids = sets.get(f.id, [])
    return out


async def _check_projects(db: AsyncSession, project_ids: list[uuid.UUID] | None) -> list[uuid.UUID] | None:
    if project_ids is None:
        return None
    ids = list(dict.fromkeys(project_ids))
    if not ids:
        raise _unprocessable("Choose at least one project, or make the field available in every project")
    found = set((await db.scalars(select(Project.id).where(Project.id.in_(ids), Project.deleted_at.is_(None)))).all())
    if len(found) != len(ids):
        raise _unprocessable("Unknown project")
    return ids


async def _name_free(db: AsyncSession, entity: str, name: str, exclude: uuid.UUID | None = None) -> None:
    query = select(CustomField.id).where(
        CustomField.entity == entity, CustomField.deleted_at.is_(None), func.lower(CustomField.name) == name.lower()
    )
    if exclude:
        query = query.where(CustomField.id != exclude)
    if await db.scalar(query):
        raise _conflict(f'A field named "{name}" already exists')


async def _live_field(db: AsyncSession, field_id: uuid.UUID) -> CustomField:
    field = await db.scalar(select(CustomField).where(CustomField.id == field_id, CustomField.deleted_at.is_(None)))
    if field is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")
    return field


@router.get("/custom-fields", response_model=list[CustomFieldOut])
async def list_fields(
    entity: str | None = Query(default=None, pattern="^(case|result)$"),
    project_id: uuid.UUID | None = None,
    include_inactive: bool = False,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[CustomFieldOut]:
    """Fields for forms. With project_id, only those available in that project."""
    query = select(CustomField).where(CustomField.deleted_at.is_(None))
    if entity:
        query = query.where(CustomField.entity == entity)
    if not (include_inactive and user.is_admin):
        query = query.where(CustomField.is_active)
    if project_id:
        query = query.where((CustomField.project_ids.is_(None)) | CustomField.project_ids.any(project_id))
    rows = (await db.scalars(query.order_by(CustomField.entity, CustomField.position, CustomField.created_at))).all()
    sets = await _set_memberships(db)
    return [_field_out(f, sets) for f in rows]


@router.post("/admin/custom-fields", response_model=CustomFieldOut, status_code=status.HTTP_201_CREATED)
async def create_field(
    body: CustomFieldIn, user: User = Depends(require_admin), db: AsyncSession = Depends(get_db)
) -> CustomFieldOut:
    await _name_free(db, body.entity, body.name)
    position = await db.scalar(
        select(func.coalesce(func.max(CustomField.position), 0)).where(CustomField.entity == body.entity)
    )
    field = CustomField(
        id=uuid.uuid4(), org_id=user.org_id, entity=body.entity, type=body.type, name=body.name,
        description=body.description.strip(), options=clean_options(body.type, body.options), required=body.required,
        position=int(position or 0) + 1, project_ids=await _check_projects(db, body.project_ids),
    )
    db.add(field)
    await db.flush()
    await _log(db, user, "custom_field.created", "custom_field", field.id, {"name": field.name, "entity": field.entity, "type": field.type})
    return _field_out(field, {})


@router.patch("/admin/custom-fields/{field_id}", response_model=CustomFieldOut)
async def update_field(
    field_id: uuid.UUID, body: CustomFieldUpdate, user: User = Depends(require_admin), db: AsyncSession = Depends(get_db)
) -> CustomFieldOut:
    field = await _live_field(db, field_id)
    changed = []
    if body.name is not None and body.name != field.name:
        await _name_free(db, field.entity, body.name, exclude=field.id)
        field.name = body.name
        changed.append("name")
    if body.description is not None and body.description.strip() != field.description:
        field.description = body.description.strip()
        changed.append("description")
    if body.options is not None:
        options = clean_options(field.type, body.options, existing=field.options)
        if options != field.options:
            field.options = options
            changed.append("options")
    for attr in ("required", "is_active"):
        value = getattr(body, attr)
        if value is not None and value != getattr(field, attr):
            setattr(field, attr, value)
            changed.append(attr)
    if body.all_projects:
        if field.project_ids is not None:
            field.project_ids = None
            changed.append("projects")
    elif body.project_ids is not None:
        ids = await _check_projects(db, body.project_ids)
        if ids != field.project_ids:
            field.project_ids = ids
            changed.append("projects")
    if changed:
        await _log(db, user, "custom_field.updated", "custom_field", field.id, {"name": field.name, "fields": changed})
    await db.flush()
    return _field_out(field, await _set_memberships(db))


@router.delete("/admin/custom-fields/{field_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_field(field_id: uuid.UUID, user: User = Depends(require_admin), db: AsyncSession = Depends(get_db)) -> None:
    """Stored values stay in case history but are no longer shown or editable."""
    field = await _live_field(db, field_id)
    field.deleted_at = datetime.now(UTC)
    await db.execute(delete(FieldSetField).where(FieldSetField.field_id == field.id))
    await _log(db, user, "custom_field.deleted", "custom_field", field.id, {"name": field.name})


@router.post("/admin/custom-fields/reorder", status_code=status.HTTP_204_NO_CONTENT)
async def reorder_fields(body: FieldReorder, _: User = Depends(require_admin), db: AsyncSession = Depends(get_db)) -> None:
    live = set(
        (await db.scalars(select(CustomField.id).where(CustomField.entity == body.entity, CustomField.deleted_at.is_(None)))).all()
    )
    if set(body.ids) != live or len(body.ids) != len(live):
        raise _unprocessable("The list must contain every field exactly once")
    for position, fid in enumerate(body.ids, start=1):
        await db.execute(update(CustomField).where(CustomField.id == fid).values(position=position))


# ------------------------------------------------------------------ field sets
async def _set_out(db: AsyncSession, fs: FieldSet) -> FieldSetOut:
    field_ids = list(
        (
            await db.scalars(
                select(FieldSetField.field_id)
                .join(CustomField, CustomField.id == FieldSetField.field_id)
                .where(FieldSetField.field_set_id == fs.id)
                .order_by(CustomField.position)
            )
        ).all()
    )
    count = await db.scalar(
        select(func.count()).where(TestCase.field_set_id == fs.id, TestCase.deleted_at.is_(None))
    )
    return FieldSetOut(id=fs.id, name=fs.name, field_ids=field_ids, case_count=count or 0)


async def _set_fields(db: AsyncSession, user: User, fs: FieldSet, field_ids: list[uuid.UUID]) -> None:
    ids = list(dict.fromkeys(field_ids))
    if ids:
        ok = set(
            (
                await db.scalars(
                    select(CustomField.id).where(
                        CustomField.id.in_(ids), CustomField.entity == "case", CustomField.deleted_at.is_(None)
                    )
                )
            ).all()
        )
        if len(ok) != len(ids):
            raise _unprocessable("A field set can only hold test case fields")
    await db.execute(delete(FieldSetField).where(FieldSetField.field_set_id == fs.id))
    for fid in ids:
        db.add(FieldSetField(field_set_id=fs.id, field_id=fid, org_id=user.org_id))


async def _set_name_free(db: AsyncSession, name: str, exclude: uuid.UUID | None = None) -> None:
    query = select(FieldSet.id).where(FieldSet.deleted_at.is_(None), func.lower(FieldSet.name) == name.lower())
    if exclude:
        query = query.where(FieldSet.id != exclude)
    if await db.scalar(query):
        raise _conflict(f'A field set named "{name}" already exists')


async def _live_set(db: AsyncSession, set_id: uuid.UUID) -> FieldSet:
    fs = await db.scalar(select(FieldSet).where(FieldSet.id == set_id, FieldSet.deleted_at.is_(None)))
    if fs is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field set not found")
    return fs


@router.get("/field-sets", response_model=list[FieldSetOut])
async def list_field_sets(_: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> list[FieldSetOut]:
    rows = (await db.scalars(select(FieldSet).where(FieldSet.deleted_at.is_(None)).order_by(func.lower(FieldSet.name)))).all()
    return [await _set_out(db, fs) for fs in rows]


@router.post("/admin/field-sets", response_model=FieldSetOut, status_code=status.HTTP_201_CREATED)
async def create_field_set(body: FieldSetIn, user: User = Depends(require_admin), db: AsyncSession = Depends(get_db)) -> FieldSetOut:
    await _set_name_free(db, body.name)
    fs = FieldSet(id=uuid.uuid4(), org_id=user.org_id, name=body.name)
    db.add(fs)
    await db.flush()
    await _set_fields(db, user, fs, body.field_ids)
    await db.flush()
    await _log(db, user, "field_set.created", "field_set", fs.id, {"name": fs.name})
    return await _set_out(db, fs)


@router.patch("/admin/field-sets/{set_id}", response_model=FieldSetOut)
async def update_field_set(
    set_id: uuid.UUID, body: FieldSetUpdate, user: User = Depends(require_admin), db: AsyncSession = Depends(get_db)
) -> FieldSetOut:
    fs = await _live_set(db, set_id)
    if body.name is not None and body.name != fs.name:
        await _set_name_free(db, body.name, exclude=fs.id)
        fs.name = body.name
    if body.field_ids is not None:
        await _set_fields(db, user, fs, body.field_ids)
    await db.flush()
    await _log(db, user, "field_set.updated", "field_set", fs.id, {"name": fs.name})
    return await _set_out(db, fs)


@router.delete("/admin/field-sets/{set_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_field_set(set_id: uuid.UUID, user: User = Depends(require_admin), db: AsyncSession = Depends(get_db)) -> None:
    """Cases that used the set go back to showing only the fields that belong to no set."""
    fs = await _live_set(db, set_id)
    fs.deleted_at = datetime.now(UTC)
    await db.execute(delete(FieldSetField).where(FieldSetField.field_set_id == fs.id))
    await db.execute(update(TestCase).where(TestCase.field_set_id == fs.id).values(field_set_id=None))
    await _log(db, user, "field_set.deleted", "field_set", fs.id, {"name": fs.name})


# ------------------------------------------------------------------ test case types
async def _type_counts(db: AsyncSession) -> dict[uuid.UUID, int]:
    rows = await db.execute(
        select(TestCase.type_id, func.count()).where(TestCase.deleted_at.is_(None)).group_by(TestCase.type_id)
    )
    return {t: n for t, n in rows.all() if t}


async def _live_type(db: AsyncSession, type_id: uuid.UUID) -> TestCaseType:
    t = await db.scalar(select(TestCaseType).where(TestCaseType.id == type_id, TestCaseType.is_active))
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Test case type not found")
    return t


async def _type_name_free(db: AsyncSession, name: str, exclude: uuid.UUID | None = None) -> None:
    query = select(TestCaseType.id).where(TestCaseType.is_active, func.lower(TestCaseType.name) == name.lower())
    if exclude:
        query = query.where(TestCaseType.id != exclude)
    if await db.scalar(query):
        raise _conflict(f'A type named "{name}" already exists')


@router.get("/admin/case-types", response_model=list[CaseTypeAdminOut])
async def admin_case_types(_: User = Depends(require_admin), db: AsyncSession = Depends(get_db)) -> list[CaseTypeAdminOut]:
    counts = await _type_counts(db)
    rows = (await db.scalars(select(TestCaseType).where(TestCaseType.is_active).order_by(TestCaseType.position))).all()
    out = []
    for t in rows:
        item = CaseTypeAdminOut.model_validate(t)
        item.case_count = counts.get(t.id, 0)
        out.append(item)
    return out


@router.post("/admin/case-types", response_model=CaseTypeAdminOut, status_code=status.HTTP_201_CREATED)
async def create_case_type(body: CaseTypeIn, user: User = Depends(require_admin), db: AsyncSession = Depends(get_db)) -> CaseTypeAdminOut:
    await _type_name_free(db, body.name)
    position = await db.scalar(select(func.coalesce(func.max(TestCaseType.position), 0)))
    t = TestCaseType(id=uuid.uuid4(), org_id=user.org_id, name=body.name, position=int(position or 0) + 1)
    db.add(t)
    await db.flush()
    await _log(db, user, "case_type.created", "case_type", t.id, {"name": t.name})
    return CaseTypeAdminOut.model_validate(t)


@router.patch("/admin/case-types/{type_id}", response_model=CaseTypeAdminOut)
async def rename_case_type(
    type_id: uuid.UUID, body: CaseTypeUpdate, user: User = Depends(require_admin), db: AsyncSession = Depends(get_db)
) -> CaseTypeAdminOut:
    t = await _live_type(db, type_id)
    if body.name != t.name:
        await _type_name_free(db, body.name, exclude=t.id)
        await _log(db, user, "case_type.updated", "case_type", t.id, {"name": {"from": t.name, "to": body.name}})
        t.name = body.name
    await db.flush()
    out = CaseTypeAdminOut.model_validate(t)
    out.case_count = (await _type_counts(db)).get(t.id, 0)
    return out


@router.post("/admin/case-types/reorder", status_code=status.HTTP_204_NO_CONTENT)
async def reorder_case_types(body: CaseTypeReorder, _: User = Depends(require_admin), db: AsyncSession = Depends(get_db)) -> None:
    live = set((await db.scalars(select(TestCaseType.id).where(TestCaseType.is_active))).all())
    if set(body.ids) != live or len(body.ids) != len(live):
        raise _unprocessable("The list must contain every type exactly once")
    for position, tid in enumerate(body.ids, start=1):
        await db.execute(update(TestCaseType).where(TestCaseType.id == tid).values(position=position))


@router.delete("/admin/case-types/{type_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_case_type(
    type_id: uuid.UUID,
    move_to: uuid.UUID | None = None,
    user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Cases using the type move to `move_to` (a new version each, so history stays true).
    The type itself is switched off, not removed, because old versions still name it."""
    t = await _live_type(db, type_id)
    if await db.scalar(select(func.count()).where(TestCaseType.is_active)) <= 1:
        raise _conflict("Keep at least one test case type")
    cases = (
        await db.scalars(select(TestCase).where(TestCase.type_id == t.id, TestCase.deleted_at.is_(None)).with_for_update())
    ).all()
    target = None
    if cases:
        if move_to is None:
            raise _unprocessable(f"{len(cases)} test case{'s use' if len(cases) != 1 else ' uses'} this type. Choose a type to move them to.")
        if move_to == t.id:
            raise _unprocessable("Choose a different type to move the test cases to")
        target = await _live_type(db, move_to)
        for case in cases:
            current = await latest_version(db, case)
            content = {f: getattr(current, f) for f in VERSIONED_FIELDS} | {"type_id": target.id}
            case.version_no += 1
            case.type_id = target.id
            case.updated_by, case.updated_at = user.id, datetime.now(UTC)
            add_version(db, case, content, user)
    t.is_active = False
    await _log(
        db, user, "case_type.deleted", "case_type", t.id,
        {"name": t.name, "moved": len(cases), **({"to": target.name} if target else {})},
    )


# ------------------------------------------------------------------ jobs
async def _job_out(db: AsyncSession, job: Job) -> JobOut:
    out = JobOut.model_validate(job)
    if job.created_by:
        out.created_by_name = await db.scalar(select(User.name).where(User.id == job.created_by))
    return out


@router.get("/jobs/{job_id}", response_model=JobOut)
async def get_job(job_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JobOut:
    job = await db.get(Job, job_id)
    if job is None or (job.created_by != user.id and not user.is_admin):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    return await _job_out(db, job)


@router.get("/admin/jobs", response_model=list[JobOut])
async def list_jobs(_: User = Depends(require_admin), db: AsyncSession = Depends(get_db)) -> list[JobOut]:
    since = datetime.now(UTC) - timedelta(days=30)
    rows = await db.execute(
        select(Job, User.name)
        .outerjoin(User, User.id == Job.created_by)
        .where(Job.created_at >= since)
        .order_by(Job.created_at.desc())
        .limit(200)
    )
    out = []
    for job, name in rows.all():
        item = JobOut.model_validate(job)
        item.created_by_name = name
        out.append(item)
    return out
