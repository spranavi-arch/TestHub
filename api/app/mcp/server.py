"""TestHub's MCP server: lets Claude read and change TestHub as the person whose API token it uses.

Mounted at /api/mcp (streamable HTTP, stateless, JSON responses). Every tool calls the REST API
in-process with the caller's token (see client.py), so roles, rules and the audit log all apply.
Deletes move things to the recycle bin only. Tools live in app/mcp/tools/, one module per area.
"""

import json
from contextlib import asynccontextmanager

from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings

from app.core.tenancy import MCP_OFF, lookup_token
from app.mcp import tools  # noqa: F401 - registers the tools
from app.mcp.client import Api
from app.mcp.common import mcp


# ================================================================== HTTP endpoint
def _plain(status: int, detail: str, headers: list[tuple[bytes, bytes]] | None = None):
    body = json.dumps({"detail": detail}).encode()
    hdrs = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())] + (headers or [])
    return {"type": "http.response.start", "status": status, "headers": hdrs}, {"type": "http.response.body", "body": body}


class McpEndpoint:
    """ASGI app for /api/mcp: checks the token, then hands the request to the MCP session manager.

    DNS-rebinding protection is off because every request must carry a Bearer token, which a
    browser on another site can't attach.
    """

    def __init__(self) -> None:
        self._manager = None

    @asynccontextmanager
    async def running(self):
        """Run a fresh session manager (the app lifespan uses this; so do the tests)."""
        mcp.streamable_http_app(
            stateless_http=True,
            json_response=True,
            transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        )
        manager = mcp.session_manager
        async with manager.run():
            self._manager = manager
            try:
                yield
            finally:
                self._manager = None

    async def __call__(self, scope, receive, send) -> None:
        headers = dict(scope.get("headers") or [])
        auth = headers.get(b"authorization", b"").decode("latin-1")
        # Tells OAuth clients (Claude and ChatGPT on the web, 5B) where to sign in.
        from app.core.oauth import resource_metadata_url

        challenge = [(b"www-authenticate", f'Bearer resource_metadata="{resource_metadata_url()}"'.encode())]
        if not auth.lower().startswith("bearer "):
            for msg in _plain(401, "Send a TestHub API token: Authorization: Bearer <token>", challenge):
                await send(msg)
            return
        try:
            await Api(auth).get("/me")
        except ToolError as e:
            text = str(e)
            if MCP_OFF in text:  # an OAuth connection while Claude access is off
                for msg in _plain(403, MCP_OFF):
                    await send(msg)
                return
            code = 429 if text.startswith("Too many") else 401
            for msg in _plain(code, text if code == 429 else "This API token isn't valid (revoked, expired or mistyped)", challenge):
                await send(msg)
            return
        found = await lookup_token(auth.split(" ", 1)[1].strip())
        if found is not None and found[3] == "extension":
            # The browser extension's sign-in (5C) is for recording results, not for Claude: it
            # isn't covered by the organisation's Claude switch, so it can't be used here.
            for msg in _plain(403, "This sign-in belongs to the TestHub browser extension. Connect Claude separately."):
                await send(msg)
            return
        if found is not None and not found[1]["mcp_enabled"]:
            for msg in _plain(403, MCP_OFF):
                await send(msg)
            return
        if self._manager is None:
            for msg in _plain(503, "The MCP server is starting; try again"):
                await send(msg)
            return
        await self._manager.handle_request(scope, receive, send)


endpoint = McpEndpoint()
