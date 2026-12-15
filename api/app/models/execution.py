import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, created_at_col, uuid_pk


def _fk(target: str, **kw) -> Mapped:
    return mapped_column(UUID(as_uuid=True), ForeignKey(target), **kw)


class ResultStatus(Base):
    __tablename__ = "result_statuses"

    id: Mapped[uuid.UUID] = uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id", nullable=False)
    slot: Mapped[int] = mapped_column(Integer, nullable=False)
    system_key: Mapped[str] = mapped_column(String, nullable=False)
    name: Mapped[str] = mapped_column(String, nullable=False)
    color: Mapped[str] = mapped_column(String, nullable=False)
    is_final: Mapped[bool] = mapped_column(Boolean, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)


class TestRun(Base):
    __tablename__ = "test_runs"
    __test__ = False

    id: Mapped[uuid.UUID] = uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id", nullable=False)
    project_id: Mapped[uuid.UUID] = _fk("projects.id", nullable=False)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str] = mapped_column(String, nullable=False, default="")
    deadline: Mapped[date | None] = mapped_column(Date)
    plan_id: Mapped[uuid.UUID | None] = _fk("test_plans.id")
    selection_mode: Mapped[str] = mapped_column(String, nullable=False, default="all")
    selection_filter: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    is_locked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    locked_by: Mapped[uuid.UUID | None] = _fk("users.id")
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = _fk("users.id")
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RunCase(Base):
    """A case inside a run, pinned to the case version being executed."""

    __tablename__ = "run_cases"

    id: Mapped[uuid.UUID] = uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id", nullable=False)
    run_id: Mapped[uuid.UUID] = _fk("test_runs.id", nullable=False)
    case_id: Mapped[uuid.UUID] = _fk("test_cases.id", nullable=False)
    case_version_id: Mapped[uuid.UUID] = _fk("test_case_versions.id", nullable=False)
    assignee_id: Mapped[uuid.UUID | None] = _fk("users.id")
    status_id: Mapped[uuid.UUID] = _fk("result_statuses.id", nullable=False)
    last_result_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    added_at: Mapped[datetime] = created_at_col()


class Result(Base):
    __tablename__ = "results"

    id: Mapped[uuid.UUID] = uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations.id", nullable=False)
    run_case_id: Mapped[uuid.UUID] = _fk("run_cases.id", nullable=False)
    # Copied from the run case's run, so counts per project and date need no join (0016).
    run_id: Mapped[uuid.UUID] = _fk("test_runs.id", nullable=False)
    project_id: Mapped[uuid.UUID] = _fk("projects.id", nullable=False)
    status_id: Mapped[uuid.UUID] = _fk("result_statuses.id", nullable=False)
    comment: Mapped[str] = mapped_column(String, nullable=False, default="")
    time_spent_min: Mapped[int | None] = mapped_column(Integer)
    custom_values: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_by: Mapped[uuid.UUID | None] = _fk("users.id")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp(), nullable=False
    )
