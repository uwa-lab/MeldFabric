"""Retire the legacy SQL copy manifest after verifying the old copy completed."""

import sqlalchemy as sa
from alembic import context, op

from meldfabric.errors import ControlDatabaseCorruptError

revision = "0005_remove_backup_manifest"
down_revision = "0004_remove_admin_key_prefix"
branch_labels = None
depends_on = None

_TABLE = "meldfabric_control_backup_manifest"


def upgrade() -> None:
    if context.is_offline_mode():
        op.drop_table(_TABLE)
        return
    connection = op.get_bind()
    if sa.inspect(connection).has_table(_TABLE):
        if any(
            status != "complete"
            for status in connection.scalars(sa.text(f"SELECT status FROM {_TABLE}"))
        ):
            raise ControlDatabaseCorruptError("Cannot upgrade an incomplete control database copy")
        op.drop_table(_TABLE)


def downgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("workspace_id", sa.String(128), primary_key=True),
        sa.Column("backup_id", sa.String(64), nullable=False, unique=True),
        sa.Column("source_fingerprint", sa.String(64), nullable=False),
        sa.Column("schema_revision", sa.String(64), nullable=False),
        sa.Column("active_generation", sa.BigInteger(), nullable=False),
        sa.Column("last_snapshot_version", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
