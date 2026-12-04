"""MCP read tools: projects, cases, runs, issues, requirements, my work."""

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


@mcp.tool(annotations=READ, structured_output=False)
async def search(
    query: Annotated[str, Field(min_length=2, max_length=200, description="Words, a key (MM-12, MM-R3) or an ID")],
    ctx: Context,
    limit: Annotated[int, Field(ge=1, le=20)] = 10,
) -> str:
    """Find test cases, runs, plans, issues, requirements and projects across every project you can
    see, by words in their title or name, by key, or by External ID / Automation ID / user story."""
    api = Api.from_ctx(ctx)
    out = await api.get("/search", q=query, limit=limit)
    if not out["groups"]:
        return f'Nothing matches "{query}".'
    return dump({g["kind"]: [f"{i['key']} {i['title']}" for i in g["items"]] for g in out["groups"]})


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
    if "dashboard.view" in perms(proj):
        d = await api.get(f"/projects/{proj['id']}/dashboard", days=30)
        out["last_30_days"] = d["tiles"]
        out["results_by_status"] = await counts(api, d["status_breakdown"])
        out["failure_rate_by_suite"] = [
            {"suite": s["suite_name"], "failed": s["failed"], "total": s["total"], "rate_percent": s["rate"]}
            for s in d["failure_by_suite"]
        ]
        out["workload"] = d["workload"]
    if "test_run.view" in perms(proj):
        runs = await api.get(f"/projects/{proj['id']}/runs")
        out["active_runs"] = [await run_brief(api, r) for r in runs if not r["is_locked"]][:20]
    return dump(out)


@mcp.tool(annotations=READ, structured_output=False)
async def search_cases(
    project: ProjectRef,
    ctx: Context,
    query: Annotated[str | None, Field(description="Words in the title, or a case key")] = None,
    suite: Annotated[str | None, Field(description="Only this suite (name)")] = None,
    priority: Priority | None = None,
    automated: Annotated[bool | None, Field(description="Only automated (true) or manual (false) cases")] = None,
    limit: Annotated[int, Field(ge=1, le=200)] = 50,
) -> str:
    """Search the test cases of a project's repository."""
    api = Api.from_ctx(ctx)
    proj = await resolve.project(api, project)
    all_suites = await resolve.suites(api, proj["id"])
    suite_id = resolve.suite_in(all_suites, suite)["id"] if suite else None
    page = await api.get(
        f"/projects/{proj['id']}/cases", q=query, suite_id=suite_id, priority=priority, automated=automated, limit=limit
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
                    "automated": c["is_automated"],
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
            "automated": d["is_automated"],
            "user_story": d["user_story"],
            "custom_fields": await resolve.readable_values(api, c["project_id"], d.get("custom_values") or {}),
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
    return dump([await run_brief(api, r) for r in runs if not (active_only and r["is_locked"])])


@mcp.tool(annotations=READ, structured_output=False)
async def run_status(ctx: Context, run: RunRef = None, project: OptionalProject = None) -> str:
    """Progress of one test run: status counts, who has what, sections, failure rate by suite and latest results."""
    api = Api.from_ctx(ctx)
    r = await resolve.run(api, run, project)
    d = await api.get(f"/runs/{r['id']}/dashboard")
    return dump(
        {
            "run": await run_brief(api, d["run"]),
            "description": (d.get("details") or {}).get("description"),
            "selection": (d.get("details") or {}).get("selection_summary"),
            "workload": [
                {"person": w["name"], "cases": w["cases"], "completed": w["completed"]} for w in d["workload"]
            ],
            "sections": [
                {
                    "section": f"{s['suite_name']} / {s['section_name']}",
                    "total": s["total"],
                    "statuses": await counts(api, s["counts"]),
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
            "cases": [await run_case_brief(api, rc) for rc in page["items"]],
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
        item = await run_case_brief(api, rc)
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
            "run": await run_brief(api, r),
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
