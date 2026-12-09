"""OAuth 2.1 for Claude and ChatGPT on the web (5B).

Claude (Team/Enterprise) and ChatGPT (Business/Enterprise) call TestHub's MCP server from their
own cloud. An admin adds the connector once; each person then clicks Connect, signs in to TestHub,
approves, and the app acts as that person. TestHub is its own authorization server:

    client → /api/mcp (401 + resource_metadata) → /.well-known/... → /register → /authorize
           → /oauth/consent/<id> (web page, normal sign-in) → redirect back with a code → /token

The HTTP handlers (PKCE, redirect URI checks, error formats) come from the MCP library
(`mcp.server.auth`); this module stores everything in Postgres:

- `oauth_clients`: self-registered apps. Their return address must be on an allowed host
  (`settings.oauth_redirect_hosts`), so a look-alike app can't collect TestHub access.
- `oauth_requests`: one sign-in, from /authorize to the one-time code.
- `oauth_grants`: a connection (an app acting as a person), with a refresh token that changes on
  every use. Presenting an old refresh token again ends the connection (it may have been stolen).
- Access tokens are ordinary `api_tokens` rows linked to the grant, valid for an hour, so every
  existing check applies: scope, the owner being active, the rate limit and the organisation's
  token rules (5A). Only hashes of codes, tokens and client secrets are stored.
"""

import base64
import binascii
import hmac
import logging
import secrets
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import unquote, urlparse

from mcp.server.auth.handlers.authorize import AuthorizationHandler
from mcp.server.auth.handlers.register import RegistrationHandler
from mcp.server.auth.handlers.revoke import RevocationHandler
from mcp.server.auth.handlers.token import TokenHandler
from mcp.server.auth.middleware.client_auth import AuthenticationError, ClientAuthenticator
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    RefreshToken,
    RegistrationError,
    TokenError,
    construct_redirect_uri,
)
from mcp.server.auth.routes import (
    _body_limited,
    _cors,
    build_metadata,
    cors_middleware,
    create_protected_resource_routes,
)
from mcp.server.auth.settings import ClientRegistrationOptions, RevocationOptions
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from pydantic import AnyHttpUrl, AnyUrl
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route, request_response

from app.config import settings
from app.core.activity import log_activity
from app.core.login_limits import client_ip
from app.core.security import hash_token
from app.core.tenancy import EXTENSION_OFF, MCP_OFF, TOKEN_PREFIX, TOKENS_OFF, token_policy
from app.db import SystemSession
from app.models import ApiToken, OAuthClient, OAuthGrant, OAuthRequest, Organization, User

log = logging.getLogger(__name__)

# `read` and `write` decide what the app may do (the person picks on the consent page);
# `offline_access` asks for a refresh token so the connection lasts beyond an hour.
SCOPES = ["read", "write", "offline_access"]
RESOURCE_PATH = "/api/mcp"
REFRESH_PREFIX = "thr_"
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}
CONSENT_PATH = "/oauth/consent"


def issuer() -> str:
    return settings.web_url.rstrip("/")


def resource_url() -> str:
    return issuer() + RESOURCE_PATH


def resource_metadata_url() -> str:
    return issuer() + "/.well-known/oauth-protected-resource" + RESOURCE_PATH


# ------------------------------------------------------------------ which apps may connect
EXTENSION_NAME = "TestHub browser extension"


def is_extension_redirect(uri: str) -> bool:
    """https://<id>.chromiumapp.org/… for one of TestHub's own extension IDs (5C): Chrome and Edge
    deliver that address only to the extension with that ID."""
    p = urlparse(uri)
    host = (p.hostname or "").lower()
    return p.scheme == "https" and host in {f"{i.lower()}.chromiumapp.org" for i in settings.extension_ids}


def grant_kind(redirect_uri: str) -> str:
    return "extension" if is_extension_redirect(redirect_uri) else "mcp"


def redirect_allowed(uri: str) -> bool:
    """Loopback addresses (Claude Code, tests) over http or https; TestHub's own extension; anything
    else must be https on an allowed host or one of its subdomains."""
    if is_extension_redirect(uri):
        return True
    p = urlparse(uri)
    host = (p.hostname or "").lower()
    if host in LOOPBACK_HOSTS:
        loopback_allowed = bool(LOOPBACK_HOSTS & set(settings.oauth_redirect_hosts))
        return loopback_allowed and p.scheme in ("http", "https")
    if p.scheme != "https":
        return False
    return any(host == h or host.endswith("." + h) for h in settings.oauth_redirect_hosts if h not in LOOPBACK_HOSTS)


def app_identity(redirect_uri: str, client_name: str | None) -> tuple[str, str]:
    """The app's name as shown to people, taken from the checked return address, never only from
    the name it registered with (anyone can register as "ChatGPT")."""
    host = (urlparse(redirect_uri).hostname or "").lower()
    if is_extension_redirect(redirect_uri):
        return EXTENSION_NAME, "browser extension"
    if host in ("claude.ai", "claude.com") or host.endswith((".claude.ai", ".claude.com")):
        return "Claude", host
    if host == "chatgpt.com" or host.endswith(".chatgpt.com"):
        return "ChatGPT", host
    if host in LOOPBACK_HOSTS:
        name = (client_name or "").strip()[:60]
        return (f"An app on this computer ({name})" if name else "An app on this computer"), host
    return host, host


# ------------------------------------------------------------------ the organisation's rules
async def _owner_and_policy(db: AsyncSession, user_id: uuid.UUID) -> tuple[User | None, dict]:
    row = (
        await db.execute(
            select(User, Organization.settings).join(Organization, Organization.id == User.org_id).where(User.id == user_id)
        )
    ).first()
    return (row[0], token_policy(row[1])) if row else (None, token_policy(None))


def refusal(user: User | None, policy: dict, kind: str = "mcp") -> str | None:
    """Why this person can't connect an app right now, or None. The browser extension (5C) has its
    own switch; Claude, ChatGPT and Claude Code follow the token and Claude rules."""
    if user is None or not user.is_active:
        return "This account is deactivated"
    if kind == "extension":
        return None if policy["extension_enabled"] else EXTENSION_OFF
    if not policy["api_tokens_enabled"]:
        return TOKENS_OFF
    if not policy["mcp_enabled"]:
        return MCP_OFF
    return None


def connection_scope(kind: str, asked: str | None, policy: dict) -> str:
    """The extension always records results (write); other apps get what the person chose, or
    read when the organisation allows read-only tokens only."""
    if kind == "extension":
        return "write"
    return "read" if policy["tokens_read_only"] else (asked or "read")


async def end_grant(db: AsyncSession, grant: OAuthGrant, *, actor_id: uuid.UUID | None, by: str) -> None:
    """Disconnect: the refresh token and every live access token stop at once."""
    now = datetime.now(UTC)
    if grant.revoked_at is not None:
        return
    grant.revoked_at = now
    grant.refresh_hash = None
    await db.execute(
        update(ApiToken).where(ApiToken.grant_id == grant.id, ApiToken.revoked_at.is_(None)).values(revoked_at=now)
    )
    await log_activity(
        db, org_id=grant.org_id, actor_id=actor_id, action="oauth.disconnected", entity_type="user",
        entity_id=grant.user_id, diff={"app": grant.app_name, "by": by},
    )


def _new_access_token(grant: OAuthGrant, scope: str) -> tuple[ApiToken, str]:
    value = TOKEN_PREFIX + secrets.token_urlsafe(32)
    token = ApiToken(
        org_id=grant.org_id, user_id=grant.user_id, name=f"{grant.app_name} connection", prefix=value[:8],
        token_hash=hash_token(value), scope=scope, grant_id=grant.id,
        expires_at=datetime.now(UTC) + timedelta(minutes=settings.oauth_access_token_minutes),
    )
    return token, value


def _token_response(access: str, refresh: str, scope: str) -> OAuthToken:
    return OAuthToken(
        access_token=access, token_type="Bearer", expires_in=settings.oauth_access_token_minutes * 60,
        refresh_token=refresh, scope=f"{scope} offline_access",
    )


# ------------------------------------------------------------------ the provider
class TestHubCode(AuthorizationCode):
    request_id: uuid.UUID


class TestHubRefresh(RefreshToken):
    grant_id: uuid.UUID


class TestHubOAuthProvider:
    """Storage for the MCP library's OAuth handlers (`OAuthAuthorizationServerProvider`)."""

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        async with SystemSession() as db:
            row = await db.get(OAuthClient, client_id)
        if row is None:
            return None
        # `client_secret` holds the secret's hash; HashedClientAuthenticator compares hashes.
        return OAuthClientInformationFull.model_validate({**row.info, "client_secret": row.client_secret_hash})

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        uris = [str(u) for u in (client_info.redirect_uris or [])]
        if not uris:
            raise RegistrationError(error="invalid_redirect_uri", error_description="A redirect_uri is required")
        bad = [u for u in uris if not redirect_allowed(u)]
        if bad:
            raise RegistrationError(
                error="invalid_redirect_uri",
                error_description=f"This TestHub doesn't accept sign-in return addresses on {urlparse(bad[0]).hostname}",
            )
        info = client_info.model_dump(mode="json", exclude_none=True)
        secret = info.pop("client_secret", None)
        async with SystemSession() as db, db.begin():
            db.add(
                OAuthClient(
                    client_id=client_info.client_id,
                    client_secret_hash=hash_token(secret) if secret else None,
                    client_name=(client_info.client_name or "")[:100] or None,
                    redirect_uris=uris,
                    info=info,
                )
            )

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        if params.resource and params.resource.rstrip("/") != resource_url():
            raise AuthorizeError(error="invalid_target", error_description="Unknown resource for this server")
        async with SystemSession() as db, db.begin():
            req = OAuthRequest(
                client_id=client.client_id,
                redirect_uri=str(params.redirect_uri),
                redirect_explicit=params.redirect_uri_provided_explicitly,
                code_challenge=params.code_challenge,
                state=params.state,
                scopes=" ".join(params.scopes or []),
                resource=params.resource,
                expires_at=datetime.now(UTC) + timedelta(minutes=settings.oauth_request_minutes),
            )
            db.add(req)
            await db.flush()
            request_id = req.id
        return f"{issuer()}{CONSENT_PATH}/{request_id}"

    async def load_authorization_code(self, client: OAuthClientInformationFull, authorization_code: str) -> TestHubCode | None:
        async with SystemSession() as db:
            req = await db.scalar(
                select(OAuthRequest).where(
                    OAuthRequest.code_hash == hash_token(authorization_code), OAuthRequest.client_id == client.client_id
                )
            )
        if req is None or req.used_at is not None or req.user_id is None or req.code_expires_at is None:
            return None
        return TestHubCode(
            code=authorization_code,
            scopes=[req.scope or "read", "offline_access"],
            expires_at=req.code_expires_at.timestamp(),
            client_id=client.client_id,
            code_challenge=req.code_challenge,
            redirect_uri=AnyUrl(req.redirect_uri),
            redirect_uri_provided_explicitly=req.redirect_explicit,
            resource=req.resource,
            subject=str(req.user_id),
            request_id=req.id,
        )

    async def exchange_authorization_code(self, client: OAuthClientInformationFull, authorization_code: TestHubCode) -> OAuthToken:
        now = datetime.now(UTC)
        async with SystemSession() as db, db.begin():
            req = await db.scalar(select(OAuthRequest).where(OAuthRequest.id == authorization_code.request_id).with_for_update())
            if req is None or req.used_at is not None or req.user_id is None:
                raise TokenError(error="invalid_grant", error_description="This code was already used")
            req.used_at = now
            user, policy = await _owner_and_policy(db, req.user_id)
            kind = grant_kind(req.redirect_uri)
            if (reason := refusal(user, policy, kind)) is not None:
                raise TokenError(error="invalid_grant", error_description=reason)
            scope = connection_scope(kind, req.scope, policy)
            app_name, app_host = app_identity(req.redirect_uri, client.client_name)
            refresh = REFRESH_PREFIX + secrets.token_urlsafe(32)
            grant = OAuthGrant(
                org_id=user.org_id, user_id=user.id, client_id=client.client_id, app_name=app_name, app_host=app_host,
                kind=kind, scope=scope, resource=req.resource, refresh_hash=hash_token(refresh), last_used_at=now,
            )
            db.add(grant)
            await db.flush()
            token, access = _new_access_token(grant, scope)
            db.add(token)
            await db.execute(
                update(OAuthClient).where(OAuthClient.client_id == client.client_id).values(last_used_at=now)
            )
            await log_activity(
                db, org_id=user.org_id, actor_id=user.id, action="oauth.connected", entity_type="user",
                entity_id=user.id, diff={"app": app_name, "host": app_host, "access": scope},
            )
        return _token_response(access, refresh, scope)

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str) -> TestHubRefresh | None:
        digest = hash_token(refresh_token)
        async with SystemSession() as db, db.begin():
            grant = await db.scalar(
                select(OAuthGrant).where(OAuthGrant.refresh_hash == digest, OAuthGrant.client_id == client.client_id)
            )
            if grant is None:
                # An old refresh token presented again: whoever holds it isn't the app that last
                # refreshed, so the connection is ended.
                reused = await db.scalar(
                    select(OAuthGrant).where(OAuthGrant.prev_refresh_hash == digest, OAuthGrant.revoked_at.is_(None))
                )
                if reused is not None:
                    log.warning("Old refresh token reused for connection %s; disconnecting it", reused.id)
                    await end_grant(db, reused, actor_id=None, by="reused refresh token")
                return None
            if grant.revoked_at is not None:
                return None
        # Any of the scopes may be asked for again; what the app can do is the grant's scope.
        return TestHubRefresh(
            token=refresh_token, client_id=client.client_id, scopes=SCOPES, resource=grant.resource,
            subject=str(grant.user_id), grant_id=grant.id,
        )

    async def exchange_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: TestHubRefresh, scopes: list[str]
    ) -> OAuthToken:
        now = datetime.now(UTC)
        async with SystemSession() as db, db.begin():
            grant = await db.scalar(select(OAuthGrant).where(OAuthGrant.id == refresh_token.grant_id).with_for_update())
            if grant is None or grant.revoked_at is not None or grant.refresh_hash != hash_token(refresh_token.token):
                raise TokenError(error="invalid_grant", error_description="This connection has ended. Connect again.")
            user, policy = await _owner_and_policy(db, grant.user_id)
            reason = refusal(user, policy, grant.kind)
            if (
                reason is None
                and grant.kind == "mcp"
                and grant.created_at + timedelta(days=policy["max_token_days"]) <= now
            ):
                reason = "This connection reached your organisation's longest token lifetime. Connect again."
            if reason is not None:
                await end_grant(db, grant, actor_id=None, by="organisation rules")
                # Raising would roll back the disconnect, so the error is returned after commit.
                error = TokenError(error="invalid_grant", error_description=reason)
            else:
                error = None
                scope = connection_scope(grant.kind, grant.scope, policy)
                refresh = REFRESH_PREFIX + secrets.token_urlsafe(32)
                grant.prev_refresh_hash = grant.refresh_hash
                grant.refresh_hash = hash_token(refresh)
                grant.last_used_at = now
                token, access = _new_access_token(grant, scope)
                db.add(token)
        if error is not None:
            raise error
        return _token_response(access, refresh, scope)

    async def load_access_token(self, token: str) -> AccessToken | None:
        now = datetime.now(UTC)
        async with SystemSession() as db:
            row = (
                await db.execute(
                    select(ApiToken, OAuthGrant.client_id)
                    .join(OAuthGrant, OAuthGrant.id == ApiToken.grant_id)
                    .where(ApiToken.token_hash == hash_token(token))
                )
            ).first()
        if row is None or row[0].revoked_at is not None or row[0].expires_at <= now:
            return None
        t, client_id = row
        return AccessToken(
            token=token, client_id=client_id, scopes=[t.scope], expires_at=int(t.expires_at.timestamp()),
            subject=str(t.user_id),
        )

    async def revoke_token(self, token: AccessToken | TestHubRefresh) -> None:
        async with SystemSession() as db, db.begin():
            if isinstance(token, TestHubRefresh):
                grant = await db.get(OAuthGrant, token.grant_id)
                if grant is not None:
                    await end_grant(db, grant, actor_id=None, by="the app")
            else:
                await db.execute(
                    update(ApiToken)
                    .where(ApiToken.token_hash == hash_token(token.token), ApiToken.revoked_at.is_(None))
                    .values(revoked_at=datetime.now(UTC))
                )


class HashedClientAuthenticator(ClientAuthenticator):
    """The library's authenticator compares the stored secret as plain text; TestHub stores only
    a hash (see `get_client`), so this compares hashes."""

    async def authenticate_request(self, request: Request) -> OAuthClientInformationFull:
        form = await request.form()
        client_id = form.get("client_id")
        header = request.headers.get("Authorization", "")
        secret: str | None = None
        if header.startswith("Basic "):
            try:
                basic_id, secret = base64.b64decode(header[6:]).decode("utf-8").split(":", 1)
                basic_id, secret = unquote(basic_id), unquote(secret)
            except (ValueError, UnicodeDecodeError, binascii.Error):
                raise AuthenticationError("Invalid Basic authentication header")
            if client_id and basic_id != client_id:
                raise AuthenticationError("Client ID mismatch in Basic auth")
            client_id = basic_id
        elif isinstance(form.get("client_secret"), str):
            secret = str(form.get("client_secret"))
        if not client_id:
            raise AuthenticationError("Missing client_id")
        client = await self.provider.get_client(str(client_id))
        if client is None:
            raise AuthenticationError("Invalid client_id")
        if client.token_endpoint_auth_method == "none":
            return client
        if not client.client_secret or not secret:
            raise AuthenticationError("Client secret is required")
        if not hmac.compare_digest(client.client_secret.encode(), hash_token(secret).encode()):
            raise AuthenticationError("Invalid client_secret")
        return client


class PublicRevocationHandler(RevocationHandler):
    """The library's revocation form makes `client_secret` a required field, which public clients
    (Claude, ChatGPT: auth method `none`) never send. RFC 7009 makes it optional; the client is
    still authenticated by `HashedClientAuthenticator`."""

    async def handle(self, request: Request) -> Response:
        try:
            client = await self.client_authenticator.authenticate_request(request)
        except AuthenticationError as e:
            return JSONResponse({"error": "unauthorized_client", "error_description": e.message}, status_code=401)
        form = await request.form()
        token = form.get("token")
        if not isinstance(token, str) or not token:
            return JSONResponse({"error": "invalid_request", "error_description": "token is required"}, status_code=400)
        found = await self.provider.load_access_token(token) or await self.provider.load_refresh_token(client, token)
        if found is not None and found.client_id == client.client_id:
            await self.provider.revoke_token(found)
        # Unknown tokens also get 200 (RFC 7009 §2.2).
        return Response(status_code=200, headers={"Cache-Control": "no-store", "Pragma": "no-cache"})


# ------------------------------------------------------------------ rate limit per address
_COUNT = text(
    """
    INSERT INTO login_throttle (ip, window_start, count) VALUES (:k, :w, 1)
    ON CONFLICT (ip) DO UPDATE SET
        count        = CASE WHEN login_throttle.window_start = :w THEN login_throttle.count + 1 ELSE 1 END,
        window_start = :w
    RETURNING count
    """
)


def _limited(handler, kind: str, per_hour: int):
    """At most `per_hour` requests of this kind per client address (shares the 5A throttle table,
    keyed `oauth-<kind>:<address>`)."""

    async def wrapped(request: Request) -> Response:
        async with SystemSession() as db, db.begin():
            count = await db.scalar(_COUNT, {"k": f"oauth-{kind}:{client_ip(request)}", "w": int(time.time() // 3600)})
        if count > per_hour:
            return JSONResponse(
                {"error": "temporarily_unavailable", "error_description": "Too many requests. Try again later."},
                status_code=429,
                headers={"Retry-After": "3600"},
            )
        return await handler(request)

    return wrapped


# ------------------------------------------------------------------ routes
OAUTH_PATHS = ("/authorize", "/token", "/register", "/revoke")  # no cookies: exempt from the CSRF guard


def oauth_routes() -> list[Route]:
    provider = TestHubOAuthProvider()
    registration = ClientRegistrationOptions(enabled=True, default_scopes=SCOPES)
    revocation = RevocationOptions(enabled=True)
    metadata = build_metadata(AnyHttpUrl(issuer()), None, registration, revocation)
    methods = ["client_secret_post", "client_secret_basic", "none"]
    # Served as plain JSON: pydantic's AnyHttpUrl would add a trailing slash to the issuer, which
    # must match WEB_URL exactly.
    metadata_json = {
        **metadata.model_dump(mode="json", exclude_none=True),
        "issuer": issuer(),
        "scopes_supported": SCOPES,
        "token_endpoint_auth_methods_supported": methods,
        "revocation_endpoint_auth_methods_supported": methods,
    }

    async def serve_metadata(request: Request) -> Response:
        return JSONResponse(metadata_json, headers={"Cache-Control": "public, max-age=3600"})
    authenticator = HashedClientAuthenticator(provider)
    token_handler = TokenHandler(provider, authenticator)
    register_handler = RegistrationHandler(provider, options=registration)
    return [
        Route(
            "/.well-known/oauth-authorization-server",
            endpoint=cors_middleware(serve_metadata, ["GET", "OPTIONS"]),
            methods=["GET", "OPTIONS"],
        ),
        Route(
            "/authorize",
            endpoint=_body_limited(request_response(AuthorizationHandler(provider).handle)),
            methods=["GET", "POST"],
        ),
        Route(
            "/token",
            endpoint=_cors(_body_limited(request_response(_limited(token_handler.handle, "token", 600))), ["POST", "OPTIONS"]),
            methods=["POST", "OPTIONS"],
        ),
        Route(
            "/register",
            endpoint=_cors(
                _body_limited(
                    request_response(
                        _limited(register_handler.handle, "register", settings.oauth_registrations_per_hour)
                    )
                ),
                ["POST", "OPTIONS"],
            ),
            methods=["POST", "OPTIONS"],
        ),
        Route(
            "/revoke",
            endpoint=_cors(_body_limited(request_response(PublicRevocationHandler(provider, authenticator).handle)), ["POST", "OPTIONS"]),
            methods=["POST", "OPTIONS"],
        ),
        *create_protected_resource_routes(
            resource_url(), [issuer()], scopes_supported=SCOPES, resource_name="TestHub"
        ),
    ]


async def expire_oauth() -> int:
    """Hourly clean-up (worker): finished sign-in requests, expired access tokens of connections,
    and apps that registered but never connected anyone in 30 days."""
    now = datetime.now(UTC)
    async with SystemSession() as db, db.begin():
        a = await db.execute(text("DELETE FROM oauth_requests WHERE expires_at < :t"), {"t": now - timedelta(days=1)})
        b = await db.execute(
            text("DELETE FROM api_tokens WHERE grant_id IS NOT NULL AND expires_at < :t"), {"t": now - timedelta(days=1)}
        )
        c = await db.execute(
            text(
                "DELETE FROM oauth_clients c WHERE created_at < :t "
                "AND NOT EXISTS (SELECT 1 FROM oauth_grants g WHERE g.client_id = c.client_id)"
            ),
            {"t": now - timedelta(days=30)},
        )
    return (a.rowcount or 0) + (b.rowcount or 0) + (c.rowcount or 0)


def consent_redirect(req: OAuthRequest, **params: Any) -> str:
    return construct_redirect_uri(req.redirect_uri, state=req.state, **params)
