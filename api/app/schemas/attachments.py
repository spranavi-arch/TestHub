import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class AttachmentCreate(BaseModel):
    # More owner types (issue) arrive with their modules.
    owner_type: Literal["project", "case_image", "case", "result", "issue"]
    owner_id: uuid.UUID
    filename: str = Field(min_length=1, max_length=255)
    size: int = Field(gt=0)
    mime: str = Field(default="application/octet-stream", max_length=200)


class AttachmentOut(BaseModel):
    id: uuid.UUID
    owner_type: str
    owner_id: uuid.UUID
    filename: str
    size: int
    mime: str
    created_at: datetime


class AttachmentUpload(AttachmentOut):
    upload_url: str
    upload_headers: dict[str, str]


class AttachmentDownload(AttachmentOut):
    download_url: str
