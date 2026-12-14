"""4C: the all-projects overview, the dashboard's repository block and flaky flag, and the
uncovered-requirements filter. (The CSV downloads moved to Reports in 4F: test_reports.py.)"""

from sqlalchemy import text

from tests.helpers import API, add_user, create_project, role_ids, signup
from tests.test_repository import make_case, make_section, make_suite
from tests.test_runs import add_result, make_run, proj, run_cases, statuses  # noqa: F401 - fixture

__all__ = ["proj"]


async def overview(client, **params):
    r = await client.get(f"{API}/overview", params=params)
    assert r.status_code == 200, r.text
    return r.json()


async def automate(client, pid, case_ids):
    r = await client.post(f"{API}/projects/{pid}/cases/bulk", json={"ids": case_ids, "action": "update", "is_automated": True})
    assert r.status_code == 200, r.text


async def test_overview_numbers(client, proj, owner_engine):  # noqa: F811
    pid, s = proj["pid"], await statuses(client)
    me = (await client.get(f"{API}/me")).json()["user"]["id"]
    await automate(client, pid, [proj["cases"][0]["id"]])
    run = await make_run(client, pid, assignee_id=me)
    rcs = {c["title"]: c for c in await run_cases(client, run["id"])}
    await add_result(client, rcs["Create a task"]["id"], s["passed"]["id"])
    await add_result(client, rcs["Send invoice"]["id"], s["failed"]["id"])
    late = await make_run(client, pid, name="Late")
    async with owner_engine.begin() as conn:  # overdue: deadline passed, cases still untested
        await conn.execute(text("UPDATE test_runs SET deadline = current_date - 3 WHERE id = :id"), {"id": late["id"]})
    await client.post(f"{API}/projects/{pid}/issues", json={"title": "Bug"})
    other = await create_project(client, key="OP", name="Other project")
    section = await make_section(client, (await make_suite(client, other["id"], "Main"))["id"], "General")
    await make_case(client, other["id"], section["id"], "Lonely case")

    o = await overview(client, days=7)
    assert [p["key"] for p in o["projects"]] == ["MM", "OP"]  # by name
    mm, op = o["projects"]
    assert (mm["cases"], mm["automated"], mm["percent_automated"]) == (3, 1, 33)
    assert (mm["active_runs"], mm["overdue_runs"], mm["open_issues"]) == (2, 1, 1)
    assert (mm["results"], mm["passed"], mm["failed"], mm["percent_passed"]) == (2, 1, 1, 50)
    assert (op["cases"], op["results"], op["percent_passed"], op["active_runs"]) == (1, 0, None, 0)

    [person] = o["people"]
    assert person["user_id"] == me and person["results"] == 2 and person["projects"] == 1
    assert person["remaining"] == 1  # Edit a task is still untested; Late's cases are unassigned

    # The same numbers as the project dashboard.
    d = (await client.get(f"{API}/projects/{pid}/dashboard", params={"days": 7})).json()["tiles"]
    assert (d["results"], d["percent_passed"], d["open_issues"], d["overdue_runs"]) == (2, 50, 1, 1)



async def test_overview_only_covers_projects_with_dashboard_view(client, proj, make_client):  # noqa: F811
    roles = await role_ids(client)
    other = await create_project(client, key="OP", name="Other project")
    lead, tess, nobody = make_client(), make_client(), make_client()
    await add_user(client, lead, "Lee Lead", [(proj["pid"], roles["Lead"])])
    await add_user(client, tess, "Tess Tester", [(proj["pid"], roles["Tester"]), (other["id"], roles["Tester"])])
    await add_user(client, nobody, "No Body", [])

    assert [p["key"] for p in (await overview(lead))["projects"]] == ["MM"]
    assert (await overview(tess))["projects"] == []  # Testers have no Dashboard › View
    assert (await overview(nobody)) | {"since": None} == {"days": 30, "since": None, "projects": [], "people": []}
    assert [p["key"] for p in (await overview(client))["projects"]] == ["MM", "OP"]  # admin: everything

    b = make_client()
    await signup(b, org="Org B", name="Bea")
    await create_project(b, key="BB", name="B project")
    assert [p["key"] for p in (await overview(b))["projects"]] == ["BB"]
    assert [p["key"] for p in (await overview(client))["projects"]] == ["MM", "OP"]


async def test_deleted_things_drop_out(client, proj):  # noqa: F811
    pid, s = proj["pid"], await statuses(client)
    run = await make_run(client, pid)
    await add_result(client, (await run_cases(client, run["id"]))[0]["id"], s["failed"]["id"])
    assert (await overview(client))["projects"][0]["results"] == 1
    assert (await client.delete(f"{API}/runs/{run['id']}")).status_code == 204
    assert (await client.delete(f"{API}/suites/{proj['billing']['id']}")).status_code == 204
    [mm] = (await overview(client))["projects"]
    assert (mm["results"], mm["active_runs"], mm["cases"]) == (0, 0, 2)
    repo = (await client.get(f"{API}/projects/{pid}/dashboard")).json()["repository"]
    assert repo["cases"] == 2 and [x["suite_name"] for x in repo["by_suite"]] == ["Tasks"]


async def test_repository_block(client, proj, make_client):  # noqa: F811
    pid = proj["pid"]
    await automate(client, pid, [proj["cases"][0]["id"], proj["cases"][2]["id"]])
    covered = (await client.post(f"{API}/projects/{pid}/requirements", json={"name": "Tasks work"})).json()
    await client.post(f"{API}/projects/{pid}/requirements", json={"name": "Nobody tests this"})
    by_ref = (await client.post(f"{API}/projects/{pid}/requirements", json={"name": "Via reference", "external_id": "JIRA-9"})).json()
    r = await client.put(f"{API}/requirements/{covered['id']}/cases", json={"case_ids": [proj["cases"][0]["id"]]})
    assert r.status_code == 200, r.text
    case = proj["cases"][1]
    r = await client.patch(f"{API}/cases/{case['id']}", json={"version_no": case["version_no"], "references": ["jira-9"]})
    assert r.status_code == 200, r.text

    repo = (await client.get(f"{API}/projects/{pid}/dashboard")).json()["repository"]
    assert (repo["cases"], repo["automated"], repo["percent_automated"]) == (3, 2, 67)
    assert {x["label"]: x["count"] for x in repo["by_priority"]} == {"critical": 0, "high": 2, "medium": 0, "low": 1}
    assert [(x["suite_name"], x["cases"], x["automated"]) for x in repo["by_suite"]] == [("Tasks", 2, 1), ("Billing", 1, 1)]
    assert sum(x["count"] for x in repo["by_type"]) == 3
    assert (repo["requirements"], repo["uncovered_requirements"]) == (3, 1)


    # The uncovered filter on the requirements list.
    rs = (await client.get(f"{API}/projects/{pid}/requirements", params={"uncovered": True})).json()
    assert [x["name"] for x in rs] == ["Nobody tests this"]
    assert by_ref["id"] not in {x["id"] for x in rs}

    # Someone with Dashboard › View but not Requirements › View gets no requirement numbers.
    custom = await client.post(
        f"{API}/admin/roles", json={"name": "Watcher", "permissions": ["project.view", "dashboard.view", "test_case.view"]}
    )
    assert custom.status_code == 201, custom.text
    watcher = make_client()
    await add_user(client, watcher, "Wat Cher", [(pid, custom.json()["id"])])
    seen = (await watcher.get(f"{API}/projects/{pid}/dashboard")).json()["repository"]
    assert seen["cases"] == 3 and seen["requirements"] is None and seen["uncovered_requirements"] is None


async def test_flaky_flag(client, proj, make_client):  # noqa: F811
    pid, s = proj["pid"], await statuses(client)
    for status in ("failed", "passed", "failed"):
        run = await make_run(client, pid, name=f"Run {status}")
        rcs = {c["title"]: c for c in await run_cases(client, run["id"])}
        await add_result(client, rcs["Create a task"]["id"], s[status]["id"])  # flips: flaky
        await add_result(client, rcs["Send invoice"]["id"], s["failed"]["id"])  # always fails: not flaky
    m = (await client.get(f"{API}/projects/{pid}/dashboard/matrix")).json()
    flags = {r["title"]: r["flaky"] for r in m["rows"]}
    assert flags == {"Create a task": True, "Send invoice": False, "Edit a task": False} and m["flaky_cases"] == 1
    only = (await client.get(f"{API}/projects/{pid}/dashboard/matrix", params={"flaky_only": True})).json()
    assert [r["title"] for r in only["rows"]] == ["Create a task"]
