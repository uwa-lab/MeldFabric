"""Index per-worker cancellation scans and per-thread admission checks."""

from alembic import op

revision = "0007_run_coordination"
down_revision = "0006_workspace_snapshots"
branch_labels = None
depends_on = None

_TABLE = "meldfabric_agent_runs"


def upgrade() -> None:
    op.create_index(
        "ix_run_owner_cancel", _TABLE, ["owner_instance_id", "cancel_requested", "status"]
    )
    op.create_index("ix_run_thread_status", _TABLE, ["external_thread_id", "user_id", "status"])


def downgrade() -> None:
    op.drop_index("ix_run_thread_status", table_name=_TABLE)
    op.drop_index("ix_run_owner_cancel", table_name=_TABLE)
