"""Background jobs, queued in Postgres.

A job row is written in the same transaction as the request that creates it, so a job can't run
before its data is committed and is never lost. The worker (app/worker.py) claims queued rows with
FOR UPDATE SKIP LOCKED, so several workers can run side by side without taking the same job.

Handlers run as the user who created the job, in a tenant-scoped session (row-level security
applies), in one transaction: a failed job changes nothing.
"""

import logging
import traceback
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import set_tenant
from app.db import AppSession, SystemSession
from app.models import Job, User

log = logging.getLogger(__name__)

Handler = Callable[[AsyncSession, Job, User], Awaitable[dict[str, Any]]]
HANDLERS: dict[str, Handler] = {}
STALE_AFTER = timedelta(hours=1)


class JobFailed(Exception):
    """A handler's expected failure: the message (and optional result) is shown to the user."""

    def __init__(self, message: str, result: dict[str, Any] | None = None):
        super().__init__(message)
        self.result = result


def handler(kind: str) -> Callable[[Handler], Handler]:
    def register(fn: Handler) -> Handler:
        HANDLERS[kind] = fn
        return fn

    return register


def _load_handlers() -> None:
    # Modules that register handlers. Imported lazily to avoid import cycles.
    import app.core.notify  # noqa: F401
    import app.core.run_report  # noqa: F401
    import app.routers.admin_data  # noqa: F401
    import app.routers.imports  # noqa: F401


async def enqueue(
    db: AsyncSession, *, user: User, kind: str, payload: dict[str, Any], project_id: uuid.UUID | None = None
) -> Job:
    job = Job(id=uuid.uuid4(), org_id=user.org_id, project_id=project_id, kind=kind, payload=payload, created_by=user.id)
    db.add(job)
    await db.flush()
    return job


async def set_progress(job_id: uuid.UUID, percent: int) -> None:
    """Visible to pollers straight away (its own transaction, outside the job's)."""
    async with SystemSession() as s, s.begin():
        await s.execute(update(Job).where(Job.id == job_id).values(progress=max(0, min(100, percent))))


async def _claim() -> Job | None:
    async with SystemSession() as s, s.begin():
        job = await s.scalar(
            select(Job).where(Job.status == "queued").order_by(Job.created_at).limit(1).with_for_update(skip_locked=True)
        )
        if job is None:
            return None
        job.status, job.started_at = "running", datetime.now(UTC)
        return job


async def _finish(job_id: uuid.UUID, status: str, result: dict | None = None, error: str | None = None) -> None:
    async with SystemSession() as s, s.begin():
        values: dict[str, Any] = {"status": status, "result": result, "error": error, "finished_at": datetime.now(UTC)}
        if status == "done":
            values["progress"] = 100
        await s.execute(update(Job).where(Job.id == job_id).values(**values))


async def run_job(job: Job) -> None:
    _load_handlers()
    fn = HANDLERS.get(job.kind)
    if fn is None:
        await _finish(job.id, "failed", error=f"Unknown job kind: {job.kind}")
        return
    try:
        async with AppSession() as s:
            async with s.begin():
                await set_tenant(s, job.org_id, job.created_by)
                user = await s.get(User, job.created_by) if job.created_by else None
                if user is None or not user.is_active:
                    raise JobFailed("The person who started this job no longer has access")
                own = await s.get(Job, job.id)
                result = await fn(s, own, user)
    except JobFailed as exc:
        await _finish(job.id, "failed", result=exc.result, error=str(exc))
        return
    except Exception:  # noqa: BLE001 - a job must never take the worker down
        log.error("Job %s (%s) failed:\n%s", job.id, job.kind, traceback.format_exc())
        await _finish(job.id, "failed", error="Something went wrong while running this job. Try again.")
        return
    await _finish(job.id, "done", result=result)


async def run_pending_jobs(limit: int = 100) -> int:
    """Run queued jobs one after another. Returns how many ran. Tests call this directly."""
    count = 0
    while count < limit:
        job = await _claim()
        if job is None:
            break
        await run_job(job)
        count += 1
    return count


async def fail_stale_jobs() -> int:
    """Jobs left 'running' by a worker that died are marked failed so their owners can retry."""
    async with SystemSession() as s, s.begin():
        result = await s.execute(
            text(
                "UPDATE jobs SET status = 'failed', finished_at = now(), "
                "error = 'The worker stopped while running this job. Try again.' "
                "WHERE status = 'running' AND started_at < :cutoff"
            ),
            {"cutoff": datetime.now(UTC) - STALE_AFTER},
        )
        return result.rowcount or 0
