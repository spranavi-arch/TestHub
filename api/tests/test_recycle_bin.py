"""Admin › Recycle bin (restore and purge), Admin › Audit log, and project activity filters."""

import csv
import io

from app.core.jobs import run_pending_jobs
from app.routers.admin_data import _cell
from tests.helpers import API, add_user, role_ids
from tests.test_repository import make_case
from tests.test_runs import add_result, make_run, proj, run_cases, statuses  # noqa: F401 - fixture

__all__ = ["proj"]


async def bin_items(client, **params):
    r = await client.get(f"{API}/admin/recycle-bin", params=params)
    assert r.status_code == 200, r.text
    return r.json()


async def restore(client, kind, item_id, expect=200):
    r = await client.post(f"{API}/admin/recycle-bin/restore", json={"kind": kind, "id": item_id})
    assert r.status_code == expect, r.text
    return r.json()


async def case_titles(client, pid):
    r = await client.get(f"{API}/projects/{pid}/cases", params={"limit": 200})
    return sorted(c["title"] for c in r.json()["items"])


async def test_suite_and_section_restore_with_their_cases(client, proj):  # noqa: F811
    pid = proj["pid"]
    # A case deleted on its own first, then its section, then the whole suite.
    await client.delete(f"{API}/cases/{proj['cases'][1]['id']}")
    await client.delete(f"{API}/sections/{proj['sched']['id']}")
    await client.delete(f"{API}/suites/{proj['tasks']['id']}")
    assert await case_titles(client, pid) == ["Send invoice"]

    items = await bin_items(client)
    assert [(i["kind"], i["name"]) for i in items] == [
        ("suite", "Tasks"), ("section", "Scheduling"), ("case", "MM-2 Edit a task"),
    ]
    assert items[0]["detail"] == "with 0 sections and 0 test cases"
    assert items[1]["detail"] == "in Tasks, with 1 test case"
    assert items[0]["deleted_by_name"] == "Admin A" and items[0]["project_name"] == "Matter Manager"
    assert [i["kind"] for i in await bin_items(client, kind="case")] == ["case"]

    # The section can't come back into a deleted suite; the case not into a deleted section.
    r = await restore(client, "section", proj["sched"]["id"], expect=409)
    assert r["detail"] == 'Restore the suite "Tasks" first'
    r = await restore(client, "case", proj["cases"][1]["id"], expect=409)
    assert r["detail"] == 'Restore the section "Scheduling" first'

    await restore(client, "suite", proj["tasks"]["id"])
    await restore(client, "section", proj["sched"]["id"])
    assert await case_titles(client, pid) == ["Create a task", "Send invoice"]
    await restore(client, "case", proj["cases"][1]["id"])
    assert await case_titles(client, pid) == ["Create a task", "Edit a task", "Send invoice"]
    assert await bin_items(client) == []
    await restore(client, "case", proj["cases"][1]["id"], expect=404)


async def test_restore_refuses_taken_ids(client, proj):  # noqa: F811
    pid, sched = proj["pid"], proj["sched"]["id"]
    old = await make_case(client, pid, sched, "Old login", external_id="TC-9", automation_id="login.spec")
    await client.delete(f"{API}/cases/{old['id']}")
    await make_case(client, pid, sched, "New login", external_id="tc-9")
    r = await restore(client, "case", old["id"], expect=409)
    assert "TC-9" in r["detail"]

    req = (await client.post(f"{API}/projects/{pid}/requirements", json={"name": "Login", "external_id": "REQ-1"})).json()
    await client.delete(f"{API}/requirements/{req['id']}")
    await client.post(f"{API}/projects/{pid}/requirements", json={"name": "Login 2", "external_id": "req-1"})
    await restore(client, "requirement", req["id"], expect=409)


async def test_runs_plans_issues_restore(client, proj):  # noqa: F811
    pid = proj["pid"]
    s = await statuses(client)
    plan = (await client.post(f"{API}/projects/{pid}/plans", json={"name": "Release 2.4"})).json()
    run = await make_run(client, pid, plan_id=plan["id"])
    rc = (await run_cases(client, run["id"]))[0]
    assert (await add_result(client, rc["id"], s["passed"]["id"])).status_code == 201
    issue = (await client.post(f"{API}/projects/{pid}/issues", json={"title": "Bug"})).json()

    await client.delete(f"{API}/plans/{plan['id']}")
    await client.delete(f"{API}/runs/{run['id']}")
    await client.delete(f"{API}/issues/{issue['id']}")
    assert {i["name"] for i in await bin_items(client)} == {"MM-P1 Release 2.4", "MM-R1 Regression", "MM-I1 Bug"}

    # The run comes back with its results; the plan with its runs.
    await restore(client, "run", run["id"])
    back = (await client.get(f"{API}/runs/{run['id']}")).json()
    assert back["completed"] == 1 and back["plan_id"] is None
    r = await restore(client, "plan", plan["id"])
    assert r["runs"] == 1
    assert (await client.get(f"{API}/runs/{run['id']}")).json()["plan_id"] == plan["id"]
    await restore(client, "issue", issue["id"])
    assert (await client.get(f"{API}/issues/{issue['id']}")).status_code == 200

    actions = [a["action"] for a in (await client.get(f"{API}/projects/{pid}/activity")).json()]
    assert {"run.restored", "plan.restored", "issue.restored"} <= set(actions)


async def test_purge(client, proj):  # noqa: F811
    pid = proj["pid"]
    run = await make_run(client, pid)
    # Cases used in a run are kept for its history.
    await client.delete(f"{API}/suites/{proj['tasks']['id']}")
    r = await client.delete(f"{API}/admin/recycle-bin/suite/{proj['tasks']['id']}")
    assert r.status_code == 409 and "history" in r.json()["detail"]

    # Purge the run (and its result attachments), then the suite can go.
    rc = (await run_cases(client, run["id"]))[0]
    s = await statuses(client)
    result = (await add_result(client, rc["id"], s["failed"]["id"])).json()["results"][0]
    up = await client.post(
        f"{API}/attachments", json={"owner_type": "result", "owner_id": result["id"], "filename": "log.txt", "size": 4, "mime": "text/plain"}
    )
    assert up.status_code == 201, up.text
    await client.delete(f"{API}/runs/{run['id']}")
    assert (await client.delete(f"{API}/admin/recycle-bin/run/{run['id']}")).status_code == 204
    assert (await client.delete(f"{API}/admin/recycle-bin/suite/{proj['tasks']['id']}")).status_code == 204
    assert await run_pending_jobs() == 1  # the blob purge
    jobs = (await client.get(f"{API}/admin/jobs")).json()
    purge = next(j for j in jobs if j["kind"] == "attachments.purge")
    assert purge["status"] == "done"
    assert {i["name"] for i in await bin_items(client)} == set()
    r = await client.delete(f"{API}/admin/recycle-bin/run/{run['id']}")
    assert r.status_code == 404
    # Live items can't be purged.
    assert (await client.delete(f"{API}/admin/recycle-bin/case/{proj['cases'][2]['id']}")).status_code == 404


async def test_bin_and_audit_are_admin_only(client, proj, make_client):  # noqa: F811
    pid = proj["pid"]
    roles = await role_ids(client)
    lead = make_client()
    await add_user(client, lead, "Lee Lead", [(pid, roles["Lead"])])
    for method, path in [
        ("get", "/admin/recycle-bin"),
        ("post", "/admin/recycle-bin/restore"),
        ("delete", f"/admin/recycle-bin/case/{proj['cases'][0]['id']}"),
        ("get", "/admin/audit-log"),
        ("get", "/admin/audit-log.csv"),
    ]:
        kw = {"json": {"kind": "case", "id": proj["cases"][0]["id"]}} if method == "post" else {}
        assert (await getattr(lead, method)(f"{API}{path}", **kw)).status_code == 403, path


async def test_audit_log_filters_paging_and_csv(client, proj, make_client):  # noqa: F811
    pid = proj["pid"]
    roles = await role_ids(client)
    tester = make_client()
    tia = await add_user(client, tester, "Tia Tester", [(pid, roles["Tester"])])
    await tester.post(f"{API}/projects/{pid}/issues", json={"title": "=HYPERLINK(\"x\")"})

    page = (await client.get(f"{API}/admin/audit-log", params={"limit": 3})).json()
    assert len(page["items"]) == 3 and page["next_before"]
    more = (await client.get(f"{API}/admin/audit-log", params={"limit": 3, "before": page["next_before"]})).json()
    assert {i["id"] for i in more["items"]}.isdisjoint({i["id"] for i in page["items"]})

    mine = (await client.get(f"{API}/admin/audit-log", params={"actor_id": tia["user"]["id"]})).json()["items"]
    assert mine and all(i["actor_name"] == "Tia Tester" for i in mine)
    cases = (await client.get(f"{API}/admin/audit-log", params={"action": "case."})).json()["items"]
    assert len(cases) == 3 and all(i["action"].startswith("case.") for i in cases)
    assert cases[0]["project_name"] == "Matter Manager"

    r = await client.get(f"{API}/admin/audit-log.csv", params={"action": "issue."})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(r.text)))
    assert rows[0][:3] == ["Time (UTC)", "Person", "Action"]
    assert rows[1][1] == "Tia Tester" and rows[1][2] == "issue.created"
    assert "title: =HYPERLINK" in rows[1][6]  # details start with a key, never with user text
    # Cells that a spreadsheet would run as a formula are made plain text.
    assert [_cell(v) for v in ("=1+1", "+1", "-1", "@SUM(A1)", "Tia")] == ["'=1+1", "'+1", "'-1", "'@SUM(A1)", "Tia"]


async def test_project_activity_filters(client, proj, make_client):  # noqa: F811
    pid = proj["pid"]
    roles = await role_ids(client)
    tester = make_client()
    tia = await add_user(client, tester, "Tia Tester", [(pid, roles["Tester"])])
    await make_run(client, pid)
    await tester.post(f"{API}/projects/{pid}/issues", json={"title": "Bug"})

    def get(**params):
        return client.get(f"{API}/projects/{pid}/activity", params=params)

    runs = (await get(entity_type="test_run")).json()
    assert [a["action"] for a in runs] == ["run.created"]
    both = (await get(entity_type=["test_run", "issue"])).json()
    assert {a["action"] for a in both} == {"run.created", "issue.created"}
    by_tia = (await get(actor_id=tia["user"]["id"])).json()
    assert by_tia[0]["action"] == "issue.created" and all(a["actor_name"] == "Tia Tester" for a in by_tia)
    assert (await get(since="2100-01-01T00:00:00Z")).json() == []
    assert len((await get(until="2100-01-01T00:00:00Z")).json()) >= 5
