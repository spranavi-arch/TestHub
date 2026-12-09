"""Browser extension (5C): a connection's kind.

"mcp" connections (Claude, ChatGPT, Claude Code) follow the organisation's Claude and token rules;
"extension" connections (TestHub's own browser extension) follow the "Browser extension" setting.
"""

from alembic import op

revision = "0013_extension"
down_revision = "0012_oauth"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE oauth_grants ADD COLUMN kind text NOT NULL DEFAULT 'mcp' "
        "CHECK (kind IN ('mcp', 'extension'))"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE oauth_grants DROP COLUMN kind")
