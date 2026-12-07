"""Issues: the slim tracker, history, issues from results and auto-create on Failed."""

from tests.helpers import API, add_user, role_ids
from tests.test_runs import add_result, make_run, proj, run_cases, statuses  # noqa: F401 - fixture

__all__ = ["proj"]


async def make_issue(client, pid, title="Save button does nothing", **body):
    r = await client.post(f"{API}/projects/{pid}/issues", json={"title": title} | body)
    assert r.status_code == 201, r.text
    return r.json()


async def test_issue_lifecycle_and_history(client, proj, make_client):  # noqa: F811
    pid = proj["pid"]
    roles = await role_ids(client)
    tester = make_client()
    tester_user = await add_user(client, tester, "Tia Tester", [(pid, roles["Tester"])])

    issue = await make_issue(client, pid, description="<p>Clicking <b>Save</b> does nothing</p><script>x</script>")
    assert issue["key"] == "MM-I1" and issue["status"] == "new" and issue["priority"] == "medium"
    assert "<script>" not in issue["description"]
    assert issue["reporter_name"] == "Admin A" and [e["kind"] for e in issue["events"]] == ["created"]

    r = await client.patch(
        f"{API}/issues/{issue['id']}",
        json={"priority": "high", "assignee_id": tester_user["user"]["id"], "due_date": "2030-01-31"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["assignee_name"] == "Tia Tester"
    updated = r.json()["events"][-1]
    assert updated["kind"] == "updated" and updated["data"]["assignee"] == "Tia Tester"
    assert updated["data"]["priority"] == {"from": "medium", "to": "high"}

    r = await client.post(f"{API}/issues/{issue['id']}/transition", json={"status": "resolved", "comment": "<p>Fixed in 2.4.1</p>"})
    assert r.json()["status"] == "resolved"
    event = r.json()["events"][-1]
    assert event["kind"] == "status" and event["data"]["from"] == "new" and event["data"]["to"] == "resolved"
    assert "Fixed in 2.4.1" in event["data"]["comment"] and event["actor_name"] == "Admin A"
    assert (await client.post(f"{API}/issues/{issue['id']}/transition", json={"status": "done"})).status_code == 422

    # Assignee must be in the project.
    outsider = make_client()
    out_user = await add_user(client, outsider, "Out Sider")
    r = await client.patch(f"{API}/issues/{issue['id']}", json={"assignee_id": out_user["user"]["id"]})
    assert r.status_code == 422

    # Testers can report and update issues, but not delete them.
    mine = await make_issue(tester, pid, "Typo on invoice")
    assert mine["reporter_name"] == "Tia Tester"
    assert (await tester.delete(f"{API}/issues/{mine['id']}")).status_code == 403
    assert (await client.delete(f"{API}/issues/{mine['id']}")).status_code == 204
    assert (await client.get(f"{API}/issues/{mine['id']}")).status_code == 404


async def test_issue_list_search_filter_sort(client, proj):  # noqa: F811
    pid = proj["pid"]
    a = await make_issue(client, pid, "Login fails on Safari", priority="critical")
    b = await make_issue(client, pid, "Avatar is blurry", priority="low", due_date="2030-01-01")
    c = await make_issue(client, pid, "Export misses a column", priority="high", due_date="2029-06-01")
    await client.post(f"{API}/issues/{c['id']}/transition", json={"status": "in_progress"})

    def keys(page):
        return [i["key"] for i in page["items"]]

    url = f"{API}/projects/{pid}/issues"
    assert keys((await client.get(url)).json()) == ["MM-I3", "MM-I2", "MM-I1"]
    assert keys((await client.get(url, params={"sort": "priority", "direction": "asc"})).json()) == ["MM-I1", "MM-I3", "MM-I2"]
    assert keys((await client.get(url, params={"sort": "due_date", "direction": "asc"})).json()) == ["MM-I3", "MM-I2", "MM-I1"]
    assert keys((await client.get(url, params={"sort": "title", "direction": "asc"})).json()) == ["MM-I2", "MM-I3", "MM-I1"]
    assert keys((await client.get(url, params={"q": "safari"})).json()) == ["MM-I1"]
    assert keys((await client.get(url, params={"q": "MM-I2"})).json()) == ["MM-I2"]
    assert keys((await client.get(url, params={"status": ["in_progress"]})).json()) == ["MM-I3"]
    assert keys((await client.get(url, params={"priority": ["low", "critical"]})).json()) == ["MM-I2", "MM-I1"]
    assert (await client.get(url, params={"assignee_id": "none"})).json()["total"] == 3
    assert (await client.get(url, params={"status": ["bogus"]})).status_code == 422
    assert a and b


async def test_add_issue_from_result_and_link_existing(client, proj, make_client):  # noqa: F811
    pid = proj["pid"]
    s = await statuses(client)
    run = await make_run(client, pid)
    rc = (await run_cases(client, run["id"]))[0]
    r = await add_result(client, rc["id"], s["failed"]["id"], comment="<p>500 error</p>")
    result = r.json()["results"][0]
    assert result["issues"] == []

    r = await client.post(
        f"{API}/results/{result['id']}/issues",
        json={"issue": {"title": f"{rc['key']} failed in {run['key']}", "description": "<p>500 error</p>", "priority": "high"}},
    )
    assert r.status_code == 201, r.text
    issue = r.json()
    assert issue["title"] == "MM-1 failed in MM-R1" and issue["result_count"] == 1
    linked = issue["results"][0]
    assert linked["case_key"] == "MM-1" and linked["run_key"] == "MM-R1" and linked["status_id"] == s["failed"]["id"]

    # The result shows the issue.
    detail = (await client.get(f"{API}/run-cases/{rc['id']}")).json()
    assert [i["key"] for i in detail["results"][0]["issues"]] == ["MM-I1"]

    # Link the same issue from a second failure; linking twice changes nothing.
    rc2 = (await run_cases(client, run["id"]))[1]
    result2 = (await add_result(client, rc2["id"], s["blocked"]["id"])).json()["results"][0]
    for _ in range(2):
        r = await client.post(f"{API}/results/{result2['id']}/issues", json={"issue_id": issue["id"]})
        assert r.status_code == 201
    assert r.json()["result_count"] == 2
    assert [e["kind"] for e in r.json()["events"]] == ["created", "linked"]
    assert (await client.post(f"{API}/results/{result2['id']}/issues", json={})).status_code == 422

    # Unlink.
    assert (await client.delete(f"{API}/results/{result2['id']}/issues/{issue['id']}")).status_code == 204
    assert (await client.get(f"{API}/issues/{issue['id']}")).json()["result_count"] == 1
    assert (await client.delete(f"{API}/results/{result2['id']}/issues/{issue['id']}")).status_code == 404

    # A role without Issues › Edit can't add one, and doesn't see linked issues on results.
    roles = await role_ids(client)
    r = await client.post(f"{API}/admin/roles", json={"name": "Viewer", "permissions": ["test_case.view", "test_run.view"]})
    assert r.status_code == 201, r.text
    viewer = make_client()
    await add_user(client, viewer, "Vic Viewer", [(pid, r.json()["id"])])
    assert (await viewer.post(f"{API}/results/{result['id']}/issues", json={"issue_id": issue["id"]})).status_code == 403
    seen = (await viewer.get(f"{API}/run-cases/{rc['id']}")).json()
    assert seen["results"][0]["issues"] == []
    assert roles


async def test_auto_issue_on_failed_setting(client, proj):  # noqa: F811
    pid = proj["pid"]
    s = await statuses(client)
    run = await make_run(client, pid)
    cases = await run_cases(client, run["id"])
    issues_url = f"{API}/projects/{pid}/issues"

    # Off by default: a failure creates nothing.
    await add_result(client, cases[0]["id"], s["failed"]["id"])
    assert (await client.get(issues_url)).json()["total"] == 0

    r = await client.patch(f"{API}/admin/settings", json={"auto_issue_on_failed": True})
    assert r.json()["auto_issue_on_failed"] is True
    # Passing creates nothing; failing creates one issue per case, bulk included.
    await add_result(client, cases[0]["id"], s["passed"]["id"])
    assert (await client.get(issues_url)).json()["total"] == 0
    r = await add_result(client, cases[0]["id"], s["failed"]["id"], comment="<p>Broken again</p>")
    assert [i["key"] for i in r.json()["results"][0]["issues"]] == ["MM-I1"]
    r = await client.post(
        f"{API}/runs/{run['id']}/results/bulk",
        json={"status_id": s["failed"]["id"], "run_case_ids": [cases[1]["id"], cases[2]["id"]]},
    )
    assert r.status_code == 200, r.text
    page = (await client.get(issues_url, params={"sort": "key", "direction": "asc"})).json()
    assert page["total"] == 3
    first = page["items"][0]
    assert first["title"] == "MM-1 failed in MM-R1" and first["priority"] == "high" and first["reporter_name"] == "Admin A"
    detail = (await client.get(f"{API}/issues/{first['id']}")).json()
    assert "Broken again" in detail["description"] and detail["events"][0]["data"] == {"automatic": True}
    # Turning it off again stops it; other settings are kept.
    r = await client.patch(f"{API}/admin/settings", json={"auto_issue_on_failed": False})
    assert (r.json()["default_estimate_minutes"], r.json()["auto_issue_on_failed"]) == (None, False)
