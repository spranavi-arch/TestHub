"""The signed-in person's notifications and notification email preferences."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.notify import KINDS
from app.core.tenancy import get_current_user, get_db
from app.models import Notification, User
from app.schemas.collab import EmailPreference, EmailPreferencesIn, MarkRead, NotificationList, NotificationOut, NotificationSummary

router = APIRouter(prefix="/me", tags=["notifications"])


@router.get("/notifications", response_model=NotificationList)
async def my_notifications(
    unread_only: bool = False,
    limit: int = Query(30, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> NotificationList:
    mine = Notification.user_id == user.id
    query = (
        select(Notification, User.name)
        .outerjoin(User, User.id == Notification.actor_id)
        .where(mine)
        .order_by(Notification.created_at.desc())
        .limit(limit)
    )
    if unread_only:
        query = query.where(Notification.read_at.is_(None))
    rows = (await db.execute(query)).all()
    unread = await db.scalar(select(func.count()).select_from(Notification).where(mine, Notification.read_at.is_(None)))
    return NotificationList(
        items=[
            NotificationOut(
                id=n.id, kind=n.kind, project_id=n.project_id, actor_name=name,
                title=n.payload.get("title", ""), text=n.payload.get("text", ""), path=n.payload.get("path", "/"),
                created_at=n.created_at, read=n.read_at is not None,
            )
            for n, name in rows
        ],
        unread=unread or 0,
    )


@router.get("/notifications/summary", response_model=NotificationSummary)
async def notification_summary(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> NotificationSummary:
    """Unread count and the newest notification's time. The bell polls this and fetches the list only on a change."""
    mine = Notification.user_id == user.id
    unread = await db.scalar(select(func.count()).select_from(Notification).where(mine, Notification.read_at.is_(None)))
    latest = await db.scalar(select(func.max(Notification.created_at)).where(mine))
    return NotificationSummary(unread=unread or 0, latest_at=latest)


@router.post("/notifications/read", response_model=dict)
async def mark_read(body: MarkRead, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict:
    if not body.all and not body.ids:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Say which notifications, or all")
    query = update(Notification).where(Notification.user_id == user.id, Notification.read_at.is_(None))
    if not body.all:
        query = query.where(Notification.id.in_(body.ids))
    result = await db.execute(query.values(read_at=datetime.now(UTC)))
    return {"marked": result.rowcount}


def _prefs(user: User) -> list[EmailPreference]:
    email = (user.preferences or {}).get("email", {})
    return [EmailPreference(kind=k, label=label, email=email.get(k, True) is not False) for k, label in KINDS.items()]


@router.get("/notification-preferences", response_model=list[EmailPreference])
async def get_preferences(user: User = Depends(get_current_user)) -> list[EmailPreference]:
    return _prefs(user)


@router.put("/notification-preferences", response_model=list[EmailPreference])
async def set_preferences(
    body: EmailPreferencesIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> list[EmailPreference]:
    unknown = set(body.email) - set(KINDS)
    if unknown:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Unknown notification kind: {', '.join(sorted(unknown))}")
    prefs = dict(user.preferences or {})
    prefs["email"] = {**prefs.get("email", {}), **body.email}
    user.preferences = prefs  # new dict so SQLAlchemy sees the change
    await db.flush()
    return _prefs(user)
