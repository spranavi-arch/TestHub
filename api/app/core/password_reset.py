"""Password reset links (5A): asked for by the person ("Forgot password") or sent by an admin.

Only a hash of the token is stored. A link works once. Built-in admins never get one: their
email isn't a real mailbox (they are reset with `python -m app.admin_cli`).
"""

import html
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.notify import queue_email
from app.core.security import hash_token
from app.models import PasswordReset, User

SELF_RESETS_PER_HOUR = 3


async def recent_self_resets(db: AsyncSession, user: User) -> int:
    since = datetime.now(UTC) - timedelta(hours=1)
    return await db.scalar(
        select(func.count()).where(
            PasswordReset.user_id == user.id, PasswordReset.created_by.is_(None), PasswordReset.created_at > since
        )
    ) or 0


async def send_reset_link(db: AsyncSession, user: User, *, by: User | None, ttl: timedelta) -> PasswordReset:
    """Create a link and email it to the person. `db` must be an owner-role session: the
    restricted app role has no access to password_resets."""
    token = secrets.token_urlsafe(32)
    reset = PasswordReset(
        org_id=user.org_id, user_id=user.id, token_hash=hash_token(token), created_by=by.id if by else None,
        expires_at=datetime.now(UTC) + ttl,
    )
    db.add(reset)
    await db.flush()
    url = f"{settings.web_url.rstrip('/')}/reset-password/{token}"
    hours = int(ttl.total_seconds() // 3600)
    lasts = f"{hours} hours" if hours > 1 else ("1 hour" if hours == 1 else f"{int(ttl.total_seconds() // 60)} minutes")
    if by is None:
        intro = f"Someone asked to reset the password for your {settings.app_name} account ({user.email})."
        outro = "If it wasn't you, ignore this email: your password stays the same."
    else:
        intro = f"{by.name}, an administrator, sent you a link to set a new {settings.app_name} password."
        outro = "If you didn't expect this, ask your administrator."
    await queue_email(
        db, sender=by or user, to=user.email, subject=f"Reset your {settings.app_name} password",
        text=f"{intro}\n\nSet a new password: {url}\n\nThis link works once and expires in {lasts}.\n{outro}",
        html_body=(
            f"<p>{html.escape(intro)}</p>"
            f'<p><a href="{html.escape(url)}">Set a new password</a></p>'
            f"<p>This link works once and expires in {lasts}.</p>"
            f'<p style="color:#666;font-size:12px">{html.escape(outro)}</p>'
        ),
    )
    return reset


async def reset_by_token(db: AsyncSession, token: str, lock: bool = False) -> PasswordReset | None:
    query = select(PasswordReset).where(PasswordReset.token_hash == hash_token(token))
    if lock:
        query = query.with_for_update()
    return await db.scalar(query)


def reset_state(reset: PasswordReset | None) -> str:
    if reset is None:
        return "invalid"
    if reset.used_at is not None:
        return "used"
    return "expired" if reset.expires_at <= datetime.now(UTC) else "valid"
