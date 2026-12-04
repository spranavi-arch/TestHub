"""Test plans: grouping runs, overview numbers, the 50-run limit and duplicate."""

from datetime import date, timedelta

from sqlalchemy import text

from tests.helpers import API
from tests.test_repository import make_case
from tests.test_runs import add_result, make_run, proj, run_cases, statuses  # noqa: F401 - fixture

__all__ = ["proj"]


async def make_plan(client, pid, name="Release 2.4", **body):
    r = await client.post(f"{API}/projects/{pid}/plans", json={"name": name} | body)
    assert r.status_code == 201, r.text
    return r.json()


async def test_plan_overview_combines_its_runs(client, proj):  # noqa: F811
    pid = proj["pid"]
    plan = await make_plan(client, pid)
    assert plan["key"] == "MM-P1" and plan["run_count"] == 0 and plan["percent_complete"] == 0
    a = await make_run(client, pid, name="Smoke")
    b = await make_run(client, pid, name="Billing only", selection={"mode": "filter", "filter": {"suite_ids": [proj["billing"]["id"]]}})
    r = await client.post(f"{API}/plans/{plan['id']}/runs", json={"add": [a["id"], b["id"]]})
    assert r.status_code == 200, r.text

    s = await statuses(client)
    cases = await run_cases(client, a["id"])
    assert (await add_result(client, cases[0]["id"], s["passed"]["id"])).status_code == 201
    assert (await add_result(client, cases[1]["id"], s["failed"]["id"])).status_code == 201

    detail = (await client.get(f"{API}/plans/{plan['id']}")).json()
    assert detail["run_count"] == 2 and detail["total"] == 4  # 3 + 1 cases
    assert detail["completed"] == 2 and detail["percent_complete"] == 50
    assert detail["passed"] == 1 and detail["percent_passed"] == 25
    assert sum(c["count"] for c in detail["counts"]) == 4
    assert [r["name"] for r in detail["runs"]] == ["Smoke", "Billing only"]

    # Runs say which plan they are in; the list shows the plan too.
    run = (await client.get(f"{API}/runs/{a['id']}")).json()
    assert run["plan_id"] == plan["id"] and run["plan_key"] == "MM-P1" and run["plan_name"] == "Release 2.4"
    listed = (await client.get(f"{API}/projects/{pid}/plans")).json()
    assert listed[0]["run_count"] == 2 and "runs" not in listed[0]

    # Remove one run.
    r = await client.post(f"{API}/plans/{plan['id']}/runs", json={"remove": [b["id"]]})
    assert r.json()["run_count"] == 1
    assert (await client.get(f"{API}/runs/{b['id']}")).json()["plan_id"] is None


async def test_run_belongs_to_one_plan_and_limit_is_50(client, proj, owner_engine):  # noqa: F811
    pid = proj["pid"]
    first = await make_plan(client, pid, "First")
    second = await make_plan(client, pid, "Second")
    run = await make_run(client, pid)
    assert (await client.post(f"{API}/plans/{first['id']}/runs", json={"add": [run["id"]]})).status_code == 200
    r = await client.post(f"{API}/plans/{second['id']}/runs", json={"add": [run["id"]]})
    assert r.status_code == 409 and "Regression" in r.json()["detail"]
    # Adding it again to the same plan is fine.
    assert (await client.post(f"{API}/plans/{first['id']}/runs", json={"add": [run["id"]]})).json()["run_count"] == 1

    # Fill the second plan to 50 runs straight in the database (creating them via the API is slow).
    async with owner_engine.begin() as conn:
        await conn.execute(
            text(
                """
                INSERT INTO test_runs (org_id, project_id, number, name, plan_id)
                SELECT org_id, project_id, 1000 + g, 'Bulk ' || g, :plan FROM test_runs, generate_series(1, 50) g
                WHERE id = :run
                """
            ),
            {"plan": second["id"], "run": run["id"]},
        )
    other = await make_run(client, pid, name="One too many")
    r = await client.post(f"{API}/plans/{second['id']}/runs", json={"add": [other["id"]]})
    assert r.status_code == 422 and "50" in r.json()["detail"]
    # The run wizard's plan choice obeys the same limit.
    r = await client.post(f"{API}/projects/{pid}/runs", json={"name": "Wizard", "plan_id": second["id"]})
    assert r.status_code == 422
    r = await client.post(f"{API}/projects/{pid}/runs", json={"name": "Wizard", "plan_id": first["id"]})
    assert r.status_code == 201 and r.json()["plan_key"] == "MM-P1"


async def test_duplicate_reapplies_selection_keeps_assignees(client, proj):  # noqa: F811
    pid = proj["pid"]
    me = (await client.get(f"{API}/me")).json()["user"]["id"]
    plan = await make_plan(client, pid, "Sprint 12", description="Two-week regression")
    tasks = await make_run(
        client, pid, name="Tasks", assignee_id=me, deadline=(date.today() + timedelta(days=3)).isoformat(),
        selection={"mode": "filter", "filter": {"suite_ids": [proj["tasks"]["id"]]}},
    )
    manual = await make_run(client, pid, name="Picked", selection={"mode": "manual", "case_ids": [proj["cases"][2]["id"]]})
    await client.post(f"{API}/plans/{plan['id']}/runs", json={"add": [tasks["id"], manual["id"]]})
    s = await statuses(client)
    rc = (await run_cases(client, tasks["id"]))[0]
    await add_result(client, rc["id"], s["passed"]["id"])

    # A new case in the Tasks suite joins the copy; the deleted manual case leaves it empty.
    await make_case(client, pid, proj["sched"]["id"], "Delete a task")
    assert (await client.delete(f"{API}/cases/{proj['cases'][2]['id']}")).status_code == 204

    r = await client.post(f"{API}/plans/{plan['id']}/duplicate")
    assert r.status_code == 201, r.text
    copy = r.json()
    assert copy["name"] == "Sprint 12 (copy)" and copy["key"] == "MM-P2" and copy["description"] == "Two-week regression"
    assert copy["skipped_runs"] == ["Picked"]
    assert [x["name"] for x in copy["runs"]] == ["Tasks"]
    new_run = copy["runs"][0]
    assert new_run["total"] == 3 and new_run["completed"] == 0 and new_run["deadline"] == tasks["deadline"]
    copied_cases = await run_cases(client, new_run["id"])
    old_assignees = {c["case_id"]: c["assignee_id"] for c in await run_cases(client, tasks["id"])}
    for c in copied_cases:
        assert c["assignee_id"] == old_assignees.get(c["case_id"])  # the new case has nobody
    assert sum(1 for c in copied_cases if c["assignee_id"] == me) == 2
    # The original plan is untouched.
    assert (await client.get(f"{API}/plans/{plan['id']}")).json()["run_count"] == 2


async def test_delete_plan_keeps_runs_and_overdue_count(client, proj, owner_engine):  # noqa: F811
    pid = proj["pid"]
    plan = await make_plan(client, pid)
    run = await make_run(client, pid)
    await client.post(f"{API}/plans/{plan['id']}/runs", json={"add": [run["id"]]})
    async with owner_engine.begin() as conn:  # deadlines can't be set in the past through the API
        await conn.execute(text("UPDATE test_runs SET deadline = current_date - 2 WHERE id = :id"), {"id": run["id"]})
    assert (await client.get(f"{API}/plans/{plan['id']}")).json()["overdue_runs"] == 1

    r = await client.patch(f"{API}/plans/{plan['id']}", json={"name": "Release 2.5"})
    assert r.json()["name"] == "Release 2.5"
    assert (await client.delete(f"{API}/plans/{plan['id']}")).status_code == 204
    assert (await client.get(f"{API}/plans/{plan['id']}")).status_code == 404
    kept = (await client.get(f"{API}/runs/{run['id']}")).json()
    assert kept["plan_id"] is None
