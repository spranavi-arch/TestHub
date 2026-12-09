"""@mentions in rich text: in comments (Phase 2C) and result comments (5C)."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.notify import notify
from app.core.permissions import effective_permissions
from app.core.richtext import html_to_text, mentioned_ids
from app.models import User


async def mentionable(db: AsyncSession, project_id: uuid.UUID, ids: set[str]) -> set[uuid.UUID]:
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


async def notify_mentions(
    db: AsyncSession, *, actor: User, project_id: uuid.UUID, html: str, before: str = "", title: str, path: str
) -> None:
    """Notify (bell and email) people mentioned in `html` who weren't already mentioned in `before`.
    Mentioning yourself does nothing."""
    new = await mentionable(db, project_id, mentioned_ids(html) - mentioned_ids(before))
    if not new:
        return
    snippet = html_to_text(html)
    await notify(
        db, actor=actor, user_ids=new, kind="mention", project_id=project_id,
        title=title, text=snippet[:300] + ("…" if len(snippet) > 300 else ""), path=path,
    )
