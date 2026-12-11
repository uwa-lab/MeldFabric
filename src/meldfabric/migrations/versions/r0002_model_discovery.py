"""Store the last successful model discovery for each provider."""

import sqlalchemy as sa
from alembic import op

revision = "0002_model_discovery"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "meldfabric_control_model_discoveries",
        sa.Column("workspace_id", sa.String(128), primary_key=True),
        sa.Column("provider_id", sa.String(128), primary_key=True),
        sa.Column("connection_fingerprint", sa.String(64), nullable=False),
        sa.Column("model_ids", sa.JSON(), nullable=False),
        sa.Column("discovered_at", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("meldfabric_control_model_discoveries")
