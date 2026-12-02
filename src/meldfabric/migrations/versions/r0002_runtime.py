"""Runtime, credential and Playground tables."""

import sqlalchemy as sa
from alembic import op

revision = "0002_runtime"
down_revision = "0001_control"
branch_labels = None
depends_on = None
# Frozen table definitions also describe the schema accepted during legacy adoption.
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
    sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    ),
    sa.Column(
        "updated_at",
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
        nullable=False,
        index=True,
    ),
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
    sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    ),
    sa.Column(
        "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    ),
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
    sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    ),
    sa.Column(
        "last_run_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    ),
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
    sa.Column(
        "deleted_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    ),
    sa.Column(
        "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    ),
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
    sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    ),
    sa.Column(
        "updated_at",
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
        nullable=False,
        index=True,
    ),
    sa.PrimaryKeyConstraint("id"),
    sa.UniqueConstraint(
        "workspace_id", "thread_id", name="uq_meldfabric_playground_conversation_thread"
    ),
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
    sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    ),
    sa.Column(
        "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    ),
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
    sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    ),
    sa.Column(
        "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    ),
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
    sa.Column(
        "started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    ),
    sa.Column(
        "last_heartbeat_at",
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
        nullable=False,
        index=True,
    ),
    sa.Column("stopped_at", sa.DateTime(timezone=True), nullable=True),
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
    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    ),
    sa.Column(
        "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    ),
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
    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False, index=True),
    sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    ),
    sa.Column(
        "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    ),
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
    sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    ),
    sa.Column(
        "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    ),
    sa.PrimaryKeyConstraint("id"),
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
    sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    ),
    sa.ForeignKeyConstraint(
        ["conversation_id"], ["meldfabric_playground_conversations.id"], ondelete="CASCADE"
    ),
    sa.PrimaryKeyConstraint("sequence"),
    sa.UniqueConstraint("conversation_id", "id", name="uq_meldfabric_playground_message_identity"),
)


def upgrade() -> None:
    metadata.create_all(op.get_bind(), checkfirst=False)


def downgrade() -> None:
    metadata.drop_all(op.get_bind(), checkfirst=False)
