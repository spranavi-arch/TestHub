import asyncio

from sqlalchemy import text

from tests.helpers import API, add_user, create_project, role_ids, signup


async def test_project_numbers_are_unique_and_gap_free_under_concurrency(client):
    await signup(client)
    keys = [f"K{i:02d}" for i in range(20)]
    responses = await asyncio.gather(
        *(client.post(f"{API}/projects", json={"name": f"P {k}", "key": k}) for k in keys)
    )
    assert all(r.status_code == 201 for r in responses), [r.text for r in responses if r.status_code != 201]
    assert sorted(r.json()["number"] for r in responses) == list(range(1, 21))


async def test_project_key_validation_and_uniqueness(client):
    await signup(client)
    p = await create_project(client, key="mm", name="Matter Manager")
    assert p["key"] == "MM" and p["number"] == 1
    assert (await client.post(f"{API}/projects", json={"name": "Dup", "key": "MM"})).status_code == 409
    assert (await client.post(f"{API}/projects", json={"name": "Bad", "key": "1X"})).status_code == 422
    assert (await client.post(f"{API}/projects", json={"name": "  ", "key": "OK"})).status_code == 422


async def test_soft_delete_hides_project_but_keeps_row(client, owner_engine):
    await signup(client)
    p = await create_project(client, key="DEL", name="To delete")
    assert (await client.delete(f"{API}/projects/{p['id']}")).status_code == 204

    assert (await client.get(f"{API}/projects")).json() == []
    assert (await client.get(f"{API}/projects/{p['id']}")).status_code == 404
    async with owner_engine.connect() as conn:
        deleted_at = (
            await conn.execute(text("SELECT deleted_at FROM projects WHERE id = :id"), {"id": p["id"]})
        ).scalar_one()
    assert deleted_at is not None
    # The key is free again; numbers keep counting.
    again = await create_project(client, key="DEL", name="Recreated")
    assert again["number"] == 2


async def test_members_replace_and_activity_trail(make_client):
    admin = make_client()
    await signup(admin, name="Ada Admin")
    p = await create_project(admin, key="ACT", name="Activity")
    roles = await role_ids(admin)
    bob = (await add_user(admin, make_client(), "Bob Tester"))["user"]

    url = f"{API}/projects/{p['id']}/members"
    r = await admin.put(url, json={"members": [{"user_id": bob["id"], "role_id": roles["Tester"]}]})
    assert r.status_code == 200 and r.json()[0]["role_name"] == "Tester"
    r = await admin.put(url, json={"members": [{"user_id": bob["id"], "role_id": roles["Lead"]}]})
    assert r.json()[0]["role_name"] == "Lead"
    dup = await admin.put(
        url,
        json={"members": [{"user_id": bob["id"], "role_id": roles["Lead"]}, {"user_id": bob["id"], "role_id": roles["Tester"]}]},
    )
    assert dup.status_code == 422
    assert (await admin.put(url, json={"members": []})).json() == []

    await admin.patch(f"{API}/projects/{p['id']}", json={"name": "Activity 2"})
    events = (await admin.get(f"{API}/projects/{p['id']}/activity")).json()
    assert [e["action"] for e in events] == [
        "project.updated",
        "member.removed",
        "member.role_changed",
        "member.added",
        "project.created",
    ]
    assert events[0]["diff"] == {"name": {"from": "Activity", "to": "Activity 2"}}
    assert events[0]["actor_name"] == "Ada Admin"
