from __future__ import annotations

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from meldfabric import register
from tests.support.workspace import prepare_test_kit
from tests.test_management_api import auth, catalog_digest, generation


def mutation(client: TestClient, resource: dict) -> dict:
    return {
        "resource": resource,
        "expected_generation": generation(client),
        "expected_catalog_digest": catalog_digest(client),
    }


@pytest.mark.parametrize(
    "resource, field, reason",
    [
        ({}, ["name"], "name: Field required"),
        ({"name": "   "}, ["name"], "name: name must not be blank"),
        (
            {
                "name": "客服",
                "prompt": {
                    "selected_version": "新 版本",
                    "versions": [{"version": "新 版本", "content": ""}],
                },
            },
            ["prompt", "versions", 0, "version"],
            "prompt.versions.0.version: Prompt version names cannot contain whitespace",
        ),
    ],
)
def test_entity_errors_include_field_and_reason_without_echoing_input(
    tmp_path, resource, field, reason
) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    with TestClient(kit.create_app()) as client:
        response = client.post("/admin/agents", headers=auth(), json=mutation(client, resource))
        assert response.status_code == 422
        error = response.json()["error"]
        assert error["code"] == "CONFIG_VALIDATION_FAILED"
        assert reason in error["message"]
        errors = error["details"]["errors"]
        assert field in [item["loc"] for item in errors]
        assert all(set(item) == {"type", "loc", "msg"} for item in errors)
        assert generation(client) == 1


@pytest.mark.parametrize(
    "path, resource, reason",
    [
        ("/admin/agents", {"name": "订单 审核"}, "Agent names already exist: 订单 审核"),
        (
            "/admin/resources/model_providers",
            {"name": "Example", "base_url": "https://example.invalid/v1"},
            "Names already exist in model_providers: Example",
        ),
    ],
)
def test_duplicate_name_message_names_the_collection_and_conflicting_name(
    tmp_path, path, resource, reason
) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    with TestClient(kit.create_app()) as client:
        created = client.post(path, headers=auth(), json=mutation(client, resource))
        assert created.status_code == 200, created.text
        duplicate = client.post(path, headers=auth(), json=mutation(client, resource))
        assert duplicate.status_code == 422
        error = duplicate.json()["error"]
        assert reason in error["message"]
        assert error["details"]["errors"][0]["type"] == "duplicate_name"


def test_registered_configuration_errors_include_all_field_reasons(tmp_path) -> None:
    class ChannelConfig(BaseModel):
        channel: str
        limit: int = Field(ge=1)

    @register.plugin(name="management_error_plugin", config_model=ChannelConfig)
    class ChannelPlugin:
        pass

    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    with TestClient(kit.create_app()) as client:
        response = client.post(
            "/admin/resources/plugins",
            headers=auth(),
            json=mutation(
                client,
                {
                    "name": "channel_plugin",
                    "kind": "registered",
                    "registration_id": ChannelPlugin.__meldfabric_registration__.id,
                    "config": {"limit": 0},
                },
            ),
        )
        assert response.status_code == 422
        error = response.json()["error"]
        assert "channel: Field required" in error["message"]
        assert "limit: Input should be greater than or equal to 1" in error["message"]
        assert len(error["details"]["errors"]) == 2


def test_database_option_validation_keeps_json_schema_reason(tmp_path) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    with TestClient(kit.create_app()) as client:
        response = client.post(
            "/admin/resources/databases",
            headers=auth(),
            json=mutation(
                client,
                {
                    "name": "sqlite",
                    "engine": "sqlite",
                    "url": "sqlite+aiosqlite:///example.db",
                    "options": {"pool_size": 0},
                },
            ),
        )
        assert response.status_code == 422
        assert "pool_size: 0 is less than the minimum of 1" in response.json()["error"]["message"]


def test_request_and_http_exceptions_share_error_envelope_and_keep_http_headers(tmp_path) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    app = kit.create_app()

    @app.get("/test-auth-error")
    def auth_error():
        raise HTTPException(
            401, detail="A credential is required", headers={"WWW-Authenticate": "Bearer"}
        )

    with TestClient(app) as client:
        invalid_request = client.post(
            "/admin/resources/model-providers/discover-preview",
            headers=auth(),
            json={"resource": {"name": "Example"}, "api_key": "do-not-echo-this-secret"},
        )
        assert invalid_request.status_code == 422
        error = invalid_request.json()["error"]
        assert error["code"] == "REQUEST_VALIDATION_FAILED"
        assert "resource.base_url: Field required" in error["message"]
        assert "do-not-echo-this-secret" not in invalid_request.text

        missing = client.get("/admin/static/not-found.js")
        assert missing.status_code == 404
        assert missing.json()["error"]["message"] == "Not Found"

        unauthorized = client.get("/admin/config")
        assert unauthorized.status_code == 401
        assert unauthorized.json()["error"]["message"] == "Admin unauthorized"

        explicit = client.get("/test-auth-error")
        assert explicit.json()["error"]["message"] == "A credential is required"
        assert explicit.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize(
    "failure, status, code, reason",
    [
        ("denied", 502, "MODEL_SERVICE_ERROR", "The token was rejected"),
        ("timeout", 504, "MODEL_TIMEOUT", "The model service request timed out"),
        ("connection", 502, "MODEL_SERVICE_ERROR", "Cannot connect to the model service"),
        ("invalid_json", 502, "MODEL_SERVICE_ERROR", "Invalid model configuration or response"),
    ],
)
def test_model_discovery_returns_readable_errors_without_credentials(
    tmp_path, monkeypatch, failure, status, code, reason
) -> None:
    api_key = "model-diagnostic-test-key"
    header = "private-header-value"

    def transport(request):
        if failure == "timeout":
            raise httpx.ReadTimeout("Timed out", request=request)
        if failure == "connection":
            raise httpx.ConnectError("Connection refused", request=request)
        if failure == "invalid_json":
            return httpx.Response(200, text="<html>Bad gateway</html>")
        return httpx.Response(
            401,
            json={"error": {"message": f"The token was rejected: {api_key}; {header}"}},
        )

    async_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: async_client(transport=httpx.MockTransport(transport), **kwargs),
    )
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    with TestClient(kit.create_app()) as client:
        response = client.post(
            "/admin/resources/model-providers/discover-preview",
            headers=auth(),
            json={
                "resource": {
                    "name": "Example",
                    "base_url": "https://model.invalid/v1",
                    "headers": {"X-Private": header},
                },
                "api_key": api_key,
            },
        )
        assert response.status_code == status
        error = response.json()["error"]
        assert error["code"] == code
        assert reason in error["message"]
        assert api_key not in response.text
        assert header not in response.text
