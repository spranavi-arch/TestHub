"""Phase 0 foundation: tenancy, users, roles, projects, invites, activity, attachments, key counters.

Revision ID: 0001_foundation
Revises:
Create Date: 2026-12-03
"""
import os
import re

from alembic import op

revision = "0001_foundation"
down_revision = None
branch_labels = None
depends_on = None

APP_ROLE = os.environ.get("APP_DB_ROLE", "testhub_app")
if not re.fullmatch(r"[a-z_][a-z0-9_]*", APP_ROLE):
    raise ValueError("APP_DB_ROLE must be a plain lowercase identifier")

# Every table that carries org_id gets the same tenant-isolation policy.
TENANT_TABLES = [
    "users",
    "roles",
    "projects",
    "project_members",
    "invitations",
    "activity_log",
    "attachments",
    "key_counters",
]

# NULLIF guards against an empty setting on a pooled connection (''::uuid would error).
CURRENT_ORG = "NULLIF(current_setting('app.org_id', true), '')::uuid"


def _run(sql: str) -> None:
    """asyncpg runs one statement per call, so split the script on ';'.
    (Keep semicolons out of comments and string literals in this file.)"""
    for statement in sql.split(";"):
        if statement.strip():
            op.execute(statement)


def upgrade() -> None:
    _run(
        """
        CREATE TABLE organizations (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            name        text NOT NULL,
            slug        text NOT NULL UNIQUE,
            plan        text NOT NULL DEFAULT 'free',
            settings    jsonb NOT NULL DEFAULT '{}'::jsonb,
            created_at  timestamptz NOT NULL DEFAULT now()
        );

        CREATE TABLE users (
            id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id         uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            email          text NOT NULL UNIQUE,  -- stored lowercase, one login = one org
            name           text NOT NULL,
            initials       text NOT NULL,
            password_hash  text NOT NULL,
            is_admin       boolean NOT NULL DEFAULT false,
            is_active      boolean NOT NULL DEFAULT true,
            locale         text NOT NULL DEFAULT 'en',
            timezone       text NOT NULL DEFAULT 'UTC',
            theme          text NOT NULL DEFAULT 'system',
            created_at     timestamptz NOT NULL DEFAULT now(),
            updated_at     timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_users_org ON users (org_id);

        CREATE TABLE roles (
            id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id       uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            name         text NOT NULL,
            permissions  text[] NOT NULL DEFAULT '{}',
            is_system    boolean NOT NULL DEFAULT false,
            created_at   timestamptz NOT NULL DEFAULT now(),
            UNIQUE (org_id, name)
        );

        CREATE TABLE projects (
            id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id         uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            number         integer NOT NULL,
            key            text NOT NULL,
            name           text NOT NULL,
            description    text NOT NULL DEFAULT '',
            external_id    text,
            automation_id  text,
            created_by     uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at     timestamptz NOT NULL DEFAULT now(),
            updated_at     timestamptz NOT NULL DEFAULT now(),
            deleted_at     timestamptz,
            UNIQUE (org_id, number)
        );
        CREATE UNIQUE INDEX uq_projects_org_key_live ON projects (org_id, key) WHERE deleted_at IS NULL;

        CREATE TABLE project_members (
            org_id      uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            project_id  uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            user_id     uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            role_id     uuid NOT NULL REFERENCES roles(id) ON DELETE RESTRICT,
            created_at  timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (project_id, user_id)
        );
        CREATE INDEX ix_project_members_user ON project_members (user_id);
        CREATE INDEX ix_project_members_role ON project_members (role_id);

        CREATE TABLE invitations (
            id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id         uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            email          text NOT NULL,
            token_hash     text NOT NULL UNIQUE,
            is_admin       boolean NOT NULL DEFAULT false,
            project_roles  jsonb NOT NULL DEFAULT '[]'::jsonb,
            invited_by     uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at     timestamptz NOT NULL DEFAULT now(),
            expires_at     timestamptz NOT NULL,
            accepted_at    timestamptz,
            revoked_at     timestamptz
        );
        CREATE INDEX ix_invitations_org_email ON invitations (org_id, email);

        CREATE TABLE activity_log (
            id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id       uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            project_id   uuid REFERENCES projects(id) ON DELETE CASCADE,
            actor_id     uuid REFERENCES users(id) ON DELETE SET NULL,
            action       text NOT NULL,
            entity_type  text NOT NULL,
            entity_id    uuid,
            diff         jsonb NOT NULL DEFAULT '{}'::jsonb,
            at           timestamptz NOT NULL DEFAULT clock_timestamp()
        );
        CREATE INDEX ix_activity_project_at ON activity_log (project_id, at DESC);
        CREATE INDEX ix_activity_org_at ON activity_log (org_id, at DESC);

        CREATE TABLE attachments (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id      uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            owner_type  text NOT NULL,
            owner_id    uuid NOT NULL,
            blob_path   text NOT NULL UNIQUE,
            filename    text NOT NULL,
            size        bigint NOT NULL,
            mime        text NOT NULL,
            created_by  uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at  timestamptz NOT NULL DEFAULT now(),
            deleted_at  timestamptz
        );
        CREATE INDEX ix_attachments_owner ON attachments (owner_type, owner_id);

        -- Gap-free counters. scope_id = org_id for org-wide sequences.
        CREATE TABLE key_counters (
            org_id      uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            scope_id    uuid NOT NULL,
            entity      text NOT NULL,
            next_value  bigint NOT NULL,
            PRIMARY KEY (org_id, scope_id, entity)
        );
        """
    )

    # --- Row-level security -------------------------------------------------
    op.execute("ALTER TABLE organizations ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON organizations "
        f"USING (id = {CURRENT_ORG}) WITH CHECK (id = {CURRENT_ORG})"
    )
    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            f"USING (org_id = {CURRENT_ORG}) WITH CHECK (org_id = {CURRENT_ORG})"
        )

    # --- Grants for the restricted application role ---------------------------
    op.execute(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {APP_ROLE}")
    op.execute(f"REVOKE ALL ON alembic_version FROM {APP_ROLE}")
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {APP_ROLE}"
    )


def downgrade() -> None:
    _run(
        """
        DROP TABLE IF EXISTS key_counters, attachments, activity_log, invitations,
            project_members, projects, roles, users, organizations CASCADE;
        """
    )
