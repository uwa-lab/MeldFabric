from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from tests.support.strands_model import ScriptedStrandsModel
from tests.support.workspace import configure_strands_workspace, prepare_test_kit

ADMIN = {"Authorization": "Bearer test-admin-key"}
STARTUP = "/admin/system/startup-settings"


def test_startup_overrides_lock_only_submitted_code_fields(tmp_path, monkeypatch) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    launches = []
    monkeypatch.setattr("uvicorn.run", lambda app, **options: launches.append((app, options)))
    kit.run(port=9000)
    app, options = launches.pop()
    assert options == {"access_log": False, "log_config": None, "host": "127.0.0.1", "port": 9000}

    with TestClient(app) as client:
        before = client.get(STARTUP, headers=ADMIN).json()
        assert before == {
            "values": {
                "host": "127.0.0.1",
                "port": 9000,
                "workers": 1,
                "management_path": "/admin",
            },
            "locked_fields": ["port"],
            "revision": 1,
            "restart_required": False,
        }
        locked = client.patch(
            STARTUP,
            headers=ADMIN,
            json={"patch": {"port": 9000, "host": "0.0.0.0"}, "expected_revision": 1},
        )
        assert locked.status_code == 409
        assert locked.json()["error"]["details"] == {"fields": ["port"]}
        assert client.get(STARTUP, headers=ADMIN).json() == before

        invalid = client.patch(
            STARTUP,
            headers=ADMIN,
            json={"patch": {"management_path": "/api"}, "expected_revision": 1},
        )
        assert invalid.status_code == 422
        saved = client.patch(
            STARTUP,
            headers=ADMIN,
            json={"patch": {"host": "0.0.0.0", "management_path": "/ops"}, "expected_revision": 1},
        )
        assert saved.status_code == 200
        assert saved.json()["values"]["host"] == "0.0.0.0"
        assert saved.json()["restart_required"] is True
        assert client.get("/admin/config", headers=ADMIN).json()["config_generation"] == 1
        assert client.get("/ops/config", headers=ADMIN).status_code == 404
        stale = client.patch(
            STARTUP, headers=ADMIN, json={"patch": {"workers": 3}, "expected_revision": 1}
        )
        assert stale.status_code == 409
        assert stale.json()["error"]["code"] == "STARTUP_SETTINGS_CONFLICT"

    kit.run()
    app, options = launches.pop()
    assert options == {"access_log": False, "log_config": None, "host": "0.0.0.0", "port": 8000}
    with TestClient(app) as restarted:
        status = restarted.get("/ops/system/startup-settings", headers=ADMIN).json()
        assert status["locked_fields"] == []
        assert status["values"]["port"] == 8000
        assert status["restart_required"] is False
        result = restarted.patch(
            "/ops/system/startup-settings",
            headers=ADMIN,
            json={"patch": {"port": 8001}, "expected_revision": status["revision"]},
        )
        assert result.status_code == 200

    with pytest.raises(ValidationError):
        kit.run(port=0)


def test_disabling_management_preserves_agent_http_invocation(tmp_path, monkeypatch) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    asyncio.run(
        configure_strands_workspace(kit, ScriptedStrandsModel(), include_orchestrations=False)
    )
    applications = []
    monkeypatch.setattr("uvicorn.run", lambda app, **_options: applications.append(app))
    kit.run(management_path="/ops")
    with TestClient(applications.pop()) as client:
        key = client.post(
            "/ops/endpoints/endpoint_agent/keys", headers=ADMIN, json={"kind": "agent_api"}
        ).json()["value"]
        assert client.post("/ops/runtime/management/disable", headers=ADMIN).status_code == 200
        for path in ("/ops/ui", "/ops/config", "/ops/static/asset.js", "/admin/config"):
            response = client.get(path, headers=ADMIN)
            assert response.status_code == 404
            assert response.json()["error"]["code"] == "MANAGEMENT_DISABLED"
        assert client.get("/health/live").status_code == 200
        paths = client.get("/openapi.json").json()["paths"]
        assert "/api/invoke" in paths
        assert "/admin/config" not in paths
        response = client.post(
            "/api/invoke",
            headers={"Authorization": f"Bearer {key}", "X-User-ID": "user-one"},
            json={"thread_id": "one", "messages": [{"role": "user", "content": "hello"}]},
        )
        assert response.status_code == 200
        assert response.json()["status"] == "completed"

    kit.run(management_enabled=False)
    with TestClient(applications.pop()) as disabled:
        assert disabled.get("/admin/config", headers=ADMIN).status_code == 404
    kit.run()
    with TestClient(applications.pop()) as restarted:
        assert restarted.get("/admin/config", headers=ADMIN).status_code == 200
