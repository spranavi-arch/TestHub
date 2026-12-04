"""MCP tools for the test case repository: suites, sections and cases."""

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


CaseKeys = Annotated[list[str], Field(min_length=1, max_length=1000, description="Test case keys, like MM-12")]
SectionRef = Annotated[str, Field(description="Section as 'Suite / Section', or just the section name if it is unique")]
CustomFields = Annotated[
    dict[str, Any] | None,
    Field(description='Custom field values by field name, e.g. {"Browser": "Chrome"}; null clears a field'),
]


async def _cases_in_one_project(api: Api, keys: list[str]) -> tuple[dict, list[dict]]:
    cases = [await resolve.case(api, k) for k in keys]
    projects = {c["project_id"] for c in cases}
    if len(projects) > 1:
        raise ToolError("All the test cases must be in the same project.")
    proj = await resolve.project_for_key(api, cases[0]["project_key"])
    return proj, cases


async def _case_fields(api: Api, proj: dict, case_type: str | None, custom_fields: dict | None, base: dict | None = None):
    body: dict[str, Any] = {}
    if case_type is not None:
        body["type_id"] = await resolve.case_type_id(api, case_type) if case_type else None
    if custom_fields:
        values = dict(base or {})
        values.update(await resolve.custom_values(api, proj["id"], custom_fields))
        body["custom_values"] = {k: v for k, v in values.items() if v is not None}
    return body


# ------------------------------------------------------------------ suites and sections
@mcp.tool(annotations=READ, structured_output=False)
async def list_suites(project: ProjectRef, ctx: Context) -> str:
    """The suites of a project's repository with their sections and case counts."""
    api = Api.from_ctx(ctx)
    proj = await resolve.project(api, project)
    return dump(
        [
            {
                "suite": s["name"],
                "description": s["description"],
                "cases": s["case_count"],
                "sections": [{"name": x["name"], "cases": x["case_count"]} for x in s.get("sections", [])],
            }
            for s in await resolve.suites(api, proj["id"])
        ]
    )


@mcp.tool(annotations=WRITE, structured_output=False)
async def create_suite(
    project: ProjectRef,
    name: Annotated[str, Field(max_length=200)],
    ctx: Context,
    description: str = "",
    sections: Annotated[list[str] | None, Field(description="Sections to create in the new suite")] = None,
) -> str:
    """Create a test suite (a top-level folder of test cases), optionally with sections."""
    api = Api.from_ctx(ctx)
    proj = await resolve.project(api, project)
    suite = await api.post(f"/projects/{proj['id']}/suites", {"name": name, "description": description})
    made = [(await api.post(f"/suites/{suite['id']}/sections", {"name": s}))["name"] for s in sections or []]
    return f"Created suite {suite['name']} in {proj['name']}" + (f" with sections: {', '.join(made)}." if made else ".")


@mcp.tool(annotations=WRITE, structured_output=False)
async def update_suite(
    project: ProjectRef,
    suite: Annotated[str, Field(description="Current suite name")],
    ctx: Context,
    new_name: str | None = None,
    description: str | None = None,
) -> str:
    """Rename a suite or change its description."""
    api = Api.from_ctx(ctx)
    proj = await resolve.project(api, project)
    s = resolve.suite_in(await resolve.suites(api, proj["id"]), suite)
    body = {k: v for k, v in {"name": new_name, "description": description}.items() if v is not None}
    if not body:
        raise ToolError("Nothing to change: give a new name or a description.")
    out = await api.patch(f"/suites/{s['id']}", body)
    return f"Saved suite {out['name']}."


@mcp.tool(annotations=WRITE, structured_output=False)
async def create_section(
    project: ProjectRef,
    suite: Annotated[str, Field(description="Suite name")],
    name: Annotated[str, Field(max_length=200)],
    ctx: Context,
    description: str = "",
) -> str:
    """Create a section (a folder inside a suite)."""
    api = Api.from_ctx(ctx)
    proj = await resolve.project(api, project)
    s = resolve.suite_in(await resolve.suites(api, proj["id"]), suite)
    sec = await api.post(f"/suites/{s['id']}/sections", {"name": name, "description": description})
    return f"Created section {s['name']} / {sec['name']}."


@mcp.tool(annotations=WRITE, structured_output=False)
async def update_section(
    project: ProjectRef,
    section: SectionRef,
    ctx: Context,
    new_name: str | None = None,
    description: str | None = None,
    move_to_suite: Annotated[str | None, Field(description="Move the section, with its cases, to this suite")] = None,
) -> str:
    """Rename a section, change its description, or move it to another suite."""
    api = Api.from_ctx(ctx)
    proj = await resolve.project(api, project)
    all_suites = await resolve.suites(api, proj["id"])
    sec = resolve.section_anywhere(all_suites, section)
    body: dict[str, Any] = {k: v for k, v in {"name": new_name, "description": description}.items() if v is not None}
    if move_to_suite:
        body["suite_id"] = resolve.suite_in(all_suites, move_to_suite)["id"]
    if not body:
        raise ToolError("Nothing to change: give a new name, a description or a suite to move to.")
    out = await api.patch(f"/sections/{sec['id']}", body)
    suite_name = next(s["name"] for s in all_suites if s["id"] == out["suite_id"])
    return f"Saved section {suite_name} / {out['name']}."


@mcp.tool(annotations=DELETE, structured_output=False)
async def delete_suite(project: ProjectRef, suite: Annotated[str, Field(description="Suite name")], ctx: Context) -> str:
    """Move a suite, with all its sections and test cases, to the recycle bin. An admin can restore it."""
    api = Api.from_ctx(ctx)
    proj = await resolve.project(api, project)
    s = resolve.suite_in(await resolve.suites(api, proj["id"]), suite)
    await api.request("DELETE", f"/suites/{s['id']}")
    return f"Moved suite {s['name']} ({s['case_count']} test cases) to the recycle bin."


@mcp.tool(annotations=DELETE, structured_output=False)
async def delete_section(project: ProjectRef, section: SectionRef, ctx: Context) -> str:
    """Move a section, with its test cases, to the recycle bin. An admin can restore it."""
    api = Api.from_ctx(ctx)
    proj = await resolve.project(api, project)
    suite, sec = await resolve.section_ref(api, proj["id"], section)
    await api.request("DELETE", f"/sections/{sec['id']}")
    return f"Moved section {suite['name']} / {sec['name']} ({sec['case_count']} test cases) to the recycle bin."


# ------------------------------------------------------------------ cases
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
    case_type: Annotated[str | None, Field(description="Case type name, e.g. Functional")] = None,
    estimate_minutes: Annotated[int | None, Field(ge=0, le=100_000)] = None,
    custom_fields: CustomFields = None,
    references: Annotated[list[str] | None, Field(description="Requirement keys or ticket ids")] = None,
    external_id: str | None = None,
    automation_id: str | None = None,
    automated: Annotated[bool | None, Field(description="Whether the case is automated")] = None,
    user_story: Annotated[str | None, Field(description="User story it covers: a ticket id like JIRA-123, or a link")] = None,
) -> str:
    """Create a test case in a project's repository."""
    api = Api.from_ctx(ctx)
    proj = await resolve.project(api, project)
    s = resolve.suite_in(await resolve.suites(api, proj["id"]), suite)
    sec = resolve.section_in(s, section)
    body: dict[str, Any] = {
        "section_id": sec["id"],
        "title": title,
        "preconditions": preconditions,
        "steps": steps_body(steps),
        "priority": priority,
        "references": references or [],
        "external_id": external_id,
        "automation_id": automation_id,
        "is_automated": bool(automated),
        "user_story": user_story,
    }
    if estimate_minutes is not None:
        body["estimate_minutes"] = estimate_minutes
    body |= await _case_fields(api, proj, case_type, custom_fields)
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
    case_type: Annotated[str | None, Field(description="Case type name; empty string clears it")] = None,
    estimate_minutes: Annotated[int | None, Field(ge=0, le=100_000)] = None,
    custom_fields: CustomFields = None,
    references: Annotated[list[str] | None, Field(description="Replaces the references")] = None,
    external_id: str | None = None,
    automation_id: str | None = None,
    automated: Annotated[bool | None, Field(description="Whether the case is automated")] = None,
    user_story: Annotated[str | None, Field(description="Ticket id or link; empty string clears it")] = None,
    move_to_section: Annotated[str | None, Field(description="'Suite / Section' to move the case to")] = None,
) -> str:
    """Edit a test case. Only the fields you give change. Content changes create a new version of the case;
    ids, references, Automated and User story don't."""
    api = Api.from_ctx(ctx)
    c = await resolve.case(api, key)
    proj = await resolve.project_for_key(api, c["project_key"])
    detail = await api.get(f"/cases/{c['id']}")
    body: dict[str, Any] = {"version_no": detail["version_no"]}
    for name, value in (
        ("title", title), ("priority", priority), ("preconditions", preconditions),
        ("estimate_minutes", estimate_minutes), ("references", references),
        ("external_id", external_id), ("automation_id", automation_id),
        ("is_automated", automated), ("user_story", user_story),
    ):
        if value is not None:
            body[name] = value
    if steps is not None:
        body["steps"] = steps_body(steps)
    if move_to_section:
        body["section_id"] = (await resolve.section_ref(api, proj["id"], move_to_section))[1]["id"]
    body |= await _case_fields(api, proj, case_type, custom_fields, base=detail["custom_values"])
    if len(body) == 1:
        raise ToolError("Nothing to change.")
    d = await api.patch(f"/cases/{c['id']}", body)
    if d["version_no"] == detail["version_no"]:
        return f"Saved {d['key']} {d['title']} (still version {d['version_no']})."
    return f"Saved {d['key']} {d['title']} as version {d['version_no']}."


@mcp.tool(annotations=WRITE, structured_output=False)
async def bulk_update_cases(
    case_keys: CaseKeys,
    ctx: Context,
    priority: Priority | None = None,
    case_type: Annotated[str | None, Field(description="Case type name")] = None,
    move_to_section: Annotated[str | None, Field(description="'Suite / Section' to move the cases to")] = None,
    automated: Annotated[bool | None, Field(description="Mark them all automated (true) or manual (false)")] = None,
) -> str:
    """Change the priority, type or Automated flag of many test cases at once, or move them to another section."""
    api = Api.from_ctx(ctx)
    proj, cases = await _cases_in_one_project(api, case_keys)
    ids = [c["id"] for c in cases]
    done = []
    if move_to_section:
        suite, sec = await resolve.section_ref(api, proj["id"], move_to_section)
        await api.post(f"/projects/{proj['id']}/cases/bulk", {"ids": ids, "action": "move", "section_id": sec["id"]})
        done.append(f"moved to {suite['name']} / {sec['name']}")
    if priority or case_type or automated is not None:
        body: dict[str, Any] = {"ids": ids, "action": "update"}
        if automated is not None:
            body["is_automated"] = automated
        if priority:
            body["priority"] = priority
        if case_type:
            body["type_id"] = await resolve.case_type_id(api, case_type)
        await api.post(f"/projects/{proj['id']}/cases/bulk", body)
        changed = ("priority" if priority else "", "type" if case_type else "", "automated" if automated is not None else "")
        done.append("updated " + " and ".join(x for x in changed if x))
    if not done:
        raise ToolError("Nothing to change: give a priority, a case type, automated, or a section to move to.")
    return f"{len(ids)} test case{'' if len(ids) == 1 else 's'} {', '.join(done)}."


@mcp.tool(annotations=DELETE, structured_output=False)
async def delete_cases(case_keys: CaseKeys, ctx: Context) -> str:
    """Move test cases to the recycle bin. An admin can restore them."""
    api = Api.from_ctx(ctx)
    proj, cases = await _cases_in_one_project(api, case_keys)
    await api.post(f"/projects/{proj['id']}/cases/bulk", {"ids": [c["id"] for c in cases], "action": "delete"})
    return f"Moved {', '.join(c['key'] for c in cases)} to the recycle bin."


@mcp.tool(annotations=READ, structured_output=False)
async def case_history(key: Annotated[str, Field(description="Test case key, like MM-12")], ctx: Context) -> str:
    """The saved versions of a test case, newest first."""
    api = Api.from_ctx(ctx)
    c = await resolve.case(api, key)
    versions = await api.get(f"/cases/{c['id']}/versions")
    return dump([{"version": v["version_no"], "title": v["title"], "by": v["created_by_name"], "at": v["created_at"]} for v in versions])
