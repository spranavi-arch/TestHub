"""Job heartbeat (5D): a running job records that it is alive every minute.

With scale to zero, the app (and its worker) can stop at any time it is idle, and restart
minutes later. A "running" job whose heartbeat is more than a few minutes old has no worker any
more and is marked failed, instead of waiting an hour as before.
"""

from alembic import op

revision = "0014_job_heartbeat"
down_revision = "0013_extension"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE jobs ADD COLUMN heartbeat_at timestamptz")


def downgrade() -> None:
    op.execute("ALTER TABLE jobs DROP COLUMN heartbeat_at")
