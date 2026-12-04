import os
import re

import httpx
from sqlalchemy import text

from app.core.jobs import run_pending_jobs
from tests.helpers import API, accept, create_project, invite, role_ids, signup, token_from_url, unique_email

MAILPIT = os.environ.get("MAILPIT_API_URL", "http://mailpit:8025")


async def _invite_link_from_mailpit(email: str) -> str:
    await run_pending_jobs()  # invite emails are sent by the worker
    async with httpx.AsyncClient(base_url=MAILPIT) as mail:
        found = (await mail.get("/api/v1/search", params={"query": f'to:"{email}"'})).json()
        assert found["messages_count"] == 1, found
        message = (await mail.get(f"/api/v1/message/{found['messages'][0]['ID']}")).json()
    match = re.search(r"https?://\S+/invite/[A-Za-z0-9_-]+", message["Text"])
    assert match, message["Text"]
    return match.group(0)


async def test_invite_email_accept_and_project_access(make_client):
    admin = make_client()
    await signup(admin, org="Acme QA", name="Ada Admin")
    project = await create_project(admin, key="INV", name="Invited")
    await create_project(admin, key="OTH", name="Other")
    roles = await role_ids(admin)
    email = unique_email("tess")

    inv = await invite(admin, email, [(project["id"], roles["Tester"])])
    assert inv["email_sent"] is True

    link = await _invite_link_from_mailpit(email)
    token = token_from_url(link)
    newbie = make_client()
    info = (await newbie.get(f"{API}/invites/{token}")).json()
    assert info == {"email": email, "org_name": "Acme QA", "invited_by": "Ada Admin", "status": "pending"}

    r = await accept(newbie, token, "Tess Tester")
    assert r.status_code == 200, r.text
    me = r.json()
    assert me["user"]["is_admin"] is False
    assert [(p["key"], p["permissions"]) for p in me["projects"]] == [("INV", ["project.view", "test_case.view", "test_run.view", "issue.view", "issue.edit"])]

    # Signed in by the accept call; sees only the invited project.
    assert [p["key"] for p in (await newbie.get(f"{API}/projects")).json()] == ["INV"]
    # The invite can't be used twice and is no longer pending.
    assert (await accept(make_client(), token)).status_code == 409
    assert (await admin.get(f"{API}/admin/invites")).json() == []

    actions = [e["action"] for e in (await admin.get(f"{API}/projects/{project['id']}/activity")).json()]
    assert actions == ["member.added", "invite.created", "project.created"]


async def test_reinvite_replaces_and_revoke_blocks(make_client):
    admin = make_client()
    await signup(admin)
    email = unique_email()
    first = await invite(admin, email)
    second = await invite(admin, email)
    pending = (await admin.get(f"{API}/admin/invites")).json()
    assert [i["id"] for i in pending] == [second["id"]]
    assert (await accept(make_client(), token_from_url(first["invite_url"]))).status_code == 404

    assert (await admin.delete(f"{API}/admin/invites/{second['id']}")).status_code == 204
    assert (await accept(make_client(), token_from_url(second["invite_url"]))).status_code == 404


async def test_expired_invite(make_client, owner_engine):
    admin = make_client()
    await signup(admin)
    inv = await invite(admin, unique_email())
    async with owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE invitations SET expires_at = now() - interval '1 minute' WHERE id = :id"), {"id": inv["id"]}
        )
    token = token_from_url(inv["invite_url"])
    assert (await make_client().get(f"{API}/invites/{token}")).json()["status"] == "expired"
    assert (await accept(make_client(), token)).status_code == 410


async def test_cannot_invite_existing_user_or_unknown_project(make_client):
    admin = make_client()
    me = await signup(admin)
    r = await admin.post(f"{API}/admin/invites", json={"email": me["user"]["email"]})
    assert r.status_code == 409
    roles = await role_ids(admin)
    r = await admin.post(
        f"{API}/admin/invites",
        json={
            "email": unique_email(),
            "project_roles": [{"project_id": "00000000-0000-0000-0000-000000000000", "role_id": roles["Tester"]}],
        },
    )
    assert r.status_code == 422


async def test_admin_invite_grants_admin(make_client):
    admin = make_client()
    await signup(admin)
    inv = await invite(admin, unique_email(), is_admin=True)
    new_admin = make_client()
    r = await accept(new_admin, token_from_url(inv["invite_url"]), "Second Admin")
    assert r.json()["user"]["is_admin"] is True
    assert (await new_admin.get(f"{API}/admin/users")).status_code == 200
