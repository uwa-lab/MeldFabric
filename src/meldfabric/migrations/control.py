"""Control schema lifecycle shared by service startup, Alembic and backup."""

from __future__ import annotations

import hashlib
import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from functools import cache
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from alembic.util.exc import CommandError
from sqlalchemy import MetaData, inspect, text
from sqlalchemy.engine import Connection

from meldfabric.errors import ControlDatabaseCorruptError, ControlDatabaseUnavailableError

logger = logging.getLogger(__name__)

VERSION_TABLE = "meldfabric_control_alembic_version"
BACKUP_TABLE = "meldfabric_control_backup_manifest"
_BUSINESS_TABLES = {"meldfabric_strands_storage", "meldfabric_strands_memory"}
# Alembic installs module-level context and operation proxies while a command runs.
alembic_lock = threading.RLock()


def owns_control_table(name: str) -> bool:
    return name.startswith("meldfabric_") and name not in _BUSINESS_TABLES


def control_metadata() -> MetaData:
    from meldfabric.config.schema import ControlBase
    from meldfabric.storage.schema import Base

    metadata = MetaData()
    for schema in (ControlBase.metadata, Base.metadata):
        for table in schema.sorted_tables:
            table.to_metadata(metadata)
    return metadata


def migration_config(connection: Connection | None = None) -> Config:
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parent).replace("%", "%%"))
    if connection is not None:
        config.attributes["connection"] = connection
    return config


@cache
def head_revision() -> str:
    revision = ScriptDirectory.from_config(migration_config()).get_current_head()
    if revision is None:
        raise RuntimeError("the package contains no control database migration baseline")
    return revision


def current_revisions(connection: Connection) -> tuple[str, ...]:
    return MigrationContext.configure(
        connection, opts={"version_table": VERSION_TABLE}
    ).get_current_heads()


def control_revision(connection: Connection) -> str:
    expected = head_revision()
    current = current_revisions(connection)
    if current != (expected,):
        raise ControlDatabaseCorruptError(
            "control database revision does not match this MeldFabric version",
            details={"current_revisions": list(current), "expected_revision": expected},
        )
    return expected


def require_complete_backup(connection: Connection) -> None:
    if not inspect(connection).has_table(BACKUP_TABLE):
        return
    states = connection.scalars(text(f"SELECT status FROM {BACKUP_TABLE}"))
    if any(state != "complete" for state in states):
        raise ControlDatabaseCorruptError(
            "this control database contains an incomplete backup; repeat the backup before use"
        )


def prepare_schema_upgrade(connection: Connection) -> None:
    require_complete_backup(connection)
    if current_revisions(connection):
        return
    names = set(inspect(connection).get_table_names())
    owned = {name for name in names if owns_control_table(name)} - {VERSION_TABLE}
    if owned and VERSION_TABLE not in names:
        raise ControlDatabaseCorruptError(
            "unversioned development control databases must be recreated for the new baseline"
        )


@contextmanager
def migration_transaction(connection: Connection) -> Iterator[None]:
    """Hold a database-native lock through schema preparation or backup."""
    dialect = connection.dialect.name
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
        elif dialect == "mysql":
            database = connection.scalar(text("SELECT DATABASE()"))
            digest = hashlib.sha256(str(database).encode()).hexdigest()[:40]
            name = f"meldfabric-schema:{digest}"
            if connection.scalar(text("SELECT GET_LOCK(:name, 30)"), {"name": name}) != 1:
                raise ControlDatabaseUnavailableError(
                    "timed out acquiring the control database migration lock"
                )
            mysql_lock = name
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
                connection.invalidate()
                raise


def upgrade_locked_schema(connection: Connection) -> str:
    """Apply packaged revisions while the caller holds the database lock."""
    prepare_schema_upgrade(connection)
    current = current_revisions(connection)
    if current == (head_revision(),):
        return head_revision()
    logger.info("Control schema upgrade started current=%s target=%s", current, head_revision())
    try:
        with alembic_lock:
            command.upgrade(migration_config(connection), "head")
    except CommandError as exc:
        raise ControlDatabaseCorruptError(
            "the database revision is outside this package's supported migration history",
            details={"current_revisions": list(current_revisions(connection))},
        ) from exc
    revision = control_revision(connection)
    logger.info("Control schema upgraded revision=%s", revision)
    return revision


def upgrade_control_schema(connection: Connection) -> str:
    with migration_transaction(connection):
        return upgrade_locked_schema(connection)


def stamp_control_schema(connection: Connection) -> None:
    """Register a schema created from the current metadata, without running upgrades."""
    with alembic_lock:
        command.stamp(migration_config(connection), head_revision())
