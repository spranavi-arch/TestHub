import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, Field, StringConstraints, model_validator

from app.schemas.attachments import AttachmentOut
from app.schemas.common import ORMModel, _strip_nonempty
from app.schemas.repository import Priority, Step

RunName = Annotated[str, StringConstraints(max_length=200), AfterValidator(_strip_nonempty)]
HexColor = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")]
StatusName = Annotated[str, StringConstraints(max_length=40), AfterValidator(_strip_nonempty)]
Minutes = Annotated[int, Field(ge=0, le=100_000)]
Comment = Annotated[str, StringConstraints(max_length=100_000)]


# ------------------------------------------------------------------ statuses and settings
class StatusOut(ORMModel):
    id: uuid.UUID
    slot: int
    system_key: str
    name: str
    color: str
    is_final: bool
    position: int
    is_active: bool = True


class StatusCreate(BaseModel):
    """A custom status (4E). Final = counts as complete. It never counts as passed or failed."""

    name: StatusName
    color: HexColor
    is_final: bool = False


class StatusPatch(BaseModel):
    """Custom statuses only: whether it counts as complete, and whether it can be picked."""

    is_final: bool | None = None
    is_active: bool | None = None


class StatusEdit(BaseModel):
    id: uuid.UUID
    name: StatusName
    color: HexColor


class StatusesPut(BaseModel):
    """Every status, in the wanted display order."""

    statuses: list[StatusEdit] = Field(min_length=1, max_length=20)


TokenDays = Literal[30, 90, 365]


class OrgSettings(BaseModel):
    default_estimate_minutes: Minutes | None = None
    auto_issue_on_failed: bool = False  # create a linked issue for every Failed result
    # API tokens and Claude (5A)
    api_tokens_enabled: bool = True
    mcp_enabled: bool = True
    tokens_read_only: bool = False
    max_token_days: TokenDays = 365
    extension_enabled: bool = True  # the browser extension (5C)


class OrgSettingsUpdate(BaseModel):
    default_estimate_minutes: Minutes | None = None
    auto_issue_on_failed: bool | None = None
    api_tokens_enabled: bool | None = None
    mcp_enabled: bool | None = None
    tokens_read_only: bool | None = None
    max_token_days: TokenDays | None = None
    extension_enabled: bool | None = None


# ------------------------------------------------------------------ runs
class SelectionFilter(BaseModel):
    suite_ids: list[uuid.UUID] = Field(default_factory=list, max_length=500)
    section_ids: list[uuid.UUID] = Field(default_factory=list, max_length=2000)
    type_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)
    priorities: list[Priority] = Field(default_factory=list, max_length=4)


class Selection(BaseModel):
    mode: Literal["all", "filter", "manual"] = "all"
    filter: SelectionFilter = Field(default_factory=SelectionFilter)
    case_ids: list[uuid.UUID] = Field(default_factory=list, max_length=10_000)

    @model_validator(mode="after")
    def _check(self) -> "Selection":
        if self.mode == "manual" and not self.case_ids:
            raise ValueError("Choose at least one test case")
        return self


class RunCreate(BaseModel):
    name: RunName
    description: Annotated[str, StringConstraints(max_length=5000)] = ""
    deadline: date | None = None
    selection: Selection = Field(default_factory=Selection)
    assignee_id: uuid.UUID | None = None  # assign every case not listed in `assignments` to this person
    plan_id: uuid.UUID | None = None  # add the new run to this test plan
    # 4F: a person per case, chosen in the wizard's Assign step. Cases must be in the selection.
    assignments: list["CaseAssignment"] = Field(default_factory=list, max_length=10_000)


class RunUpdate(BaseModel):
    name: RunName | None = None
    description: Annotated[str, StringConstraints(max_length=5000)] | None = None
    deadline: date | None = None


class CaseAssignment(BaseModel):
    case_id: uuid.UUID
    assignee_id: uuid.UUID | None  # None = leave unassigned (even when assignee_id is set for the rest)


class SelectionPreview(BaseModel):
    count: int
    case_ids: list[uuid.UUID] = []  # in run order, for the wizard's Assign step


class StatusCount(BaseModel):
    status_id: uuid.UUID
    count: int


class RunOut(BaseModel):
    id: uuid.UUID
    key: str
    number: int
    project_id: uuid.UUID
    name: str
    description: str
    deadline: date | None
    selection_mode: str
    selection_filter: dict
    is_locked: bool
    locked_by_name: str | None
    locked_at: datetime | None
    created_by_name: str | None
    created_at: datetime
    total: int
    completed: int  # cases whose current status is final (rule 7)
    percent_complete: int
    counts: list[StatusCount]
    assignee_count: int
    plan_id: uuid.UUID | None = None
    plan_key: str | None = None
    plan_name: str | None = None


class RunCaseOut(BaseModel):
    id: uuid.UUID
    case_id: uuid.UUID
    key: str
    title: str  # from the version being executed
    suite_id: uuid.UUID
    section_id: uuid.UUID
    suite_name: str
    section_name: str
    priority: Priority
    type_name: str | None
    estimate_minutes: int | None
    assignee_id: uuid.UUID | None
    assignee_name: str | None
    status_id: uuid.UUID
    last_result_at: datetime | None
    version_no: int
    latest_version_no: int
    case_deleted: bool


class RunCasePage(BaseModel):
    items: list[RunCaseOut]
    total: int


class Assign(BaseModel):
    run_case_ids: list[uuid.UUID] = Field(min_length=1, max_length=10_000)
    assignee_id: uuid.UUID | None


class AssigneeOut(BaseModel):
    user_id: uuid.UUID
    name: str
    initials: str


# ------------------------------------------------------------------ results
class IssueRef(BaseModel):
    id: uuid.UUID
    key: str
    title: str
    status: str


class ResultIn(BaseModel):
    status_id: uuid.UUID
    comment: Comment = ""
    time_spent_min: Minutes | None = None
    custom_values: dict[str, Any] = Field(default_factory=dict)  # result field id -> value


class ResultEdit(BaseModel):
    status_id: uuid.UUID | None = None
    comment: Comment | None = None
    time_spent_min: Minutes | None = None
    custom_values: dict[str, Any] | None = None  # the full set; omit to keep


class BulkResultIn(ResultIn):
    run_case_ids: list[uuid.UUID] = Field(min_length=1, max_length=5000)


class ResultOut(BaseModel):
    id: uuid.UUID
    run_case_id: uuid.UUID
    status_id: uuid.UUID
    comment: str
    time_spent_min: int | None
    created_by: uuid.UUID | None
    created_by_name: str | None
    created_at: datetime
    updated_at: datetime
    can_edit: bool
    custom_values: dict[str, Any] = {}
    files: list[AttachmentOut] = []
    issues: list[IssueRef] = []  # linked issues (only for people who can see issues)


class RunCaseDetail(RunCaseOut):
    run_id: uuid.UUID
    run_key: str
    run_name: str
    run_locked: bool
    preconditions: str
    steps: list[Step]
    case_custom_values: dict[str, Any] = {}  # the case's values in the version this run uses
    results: list[ResultOut]


class BulkResultItem(BaseModel):
    run_case_id: uuid.UUID
    result_id: uuid.UUID


class BulkResultOut(BaseModel):
    count: int
    results: list[BulkResultItem] = []


RunCreate.model_rebuild()
