"""Regression coverage for published workspace snapshots and their authorization boundary."""

from __future__ import annotations

from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from meldfabric.config.schema import ControlConfigSnapshot
from meldfabric.config.sql_types import utc_now
from meldfabric.errors import ConfigurationError
from tests.support.strands_model import ScriptedStrandsModel
from tests.support.workspace import configure_strands_workspace, prepare_test_kit
from tests.test_config_transfer import edit, invoke, issue

PATH = "/admin/config/snapshots"
AUTH = {"Authorization": "Bearer source-admin"}


def preview(client, version="preview"):
    response = client.get(f"{PATH}/{version}")
    assert response.is_success, response.text
    assert "scrypt-v1:" not in response.text and "key_hash" not in response.text
    return response.json()


def restore(client, kit, version, **changes):
    payload = {
        **edit(kit),
        "confirmation": preview(client, version)["confirmation"],
        "confirm": True,
        **changes,
    }
    return client.post(f"{PATH}/{version}/restore", json=payload)


def test_snapshot_captures_published_state_and_ignores_draft_only_grants(tmp_path):
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="source-admin")
    with TestClient(kit.create_app(), headers=AUTH) as client:
        client.portal.call(configure_strands_workspace, kit, ScriptedStrandsModel())
        active = kit.runtime_config.config_generation
        endpoint = kit.config.endpoints[0].model_copy(update={"id": "new", "name": "draft"})
        client.portal.call(
            kit.apatch_config,
            {
                "workspace": {"name": "Draft"},
                "endpoints": [
                    item.model_dump(mode="json") for item in [*kit.config.endpoints, endpoint]
                ],
            },
        )
        assert client.post("/admin/endpoints/new/keys", json={}).is_success
        before = preview(client)
        assert before["summary"]["generation"] == active
        assert before["latest_generation"] == active + 1
        assert not before["grants"]
        key = issue(client)
        stale = client.post(PATH, json={"confirmation": before["confirmation"]})
        assert stale.status_code == 409
        assert not kit.repository.list_snapshots()
        fresh = preview(client)
        assert len(fresh["grants"]) == 1 and key not in str(fresh)
        snap = client.post(PATH, json={"confirmation": fresh["confirmation"]}).json()
        assert snap["source_generation"] == active
        assert kit.config.workspace.name == "Draft"
        assert invoke(client, key).is_success
        assert restore(client, kit, snap["version"]).is_success
        assert kit.config.workspace.name != "Draft"
        assert kit.runtime_config == kit.config
        assert kit.config.config_generation == active + 2
        assert [s.source_generation for s in kit.repository.list_snapshots()] == [active, active]
        assert invoke(client, key).is_success


def test_restored_secret_stays_pinned_across_edits_and_worker_sync(tmp_path):
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="source-admin")
    with TestClient(kit.create_app(), headers=AUTH) as client:
        client.portal.call(configure_strands_workspace, kit, ScriptedStrandsModel())
        for secret in ["first-key", "second-key"]:
            response = client.put(
                "/admin/resources/model-providers/provider_scripted/secret",
                json={**edit(kit), "value": secret},
            )
            assert response.is_success
            assert client.post("/admin/runtime/apply", json=edit(kit)).is_success
            client.portal.call(kit.acreate_config_snapshot)
        ref = kit.config.resources.model_providers[0].api_key_secret_ref
        later = kit.config.config_generation
        assert preview(client, 1)["impact"]["resources"]["model_providers"]["changed"] == [
            "Scripted"
        ]
        peer = prepare_test_kit(state_dir=tmp_path, admin_key="source-admin")
        peer.model_adapters.register(kit.model_adapters.get("scripted"))
        with TestClient(peer.create_app()) as other, kit.snapshots.pin_current() as pinned:
            assert restore(client, kit, 1, snapshot_before=False).is_success
            assert kit.config.config_generation == later + 1
            assert client.portal.call(kit.storage.current.secrets.get_secret, ref) == "first-key"
            reader = kit.storage.secrets_for(pinned.revision)
            assert client.portal.call(reader.get_secret, ref) == "second-key"
            other.portal.call(peer.asynchronize_configuration)
            assert peer.runtime_config.config_generation == later + 1
            assert other.portal.call(peer.storage.current.secrets.get_secret, ref) == "first-key"
            client.portal.call(kit.apatch_config, {"workspace": {"name": "Rename only"}})
            assert client.post("/admin/runtime/apply", json=edit(kit)).is_success
            assert client.portal.call(kit.storage.current.secrets.get_secret, ref) == "first-key"
            assert restore(client, kit, 2, snapshot_before=False).is_success
            assert client.portal.call(kit.storage.current.secrets.get_secret, ref) == "second-key"


def test_restore_checks_access_changes_and_respects_revocation_and_expiry(tmp_path, monkeypatch):
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="source-admin")
    with TestClient(kit.create_app(), headers=AUTH) as client:
        client.portal.call(configure_strands_workspace, kit, ScriptedStrandsModel())
        manual = issue(client, "remote_access")
        now = utc_now()
        expiring = client.post(
            "/admin/endpoints/endpoint_agent/keys",
            json={"expires_at": (now + timedelta(days=1)).isoformat()},
        ).json()
        snap = client.portal.call(kit.acreate_config_snapshot)
        reviewed = preview(client, snap.version)
        assert client.patch(
            "/admin/keys/" + manual.split("_")[2], json={"status": "revoked"}
        ).is_success
        assert client.patch("/admin/keys/" + expiring["id"], json={"status": "disabled"}).is_success
        later = issue(client)
        assert invoke(client, later).is_success
        assert restore(client, kit, 1, confirmation=reviewed["confirmation"]).status_code == 409
        assert len(kit.repository.list_snapshots()) == 1
        monkeypatch.setattr(
            "meldfabric.config.workspace_snapshots.utc_now", lambda: now + timedelta(days=2)
        )
        actions = {key["action"] for key in preview(client, 1)["impact"]["keys"]}
        assert actions == {"revoked", "expired", "disable"}
        assert restore(client, kit, 1).is_success
        assert invoke(client, later).status_code == 401
        keys = client.get("/admin/endpoints/endpoint_agent/keys?include_inactive=true").json()[
            "items"
        ]
        assert {key["id"]: key["status"] for key in keys} == {
            manual.split("_")[2]: "revoked",
            expiring["id"]: "disabled",
            later.split("_")[2]: "disabled",
        }


def test_restore_admin_key_is_opt_in_and_rollback_is_atomic(tmp_path, monkeypatch):
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="source-admin")
    with TestClient(kit.create_app(), headers=AUTH) as client:
        client.portal.call(kit.acreate_config_snapshot)
        admin = "replacement-local-admin"
        kit.repository.set_admin_key(current_key="source-admin", new_key=admin)
        client.headers["Authorization"] = "Bearer " + admin
        http = "/admin/system/startup-settings"
        assert client.patch(http, json={"patch": {"port": 9091}, "expected_revision": 1}).is_success
        settings = preview(client, 1)
        assert settings["impact"]["admin_changed"] and settings["impact"]["http_changed"]
        assert settings["http"]["port"] == 8000
        options = {
            "restore_admin": True,
            "current_admin_key": admin,
            "snapshot_admin_key": "source-admin",
        }
        for wrong in ("current_admin_key", "snapshot_admin_key"):
            assert restore(client, kit, 1, **(options | {wrong: "invalid"})).status_code == 422

        def fail(*args, **kwargs):
            raise ConfigurationError("Failed to write generation")

        with monkeypatch.context() as m:
            m.setattr(kit.repository, "_write_generation", fail)
            assert restore(client, kit, 1, **options).status_code == 422
        assert len(kit.repository.list_snapshots()) == 1
        assert kit.repository.generation_state().latest_generation == 1
        assert client.get(http).json()["values"]["port"] == 9091
        assert restore(client, kit, 1).is_success
        assert client.get(http).json()["values"]["port"] == 8000
        assert kit.repository.verify_admin_key(admin)
        result = restore(client, kit, 1, **options)
        assert result.json()["admin_restored"]
        assert client.get(PATH).status_code == 401
        assert client.get(PATH, headers=AUTH).is_success


def test_legacy_snapshot_keeps_existing_grants_and_startup_settings(tmp_path):
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="source-admin")
    with TestClient(kit.create_app(), headers=AUTH) as client:
        client.portal.call(configure_strands_workspace, kit, ScriptedStrandsModel())
        snap = client.portal.call(kit.acreate_config_snapshot)
        with Session(kit.repository.engine) as session, session.begin():
            session.get(ControlConfigSnapshot, snap.id).system_state = None
        key = issue(client)
        assert preview(client, 1)["legacy"]
        assert restore(client, kit, 1).is_success
        assert invoke(client, key).is_success
