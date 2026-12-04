"""MCP server for Claude (Phase 3B): tools call the REST API as the token's owner."""

import asyncio
import json

import httpx
import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from app.main import app
from app.mcp.server import endpoint
from tests.helpers import API, add_user, role_ids
from tests.test_runs import proj  # noqa: F401 - fixture
from tests.test_tokens import new_token

__all__ = ["proj"]

URL = "http://testserver/api/mcp"


@pytest.fixture(scope="session", autouse=True)
async def _mcp_running():
    # httpx's ASGI transport doesn't run the app lifespan, so start the session manager here,
    # in its own task (anyio needs the cancel scope to be entered and left by the same task).
    started, stop = asyncio.Event(), asyncio.Event()

    async def run() -> None:
        async with endpoint.running():
            started.set()
            await stop.wait()

    task = asyncio.create_task(run())
    await started.wait()
    yield
    stop.set()
    await task


def claude(token: str, mode: str = "legacy") -> Client:
    """An MCP client talking to /api/mcp in-process, the way Claude Code does over HTTP."""
    http = httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), headers={"authorization": f"Bearer {token}"}, timeout=30
    )
    return Client(streamable_http_client(URL, http_client=http), mode=mode)


async def call(c: Client, tool: str, **args) -> tuple[bool, str]:
    r = await c.call_tool(tool, args)
    return bool(r.is_error), "".join(getattr(b, "text", "") for b in r.content)


async def call_json(c: Client, tool: str, **args):
    err, text = await call(c, tool, **args)
    assert not err, text
    return json.loads(text)


async def statuses(client) -> dict[str, str]:
    return {s["system_key"]: s["id"] for s in (await client.get(f"{API}/result-statuses")).json()}


async def make_run(client, pid, name="Sprint 1", **extra) -> dict:
    r = await client.post(f"{API}/projects/{pid}/runs", json={"name": name, **extra})
    assert r.status_code == 201, r.text
    return r.json()


async def result(client, run_id, case_key, status_id, comment=""):
    page = (await client.get(f"{API}/runs/{run_id}/cases")).json()["items"]
    rc = next(x for x in page if x["key"] == case_key)
    r = await client.post(f"{API}/run-cases/{rc['id']}/results", json={"status_id": status_id, "comment": comment})
    assert r.status_code == 201, r.text


# ------------------------------------------------------------------ connection and tools
async def test_needs_a_valid_token():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as raw:
        r = await raw.post("/api/mcp", json={})
        assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"
        r = await raw.post("/api/mcp", json={}, headers={"authorization": "Bearer thp_nope"})
        assert r.status_code == 401 and "isn't valid" in r.json()["detail"]


async def test_tool_list_and_annotations(client, proj):  # noqa: F811
    t = await new_token(client, "Claude", "read")
    async with claude(t["token"]) as c:
        tools = {tool.name: tool for tool in (await c.list_tools()).tools}
    reads = {
        "list_projects", "project_summary", "search_cases", "get_case", "list_runs", "run_status", "run_cases",
        "failures", "list_issues", "get_issue", "list_requirements", "get_requirement", "my_work", "list_statuses",
    }
    writes = {"create_case", "update_case", "create_run", "assign_cases", "add_result", "create_issue", "add_comment"}
    assert set(tools) == reads | writes
    for name in reads:
        assert tools[name].annotations.read_only_hint is True, name
    for name in writes:
        assert tools[name].annotations.read_only_hint is False and tools[name].annotations.destructive_hint is False
    assert not any("delete" in name for name in tools)


async def test_modern_protocol_also_works(client, proj):  # noqa: F811
    t = await new_token(client, "Claude", "read")
    async with claude(t["token"], mode="auto") as c:
        projects = await call_json(c, "list_projects")
    assert [(p["key"], p["name"]) for p in projects] == [("MM", "Matter Manager")]


# ------------------------------------------------------------------ reading
async def test_what_failed_in_the_last_run(client, proj):  # noqa: F811
    pid, s = proj["pid"], await statuses(client)
    old = await make_run(client, pid, "Old run")
    await result(client, old["id"], "MM-1", s["failed"])
    last = await make_run(client, pid, "Sprint 2")
    await result(client, last["id"], "MM-1", s["passed"])
    await result(client, last["id"], "MM-3", s["failed"], "Total is off by one cent")
    t = await new_token(client, "Claude", "read")
    async with claude(t["token"]) as c:
        out = await call_json(c, "failures", project="Matter Manager")
        assert out["run"]["key"] == last["key"] and out["failed"] == 1
        [case] = out["cases"]
        assert case["key"] == "MM-3" and case["status"] == "Failed" and case["comment"] == "Total is off by one cent"
        assert case["recorded_by"] == "Admin A"

        runs = await call_json(c, "list_runs", project="mm")
        assert [r["key"] for r in runs] == [last["key"], old["key"]]
        assert runs[0]["statuses"] == {"Passed": 1, "Failed": 1, "Untested": 1}

        st = await call_json(c, "run_status", run=last["key"])
        assert st["run"]["completed"] == 2 and {x["section"] for x in st["sections"]} == {
            "Tasks / Scheduling", "Billing / Invoices"
        }
        cases = await call_json(c, "run_cases", run="Sprint 2", project="MM", status="untested")
        assert [x["key"] for x in cases["cases"]] == ["MM-2"]

        found = await call_json(c, "search_cases", project="MM", query="invoice")
        assert [x["key"] for x in found["cases"]] == ["MM-3"] and found["cases"][0]["section"] == "Billing / Invoices"
        detail = await call_json(c, "get_case", key="mm-1")
        assert detail["title"] == "Create a task" and detail["version"] == 1

        summary = await call_json(c, "project_summary", project="MM")
        assert summary["last_30_days"]["results"] == 3 and len(summary["active_runs"]) == 2
        assert [x["name"] for x in await call_json(c, "list_statuses")][:2] == ["Passed", "Failed"]

        err, text = await call(c, "run_status", run="MM-R99")
        assert err and "No test run MM-R99" in text
        err, text = await call(c, "list_runs", project="Nope")
        assert err and 'No project matches "Nope"' in text and "Matter Manager (MM)" in text


async def test_ambiguous_names_list_the_options(client, proj):  # noqa: F811
    pid = proj["pid"]
    await make_run(client, pid, "Sprint 1 web")
    await make_run(client, pid, "Sprint 1 mobile")
    t = await new_token(client, "Claude", "read")
    async with claude(t["token"]) as c:
        err, text = await call(c, "run_status", run="Sprint 1", project="MM")
    assert err and "matches more than one test run" in text and "Sprint 1 web" in text and "Sprint 1 mobile" in text


# ------------------------------------------------------------------ writing
async def test_write_tools_and_audit(client, proj, make_client):  # noqa: F811
    roles = await role_ids(client)
    tess = make_client()
    await add_user(client, tess, "Tess Tester", [(proj["pid"], roles["Tester"])])
    t = await new_token(client, "Claude", "write")
    async with claude(t["token"]) as c:
        err, text = await call(c, "create_run", project="MM", name="Billing check", suites=["Billing"], assignee="Tess")
        assert not err, text
        assert text.startswith("Created test run MM-R1 Billing check with 1 test case") and "Tess Tester" in text
        run = (await client.get(f"{API}/projects/{proj['pid']}/runs")).json()[0]
        cases = (await client.get(f"{API}/runs/{run['id']}/cases")).json()["items"]
        assert [(x["key"], x["assignee_name"]) for x in cases] == [("MM-3", "Tess Tester")]

        err, text = await call(c, "assign_cases", run="MM-R1", assignee="me")
        assert not err and "Assigned 1 test case in MM-R1 Billing check to Admin A" in text, text
        err, text = await call(c, "add_result", case_key="MM-3", run="MM-R1", status="failed", comment="Wrong total")
        assert not err and text.startswith("Recorded Failed for MM-3"), text
        err, text = await call(
            c, "create_issue", project="MM", title="Invoice total wrong", run="MM-R1", case_key="MM-3", priority="high"
        )
        assert not err and "MM-I1" in text and "linked" in text, text
        issue = await call_json(c, "get_issue", key="MM-I1")
        assert issue["priority"] == "high" and issue["linked_results"][0]["case"] == "MM-3 Send invoice"

        err, text = await call(
            c, "create_case", project="MM", suite="Tasks", title="Delete a task",
            steps=[{"instruction": "Open a task", "expected": "It opens"}],
        )
        assert not err and text.startswith("Created MM-4 Delete a task in Tasks / Scheduling"), text
        err, text = await call(c, "update_case", key="MM-4", priority="critical")
        assert not err and "version 2" in text, text
        assert (await call_json(c, "get_case", key="MM-4"))["priority"] == "critical"
        err, text = await call(c, "add_comment", on="MM-I1", text="Seen on staging too")
        assert not err and text == "Commented on MM-I1.", text

    log = (await client.get(f"{API}/admin/audit-log")).json()["items"]
    actions = {a["action"] for a in log if a["actor_name"] == "Admin A"}
    assert {"run.created", "run.assigned", "issue.created", "case.created", "case.updated", "comment.created"} <= actions


async def test_read_only_token_cannot_write(client, proj):  # noqa: F811
    t = await new_token(client, "Claude", "read")
    async with claude(t["token"]) as c:
        err, text = await call(c, "create_run", project="MM", name="Nope")
    assert err and "This token is read-only" in text and "Profile › API tokens" in text
    assert (await client.get(f"{API}/projects/{proj['pid']}/runs")).json() == []


async def test_tester_role_still_applies(client, proj, make_client):  # noqa: F811
    roles = await role_ids(client)
    tess = make_client()
    await add_user(client, tess, "Tess Tester", [(proj["pid"], roles["Tester"])])
    t = await new_token(tess, "Tess's Claude", "write")
    async with claude(t["token"]) as c:
        err, text = await call(c, "create_run", project="MM", name="Not allowed")
        assert err and "Not allowed: your role in this project doesn't include the test_run.edit permission" in text
        err, text = await call(c, "create_issue", project="MM", title="Allowed for testers")
        assert not err, text
    assert (await client.get(f"{API}/projects/{proj['pid']}/runs")).json() == []


async def test_need_to_know_role_sees_only_assigned_cases(client, proj, make_client):  # noqa: F811
    r = await client.post(f"{API}/admin/roles", json={"name": "Contractor", "permissions": ["project.view", "test_run.view"]})
    cora = make_client()
    cora_user = await add_user(client, cora, "Cora Contractor", [(proj["pid"], r.json()["id"])])
    run = await make_run(client, proj["pid"], "Sprint 3")
    cases = (await client.get(f"{API}/runs/{run['id']}/cases")).json()["items"]
    mm1 = next(x for x in cases if x["key"] == "MM-1")
    await client.post(f"{API}/runs/{run['id']}/assign", json={"run_case_ids": [mm1["id"]], "assignee_id": cora_user["user"]["id"]})

    t = await new_token(cora, "Cora's Claude", "write")
    async with claude(t["token"]) as c:
        visible = await call_json(c, "run_cases", run="MM-R1")
        assert [x["key"] for x in visible["cases"]] == ["MM-1"]
        err, text = await call(c, "add_result", case_key="MM-1", run="MM-R1", status="Passed")
        assert not err, text
        err, text = await call(c, "add_result", case_key="MM-2", run="MM-R1", status="Passed")
        assert err and "isn't in this run" in text
        err, text = await call(c, "get_case", key="MM-2")
        assert err and "Not allowed" in text
        assert [x["run"] for x in (await call_json(c, "my_work"))["runs"]] == ["MM-R1 Sprint 3"]


async def test_locked_run_refuses_results(client, proj):  # noqa: F811
    run = await make_run(client, proj["pid"], "Done")
    assert (await client.post(f"{API}/runs/{run['id']}/lock")).status_code == 200
    t = await new_token(client, "Claude", "write")
    async with claude(t["token"]) as c:
        err, text = await call(c, "add_result", case_key="MM-1", run=run["key"], status="Passed")
    assert err and "locked" in text.lower(), text
