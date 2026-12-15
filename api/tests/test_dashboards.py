"""Project dashboard, execution matrix, and the run dashboard additions (slice 2D)."""

from sqlalchemy import text

from tests.helpers import API, add_user, role_ids
from tests.test_repository import make_case
from tests.test_runs import add_result, make_run, proj, run_cases, statuses  # noqa: F401 - fixture

__all__ = ["proj"]


async def dashboard(client, pid, **params):
    r = await client.get(f"{API}/projects/{pid}/dashboard", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def counts(items, s):
    """[{status_id, count}] -> {system_key: count}"""
    by_id = {v["id"]: k for k, v in s.items()}
    return {by_id[c["status_id"]]: c["count"] for c in items}


async def test_project_dashboard_numbers(client, proj, owner_engine):  # noqa: F811
    pid = proj["pid"]
    s = await statuses(client)
    me = (await client.get(f"{API}/me")).json()["user"]["id"]
    run = await make_run(client, pid, assignee_id=me, deadline="2099-12-31")
    rcs = {c["title"]: c for c in await run_cases(client, run["id"])}
    await add_result(client, rcs["Create a task"]["id"], s["passed"]["id"], time_spent_min=10)
    await add_result(client, rcs["Send invoice"]["id"], s["failed"]["id"], time_spent_min=5)
    # A locked run doesn't count as active, but its results are still results.
    closed = await make_run(client, pid, name="Last sprint")
    await add_result(client, (await run_cases(client, closed["id"]))[0]["id"], s["failed"]["id"])
    await client.post(f"{API}/runs/{closed['id']}/lock")
    await client.post(f"{API}/projects/{pid}/issues", json={"title": "Bug"})
    resolved = (await client.post(f"{API}/projects/{pid}/issues", json={"title": "Old"})).json()
    await client.post(f"{API}/issues/{resolved['id']}/transition", json={"status": "resolved"})

    d = await dashboard(client, pid, days=7)
    t = d["tiles"]
    assert t["cases"] == 3 and t["active_runs"] == 1 and t["active_total"] == 3
    assert t["active_completed"] == 2 and t["percent_complete"] == 67
    assert t["results"] == 3 and t["passed"] == 1 and t["percent_passed"] == 33
    assert t["open_issues"] == 1 and t["overdue_runs"] == 0
    assert counts(d["status_breakdown"], s) == {"passed": 1, "failed": 1, "untested": 1}
    assert len(d["daily"]) == 7 and counts(d["daily"][-1]["counts"], s) == {"passed": 1, "failed": 2}
    assert sum(len(x["counts"]) for x in d["daily"][:-1]) == 0

    admin_row = next(w for w in d["workload"] if w["user_id"] == me)
    assert admin_row["assigned"] == 3 and admin_row["completed"] == 2 and admin_row["results"] == 3
    assert admin_row["time_spent_minutes"] == 15

    suites = {f["suite_name"]: f for f in d["failure_by_suite"]}
    assert suites["Billing"]["failed"] == 1 and suites["Billing"]["rate"] == 100.0
    assert suites["Tasks"]["total"] == 2 and suites["Tasks"]["rate"] == 50.0
    assert d["failure_by_suite"][0]["suite_name"] == "Billing"  # worst first

    # Results older than the range drop out; an overdue run is counted.
    async with owner_engine.begin() as conn:
        await conn.execute(text("UPDATE results SET created_at = now() - interval '20 days'"))
        await conn.execute(text("UPDATE test_runs SET deadline = current_date - 1 WHERE name = 'Regression'"))
    d = await dashboard(client, pid, days=7)
    assert d["tiles"]["results"] == 0 and d["tiles"]["percent_passed"] is None and d["failure_by_suite"] == []
    assert d["tiles"]["overdue_runs"] == 1
    assert (await dashboard(client, pid, days=30))["tiles"]["results"] == 3


async def test_execution_matrix(client, proj):  # noqa: F811
    pid = proj["pid"]
    s = await statuses(client)
    assert (await client.get(f"{API}/projects/{pid}/dashboard/matrix")).json()["runs"] == []
    r1 = await make_run(client, pid, name="Sprint 1")
    r2 = await make_run(client, pid, name="Sprint 2", selection={"mode": "manual", "case_ids": [proj["cases"][0]["id"]]})
    by_title = {c["title"]: c for c in await run_cases(client, r1["id"])}
    await add_result(client, by_title["Send invoice"]["id"], s["failed"]["id"])
    await add_result(client, (await run_cases(client, r2["id"]))[0]["id"], s["passed"]["id"])

    m = (await client.get(f"{API}/projects/{pid}/dashboard/matrix")).json()
    assert [r["name"] for r in m["runs"]] == ["Sprint 1", "Sprint 2"]  # oldest first
    assert [r["title"] for r in m["rows"]] == ["Send invoice", "Create a task", "Edit a task"]  # failing first
    rows = {r["title"]: r for r in m["rows"]}
    assert rows["Send invoice"]["cells"] == [s["failed"]["id"], None] and rows["Send invoice"]["failures"] == 1
    assert rows["Create a task"]["cells"] == [s["untested"]["id"], s["passed"]["id"]]
    assert not m["limited"] and m["total_cases"] == 3

    m = (await client.get(f"{API}/projects/{pid}/dashboard/matrix", params={"failing_only": True})).json()
    assert [r["title"] for r in m["rows"]] == ["Send invoice"]
    m = (await client.get(f"{API}/projects/{pid}/dashboard/matrix", params={"suite_id": proj["tasks"]["id"]})).json()
    assert {r["suite_name"] for r in m["rows"]} == {"Tasks"}
    m = (await client.get(f"{API}/projects/{pid}/dashboard/matrix", params={"runs": 1})).json()
    assert [r["name"] for r in m["runs"]] == ["Sprint 2"]


async def test_matrix_caps_rows(client, proj):  # noqa: F811
    pid = proj["pid"]
    for i in range(200):
        await make_case(client, pid, proj["sched"]["id"], f"Bulk {i}")
    await make_run(client, pid)
    m = (await client.get(f"{API}/projects/{pid}/dashboard/matrix")).json()
    assert len(m["rows"]) == 200 and m["total_cases"] == 203 and m["limited"]


async def test_run_dashboard_additions_and_section_filter(client, proj, make_client):  # noqa: F811
    pid = proj["pid"]
    s = await statuses(client)
    plan = (await client.post(f"{API}/projects/{pid}/plans", json={"name": "Release 2.4"})).json()
    run = await make_run(client, pid, plan_id=plan["id"], description="<p>Smoke before release</p>")
    by_title = {c["title"]: c for c in await run_cases(client, run["id"])}
    await add_result(client, by_title["Create a task"]["id"], s["failed"]["id"], time_spent_min=7)
    await add_result(client, by_title["Send invoice"]["id"], s["passed"]["id"])

    d = (await client.get(f"{API}/runs/{run['id']}/dashboard")).json()
    assert counts(d["status_counts"], s) == {"passed": 1, "failed": 1, "untested": 1}
    sections = [(b["suite_name"], b["section_name"], b["total"]) for b in d["breakdown_by_section"]]
    assert sections == [("Tasks", "Scheduling", 2), ("Billing", "Invoices", 1)]
    assert {f["suite_name"]: f["rate"] for f in d["failure_by_suite"]} == {"Tasks": 100.0, "Billing": 0.0}
    assert [r["title"] for r in d["recent_results"]] == ["Send invoice", "Create a task"]
    assert d["recent_results"][0]["case_key"] == "MM-3" and d["recent_results"][0]["by_name"] == "Admin A"
    det = d["details"]
    assert det["plan_key"] == "MM-P1" and det["plan_name"] == "Release 2.4" and det["created_by_name"] == "Admin A"
    assert det["selection_summary"].startswith("Every test case") and not det["is_locked"]

    # Testers still see the run dashboard, but not other people's time.
    roles = await role_ids(client)
    tester = make_client()
    await add_user(client, tester, "Tia Tester", [(pid, roles["Tester"])])
    td = (await tester.get(f"{API}/runs/{run['id']}/dashboard")).json()
    assert td["total_time_spent_minutes"] is None and td["status_counts"]
    assert (await tester.get(f"{API}/projects/{pid}/dashboard")).status_code == 403
    assert (await tester.get(f"{API}/projects/{pid}/dashboard/matrix")).status_code == 403

    # Section filter on the run's case list.
    r = await client.get(f"{API}/runs/{run['id']}/cases", params={"section_id": proj["invoices"]["id"]})
    assert [c["title"] for c in r.json()["items"]] == ["Send invoice"]
    r = await client.get(
        f"{API}/runs/{run['id']}/cases", params={"section_id": [proj["invoices"]["id"], proj["sched"]["id"]]}
    )
    assert r.json()["total"] == 3


async def test_dashboards_are_cached_for_a_minute(client, proj, monkeypatch):  # noqa: F811
    """5D-L: the project dashboard, matrix and overview are kept for dashboard_cache_seconds."""
    from app.config import settings
    from app.core import cache

    pid = proj["pid"]
    s = await statuses(client)
    run = await make_run(client, pid)
    rcs = await run_cases(client, run["id"])
    monkeypatch.setattr(settings, "dashboard_cache_seconds", 60)
    cache.clear()
    try:
        assert (await dashboard(client, pid, days=7))["tiles"]["results"] == 0
        overview = (await client.get(f"{API}/overview", params={"days": 7})).json()
        assert overview["projects"][0]["results"] == 0
        await add_result(client, rcs[0]["id"], s["passed"]["id"])
        # Still the kept answers...
        assert (await dashboard(client, pid, days=7))["tiles"]["results"] == 0
        assert (await client.get(f"{API}/overview", params={"days": 7})).json()["projects"][0]["results"] == 0
        # ...but another period is its own answer.
        assert (await dashboard(client, pid, days=30))["tiles"]["results"] == 1
        # Past the minute, the old answer is still served at once while a new one is worked out.
        cache.age_all(61)
        assert (await dashboard(client, pid, days=7))["tiles"]["results"] == 0
        assert (await client.get(f"{API}/overview", params={"days": 7})).json()["projects"][0]["results"] == 0
        await cache.wait_for_refreshes()
        assert (await dashboard(client, pid, days=7))["tiles"]["results"] == 1
        assert (await client.get(f"{API}/overview", params={"days": 7})).json()["projects"][0]["results"] == 1
        # Much older answers (the app slept) are worked out again before answering.
        await add_result(client, rcs[1]["id"], s["failed"]["id"])
        cache.age_all(cache.STALE_LIMIT + 1)
        assert (await dashboard(client, pid, days=7))["tiles"]["results"] == 2
    finally:
        await cache.wait_for_refreshes()
        cache.clear()
