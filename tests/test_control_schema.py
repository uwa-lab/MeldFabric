from __future__ import annotations

import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import create_engine, event, inspect, text

from meldfabric.config.repository import ConfigRepository
from meldfabric.errors import ControlDatabaseCorruptError
from meldfabric.migrations import control
from meldfabric.migrations.versions import r0001_baseline


def test_packaged_baseline_matches_live_models(tmp_path) -> None:
    repository = ConfigRepository(state_dir=tmp_path)
    repository.initialize()
    with repository.engine.connect() as connection:
        assert control.control_revision(connection) == r0001_baseline.revision
        command.check(control.migration_config(connection))
        assert not inspect(connection).get_foreign_keys("meldfabric_playground_messages")
    repository.dispose()


def test_upgrade_preserves_existing_generations(tmp_path, monkeypatch) -> None:
    repository = ConfigRepository(state_dir=tmp_path / "state")
    loaded = repository.initialize()
    scripts = tmp_path / "migrations"
    shutil.copytree(Path(control.__file__).parent, scripts)
    (scripts / "versions" / "r0002_example.py").write_text(
        '"""Example of a future published upgrade."""\n'
        "import sqlalchemy as sa\nfrom alembic import op\n"
        'revision = "0002_example"\ndown_revision = "0001_baseline"\n'
        "branch_labels = None\ndepends_on = None\n"
        "def upgrade():\n"
        "    op.add_column('meldfabric_control_workspaces', "
        "sa.Column('example_label', sa.String(128), nullable=True))\n"
        '    op.execute("UPDATE meldfabric_control_workspaces SET example_label = id")\n'
    )
    original_config = control.migration_config

    def migration_config(connection=None):
        config = original_config(connection)
        config.set_main_option("script_location", str(scripts))
        return config

    monkeypatch.setattr(control, "migration_config", migration_config)
    control.head_revision.cache_clear()
    try:
        with repository.engine.connect() as connection:
            assert control.upgrade_control_schema(connection) == "0002_example"
            assert (
                connection.scalar(text("SELECT example_label FROM meldfabric_control_workspaces"))
                == loaded.config.workspace.id
            )
        assert repository.load().config == loaded.config
    finally:
        control.head_revision.cache_clear()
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
