"""PDF run report (4D): ask for one (a background job), then download it when the job is done."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import storage
from app.core.jobs import enqueue
from app.core.run_report import KIND
from app.core.tenancy import get_current_user, get_db
from app.models import Job, User
from app.routers.runs import load_run

router = APIRouter(tags=["reports"])


@router.post("/runs/{run_id}/report", status_code=status.HTTP_202_ACCEPTED)
async def request_run_report(
    run_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> dict:
    run, _ = await load_run(db, user, run_id, "test_run.view")
    job = await enqueue(db, user=user, kind=KIND, payload={"run_id": str(run.id)}, project_id=run.project_id)
    return {"job_id": job.id}


@router.get("/jobs/{job_id}/download", response_class=RedirectResponse, status_code=status.HTTP_307_TEMPORARY_REDIRECT)
async def download_job_file(
    job_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> RedirectResponse:
    job = await db.get(Job, job_id)
    if job is None or (job.created_by != user.id and not user.is_admin):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    result = job.result or {}
    if job.status != "done":
        raise HTTPException(status.HTTP_409_CONFLICT, "The file isn't ready yet")
    if result.get("expired"):
        raise HTTPException(status.HTTP_409_CONFLICT, "This PDF has expired: create it again")
    if not result.get("blob"):
        raise HTTPException(status.HTTP_409_CONFLICT, "This job has no file")
    url = storage.download_url(result["blob"], result.get("filename") or "download.pdf", "application/pdf")
    return RedirectResponse(url, status_code=status.HTTP_307_TEMPORARY_REDIRECT)
