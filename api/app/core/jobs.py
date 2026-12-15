"""Background jobs, queued in Postgres.

A job row is written in the same transaction as the request that creates it, so a job can't run
before its data is committed and is never lost. The worker (app/worker.py) claims queued rows with
FOR UPDATE SKIP LOCKED, so several workers can run side by side without taking the same job.

Handlers run as the user who created the job, in a tenant-scoped session (row-level security
applies), in one transaction: a failed job changes nothing.

Every job ends (5D, scale to zero). Each kind has a time limit; a job past it is stopped and
marked failed. While a job runs, a companion task records a heartbeat every minute and, deployed,
requests KEEP_AWAKE_URL so the platform doesn't stop the app mid-job. The companion stops with
the job, so a stuck job keeps the app awake for at most its limit, never indefinitely. A
"running" job whose heartbeat is old has lost its worker and is marked failed.
"""

import asyncio
import ctypes
import gc
import logging
import traceback
import urllib.request
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.tenancy import set_tenant
from app.db import AppSession, SystemSession
from app.models import Job, User

log = logging.getLogger(__name__)

Handler = Callable[[AsyncSession, Job, User], Awaitable[dict[str, Any]]]
HANDLERS: dict[str, Handler] = {}
# Seconds a job of each kind may run. Sized for the largest real work (an import of the 100k-case
# load test); a job past its limit is almost certainly stuck.
TIME_LIMITS: dict[str, int] = {
    "email.send": 2 * 60,
    "run.report_pdf": 10 * 60,
    "report.build": 10 * 60,
    "attachments.purge": 30 * 60,
    "cases.import": 60 * 60,
}
DEFAULT_TIME_LIMIT = 10 * 60
HEARTBEAT_SECONDS = 60
STALE_AFTER = timedelta(minutes=5)  # a running job without a heartbeat for this long has no worker
TOO_LONG = "This took too long and was stopped. Try again, or ask an admin."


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
    import app.core.reports  # noqa: F401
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
        job.status = "running"
        job.started_at = job.heartbeat_at = datetime.now(UTC)
        return job


async def _finish(job_id: uuid.UUID, status: str, result: dict | None = None, error: str | None = None) -> None:
    async with SystemSession() as s, s.begin():
        values: dict[str, Any] = {"status": status, "result": result, "error": error, "finished_at": datetime.now(UTC)}
        if status == "done":
            values["progress"] = 100
        await s.execute(update(Job).where(Job.id == job_id).values(**values))


def _ping(url: str) -> None:
    """One request to the site, which the platform counts as traffic (keeps the app awake)."""
    with urllib.request.urlopen(url, timeout=10) as response:  # noqa: S310 - our own address, from settings
        response.read(0)


async def _alive(job_id: uuid.UUID) -> None:
    """Runs beside a job until it is cancelled: heartbeat, then keep-awake ping, every minute.
    A failure is logged and never stops the job."""
    while True:
        await asyncio.sleep(HEARTBEAT_SECONDS)
        try:
            async with SystemSession() as s, s.begin():
                await s.execute(update(Job).where(Job.id == job_id).values(heartbeat_at=datetime.now(UTC)))
        except Exception:  # noqa: BLE001
            log.warning("Could not record the heartbeat of job %s", job_id, exc_info=True)
        if settings.keep_awake_url:
            try:
                await asyncio.to_thread(_ping, settings.keep_awake_url)
            except Exception as exc:  # noqa: BLE001
                log.warning("Keep-awake request failed (%s); the job goes on", exc.__class__.__name__)


async def run_job(job: Job) -> None:
    _load_handlers()
    fn = HANDLERS.get(job.kind)
    if fn is None:
        await _finish(job.id, "failed", error=f"Unknown job kind: {job.kind}")
        return
    limit = TIME_LIMITS.get(job.kind, DEFAULT_TIME_LIMIT)
    companion = asyncio.create_task(_alive(job.id))
    deadline = asyncio.timeout(limit)
    try:
        async with AppSession() as s:
            async with s.begin():
                await set_tenant(s, job.org_id, job.created_by)
                user = await s.get(User, job.created_by) if job.created_by else None
                if user is None or not user.is_active:
                    raise JobFailed("The person who started this job no longer has access")
                own = await s.get(Job, job.id)
                async with deadline:
                    result = await fn(s, own, user)
    except TimeoutError:
        if not deadline.expired():  # a timeout inside the job (e.g. the mail server): an ordinary failure
            log.error("Job %s (%s) failed:\n%s", job.id, job.kind, traceback.format_exc())
            await _finish(job.id, "failed", error="Something went wrong while running this job. Try again.")
            return
        # "job_time_limit" is what the admins' alert looks for (infra/modules/alerts.bicep).
        log.error("job_time_limit: job %s (%s) ran past %s s and was stopped", job.id, job.kind, limit)
        await _finish(job.id, "failed", error=TOO_LONG)
        return
    except JobFailed as exc:
        await _finish(job.id, "failed", result=exc.result, error=str(exc))
        return
    except Exception:  # noqa: BLE001 - a job must never take the worker down
        log.error("Job %s (%s) failed:\n%s", job.id, job.kind, traceback.format_exc())
        await _finish(job.id, "failed", error="Something went wrong while running this job. Try again.")
        return
    finally:
        companion.cancel()
        _release_memory()
    await _finish(job.id, "done", result=result)


def _release_memory() -> None:
    """Give memory a big job used back to the system, so the next job starts small (the worker
    has 0.5 GB in Azure; Python keeps freed memory otherwise, load test 5D-L)."""
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):  # not glibc (macOS, Windows): nothing to trim
        pass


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
    """Jobs left 'running' by a worker that stopped (the app went to sleep, restarted or crashed)
    are marked failed so their owners can retry. A job another worker is still running has a
    fresh heartbeat and is left alone. Jobs from before heartbeats fall back to their start."""
    async with SystemSession() as s, s.begin():
        result = await s.execute(
            text(
                "UPDATE jobs SET status = 'failed', finished_at = now(), "
                "error = 'The worker stopped while running this job. Try again.' "
                "WHERE status = 'running' AND coalesce(heartbeat_at, started_at) < :cutoff"
            ),
            {"cutoff": datetime.now(UTC) - STALE_AFTER},
        )
        return result.rowcount or 0
