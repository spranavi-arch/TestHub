"""External ID and Automation ID on test cases, each unique within a project.

Revision ID: 0003_case_ids
Revises: 0002_core_mvp
Create Date: 2026-12-03
"""
from alembic import op

revision = "0003_case_ids"
down_revision = "0002_core_mvp"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE test_cases ADD COLUMN external_id text, ADD COLUMN automation_id text")
    # Case-insensitive and ignoring deleted cases, so a deleted case doesn't block reusing its ID.
    op.execute(
        "CREATE UNIQUE INDEX ux_test_cases_external_id ON test_cases (project_id, lower(external_id)) "
        "WHERE external_id IS NOT NULL AND deleted_at IS NULL"
    )
    op.execute(
        "CREATE UNIQUE INDEX ux_test_cases_automation_id ON test_cases (project_id, lower(automation_id)) "
        "WHERE automation_id IS NOT NULL AND deleted_at IS NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ux_test_cases_automation_id")
    op.execute("DROP INDEX IF EXISTS ux_test_cases_external_id")
    op.execute("ALTER TABLE test_cases DROP COLUMN IF EXISTS automation_id, DROP COLUMN IF EXISTS external_id")
