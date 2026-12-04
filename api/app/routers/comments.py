"""Comments with one level of replies and @mentions, on test cases, runs, issues and requirements.

To read or write comments you need View on the thing commented on. Only the author edits a
comment; the author or an administrator deletes it. @mentions notify project members only.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.activity import log_activity
from app.core.cases import case_key
from app.core.notify import notify
from app.core.permissions import Access, check_access, effective_permissions
from app.core.richtext import clean_html, html_to_text, mentioned_ids
from app.core.runs import run_key
from app.core.tenancy import get_current_user, get_db
from app.core.tracking import issue_key, requirement_key
from app.models import Comment, CommentMention, Issue, Requirement, TestCase, TestRun, User
from app.schemas.collab import CommentEdit, CommentIn, CommentOut, OwnerType

router = APIRouter(tags=["comments"])

VIEW = {"case": "test_case.view", "run": "test_run.view", "issue": "issue.view", "requirement": "requirement.view"}
MODELS = {"case": TestCase, "run": TestRun, "issue": Issue, "requirement": Requirement}
ENTITY = {"case": "test_case", "run": "test_run", "issue": "issue", "requirement": "requirement"}  # activity_log


@dataclass
class Owner:
    type: str
    id: uuid.UUID
    project_id: uuid.UUID
    label: str  # "MM-12 Create a task"
    path: str  # in-app link


async def load_owner(db: AsyncSession, user: User, owner_type: str, owner_id: uuid.UUID) -> tuple[Owner, Access]:
    model = MODELS[owner_type]
    row = await db.scalar(select(model).where(model.id == owner_id, model.deleted_at.is_(None)))
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    try:
        access = await check_access(db, user, row.project_id, VIEW[owner_type])
    except HTTPException as exc:
        if exc.status_code == status.HTTP_404_NOT_FOUND:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found") from None
        raise
    k, pid = access.project.key, row.project_id
    if owner_type == "case":
        label, path = f"{case_key(k, row.number)} {row.title}", f"/projects/{pid}/cases?case={row.id}"
    elif owner_type == "run":
        label, path = f"{run_key(k, row.number)} {row.name}", f"/projects/{pid}/runs/{row.id}?tab=comments"
    elif owner_type == "issue":
        label, path = f"{issue_key(k, row.number)} {row.title}", f"/projects/{pid}/issues?issue={row.id}"
    else:
        label, path = f"{requirement_key(k, row.number)} {row.name}", f"/projects/{pid}/requirements?requirement={row.id}"
    return Owner(owner_type, row.id, pid, label, path), access


async def _members(db: AsyncSession, project_id: uuid.UUID, ids: set[str]) -> set[uuid.UUID]:
    """The mentioned ids that belong to active people who can see the project."""
    out: set[uuid.UUID] = set()
    for raw in ids:
        try:
            uid = uuid.UUID(raw)
        except ValueError:
            continue
        person = await db.get(User, uid)
        if person and person.is_active and await effective_permissions(db, person, project_id) is not None:
            out.add(uid)
    return out


async def _save_mentions(db: AsyncSession, comment: Comment, user: User, owner: Owner) -> None:
    """Store the comment's mentions and notify people mentioned for the first time in it."""
    wanted = await _members(db, owner.project_id, mentioned_ids(comment.body))
    current = set((await db.scalars(select(CommentMention.user_id).where(CommentMention.comment_id == comment.id))).all())
    for uid in current - wanted:
        await db.delete(await db.get(CommentMention, (comment.id, uid)))
    new = wanted - current
    db.add_all(CommentMention(comment_id=comment.id, user_id=uid, org_id=user.org_id) for uid in new)
    if new:
        snippet = html_to_text(comment.body)
        await notify(
            db, actor=user, user_ids=new, kind="mention", project_id=owner.project_id,
            title=f"{user.name} mentioned you on {owner.label}",
            text=snippet[:300] + ("…" if len(snippet) > 300 else ""), path=owner.path,
        )


def _out(c: Comment, author: str | None, user: User, access: Access) -> CommentOut:
    deleted = c.deleted_at is not None
    return CommentOut(
        id=c.id, owner_type=c.owner_type, owner_id=c.owner_id, parent_id=c.parent_id,
        body="" if deleted else c.body, author_id=c.author_id, author_name=author,
        created_at=c.created_at, edited_at=c.edited_at, deleted=deleted,
        can_edit=not deleted and c.author_id == user.id,
        can_delete=not deleted and (c.author_id == user.id or user.is_admin),
    )


@router.get("/comments", response_model=list[CommentOut])
async def list_comments(
    owner_type: OwnerType,
    owner_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[CommentOut]:
    """Oldest first. A deleted comment is kept as a placeholder only while it has live replies."""
    _, access = await load_owner(db, user, owner_type, owner_id)
    rows = (
        await db.execute(
            select(Comment, User.name)
            .outerjoin(User, User.id == Comment.author_id)
            .where(Comment.owner_type == owner_type, Comment.owner_id == owner_id)
            .order_by(Comment.created_at, Comment.id)
        )
    ).all()
    live_parents = {c.parent_id for c, _ in rows if c.parent_id and c.deleted_at is None}
    return [
        _out(c, name, user, access)
        for c, name in rows
        if c.deleted_at is None or (c.parent_id is None and c.id in live_parents)
    ]


@router.post("/comments", response_model=CommentOut, status_code=status.HTTP_201_CREATED)
async def add_comment(body: CommentIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> CommentOut:
    owner, access = await load_owner(db, user, body.owner_type, body.owner_id)
    text = clean_html(body.body)
    if not text:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Write something first")
    if body.parent_id:
        parent = await db.get(Comment, body.parent_id)
        if parent is None or parent.owner_id != owner.id or parent.deleted_at is not None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "That comment can't be replied to")
        if parent.parent_id is not None:  # one level of replies: answer the thread's first comment
            body.parent_id = parent.parent_id
    comment = Comment(
        id=uuid.uuid4(), org_id=user.org_id, project_id=owner.project_id, owner_type=owner.type, owner_id=owner.id,
        parent_id=body.parent_id, body=text, author_id=user.id,
    )
    db.add(comment)
    await db.flush()
    await _save_mentions(db, comment, user, owner)
    await log_activity(
        db, org_id=user.org_id, actor_id=user.id, action="comment.created", entity_type=ENTITY[owner.type],
        entity_id=owner.id, project_id=owner.project_id, diff={"on": owner.label, "comment_id": str(comment.id)},
    )
    await db.refresh(comment)
    return _out(comment, user.name, user, access)


async def _own_comment(db: AsyncSession, user: User, comment_id: uuid.UUID) -> tuple[Comment, Owner, Access]:
    comment = await db.get(Comment, comment_id)
    if comment is None or comment.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Comment not found")
    owner, access = await load_owner(db, user, comment.owner_type, comment.owner_id)
    return comment, owner, access


@router.patch("/comments/{comment_id}", response_model=CommentOut)
async def edit_comment(
    comment_id: uuid.UUID, body: CommentEdit, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> CommentOut:
    comment, owner, access = await _own_comment(db, user, comment_id)
    if comment.author_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the author can edit a comment")
    text = clean_html(body.body)
    if not text:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Write something first, or delete the comment")
    if text != comment.body:
        comment.body, comment.edited_at = text, datetime.now(UTC)
        await db.flush()
        await _save_mentions(db, comment, user, owner)
    await db.refresh(comment)
    return _out(comment, user.name, user, access)


@router.delete("/comments/{comment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_comment(
    comment_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    comment, owner, _access = await _own_comment(db, user, comment_id)
    if comment.author_id != user.id and not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the author or an administrator can delete a comment")
    comment.deleted_at = datetime.now(UTC)
    await log_activity(
        db, org_id=user.org_id, actor_id=user.id, action="comment.deleted", entity_type=ENTITY[owner.type],
        entity_id=owner.id, project_id=owner.project_id, diff={"on": owner.label},
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
