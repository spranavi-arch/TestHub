"""Test setup: runs inside the api container against the separate `testhub_test` database.

    docker compose run --rm api pytest
"""

import asyncio
import os
import subprocess
from pathlib import Path

# Point the app at test infrastructure BEFORE importing it.
os.environ["DATABASE_URL_OWNER"] = os.environ["TEST_DATABASE_URL_OWNER"]
os.environ["DATABASE_URL_APP"] = os.environ["TEST_DATABASE_URL_APP"]
os.environ["DB_DISABLE_POOL"] = "true"
os.environ["DASHBOARD_CACHE_SECONDS"] = "0"  # tests check numbers right after changing data
os.environ["STORAGE_CONTAINER"] = "attachments-test"
# Inside Docker the browser-facing address (localhost:10000) is unreachable; use the service name.
os.environ["BLOB_PUBLIC_ENDPOINT"] = "http://azurite:10000/devstoreaccount1"
os.environ["ENVIRONMENT"] = "local"
# Each test makes its own organisation through sign-up (off in real use, 5A).
os.environ["ALLOW_SIGNUP"] = "true"
# Tests set the built-in admin passwords themselves; ignore the ones in .env.
os.environ["ORG_ADMIN_PASSWORD"] = ""
os.environ["DEV_ORG_ADMIN_PASSWORD"] = ""

import httpx  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

from app.core.storage import ensure_storage  # noqa: E402
from app.main import app  # noqa: E402

API_DIR = Path(__file__).resolve().parents[1]
OWNER_URL = os.environ["DATABASE_URL_OWNER"]
ORIGIN = "http://localhost:5173"


def pytest_sessionstart(session) -> None:
    """Fresh schema + migrations once per test run (sync, before any event loop exists)."""

    async def reset_schema() -> None:
        engine = create_async_engine(OWNER_URL, poolclass=NullPool)
        async with engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public"))
        await engine.dispose()

    asyncio.run(reset_schema())
    subprocess.run(["alembic", "upgrade", "head"], cwd=API_DIR, check=True, capture_output=True)


@pytest.fixture(scope="session")
async def owner_engine():
    engine = create_async_engine(OWNER_URL, poolclass=NullPool)
    yield engine
    await engine.dispose()


@pytest.fixture(scope="session", autouse=True)
async def _storage():
    await ensure_storage()


@pytest.fixture(autouse=True)
async def _clean(owner_engine):
    """Every test starts with empty tables (sign-ins go too: sessions cascade from users)."""
    async with owner_engine.begin() as conn:
        await conn.execute(text("TRUNCATE organizations, login_throttle, oauth_clients CASCADE"))
    yield


@pytest.fixture
async def make_client():
    """Factory: each client is a separate browser (its own cookie jar)."""
    clients: list[httpx.AsyncClient] = []

    def factory() -> httpx.AsyncClient:
        client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver", headers={"origin": ORIGIN}
        )
        clients.append(client)
        return client

    yield factory
    for client in clients:
        await client.aclose()


@pytest.fixture
async def client(make_client):
    return make_client()
