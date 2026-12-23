from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from alembic import command
from sqlalchemy import create_engine, event, inspect, text

from meldfabric.config.repository import ConfigRepository
from meldfabric.errors import ControlDatabaseCorruptError
from meldfabric.migrations import control
from meldfabric.migrations.versions import r0001_baseline
from meldfabric.security import hash_inbound_key


def test_admin_prefix_migration_preserves_login(tmp_path) -> None:
    repository = ConfigRepository(state_dir=tmp_path)
    table = "meldfabric_control_admin_credentials"
    try:
        with repository.engine.begin() as connection:
            command.upgrade(control.migration_config(connection), "0003_skill_packages")
            connection.execute(
                text(
                    f"INSERT INTO {table} (workspace_id, key_hash, key_prefix, status, "
                    "rotation_counter, created_at, updated_at) "
                    "VALUES ('workspace', :digest, 'old-admin', 'active', 1, "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                ),
                {"digest": hash_inbound_key("old-admin")},
            )
        with repository.engine.connect() as connection:
            control.upgrade_control_schema(connection)
            assert "key_prefix" not in {c["name"] for c in inspect(connection).get_columns(table)}
        assert repository.verify_admin_key("old-admin")
        repository.set_admin_key(current_key="old-admin", new_key="updated-admin-key")
        assert repository.verify_admin_key("updated-admin-key")
        assert not repository.verify_admin_key("old-admin")
    finally:
        repository.dispose()


def test_packaged_schema_matches_live_models(tmp_path) -> None:
    repository = ConfigRepository(state_dir=tmp_path)
    repository.initialize()
    with repository.engine.connect() as connection:
        assert control.current_revisions(connection) == (control.head_revision(),)
        command.check(control.migration_config(connection))
        assert not inspect(connection).get_foreign_keys("meldfabric_playground_messages")
    repository.dispose()


def test_upgrade_preserves_existing_generations(tmp_path) -> None:
    repository = ConfigRepository(state_dir=tmp_path / "state")
    loaded = repository.initialize()
    try:
        with repository.engine.begin() as connection:
            command.downgrade(control.migration_config(connection), r0001_baseline.revision)
        with repository.engine.connect() as connection:
            assert control.upgrade_control_schema(connection) == control.head_revision()
            assert inspect(connection).has_table("meldfabric_control_model_discoveries")
        assert repository.load().config == loaded.config
    finally:
        repository.dispose()


def test_unversioned_development_schema_requires_reinitialization(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'development.db'}")
    with engine.begin() as connection:
        r0001_baseline.metadata.create_all(connection)
    with engine.connect() as connection:
        with pytest.raises(ControlDatabaseCorruptError, match="recreated"):
            control.upgrade_control_schema(connection)
        assert control.VERSION_TABLE not in inspect(connection).get_table_names()
    engine.dispose()


def test_upgrade_rejects_revision_from_an_unknown_package(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'future.db'}")
    with engine.connect() as connection:
        control.upgrade_control_schema(connection)
        connection.execute(
            text(f"UPDATE {control.VERSION_TABLE} SET version_num = 'future_revision'")
        )
        connection.commit()
        with pytest.raises(ControlDatabaseCorruptError, match="supported migration history"):
            control.upgrade_control_schema(connection)
    engine.dispose()


@pytest.mark.parametrize("shared_database", [True, False])
def test_concurrent_schema_initialization(tmp_path, shared_database) -> None:
    engines = [
        create_engine(
            f"sqlite:///{tmp_path / ('shared.db' if shared_database else f'worker-{index}.db')}"
        )
        for index in range(4)
    ]

    def upgrade(engine) -> str:
        with engine.connect() as connection:
            return control.upgrade_control_schema(connection)

    try:
        with ThreadPoolExecutor(max_workers=4) as workers:
            assert list(workers.map(upgrade, engines)) == [control.head_revision()] * 4
    finally:
        for engine in engines:
            engine.dispose()


def test_interrupted_baseline_can_be_retried(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'interrupted.db'}")
    created = 0

    def interrupt(connection, cursor, statement, *_args):
        nonlocal created
        if statement.lstrip().startswith("CREATE TABLE meldfabric_"):
            created += 1
            if created == 4:
                raise RuntimeError("injected baseline interruption")

    event.listen(engine, "before_cursor_execute", interrupt)
    with engine.connect() as connection, pytest.raises(RuntimeError, match="injected"):
        control.upgrade_control_schema(connection)
    event.remove(engine, "before_cursor_execute", interrupt)
    with engine.connect() as connection:
        assert control.upgrade_control_schema(connection) == control.head_revision()
    engine.dispose()
