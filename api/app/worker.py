"""Background worker: runs queued jobs (see app/core/jobs.py).

    python -m app.worker
"""

import asyncio
import logging
import signal

from app.core.jobs import fail_stale_jobs, run_pending_jobs

log = logging.getLogger("testhub.worker")
POLL_SECONDS = 1.0


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("azure").setLevel(logging.WARNING)  # the SDK logs every HTTP call at INFO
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
    while not stop.is_set():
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
