"""TestHub's MCP server: lets Claude read and change TestHub as the person whose API token it uses.

Mounted at /api/mcp (streamable HTTP, stateless, JSON responses). Every tool calls the REST API
in-process with the caller's token (see client.py), so roles, rules and the audit log all apply.
There are no delete tools.
"""

import json
from contextlib import asynccontextmanager
from datetime import date
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import Field

from app.mcp import resolve
from app.mcp.client import Api

INSTRUCTIONS = """TestHub is a test case management app. You act as the person who owns the API token,
with exactly their permissions.

Keys: projects have short keys (MM). Test cases are MM-12, test runs MM-R3, issues MM-I3,
requirements MM-Q4, test plans MM-P2. Projects, runs and people can also be named ("Matter Manager",
"Sprint 4", "Tess" or an email). If a name matches more than one thing the tool lists the options:
ask the user which one rather than guessing.

Result statuses are named (Passed, Failed, Blocked, Retest, Untested by default; an organisation can
rename them): call list_statuses if unsure. "The last run" of a project is its most recently created run.
Write tools change real data and are recorded in TestHub's audit log under the token owner's name."""

mcp = MCPServer(name="TestHub", instructions=INSTRUCTIONS, version="0.1.0")

READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False)

Priority = Literal["critical", "high", "medium", "low"]
ProjectRef = Annotated[str, Field(description="Project key (MM) or name")]
RunRef = Annotated[
    str | None,
    Field(description="Run key (MM-R3) or name; leave empty for the project's latest run"),
]
OptionalProject = Annotated[str | None, Field(description="Project key or name, needed when the run is given by name")]


def dump(data: Any) -> str:
    return json.dumps(data, indent=1, ensure_ascii=False, default=str)


async def _counts(api: Api, counts: list[dict]) -> dict[str, int]:
    out = {}
    for c in counts:
        if c["count"]:
            out[await api.status_name(c["status_id"])] = c["count"]
    return out


async def _run_brief(api: Api, r: dict) -> dict:
    return {
        "key": r["key"],
        "name": r["name"],
        "created_at": r["created_at"],
        "deadline": r["deadline"],
        "locked": r["is_locked"],
        "plan": r.get("plan_key"),
        "cases": r["total"],
        "completed": r["completed"],
        "percent_complete": r["percent_complete"],
        "statuses": await _counts(api, r["counts"]),
    }


async def _run_case_brief(api: Api, rc: dict) -> dict:
    return {
        "key": rc["key"],
        "title": rc["title"],
        "section": f"{rc['suite_name']} / {rc['section_name']}",
        "priority": rc["priority"],
        "status": await api.status_name(rc["status_id"]),
        "assignee": rc["assignee_name"],
        "last_result_at": rc["last_result_at"],
    }


def _perms(project: dict) -> set[str]:
    return set(project.get("my_permissions", []))


# ================================================================== read tools
@mcp.tool(annotations=READ, structured_output=False)
async def list_projects(ctx: Context) -> str:
    """List the projects you are a member of, with their keys."""
    api = Api.from_ctx(ctx)
    projects = await api.get("/projects")
    return dump(
        [
            {"key": p["key"], "name": p["name"], "description": p["description"], "members": p["member_count"]}
            for p in projects
        ]
    )


@mcp.tool(annotations=READ, structured_output=False)
async def project_summary(project: ProjectRef, ctx: Context) -> str:
    """Overview of a project: active runs, completion, pass rate, open issues and the last 30 days of results."""
    api = Api.from_ctx(ctx)
    proj = await resolve.project(api, project)
    out: dict[str, Any] = {"project": f"{proj['name']} ({proj['key']})"}
    if "dashboard.view" in _perms(proj):
        d = await api.get(f"/projects/{proj['id']}/dashboard", days=30)
        out["last_30_days"] = d["tiles"]
        out["results_by_status"] = await _counts(api, d["status_breakdown"])
        out["failure_rate_by_suite"] = [
            {"suite": s["suite_name"], "failed": s["failed"], "total": s["total"], "rate_percent": s["rate"]}
            for s in d["failure_by_suite"]
        ]
        out["workload"] = d["workload"]
    if "test_run.view" in _perms(proj):
        runs = await api.get(f"/projects/{proj['id']}/runs")
        out["active_runs"] = [await _run_brief(api, r) for r in runs if not r["is_locked"]][:20]
    return dump(out)


@mcp.tool(annotations=READ, structured_output=False)
async def search_cases(
    project: ProjectRef,
    ctx: Context,
    query: Annotated[str | None, Field(description="Words in the title, or a case key")] = None,
    suite: Annotated[str | None, Field(description="Only this suite (name)")] = None,
    priority: Priority | None = None,
    limit: Annotated[int, Field(ge=1, le=200)] = 50,
) -> str:
    """Search the test cases of a project's repository."""
    api = Api.from_ctx(ctx)
    proj = await resolve.project(api, project)
    all_suites = await resolve.suites(api, proj["id"])
    suite_id = resolve.suite_in(all_suites, suite)["id"] if suite else None
    page = await api.get(
        f"/projects/{proj['id']}/cases", q=query, suite_id=suite_id, priority=priority, limit=limit
    )
    sections = {s["id"]: f"{su['name']} / {s['name']}" for su in all_suites for s in su.get("sections", [])}
    return dump(
        {
            "total": page["total"],
            "shown": len(page["items"]),
            "cases": [
                {
                    "key": c["key"],
                    "title": c["title"],
                    "section": sections.get(c["section_id"]),
                    "priority": c["priority"],
                    "type": c["type_name"],
                    "latest_results": [await api.status_name(s) for s in c["trend"]],
                }
                for c in page["items"]
            ],
        }
    )


@mcp.tool(annotations=READ, structured_output=False)
async def get_case(key: Annotated[str, Field(description="Test case key, like MM-12")], ctx: Context) -> str:
    """A test case in full: preconditions, steps, expected results, references and linked requirements."""
    api = Api.from_ctx(ctx)
    c = await resolve.case(api, key)
    d = await api.get(f"/cases/{c['id']}")
    return dump(
        {
            "key": d["key"],
            "title": d["title"],
            "priority": d["priority"],
            "type": d["type_name"],
            "estimate_minutes": d["estimate_minutes"],
            "version": d["version_no"],
            "preconditions": d["preconditions"],
            "steps": d["steps"],
            "references": d["references"],
            "requirements": [f"{r['key']} {r['name']}" for r in d["requirements"]],
            "external_id": d["external_id"],
            "automation_id": d["automation_id"],
            "created_by": d["created_by_name"],
            "updated_by": d["updated_by_name"],
            "updated_at": d["updated_at"],
        }
    )


@mcp.tool(annotations=READ, structured_output=False)
async def list_runs(
    project: ProjectRef,
    ctx: Context,
    active_only: Annotated[bool, Field(description="Leave out locked (finished) runs")] = False,
) -> str:
    """List a project's test runs, newest first, with progress and status counts."""
    api = Api.from_ctx(ctx)
    proj = await resolve.project(api, project)
    runs = sorted(await api.get(f"/projects/{proj['id']}/runs"), key=lambda r: r["created_at"], reverse=True)
    return dump([await _run_brief(api, r) for r in runs if not (active_only and r["is_locked"])])


@mcp.tool(annotations=READ, structured_output=False)
async def run_status(ctx: Context, run: RunRef = None, project: OptionalProject = None) -> str:
    """Progress of one test run: status counts, who has what, sections, failure rate by suite and latest results."""
    api = Api.from_ctx(ctx)
    r = await resolve.run(api, run, project)
    d = await api.get(f"/runs/{r['id']}/dashboard")
    return dump(
        {
            "run": await _run_brief(api, d["run"]),
            "description": (d.get("details") or {}).get("description"),
            "selection": (d.get("details") or {}).get("selection_summary"),
            "workload": [
                {"person": w["name"], "cases": w["cases"], "completed": w["completed"]} for w in d["workload"]
            ],
            "sections": [
                {
                    "section": f"{s['suite_name']} / {s['section_name']}",
                    "total": s["total"],
                    "statuses": await _counts(api, s["counts"]),
                }
                for s in d["breakdown_by_section"]
            ],
            "failure_rate_by_suite": [
                {"suite": s["suite_name"], "failed": s["failed"], "total": s["total"], "rate_percent": s["rate"]}
                for s in d["failure_by_suite"]
            ],
            "recent_results": [
                {
                    "case": f"{x['case_key']} {x['title']}",
                    "status": await api.status_name(x["status_id"]),
                    "by": x["by_name"],
                    "at": x["at"],
                }
                for x in d["recent_results"]
            ],
        }
    )


@mcp.tool(annotations=READ, structured_output=False)
async def run_cases(
    ctx: Context,
    run: RunRef = None,
    project: OptionalProject = None,
    status: Annotated[str | None, Field(description="Only cases with this status, e.g. Failed")] = None,
    assignee: Annotated[str | None, Field(description="Only this person's cases (name, email, 'me' or 'nobody')")] = None,
    limit: Annotated[int, Field(ge=1, le=500)] = 100,
) -> str:
    """The test cases in a run with their current status and assignee."""
    api = Api.from_ctx(ctx)
    r = await resolve.run(api, run, project)
    params: dict[str, Any] = {"limit": limit}
    if status:
        params["status_id"] = await resolve.status_id(api, status)
    if assignee:
        params["assignee_id"] = (
            "none" if assignee.strip().lower() in ("nobody", "none", "unassigned") else (await resolve.person(api, assignee))["id"]
        )
    page = await api.get(f"/runs/{r['id']}/cases", **params)
    return dump(
        {
            "run": f"{r['key']} {r['name']}",
            "total": page["total"],
            "shown": len(page["items"]),
            "cases": [await _run_case_brief(api, rc) for rc in page["items"]],
        }
    )


@mcp.tool(annotations=READ, structured_output=False)
async def failures(ctx: Context, project: OptionalProject = None, run: RunRef = None) -> str:
    """What failed in a test run (the project's latest run by default): each failed case with the tester's
    comment and any linked issues."""
    api = Api.from_ctx(ctx)
    r = await resolve.run(api, run, project)
    failed_id = await resolve.status_id(api, "failed")
    page = await api.get(f"/runs/{r['id']}/cases", status_id=failed_id, limit=100)
    cases = []
    for rc in page["items"]:
        item = await _run_case_brief(api, rc)
        if len(cases) < 30:  # details for the first 30
            detail = await api.get(f"/run-cases/{rc['id']}")
            latest = detail["results"][0] if detail["results"] else None
            if latest:
                item["comment"] = latest["comment"]
                item["recorded_by"] = latest["created_by_name"]
                item["issues"] = [f"{i['key']} {i['title']} ({i['status']})" for i in latest.get("issues", [])]
        cases.append(item)
    return dump(
        {
            "run": await _run_brief(api, r),
            "failed": page["total"],
            "cases": cases,
        }
    )


@mcp.tool(annotations=READ, structured_output=False)
async def list_issues(
    project: ProjectRef,
    ctx: Context,
    status: Annotated[
        list[Literal["new", "in_progress", "resolved", "blocked", "closed"]] | None,
        Field(description="Only these statuses; default all"),
    ] = None,
    assignee: Annotated[str | None, Field(description="Name, email, 'me' or 'nobody'")] = None,
    query: Annotated[str | None, Field(description="Words in the title or description, or an issue key")] = None,
    limit: Annotated[int, Field(ge=1, le=200)] = 50,
) -> str:
    """List a project's issues (bugs found while testing)."""
    api = Api.from_ctx(ctx)
    proj = await resolve.project(api, project)
    params: dict[str, Any] = {"limit": limit, "q": query}
    if status:
        params["status"] = status
    if assignee:
        params["assignee_id"] = (
            "none" if assignee.strip().lower() in ("nobody", "none", "unassigned") else (await resolve.person(api, assignee))["id"]
        )
    page = await api.get(f"/projects/{proj['id']}/issues", **params)
    return dump(
        {
            "total": page["total"],
            "issues": [
                {
                    "key": i["key"],
                    "title": i["title"],
                    "status": i["status"],
                    "priority": i["priority"],
                    "assignee": i["assignee_name"],
                    "reporter": i["reporter_name"],
                    "due": i["due_date"],
                    "linked_results": i["result_count"],
                }
                for i in page["items"]
            ],
        }
    )


@mcp.tool(annotations=READ, structured_output=False)
async def get_issue(key: Annotated[str, Field(description="Issue key, like MM-I3")], ctx: Context) -> str:
    """An issue in full, with the test results it is linked to and its history."""
    api = Api.from_ctx(ctx)
    i = await resolve.issue(api, key)
    d = await api.get(f"/issues/{i['id']}")
    return dump(
        {
            "key": d["key"],
            "title": d["title"],
            "status": d["status"],
            "priority": d["priority"],
            "assignee": d["assignee_name"],
            "reporter": d["reporter_name"],
            "due": d["due_date"],
            "description": d["description"],
            "linked_results": [
                {
                    "run": f"{x['run_key']} {x['run_name']}",
                    "case": f"{x['case_key']} {x['case_title']}",
                    "status": await api.status_name(x["status_id"]),
                    "by": x["created_by_name"],
                    "at": x["created_at"],
                }
                for x in d["results"]
            ],
            "history": [{"what": e["kind"], "by": e["actor_name"], "at": e["created_at"], **e["data"]} for e in d["events"]],
        }
    )


@mcp.tool(annotations=READ, structured_output=False)
async def list_requirements(
    project: ProjectRef,
    ctx: Context,
    query: Annotated[str | None, Field(description="Words in the name, or a requirement key")] = None,
) -> str:
    """List a project's requirements with their test coverage status."""
    api = Api.from_ctx(ctx)
    proj = await resolve.project(api, project)
    rows = await api.get(f"/projects/{proj['id']}/requirements", q=query)
    return dump(
        [
            {
                "key": r["key"],
                "name": r["name"],
                "status": r["status"],
                "cases": r["case_count"],
                "tags": r["tags"],
                "external_id": r["external_id"],
            }
            for r in rows
        ]
    )


@mcp.tool(annotations=READ, structured_output=False)
async def get_requirement(key: Annotated[str, Field(description="Requirement key, like MM-Q4")], ctx: Context) -> str:
    """A requirement with the test cases that cover it and each case's latest result."""
    api = Api.from_ctx(ctx)
    r = await resolve.requirement(api, key)
    d = await api.get(f"/requirements/{r['id']}")
    return dump(
        {
            "key": d["key"],
            "name": d["name"],
            "status": d["status"],
            "description": d["description"],
            "tags": d["tags"],
            "external_id": d["external_id"],
            "cases": [
                {
                    "key": c["key"],
                    "title": c["title"],
                    "priority": c["priority"],
                    "latest_result": await api.status_name(c["status_id"]) if c["status_id"] else "Not run",
                    "linked": "directly" if c["via"] == "link" else "named in the case's references",
                }
                for c in d["cases"]
            ],
        }
    )


@mcp.tool(annotations=READ, structured_output=False)
async def my_work(ctx: Context) -> str:
    """Your assigned work across projects: runs with cases assigned to you and the cases still to test."""
    api = Api.from_ctx(ctx)
    w = await api.get("/me/work")
    return dump(
        {
            "runs": [
                {
                    "run": f"{r['key']} {r['name']}",
                    "project": r["project_name"],
                    "deadline": r["deadline"],
                    "my_cases": r["my_total"],
                    "my_completed": r["my_completed"],
                }
                for r in w["runs"]
            ],
            "to_test": [
                {
                    "case": f"{q['key']} {q['title']}",
                    "run": f"{q['run_key']} {q['run_name']}",
                    "priority": q["priority"],
                    "status": await api.status_name(q["status_id"]),
                    "deadline": q["deadline"],
                }
                for q in w["queue"]
            ],
        }
    )


@mcp.tool(annotations=READ, structured_output=False)
async def list_statuses(ctx: Context) -> str:
    """The result statuses used in this organisation, in display order. Final statuses count as completed."""
    api = Api.from_ctx(ctx)
    statuses = sorted((await api.statuses()).values(), key=lambda s: s["position"])
    return dump([{"name": s["name"], "final": s["is_final"]} for s in statuses])


# ================================================================== write tools
StepsArg = Annotated[
    list[dict[str, str]] | None,
    Field(description='Steps as [{"instruction": "...", "expected": "..."}]'),
]


@mcp.tool(annotations=WRITE, structured_output=False)
async def create_case(
    project: ProjectRef,
    suite: Annotated[str, Field(description="Suite name")],
    title: Annotated[str, Field(max_length=500)],
    ctx: Context,
    section: Annotated[str | None, Field(description="Section name; can be left out when the suite has one section")] = None,
    preconditions: str = "",
    steps: StepsArg = None,
    priority: Priority = "medium",
    references: Annotated[list[str] | None, Field(description="Requirement keys or ticket ids")] = None,
) -> str:
    """Create a test case in a project's repository."""
    api = Api.from_ctx(ctx)
    proj = await resolve.project(api, project)
    s = resolve.suite_in(await resolve.suites(api, proj["id"]), suite)
    sec = resolve.section_in(s, section)
    body = {
        "section_id": sec["id"],
        "title": title,
        "preconditions": preconditions,
        "steps": [{"instruction": x.get("instruction", ""), "expected": x.get("expected", "")} for x in steps or []],
        "priority": priority,
        "references": references or [],
    }
    c = await api.post(f"/projects/{proj['id']}/cases", body)
    return f"Created {c['key']} {c['title']} in {s['name']} / {sec['name']}."


@mcp.tool(annotations=WRITE, structured_output=False)
async def update_case(
    key: Annotated[str, Field(description="Test case key, like MM-12")],
    ctx: Context,
    title: str | None = None,
    priority: Priority | None = None,
    preconditions: str | None = None,
    steps: Annotated[
        list[dict[str, str]] | None,
        Field(description='Replaces every step: [{"instruction": "...", "expected": "..."}]'),
    ] = None,
) -> str:
    """Edit a test case. Only the fields you give change; each save creates a new version of the case."""
    api = Api.from_ctx(ctx)
    c = await resolve.case(api, key)
    body: dict[str, Any] = {"version_no": c["version_no"]}
    if title is not None:
        body["title"] = title
    if priority is not None:
        body["priority"] = priority
    if preconditions is not None:
        body["preconditions"] = preconditions
    if steps is not None:
        body["steps"] = [{"instruction": x.get("instruction", ""), "expected": x.get("expected", "")} for x in steps]
    if len(body) == 1:
        raise ToolError("Nothing to change: give a title, priority, preconditions or steps.")
    d = await api.patch(f"/cases/{c['id']}", body)
    return f"Saved {d['key']} {d['title']} as version {d['version_no']}."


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
        challenge = [(b"www-authenticate", b"Bearer")]
        if not auth.lower().startswith("bearer "):
            for msg in _plain(401, "Send a TestHub API token: Authorization: Bearer <token>", challenge):
                await send(msg)
            return
        try:
            await Api(auth).get("/me")
        except ToolError as e:
            text = str(e)
            code = 429 if text.startswith("Too many") else 401
            for msg in _plain(code, text if code == 429 else "This API token isn't valid (revoked, expired or mistyped)", challenge):
                await send(msg)
            return
        if self._manager is None:
            for msg in _plain(503, "The MCP server is starting; try again"):
                await send(msg)
            return
        await self._manager.handle_request(scope, receive, send)


endpoint = McpEndpoint()
