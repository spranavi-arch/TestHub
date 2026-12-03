"""Phase 1 core MVP: repository (suites, sections, cases, versions), statuses, runs, results.

Revision ID: 0002_core_mvp
Revises: 0001_foundation
Create Date: 2026-12-03
"""
import os
import re

from alembic import op

revision = "0002_core_mvp"
down_revision = "0001_foundation"
branch_labels = None
depends_on = None

APP_ROLE = os.environ.get("APP_DB_ROLE", "testhub_app")
if not re.fullmatch(r"[a-z_][a-z0-9_]*", APP_ROLE):
    raise ValueError("APP_DB_ROLE must be a plain lowercase identifier")

TENANT_TABLES = [
    "test_suites",
    "sections",
    "test_case_types",
    "test_cases",
    "test_case_versions",
    "result_statuses",
    "test_runs",
    "run_cases",
    "results",
]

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
        CREATE TABLE test_suites (
            id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id         uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            project_id     uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            name           text NOT NULL,
            description    text NOT NULL DEFAULT '',
            position       integer NOT NULL DEFAULT 0,
            created_by     uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at     timestamptz NOT NULL DEFAULT now(),
            updated_at     timestamptz NOT NULL DEFAULT now(),
            deleted_at     timestamptz,
            deleted_batch  uuid
        );
        CREATE INDEX ix_suites_project ON test_suites (project_id, position) WHERE deleted_at IS NULL;

        CREATE TABLE sections (
            id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id         uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            project_id     uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            suite_id       uuid NOT NULL REFERENCES test_suites(id) ON DELETE CASCADE,
            name           text NOT NULL,
            description    text NOT NULL DEFAULT '',
            position       integer NOT NULL DEFAULT 0,
            created_by     uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at     timestamptz NOT NULL DEFAULT now(),
            updated_at     timestamptz NOT NULL DEFAULT now(),
            deleted_at     timestamptz,
            deleted_batch  uuid
        );
        CREATE INDEX ix_sections_suite ON sections (suite_id, position) WHERE deleted_at IS NULL;

        CREATE TABLE test_case_types (
            id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id     uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            name       text NOT NULL,
            position   integer NOT NULL DEFAULT 0,
            is_active  boolean NOT NULL DEFAULT true,
            UNIQUE (org_id, name)
        );

        CREATE TABLE test_cases (
            id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id            uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            project_id        uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            section_id        uuid NOT NULL REFERENCES sections(id) ON DELETE CASCADE,
            number            integer NOT NULL,
            title             text NOT NULL,
            type_id           uuid REFERENCES test_case_types(id) ON DELETE SET NULL,
            priority          text NOT NULL DEFAULT 'medium'
                              CHECK (priority IN ('critical', 'high', 'medium', 'low')),
            estimate_minutes  integer CHECK (estimate_minutes >= 0),
            position          integer NOT NULL DEFAULT 0,
            version_no        integer NOT NULL DEFAULT 1,
            created_by        uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at        timestamptz NOT NULL DEFAULT now(),
            updated_by        uuid REFERENCES users(id) ON DELETE SET NULL,
            updated_at        timestamptz NOT NULL DEFAULT now(),
            deleted_at        timestamptz,
            deleted_batch     uuid,
            UNIQUE (project_id, number)
        );
        CREATE INDEX ix_cases_section ON test_cases (section_id, position) WHERE deleted_at IS NULL;
        CREATE INDEX ix_cases_project ON test_cases (project_id) WHERE deleted_at IS NULL;

        -- Immutable: every save of a case adds a row here. The app role may not UPDATE or DELETE.
        CREATE TABLE test_case_versions (
            id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id            uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            case_id           uuid NOT NULL REFERENCES test_cases(id) ON DELETE CASCADE,
            version_no        integer NOT NULL,
            title             text NOT NULL,
            preconditions     text NOT NULL DEFAULT '',
            steps             jsonb NOT NULL DEFAULT '[]'::jsonb,
            type_id           uuid REFERENCES test_case_types(id) ON DELETE SET NULL,
            priority          text NOT NULL,
            estimate_minutes  integer,
            created_by        uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at        timestamptz NOT NULL DEFAULT now(),
            UNIQUE (case_id, version_no)
        );

        -- Fixed slots per org, renamed and reordered by admins. Custom statuses (Phase 4)
        -- activate further slots.
        CREATE TABLE result_statuses (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id      uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            slot        integer NOT NULL,
            system_key  text NOT NULL,
            name        text NOT NULL,
            color       text NOT NULL,
            is_final    boolean NOT NULL,
            is_active   boolean NOT NULL DEFAULT true,
            position    integer NOT NULL,
            UNIQUE (org_id, slot),
            UNIQUE (org_id, system_key)
        );

        CREATE TABLE test_runs (
            id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id            uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            project_id        uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            number            integer NOT NULL,
            name              text NOT NULL,
            description       text NOT NULL DEFAULT '',
            deadline          date,
            selection_mode    text NOT NULL DEFAULT 'all'
                              CHECK (selection_mode IN ('all', 'filter', 'manual')),
            selection_filter  jsonb NOT NULL DEFAULT '{}'::jsonb,
            is_locked         boolean NOT NULL DEFAULT false,
            locked_by         uuid REFERENCES users(id) ON DELETE SET NULL,
            locked_at         timestamptz,
            created_by        uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at        timestamptz NOT NULL DEFAULT now(),
            updated_at        timestamptz NOT NULL DEFAULT now(),
            deleted_at        timestamptz,
            UNIQUE (project_id, number)
        );
        CREATE INDEX ix_runs_project ON test_runs (project_id, created_at DESC) WHERE deleted_at IS NULL;

        CREATE TABLE run_cases (
            id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id           uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            run_id           uuid NOT NULL REFERENCES test_runs(id) ON DELETE CASCADE,
            case_id          uuid NOT NULL REFERENCES test_cases(id) ON DELETE CASCADE,
            case_version_id  uuid NOT NULL REFERENCES test_case_versions(id) ON DELETE RESTRICT,
            assignee_id      uuid REFERENCES users(id) ON DELETE SET NULL,
            status_id        uuid NOT NULL REFERENCES result_statuses(id) ON DELETE RESTRICT,
            last_result_at   timestamptz,
            position         integer NOT NULL DEFAULT 0,
            added_at         timestamptz NOT NULL DEFAULT now(),
            UNIQUE (run_id, case_id)
        );
        CREATE INDEX ix_run_cases_assignee ON run_cases (assignee_id) WHERE assignee_id IS NOT NULL;

        CREATE TABLE results (
            id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id          uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            run_case_id     uuid NOT NULL REFERENCES run_cases(id) ON DELETE CASCADE,
            status_id       uuid NOT NULL REFERENCES result_statuses(id) ON DELETE RESTRICT,
            comment         text NOT NULL DEFAULT '',
            time_spent_min  integer CHECK (time_spent_min >= 0),
            created_by      uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at      timestamptz NOT NULL DEFAULT clock_timestamp(),
            updated_at      timestamptz NOT NULL DEFAULT clock_timestamp()
        );
        CREATE INDEX ix_results_run_case ON results (run_case_id, created_at)
        """
    )

    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            f"USING (org_id = {CURRENT_ORG}) WITH CHECK (org_id = {CURRENT_ORG})"
        )

    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {', '.join(TENANT_TABLES)} TO {APP_ROLE}")
    op.execute(f"REVOKE UPDATE, DELETE ON test_case_versions FROM {APP_ROLE}")

    # Defaults for organizations that already exist. New ones are seeded at sign-up
    # (app/core/seed.py keeps the same values).
    _run(
        """
        INSERT INTO test_case_types (org_id, name, position)
        SELECT o.id, t.name, t.position FROM organizations o
        CROSS JOIN (VALUES ('Functional', 1), ('Regression', 2), ('Smoke', 3), ('Acceptance', 4), ('Other', 5))
            AS t(name, position)
        ON CONFLICT DO NOTHING;

        INSERT INTO result_statuses (org_id, slot, system_key, name, color, is_final, position)
        SELECT o.id, s.slot, s.system_key, s.name, s.color, s.is_final, s.slot FROM organizations o
        CROSS JOIN (VALUES
            (1, 'passed', 'Passed', '#16a34a', true),
            (2, 'failed', 'Failed', '#dc2626', true),
            (3, 'blocked', 'Blocked', '#7c3aed', true),
            (4, 'retest', 'Retest', '#d97706', false),
            (5, 'untested', 'Untested', '#94a3b8', false)
        ) AS s(slot, system_key, name, color, is_final)
        ON CONFLICT DO NOTHING
        """
    )


def downgrade() -> None:
    _run(
        """
        DROP TABLE IF EXISTS results, run_cases, test_runs, result_statuses, test_case_versions,
            test_cases, test_case_types, sections, test_suites CASCADE
        """
    )
