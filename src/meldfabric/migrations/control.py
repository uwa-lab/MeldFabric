"""Run the packaged Alembic history before a control database is used."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from alembic import command
from alembic.autogenerate import produce_migrations
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from alembic.util.exc import CommandError
from sqlalchemy import MetaData, Table, inspect, select, text
from sqlalchemy.engine import Connection

from meldfabric.errors import ControlDatabaseCorruptError, ControlDatabaseUnavailableError
from meldfabric.migrations.versions import r0001_control, r0002_runtime

VERSION_TABLE = "meldfabric_control_alembic_version"
_LEGACY_CONTROL_TABLE = "meldfabric_control_schema_migrations"
_LEGACY_RUNTIME_TABLE = "meldfabric_schema_migrations"
_LEGACY_RUNTIME_NAMES = (
    "bootstrap",
    "runtime-coordination",
    "runtime-catalog-digest",
    "playground-history",
    "a2a-interactions",
)


def control_metadata() -> tuple[MetaData, MetaData]:
    """Expose the live ORM schema for Alembic comparisons and backup."""
    from meldfabric.config.schema import ControlBase
    from meldfabric.storage.schema import Base

    return ControlBase.metadata, Base.metadata


def migration_config(connection: Connection | None = None) -> Config:
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parent).replace("%", "%%"))
    if connection is not None:
        config.attributes["connection"] = connection
    return config


def control_revision(connection: Connection) -> str:
    """Verify that the database is ready for this package version."""
    expected = ScriptDirectory.from_config(migration_config()).get_current_head()
    revisions = _current_revisions(connection)
    if expected is None or revisions != (expected,):
        raise ControlDatabaseCorruptError(
            "control database revision does not match this MeldFabric version",
            details={"current_revisions": list(revisions), "expected_revision": expected},
        )
    return expected


def _current_revisions(connection: Connection) -> tuple[str, ...]:
    context = MigrationContext.configure(connection, opts={"version_table": VERSION_TABLE})
    return context.get_current_heads()


@contextmanager
def migration_transaction(connection: Connection) -> Iterator[None]:
    """Serialize revision inspection, DDL and version writes on the same connection."""
    dialect = connection.dialect.name
    mysql = dialect in {"mysql", "mariadb"}
    mysql_lock: str | None = None
    try:
        if dialect == "sqlite":
            connection.exec_driver_sql("BEGIN IMMEDIATE")
        elif dialect == "postgresql":
            connection.execute(text("SET LOCAL lock_timeout = '30s'"))
            connection.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:scope), hashtext(current_schema()))"),
                {"scope": "meldfabric-control-schema"},
            )
        elif mysql:
            database = connection.scalar(text("SELECT DATABASE()"))
            digest = hashlib.sha256(str(database).encode()).hexdigest()[:40]
            lock_name = f"meldfabric-schema:{digest}"
            acquired = connection.scalar(text("SELECT GET_LOCK(:name, 30)"), {"name": lock_name})
            if acquired != 1:
                raise ControlDatabaseUnavailableError(
                    "timed out acquiring the control database migration lock"
                )
            mysql_lock = lock_name
        yield
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        if mysql_lock is not None:
            try:
                connection.execute(text("SELECT RELEASE_LOCK(:name)"), {"name": mysql_lock})
                connection.commit()
            except Exception:
                # Never return a connection holding a named lock to the pool.
                connection.invalidate()
                raise


def upgrade_control_schema(connection: Connection) -> str:
    with migration_transaction(connection):
        return upgrade_locked_schema(connection)


def upgrade_locked_schema(connection: Connection) -> str:
    """Upgrade while the caller holds the database migration lock."""
    config = migration_config(connection)
    if not _current_revisions(connection):
        baseline = _legacy_baseline(connection)
        if baseline is not None:
            command.stamp(config, baseline)
    try:
        command.upgrade(config, "head")
        return control_revision(connection)
    except CommandError as exc:
        raise ControlDatabaseCorruptError(
            "cannot upgrade the control database with the packaged Alembic history",
            details={"current_revisions": list(_current_revisions(connection))},
        ) from exc


def _legacy_baseline(connection: Connection) -> str | None:
    """Adopt the last legacy schema after verifying both version and structure."""
    names = set(inspect(connection).get_table_names())
    control_tables = set(r0001_control.metadata.tables)
    runtime_tables = set(r0002_runtime.metadata.tables)
    legacy_tables = names & (
        control_tables | runtime_tables | {_LEGACY_CONTROL_TABLE, _LEGACY_RUNTIME_TABLE}
    )
    if not legacy_tables:
        return None
    if _LEGACY_CONTROL_TABLE not in names:
        raise ControlDatabaseCorruptError(
            "control tables exist without a recognized database revision"
        )
    _verify_control_marker(connection)
    schemas = [r0001_control.metadata]
    baseline = r0001_control.revision
    expected_tables = control_tables
    if names & (runtime_tables | {_LEGACY_RUNTIME_TABLE}):
        if _LEGACY_RUNTIME_TABLE not in names:
            raise ControlDatabaseCorruptError("legacy runtime tables have no migration record")
        _verify_runtime_marker(connection)
        schemas.append(r0002_runtime.metadata)
        baseline = r0002_runtime.revision
        expected_tables = control_tables | runtime_tables
    _verify_legacy_structure(connection, schemas, expected_tables)
    return baseline


def _verify_control_marker(connection: Connection) -> None:
    marker = Table(_LEGACY_CONTROL_TABLE, MetaData(), autoload_with=connection)
    rows = connection.execute(
        select(marker.c.module, marker.c.version, marker.c.name, marker.c.checksum)
    ).all()
    expected = hashlib.sha256(b"meldfabric-control-core-v1").hexdigest()
    if rows != [("core", 1, "initial-control-schema", expected)]:
        raise ControlDatabaseCorruptError("unrecognized legacy control schema version")


def _verify_runtime_marker(connection: Connection) -> None:
    marker = Table(_LEGACY_RUNTIME_TABLE, MetaData(), autoload_with=connection)
    rows = connection.execute(
        select(marker.c.version, marker.c.name, marker.c.checksum).order_by(marker.c.version)
    ).all()
    expected = [
        (version, name, hashlib.sha256(f"{version}:{name}".encode()).hexdigest())
        for version, name in enumerate(_LEGACY_RUNTIME_NAMES, start=1)
    ]
    if rows != expected:
        raise ControlDatabaseCorruptError("unrecognized legacy runtime schema version")


def _verify_legacy_structure(
    connection: Connection, schemas: list[MetaData], table_names: set[str]
) -> None:
    expected = MetaData()
    for schema in schemas:
        for table in schema.sorted_tables:
            table.to_metadata(expected)
    context = MigrationContext.configure(
        connection,
        opts={
            "include_name": lambda name, kind, _parents: kind != "table" or name in table_names,
            "compare_server_default": True,
        },
    )
    changes = produce_migrations(context, expected).upgrade_ops
    if changes is not None and not changes.is_empty():
        raise ControlDatabaseCorruptError(
            "legacy control tables do not match the packaged baseline"
        )
    inspector = inspect(connection)
    for table in expected.tables.values():
        actual = inspector.get_pk_constraint(table.name)["constrained_columns"]
        if actual != list(table.primary_key.columns.keys()):
            raise ControlDatabaseCorruptError(
                "legacy control table has an unexpected primary key",
                details={"table": table.name},
            )
