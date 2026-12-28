"""Exercise real Strands snapshots and failure boundaries with deterministic tool calls."""

from __future__ import annotations

import pytest
from strands.hooks import BeforeToolCallEvent
from strands.interventions import Confirm

from meldfabric import register
from meldfabric.agents.types import NativeExecutionResult
from meldfabric.config.models import (
    InterventionBinding,
    OrchestrationSessionConfig,
    RegisteredInterventionResource,
    SessionManagerConfig,
    ToolBinding,
)
from meldfabric.errors import (
    AgentRunError,
    InterruptResumeError,
    InterruptStateError,
    RunCancelledError,
)
from tests.support.strands_model import ScriptedStrandsModel
from tests.support.workspace import configure_strands_workspace, prepare_test_kit


async def approval_kit(tmp_path, *, session=True):
    calls = []

    @register.tool(id="record_once", name="record_once")
    def record_once(value: str) -> str:
        """Record an approved entry."""
        calls.append(value)
        return value

    @register.intervention(id="approve_once", name="approve_once")
    def approval(event: BeforeToolCallEvent):
        return Confirm(prompt="Allow this tool?")

    def respond(messages, tools, index):
        if index == 1:
            return {"tool": {"name": "record_once", "input": {"value": "approved"}}}
        return "done"

    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    workspace = await configure_strands_workspace(kit, ScriptedStrandsModel(respond))
    policy = RegisteredInterventionResource(name="approval", registration_id="approve_once")
    reference = kit.config.default_database_ref
    for agent in workspace["agents"][:2]:
        agent.tool_bindings = [ToolBinding(tool_ref="record_once")]
        agent.intervention_bindings = [InterventionBinding(intervention_ref=policy.id)]
        if session:
            agent.session_manager = SessionManagerConfig(database_ref=reference)
    for orchestration in workspace["orchestrations"]:
        if session and orchestration.kind in {"graph", "swarm"}:
            orchestration.session_manager = OrchestrationSessionConfig(database_ref=reference)
    loaded = await kit.apatch_config(
        {
            "resources": {"interventions": [policy.model_dump(mode="json")]},
            "agents": [agent.model_dump(mode="json") for agent in workspace["agents"]],
            "orchestrations": [
                item.model_dump(mode="json") for item in workspace["orchestrations"]
            ],
        }
    )
    await kit.aapply_latest_config(expected_generation=loaded.config.config_generation)
    return kit, calls


MESSAGE = [{"role": "user", "content": "record a note"}]
IDENTITY = {"user_id": "alice", "thread_id": "thread"}


@pytest.mark.asyncio
async def test_custom_confirm_without_session_never_leaves_a_pending_run(tmp_path):
    kit, calls = await approval_kit(tmp_path, session=False)
    runtime = kit.agent_runtime
    async with kit._runtime_lifespan():
        with pytest.raises(AgentRunError, match="session storage"):
            await runtime.invoke("endpoint_agent", MESSAGE, **IDENTITY)
        assert await runtime.pending_run(endpoint_id="endpoint_agent", **IDENTITY) is None
        assert not calls


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["agent", "agent_as_tool", "graph", "swarm", "lost_session"])
async def test_resume_checks_the_persisted_interrupt_before_executing_tools(tmp_path, kind):
    kit, calls = await approval_kit(tmp_path)
    runtime = kit.agent_runtime
    endpoint = "endpoint_agent" if kind == "lost_session" else f"endpoint_{kind}"
    scope = dict(endpoint_id=endpoint, **IDENTITY)
    async with kit._runtime_lifespan():
        result, revision, _ = await runtime.invoke(endpoint, MESSAGE, **IDENTITY)
        assert result["interrupts"] and not calls
        with pytest.raises(InterruptResumeError):
            await runtime.prepare_stream(
                **scope, entries=[{"interrupt_id": "wrong", "payload": True}]
            )
        reply = [{"interrupt_id": result["interrupts"][0]["id"], "payload": True}]
        if kind == "lost_session":
            await kit.persistence.current.strands_storages[kit.config.default_database_ref].clear()
        elif kind == "agent":
            loaded = await kit.apatch_config({"workspace": {"name": "After pause"}})
            await kit.aapply_latest_config(expected_generation=loaded.config.config_generation)
            assert revision not in kit.snapshots.active_revisions()

        resume = await runtime.prepare_stream(**scope, entries=reply)
        assert resume.paused.config_generation == revision

        async def continue_run():
            return [
                item
                async for item in runtime.stream(
                    endpoint, {}, run_id="resume", resume=resume, **IDENTITY
                )
                if isinstance(item, NativeExecutionResult)
            ]

        if kind == "lost_session":
            with pytest.raises(InterruptStateError):
                await continue_run()
            assert not calls
        else:
            (terminal,) = await continue_run()
            assert not terminal.interrupts and calls == ["approved"]
        assert await runtime.pending_run(**scope) is None
        assert kit.snapshots.active_revisions() == (kit.snapshots.current.revision,)


@pytest.mark.asyncio
async def test_orphaned_native_interrupt_cannot_execute_after_cancel(tmp_path, monkeypatch):
    kit, calls = await approval_kit(tmp_path)
    runtime = kit.agent_runtime
    endpoint = "endpoint_agent"
    async with kit._runtime_lifespan():
        repository = kit.storage.system
        finish = repository.finish_agent_run

        async def cancel_before_commit(record_id, **kwargs):
            assert kwargs["status"] == "interrupted"
            await runtime.cancel_run(kwargs["lease"].run_id, endpoint_id=endpoint, **IDENTITY)
            return await finish(record_id, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(repository, "finish_agent_run", cancel_before_commit)
            with pytest.raises(RunCancelledError):
                await runtime.invoke(endpoint, MESSAGE, **IDENTITY)
        assert await runtime.pending_run(endpoint_id=endpoint, **IDENTITY) is None
        with pytest.raises(InterruptStateError):
            await runtime.invoke(endpoint, MESSAGE, **IDENTITY)
        result, _, _ = await runtime.invoke(endpoint, MESSAGE, **IDENTITY)
        assert result["output"].strip() == "done"
        assert not calls
