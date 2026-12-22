"""Service log behavior through real workspace, HTTP and Strands execution boundaries."""

from __future__ import annotations

import asyncio
import logging
import re
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from meldfabric import AgentKit
from tests.support.strands_model import ScriptedModelAdapter, ScriptedStrandsModel
from tests.support.workspace import configure_strands_workspace

ADMIN = {"Authorization": "Bearer private-admin-key"}


@pytest.mark.parametrize("debug", [False, True])
def test_workspace_logs_follow_state_directory_and_keep_secrets_out(
    tmp_path, monkeypatch, capsys, debug
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MELDFABRIC_ADMIN_KEY", raising=False)
    package = logging.getLogger("meldfabric")
    previous = package.level, package.propagate, package.handlers.copy()
    kit = AgentKit(debug=debug)
    with TestClient(kit.create_app()) as client:
        key = kit.admin_key
        assert key
        assert client.get("/admin/config?token=never-log-query").status_code == 401
        headers = {"Authorization": f"Bearer {key}"}
        bad = client.patch("/admin/config", headers=headers, json={"patch": "raw-bad-input"})
        assert bad.status_code == 422
        assert client.get("/admin/config", headers=headers).status_code == 200
    console = capsys.readouterr().err
    log = (tmp_path / ".meldfabric/log/meldfabric.log").read_text()
    assert console.count(key) == 1
    assert ("Worker ready" in console) == debug
    assert log.count("Worker ready") == log.count("Worker stopped") == 1
    assert "code=ADMIN_UNAUTHORIZED" in log
    assert "code=REQUEST_VALIDATION_FAILED" in log
    assert bad.headers["X-Request-ID"] in log
    assert key not in log
    assert "never-log-query" not in log + console
    assert "raw-bad-input" not in log + console
    assert (package.level, package.propagate, package.handlers) == previous


def test_successful_config_mutations_and_activation_are_distinct(tmp_path) -> None:
    kit = AgentKit(state_dir=tmp_path, debug=False)
    with TestClient(kit.create_app(admin_key="private-admin-key"), headers=ADMIN) as client:
        token = {"expected_catalog_digest": kit.catalog_digest, "expected_generation": 1}
        body = {"resource": {"name": "test_agent", "description": "internal-role"}, **token}
        response = client.post("/admin/agents", json=body)
        assert response.status_code == 200, response.text
        assert client.post("/admin/agents", json=body).status_code >= 400
        token["expected_generation"] = response.json()["config_generation"]
        assert client.post("/admin/runtime/apply", json=token).status_code == 200
    log = (tmp_path / "log/meldfabric.log").read_text()
    created = [line for line in log.splitlines() if 'Created "test_agent"' in line]
    assert len(created) == 1
    assert f"id={response.json()['id']}" in created[0]
    assert "saved=2 active=1" in created[0]
    assert "CONFIG_GENERATION_CONFLICT" in log
    assert "POST create_agent · 200" not in log
    assert log.index("Configuration published") < log.index("Runtime configuration activated")
    assert "internal-role" not in log
    assert "private-admin-key" not in log


def test_concurrent_streams_have_separate_logs_and_safe_errors(tmp_path, capsys) -> None:
    def respond(messages, _tools, _index):
        if "sensitive-failure" in str(messages):
            raise ValueError("provider-secret")
        return "private-response"

    kit = AgentKit(state_dir=tmp_path, debug=True)
    app = kit.create_app(admin_key="private-admin-key")
    asyncio.run(configure_strands_workspace(kit, ScriptedStrandsModel(respond)))
    with TestClient(app) as client:
        key = client.post("/admin/endpoints/endpoint_agent/keys", headers=ADMIN, json={}).json()[
            "value"
        ]

        def send(index):
            text = "sensitive-failure" if index else "private-prompt"
            return client.post(
                "/api/ag-ui",
                headers={"Authorization": f"Bearer {key}", "X-User-ID": "private-user"},
                json={
                    "threadId": f"private-thread-{index}",
                    "runId": f"run-{index}",
                    "messages": [{"id": "msg", "role": "user", "content": text}],
                },
            )

        with ThreadPoolExecutor(max_workers=2) as executor:
            success, failure = executor.map(send, [0, 1])
        assert success.status_code == failure.status_code == 200
        assert "RUN_FINISHED" in success.text
        assert "RUN_ERROR" in failure.text
    console = capsys.readouterr().err
    log = (tmp_path / "log/meldfabric.log").read_text()
    for index, response in enumerate([success, failure]):
        lines = [line for line in log.splitlines() if response.headers["X-Request-ID"] in line]
        assert any(
            'Run started · "agent_endpoint" → "coordinator"' in line
            and f"run_id=run-{index}" in line
            for line in lines
        )
        assert any(
            'Request started · "coordinator" → "Scripted/scripted-model"' in line
            and f"run_id=run-{index}" in line
            for line in lines
        )
        assert not any(f"run_id=run-{1 - index}" in line for line in lines)
    for status, run in (("completed", "run-0"), ("failed", "run-1")):
        results = [line for line in log.splitlines() if f"Run {status}" in line]
        assert len(results) == 1
        assert f"run_id={run}" in results[0] and "model_calls=1" in results[0]
    assert "error=ValueError" in log
    assert 'Request started · "coordinator" → "Scripted/scripted-model"' in console
    assert "at=meldfabric" not in console
    assert " at=" in log
    for secret in [key, "private-", "provider-secret", "sensitive-failure"]:
        assert secret not in log + console


def test_orchestration_logs_report_real_node_transitions(tmp_path) -> None:
    kit = AgentKit(state_dir=tmp_path)
    app = kit.create_app(admin_key="private-admin-key")
    asyncio.run(configure_strands_workspace(kit, ScriptedStrandsModel()))
    with TestClient(app) as client:
        for mode in ("agent_as_tool", "swarm", "graph", "workflow"):
            key = client.post(
                f"/admin/endpoints/endpoint_{mode}/keys", headers=ADMIN, json={}
            ).json()["value"]
            response = client.post(
                "/api/invoke",
                headers={"Authorization": f"Bearer {key}"},
                json={
                    "user_id": "private-user",
                    "thread_id": "private-thread",
                    "messages": [{"role": "user", "content": "private-question"}],
                },
            )
            assert response.status_code == 200, response.text
    log = (tmp_path / "log/meldfabric.log").read_text()
    assert log.count("Run completed") == 4
    graph = log.split("kind=graph", 1)[1].split("Run completed", 1)[0]
    assert graph.index('Node started "researcher"') < graph.index("Request completed")
    assert 'Node completed "researcher"' in graph
    assert 'Node handoff "researcher" → "writer"' in graph
    assert 'Node started "writer"' in graph
    assert "node_id=node_research" in graph and "node_id=node_write" in graph
    assert "model_calls=2" in log
    assert "[Workflow" in log and "[Swarm" in log and "[Graph" in log
    assert "private-" not in log


def test_provider_lifecycle_uses_names_and_safe_compact_terminal_output(tmp_path, capsys) -> None:
    kit = AgentKit(state_dir=tmp_path)
    kit.model_adapters.register(ScriptedModelAdapter(ScriptedStrandsModel()))
    with TestClient(kit.create_app(admin_key="private-admin-key"), headers=ADMIN) as client:
        base = "/admin/resources"

        def edit(method, path, **payload):
            response = client.request(
                method,
                base + path,
                json={
                    "expected_generation": kit.config.config_generation,
                    "expected_catalog_digest": kit.catalog_digest,
                    **payload,
                },
            )
            assert response.is_success, response.text
            return response.json()

        provider = {
            "name": "Test Cloud",
            "adapter": "scripted",
            "base_url": "https://private-url.invalid/v1",
            "headers": {"X-Private": "private-header"},
        }
        created = edit("POST", "/model_providers", resource=provider)
        provider_id = created["id"]
        preview = client.post(
            base + "/model-providers/discover-preview",
            json={
                "resource": {**provider, "id": provider_id},
            },
        )
        assert preview.is_success, preview.text
        prefix = f"/model-providers/{provider_id}"
        model = edit(
            "POST", prefix + "/models", models=[{"model_name": "scripted-model", "category": "llm"}]
        )["items"][0]
        for key in ("private-initial", "private-replaced"):
            updated = edit("PUT", prefix + "/secret", value=key)["resource"]
        edit("PUT", "/model_providers/" + provider_id, resource={**updated, "name": "New Cloud"})
        edit("PUT", "/models/" + model["id"], resource={**model, "temperature": 0.3})
        response = client.delete(
            base + "/models/" + model["id"],
            params={
                "expected_catalog_digest": kit.catalog_digest,
                "expected_generation": kit.config.config_generation,
            },
        )
        assert response.is_success
        workspace = kit.runtime_config.workspace.id
    output = capsys.readouterr()
    console = output.err
    log = (tmp_path / "log/meldfabric.log").read_text()
    for text in (console, log):
        assert 'Created "Test Cloud"' in text
        assert "Discovered 1 model" in text and 'from "Test Cloud"' in text
        assert text.count('"Test Cloud" · updated API key') == 2
        assert 'Registered "Test Cloud/scripted-model" (chat_completions)' in text
        assert 'Renamed "Test Cloud" → "New Cloud"' in text
        assert 'Renamed "Test Cloud/scripted-model" → "New Cloud/scripted-model"' in text
        assert "temperature default → 0.3" in text
        assert 'Deleted "New Cloud/scripted-model"' in text
        assert all(
            key not in text for key in ("private-", "secret_model_", "=-", "\x1b", "headers=")
        )
    assert f"[{workspace}]" in log and f"[{workspace[:11]}]" in console
    assert provider_id in log and provider_id not in console and provider_id[:17] in console
    assert "instance_id=" in log and "instance_id=" not in console
    assert "request_id=" in log and "request_id=" not in console
    assert re.search(
        r"^\[ws_\w+\] \[\d{4}-\d\d-\d\d [\d:.]+[+-]\d\d:\d\d\] \[INFO \] \[Provider", log, re.M
    )
    assert re.search(r"^\[ws_\w{8}\] \[\d\d:\d\d:\d\d\.\d{3}\] \[INFO \] \[Model", console, re.M)
    assert not output.out


def test_binding_edits_and_validation_failures_are_readable(tmp_path) -> None:
    kit = AgentKit(state_dir=tmp_path)
    with TestClient(kit.create_app(admin_key="private-admin-key"), headers=ADMIN) as client:

        def post(path, data):
            return client.post(
                path,
                json={
                    "resource": data,
                    "expected_generation": kit.config.config_generation,
                    "expected_catalog_digest": kit.catalog_digest,
                },
            )

        server = {"name": "Docs", "url": "https://private-host.invalid/mcp"}
        resource = post("/admin/resources/mcp_servers", server).json()
        agent = {"name": "Research Assistant"}
        created = post("/admin/agents", agent)
        assert created.is_success
        assert post("/admin/agents", agent).status_code == 422
        assert post("/admin/agents", {}).status_code == 422
        for bindings in ([{"mcp_ref": resource["id"]}], []):
            agent["mcp_bindings"] = bindings
            agent["prompt"] = {"versions": [{"version": "v1", "content": "private-prompt"}]}
            response = client.put(
                "/admin/agents/" + created.json()["id"],
                json={
                    "resource": agent,
                    "expected_generation": kit.config.config_generation,
                    "expected_catalog_digest": kit.catalog_digest,
                },
            )
            assert response.is_success, response.text
    content = (tmp_path / "log/meldfabric.log").read_text()
    assert '"Research Assistant" · ' in content
    assert 'attached MCP "Docs"' in content
    assert 'detached MCP "Docs"' in content
    assert 'updated system prompt (selected "v1")' in content
    assert "names already exist" in content.lower()
    assert "reason=name (missing)" in content
    assert "private-" not in content


def test_console_colors_and_untrusted_control_characters(tmp_path, monkeypatch) -> None:
    import io
    import sys

    from meldfabric.runtime.logging import log_event, workspace_logs

    class Terminal(io.StringIO):
        def isatty(self):
            return True

    monkeypatch.delenv("NO_COLOR", raising=False)
    stream = Terminal()
    monkeypatch.setattr(sys, "stderr", stream)
    kit = AgentKit(state_dir=tmp_path, debug=True)
    with workspace_logs(kit):
        log_event("Agent", "one\nline\x1b[2J", id="two\rparts")
    output = stream.getvalue()
    assert len(output.splitlines()) == 1
    assert "\x1b[32m[INFO ]" in output and "\x1b[2J" not in output
    log = (tmp_path / "log/meldfabric.log").read_text()
    assert "\x1b" not in log
    assert len(log.splitlines()) == 1
    assert r"one\nline\x1b[2J" in log and r"two\rparts" in log
