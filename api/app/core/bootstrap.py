"""The fixed organisations and their built-in admins (5A).

Public sign-up is off. At startup the API makes sure each configured organisation exists with its
built-in admin: a shared login with no real mailbox, protected from other admins, that must
change its password at first sign-in. Other organisations (tests, old data) are left alone.
"""

import logging
import re
import secrets
import uuid

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.activity import log_activity
from app.core.permissions import SEED_ROLES
from app.core.security import hash_password
from app.core.seed import seed_org_defaults
from app.db import SystemSession
from app.models import Organization, Role, User

log = logging.getLogger("testhub.bootstrap")

# Any constant works: it only stops two API copies starting at once from both creating the org.
_LOCK_KEY = 5_000_001


def _slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "org"
    return f"{base}-{secrets.token_hex(3)}"


async def create_org(db: AsyncSession, name: str) -> Organization:
    """A new organisation with the seeded roles, case types and result statuses (owner-role session)."""
    org = Organization(name=name, slug=_slugify(name))
    db.add(org)
    await db.flush()
    for role_name, perms in SEED_ROLES.items():
        db.add(Role(org_id=org.id, name=role_name, permissions=perms, is_system=True))
    seed_org_defaults(db, org.id)
    await db.flush()
    return org


def fixed_orgs() -> list[tuple[str, str, str | None]]:
    """(organisation name, built-in admin email, initial password) for each fixed organisation."""
    return [
        (settings.org_name, settings.org_admin_email, settings.org_admin_password),
        (settings.dev_org_name, settings.dev_org_admin_email, settings.dev_org_admin_password),
    ]


async def ensure_fixed_orgs() -> list[str]:
    """Create what's missing. Returns the emails of built-in admins created now."""
    created: list[str] = []
    async with SystemSession() as db, db.begin():
        await db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_KEY})
        for org_name, email, password in fixed_orgs():
            email = email.lower()
            if await db.scalar(select(User.id).where(User.email == email)):
                continue
            if not password:
                log.warning(
                    "Organisation %r has no built-in admin yet: set its admin password in .env to create it.", org_name
                )
                continue
            org = await db.scalar(select(Organization).where(Organization.name == org_name).limit(1))
            if org is None:
                org = await create_org(db, org_name)
                log.info("Created organisation %r", org_name)
            user = User(
                id=uuid.uuid4(), org_id=org.id, email=email, name="Administrator", initials="AD",
                password_hash=hash_password(password), is_admin=True, is_builtin=True, must_change_password=True,
            )
            db.add(user)
            await db.flush()
            await log_activity(
                db, org_id=org.id, actor_id=user.id, action="user.builtin_created", entity_type="user",
                entity_id=user.id, diff={"email": email},
            )
            log.info("Created built-in admin %s in %r", email, org_name)
            created.append(email)
    return created
