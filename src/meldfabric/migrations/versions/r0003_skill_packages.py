"""Persist versioned Skill packages in the system database."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import LONGBLOB

revision = "0003_skill_packages"
down_revision = "0002_model_discovery"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "meldfabric_control_skill_packages",
        sa.Column("workspace_id", sa.String(128), primary_key=True),
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("archive", sa.LargeBinary().with_variant(LONGBLOB(), "mysql"), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("meldfabric_control_skill_packages")
