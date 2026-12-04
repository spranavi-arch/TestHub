"""Calls the TestHub REST API in-process, as the person whose token came with the MCP request.

Every tool goes through here, so Claude gets exactly the same permission checks, validation,
business rules and audit entries as the web app.
"""

from typing import Any

import httpx
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError

READ_ONLY_HINT = "Create a read-and-write token in TestHub under Profile › API tokens to make changes."


def _detail(r: httpx.Response) -> str:
    try:
        detail = r.json().get("detail")
    except ValueError:
        return r.text[:300] or f"HTTP {r.status_code}"
    if isinstance(detail, list):  # validation errors
        parts = []
        for e in detail:
            where = ".".join(str(p) for p in e.get("loc", [])[1:])
            parts.append(f"{where}: {e.get('msg')}" if where else str(e.get("msg")))
        return "; ".join(parts)
    return str(detail)


class Api:
    """A small REST client bound to one MCP request's Authorization header."""

    def __init__(self, authorization: str):
        self.authorization = authorization
        self._statuses: dict[str, dict] | None = None

    @classmethod
    def from_ctx(cls, ctx: Context) -> "Api":
        headers = ctx.headers or {}
        auth = headers.get("authorization", "")
        if not auth:
            raise ToolError("No API token was sent with this request.")
        return cls(auth)

    async def request(self, method: str, path: str, *, params: Any = None, json: Any = None) -> Any:
        from app.main import app  # late import: app.main mounts this package

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testhub.internal",
            headers={"authorization": self.authorization},
        ) as client:
            r = await client.request(method, f"/api/v1{path}", params=params, json=json)
        if r.status_code >= 400:
            detail = _detail(r)
            if r.status_code == 403 and detail == "This token is read-only":
                detail = f"{detail}. {READ_ONLY_HINT}"
            elif r.status_code == 403 and detail.startswith("Missing permission: "):
                perm = detail.removeprefix("Missing permission: ")
                detail = f"Not allowed: your role in this project doesn't include the {perm} permission."
            elif r.status_code == 403:
                detail = f"Not allowed: {detail}"
            elif r.status_code == 429:
                detail = f"Too many requests; try again in {r.headers.get('retry-after', '60')} seconds."
            raise ToolError(detail)
        if r.status_code == 204 or not r.content:
            return None
        return r.json()

    async def get(self, path: str, **params: Any) -> Any:
        return await self.request("GET", path, params={k: v for k, v in params.items() if v is not None})

    async def post(self, path: str, body: Any) -> Any:
        return await self.request("POST", path, json=body)

    async def patch(self, path: str, body: Any) -> Any:
        return await self.request("PATCH", path, json=body)

    async def statuses(self) -> dict[str, dict]:
        """Result statuses by id."""
        if self._statuses is None:
            self._statuses = {s["id"]: s for s in await self.get("/result-statuses", all="true")}
        return self._statuses

    async def status_name(self, status_id: str | None) -> str:
        if status_id is None:
            return "Untested"
        return (await self.statuses()).get(status_id, {}).get("name", "Unknown")
