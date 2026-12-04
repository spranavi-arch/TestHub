import re
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.activity import changes, log_activity
from app.core.permissions import ALL_PERMISSIONS, SEED_ROLES
from app.core.seed import seed_org_defaults
from app.core.security import (
    burn_password_check,
    clear_session_cookie,
    create_session,
    destroy_session,
    destroy_user_sessions,
    hash_password,
    set_session_cookie,
    verify_password,
)
from app.core.tenancy import AuthContext, get_current_user, get_db, require_session
from app.db import get_system_db
from app.models import Organization, Project, ProjectMember, Role, User
from app.schemas.auth import LoginIn, MeOut, MyProject, OrgOut, PasswordChange, ProfileUpdate, SignupIn, UserOut
from app.schemas.common import make_initials

router = APIRouter(tags=["auth"])


async def build_me(db: AsyncSession, user: User) -> MeOut:
    """Explicit org filters everywhere, so this is also safe on the owner-role session."""
    org = await db.scalar(select(Organization).where(Organization.id == user.org_id))
    live = (Project.org_id == user.org_id, Project.deleted_at.is_(None))
    if user.is_admin:
        rows = (await db.scalars(select(Project).where(*live).order_by(Project.number))).all()
        projects = [
            MyProject(id=p.id, number=p.number, key=p.key, name=p.name, permissions=ALL_PERMISSIONS) for p in rows
        ]
    else:
        result = await db.execute(
            select(Project, Role.permissions)
            .join(ProjectMember, ProjectMember.project_id == Project.id)
            .join(Role, Role.id == ProjectMember.role_id)
            .where(*live, ProjectMember.user_id == user.id)
            .order_by(Project.number)
        )
        projects = [
            MyProject(id=p.id, number=p.number, key=p.key, name=p.name, permissions=list(perms))
            for p, perms in result.all()
        ]
    return MeOut(
        app_name=settings.app_name,
        user=UserOut.model_validate(user),
        org=OrgOut.model_validate(org),
        projects=projects,
    )


def _slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "org"
    return f"{base}-{secrets.token_hex(3)}"


EMAIL_TAKEN = "An account with this email already exists"


@router.post("/auth/signup", response_model=MeOut, status_code=status.HTTP_201_CREATED)
async def signup(body: SignupIn, response: Response, db: AsyncSession = Depends(get_system_db)) -> MeOut:
    email = body.email.lower()
    if await db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, EMAIL_TAKEN)

    org = Organization(name=body.org_name, slug=_slugify(body.org_name))
    db.add(org)
    await db.flush()
    user = User(
        org_id=org.id,
        email=email,
        name=body.name,
        initials=make_initials(body.name),
        password_hash=hash_password(body.password),
        is_admin=True,
    )
    db.add(user)
    for role_name, perms in SEED_ROLES.items():
        db.add(Role(org_id=org.id, name=role_name, permissions=perms, is_system=True))
    seed_org_defaults(db, org.id)
    try:
        await db.flush()
    except IntegrityError:  # lost a race with another sign-up for the same email
        raise HTTPException(status.HTTP_409_CONFLICT, EMAIL_TAKEN) from None

    await log_activity(
        db, org_id=org.id, actor_id=user.id, action="org.created", entity_type="organization",
        entity_id=org.id, diff={"name": org.name},
    )
    set_session_cookie(response, await create_session(user.id, org.id))
    return await build_me(db, user)


@router.post("/auth/login", response_model=MeOut)
async def login(body: LoginIn, response: Response, db: AsyncSession = Depends(get_system_db)) -> MeOut:
    user = await db.scalar(select(User).where(User.email == body.email.lower()))
    if user is None:
        burn_password_check(body.password)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")
    if not verify_password(user.password_hash, body.password):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")
    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This account has been deactivated")
    set_session_cookie(response, await create_session(user.id, user.org_id))
    return await build_me(db, user)


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request, response: Response) -> None:
    sid = request.cookies.get(settings.cookie_name)
    if sid:
        await destroy_session(sid)
    clear_session_cookie(response)


@router.get("/me", response_model=MeOut)
async def me(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> MeOut:
    return await build_me(db, user)


@router.patch("/me", response_model=UserOut)
async def update_profile(
    body: ProfileUpdate, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> UserOut:
    data = body.model_dump(exclude_unset=True, exclude_none=True)
    if "initials" in data:
        data["initials"] = data["initials"].upper()
    elif "name" in data:
        data["initials"] = make_initials(data["name"])
    before = {k: getattr(user, k) for k in data}
    for field, value in data.items():
        setattr(user, field, value)
    diff = changes(before, data)
    if diff:
        await log_activity(
            db, org_id=user.org_id, actor_id=user.id, action="user.profile_updated", entity_type="user",
            entity_id=user.id, diff=diff,
        )
    await db.flush()
    await db.refresh(user)
    return UserOut.model_validate(user)


@router.post("/me/password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    body: PasswordChange,
    response: Response,
    auth: AuthContext = Depends(require_session),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    if not verify_password(user.password_hash, body.current_password):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is incorrect")
    user.password_hash = hash_password(body.new_password)
    await log_activity(
        db, org_id=user.org_id, actor_id=user.id, action="user.password_changed", entity_type="user",
        entity_id=user.id,
    )
    # Sign out every other device; keep this browser signed in with a fresh session.
    await destroy_user_sessions(user.id)
    set_session_cookie(response, await create_session(user.id, auth.org_id))
