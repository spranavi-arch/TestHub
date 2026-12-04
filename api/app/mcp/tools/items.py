"""Tools that work on any item by key: get one, or delete several at once (Phase 4D merge)."""

from collections import defaultdict
from typing import Annotated

from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from app.mcp import resolve
from app.mcp.client import Api
from app.mcp.common import DELETE, READ, OptionalProject, mcp
from app.mcp.tools.reads import run_status, show_case, show_issue, show_requirement
from app.mcp.tools.tracking import _plan_label, show_plan


@mcp.tool(annotations=READ, structured_output=False)
async def get(
    key: Annotated[str, Field(description="Any key: a test case (MM-12), run (MM-R3), plan (MM-P2), issue (MM-I3) or requirement (MM-Q4)")],
    ctx: Context,
) -> str:
    """One item in full, by its key. A test case comes with its steps and linked requirements, a run with its
    progress, a plan with its runs, an issue with its linked results and history, a requirement with the
    test cases that cover it. To find a key from a name, use search first."""
    kind = resolve.item_kind(key)
    if kind == "case":
        return await show_case(key, ctx)
    if kind == "run":
        return await run_status(ctx, key)
    if kind == "plan":
        return await show_plan(key, ctx)
    if kind == "issue":
        return await show_issue(key, ctx)
    return await show_requirement(key, ctx)


@mcp.tool(annotations=DELETE, structured_output=False)
async def delete(
    ctx: Context,
    keys: Annotated[
        list[str] | None,
        Field(description="Keys of test cases (MM-12), runs (MM-R3), plans (MM-P2), issues (MM-I3) or requirements (MM-Q4); they can be mixed"),
    ] = None,
    suites: Annotated[list[str] | None, Field(description="Suite names, with all their sections and test cases (needs project)")] = None,
    sections: Annotated[
        list[str] | None, Field(description="Sections as 'Suite / Section', or a unique section name (needs project)")
    ] = None,
    project: OptionalProject = None,
) -> str:
    """Move items to the recycle bin, several at once. An admin can restore them from there.
    Deleting a plan keeps its runs. Each item is reported on its own line; one that fails doesn't stop the rest."""
    api = Api.from_ctx(ctx)
    keys, suites, sections = keys or [], suites or [], sections or []
    if not (keys or suites or sections):
        raise ToolError("Give keys, suites or sections to delete.")
    if (suites or sections) and not project:
        raise ToolError("Give the project the suites and sections are in.")
    lines: list[str] = []
    ok = 0

    async def attempt(fn) -> None:
        nonlocal ok
        try:
            lines.append(await fn())
            ok += 1
        except ToolError as e:
            lines.append(f"Not deleted: {e}")

    # Test cases and issues: one bulk call per project.
    cases_by_project: dict[str, list[dict]] = defaultdict(list)
    issues_by_project: dict[str, list[dict]] = defaultdict(list)
    for key in keys:
        try:
            kind = resolve.item_kind(key)
            if kind == "case":
                c = await resolve.case(api, key)
                cases_by_project[c["project_key"]].append(c)
            elif kind == "issue":
                i = await resolve.issue(api, key)
                issues_by_project[i["key"].rsplit("-", 1)[0]].append(i)
        except ToolError as e:
            lines.append(f"Not deleted: {e}")
    for project_key, cases in cases_by_project.items():
        async def delete_cases(project_key=project_key, cases=cases) -> str:
            proj = await resolve.project_for_key(api, project_key)
            await api.post(f"/projects/{proj['id']}/cases/bulk", {"ids": [c["id"] for c in cases], "action": "delete"})
            return f"Moved {', '.join(c['key'] for c in cases)} to the recycle bin."
        await attempt(delete_cases)
    for project_key, issues in issues_by_project.items():
        async def delete_issues(project_key=project_key, issues=issues) -> str:
            proj = await resolve.project_for_key(api, project_key)
            await api.post(f"/projects/{proj['id']}/issues/bulk", {"ids": [i["id"] for i in issues], "action": "delete"})
            return "Moved " + ", ".join(f"issue {i['key']} {i['title']}" for i in issues) + " to the recycle bin."
        await attempt(delete_issues)

    for key in keys:
        if not resolve.KEY_RE.match(key or ""):
            continue
        kind = resolve.item_kind(key)

        async def one(key=key, kind=kind) -> str:
            try:
                if kind == "run":
                    r = await resolve.run(api, key)
                    await api.request("DELETE", f"/runs/{r['id']}")
                    return f"Moved {r['key']} {r['name']} to the recycle bin."
                if kind == "plan":
                    p = await resolve.plan(api, key)
                    await api.request("DELETE", f"/plans/{p['id']}")
                    return f"Moved test plan {_plan_label(p)} to the recycle bin (its runs were kept)."
                q = await resolve.requirement(api, key)
                await api.request("DELETE", f"/requirements/{q['id']}")
                return f"Moved requirement {q['key']} {q['name']} to the recycle bin."
            except ToolError as e:
                raise ToolError(f"{key.strip().upper()}: {e}") from None

        if kind not in ("case", "issue"):
            await attempt(one)

    if suites or sections:
        proj = await resolve.project(api, project)
        for name in suites:
            async def suite(name=name) -> str:
                try:
                    s = resolve.suite_in(await resolve.suites(api, proj["id"]), name)
                    await api.request("DELETE", f"/suites/{s['id']}")
                    return f"Moved suite {s['name']} ({s['case_count']} test cases) to the recycle bin."
                except ToolError as e:
                    raise ToolError(f"suite {name}: {e}") from None
            await attempt(suite)
        for ref in sections:
            async def section(ref=ref) -> str:
                try:
                    st, sec = await resolve.section_ref(api, proj["id"], ref)
                    await api.request("DELETE", f"/sections/{sec['id']}")
                    return f"Moved section {st['name']} / {sec['name']} ({sec['case_count']} test cases) to the recycle bin."
                except ToolError as e:
                    raise ToolError(f"section {ref}: {e}") from None
            await attempt(section)

    if not ok:
        raise ToolError("Nothing was deleted.\n" + "\n".join(lines))
    return "\n".join(lines)
