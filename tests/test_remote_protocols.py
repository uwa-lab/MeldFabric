from __future__ import annotations

import asyncio
import json
from contextlib import AsyncExitStack

import httpx
import pytest
from a2a.types import DataPart, Part, TaskState
from strands import Agent
from strands.multiagent.a2a import A2AServer
from strands.session import SnapshotSessionManager

from meldfabric import register
from meldfabric.config.models import (
    GraphEdge,
    GraphNode,
    GraphOrchestration,
    HumanInTheLoopInterventionResource,
    InterventionBinding,
    PublishedEndpoint,
    RemoteAgent,
    RemoteToolBinding,
    SessionManagerConfig,
    ToolBinding,
)
from meldfabric.domain import InteractionPolicy, SessionPolicy
from meldfabric.errors import RemoteAgentUnreachableError, RemoteTaskFailedError
from meldfabric.remote import A2ARemoteClient
from tests.support.server import live_service
from tests.support.strands_model import ScriptedModelAdapter, ScriptedStrandsModel
from tests.support.workspace import configure_strands_workspace, prepare_test_kit


@pytest.mark.asyncio
async def test_client_interoperates_with_unmodified_strands_a2a_server() -> None:
    model = ScriptedStrandsModel()
    agent = Agent(
        model=model, name="test-peer", description="Native Strands peer", callback_handler=None
    )
    try:
        app = A2AServer(
            agent=agent, http_url="http://strands.test", enable_a2a_compliant_streaming=True
        ).to_fastapi_app()
        client = A2ARemoteClient("http://strands.test", transport=httpx.ASGITransport(app=app))
        first = await client.invoke("first turn")
        second = await client.invoke("second turn", context_id=first.context_id)
        assert first.context_id and second.context_id == first.context_id
        assert first.task_id != second.task_id
        assert first.text == second.text == "scripted response"
        assert any(
            message["content"] == [{"text": "first turn"}]
            for message in model.calls[-1]["messages"]
        )
    finally:
        await agent.shutdown_async()


@pytest.mark.asyncio
async def test_native_a2a_card_and_invocation_are_end_to_end(tmp_path) -> None:
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    await configure_strands_workspace(kit, ScriptedStrandsModel(), include_orchestrations=False)
    app = kit.create_app()
    async with app.router.lifespan_context(app):
        repository = await kit.storage.require_secrets(kit.runtime_config)
        key = await repository.create_inbound_key(
            kind="remote_access",
            agent_id="endpoint_agent",
            scopes=["discover", "invoke"],
        )
        transport = httpx.ASGITransport(app=app)
        client = A2ARemoteClient(
            "http://testserver/a2a/endpoint_agent/.well-known/agent-card.json",
            key.value,
            transport=transport,
        )
        descriptor = await client.discover()
        first = await client.invoke("hello over A2A")
        second = await client.invoke("continue", context_id=first.context_id)
        assert descriptor.protocol_version == "0.3.0"
        assert descriptor.auth_options[0].kind == "bearer"
        assert first.context_id and second.context_id == first.context_id
        assert first.task_id and second.task_id != first.task_id
        assert first.text == second.text == "scripted response"
        async with httpx.AsyncClient(transport=transport, base_url="https://public.test") as http:
            response = await http.get(
                "/a2a/endpoint_agent/.well-known/agent-card.json",
                headers={"Authorization": f"Bearer {key.value}"},
            )
            assert response.json()["url"] == "https://public.test/a2a/endpoint_agent/"
        await repository.set_key_status(key.id, "revoked")
        with pytest.raises(RemoteAgentUnreachableError):
            await client.invoke("revoked", context_id=first.context_id)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "action", ["resume", "cancel", "parallel_resume", "cancel_running", "cancel_running_local"]
)
async def test_native_a2a_interrupt_lifecycle(tmp_path, action, monkeypatch) -> None:
    calls = []
    started, release = asyncio.Event(), asyncio.Event()
    cancel_running = action.startswith("cancel_running")

    @register.tool(id="tool_a2a_approval_echo", name="approval_echo")
    def approval_echo(value: str) -> str:
        """Echo an approved value."""
        calls.append(value)
        return value

    def respond(messages, _tools, _index):
        if {"text": "new message"} in messages[-1]["content"]:
            if cancel_running:
                assert any(
                    part.get("toolResult", {}).get("status") == "success"
                    for message in messages
                    for part in message["content"]
                )
            return "continued on the original context"
        if any("toolResult" in part for part in messages[-1]["content"]):
            return "completed after approval"
        return {"tool": {"name": "approval_echo", "input": {"value": "approved"}}}

    class ApprovalModel(ScriptedStrandsModel):
        async def stream(self, messages, *args, **kwargs):
            if action in {"parallel_resume", "cancel_running_local"} and any(
                "toolResult" in part for part in messages[-1]["content"]
            ):
                started.set()
                await release.wait()
            async for event in super().stream(messages, *args, **kwargs):
                yield event

    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    workspace = await configure_strands_workspace(
        kit, ApprovalModel(respond), include_orchestrations=False
    )
    intervention = HumanInTheLoopInterventionResource(name="approval")
    agent = workspace["agents"][0]
    agent.session_manager = SessionManagerConfig(database_ref=kit.config.default_database_ref)
    agent.tool_bindings = [ToolBinding(tool_ref="tool_a2a_approval_echo")]
    agent.intervention_bindings = [InterventionBinding(intervention_ref=intervention.id)]
    loaded = await kit.apatch_config(
        {
            "resources": {"interventions": [intervention.model_dump(mode="json")]},
            "agents": [item.model_dump(mode="json") for item in workspace["agents"]],
        }
    )
    await kit.aapply_latest_config(expected_generation=loaded.config.config_generation)
    app = kit.create_app()
    other = prepare_test_kit(state_dir=tmp_path)
    other.model_adapters.register(ScriptedModelAdapter(ApprovalModel(respond)))
    other_app = other.create_app()
    async with AsyncExitStack() as stack:
        await stack.enter_async_context(app.router.lifespan_context(app))
        await stack.enter_async_context(other_app.router.lifespan_context(other_app))
        repository = await kit.storage.require_secrets(kit.runtime_config)
        key = await repository.create_inbound_key(
            kind="remote_access",
            agent_id="endpoint_agent",
            scopes=["discover", "invoke"],
        )
        client = A2ARemoteClient(
            "http://testserver",
            key.value,
            transport=httpx.ASGITransport(app=app),
        )
        other_client = A2ARemoteClient(
            "http://testserver", key.value, transport=httpx.ASGITransport(app=other_app)
        )
        pending = await client.invoke("run the approved tool")
        assert pending.input_required and pending.task_id and pending.context_id
        assert len(pending.interrupts) == 1
        assert calls == []

        if action == "cancel_running":
            # Cancel after the tool ran but before Strands replaced its approval snapshot.
            save = SnapshotSessionManager.save_snapshot

            async def pause_save(manager, agent, *, is_latest):
                if not started.is_set():
                    started.set()
                    await release.wait()
                return await save(manager, agent, is_latest=is_latest)

            monkeypatch.setattr(SnapshotSessionManager, "save_snapshot", pause_save)

        async def resume(selected):
            return await selected.send(
                task_id=pending.task_id,
                context_id=None if action == "resume" else pending.context_id,
                parts=[
                    Part(
                        root=DataPart(
                            data={
                                "interruptResponse": {
                                    "interruptId": pending.interrupts[0]["id"],
                                    "response": True,
                                }
                            }
                        )
                    )
                ],
            )

        if action == "cancel":
            await other_client.cancel(task_id=pending.task_id)
            assert (await client.get_task(pending.task_id)).status.state == TaskState.canceled
            assert not calls
        else:
            execution_client = client if action == "cancel_running_local" else other_client
            attempt = asyncio.create_task(resume(execution_client))
            observer = None
            if action == "parallel_resume" or cancel_running:
                try:
                    async with asyncio.timeout(5):
                        await started.wait()
                        if action == "parallel_resume":
                            with pytest.raises(RemoteAgentUnreachableError):
                                await resume(client)
                            state = (await client.get_task(pending.task_id)).status.state
                            assert state == TaskState.working
                            received = asyncio.Event()

                            async def observe(scope, receive, send):
                                async def observed_send(event):
                                    if event.get("type") == "http.response.body" and event.get(
                                        "body"
                                    ):
                                        received.set()
                                    await send(event)

                                await app(scope, receive, observed_send)

                            async def follow():
                                async with httpx.AsyncClient(
                                    transport=httpx.ASGITransport(app=observe),
                                    base_url="http://testserver",
                                ) as http:
                                    return await http.post(
                                        "/a2a/endpoint_agent/",
                                        headers={"Authorization": f"Bearer {key.value}"},
                                        json={
                                            "jsonrpc": "2.0",
                                            "id": "observer",
                                            "method": "tasks/resubscribe",
                                            "params": {"id": pending.task_id},
                                        },
                                    )

                            observer = asyncio.create_task(follow())
                            await received.wait()
                        else:
                            await client.cancel(task_id=pending.task_id)
                            with pytest.raises(RemoteTaskFailedError, match="canceled"):
                                await attempt
                finally:
                    release.set()
            if cancel_running:
                assert (await client.get_task(pending.task_id)).status.state == TaskState.canceled
            else:
                resumed = await attempt
                assert (
                    resumed.task_id == pending.task_id and resumed.context_id == pending.context_id
                )
                assert resumed.text == "completed after approval"
                assert calls == ["approved"]
                if observer is not None:
                    observed = await asyncio.wait_for(observer, timeout=5)
                    events = [
                        json.loads(line.removeprefix("data: "))["result"]
                        for line in observed.text.splitlines()
                        if line.startswith("data: ")
                    ]
                    assert events[0]["status"]["state"] == "working"
                    assert events[-1]["status"]["state"] == "completed"
                    assert events[-1]["final"]

        continued = await client.invoke("new message", context_id=pending.context_id)
        assert continued.text == "continued on the original context"
        assert calls == ([] if action == "cancel" else ["approved"])


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", ["per_user", "abandon"])
async def test_delegated_a2a_context_lifecycle(tmp_path, scenario) -> None:
    address = "https://peer.test"
    calls = []
    entered, release = asyncio.Event(), asyncio.Event()

    async def peer(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "name": "peer",
                    "description": "Remote collaborator",
                    "url": address,
                    "version": "1",
                    "protocolVersion": "0.3.0",
                    "capabilities": {},
                    "skills": [],
                    "defaultInputModes": ["text/plain"],
                    "defaultOutputModes": ["text/plain"],
                },
            )
        rpc = json.loads(request.content)
        context_id = rpc["params"].get("message", {}).get("contextId")
        calls.append((rpc["method"], context_id))
        if scenario == "per_user" and len(calls) == 1:
            entered.set()
            await release.wait()
        state = "completed"
        if rpc["method"] == "tasks/cancel":
            state = "canceled"
        elif scenario == "abandon" and len(calls) == 1:
            state = "input-required"
        result = {
            "kind": "task",
            "id": "peer-task",
            "contextId": "peer-context",
            "status": {"state": state},
        }
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": rpc["id"], "result": result})

    def respond(messages, _tools, _index):
        if any("toolResult" in part for part in messages[-1]["content"]):
            return "delegation finished"
        return {"tool": {"name": "remote_peer", "input": {"request": "delegate"}}}

    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    workspace = await configure_strands_workspace(
        kit, ScriptedStrandsModel(respond), include_orchestrations=False
    )
    remote = RemoteAgent(
        id="remote_peer", name="remote_peer", base_url=address, auth={"kind": "none"}
    )
    agent = workspace["agents"][0]
    agent.session_manager = SessionManagerConfig(database_ref=kit.config.default_database_ref)
    agent.remote_tool_bindings = [
        RemoteToolBinding(
            remote_agent_ref=remote.id,
            session_policy=SessionPolicy.PER_USER,
            interaction_policy=(
                InteractionPolicy.FAIL
                if scenario == "per_user"
                else InteractionPolicy.BUBBLE_TO_PARENT
            ),
        )
    ]
    loaded = await kit.apatch_config(
        {
            "resources": {"remote_agents": [remote.model_dump(mode="json")]},
            "agents": [item.model_dump(mode="json") for item in workspace["agents"]],
        }
    )
    await kit.aapply_latest_config(expected_generation=loaded.config.config_generation)
    kit.remote_agents._client_factory = lambda *_: A2ARemoteClient(
        address, transport=httpx.MockTransport(peer)
    )
    runtime = kit.agent_runtime

    async def invoke(thread_id: str):
        return await runtime.invoke(
            "endpoint_agent",
            [{"role": "user", "content": "use remote tool"}],
            user_id="same-user",
            thread_id=thread_id,
        )

    app = kit.create_app()
    async with app.router.lifespan_context(app), asyncio.timeout(10):
        if scenario == "per_user":
            running = asyncio.create_task(invoke("thread-one"))
            try:
                await entered.wait()
                await invoke("thread-two")
                assert calls == [("message/send", None)]
            finally:
                release.set()
                await running
            await invoke("thread-two")
            assert calls == [("message/send", None), ("message/send", "peer-context")]
        else:
            result, _, run_id = await invoke("thread-one")
            assert result["interrupts"]
            await runtime.abandon_interrupted_run(
                run_id, endpoint_id="endpoint_agent", user_id="same-user", thread_id="thread-one"
            )
            result, _, _ = await invoke("thread-one")
            assert not result["interrupts"]
            assert calls == [
                ("message/send", None),
                ("tasks/cancel", None),
                ("message/send", "peer-context"),
            ]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["graph", "tool"])
async def test_meldfabric_instances_call_each_other(tmp_path, mode) -> None:
    remote_model = ScriptedStrandsModel(lambda *_args: "remote graph response")
    remote = prepare_test_kit(state_dir=tmp_path / "remote", admin_key="remote-admin-key")
    with live_service(remote, remote_model, include_orchestrations=False) as base_url:
        async with httpx.AsyncClient(base_url=base_url, timeout=10) as remote_http:
            assert (await remote_http.get("/health/live")).status_code == 200
            key_response = await remote_http.post(
                "/admin/endpoints/endpoint_agent/keys",
                headers={"Authorization": "Bearer remote-admin-key"},
                json={"kind": "remote_access"},
            )
            assert key_response.status_code == 200, key_response.text
            remote_key = key_response.json()["value"]

        def parent_response(messages, _tools, _index):
            if mode == "graph":
                return "local graph response"
            if any("toolResult" in part for part in messages[-1]["content"]):
                return "remote tool returned"
            return {"tool": {"name": "graph_peer", "input": {"request": "run remotely"}}}

        parent = prepare_test_kit(state_dir=tmp_path / "parent", admin_key="parent-admin-key")
        workspace = await configure_strands_workspace(
            parent,
            ScriptedStrandsModel(parent_response),
            include_orchestrations=False,
        )
        local_agent = workspace["agents"][0]
        remote_resource = RemoteAgent(
            id="remote_graph_peer",
            name="远程 协作助手",
            base_url=f"{base_url}/a2a/endpoint_agent/.well-known/agent-card.json",
        )
        graph = GraphOrchestration(
            id="orch_remote_graph",
            name="remote_graph",
            nodes=[
                GraphNode(id="node_local", target_ref=local_agent.id),
                GraphNode(
                    id="node_remote",
                    target_type="remote_agent",
                    target_ref=remote_resource.id,
                ),
            ],
            edges=[GraphEdge(source="node_local", target="node_remote")],
            entry_points=["node_local"],
        )
        endpoint = PublishedEndpoint(
            id="endpoint_remote_graph",
            name="remote_graph_api",
            target_type="orchestration" if mode == "graph" else "agent",
            target_ref=graph.id if mode == "graph" else local_agent.id,
            protocols=["rest"],
        )
        if mode == "tool":
            local_agent.remote_tool_bindings = [
                RemoteToolBinding(remote_agent_ref=remote_resource.id, name="graph_peer")
            ]
        loaded = await parent.apatch_config(
            {
                "resources": {"remote_agents": [remote_resource.model_dump(mode="json")]},
                "agents": [item.model_dump(mode="json") for item in workspace["agents"]],
                "orchestrations": [graph.model_dump(mode="json")] if mode == "graph" else [],
                "endpoints": [
                    *[item.model_dump(mode="json") for item in parent.config.endpoints],
                    endpoint.model_dump(mode="json"),
                ],
            }
        )
        await parent.aapply_latest_config(expected_generation=loaded.config.config_generation)
        parent_app = parent.create_app()
        async with parent_app.router.lifespan_context(parent_app):
            parent_http = httpx.AsyncClient(
                transport=httpx.ASGITransport(app=parent_app),
                base_url="http://parent.test",
            )
            async with parent_http:
                admin = {"Authorization": "Bearer parent-admin-key"}
                catalog_digest = (
                    await parent_http.get("/admin/runtime/capabilities", headers=admin)
                ).json()["code_catalog_digest"]
                saved = await parent_http.put(
                    f"/admin/resources/remote_agents/{remote_resource.id}/secret",
                    headers=admin,
                    json={
                        "value": remote_key,
                        "expected_catalog_digest": catalog_digest,
                    },
                )
                assert saved.status_code == 200, saved.text
                applied = await parent_http.post(
                    "/admin/runtime/apply",
                    headers=admin,
                    json={
                        "expected_generation": saved.json()["config_generation"],
                        "expected_catalog_digest": catalog_digest,
                    },
                )
                assert applied.status_code == 200, applied.text
                created = await parent_http.post(
                    f"/admin/endpoints/{endpoint.id}/keys",
                    headers=admin,
                    json={"kind": "agent_api"},
                )
                assert created.status_code == 200, created.text
                invoked = await parent_http.post(
                    "/api/invoke",
                    headers={"Authorization": f"Bearer {created.json()['value']}"},
                    json={
                        "messages": [{"role": "user", "content": "run the graph"}],
                        "user_id": "graph-user",
                        "thread_id": "graph-thread",
                    },
                )
                assert invoked.status_code == 200, invoked.text
                if mode == "graph":
                    assert "remote graph response" in invoked.text
                else:
                    assert "remote tool returned" in invoked.text
                    assert "remote graph response" in invoked.text
                    topology = await parent_http.get(
                        f"/admin/agents/{local_agent.id}/remote-topology", headers=admin
                    )
                    assert [item["name"] for item in topology.json()["bindings"]] == [
                        "远程 协作助手"
                    ]
                    again = await parent_http.post(
                        "/api/invoke",
                        headers={"Authorization": f"Bearer {created.json()['value']}"},
                        json={
                            "messages": [{"role": "user", "content": "continue the task"}],
                            "user_id": "graph-user",
                            "thread_id": "graph-thread",
                        },
                    )
                    assert again.status_code == 200, again.text
                    assert len(remote_model.calls) == 2
                    states = [call["invocation_state"] for call in remote_model.calls]
                    assert (
                        states[0]["meldfabric_internal_thread_id"]
                        == states[1]["meldfabric_internal_thread_id"]
                    )
                assert remote_model.calls


@pytest.mark.asyncio
async def test_a2a_stream_persists_checkpoints_and_final_output_not_each_delta(
    tmp_path, monkeypatch
):
    text = "abcdefghijklmnopqrstuvwxyz"

    class StreamingModel(ScriptedStrandsModel):
        async def stream(self, *args, **kwargs):
            async for event in super().stream(*args, **kwargs):
                if "contentBlockDelta" in event:
                    for char in text:
                        yield {"contentBlockDelta": {"delta": {"text": char}}}
                else:
                    yield event

    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    await configure_strands_workspace(kit, StreamingModel(), include_orchestrations=False)
    app = kit.create_app()
    async with app.router.lifespan_context(app):
        key = await kit.storage.secrets.create_inbound_key(
            kind="remote_access", agent_id="endpoint_agent", scopes=["invoke"]
        )
        writes = []
        original = kit.storage.system.put_a2a_task

        async def track(**kwargs):
            writes.append(kwargs["state"])
            return await original(**kwargs)

        monkeypatch.setattr(kit.storage.system, "put_a2a_task", track)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
            headers={"Authorization": f"Bearer {key.value}"},
        ) as client:
            response = await client.post(
                "/a2a/endpoint_agent/",
                json={
                    "jsonrpc": "2.0",
                    "id": "test",
                    "method": "message/stream",
                    "params": {
                        "message": {
                            "messageId": "test",
                            "role": "user",
                            "parts": [{"kind": "text", "text": "hello"}],
                        },
                    },
                },
            )
            events = [
                json.loads(line[5:])["result"]
                for line in response.text.splitlines()
                if line.startswith("data:")
            ]
            pieces = [
                part["text"]
                for event in events
                if "artifact" in event
                for part in event["artifact"]["parts"]
                if part.get("text")
            ]
            assert pieces == list(text)
            assert events[-1]["status"]["state"] == "completed"
            assert writes[-1] == "completed"
            assert 1 <= writes.count("working") < len(text)
            task = await client.post(
                "/a2a/endpoint_agent/",
                json={
                    "jsonrpc": "2.0",
                    "id": "read",
                    "method": "tasks/get",
                    "params": {"id": events[-1]["taskId"]},
                },
            )
            parts = task.json()["result"]["artifacts"][0]["parts"]
            assert "".join(part["text"] for part in parts) == text


@pytest.mark.asyncio
async def test_a2a_subscribers_share_only_one_scoped_progress_read(monkeypatch):
    from types import SimpleNamespace

    from meldfabric.protocols.a2a import MeldFabricRequestHandler
    from meldfabric.protocols.access import a2a_access

    handler = MeldFabricRequestHandler(SimpleNamespace())
    started, release = asyncio.Event(), asyncio.Event()
    reads = []

    async def read(task_id):
        reads.append((a2a_access.get().key.id, task_id))
        started.set()
        await release.wait()
        return None

    monkeypatch.setattr(handler.task_store, "get", read)
    monkeypatch.setattr("meldfabric.protocols.a2a._PROGRESS_INTERVAL", 0)

    async def subscribe(key):
        token = a2a_access.set(
            SimpleNamespace(endpoint=SimpleNamespace(id="endpoint"), key=SimpleNamespace(id=key))
        )
        try:
            return await handler._next_progress("task")
        finally:
            a2a_access.reset(token)

    async with asyncio.timeout(3):
        first, second, other = [asyncio.create_task(subscribe(k)) for k in ("a", "a", "b")]
        await started.wait()
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        release.set()
        await asyncio.gather(second, other)
        assert sorted(reads) == [("a", "task"), ("b", "task")]
        assert not handler._polls
