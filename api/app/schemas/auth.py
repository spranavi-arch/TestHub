import uuid
from typing import Literal

from pydantic import BaseModel, EmailStr, Field

from app.schemas.common import Name, ORMModel, Password


class SignupIn(BaseModel):
    org_name: Name
    name: Name
    email: EmailStr
    password: Password


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=200)


class UserOut(ORMModel):
    id: uuid.UUID
    email: str
    name: str
    initials: str
    is_admin: bool
    is_active: bool
    locale: str
    timezone: str
    theme: str
    is_builtin: bool = False
    must_change_password: bool = False


class OrgOut(ORMModel):
    id: uuid.UUID
    name: str
    slug: str
    plan: str


class MyProject(BaseModel):
    id: uuid.UUID
    number: int
    key: str
    name: str
    permissions: list[str]


class MeOut(BaseModel):
    app_name: str
    user: UserOut
    org: OrgOut
    projects: list[MyProject]


class ProfileUpdate(BaseModel):
    name: Name | None = None
    initials: str | None = Field(default=None, min_length=1, max_length=3)
    locale: str | None = Field(default=None, max_length=10)
    timezone: str | None = Field(default=None, max_length=64)
    theme: Literal["system", "light", "dark"] | None = None


class PasswordChange(BaseModel):
    current_password: str = Field(max_length=200)
    new_password: Password


class ForgotPasswordIn(BaseModel):
    email: EmailStr


class ResetPasswordIn(BaseModel):
    password: Password


class ResetLinkOut(BaseModel):
    status: Literal["valid", "used", "expired", "invalid"]
    email: str | None = None
