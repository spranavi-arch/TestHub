"""Notifications (in-app, plus email through the worker) and the email job.

Each person can turn notification emails off per kind in Profile (users.preferences["email"]).
In-app notifications are always kept.
"""

import html
import uuid
from collections.abc import Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.email import send_email
from app.core.jobs import enqueue, handler
from app.models import Job, Notification, User

# kind -> label shown in Profile
KINDS = {
    "mention": "Someone @mentions you in a comment",
    "run_assigned": "Test cases in a run are assigned to you",
    "issue_assigned": "An issue is assigned to you",
}


def wants_email(person: User, kind: str) -> bool:
    return (person.preferences or {}).get("email", {}).get(kind, True) is not False


async def queue_email(db: AsyncSession, *, sender: User, to: str, subject: str, text: str, html_body: str | None = None) -> Job:
    """Send an email from the worker (a failed send can be seen and retried in Admin › Jobs)."""
    return await enqueue(
        db, user=sender, kind="email.send", payload={"to": to, "subject": subject, "text": text, "html": html_body}
    )


@handler("email.send")
async def send_email_job(db: AsyncSession, job: Job, user: User) -> dict[str, Any]:
    p = job.payload
    await send_email(to=p["to"], subject=p["subject"], text_body=p["text"], html_body=p.get("html"))
    return {"to": p["to"]}


async def notify(
    db: AsyncSession,
    *,
    actor: User,
    user_ids: Iterable[uuid.UUID],
    kind: str,
    project_id: uuid.UUID | None,
    title: str,
    text: str = "",
    path: str,
) -> int:
    """Notify people (never the actor themselves). `path` is the in-app link, e.g. /projects/…/issues?issue=…"""
    if kind not in KINDS:
        raise ValueError(f"Unknown notification kind: {kind}")
    wanted = {u for u in user_ids if u and u != actor.id}
    if not wanted:
        return 0
    people = (await db.scalars(select(User).where(User.id.in_(wanted), User.is_active))).all()
    url = f"{settings.web_url.rstrip('/')}{path}"
    for person in people:
        db.add(
            Notification(
                org_id=actor.org_id, user_id=person.id, project_id=project_id, kind=kind, actor_id=actor.id,
                payload={"title": title, "text": text, "path": path},
            )
        )
        if wants_email(person, kind):
            await queue_email(
                db, sender=actor, to=person.email, subject=title,
                text=f"{title}\n\n{text}\n\nOpen it: {url}".replace("\n\n\n\n", "\n\n"),
                html_body=(
                    f"<p>{html.escape(title)}</p>"
                    + (f"<p>{html.escape(text)}</p>" if text else "")
                    + f'<p><a href="{html.escape(url)}">Open in {html.escape(settings.app_name)}</a></p>'
                    + '<p style="color:#666;font-size:12px">You can turn these emails off in your profile.</p>'
                ),
            )
    await db.flush()
    return len(people)
