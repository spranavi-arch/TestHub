import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.schemas.common import ORMModel


class ConsentRequestOut(BaseModel):
    """What the consent page shows (5B)."""

    status: Literal["valid", "expired", "used", "invalid"]
    kind: Literal["mcp", "extension"] = "mcp"  # the browser extension (5C) always records results
    app_name: str | None = None
    app_host: str | None = None
    user_name: str | None = None
    user_email: str | None = None
    org_name: str | None = None
    write_allowed: bool = False  # false when the organisation allows read-only tokens only
    refused: str | None = None  # why connecting isn't possible now (tokens or Claude turned off)


class ConsentIn(BaseModel):
    decision: Literal["allow", "deny"]
    scope: Literal["read", "write"] = "read"


class ConsentOut(BaseModel):
    redirect_url: str


class ConnectionOut(ORMModel):
    id: uuid.UUID
    app_name: str
    app_host: str
    scope: str
    created_at: datetime
    last_used_at: datetime | None


class AdminConnectionOut(ConnectionOut):
    user_id: uuid.UUID
    user_name: str
    user_email: str
