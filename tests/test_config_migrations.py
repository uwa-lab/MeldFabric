from __future__ import annotations

import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from meldfabric.config.backup import ControlBackupService
from meldfabric.config.models import ModelProvider
from meldfabric.config.schema import ControlBackupManifest
from meldfabric.errors import ConfigurationError, ControlDatabaseCorruptError
from meldfabric.migrations.control import VERSION_TABLE, control_revision, migration_config
from meldfabric.security.crypto import MasterKeyUnavailableError, SecretDecryptionError
from meldfabric.storage.schema import A2ATaskRecord, AgentRunRecord
from tests.support.workspace import prepare_test_kit

_HEAD = ScriptDirectory.from_config(migration_config()).get_current_head()


def test_startup_applies_control_schema_before_the_http_lifespan(tmp_path: Path) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="known-admin")

    with kit.repository.engine.connect() as connection:
        assert control_revision(connection) == _HEAD
        names = set(inspect(connection).get_table_names())
        assert {VERSION_TABLE, "meldfabric_agent_runs", "meldfabric_secret_records"} <= names
        assert {"meldfabric_control_schema_migrations", "meldfabric_schema_migrations"}.isdisjoint(
            names
        )


@pytest.mark.asyncio
async def test_full_control_backup_is_verified_and_bootable(tmp_path: Path) -> None:
    source_dir = tmp_path / "source"
    target_dir = tmp_path / "target"
    source = prepare_test_kit(state_dir=source_dir, admin_key="known-admin")
    await source.apatch_config({"workspace": {"name": "Backed up"}})
    source.repository.create_snapshot(label="release")
    source.repository.save_http_startup_settings(
        source.config.workspace.id, {"port": 9002}, expected_revision=1
    )
    with TestClient(source.create_app()) as client:
        assert client.get("/health/live").status_code == 200
    target_url = f"sqlite:///{target_dir / 'control.db'}"

    result = ControlBackupService(source.repository.engine, source.repository.database).backup(
        target_url
    )

    assert result.active_generation == source.runtime_config.config_generation
    assert result.latest_generation == source.config.config_generation
    assert result.last_snapshot_version == 1
    assert result.table_counts["meldfabric_control_config_generations"] == 2
    assert result.table_counts["meldfabric_control_http_startup_settings"] == 1
    assert result.table_counts["meldfabric_runtime_instances"] == 0
    assert result.table_counts["meldfabric_thread_leases"] == 0
    assert len(result.content_hash) == 64

    restored = prepare_test_kit(target_url, state_dir=target_dir)
    assert restored.config.workspace.name == "Backed up"
    assert restored.runtime_config.workspace.name == "MeldFabric"
    assert await restored.verify_admin_key("known-admin")
    assert restored.repository.list_snapshots()[0].label == "release"
    startup = restored.repository.load_http_startup_settings(restored.config.workspace.id)
    assert startup.values.port == 9002
    with Session(restored.repository.engine) as session:
        manifest = session.scalar(select(ControlBackupManifest))
        assert control_revision(session.connection()) == _HEAD
    assert manifest is not None
    assert manifest.status == "complete"


def test_backup_requires_explicit_overwrite_and_rejects_other_workspace(
    tmp_path: Path,
) -> None:
    source = prepare_test_kit(state_dir=tmp_path / "source", admin_key="source-admin")
    service = ControlBackupService(source.repository.engine, source.repository.database)
    target_url = f"sqlite:///{tmp_path / 'backup.db'}"
    service.backup(target_url)

    with pytest.raises(ConfigurationError, match="explicit overwrite"):
        service.backup(target_url)
    service.backup(target_url, overwrite=True)

    other_url = f"sqlite:///{tmp_path / 'other.db'}"
    prepare_test_kit(other_url, state_dir=tmp_path / "other-state", admin_key="other-admin")
    with pytest.raises(ConfigurationError, match=r"another.*workspace"):
        service.backup(other_url, overwrite=True)


def test_incomplete_backup_is_rejected_and_can_be_replaced(tmp_path) -> None:
    source = prepare_test_kit(state_dir=tmp_path / "source", admin_key="source-admin")
    service = ControlBackupService(source.repository.engine, source.repository.database)
    target_url = f"sqlite:///{tmp_path / 'backup.db'}"
    service.backup(target_url)
    restored = prepare_test_kit(target_url, state_dir=tmp_path / "restore")
    with Session(restored.repository.engine) as session, session.begin():
        marker = session.scalar(select(ControlBackupManifest))
        marker.status = "in_progress"
    with pytest.raises(ControlDatabaseCorruptError, match="incomplete backup"):
        restored.repository.initialize()
    service.backup(target_url, overwrite=True)
    assert restored.repository.initialize().config.workspace.id == source.config.workspace.id
    restored.repository.dispose()


def test_independent_backups_can_run_concurrently(tmp_path) -> None:
    source = prepare_test_kit(state_dir=tmp_path / "source", admin_key="source-admin")
    service = ControlBackupService(source.repository.engine, source.repository.database)
    urls = [f"sqlite:///{tmp_path / f'backup-{index}.db'}" for index in range(2)]
    with ThreadPoolExecutor(max_workers=2) as threads:
        results = list(threads.map(service.backup, urls))
    assert results[0].content_hash == results[1].content_hash
    assert all(item.workspace_id == source.config.workspace.id for item in results)


def test_backup_preserves_history_and_finishes_only_target_active_runs(tmp_path) -> None:
    source = prepare_test_kit(state_dir=tmp_path / "source", admin_key="source-admin")
    workspace = source.config.workspace.id
    with Session(source.repository.engine) as session, session.begin():
        session.add(
            AgentRunRecord(
                id="run-record",
                workspace_id=workspace,
                agent_id="agent",
                user_id="user",
                external_thread_id="thread",
                internal_thread_id="internal",
                run_id="run",
                config_generation=1,
                status="running",
            )
        )
        session.add(
            A2ATaskRecord(
                id="task",
                workspace_id=workspace,
                agent_id="endpoint",
                access_key_id="key",
                user_id="user",
                context_id="context",
                thread_id="thread",
                run_id="run",
                config_generation=1,
                state="working",
                task={"id": "task", "contextId": "context", "status": {"state": "working"}},
            )
        )
    target_url = f"sqlite:///{tmp_path / 'backup.db'}"
    ControlBackupService(source.repository.engine, source.repository.database).backup(target_url)
    restored = prepare_test_kit(target_url, state_dir=tmp_path / "restore")
    with Session(restored.repository.engine) as session:
        assert session.get(AgentRunRecord, "run-record").status == "abandoned"
        task = session.get(A2ATaskRecord, "task")
        assert task.state == task.task["status"]["state"] == "failed"
    with Session(source.repository.engine) as session:
        assert session.get(AgentRunRecord, "run-record").status == "running"
        assert session.get(A2ATaskRecord, "task").state == "working"
    restored.repository.dispose()


@pytest.mark.asyncio
async def test_backup_restores_encrypted_credentials_only_with_original_key_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("MELDFABRIC_MASTER_KEY", raising=False)
    source_dir = tmp_path / "source"
    target_dir = tmp_path / "target"
    source = prepare_test_kit(state_dir=source_dir, admin_key="known-admin")
    provider = ModelProvider(name="provider", base_url="https://example.test/v1")
    await source.apatch_config({"resources": {"model_providers": [provider.model_dump()]}})
    with TestClient(source.create_app()) as client:
        saved = client.put(
            f"/admin/resources/model-providers/{provider.id}/secret",
            headers={"X-Admin-Key": "known-admin"},
            json={
                "value": "encrypted-provider-secret",
                "expected_catalog_digest": source.catalog_digest,
            },
        )
        assert saved.status_code == 200
    target_url = f"sqlite:///{target_dir / 'control.db'}"
    ControlBackupService(source.repository.engine, source.repository.database).backup(target_url)

    missing = prepare_test_kit(target_url, state_dir=target_dir)
    with pytest.raises(MasterKeyUnavailableError), TestClient(missing.create_app()):
        pass
    wrong = prepare_test_kit(target_url, state_dir=target_dir, encryption_key="wrong")
    with pytest.raises(SecretDecryptionError), TestClient(wrong.create_app()):
        pass

    workspace_id = source.config.workspace.id
    target_key = target_dir / "keys" / f"{workspace_id}.key"
    assert not target_key.exists()
    target_key.parent.mkdir(exist_ok=True)
    shutil.copy2(source_dir / "keys" / f"{workspace_id}.key", target_key)
    restored = prepare_test_kit(target_url, state_dir=target_dir)
    with TestClient(restored.create_app()) as client:
        secret_ref = restored.config.resources.model_providers[0].api_key_secret_ref
        assert secret_ref is not None
        assert (
            client.portal.call(restored.storage.secrets.get_secret, secret_ref)
            == "encrypted-provider-secret"
        )


def test_backup_api_requires_step_up_admin_key_and_does_not_add_a_resource(
    tmp_path: Path,
) -> None:
    kit = prepare_test_kit(state_dir=tmp_path / "source", admin_key="known-admin")
    before = [item.id for item in kit.config.resources.databases]
    target_url = f"sqlite:///{tmp_path / 'transient-target.db'}"

    with TestClient(kit.create_app()) as client:
        denied = client.post(
            "/admin/system/backups",
            headers={"X-Admin-Key": "known-admin"},
            json={
                "engine": "sqlite",
                "url": target_url,
                "admin_key": "wrong-admin",
            },
        )
        created = client.post(
            "/admin/system/backups",
            headers={"X-Admin-Key": "known-admin"},
            json={
                "engine": "sqlite",
                "url": target_url,
                "admin_key": "known-admin",
            },
        )

    assert denied.status_code == 401
    assert created.status_code == 200
    assert [item.id for item in kit.config.resources.databases] == before
