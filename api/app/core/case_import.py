"""Importing test cases from a parsed CSV: shared by the request (small files) and the worker
(large files). All or nothing: any bad row rejects the whole file."""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.activity import log_activity
from app.core.cases import add_version, default_estimate, new_case
from app.core.csv_import import CUSTOM_PREFIX, ParsedFile, build_cases, parse_custom_cell
from app.core.custom_fields import FieldValueError, applicable_fields, clean_value, project_members
from app.core.keys import next_numbers
from app.core.tracking import clean_references
from app.models import CustomField, Section, TestCase, TestCaseType, TestSuite, User

MAX_ERRORS = 100


class ImportRowErrors(Exception):
    def __init__(self, errors: list[tuple[int, str]]):
        self.errors = errors
        n = len(errors)
        super().__init__(f"{n} problem{'s' if n != 1 else ''} found. Nothing was imported.")

    def payload(self) -> dict:
        return {"detail": str(self), "errors": [{"row": r, "message": m} for r, m in self.errors[:MAX_ERRORS]]}


@dataclass
class ImportOutcome:
    cases: int
    suites: int
    sections: int


async def importable_fields(db: AsyncSession, project_id: uuid.UUID) -> list[CustomField]:
    """Case fields that can be filled by import: those that apply to a case with no field set."""
    return await applicable_fields(db, "case", project_id, None)


async def _people(db: AsyncSession, project_id: uuid.UUID) -> dict[str, str]:
    ids = await project_members(db, project_id)
    rows = (await db.execute(select(User.id, User.email, User.name).where(User.id.in_(ids)))).all()
    people: dict[str, str] = {}
    for uid, email, name in rows:
        people[email.lower()] = str(uid)
        people.setdefault(name.lower(), str(uid))  # a shared name resolves to whoever came first
    return people


async def import_cases(
    db: AsyncSession,
    user: User,
    project_id: uuid.UUID,
    parsed: ParsedFile,
    mapping: dict[str, int],
    filename: str,
    progress: Callable[[int], Awaitable[None]] | None = None,
) -> ImportOutcome:
    types = (await db.scalars(select(TestCaseType).where(TestCaseType.is_active))).all()
    fields = await importable_fields(db, project_id)
    by_id = {str(f.id): f for f in fields}
    cases, errors = build_cases(parsed, mapping, {t.name.lower(): t.name for t in types}, set(by_id))
    if not cases:  # a mapping problem, or nothing but empty rows
        raise ImportRowErrors(errors or [(1, "No test cases found in the file")])
    # Keep going so the person sees every problem in the file at once.

    # Custom field cells -> stored values; required fields must be filled on every case.
    values_by_row: dict[int, dict] = {}
    if fields:
        uses_people = any(f.type == "user" for f in fields if CUSTOM_PREFIX + str(f.id) in mapping)
        people = await _people(db, project_id) if uses_people else {}
        members = {uuid.UUID(v) for v in people.values()}
        required = [f for f in fields if f.required]
        for case in cases:
            values: dict = {}
            unreadable: set[str] = set()
            for fid, raw in case.custom.items():
                field = by_id[fid]
                try:
                    cleaned = clean_value(field, parse_custom_cell(field.type, field.options, raw, people), members)
                except (ValueError, FieldValueError) as exc:
                    errors.append((case.row, f"{field.name}: {exc}"))
                    unreadable.add(fid)
                    continue
                if cleaned is not None:
                    values[fid] = cleaned
            missing = [f.name for f in required if str(f.id) not in values and str(f.id) not in unreadable]
            if missing:
                errors.append((case.row, f"Fill in the required field{'s' if len(missing) > 1 else ''}: {', '.join(missing)}"))
            values_by_row[case.row] = values

    # External and Automation IDs must not clash with cases already in the project.
    for id_field, label in (("external_id", "External ID"), ("automation_id", "Automation ID")):
        wanted = {getattr(c, id_field).lower(): c.row for c in cases if getattr(c, id_field)}
        if not wanted:
            continue
        column = getattr(TestCase, id_field)
        taken = (
            await db.scalars(
                select(func.lower(column)).where(
                    TestCase.project_id == project_id, TestCase.deleted_at.is_(None), func.lower(column).in_(list(wanted))
                )
            )
        ).all()
        for value in taken:
            errors.append((wanted[value], f'{label} "{value}" is already used by a test case in this project'))
    if errors:
        raise ImportRowErrors(sorted(errors))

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
    section_pos = dict(
        (
            await db.execute(
                select(Section.suite_id, func.max(Section.position)).where(Section.project_id == project_id).group_by(Section.suite_id)
            )
        ).all()
    )

    pending_versions = []
    numbers = await next_numbers(db, user.org_id, "case", len(cases), scope_id=project_id)
    for index, (parsed_case, number) in enumerate(zip(cases, numbers, strict=True), start=1):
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
                "custom_values": values_by_row.get(parsed_case.row, {}),
            },
        )
        case.external_id, case.automation_id = parsed_case.external_id, parsed_case.automation_id
        case.is_automated, case.user_story = parsed_case.is_automated, parsed_case.user_story
        case.refs = clean_references(parsed_case.references)
        db.add(case)
        pending_versions.append((case, content))
        if index % 1000 == 0:
            await _write_batch(db, pending_versions, user)
            if progress:
                await progress(int(index / len(cases) * 80))
    await _write_batch(db, pending_versions, user)

    await log_activity(
        db, org_id=user.org_id, actor_id=user.id, action="cases.imported", entity_type="test_case",
        entity_id=None, project_id=project_id,
        diff={"count": len(cases), "file": filename[:200], "suites": created_suites, "sections": created_sections},
    )
    return ImportOutcome(cases=len(cases), suites=created_suites, sections=created_sections)


async def _write_batch(db: AsyncSession, pending: list, user: User) -> None:
    """Insert a batch of new cases, then their first versions, and let the session forget them.
    Keeping all 50,000 in the session ran the worker (0.5 GB in Azure) out of memory (5D-L)."""
    await db.flush()
    versions = [add_version(db, case, content, user) for case, content in pending]
    await db.flush()
    for case, _ in pending:
        db.expunge(case)
    for version in versions:
        db.expunge(version)
    pending.clear()

