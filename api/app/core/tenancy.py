"""Per-request authentication and tenant-scoped database sessions.

Every authenticated request runs in one transaction on the restricted DB role, with
`app.org_id` set via SET LOCAL. Row-level security then limits every query to that org.
"""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.security import destroy_session, load_session
from app.db import AppSession
from app.models import User


@dataclass(frozen=True)
class AuthContext:
    sid: str
    user_id: uuid.UUID
    org_id: uuid.UUID


def _unauthorized() -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")


async def get_auth(request: Request) -> AuthContext:
    sid = request.cookies.get(settings.cookie_name)
    if not sid:
        raise _unauthorized()
    data = await load_session(sid)
    if data is None:
        raise _unauthorized()
    return AuthContext(sid=sid, user_id=uuid.UUID(data["user_id"]), org_id=uuid.UUID(data["org_id"]))


async def set_tenant(session: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID | None = None) -> None:
    await session.execute(
        text("SELECT set_config('app.org_id', :org, true), set_config('app.user_id', :user, true)"),
        {"org": str(org_id), "user": str(user_id) if user_id else ""},
    )


async def get_db(auth: AuthContext = Depends(get_auth)) -> AsyncIterator[AsyncSession]:
    async with AppSession() as session:
        async with session.begin():
            await set_tenant(session, auth.org_id, auth.user_id)
            yield session


async def get_current_user(
    auth: AuthContext = Depends(get_auth), db: AsyncSession = Depends(get_db)
) -> User:
    user = await db.get(User, auth.user_id)
    if user is None or not user.is_active:
        await destroy_session(auth.sid)
        raise _unauthorized()
    return user


async def require_admin(user: User = Depends(get_current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Administrator access required")
    return user
