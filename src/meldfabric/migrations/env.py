"""Alembic environment shared by startup and development commands."""

import os
from pathlib import Path

from alembic import context
from alembic.util.exc import CommandError
from sqlalchemy.engine import Connection

from meldfabric.config.repository import ConfigRepository
from meldfabric.migrations.control import VERSION_TABLE, control_metadata, migration_transaction


def run_migrations(connection: Connection | None = None, *, url: str | None = None) -> None:
    metadata = control_metadata()
    tables = {name for schema in metadata for name in schema.tables}
    context.configure(
        connection=connection,
        url=url,
        literal_binds=connection is None,
        target_metadata=metadata,
        version_table=VERSION_TABLE,
        include_name=lambda name, kind, _parents: kind != "table" or name in tables,
        compare_server_default=True,
        render_as_batch=connection is not None and connection.dialect.name == "sqlite",
    )
    with context.begin_transaction():
        context.run_migrations()


def run_cli_migrations() -> None:
    database = os.getenv("MELDFABRIC_MIGRATION_DATABASE")
    if not database:
        raise CommandError("set MELDFABRIC_MIGRATION_DATABASE to the control database URL")
    repository = ConfigRepository(database, state_dir=Path.cwd())
    try:
        if context.is_offline_mode():
            run_migrations(url=repository.database.sync_url)
        else:
            with repository.engine.connect() as connection, migration_transaction(connection):
                run_migrations(connection)
    finally:
        repository.dispose()


connection = context.config.attributes.get("connection")
if connection is not None:
    run_migrations(connection)
else:
    run_cli_migrations()
