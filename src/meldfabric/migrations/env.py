"""Alembic environment shared by startup and development commands."""

import os
from pathlib import Path

from alembic import context
from alembic.util.exc import CommandError
from sqlalchemy.engine import URL, Connection

from meldfabric.config.repository import ConfigRepository
from meldfabric.config.sql_types import UTCDateTime
from meldfabric.migrations.control import (
    VERSION_TABLE,
    alembic_lock,
    control_metadata,
    migration_transaction,
    owns_control_table,
    prepare_schema_upgrade,
)


def render_item(kind, item, _context):
    if kind == "type" and isinstance(item, UTCDateTime):
        return "sa.DateTime()"
    return False


def run_migrations(connection: Connection | None = None, *, url: str | URL | None = None) -> None:
    metadata = control_metadata()
    context.configure(
        connection=connection,
        url=url,
        literal_binds=connection is None,
        target_metadata=metadata,
        version_table=VERSION_TABLE,
        include_name=lambda name, kind, _parents: kind != "table" or owns_control_table(name or ""),
        compare_server_default=True,
        render_item=render_item,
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
            run_migrations(url=repository.database.url)
        else:
            with (
                repository.engine.connect() as connection,
                migration_transaction(connection),
                alembic_lock,
            ):
                prepare_schema_upgrade(connection)
                run_migrations(connection)
    finally:
        repository.dispose()


connection = context.config.attributes.get("connection")
if connection is not None:
    run_migrations(connection)
else:
    run_cli_migrations()
