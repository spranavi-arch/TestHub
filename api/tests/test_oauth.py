"""OAuth (5B): Claude and ChatGPT on the web connect to the MCP server as each person."""

import base64
import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import func, select, update

from app.core.oauth import resource_url
from app.db import SystemSession
from app.models import ActivityLog, OAuthClient, OAuthGrant, OAuthRequest
from tests.helpers import API, add_user, create_project, signup
from tests.test_mcp import _mcp_running, call, claude  # noqa: F401 - session fixture for /api/mcp

REDIRECT = "http://localhost:33418/callback"
RESOURCE = resource_url()


def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    return verifier, challenge


async def register(c, redirect: str = REDIRECT, auth: str = "none"):
    return await c.post(
        "/register",
        json={
            "client_name": "Test app",
            "redirect_uris": [redirect],
            "token_endpoint_auth_method": auth,
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
        },
    )


async def start(c, client_id: str, challenge: str, redirect: str = REDIRECT, resource: str = RESOURCE):
    return await c.get(
        "/authorize",
        params={
            "response_type": "code", "client_id": client_id, "redirect_uri": redirect, "code_challenge": challenge,
            "code_challenge_method": "S256", "state": "xyz", "scope": "read write offline_access", "resource": resource,
        },
    )


def request_id(r) -> str:
    assert r.status_code == 302, r.text
    location = r.headers["location"]
    assert "/oauth/consent/" in location, location
    return location.rsplit("/", 1)[1]


async def approve(browser, rid: str, scope: str = "write") -> str:
    r = await browser.post(f"{API}/oauth/requests/{rid}", json={"decision": "allow", "scope": scope})
    assert r.status_code == 200, r.text
    query = parse_qs(urlparse(r.json()["redirect_url"]).query)
    assert query["state"] == ["xyz"]
    return query["code"][0]


async def exchange(c, client_id: str, code: str, verifier: str, redirect: str = REDIRECT, secret: str | None = None):
    data = {
        "grant_type": "authorization_code", "code": code, "redirect_uri": redirect, "code_verifier": verifier,
        "client_id": client_id, "resource": RESOURCE,
    }
    if secret:
        data["client_secret"] = secret
    return await c.post("/token", data=data)


async def refresh(c, client_id: str, token: str):
    return await c.post("/token", data={"grant_type": "refresh_token", "refresh_token": token, "client_id": client_id})


async def connect(browser, app, scope: str = "write") -> tuple[dict, str]:
    """The whole flow: register, authorize, approve as `browser`'s person, exchange the code."""
    client_id = (await register(app)).json()["client_id"]
    verifier, challenge = pkce()
    code = await approve(browser, request_id(await start(app, client_id, challenge)), scope)
    r = await exchange(app, client_id, code, verifier)
    assert r.status_code == 200, r.text
    return r.json(), client_id


def bearer(token: str) -> dict:
    return {"authorization": f"Bearer {token}"}


async def audit(action: str) -> int:
    async with SystemSession() as db:
        return await db.scalar(select(func.count()).select_from(ActivityLog).where(ActivityLog.action == action))


# ------------------------------------------------------------------ discovery and registration
async def test_discovery(client):
    meta = (await client.get("/.well-known/oauth-authorization-server")).json()
    issuer = RESOURCE.removesuffix("/api/mcp")
    assert meta["issuer"] == issuer
    assert meta["authorization_endpoint"] == issuer + "/authorize"
    assert meta["token_endpoint"] == issuer + "/token"
    assert meta["registration_endpoint"] == issuer + "/register"
    assert meta["code_challenge_methods_supported"] == ["S256"]
    assert "none" in meta["token_endpoint_auth_methods_supported"]
    assert "offline_access" in meta["scopes_supported"]
    resource = (await client.get("/.well-known/oauth-protected-resource/api/mcp")).json()
    assert resource["resource"] == RESOURCE and resource["authorization_servers"] == [issuer]
    r = await client.post("/api/mcp", json={})
    assert r.status_code == 401
    assert f'resource_metadata="{issuer}/.well-known/oauth-protected-resource/api/mcp"' in r.headers["www-authenticate"]


async def test_registration_allows_only_known_return_addresses(client):
    r = await register(client, "https://evil.example/cb")
    assert r.status_code == 400 and r.json()["error"] == "invalid_redirect_uri"
    assert (await register(client, "http://evil.example/cb")).status_code == 400
    assert (await register(client, "https://claude.ai/api/mcp/auth_callback")).status_code == 201
    assert (await register(client, "https://chatgpt.com/connector_platform_oauth_redirect")).status_code == 201
    # A confidential client gets a secret once; only its hash is stored.
    r = await register(client, "https://claude.ai/api/mcp/auth_callback", auth="client_secret_post")
    assert r.status_code == 201
    secret = r.json()["client_secret"]
    async with SystemSession() as db:
        row = await db.get(OAuthClient, r.json()["client_id"])
    assert row.client_secret_hash and row.client_secret_hash != secret and secret not in str(row.info)


async def test_registration_is_limited_per_address(client):
    codes = [(await register(client)).status_code for _ in range(21)]
    assert codes[:20] == [201] * 20 and codes[20] == 429


# ------------------------------------------------------------------ the whole flow
async def test_connect_and_use_mcp_as_the_person(client, make_client):
    await signup(client, name="Ada")
    await create_project(client, key="MM", name="Matter Manager")
    app = make_client()
    client_id = (await register(app)).json()["client_id"]
    verifier, challenge = pkce()
    rid = request_id(await start(app, client_id, challenge))

    # The consent page needs a browser sign-in.
    assert (await app.get(f"{API}/oauth/requests/{rid}")).status_code == 401
    info = (await client.get(f"{API}/oauth/requests/{rid}")).json()
    assert info["status"] == "valid" and info["app_name"] == "An app on this computer (Test app)"
    assert info["user_name"] == "Ada" and info["org_name"] == "Org A" and info["write_allowed"] and info["refused"] is None

    code = await approve(client, rid)
    assert (await client.get(f"{API}/oauth/requests/{rid}")).json()["status"] == "used"
    tokens = (await exchange(app, client_id, code, verifier)).json()
    assert tokens["token_type"] == "Bearer" and tokens["expires_in"] == 3600
    assert tokens["access_token"].startswith("thp_") and tokens["refresh_token"].startswith("thr_")
    assert tokens["scope"] == "write offline_access"

    async with claude(tokens["access_token"]) as c:
        err, text = await call(c, "list_projects")
    assert not err and "Matter Manager" in text
    me = (await app.get(f"{API}/me", headers=bearer(tokens["access_token"]))).json()
    assert me["user"]["name"] == "Ada"
    assert await audit("oauth.connected") == 1

    # The code works once.
    r = await exchange(app, client_id, code, verifier)
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"
    # The connection shows in Profile, not among personal tokens (nor in Admin › API tokens).
    conns = (await client.get(f"{API}/me/connections")).json()
    assert [(c["app_name"], c["scope"]) for c in conns] == [("An app on this computer (Test app)", "write")]
    assert (await client.get(f"{API}/me/tokens")).json() == []
    assert (await client.get(f"{API}/admin/tokens")).json() == []


async def test_refusals(client, make_client):
    await signup(client)
    app = make_client()
    client_id = (await register(app)).json()["client_id"]

    # Wrong PKCE verifier.
    _, challenge = pkce()
    code = await approve(client, request_id(await start(app, client_id, challenge)))
    r = await exchange(app, client_id, code, pkce()[0])
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"

    # A different return address at /token than at /authorize.
    verifier, challenge = pkce()
    code = await approve(client, request_id(await start(app, client_id, challenge)))
    r = await exchange(app, client_id, code, verifier, redirect="http://localhost:9999/other")
    assert r.status_code in (400, 401)

    # Another server's resource.
    r = await start(app, client_id, challenge, resource="https://other.example/mcp")
    assert r.status_code == 302 and "error=invalid_target" in r.headers["location"]

    # An unregistered return address is refused without redirecting there.
    r = await start(app, client_id, challenge, redirect="https://claude.ai/elsewhere")
    assert r.status_code == 400

    # Deny.
    rid = request_id(await start(app, client_id, challenge))
    r = await client.post(f"{API}/oauth/requests/{rid}", json={"decision": "deny"})
    assert "error=access_denied" in r.json()["redirect_url"] and "state=xyz" in r.json()["redirect_url"]
    assert (await client.post(f"{API}/oauth/requests/{rid}", json={"decision": "allow"})).status_code == 410

    # An expired request, and an expired code.
    rid = request_id(await start(app, client_id, challenge))
    async with SystemSession() as db, db.begin():
        await db.execute(update(OAuthRequest).where(OAuthRequest.id == rid).values(expires_at=datetime.now(UTC)))
    assert (await client.get(f"{API}/oauth/requests/{rid}")).json()["status"] == "expired"
    verifier, challenge = pkce()
    rid = request_id(await start(app, client_id, challenge))
    code = await approve(client, rid)
    async with SystemSession() as db, db.begin():
        await db.execute(
            update(OAuthRequest).where(OAuthRequest.id == rid).values(code_expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    r = await exchange(app, client_id, code, verifier)
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"
    assert (await client.get(f"{API}/oauth/requests/00000000-0000-0000-0000-000000000000")).json()["status"] == "invalid"


async def test_refresh_rotates_and_reuse_ends_the_connection(client, make_client):
    await signup(client)
    app = make_client()
    first, client_id = await connect(client, app)
    r = await refresh(app, client_id, first["refresh_token"])
    assert r.status_code == 200, r.text
    second = r.json()
    assert second["refresh_token"] != first["refresh_token"] and second["access_token"] != first["access_token"]
    assert (await app.get(f"{API}/me", headers=bearer(second["access_token"]))).status_code == 200

    # The first refresh token again: someone else has it, so the connection ends.
    r = await refresh(app, client_id, first["refresh_token"])
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"
    assert (await refresh(app, client_id, second["refresh_token"])).status_code == 400
    assert (await app.get(f"{API}/me", headers=bearer(second["access_token"]))).status_code == 401
    assert (await client.get(f"{API}/me/connections")).json() == []


async def test_read_only_connection(client, make_client):
    await signup(client)
    app = make_client()
    tokens, _ = await connect(client, app, scope="read")
    assert tokens["scope"] == "read offline_access"
    h = bearer(tokens["access_token"])
    assert (await app.get(f"{API}/projects", headers=h)).status_code == 200
    r = await app.post(f"{API}/projects", headers=h, json={"name": "X", "key": "XX"})
    assert r.status_code == 403


async def test_org_rules_apply(client, make_client):
    await signup(client)
    app = make_client()

    # Read-only tokens only: write isn't offered, and asking for it gives read.
    await client.patch(f"{API}/admin/settings", json={"tokens_read_only": True})
    client_id = (await register(app)).json()["client_id"]
    verifier, challenge = pkce()
    rid = request_id(await start(app, client_id, challenge))
    assert (await client.get(f"{API}/oauth/requests/{rid}")).json()["write_allowed"] is False
    tokens = (await exchange(app, client_id, await approve(client, rid, "write"), verifier)).json()
    assert tokens["scope"] == "read offline_access"
    await client.patch(f"{API}/admin/settings", json={"tokens_read_only": False})

    # Claude turned off: no new connections, existing ones stop (MCP and the REST API) and end on refresh.
    await client.patch(f"{API}/admin/settings", json={"mcp_enabled": False})
    rid = request_id(await start(app, client_id, challenge))
    info = (await client.get(f"{API}/oauth/requests/{rid}")).json()
    assert info["refused"] == "Claude access is turned off for your organisation"
    assert (await client.post(f"{API}/oauth/requests/{rid}", json={"decision": "allow"})).status_code == 403
    r = await app.post("/api/mcp", headers=bearer(tokens["access_token"]), json={})
    assert r.status_code == 403 and "turned off" in r.text
    assert (await app.get(f"{API}/me", headers=bearer(tokens["access_token"]))).status_code == 401
    r = await refresh(app, client_id, tokens["refresh_token"])
    assert r.status_code == 400 and "turned off" in r.json()["error_description"]
    assert (await client.get(f"{API}/me/connections")).json() == []
    await client.patch(f"{API}/admin/settings", json={"mcp_enabled": True})

    # The longest token lifetime ends a connection.
    tokens, client_id = await connect(client, app)
    async with SystemSession() as db, db.begin():
        await db.execute(update(OAuthGrant).values(created_at=datetime.now(UTC) - timedelta(days=366)))
    r = await refresh(app, client_id, tokens["refresh_token"])
    assert r.status_code == 400 and "longest token lifetime" in r.json()["error_description"]


async def test_deactivated_person_is_cut_off(client, make_client):
    await signup(client)
    member = make_client()
    user = await add_user(client, member, "Tess")
    app = make_client()
    tokens, client_id = await connect(member, app)
    r = await client.patch(f"{API}/admin/users/{user['user']['id']}", json={"is_active": False})
    assert r.status_code == 200, r.text
    assert (await app.get(f"{API}/me", headers=bearer(tokens["access_token"]))).status_code == 401
    assert (await refresh(app, client_id, tokens["refresh_token"])).status_code == 400


async def test_disconnect_by_owner_and_admin(client, make_client):
    await signup(client, org="Org A")
    member = make_client()
    await add_user(client, member, "Tess")
    app = make_client()

    tokens, client_id = await connect(member, app)
    [conn] = (await member.get(f"{API}/me/connections")).json()
    # An API token can't manage connections; the browser sign-in can.
    assert (await app.delete(f"{API}/me/connections/{conn['id']}", headers=bearer(tokens["access_token"]))).status_code == 403
    assert (await member.delete(f"{API}/me/connections/{conn['id']}")).status_code == 204
    assert (await app.get(f"{API}/me", headers=bearer(tokens["access_token"]))).status_code == 401
    assert (await refresh(app, client_id, tokens["refresh_token"])).status_code == 400

    tokens, _ = await connect(member, app)
    [listed] = (await client.get(f"{API}/admin/connections")).json()
    assert listed["user_name"] == "Tess"
    # Another organisation's admin sees nothing and can't disconnect it.
    other = make_client()
    await signup(other, org="Org B")
    assert (await other.get(f"{API}/admin/connections")).json() == []
    assert (await other.delete(f"{API}/admin/connections/{listed['id']}")).status_code == 404
    assert (await member.get(f"{API}/admin/connections")).status_code == 403
    assert (await client.delete(f"{API}/admin/connections/{listed['id']}")).status_code == 204
    assert (await app.get(f"{API}/me", headers=bearer(tokens["access_token"]))).status_code == 401
    assert await audit("oauth.disconnected") == 2


async def test_app_can_revoke_its_own_connection(client, make_client):
    await signup(client)
    app = make_client()
    tokens, client_id = await connect(client, app)
    r = await app.post("/revoke", data={"token": tokens["refresh_token"], "client_id": client_id})
    assert r.status_code == 200, r.text
    assert (await app.get(f"{API}/me", headers=bearer(tokens["access_token"]))).status_code == 401
    assert (await client.get(f"{API}/me/connections")).json() == []


@pytest.mark.parametrize(
    ("redirect", "name"),
    [("https://claude.ai/api/mcp/auth_callback", "Claude"), ("https://chatgpt.com/connector_platform_oauth_redirect", "ChatGPT")],
)
async def test_app_names_come_from_the_return_address(client, make_client, redirect, name):
    await signup(client)
    app = make_client()
    r = await app.post(
        "/register",
        json={"client_name": "Totally Not Phishing", "redirect_uris": [redirect], "token_endpoint_auth_method": "none"},
    )
    client_id = r.json()["client_id"]
    _, challenge = pkce()
    rid = request_id(await start(app, client_id, challenge, redirect=redirect))
    info = (await client.get(f"{API}/oauth/requests/{rid}")).json()
    assert info["app_name"] == name and info["app_host"] == urlparse(redirect).hostname
