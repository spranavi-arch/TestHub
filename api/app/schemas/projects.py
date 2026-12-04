import uuid
from datetime import datetime
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, Field

from app.schemas.common import Name, ORMModel


def _project_key(value: str) -> str:
    value = value.strip().upper()
    if not (2 <= len(value) <= 10) or not value.isalnum() or not value[0].isalpha():
        raise ValueError("2-10 letters or digits, starting with a letter")
    return value


ProjectKey = Annotated[str, AfterValidator(_project_key)]


class ProjectCreate(BaseModel):
    name: Name
    key: ProjectKey
    description: str = Field(default="", max_length=5000)


class ProjectUpdate(BaseModel):
    name: Name | None = None
    key: ProjectKey | None = None
    description: str | None = Field(default=None, max_length=5000)


class ProjectOut(ORMModel):
    id: uuid.UUID
    number: int
    key: str
    name: str
    description: str
    created_at: datetime
    member_count: int = 0
    my_permissions: list[str] = []


class MemberIn(BaseModel):
    user_id: uuid.UUID
    role_id: uuid.UUID


class MembersPut(BaseModel):
    members: list[MemberIn] = Field(max_length=1000)


class ProjectPerson(BaseModel):
    """Someone who can appear in a project's lists: a member, or an administrator (who can see every project)."""

    user_id: uuid.UUID
    name: str
    initials: str
    is_active: bool


class MemberOut(BaseModel):
    user_id: uuid.UUID
    name: str
    email: str
    initials: str
    is_active: bool
    role_id: uuid.UUID
    role_name: str


class ActivityOut(BaseModel):
    id: uuid.UUID
    at: datetime
    action: str
    entity_type: str
    entity_id: uuid.UUID | None
    actor_id: uuid.UUID | None
    actor_name: str | None
    diff: dict[str, Any]
