"""Personal API tokens (Phase 3A)."""

import httpx
from sqlalchemy import text

from app.config import settings
from app.main import app
from tests.helpers import API, PASSWORD, add_user, role_ids, signup
from tests.test_runs import proj  # noqa: F401 - fixture

__all__ = ["proj"]


def bearer(token: str) -> httpx.AsyncClient:
    """An API client: no cookies, no Origin header, just the token."""
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver",
        headers={"authorization": f"Bearer {token}"},
    )


async def new_token(client, name="CI", scope="write", days=90) -> dict:
    r = await client.post(f"{API}/me/tokens", json={"name": name, "scope": scope, "expires_in_days": days})
    assert r.status_code == 201, r.text
    return r.json()


async def test_create_list_and_use(client, proj):  # noqa: F811
    pid = proj["pid"]
    t = await new_token(client, "Laptop", "write")
    assert t["token"].startswith("thp_") and t["prefix"] == t["token"][:8] and t["status"] == "active"
    listed = (await client.get(f"{API}/me/tokens")).json()
    assert [x["name"] for x in listed] == ["Laptop"] and "token" not in listed[0]
    assert listed[0]["last_used_at"] is None

    async with bearer(t["token"]) as api:
        me = await api.get(f"{API}/me")
        assert me.status_code == 200 and me.json()["user"]["name"] == "Admin A"
        r = await api.post(f"{API}/projects/{pid}/issues", json={"title": "From the API"})
        assert r.status_code == 201, r.text
    assert (await client.get(f"{API}/me/tokens")).json()[0]["last_used_at"] is not None

    # The change is audited under the token's owner.
    log = (await client.get(f"{API}/admin/audit-log")).json()["items"]
    actions = [(a["action"], a["actor_name"]) for a in log]
    assert ("issue.created", "Admin A") in actions and ("token.created", "Admin A") in actions


async def test_read_only_token(client, proj):  # noqa: F811
    pid = proj["pid"]
    t = await new_token(client, "Reader", "read")
    async with bearer(t["token"]) as api:
        assert (await api.get(f"{API}/projects/{pid}/cases")).status_code == 200
        for method, path, body in (
            ("post", f"/projects/{pid}/issues", {"title": "x"}),
            ("patch", f"/projects/{pid}", {"name": "x"}),
            ("delete", f"/projects/{pid}", None),
        ):
            r = await api.request(method.upper(), f"{API}{path}", json=body)
            assert r.status_code == 403 and r.json()["detail"] == "This token is read-only", (method, r.text)


async def test_bad_revoked_expired_and_deactivated(client, proj, make_client, owner_engine):  # noqa: F811
    for value in ("nope", "thp_not-a-real-token"):
        async with bearer(value) as api:
            r = await api.get(f"{API}/me")
            assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"

    revoked = await new_token(client, "Old")
    assert (await client.delete(f"{API}/me/tokens/{revoked['id']}")).status_code == 204
    async with bearer(revoked["token"]) as api:
        assert (await api.get(f"{API}/me")).status_code == 401
    assert (await client.get(f"{API}/me/tokens")).json()[0]["status"] == "revoked"

    expired = await new_token(client, "Short", days=30)
    async with owner_engine.begin() as conn:
        await conn.execute(text("UPDATE api_tokens SET expires_at = now() - interval '1 minute' WHERE name = 'Short'"))
    async with bearer(expired["token"]) as api:
        assert (await api.get(f"{API}/me")).status_code == 401

    # A deactivated person's tokens stop working.
    roles = await role_ids(client)
    lead = make_client()
    lead_user = await add_user(client, lead, "Lee Lead", [(proj["pid"], roles["Lead"])])
    lead_token = await new_token(lead, "Lee's")
    await client.patch(f"{API}/admin/users/{lead_user['user']['id']}", json={"is_active": False})
    async with bearer(lead_token["token"]) as api:
        assert (await api.get(f"{API}/me")).status_code == 401


async def test_account_actions_need_a_session(client, proj):  # noqa: F811
    t = await new_token(client, "Write", "write")
    async with bearer(t["token"]) as api:
        assert (await api.get(f"{API}/me/tokens")).status_code == 403
        assert (await api.post(f"{API}/me/tokens", json={"name": "More"})).status_code == 403
        assert (await api.delete(f"{API}/me/tokens/{t['id']}")).status_code == 403
        r = await api.post(f"{API}/me/password", json={"current_password": PASSWORD, "new_password": "fresh-meadow-902"})
        assert r.status_code == 403


async def test_tokens_are_private_and_tenant_scoped(client, proj, make_client):  # noqa: F811
    t = await new_token(client, "Mine")
    other = make_client()
    await signup(other, org="Org B", name="Bea B")
    assert (await other.get(f"{API}/me/tokens")).json() == []
    assert (await other.delete(f"{API}/me/tokens/{t['id']}")).status_code == 404
    async with bearer(t["token"]) as api:
        projects = (await api.get(f"{API}/projects")).json()
        assert [p["key"] for p in projects] == ["MM"]


async def test_role_still_applies(client, proj, make_client):  # noqa: F811
    roles = await role_ids(client)
    tester = make_client()
    await add_user(client, tester, "Tia Tester", [(proj["pid"], roles["Tester"])])
    t = await new_token(tester, "Tia", "write")
    async with bearer(t["token"]) as api:
        r = await api.post(f"{API}/projects/{proj['pid']}/runs", json={"name": "Not allowed"})
        assert r.status_code == 403
        assert (await api.post(f"{API}/projects/{proj['pid']}/issues", json={"title": "Allowed"})).status_code == 201


async def test_rate_limit(client, proj, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "token_rate_limit_per_minute", 3)
    t = await new_token(client, "Busy", "read")
    async with bearer(t["token"]) as api:
        codes = [(await api.get(f"{API}/me")).status_code for _ in range(4)]
        assert codes == [200, 200, 200, 429]
        r = await api.get(f"{API}/me")
        assert r.status_code == 429 and 1 <= int(r.headers["retry-after"]) <= 60


async def test_token_limits_and_validation(client, proj):  # noqa: F811
    assert (await client.post(f"{API}/me/tokens", json={"name": "x", "expires_in_days": 7})).status_code == 422
    assert (await client.post(f"{API}/me/tokens", json={"name": "", "scope": "read"})).status_code == 422
    assert (await client.post(f"{API}/me/tokens", json={"name": "x", "scope": "admin"})).status_code == 422


async def test_docs_have_the_bearer_scheme(client):
    r = await client.get(f"{API}/openapi.json")
    assert r.status_code == 200
    schema = r.json()
    assert schema["components"]["securitySchemes"]["apiToken"]["scheme"] == "bearer"
    assert "/api/v1/me/tokens" in schema["paths"]
    assert (await client.get("/api/docs")).status_code == 200
