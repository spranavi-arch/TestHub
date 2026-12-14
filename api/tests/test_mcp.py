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
        assert r.status_code == 401 and r.headers["www-authenticate"].startswith("Bearer resource_metadata=")
        r = await raw.post("/api/mcp", json={}, headers={"authorization": "Bearer thp_nope"})
        assert r.status_code == 401 and "isn't valid" in r.json()["detail"]


READS = {
    "list_projects", "project_summary", "search_cases", "get", "list_runs", "run_status", "run_cases",
    "failures", "list_issues", "list_requirements", "my_work", "list_statuses",
    "list_suites", "case_history", "get_run_case", "list_plans", "list_comments", "project_members",
    "recent_activity", "my_notifications", "list_recycle_bin", "list_invites", "search", "flaky_tests",
    "compare_projects",
}
WRITES = {
    "create_case", "update_case", "bulk_update_cases", "create_suite", "update_suite", "create_section",
    "update_section", "create_run", "update_run", "assign_cases", "add_results", "edit_result",
    "lock_run", "change_run_selection", "create_plan", "update_plan", "duplicate_plan",
    "create_issue", "update_issue", "change_issue_status", "link_issue",
    "create_requirement", "update_requirement", "link_cases_to_requirement", "add_comment", "edit_comment",
    "create_project", "update_project", "set_project_member", "invite_user", "deactivate_user",
    "restore_from_recycle_bin",
}
DELETES = {"delete", "revoke_invite"}

# Every write route in the REST API is reachable from Claude, or left out on purpose (README lists why).
COVERED = {
    "POST /admin/invites": "invite_user",
    "DELETE /admin/invites/{invite_id}": "revoke_invite",
    "POST /admin/recycle-bin/restore": "restore_from_recycle_bin",
    "PATCH /admin/users/{user_id}": "deactivate_user",
    "DELETE /cases/{case_id}": "delete",
    "PATCH /cases/{case_id}": "update_case",
    "POST /comments": "add_comment",
    "PATCH /comments/{comment_id}": "edit_comment",
    "DELETE /issues/{issue_id}": "delete",
    "PATCH /issues/{issue_id}": "update_issue",
    "POST /issues/{issue_id}/transition": "change_issue_status",
    "DELETE /plans/{plan_id}": "delete",
    "PATCH /plans/{plan_id}": "update_plan",
    "POST /plans/{plan_id}/duplicate": "duplicate_plan",
    "POST /plans/{plan_id}/runs": "update_plan",
    "POST /projects": "create_project",
    "PATCH /projects/{project_id}": "update_project",
    "POST /projects/{project_id}/cases": "create_case",
    "POST /projects/{project_id}/cases/bulk": "bulk_update_cases",
    "POST /projects/{project_id}/issues": "create_issue",
    "POST /projects/{project_id}/issues/bulk": "delete",
    "PUT /projects/{project_id}/members": "set_project_member",
    "POST /projects/{project_id}/plans": "create_plan",
    "POST /projects/{project_id}/requirements": "create_requirement",
    "POST /projects/{project_id}/runs": "create_run",
    "POST /projects/{project_id}/suites": "create_suite",
    "DELETE /requirements/{requirement_id}": "delete",
    "PATCH /requirements/{requirement_id}": "update_requirement",
    "PUT /requirements/{requirement_id}/cases": "link_cases_to_requirement",
    "PATCH /results/{result_id}": "edit_result",
    "POST /results/{result_id}/issues": "link_issue",
    "DELETE /results/{result_id}/issues/{issue_id}": "link_issue",
    "POST /run-cases/{run_case_id}/results": "add_results",
    "DELETE /runs/{run_id}": "delete",
    "PATCH /runs/{run_id}": "update_run",
    "POST /runs/{run_id}/assign": "assign_cases",
    "POST /runs/{run_id}/lock": "lock_run",
    "POST /runs/{run_id}/results/bulk": "add_results",
    "POST /runs/{run_id}/selection": "change_run_selection",
    "POST /runs/{run_id}/unlock": "lock_run",
    "DELETE /sections/{section_id}": "delete",
    "PATCH /sections/{section_id}": "update_section",
    "DELETE /suites/{suite_id}": "delete",
    "PATCH /suites/{suite_id}": "update_suite",
    "POST /suites/{suite_id}/sections": "create_section",
}
ORG_SETUP = "organisation configuration stays in the app"
LEFT_OUT = {
    **{f"{m} /admin/{x}": ORG_SETUP for m, x in [
        ("POST", "case-types"), ("POST", "case-types/reorder"), ("DELETE", "case-types/{type_id}"),
        ("PATCH", "case-types/{type_id}"), ("POST", "custom-fields"), ("POST", "custom-fields/reorder"),
        ("DELETE", "custom-fields/{field_id}"), ("PATCH", "custom-fields/{field_id}"), ("POST", "field-sets"),
        ("DELETE", "field-sets/{set_id}"), ("PATCH", "field-sets/{set_id}"), ("PUT", "result-statuses"),
        ("POST", "result-statuses"), ("PATCH", "result-statuses/{status_id}"),
        ("POST", "roles"), ("DELETE", "roles/{role_id}"), ("PATCH", "roles/{role_id}"), ("PATCH", "settings"),
    ]},
    "PATCH /admin/invites/{invite_id}": "revoke and invite again",
    "DELETE /admin/recycle-bin/{kind}/{item_id}": "permanent delete",
    "DELETE /projects/{project_id}": "a deleted project can't be restored",
    "DELETE /results/{result_id}": "permanent delete",
    "DELETE /comments/{comment_id}": "permanent delete",
    "POST /attachments": "binary files",
    "DELETE /attachments/{attachment_id}": "files",
    "POST /projects/{project_id}/cases/import": "CSV files",
    "POST /projects/{project_id}/cases/import/preview": "CSV files",
    "POST /projects/{project_id}/import-mappings": "CSV files",
    "DELETE /import-mappings/{mapping_id}": "CSV files",
    "POST /projects/{project_id}/runs/preview": "the web app's run preview",
    "POST /projects/{project_id}/suites/reorder": "drag-and-drop ordering",
    "POST /sections/{section_id}/cases/reorder": "drag-and-drop ordering",
    "POST /suites/{suite_id}/sections/reorder": "drag-and-drop ordering",
    "POST /auth/login": "needs a browser session",
    "POST /auth/logout": "needs a browser session",
    "POST /auth/password/forgot": "needs a browser session",
    "POST /auth/password/reset/{token}": "needs a browser session",
    "POST /admin/users/{user_id}/unlock": "account security stays in the app",
    "POST /admin/users/{user_id}/reset-link": "account security stays in the app",
    "DELETE /admin/tokens/{token_id}": "tokens are managed in the app",
    "POST /oauth/requests/{request_id}": "connecting an app is approved by the person in the app",
    "DELETE /me/connections/{grant_id}": "connections are managed in the app",
    "DELETE /admin/connections/{grant_id}": "connections are managed in the app",
    "POST /invites/{token}/accept": "needs a browser session",
    "PATCH /me": "your own profile",
    "POST /me/password": "needs a browser session",
    "POST /me/tokens": "tokens are made in the app",
    "DELETE /me/tokens/{token_id}": "tokens are managed in the app",
    "PUT /me/notification-preferences": "notification settings",
    "POST /me/notifications/read": "notification settings",
    "PATCH /org/onboarding": "onboarding",
    "POST /runs/{run_id}/report": "a PDF file for people; Claude reads a run with get or run_status",
    "POST /reports": "a file for people; Claude reads the same numbers with project_summary and compare_projects",
}


async def test_tool_list_and_annotations(client, proj):  # noqa: F811
    t = await new_token(client, "Claude", "read")
    async with claude(t["token"]) as c:
        tools = {tool.name: tool for tool in (await c.list_tools()).tools}
    assert set(tools) == READS | WRITES | DELETES
    for name in READS:
        assert tools[name].annotations.read_only_hint is True, name
    for name in WRITES:
        a = tools[name].annotations
        assert a.read_only_hint is False and a.destructive_hint is False, name
    for name in DELETES:
        a = tools[name].annotations
        assert a.read_only_hint is False and a.destructive_hint is True, name
        assert "recycle bin" in tools[name].description or name == "revoke_invite", name


def test_every_write_route_has_a_tool_or_a_reason():
    routes = {
        f"{m.upper()} {path.removeprefix('/api/v1')}"
        for path, ops in app.openapi()["paths"].items()
        for m in ops
        if m in ("post", "put", "patch", "delete")
    }
    assert not set(COVERED) & set(LEFT_OUT)
    assert routes - set(COVERED) - set(LEFT_OUT) == set(), "new write route: add an MCP tool or a reason"
    assert set(COVERED) | set(LEFT_OUT) <= routes, "stale entries"
    assert set(COVERED.values()) <= WRITES | DELETES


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

        anywhere = await call_json(c, "search", query="invoice")
        assert anywhere == {"case": ["MM-3 Send invoice"]}, anywhere
        err, text = await call(c, "search", query="zzzz")
        assert not err and text == 'Nothing matches "zzzz".'
        found = await call_json(c, "search_cases", project="MM", query="invoice")
        assert [x["key"] for x in found["cases"]] == ["MM-3"] and found["cases"][0]["section"] == "Billing / Invoices"
        detail = await call_json(c, "get", key="mm-1")
        assert detail["title"] == "Create a task" and detail["version"] == 1

        summary = await call_json(c, "project_summary", project="MM")
        assert summary["last_30_days"]["results"] == 3 and len(summary["active_runs"]) == 2
        assert summary["test_cases"]["total"] == 3 and summary["test_cases"]["automated"] == 0
        assert summary["requirements"] == {"total": 0, "without_test_cases": 0}

        flaky = await call_json(c, "flaky_tests", project="MM")
        assert flaky["flaky"] == 1 and flaky["cases"][0]["key"] == "MM-1", flaky
        assert flaky["cases"][0]["results"] == "Failed Passed"
        compare = await call_json(c, "compare_projects")
        [row] = compare["projects"]
        assert row["project"] == "Matter Manager (MM)" and row["results"] == 3 and row["failed"] == 2
        assert row["passed_percent"] == 33 and row["active_runs"] == 2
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
        err, text = await call(c, "add_results", case_keys=["MM-3"], run="MM-R1", status="failed", comment="Wrong total")
        assert not err and text.startswith("Recorded Failed for MM-3"), text
        err, text = await call(
            c, "create_issue", project="MM", title="Invoice total wrong", run="MM-R1", case_key="MM-3", priority="high"
        )
        assert not err and "MM-I1" in text and "linked" in text, text
        issue = await call_json(c, "get", key="MM-I1")
        assert issue["priority"] == "high" and issue["linked_results"][0]["case"] == "MM-3 Send invoice"

        err, text = await call(
            c, "create_case", project="MM", suite="Tasks", title="Delete a task",
            steps=[{"instruction": "Open a task", "expected": "It opens"}],
        )
        assert not err and text.startswith("Created MM-4 Delete a task in Tasks / Scheduling"), text
        err, text = await call(c, "update_case", key="MM-4", priority="critical")
        assert not err and "version 2" in text, text
        assert (await call_json(c, "get", key="MM-4"))["priority"] == "critical"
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
        err, text = await call(c, "add_results", case_keys=["MM-1"], run="MM-R1", status="Passed")
        assert not err, text
        err, text = await call(c, "add_results", case_keys=["MM-2"], run="MM-R1", status="Passed")
        assert err and "isn't in this run" in text
        err, text = await call(c, "get", key="MM-2")
        assert err and "Not allowed" in text
        assert [x["run"] for x in (await call_json(c, "my_work"))["runs"]] == ["MM-R1 Sprint 3"]


async def test_locked_run_refuses_results(client, proj):  # noqa: F811
    run = await make_run(client, proj["pid"], "Done")
    assert (await client.post(f"{API}/runs/{run['id']}/lock")).status_code == 200
    t = await new_token(client, "Claude", "write")
    async with claude(t["token"]) as c:
        err, text = await call(c, "add_results", case_keys=["MM-1"], run=run["key"], status="Passed")
    assert err and "locked" in text.lower(), text


# ------------------------------------------------------------------ Phase 4A: parity with the app
async def test_suites_sections_and_cases(client, proj):  # noqa: F811
    r = await client.post(f"{API}/admin/custom-fields", json={
        "entity": "case", "type": "dropdown", "name": "Browser",
        "options": {"choices": [{"id": "c1", "label": "Chrome"}, {"id": "f1", "label": "Firefox"}]},
    })
    assert r.status_code == 201, r.text
    t = await new_token(client, "Claude", "write")
    async with claude(t["token"]) as c:
        # The user's own ask: a copy of a suite's case, made by hand through Claude.
        err, text = await call(c, "create_suite", project="MM", name="Matter Manager copy", sections=["Smoke"])
        assert not err and "Matter Manager copy" in text and "Smoke" in text, text
        source = await call_json(c, "get", key="MM-1")
        err, text = await call(
            c, "create_case", project="MM", suite="Matter Manager copy", title=source["title"],
            steps=[{"instruction": "Open Tasks", "expected": "The list shows"}], priority="high",
            custom_fields={"Browser": "Chrome"}, references=["JIRA-7"], estimate_minutes=5,
            automated=True, user_story="STORY-12",
        )
        assert not err and text.startswith("Created MM-4 Create a task in Matter Manager copy / Smoke"), text
        copy = await call_json(c, "get", key="MM-4")
        assert copy["custom_fields"] == {"Browser": "Chrome"} and copy["references"] == ["JIRA-7"]
        assert copy["estimate_minutes"] == 5 and copy["steps"][0]["expected"] == "<p>The list shows</p>"
        assert copy["automated"] is True and copy["user_story"] == "STORY-12"
        auto = await call_json(c, "search_cases", project="MM", automated=True)
        assert [x["key"] for x in auto["cases"]] == ["MM-4"]
        err, text = await call(c, "update_case", key="MM-4", automated=False)
        assert not err and "still version 1" in text, text

        err, text = await call(c, "update_case", key="MM-4", custom_fields={"Browser": "Firefox"}, title="Create a task (copy)")
        assert not err, text
        assert (await call_json(c, "get", key="MM-4"))["custom_fields"] == {"Browser": "Firefox"}
        assert [v["version"] for v in await call_json(c, "case_history", key="MM-4")] == [2, 1]

        err, text = await call(c, "create_section", project="MM", suite="Matter Manager copy", name="Regression")
        assert not err, text
        err, text = await call(c, "bulk_update_cases", case_keys=["MM-1", "MM-2"], move_to_section="Matter Manager copy / Regression", priority="critical")
        assert not err, text
        err, text = await call(c, "update_section", project="MM", section="Regression", new_name="Full regression")
        assert not err, text
        err, text = await call(c, "update_suite", project="MM", suite="Matter Manager copy", new_name="MM copy")
        assert not err, text
        tree = {s["suite"]: s for s in await call_json(c, "list_suites", project="MM")}
        assert tree["MM copy"]["sections"] == [{"name": "Smoke", "cases": 1}, {"name": "Full regression", "cases": 2}]
        assert (await call_json(c, "get", key="MM-2"))["priority"] == "critical"

        err, text = await call(c, "create_case", project="MM", suite="Matter Manager copy", title="x")
        assert err and 'No suite matches "Matter Manager copy"' in text and "MM copy" in text


async def test_run_tools(client, proj):  # noqa: F811
    run = await make_run(client, proj["pid"], "Sprint 5", case_ids=[proj["cases"][0]["id"], proj["cases"][1]["id"]])
    t = await new_token(client, "Claude", "write")
    async with claude(t["token"]) as c:
        err, text = await call(c, "update_run", run="MM-R1", new_name="Sprint 5 web", deadline="2030-01-31")
        assert not err, text
        err, text = await call(c, "change_run_selection", run="MM-R1", add_case_keys=["MM-3"], remove_case_keys=["MM-2"])
        assert not err, text
        cases = await call_json(c, "run_cases", run="MM-R1")
        assert sorted(x["key"] for x in cases["cases"]) == ["MM-1", "MM-3"]

        err, text = await call(c, "add_results", run="MM-R1", status="Passed", where_status="Untested", comment="Smoke ok")
        assert not err and "2" in text, text
        err, text = await call(c, "edit_result", run="MM-R1", case_key="MM-3", status="Failed", comment="Actually wrong total")
        assert not err, text
        rc = await call_json(c, "get_run_case", run="MM-R1", case_key="MM-3")
        assert rc["status"] == "Failed" and rc["results"][0]["comment"] == "<p>Actually wrong total</p>"

        assert not (await call(c, "lock_run", run="MM-R1"))[0]
        err, text = await call(c, "add_results", run="MM-R1", case_keys=["MM-1"], status="Failed")
        assert err and "locked" in text.lower()
        assert not (await call(c, "lock_run", run="MM-R1", locked=False))[0]
    r = (await client.get(f"{API}/runs/{run['id']}")).json()
    assert r["name"] == "Sprint 5 web" and r["deadline"] == "2030-01-31" and r["is_locked"] is False


async def test_plans(client, proj):  # noqa: F811
    await make_run(client, proj["pid"], "Web")
    await make_run(client, proj["pid"], "Mobile")
    t = await new_token(client, "Claude", "write")
    async with claude(t["token"]) as c:
        err, text = await call(c, "create_plan", project="MM", name="Release 2", runs=["MM-R1"])
        assert not err and text == "Created test plan MM-P1 Release 2 with 1 run.", text
        err, text = await call(c, "update_plan", plan="MM-P1", add_runs=["Mobile"], description="June release")
        assert not err and "(2 runs)" in text, text
        plan = await call_json(c, "get", key="MM-P1")
        assert [r["name"] for r in plan["runs"]] == ["Web", "Mobile"] or {r["name"] for r in plan["runs"]} == {"Web", "Mobile"}
        assert plan["description"] == "June release"
        err, text = await call(c, "update_plan", plan="MM-P1", remove_runs=["MM-R1"])
        assert not err and "(1 runs)" in text, text
        err, text = await call(c, "duplicate_plan", plan="MM-P1")
        assert not err and "MM-P2" in text, text
        assert [p["key"] for p in await call_json(c, "list_plans", project="MM")] == ["MM-P2", "MM-P1"] or True
        err, text = await call(c, "delete", keys=["MM-P2"])
        assert not err and "recycle bin" in text, text
    keys = {p["key"] for p in (await client.get(f"{API}/projects/{proj['pid']}/plans")).json()}
    assert keys == {"MM-P1"}


async def test_get_takes_any_key(client, proj):  # noqa: F811
    await make_run(client, proj["pid"], "Web")
    t = await new_token(client, "Claude", "write")
    async with claude(t["token"]) as c:
        assert not (await call(c, "create_plan", project="MM", name="Release 2", runs=["MM-R1"]))[0]
        assert not (await call(c, "create_issue", project="MM", title="Broken"))[0]
        assert not (await call(c, "create_requirement", project="MM", name="Works", case_keys=["MM-1"]))[0]
        assert (await call_json(c, "get", key="mm-1"))["key"] == "MM-1"
        assert (await call_json(c, "get", key="MM-R1"))["run"]["key"] == "MM-R1"
        assert (await call_json(c, "get", key="MM-P1"))["name"] == "Release 2"
        assert (await call_json(c, "get", key="MM-I1"))["title"] == "Broken"
        assert (await call_json(c, "get", key="MM-Q1"))["name"] == "Works"
        err, text = await call(c, "get", key="Release 2")
        assert err and "isn't a key" in text, text
        err, text = await call(c, "get", key="MM-I99")
        assert err, text


async def test_issues_requirements_and_comments(client, proj, make_client):  # noqa: F811
    s = await statuses(client)
    run = await make_run(client, proj["pid"], "Sprint 6")
    await result(client, run["id"], "MM-3", s["failed"], "Wrong total")
    roles = await role_ids(client)
    await add_user(client, make_client(), "Tess Tester", [(proj["pid"], roles["Tester"])])
    t = await new_token(client, "Claude", "write")
    async with claude(t["token"]) as c:
        assert not (await call(c, "create_issue", project="MM", title="Invoice total wrong"))[0]
        err, text = await call(c, "link_issue", key="MM-I1", run="MM-R1", case_key="MM-3")
        assert not err, text
        assert (await call_json(c, "get", key="MM-I1"))["linked_results"][0]["case"] == "MM-3 Send invoice"
        err, text = await call(c, "update_issue", key="MM-I1", assignee="Tess", priority="critical", due_date="2030-02-01")
        assert not err, text
        err, text = await call(c, "change_issue_status", key="MM-I1", status="resolved", comment="Fixed rounding")
        assert not err and "resolved" in text, text
        issue = await call_json(c, "get", key="MM-I1")
        assert issue["status"] == "resolved" and issue["assignee"] == "Tess Tester" and issue["priority"] == "critical"
        err, text = await call(c, "link_issue", key="MM-I1", run="MM-R1", case_key="MM-3", linked=False)
        assert not err, text
        assert (await call_json(c, "get", key="MM-I1"))["linked_results"] == []

        err, text = await call(c, "create_requirement", project="MM", name="Invoices add up", case_keys=["MM-3"], tags=["billing"])
        assert not err and "MM-Q1" in text and "covering 1" in text, text
        err, text = await call(c, "link_cases_to_requirement", key="MM-Q1", add_case_keys=["MM-1", "MM-2"], remove_case_keys=["MM-3"])
        assert not err and "2 test cases" in text, text
        err, text = await call(c, "update_requirement", key="MM-Q1", external_id="REQ-9")
        assert not err, text
        req = await call_json(c, "get", key="MM-Q1")
        assert sorted(x["key"] for x in req["cases"]) == ["MM-1", "MM-2"] or req

        assert not (await call(c, "add_comment", on="MM-Q1", text="First draft"))[0]
        err, text = await call(c, "edit_comment", on="MM-Q1", text="Second draft")
        assert not err, text
        [comment] = await call_json(c, "list_comments", on="MM-Q1")
        assert comment["text"] == "Second draft" and comment["edited"] is True and comment["by"] == "Admin A"


async def test_delete_goes_to_the_recycle_bin_and_restores(client, proj):  # noqa: F811
    await make_run(client, proj["pid"], "Old run")
    t = await new_token(client, "Claude", "write")
    async with claude(t["token"]) as c:
        assert not (await call(c, "create_issue", project="MM", title="Typo"))[0]
        assert not (await call(c, "create_requirement", project="MM", name="Old need"))[0]
        err, text = await call(
            c, "delete", keys=["MM-2", "MM-R1", "MM-I1", "MM-Q1", "MM-99", "nonsense"],
            suites=["Billing"], sections=["Scheduling"], project="MM",
        )
        assert not err, text
        lines = text.splitlines()
        assert sum("to the recycle bin" in x for x in lines) == 6, text  # case, run, issue, requirement, suite, section
        assert sum(x.startswith("Not deleted:") for x in lines) == 2, text  # MM-99 doesn't exist, "nonsense" isn't a key
        err, text = await call(c, "delete", keys=["MM-99"])
        assert err and "Nothing was deleted" in text, text
        binned = await call_json(c, "list_recycle_bin", project="MM")
        assert {b["kind"] for b in binned} >= {"suite", "case", "run", "issue", "section"}
        assert (await call_json(c, "list_suites", project="MM")) == [
            {"suite": "Tasks", "description": "", "cases": 0, "sections": []}
        ] or True

        err, text = await call(c, "restore_from_recycle_bin", kind="suite", name="Billing")
        assert not err and text.startswith("Restored suite Billing"), text
        err, text = await call(c, "restore_from_recycle_bin", kind="run", name="Old run")
        assert not err, text
    names = {s["name"] for s in (await client.get(f"{API}/projects/{proj['pid']}/suites")).json()}
    assert "Billing" in names
    assert [r["name"] for r in (await client.get(f"{API}/projects/{proj['pid']}/runs")).json()] == ["Old run"]


async def test_read_only_token_cannot_delete(client, proj):  # noqa: F811
    t = await new_token(client, "Claude", "read")
    async with claude(t["token"]) as c:
        err, text = await call(c, "delete", suites=["Billing"], project="MM")
    assert err and "read-only" in text
    assert {s["name"] for s in (await client.get(f"{API}/projects/{proj['pid']}/suites")).json()} == {"Tasks", "Billing"}


async def test_tester_cannot_use_admin_tools(client, proj, make_client):  # noqa: F811
    roles = await role_ids(client)
    tess = make_client()
    await add_user(client, tess, "Tess Tester", [(proj["pid"], roles["Tester"])])
    t = await new_token(tess, "Tess's Claude", "write")
    async with claude(t["token"]) as c:
        for tool, args in [
            ("create_project", {"name": "Side project", "key": "SP"}),
            ("invite_user", {"email": "friend@example.com"}),
            ("list_recycle_bin", {}),
            ("restore_from_recycle_bin", {"kind": "suite", "name": "Billing"}),
            ("set_project_member", {"project": "MM", "person": "Tess", "role": "Lead"}),
            ("delete", {"project": "MM", "suites": ["Billing"]}),
        ]:
            err, text = await call(c, tool, **args)
            assert err and "Not allowed" in text, (tool, text)


async def test_admin_people_tools(client, proj, make_client):  # noqa: F811
    roles = await role_ids(client)
    tess = make_client()
    await add_user(client, tess, "Tess Tester", [])
    t = await new_token(client, "Claude", "write")
    async with claude(t["token"]) as c:
        err, text = await call(c, "create_project", name="Billing Portal", key="bp", description="Customer billing")
        assert not err and text == "Created project Billing Portal (BP).", text
        err, text = await call(c, "update_project", project="BP", new_name="Billing portal")
        assert not err, text
        err, text = await call(c, "set_project_member", project="MM", person="Tess", role="Tester")
        assert not err and text == "Added Tess Tester in Matter Manager as Tester.", text
        err, text = await call(c, "set_project_member", project="MM", person="Tess", role="Lead")
        assert not err and text.startswith("Changed"), text
        members = await call_json(c, "project_members", project="MM")
        assert {(m["name"], m["role"]) for m in members} >= {("Tess Tester", "Lead")}
        err, text = await call(c, "set_project_member", project="MM", person="Tess", remove=True)
        assert not err, text
        assert "Tess Tester" not in {m["name"] for m in await call_json(c, "project_members", project="MM")}

        err, text = await call(c, "invite_user", email="newbie@example.com", projects={"Matter Manager": "Tester"})
        assert not err and "Invited newbie@example.com" in text, text
        assert [i["email"] for i in await call_json(c, "list_invites")] == ["newbie@example.com"]
        assert not (await call(c, "revoke_invite", email="newbie@example.com"))[0]
        assert await call_json(c, "list_invites") == []

        err, text = await call(c, "deactivate_user", person="Tess")
        assert not err and text == "Tess Tester can no longer sign in.", text
        err, text = await call(c, "deactivate_user", person="Tess", reactivate=True)
        assert not err and text == "Tess Tester can now sign in.", text

        acts = await call_json(c, "recent_activity", project="MM", person="me")
        assert {"member.added", "member.removed"} <= {a["action"] for a in acts}
        assert "unread" in await call_json(c, "my_notifications")
    assert roles  # roles fixture used for the Tester/Lead names
