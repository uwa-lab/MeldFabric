"""Capture workspace settings and distinguish endpoint removal from manual revocation."""

import sqlalchemy as sa
from alembic import op

revision = "0006_workspace_snapshots"
down_revision = "0005_remove_backup_manifest"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "meldfabric_control_config_snapshots", sa.Column("system_state", sa.JSON(), nullable=True)
    )
    op.add_column(
        "meldfabric_secret_records",
        sa.Column(
            "revoked_by_publication", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )


def downgrade() -> None:
    op.drop_column("meldfabric_secret_records", "revoked_by_publication")
    op.drop_column("meldfabric_control_config_snapshots", "system_state")
