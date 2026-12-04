import uuid
from pathlib import PurePosixPath

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.permissions import check_project_permission
from app.core.storage import download_url, upload_url
from app.core.tenancy import get_current_user, get_db
from app.core.runs import ensure_unlocked
from app.models import Attachment, Issue, Result, RunCase, TestCase, TestRun, User
from app.schemas.attachments import AttachmentCreate, AttachmentDownload, AttachmentOut, AttachmentUpload

router = APIRouter(prefix="/attachments", tags=["attachments"])

# owner_type -> (permission to attach or delete, permission to read).
# "project" and "case_image" are owned by the project itself; "case_image" holds images pasted into
# test cases, including cases not saved yet. "case" is a file attached to a saved test case.
OWNER_PERMISSIONS = {
    "project": ("project.edit", "project.view"),
    "case_image": ("test_case.edit", "test_case.view"),
    "case": ("test_case.edit", "test_case.view"),
    # Files on a result. Anyone who can see runs can read them; only the result's author adds or
    # removes them (rule 3), and not while the run is locked (rule 8).
    "result": ("test_run.view", "test_run.view"),
    # Files on an issue (4E): screenshots and logs.
    "issue": ("issue.edit", "issue.view"),
}
MAX_FILES_PER_OWNER = {"case": 20, "result": 10, "issue": 5}


async def _owner_project(db: AsyncSession, owner_type: str, owner_id: uuid.UUID) -> uuid.UUID:
    """The project an attachment's owner belongs to. 404 if the owner isn't visible."""
    if owner_type == "case":
        project_id = await db.scalar(
            select(TestCase.project_id).where(TestCase.id == owner_id, TestCase.deleted_at.is_(None))
        )
        if project_id is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Test case not found")
        return project_id
    if owner_type == "issue":
        project_id = await db.scalar(select(Issue.project_id).where(Issue.id == owner_id, Issue.deleted_at.is_(None)))
        if project_id is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Issue not found")
        return project_id
    return owner_id


async def _check_result(db: AsyncSession, user: User, result_id: uuid.UUID, write: bool) -> None:
    row = (
        await db.execute(
            select(Result, RunCase, TestRun)
            .join(RunCase, RunCase.id == Result.run_case_id)
            .join(TestRun, TestRun.id == RunCase.run_id)
            .where(Result.id == result_id, TestRun.deleted_at.is_(None))
        )
    ).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Result not found")
    result, _, run = row
    try:
        await check_project_permission(db, user, run.project_id, "test_run.view")
    except HTTPException as exc:
        if exc.status_code == status.HTTP_404_NOT_FOUND:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Result not found") from None
        raise
    if write:
        if result.created_by != user.id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the person who added a result can change its files")
        ensure_unlocked(run)


async def _check(db: AsyncSession, user: User, owner_type: str, owner_id: uuid.UUID, write: bool) -> None:
    if owner_type == "result":
        await _check_result(db, user, owner_id, write)
        return
    write_perm, read_perm = OWNER_PERMISSIONS[owner_type]
    project_id = await _owner_project(db, owner_type, owner_id)
    await check_project_permission(db, user, project_id, write_perm if write else read_perm)


async def _load(db: AsyncSession, attachment_id: uuid.UUID) -> Attachment:
    att = await db.scalar(select(Attachment).where(Attachment.id == attachment_id, Attachment.deleted_at.is_(None)))
    if att is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Attachment not found")
    return att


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
    await _check(db, user, body.owner_type, body.owner_id, write=True)
    limit = MAX_FILES_PER_OWNER.get(body.owner_type)
    if limit:
        count = await db.scalar(
            select(func.count()).where(
                Attachment.owner_type == body.owner_type, Attachment.owner_id == body.owner_id,
                Attachment.deleted_at.is_(None),
            )
        )
        if count >= limit:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"At most {limit} files can be attached here")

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


@router.get("", response_model=list[AttachmentOut])
async def list_attachments(
    owner_type: str = Query(pattern="^(case|result|issue)$"),
    owner_id: uuid.UUID = Query(),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[AttachmentOut]:
    await _check(db, user, owner_type, owner_id, write=False)
    rows = await db.scalars(
        select(Attachment)
        .where(Attachment.owner_type == owner_type, Attachment.owner_id == owner_id, Attachment.deleted_at.is_(None))
        .order_by(Attachment.created_at)
    )
    return [AttachmentOut(**_base(a)) for a in rows.all()]


@router.delete("/{attachment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_attachment(
    attachment_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> Response:
    att = await _load(db, attachment_id)
    await _check(db, user, att.owner_type, att.owner_id, write=True)
    att.deleted_at = func.now()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{attachment_id}", response_model=AttachmentDownload)
async def get_attachment(
    attachment_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> AttachmentDownload:
    att = await _load(db, attachment_id)
    await _check(db, user, att.owner_type, att.owner_id, write=False)
    return AttachmentDownload(**_base(att), download_url=download_url(att.blob_path, att.filename, att.mime))


@router.get("/{attachment_id}/raw", response_class=RedirectResponse, status_code=status.HTTP_307_TEMPORARY_REDIRECT)
async def raw_attachment(
    attachment_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> RedirectResponse:
    """A stable URL for <img src> in rich text: checks access, then redirects to a short-lived link."""
    att = await _load(db, attachment_id)
    await _check(db, user, att.owner_type, att.owner_id, write=False)
    response = RedirectResponse(download_url(att.blob_path, att.filename, att.mime), status_code=307)
    response.headers["Cache-Control"] = "private, max-age=300"
    return response
