"""CSV import of test cases (basic, Phase 1). All or nothing: any bad row rejects the file."""

import json
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.activity import log_activity
from app.core.cases import add_version, default_estimate, new_case
from app.core.csv_import import MAX_BYTES, ImportFileError, build_cases, guess_mapping, read_csv
from app.core.keys import next_numbers
from app.core.permissions import Access, require_access
from app.core.tenancy import get_current_user, get_db
from app.models import Section, TestCase, TestCaseType, TestSuite, User
from app.schemas.repository import ImportPreview, ImportResult

router = APIRouter(tags=["test cases"])


async def _read(file: UploadFile):
    data = await file.read(MAX_BYTES + 1)
    try:
        return read_csv(data)
    except ImportFileError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None


@router.post("/projects/{project_id}/cases/import/preview", response_model=ImportPreview)
async def preview_import(
    file: UploadFile = File(...),
    _: Access = Depends(require_access("test_case.edit")),
) -> ImportPreview:
    parsed = await _read(file)
    return ImportPreview(
        headers=parsed.headers,
        rows=parsed.rows[:20],
        row_count=len(parsed.rows),
        delimiter=parsed.delimiter,
        mapping=guess_mapping(parsed.headers),
    )


@router.post(
    "/projects/{project_id}/cases/import",
    response_model=ImportResult,
    responses={422: {"description": "Row errors: {detail, errors: [{row, message}]}"}},
)
async def run_import(
    file: UploadFile = File(...),
    mapping: str = Form(..., description='JSON object: field -> column index, e.g. {"title": 0}'),
    access: Access = Depends(require_access("test_case.edit")),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        field_map = {str(k): int(v) for k, v in json.loads(mapping).items()}
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "mapping must be a JSON object of column numbers") from None
    parsed = await _read(file)

    types = (await db.scalars(select(TestCaseType).where(TestCaseType.is_active))).all()
    cases, errors = build_cases(parsed, field_map, {t.name.lower(): t.name for t in types})
    if errors:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={
                "detail": f"{len(errors)} problem{'s' if len(errors) != 1 else ''} found. Nothing was imported.",
                "errors": [{"row": r, "message": m} for r, m in errors[:100]],
            },
        )
    if not cases:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "No test cases found in the file")

    project_id = access.project.id
    type_ids = {t.name: t.id for t in types}
    estimate_default = await default_estimate(db, user.org_id)

    # Reuse suites and sections that already exist (matched by name, case-insensitive).
    suites = {
        s.name.lower(): s
        for s in (await db.scalars(select(TestSuite).where(TestSuite.project_id == project_id, TestSuite.deleted_at.is_(None)))).all()
    }
    sections = {
        (s.suite_id, s.name.lower()): s
        for s in (await db.scalars(select(Section).where(Section.project_id == project_id, Section.deleted_at.is_(None)))).all()
    }
    suite_pos = int(await db.scalar(select(func.coalesce(func.max(TestSuite.position), 0)).where(TestSuite.project_id == project_id)) or 0)
    created_suites = created_sections = 0
    case_pos: dict = {}
    # Existing suites' last section positions, so new sections are appended.
    section_pos = dict(
        (await db.execute(select(Section.suite_id, func.max(Section.position)).where(Section.project_id == project_id).group_by(Section.suite_id))).all()
    )

    pending_versions = []
    numbers = await next_numbers(db, user.org_id, "case", len(cases), scope_id=project_id)
    for parsed_case, number in zip(cases, numbers, strict=True):
        suite = suites.get(parsed_case.suite.lower())
        if suite is None:
            suite_pos += 1
            suite = TestSuite(
                id=uuid.uuid4(), org_id=user.org_id, project_id=project_id, name=parsed_case.suite,
                position=suite_pos, created_by=user.id,
            )
            db.add(suite)
            await db.flush()  # few suites: insert now so new sections can reference them
            suites[suite.name.lower()] = suite
            created_suites += 1
        section = sections.get((suite.id, parsed_case.section.lower()))
        if section is None:
            section_pos[suite.id] = section_pos.get(suite.id, 0) + 1
            section = Section(
                id=uuid.uuid4(), org_id=user.org_id, project_id=project_id, suite_id=suite.id,
                name=parsed_case.section, position=section_pos[suite.id], created_by=user.id,
            )
            db.add(section)
            await db.flush()
            case_pos[section.id] = 0
            sections[(suite.id, section.name.lower())] = section
            created_sections += 1
        if section.id not in case_pos:
            case_pos[section.id] = int(
                await db.scalar(select(func.coalesce(func.max(TestCase.position), 0)).where(TestCase.section_id == section.id)) or 0
            )
        case_pos[section.id] += 1
        case, content = new_case(
            user=user, section=section, number=number, position=case_pos[section.id],
            content={
                "title": parsed_case.title,
                "type_id": type_ids.get(parsed_case.type_name) if parsed_case.type_name else None,
                "priority": parsed_case.priority,
                "estimate_minutes": parsed_case.estimate if parsed_case.estimate is not None else estimate_default,
                "preconditions": parsed_case.preconditions,
                "steps": parsed_case.steps,
            },
        )
        db.add(case)
        pending_versions.append((case, content))
    await db.flush()  # all cases in one round of inserts, then all their versions
    for case, content in pending_versions:
        add_version(db, case, content, user)
    await db.flush()

    await log_activity(
        db, org_id=user.org_id, actor_id=user.id, action="cases.imported", entity_type="test_case",
        entity_id=None, project_id=project_id,
        diff={"count": len(cases), "file": (file.filename or "")[:200], "suites": created_suites, "sections": created_sections},
    )
    return ImportResult(cases=len(cases), suites=created_suites, sections=created_sections)
