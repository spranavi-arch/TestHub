import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.common import Name, ORMModel

FieldType = Literal["checkbox", "date", "dropdown", "integer", "multiselect", "steps", "text", "textarea", "url", "user"]
Entity = Literal["case", "result"]


class CustomFieldIn(BaseModel):
    entity: Entity
    type: FieldType
    name: Name
    description: str = Field(default="", max_length=1000)
    options: dict[str, Any] = Field(default_factory=dict)
    required: bool = False
    project_ids: list[uuid.UUID] | None = None  # None = every project


class CustomFieldUpdate(BaseModel):
    # The type and entity can't change: stored values would stop making sense.
    name: Name | None = None
    description: str | None = Field(default=None, max_length=1000)
    options: dict[str, Any] | None = None
    required: bool | None = None
    project_ids: list[uuid.UUID] | None = None
    all_projects: bool | None = None  # true clears project_ids (JSON null can't be told apart from "unset")
    is_active: bool | None = None


class CustomFieldOut(ORMModel):
    id: uuid.UUID
    entity: Entity
    type: FieldType
    name: str
    description: str
    options: dict[str, Any]
    required: bool
    position: int
    project_ids: list[uuid.UUID] | None
    is_active: bool
    field_set_ids: list[uuid.UUID] = []


class FieldReorder(BaseModel):
    entity: Entity
    ids: list[uuid.UUID] = Field(min_length=1, max_length=500)


class FieldSetIn(BaseModel):
    name: Name
    field_ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)


class FieldSetUpdate(BaseModel):
    name: Name | None = None
    field_ids: list[uuid.UUID] | None = Field(default=None, max_length=200)


class FieldSetOut(BaseModel):
    id: uuid.UUID
    name: str
    field_ids: list[uuid.UUID]
    case_count: int = 0


class CaseTypeIn(BaseModel):
    name: Name


class CaseTypeUpdate(BaseModel):
    name: Name


class CaseTypeAdminOut(ORMModel):
    id: uuid.UUID
    name: str
    position: int
    case_count: int = 0


class CaseTypeReorder(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=200)


class JobOut(ORMModel):
    id: uuid.UUID
    kind: str
    status: Literal["queued", "running", "done", "failed"]
    progress: int
    result: dict[str, Any] | None
    error: str | None
    project_id: uuid.UUID | None
    created_by_name: str | None = None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
