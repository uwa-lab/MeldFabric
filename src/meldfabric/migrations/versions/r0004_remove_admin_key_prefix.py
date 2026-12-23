"""Remove plaintext administrator key prefixes, retaining the verification hash."""

import sqlalchemy as sa
from alembic import op

revision = "0004_remove_admin_key_prefix"
down_revision = "0003_skill_packages"
branch_labels = None
depends_on = None

_TABLE = "meldfabric_control_admin_credentials"


def upgrade() -> None:
    with op.batch_alter_table(_TABLE) as batch:
        batch.drop_column("key_prefix")


def downgrade() -> None:
    # The former prefix is intentionally unrecoverable.
    op.add_column(_TABLE, sa.Column("key_prefix", sa.String(64), nullable=False, server_default=""))
