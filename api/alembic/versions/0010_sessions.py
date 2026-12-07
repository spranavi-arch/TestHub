"""Sessions and token rate limits move from Redis to Postgres (2026-12-07).

Revision ID: 0010_sessions
Revises: 0009_issue_time
Create Date: 2026-12-07
"""
import os
import re

import sqlalchemy as sa
from alembic import op

revision = "0010_sessions"
down_revision = "0009_issue_time"
branch_labels = None
depends_on = None

APP_ROLE = os.environ.get("APP_DB_ROLE", "testhub_app")
if not re.fullmatch(r"[a-z_][a-z0-9_]*", APP_ROLE):
    raise ValueError("APP_DB_ROLE must be a plain lowercase identifier")

CURRENT_ORG = "NULLIF(current_setting('app.org_id', true), '')::uuid"


def upgrade() -> None:
    # Browser sign-ins. Looked up before the org is known, so no row-level security:
    # only the owner connection reads it, and the restricted app role gets no access at all.
    op.execute(
        """
        CREATE TABLE sessions (
            id_hash       text PRIMARY KEY,
            user_id       uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            org_id        uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            created_at    timestamptz NOT NULL DEFAULT now(),
            last_seen_at  timestamptz NOT NULL DEFAULT now(),
            expires_at    timestamptz NOT NULL
        )
        """
    )
    op.execute("CREATE INDEX ix_sessions_user ON sessions (user_id)")
    op.execute("CREATE INDEX ix_sessions_expires ON sessions (expires_at)")
    op.execute(f"REVOKE ALL ON sessions FROM {APP_ROLE}")
    # A second layer, like every table with org_id: the owner role (table owner) bypasses this,
    # and if the app role were ever granted access it would still see only its own org.
    op.execute("ALTER TABLE sessions ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON sessions USING (org_id = {CURRENT_ORG}) WITH CHECK (org_id = {CURRENT_ORG})"
    )

    # Per-token request counter for the current minute (replaces the Redis INCR key).
    op.add_column("api_tokens", sa.Column("rate_window", sa.BigInteger(), nullable=True))
    op.add_column("api_tokens", sa.Column("rate_count", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    op.drop_column("api_tokens", "rate_count")
    op.drop_column("api_tokens", "rate_window")
    op.execute("DROP TABLE IF EXISTS sessions")
