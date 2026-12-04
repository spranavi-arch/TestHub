"""Test plans, issues and requirements (Phase 2B)."""

import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, Field, StringConstraints, model_validator

from app.schemas.common import _strip_nonempty
from app.schemas.repository import ExternalId, Priority
from app.schemas.runs import Minutes, RunOut, StatusCount

Name200 = Annotated[str, StringConstraints(max_length=200), AfterValidator(_strip_nonempty)]
Title = Annotated[str, StringConstraints(max_length=500), AfterValidator(_strip_nonempty)]
LongText = Annotated[str, StringConstraints(max_length=100_000)]
Description = Annotated[str, StringConstraints(max_length=5000)]


# ------------------------------------------------------------------ test plans
MAX_PLAN_RUNS = 50


class PlanCreate(BaseModel):
    name: Name200
    description: Description = ""


class PlanUpdate(BaseModel):
    name: Name200 | None = None
    description: Description | None = None


class PlanRuns(BaseModel):
    add: list[uuid.UUID] = Field(default_factory=list, max_length=MAX_PLAN_RUNS)
    remove: list[uuid.UUID] = Field(default_factory=list, max_length=500)


class PlanOut(BaseModel):
    id: uuid.UUID
    key: str
    number: int
    project_id: uuid.UUID
    name: str
    description: str
    created_by_name: str | None
    created_at: datetime
    run_count: int
    total: int  # cases across all the plan's runs
    completed: int
    percent_complete: int
    passed: int
    percent_passed: int
    overdue_runs: int  # deadline passed and not 100% complete
    counts: list[StatusCount]


class PlanDetail(PlanOut):
    runs: list[RunOut]


class PlanDuplicated(PlanDetail):
    skipped_runs: list[str] = []  # names of runs that no longer match any test case


# ------------------------------------------------------------------ issues
IssueStatus = Literal["new", "in_progress", "resolved", "blocked", "closed"]
ISSUE_STATUSES: tuple[str, ...] = ("new", "in_progress", "resolved", "blocked", "closed")


class IssueCreate(BaseModel):
    title: Title
    description: LongText = ""
    priority: Priority = "medium"
    assignee_id: uuid.UUID | None = None
    due_date: date | None = None
    estimate_minutes: Minutes | None = None
    time_spent_minutes: Minutes | None = None


class IssueUpdate(BaseModel):
    title: Title | None = None
    description: LongText | None = None
    priority: Priority | None = None
    assignee_id: uuid.UUID | None = None
    due_date: date | None = None
    estimate_minutes: Minutes | None = None
    time_spent_minutes: Minutes | None = None


class IssueBulk(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=500)
    action: Literal["delete"]


class IssueTransition(BaseModel):
    status: IssueStatus
    comment: LongText = ""


class IssueOut(BaseModel):
    id: uuid.UUID
    key: str
    number: int
    project_id: uuid.UUID
    title: str
    status: IssueStatus
    priority: Priority
    assignee_id: uuid.UUID | None
    assignee_name: str | None
    reporter_id: uuid.UUID | None
    reporter_name: str | None
    due_date: date | None
    estimate_minutes: int | None = None
    time_spent_minutes: int | None = None
    created_at: datetime
    updated_at: datetime
    result_count: int


class LinkedResult(BaseModel):
    result_id: uuid.UUID
    run_id: uuid.UUID
    run_key: str
    run_name: str
    run_case_id: uuid.UUID
    case_key: str
    case_title: str
    status_id: uuid.UUID
    created_by_name: str | None
    created_at: datetime


class IssueEventOut(BaseModel):
    id: uuid.UUID
    kind: str  # created | updated | status | linked | unlinked
    data: dict[str, Any]
    actor_name: str | None
    created_at: datetime


class IssueDetail(IssueOut):
    description: str
    results: list[LinkedResult]
    events: list[IssueEventOut]


class IssuePage(BaseModel):
    items: list[IssueOut]
    total: int


class ResultIssueIn(BaseModel):
    """Link an existing issue, or create a new one linked to the result."""

    issue_id: uuid.UUID | None = None
    issue: IssueCreate | None = None

    @model_validator(mode="after")
    def _one(self) -> "ResultIssueIn":
        if (self.issue_id is None) == (self.issue is None):
            raise ValueError("Send either issue_id or issue")
        return self


# ------------------------------------------------------------------ requirements
Tag = Annotated[str, StringConstraints(max_length=50), AfterValidator(_strip_nonempty)]
RequirementStatus = Literal["not_tested", "in_progress", "passed", "failed", "blocked"]


class RequirementCreate(BaseModel):
    name: Name200
    description: LongText = ""
    external_id: ExternalId = None
    tags: list[Tag] = Field(default_factory=list, max_length=20)


class RequirementUpdate(BaseModel):
    name: Name200 | None = None
    description: LongText | None = None
    external_id: ExternalId = None
    tags: list[Tag] | None = Field(default=None, max_length=20)


class RequirementCases(BaseModel):
    case_ids: list[uuid.UUID] = Field(max_length=2000)


class RequirementOut(BaseModel):
    id: uuid.UUID
    key: str
    number: int
    project_id: uuid.UUID
    name: str
    external_id: str | None
    tags: list[str]
    status: RequirementStatus
    case_count: int
    created_at: datetime
    updated_at: datetime


class RequirementCase(BaseModel):
    id: uuid.UUID
    key: str
    title: str
    priority: Priority
    via: Literal["link", "reference"]  # linked here, or named in the case's References
    status_id: uuid.UUID | None  # latest result across live runs
    trend: list[uuid.UUID]


class RequirementDetail(RequirementOut):
    description: str
    created_by_name: str | None
    cases: list[RequirementCase]


class RequirementRef(BaseModel):
    id: uuid.UUID
    key: str
    name: str
    status: RequirementStatus
