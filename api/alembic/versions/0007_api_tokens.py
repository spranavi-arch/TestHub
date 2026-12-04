"""Phase 3A: personal API tokens.

Revision ID: 0007_api_tokens
Revises: 0006_collaboration
Create Date: 2026-12-04
"""
import os
import re

from alembic import op

revision = "0007_api_tokens"
down_revision = "0006_collaboration"
branch_labels = None
depends_on = None

APP_ROLE = os.environ.get("APP_DB_ROLE", "testhub_app")
if not re.fullmatch(r"[a-z_][a-z0-9_]*", APP_ROLE):
    raise ValueError("APP_DB_ROLE must be a plain lowercase identifier")

CURRENT_ORG = "NULLIF(current_setting('app.org_id', true), '')::uuid"


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE api_tokens (
            id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id        uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            user_id       uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name          text NOT NULL,
            prefix        text NOT NULL,
            token_hash    text NOT NULL UNIQUE,
            scope         text NOT NULL CHECK (scope IN ('read', 'write')),
            expires_at    timestamptz NOT NULL,
            last_used_at  timestamptz,
            revoked_at    timestamptz,
            created_at    timestamptz NOT NULL DEFAULT clock_timestamp()
        )
        """
    )
    op.execute("CREATE INDEX ix_api_tokens_user ON api_tokens (user_id, created_at DESC)")
    op.execute("ALTER TABLE api_tokens ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON api_tokens "
        f"USING (org_id = {CURRENT_ORG}) WITH CHECK (org_id = {CURRENT_ORG})"
    )
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON api_tokens TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS api_tokens")
