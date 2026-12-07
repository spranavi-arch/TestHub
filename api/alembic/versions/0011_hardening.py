"""Ready for the internet (5A): built-in admins, sign-in limits, password resets.

Revision ID: 0011_hardening
Revises: 0010_sessions
Create Date: 2026-12-07
"""
import os
import re

import sqlalchemy as sa
from alembic import op

revision = "0011_hardening"
down_revision = "0010_sessions"
branch_labels = None
depends_on = None

APP_ROLE = os.environ.get("APP_DB_ROLE", "testhub_app")
if not re.fullmatch(r"[a-z_][a-z0-9_]*", APP_ROLE):
    raise ValueError("APP_DB_ROLE must be a plain lowercase identifier")

CURRENT_ORG = "NULLIF(current_setting('app.org_id', true), '')::uuid"


def upgrade() -> None:
    op.add_column("users", sa.Column("is_builtin", sa.Boolean(), nullable=False, server_default="false"))
    op.add_column("users", sa.Column("must_change_password", sa.Boolean(), nullable=False, server_default="false"))
    op.add_column("users", sa.Column("failed_logins", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("users", sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True))

    # One-time password reset links. Read before anyone is signed in, so only the owner
    # connection uses this table; the restricted app role gets no access.
    op.execute(
        """
        CREATE TABLE password_resets (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id      uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            user_id     uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            token_hash  text NOT NULL UNIQUE,
            created_by  uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at  timestamptz NOT NULL DEFAULT now(),
            expires_at  timestamptz NOT NULL,
            used_at     timestamptz
        )
        """
    )
    op.execute("CREATE INDEX ix_password_resets_user ON password_resets (user_id, created_at)")
    op.execute(f"REVOKE ALL ON password_resets FROM {APP_ROLE}")
    op.execute("ALTER TABLE password_resets ENABLE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_isolation ON password_resets "
        f"USING (org_id = {CURRENT_ORG}) WITH CHECK (org_id = {CURRENT_ORG})"
    )

    # Failed sign-ins per client address in the current 15-minute window. Not tied to an org.
    op.execute(
        """
        CREATE TABLE login_throttle (
            ip            text PRIMARY KEY,
            window_start  bigint NOT NULL,
            count         integer NOT NULL DEFAULT 0
        )
        """
    )
    op.execute(f"REVOKE ALL ON login_throttle FROM {APP_ROLE}")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS login_throttle")
    op.execute("DROP TABLE IF EXISTS password_resets")
    for col in ("locked_until", "failed_logins", "must_change_password", "is_builtin"):
        op.drop_column("users", col)
