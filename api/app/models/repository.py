import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, created_at_col, uuid_pk

PRIORITIES = ("critical", "high", "medium", "low")


def _fk(target: str, **kw) -> Mapped:
    return mapped_column(UUID(as_uuid=True), ForeignKey(target), **kw)


def _updated_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class TestSuite(Base):
    __tablename__ = "test_suites"
    __test__ = False  # not a pytest class

    id: Mapped[uuid.UUID] = uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id", nullable=False)
    project_id: Mapped[uuid.UUID] = _fk("projects.id", nullable=False)
    name: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str] = mapped_column(String, nullable=False, default="")
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by: Mapped[uuid.UUID | None] = _fk("users.id")
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = _updated_at()
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_batch: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class Section(Base):
    __tablename__ = "sections"

    id: Mapped[uuid.UUID] = uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id", nullable=False)
    project_id: Mapped[uuid.UUID] = _fk("projects.id", nullable=False)
    suite_id: Mapped[uuid.UUID] = _fk("test_suites.id", nullable=False)
    name: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str] = mapped_column(String, nullable=False, default="")
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by: Mapped[uuid.UUID | None] = _fk("users.id")
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = _updated_at()
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_batch: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class TestCaseType(Base):
    __tablename__ = "test_case_types"
    __test__ = False

    id: Mapped[uuid.UUID] = uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id", nullable=False)
    name: Mapped[str] = mapped_column(String, nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class TestCase(Base):
    __tablename__ = "test_cases"
    __test__ = False

    id: Mapped[uuid.UUID] = uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id", nullable=False)
    project_id: Mapped[uuid.UUID] = _fk("projects.id", nullable=False)
    section_id: Mapped[uuid.UUID] = _fk("sections.id", nullable=False)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String, nullable=False)
    type_id: Mapped[uuid.UUID | None] = _fk("test_case_types.id")
    priority: Mapped[str] = mapped_column(String, nullable=False, default="medium")
    estimate_minutes: Mapped[int | None] = mapped_column(Integer)
    # Identifiers, not content: not versioned. Unique per project (see migration 0003).
    external_id: Mapped[str | None] = mapped_column(String)
    # References: requirement keys, requirement External IDs or ticket ids (not unique).
    refs: Mapped[list[str]] = mapped_column(ARRAY(String), nullable=False, default=list)
    automation_id: Mapped[str | None] = mapped_column(String)
    # Also not versioned: whether the case is automated, and the user story it covers (ticket id or link).
    is_automated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    user_story: Mapped[str | None] = mapped_column(String)
    # Not versioned: which field set's fields the form shows.
    field_set_id: Mapped[uuid.UUID | None] = _fk("field_sets.id")
    # Copy of the current version's custom values, for filtering the case list.
    custom_values: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by: Mapped[uuid.UUID | None] = _fk("users.id")
    created_at: Mapped[datetime] = created_at_col()
    updated_by: Mapped[uuid.UUID | None] = _fk("users.id")
    updated_at: Mapped[datetime] = _updated_at()
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_batch: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class TestCaseVersion(Base):
    """Immutable snapshot of a case. One row per save."""

    __tablename__ = "test_case_versions"
    __test__ = False

    id: Mapped[uuid.UUID] = uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id", nullable=False)
    case_id: Mapped[uuid.UUID] = _fk("test_cases.id", nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String, nullable=False)
    preconditions: Mapped[str] = mapped_column(String, nullable=False, default="")
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    type_id: Mapped[uuid.UUID | None] = _fk("test_case_types.id")
    priority: Mapped[str] = mapped_column(String, nullable=False)
    estimate_minutes: Mapped[int | None] = mapped_column(Integer)
    custom_values: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_by: Mapped[uuid.UUID | None] = _fk("users.id")
    created_at: Mapped[datetime] = created_at_col()
