"""The built web app, served by the API in the production image (5D).

Locally Vite serves the web app and proxies the API; in production one process does both, so
the site, the API, sign-in (OAuth) and the extension download share one address.

- `/assets/*` files have a content hash in their name: cached for a year.
- Other real files (the icon, `/extension/*`) are served as they are, revalidated each time.
- Any other GET is the React app (`index.html`, never cached), which handles the route itself.
  API, OAuth and health paths are never answered with the web app: a wrong API address must
  stay a clear 404, not an HTML page.
"""

from pathlib import Path
from urllib.parse import urlparse

from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

from app.config import settings
from app.core.oauth import OAUTH_PATHS

RESERVED_PREFIXES = ("/api/", "/.well-known/")
RESERVED_PATHS = {"/api", "/health", *OAUTH_PATHS}
ASSET_CACHE = "public, max-age=31536000, immutable"
NO_CACHE = "no-cache"


def page_csp() -> str:
    """The header policy for the web app's pages. The API's own responses keep 'none' for
    everything (main.security_headers). Files go straight to and from blob storage, so its origin
    is allowed for images, previews and uploads."""
    blob = urlparse(settings.blob_public_endpoint)
    blob_origin = f"{blob.scheme}://{blob.netloc}"
    return "; ".join(
        [
            "default-src 'self'",
            "script-src 'self'",
            "style-src 'self' 'unsafe-inline'",  # React sets style attributes (widths, colours)
            f"img-src 'self' data: blob: {blob_origin}",
            f"media-src 'self' blob: {blob_origin}",
            f"connect-src 'self' {blob_origin}",
            "font-src 'self' data:",
            "object-src 'none'",
            "base-uri 'self'",
            "form-action 'self'",
            "frame-ancestors 'none'",
        ]
    )


def static_routes(static_dir: str) -> list[Route]:
    root = Path(static_dir).resolve()
    index = root / "index.html"

    async def serve(request: Request) -> Response:
        rel = request.path_params["path"]
        path = "/" + rel
        if path in RESERVED_PATHS or path.startswith(RESERVED_PREFIXES):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        if rel:
            candidate = (root / rel).resolve()
            if candidate.is_relative_to(root) and candidate.is_file():
                cache = ASSET_CACHE if rel.startswith("assets/") else NO_CACHE
                return FileResponse(candidate, headers={"Cache-Control": cache})
            # A missing file under these folders is a real 404, not a page.
            if rel.startswith(("assets/", "extension/")):
                return Response(status_code=404)
        return FileResponse(index, media_type="text/html", headers={"Cache-Control": NO_CACHE})

    return [Route("/{path:path}", serve, methods=["GET", "HEAD"])]


def web_app_routes() -> list[Route]:
    """Nothing locally (STATIC_DIR unset or missing); the catch-all route in the image."""
    if not settings.static_dir or not (Path(settings.static_dir) / "index.html").is_file():
        return []
    return static_routes(settings.static_dir)
