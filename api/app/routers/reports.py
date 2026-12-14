"""Reports (4F): ask for one (a background job), see your recent ones, download the file.

The PDF run report from the run page (4D) is the same idea with its own route; both need Reports › View.
"""

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import reports, storage
from app.core.jobs import enqueue
from app.core.permissions import effective_permissions
from app.core.run_report import KIND as RUN_PDF_KIND
from app.core.run_report import REPORT_DAYS, REPORT_KINDS
from app.core.tenancy import get_current_user, get_db
from app.models import Job, User
from app.routers.runs import load_run

router = APIRouter(tags=["reports"])


class ReportTypeOut(BaseModel):
    type: str
    title: str
    scope: str  # run, project or projects
    needs: str | None = None  # a permission the project must also give (issues, requirements)


class ReportProjectOut(BaseModel):
    id: uuid.UUID
    key: str
    name: str
    can_issues: bool
    can_requirements: bool


class ReportTypesOut(BaseModel):
    types: list[ReportTypeOut]
    projects: list[ReportProjectOut]


class RecentReport(BaseModel):
    job_id: uuid.UUID
    title: str
    filename: str | None
    status: str
    error: str | None
    expired: bool
    size: int | None
    created_at: datetime


NEEDS = {"traceability": "requirement.view", "defects": "issue.view"}


@router.get("/reports/types", response_model=ReportTypesOut, summary="Reports you can create, and for which projects")
async def report_types(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> ReportTypesOut:
    projects = []
    for p in await reports.report_projects(db, user):
        perms = set(await effective_permissions(db, user, p.id) or [])
        projects.append(ReportProjectOut(
            id=p.id, key=p.key, name=p.name,
            can_issues="issue.view" in perms, can_requirements="requirement.view" in perms,
        ))
    types = [
        ReportTypeOut(type=t, title=reports.TITLES[t], scope=reports.SCOPE[t], needs=NEEDS.get(t))
        for t in reports.BUILDERS
    ] if projects else []
    return ReportTypesOut(types=types, projects=projects)


@router.post("/reports", status_code=status.HTTP_202_ACCEPTED, summary="Create a report (built in the background)")
async def create_report(
    body: reports.ReportRequest, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> dict:
    project_id = await reports.check_request(db, user, body)
    need = NEEDS.get(body.type)
    if need and project_id and need not in (await effective_permissions(db, user, project_id) or []):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Missing permission: {need}")
    job = await enqueue(
        db, user=user, kind=reports.KIND, payload=body.model_dump(mode="json"), project_id=project_id
    )
    return {"job_id": job.id}


@router.get("/reports/recent", response_model=list[RecentReport], summary="Your reports from the last few days")
async def recent_reports(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> list[RecentReport]:
    since = datetime.now(UTC) - timedelta(days=REPORT_DAYS + 2)
    jobs = (
        await db.scalars(
            select(Job)
            .where(Job.created_by == user.id, Job.kind.in_(REPORT_KINDS), Job.created_at >= since)
            .order_by(Job.created_at.desc())
            .limit(50)
        )
    ).all()
    out = []
    for j in jobs:
        result = j.result or {}
        title = result.get("title") or (
            "Run report" if j.kind == RUN_PDF_KIND else reports.TITLES.get((j.payload or {}).get("type"), "Report")
        )
        out.append(RecentReport(
            job_id=j.id, title=title, filename=result.get("filename"), status=j.status, error=j.error,
            expired=bool(result.get("expired")), size=result.get("size"), created_at=j.created_at,
        ))
    return out


@router.post("/runs/{run_id}/report", status_code=status.HTTP_202_ACCEPTED)
async def request_run_report(
    run_id: uuid.UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> dict:
    run, _ = await load_run(db, user, run_id, "test_run.view")
    await reports.project_access(db, user, run.project_id)
    job = await enqueue(db, user=user, kind=RUN_PDF_KIND, payload={"run_id": str(run.id)}, project_id=run.project_id)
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
        raise HTTPException(status.HTTP_409_CONFLICT, "This report has expired: create it again")
    if not result.get("blob"):
        raise HTTPException(status.HTTP_409_CONFLICT, "This job has no file")
    url = storage.download_url(
        result["blob"], result.get("filename") or "download", result.get("content_type") or "application/pdf"
    )
    return RedirectResponse(url, status_code=status.HTTP_307_TEMPORARY_REDIRECT)
