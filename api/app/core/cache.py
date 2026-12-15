"""A short in-memory cache for the heavy dashboard answers (load test, 5D-L).

The project dashboard, the execution matrix and the overview count hundreds of thousands of rows
on the small database server (about 1-2 s of its single CPU each). With 20 people at once, leads
opening them made everyone else wait. Each answer is kept for `dashboard_cache_seconds` (60 by
default). After that it is still served at once while a fresh one is worked out in the
background, so people almost never wait for these counts; the numbers are about a minute old at
most. An answer older than STALE_LIMIT (the app slept, or nobody looked) is worked out again
before answering.

The cache lives in each copy of the API (up to 3 in Azure), so a copy may compute an answer
another copy already has; that is fine. Keys always include the project ids, which are unique
across organisations, so one organisation never sees another's numbers. When many people ask
for the same missing answer at once, one computes it and the others wait for it.
"""

import asyncio
import logging
import time
import uuid
from collections.abc import Awaitable, Callable, Hashable
from typing import TypeVar

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings

log = logging.getLogger("testhub.cache")
T = TypeVar("T")
MAX_ENTRIES = 500
STALE_LIMIT = 10 * 60  # seconds after which a kept answer is not served any more

_entries: dict[Hashable, tuple[float, object]] = {}  # key -> (computed at, answer)
_locks: dict[Hashable, asyncio.Lock] = {}
_refreshing: dict[Hashable, asyncio.Task] = {}


async def cached(
    key: Hashable,
    compute: Callable[[], Awaitable[T]],
    refresh: Callable[[], Awaitable[T]] | None = None,
) -> T:
    """The kept answer for key, or compute() it (once, even when asked at the same time).

    refresh() works the answer out again without the request's database session (which is gone
    by then); with it, an answer past its time is served while refresh() runs in the background.
    """
    ttl = settings.dashboard_cache_seconds
    if ttl <= 0:
        return await compute()
    hit = _entries.get(key)
    if hit:
        age = time.monotonic() - hit[0]
        if age < ttl:
            return hit[1]  # type: ignore[return-value]
        if refresh is not None and age < STALE_LIMIT:
            if key not in _refreshing:
                _refreshing[key] = asyncio.create_task(_refresh(key, refresh))
            return hit[1]  # type: ignore[return-value]
    lock = _locks.setdefault(key, asyncio.Lock())
    async with lock:
        hit = _entries.get(key)
        if hit and time.monotonic() - hit[0] < ttl:
            return hit[1]  # type: ignore[return-value]
        value = await compute()
        _store(key, value)
        return value


async def _refresh(key: Hashable, refresh: Callable[[], Awaitable[object]]) -> None:
    try:
        _store(key, await refresh())
    except Exception:  # noqa: BLE001 - the old answer stays; the next request tries again
        log.warning("Could not refresh the cached answer %s", key[0] if isinstance(key, tuple) else key, exc_info=True)
    finally:
        _refreshing.pop(key, None)


async def in_tenant(org_id: uuid.UUID, user_id: uuid.UUID | None, fn: Callable[[AsyncSession], Awaitable[T]]) -> T:
    """Run fn with its own database session for this organisation (for background refreshes)."""
    from app.core.tenancy import set_tenant
    from app.db import AppSession

    async with AppSession() as session, session.begin():
        await set_tenant(session, org_id, user_id)
        return await fn(session)


def _store(key: Hashable, value: object) -> None:
    now = time.monotonic()
    if key not in _entries and len(_entries) >= MAX_ENTRIES:
        for k in [k for k, (at, _) in _entries.items() if now - at >= STALE_LIMIT]:
            _forget(k)
        while len(_entries) >= MAX_ENTRIES:  # still full: drop the oldest
            _forget(next(iter(_entries)))
    _entries.pop(key, None)  # re-insert so the dict stays oldest-first
    _entries[key] = (now, value)


def _forget(key: Hashable) -> None:
    _entries.pop(key, None)
    _locks.pop(key, None)


def clear() -> None:
    """Forget everything (tests)."""
    _entries.clear()
    _locks.clear()


def age_all(seconds: float) -> None:
    """Make every kept answer `seconds` older (tests)."""
    for key, (at, value) in list(_entries.items()):
        _entries[key] = (at - seconds, value)


async def wait_for_refreshes() -> None:
    """Wait until background refreshes have finished (tests)."""
    while _refreshing:
        await asyncio.gather(*list(_refreshing.values()), return_exceptions=True)
