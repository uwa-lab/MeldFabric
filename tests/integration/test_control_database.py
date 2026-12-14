"""Run control-database migrations and backup restoration on server databases."""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, insert, inspect, select
from sqlalchemy.engine import make_url

from meldfabric.config import backup as backup_module
from meldfabric.config.backup import ControlBackupService
from meldfabric.config.repository import ConfigRepository
from meldfabric.errors import ControlDatabaseCorruptError
from meldfabric.migrations.control import (
    control_revision,
    migration_config,
    require_complete_backup,
    upgrade_control_schema,
)
from meldfabric.storage.schema import PlaygroundConversationRecord, PlaygroundMessageRecord
from tests.support.workspace import prepare_test_kit
from tests.test_management_api import auth, catalog_digest, generation


@pytest.fixture(params=["MELDFABRIC_TEST_POSTGRES", "MELDFABRIC_TEST_MYSQL"])
def server_database(request):
    raw = os.getenv(request.param)
    if not raw:
        pytest.skip(f"{request.param} is not configured")
    name = f"meldfabric_test_{uuid4().hex[:16]}"
    url = make_url(raw)
    server = create_engine(url, isolation_level="AUTOCOMMIT")
    database = create_engine(url.set(database=name))
    try:
        with server.connect() as connection:
            connection.exec_driver_sql(f"CREATE DATABASE {name}")
        yield database
    finally:
        database.dispose()
        with server.connect() as connection:
            connection.exec_driver_sql(f"DROP DATABASE IF EXISTS {name}")
        server.dispose()


def test_control_migration_serializes_competing_server_connections(server_database) -> None:
    def migrate(_worker: int) -> str:
        with server_database.connect() as connection:
            return upgrade_control_schema(connection)

    with ThreadPoolExecutor(max_workers=2) as workers:
        revisions = list(workers.map(migrate, range(2)))
    with server_database.connect() as connection:
        assert revisions == [control_revision(connection)] * 2
        command.check(migration_config(connection))


@pytest.fixture
def agent_database_target(request, server_database):
    base_url = server_database.url
    separate_service = request.param is not None
    if separate_service:
        raw = os.getenv(request.param)
        if not raw:
            pytest.skip(f"{request.param} is not configured")
        base_url = make_url(raw)
    name = f"{server_database.url.database}_agent"
    admin = create_engine(base_url, isolation_level="AUTOCOMMIT")
    database = create_engine(base_url.set(database=name))
    try:
        with admin.connect() as connection:
            connection.exec_driver_sql(f"CREATE DATABASE {name}")
        yield database, separate_service
    finally:
        database.dispose()
        with admin.connect() as connection:
            connection.exec_driver_sql(f"DROP DATABASE IF EXISTS {name}")
        admin.dispose()


@pytest.mark.parametrize(
    ("server_database", "agent_database_target"),
    [
        ("MELDFABRIC_TEST_POSTGRES", None),
        ("MELDFABRIC_TEST_MYSQL", None),
        ("MELDFABRIC_TEST_POSTGRES", "MELDFABRIC_TEST_MYSQL"),
    ],
    indirect=True,
    ids=["postgresql", "mysql", "postgresql-system-mysql-agent"],
)
def test_system_and_agent_storage_use_separate_databases(
    server_database, agent_database_target, tmp_path
) -> None:
    agent_database, separate_service = agent_database_target
    kit = prepare_test_kit(
        system_db=server_database.url.render_as_string(hide_password=False),
        agent_db=agent_database.url.render_as_string(hide_password=False)
        if separate_service
        else None,
        state_dir=tmp_path,
        admin_key="test-admin-key",
    )
    with TestClient(kit.create_app()) as client:
        settings = client.get("/admin/system/database", headers=auth()).json()
        assert settings["system_db"]["name"] == server_database.url.database
        assert settings["agent_db"]["name"] == agent_database.url.database
        if separate_service:
            assert settings["service"] is None
            assert settings["system_db"]["address"].startswith("postgresql://")
            assert settings["agent_db"]["address"].startswith("mysql://")
        else:
            assert settings["service"]["engine"] == server_database.url.get_backend_name()
        for target in ("system_db", "agent_db"):
            response = client.post(
                "/admin/system/database/test", headers=auth(), json={"target": target}
            )
            assert response.json()["reachable"] is True
        response = client.post(
            "/admin/agents",
            headers=auth(),
            json={
                "resource": {"name": "server_agent", "session_manager": {}, "memory_manager": {}},
                "expected_generation": generation(client),
                "expected_catalog_digest": catalog_digest(client),
            },
        )
        assert response.status_code == 200, response.text
        applied = client.post(
            "/admin/runtime/apply",
            headers=auth(),
            json={
                "expected_generation": generation(client),
                "expected_catalog_digest": catalog_digest(client),
            },
        )
        assert applied.status_code == 200, applied.text
        storage = kit.persistence.current.strands_storages[kit.runtime_config.default_database_ref]
        client.portal.call(storage.write, "server-session", b"persisted")
        assert client.portal.call(storage.read, "server-session") == b"persisted"
        system_tables = set(inspect(server_database).get_table_names())
        agent_tables = set(inspect(agent_database).get_table_names())
        strands_tables = {"meldfabric_strands_storage", "meldfabric_strands_memory"}
        assert "meldfabric_control_workspaces" in system_tables
        assert "meldfabric_control_workspaces" not in agent_tables
        assert not system_tables & strands_tables
        assert strands_tables <= agent_tables


def test_server_database_retries_an_interrupted_baseline(server_database) -> None:
    created = 0

    def interrupt(connection, cursor, statement, *_args):
        nonlocal created
        if statement.lstrip().startswith("CREATE TABLE meldfabric_"):
            created += 1
            if created == 4:
                raise RuntimeError("injected baseline interruption")

    event.listen(server_database, "before_cursor_execute", interrupt)
    try:
        with (
            server_database.connect() as connection,
            pytest.raises(RuntimeError, match="injected"),
        ):
            upgrade_control_schema(connection)
    finally:
        event.remove(server_database, "before_cursor_execute", interrupt)
    with server_database.connect() as connection:
        assert upgrade_control_schema(connection) == control_revision(connection)
        command.check(migration_config(connection))


def test_interrupted_backup_can_be_repeated(server_database, tmp_path, monkeypatch) -> None:
    source = prepare_test_kit(state_dir=tmp_path / "source", admin_key="known-admin")
    service = ControlBackupService(source.repository.engine, source.repository.database)
    target_url = server_database.url.render_as_string(hide_password=False)
    copy_table = backup_module._copy_table
    copied = 0

    def interrupt(*args):
        nonlocal copied
        copied += 1
        if copied == 3:
            raise RuntimeError("injected backup interruption")
        return copy_table(*args)

    try:
        with monkeypatch.context() as failure:
            failure.setattr(backup_module, "_copy_table", interrupt)
            with pytest.raises(RuntimeError, match="injected"):
                service.backup(target_url)
        with server_database.connect() as connection:
            if connection.dialect.name == "mysql":
                with pytest.raises(ControlDatabaseCorruptError, match="incomplete backup"):
                    require_complete_backup(connection)
            else:
                assert inspect(connection).get_table_names() == []
        result = service.backup(target_url, overwrite=True)
        assert result.workspace_id == source.config.workspace.id
        with server_database.connect() as connection:
            require_complete_backup(connection)
            control_revision(connection)
    finally:
        source.repository.dispose()


def test_cross_engine_backup_upgrades_target_and_preserves_message_sequence(
    server_database, tmp_path
) -> None:
    source = prepare_test_kit(state_dir=tmp_path / "source", admin_key="known-admin")
    workspace_id = source.config.workspace.id
    created_at = datetime(2026, 12, 2, 9, 10, 11, 123456, tzinfo=UTC)
    with source.repository.engine.begin() as connection:
        connection.execute(
            insert(PlaygroundConversationRecord).values(
                id="conversation",
                workspace_id=workspace_id,
                endpoint_id="test",
                endpoint_name="Example",
                thread_id="thread",
                user_id="user",
                created_generation=1,
            )
        )
        connection.execute(
            insert(PlaygroundMessageRecord).values(
                sequence=42,
                id="first",
                workspace_id=workspace_id,
                conversation_id="conversation",
                content="跨库备份",
                payload={"role": "user"},
                created_at=created_at,
            )
        )
    target_url = server_database.url.render_as_string(hide_password=False)
    backup = ControlBackupService(source.repository.engine, source.repository.database)
    assert backup.backup(target_url).table_counts["meldfabric_playground_messages"] == 1
    restored = prepare_test_kit(target_url, state_dir=tmp_path / "restored")
    try:
        assert restored.config.workspace.id == workspace_id
        with TestClient(restored.create_app()) as client:
            assert client.get("/health/business").status_code == 200
        with restored.repository.engine.begin() as connection:
            assert connection.scalar(select(PlaygroundMessageRecord.content)) == "跨库备份"
            restored_time = connection.scalar(select(PlaygroundMessageRecord.created_at))
            assert restored_time is not None
            utc_time = (
                restored_time.astimezone(UTC)
                if restored_time.tzinfo is not None
                else restored_time.replace(tzinfo=UTC)
            )
            assert utc_time == created_at.replace(microsecond=0)
            connection.execute(
                insert(PlaygroundMessageRecord).values(
                    id="next",
                    workspace_id=workspace_id,
                    conversation_id="conversation",
                )
            )
            assert connection.scalar(select(func.max(PlaygroundMessageRecord.sequence))) == 43
        round_trip = ConfigRepository(state_dir=tmp_path / "round-trip")
        try:
            restore_backup = ControlBackupService(
                restored.repository.engine, restored.repository.database
            )
            result = restore_backup.backup(round_trip.database)
            assert result.table_counts["meldfabric_playground_messages"] == 2
            with round_trip.engine.connect() as connection:
                select_message = select(PlaygroundMessageRecord.created_at).where(
                    PlaygroundMessageRecord.id == "first"
                )
                assert connection.scalar(select_message) == created_at.replace(microsecond=0)
        finally:
            round_trip.dispose()
    finally:
        restored.repository.dispose()
