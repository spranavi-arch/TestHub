"""Background worker: runs queued jobs (see app/core/jobs.py).

    python -m app.worker
"""

import asyncio
import logging
import signal
import time

from app.core.jobs import fail_stale_jobs, run_pending_jobs
from app.core.oauth import expire_oauth
from app.core.run_report import expire_reports
from app.core.security import expire_sessions

log = logging.getLogger("testhub.worker")
POLL_SECONDS = 1.0
CLEANUP_SECONDS = 3600  # expired report PDFs and sign-ins are deleted at start-up, then hourly
STALE_CHECK_SECONDS = 300  # jobs whose worker stopped (heartbeat too old) are failed every 5 minutes


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("azure").setLevel(logging.WARNING)  # the SDK logs every HTTP call at INFO
    for noisy in ("weasyprint", "fontTools"):  # every PDF layout step at INFO
        logging.getLogger(noisy).setLevel(logging.WARNING)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:  # pragma: no cover - Windows
            pass
    # The database may still be starting (or restarting): wait for it rather than exit.
    while not stop.is_set():
        try:
            stale = await fail_stale_jobs()
            break
        except Exception as exc:  # noqa: BLE001
            log.warning("Database not reachable yet (%s); retrying in 2 s", exc.__class__.__name__)
            try:
                await asyncio.wait_for(stop.wait(), timeout=2)
            except TimeoutError:
                pass
    else:
        return
    if stale:
        log.warning("Marked %s stale job(s) as failed", stale)
    log.info("Worker started")
    last_cleanup = 0.0
    last_stale_check = time.monotonic()
    while not stop.is_set():
        if time.monotonic() - last_stale_check >= STALE_CHECK_SECONDS:
            last_stale_check = time.monotonic()
            try:
                if stale := await fail_stale_jobs():
                    log.warning("Marked %s job(s) whose worker stopped as failed", stale)
            except Exception:  # noqa: BLE001
                log.exception("Could not check for stopped jobs")
        if time.monotonic() - last_cleanup >= CLEANUP_SECONDS or not last_cleanup:
            last_cleanup = time.monotonic()
            try:
                if expired := await expire_reports():
                    log.info("Deleted %s expired report PDF(s)", expired)
            except Exception:  # noqa: BLE001
                log.exception("Could not delete expired report PDFs")
            try:
                if ended := await expire_sessions():
                    log.info("Deleted %s expired sign-in(s)", ended)
            except Exception:  # noqa: BLE001
                log.exception("Could not delete expired sign-ins")
            try:
                if cleared := await expire_oauth():
                    log.info("Cleared %s finished app sign-in(s), old connection tokens and unused apps", cleared)
            except Exception:  # noqa: BLE001
                log.exception("Could not clear old OAuth data")
        try:
            ran = await run_pending_jobs()
        except Exception:  # noqa: BLE001 - e.g. the database restarting: wait and try again
            log.exception("Could not run jobs")
            ran = 0
        if ran == 0:
            try:
                await asyncio.wait_for(stop.wait(), timeout=POLL_SECONDS)
            except TimeoutError:
                pass
    log.info("Worker stopped")


if __name__ == "__main__":
    asyncio.run(main())
