"""Turns what Claude says ("Matter Manager", "MM-R3", "MM-12", "Tess", "failed") into TestHub records.

A name that matches more than one thing raises a ToolError listing the options, so Claude asks
instead of guessing.
"""

import re
from collections.abc import Callable, Iterable
from typing import Any

from mcp.server.mcpserver.exceptions import ToolError

from app.mcp.client import Api

KEY_RE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9]{1,9})-([RIPQripq]?)(\d+)\s*$")


def _parse_key(ref: str, kind: str = "") -> tuple[str, int] | None:
    """'MM-R3' -> ('MM', 3) when kind is 'R'; 'MM-12' -> ('MM', 12) when kind is ''."""
    m = KEY_RE.match(ref or "")
    if not m or m.group(2).upper() != kind:
        return None
    return m.group(1).upper(), int(m.group(3))


def pick(items: list[dict], ref: str, noun: str, fields: Iterable[str], label: Callable[[dict], str]) -> dict:
    """Exact match on any field first, then a unique partial match on the first field."""
    fields = list(fields)
    want = ref.strip().lower()
    exact = [i for i in items if any(str(i.get(f) or "").lower() == want for f in fields)]
    if len(exact) == 1:
        return exact[0]
    partial = exact or [i for i in items if any(want in str(i.get(f) or "").lower() for f in fields)]
    if len(partial) == 1:
        return partial[0]
    if partial:
        options = ", ".join(label(i) for i in partial[:15])
        raise ToolError(f'"{ref}" matches more than one {noun}: {options}. Say which one.')
    known = ", ".join(label(i) for i in items[:15]) or "none"
    raise ToolError(f'No {noun} matches "{ref}". Available: {known}.')


# ------------------------------------------------------------------ projects
async def project(api: Api, ref: str) -> dict:
    projects = await api.get("/projects")
    if not projects:
        raise ToolError("You aren't a member of any project.")
    return pick(projects, ref, "project", ("key", "name"), lambda p: f"{p['name']} ({p['key']})")


async def project_for_key(api: Api, project_key: str) -> dict:
    projects = await api.get("/projects")
    for p in projects:
        if p["key"].upper() == project_key:
            return p
    raise ToolError(f"No project with key {project_key} (or you aren't a member of it).")


# ------------------------------------------------------------------ runs
def _run_label(r: dict) -> str:
    return f"{r['key']} {r['name']}" + (" (locked)" if r.get("is_locked") else "")


async def run(api: Api, ref: str | None, project_ref: str | None = None) -> dict:
    """A run by key (MM-R3), by name within a project, or the project's latest run when ref is empty/'latest'."""
    parsed = _parse_key(ref or "", "R")
    if parsed:
        proj = await project_for_key(api, parsed[0])
        runs = await api.get(f"/projects/{proj['id']}/runs")
        for r in runs:
            if r["number"] == parsed[1]:
                return r
        raise ToolError(f"No test run {ref.strip().upper()} in {proj['name']}.")
    if project_ref is None:
        if not ref:
            raise ToolError("Say which project (or give a run key like MM-R3).")
        # A run name without a project: look across every project.
        found = []
        for proj in await api.get("/projects"):
            if "test_run.view" in proj.get("my_permissions", []):
                found += await api.get(f"/projects/{proj['id']}/runs")
        return pick(found, ref, "test run", ("key", "name"), _run_label)
    proj = await project(api, project_ref)
    runs = await api.get(f"/projects/{proj['id']}/runs")
    if not runs:
        raise ToolError(f"{proj['name']} has no test runs yet.")
    if not ref or ref.strip().lower() in ("latest", "last", "newest", "most recent"):
        return max(runs, key=lambda r: r["created_at"])
    return pick(runs, ref, "test run", ("key", "name"), _run_label)


# ------------------------------------------------------------------ cases, issues, requirements
async def case(api: Api, key: str) -> dict:
    parsed = _parse_key(key, "")
    if not parsed:
        raise ToolError(f'"{key}" isn\'t a test case key. Case keys look like MM-12.')
    proj = await project_for_key(api, parsed[0])
    page = await api.get(f"/projects/{proj['id']}/cases", q=key.strip(), limit=50)
    for c in page["items"]:
        if c["number"] == parsed[1]:
            return c | {"project_id": proj["id"], "project_key": proj["key"]}
    raise ToolError(f"No test case {key.strip().upper()} in {proj['name']}.")


async def issue(api: Api, key: str) -> dict:
    parsed = _parse_key(key, "I")
    if not parsed:
        raise ToolError(f'"{key}" isn\'t an issue key. Issue keys look like MM-I3.')
    proj = await project_for_key(api, parsed[0])
    page = await api.get(f"/projects/{proj['id']}/issues", q=key.strip(), limit=50)
    for i in page["items"]:
        if i["number"] == parsed[1]:
            return i
    raise ToolError(f"No issue {key.strip().upper()} in {proj['name']}.")


async def requirement(api: Api, key: str) -> dict:
    parsed = _parse_key(key, "Q")
    if not parsed:
        raise ToolError(f'"{key}" isn\'t a requirement key. Requirement keys look like MM-Q4.')
    proj = await project_for_key(api, parsed[0])
    for r in await api.get(f"/projects/{proj['id']}/requirements", q=key.strip()):
        if r["number"] == parsed[1]:
            return r
    raise ToolError(f"No requirement {key.strip().upper()} in {proj['name']}.")


async def run_case(api: Api, run_id: str, case_key: str) -> dict:
    page = await api.get(f"/runs/{run_id}/cases", q=case_key.strip(), limit=50)
    want = case_key.strip().upper()
    for rc in page["items"]:
        if rc["key"].upper() == want:
            return rc
    raise ToolError(f"Test case {want} isn't in this run (or isn't assigned to you).")


# ------------------------------------------------------------------ people, statuses, suites
async def person(api: Api, ref: str) -> dict:
    """Someone in the organisation by email or name; 'me' is the token's owner."""
    if ref.strip().lower() in ("me", "myself", "i"):
        return (await api.get("/me"))["user"]
    people = [u for u in await api.get("/users") if u.get("is_active", True)]
    return pick(people, ref, "person", ("name", "email"), lambda u: f"{u['name']} <{u['email']}>")


async def status_id(api: Api, ref: str) -> str:
    statuses = list((await api.statuses()).values())
    return pick(statuses, ref, "status", ("name", "system_key"), lambda s: s["name"])["id"]


async def suites(api: Api, project_id: str) -> list[dict]:
    return await api.get(f"/projects/{project_id}/suites")


def suite_in(all_suites: list[dict], ref: str) -> dict:
    return pick(all_suites, ref, "suite", ("name",), lambda s: s["name"])


def section_in(suite: dict, ref: str | None) -> dict:
    sections = suite.get("sections", [])
    if ref is None:
        if len(sections) == 1:
            return sections[0]
        names = ", ".join(s["name"] for s in sections) or "none"
        raise ToolError(f"Say which section of {suite['name']}: {names}.")
    return pick(sections, ref, f"section of {suite['name']}", ("name",), lambda s: s["name"])


def section_anywhere(all_suites: list[dict], ref: str) -> dict:
    """A section by name across suites; 'Suite / Section' narrows it."""
    if "/" in ref:
        suite_name, section_name = (part.strip() for part in ref.split("/", 1))
        return section_in(suite_in(all_suites, suite_name), section_name)
    flat: list[dict[str, Any]] = [
        s | {"label": f"{suite['name']} / {s['name']}"} for suite in all_suites for s in suite.get("sections", [])
    ]
    return pick(flat, ref, "section", ("name", "label"), lambda s: s["label"])
