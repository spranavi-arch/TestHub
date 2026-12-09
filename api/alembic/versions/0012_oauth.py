"""OAuth (5B): Claude and ChatGPT on the web connect as each person.

Revision ID: 0012_oauth
Revises: 0011_hardening
Create Date: 2026-12-08
"""
import os
import re

from alembic import op

revision = "0012_oauth"
down_revision = "0011_hardening"
branch_labels = None
depends_on = None

APP_ROLE = os.environ.get("APP_DB_ROLE", "testhub_app")
if not re.fullmatch(r"[a-z_][a-z0-9_]*", APP_ROLE):
    raise ValueError("APP_DB_ROLE must be a plain lowercase identifier")

CURRENT_ORG = "NULLIF(current_setting('app.org_id', true), '')::uuid"


def upgrade() -> None:
    # Apps that registered themselves (RFC 7591). They register before anyone signs in, so
    # only the owner connection uses this table.
    op.execute(
        """
        CREATE TABLE oauth_clients (
            client_id           text PRIMARY KEY,
            client_secret_hash  text,
            client_name         text,
            redirect_uris       jsonb NOT NULL,
            info                jsonb NOT NULL,
            created_at          timestamptz NOT NULL DEFAULT now(),
            last_used_at        timestamptz
        )
        """
    )
    op.execute(f"REVOKE ALL ON oauth_clients FROM {APP_ROLE}")

    # One sign-in request: created at /authorize, completed on the consent page, then
    # exchanged once at /token. Owner connection only.
    op.execute(
        """
        CREATE TABLE oauth_requests (
            id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            client_id          text NOT NULL REFERENCES oauth_clients(client_id) ON DELETE CASCADE,
            redirect_uri       text NOT NULL,
            redirect_explicit  boolean NOT NULL,
            code_challenge     text NOT NULL,
            state              text,
            scopes             text NOT NULL DEFAULT '',
            resource           text,
            org_id             uuid REFERENCES organizations(id) ON DELETE CASCADE,
            user_id            uuid REFERENCES users(id) ON DELETE CASCADE,
            scope              text,
            code_hash          text UNIQUE,
            code_expires_at    timestamptz,
            created_at         timestamptz NOT NULL DEFAULT now(),
            expires_at         timestamptz NOT NULL,
            used_at            timestamptz
        )
        """
    )
    op.execute(f"REVOKE ALL ON oauth_requests FROM {APP_ROLE}")
    # Owner role only; RLS as well, like every table with org_id (org_id is set at consent).
    op.execute("ALTER TABLE oauth_requests ENABLE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_isolation ON oauth_requests "
        f"USING (org_id = {CURRENT_ORG}) WITH CHECK (org_id = {CURRENT_ORG})"
    )

    # One connection (an app acting as a person). Listed in Profile and Admin through the
    # app role, so it is isolated per organisation.
    op.execute(
        """
        CREATE TABLE oauth_grants (
            id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id             uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            user_id            uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            client_id          text NOT NULL REFERENCES oauth_clients(client_id) ON DELETE CASCADE,
            app_name           text NOT NULL,
            app_host           text NOT NULL,
            scope              text NOT NULL,
            resource           text,
            refresh_hash       text UNIQUE,
            prev_refresh_hash  text,
            created_at         timestamptz NOT NULL DEFAULT now(),
            last_used_at       timestamptz,
            revoked_at         timestamptz
        )
        """
    )
    op.execute("CREATE INDEX ix_oauth_grants_org ON oauth_grants (org_id, revoked_at)")
    op.execute("CREATE INDEX ix_oauth_grants_prev ON oauth_grants (prev_refresh_hash)")
    op.execute(f"GRANT SELECT, UPDATE ON oauth_grants TO {APP_ROLE}")
    op.execute("ALTER TABLE oauth_grants ENABLE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_isolation ON oauth_grants "
        f"USING (org_id = {CURRENT_ORG}) WITH CHECK (org_id = {CURRENT_ORG})"
    )

    # An OAuth access token is an ordinary API token that belongs to a connection.
    op.execute(
        "ALTER TABLE api_tokens ADD COLUMN grant_id uuid REFERENCES oauth_grants(id) ON DELETE CASCADE"
    )
    op.execute("CREATE INDEX ix_api_tokens_grant ON api_tokens (grant_id)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_api_tokens_grant")
    op.execute("ALTER TABLE api_tokens DROP COLUMN IF EXISTS grant_id")
    op.execute("DROP TABLE IF EXISTS oauth_grants")
    op.execute("DROP TABLE IF EXISTS oauth_requests")
    op.execute("DROP TABLE IF EXISTS oauth_clients")
