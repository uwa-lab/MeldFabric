"""Alembic environment shared by startup and development commands."""

from alembic import context
from sqlalchemy.engine import Connection

from meldfabric.migrations.control import VERSION_TABLE, control_metadata


def run_migrations(connection: Connection) -> None:
    metadata = control_metadata()
    tables = {name for schema in metadata for name in schema.tables}
    context.configure(
        connection=connection,
        target_metadata=metadata,
        version_table=VERSION_TABLE,
        include_name=lambda name, kind, _parents: kind != "table" or name in tables,
        compare_server_default=True,
        render_as_batch=connection.dialect.name == "sqlite",
    )
    with context.begin_transaction():
        context.run_migrations()


run_migrations(context.config.attributes["connection"])
