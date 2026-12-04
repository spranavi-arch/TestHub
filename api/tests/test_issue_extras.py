"""4E: issue estimate and time spent, files on issues, and bulk delete."""

import httpx

from app.core.jobs import run_pending_jobs
from tests.helpers import API, add_user, role_ids
from tests.test_runs import proj  # noqa: F401 - fixture

__all__ = ["proj"]


async def new_issue(client, pid, **body):
    r = await client.post(f"{API}/projects/{pid}/issues", json={"title": "Bug"} | body)
    assert r.status_code == 201, r.text
    return r.json()


async def attach(client, issue_id, name="shot.png", expect=201):
    payload = b"\x89PNG fake"
    r = await client.post(
        f"{API}/attachments",
        json={"owner_type": "issue", "owner_id": issue_id, "filename": name, "size": len(payload), "mime": "image/png"},
    )
    assert r.status_code == expect, r.text
    if expect != 201:
        return None
    created = r.json()
    async with httpx.AsyncClient() as blob:
        put = await blob.put(created["upload_url"], content=payload, headers=created["upload_headers"])
        assert put.status_code == 201, put.text
    return created


async def test_estimate_and_time_spent(client, proj):  # noqa: F811
    pid = proj["pid"]
    issue = await new_issue(client, pid, estimate_minutes=120)
    assert (issue["estimate_minutes"], issue["time_spent_minutes"]) == (120, None)
    r = await client.patch(f"{API}/issues/{issue['id']}", json={"time_spent_minutes": 45, "estimate_minutes": 90})
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["estimate_minutes"], d["time_spent_minutes"]) == (90, 45)
    event = d["events"][-1]
    assert event["kind"] == "updated" and event["data"]["estimate_minutes"] == 90 and event["data"]["time_spent_minutes"] == 45
    r = await client.patch(f"{API}/issues/{issue['id']}", json={"time_spent_minutes": None})
    assert r.json()["time_spent_minutes"] is None
    assert (await client.patch(f"{API}/issues/{issue['id']}", json={"estimate_minutes": -5})).status_code == 422
    listed = (await client.get(f"{API}/projects/{pid}/issues")).json()["items"][0]
    assert listed["estimate_minutes"] == 90


async def test_issue_files(client, proj, make_client):  # noqa: F811
    pid = proj["pid"]
    issue = await new_issue(client, pid)
    for n in range(5):
        await attach(client, issue["id"], f"shot{n}.png")
    await attach(client, issue["id"], "one-too-many.png", expect=422)
    files = (await client.get(f"{API}/attachments", params={"owner_type": "issue", "owner_id": issue["id"]})).json()
    assert len(files) == 5

    # Issues › View sees the files; adding needs Issues › Edit.
    viewer_role = await client.post(
        f"{API}/admin/roles", json={"name": "Bug watcher", "permissions": ["project.view", "issue.view"]}
    )
    viewer = make_client()
    await add_user(client, viewer, "Vic Viewer", [(pid, viewer_role.json()["id"])])
    seen = await viewer.get(f"{API}/attachments", params={"owner_type": "issue", "owner_id": issue["id"]})
    assert seen.status_code == 200 and len(seen.json()) == 5
    other = await new_issue(client, pid, title="Second")
    await attach(viewer, other["id"], expect=403)
    roles = await role_ids(client)
    tess = make_client()
    await add_user(client, tess, "Tess Tester", [(pid, roles["Tester"])])
    await attach(tess, other["id"])  # Testers have Issues › Edit

    # Deleting keeps the files (restore brings them back); purging drops them.
    assert (await client.delete(f"{API}/issues/{issue['id']}")).status_code == 204
    assert (await client.get(f"{API}/attachments", params={"owner_type": "issue", "owner_id": issue["id"]})).status_code == 404
    assert (await client.delete(f"{API}/admin/recycle-bin/issue/{issue['id']}")).status_code == 204
    assert await run_pending_jobs() >= 1  # the blob purge (and earlier notification jobs)


async def test_bulk_delete(client, proj, make_client):  # noqa: F811
    pid = proj["pid"]
    a, b, c = [await new_issue(client, pid, title=t) for t in ("A", "B", "C")]
    roles = await role_ids(client)
    tess = make_client()
    await add_user(client, tess, "Tess Tester", [(pid, roles["Tester"])])
    body = {"ids": [a["id"], b["id"]], "action": "delete"}
    assert (await tess.post(f"{API}/projects/{pid}/issues/bulk", json=body)).status_code == 403

    r = await client.post(f"{API}/projects/{pid}/issues/bulk", json=body)
    assert r.status_code == 200 and r.json() == {"count": 2}, r.text
    left = (await client.get(f"{API}/projects/{pid}/issues", params={"status": ["new"]})).json()["items"]
    assert [i["title"] for i in left] == ["C"]
    # Deleting again: they're gone, so nothing happens.
    assert (await client.post(f"{API}/projects/{pid}/issues/bulk", json=body)).status_code == 404
    assert (await client.post(f"{API}/projects/{pid}/issues/bulk", json={"ids": [c["id"]] * 2, "action": "delete"})).json() == {"count": 1}

    binned = (await client.get(f"{API}/admin/recycle-bin", params={"kind": "issue"})).json()
    by = {i["id"]: i["deleted_by_name"] for i in binned}
    assert by[a["id"]] == "Admin A" and by[b["id"]] == "Admin A", binned
    r = await client.post(f"{API}/admin/recycle-bin/restore", json={"kind": "issue", "id": a["id"]})
    assert r.status_code == 200, r.text
    assert (await client.get(f"{API}/issues/{a['id']}")).status_code == 200


async def test_bulk_delete_stays_in_its_project(client, proj):  # noqa: F811
    from tests.helpers import create_project

    other = await create_project(client, key="OP", name="Other")
    elsewhere = await new_issue(client, other["id"])
    r = await client.post(f"{API}/projects/{proj['pid']}/issues/bulk", json={"ids": [elsewhere["id"]], "action": "delete"})
    assert r.status_code == 404
    assert (await client.get(f"{API}/issues/{elsewhere['id']}")).status_code == 200
