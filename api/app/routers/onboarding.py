"""Sign-up questions and the admin's getting-started checklist.

The three answers live in organizations.settings["onboarding"]. Checklist items tick themselves off
from real data, so there is nothing to keep in sync.
"""

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.activity import log_activity
from app.core.tenancy import get_db, require_admin
from app.models import ActivityLog, Invitation, Organization, Project, TestRun, User
from app.schemas.onboarding import ChecklistItem, OnboardingIn, OnboardingOut

router = APIRouter(prefix="/org/onboarding", tags=["onboarding"])

ANSWER_FIELDS = ("current_tool", "automation", "tracker")


async def _has(db: AsyncSession, query) -> bool:
    return bool(await db.scalar(select(exists(query))))


async def _state(db: AsyncSession, org: Organization) -> OnboardingOut:
    data: dict[str, Any] = (org.settings or {}).get("onboarding", {})
    tool, automation, tracker = (data.get(f) for f in ANSWER_FIELDS)
    items = [
        ChecklistItem(key="create_project", done=await _has(db, select(Project.id).where(Project.deleted_at.is_(None)))),
        ChecklistItem(
            key="invite_team",
            done=await _has(db, select(User.id).where(User.is_active).offset(1))
            or await _has(db, select(Invitation.id).where(Invitation.revoked_at.is_(None))),
        ),
    ]
    if tool != "none":
        items.append(
            ChecklistItem(
                key="import_cases",
                done=await _has(db, select(ActivityLog.id).where(ActivityLog.action == "cases.imported")),
            )
        )
    items.append(ChecklistItem(key="first_run", done=await _has(db, select(TestRun.id))))
    if automation and automation != "none":
        items.append(ChecklistItem(key="connect_automation", done=False, coming_soon=True))
    if tracker and tracker != "none":
        items.append(ChecklistItem(key="connect_tracker", done=False, coming_soon=True))
    return OnboardingOut(
        current_tool=tool, automation=automation, tracker=tracker,
        answered=bool(data.get("answered")), dismissed=bool(data.get("dismissed")), checklist=items,
    )


@router.get("", response_model=OnboardingOut)
async def get_onboarding(user: User = Depends(require_admin), db: AsyncSession = Depends(get_db)) -> OnboardingOut:
    return await _state(db, await db.get(Organization, user.org_id))


@router.patch("", response_model=OnboardingOut)
async def update_onboarding(
    body: OnboardingIn, user: User = Depends(require_admin), db: AsyncSession = Depends(get_db)
) -> OnboardingOut:
    org = await db.get(Organization, user.org_id)
    data = dict((org.settings or {}).get("onboarding", {}))
    changes = body.model_dump(exclude_unset=True)
    if any(f in changes for f in ANSWER_FIELDS) or changes.get("answered"):
        data["answered"] = True
    data.update(changes)
    org.settings = {**(org.settings or {}), "onboarding": data}
    await db.flush()
    await log_activity(
        db, org_id=user.org_id, actor_id=user.id, action="onboarding.updated", entity_type="organization",
        entity_id=org.id, diff=changes,
    )
    return await _state(db, org)
