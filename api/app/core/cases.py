"""Shared test case logic: versions, creation and the key shown to users (e.g. MM-12)."""

import uuid
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.richtext import clean_html
from app.models import Organization, Section, TestCase, TestCaseType, TestCaseVersion, User

VERSIONED_FIELDS = ("title", "type_id", "priority", "estimate_minutes", "preconditions", "steps", "custom_values")


def case_key(project_key: str, number: int) -> str:
    return f"{project_key}-{number}"


def clean_steps(steps: list[Any]) -> list[dict[str, str]]:
    out = []
    for step in steps:
        data = step if isinstance(step, dict) else step.model_dump()
        instruction, expected = clean_html(data.get("instruction")), clean_html(data.get("expected"))
        if instruction or expected:  # drop rows the user left completely empty
            out.append({"instruction": instruction, "expected": expected})
    return out


async def check_type(db: AsyncSession, type_id: uuid.UUID | None) -> None:
    if type_id is not None and not await db.scalar(
        select(TestCaseType.id).where(TestCaseType.id == type_id, TestCaseType.is_active)
    ):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown test case type")


async def default_estimate(db: AsyncSession, org_id: uuid.UUID) -> int | None:
    settings = await db.scalar(select(Organization.settings).where(Organization.id == org_id)) or {}
    value = settings.get("default_estimate_minutes")
    return int(value) if isinstance(value, int) else None


async def next_case_position(db: AsyncSession, section_id: uuid.UUID) -> int:
    current = await db.scalar(
        select(func.coalesce(func.max(TestCase.position), 0)).where(
            TestCase.section_id == section_id, TestCase.deleted_at.is_(None)
        )
    )
    return int(current or 0) + 1


def add_version(db: AsyncSession, case: TestCase, content: dict[str, Any], user: User) -> TestCaseVersion:
    """Record the case's content as a new immutable version (case.version_no must already be set)."""
    version = TestCaseVersion(
        id=uuid.uuid4(),
        org_id=case.org_id,
        case_id=case.id,
        version_no=case.version_no,
        title=content["title"],
        preconditions=content.get("preconditions", ""),
        steps=content.get("steps", []),
        type_id=content.get("type_id"),
        priority=content["priority"],
        estimate_minutes=content.get("estimate_minutes"),
        custom_values=content.get("custom_values") or {},
        created_by=user.id,
    )
    case.custom_values = version.custom_values  # the list filters on the current values
    db.add(version)
    return version


def new_case(
    *, user: User, section: Section, number: int, position: int, content: dict[str, Any]
) -> tuple[TestCase, dict[str, Any]]:
    """Build a case and its version-1 content. Caller adds the case, flushes, then add_version()."""
    field_set_id = content.get("field_set_id")
    content = {
        "title": content["title"],
        "type_id": content.get("type_id"),
        "priority": content.get("priority") or "medium",
        "estimate_minutes": content.get("estimate_minutes"),
        "preconditions": clean_html(content.get("preconditions")),
        "steps": clean_steps(content.get("steps") or []),
        "custom_values": content.get("custom_values") or {},  # already validated by the caller
    }
    case = TestCase(
        id=uuid.uuid4(),
        org_id=user.org_id,
        project_id=section.project_id,
        section_id=section.id,
        number=number,
        title=content["title"],
        type_id=content["type_id"],
        priority=content["priority"],
        estimate_minutes=content["estimate_minutes"],
        field_set_id=field_set_id,
        custom_values=content["custom_values"],
        position=position,
        version_no=1,
        created_by=user.id,
        updated_by=user.id,
    )
    return case, content


async def latest_version(db: AsyncSession, case: TestCase) -> TestCaseVersion:
    version = await db.scalar(
        select(TestCaseVersion).where(
            TestCaseVersion.case_id == case.id, TestCaseVersion.version_no == case.version_no
        )
    )
    assert version is not None, "every case has a current version"
    return version
