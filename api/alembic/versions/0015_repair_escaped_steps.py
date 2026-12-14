"""Repair test case text that an old CSV import stored as escaped HTML (4F).

A CSV exported from another tool can hold HTML in its cells. The import escaped it, so
steps showed as "<p>1. Go to Tasks</p>" in the web and the extension. The import now keeps
the formatting; this fixes the versions imported before. Only text that is wholly escaped
HTML wrapped in paragraphs changes, so ordinary text such as "x < y" is left as it is.
"""

import json

import sqlalchemy as sa
from alembic import op

from app.core.richtext import repair_escaped

revision = "0015_repair_escaped_steps"
down_revision = "0014_job_heartbeat"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    rows = conn.execute(sa.text(
        "SELECT id, preconditions, steps FROM test_case_versions "
        "WHERE preconditions LIKE '%&lt;%' OR steps::text LIKE '%&lt;%'"
    )).all()
    for vid, pre, steps in rows:
        new_pre = repair_escaped(pre)
        new_steps = [
            {**s, **{k: repair_escaped(s.get(k)) for k in ("instruction", "expected") if s.get(k)}}
            for s in steps or []
        ]
        if new_pre != pre or new_steps != steps:
            conn.execute(
                sa.text("UPDATE test_case_versions SET preconditions = :p, steps = CAST(:s AS jsonb) WHERE id = :id"),
                {"p": new_pre, "s": json.dumps(new_steps), "id": vid},
            )


def downgrade() -> None:
    pass  # the old text was a bug; nothing to restore
