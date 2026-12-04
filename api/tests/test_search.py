"""Global search (Ctrl K and Claude's search tool): key matches first, permissions per kind."""

from tests.helpers import API, add_user, create_project, role_ids, signup
from tests.test_runs import proj  # noqa: F401 - fixture

__all__ = ["proj"]


async def search(client, q, **params):
    r = await client.get(f"{API}/search", params={"q": q, **params})
    assert r.status_code == 200, r.text
    return {g["kind"]: g["items"] for g in r.json()["groups"]}


async def seed(client, pid):
    run = (await client.post(f"{API}/projects/{pid}/runs", json={"name": "Invoice regression"})).json()
    plan = (await client.post(f"{API}/projects/{pid}/plans", json={"name": "Invoice release"})).json()
    issue = (await client.post(f"{API}/projects/{pid}/issues", json={"title": "Invoice total off by a cent"})).json()
    req = (await client.post(f"{API}/projects/{pid}/requirements", json={"name": "Invoices add up", "external_id": "REQ-77"})).json()
    return run, plan, issue, req


async def test_finds_each_kind_with_paths(client, proj):  # noqa: F811
    pid = proj["pid"]
    run, plan, issue, req = await seed(client, pid)
    found = await search(client, "invoice")
    assert [c["key"] for c in found["case"]] == ["MM-3"]
    assert found["case"][0]["path"] == f"/projects/{pid}/cases?case={proj['cases'][2]['id']}"
    assert found["run"][0] == {
        "kind": "run", "id": run["id"], "key": "MM-R1", "title": "Invoice regression",
        "project_id": pid, "project_key": "MM", "path": f"/projects/{pid}/runs/{run['id']}",
    }
    assert found["plan"][0]["path"] == f"/projects/{pid}/plans/{plan['id']}"
    assert found["issue"][0]["path"] == f"/projects/{pid}/issues?issue={issue['id']}"
    assert found["requirement"][0]["key"] == "MM-Q1" and "project" not in found
    r = await client.get(f"{API}/search", params={"q": "invoice"})
    assert [g["kind"] for g in r.json()["groups"]] == ["case", "run", "plan", "issue", "requirement"]

    assert [p["key"] for p in (await search(client, "matter"))["project"]] == ["MM"]
    assert (await search(client, "req-77"))["requirement"][0]["title"] == "Invoices add up"
    assert await search(client, "x") == {}
    assert await search(client, "100%") == {}  # % and _ are literal
    assert await search(client, "  ") == {}


async def test_key_match_ranks_first(client, proj):  # noqa: F811
    pid, sched = proj["pid"], proj["sched"]
    for i in range(12):  # MM-4 .. MM-15, several with "1" in the title
        await client.post(f"{API}/projects/{pid}/cases", json={"section_id": sched["id"], "title": f"Task mm-1{i}"})
    found = await search(client, "mm-1", limit=3)
    assert found["case"][0]["key"] == "MM-1" and len(found["case"]) == 3
    await client.post(f"{API}/projects/{pid}/runs", json={"name": "First"})
    await client.post(f"{API}/projects/{pid}/runs", json={"name": "Second"})
    assert [r["key"] for r in (await search(client, "mm-r1"))["run"]] == ["MM-R1"]
    assert await search(client, "XX-R1") == {}  # unknown project key

    cid = proj["cases"][0]["id"]
    await client.patch(f"{API}/cases/{cid}", json={"version_no": 1, "user_story": "STORY-5", "external_id": "EXT-1"})
    assert [c["key"] for c in (await search(client, "story-5"))["case"]] == ["MM-1"]
    assert [c["key"] for c in (await search(client, "ext-1"))["case"]] == ["MM-1"]


async def test_permissions_per_kind(client, proj, make_client):  # noqa: F811
    pid = proj["pid"]
    await seed(client, pid)
    roles = await role_ids(client)
    tess = make_client()
    await add_user(client, tess, "Tess Tester", [(pid, roles["Tester"])])
    found = await search(tess, "invoice")
    assert set(found) == {"case", "run", "plan", "issue"}  # Testers can't see requirements

    r = await client.post(f"{API}/admin/roles", json={"name": "Contractor", "permissions": ["project.view", "test_run.view"]})
    cora = make_client()
    await add_user(client, cora, "Cora Contractor", [(pid, r.json()["id"])])
    assert set(await search(cora, "invoice")) == {"run", "plan"}

    outsider = make_client()
    await add_user(client, outsider, "Out Sider", [])
    assert await search(outsider, "invoice") == {}


async def test_deleted_and_other_orgs_excluded(client, proj, make_client):  # noqa: F811
    pid = proj["pid"]
    run, _, issue, _ = await seed(client, pid)
    await client.delete(f"{API}/runs/{run['id']}")
    await client.delete(f"{API}/issues/{issue['id']}")
    await client.delete(f"{API}/suites/{proj['billing']['id']}")  # takes MM-3 Send invoice with it
    found = await search(client, "invoice")
    assert set(found) == {"plan", "requirement"}

    other = make_client()
    await signup(other, org="Org B", name="Bea")
    p2 = await create_project(other, key="MM", name="Matter Manager B")
    r = await other.post(f"{API}/projects/{p2['id']}/plans", json={"name": "Invoice B"})
    assert r.status_code == 201, r.text
    assert [p["title"] for p in (await search(other, "invoice"))["plan"]] == ["Invoice B"]
    assert [p["title"] for p in (await search(client, "invoice"))["plan"]] == ["Invoice release"]

    await client.delete(f"{API}/projects/{pid}")
    assert await search(client, "invoice") == {}
