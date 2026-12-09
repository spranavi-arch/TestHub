"""Result statuses (org-wide) and organization settings."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.activity import log_activity
from app.core.tenancy import get_current_user, get_db, require_admin, token_policy
from app.models import Organization, ResultStatus, User
from app.schemas.runs import OrgSettings, OrgSettingsUpdate, StatusCreate, StatusesPut, StatusOut, StatusPatch

router = APIRouter(tags=["statuses and settings"])


@router.get("/result-statuses", response_model=list[StatusOut])
async def list_statuses(
    include_all: bool = Query(False, alias="all", description="Include deactivated custom statuses (old results may use them)"),
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[StatusOut]:
    query = select(ResultStatus).order_by(ResultStatus.is_active.desc(), ResultStatus.position, ResultStatus.slot)
    if not include_all:
        query = query.where(ResultStatus.is_active)
    rows = await db.scalars(query)
    return [StatusOut.model_validate(s) for s in rows.all()]


@router.put("/admin/result-statuses", response_model=list[StatusOut])
async def save_statuses(
    body: StatusesPut, user: User = Depends(require_admin), db: AsyncSession = Depends(get_db)
) -> list[StatusOut]:
    """Rename, recolour and reorder. Which statuses count as final is fixed (rule 7 depends on it)."""
    current = {s.id: s for s in (await db.scalars(select(ResultStatus).where(ResultStatus.is_active))).all()}
    ids = [s.id for s in body.statuses]
    if set(ids) != set(current) or len(ids) != len(current):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Send every status exactly once")
    names = [s.name.lower() for s in body.statuses]
    if len(set(names)) != len(names):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Status names must be different")
    changed = {}
    for position, edit in enumerate(body.statuses, start=1):
        s = current[edit.id]
        if s.name != edit.name:
            changed[s.system_key] = {"from": s.name, "to": edit.name}
        s.name, s.color, s.position = edit.name, edit.color.lower(), position
    await db.flush()
    await log_activity(
        db, org_id=user.org_id, actor_id=user.id, action="statuses.updated", entity_type="result_status",
        entity_id=None, diff={"renamed": changed},
    )
    return await list_statuses(False, user, db)


BUILT_IN_SLOTS = 5
MAX_SLOT = 10  # five built-in statuses and up to five custom ones


async def _check_name_free(db: AsyncSession, name: str, exclude: uuid.UUID | None = None) -> None:
    query = select(ResultStatus.id).where(ResultStatus.is_active, func.lower(ResultStatus.name) == name.lower())
    if exclude:
        query = query.where(ResultStatus.id != exclude)
    if await db.scalar(query) is not None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"There is already a status called {name}")


async def _next_position(db: AsyncSession) -> int:
    return (await db.scalar(select(func.max(ResultStatus.position)).where(ResultStatus.is_active)) or 0) + 1


@router.post("/admin/result-statuses", response_model=StatusOut, status_code=status.HTTP_201_CREATED)
async def create_status(
    body: StatusCreate, user: User = Depends(require_admin), db: AsyncSession = Depends(get_db)
) -> StatusOut:
    used = set((await db.scalars(select(ResultStatus.slot))).all())
    free = [slot for slot in range(BUILT_IN_SLOTS + 1, MAX_SLOT + 1) if slot not in used]
    if not free:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"All {MAX_SLOT - BUILT_IN_SLOTS} custom statuses are in use. Reactivate or rename one instead.",
        )
    await _check_name_free(db, body.name)
    slot = free[0]
    s = ResultStatus(
        org_id=user.org_id, slot=slot, system_key=f"custom{slot}", name=body.name, color=body.color.lower(),
        is_final=body.is_final, is_active=True, position=await _next_position(db),
    )
    db.add(s)
    await db.flush()
    await log_activity(
        db, org_id=user.org_id, actor_id=user.id, action="statuses.created", entity_type="result_status",
        entity_id=s.id, diff={"name": s.name, "is_final": s.is_final},
    )
    return StatusOut.model_validate(s)


@router.patch("/admin/result-statuses/{status_id}", response_model=StatusOut)
async def update_status(
    status_id: uuid.UUID, body: StatusPatch, user: User = Depends(require_admin), db: AsyncSession = Depends(get_db)
) -> StatusOut:
    s = await db.get(ResultStatus, status_id)
    if s is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Status not found")
    if s.slot <= BUILT_IN_SLOTS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "The five built-in statuses keep their meaning; you can rename and recolour them",
        )
    data = body.model_dump(exclude_unset=True, exclude_none=True)
    if data.get("is_active") and not s.is_active:
        await _check_name_free(db, s.name, exclude=s.id)
        s.position = await _next_position(db)
    changed = {k: v for k, v in data.items() if getattr(s, k) != v}
    for k, v in changed.items():
        setattr(s, k, v)
    await db.flush()
    if changed:
        await log_activity(
            db, org_id=user.org_id, actor_id=user.id, action="statuses.updated", entity_type="result_status",
            entity_id=s.id, diff={"name": s.name, **changed},
        )
    return StatusOut.model_validate(s)


@router.get("/admin/settings", response_model=OrgSettings)
async def get_settings(user: User = Depends(require_admin), db: AsyncSession = Depends(get_db)) -> OrgSettings:
    settings = await db.scalar(select(Organization.settings).where(Organization.id == user.org_id)) or {}
    return _settings_out(settings)


def _settings_out(settings: dict) -> OrgSettings:
    return OrgSettings(
        default_estimate_minutes=settings.get("default_estimate_minutes"),
        auto_issue_on_failed=bool(settings.get("auto_issue_on_failed", False)),
        **token_policy(settings),
    )


@router.patch("/admin/settings", response_model=OrgSettings)
async def update_settings(
    body: OrgSettingsUpdate, user: User = Depends(require_admin), db: AsyncSession = Depends(get_db)
) -> OrgSettings:
    org = await db.get(Organization, user.org_id)
    data = body.model_dump(exclude_unset=True)
    for key in (
        "auto_issue_on_failed", "api_tokens_enabled", "mcp_enabled", "tokens_read_only", "max_token_days",
        "extension_enabled",
    ):
        if key in data and data[key] is None:
            data.pop(key)
    org.settings = {**(org.settings or {}), **data}
    await db.flush()
    await log_activity(
        db, org_id=user.org_id, actor_id=user.id, action="settings.updated", entity_type="organization",
        entity_id=org.id, diff=data,
    )
    return _settings_out(org.settings)
