"""Run control-database migrations and backup restoration on server databases."""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, insert, select
from sqlalchemy.engine import make_url

from meldfabric.config.backup import ControlBackupService
from meldfabric.config.repository import ConfigRepository
from meldfabric.migrations.control import control_revision, migration_config, upgrade_control_schema
from meldfabric.migrations.versions import r0001_control
from meldfabric.storage.schema import PlaygroundConversationRecord, PlaygroundMessageRecord
from tests.support.workspace import prepare_test_kit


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
    with server_database.begin() as connection:
        command.upgrade(migration_config(connection), r0001_control.revision)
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
            assert utc_time == created_at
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
            result = restore_backup.backup(round_trip.database.sync_url)
            assert result.table_counts["meldfabric_playground_messages"] == 2
            with round_trip.engine.connect() as connection:
                select_message = select(PlaygroundMessageRecord.created_at).where(
                    PlaygroundMessageRecord.id == "first"
                )
                assert connection.scalar(select_message) == created_at.replace(tzinfo=None)
        finally:
            round_trip.dispose()
    finally:
        restored.repository.dispose()
