import logging
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request
from fastapi.openapi.utils import get_openapi
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.routing import Route

from app.config import settings
from app.core.storage import ensure_storage
from app.db import system_engine
from app.mcp.server import endpoint as mcp_endpoint
from app.core.bootstrap import ensure_fixed_orgs
from app.core.oauth import OAUTH_PATHS, oauth_routes
from app.web_static import page_csp, web_app_routes
from app.routers import (
    admin_data,
    admin_tokens,
    attachments,
    auth,
    cases,
    comments,
    dashboard,
    extension,
    fields,
    imports,
    invites,
    issues,
    notifications,
    oauth,
    onboarding,
    overview,
    plans,
    project_dashboard,
    projects,
    repository,
    reports,
    requirements,
    roles,
    runs,
    search,
    statuses,
    tokens,
    users,
)

logging.basicConfig(level=logging.INFO)
logging.getLogger("azure").setLevel(logging.WARNING)  # the SDK logs every HTTP call at INFO
log = logging.getLogger("testhub")


def check_production_settings() -> None:
    """Refuse to start a deployed copy with settings that are only safe on a developer's machine."""
    if settings.environment == "local":
        return
    problems = []
    if not settings.cookie_secure:
        problems.append("COOKIE_SECURE must be true")
    if settings.allow_signup:
        problems.append("ALLOW_SIGNUP must be false")
    if not settings.web_url.startswith("https://"):
        problems.append("WEB_URL must start with https://")
    if "devstoreaccount1" in (settings.storage_connection_string or "") and not settings.storage_account_url:
        problems.append("STORAGE_ACCOUNT_URL must be set (blob storage is still the local Azurite emulator)")
    if settings.smtp_host in ("mailpit", "localhost"):
        problems.append("SMTP_HOST must be a real mail service, not the local Mailpit")
    if not settings.org_admin_password or not settings.dev_org_admin_password:
        problems.append("ORG_ADMIN_PASSWORD and DEV_ORG_ADMIN_PASSWORD must be set (from Key Vault)")
    if [o.rstrip("/") for o in settings.cors_origins] != [settings.web_url.rstrip("/")]:
        problems.append("CORS_ORIGINS must be exactly [WEB_URL]")
    if problems:
        raise RuntimeError("Unsafe settings for a deployed TestHub: " + "; ".join(problems))


@asynccontextmanager
async def lifespan(_: FastAPI):
    check_production_settings()
    await ensure_fixed_orgs()
    try:
        await ensure_storage()
    except Exception:  # the API still starts; attachment calls fail until storage is reachable
        log.warning("Blob storage is not reachable yet; attachments will fail until it is.", exc_info=True)
    async with mcp_endpoint.running():
        yield


API_DESCRIPTION = """The same API the TestHub web app uses.

**Authentication:** create a personal API token in TestHub under **Profile › API tokens**, then click
**Authorize** and paste it. Requests send it as `Authorization: Bearer <token>`. A token can do only
what its owner's role allows; a read-only token can only read. Limit: 600 requests a minute per token.
"""

app = FastAPI(
    title=f"{settings.app_name} API",
    version="0.1.0",
    description=API_DESCRIPTION,
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url=None,
    openapi_url="/api/v1/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@app.middleware("http")
async def reject_foreign_origins(request: Request, call_next):
    """CSRF guard: a browser always sends Origin on state-changing requests.
    Together with SameSite=Lax cookies this blocks cross-site form posts."""
    # The OAuth endpoints use no cookies, and apps call them from their own servers (5B).
    if request.method in _UNSAFE_METHODS and request.url.path not in OAUTH_PATHS:
        origin = request.headers.get("origin")
        if origin and origin not in settings.allowed_origins:
            return JSONResponse({"detail": "Cross-origin request blocked"}, status_code=403)
    return await call_next(request)


_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}
# The API only returns JSON (and redirects), so nothing it sends should run scripts or be framed.
# The docs page loads Swagger UI's scripts, so it is left without this policy.
_API_CSP = "default-src 'none'; frame-ancestors 'none'"
_PAGE_CSP = page_csp()


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    for name, value in _SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    if response.headers.get("content-type", "").startswith("text/html") and not request.url.path.startswith("/api/"):
        # The web app's pages (production image only): scripts and styles from this site.
        response.headers.setdefault("Content-Security-Policy", _PAGE_CSP)
    elif not request.url.path.startswith("/api/docs"):
        response.headers.setdefault("Content-Security-Policy", _API_CSP)
    if settings.cookie_secure:  # only over HTTPS: tells browsers never to use plain HTTP for this site
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    return response


@app.get("/health", tags=["health"])
async def health() -> dict:
    async with system_engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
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
api.include_router(tokens.router)
api.include_router(admin_tokens.router)
api.include_router(oauth.router)
api.include_router(search.router)
api.include_router(overview.router)
api.include_router(reports.router)
api.include_router(extension.router)
api.add_api_route("/health", health, methods=["GET"], tags=["health"])
app.include_router(api)
# MCP server for Claude (streamable HTTP; needs an API token). See README "Connect Claude".
app.router.routes.append(Route("/api/mcp", mcp_endpoint))
# OAuth for Claude and ChatGPT on the web (5B): discovery, /authorize, /token, /register, /revoke.
app.router.routes.extend(oauth_routes())
# The built web app (production image only), last: everything above takes precedence.
app.router.routes.extend(web_app_routes())


def custom_openapi() -> dict:
    """Adds the Bearer token scheme so the docs page has an Authorize button."""
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(title=app.title, version=app.version, description=app.description, routes=app.routes)
    schema.setdefault("components", {})["securitySchemes"] = {
        "apiToken": {"type": "http", "scheme": "bearer", "description": "A personal API token (thp_...)"}
    }
    schema["security"] = [{"apiToken": []}]
    app.openapi_schema = schema
    return schema


app.openapi = custom_openapi
