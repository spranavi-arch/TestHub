"""Phase 2B: test plans, issues (slim), requirements, case references.

Revision ID: 0005_plans_issues_reqs
Revises: 0004_fields_and_jobs
Create Date: 2026-12-03
"""
import os
import re

from alembic import op

revision = "0005_plans_issues_reqs"
down_revision = "0004_fields_and_jobs"
branch_labels = None
depends_on = None

APP_ROLE = os.environ.get("APP_DB_ROLE", "testhub_app")
if not re.fullmatch(r"[a-z_][a-z0-9_]*", APP_ROLE):
    raise ValueError("APP_DB_ROLE must be a plain lowercase identifier")

NEW_TABLES = ["test_plans", "issues", "issue_events", "result_issues", "requirements", "requirement_cases"]
CURRENT_ORG = "NULLIF(current_setting('app.org_id', true), '')::uuid"

# The seeded Tester role before and after this change (catalog order).
OLD_TESTER = "{project.view,test_case.view,test_run.view}"
NEW_TESTER = "{project.view,test_case.view,test_run.view,issue.view,issue.edit}"


def _run(sql: str) -> None:
    """asyncpg runs one statement per call, so split on ';' (keep them out of comments and literals)."""
    for statement in sql.split(";"):
        if statement.strip():
            op.execute(statement)


def upgrade() -> None:
    _run(
        """
        CREATE TABLE test_plans (
            id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id       uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            project_id   uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            number       integer NOT NULL,
            name         text NOT NULL,
            description  text NOT NULL DEFAULT '',
            created_by   uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at   timestamptz NOT NULL DEFAULT now(),
            updated_at   timestamptz NOT NULL DEFAULT now(),
            deleted_at   timestamptz
        );
        CREATE UNIQUE INDEX ux_test_plans_number ON test_plans (project_id, number);
        ALTER TABLE test_runs ADD COLUMN plan_id uuid REFERENCES test_plans(id) ON DELETE SET NULL;
        CREATE INDEX ix_test_runs_plan ON test_runs (plan_id) WHERE plan_id IS NOT NULL;

        CREATE TABLE issues (
            id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id       uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            project_id   uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            number       integer NOT NULL,
            title        text NOT NULL,
            description  text NOT NULL DEFAULT '',
            status       text NOT NULL DEFAULT 'new'
                         CHECK (status IN ('new', 'in_progress', 'resolved', 'blocked', 'closed')),
            priority     text NOT NULL DEFAULT 'medium' CHECK (priority IN ('critical', 'high', 'medium', 'low')),
            assignee_id  uuid REFERENCES users(id) ON DELETE SET NULL,
            reporter_id  uuid REFERENCES users(id) ON DELETE SET NULL,
            due_date     date,
            created_at   timestamptz NOT NULL DEFAULT now(),
            updated_at   timestamptz NOT NULL DEFAULT now(),
            deleted_at   timestamptz
        );
        CREATE UNIQUE INDEX ux_issues_number ON issues (project_id, number);
        CREATE INDEX ix_issues_project ON issues (project_id, status) WHERE deleted_at IS NULL;

        CREATE TABLE issue_events (
            id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id      uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            issue_id    uuid NOT NULL REFERENCES issues(id) ON DELETE CASCADE,
            actor_id    uuid REFERENCES users(id) ON DELETE SET NULL,
            kind        text NOT NULL,
            data        jsonb NOT NULL DEFAULT '{}'::jsonb,
            created_at  timestamptz NOT NULL DEFAULT clock_timestamp()
        );
        CREATE INDEX ix_issue_events_issue ON issue_events (issue_id, created_at);

        CREATE TABLE result_issues (
            result_id   uuid NOT NULL REFERENCES results(id) ON DELETE CASCADE,
            issue_id    uuid NOT NULL REFERENCES issues(id) ON DELETE CASCADE,
            org_id      uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            created_by  uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at  timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (result_id, issue_id)
        );
        CREATE INDEX ix_result_issues_issue ON result_issues (issue_id);

        CREATE TABLE requirements (
            id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            org_id       uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            project_id   uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            number       integer NOT NULL,
            name         text NOT NULL,
            description  text NOT NULL DEFAULT '',
            external_id  text,
            tags         text[] NOT NULL DEFAULT '{}',
            created_by   uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at   timestamptz NOT NULL DEFAULT now(),
            updated_at   timestamptz NOT NULL DEFAULT now(),
            deleted_at   timestamptz
        );
        CREATE UNIQUE INDEX ux_requirements_number ON requirements (project_id, number);
        CREATE UNIQUE INDEX ux_requirements_external_id ON requirements (project_id, lower(external_id))
            WHERE deleted_at IS NULL AND external_id IS NOT NULL;
        CREATE INDEX ix_requirements_tags ON requirements USING gin (tags);

        CREATE TABLE requirement_cases (
            requirement_id  uuid NOT NULL REFERENCES requirements(id) ON DELETE CASCADE,
            case_id         uuid NOT NULL REFERENCES test_cases(id) ON DELETE CASCADE,
            org_id          uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            PRIMARY KEY (requirement_id, case_id)
        );
        CREATE INDEX ix_requirement_cases_case ON requirement_cases (case_id);

        ALTER TABLE test_cases ADD COLUMN refs text[] NOT NULL DEFAULT '{}';
        CREATE INDEX ix_test_cases_refs ON test_cases USING gin (refs) WHERE cardinality(refs) > 0
        """
    )
    for table in NEW_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            f"USING (org_id = {CURRENT_ORG}) WITH CHECK (org_id = {CURRENT_ORG})"
        )
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {', '.join(NEW_TABLES)} TO {APP_ROLE}")
    # Testers can report bugs: add Issues › View and Edit to the seeded Tester role,
    # but only where an admin hasn't changed that role's permissions.
    op.execute(
        f"UPDATE roles SET permissions = '{NEW_TESTER}' "
        f"WHERE is_system AND name = 'Tester' AND permissions = '{OLD_TESTER}'"
    )


def downgrade() -> None:
    op.execute(
        f"UPDATE roles SET permissions = '{OLD_TESTER}' "
        f"WHERE is_system AND name = 'Tester' AND permissions = '{NEW_TESTER}'"
    )
    _run(
        """
        ALTER TABLE test_cases DROP COLUMN IF EXISTS refs;
        DROP TABLE IF EXISTS requirement_cases;
        DROP TABLE IF EXISTS requirements;
        DROP TABLE IF EXISTS result_issues;
        DROP TABLE IF EXISTS issue_events;
        DROP TABLE IF EXISTS issues;
        ALTER TABLE test_runs DROP COLUMN IF EXISTS plan_id;
        DROP TABLE IF EXISTS test_plans
        """
    )
