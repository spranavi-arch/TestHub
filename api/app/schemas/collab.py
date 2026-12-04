"""Comments, notifications, recycle bin and audit log (Phase 2C)."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

OwnerType = Literal["case", "run", "issue", "requirement"]

MAX_COMMENT = 20_000


# ------------------------------------------------------------------ comments
class CommentIn(BaseModel):
    owner_type: OwnerType
    owner_id: uuid.UUID
    parent_id: uuid.UUID | None = None
    body: str = Field(max_length=MAX_COMMENT)


class CommentEdit(BaseModel):
    body: str = Field(max_length=MAX_COMMENT)


class CommentOut(BaseModel):
    id: uuid.UUID
    owner_type: str
    owner_id: uuid.UUID
    parent_id: uuid.UUID | None
    body: str
    author_id: uuid.UUID | None
    author_name: str | None
    created_at: datetime
    edited_at: datetime | None
    deleted: bool
    can_edit: bool
    can_delete: bool


# ------------------------------------------------------------------ notifications
class NotificationOut(BaseModel):
    id: uuid.UUID
    kind: str
    project_id: uuid.UUID | None
    actor_name: str | None
    title: str
    text: str
    path: str
    created_at: datetime
    read: bool


class NotificationList(BaseModel):
    items: list[NotificationOut]
    unread: int


class NotificationSummary(BaseModel):
    """What the bell polls: tiny, and it changes whenever the list would."""

    unread: int
    latest_at: datetime | None


class MarkRead(BaseModel):
    ids: list[uuid.UUID] = Field(default_factory=list, max_length=500)
    all: bool = False


class EmailPreference(BaseModel):
    kind: str
    label: str
    email: bool


class EmailPreferencesIn(BaseModel):
    email: dict[str, bool]


# ------------------------------------------------------------------ recycle bin
BinKind = Literal["suite", "section", "case", "run", "plan", "issue", "requirement"]


class BinItem(BaseModel):
    kind: BinKind
    id: uuid.UUID
    project_id: uuid.UUID
    project_name: str
    name: str  # "MM-12 Create a task", "Sprint 4", …
    detail: str  # "with 3 sections and 41 test cases", …
    deleted_at: datetime
    deleted_by_name: str | None


class BinRef(BaseModel):
    kind: BinKind
    id: uuid.UUID


# ------------------------------------------------------------------ audit log
class AuditOut(BaseModel):
    id: uuid.UUID
    at: datetime
    action: str
    entity_type: str
    entity_id: uuid.UUID | None
    project_id: uuid.UUID | None
    project_name: str | None
    actor_id: uuid.UUID | None
    actor_name: str | None
    diff: dict[str, Any]


class AuditPage(BaseModel):
    items: list[AuditOut]
    next_before: datetime | None
