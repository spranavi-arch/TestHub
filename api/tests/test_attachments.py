import httpx

from tests.helpers import API, add_user, create_project, role_ids, signup


async def test_upload_and_download_through_blob_storage(make_client):
    admin = make_client()
    await signup(admin)
    project = await create_project(admin, key="ATT", name="Files")
    payload = b"hello from TestHub \x00\x01\x02"

    r = await admin.post(
        f"{API}/attachments",
        json={"owner_type": "project", "owner_id": project["id"], "filename": "../../evil/notes.txt",
              "size": len(payload), "mime": "text/plain"},
    )
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["filename"] == "notes.txt"  # path parts stripped

    async with httpx.AsyncClient() as blob:
        put = await blob.put(created["upload_url"], content=payload, headers=created["upload_headers"])
        assert put.status_code == 201, put.text

        info = (await admin.get(f"{API}/attachments/{created['id']}")).json()
        got = await blob.get(info["download_url"])
        assert got.status_code == 200
        assert got.content == payload


async def test_attachment_permissions(make_client):
    admin = make_client()
    await signup(admin)
    project = await create_project(admin, key="ATP", name="Files")
    roles = await role_ids(admin)
    tester = make_client()
    await add_user(admin, tester, "Tess Tester", [(project["id"], roles["Tester"])])
    outsider = make_client()
    await add_user(admin, outsider, "Out Sider")

    body = {"owner_type": "project", "owner_id": project["id"], "filename": "a.txt", "size": 3}
    assert (await tester.post(f"{API}/attachments", json=body)).status_code == 403  # view-only
    created = (await admin.post(f"{API}/attachments", json=body)).json()
    assert (await tester.get(f"{API}/attachments/{created['id']}")).status_code == 200
    assert (await outsider.get(f"{API}/attachments/{created['id']}")).status_code == 404

    too_big = {**body, "size": 26 * 1024 * 1024}
    assert (await admin.post(f"{API}/attachments", json=too_big)).status_code == 413
