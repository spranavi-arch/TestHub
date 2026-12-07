"""Browser sign-ins stored in Postgres (moved from Redis on 2026-12-07)."""

import os

import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.config import settings
from app.core.security import expire_sessions, hash_token
from tests.helpers import API, signup


def _cookie(client) -> str:
    return client.cookies[settings.cookie_name]


async def _row(owner_engine, sid: str):
    async with owner_engine.connect() as conn:
        return (
            await conn.execute(text("SELECT * FROM sessions WHERE id_hash = :h"), {"h": hash_token(sid)})
        ).first()


async def test_only_a_hash_of_the_cookie_is_stored(client, owner_engine):
    await signup(client)
    sid = _cookie(client)
    async with owner_engine.connect() as conn:
        stored = (await conn.execute(text("SELECT id_hash FROM sessions"))).scalars().all()
    assert stored == [hash_token(sid)]
    assert sid not in stored and len(stored[0]) == 64


async def test_expired_session_signs_out_and_is_cleaned_up(client, make_client, owner_engine):
    await signup(client)
    other = make_client()
    await signup(other, org="Org B", name="Admin B")
    async with owner_engine.begin() as conn:
        await conn.execute(
            text("UPDATE sessions SET expires_at = now() - interval '1 minute' WHERE id_hash = :h"),
            {"h": hash_token(_cookie(client))},
        )
    assert (await client.get(f"{API}/me")).status_code == 401
    assert (await other.get(f"{API}/me")).status_code == 200
    assert await expire_sessions() == 1  # only the expired one
    assert await _row(owner_engine, _cookie(other)) is not None


async def test_sliding_expiry_is_written_at_most_once_a_minute(client, owner_engine):
    await signup(client)
    sid = _cookie(client)
    before = await _row(owner_engine, sid)
    assert (await client.get(f"{API}/me")).status_code == 200
    assert await _row(owner_engine, sid) == before  # used within the last minute: no write

    async with owner_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE sessions SET last_seen_at = now() - interval '2 minutes', "
                "expires_at = now() + interval '1 day' WHERE id_hash = :h"
            ),
            {"h": hash_token(sid)},
        )
    assert (await client.get(f"{API}/me")).status_code == 200
    after = await _row(owner_engine, sid)
    assert after.last_seen_at > before.last_seen_at
    assert (after.expires_at - after.last_seen_at).total_seconds() == pytest.approx(settings.session_ttl_seconds, abs=5)


async def test_sign_out_deletes_the_row(client, owner_engine):
    await signup(client)
    sid = _cookie(client)
    assert (await client.post(f"{API}/auth/logout")).status_code == 204
    assert await _row(owner_engine, sid) is None
    client.cookies.set(settings.cookie_name, sid)  # replaying the old cookie doesn't work
    assert (await client.get(f"{API}/me")).status_code == 401


async def test_app_role_cannot_read_sessions(client):
    await signup(client)
    engine = create_async_engine(os.environ["TEST_DATABASE_URL_APP"], poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            with pytest.raises(ProgrammingError, match="permission denied"):
                await conn.execute(text("SELECT * FROM sessions"))
    finally:
        await engine.dispose()
