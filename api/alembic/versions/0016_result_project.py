"""Results carry their run and project (load test, 5D-L).

Dashboards, the overview and reports count results in a project over the last N days. A result
only pointed at its run case, so every such count had to read all of the project's run cases
(900k in the load test, about a second each time). With run_id and project_id on the result,
and an index on (project_id, created_at), the database reads only the results in the range
(the 30-day project dashboard went from 6 s to 1.4 s with 1M results).

A result never moves: its run case stays in one run, and a run stays in one project.

Also an index on run_cases(case_id): a case's history and trend, and requirement statuses, look up
a case's run cases, which read the whole table without it.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0016_result_project"
down_revision = "0015_repair_escaped_steps"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("results", sa.Column("run_id", UUID(as_uuid=True), nullable=True))
    op.add_column("results", sa.Column("project_id", UUID(as_uuid=True), nullable=True))
    op.execute(
        "UPDATE results r SET run_id = rc.run_id, project_id = t.project_id "
        "FROM run_cases rc JOIN test_runs t ON t.id = rc.run_id WHERE rc.id = r.run_case_id"
    )
    op.alter_column("results", "run_id", nullable=False)
    op.alter_column("results", "project_id", nullable=False)
    op.create_foreign_key("results_run_id_fkey", "results", "test_runs", ["run_id"], ["id"], ondelete="CASCADE")
    op.create_foreign_key(
        "results_project_id_fkey", "results", "projects", ["project_id"], ["id"], ondelete="CASCADE"
    )
    # The other columns those counts read are in the index too, so the table isn't visited.
    op.create_index(
        "ix_results_project_at", "results", ["project_id", "created_at"],
        postgresql_include=["run_id", "run_case_id", "status_id", "created_by", "time_spent_min"],
    )
    op.create_index("ix_run_cases_case", "run_cases", ["case_id"])


def downgrade() -> None:
    op.drop_index("ix_run_cases_case", table_name="run_cases")
    op.drop_index("ix_results_project_at", table_name="results")
    op.drop_constraint("results_project_id_fkey", "results", type_="foreignkey")
    op.drop_constraint("results_run_id_fkey", "results", type_="foreignkey")
    op.drop_column("results", "project_id")
    op.drop_column("results", "run_id")
