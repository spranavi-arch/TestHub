"""Phase 2A: background jobs, custom fields, field sets, saved import mappings.

Revision ID: 0004_fields_and_jobs
Revises: 0003_case_ids
Create Date: 2026-12-03
"""
import os
import re

from alembic import op

revision = "0004_fields_and_jobs"
down_revision = "0003_case_ids"
branch_labels = None
depends_on = None

APP_ROLE = os.environ.get("APP_DB_ROLE", "testhub_app")
if not re.fullmatch(r"[a-z_][a-z0-9_]*", APP_ROLE):
    raise ValueError("APP_DB_ROLE must be a plain lowercase identifier")

NEW_TABLES = ["jobs", "custom_fields", "field_sets", "field_set_fields", "import_mappings"]
CURRENT_ORG = "NULLIF(current_setting('app.org_id', true), '')::uuid"


def _run(sql: str) -> None:
    """asyncpg runs one statement per call, so split on ';' (keep them out of comments and literals)."""
    for statement in sql.split(";"):
        if statement.strip():
            op.execute(statement)


def upgrade() -> None:
    _run(
        """
        CREATE TABLE jobs (
            id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id       uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            project_id   uuid REFERENCES projects(id) ON DELETE CASCADE,
            kind         text NOT NULL,
            status       text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'done', 'failed')),
            progress     integer NOT NULL DEFAULT 0,
            payload      jsonb NOT NULL DEFAULT '{}'::jsonb,
            result       jsonb,
            error        text,
            created_by   uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at   timestamptz NOT NULL DEFAULT now(),
            started_at   timestamptz,
            finished_at  timestamptz
        );
        CREATE INDEX ix_jobs_queue ON jobs (created_at) WHERE status = 'queued';
        CREATE INDEX ix_jobs_org ON jobs (org_id, created_at DESC);

        CREATE TABLE field_sets (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id      uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            name        text NOT NULL,
            created_at  timestamptz NOT NULL DEFAULT now(),
            deleted_at  timestamptz
        );
        CREATE UNIQUE INDEX ux_field_sets_name ON field_sets (org_id, lower(name)) WHERE deleted_at IS NULL;

        CREATE TABLE custom_fields (
            id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id       uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            entity       text NOT NULL CHECK (entity IN ('case', 'result')),
            type         text NOT NULL,
            name         text NOT NULL,
            description  text NOT NULL DEFAULT '',
            options      jsonb NOT NULL DEFAULT '{}'::jsonb,
            required     boolean NOT NULL DEFAULT false,
            position     integer NOT NULL DEFAULT 0,
            project_ids  uuid[],
            is_active    boolean NOT NULL DEFAULT true,
            created_at   timestamptz NOT NULL DEFAULT now(),
            deleted_at   timestamptz
        );
        CREATE UNIQUE INDEX ux_custom_fields_name ON custom_fields (org_id, entity, lower(name)) WHERE deleted_at IS NULL;

        CREATE TABLE field_set_fields (
            field_set_id  uuid NOT NULL REFERENCES field_sets(id) ON DELETE CASCADE,
            field_id      uuid NOT NULL REFERENCES custom_fields(id) ON DELETE CASCADE,
            org_id        uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            PRIMARY KEY (field_set_id, field_id)
        );

        CREATE TABLE import_mappings (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id      uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            project_id  uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            name        text NOT NULL,
            mapping     jsonb NOT NULL,
            created_by  uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at  timestamptz NOT NULL DEFAULT now()
        );
        CREATE UNIQUE INDEX ux_import_mappings_name ON import_mappings (project_id, lower(name));

        ALTER TABLE test_cases
            ADD COLUMN field_set_id uuid REFERENCES field_sets(id) ON DELETE SET NULL,
            ADD COLUMN custom_values jsonb NOT NULL DEFAULT '{}'::jsonb;
        ALTER TABLE test_case_versions ADD COLUMN custom_values jsonb NOT NULL DEFAULT '{}'::jsonb;
        ALTER TABLE results ADD COLUMN custom_values jsonb NOT NULL DEFAULT '{}'::jsonb;
        CREATE INDEX ix_test_cases_custom_values ON test_cases USING gin (custom_values);
        CREATE INDEX ix_results_custom_values ON results USING gin (custom_values)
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
        ALTER TABLE results DROP COLUMN IF EXISTS custom_values;
        ALTER TABLE test_case_versions DROP COLUMN IF EXISTS custom_values;
        ALTER TABLE test_cases DROP COLUMN IF EXISTS custom_values, DROP COLUMN IF EXISTS field_set_id;
        DROP TABLE IF EXISTS import_mappings;
        DROP TABLE IF EXISTS field_set_fields;
        DROP TABLE IF EXISTS custom_fields;
        DROP TABLE IF EXISTS field_sets;
        DROP TABLE IF EXISTS jobs
        """
    )
