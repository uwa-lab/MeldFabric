"""Configuration and workspace tables."""

import sqlalchemy as sa
from alembic import op

revision = "0001_control"
down_revision = None
branch_labels = None
depends_on = None
# Frozen table definitions also describe the schema accepted during legacy adoption.
metadata = sa.MetaData()
sa.Table(
    "meldfabric_control_admin_credentials",
    metadata,
    sa.Column("workspace_id", sa.String(length=128), nullable=False),
    sa.Column("key_hash", sa.Text(), nullable=False),
    sa.Column("key_prefix", sa.String(length=64), nullable=False),
    sa.Column("status", sa.String(length=32), nullable=False),
    sa.Column("rotation_counter", sa.Integer(), nullable=False),
    sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    ),
    sa.Column(
        "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    ),
    sa.PrimaryKeyConstraint("workspace_id"),
)
sa.Table(
    "meldfabric_control_backup_manifest",
    metadata,
    sa.Column("workspace_id", sa.String(length=128), nullable=False),
    sa.Column("backup_id", sa.String(length=64), nullable=False),
    sa.Column("source_fingerprint", sa.String(length=64), nullable=False),
    sa.Column("active_generation", sa.BigInteger(), nullable=False),
    sa.Column("last_snapshot_version", sa.Integer(), nullable=False),
    sa.Column("content_hash", sa.String(length=64), nullable=False),
    sa.Column("status", sa.String(length=32), nullable=False),
    sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    ),
    sa.PrimaryKeyConstraint("workspace_id"),
    sa.UniqueConstraint("backup_id"),
)
sa.Table(
    "meldfabric_control_config_generations",
    metadata,
    sa.Column("workspace_id", sa.String(length=128), nullable=False),
    sa.Column("generation", sa.BigInteger(), nullable=False),
    sa.Column("parent_generation", sa.BigInteger(), nullable=True),
    sa.Column("document", sa.JSON(), nullable=False),
    sa.Column("fingerprint", sa.String(length=64), nullable=False, index=True),
    sa.Column("reason", sa.String(length=64), nullable=False),
    sa.Column("created_by", sa.String(length=128), nullable=True),
    sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    ),
    sa.PrimaryKeyConstraint("workspace_id", "generation"),
)
sa.Table(
    "meldfabric_control_config_snapshots",
    metadata,
    sa.Column("id", sa.String(length=64), nullable=False),
    sa.Column("workspace_id", sa.String(length=128), nullable=False, index=True),
    sa.Column("version", sa.Integer(), nullable=False),
    sa.Column("source_generation", sa.BigInteger(), nullable=False),
    sa.Column("label", sa.String(length=256), nullable=True),
    sa.Column("note", sa.Text(), nullable=True),
    sa.Column("fingerprint", sa.String(length=64), nullable=False),
    sa.Column("created_by", sa.String(length=128), nullable=True),
    sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    ),
    sa.PrimaryKeyConstraint("id"),
    sa.UniqueConstraint("workspace_id", "version", name="uq_control_snapshot_version"),
)
sa.Table(
    "meldfabric_control_generation_secret_refs",
    metadata,
    sa.Column("workspace_id", sa.String(length=128), nullable=False),
    sa.Column("generation", sa.BigInteger(), nullable=False),
    sa.Column("secret_id", sa.String(length=128), nullable=False),
    sa.Column("secret_version", sa.Integer(), nullable=False),
    sa.PrimaryKeyConstraint("workspace_id", "generation", "secret_id"),
)
sa.Table(
    "meldfabric_control_http_startup_settings",
    metadata,
    sa.Column("workspace_id", sa.String(length=128), nullable=False),
    sa.Column("host", sa.String(length=255), nullable=False),
    sa.Column("port", sa.Integer(), nullable=False),
    sa.Column("workers", sa.Integer(), nullable=False),
    sa.Column("management_path", sa.String(length=255), nullable=False),
    sa.Column("revision", sa.BigInteger(), nullable=False),
    sa.PrimaryKeyConstraint("workspace_id"),
)
sa.Table(
    "meldfabric_control_secret_versions",
    metadata,
    sa.Column("secret_id", sa.String(length=128), nullable=False),
    sa.Column("version", sa.Integer(), nullable=False),
    sa.Column("kind", sa.String(length=64), nullable=False, index=True),
    sa.Column("encrypted_value", sa.LargeBinary(), nullable=False),
    sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    ),
    sa.PrimaryKeyConstraint("secret_id", "version"),
)
sa.Table(
    "meldfabric_control_workspaces",
    metadata,
    sa.Column("id", sa.String(length=128), nullable=False),
    sa.Column("active_generation", sa.BigInteger(), nullable=False),
    sa.Column("last_snapshot_version", sa.Integer(), nullable=False),
    sa.Column("config_schema_version", sa.String(length=32), nullable=False),
    sa.Column("maintenance_state", sa.String(length=32), nullable=False),
    sa.Column("encryption_key_fingerprint", sa.String(length=64), nullable=True),
    sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    ),
    sa.Column(
        "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    ),
    sa.PrimaryKeyConstraint("id"),
)


def upgrade() -> None:
    metadata.create_all(op.get_bind(), checkfirst=False)


def downgrade() -> None:
    metadata.drop_all(op.get_bind(), checkfirst=False)
