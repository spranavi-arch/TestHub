"""Result statuses (org-wide) and organization settings."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.activity import log_activity
from app.core.tenancy import get_current_user, get_db, require_admin
from app.models import Organization, ResultStatus, User
from app.schemas.runs import OrgSettings, OrgSettingsUpdate, StatusesPut, StatusOut

router = APIRouter(tags=["statuses and settings"])


@router.get("/result-statuses", response_model=list[StatusOut])
async def list_statuses(_: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> list[StatusOut]:
    rows = await db.scalars(select(ResultStatus).where(ResultStatus.is_active).order_by(ResultStatus.position))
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
    return await list_statuses(user, db)


@router.get("/admin/settings", response_model=OrgSettings)
async def get_settings(user: User = Depends(require_admin), db: AsyncSession = Depends(get_db)) -> OrgSettings:
    settings = await db.scalar(select(Organization.settings).where(Organization.id == user.org_id)) or {}
    return _settings_out(settings)


def _settings_out(settings: dict) -> OrgSettings:
    return OrgSettings(
        default_estimate_minutes=settings.get("default_estimate_minutes"),
        auto_issue_on_failed=bool(settings.get("auto_issue_on_failed", False)),
    )


@router.patch("/admin/settings", response_model=OrgSettings)
async def update_settings(
    body: OrgSettingsUpdate, user: User = Depends(require_admin), db: AsyncSession = Depends(get_db)
) -> OrgSettings:
    org = await db.get(Organization, user.org_id)
    data = body.model_dump(exclude_unset=True)
    if data.get("auto_issue_on_failed", False) is None:
        data.pop("auto_issue_on_failed")
    org.settings = {**(org.settings or {}), **data}
    await db.flush()
    await log_activity(
        db, org_id=user.org_id, actor_id=user.id, action="settings.updated", entity_type="organization",
        entity_id=org.id, diff=data,
    )
    return _settings_out(org.settings)
