from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from meldfabric import AgentKit
from meldfabric.config import ConfigRepository
from meldfabric.config.models import ModelProvider
from meldfabric.config.repository import _fingerprint
from meldfabric.config.schema import (
    ControlAdminCredential,
    ControlConfigGeneration,
    ControlGenerationSecretRef,
    ControlSecretVersion,
)
from meldfabric.errors import (
    AgentStorageUnavailableError,
    ConfigurationConflictError,
    ConfigurationError,
    ControlDatabaseCorruptError,
    ControlDatabaseUnavailableError,
)
from meldfabric.storage.schema import SecretRecord
from tests.support.workspace import prepare_test_kit
from tests.test_management_api import auth, catalog_digest, generation


@pytest.mark.asyncio
async def test_first_start_admin_key_is_hashed(tmp_path: Path) -> None:
    kit = prepare_test_kit(state_dir=tmp_path)

    assert kit.admin_key is not None
    assert kit.admin_key.startswith("meldfabric_admin_")
    assert await kit.verify_admin_key(kit.admin_key)

    with Session(kit.repository.engine) as session:
        credential = session.scalar(select(ControlAdminCredential))
        assert credential is not None
        assert credential.key_hash.startswith("scrypt-v1:")
        assert "key_prefix" not in ControlAdminCredential.__table__.columns


@pytest.mark.asyncio
async def test_first_start_admin_precedence_and_existing_database_authority(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CUSTOM_ADMIN_KEY", "from-environment")
    first = prepare_test_kit(
        state_dir=tmp_path,
        admin_key="from-http",
        admin_key_env="CUSTOM_ADMIN_KEY",
    )

    assert first.admin_key == "from-http"
    assert await first.verify_admin_key("from-http")
    assert not await first.verify_admin_key("from-environment")

    restarted = prepare_test_kit(
        state_dir=tmp_path,
        admin_key="ignored-on-restart",
        admin_key_env="CUSTOM_ADMIN_KEY",
    )
    assert restarted.admin_key is None
    assert await restarted.verify_admin_key("from-http")
    assert not await restarted.verify_admin_key("ignored-on-restart")


@pytest.mark.asyncio
async def test_first_start_uses_environment_when_http_key_is_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CUSTOM_ADMIN_KEY", "from-environment")

    kit = prepare_test_kit(state_dir=tmp_path, admin_key_env="CUSTOM_ADMIN_KEY")

    assert kit.admin_key == "from-environment"
    assert await kit.verify_admin_key("from-environment")


def test_workspace_and_http_credentials_have_independent_lifecycles(tmp_path: Path) -> None:
    kit = AgentKit(state_dir=tmp_path)
    database_path = kit.repository.database.sqlite_path
    assert database_path is not None and database_path.stat().st_size == 0
    with TestClient(kit.create_app(management_enabled=False)) as client:
        assert client.get("/health/business").status_code == 200
        assert client.get("/admin/config").status_code == 404
        with Session(kit.repository.engine) as session:
            assert session.scalar(select(ControlAdminCredential)) is None
        active = kit.repository.load_active()
        kit.repository.save(active.config, expected_generation=active.config.config_generation)

    with TestClient(kit.create_app(admin_key="from-http")) as client:
        headers = {"Authorization": "Bearer from-http"}
        response = client.get("/admin/config", headers=headers)
        assert response.status_code == 200
        assert response.json()["workspace"]["id"] == active.config.workspace.id


def test_rebuild_unreadable_draft_from_management(tmp_path: Path) -> None:
    kit = AgentKit(state_dir=tmp_path)
    headers = {"Authorization": "Bearer from-http"}
    with TestClient(kit.create_app(admin_key="from-http")) as client:
        active = kit.runtime_config
        draft = kit.repository.save(active, expected_generation=active.config_generation)
        with Session(kit.repository.engine) as session, session.begin():
            generation = session.get(
                ControlConfigGeneration, (active.workspace.id, draft.config.config_generation)
            )
            assert generation is not None
            generation.fingerprint = "a" * 64

        corrupt = client.get("/admin/config", headers=headers)
        assert corrupt.status_code == 422
        assert corrupt.json()["error"]["code"] == "SYSTEM_DATABASE_CORRUPT"
        assert client.get("/admin/config/snapshots", headers=headers).status_code == 200
        assert client.get("/health/business").status_code == 200
        status = client.get("/admin/runtime/config-status", headers=headers).json()
        assert status["draft_error"]["code"] == "SYSTEM_DATABASE_CORRUPT"
        assert status["active_generation"] == active.config_generation
        response = client.post(
            "/admin/config/rebuild-draft",
            headers=headers,
            json={
                "confirm": True,
                "expected_generation": status["latest_generation"],
                "expected_catalog_digest": status["code_catalog_digest"],
            },
        )
        assert response.status_code == 200, response.text
        assert response.json()["config_generation"] == draft.config.config_generation + 1
        assert kit.runtime_config.config_generation == active.config_generation
        assert client.get("/admin/config", headers=headers).status_code == 200


def test_management_reports_unavailable_system_database(tmp_path, monkeypatch):
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")

    async def fail():
        raise ControlDatabaseUnavailableError("system database operation failed")

    with TestClient(kit.create_app()) as client:
        monkeypatch.setattr(kit, "asynchronize_management_configuration", fail)
        response = client.get("/admin/config", headers=auth())
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "SYSTEM_DATABASE_UNAVAILABLE"


@pytest.mark.asyncio
async def test_publication_survives_local_installation_failure(tmp_path, monkeypatch):
    kit = prepare_test_kit(state_dir=tmp_path)
    draft = await kit.apatch_config({"workspace": {"name": "Released"}})
    revision = draft.config.config_generation

    async def fail_install(_loaded):
        raise RuntimeError("local installation failed")

    with monkeypatch.context() as failing_process:
        failing_process.setattr(kit, "_activate_runtime", fail_install)
        await kit.aapply_latest_config(expected_generation=revision)
        assert kit.repository.generation_state().active_generation == revision
        assert kit.runtime_config.config_generation < revision
        assert revision not in kit.persistence.status()["active_revisions"]
        assert not kit.accepts_new_runs

    await kit.apatch_config({"workspace": {"name": "New draft"}})
    await kit.aapply_latest_config(expected_generation=revision)
    assert kit.runtime_config.config_generation == revision
    assert kit.accepts_new_runs
    await kit.storage.close()
    await kit.persistence.close()


@pytest.mark.asyncio
async def test_patch_uses_latest_generation_and_preserves_history(tmp_path: Path) -> None:
    kit = prepare_test_kit(state_dir=tmp_path)
    original_generation = kit.config.config_generation

    loaded = await kit.apatch_config(
        {"workspace": {"name": "Updated"}},
        expected_generation=original_generation,
    )

    assert loaded.config.workspace.name == "Updated"
    assert loaded.config.config_generation == original_generation + 1
    assert kit.snapshots.current.revision == original_generation
    assert kit.runtime_config.workspace.name == "MeldFabric"
    assert kit.repository.load().config.config_generation == original_generation + 1
    assert kit.repository.load_active().config.config_generation == original_generation
    state = kit.repository.generation_state()
    assert state.latest_generation == original_generation + 1
    assert state.active_generation == original_generation

    await kit.aapply_latest_config(expected_generation=loaded.config.config_generation)

    assert kit.snapshots.current.revision == original_generation + 1
    assert kit.runtime_config.workspace.name == "Updated"
    assert kit.repository.generation_state().active_generation == original_generation + 1
    historical = kit.repository.load_generation(kit.config.workspace.id, original_generation)
    assert historical.workspace.name == "MeldFabric"

    with pytest.raises(ConfigurationConflictError):
        await kit.apatch_config(
            {"workspace": {"name": "Stale"}},
            expected_generation=original_generation,
        )


@pytest.mark.asyncio
async def test_restart_uses_active_generation_while_management_keeps_latest(
    tmp_path: Path,
) -> None:
    first = prepare_test_kit(state_dir=tmp_path)
    await first.apatch_config({"workspace": {"name": "Saved but not applied"}})

    restarted = prepare_test_kit(state_dir=tmp_path)

    assert restarted.config.workspace.name == "Saved but not applied"
    assert restarted.config.config_generation == 2
    assert restarted.runtime_config.workspace.name == "MeldFabric"
    assert restarted.runtime_config.config_generation == 1


@pytest.mark.asyncio
async def test_runtime_credentials_remain_pinned_until_generation_is_applied(
    tmp_path: Path,
) -> None:
    kit = prepare_test_kit(state_dir=tmp_path)
    repository = await kit.storage.require_secrets(kit.config)
    await repository.put_secret("secret_provider", kind="model_api_key", value="old-key")
    provider = ModelProvider(
        id="provider_pinned",
        name="pinned",
        base_url="https://example.invalid/v1",
        api_key_secret_ref="secret_provider",
    )
    saved = await kit.apatch_config(
        {"resources": {"model_providers": [provider.model_dump(mode="json")]}}
    )
    await kit.aapply_latest_config(expected_generation=saved.config.config_generation)
    active_revision = saved.config.config_generation

    await repository.put_secret("secret_provider", kind="model_api_key", value="new-key")
    pending = await kit.atouch_config(reason="test-secret-rotation")
    await kit.storage.initialize_revision(pending.config, make_current=False)

    assert await kit.storage.secrets_for(active_revision).get_secret("secret_provider") == "old-key"
    assert (
        await kit.storage.secrets_for(pending.config.config_generation).get_secret(
            "secret_provider"
        )
        == "new-key"
    )
    assert kit.runtime_config.config_generation == active_revision

    await kit.aapply_latest_config(expected_generation=pending.config.config_generation)
    assert kit.runtime_config.config_generation == pending.config.config_generation
    await kit.persistence.close()
    await kit.storage.close()


@pytest.mark.asyncio
async def test_secret_write_and_generation_are_one_transaction(tmp_path: Path) -> None:
    kit = prepare_test_kit(state_dir=tmp_path)
    secrets = await kit.storage.require_secrets(kit.config)
    provider = ModelProvider(
        id="provider_atomic",
        name="atomic",
        base_url="https://example.invalid/v1",
        api_key_secret_ref="secret_atomic",
    )
    write = secrets.prepare_secret_write(
        "secret_atomic",
        kind="model_provider_api_key",
        value="first-value",
    )
    saved = await kit.apatch_config(
        {"resources": {"model_providers": [provider.model_dump(mode="json")]}},
        secret_writes=(write,),
    )

    with Session(kit.repository.engine) as session:
        version = session.get(ControlSecretVersion, ("secret_atomic", 1))
        reference = session.get(
            ControlGenerationSecretRef,
            (kit.config.workspace.id, saved.config.config_generation, "secret_atomic"),
        )
        current = session.get(SecretRecord, "secret_atomic")
        assert version is not None
        assert reference is not None and reference.secret_version == 1
        assert current is not None and current.encrypted_value == version.encrypted_value

    stale_generation = saved.config.config_generation
    await kit.apatch_config({"workspace": {"name": "newer"}})
    rejected = secrets.prepare_secret_write(
        "secret_atomic",
        kind="model_provider_api_key",
        value="must-not-commit",
    )
    with pytest.raises(ConfigurationConflictError):
        await kit.apatch_config(
            {},
            expected_generation=stale_generation,
            secret_writes=(rejected,),
        )
    with Session(kit.repository.engine) as session:
        versions = list(
            session.scalars(
                select(ControlSecretVersion).where(
                    ControlSecretVersion.secret_id == "secret_atomic"
                )
            )
        )
    assert len(versions) == 1
    await kit.storage.close()


@pytest.mark.asyncio
async def test_explicit_snapshots_have_independent_versions_and_restore_as_new_generation(
    tmp_path: Path,
) -> None:
    kit = prepare_test_kit(state_dir=tmp_path)
    first_generation = kit.config.config_generation
    snapshot = kit.repository.create_snapshot(label="baseline", note="before change")

    changed = await kit.apatch_config({"workspace": {"name": "Changed"}})
    restored = kit.repository.restore_snapshot(
        snapshot.version,
        expected_generation=changed.config.config_generation,
    )

    assert snapshot.version == 1
    assert snapshot.source_generation == first_generation
    assert restored.config.workspace.name == "MeldFabric"
    assert restored.config.config_generation == changed.config.config_generation + 1
    assert [item.version for item in kit.repository.list_snapshots()] == [1]
    with Session(kit.repository.engine) as session:
        reasons = list(
            session.scalars(
                select(ControlConfigGeneration.reason).order_by(ControlConfigGeneration.generation)
            )
        )
    assert reasons == ["initialize", "patch", "restore-snapshot:1"]


def test_snapshot_deletion_is_permanent_and_versions_remain_monotonic(tmp_path: Path) -> None:
    kit = prepare_test_kit(state_dir=tmp_path)
    first = kit.repository.create_snapshot(label="first")

    kit.repository.delete_snapshot(first.version)
    second = kit.repository.create_snapshot(label="second")

    assert [item.version for item in kit.repository.list_snapshots()] == [second.version]
    assert second.version == first.version + 1
    with pytest.raises(ConfigurationError, match="does not exist"):
        kit.repository.delete_snapshot(first.version)


def test_control_schema_has_no_redundant_config_sections(tmp_path: Path) -> None:
    kit = prepare_test_kit(state_dir=tmp_path)

    assert (
        "meldfabric_control_config_sections" not in inspect(kit.repository.engine).get_table_names()
    )


@pytest.mark.asyncio
async def test_snapshot_generation_check_is_enforced_inside_repository(tmp_path: Path) -> None:
    kit = prepare_test_kit(state_dir=tmp_path)
    stale = kit.config.config_generation
    await kit.apatch_config({"workspace": {"name": "new generation"}})

    with pytest.raises(ConfigurationConflictError):
        kit.repository.create_snapshot(expected_generation=stale)
    assert kit.repository.list_snapshots() == []


@pytest.mark.asyncio
async def test_workspace_identity_cannot_be_changed_by_raw_patch(tmp_path: Path) -> None:
    kit = prepare_test_kit(state_dir=tmp_path)

    with pytest.raises(ConfigurationError, match="workspace identity is immutable"):
        await kit.apatch_config({"workspace": {"id": "ws_replacement"}})

    assert kit.config.workspace.id != "ws_replacement"


def edit_fields(client: TestClient) -> dict[str, int | str]:
    return {
        "expected_generation": generation(client),
        "expected_catalog_digest": catalog_digest(client),
    }


def apply(client: TestClient):
    return client.post("/admin/runtime/apply", headers=auth(), json=edit_fields(client))


def tables(path) -> set[str]:
    with sqlite3.connect(path) as connection:
        return {row[0] for row in connection.execute("SELECT name FROM sqlite_master")}


@pytest.mark.parametrize(
    ("settings", "error"),
    [
        (
            {"system_db": "sqlite:///same.db", "agent_db": "sqlite:///./same.db"},
            "use different files",
        ),
        (
            {
                "system_db": "postgresql://system@DB/same",
                "agent_db": "postgresql://agent@db/same?host=db:5432",
            },
            "must have different names",
        ),
        (
            {"agent_db": "postgresql://agent@db"},
            "must include a database name",
        ),
        ({"system_db": f"postgresql://system@db/{'界' * 20}"}, "specify agent_db"),
        ({"system_db": f"mysql://system@db/{'a' * 59}"}, "specify agent_db"),
    ],
)
def test_conflicting_database_settings_are_rejected(tmp_path, settings, error):
    with pytest.raises(ConfigurationError, match=error):
        AgentKit(**settings, state_dir=tmp_path)


def test_sqlite_url_query_is_not_part_of_the_database_filename(tmp_path):
    prepare_test_kit(system_db="sqlite:///workspace.db?timeout=2", state_dir=tmp_path)
    assert (tmp_path / "workspace.db").is_file()
    assert not (tmp_path / "workspace.db?timeout=2").exists()


def test_database_resource_api_keeps_saved_url_private(tmp_path, monkeypatch):
    monkeypatch.setenv("CUSTOM_DB_KEY", "original-encryption-key")
    kit = prepare_test_kit(
        state_dir=tmp_path, admin_key="test-admin-key", encryption_key_env="CUSTOM_DB_KEY"
    )
    resource = {"name": "private", "engine": "sqlite", "url": "sqlite:///private.db"}
    with TestClient(kit.create_app()) as client:
        monkeypatch.setenv("CUSTOM_DB_KEY", "changed-after-startup")
        path = "/admin/resources/databases"
        created = client.post(
            path, headers=auth(), json={**edit_fields(client), "resource": resource}
        )
        assert created.status_code == 200, created.text
        assert created.json()["url"] == ""
        assert "private.db" not in created.text
        assert "private.db" not in client.get(path, headers=auth()).text
        database_path = f"{path}/{created.json()['id']}"
        updated = client.put(
            database_path,
            headers=auth(),
            json={**edit_fields(client), "resource": {**resource, "url": ""}},
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["database_secret_ref"] == created.json()["database_secret_ref"]
        probed = client.post(f"{database_path}/test", headers=auth())
        assert probed.json()["reachable"] is True
        assert "private.db" not in probed.text
    assert not list(tmp_path.glob("keys/*.key"))
    restarted = AgentKit(state_dir=tmp_path, encryption_key="original-encryption-key")
    with TestClient(restarted.create_app()) as client:
        assert client.post(f"{database_path}/test", headers=auth()).json()["reachable"] is True


def test_agent_database_probe_uses_each_binding_without_persisting_changes(tmp_path):
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    (tmp_path / "broken.db").mkdir()
    path = "/admin/agents/database/test"
    with TestClient(kit.create_app()) as client:
        assert client.post(path, json={"field": "session_manager"}).status_code == 401

        saved = client.post(
            "/admin/agents",
            headers=auth(),
            json={
                **edit_fields(client),
                "resource": {
                    "name": "support",
                    "session_manager": {"database_url": "sqlite:///sessions.db"},
                    "memory_manager": {"database_url": "sqlite:///broken.db"},
                },
            },
        )
        assert saved.status_code == 200, saved.text
        agent_id = saved.json()["id"]
        before = kit.repository.generation_state()
        with Session(kit.repository.engine) as session:
            secrets = select(ControlSecretVersion.secret_id, ControlSecretVersion.version)
            secret_versions = session.execute(secrets).all()

        def probe(field: str, **payload):
            return client.post(path, headers=auth(), json={"field": field, **payload})

        assert probe("session_manager", agent_id=agent_id).json()["reachable"] is True
        failed = probe("memory_manager", agent_id=agent_id)
        assert failed.status_code == 200
        assert failed.json()["reachable"] is False
        assert "broken.db" not in failed.text

        unsaved = probe("memory_manager", agent_id=agent_id, database_url="sqlite:///unsaved.db")
        assert unsaved.json()["reachable"] is True
        invalid = probe("memory_manager", database_url="invalid://user:private@example.invalid/db")
        assert invalid.status_code == 422
        assert "private" not in invalid.text
        assert kit.repository.generation_state() == before
        with Session(kit.repository.engine) as session:
            assert session.execute(secrets).all() == secret_versions


def test_default_and_override_use_expected_database_and_keep_pinned_generations(tmp_path):
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    with TestClient(kit.create_app()) as client:
        default_ref = kit.config.default_database_ref
        blocked = client.patch(
            "/admin/config",
            headers=auth(),
            json={
                **edit_fields(client),
                "patch": {
                    "resources": {
                        "databases": [{"id": default_ref, "name": "fake", "engine": "sqlite"}]
                    }
                },
            },
        )
        assert blocked.status_code == 422

        response = client.post(
            "/admin/agents",
            headers=auth(),
            json={
                **edit_fields(client),
                "resource": {
                    "name": "support",
                    "session_manager": {},
                    "memory_manager": {"database_url": "sqlite:///memory.db"},
                },
            },
        )
        assert response.status_code == 200, response.text
        assert "memory.db" not in response.text
        assert "memory.db" not in client.get("/admin/config", headers=auth()).text
        assert not (tmp_path / "memory.db").exists()
        published = apply(client)
        assert published.status_code == 200, published.text
        agent = kit.runtime_config.agents[0]
        memory_key = agent.memory_manager.database_ref
        assert memory_key is not None
        agent_database_path = kit.agent_database.sqlite_path
        assert agent_database_path is not None
        assert "meldfabric_strands_storage" not in inspect(kit.repository.engine).get_table_names()
        assert "meldfabric_strands_storage" in tables(agent_database_path)
        assert "meldfabric_strands_memory" in tables(tmp_path / "memory.db")

        def update_session(**fields):
            resource = kit.config.agents[0].model_dump(mode="json")
            resource["session_manager"].update(fields)
            return client.put(
                f"/admin/agents/{agent.id}",
                headers=auth(),
                json={**edit_fields(client), "resource": resource},
            )

        with kit.snapshots.pin_current() as pinned:
            original = kit.persistence.for_revision(pinned.revision)
            old_storage = original.strands_storages[default_ref]
            client.portal.call(old_storage.write, "old-session", b"from original database")
            saved = update_session(database_url="sqlite:///new-sessions.db")
            assert saved.status_code == 200, saved.text
            published = apply(client)
            assert published.status_code == 200, published.text
            agent = kit.runtime_config.agents[0]
            assert agent.memory_manager.database_ref == memory_key
            current = kit.persistence.current
            new_storage = current.strands_storages[agent.session_manager.database_ref]
            assert current.strands_databases[memory_key] is original.strands_databases[memory_key]
            assert new_storage.database is not old_storage.database
            assert client.portal.call(new_storage.read, "old-session") is None
            assert client.portal.call(old_storage.read, "old-session") == b"from original database"
            client.portal.call(new_storage.write, "new-session", b"from new database")
        client.portal.call(kit.agent_runtime.aprune)
        with pytest.raises(AgentStorageUnavailableError):
            client.portal.call(old_storage.read, "old-session")
        assert client.portal.call(new_storage.read, "new-session") == b"from new database"
        snapshot = kit.repository.create_snapshot(label="Custom Agent storage")

        assert update_session(database_ref=default_ref).status_code == 200
        assert apply(client).status_code == 200
        assert kit.runtime_config.agents[0].session_manager.database_ref == default_ref

        preview = client.get(f"/admin/config/snapshots/{snapshot.version}", headers=auth()).json()
        restored = client.post(
            f"/admin/config/snapshots/{snapshot.version}/restore",
            headers=auth(),
            json={**edit_fields(client), "confirm": True, "confirmation": preview["confirmation"]},
        )
        assert restored.status_code == 200, restored.text
        assert "new-sessions.db" not in restored.text
        assert restored.json()["applied_generation"] == kit.runtime_config.config_generation
        restored_ref = kit.runtime_config.agents[0].session_manager.database_ref
        assert restored_ref == agent.session_manager.database_ref
        restored_storage = kit.persistence.current.strands_storages[restored_ref]
        assert client.portal.call(restored_storage.read, "new-session") == b"from new database"


def test_failed_database_apply_can_retry_the_same_generation(tmp_path):
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    target = kit.agent_database.sqlite_path
    assert target is not None
    target.mkdir()
    with TestClient(kit.create_app()) as client:
        path = "/admin/system/database/test"
        assert client.post(path, headers=auth(), json={"target": "system_db"}).json()["reachable"]
        assert not client.post(path, headers=auth(), json={"target": "agent_db"}).json()[
            "reachable"
        ]
        saved = client.post(
            "/admin/agents",
            headers=auth(),
            json={**edit_fields(client), "resource": {"name": "support", "session_manager": {}}},
        )
        assert saved.status_code == 200, saved.text
        failed = apply(client)
        assert failed.status_code == 422
        assert "session_manager" in failed.text
        assert kit.runtime_config.config_generation == 1
        assert not kit.last_reload_error
        draft = generation(client)
        target.rmdir()
        applied = apply(client)
        assert applied.status_code == 200, applied.text
        assert kit.runtime_config.config_generation == draft
        assert "meldfabric_strands_storage" in tables(target)
        assert client.post(path, headers=auth(), json={"target": "agent_db"}).json()["reachable"]


def test_older_configuration_and_snapshot_are_rejected_without_rewriting(tmp_path):
    repository = ConfigRepository(state_dir=tmp_path)
    try:
        config = repository.initialize().config
        snapshot = repository.create_snapshot(label="Earlier configuration")
        with Session(repository.engine) as session, session.begin():
            generation = session.get(ControlConfigGeneration, (config.workspace.id, 1))
            document = {**generation.document, "schema_version": "8"}
            generation.document = document
            generation.fingerprint = _fingerprint(document)

        with pytest.raises(
            ControlDatabaseCorruptError, match="stored configuration format is unsupported"
        ) as error:
            repository.load_active()
        assert error.value.details == {"schema_version": "8", "expected_version": "9"}

        with pytest.raises(
            ControlDatabaseCorruptError, match="stored configuration format is unsupported"
        ):
            repository.restore_snapshot(snapshot.version, expected_generation=1)

        with Session(repository.engine) as session:
            generation = session.get(ControlConfigGeneration, (config.workspace.id, 1))
            assert generation.document == document
            assert generation.fingerprint == _fingerprint(document)
        assert repository.generation_state().latest_generation == 1
    finally:
        repository.dispose()
