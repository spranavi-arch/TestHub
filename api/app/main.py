import logging
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.config import settings
from app.core.security import get_redis
from app.core.storage import ensure_storage
from app.db import system_engine
from app.routers import (
    admin_data,
    attachments,
    auth,
    cases,
    comments,
    dashboard,
    fields,
    imports,
    invites,
    issues,
    notifications,
    onboarding,
    plans,
    project_dashboard,
    projects,
    repository,
    requirements,
    roles,
    runs,
    statuses,
    users,
)

logging.basicConfig(level=logging.INFO)
logging.getLogger("azure").setLevel(logging.WARNING)  # the SDK logs every HTTP call at INFO
log = logging.getLogger("testhub")


@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        await ensure_storage()
    except Exception:  # the API still starts; attachment calls fail until storage is reachable
        log.warning("Blob storage is not reachable yet; attachments will fail until it is.", exc_info=True)
    yield


app = FastAPI(title=f"{settings.app_name} API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@app.middleware("http")
async def reject_foreign_origins(request: Request, call_next):
    """CSRF guard: a browser always sends Origin on state-changing requests.
    Together with SameSite=Lax cookies this blocks cross-site form posts."""
    if request.method in _UNSAFE_METHODS:
        origin = request.headers.get("origin")
        if origin and origin not in settings.cors_origins:
            return JSONResponse({"detail": "Cross-origin request blocked"}, status_code=403)
    return await call_next(request)


@app.get("/health", tags=["health"])
async def health() -> dict:
    async with system_engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
    await get_redis().ping()
    return {"status": "ok", "app": settings.app_name}


api = APIRouter(prefix="/api/v1")
api.include_router(auth.router)
api.include_router(projects.router)
api.include_router(invites.admin_router)
api.include_router(invites.public_router)
api.include_router(users.router)
api.include_router(roles.router)
api.include_router(attachments.router)
api.include_router(repository.router)
api.include_router(cases.router)
api.include_router(imports.router)
api.include_router(statuses.router)
api.include_router(runs.router)
api.include_router(dashboard.router)
api.include_router(onboarding.router)
api.include_router(fields.router)
api.include_router(plans.router)
api.include_router(issues.router)
api.include_router(requirements.router)
api.include_router(comments.router)
api.include_router(notifications.router)
api.include_router(admin_data.router)
api.include_router(project_dashboard.router)
api.add_api_route("/health", health, methods=["GET"], tags=["health"])
app.include_router(api)
