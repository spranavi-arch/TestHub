import uuid
from pathlib import PurePosixPath

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.permissions import check_project_permission
from app.core.storage import download_url, upload_url
from app.core.tenancy import get_current_user, get_db
from app.models import Attachment, User
from app.schemas.attachments import AttachmentCreate, AttachmentDownload, AttachmentOut, AttachmentUpload

router = APIRouter(prefix="/attachments", tags=["attachments"])

# owner_type -> (permission to attach, permission to read). More types arrive with later modules.
OWNER_PERMISSIONS = {"project": ("project.edit", "project.view")}


def _safe_filename(name: str) -> str:
    cleaned = PurePosixPath(name.replace("\\", "/")).name.strip()
    return cleaned[:255] or "file"


def _base(att: Attachment) -> dict:
    return AttachmentOut(
        id=att.id, owner_type=att.owner_type, owner_id=att.owner_id, filename=att.filename,
        size=att.size, mime=att.mime, created_at=att.created_at,
    ).model_dump()


@router.post("", response_model=AttachmentUpload, status_code=status.HTTP_201_CREATED)
async def create_attachment(
    body: AttachmentCreate, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> AttachmentUpload:
    if body.size > settings.max_attachment_bytes:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "File is too large")
    write_perm, _ = OWNER_PERMISSIONS[body.owner_type]
    await check_project_permission(db, user, body.owner_id, write_perm)

    attachment_id = uuid.uuid4()
    filename = _safe_filename(body.filename)
    blob_path = f"{user.org_id}/{body.owner_type}/{body.owner_id}/{attachment_id}/{filename}"
    att = Attachment(
        id=attachment_id, org_id=user.org_id, owner_type=body.owner_type, owner_id=body.owner_id,
        blob_path=blob_path, filename=filename, size=body.size, mime=body.mime, created_by=user.id,
    )
    db.add(att)
    await db.flush()
    return AttachmentUpload(
        **_base(att),
        upload_url=upload_url(blob_path),
        upload_headers={"x-ms-blob-type": "BlockBlob", "Content-Type": body.mime},
    )


@router.get("/{attachment_id}", response_model=AttachmentDownload)
async def get_attachment(
    attachment_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> AttachmentDownload:
    att = await db.scalar(select(Attachment).where(Attachment.id == attachment_id, Attachment.deleted_at.is_(None)))
    if att is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Attachment not found")
    _, read_perm = OWNER_PERMISSIONS[att.owner_type]
    await check_project_permission(db, user, att.owner_id, read_perm)
    return AttachmentDownload(**_base(att), download_url=download_url(att.blob_path, att.filename, att.mime))
