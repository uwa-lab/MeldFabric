"""Preserve fractional seconds in MySQL control database timestamps."""

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects.mysql import DATETIME

from meldfabric.migrations.versions import r0001_control, r0002_runtime

revision = "0003_mysql_precision"
down_revision = r0002_runtime.revision
branch_labels = None
depends_on = None


def _change_precision(precision: int) -> None:
    connection = op.get_bind()
    if connection.dialect.name not in {"mysql", "mariadb"}:
        return
    inspector = None if context.is_offline_mode() else sa.inspect(connection)
    for metadata in (r0001_control.metadata, r0002_runtime.metadata):
        for table in metadata.sorted_tables:
            timestamps = [column for column in table.c if isinstance(column.type, sa.DateTime)]
            if not timestamps:
                continue
            reflected = (
                {column["name"]: column["type"] for column in inspector.get_columns(table.name)}
                if inspector is not None
                else {}
            )
            for column in timestamps:
                current = reflected.get(column.name)
                if current is not None and (getattr(current, "fsp", None) or 0) == precision:
                    continue
                default = "CURRENT_TIMESTAMP(6)" if precision else "CURRENT_TIMESTAMP"
                op.alter_column(
                    table.name,
                    column.name,
                    existing_type=DATETIME(fsp=0 if precision else 6),
                    type_=DATETIME(fsp=precision),
                    existing_nullable=column.nullable,
                    server_default=sa.text(default) if column.server_default is not None else None,
                )


def upgrade() -> None:
    _change_precision(6)


def downgrade() -> None:
    _change_precision(0)
