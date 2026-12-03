"""Password hashing and server-side sessions (stored in Redis, referenced by an HttpOnly cookie)."""

import hashlib
import json
import secrets
import uuid

import redis.asyncio as redis
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Response

from app.config import settings

_hasher = PasswordHasher()
_redis: redis.Redis | None = None


def get_redis() -> redis.Redis:
    global _redis
    if _redis is None:
        _redis = redis.from_url(settings.redis_url, decode_responses=True)
    return _redis


def reset_redis_client() -> None:
    """Tests call this so the client is re-created on the current event loop."""
    global _redis
    _redis = None


# ---------------------------------------------------------------- passwords
def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


# A real hash, verified when the email is unknown, so response time doesn't reveal which emails exist.
_DUMMY_HASH = _hasher.hash("not-a-real-password")


def burn_password_check(password: str) -> None:
    verify_password(_DUMMY_HASH, password)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ---------------------------------------------------------------- sessions
def _session_key(sid: str) -> str:
    # Only a hash of the cookie value is stored, so a Redis dump can't be replayed as cookies.
    return f"sess:{hash_token(sid)}"


def _user_sessions_key(user_id: uuid.UUID) -> str:
    return f"user_sess:{user_id}"


async def create_session(user_id: uuid.UUID, org_id: uuid.UUID) -> str:
    sid = secrets.token_urlsafe(32)
    r = get_redis()
    key = _session_key(sid)
    ttl = settings.session_ttl_seconds
    async with r.pipeline(transaction=True) as pipe:
        pipe.set(key, json.dumps({"user_id": str(user_id), "org_id": str(org_id)}), ex=ttl)
        pipe.sadd(_user_sessions_key(user_id), key)
        pipe.expire(_user_sessions_key(user_id), ttl)
        await pipe.execute()
    return sid


async def load_session(sid: str) -> dict[str, str] | None:
    r = get_redis()
    key = _session_key(sid)
    raw = await r.get(key)
    if raw is None:
        return None
    await r.expire(key, settings.session_ttl_seconds)  # sliding expiry
    return json.loads(raw)


async def destroy_session(sid: str) -> None:
    await get_redis().delete(_session_key(sid))


async def destroy_user_sessions(user_id: uuid.UUID) -> None:
    r = get_redis()
    keys = await r.smembers(_user_sessions_key(user_id))
    if keys:
        await r.delete(*keys)
    await r.delete(_user_sessions_key(user_id))


def set_session_cookie(response: Response, sid: str) -> None:
    response.set_cookie(
        settings.cookie_name,
        sid,
        max_age=settings.session_ttl_seconds,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(settings.cookie_name, path="/")
