from __future__ import annotations

from pathlib import Path

from alembic.script import ScriptDirectory
from sqlalchemy import inspect

from meldfabric.migrations.control import VERSION_TABLE, control_revision, migration_config
from tests.support.workspace import prepare_test_kit

_HEAD = ScriptDirectory.from_config(migration_config()).get_current_head()


def test_startup_applies_control_schema_before_the_http_lifespan(tmp_path: Path) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="known-admin")

    with kit.repository.engine.connect() as connection:
        assert control_revision(connection) == _HEAD
        assert not inspect(connection).has_table("meldfabric_control_backup_manifest")
        names = set(inspect(connection).get_table_names())
        assert {VERSION_TABLE, "meldfabric_agent_runs", "meldfabric_secret_records"} <= names
        assert {"meldfabric_control_schema_migrations", "meldfabric_schema_migrations"}.isdisjoint(
            names
        )


def test_upgrade_from_legacy_control_schema_keeps_workspace(tmp_path: Path) -> None:
    from alembic import command

    kit = prepare_test_kit(state_dir=tmp_path, admin_key="known-admin")
    with kit.repository.engine.begin() as connection:
        command.downgrade(migration_config(connection), "0004_remove_admin_key_prefix")
        assert inspect(connection).has_table("meldfabric_control_backup_manifest")
    assert kit.repository.initialize().config.workspace.id == kit.config.workspace.id
    assert kit.repository.verify_admin_key("known-admin")
    with kit.repository.engine.connect() as connection:
        assert not inspect(connection).has_table("meldfabric_control_backup_manifest")
