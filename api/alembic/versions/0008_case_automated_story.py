"""Test cases: Automated (yes/no) and User story (a ticket id or link).

Revision ID: 0008_case_automated_story
Revises: 0007_api_tokens
Create Date: 2026-12-04
"""
import sqlalchemy as sa
from alembic import op

revision = "0008_case_automated_story"
down_revision = "0007_api_tokens"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("test_cases", sa.Column("is_automated", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("test_cases", sa.Column("user_story", sa.String(), nullable=True))
    # The case list filters on it.
    op.create_index("ix_test_cases_project_automated", "test_cases", ["project_id", "is_automated"])


def downgrade() -> None:
    op.drop_index("ix_test_cases_project_automated", table_name="test_cases")
    op.drop_column("test_cases", "user_story")
    op.drop_column("test_cases", "is_automated")
