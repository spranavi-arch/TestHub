"""Shared pieces of TestHub's MCP server: the server object, tool annotations, argument types and
helpers that turn API responses into compact output for Claude."""

import json
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from app.core.richtext import to_rich
from app.mcp.client import Api

INSTRUCTIONS = """TestHub is a test case management app. You act as the person who owns the API token,
with exactly their permissions.

Keys: projects have short keys (MM). Test cases are MM-12, test runs MM-R3, issues MM-I3,
requirements MM-Q4, test plans MM-P2. Projects, runs and people can also be named ("Matter Manager",
"Sprint 4", "Tess" or an email). If a name matches more than one thing the tool lists the options:
ask the user which one rather than guessing. When the user describes something without a key or
exact name ("the refund tests", "that login bug"), start with the search tool. For questions across
projects ("how are all my projects doing?", "who has the most work left?") use compare_projects.

Result statuses are named (Passed, Failed, Blocked, Retest, Untested by default; an organisation can
rename them): call list_statuses if unsure. "The last run" of a project is its most recently created run.
Write tools change real data and are recorded in TestHub's audit log under the token owner's name.
Use get to see any item by its key. The delete tool moves items (several at once) to the recycle bin,
where an admin can restore them; confirm with the user first."""

mcp = MCPServer(name="TestHub", instructions=INSTRUCTIONS, version="0.1.0")

READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False)
# Deletes move things to the recycle bin; marked destructive so clients always ask first.
DELETE = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False)

Priority = Literal["critical", "high", "medium", "low"]
ProjectRef = Annotated[str, Field(description="Project key (MM) or name")]
RunRef = Annotated[
    str | None,
    Field(description="Run key (MM-R3) or name; leave empty for the project's latest run"),
]
OptionalProject = Annotated[str | None, Field(description="Project key or name, needed when the run is given by name")]


def dump(data: Any) -> str:
    return json.dumps(data, indent=1, ensure_ascii=False, default=str)


async def counts(api: Api, counts: list[dict]) -> dict[str, int]:
    out = {}
    for c in counts:
        if c["count"]:
            out[await api.status_name(c["status_id"])] = c["count"]
    return out


async def run_brief(api: Api, r: dict) -> dict:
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
        "statuses": await counts(api, r["counts"]),
    }


async def run_case_brief(api: Api, rc: dict) -> dict:
    return {
        "key": rc["key"],
        "title": rc["title"],
        "section": f"{rc['suite_name']} / {rc['section_name']}",
        "priority": rc["priority"],
        "status": await api.status_name(rc["status_id"]),
        "assignee": rc["assignee_name"],
        "last_result_at": rc["last_result_at"],
    }


def perms(project: dict) -> set[str]:
    return set(project.get("my_permissions", []))


StepsArg = Annotated[
    list[dict[str, str]] | None,
    Field(description='Steps as [{"instruction": "...", "expected": "..."}]'),
]


def steps_body(steps: list[dict[str, str]] | None) -> list[dict[str, str]]:
    """Steps as the editor stores them: plain text or light markdown becomes HTML."""
    return [
        {"instruction": to_rich(x.get("instruction", "")), "expected": to_rich(x.get("expected", ""))}
        for x in steps or []
    ]
