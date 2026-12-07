import re
import uuid

import httpx

API = "/api/v1"
# Meets the password rules (5A): 10+ characters, not a common password.
PASSWORD = "quiet-harbour-417"


def unique_email(prefix: str = "user") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}@example.com"


async def signup(client: httpx.AsyncClient, org: str = "Org A", name: str = "Admin A", email: str | None = None) -> dict:
    r = await client.post(
        f"{API}/auth/signup",
        json={"org_name": org, "name": name, "email": email or unique_email("admin"), "password": PASSWORD},
    )
    assert r.status_code == 201, r.text
    return r.json()


async def create_project(client: httpx.AsyncClient, key: str = "PRJ", name: str = "Project") -> dict:
    r = await client.post(f"{API}/projects", json={"name": name, "key": key})
    assert r.status_code == 201, r.text
    return r.json()


async def role_ids(client: httpx.AsyncClient) -> dict[str, str]:
    r = await client.get(f"{API}/roles")
    assert r.status_code == 200, r.text
    return {role["name"]: role["id"] for role in r.json()}


def token_from_url(url: str) -> str:
    match = re.search(r"/invite/([A-Za-z0-9_-]+)", url)
    assert match, url
    return match.group(1)


async def invite(
    admin: httpx.AsyncClient, email: str, project_roles: list[tuple[str, str]] | None = None, is_admin: bool = False
) -> dict:
    r = await admin.post(
        f"{API}/admin/invites",
        json={
            "email": email,
            "is_admin": is_admin,
            "project_roles": [{"project_id": p, "role_id": r_} for p, r_ in (project_roles or [])],
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


async def accept(client: httpx.AsyncClient, token: str, name: str = "New User") -> httpx.Response:
    return await client.post(f"{API}/invites/{token}/accept", json={"name": name, "password": PASSWORD})


async def add_user(
    admin: httpx.AsyncClient,
    client: httpx.AsyncClient,
    name: str,
    project_roles: list[tuple[str, str]] | None = None,
    is_admin: bool = False,
) -> dict:
    """Invite + accept in one step. `client` ends up signed in as the new user."""
    email = unique_email(name.lower().replace(" ", "-"))
    inv = await invite(admin, email, project_roles, is_admin)
    r = await accept(client, token_from_url(inv["invite_url"]), name)
    assert r.status_code == 200, r.text
    return r.json()
