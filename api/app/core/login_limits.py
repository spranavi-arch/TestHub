"""Sign-in attempt limits (5A).

- Per account: after `login_max_failures` wrong passwords in a row the account is locked for
  `login_lock_minutes`. The person is emailed (not built-in admins: no mailbox) and it's audited.
- Per client address: at most `login_max_failures_per_ip` failed attempts per 15 minutes,
  counting unknown emails too, so one machine can't try many accounts.

Failures are written in their own transaction: the sign-in request itself fails (and rolls back).
"""

import html
import time
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, Request, status
from sqlalchemy import select, text

from app.config import settings
from app.core.activity import log_activity
from app.db import SystemSession
from app.models import User

WINDOW_SECONDS = 15 * 60
LOCKED_MESSAGE = "Too many failed sign-ins. Try again in 15 minutes, or reset your password."

_COUNT_IP = text(
    """
    INSERT INTO login_throttle (ip, window_start, count) VALUES (:ip, :w, 1)
    ON CONFLICT (ip) DO UPDATE SET
        count        = CASE WHEN login_throttle.window_start = :w THEN login_throttle.count + 1 ELSE 1 END,
        window_start = :w
    RETURNING count
    """
)


def client_ip(request: Request) -> str:
    # Behind Azure's front door uvicorn runs with --proxy-headers (5B), so this is the real client.
    return request.client.host if request.client else "unknown"


def too_many() -> HTTPException:
    return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, LOCKED_MESSAGE, {"Retry-After": str(WINDOW_SECONDS)})


def _window() -> int:
    return int(time.time() // WINDOW_SECONDS)


async def check_ip(ip: str) -> None:
    """Refuse before checking any password once this address has failed too often."""
    async with SystemSession() as db:
        count = await db.scalar(
            text("SELECT count FROM login_throttle WHERE ip = :ip AND window_start = :w"), {"ip": ip, "w": _window()}
        )
    if (count or 0) >= settings.login_max_failures_per_ip:
        raise too_many()


async def record_ip_failure(ip: str) -> None:
    async with SystemSession() as db, db.begin():
        await db.execute(_COUNT_IP, {"ip": ip, "w": _window()})


def is_locked(user: User, now: datetime | None = None) -> bool:
    return user.locked_until is not None and user.locked_until > (now or datetime.now(UTC))


async def record_user_failure(user_id: uuid.UUID) -> bool:
    """Count a wrong password. Returns True when this attempt locked the account."""
    from app.core.notify import queue_email  # notify imports jobs, which import models: keep this lazy

    async with SystemSession() as db, db.begin():
        user = await db.scalar(select(User).where(User.id == user_id).with_for_update())
        if user is None:
            return False
        user.failed_logins += 1
        if user.failed_logins < settings.login_max_failures:
            return False
        user.failed_logins = 0
        user.locked_until = datetime.now(UTC) + timedelta(minutes=settings.login_lock_minutes)
        await log_activity(
            db, org_id=user.org_id, actor_id=None, action="user.locked", entity_type="user", entity_id=user.id,
            diff={"user": user.name, "minutes": settings.login_lock_minutes},
        )
        if not user.is_builtin and user.is_active:
            forgot = f"{settings.web_url.rstrip('/')}/forgot-password"
            await queue_email(
                db, sender=user, to=user.email, subject=f"Your {settings.app_name} account was locked",
                text=(
                    f"Someone entered the wrong password for your {settings.app_name} account "
                    f"{settings.login_max_failures} times, so it is locked for {settings.login_lock_minutes} minutes.\n\n"
                    f"If this was you, wait and try again, or reset your password: {forgot}\n"
                    "If it wasn't you, reset your password and tell your administrator."
                ),
                html_body=(
                    f"<p>Someone entered the wrong password for your {html.escape(settings.app_name)} account "
                    f"{settings.login_max_failures} times, so it is locked for {settings.login_lock_minutes} minutes.</p>"
                    f'<p>If this was you, wait and try again, or <a href="{html.escape(forgot)}">reset your password</a>.</p>'
                    "<p>If it wasn't you, reset your password and tell your administrator.</p>"
                ),
            )
        return True


async def clear_failures(user: User) -> None:
    """After a successful sign-in or a password reset (on the caller's session)."""
    user.failed_logins = 0
    user.locked_until = None
