"""Initial control schema. Definitions are frozen for future upgrades."""

import sqlalchemy as sa
from alembic import context, op

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None
metadata = sa.MetaData()
sa.Table(
    "meldfabric_a2a_tasks",
    metadata,
    sa.Column("id", sa.String(length=128), nullable=False),
    sa.Column("workspace_id", sa.String(length=128), nullable=False, index=True),
    sa.Column("agent_id", sa.String(length=128), nullable=False, index=True),
    sa.Column("access_key_id", sa.String(length=128), nullable=False, index=True),
    sa.Column("user_id", sa.String(length=256), nullable=False, index=True),
    sa.Column("context_id", sa.String(length=256), nullable=False, index=True),
    sa.Column("thread_id", sa.String(length=256), nullable=False, index=True),
    sa.Column("run_id", sa.String(length=256), nullable=False, index=True),
    sa.Column("config_generation", sa.Integer(), nullable=False),
    sa.Column("state", sa.String(length=64), nullable=False, index=True),
    sa.Column("owner_instance_id", sa.String(length=128), nullable=True, index=True),
    sa.Column("task", sa.JSON(), nullable=False),
    sa.Column("created_at", sa.DateTime(), nullable=False),
    sa.Column("updated_at", sa.DateTime(), nullable=False, index=True),
    sa.PrimaryKeyConstraint("id"),
)
sa.Table(
    "meldfabric_agent_runs",
    metadata,
    sa.Column("id", sa.String(length=64), nullable=False),
    sa.Column("workspace_id", sa.String(length=128), nullable=False, index=True),
    sa.Column("agent_id", sa.String(length=128), nullable=False, index=True),
    sa.Column("user_id", sa.String(length=256), nullable=False, index=True),
    sa.Column("external_thread_id", sa.String(length=256), nullable=False, index=True),
    sa.Column("internal_thread_id", sa.String(length=256), nullable=False, index=True),
    sa.Column("run_id", sa.String(length=256), nullable=False, index=True),
    sa.Column("config_generation", sa.Integer(), nullable=False),
    sa.Column("status", sa.String(length=32), nullable=False, index=True),
    sa.Column("owner_instance_id", sa.String(length=128), nullable=True, index=True),
    sa.Column("fencing_token", sa.Integer(), nullable=True),
    sa.Column("terminal_reason", sa.String(length=128), nullable=True),
    sa.Column("cancel_requested", sa.Boolean(), nullable=False),
    sa.Column("interrupt_ids", sa.JSON(), nullable=False),
    sa.Column("parent_run_id", sa.String(length=256), nullable=True),
    sa.Column("created_at", sa.DateTime(), nullable=False),
    sa.Column("updated_at", sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint("id"),
)
sa.Table(
    "meldfabric_agent_sessions",
    metadata,
    sa.Column("id", sa.String(length=128), nullable=False),
    sa.Column("workspace_id", sa.String(length=128), nullable=False, index=True),
    sa.Column("agent_id", sa.String(length=128), nullable=False, index=True),
    sa.Column("user_id", sa.String(length=256), nullable=False, index=True),
    sa.Column("external_thread_id", sa.String(length=256), nullable=False, index=True),
    sa.Column("internal_thread_id", sa.String(length=256), nullable=False, index=True, unique=True),
    sa.Column("session_database_ref", sa.String(length=128), nullable=True),
    sa.Column("memory_database_ref", sa.String(length=128), nullable=True),
    sa.Column("created_at", sa.DateTime(), nullable=False),
    sa.Column("last_run_at", sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint("id"),
)
sa.Table(
    "meldfabric_control_admin_credentials",
    metadata,
    sa.Column("workspace_id", sa.String(length=128), nullable=False),
    sa.Column("key_hash", sa.Text(), nullable=False),
    sa.Column("key_prefix", sa.String(length=64), nullable=False),
    sa.Column("status", sa.String(length=32), nullable=False),
    sa.Column("rotation_counter", sa.Integer(), nullable=False),
    sa.Column("created_at", sa.DateTime(), nullable=False),
    sa.Column("updated_at", sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint("workspace_id"),
)
sa.Table(
    "meldfabric_control_backup_manifest",
    metadata,
    sa.Column("workspace_id", sa.String(length=128), nullable=False),
    sa.Column("backup_id", sa.String(length=64), nullable=False),
    sa.Column("source_fingerprint", sa.String(length=64), nullable=False),
    sa.Column("schema_revision", sa.String(length=64), nullable=False),
    sa.Column("active_generation", sa.BigInteger(), nullable=False),
    sa.Column("last_snapshot_version", sa.Integer(), nullable=False),
    sa.Column("content_hash", sa.String(length=64), nullable=False),
    sa.Column("status", sa.String(length=32), nullable=False),
    sa.Column("created_at", sa.DateTime(), nullable=False),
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
    sa.Column("created_at", sa.DateTime(), nullable=False),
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
    sa.Column("created_at", sa.DateTime(), nullable=False),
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
    sa.Column("created_at", sa.DateTime(), nullable=False),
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
    sa.Column("created_at", sa.DateTime(), nullable=False),
    sa.Column("updated_at", sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint("id"),
)
sa.Table(
    "meldfabric_deleted_agent_residuals",
    metadata,
    sa.Column("id", sa.String(length=128), nullable=False),
    sa.Column("agent_id", sa.String(length=128), nullable=False, index=True),
    sa.Column("database_refs", sa.JSON(), nullable=False),
    sa.Column("namespaces", sa.JSON(), nullable=False),
    sa.Column("available_cleanup_types", sa.JSON(), nullable=False),
    sa.Column("cleaned_types", sa.JSON(), nullable=False),
    sa.Column("deleted_at", sa.DateTime(), nullable=False),
    sa.Column("updated_at", sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint("id"),
)
sa.Table(
    "meldfabric_playground_conversations",
    metadata,
    sa.Column("id", sa.String(length=128), nullable=False),
    sa.Column("workspace_id", sa.String(length=128), nullable=False, index=True),
    sa.Column("endpoint_id", sa.String(length=128), nullable=False, index=True),
    sa.Column("endpoint_name", sa.String(length=256), nullable=False),
    sa.Column("user_id", sa.String(length=256), nullable=False, index=True),
    sa.Column("thread_id", sa.String(length=256), nullable=False, index=True),
    sa.Column("title", sa.String(length=256), nullable=True),
    sa.Column("created_generation", sa.Integer(), nullable=False),
    sa.Column("message_count", sa.Integer(), nullable=False),
    sa.Column("last_message_preview", sa.String(length=512), nullable=True),
    sa.Column("created_at", sa.DateTime(), nullable=False),
    sa.Column("updated_at", sa.DateTime(), nullable=False, index=True),
    sa.PrimaryKeyConstraint("id"),
    sa.UniqueConstraint(
        "workspace_id", "thread_id", name="uq_meldfabric_playground_conversation_thread"
    ),
)
sa.Table(
    "meldfabric_playground_messages",
    metadata,
    sa.Column("sequence", sa.Integer(), autoincrement=True, nullable=False),
    sa.Column("id", sa.String(length=128), nullable=False, index=True),
    sa.Column("workspace_id", sa.String(length=128), nullable=False, index=True),
    sa.Column("conversation_id", sa.String(length=128), nullable=False, index=True),
    sa.Column("run_id", sa.String(length=256), nullable=True, index=True),
    sa.Column("kind", sa.String(length=32), nullable=False, index=True),
    sa.Column("role", sa.String(length=32), nullable=True),
    sa.Column("content", sa.Text(), nullable=False),
    sa.Column("payload", sa.JSON(), nullable=False),
    sa.Column("created_at", sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint("sequence"),
    sa.UniqueConstraint("conversation_id", "id", name="uq_meldfabric_playground_message_identity"),
)
sa.Table(
    "meldfabric_remote_interactions",
    metadata,
    sa.Column("id", sa.String(length=64), nullable=False),
    sa.Column("workspace_id", sa.String(length=128), nullable=False, index=True),
    sa.Column("local_agent_id", sa.String(length=128), nullable=False, index=True),
    sa.Column("binding_id", sa.String(length=128), nullable=False, index=True),
    sa.Column("remote_agent_id", sa.String(length=128), nullable=False, index=True),
    sa.Column("user_id", sa.String(length=256), nullable=False, index=True),
    sa.Column("parent_thread_id", sa.String(length=256), nullable=False, index=True),
    sa.Column("remote_thread_id", sa.String(length=256), nullable=False, index=True),
    sa.Column("remote_run_id", sa.String(length=256), nullable=False, index=True),
    sa.Column("stages", sa.JSON(), nullable=False),
    sa.Column("status", sa.String(length=32), nullable=False, index=True),
    sa.Column("created_at", sa.DateTime(), nullable=False),
    sa.Column("updated_at", sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint("id"),
)
sa.Table(
    "meldfabric_remote_session_mappings",
    metadata,
    sa.Column("id", sa.String(length=128), nullable=False),
    sa.Column("mapping_key", sa.String(length=512), nullable=False, index=True, unique=True),
    sa.Column("local_agent_id", sa.String(length=128), nullable=False, index=True),
    sa.Column("remote_agent_id", sa.String(length=128), nullable=False, index=True),
    sa.Column("user_id", sa.String(length=256), nullable=True, index=True),
    sa.Column("parent_thread_id", sa.String(length=256), nullable=True, index=True),
    sa.Column("remote_thread_id", sa.String(length=256), nullable=False),
    sa.Column("policy", sa.String(length=32), nullable=False),
    sa.Column("created_at", sa.DateTime(), nullable=False),
    sa.Column("updated_at", sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint("id"),
)
sa.Table(
    "meldfabric_runtime_instances",
    metadata,
    sa.Column("id", sa.String(length=128), nullable=False),
    sa.Column("workspace_id", sa.String(length=128), nullable=False, index=True),
    sa.Column("hostname", sa.String(length=256), nullable=False),
    sa.Column("process_id", sa.Integer(), nullable=False),
    sa.Column("status", sa.String(length=32), nullable=False, index=True),
    sa.Column("config_generation", sa.Integer(), nullable=False),
    sa.Column("catalog_digest", sa.String(length=64), nullable=True, index=True),
    sa.Column("started_at", sa.DateTime(), nullable=False),
    sa.Column("last_heartbeat_at", sa.DateTime(), nullable=False, index=True),
    sa.Column("stopped_at", sa.DateTime(), nullable=True),
    sa.PrimaryKeyConstraint("id"),
)
sa.Table(
    "meldfabric_secret_records",
    metadata,
    sa.Column("id", sa.String(length=128), nullable=False),
    sa.Column("kind", sa.String(length=64), nullable=False, index=True),
    sa.Column("encrypted_value", sa.LargeBinary(), nullable=True),
    sa.Column("key_hash", sa.Text(), nullable=True),
    sa.Column("key_prefix", sa.String(length=64), nullable=True, index=True),
    sa.Column("agent_id", sa.String(length=128), nullable=True, index=True),
    sa.Column("scopes", sa.JSON(), nullable=False),
    sa.Column("status", sa.String(length=32), nullable=False, index=True),
    sa.Column("expires_at", sa.DateTime(), nullable=True),
    sa.Column("last_used_at", sa.DateTime(), nullable=True),
    sa.Column("created_at", sa.DateTime(), nullable=False),
    sa.Column("updated_at", sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint("id"),
)
sa.Table(
    "meldfabric_thread_leases",
    metadata,
    sa.Column("id", sa.String(length=64), nullable=False),
    sa.Column("workspace_id", sa.String(length=128), nullable=False, index=True),
    sa.Column("agent_id", sa.String(length=128), nullable=False, index=True),
    sa.Column("user_id", sa.String(length=256), nullable=False, index=True),
    sa.Column("external_thread_id", sa.String(length=256), nullable=False, index=True),
    sa.Column("owner_instance_id", sa.String(length=128), nullable=False, index=True),
    sa.Column("run_id", sa.String(length=256), nullable=False, index=True),
    sa.Column("fencing_token", sa.Integer(), nullable=False),
    sa.Column("expires_at", sa.DateTime(), nullable=False, index=True),
    sa.Column("created_at", sa.DateTime(), nullable=False),
    sa.Column("updated_at", sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint("id"),
)
sa.Table(
    "meldfabric_tool_executions",
    metadata,
    sa.Column("id", sa.String(length=64), nullable=False),
    sa.Column("workspace_id", sa.String(length=128), nullable=False, index=True),
    sa.Column("agent_id", sa.String(length=128), nullable=False, index=True),
    sa.Column("internal_thread_id", sa.String(length=256), nullable=False, index=True),
    sa.Column("tool_call_id", sa.String(length=256), nullable=False, index=True),
    sa.Column("tool_name", sa.String(length=256), nullable=False),
    sa.Column("config_generation", sa.Integer(), nullable=False),
    sa.Column("arguments", sa.JSON(), nullable=False),
    sa.Column("result", sa.JSON(), nullable=False),
    sa.Column("status", sa.String(length=32), nullable=False, index=True),
    sa.Column("created_at", sa.DateTime(), nullable=False),
    sa.Column("updated_at", sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint("id"),
)


def upgrade() -> None:
    connection = op.get_bind()
    offline = context.is_offline_mode()
    for table in metadata.sorted_tables:
        table.create(connection, checkfirst=not offline)
        if not offline:
            for index in table.indexes:
                index.create(connection, checkfirst=True)


def downgrade() -> None:
    metadata.drop_all(op.get_bind(), checkfirst=False)
