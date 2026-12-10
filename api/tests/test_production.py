"""Production setup (5D): the web app served by the API, the start-up safety check, the database
settings, the restricted role, keyless blob links, and jobs that always end (scale to zero)."""

import asyncio
import base64
import logging
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from azure.storage.blob import UserDelegationKey
from sqlalchemy import select, update
from sqlalchemy.engine import make_url

from app import main
from app.admin_cli import ensure_db_role
from app.config import Settings, settings
from app.core import jobs, storage
from app.db import SystemSession
from app.main import check_production_settings
from app.models import Job, User
from app.web_static import static_routes
from tests.helpers import API, signup


# ------------------------------------------------------------------ the web app in the image
@pytest.fixture
def web_app(tmp_path):
    """A built web app, mounted on the real app the way the production image does (last)."""
    (tmp_path / "assets").mkdir()
    (tmp_path / "extension").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html><title>TestHub</title>", "utf-8")
    (tmp_path / "assets" / "index-abc123.js").write_text("console.log(1)", "utf-8")
    (tmp_path / "extension" / "testhub-extension.zip").write_bytes(b"PK")
    (tmp_path.parent / "secret.txt").write_text("not yours", "utf-8")
    routes = static_routes(str(tmp_path))
    main.app.router.routes.extend(routes)
    yield
    for route in routes:
        main.app.router.routes.remove(route)


async def test_the_web_app_is_served_without_hiding_the_api(client, web_app):
    page = await client.get("/projects/123/runs/9?case=4")  # any app route: the React app
    assert page.status_code == 200 and "<title>TestHub</title>" in page.text
    assert page.headers["cache-control"] == "no-cache"
    csp = page.headers["content-security-policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp and "default-src 'none'" not in csp

    asset = await client.get("/assets/index-abc123.js")
    assert asset.status_code == 200 and "immutable" in asset.headers["cache-control"]
    assert (await client.get("/extension/testhub-extension.zip")).content == b"PK"
    assert (await client.get("/assets/missing.js")).status_code == 404

    # API, OAuth and health paths keep their own answers, never the web app.
    missing = await client.get(f"{API}/no-such-thing")
    assert missing.status_code == 404 and missing.headers["content-type"].startswith("application/json")
    assert "default-src 'none'" in missing.headers["content-security-policy"]
    assert (await client.get("/.well-known/nothing")).status_code == 404
    assert (await client.get("/health")).json()["status"] == "ok"
    assert (await client.get("/.well-known/oauth-authorization-server")).json()["issuer"]

    # Nothing outside the built folder.
    leak = await client.get("/..%2fsecret.txt")
    assert "not yours" not in leak.text


# ------------------------------------------------------------------ start-up safety check
SAFE = {
    "environment": "production",
    "cookie_secure": True,
    "allow_signup": False,
    "web_url": "https://testhub.example.com",
    "cors_origins": ["https://testhub.example.com"],
    "storage_account_url": "https://acct.blob.core.windows.net/",
    "smtp_host": "smtp.sendgrid.net",
    "org_admin_password": "x" * 20,
    "dev_org_admin_password": "y" * 20,
}


@pytest.mark.parametrize(
    "change, problem",
    [
        ({"cookie_secure": False}, "COOKIE_SECURE"),
        ({"allow_signup": True}, "ALLOW_SIGNUP"),
        ({"web_url": "http://testhub.example.com"}, "WEB_URL"),
        ({"storage_account_url": None}, "STORAGE_ACCOUNT_URL"),
        ({"smtp_host": "mailpit"}, "SMTP_HOST"),
        ({"org_admin_password": None}, "ORG_ADMIN_PASSWORD"),
        ({"cors_origins": ["https://testhub.example.com", "http://localhost:5173"]}, "CORS_ORIGINS"),
    ],
)
def test_a_deployed_testhub_refuses_unsafe_settings(monkeypatch, change, problem):
    for name, value in SAFE.items():
        monkeypatch.setattr(settings, name, value)
    check_production_settings()  # the safe set starts
    for name, value in change.items():
        monkeypatch.setattr(settings, name, value)
    with pytest.raises(RuntimeError, match=problem):
        check_production_settings()


# ------------------------------------------------------------------ database settings
def test_database_urls_are_built_from_parts():
    s = Settings(
        db_host="pg.private.example", db_name="testhub", db_owner_user="owner", db_owner_password="p@ss/wo:rd",
        app_db_role="testhub_app", app_db_password="secret",
    )
    owner, app_url = make_url(s.database_url_owner), make_url(s.database_url_app)
    assert (owner.username, owner.password, owner.host, owner.database) == ("owner", "p@ss/wo:rd", "pg.private.example", "testhub")
    assert owner.query["ssl"] == "require"  # Azure requires TLS
    assert (app_url.username, app_url.password) == ("testhub_app", "secret")
    local = Settings(db_host="db", db_ssl="disable", db_owner_password="x", app_db_password="y")
    assert "ssl" not in make_url(local.database_url_owner).query


async def test_the_restricted_role_can_be_ensured_twice(monkeypatch):
    # Same role and password the tests already use, so nothing changes for them.
    monkeypatch.setattr(settings, "app_db_password", make_url(settings.database_url_app).password)
    assert await ensure_db_role() == "updated"
    assert await ensure_db_role() == "updated"
    monkeypatch.setattr(settings, "app_db_role", "bad-name; DROP")
    with pytest.raises(ValueError):
        await ensure_db_role()


# ------------------------------------------------------------------ keyless blob links
class FakeIdentityClient:
    account_name = "acct"

    def __init__(self):
        self.keys_issued = 0

    def get_user_delegation_key(self, start, expiry):
        self.keys_issued += 1
        key = UserDelegationKey()
        key.signed_oid, key.signed_tid = str(uuid.uuid4()), str(uuid.uuid4())
        key.signed_start = start.strftime("%Y-%m-%dT%H:%M:%SZ")
        key.signed_expiry = expiry.strftime("%Y-%m-%dT%H:%M:%SZ")
        key.signed_service, key.signed_version = "b", "2023-11-03"
        key.value = base64.b64encode(b"k" * 32).decode()
        return key


def test_links_are_signed_with_a_user_delegation_key(monkeypatch):
    fake = FakeIdentityClient()
    monkeypatch.setattr(settings, "storage_account_url", "https://acct.blob.core.windows.net/")
    monkeypatch.setattr(settings, "blob_public_endpoint", "https://acct.blob.core.windows.net")
    monkeypatch.setattr(storage, "_identity_client", lambda: fake)
    monkeypatch.setattr(storage, "_delegation", {"key": None, "expires": datetime.min.replace(tzinfo=UTC)})
    up = storage.upload_url("org/x/file.png")
    down = storage.download_url("org/x/file.png", "file.png", "image/png")
    for url in (up, down):
        assert url.startswith("https://acct.blob.core.windows.net/") and "skoid=" in url and "sig=" in url
    assert fake.keys_issued == 1  # reused until an hour before it ends


# ------------------------------------------------------------------ jobs that always end
async def _queue(client, kind: str) -> uuid.UUID:
    await signup(client)
    async with SystemSession() as s, s.begin():
        user = (await s.scalars(select(User))).first()
        job = Job(id=uuid.uuid4(), org_id=user.org_id, kind=kind, payload={}, created_by=user.id)
        s.add(job)
    return job.id


async def _job(job_id: uuid.UUID) -> Job:
    async with SystemSession() as s:
        return await s.get(Job, job_id)


class Captured(logging.Handler):
    def __init__(self):
        super().__init__()
        self.text = ""

    def emit(self, record):
        self.text += record.getMessage() + "\n"


@pytest.fixture
def job_log():
    """What the worker logs (the suite runs with pytest's logging plugin off, so no caplog)."""
    handler = Captured()
    jobs.log.addHandler(handler)
    yield handler
    jobs.log.removeHandler(handler)


@pytest.fixture
def fast_jobs(monkeypatch):
    pings: list[str] = []
    monkeypatch.setattr(jobs, "HEARTBEAT_SECONDS", 0.05)
    monkeypatch.setattr(jobs, "_ping", pings.append)
    monkeypatch.setattr(settings, "keep_awake_url", "https://testhub.example.com/health")
    return pings


async def test_a_running_job_keeps_the_app_awake_and_then_stops(client, monkeypatch, fast_jobs):
    async def slow(_s, _job, _user):
        await asyncio.sleep(0.4)
        return {"ok": True}

    monkeypatch.setitem(jobs.HANDLERS, "test.slow", slow)
    job_id = await _queue(client, "test.slow")
    await jobs.run_pending_jobs()
    job = await _job(job_id)
    assert job.status == "done" and job.heartbeat_at > job.started_at
    pinged = len(fast_jobs)
    assert pinged >= 3 and set(fast_jobs) == {"https://testhub.example.com/health"}
    await asyncio.sleep(0.3)
    assert len(fast_jobs) == pinged  # nothing after the job ended


async def test_without_an_address_the_worker_never_pings(client, monkeypatch, fast_jobs):
    monkeypatch.setattr(settings, "keep_awake_url", None)

    async def slow(_s, _job, _user):
        await asyncio.sleep(0.2)
        return {}

    monkeypatch.setitem(jobs.HANDLERS, "test.slow", slow)
    await _queue(client, "test.slow")
    await jobs.run_pending_jobs()
    assert fast_jobs == []


async def test_a_stuck_job_is_stopped_at_its_limit(client, monkeypatch, fast_jobs, job_log):
    async def forever(_s, _job, _user):
        await asyncio.sleep(3600)

    monkeypatch.setitem(jobs.HANDLERS, "test.forever", forever)
    monkeypatch.setitem(jobs.TIME_LIMITS, "test.forever", 0.3)
    job_id = await _queue(client, "test.forever")
    await asyncio.wait_for(jobs.run_pending_jobs(), timeout=5)
    job = await _job(job_id)
    assert job.status == "failed" and job.error == jobs.TOO_LONG
    assert "job_time_limit" in job_log.text  # what the admins' alert looks for
    pinged = len(fast_jobs)
    await asyncio.sleep(0.3)
    assert len(fast_jobs) == pinged  # it no longer keeps the app awake


async def test_a_timeout_inside_a_job_is_an_ordinary_failure(client, monkeypatch, fast_jobs, job_log):
    async def mail_server_timeout(_s, _job, _user):
        raise TimeoutError("SMTP timed out")

    monkeypatch.setitem(jobs.HANDLERS, "test.smtp", mail_server_timeout)
    job_id = await _queue(client, "test.smtp")
    await jobs.run_pending_jobs()
    job = await _job(job_id)
    assert job.status == "failed" and job.error != jobs.TOO_LONG
    assert "job_time_limit" not in job_log.text


async def test_a_job_whose_worker_stopped_is_failed_but_a_live_one_is_not(client):
    stopped = await _queue(client, "test.any")
    async with SystemSession() as s, s.begin():
        user = (await s.scalars(select(User))).first()
        live = Job(id=uuid.uuid4(), org_id=user.org_id, kind="test.any", payload={}, created_by=user.id)
        s.add(live)
    now = datetime.now(UTC)
    async with SystemSession() as s, s.begin():
        await s.execute(update(Job).where(Job.id == stopped).values(
            status="running", started_at=now - timedelta(minutes=20), heartbeat_at=now - timedelta(minutes=6)))
        # Started long ago (a big import) but still beating: another worker is on it.
        await s.execute(update(Job).where(Job.id == live.id).values(
            status="running", started_at=now - timedelta(minutes=50), heartbeat_at=now - timedelta(seconds=30)))
    assert await jobs.fail_stale_jobs() == 1
    assert (await _job(stopped)).status == "failed"
    assert (await _job(live.id)).status == "running"
