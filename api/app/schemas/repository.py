import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, BeforeValidator, Field, StringConstraints

from app.schemas.common import Name, ORMModel


def _strip_nonempty(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("must not be blank")
    return value


Title = Annotated[str, StringConstraints(max_length=500), AfterValidator(_strip_nonempty)]
RichText = Annotated[str, StringConstraints(max_length=100_000)]
Priority = Literal["critical", "high", "medium", "low"]
Estimate = Annotated[int, Field(ge=0, le=100_000)]


def _blank_to_none(v: object) -> object:
    return (v.strip() or None) if isinstance(v, str) else v


# External ID / Automation ID: trimmed, blank means "none".
Reference = Annotated[str, StringConstraints(max_length=500)]


class LinkedRequirement(BaseModel):
    id: uuid.UUID
    key: str
    name: str


ExternalId = Annotated[Annotated[str, StringConstraints(max_length=200)] | None, BeforeValidator(_blank_to_none)]
# User story: a ticket id (JIRA-123) or a link. Blank means "none".
UserStory = Annotated[Annotated[str, StringConstraints(max_length=1000)] | None, BeforeValidator(_blank_to_none)]


# ------------------------------------------------------------------ suites and sections
class SuiteCreate(BaseModel):
    name: Name
    description: str = Field(default="", max_length=5000)


class SuiteUpdate(BaseModel):
    name: Name | None = None
    description: str | None = Field(default=None, max_length=5000)


class SectionCreate(BaseModel):
    name: Name
    description: str = Field(default="", max_length=5000)


class SectionUpdate(BaseModel):
    name: Name | None = None
    description: str | None = Field(default=None, max_length=5000)
    suite_id: uuid.UUID | None = None  # move the section to another suite (appended at the end)


class ReorderIn(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=5000)


class SectionOut(ORMModel):
    id: uuid.UUID
    suite_id: uuid.UUID
    name: str
    description: str
    position: int
    case_count: int = 0


class SuiteOut(ORMModel):
    id: uuid.UUID
    name: str
    description: str
    position: int
    case_count: int = 0
    sections: list[SectionOut] = []


class CaseTypeOut(ORMModel):
    id: uuid.UUID
    name: str
    position: int


# ------------------------------------------------------------------ cases
class Step(BaseModel):
    instruction: RichText = ""
    expected: RichText = ""


class CaseFields(BaseModel):
    title: Title
    type_id: uuid.UUID | None = None
    priority: Priority = "medium"
    estimate_minutes: Estimate | None = None
    preconditions: RichText = ""
    steps: list[Step] = Field(default_factory=list, max_length=200)
    external_id: ExternalId = None
    automation_id: ExternalId = None
    is_automated: bool = False
    user_story: UserStory = None
    field_set_id: uuid.UUID | None = None
    custom_values: dict[str, Any] = Field(default_factory=dict)  # field id -> value
    # Requirement keys (MM-Q4), requirement External IDs or ticket ids. Commas split entries.
    references: list[Reference] = Field(default_factory=list, max_length=50)


class CaseCreate(CaseFields):
    section_id: uuid.UUID


class CaseUpdate(BaseModel):
    # The version the editor started from. A newer version on the server means someone
    # else saved in between: 409 instead of silently overwriting their change.
    version_no: int
    title: Title | None = None
    type_id: uuid.UUID | None = None
    priority: Priority | None = None
    estimate_minutes: Estimate | None = None
    preconditions: RichText | None = None
    steps: list[Step] | None = Field(default=None, max_length=200)
    section_id: uuid.UUID | None = None
    external_id: ExternalId = None
    automation_id: ExternalId = None
    is_automated: bool | None = None
    user_story: UserStory = None  # send null or "" to clear
    field_set_id: uuid.UUID | None = None  # send null to clear
    custom_values: dict[str, Any] | None = None  # the full set of values; omit to keep them
    references: list[Reference] | None = Field(default=None, max_length=50)  # omit to keep


class CaseOut(BaseModel):
    id: uuid.UUID
    key: str
    number: int
    title: str
    suite_id: uuid.UUID
    section_id: uuid.UUID
    type_id: uuid.UUID | None
    type_name: str | None
    priority: Priority
    estimate_minutes: int | None
    is_automated: bool = False
    user_story: str | None = None
    position: int
    version_no: int
    updated_at: datetime
    trend: list[uuid.UUID] = []  # status ids of the latest results across runs, oldest first (up to 5)


class CaseDetail(CaseOut):
    external_id: str | None
    automation_id: str | None
    field_set_id: uuid.UUID | None
    custom_values: dict[str, Any]
    references: list[str] = []
    requirements: list[LinkedRequirement] = []  # only for people who can see requirements
    preconditions: str
    steps: list[Step]
    created_at: datetime
    created_by_name: str | None
    updated_by_name: str | None


class CasePage(BaseModel):
    items: list[CaseOut]
    total: int


class VersionSummary(BaseModel):
    version_no: int
    title: str
    created_at: datetime
    created_by_name: str | None


class VersionDetail(VersionSummary):
    id: uuid.UUID
    preconditions: str
    steps: list[Step]
    type_id: uuid.UUID | None
    type_name: str | None
    priority: Priority
    estimate_minutes: int | None
    custom_values: dict[str, Any] = {}


class CaseBulk(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=1000)
    action: Literal["move", "update", "delete"]
    section_id: uuid.UUID | None = None  # move
    priority: Priority | None = None  # update
    type_id: uuid.UUID | None = None  # update
    is_automated: bool | None = None  # update


class BulkResult(BaseModel):
    count: int


# ------------------------------------------------------------------ CSV import
ImportField = Literal["suite", "section", "title", "preconditions", "steps", "expected", "priority", "type", "estimate"]


class ImportField(BaseModel):
    key: str  # "cf:<field id>"
    name: str
    type: str
    required: bool


class ImportPreview(BaseModel):
    headers: list[str]
    rows: list[list[str]]
    row_count: int
    delimiter: str
    mapping: dict[str, int]  # guessed: field -> column index
    custom_fields: list[ImportField] = []  # custom fields that can be mapped
    background: bool = False  # the file is large: the import will run as a background job


class ImportMappingIn(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    mapping: dict[str, Annotated[str, StringConstraints(max_length=500)]] = Field(max_length=200)  # field -> header


class ImportMappingOut(BaseModel):
    id: uuid.UUID
    name: str
    mapping: dict[str, str]
    created_at: datetime


class ImportQueued(BaseModel):
    job_id: uuid.UUID


class ImportError_(BaseModel):
    row: int
    message: str


class ImportResult(BaseModel):
    cases: int
    suites: int
    sections: int
