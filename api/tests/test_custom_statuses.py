"""4E: custom result statuses (up to five), and what they count as."""

from tests.helpers import API, add_user, role_ids
from tests.test_runs import add_result, make_run, proj, run_cases, statuses  # noqa: F401 - fixture

__all__ = ["proj"]


async def add_status(client, name, color="#f59e0b", is_final=False, expect=201):
    r = await client.post(f"{API}/admin/result-statuses", json={"name": name, "color": color, "is_final": is_final})
    assert r.status_code == expect, r.text
    return r.json()


async def test_add_up_to_five(client, proj, make_client):  # noqa: F811
    deferred = await add_status(client, "Deferred", is_final=True)
    assert (deferred["slot"], deferred["system_key"], deferred["is_active"]) == (6, "custom6", True)
    listed = (await client.get(f"{API}/result-statuses")).json()
    assert listed[-1]["name"] == "Deferred" and len(listed) == 6
    await add_status(client, "deferred", expect=422)  # names must differ
    await add_status(client, "passed", expect=422)
    for name in ("Skipped", "Flaky", "Needs data", "Waiting"):
        await add_status(client, name)
    await add_status(client, "One more", expect=409)

    roles = await role_ids(client)
    lee = make_client()
    await add_user(client, lee, "Lee Lead", [(proj["pid"], roles["Lead"])])
    r = await lee.post(f"{API}/admin/result-statuses", json={"name": "Mine", "color": "#000000"})
    assert r.status_code == 403
    assert (await lee.patch(f"{API}/admin/result-statuses/{deferred['id']}", json={"is_active": False})).status_code == 403


async def test_custom_status_counts_as_complete_not_passed(client, proj):  # noqa: F811
    pid, s = proj["pid"], await statuses(client)
    deferred = await add_status(client, "Deferred", is_final=True)
    waiting = await add_status(client, "Waiting")  # not final
    run = await make_run(client, pid)
    rcs = {c["title"]: c for c in await run_cases(client, run["id"])}
    assert (await add_result(client, rcs["Create a task"]["id"], deferred["id"])).status_code == 201
    assert (await add_result(client, rcs["Edit a task"]["id"], waiting["id"])).status_code == 201
    assert (await add_result(client, rcs["Send invoice"]["id"], s["passed"]["id"])).status_code == 201

    r = (await client.get(f"{API}/runs/{run['id']}")).json()
    assert (r["completed"], r["percent_complete"]) == (2, 67)  # Deferred and Passed
    tiles = (await client.get(f"{API}/projects/{pid}/dashboard")).json()["tiles"]
    assert (tiles["passed"], tiles["results"], tiles["percent_passed"]) == (1, 3, 33)
    assert (await client.get(f"{API}/projects/{pid}/dashboard/matrix")).json()["rows"]  # renders with a custom status

    # A requirement covered by a case in a custom status is in progress.
    req = (await client.post(f"{API}/projects/{pid}/requirements", json={"name": "Tasks work"})).json()
    await client.put(f"{API}/requirements/{req['id']}/cases", json={"case_ids": [proj["cases"][0]["id"]]})
    assert (await client.get(f"{API}/requirements/{req['id']}")).json()["status"] == "in_progress"


async def test_deactivate_and_reactivate(client, proj):  # noqa: F811
    deferred = await add_status(client, "Deferred", is_final=True)
    run = await make_run(client, proj["pid"])
    rc = (await run_cases(client, run["id"]))[0]
    await add_result(client, rc["id"], deferred["id"])

    r = await client.patch(f"{API}/admin/result-statuses/{deferred['id']}", json={"is_active": False})
    assert r.status_code == 200 and r.json()["is_active"] is False
    assert "Deferred" not in [x["name"] for x in (await client.get(f"{API}/result-statuses")).json()]
    everything = (await client.get(f"{API}/result-statuses", params={"all": True})).json()
    assert everything[-1]["name"] == "Deferred" and everything[-1]["is_active"] is False
    assert (await add_result(client, rc["id"], deferred["id"])).status_code == 422  # can't be picked
    assert (await client.get(f"{API}/run-cases/{rc['id']}")).json()["status_id"] == deferred["id"]  # old result keeps it
    # Still counted: the run stays complete for that case.
    assert (await client.get(f"{API}/runs/{run['id']}")).json()["completed"] == 1

    # A new status may take the name while it's inactive; then reactivating needs a rename first.
    await add_status(client, "Deferred")
    r = await client.patch(f"{API}/admin/result-statuses/{deferred['id']}", json={"is_active": True})
    assert r.status_code == 422
    other = next(x for x in (await client.get(f"{API}/result-statuses")).json() if x["name"] == "Deferred")
    await client.patch(f"{API}/admin/result-statuses/{other['id']}", json={"is_active": False})
    r = await client.patch(f"{API}/admin/result-statuses/{deferred['id']}", json={"is_active": True, "is_final": False})
    assert r.status_code == 200 and r.json()["is_active"] and not r.json()["is_final"]
    active = (await client.get(f"{API}/result-statuses")).json()
    assert active[-1]["name"] == "Deferred"  # back at the end of the order


async def test_built_in_statuses_keep_their_meaning(client, proj):  # noqa: F811
    s = await statuses(client)
    for key in ("passed", "blocked", "untested"):
        r = await client.patch(f"{API}/admin/result-statuses/{s[key]['id']}", json={"is_final": not s[key]["is_final"]})
        assert r.status_code == 422
    r = await client.patch(f"{API}/admin/result-statuses/{s['retest']['id']}", json={"is_active": False})
    assert r.status_code == 422
    # Renaming and reordering still works, including custom ones.
    custom = await add_status(client, "Deferred")
    current = (await client.get(f"{API}/result-statuses")).json()
    body = [{"id": x["id"], "name": "Skip" if x["id"] == custom["id"] else x["name"], "color": x["color"]} for x in reversed(current)]
    r = await client.put(f"{API}/admin/result-statuses", json={"statuses": body})
    assert r.status_code == 200 and r.json()[0]["name"] == "Skip"
