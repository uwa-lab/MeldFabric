from __future__ import annotations

import asyncio
import json
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

from meldfabric import register
from meldfabric.runtime import EmbeddedFastAPIDriver
from meldfabric.runtime.bootstrap import agent_kit_from_environment, create_embedded_app
from meldfabric.runtime.drivers import (
    BOOTSTRAP_HTTP_STARTUP_ENV,
    BOOTSTRAP_MANAGEMENT_ACCESS_ENV,
    BOOTSTRAP_REGISTRATION_MODULES_ENV,
    BOOTSTRAP_STATE_DIR_ENV,
    BOOTSTRAP_SYSTEM_DATABASE_ENV,
    bootstrap_environment,
)
from tests.support.workspace import prepare_test_kit


@register.graph_condition(name="always")
def always_condition(state) -> bool:
    return state is not None


def test_embedded_driver_uses_import_factory_for_multiple_workers(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    kit.repository.save_http_startup_settings(
        kit.config.workspace.id,
        {"workers": 3, "host": "0.0.0.0", "port": 8123},
        expected_revision=1,
    )
    calls: list[tuple[object, dict[str, object]]] = []

    def run(app, **kwargs):
        calls.append((app, kwargs))
        assert make_url(os.environ[BOOTSTRAP_SYSTEM_DATABASE_ENV]) == kit.repository.database.url
        assert os.environ[BOOTSTRAP_STATE_DIR_ENV] == str(kit.repository.state_dir)
        assert json.loads(os.environ[BOOTSTRAP_HTTP_STARTUP_ENV])["locked_fields"] == ["port"]
        assert os.environ[BOOTSTRAP_MANAGEMENT_ACCESS_ENV]

    monkeypatch.delenv(BOOTSTRAP_MANAGEMENT_ACCESS_ENV, raising=False)
    monkeypatch.setattr("uvicorn.run", run)

    driver = kit.runtime_driver()
    assert isinstance(driver, EmbeddedFastAPIDriver)
    driver.run(port=9000)

    assert calls == [
        (
            "meldfabric.runtime.bootstrap:create_embedded_app",
            {
                "factory": True,
                "access_log": False,
                "log_config": None,
                "host": "0.0.0.0",
                "port": 9000,
                "workers": 3,
            },
        )
    ]
    assert BOOTSTRAP_MANAGEMENT_ACCESS_ENV not in os.environ


def test_replacement_worker_inherits_closed_management_state(tmp_path, monkeypatch) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    headers = {"Authorization": "Bearer test-admin-key"}

    def run(_app, **_kwargs):
        with TestClient(create_embedded_app()) as first:
            assert first.get("/admin/system/startup-settings", headers=headers).status_code == 200
            assert first.post("/admin/runtime/management/disable", headers=headers).json() == {
                "enabled": False
            }
        with TestClient(create_embedded_app()) as replacement:
            assert replacement.get("/admin", headers=headers).status_code == 404
            assert replacement.get("/health").status_code == 200

    monkeypatch.setattr("uvicorn.run", run)
    kit.run(workers=2)


def test_bootstrap_reconstructs_workspace_and_decorated_registrations(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("WORKER_ENCRYPTION_KEY", "worker-test-key")
    original = prepare_test_kit(
        state_dir=tmp_path,
        encryption_key_env="WORKER_ENCRYPTION_KEY",
        system_db="sqlite:///settings.db",
        agent_db="sqlite:///agents.db",
        database_options={"pool_size": 2},
        admin_key="test-admin-key",
    )
    original.repository.initialize_encryption(original.config.workspace.id)
    for key, value in bootstrap_environment(original).items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv(
        BOOTSTRAP_REGISTRATION_MODULES_ENV,
        json.dumps(["tests.test_runtime_drivers"]),
    )

    reconstructed = agent_kit_from_environment()
    reconstructed._prepare_workspace()
    assert reconstructed.repository.encryption.env == "WORKER_ENCRYPTION_KEY"
    reconstructed.repository.initialize_encryption(reconstructed.config.workspace.id)
    assert not list((tmp_path / "keys").glob("*.key"))
    assert reconstructed.repository.database.url == original.repository.database.url
    assert reconstructed.agent_database.url == original.agent_database.url
    assert reconstructed.config.workspace.id == original.config.workspace.id
    assert reconstructed.repository.database.options["pool_size"] == 2
    assert reconstructed.agent_database.options == {"pool_size": 2}
    assert any(
        item["name"] == "always"
        for item in reconstructed.registrations.catalog()["graph_condition"]
    )


@pytest.mark.asyncio
async def test_follower_pod_adopts_only_the_explicitly_applied_generation(tmp_path) -> None:
    publisher = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    follower = prepare_test_kit(state_dir=tmp_path)
    await follower.storage.initialize(follower.runtime_config)
    await follower.persistence.initialize(follower.runtime_config)
    saved = await publisher.apatch_config({"workspace": {"name": "cross-pod"}})

    await follower.asynchronize_configuration()
    assert follower.config.workspace.name != "cross-pod"
    await follower.asynchronize_management_configuration()
    assert follower.config.workspace.name == "cross-pod"
    assert follower.runtime_config.workspace.name != "cross-pod"

    await publisher.aapply_latest_config(expected_generation=saved.config.config_generation)
    await follower.asynchronize_configuration()
    assert follower.runtime_config.workspace.name == "cross-pod"
    await follower.persistence.close()
    await follower.storage.close()


@pytest.mark.asyncio
async def test_background_maintenance_adopts_an_applied_generation(tmp_path) -> None:
    publisher = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    follower = prepare_test_kit(state_dir=tmp_path)
    follower.agent_runtime.maintenance_interval_seconds = 0.05
    await follower.storage.initialize(follower.runtime_config)
    await follower.persistence.initialize(follower.runtime_config)
    await follower.agent_runtime.start()
    saved = await publisher.apatch_config({"workspace": {"name": "published"}})
    await publisher.aapply_latest_config(expected_generation=saved.config.config_generation)

    async with asyncio.timeout(2):
        while follower.runtime_config.config_generation != saved.config.config_generation:
            await asyncio.sleep(0.02)
    assert follower.runtime_config.workspace.name == "published"
    await follower.agent_runtime.close()
    await follower.persistence.close()
    await follower.storage.close()


def test_embedded_app_combines_management_and_business_routes(tmp_path) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    headers = {"Authorization": "Bearer test-admin-key"}
    with TestClient(kit.create_app()) as client:
        assert client.get("/admin/config", headers=headers).status_code == 200
        assert client.post("/api/invoke", json={}).status_code == 422
