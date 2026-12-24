"""Configuration files cross workspaces. Grants belong to the receiving service."""

from __future__ import annotations

import json
from uuid import uuid4

from fastapi.testclient import TestClient

from meldfabric.config.models import (
    DatabaseConnection,
    MCPServer,
    RegisteredPluginResource,
    RemoteAgent,
)
from meldfabric.errors import ConfigurationError
from tests.support.strands_model import ScriptedModelAdapter, ScriptedStrandsModel
from tests.support.workspace import configure_strands_workspace, prepare_test_kit


def edit(kit):
    return {
        "expected_generation": kit.config.config_generation,
        "expected_catalog_digest": kit.catalog_digest,
    }


def export(client, generation, admin="source-admin"):
    result = client.post(
        "/admin/config/export", json={"generation": generation, "admin_key": admin}
    )
    assert result.is_success, result.text
    assert result.headers["cache-control"] == "no-store"
    return result.json()


def issue(client, kind="agent_api"):
    result = client.post("/admin/endpoints/endpoint_agent/keys", json={"kind": kind})
    assert result.is_success, result.text
    return result.json()["value"]


def invoke(client, key):
    return client.post(
        "/api/invoke",
        headers={"Authorization": f"Bearer {key}"},
        json={
            "messages": [{"role": "user", "content": "hello"}],
            "user_id": "test-user",
            "thread_id": uuid4().hex,
        },
    )


def test_encrypted_generation_transfer_with_pinned_secrets_and_local_grants(tmp_path):
    source = prepare_test_kit(
        state_dir=tmp_path / "source", admin_key="source-admin", encryption_key="source-key"
    )
    with TestClient(
        source.create_app(), headers={"Authorization": "Bearer source-admin"}
    ) as client:
        client.portal.call(configure_strands_workspace, source, ScriptedStrandsModel())
        source_key = issue(client)
        resources = source.config.resources.model_copy(deep=True)

        resources.databases.append(
            DatabaseConnection(
                id="db_orders", name="orders", engine="sqlite", url="sqlite:///orders.db"
            )
        )
        resources.mcp_servers.append(
            MCPServer(
                name="docs", url="https://docs.invalid/mcp", credential_secret_ref="docs_secret"
            )
        )
        resources.remote_agents.append(
            RemoteAgent(
                name="peer", base_url="https://peer.invalid", credential_secret_ref="peer_secret"
            )
        )
        resources.plugins.append(
            RegisteredPluginResource(
                name="uninstalled", registration_id="not_installed", config={"custom": "kept"}
            )
        )
        # Save a raw generation just as the original developer's registration would.
        source.repository.save(
            source.config.model_copy(update={"resources": resources}),
            expected_generation=source.config.config_generation,
            secret_writes=(
                source.storage.secrets.prepare_secret_write(
                    "docs_secret", kind="mcp_credential", value="docs-token"
                ),
                source.storage.secrets.prepare_secret_write(
                    "peer_secret", kind="remote_agent_key", value="peer-token"
                ),
            ),
        )
        raw_version = source.repository.load_config().config_generation
        raw = export(client, raw_version)
        url = "/admin/resources/model-providers/provider_scripted/secret"
        for value in ("original-value", "replacement-value"):
            response = client.put(
                url,
                json={
                    "value": value,
                    "expected_generation": raw_version,
                    "expected_catalog_digest": source.catalog_digest,
                },
            )
            assert response.is_success, response.text
            raw_version += 1
        previous = raw_version - 1
        assert (
            client.post(
                "/admin/config/export",
                json={
                    "generation": previous,
                    "admin_key": "wrong",
                },
            ).status_code
            == 403
        )
        bundle = export(client, previous)
        assert bundle["key"] != export(client, previous)["key"]
        assert "original-value" not in bundle["package"]
        summary = client.get(f"/admin/config/generations/{previous}/summary")
        assert summary.is_success and "orders.db" not in summary.text
        assert "model.invalid" not in summary.text and "secret_ref" not in summary.text

    target = prepare_test_kit(
        state_dir=tmp_path / "target", admin_key="target-admin", encryption_key="different-key"
    )
    with TestClient(
        target.create_app(), headers={"Authorization": "Bearer target-admin"}
    ) as client:
        client.portal.call(configure_strands_workspace, target, ScriptedStrandsModel())
        local_key = issue(client)
        active = target.runtime_config.config_generation
        client.portal.call(target.apatch_config, {"workspace": {"name": "Pending changes"}})
        draft = target.config.config_generation
        request = {**bundle, **edit(target)}
        preview = client.post("/admin/config/import/preview", json=request)
        assert preview.is_success, preview.text
        assert preview.json()["impact"]["retained_keys"] == 1
        assert "original-value" not in preview.text and "orders.db" not in preview.text
        assert "secret_ref" not in preview.text
        for invalid in [
            {"key": "wrong"},
            {"package": "AAAA" + bundle["package"][4:]},
            {"expected_generation": draft - 1},
        ]:
            assert client.post("/admin/config/import", json=request | invalid).is_error
        assert not target.repository.list_snapshots()
        assert target.config.config_generation == draft
        saved = client.post("/admin/config/import", json=request)
        assert saved.json() == {"saved_generation": draft + 1, "applied": False}
        assert [s.source_generation for s in target.repository.list_snapshots()] == [active]
        assert target.runtime_config.config_generation == active
        assert source.config.workspace.id != target.config.workspace.id
        assert target.repository.verify_admin_key("target-admin")
        assert not target.repository.verify_admin_key("source-admin")
        assert invoke(client, source_key).status_code == 401
        assert invoke(client, local_key).is_success
        secrets = target.storage.secrets
        provider = target.config.resources.model_providers[0]
        assert (
            provider.api_key_secret_ref
            != source.config.resources.model_providers[0].api_key_secret_ref
        )
        assert (
            client.portal.call(secrets.get_secret, provider.api_key_secret_ref) == "original-value"
        )
        [default, orders] = target.config.resources.databases
        assert default.use_agent_database
        database = client.portal.call(secrets.get_secret, orders.database_secret_ref)
        assert json.loads(database)["url"] == "sqlite:///orders.db"

        class CredentialAdapter(ScriptedModelAdapter):
            def build_strands(self, _provider, _model, *, api_key):
                assert api_key == "original-value"
                return self.model

        target.model_adapters.register(CredentialAdapter(ScriptedStrandsModel()))
        assert client.post("/admin/runtime/apply", json=edit(target)).is_success
        assert invoke(client, local_key).is_success
        assert len(target.runtime_config.orchestrations) == 4
        result = client.post(
            "/admin/config/import",
            json={
                **raw,
                **edit(target),
                "snapshot_before": False,
                "apply": True,
            },
        )
        assert result.json()["applied"]
        imported = target.raw_config.resources
        assert imported.plugins[0].config == {"custom": "kept"}
        assert (
            client.portal.call(secrets.get_secret, imported.mcp_servers[0].credential_secret_ref)
            == "docs-token"
        )
        assert (
            client.portal.call(secrets.get_secret, imported.remote_agents[0].credential_secret_ref)
            == "peer-token"
        )
        assert not target.config.resources.plugins
        assert len(target.repository.list_snapshots()) == 1


def test_deletion_and_restore_only_change_grants_on_publication(tmp_path):
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="source-admin")
    with TestClient(kit.create_app(), headers={"Authorization": "Bearer source-admin"}) as client:
        client.portal.call(configure_strands_workspace, kit, ScriptedStrandsModel())
        key = issue(client)
        assert invoke(client, key).is_success
        snapshot = client.portal.call(kit.acreate_config_snapshot)
        old_config = export(client, kit.config.config_generation)
        path = "/admin/endpoints/endpoint_agent"
        removed = client.delete(path, params=edit(kit))
        assert removed.is_success
        assert invoke(client, key).is_success
        deleted = export(client, kit.config.config_generation)
        applied = client.post(
            "/admin/config/import",
            json={
                **old_config,
                **edit(kit),
                "apply": True,
            },
        )
        assert applied.json()["applied"]
        assert invoke(client, key).is_success
        request = {**deleted, **edit(kit)}
        impact = client.post("/admin/config/import/preview", json=request).json()["impact"]
        assert impact["removed"][0]["keys"] == 1
        failed = client.post("/admin/config/import", json={**request, "apply": True})
        assert failed.status_code == 409
        assert kit.config.config_generation == request["expected_generation"]
        saved = client.post("/admin/config/import", json=request)
        assert saved.is_success and invoke(client, key).is_success
        restored = client.post("/admin/config/import", json={**old_config, **edit(kit)})
        assert restored.is_success
        issue(client, "remote_access")
        assert client.delete(path, params=edit(kit)).is_success
        stale = client.post(
            "/admin/runtime/apply",
            json={
                **edit(kit),
                "confirmation": impact["confirmation"],
            },
        )
        assert stale.status_code == 409 and invoke(client, key).is_success
        current = client.get(
            "/admin/runtime/apply-impact",
            params={
                "expected_generation": kit.config.config_generation,
            },
        ).json()
        assert current["removed"][0]["keys"] == 2
        assert client.post(
            "/admin/runtime/apply",
            json={
                **edit(kit),
                "confirmation": current["confirmation"],
            },
        ).is_success
        assert invoke(client, key).status_code == 401
        url = f"/admin/config/snapshots/{snapshot.version}"
        preview = client.get(url).json()
        assert [item["action"] for item in preview["impact"]["keys"]] == ["enable"]
        assert client.post(
            url + "/restore",
            json={**edit(kit), "confirm": True, "confirmation": preview["confirmation"]},
        ).is_success
        assert invoke(client, key).is_success
        keys = client.get(f"{path}/keys?include_inactive=true").json()["items"]
        assert {k["kind"]: k["status"] for k in keys} == {
            "agent_api": "active",
            "remote_access": "revoked",
        }


def test_retarget_requires_review_but_keeps_local_keys_and_id(tmp_path):
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="source-admin")
    with TestClient(kit.create_app(), headers={"Authorization": "Bearer source-admin"}) as client:
        client.portal.call(configure_strands_workspace, kit, ScriptedStrandsModel())
        key = issue(client)
        endpoints = kit.config.model_dump(mode="json")["endpoints"]
        endpoints[0]["target_ref"] = "agent_researcher"
        client.portal.call(kit.apatch_config, {"endpoints": endpoints})
        package = export(client, kit.config.config_generation)
        request = {**package, **edit(kit)}
        preview = client.post("/admin/config/import/preview", json=request).json()
        [change] = preview["impact"]["changed"]
        assert (change["before"], change["after"], change["keys"]) == (
            "coordinator",
            "researcher",
            1,
        )
        confirmation = preview["impact"]["confirmation"]
        applied = client.post(
            "/admin/config/import",
            json={
                **request,
                "apply": True,
                "confirmation": confirmation,
            },
        )
        assert applied.json()["applied"]
        assert kit.runtime_config.endpoints[0].target_ref == "agent_researcher"
        assert invoke(client, key).is_success


def test_history_includes_active_version_and_pages_older_drafts(tmp_path):
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="source-admin")
    with TestClient(kit.create_app(), headers={"Authorization": "Bearer source-admin"}) as client:
        for index in range(12):
            client.portal.call(kit.apatch_config, {"workspace": {"name": f"version {index}"}})
        path = "/admin/config/generations"
        versions = client.get(path).json()
        assert versions["active_generation"] == versions["items"][-1]["generation"] == 1
        assert len(versions["items"]) == 13
        assert client.post("/admin/runtime/apply", json=edit(kit)).is_success
        latest = client.get(path).json()
        assert len(latest["items"]) == 10 and latest["has_more"]
        older = client.get(path, params={"before": latest["items"][-1]["generation"]}).json()
        assert [item["generation"] for item in older["items"]] == [3, 2, 1]
        assert not older["has_more"]


def test_import_snapshot_is_atomic_and_apply_failure_keeps_previous_service(tmp_path, monkeypatch):
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="source-admin")
    with TestClient(kit.create_app(), headers={"Authorization": "Bearer source-admin"}) as client:
        empty = export(client, 1)
        client.portal.call(configure_strands_workspace, kit, ScriptedStrandsModel())
        key = issue(client)
        previous = kit.runtime_config.config_generation
        payload = {**empty, **edit(kit)}
        preview = client.post("/admin/config/import/preview", json=payload).json()
        payload.update({"apply": True, "confirmation": preview["impact"]["confirmation"]})

        def reject_write(*args):
            raise ConfigurationError("Failed to persist credentials")

        with monkeypatch.context() as failure:
            failure.setattr(kit.repository, "_write_secrets", reject_write)
            assert client.post("/admin/config/import", json=payload).status_code == 422
        assert not kit.repository.list_snapshots()
        assert kit.repository.generation_state().latest_generation == previous

        async def reject_activation(*args, **kwargs):
            raise ConfigurationError("Failed to initialize storage")

        monkeypatch.setattr(kit, "_prepare_runtime", reject_activation)
        response = client.post("/admin/config/import", json=payload)
        assert response.json() == {
            "saved_generation": previous + 1,
            "applied": False,
            "apply_error": "Failed to initialize storage",
        }
        assert kit.repository.generation_state().active_generation == previous
        assert invoke(client, key).is_success
