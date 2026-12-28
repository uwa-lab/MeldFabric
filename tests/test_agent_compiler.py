from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from meldfabric import AgentKit
from meldfabric.agents.types import NativeExecutionResult
from meldfabric.identity import ClaimedIdentityResolver
from meldfabric.storage.schema import AgentRunRecord
from tests.support.strands_model import ScriptedStrandsModel
from tests.support.workspace import configure_strands_workspace, prepare_test_kit


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "endpoint_id",
    [
        "endpoint_agent",
        "endpoint_agent_as_tool",
        "endpoint_swarm",
        "endpoint_graph",
        "endpoint_workflow",
    ],
)
async def test_all_native_executable_kinds_compile_and_invoke(
    tmp_path, endpoint_id: str, caplog
) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    await configure_strands_workspace(kit, ScriptedStrandsModel())
    await kit.storage.initialize(kit.runtime_config)
    await kit.persistence.initialize(kit.runtime_config)
    try:
        compiled = await kit.agent_runtime.compiled_endpoint(
            kit.runtime_config.config_generation,
            endpoint_id,
        )
        is_multiagent = endpoint_id in {"endpoint_swarm", "endpoint_graph", "endpoint_workflow"}
        for contents in (["hello"], ["earlier contents", "hello"]):
            caplog.clear()
            messages = [{"role": "user", "content": text} for text in contents]
            events = [
                event
                async for event in compiled.stream(
                    {"messages": messages},
                    user_id="user-one",
                    thread_id=f"thread-{endpoint_id}-{len(contents)}",
                )
            ]
            result = next(event for event in events if isinstance(event, NativeExecutionResult))
            assert result.output
            assert result.executable_id
            warnings = [record for record in caplog.records if "discarded" in record.getMessage()]
            assert len(warnings) == int(len(contents) > 1 and is_multiagent)
            assert "earlier contents" not in caplog.text
    finally:
        await kit.persistence.close()
        await kit.storage.close()


def test_http_request_uses_the_snapshot_on_which_it_was_authorized(tmp_path) -> None:
    class PublishingResolver(ClaimedIdentityResolver):
        async def resolve(self, request, *, claimed_user_id):
            disabled = kit.runtime_config.endpoints[0].model_dump(mode="json")
            disabled["enabled"] = False
            saved = await kit.apatch_config({"endpoints": [disabled]})
            await kit.aapply_latest_config(expected_generation=saved.config.config_generation)
            return await super().resolve(request, claimed_user_id=claimed_user_id)

    kit = AgentKit(state_dir=tmp_path, identity_resolver=PublishingResolver())
    app = kit.create_app(admin_key="test-admin-key")
    asyncio.run(
        configure_strands_workspace(kit, ScriptedStrandsModel(), include_orchestrations=False)
    )
    original = kit.runtime_config.config_generation
    with TestClient(app) as client:
        created = client.post(
            "/admin/endpoints/endpoint_agent/keys",
            json={},
            headers={"Authorization": "Bearer test-admin-key"},
        )
        assert created.status_code == 200, created.text
        headers = {"Authorization": f"Bearer {created.json()['value']}"}
        payload = {
            "user_id": "user-one",
            "thread_id": "thread-one",
            "messages": [{"role": "user", "content": "hello"}],
        }
        first = client.post("/api/invoke", json=payload, headers=headers)
        assert first.status_code == 200, first.text
        assert first.json()["config_generation"] == original
        assert client.post("/api/invoke", json=payload, headers=headers).status_code == 404


@pytest.mark.asyncio
async def test_endpoints_share_compiled_targets_and_keep_separate_sessions(tmp_path) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    await configure_strands_workspace(kit, ScriptedStrandsModel(), include_orchestrations=False)
    first = kit.runtime_config.endpoints[0].model_dump(mode="json")
    alias = {**first, "id": "endpoint_alias", "name": "Alias"}
    saved = await kit.apatch_config({"endpoints": [first, alias]})
    revision = saved.config.config_generation
    await kit.aapply_latest_config(expected_generation=revision)
    async with kit._runtime_lifespan():
        runtime = kit.agent_runtime
        compiled = await runtime.compiled_endpoint(revision, first["id"])
        assert await runtime.compiled_endpoint(revision, alias["id"]) is compiled
        repository = await kit.storage.control_repository(kit.runtime_config)
        for endpoint in (first, alias):
            await runtime.invoke(
                endpoint["id"],
                [{"role": "user", "content": "hello"}],
                user_id="user-one",
                thread_id="thread-one",
            )
        async with repository.database.session() as session:
            internal_threads = set(await session.scalars(select(AgentRunRecord.internal_thread_id)))
        assert len(internal_threads) == 2


@pytest.mark.asyncio
async def test_metrics_are_structured_in_execution_result(tmp_path) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    await configure_strands_workspace(kit, ScriptedStrandsModel(), include_orchestrations=False)
    await kit.storage.initialize(kit.runtime_config)
    await kit.persistence.initialize(kit.runtime_config)
    try:
        result, _revision, _run_id = await kit.agent_runtime.invoke(
            "endpoint_agent",
            [{"role": "user", "content": "hello"}],
            user_id="user-one",
            thread_id="thread-one",
        )
    finally:
        await kit.persistence.close()
        await kit.storage.close()
    assert isinstance(result["metrics"], dict)
