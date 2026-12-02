from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor

import pytest
from alembic import command
from sqlalchemy import create_engine, inspect, text

from meldfabric.errors import ControlDatabaseCorruptError
from meldfabric.migrations.control import VERSION_TABLE, migration_config, upgrade_control_schema
from meldfabric.migrations.versions import r0001_control, r0002_runtime

_CONTROL_MARKER = """CREATE TABLE meldfabric_control_schema_migrations (
    module VARCHAR(128) NOT NULL, version INTEGER NOT NULL,
    name VARCHAR(128) NOT NULL, checksum VARCHAR(64) NOT NULL,
    PRIMARY KEY (module, version)
)"""
_RUNTIME_MARKER = """CREATE TABLE meldfabric_schema_migrations (
    version INTEGER PRIMARY KEY, name VARCHAR(128) NOT NULL, checksum VARCHAR(64) NOT NULL
)"""
_RUNTIME_NAMES = (
    "bootstrap",
    "runtime-coordination",
    "runtime-catalog-digest",
    "playground-history",
    "a2a-interactions",
)


def test_upgrade_preserves_rows_from_previous_revision(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'control.db'}")
    workspace = r0001_control.metadata.tables["meldfabric_control_workspaces"]
    with engine.begin() as connection:
        command.upgrade(migration_config(connection), r0001_control.revision)
        connection.execute(
            workspace.insert().values(
                id="workspace-before-upgrade",
                active_generation=1,
                last_snapshot_version=0,
                config_schema_version="5",
                maintenance_state="active",
            )
        )
        assert "meldfabric_agent_runs" not in inspect(connection).get_table_names()
    with engine.connect() as connection:
        assert upgrade_control_schema(connection) == r0002_runtime.revision
        assert upgrade_control_schema(connection) == r0002_runtime.revision
        assert connection.scalar(workspace.select().with_only_columns(workspace.c.id)) == (
            "workspace-before-upgrade"
        )
        assert "meldfabric_agent_runs" in inspect(connection).get_table_names()
    engine.dispose()


@pytest.mark.parametrize("with_runtime", [False, True])
def test_legacy_schema_is_adopted_without_rebuilding_tables(tmp_path, with_runtime) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    with engine.begin() as connection:
        r0001_control.metadata.create_all(connection)
        connection.exec_driver_sql(_CONTROL_MARKER)
        connection.execute(
            text(
                "INSERT INTO meldfabric_control_schema_migrations "
                "VALUES ('core', 1, 'initial-control-schema', :checksum)"
            ),
            {"checksum": hashlib.sha256(b"meldfabric-control-core-v1").hexdigest()},
        )
        if with_runtime:
            r0002_runtime.metadata.create_all(connection)
            connection.exec_driver_sql(_RUNTIME_MARKER)
            connection.execute(
                text(
                    "INSERT INTO meldfabric_schema_migrations VALUES (:version, :name, :checksum)"
                ),
                [
                    {
                        "version": version,
                        "name": name,
                        "checksum": hashlib.sha256(f"{version}:{name}".encode()).hexdigest(),
                    }
                    for version, name in enumerate(_RUNTIME_NAMES, start=1)
                ],
            )
        connection.exec_driver_sql("CREATE TABLE application_table (value TEXT)")
        connection.exec_driver_sql("INSERT INTO application_table VALUES ('preserved')")
    with engine.connect() as connection:
        assert upgrade_control_schema(connection) == r0002_runtime.revision
        assert connection.scalar(text("SELECT value FROM application_table")) == "preserved"
        assert "meldfabric_agent_runs" in inspect(connection).get_table_names()
    engine.dispose()


def test_upgrade_rejects_unknown_legacy_structure(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'partial.db'}")
    with engine.begin() as connection:
        connection.exec_driver_sql(_CONTROL_MARKER)
        connection.execute(
            text(
                "INSERT INTO meldfabric_control_schema_migrations "
                "VALUES ('core', 1, 'initial-control-schema', :checksum)"
            ),
            {"checksum": hashlib.sha256(b"meldfabric-control-core-v1").hexdigest()},
        )
    with engine.connect() as connection:
        with pytest.raises(ControlDatabaseCorruptError, match="do not match"):
            upgrade_control_schema(connection)
        assert VERSION_TABLE not in inspect(connection).get_table_names()
    engine.dispose()


def test_upgrade_rejects_revision_from_an_unknown_package(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'future.db'}")
    with engine.begin() as connection:
        command.upgrade(migration_config(connection), r0002_runtime.revision)
        connection.execute(text(f"UPDATE {VERSION_TABLE} SET version_num = 'future_revision'"))
    with engine.connect() as connection:
        with pytest.raises(ControlDatabaseCorruptError, match="packaged Alembic history"):
            upgrade_control_schema(connection)
        assert connection.scalar(text(f"SELECT version_num FROM {VERSION_TABLE}")) == (
            "future_revision"
        )
    engine.dispose()


def test_upgrade_serializes_competing_connections(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'shared.db'}")

    def upgrade(_index: int) -> str:
        with engine.connect() as connection:
            return upgrade_control_schema(connection)

    with ThreadPoolExecutor(max_workers=4) as workers:
        assert list(workers.map(upgrade, range(4))) == [r0002_runtime.revision] * 4
    with engine.connect() as connection:
        assert connection.scalars(text(f"SELECT version_num FROM {VERSION_TABLE}")).all() == [
            r0002_runtime.revision
        ]
    engine.dispose()
