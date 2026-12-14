"""4F: assigning cases per person when creating a run, the preview's case ids, and paging run cases."""

from tests.helpers import API, add_user, role_ids, signup
from tests.test_comments import inbox
from tests.test_runs import make_run, me_id, proj, run_cases  # noqa: F401 - fixture

__all__ = ["proj"]


async def test_assign_per_case_on_create(client, proj, make_client):  # noqa: F811
    pid = proj["pid"]
    c1, c2, c3 = (c["id"] for c in proj["cases"])
    roles = await role_ids(client)
    tia, tom = make_client(), make_client()
    tia_id = (await add_user(client, tia, "Tia Tester", [(pid, roles["Tester"])]))["user"]["id"]
    tom_id = (await add_user(client, tom, "Tom Tester", [(pid, roles["Tester"])]))["user"]["id"]
    me = await me_id(client)

    # Per-case people; the rest go to assignee_id.
    run = await make_run(
        client, pid, assignee_id=me,
        assignments=[{"case_id": c1, "assignee_id": tia_id}, {"case_id": c3, "assignee_id": tia_id},
                     {"case_id": c2, "assignee_id": tom_id}],
    )
    who = {rc["key"]: rc["assignee_id"] for rc in await run_cases(client, run["id"])}
    assert who == {"MM-1": tia_id, "MM-2": tom_id, "MM-3": tia_id}
    # One notification each, with their own count.
    assert (await inbox(tia))["items"][0]["title"] == "Admin A assigned you 2 test cases in MM-R1 Regression"
    assert (await inbox(tom))["items"][0]["title"] == "Admin A assigned you 1 test case in MM-R1 Regression"

    # Explicitly unassigned cases stay unassigned even with assignee_id.
    run = await make_run(client, pid, assignee_id=tia_id, assignments=[{"case_id": c2, "assignee_id": None}])
    who = {rc["key"]: rc["assignee_id"] for rc in await run_cases(client, run["id"])}
    assert who == {"MM-1": tia_id, "MM-2": None, "MM-3": tia_id}

    # A case outside the selection, or a person who can't be assigned: 422, nothing created.
    manual = {"mode": "manual", "case_ids": [c1]}
    r = await client.post(f"{API}/projects/{pid}/runs", json={
        "name": "Bad", "selection": manual, "assignments": [{"case_id": c2, "assignee_id": tia_id}],
    })
    assert r.status_code == 422 and "aren't in this run" in r.text
    outsider = make_client()
    out_id = (await add_user(client, outsider, "Out Sider", []))["user"]["id"]
    r = await client.post(f"{API}/projects/{pid}/runs", json={
        "name": "Bad", "assignments": [{"case_id": c1, "assignee_id": out_id}],
    })
    assert r.status_code == 422, r.text
    other = make_client()
    await signup(other, org="Org B", name="Bea")
    r = await client.post(f"{API}/projects/{pid}/runs", json={
        "name": "Bad", "assignments": [{"case_id": c1, "assignee_id": await me_id(other)}],
    })
    assert r.status_code == 422, r.text
    assert len((await client.get(f"{API}/projects/{pid}/runs")).json()) == 2


async def test_preview_lists_case_ids_and_run_cases_page(client, proj):  # noqa: F811
    pid = proj["pid"]
    sel = {"mode": "filter", "filter": {"priorities": ["high"]}}
    r = (await client.post(f"{API}/projects/{pid}/runs/preview", json=sel)).json()
    assert r["count"] == 2 and set(r["case_ids"]) == {proj["cases"][0]["id"], proj["cases"][2]["id"]}

    run = await make_run(client, pid)
    first = await client.get(f"{API}/runs/{run['id']}/cases", params={"limit": 2, "offset": 0})
    second = await client.get(f"{API}/runs/{run['id']}/cases", params={"limit": 2, "offset": 2})
    assert first.json()["total"] == 3 and second.json()["total"] == 3
    keys = [i["key"] for i in first.json()["items"] + second.json()["items"]]
    assert keys == ["MM-1", "MM-2", "MM-3"]
