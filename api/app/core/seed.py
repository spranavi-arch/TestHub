"""Defaults every organization starts with. Migration 0002 seeds existing orgs with the same values."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ResultStatus, TestCaseType

CASE_TYPES = ["Functional", "Regression", "Smoke", "Acceptance", "Other"]

# (slot, system_key, name, color, is_final)
RESULT_STATUSES = [
    (1, "passed", "Passed", "#16a34a", True),
    (2, "failed", "Failed", "#dc2626", True),
    (3, "blocked", "Blocked", "#7c3aed", True),
    (4, "retest", "Retest", "#d97706", False),
    (5, "untested", "Untested", "#94a3b8", False),
]


def seed_org_defaults(db: AsyncSession, org_id: uuid.UUID) -> None:
    for position, name in enumerate(CASE_TYPES, start=1):
        db.add(TestCaseType(org_id=org_id, name=name, position=position))
    for slot, key, name, color, is_final in RESULT_STATUSES:
        db.add(
            ResultStatus(
                org_id=org_id, slot=slot, system_key=key, name=name, color=color, is_final=is_final, position=slot
            )
        )
