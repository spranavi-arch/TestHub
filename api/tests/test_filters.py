"""List filters (fixes from the 2026-12-04 filter audit)."""

from tests.helpers import API, add_user, create_project, role_ids
from tests.test_runs import make_run, proj  # noqa: F401 - fixture

__all__ = ["proj"]


async def test_search_is_literal_and_ignores_markup(client, proj):  # noqa: F811
    pid = proj["pid"]
    cases = lambda **p: client.get(f"{API}/projects/{pid}/cases", params=p)  # noqa: E731
    assert (await cases(q="_")).json()["total"] == 0  # % and _ are literal, not wildcards
    assert (await cases(q="%")).json()["total"] == 0
    assert (await cases(q="task")).json()["total"] == 2
    assert [c["key"] for c in (await cases(q="MM-3")).json()["items"]] == ["MM-3"]
    assert (await cases(q="PP-3")).json()["total"] == 0  # a key from another project

    run = await make_run(client, pid)
    rc = (await client.get(f"{API}/runs/{run['id']}/cases", params={"q": "_"})).json()
    assert rc["total"] == 0

    await client.post(f"{API}/projects/{pid}/issues", json={"title": "Totals", "description": "<p><strong>Wrong</strong> 100% of the time</p>"})
    issues = lambda q: client.get(f"{API}/projects/{pid}/issues", params={"q": q})  # noqa: E731
    assert (await issues("strong")).json()["total"] == 0  # the tag isn't text
    assert (await issues("wrong")).json()["total"] == 1
    assert (await issues("100%")).json()["total"] == 1
    assert (await issues("_")).json()["total"] == 0
    assert (await issues("MM-I1")).json()["total"] == 1
    assert (await issues("i1")).json()["total"] == 1
    assert (await issues("PP-I1")).json()["total"] == 0

    await client.post(f"{API}/projects/{pid}/requirements", json={"name": "Login", "description": "<p><em>Fast</em></p>"})
    reqs = lambda q: client.get(f"{API}/projects/{pid}/requirements", params={"q": q})  # noqa: E731
    assert len((await reqs("em")).json()) == 0
    assert len((await reqs("fast")).json()) == 1
    assert len((await reqs("MM-Q1")).json()) == 1


async def test_people_list_includes_admins(client, proj, make_client):  # noqa: F811
    pid = proj["pid"]
    roles = await role_ids(client)
    tess = make_client()
    await add_user(client, tess, "Tess Tester", [(pid, roles["Tester"])])
    other = make_client()
    await add_user(client, other, "Out Sider", [])
    people = (await tess.get(f"{API}/projects/{pid}/people")).json()
    assert [p["name"] for p in people] == ["Admin A", "Tess Tester"]  # the admin isn't a member but is listed
    assert (await other.get(f"{API}/projects/{pid}/people")).status_code in (403, 404)


async def test_audit_log_area_includes_bulk_actions(client, proj):  # noqa: F811
    pid = proj["pid"]
    await client.post(f"{API}/projects/{pid}/cases/bulk", json={"ids": [proj["cases"][0]["id"]], "action": "delete"})
    await client.delete(f"{API}/cases/{proj['cases'][1]['id']}")
    one = (await client.get(f"{API}/admin/audit-log", params={"action": "case."})).json()
    both = (await client.get(f"{API}/admin/audit-log", params={"action": "case.,cases."})).json()
    items = lambda r: r["items"] if isinstance(r, dict) else r  # noqa: E731
    assert {e["action"] for e in items(both)} >= {"cases.deleted", "case.deleted"}
    assert "cases.deleted" not in {e["action"] for e in items(one)}
    assert create_project  # noqa: B018 - keep the shared import list stable
