"""Issues: estimate and time spent, in minutes (4E).

Revision ID: 0009_issue_time
Revises: 0008_case_automated_story
Create Date: 2026-12-04
"""
import sqlalchemy as sa
from alembic import op

revision = "0009_issue_time"
down_revision = "0008_case_automated_story"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("issues", sa.Column("estimate_minutes", sa.Integer(), nullable=True))
    op.add_column("issues", sa.Column("time_spent_minutes", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("issues", "time_spent_minutes")
    op.drop_column("issues", "estimate_minutes")
