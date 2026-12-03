import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_NEXT = text(
    """
    INSERT INTO key_counters (org_id, scope_id, entity, next_value)
    VALUES (:org_id, :scope_id, :entity, 2)
    ON CONFLICT (org_id, scope_id, entity)
    DO UPDATE SET next_value = key_counters.next_value + 1
    RETURNING next_value - 1
    """
)


async def next_number(db: AsyncSession, org_id: uuid.UUID, entity: str, scope_id: uuid.UUID | None = None) -> int:
    """Gap-free sequence: 1, 2, 3, ... per (org, scope, entity).

    The row lock taken by the upsert serializes concurrent callers, and a rolled-back
    transaction also rolls back its increment, so numbers never repeat or skip.
    Use scope_id=None for org-wide sequences (e.g. project numbers).
    """
    result = await db.execute(_NEXT, {"org_id": org_id, "scope_id": scope_id or org_id, "entity": entity})
    return int(result.scalar_one())


_NEXT_BLOCK = text(
    """
    INSERT INTO key_counters (org_id, scope_id, entity, next_value)
    VALUES (:org_id, :scope_id, :entity, :count + 1)
    ON CONFLICT (org_id, scope_id, entity)
    DO UPDATE SET next_value = key_counters.next_value + :count
    RETURNING next_value - :count
    """
)


async def next_numbers(
    db: AsyncSession, org_id: uuid.UUID, entity: str, count: int, scope_id: uuid.UUID | None = None
) -> list[int]:
    """Reserve `count` consecutive numbers in one statement (bulk imports)."""
    if count <= 0:
        return []
    result = await db.execute(
        _NEXT_BLOCK, {"org_id": org_id, "scope_id": scope_id or org_id, "entity": entity, "count": count}
    )
    first = int(result.scalar_one())
    return list(range(first, first + count))
