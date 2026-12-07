from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.activity import changes, log_activity
from app.core.bootstrap import create_org
from app.core.login_limits import (
    check_ip,
    clear_failures,
    client_ip,
    is_locked,
    record_ip_failure,
    record_user_failure,
    too_many,
)
from app.core.password_reset import (
    SELF_RESETS_PER_HOUR,
    recent_self_resets,
    reset_by_token,
    reset_state,
    send_reset_link,
)
from app.core.passwords import check_password_for
from app.core.permissions import projects_with_permissions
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
from app.models import Organization, User
from app.schemas.auth import (
    ForgotPasswordIn,
    LoginIn,
    MeOut,
    MyProject,
    OrgOut,
    PasswordChange,
    ProfileUpdate,
    ResetLinkOut,
    ResetPasswordIn,
    SignupIn,
    UserOut,
)
from app.schemas.common import make_initials

router = APIRouter(tags=["auth"])


async def build_me(db: AsyncSession, user: User) -> MeOut:
    """Explicit org filters everywhere, so this is also safe on the owner-role session."""
    org = await db.scalar(select(Organization).where(Organization.id == user.org_id))
    projects = [
        MyProject(id=p.id, number=p.number, key=p.key, name=p.name, permissions=perms)
        for p, perms in await projects_with_permissions(db, user)
    ]
    return MeOut(
        app_name=settings.app_name,
        user=UserOut.model_validate(user),
        org=OrgOut.model_validate(org),
        projects=projects,
    )


EMAIL_TAKEN = "An account with this email already exists"


@router.post("/auth/signup", response_model=MeOut, status_code=status.HTTP_201_CREATED, include_in_schema=False)
async def signup(body: SignupIn, response: Response, db: AsyncSession = Depends(get_system_db)) -> MeOut:
    """Creates a new organisation. Off unless ALLOW_SIGNUP is set (the tests use it); people join
    the fixed organisations by invitation."""
    if not settings.allow_signup:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
    email = body.email.lower()
    if await db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, EMAIL_TAKEN)

    org = await create_org(db, body.org_name)
    user = User(
        org_id=org.id,
        email=email,
        name=body.name,
        initials=make_initials(body.name),
        password_hash=hash_password(body.password),
        is_admin=True,
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError:  # lost a race with another sign-up for the same email
        raise HTTPException(status.HTTP_409_CONFLICT, EMAIL_TAKEN) from None

    await log_activity(
        db, org_id=org.id, actor_id=user.id, action="org.created", entity_type="organization",
        entity_id=org.id, diff={"name": org.name},
    )
    set_session_cookie(response, await create_session(user.id, org.id, db))
    return await build_me(db, user)


INVALID = "Invalid email or password"


@router.post("/auth/login", response_model=MeOut)
async def login(
    body: LoginIn, request: Request, response: Response, db: AsyncSession = Depends(get_system_db)
) -> MeOut:
    ip = client_ip(request)
    await check_ip(ip)
    user = await db.scalar(select(User).where(User.email == body.email.lower()))
    if user is None:
        burn_password_check(body.password)
        await record_ip_failure(ip)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, INVALID)
    if is_locked(user):
        await record_ip_failure(ip)
        raise too_many()
    if not verify_password(user.password_hash, body.password):
        await record_ip_failure(ip)
        if await record_user_failure(user.id):
            raise too_many()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, INVALID)
    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This account has been deactivated")
    await clear_failures(user)
    set_session_cookie(response, await create_session(user.id, user.org_id, db))
    return await build_me(db, user)


# ------------------------------------------------------------------ forgot / reset password
FORGOT_REPLY = {"detail": "If that email has an account, we've sent a link to reset the password."}


@router.post("/auth/password/forgot", status_code=status.HTTP_202_ACCEPTED)
async def forgot_password(body: ForgotPasswordIn, request: Request, db: AsyncSession = Depends(get_system_db)) -> dict:
    """Always the same reply, so it never tells whether an email has an account."""
    ip = client_ip(request)
    await check_ip(ip)
    await record_ip_failure(ip)  # counts towards the same per-address limit as failed sign-ins
    user = await db.scalar(select(User).where(User.email == body.email.lower()))
    if user is None or not user.is_active or user.is_builtin:
        return FORGOT_REPLY
    if await recent_self_resets(db, user) >= SELF_RESETS_PER_HOUR:
        return FORGOT_REPLY
    await send_reset_link(db, user, by=None, ttl=timedelta(minutes=settings.password_reset_ttl_minutes))
    return FORGOT_REPLY


@router.get("/auth/password/reset/{token}", response_model=ResetLinkOut)
async def check_reset_link(token: str, db: AsyncSession = Depends(get_system_db)) -> ResetLinkOut:
    reset = await reset_by_token(db, token)
    state = reset_state(reset)
    email = None
    if state == "valid":
        email = await db.scalar(select(User.email).where(User.id == reset.user_id))
    return ResetLinkOut(status=state, email=email)


@router.post("/auth/password/reset/{token}", response_model=MeOut)
async def reset_password(
    token: str, body: ResetPasswordIn, response: Response, db: AsyncSession = Depends(get_system_db)
) -> MeOut:
    reset = await reset_by_token(db, token, lock=True)
    state = reset_state(reset)
    if state == "invalid":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This link isn't valid. Ask for a new one.")
    if state == "used":
        raise HTTPException(status.HTTP_409_CONFLICT, "This link has already been used. Ask for a new one.")
    if state == "expired":
        raise HTTPException(status.HTTP_410_GONE, "This link has expired. Ask for a new one.")
    user = await db.scalar(select(User).where(User.id == reset.user_id).with_for_update())
    if user is None or not user.is_active or user.is_builtin:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This link isn't valid. Ask for a new one.")
    check_password_for(body.password, user.email)
    user.password_hash = hash_password(body.password)
    user.must_change_password = False
    await clear_failures(user)
    reset.used_at = datetime.now(UTC)
    await log_activity(
        db, org_id=user.org_id, actor_id=user.id, action="user.password_reset", entity_type="user",
        entity_id=user.id, diff={"user": user.name, "by": "admin link" if reset.created_by else "email link"},
    )
    await db.flush()
    # Sign out everywhere else, then sign in here.
    await destroy_user_sessions(user.id)
    set_session_cookie(response, await create_session(user.id, user.org_id, db))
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
    if body.new_password == body.current_password:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Choose a password different from the current one")
    check_password_for(body.new_password, user.email)
    user.password_hash = hash_password(body.new_password)
    user.must_change_password = False
    await log_activity(
        db, org_id=user.org_id, actor_id=user.id, action="user.password_changed", entity_type="user",
        entity_id=user.id,
    )
    # Sign out every other device; keep this browser signed in with a fresh session.
    await destroy_user_sessions(user.id)
    set_session_cookie(response, await create_session(user.id, auth.org_id))
