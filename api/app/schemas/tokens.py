"""Personal API tokens (Phase 3A)."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

TokenScope = Literal["read", "write"]


class TokenIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    scope: TokenScope = "read"
    expires_in_days: Literal[30, 90, 365] = 90


class TokenOut(BaseModel):
    id: uuid.UUID
    name: str
    prefix: str
    scope: TokenScope
    created_at: datetime
    expires_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None
    status: Literal["active", "expired", "revoked"]


class TokenCreated(TokenOut):
    token: str  # shown once; only its hash is stored


class TokenPolicy(BaseModel):
    """The organisation's rules (Admin › Settings)."""

    api_tokens_enabled: bool
    mcp_enabled: bool
    tokens_read_only: bool
    max_token_days: Literal[30, 90, 365]
    extension_enabled: bool = True  # the browser extension (5C)


class AdminTokenOut(TokenOut):
    user_id: uuid.UUID
    user_name: str
    user_email: str
