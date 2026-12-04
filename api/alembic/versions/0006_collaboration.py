"""Phase 2C: comments with @mentions, notifications, notification preferences.

Revision ID: 0006_collaboration
Revises: 0005_plans_issues_reqs
Create Date: 2026-12-04
"""
import os
import re

from alembic import op

revision = "0006_collaboration"
down_revision = "0005_plans_issues_reqs"
branch_labels = None
depends_on = None

APP_ROLE = os.environ.get("APP_DB_ROLE", "testhub_app")
if not re.fullmatch(r"[a-z_][a-z0-9_]*", APP_ROLE):
    raise ValueError("APP_DB_ROLE must be a plain lowercase identifier")

NEW_TABLES = ["comments", "comment_mentions", "notifications"]
CURRENT_ORG = "NULLIF(current_setting('app.org_id', true), '')::uuid"


def _run(sql: str) -> None:
    for statement in sql.split(";"):
        if statement.strip():
            op.execute(statement)


def upgrade() -> None:
    _run(
        """
        CREATE TABLE comments (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id      uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            project_id  uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            owner_type  text NOT NULL CHECK (owner_type IN ('case', 'run', 'issue', 'requirement')),
            owner_id    uuid NOT NULL,
            parent_id   uuid REFERENCES comments(id) ON DELETE CASCADE,
            body        text NOT NULL,
            author_id   uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at  timestamptz NOT NULL DEFAULT clock_timestamp(),
            edited_at   timestamptz,
            deleted_at  timestamptz
        );
        CREATE INDEX ix_comments_owner ON comments (owner_type, owner_id, created_at);

        CREATE TABLE comment_mentions (
            comment_id  uuid NOT NULL REFERENCES comments(id) ON DELETE CASCADE,
            user_id     uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            org_id      uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            PRIMARY KEY (comment_id, user_id)
        );

        CREATE TABLE notifications (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id      uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            user_id     uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            project_id  uuid REFERENCES projects(id) ON DELETE CASCADE,
            kind        text NOT NULL,
            actor_id    uuid REFERENCES users(id) ON DELETE SET NULL,
            payload     jsonb NOT NULL DEFAULT '{}'::jsonb,
            created_at  timestamptz NOT NULL DEFAULT clock_timestamp(),
            read_at     timestamptz
        );
        CREATE INDEX ix_notifications_user ON notifications (user_id, created_at DESC);
        CREATE INDEX ix_notifications_unread ON notifications (user_id) WHERE read_at IS NULL;

        ALTER TABLE users ADD COLUMN preferences jsonb NOT NULL DEFAULT '{}'::jsonb
        """
    )
    for table in NEW_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            f"USING (org_id = {CURRENT_ORG}) WITH CHECK (org_id = {CURRENT_ORG})"
        )
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {', '.join(NEW_TABLES)} TO {APP_ROLE}")


def downgrade() -> None:
    _run(
        """
        ALTER TABLE users DROP COLUMN IF EXISTS preferences;
        DROP TABLE IF EXISTS notifications;
        DROP TABLE IF EXISTS comment_mentions;
        DROP TABLE IF EXISTS comments
        """
    )
