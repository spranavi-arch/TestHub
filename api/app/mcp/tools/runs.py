"""MCP tools for test runs and results."""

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
async def create_run(
    project: ProjectRef,
    name: Annotated[str, Field(max_length=200)],
    ctx: Context,
    suites: Annotated[list[str] | None, Field(description="Include every case in these suites")] = None,
    sections: Annotated[
        list[str] | None, Field(description="Include every case in these sections ('Suite / Section' if ambiguous)")
    ] = None,
    case_keys: Annotated[list[str] | None, Field(description="Include exactly these cases (MM-12, ...)")] = None,
    assignee: Annotated[str | None, Field(description="Assign every case to this person (name, email or 'me')")] = None,
    deadline: Annotated[date | None, Field(description="YYYY-MM-DD")] = None,
    description: str = "",
    plan: Annotated[str | None, Field(description="Add the run to this test plan (key like MM-P2, or name)")] = None,
) -> str:
    """Create a test run. With no suites, sections or case keys it includes every case in the project."""
    api = Api.from_ctx(ctx)
    proj = await resolve.project(api, project)
    if case_keys and (suites or sections):
        raise ToolError("Give either case keys, or suites/sections, not both.")
    selection: dict[str, Any] = {"mode": "all"}
    if case_keys:
        ids = []
        for k in case_keys:
            c = await resolve.case(api, k)
            if c["project_id"] != proj["id"]:
                raise ToolError(f"{k} isn't in {proj['name']}.")
            ids.append(c["id"])
        selection = {"mode": "manual", "case_ids": ids}
    elif suites or sections:
        all_suites = await resolve.suites(api, proj["id"])
        selection = {
            "mode": "filter",
            "filter": {
                "suite_ids": [resolve.suite_in(all_suites, s)["id"] for s in suites or []],
                "section_ids": [resolve.section_anywhere(all_suites, s)["id"] for s in sections or []],
            },
        }
    body: dict[str, Any] = {"name": name, "description": description, "selection": selection}
    if deadline:
        body["deadline"] = deadline.isoformat()
    who = None
    if assignee:
        who = await resolve.person(api, assignee)
        body["assignee_id"] = who["id"]
    if plan:
        plans = await api.get(f"/projects/{proj['id']}/plans")
        body["plan_id"] = resolve.pick(plans, plan, "test plan", ("key", "name"), lambda p: f"{p['key']} {p['name']}")["id"]
    r = await api.post(f"/projects/{proj['id']}/runs", body)
    msg = f"Created test run {r['key']} {r['name']} with {r['total']} test case{'' if r['total'] == 1 else 's'}"
    if who:
        msg += f", all assigned to {who['name']}"
    return msg + "."


@mcp.tool(annotations=WRITE, structured_output=False)
async def assign_cases(
    assignee: Annotated[str, Field(description="Name, email, 'me', or 'nobody' to unassign")],
    ctx: Context,
    run: RunRef = None,
    project: OptionalProject = None,
    case_keys: Annotated[list[str] | None, Field(description="Cases to assign; leave out for every case in the run")] = None,
) -> str:
    """Assign test cases in a run to someone (or unassign them)."""
    api = Api.from_ctx(ctx)
    r = await resolve.run(api, run, project)
    if case_keys:
        ids = [(await resolve.run_case(api, r["id"], k))["id"] for k in case_keys]
    else:
        page = await api.get(f"/runs/{r['id']}/cases", limit=1000)
        ids = [rc["id"] for rc in page["items"]]
        if not ids:
            raise ToolError(f"{r['key']} has no test cases.")
    who = None if assignee.strip().lower() in ("nobody", "none", "unassigned") else await resolve.person(api, assignee)
    res = await api.post(f"/runs/{r['id']}/assign", {"run_case_ids": ids, "assignee_id": who["id"] if who else None})
    n = res["count"]
    plural = "" if n == 1 else "s"
    if who:
        return f"Assigned {n} test case{plural} in {r['key']} {r['name']} to {who['name']}."
    return f"Unassigned {n} test case{plural} in {r['key']} {r['name']}."


@mcp.tool(annotations=WRITE, structured_output=False)
async def add_result(
    case_key: Annotated[str, Field(description="Test case key, like MM-12")],
    status: Annotated[str, Field(description="Result status name, e.g. Passed or Failed")],
    ctx: Context,
    run: RunRef = None,
    project: OptionalProject = None,
    comment: str = "",
    time_spent_min: Annotated[int | None, Field(ge=0, le=100_000)] = None,
) -> str:
    """Record a test result for a case in a run."""
    api = Api.from_ctx(ctx)
    if not run and not project:
        project = case_key.split("-", 1)[0]
    r = await resolve.run(api, run, project)
    rc = await resolve.run_case(api, r["id"], case_key)
    sid = await resolve.status_id(api, status)
    body: dict[str, Any] = {"status_id": sid, "comment": comment}
    if time_spent_min is not None:
        body["time_spent_min"] = time_spent_min
    await api.post(f"/run-cases/{rc['id']}/results", body)
    return f"Recorded {await api.status_name(sid)} for {rc['key']} {rc['title']} in {r['key']} {r['name']}."


# ------------------------------------------------------------------ more run tools (Phase 4A)
CaseKeyList = Annotated[list[str] | None, Field(description="Test case keys, like MM-12")]


async def _all_run_cases(api: Api, run_id: str) -> list[dict]:
    out, offset = [], 0
    while True:
        page = await api.get(f"/runs/{run_id}/cases", limit=1000, offset=offset)
        out += page["items"]
        offset += len(page["items"])
        if offset >= page["total"] or not page["items"]:
            return out


@mcp.tool(annotations=READ, structured_output=False)
async def get_run_case(
    case_key: Annotated[str, Field(description="Test case key, like MM-12")],
    ctx: Context,
    run: RunRef = None,
    project: OptionalProject = None,
) -> str:
    """One test case in a run: its steps (as run), assignee, and every result with comments and linked issues."""
    api = Api.from_ctx(ctx)
    if not run and not project:
        project = case_key.split("-", 1)[0]
    r = await resolve.run(api, run, project)
    rc = await resolve.run_case(api, r["id"], case_key)
    d = await api.get(f"/run-cases/{rc['id']}")
    return dump(
        {
            "run": f"{d['run_key']} {d['run_name']}" + (" (locked)" if d["run_locked"] else ""),
            "case": f"{d['key']} {d['title']}",
            "status": await api.status_name(d["status_id"]),
            "assignee": d["assignee_name"],
            "version": d["version_no"],
            "latest_version": d["latest_version_no"],
            "preconditions": d["preconditions"],
            "steps": d["steps"],
            "results": [
                {
                    "status": await api.status_name(x["status_id"]),
                    "comment": x["comment"],
                    "time_spent_min": x["time_spent_min"],
                    "by": x["created_by_name"],
                    "at": x["created_at"],
                    "issues": [f"{i['key']} {i['title']} ({i['status']})" for i in x.get("issues", [])],
                }
                for x in d["results"]
            ],
        }
    )


@mcp.tool(annotations=WRITE, structured_output=False)
async def update_run(
    ctx: Context,
    run: RunRef = None,
    project: OptionalProject = None,
    new_name: Annotated[str | None, Field(max_length=200)] = None,
    description: str | None = None,
    deadline: Annotated[date | None, Field(description="YYYY-MM-DD")] = None,
    clear_deadline: bool = False,
) -> str:
    """Rename a test run, or change its description or deadline."""
    api = Api.from_ctx(ctx)
    r = await resolve.run(api, run, project)
    body: dict[str, Any] = {k: v for k, v in {"name": new_name, "description": description}.items() if v is not None}
    if deadline:
        body["deadline"] = deadline.isoformat()
    elif clear_deadline:
        body["deadline"] = None
    if not body:
        raise ToolError("Nothing to change: give a new name, a description or a deadline.")
    out = await api.patch(f"/runs/{r['id']}", body)
    return f"Saved {out['key']} {out['name']}" + (f", deadline {out['deadline']}" if out["deadline"] else "") + "."


@mcp.tool(annotations=WRITE, structured_output=False)
async def lock_run(ctx: Context, run: RunRef = None, project: OptionalProject = None) -> str:
    """Lock a finished test run so its results can't change."""
    api = Api.from_ctx(ctx)
    r = await resolve.run(api, run, project)
    out = await api.post(f"/runs/{r['id']}/lock", {})
    return f"Locked {out['key']} {out['name']}."


@mcp.tool(annotations=WRITE, structured_output=False)
async def unlock_run(ctx: Context, run: RunRef = None, project: OptionalProject = None) -> str:
    """Unlock a locked test run so results can be recorded again."""
    api = Api.from_ctx(ctx)
    r = await resolve.run(api, run, project)
    out = await api.post(f"/runs/{r['id']}/unlock", {})
    return f"Unlocked {out['key']} {out['name']}."


@mcp.tool(annotations=WRITE, structured_output=False)
async def change_run_selection(
    ctx: Context,
    run: RunRef = None,
    project: OptionalProject = None,
    add_case_keys: CaseKeyList = None,
    remove_case_keys: CaseKeyList = None,
    refresh_versions: Annotated[
        bool, Field(description="Move untested cases to the latest version of each test case")
    ] = False,
) -> str:
    """Add test cases to a run or remove them. Cases that already have results can't be removed.
    Untested cases always move to the latest version of their test case."""
    api = Api.from_ctx(ctx)
    r = await resolve.run(api, run, project)
    if not (add_case_keys or remove_case_keys or refresh_versions):
        raise ToolError("Give cases to add or remove, or set refresh_versions.")
    current = await _all_run_cases(api, r["id"])
    ids = [rc["case_id"] for rc in current]
    by_key = {rc["key"].upper(): rc["case_id"] for rc in current}
    for k in remove_case_keys or []:
        cid = by_key.get(k.strip().upper())
        if cid is None:
            raise ToolError(f"{k} isn't in {r['key']}.")
        ids.remove(cid)
    for k in add_case_keys or []:
        c = await resolve.case(api, k)
        if c["project_id"] != r["project_id"]:
            raise ToolError(f"{k} is in another project.")
        if c["id"] not in ids:
            ids.append(c["id"])
    if not ids:
        raise ToolError("A run needs at least one test case.")
    if add_case_keys or remove_case_keys:
        selection: dict[str, Any] = {"mode": "manual", "case_ids": ids}
    else:  # only refresh: keep the run's own selection
        selection = {"mode": r["selection_mode"], "filter": r["selection_filter"] or {}, "case_ids": ids}
    out = await api.post(f"/runs/{r['id']}/selection", selection)
    return f"{out['key']} {out['name']} now has {out['total']} test case{'' if out['total'] == 1 else 's'}."


@mcp.tool(annotations=WRITE, structured_output=False)
async def add_results_bulk(
    status: Annotated[str, Field(description="Result status name, e.g. Passed")],
    ctx: Context,
    run: RunRef = None,
    project: OptionalProject = None,
    case_keys: CaseKeyList = None,
    where_status: Annotated[
        str | None, Field(description="Instead of case keys: every case whose current status is this, e.g. Untested")
    ] = None,
    comment: str = "",
    time_spent_min: Annotated[int | None, Field(ge=0, le=100_000)] = None,
) -> str:
    """Record the same result for many cases in a run at once."""
    api = Api.from_ctx(ctx)
    r = await resolve.run(api, run, project)
    if case_keys:
        ids = [(await resolve.run_case(api, r["id"], k))["id"] for k in case_keys]
    elif where_status:
        sid = await resolve.status_id(api, where_status)
        ids = [rc["id"] for rc in await _all_run_cases(api, r["id"]) if rc["status_id"] == sid]
    else:
        raise ToolError("Give case keys, or where_status to pick cases by their current status.")
    if not ids:
        raise ToolError("No test cases match.")
    body: dict[str, Any] = {"run_case_ids": ids, "status_id": await resolve.status_id(api, status), "comment": comment}
    if time_spent_min is not None:
        body["time_spent_min"] = time_spent_min
    out = await api.post(f"/runs/{r['id']}/results/bulk", body)
    return f"Recorded {await api.status_name(body['status_id'])} for {out['count']} test case{'' if out['count'] == 1 else 's'} in {r['key']}."


@mcp.tool(annotations=WRITE, structured_output=False)
async def edit_result(
    case_key: Annotated[str, Field(description="Test case key, like MM-12")],
    ctx: Context,
    run: RunRef = None,
    project: OptionalProject = None,
    status: str | None = None,
    comment: str | None = None,
    time_spent_min: Annotated[int | None, Field(ge=0, le=100_000)] = None,
) -> str:
    """Change your latest result for a case in a run (its status, comment or time). Only your own results."""
    api = Api.from_ctx(ctx)
    if not run and not project:
        project = case_key.split("-", 1)[0]
    r = await resolve.run(api, run, project)
    rc = await resolve.run_case(api, r["id"], case_key)
    mine = [x for x in (await api.get(f"/run-cases/{rc['id']}"))["results"] if x["can_edit"]]
    if not mine:
        raise ToolError(f"You have no result for {rc['key']} in {r['key']} that you can edit.")
    latest = max(mine, key=lambda x: x["created_at"])
    body: dict[str, Any] = {}
    if status:
        body["status_id"] = await resolve.status_id(api, status)
    if comment is not None:
        body["comment"] = comment
    if time_spent_min is not None:
        body["time_spent_min"] = time_spent_min
    if not body:
        raise ToolError("Nothing to change: give a status, comment or time.")
    await api.patch(f"/results/{latest['id']}", body)
    return f"Updated your result for {rc['key']} in {r['key']}."


@mcp.tool(annotations=DELETE, structured_output=False)
async def delete_run(ctx: Context, run: Annotated[str, Field(description="Run key, like MM-R3, or name")], project: OptionalProject = None) -> str:
    """Move a test run, with its results, to the recycle bin. An admin can restore it."""
    api = Api.from_ctx(ctx)
    r = await resolve.run(api, run, project)
    await api.request("DELETE", f"/runs/{r['id']}")
    return f"Moved {r['key']} {r['name']} to the recycle bin."
