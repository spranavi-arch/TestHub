"""Test runs, results, statuses and settings. One test per tricky rule (PLAN §4) in this slice."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from tests.helpers import API, add_user, create_project, role_ids, signup
from tests.test_repository import make_case, make_section, make_suite


async def statuses(client) -> dict[str, dict]:
    r = await client.get(f"{API}/result-statuses")
    assert r.status_code == 200, r.text
    return {s["system_key"]: s for s in r.json()}


async def me_id(client) -> str:
    return (await client.get(f"{API}/me")).json()["user"]["id"]


async def make_run(client, project_id, **body):
    r = await client.post(f"{API}/projects/{project_id}/runs", json={"name": "Regression"} | body)
    assert r.status_code == 201, r.text
    return r.json()


async def run_cases(client, run_id, **params):
    r = await client.get(f"{API}/runs/{run_id}/cases", params=params)
    assert r.status_code == 200, r.text
    return r.json()["items"]


async def add_result(client, run_case_id, status_id, **extra):
    return await client.post(f"{API}/run-cases/{run_case_id}/results", json={"status_id": status_id} | extra)


@pytest.fixture
async def proj(client):
    await signup(client)
    project = await create_project(client, key="MM", name="Matter Manager")
    pid = project["id"]
    tasks = await make_suite(client, pid, "Tasks")
    billing = await make_suite(client, pid, "Billing")
    sched = await make_section(client, tasks["id"], "Scheduling")
    invoices = await make_section(client, billing["id"], "Invoices")
    cases = [
        await make_case(client, pid, sched["id"], "Create a task", priority="high"),
        await make_case(client, pid, sched["id"], "Edit a task", priority="low"),
        await make_case(client, pid, invoices["id"], "Send invoice", priority="high"),
    ]
    return {"pid": pid, "tasks": tasks, "billing": billing, "sched": sched, "invoices": invoices, "cases": cases}


# ------------------------------------------------------------------ statuses and settings
async def test_statuses_rename_recolour_reorder(client, proj):
    s = await statuses(client)
    assert [k for k in s] == ["passed", "failed", "blocked", "retest", "untested"]
    order = ["failed", "passed", "blocked", "retest", "untested"]
    body = {"statuses": [{"id": s[k]["id"], "name": "Pass" if k == "passed" else s[k]["name"], "color": "#00AA00" if k == "passed" else s[k]["color"]} for k in order]}
    r = await client.put(f"{API}/admin/result-statuses", json=body)
    assert r.status_code == 200, r.text
    after = r.json()
    assert [x["system_key"] for x in after] == order
    assert after[1]["name"] == "Pass" and after[1]["color"] == "#00aa00" and after[1]["is_final"] is True
    body["statuses"][1]["name"] = "Failed"
    assert (await client.put(f"{API}/admin/result-statuses", json=body)).status_code == 422  # duplicate names
    assert (await client.put(f"{API}/admin/result-statuses", json={"statuses": body["statuses"][:2]})).status_code == 422


async def test_default_estimate_setting_applies_to_new_cases(client, proj):
    s = (await client.get(f"{API}/admin/settings")).json()
    assert (s["default_estimate_minutes"], s["auto_issue_on_failed"]) == (None, False)
    r = await client.patch(f"{API}/admin/settings", json={"default_estimate_minutes": 12})
    assert (r.json()["default_estimate_minutes"], r.json()["auto_issue_on_failed"]) == (12, False)
    case = await make_case(client, proj["pid"], proj["sched"]["id"], "Uses default")
    assert case["estimate_minutes"] == 12


# ------------------------------------------------------------------ runs
async def test_run_with_all_cases_and_summary(client, proj):
    run = await make_run(client, proj["pid"], deadline=str(datetime.now(UTC).date() + timedelta(days=30)))
    assert run["key"] == "MM-R1"
    assert run["total"] == 3 and run["completed"] == 0 and run["percent_complete"] == 0
    items = await run_cases(client, run["id"])
    assert [i["key"] for i in items] == ["MM-1", "MM-2", "MM-3"]
    s = await statuses(client)
    assert {i["status_id"] for i in items} == {s["untested"]["id"]}
    listed = (await client.get(f"{API}/projects/{proj['pid']}/runs")).json()
    assert [r["key"] for r in listed] == ["MM-R1"]


async def test_deadline_cannot_be_in_the_past(client, proj, owner_engine):
    today = datetime.now(UTC).date()  # test users are in UTC
    url = f"{API}/projects/{proj['pid']}/runs"
    r = await client.post(url, json={"name": "Late", "deadline": str(today - timedelta(days=1))})
    assert r.status_code == 422 and "past" in r.json()["detail"]
    run = await make_run(client, proj["pid"], deadline=str(today))  # today is fine
    # An overdue run keeps its deadline when edited, but can't be moved to another past date.
    async with owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE test_runs SET deadline = :d WHERE id = :id"), {"d": today - timedelta(days=5), "id": run["id"]}
        )
    keep = await client.patch(f"{API}/runs/{run['id']}", json={"name": "Renamed", "deadline": str(today - timedelta(days=5))})
    assert keep.status_code == 200, keep.text
    moved = await client.patch(f"{API}/runs/{run['id']}", json={"deadline": str(today - timedelta(days=2))})
    assert moved.status_code == 422
    assert (await client.patch(f"{API}/runs/{run['id']}", json={"deadline": None})).status_code == 200


async def test_filter_and_manual_selection_with_preview(client, proj):
    sel = {"mode": "filter", "filter": {"suite_ids": [proj["tasks"]["id"]], "priorities": ["high"]}}
    r = await client.post(f"{API}/projects/{proj['pid']}/runs/preview", json=sel)
    assert r.json()["count"] == 1
    run = await make_run(client, proj["pid"], selection=sel)
    assert run["selection_mode"] == "filter" and run["total"] == 1
    manual = await make_run(client, proj["pid"], selection={"mode": "manual", "case_ids": [proj["cases"][2]["id"], proj["cases"][0]["id"]]})
    assert [i["key"] for i in await run_cases(client, manual["id"])] == ["MM-1", "MM-3"]
    r = await client.post(f"{API}/projects/{proj['pid']}/runs", json={"name": "Empty", "selection": {"mode": "filter", "filter": {"priorities": ["critical"]}}})
    assert r.status_code == 422


async def test_rule1_selection_is_a_snapshot(client, proj):
    run = await make_run(client, proj["pid"], selection={"mode": "filter", "filter": {"section_ids": [proj["sched"]["id"]]}})
    assert run["total"] == 2
    await make_case(client, proj["pid"], proj["sched"]["id"], "Added later")
    assert len(await run_cases(client, run["id"])) == 2
    # Saving the selection again picks the new case up.
    r = await client.post(f"{API}/runs/{run['id']}/selection", json={"mode": "filter", "filter": {"section_ids": [proj["sched"]["id"]]}})
    assert r.status_code == 200 and r.json()["total"] == 3


async def test_rule2_cases_with_results_stay_in_the_run(client, proj):
    s = await statuses(client)
    run = await make_run(client, proj["pid"])
    items = await run_cases(client, run["id"])
    assert (await add_result(client, items[0]["id"], s["passed"]["id"])).status_code == 201
    only_invoices = {"mode": "filter", "filter": {"section_ids": [proj["invoices"]["id"]]}}
    r = await client.post(f"{API}/runs/{run['id']}/selection", json=only_invoices)
    assert r.status_code == 409 and "MM-1" in r.json()["detail"]
    # Without results, cases can be dropped.
    r = await client.post(f"{API}/runs/{run['id']}/selection", json={"mode": "manual", "case_ids": [proj["cases"][0]["id"], proj["cases"][2]["id"]]})
    assert r.status_code == 200 and r.json()["total"] == 2


async def test_rule9_results_snapshot_the_case_version(client, proj):
    s = await statuses(client)
    run = await make_run(client, proj["pid"])
    first, second = (await run_cases(client, run["id"]))[:2]
    await add_result(client, first["id"], s["failed"]["id"])
    for case in proj["cases"][:2]:
        r = await client.patch(f"{API}/cases/{case['id']}", json={"version_no": 1, "title": case["title"] + " v2"})
        assert r.json()["version_no"] == 2
    items = {i["key"]: i for i in await run_cases(client, run["id"])}
    assert items["MM-1"]["version_no"] == 1 and items["MM-1"]["latest_version_no"] == 2
    assert items["MM-1"]["title"] == "Create a task"
    # Saving the selection moves untested cases to the latest version only.
    await client.post(f"{API}/runs/{run['id']}/selection", json={"mode": "all"})
    items = {i["key"]: i for i in await run_cases(client, run["id"])}
    assert items["MM-1"]["version_no"] == 1
    assert items["MM-2"]["version_no"] == 2 and items["MM-2"]["title"] == "Edit a task v2"
    detail = (await client.get(f"{API}/run-cases/{first['id']}")).json()
    assert detail["title"] == "Create a task" and detail["version_no"] == 1
    del second


async def test_results_set_status_and_percent_complete(client, proj):
    s = await statuses(client)
    run = await make_run(client, proj["pid"])
    a, b, c = await run_cases(client, run["id"])
    r = await add_result(client, a["id"], s["passed"]["id"], comment="<p>ok</p><script>x</script>", time_spent_min=5)
    detail = r.json()
    assert detail["status_id"] == s["passed"]["id"]
    assert detail["results"][0]["comment"] == "<p>ok</p>" and detail["results"][0]["can_edit"] is True
    await add_result(client, b["id"], s["retest"]["id"])
    # Untested isn't a result.
    assert (await add_result(client, c["id"], s["untested"]["id"])).status_code == 422
    summary = (await client.get(f"{API}/runs/{run['id']}")).json()
    # Rule 7: Passed is final, Retest is not -> 1 of 3.
    assert summary["completed"] == 1 and summary["percent_complete"] == 33
    # Renaming a status doesn't change what counts as complete.
    statuses_now = list((await statuses(client)).values())
    body = {"statuses": [{"id": x["id"], "name": "Done" if x["system_key"] == "passed" else x["name"], "color": x["color"]} for x in statuses_now]}
    await client.put(f"{API}/admin/result-statuses", json=body)
    assert (await client.get(f"{API}/runs/{run['id']}")).json()["completed"] == 1

    # Bulk result, then filters.
    r = await client.post(f"{API}/runs/{run['id']}/results/bulk", json={"run_case_ids": [b["id"], c["id"]], "status_id": s["blocked"]["id"]})
    assert r.json()["count"] == 2
    # Each new result's id comes back, so files can be attached to it (browser extension, 5C).
    assert {x["run_case_id"] for x in r.json()["results"]} == {b["id"], c["id"]}
    for x in r.json()["results"]:
        detail = (await client.get(f"{API}/run-cases/{x['run_case_id']}")).json()
        assert detail["results"][0]["id"] == x["result_id"]
    assert len(await run_cases(client, run["id"], status_id=s["blocked"]["id"])) == 2
    assert (await client.get(f"{API}/runs/{run['id']}")).json()["percent_complete"] == 100


async def test_editing_and_deleting_results_recomputes_status(client, proj):
    s = await statuses(client)
    run = await make_run(client, proj["pid"])
    rc = (await run_cases(client, run["id"]))[0]
    first = (await add_result(client, rc["id"], s["failed"]["id"])).json()["results"][0]
    second = (await add_result(client, rc["id"], s["passed"]["id"])).json()["results"][0]
    r = await client.patch(f"{API}/results/{second['id']}", json={"status_id": s["blocked"]["id"], "time_spent_min": 7})
    assert r.json()["status_id"] == s["blocked"]["id"]
    r = await client.delete(f"{API}/results/{second['id']}")
    assert r.json()["status_id"] == s["failed"]["id"]
    r = await client.delete(f"{API}/results/{first['id']}")
    assert r.json()["status_id"] == s["untested"]["id"] and r.json()["last_result_at"] is None


async def test_assign_and_mine_filter(client, make_client, proj):
    roles = await role_ids(client)
    tester = make_client()
    await add_user(client, tester, "Tess Tester", [(proj["pid"], roles["Tester"])])
    tester_id = await me_id(tester)
    people = (await client.get(f"{API}/projects/{proj['pid']}/assignees")).json()
    assert {p["name"] for p in people} >= {"Tess Tester", "Admin A"}
    run = await make_run(client, proj["pid"], assignee_id=tester_id)
    items = await run_cases(client, run["id"])
    assert {i["assignee_name"] for i in items} == {"Tess Tester"}
    r = await client.post(f"{API}/runs/{run['id']}/assign", json={"run_case_ids": [items[0]["id"]], "assignee_id": None})
    assert r.json()["count"] == 1
    assert len(await run_cases(tester, run["id"], mine="true")) == 2
    assert len(await run_cases(client, run["id"], assignee_id="none")) == 1
    outsider = make_client()
    await add_user(client, outsider, "Out Sider")
    r = await client.post(f"{API}/runs/{run['id']}/assign", json={"run_case_ids": [items[0]["id"]], "assignee_id": await me_id(outsider)})
    assert r.status_code == 422
    assert (await client.get(f"{API}/runs/{run['id']}")).json()["assignee_count"] == 1  # Tess; unassigned cases are not a person


async def test_rule3_only_the_author_edits_a_result(client, make_client, proj):
    s = await statuses(client)
    roles = await role_ids(client)
    tester = make_client()
    await add_user(client, tester, "Tess Tester", [(proj["pid"], roles["Tester"])])
    run = await make_run(client, proj["pid"])
    rc = (await run_cases(client, run["id"]))[0]
    await client.post(f"{API}/runs/{run['id']}/assign", json={"run_case_ids": [rc["id"]], "assignee_id": await me_id(tester)})
    result = (await add_result(tester, rc["id"], s["failed"]["id"])).json()["results"][0]
    # The admin sees it but can't change or delete it.
    detail = (await client.get(f"{API}/run-cases/{rc['id']}")).json()
    assert detail["results"][0]["can_edit"] is False
    assert (await client.patch(f"{API}/results/{result['id']}", json={"comment": "x"})).status_code == 403
    assert (await client.delete(f"{API}/results/{result['id']}")).status_code == 403
    assert (await tester.patch(f"{API}/results/{result['id']}", json={"comment": "<p>Fails on step 2</p>"})).status_code == 200
    # Files on a result follow the same rule.
    body = {"owner_type": "result", "owner_id": result["id"], "filename": "log.txt", "size": 4, "mime": "text/plain"}
    assert (await client.post(f"{API}/attachments", json=body)).status_code == 403
    assert (await tester.post(f"{API}/attachments", json=body)).status_code == 201
    detail = (await client.get(f"{API}/run-cases/{rc['id']}")).json()
    assert [f["filename"] for f in detail["results"][0]["files"]] == ["log.txt"]


async def test_rule4_testers_record_results_only_on_their_own_cases(client, make_client, proj):
    s = await statuses(client)
    roles = await role_ids(client)
    tess, theo, lead = make_client(), make_client(), make_client()
    await add_user(client, tess, "Tess Tester", [(proj["pid"], roles["Tester"])])
    await add_user(client, theo, "Theo Tester", [(proj["pid"], roles["Tester"])])
    await add_user(client, lead, "Lena Lead", [(proj["pid"], roles["Lead"])])
    run = await make_run(client, proj["pid"])
    items = await run_cases(client, run["id"])
    mine, theirs, nobodys = items[0], items[1], items[2]
    await client.post(f"{API}/runs/{run['id']}/assign", json={"run_case_ids": [mine["id"]], "assignee_id": await me_id(tess)})
    await client.post(f"{API}/runs/{run['id']}/assign", json={"run_case_ids": [theirs["id"]], "assignee_id": await me_id(theo)})

    # Tess sees the whole run, with who has what...
    seen = {i["id"]: i for i in await run_cases(tess, run["id"])}
    assert len(seen) == len(items) and seen[theirs["id"]]["assignee_name"] == "Theo Tester"
    assert (await tess.get(f"{API}/run-cases/{theirs['id']}")).status_code == 200
    # ...records on her own case, one at a time or in bulk...
    assert (await add_result(tess, mine["id"], s["passed"]["id"])).status_code == 201
    bulk = {"run_case_ids": [mine["id"]], "status_id": s["failed"]["id"]}
    assert (await tess.post(f"{API}/runs/{run['id']}/results/bulk", json=bulk)).status_code == 200
    # ...but not on Theo's or an unassigned one, alone or mixed into a bulk save.
    for other in (theirs, nobodys):
        r = await add_result(tess, other["id"], s["passed"]["id"])
        assert r.status_code == 403 and "assigned to you" in r.json()["detail"]
    bulk = {"run_case_ids": [mine["id"], theirs["id"]], "status_id": s["failed"]["id"]}
    assert (await tess.post(f"{API}/runs/{run['id']}/results/bulk", json=bulk)).status_code == 403
    assert [r["status_id"] for r in (await tess.get(f"{API}/run-cases/{theirs['id']}")).json()["results"]] == []
    # A Lead (Test Run › Edit) and an admin record on anyone's case, and on unassigned ones.
    assert (await add_result(lead, theirs["id"], s["blocked"]["id"])).status_code == 201
    assert (await add_result(client, nobodys["id"], s["passed"]["id"])).status_code == 201

    # Testers don't manage the run.
    runner, rc = tess, mine
    # ...but not to manage the run.
    assert (await runner.post(f"{API}/projects/{proj['pid']}/runs", json={"name": "Mine"})).status_code == 403
    assert (await runner.post(f"{API}/runs/{run['id']}/lock")).status_code == 403
    assert (await runner.post(f"{API}/runs/{run['id']}/assign", json={"run_case_ids": [rc["id"]], "assignee_id": None})).status_code == 403
    assert (await runner.delete(f"{API}/runs/{run['id']}")).status_code == 403


async def test_rule6_need_to_know_testers_see_only_their_cases(client, make_client, proj):
    s = await statuses(client)
    r = await client.post(f"{API}/admin/roles", json={"name": "Contractor", "permissions": ["project.view", "test_run.view"]})
    contractor = make_client()
    await add_user(client, contractor, "Cora Contractor", [(proj["pid"], r.json()["id"])])
    run = await make_run(client, proj["pid"])
    items = await run_cases(client, run["id"])
    await client.post(f"{API}/runs/{run['id']}/assign", json={"run_case_ids": [items[1]["id"]], "assignee_id": await me_id(contractor)})

    assert (await contractor.get(f"{API}/projects/{proj['pid']}/cases")).status_code == 403
    assert (await contractor.get(f"{API}/cases/{proj['cases'][0]['id']}")).status_code == 403
    mine = await run_cases(contractor, run["id"])
    assert [i["key"] for i in mine] == ["MM-2"]
    assert (await contractor.get(f"{API}/run-cases/{items[0]['id']}")).status_code == 404
    detail = (await contractor.get(f"{API}/run-cases/{items[1]['id']}")).json()
    assert detail["title"] == "Edit a task"
    assert (await add_result(contractor, items[0]["id"], s["passed"]["id"])).status_code == 404
    assert (await add_result(contractor, items[1]["id"], s["passed"]["id"])).status_code == 201
    r = await contractor.post(f"{API}/runs/{run['id']}/results/bulk", json={"run_case_ids": [items[0]["id"], items[1]["id"]], "status_id": s["passed"]["id"]})
    assert r.status_code == 404


async def test_rule8_locked_runs_refuse_every_write(client, proj):
    s = await statuses(client)
    run = await make_run(client, proj["pid"])
    rc = (await run_cases(client, run["id"]))[0]
    result = (await add_result(client, rc["id"], s["passed"]["id"])).json()["results"][0]
    locked = (await client.post(f"{API}/runs/{run['id']}/lock")).json()
    assert locked["is_locked"] is True and locked["locked_by_name"] == "Admin A"
    rid = run["id"]
    writes = [
        ("POST", f"/run-cases/{rc['id']}/results", {"status_id": s["failed"]["id"]}),
        ("POST", f"/runs/{rid}/results/bulk", {"run_case_ids": [rc["id"]], "status_id": s["failed"]["id"]}),
        ("PATCH", f"/results/{result['id']}", {"comment": "late"}),
        ("DELETE", f"/results/{result['id']}", None),
        ("POST", f"/runs/{rid}/assign", {"run_case_ids": [rc["id"]], "assignee_id": None}),
        ("POST", f"/runs/{rid}/selection", {"mode": "all"}),
        ("PATCH", f"/runs/{rid}", {"name": "Renamed"}),
        ("DELETE", f"/runs/{rid}", None),
        ("POST", "/attachments", {"owner_type": "result", "owner_id": result["id"], "filename": "a.txt", "size": 1}),
    ]
    for method, path, body in writes:
        r = await client.request(method, API + path, json=body)
        assert r.status_code == 409, f"{method} {path}: {r.status_code}"
        assert "locked" in r.json()["detail"]
    assert (await client.get(f"{API}/run-cases/{rc['id']}")).json()["results"][0]["can_edit"] is False
    unlocked = (await client.post(f"{API}/runs/{run['id']}/unlock")).json()
    assert unlocked["is_locked"] is False
    assert (await client.patch(f"{API}/runs/{rid}", json={"name": "Renamed"})).json()["name"] == "Renamed"


async def test_deleted_run_disappears_and_trend_ignores_it(client, proj):
    s = await statuses(client)
    run1 = await make_run(client, proj["pid"])
    run2 = await make_run(client, proj["pid"], name="Second")
    case_id = proj["cases"][0]["id"]
    for run, key in ((run1, "failed"), (run2, "passed"), (run2, "blocked")):
        rc = next(i for i in await run_cases(client, run["id"]) if i["case_id"] == case_id)
        await add_result(client, rc["id"], s[key]["id"])
    listed = (await client.get(f"{API}/projects/{proj['pid']}/cases")).json()["items"]
    trend = next(c for c in listed if c["id"] == case_id)["trend"]
    assert trend == [s["failed"]["id"], s["passed"]["id"], s["blocked"]["id"]]
    assert (await client.delete(f"{API}/runs/{run1['id']}")).status_code == 204
    assert (await client.get(f"{API}/runs/{run1['id']}")).status_code == 404
    listed = (await client.get(f"{API}/projects/{proj['pid']}/cases")).json()["items"]
    assert next(c for c in listed if c["id"] == case_id)["trend"] == [s["passed"]["id"], s["blocked"]["id"]]


async def test_other_org_cannot_see_runs(make_client, client, proj):
    run = await make_run(client, proj["pid"])
    rc = (await run_cases(client, run["id"]))[0]
    other = make_client()
    await signup(other, org="Org B")
    assert (await other.get(f"{API}/runs/{run['id']}")).status_code == 404
    assert (await other.get(f"{API}/run-cases/{rc['id']}")).status_code == 404
    assert (await other.get(f"{API}/projects/{proj['pid']}/runs")).status_code == 404


# ------------------------------------------------------------------ permission matrix
@pytest.fixture
async def team(make_client):
    admin = make_client()
    await signup(admin)
    project = await create_project(admin, key="PRM", name="Perms")
    roles = await role_ids(admin)
    suite = await make_suite(admin, project["id"])
    section = await make_section(admin, suite["id"])
    await make_case(admin, project["id"], section["id"])
    run = await make_run(admin, project["id"])
    rc = (await run_cases(admin, run["id"]))[0]
    clients = {"admin": admin}
    for actor in ("Lead", "Tester"):
        clients[actor] = make_client()
        await add_user(admin, clients[actor], f"{actor} User", [(project["id"], roles[actor])])
    clients["outsider"] = make_client()
    await add_user(admin, clients["outsider"], "Out Sider")
    s = await statuses(admin)
    return clients, {"pid": project["id"], "run": run["id"], "rc": rc["id"], "passed": s["passed"]["id"]}


# (method, path, body, expected status per actor: admin, Lead, Tester, outsider)
RUN_ROUTES = [
    ("GET", "/projects/{pid}/runs", None, (200, 200, 200, 404)),
    ("GET", "/runs/{run}", None, (200, 200, 200, 404)),
    ("GET", "/runs/{run}/cases", None, (200, 200, 200, 404)),
    ("GET", "/run-cases/{rc}", None, (200, 200, 200, 404)),
    ("GET", "/projects/{pid}/assignees", None, (200, 200, 200, 404)),
    # Rule 4: the case is unassigned, so a Tester may not record on it (a Lead or admin may).
    ("POST", "/run-cases/{rc}/results", {"status_id": "{passed}"}, (201, 201, 403, 404)),
    ("POST", "/projects/{pid}/runs", {"name": "New"}, (201, 201, 403, 404)),
    ("POST", "/projects/{pid}/runs/preview", {"mode": "all"}, (200, 200, 403, 404)),
    ("PATCH", "/runs/{run}", {"name": "Renamed"}, (200, 200, 403, 404)),
    ("POST", "/runs/{run}/selection", {"mode": "all"}, (200, 200, 403, 404)),
    ("POST", "/runs/{run}/lock", None, (200, 200, 403, 404)),
    ("DELETE", "/runs/{run}", None, (204, 403, 403, 404)),
    ("PUT", "/admin/result-statuses", {"statuses": []}, (422, 403, 403, 403)),
    ("PATCH", "/admin/settings", {"default_estimate_minutes": 5}, (200, 403, 403, 403)),
]
ACTORS = ["admin", "Lead", "Tester", "outsider"]


@pytest.mark.parametrize("actor_index,actor", list(enumerate(ACTORS)))
@pytest.mark.parametrize("method,path,body,expected", RUN_ROUTES, ids=[f"{r[0]} {r[1]}" for r in RUN_ROUTES])
async def test_run_permission_matrix(team, actor_index, actor, method, path, body, expected):
    clients, ids = team
    if body and "status_id" in body:
        body = {"status_id": ids["passed"]}
    r = await clients[actor].request(method, API + path.format(**ids), json=body)
    assert r.status_code == expected[actor_index], r.text
