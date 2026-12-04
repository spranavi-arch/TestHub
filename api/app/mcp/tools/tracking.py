"""MCP tools for issues, requirements, plans and comments."""

from datetime import date
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from app.mcp import resolve
from app.mcp.client import Api
from app.mcp.common import (
    DELETE, READ, WRITE, OptionalProject, Priority, ProjectRef, RunRef, StepsArg, counts, dump, mcp, perms,
    run_brief, run_case_brief, steps_body,
)

__all__: list[str] = []


@mcp.tool(annotations=WRITE, structured_output=False)
async def create_issue(
    project: ProjectRef,
    title: Annotated[str, Field(max_length=500)],
    ctx: Context,
    description: str = "",
    priority: Priority = "medium",
    assignee: Annotated[str | None, Field(description="Name, email or 'me'")] = None,
    due_date: Annotated[date | None, Field(description="YYYY-MM-DD")] = None,
    run: Annotated[str | None, Field(description="With case_key: link the issue to that case's latest result in this run")] = None,
    case_key: Annotated[str | None, Field(description="With run: the case whose latest result the issue is linked to")] = None,
) -> str:
    """Report an issue (a bug), optionally linked to a test result."""
    api = Api.from_ctx(ctx)
    proj = await resolve.project(api, project)
    issue: dict[str, Any] = {"title": title, "description": description, "priority": priority}
    if assignee:
        issue["assignee_id"] = (await resolve.person(api, assignee))["id"]
    if due_date:
        issue["due_date"] = due_date.isoformat()
    if run or case_key:
        if not (run and case_key):
            raise ToolError("To link the issue to a result, give both run and case_key.")
        r = await resolve.run(api, run, proj["key"])
        rc = await resolve.run_case(api, r["id"], case_key)
        results = (await api.get(f"/run-cases/{rc['id']}"))["results"]
        if not results:
            raise ToolError(f"{rc['key']} has no results in {r['key']} yet; record one first.")
        latest = max(results, key=lambda x: x["created_at"])
        created = await api.post(f"/results/{latest['id']}/issues", {"issue": issue})
        return f"Reported issue {created['key']} {created['title']} and linked it to {rc['key']}'s latest result in {r['key']}."
    i = await api.post(f"/projects/{proj['id']}/issues", issue)
    return f"Reported issue {i['key']} {i['title']}."


@mcp.tool(annotations=WRITE, structured_output=False)
async def add_comment(
    on: Annotated[str, Field(description="Key of a test case (MM-12), run (MM-R3), issue (MM-I3) or requirement (MM-Q4)")],
    text: Annotated[str, Field(min_length=1, max_length=20_000)],
    ctx: Context,
) -> str:
    """Add a comment to a test case, run, issue or requirement. Use @Name to mention someone."""
    api = Api.from_ctx(ctx)
    m = resolve.KEY_RE.match(on or "")
    if not m:
        raise ToolError(f'"{on}" isn\'t a key. Use a key like MM-12, MM-R3, MM-I3 or MM-Q4.')
    kind = m.group(2).upper()
    if kind == "R":
        target, owner_type = await resolve.run(api, on), "run"
    elif kind == "I":
        target, owner_type = await resolve.issue(api, on), "issue"
    elif kind == "Q":
        target, owner_type = await resolve.requirement(api, on), "requirement"
    elif kind == "":
        target, owner_type = await resolve.case(api, on), "case"
    else:
        raise ToolError("Comments can go on test cases, runs, issues and requirements.")
    await api.post("/comments", {"owner_type": owner_type, "owner_id": target["id"], "body": text})
    return f"Commented on {target['key']}."


# ------------------------------------------------------------------ shared
async def _owner(api: Api, key: str) -> tuple[dict, str]:
    """A case, run, issue or requirement by key -> (record, comment owner type)."""
    m = resolve.KEY_RE.match(key or "")
    if not m:
        raise ToolError(f'"{key}" isn\'t a key. Use a key like MM-12, MM-R3, MM-I3 or MM-Q4.')
    kind = m.group(2).upper()
    if kind == "R":
        return await resolve.run(api, key), "run"
    if kind == "I":
        return await resolve.issue(api, key), "issue"
    if kind == "Q":
        return await resolve.requirement(api, key), "requirement"
    if kind == "":
        return await resolve.case(api, key), "case"
    raise ToolError("Comments can go on test cases, runs, issues and requirements.")


async def _issue_body(api: Api, title, description, priority, assignee, due_date) -> dict[str, Any]:
    body: dict[str, Any] = {k: v for k, v in {"title": title, "description": description, "priority": priority}.items() if v is not None}
    if assignee is not None:
        body["assignee_id"] = (
            None if assignee.strip().lower() in ("nobody", "none", "unassigned", "") else (await resolve.person(api, assignee))["id"]
        )
    if due_date is not None:
        body["due_date"] = due_date.isoformat()
    return body


def _plan_label(p: dict) -> str:
    return f"{p['key']} {p['name']}"


# ------------------------------------------------------------------ comments
@mcp.tool(annotations=READ, structured_output=False)
async def list_comments(
    on: Annotated[str, Field(description="Key of a test case (MM-12), run (MM-R3), issue (MM-I3) or requirement (MM-Q4)")],
    ctx: Context,
) -> str:
    """The comments on a test case, run, issue or requirement, oldest first."""
    api = Api.from_ctx(ctx)
    target, owner_type = await _owner(api, on)
    rows = await api.get("/comments", owner_type=owner_type, owner_id=target["id"])
    return dump(
        [
            {"by": c["author_name"], "at": c["created_at"], "text": c["body"], "reply": c["parent_id"] is not None,
             "edited": c["edited_at"] is not None}
            for c in rows if not c["deleted"]
        ]
    )


@mcp.tool(annotations=WRITE, structured_output=False)
async def edit_comment(
    on: Annotated[str, Field(description="Key of the item the comment is on")],
    text: Annotated[str, Field(min_length=1, max_length=20_000)],
    ctx: Context,
) -> str:
    """Replace the text of your most recent comment on a test case, run, issue or requirement."""
    api = Api.from_ctx(ctx)
    target, owner_type = await _owner(api, on)
    mine = [c for c in await api.get("/comments", owner_type=owner_type, owner_id=target["id"]) if c["can_edit"] and not c["deleted"]]
    if not mine:
        raise ToolError(f"You have no comment on {target['key']} that you can edit.")
    latest = max(mine, key=lambda c: c["created_at"])
    await api.patch(f"/comments/{latest['id']}", {"body": text})
    return f"Edited your comment on {target['key']}."


# ------------------------------------------------------------------ issues
@mcp.tool(annotations=WRITE, structured_output=False)
async def update_issue(
    key: Annotated[str, Field(description="Issue key, like MM-I3")],
    ctx: Context,
    title: str | None = None,
    description: str | None = None,
    priority: Priority | None = None,
    assignee: Annotated[str | None, Field(description="Name, email, 'me' or 'nobody'")] = None,
    due_date: Annotated[date | None, Field(description="YYYY-MM-DD")] = None,
) -> str:
    """Edit an issue's title, description, priority, assignee or due date. Use change_issue_status for its status."""
    api = Api.from_ctx(ctx)
    i = await resolve.issue(api, key)
    body = await _issue_body(api, title, description, priority, assignee, due_date)
    if not body:
        raise ToolError("Nothing to change.")
    out = await api.patch(f"/issues/{i['id']}", body)
    return f"Saved issue {out['key']} {out['title']}."


@mcp.tool(annotations=WRITE, structured_output=False)
async def change_issue_status(
    key: Annotated[str, Field(description="Issue key, like MM-I3")],
    status: Literal["new", "in_progress", "resolved", "blocked", "closed"],
    ctx: Context,
    comment: Annotated[str, Field(description="Resolution note, kept in the issue's history")] = "",
) -> str:
    """Move an issue to another status, with an optional resolution comment."""
    api = Api.from_ctx(ctx)
    i = await resolve.issue(api, key)
    out = await api.post(f"/issues/{i['id']}/transition", {"status": status, "comment": comment})
    return f"Moved {out['key']} to {out['status'].replace('_', ' ')}."


async def _latest_result(api: Api, run: str, case_key: str, project: str | None) -> tuple[dict, dict, dict]:
    r = await resolve.run(api, run, project)
    rc = await resolve.run_case(api, r["id"], case_key)
    results = (await api.get(f"/run-cases/{rc['id']}"))["results"]
    if not results:
        raise ToolError(f"{rc['key']} has no results in {r['key']} yet.")
    return r, rc, max(results, key=lambda x: x["created_at"])


@mcp.tool(annotations=WRITE, structured_output=False)
async def link_issue_to_result(
    key: Annotated[str, Field(description="Issue key, like MM-I3")],
    run: Annotated[str, Field(description="Run key or name")],
    case_key: Annotated[str, Field(description="The case whose latest result in the run gets the issue")],
    ctx: Context,
    project: OptionalProject = None,
) -> str:
    """Link an existing issue to a case's latest result in a run."""
    api = Api.from_ctx(ctx)
    i = await resolve.issue(api, key)
    r, rc, latest = await _latest_result(api, run, case_key, project)
    await api.post(f"/results/{latest['id']}/issues", {"issue_id": i["id"]})
    return f"Linked {i['key']} to {rc['key']}'s latest result in {r['key']}."


@mcp.tool(annotations=WRITE, structured_output=False)
async def unlink_issue(
    key: Annotated[str, Field(description="Issue key, like MM-I3")],
    run: Annotated[str, Field(description="Run key or name")],
    case_key: Annotated[str, Field(description="Test case key")],
    ctx: Context,
    project: OptionalProject = None,
) -> str:
    """Remove the link between an issue and a case's results in a run. The issue itself stays."""
    api = Api.from_ctx(ctx)
    i = await resolve.issue(api, key)
    r = await resolve.run(api, run, project)
    rc = await resolve.run_case(api, r["id"], case_key)
    linked = [x for x in (await api.get(f"/run-cases/{rc['id']}"))["results"] if any(j["id"] == i["id"] for j in x.get("issues", []))]
    if not linked:
        raise ToolError(f"{i['key']} isn't linked to {rc['key']} in {r['key']}.")
    for x in linked:
        await api.request("DELETE", f"/results/{x['id']}/issues/{i['id']}")
    return f"Unlinked {i['key']} from {rc['key']} in {r['key']}."


@mcp.tool(annotations=DELETE, structured_output=False)
async def delete_issue(key: Annotated[str, Field(description="Issue key, like MM-I3")], ctx: Context) -> str:
    """Move an issue to the recycle bin. An admin can restore it."""
    api = Api.from_ctx(ctx)
    i = await resolve.issue(api, key)
    await api.request("DELETE", f"/issues/{i['id']}")
    return f"Moved issue {i['key']} {i['title']} to the recycle bin."


# ------------------------------------------------------------------ requirements
@mcp.tool(annotations=WRITE, structured_output=False)
async def create_requirement(
    project: ProjectRef,
    name: Annotated[str, Field(max_length=200)],
    ctx: Context,
    description: str = "",
    external_id: str | None = None,
    tags: Annotated[list[str] | None, Field(max_length=20)] = None,
    case_keys: Annotated[list[str] | None, Field(description="Test cases that cover it")] = None,
) -> str:
    """Create a requirement, optionally linked to the test cases that cover it."""
    api = Api.from_ctx(ctx)
    proj = await resolve.project(api, project)
    r = await api.post(
        f"/projects/{proj['id']}/requirements",
        {"name": name, "description": description, "external_id": external_id, "tags": tags or []},
    )
    if case_keys:
        ids = [(await resolve.case(api, k))["id"] for k in case_keys]
        await api.request("PUT", f"/requirements/{r['id']}/cases", json={"case_ids": ids})
    return f"Created requirement {r['key']} {r['name']}" + (f" covering {len(case_keys)} test cases." if case_keys else ".")


@mcp.tool(annotations=WRITE, structured_output=False)
async def update_requirement(
    key: Annotated[str, Field(description="Requirement key, like MM-Q4")],
    ctx: Context,
    name: str | None = None,
    description: str | None = None,
    external_id: str | None = None,
    tags: Annotated[list[str] | None, Field(description="Replaces the tags")] = None,
) -> str:
    """Edit a requirement's name, description, External ID or tags."""
    api = Api.from_ctx(ctx)
    r = await resolve.requirement(api, key)
    body = {k: v for k, v in {"name": name, "description": description, "external_id": external_id, "tags": tags}.items() if v is not None}
    if not body:
        raise ToolError("Nothing to change.")
    out = await api.patch(f"/requirements/{r['id']}", body)
    return f"Saved requirement {out['key']} {out['name']}."


@mcp.tool(annotations=WRITE, structured_output=False)
async def link_cases_to_requirement(
    key: Annotated[str, Field(description="Requirement key, like MM-Q4")],
    ctx: Context,
    add_case_keys: Annotated[list[str] | None, Field(description="Cases to link")] = None,
    remove_case_keys: Annotated[list[str] | None, Field(description="Cases to unlink")] = None,
) -> str:
    """Link test cases to a requirement, or unlink them. Cases that name the requirement in their
    References stay linked through that."""
    api = Api.from_ctx(ctx)
    r = await resolve.requirement(api, key)
    detail = await api.get(f"/requirements/{r['id']}")
    ids = [c["id"] for c in detail["cases"] if c["via"] == "link"]
    for k in remove_case_keys or []:
        c = await resolve.case(api, k)
        if c["id"] in ids:
            ids.remove(c["id"])
    for k in add_case_keys or []:
        c = await resolve.case(api, k)
        if c["id"] not in ids:
            ids.append(c["id"])
    out = await api.request("PUT", f"/requirements/{r['id']}/cases", json={"case_ids": ids})
    return f"{out['key']} is now covered by {len(out['cases'])} test case{'' if len(out['cases']) == 1 else 's'}."


@mcp.tool(annotations=DELETE, structured_output=False)
async def delete_requirement(key: Annotated[str, Field(description="Requirement key, like MM-Q4")], ctx: Context) -> str:
    """Move a requirement to the recycle bin. An admin can restore it."""
    api = Api.from_ctx(ctx)
    r = await resolve.requirement(api, key)
    await api.request("DELETE", f"/requirements/{r['id']}")
    return f"Moved requirement {r['key']} {r['name']} to the recycle bin."


# ------------------------------------------------------------------ test plans
@mcp.tool(annotations=READ, structured_output=False)
async def list_plans(project: ProjectRef, ctx: Context) -> str:
    """A project's test plans (groups of runs for a release or cycle) with their progress."""
    api = Api.from_ctx(ctx)
    proj = await resolve.project(api, project)
    return dump(
        [
            {"key": p["key"], "name": p["name"], "runs": p["run_count"], "cases": p["total"],
             "percent_complete": p["percent_complete"], "percent_passed": p["percent_passed"],
             "overdue_runs": p["overdue_runs"]}
            for p in await api.get(f"/projects/{proj['id']}/plans")
        ]
    )


@mcp.tool(annotations=READ, structured_output=False)
async def get_plan(
    plan: Annotated[str, Field(description="Plan key (MM-P2) or name")], ctx: Context, project: OptionalProject = None
) -> str:
    """A test plan with its runs and their progress."""
    api = Api.from_ctx(ctx)
    p = await resolve.plan(api, plan, project)
    d = await api.get(f"/plans/{p['id']}")
    return dump(
        {"key": d["key"], "name": d["name"], "description": d["description"], "cases": d["total"],
         "percent_complete": d["percent_complete"], "percent_passed": d["percent_passed"],
         "statuses": await counts(api, d["counts"]), "runs": [await run_brief(api, r) for r in d["runs"]]}
    )


@mcp.tool(annotations=WRITE, structured_output=False)
async def create_plan(
    project: ProjectRef,
    name: Annotated[str, Field(max_length=200)],
    ctx: Context,
    description: str = "",
    runs: Annotated[list[str] | None, Field(description="Runs to put in the plan (keys or names)")] = None,
) -> str:
    """Create a test plan, optionally with existing runs."""
    api = Api.from_ctx(ctx)
    proj = await resolve.project(api, project)
    p = await api.post(f"/projects/{proj['id']}/plans", {"name": name, "description": description})
    if runs:
        ids = [(await resolve.run(api, x, proj["key"]))["id"] for x in runs]
        p = await api.post(f"/plans/{p['id']}/runs", {"add": ids, "remove": []})
    return f"Created test plan {_plan_label(p)} with {p['run_count']} run{'' if p['run_count'] == 1 else 's'}."


@mcp.tool(annotations=WRITE, structured_output=False)
async def update_plan(
    plan: Annotated[str, Field(description="Plan key (MM-P2) or name")],
    ctx: Context,
    project: OptionalProject = None,
    new_name: str | None = None,
    description: str | None = None,
    add_runs: Annotated[list[str] | None, Field(description="Runs to add (keys or names)")] = None,
    remove_runs: Annotated[list[str] | None, Field(description="Runs to take out; the runs themselves are kept")] = None,
) -> str:
    """Rename a test plan, change its description, or add and remove runs."""
    api = Api.from_ctx(ctx)
    p = await resolve.plan(api, plan, project)
    pkey = p["key"].split("-")[0]
    done = False
    body = {k: v for k, v in {"name": new_name, "description": description}.items() if v is not None}
    if body:
        p = await api.patch(f"/plans/{p['id']}", body)
        done = True
    if add_runs or remove_runs:
        add = [(await resolve.run(api, x, pkey))["id"] for x in add_runs or []]
        remove = [(await resolve.run(api, x, pkey))["id"] for x in remove_runs or []]
        p = await api.post(f"/plans/{p['id']}/runs", {"add": add, "remove": remove})
        done = True
    if not done:
        raise ToolError("Nothing to change.")
    return f"Saved test plan {_plan_label(p)} ({p['run_count']} runs)."


@mcp.tool(annotations=WRITE, structured_output=False)
async def duplicate_plan(
    plan: Annotated[str, Field(description="Plan key (MM-P2) or name")], ctx: Context, project: OptionalProject = None
) -> str:
    """Copy a test plan for the next cycle: each run is created again with today's matching test cases."""
    api = Api.from_ctx(ctx)
    p = await resolve.plan(api, plan, project)
    out = await api.post(f"/plans/{p['id']}/duplicate", {})
    skipped = f" Skipped (no matching cases any more): {', '.join(out['skipped_runs'])}." if out["skipped_runs"] else ""
    return f"Created {_plan_label(out)} with {out['run_count']} runs.{skipped}"


@mcp.tool(annotations=DELETE, structured_output=False)
async def delete_plan(
    plan: Annotated[str, Field(description="Plan key (MM-P2) or name")], ctx: Context, project: OptionalProject = None
) -> str:
    """Move a test plan to the recycle bin. Its runs are kept. An admin can restore it."""
    api = Api.from_ctx(ctx)
    p = await resolve.plan(api, plan, project)
    await api.request("DELETE", f"/plans/{p['id']}")
    return f"Moved test plan {_plan_label(p)} to the recycle bin (its runs were kept)."
