"""5A: ready for the internet. Fixed organisations, sign-in limits, password rules and resets,
security headers, and admin controls for API tokens."""

import os
import re
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select, update

from app.admin_cli import reset_builtin_password
from app.config import settings
from app.core.bootstrap import ensure_fixed_orgs
from app.core.jobs import run_pending_jobs
from app.db import SystemSession
from app.main import check_production_settings
from app.models import ActivityLog, ApiToken, Organization, PasswordReset, User
from tests.helpers import API, PASSWORD, add_user, signup, unique_email

MAILPIT = os.environ.get("MAILPIT_API_URL", "http://mailpit:8025")
NEW_PASSWORD = "harbour-light-553"


async def login(client: httpx.AsyncClient, email: str, password: str = PASSWORD) -> httpx.Response:
    return await client.post(f"{API}/auth/login", json={"email": email, "password": password})


async def mail_to(email: str, subject_part: str) -> dict:
    await run_pending_jobs()
    async with httpx.AsyncClient(base_url=MAILPIT) as mail:
        found = (await mail.get("/api/v1/search", params={"query": f'to:"{email}"'})).json()
        for m in found["messages"]:
            if subject_part in m["Subject"]:
                return (await mail.get(f"/api/v1/message/{m['ID']}")).json()
    raise AssertionError(f"No email to {email} about {subject_part!r}: {[m['Subject'] for m in found['messages']]}")


def reset_token(message: dict) -> str:
    match = re.search(r"/reset-password/([A-Za-z0-9_-]+)", message["Text"])
    assert match, message["Text"]
    return match.group(1)


async def one(query):
    async with SystemSession() as db:
        return await db.scalar(query)


async def set_user(email: str, **values) -> None:
    async with SystemSession() as db, db.begin():
        await db.execute(update(User).where(User.email == email).values(**values))


@pytest.fixture
def fixed(monkeypatch):
    monkeypatch.setattr(settings, "org_admin_password", PASSWORD)
    monkeypatch.setattr(settings, "dev_org_admin_password", PASSWORD)


# ------------------------------------------------------------------ fixed organisations
async def test_bootstrap_creates_the_fixed_organisations(client, monkeypatch):
    # Without passwords nothing is created.
    assert await ensure_fixed_orgs() == []
    assert await one(select(func.count()).select_from(Organization).where(Organization.name == "cloudlex")) == 0

    await signup(client, org="Someone else")
    await signup(client, org="cloudlex-dev")  # an existing organisation with the dev name gets the admin
    monkeypatch.setattr(settings, "org_admin_password", PASSWORD)
    monkeypatch.setattr(settings, "dev_org_admin_password", PASSWORD)
    assert await ensure_fixed_orgs() == ["admin@cloudlex.com", "devadmin@cloudlex.com"]
    assert await ensure_fixed_orgs() == []  # running again changes nothing

    async with SystemSession() as db:
        names = sorted((await db.scalars(select(Organization.name))).all())
        admin = await db.scalar(select(User).where(User.email == "admin@cloudlex.com"))
        dev = await db.scalar(select(User).where(User.email == "devadmin@cloudlex.com"))
        dev_org = await db.scalar(select(Organization.name).where(Organization.id == dev.org_id))
    assert names == ["Someone else", "cloudlex", "cloudlex-dev"]
    assert dev_org == "cloudlex-dev"
    assert admin.is_admin and admin.is_builtin and admin.must_change_password


async def test_signup_is_off_unless_allowed(client, monkeypatch):
    monkeypatch.setattr(settings, "allow_signup", False)
    r = await client.post(
        f"{API}/auth/signup", json={"org_name": "X", "name": "X", "email": unique_email(), "password": PASSWORD}
    )
    assert r.status_code == 404


async def test_builtin_admin_changes_password_and_is_protected(make_client, fixed):
    await ensure_fixed_orgs()
    owner = make_client()
    me = (await login(owner, "admin@cloudlex.com")).json()
    assert me["user"]["is_builtin"] and me["user"]["must_change_password"]
    # Until the password is changed, only /me and the change itself work (tokens included).
    blocked = await owner.get(f"{API}/projects")
    assert blocked.status_code == 403 and "Change your password" in blocked.json()["detail"]
    weak = await owner.post(f"{API}/me/password", json={"current_password": PASSWORD, "new_password": "admin-harbour-1"})
    assert weak.status_code == 422  # contains the email name
    same = await owner.post(f"{API}/me/password", json={"current_password": PASSWORD, "new_password": PASSWORD})
    assert same.status_code == 422
    r = await owner.post(f"{API}/me/password", json={"current_password": PASSWORD, "new_password": NEW_PASSWORD})
    assert r.status_code == 204, r.text
    assert (await owner.get(f"{API}/projects")).status_code == 200
    assert (await owner.get(f"{API}/me")).json()["user"]["must_change_password"] is False

    # Another admin can't demote, deactivate or reset the built-in admin.
    other = make_client()
    await add_user(owner, other, "Ola Admin", is_admin=True)
    builtin_id = me["user"]["id"]
    for body in ({"is_admin": False}, {"is_active": False}):
        r = await other.patch(f"{API}/admin/users/{builtin_id}", json=body)
        assert r.status_code == 400 and "built-in" in r.json()["detail"]
    assert (await other.post(f"{API}/admin/users/{builtin_id}/reset-link")).status_code == 400
    users = {u["email"]: u for u in (await other.get(f"{API}/admin/users")).json()}
    assert users["admin@cloudlex.com"]["is_builtin"] is True

    # "Forgot password" gives the same reply, and sends nothing (no mailbox).
    anon = make_client()
    r = await anon.post(f"{API}/auth/password/forgot", json={"email": "admin@cloudlex.com"})
    assert r.status_code == 202
    assert await one(select(func.count()).select_from(PasswordReset)) == 0


async def test_server_command_resets_a_builtin_password(make_client, fixed):
    await ensure_fixed_orgs()
    temporary = await reset_builtin_password("devadmin@cloudlex.com")
    browser = make_client()
    assert (await login(browser, "devadmin@cloudlex.com")).status_code == 401  # the old password is gone
    me = (await login(browser, "devadmin@cloudlex.com", temporary)).json()
    assert me["user"]["must_change_password"] is True
    with pytest.raises(LookupError):
        await reset_builtin_password("nobody@cloudlex.com")


# ------------------------------------------------------------------ sign-in limits
async def test_lockout_after_ten_wrong_passwords(client, make_client):
    await signup(client)
    tess = make_client()
    email = (await add_user(client, tess, "Tess Tester"))["user"]["email"]
    browser = make_client()
    for _ in range(9):
        assert (await login(browser, email, "wrong-password")).status_code == 401
    locked = await login(browser, email, "wrong-password")
    assert locked.status_code == 429 and "Too many failed sign-ins" in locked.json()["detail"]
    assert (await login(browser, email)).status_code == 429  # even the right password, while locked

    assert await one(select(func.count()).select_from(ActivityLog).where(ActivityLog.action == "user.locked")) == 1
    assert "locked" in (await mail_to(email, "was locked"))["Text"]

    # An admin can unlock; then the right password works.
    users = {u["email"]: u for u in (await client.get(f"{API}/admin/users")).json()}
    assert users[email]["locked_until"] is not None
    r = await client.post(f"{API}/admin/users/{users[email]['id']}/unlock")
    assert r.status_code == 200 and r.json()["locked_until"] is None
    assert (await login(browser, email)).status_code == 200

    # A lock also ends on its own after 15 minutes.
    await set_user(email, locked_until=datetime.now(UTC) - timedelta(seconds=1))
    assert (await login(make_client(), email)).status_code == 200


async def test_failed_attempts_are_limited_per_address(client, make_client, monkeypatch):
    me = await signup(client)
    monkeypatch.setattr(settings, "login_max_failures_per_ip", 3)
    browser = make_client()
    for _ in range(3):
        assert (await login(browser, unique_email(), "wrong-password")).status_code == 401
    assert (await login(browser, me["user"]["email"])).status_code == 429


# ------------------------------------------------------------------ password rules
async def test_password_rules(client, make_client):
    for password, message in (("short-pw1", "at least 10"), ("password123", "too common")):
        r = await make_client().post(
            f"{API}/auth/signup", json={"org_name": "X", "name": "X", "email": unique_email(), "password": password}
        )
        assert r.status_code == 422 and message in r.text, r.text
    me = await signup(client, email="maria.lopez@example.com")
    r = await client.post(f"{API}/me/password", json={"current_password": PASSWORD, "new_password": "MariaRocks-2026"})
    assert r.status_code == 422 and "email name" in r.text
    assert me["user"]["email"] == "maria.lopez@example.com"


# ------------------------------------------------------------------ forgot and reset
async def test_forgot_password_and_reset(client, make_client):
    await signup(client)
    tess = make_client()
    email = (await add_user(client, tess, "Tess Tester"))["user"]["email"]
    anon = make_client()

    same = {"detail": "If that email has an account, we've sent a link to reset the password."}
    r = await anon.post(f"{API}/auth/password/forgot", json={"email": email.upper()})
    assert r.status_code == 202 and r.json() == same
    unknown = await anon.post(f"{API}/auth/password/forgot", json={"email": unique_email()})
    assert unknown.status_code == 202 and unknown.json() == same

    token = reset_token(await mail_to(email, "Reset your"))
    assert (await anon.get(f"{API}/auth/password/reset/{token}")).json() == {"status": "valid", "email": email}
    assert (await anon.post(f"{API}/auth/password/reset/{token}", json={"password": "short"})).status_code == 422
    r = await anon.post(f"{API}/auth/password/reset/{token}", json={"password": NEW_PASSWORD})
    assert r.status_code == 200 and r.json()["user"]["email"] == email
    assert (await anon.get(f"{API}/me")).status_code == 200  # signed in on this device
    assert (await tess.get(f"{API}/me")).status_code == 401  # signed out everywhere else
    assert (await anon.post(f"{API}/auth/password/reset/{token}", json={"password": NEW_PASSWORD})).status_code == 409
    assert (await anon.get(f"{API}/auth/password/reset/{token}")).json()["status"] == "used"
    assert (await login(make_client(), email, NEW_PASSWORD)).status_code == 200
    assert (await login(make_client(), email)).status_code == 401

    # At most 3 self-service links an hour (the one used above counts).
    for _ in range(4):
        await anon.post(f"{API}/auth/password/forgot", json={"email": email})
    async with SystemSession() as db:
        assert await db.scalar(select(func.count()).select_from(PasswordReset)) == 3
        await db.execute(update(PasswordReset).values(expires_at=datetime.now(UTC) - timedelta(minutes=1)))
        await db.commit()
    await run_pending_jobs()
    token = reset_token(await mail_to(email, "Reset your"))
    assert (await anon.get(f"{API}/auth/password/reset/{token}")).json()["status"] == "expired"
    assert (await anon.post(f"{API}/auth/password/reset/{token}", json={"password": NEW_PASSWORD})).status_code == 410
    assert (await anon.get(f"{API}/auth/password/reset/not-a-token")).json()["status"] == "invalid"


async def test_admin_sends_a_reset_link(client, make_client):
    me = await signup(client)
    tess = make_client()
    person = (await add_user(client, tess, "Tess Tester"))["user"]
    r = await client.post(f"{API}/admin/users/{person['id']}/reset-link")
    assert r.status_code == 202 and "reset-password" not in r.text  # the admin never sees the link
    reset = await one(select(PasswordReset).where(PasswordReset.user_id == uuid_of(person)))
    assert str(reset.created_by) == me["user"]["id"]
    assert timedelta(hours=23) < reset.expires_at - datetime.now(UTC) <= timedelta(hours=24)
    assert "administrator" in (await mail_to(person["email"], "Reset your"))["Text"]
    assert (await client.post(f"{API}/admin/users/{me['user']['id']}/reset-link")).status_code == 400  # yourself
    assert (await tess.post(f"{API}/admin/users/{person['id']}/reset-link")).status_code == 403  # not an admin


def uuid_of(user: dict):
    import uuid

    return uuid.UUID(user["id"])


# ------------------------------------------------------------------ headers and production safety
async def test_security_headers(client, monkeypatch):
    r = await client.get(f"{API}/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"
    assert "strict-transport-security" not in r.headers
    assert "content-security-policy" not in (await client.get("/api/docs")).headers
    monkeypatch.setattr(settings, "cookie_secure", True)
    assert "max-age" in (await client.get(f"{API}/health")).headers["strict-transport-security"]


def test_production_settings_are_checked(monkeypatch):
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "allow_signup", True)
    with pytest.raises(RuntimeError, match="COOKIE_SECURE.*ALLOW_SIGNUP.*WEB_URL"):
        check_production_settings()
    monkeypatch.setattr(settings, "cookie_secure", True)
    monkeypatch.setattr(settings, "allow_signup", False)
    monkeypatch.setattr(settings, "web_url", "https://testhub.example.com")
    # 5D added more checks (see test_production.py); give them safe values too.
    monkeypatch.setattr(settings, "cors_origins", ["https://testhub.example.com"])
    monkeypatch.setattr(settings, "storage_account_url", "https://acct.blob.core.windows.net/")
    monkeypatch.setattr(settings, "smtp_host", "smtp.sendgrid.net")
    monkeypatch.setattr(settings, "org_admin_password", "x" * 20)
    monkeypatch.setattr(settings, "dev_org_admin_password", "y" * 20)
    check_production_settings()


# ------------------------------------------------------------------ API tokens and Claude
async def new_token(client, scope="write", days=90) -> httpx.Response:
    return await client.post(f"{API}/me/tokens", json={"name": "CI", "scope": scope, "expires_in_days": days})


def bearer(value: str) -> dict:
    return {"authorization": f"Bearer {value}"}


async def test_org_rules_for_tokens(client, make_client):
    await signup(client)
    token = (await new_token(client)).json()["token"]
    api = make_client()
    assert (await api.get(f"{API}/projects", headers=bearer(token))).status_code == 200

    # Read-only for everyone: write tokens act as read-only, and new ones can't be "write".
    r = await client.patch(f"{API}/admin/settings", json={"tokens_read_only": True})
    assert r.status_code == 200 and r.json()["tokens_read_only"] is True
    assert (await api.post(f"{API}/projects", json={"name": "P", "key": "PQ"}, headers=bearer(token))).status_code == 403
    assert (await new_token(client)).status_code == 422
    assert (await client.get(f"{API}/me/tokens/policy")).json()["tokens_read_only"] is True

    # A shorter maximum lifetime also cuts existing tokens.
    await client.patch(f"{API}/admin/settings", json={"tokens_read_only": False, "max_token_days": 30})
    assert (await new_token(client, days=90)).status_code == 422
    async with SystemSession() as db, db.begin():
        await db.execute(update(ApiToken).values(created_at=datetime.now(UTC) - timedelta(days=31)))
    assert (await api.get(f"{API}/projects", headers=bearer(token))).status_code == 401
    await client.patch(f"{API}/admin/settings", json={"max_token_days": 365})
    assert (await api.get(f"{API}/projects", headers=bearer(token))).status_code == 200

    # Claude off: the MCP endpoint refuses; the REST API still works.
    await client.patch(f"{API}/admin/settings", json={"mcp_enabled": False})
    r = await api.post("/api/mcp", json={}, headers=bearer(token))
    assert r.status_code == 403 and "Claude access is turned off" in r.json()["detail"]
    assert (await api.get(f"{API}/projects", headers=bearer(token))).status_code == 200

    # Tokens off: every token stops working and none can be made.
    await client.patch(f"{API}/admin/settings", json={"api_tokens_enabled": False})
    r = await api.get(f"{API}/projects", headers=bearer(token))
    assert r.status_code == 401 and "turned off" in r.json()["detail"]
    assert (await new_token(client)).status_code == 403
    settings_now = (await client.get(f"{API}/admin/settings")).json()
    assert settings_now["api_tokens_enabled"] is False and settings_now["mcp_enabled"] is False


async def test_admin_lists_and_revokes_tokens(client, make_client):
    await signup(client)
    tess = make_client()
    await add_user(client, tess, "Tess Tester")
    token = (await new_token(tess, scope="read")).json()
    listed = (await client.get(f"{API}/admin/tokens")).json()
    assert [(t["user_name"], t["name"], t["scope"]) for t in listed] == [("Tess Tester", "CI", "read")]
    assert (await tess.get(f"{API}/admin/tokens")).status_code == 403
    assert (await client.delete(f"{API}/admin/tokens/{token['id']}")).status_code == 204
    assert (await client.get(f"{API}/admin/tokens")).json() == []
    assert (await make_client().get(f"{API}/me", headers=bearer(token["token"]))).status_code == 401
    revoked = await one(select(ActivityLog).where(ActivityLog.action == "token.revoked"))
    assert revoked.diff["by"] == "admin" and revoked.diff["owner"] == "Tess Tester"


async def test_deactivated_users_tokens_stop_working(client, make_client):
    await signup(client)
    tess = make_client()
    person = (await add_user(client, tess, "Tess Tester"))["user"]
    token = (await new_token(tess, scope="read")).json()["token"]
    api = make_client()
    assert (await api.get(f"{API}/me", headers=bearer(token))).status_code == 200
    await client.patch(f"{API}/admin/users/{person['id']}", json={"is_active": False})
    assert (await api.get(f"{API}/me", headers=bearer(token))).status_code == 401
