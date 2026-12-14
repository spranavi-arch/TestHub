import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field

from app.schemas.common import Name, ORMModel, Password


# ------------------------------------------------------------------ invites
class InviteProjectRole(BaseModel):
    project_id: uuid.UUID
    role_id: uuid.UUID


class InviteCreate(BaseModel):
    email: EmailStr
    is_admin: bool = False
    project_roles: list[InviteProjectRole] = Field(default_factory=list, max_length=500)


class InviteUpdate(BaseModel):
    is_admin: bool | None = None
    project_roles: list[InviteProjectRole] | None = Field(default=None, max_length=500)


class InviteOut(ORMModel):
    id: uuid.UUID
    email: str
    is_admin: bool
    project_roles: list[InviteProjectRole]
    created_at: datetime
    expires_at: datetime
    email_sent: bool = True
    # Only returned in local development, to make testing without email easy.
    invite_url: str | None = None


class InvitePublic(BaseModel):
    email: str
    org_name: str
    invited_by: str | None
    status: Literal["pending", "accepted", "expired"]


class InviteAccept(BaseModel):
    name: Name
    password: Password


# ------------------------------------------------------------------ users
class DirectoryUser(ORMModel):
    id: uuid.UUID
    name: str
    email: str
    initials: str
    is_active: bool


class AdminUserOut(ORMModel):
    id: uuid.UUID
    name: str
    email: str
    initials: str
    is_admin: bool
    is_active: bool
    is_builtin: bool = False
    must_change_password: bool = False
    locked_until: datetime | None = None
    created_at: datetime


class AdminUserUpdate(BaseModel):
    is_admin: bool | None = None
    is_active: bool | None = None


# ------------------------------------------------------------------ roles
class RoleIn(BaseModel):
    name: Name
    permissions: list[str] = Field(default_factory=list, max_length=100)


class RoleUpdate(BaseModel):
    name: Name | None = None
    permissions: list[str] | None = Field(default=None, max_length=100)


class RoleOut(ORMModel):
    id: uuid.UUID
    name: str
    permissions: list[str]
    is_system: bool
    member_count: int = 0


class PermissionCatalog(BaseModel):
    areas: list[str]
    actions: list[str]
    permissions: list[str]
    implies: dict[str, str] = {}  # ticking the key also gives the value
