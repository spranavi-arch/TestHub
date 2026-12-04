"""CSV import and export of test cases.

Import is all or nothing: any bad row rejects the file. Files over 5 MB or 5,000 rows (up to
25 MB / 50,000 rows) are stored in blob storage and imported by the worker as a background job;
the web app polls GET /jobs/{id}.
"""

import csv
import io
import json
import uuid
from datetime import date

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import JSONResponse, Response
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import storage
from app.core.case_import import ImportRowErrors, import_cases, importable_fields
from app.core.cases import case_key
from app.core.csv_import import (
    CUSTOM_PREFIX,
    JOB_MAX_BYTES,
    MAX_BYTES,
    MAX_ROWS,
    FIELDS,
    ImportFileError,
    ParsedFile,
    guess_mapping,
    read_csv,
)
from app.core.custom_fields import applicable_fields, display_value
from app.core.jobs import JobFailed, enqueue, handler, set_progress
from app.core.permissions import Access, check_access, require_access
from app.core.richtext import html_to_plain
from app.core.tenancy import get_current_user, get_db
from app.models import CustomField, FieldSetField, ImportMapping, Job, Section, TestCase, TestCaseVersion, TestSuite, User
from app.routers.cases import case_list_query
from app.schemas.repository import (
    ImportField,
    ImportMappingIn,
    ImportMappingOut,
    ImportPreview,
    ImportQueued,
    ImportResult,
)

router = APIRouter(tags=["test cases"])
IMPORT_JOB = "cases.import"


def _parse(data: bytes) -> ParsedFile:
    try:
        return read_csv(data)
    except ImportFileError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None


def _is_large(data: bytes, parsed: ParsedFile) -> bool:
    return len(data) > MAX_BYTES or len(parsed.rows) > MAX_ROWS


@router.post("/projects/{project_id}/cases/import/preview", response_model=ImportPreview)
async def preview_import(
    file: UploadFile = File(...),
    access: Access = Depends(require_access("test_case.edit")),
    db: AsyncSession = Depends(get_db),
) -> ImportPreview:
    data = await file.read(JOB_MAX_BYTES + 1)
    parsed = _parse(data)
    fields = await importable_fields(db, access.project.id)
    custom = [ImportField(key=CUSTOM_PREFIX + str(f.id), name=f.name, type=f.type, required=f.required) for f in fields]
    return ImportPreview(
        headers=parsed.headers,
        rows=parsed.rows[:20],
        row_count=len(parsed.rows),
        delimiter=parsed.delimiter,
        mapping=guess_mapping(parsed.headers, {c.key: c.name for c in custom}),
        custom_fields=custom,
        background=_is_large(data, parsed),
    )


def _mapping(raw: str) -> dict[str, int]:
    try:
        return {str(k): int(v) for k, v in json.loads(raw).items()}
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "mapping must be a JSON object of column numbers") from None


@router.post(
    "/projects/{project_id}/cases/import",
    response_model=ImportResult,
    responses={
        202: {"model": ImportQueued, "description": "Large file: queued as a background job"},
        422: {"description": "Row errors: {detail, errors: [{row, message}]}"},
    },
)
async def run_import(
    file: UploadFile = File(...),
    mapping: str = Form(..., description='JSON object: field -> column index, e.g. {"title": 0, "cf:<id>": 5}'),
    access: Access = Depends(require_access("test_case.edit")),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    field_map = _mapping(mapping)
    data = await file.read(JOB_MAX_BYTES + 1)
    parsed = _parse(data)
    filename = (file.filename or "")[:200]

    if _is_large(data, parsed):
        blob_path = f"{user.org_id}/imports/{uuid.uuid4()}.csv"
        await storage.put_bytes(blob_path, data)
        job = await enqueue(
            db, user=user, kind=IMPORT_JOB, project_id=access.project.id,
            payload={"blob": blob_path, "mapping": field_map, "filename": filename},
        )
        return JSONResponse(status_code=status.HTTP_202_ACCEPTED, content={"job_id": str(job.id)})

    try:
        outcome = await import_cases(db, user, access.project.id, parsed, field_map, filename)
    except ImportRowErrors as exc:
        return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, content=exc.payload())
    return ImportResult(cases=outcome.cases, suites=outcome.suites, sections=outcome.sections)


@handler(IMPORT_JOB)
async def import_job(db: AsyncSession, job: Job, user: User) -> dict:
    payload = job.payload
    try:
        await check_access(db, user, job.project_id, "test_case.edit")
    except HTTPException:
        raise JobFailed("You no longer have permission to add test cases to this project") from None
    try:
        data = await storage.get_bytes(payload["blob"])
        try:
            parsed = read_csv(data)
        except ImportFileError as exc:
            raise JobFailed(str(exc)) from None

        async def progress(percent: int) -> None:
            await set_progress(job.id, percent)

        try:
            outcome = await import_cases(db, user, job.project_id, parsed, payload["mapping"], payload.get("filename", ""), progress)
        except ImportRowErrors as exc:
            raise JobFailed(str(exc), exc.payload()) from None
    finally:
        await storage.delete_blob(payload["blob"])
    return {"cases": outcome.cases, "suites": outcome.suites, "sections": outcome.sections}


# ------------------------------------------------------------------ saved mappings
def _mapping_out(m: ImportMapping) -> ImportMappingOut:
    return ImportMappingOut(id=m.id, name=m.name, mapping=m.mapping, created_at=m.created_at)


@router.get("/projects/{project_id}/import-mappings", response_model=list[ImportMappingOut])
async def list_mappings(
    access: Access = Depends(require_access("test_case.edit")), db: AsyncSession = Depends(get_db)
) -> list[ImportMappingOut]:
    rows = await db.scalars(
        select(ImportMapping).where(ImportMapping.project_id == access.project.id).order_by(func.lower(ImportMapping.name))
    )
    return [_mapping_out(m) for m in rows.all()]


@router.post("/projects/{project_id}/import-mappings", response_model=ImportMappingOut, status_code=status.HTTP_201_CREATED)
async def save_mapping(
    body: ImportMappingIn,
    access: Access = Depends(require_access("test_case.edit")),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ImportMappingOut:
    """Saved by column header, so the mapping works for the next file with the same headers.
    Saving under an existing name replaces that mapping."""
    bad = [k for k in body.mapping if k not in FIELDS and not k.startswith(CUSTOM_PREFIX)]
    if bad:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Unknown field: {bad[0]}")
    existing = await db.scalar(
        select(ImportMapping).where(
            ImportMapping.project_id == access.project.id, func.lower(ImportMapping.name) == body.name.lower()
        )
    )
    if existing:
        existing.mapping = body.mapping
        await db.flush()
        return _mapping_out(existing)
    m = ImportMapping(
        id=uuid.uuid4(), org_id=user.org_id, project_id=access.project.id, name=body.name, mapping=body.mapping, created_by=user.id
    )
    db.add(m)
    try:
        await db.flush()
    except IntegrityError:  # saved by someone else at the same moment
        raise HTTPException(status.HTTP_409_CONFLICT, "A mapping with this name already exists") from None
    await db.refresh(m)
    return _mapping_out(m)


@router.delete("/import-mappings/{mapping_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_mapping(
    mapping_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> None:
    m = await db.get(ImportMapping, mapping_id)
    if m is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Mapping not found")
    await check_access(db, user, m.project_id, "test_case.edit")
    await db.delete(m)


# ------------------------------------------------------------------ export
EXPORT_BATCH = 1000
_PRIORITY_LABELS = {"critical": "Critical", "high": "High", "medium": "Medium", "low": "Low"}


def _numbered(items: list[str]) -> str:
    if len(items) <= 1:
        return items[0] if items else ""
    return "\n".join(f"{i}. {text}".rstrip() for i, text in enumerate(items, start=1))


@router.get("/projects/{project_id}/cases/export.csv")
async def export_cases(
    access: Access = Depends(require_access("test_case.view")),
    db: AsyncSession = Depends(get_db),
    suite_id: uuid.UUID | None = None,
    section_id: uuid.UUID | None = None,
    type_id: list[uuid.UUID] = Query(default=[]),
    priority: list[str] = Query(default=[]),
    q: str | None = Query(default=None, max_length=200),
    cf: list[str] = Query(default=[]),
    automated: bool | None = None,
) -> Response:
    """The cases matching the list's filters, in the same columns import reads (round trip)."""
    project = access.project
    fields = await applicable_fields(db, "case", project.id)
    # Fields that only apply through a field set are exported too: they are the case's data.
    set_fields = [f for f in await _set_fields(db, project.id) if f.id not in {x.id for x in fields}]
    fields = fields + set_fields
    people = {}
    if any(f.type == "user" for f in fields):
        people = {str(u.id): u.email for u in (await db.scalars(select(User))).all()}

    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(
        ["ID", "Suite", "Section", "Title", "Type", "Priority", "Estimate", "Preconditions", "Steps", "Expected",
         "External ID", "Automation ID", "References", "Automated", "User story", *[f.name for f in fields]]
    )
    base = await case_list_query(db, project.id, suite_id, section_id, type_id, priority, q, cf, automated, project.key)
    query = (
        base.add_columns(TestSuite.name, Section.name, TestCaseVersion)
        .join(TestCaseVersion, (TestCaseVersion.case_id == TestCase.id) & (TestCaseVersion.version_no == TestCase.version_no))
        .order_by(TestSuite.position, Section.position, TestCase.position, TestCase.number)
    )
    offset = 0
    while True:
        rows = (await db.execute(query.offset(offset).limit(EXPORT_BATCH))).all()
        for case, _suite_id, type_name, suite_name, section_name, version in rows:
            values = version.custom_values or {}
            custom = []
            for f in fields:
                value = values.get(str(f.id))
                custom.append(people.get(value, "") if f.type == "user" and value else display_value(f, value))
            writer.writerow([
                case_key(project.key, case.number), suite_name, section_name, case.title, type_name or "",
                _PRIORITY_LABELS.get(case.priority, case.priority), case.estimate_minutes or "",
                html_to_plain(version.preconditions),
                _numbered([html_to_plain(s.get("instruction", "")) for s in version.steps]),
                _numbered([html_to_plain(s.get("expected", "")) for s in version.steps]),
                case.external_id or "", case.automation_id or "", ", ".join(case.refs or []),
                "Yes" if case.is_automated else "No", case.user_story or "", *custom,
            ])
        if len(rows) < EXPORT_BATCH:
            break
        offset += EXPORT_BATCH
    filename = f"{project.key}-test-cases-{date.today().isoformat()}.csv"
    return Response(
        content="﻿" + out.getvalue(),  # BOM so Excel reads UTF-8
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


async def _set_fields(db: AsyncSession, project_id: uuid.UUID):
    return list(
        (
            await db.scalars(
                select(CustomField)
                .where(
                    CustomField.entity == "case",
                    CustomField.is_active,
                    CustomField.deleted_at.is_(None),
                    CustomField.id.in_(select(FieldSetField.field_id)),
                    or_(CustomField.project_ids.is_(None), CustomField.project_ids.any(project_id)),
                )
                .order_by(CustomField.position, CustomField.created_at)
            )
        ).all()
    )
