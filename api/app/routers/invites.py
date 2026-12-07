import html
import logging
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.activity import log_activity
from app.core.notify import queue_email
from app.core.security import create_session, hash_password, hash_token, set_session_cookie
from app.core.tenancy import get_db, require_admin
from app.db import SystemSession, get_system_db
from app.models import Invitation, Organization, Project, ProjectMember, Role, User
from app.core.passwords import check_password_for
from app.routers.auth import EMAIL_TAKEN, build_me
from app.schemas.admin import InviteAccept, InviteCreate, InviteOut, InviteProjectRole, InvitePublic, InviteUpdate
from app.schemas.auth import MeOut
from app.schemas.common import make_initials

log = logging.getLogger(__name__)

admin_router = APIRouter(prefix="/admin/invites", tags=["invites"])
public_router = APIRouter(prefix="/invites", tags=["invites"])


def _pending():
    return (Invitation.accepted_at.is_(None), Invitation.revoked_at.is_(None))


async def _check_project_roles(
    db: AsyncSession, rows: list[InviteProjectRole]
) -> tuple[dict[uuid.UUID, uuid.UUID], dict[uuid.UUID, Role]]:
    """{project: role} from the request (one role per project), checked against live projects and roles."""
    project_roles: dict[uuid.UUID, uuid.UUID] = {}
    for pr in rows:
        project_roles[pr.project_id] = pr.role_id
    projects = (
        await db.scalars(select(Project.id).where(Project.id.in_(list(project_roles)), Project.deleted_at.is_(None)))
    ).all()
    if len(projects) != len(project_roles):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown project")
    role_ids = list(set(project_roles.values()))
    roles = {r.id: r for r in (await db.scalars(select(Role).where(Role.id.in_(role_ids)))).all()}
    if len(roles) != len(role_ids):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown role")
    return project_roles, roles


@admin_router.post("", response_model=InviteOut, status_code=status.HTTP_201_CREATED)
async def create_invite(
    body: InviteCreate, user: User = Depends(require_admin), db: AsyncSession = Depends(get_db)
) -> InviteOut:
    email = body.email.lower()
    # Emails are unique across all orgs, so this check must look past row-level security.
    async with SystemSession() as sysdb:
        if await sysdb.scalar(select(User.id).where(User.email == email)):
            raise HTTPException(status.HTTP_409_CONFLICT, "A user with this email already exists")

    project_roles, roles = await _check_project_roles(db, body.project_roles)

    # A new invite replaces any earlier pending one for the same email.
    await db.execute(
        update(Invitation).where(Invitation.email == email, *_pending()).values(revoked_at=datetime.now(UTC))
    )

    token = secrets.token_urlsafe(32)
    invite = Invitation(
        org_id=user.org_id,
        email=email,
        token_hash=hash_token(token),
        is_admin=body.is_admin,
        project_roles=[{"project_id": str(p), "role_id": str(r)} for p, r in project_roles.items()],
        invited_by=user.id,
        expires_at=datetime.now(UTC) + timedelta(days=settings.invite_ttl_days),
    )
    db.add(invite)
    await db.flush()

    await log_activity(
        db, org_id=user.org_id, actor_id=user.id, action="invite.created", entity_type="invitation",
        entity_id=invite.id, diff={"email": email, "is_admin": body.is_admin},
    )
    for project_id, role_id in project_roles.items():
        await log_activity(
            db, org_id=user.org_id, actor_id=user.id, action="invite.created", entity_type="invitation",
            entity_id=invite.id, project_id=project_id, diff={"email": email, "role": roles[role_id].name},
        )

    org = await db.get(Organization, user.org_id)
    url = f"{settings.web_url.rstrip('/')}/invite/{token}"
    # Sent by the worker: the invite is saved even if the mail server is down, and a failed
    # send shows in Admin › Jobs (the link can also be copied from the Users page).
    await queue_email(
        db, sender=user, to=email,
        subject=f"{user.name} invited you to {org.name} on {settings.app_name}",
        text=(
            f"{user.name} invited you to join {org.name} on {settings.app_name}.\n\n"
            f"Accept the invitation: {url}\n\n"
            f"This link expires in {settings.invite_ttl_days} days."
        ),
        html_body=(
            f"<p>{html.escape(user.name)} invited you to join <b>{html.escape(org.name)}</b> on {settings.app_name}.</p>"
            f'<p><a href="{url}">Accept the invitation</a></p>'
            f"<p>This link expires in {settings.invite_ttl_days} days.</p>"
        ),
    )
    sent = True  # queued

    out = InviteOut.model_validate(invite)
    out.email_sent = sent
    out.invite_url = url if settings.environment == "local" else None
    return out


@admin_router.get("", response_model=list[InviteOut])
async def list_invites(_: User = Depends(require_admin), db: AsyncSession = Depends(get_db)) -> list[InviteOut]:
    rows = await db.scalars(select(Invitation).where(*_pending()).order_by(Invitation.created_at.desc()))
    return [InviteOut.model_validate(i) for i in rows.all()]


@admin_router.patch("/{invite_id}", response_model=InviteOut)
async def update_invite(
    invite_id: uuid.UUID, body: InviteUpdate, user: User = Depends(require_admin), db: AsyncSession = Depends(get_db)
) -> InviteOut:
    """Change what a pending invitation grants. The link stays the same, so nothing is re-sent."""
    invite = await db.scalar(select(Invitation).where(Invitation.id == invite_id, *_pending()).with_for_update())
    if invite is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invitation not found")
    diff = {}
    if body.is_admin is not None and body.is_admin != invite.is_admin:
        diff["is_admin"] = {"from": invite.is_admin, "to": body.is_admin}
        invite.is_admin = body.is_admin
    if body.project_roles is not None:
        project_roles, _ = await _check_project_roles(db, body.project_roles)
        new = [{"project_id": str(p), "role_id": str(r)} for p, r in project_roles.items()]
        if new != invite.project_roles:
            diff["projects"] = len(new)
            invite.project_roles = new
    if diff:
        await log_activity(
            db, org_id=user.org_id, actor_id=user.id, action="invite.updated", entity_type="invitation",
            entity_id=invite.id, diff={"email": invite.email} | diff,
        )
    await db.flush()
    return InviteOut.model_validate(invite)


@admin_router.delete("/{invite_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_invite(
    invite_id: uuid.UUID, user: User = Depends(require_admin), db: AsyncSession = Depends(get_db)
) -> None:
    invite = await db.scalar(select(Invitation).where(Invitation.id == invite_id, *_pending()))
    if invite is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invitation not found")
    invite.revoked_at = datetime.now(UTC)
    await log_activity(
        db, org_id=user.org_id, actor_id=user.id, action="invite.revoked", entity_type="invitation",
        entity_id=invite.id, diff={"email": invite.email},
    )


# ------------------------------------------------------------------ public (token holders)
async def _invite_by_token(db: AsyncSession, token: str, lock: bool = False) -> Invitation:
    query = select(Invitation).where(Invitation.token_hash == hash_token(token), Invitation.revoked_at.is_(None))
    if lock:
        query = query.with_for_update()
    invite = await db.scalar(query)
    if invite is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This invitation is no longer valid")
    return invite


@public_router.get("/{token}", response_model=InvitePublic)
async def get_invite(token: str, db: AsyncSession = Depends(get_system_db)) -> InvitePublic:
    invite = await _invite_by_token(db, token)
    org = await db.get(Organization, invite.org_id)
    inviter = await db.get(User, invite.invited_by) if invite.invited_by else None
    if invite.accepted_at:
        state = "accepted"
    elif invite.expires_at < datetime.now(UTC):
        state = "expired"
    else:
        state = "pending"
    return InvitePublic(email=invite.email, org_name=org.name, invited_by=inviter.name if inviter else None, status=state)


@public_router.post("/{token}/accept", response_model=MeOut)
async def accept_invite(
    token: str, body: InviteAccept, response: Response, db: AsyncSession = Depends(get_system_db)
) -> MeOut:
    # Owner-role session: the new user has no org context yet. Every write sets org_id explicitly.
    invite = await _invite_by_token(db, token, lock=True)
    if invite.accepted_at:
        raise HTTPException(status.HTTP_409_CONFLICT, "This invitation has already been used")
    if invite.expires_at < datetime.now(UTC):
        raise HTTPException(status.HTTP_410_GONE, "This invitation has expired. Ask for a new one.")
    if await db.scalar(select(User.id).where(User.email == invite.email)):
        raise HTTPException(status.HTTP_409_CONFLICT, EMAIL_TAKEN)
    check_password_for(body.password, invite.email)

    org_id = invite.org_id
    user = User(
        org_id=org_id,
        email=invite.email,
        name=body.name,
        initials=make_initials(body.name),
        password_hash=hash_password(body.password),
        is_admin=invite.is_admin,
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError:
        raise HTTPException(status.HTTP_409_CONFLICT, EMAIL_TAKEN) from None

    await log_activity(
        db, org_id=org_id, actor_id=user.id, action="user.joined", entity_type="user", entity_id=user.id,
        diff={"email": user.email, "is_admin": user.is_admin},
    )
    for pr in invite.project_roles:
        # Skip projects deleted or roles removed since the invite was sent.
        project = await db.scalar(
            select(Project).where(
                Project.id == uuid.UUID(pr["project_id"]), Project.org_id == org_id, Project.deleted_at.is_(None)
            )
        )
        role = await db.scalar(select(Role).where(Role.id == uuid.UUID(pr["role_id"]), Role.org_id == org_id))
        if project is None or role is None:
            continue
        db.add(ProjectMember(org_id=org_id, project_id=project.id, user_id=user.id, role_id=role.id))
        await log_activity(
            db, org_id=org_id, actor_id=user.id, action="member.added", entity_type="user", entity_id=user.id,
            project_id=project.id, diff={"user": user.name, "role": role.name, "via": "invitation"},
        )

    invite.accepted_at = datetime.now(UTC)
    await db.flush()
    set_session_cookie(response, await create_session(user.id, org_id, db))
    return await build_me(db, user)
