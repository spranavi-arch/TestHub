"""Run dashboard, My Work, onboarding, and editing pending invites."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from tests.helpers import API, accept, add_user, create_project, invite, role_ids, signup, token_from_url, unique_email
from tests.test_repository import make_case, make_section, make_suite
from tests.test_runs import add_result, make_run, me_id, run_cases, statuses


async def _project(client, key="MM"):
    project = await create_project(client, key=key, name=f"Project {key}")
    section = await make_section(client, (await make_suite(client, project["id"]))["id"])
    cases = [await make_case(client, project["id"], section["id"], f"Case {i}", estimate_minutes=10 * i) for i in range(1, 5)]
    return project["id"], cases


async def test_burndown_counts_final_results_per_day(client, owner_engine):
    await signup(client)
    pid, _ = await _project(client)
    today = datetime.now(UTC).date()
    run = await make_run(client, pid, deadline=str(today + timedelta(days=2)))
    s = await statuses(client)
    items = await run_cases(client, run["id"])
    # Day 0: one Passed. Day 1: one Failed and one Retest (not final). Today (day 3): one Blocked.
    for rc, key in ((items[0], "passed"), (items[1], "failed"), (items[2], "retest"), (items[3], "blocked")):
        assert (await add_result(client, rc["id"], s[key]["id"])).status_code == 201
    start = datetime.now(UTC) - timedelta(days=3)
    async with owner_engine.begin() as conn:
        await conn.execute(text("UPDATE test_runs SET created_at = :t WHERE id = :id"), {"t": start, "id": run["id"]})
        for rc, days in ((items[0], 0), (items[1], 1), (items[2], 1)):
            await conn.execute(
                text("UPDATE results SET created_at = :t WHERE run_case_id = :id"), {"t": start + timedelta(days=days), "id": rc["id"]}
            )
    dash = (await client.get(f"{API}/runs/{run['id']}/dashboard")).json()
    points = dash["burndown"]
    # Start 3 days ago, deadline is 2 days from now: 6 days.
    assert len(points) == 6
    assert [p["remaining"] for p in points] == [3, 2, 2, 1, None, None]
    # Ideal: 4 cases over the 5 days from start to deadline.
    assert points[0]["ideal"] == 4 and points[-1]["ideal"] == 0
    assert dash["run"]["percent_complete"] == 75  # Passed, Failed, Blocked are final; Retest isn't (rule 7)


async def test_workload_and_rule5_time_visibility(client, make_client):
    await signup(client)
    pid, _ = await _project(client)
    roles = await role_ids(client)
    tester, lead = make_client(), make_client()
    await add_user(client, tester, "Tess Tester", [(pid, roles["Tester"])])
    await add_user(client, lead, "Leo Lead", [(pid, roles["Lead"])])
    run = await make_run(client, pid)
    items = await run_cases(client, run["id"])
    tess = await me_id(tester)
    await client.post(f"{API}/runs/{run['id']}/assign", json={"run_case_ids": [i["id"] for i in items[:3]], "assignee_id": tess})
    s = await statuses(client)
    await add_result(tester, items[0]["id"], s["passed"]["id"], time_spent_min=12)
    await add_result(tester, items[1]["id"], s["retest"]["id"], time_spent_min=8)
    await add_result(lead, items[3]["id"], s["failed"]["id"], time_spent_min=30)

    full = (await lead.get(f"{API}/runs/{run['id']}/dashboard")).json()  # Lead has Dashboard › View
    rows = {r["name"]: r for r in full["workload"]}
    assert rows["Tess Tester"] == {
        "user_id": tess, "name": "Tess Tester", "cases": 3, "completed": 1, "estimate_minutes": 10 + 20 + 30, "time_spent_minutes": 20,
    }
    assert rows["Unassigned"]["cases"] == 1 and rows["Unassigned"]["completed"] == 1
    assert rows["Leo Lead"]["time_spent_minutes"] == 30 and rows["Leo Lead"]["cases"] == 0
    assert full["total_time_spent_minutes"] == 50 and full["total_estimate_minutes"] == 100
    assert full["can_see_everyones_time"] is True

    # Rule 5: the Tester role has no Dashboard › View, so only their own time is shown.
    limited = (await tester.get(f"{API}/runs/{run['id']}/dashboard")).json()
    rows = {r["name"]: r for r in limited["workload"]}
    assert rows["Tess Tester"]["time_spent_minutes"] == 20
    assert rows["Leo Lead"]["time_spent_minutes"] is None
    assert limited["total_time_spent_minutes"] is None and limited["can_see_everyones_time"] is False
    assert rows["Tess Tester"]["estimate_minutes"] == 60  # estimates aren't hidden


async def test_my_work_lists_my_runs_and_queue(client, make_client):
    await signup(client)
    roles = await role_ids(client)
    pid, _ = await _project(client)
    pid2, _ = await _project(client, key="BB")
    tester = make_client()
    await add_user(client, tester, "Tess Tester", [(pid, roles["Tester"]), (pid2, roles["Tester"])])
    tess = await me_id(tester)
    soon = str(datetime.now(UTC).date() + timedelta(days=1))
    run_a = await make_run(client, pid, name="Smoke", assignee_id=tess, deadline=soon)
    run_b = await make_run(client, pid2, name="Billing")
    b_items = await run_cases(client, run_b["id"])
    await client.post(f"{API}/runs/{run_b['id']}/assign", json={"run_case_ids": [b_items[0]["id"]], "assignee_id": tess})
    s = await statuses(client)
    a_items = await run_cases(client, run_a["id"])
    await add_result(tester, a_items[0]["id"], s["passed"]["id"])
    await add_result(tester, a_items[1]["id"], s["retest"]["id"])

    work = (await tester.get(f"{API}/me/work")).json()
    assert [(r["key"], r["my_total"], r["my_completed"]) for r in work["runs"]] == [("MM-R1", 4, 1), ("BB-R1", 1, 0)]
    keys = [q["key"] for q in work["queue"]]
    assert keys == ["MM-2", "MM-3", "MM-4", "BB-1"]  # Retest isn't final, so MM-2 stays; deadline first
    assert work["queue"][0]["run_key"] == "MM-R1"

    # Locked runs leave My Work; the admin has nothing assigned.
    await client.post(f"{API}/runs/{run_a['id']}/lock")
    work = (await tester.get(f"{API}/me/work")).json()
    assert [r["key"] for r in work["runs"]] == ["BB-R1"] and [q["key"] for q in work["queue"]] == ["BB-1"]
    assert (await client.get(f"{API}/me/work")).json() == {"runs": [], "queue": []}


async def test_onboarding_answers_drive_the_checklist(client, make_client):
    await signup(client)
    state = (await client.get(f"{API}/org/onboarding")).json()
    assert state["answered"] is False and state["dismissed"] is False
    assert [i["key"] for i in state["checklist"]] == ["create_project", "invite_team", "import_cases", "first_run"]

    r = await client.patch(f"{API}/org/onboarding", json={"current_tool": "spreadsheets", "automation": "playwright", "tracker": "azure_devops"})
    state = r.json()
    assert state["answered"] is True and state["current_tool"] == "spreadsheets"
    items = {i["key"]: i for i in state["checklist"]}
    assert list(items) == ["create_project", "invite_team", "import_cases", "first_run", "connect_automation", "connect_tracker"]
    assert items["connect_tracker"]["coming_soon"] is True
    assert not any(i["done"] for i in items.values())

    pid, _ = await _project(client)
    await invite(client, unique_email("someone"))
    await make_run(client, pid)
    items = {i["key"]: i for i in (await client.get(f"{API}/org/onboarding")).json()["checklist"]}
    assert items["create_project"]["done"] and items["invite_team"]["done"] and items["first_run"]["done"]
    assert not items["import_cases"]["done"]

    r = await client.patch(f"{API}/org/onboarding", json={"current_tool": "none", "automation": "none", "tracker": "none", "dismissed": True})
    state = r.json()
    assert state["dismissed"] is True
    assert [i["key"] for i in state["checklist"]] == ["create_project", "invite_team", "first_run"]
    assert (await client.patch(f"{API}/org/onboarding", json={"tracker": "trello"})).status_code == 422

    member = make_client()
    await add_user(client, member, "Mo Member")
    assert (await member.get(f"{API}/org/onboarding")).status_code == 403
    assert (await member.patch(f"{API}/org/onboarding", json={"dismissed": True})).status_code == 403


async def test_edit_pending_invite(client, make_client):
    await signup(client)
    roles = await role_ids(client)
    p1 = await create_project(client, key="AA", name="Alpha")
    p2 = await create_project(client, key="BB", name="Beta")
    inv = await invite(client, unique_email("newbie"), [(p1["id"], roles["Tester"])])
    r = await client.patch(
        f"{API}/admin/invites/{inv['id']}",
        json={"project_roles": [{"project_id": p1["id"], "role_id": roles["Tester"]}, {"project_id": p2["id"], "role_id": roles["Lead"]}]},
    )
    assert r.status_code == 200, r.text
    assert len(r.json()["project_roles"]) == 2
    # Accepting gives the edited access.
    newbie = make_client()
    assert (await accept(newbie, token_from_url(inv["invite_url"]), "New Bie")).status_code == 200
    me = (await newbie.get(f"{API}/me")).json()
    perms = {p["key"]: p["permissions"] for p in me["projects"]}
    assert set(perms) == {"AA", "BB"}
    assert "test_case.edit" not in perms["AA"] and "test_case.edit" in perms["BB"]  # Tester vs Lead
    # An accepted invite can't be edited; unknown roles are refused.
    assert (await client.patch(f"{API}/admin/invites/{inv['id']}", json={"is_admin": True})).status_code == 404
    other = await invite(client, unique_email("other"))
    bad = {"project_roles": [{"project_id": p1["id"], "role_id": p1["id"]}]}
    assert (await client.patch(f"{API}/admin/invites/{other['id']}", json=bad)).status_code == 422
    assert (await newbie.patch(f"{API}/admin/invites/{other['id']}", json={"is_admin": True})).status_code == 403
