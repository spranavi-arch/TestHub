"""MCP tools for projects, members and invitations (admins), plus activity, notifications and the
recycle bin. The REST API decides who may do what; these tools only translate names into ids."""

from typing import Annotated, Literal

from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from app.mcp import resolve
from app.mcp.client import Api
from app.mcp.common import DELETE, READ, WRITE, ProjectRef, dump, mcp

__all__: list[str] = []

BinKind = Literal["suite", "section", "case", "run", "plan", "issue", "requirement"]


# ------------------------------------------------------------------ reads
@mcp.tool(annotations=READ, structured_output=False)
async def project_members(project: ProjectRef, ctx: Context) -> str:
    """Who is in a project and with which role."""
    api = Api.from_ctx(ctx)
    proj = await resolve.project(api, project)
    return dump(
        [
            {"name": m["name"], "email": m["email"], "role": m["role_name"], "active": m["is_active"]}
            for m in await api.get(f"/projects/{proj['id']}/members")
        ]
    )


@mcp.tool(annotations=READ, structured_output=False)
async def recent_activity(
    project: ProjectRef,
    ctx: Context,
    limit: Annotated[int, Field(ge=1, le=200)] = 30,
    person: Annotated[str | None, Field(description="Only this person's activity: name, email or 'me'")] = None,
) -> str:
    """What happened in a project recently (newest first): who created, changed or deleted what."""
    api = Api.from_ctx(ctx)
    proj = await resolve.project(api, project)
    params: dict = {"limit": limit}
    if person:
        params["actor_id"] = (await resolve.person(api, person))["id"]
    rows = await api.get(f"/projects/{proj['id']}/activity", **params)
    return dump([{"at": a["at"], "by": a["actor_name"], "action": a["action"], "details": a["diff"]} for a in rows])


@mcp.tool(annotations=READ, structured_output=False)
async def my_notifications(ctx: Context, unread_only: bool = True) -> str:
    """Your TestHub notifications (assignments, mentions, replies), newest first."""
    api = Api.from_ctx(ctx)
    data = await api.get("/me/notifications")
    items = [n for n in data["items"] if not (unread_only and n["read"])]
    return dump(
        {"unread": data["unread"],
         "items": [{"at": n["created_at"], "from": n["actor_name"], "title": n["title"], "text": n["text"],
                    "read": n["read"]} for n in items]}
    )


@mcp.tool(annotations=READ, structured_output=False)
async def list_recycle_bin(
    ctx: Context,
    project: Annotated[str | None, Field(description="Only this project's items")] = None,
    kind: BinKind | None = None,
) -> str:
    """Deleted suites, sections, cases, runs, plans, issues and requirements that can still be restored
    (organisation admins only)."""
    api = Api.from_ctx(ctx)
    params: dict = {}
    if project:
        params["project_id"] = (await resolve.project(api, project))["id"]
    if kind:
        params["kind"] = kind
    rows = await api.get("/admin/recycle-bin", **params)
    return dump(
        [{"kind": b["kind"], "name": b["name"], "detail": b["detail"], "project": b["project_name"],
          "deleted_at": b["deleted_at"]} for b in rows]
    )


@mcp.tool(annotations=WRITE, structured_output=False)
async def restore_from_recycle_bin(
    kind: BinKind,
    name: Annotated[str, Field(description="The item's name as list_recycle_bin shows it, e.g. 'MM-12 Create a task' or 'Billing'")],
    ctx: Context,
    project: Annotated[str | None, Field(description="Project, if the name is in more than one")] = None,
) -> str:
    """Bring a deleted item back from the recycle bin, with everything deleted along with it
    (organisation admins only)."""
    api = Api.from_ctx(ctx)
    params: dict = {"kind": kind}
    if project:
        params["project_id"] = (await resolve.project(api, project))["id"]
    rows = await api.get("/admin/recycle-bin", **params)
    if not rows:
        raise ToolError(f"There is no deleted {kind} in the recycle bin.")
    item = resolve.pick(rows, name, f"deleted {kind}", ("name",), lambda b: f"{b['name']} ({b['project_name']})")
    await api.post("/admin/recycle-bin/restore", {"kind": kind, "id": item["id"]})
    return f"Restored {kind} {item['name']} in {item['project_name']}."


# ------------------------------------------------------------------ projects (admins)
@mcp.tool(annotations=WRITE, structured_output=False)
async def create_project(
    name: Annotated[str, Field(max_length=200)],
    key: Annotated[str, Field(min_length=2, max_length=10, description="Short key used in case keys, like MM")],
    ctx: Context,
    description: str = "",
) -> str:
    """Create a project (organisation admins only). Add people with set_project_member."""
    api = Api.from_ctx(ctx)
    p = await api.post("/projects", {"name": name, "key": key.upper(), "description": description})
    return f"Created project {p['name']} ({p['key']})."


@mcp.tool(annotations=WRITE, structured_output=False)
async def update_project(
    project: ProjectRef,
    ctx: Context,
    new_name: str | None = None,
    description: str | None = None,
) -> str:
    """Rename a project or change its description."""
    api = Api.from_ctx(ctx)
    proj = await resolve.project(api, project)
    body = {k: v for k, v in {"name": new_name, "description": description}.items() if v is not None}
    if not body:
        raise ToolError("Nothing to change.")
    p = await api.patch(f"/projects/{proj['id']}", body)
    return f"Saved project {p['name']} ({p['key']})."


@mcp.tool(annotations=WRITE, structured_output=False)
async def set_project_member(
    project: ProjectRef,
    person: Annotated[str, Field(description="Name or email of someone in the organisation")],
    ctx: Context,
    role: Annotated[str | None, Field(description="Role name, like Tester or Lead. Leave out with remove=true")] = None,
    remove: bool = False,
) -> str:
    """Add someone to a project with a role, change their role, or take them off the project."""
    api = Api.from_ctx(ctx)
    proj = await resolve.project(api, project)
    who = await resolve.person(api, person)
    members = await api.get(f"/projects/{proj['id']}/members")
    current = {m["user_id"]: m["role_id"] for m in members}
    if remove:
        if who["id"] not in current:
            raise ToolError(f"{who['name']} isn't in {proj['name']}.")
        del current[who["id"]]
        verb = f"Removed {who['name']} from {proj['name']}."
    else:
        if not role:
            raise ToolError("Say which role (for example Tester or Lead).")
        rid = await resolve.role_id(api, role)
        verb = f"{'Changed' if who['id'] in current else 'Added'} {who['name']} in {proj['name']} as {role}."
        current[who["id"]] = rid
    await api.request("PUT", f"/projects/{proj['id']}/members",
                      json={"members": [{"user_id": u, "role_id": r} for u, r in current.items()]})
    return verb


# ------------------------------------------------------------------ people (admins)
@mcp.tool(annotations=WRITE, structured_output=False)
async def invite_user(
    email: str,
    ctx: Context,
    projects: Annotated[
        dict[str, str] | None,
        Field(description='Projects to add them to, with a role each: {"Matter Manager": "Tester"}'),
    ] = None,
    is_admin: bool = False,
) -> str:
    """Invite someone to the organisation by email (organisation admins only). They get an email with a link."""
    api = Api.from_ctx(ctx)
    roles = [
        {"project_id": (await resolve.project(api, p))["id"], "role_id": await resolve.role_id(api, r)}
        for p, r in (projects or {}).items()
    ]
    inv = await api.post("/admin/invites", {"email": email, "is_admin": is_admin, "project_roles": roles})
    sent = "An email with the link was sent." if inv.get("email_sent", True) else "The email couldn't be sent; resend it from Admin › People."
    return f"Invited {inv['email']}{' as an admin' if is_admin else ''}. {sent}"


@mcp.tool(annotations=READ, structured_output=False)
async def list_invites(ctx: Context) -> str:
    """Pending invitations (organisation admins only)."""
    api = Api.from_ctx(ctx)
    return dump(
        [{"email": i["email"], "admin": i["is_admin"], "projects": len(i["project_roles"]), "sent": i["created_at"],
          "expires": i["expires_at"]} for i in await api.get("/admin/invites")]
    )


@mcp.tool(annotations=DELETE, structured_output=False)
async def revoke_invite(email: str, ctx: Context) -> str:
    """Cancel a pending invitation so its link stops working (organisation admins only)."""
    api = Api.from_ctx(ctx)
    invites = await api.get("/admin/invites")
    inv = resolve.pick(invites, email, "pending invitation", ("email",), lambda i: i["email"])
    await api.request("DELETE", f"/admin/invites/{inv['id']}")
    return f"Cancelled the invitation for {inv['email']}."


@mcp.tool(annotations=WRITE, structured_output=False)
async def deactivate_user(
    person: Annotated[str, Field(description="Name or email")],
    ctx: Context,
    reactivate: bool = False,
) -> str:
    """Stop someone signing in (their work and history stay), or let them back in with reactivate=true
    (organisation admins only)."""
    api = Api.from_ctx(ctx)
    users = await api.get("/admin/users")
    who = resolve.pick(users, person, "person", ("name", "email"), lambda u: f"{u['name']} <{u['email']}>")
    u = await api.patch(f"/admin/users/{who['id']}", {"is_active": reactivate})
    return f"{u['name']} can {'now' if u['is_active'] else 'no longer'} sign in."
