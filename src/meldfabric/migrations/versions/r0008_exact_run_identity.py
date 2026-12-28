"""Use one index for exact thread lookup and pending-run admission."""

from alembic import op

revision = "0008_exact_run_identity"
down_revision = "0007_run_coordination"
branch_labels = None
depends_on = None

_TABLE = "meldfabric_agent_runs"


def upgrade() -> None:
    op.create_index("ix_run_internal_status", _TABLE, ["internal_thread_id", "status"])
    op.drop_index("ix_run_thread_status", table_name=_TABLE)
    op.drop_index("ix_meldfabric_agent_runs_internal_thread_id", table_name=_TABLE)


def downgrade() -> None:
    op.create_index("ix_meldfabric_agent_runs_internal_thread_id", _TABLE, ["internal_thread_id"])
    op.create_index("ix_run_thread_status", _TABLE, ["external_thread_id", "user_id", "status"])
    op.drop_index("ix_run_internal_status", table_name=_TABLE)
