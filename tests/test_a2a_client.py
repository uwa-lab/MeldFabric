from __future__ import annotations

import json

import httpx
import pytest
from a2a.types import Part, TextPart
from strands import Agent
from strands.multiagent import GraphBuilder

from meldfabric.config.models import RemoteAgentAuth
from meldfabric.errors import (
    RemoteAgentUnreachableError,
    RemoteInteractionNotSupportedError,
    RemoteTaskFailedError,
)
from meldfabric.remote import A2ARemoteClient
from meldfabric.remote.graph import RemoteGraphNode
from tests.support.strands_model import ScriptedStrandsModel


def agent_card(**overrides):
    return {
        "name": "External Agent",
        "description": "An A2A Agent",
        "url": "https://remote.test/rpc",
        "version": "1.0.0",
        "protocolVersion": "0.3.0",
        "capabilities": {"streaming": True},
        "defaultInputModes": ["text"],
        "defaultOutputModes": ["text"],
        "skills": [],
        **overrides,
    }


@pytest.mark.asyncio
async def test_accepts_direct_message_and_reuses_server_context() -> None:
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert "authorization" not in request.headers
        if request.method == "GET":
            assert request.url.path == "/cards/external"
            return httpx.Response(200, json=agent_card())
        rpc = json.loads(request.content)
        assert rpc["method"] == "message/send"
        requests.append(rpc["params"]["message"])
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": rpc["id"],
                "result": {
                    "kind": "message",
                    "messageId": "response",
                    "contextId": "server-context",
                    "role": "agent",
                    "parts": [{"kind": "text", "text": "external result"}],
                },
            },
        )

    client = A2ARemoteClient(
        "https://remote.test/cards/external", transport=httpx.MockTransport(handler)
    )
    descriptor = await client.discover()
    result = await client.invoke("start")
    await client.invoke("continue", context_id=result.context_id)
    assert descriptor.auth_options[0].kind == "none"
    assert result.text == "external result"
    assert result.task_id is None
    assert requests[0].get("contextId") is None
    assert requests[1]["contextId"] == "server-context"


@pytest.mark.asyncio
async def test_a2a_client_follows_working_task_through_sdk() -> None:
    methods = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=agent_card())
        rpc = json.loads(request.content)
        methods.append(rpc["method"])
        task = {
            "kind": "task",
            "id": "background-task",
            "contextId": "background-context",
            "status": {"state": "working"},
        }
        if rpc["method"] == "tasks/get":
            assert rpc["params"]["id"] == task["id"]
            task["status"] = {"state": "completed"}
            task["artifacts"] = [
                {"artifactId": "response", "parts": [{"kind": "text", "text": "completed"}]}
            ]
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": rpc["id"], "result": task})

    client = A2ARemoteClient("https://remote.test", transport=httpx.MockTransport(handler))
    result = await client.invoke("start background task")
    assert result.text == "completed"
    assert methods == ["message/send", "tasks/get"]


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["input-required", "failed", "rejected", "canceled"])
async def test_graph_does_not_continue_after_unsuccessful_remote_task(state) -> None:
    methods = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=agent_card(capabilities={"streaming": False}))
        rpc = json.loads(request.content)
        methods.append(rpc["method"])
        task = {
            "kind": "task",
            "id": "remote-task",
            "contextId": "remote-context",
            "status": {"state": "canceled" if rpc["method"] == "tasks/cancel" else state},
        }
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": rpc["id"], "result": task})

    client = A2ARemoteClient("https://remote.test", transport=httpx.MockTransport(handler))
    model = ScriptedStrandsModel()
    local = Agent(model=model, callback_handler=None)
    builder = GraphBuilder()
    builder.add_node(RemoteGraphNode(client, name="remote"), "remote")
    builder.add_node(local, "downstream")
    builder.add_edge("remote", "downstream")
    builder.set_entry_point("remote")
    builder.set_max_node_executions(2)
    try:
        error = (
            RemoteInteractionNotSupportedError
            if state == "input-required"
            else RemoteTaskFailedError
        )
        with pytest.raises(error):
            await builder.build().invoke_async("start")
        assert not model.calls
        assert ("tasks/cancel" in methods) == (state == "input-required")
    finally:
        await local.shutdown_async()


@pytest.mark.asyncio
async def test_uses_advertised_header_and_resumes_standard_input_required_task() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200,
                json=agent_card(
                    securitySchemes={
                        "key": {"type": "apiKey", "in": "header", "name": "X-Agent-Key"}
                    },
                    security=[{"key": []}],
                ),
            )
        assert request.headers["x-agent-key"] == "agent-key"
        rpc = json.loads(request.content)
        message = rpc["params"]["message"]
        result = {
            "kind": "task",
            "id": "remote-task",
            "contextId": "server-context",
            "status": {
                "state": "input-required",
                "message": {
                    "kind": "message",
                    "messageId": "question",
                    "role": "agent",
                    "parts": [{"kind": "text", "text": "Which city?"}],
                },
            },
        }
        if message.get("taskId"):
            assert message["taskId"] == "remote-task"
            assert message["contextId"] == "server-context"
            assert message["parts"] == [{"kind": "text", "text": "Hangzhou"}]
            result["status"] = {"state": "completed"}
            result["artifacts"] = [
                {"artifactId": "a1", "parts": [{"kind": "text", "text": "one"}]},
                {"artifactId": "a2", "parts": [{"kind": "text", "text": "two"}]},
            ]
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": rpc["id"], "result": result})

    client = A2ARemoteClient(
        "https://remote.test", "agent-key", transport=httpx.MockTransport(handler)
    )
    assert (await client.discover()).auth_options[0].header_name == "X-Agent-Key"
    pending = await client.invoke("Plan a trip")
    assert pending.input_required
    assert pending.text == "Which city?"
    assert pending.task_id and pending.context_id
    response = await client.resume(
        task_id=pending.task_id,
        context_id=pending.context_id,
        parts=[Part(root=TextPart(text="Hangzhou"))],
    )
    assert response.text == "one\ntwo"


@pytest.mark.asyncio
async def test_oauth_client_credentials_use_configured_token_endpoint() -> None:
    token_url = "https://identity.test/token"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200,
                json=agent_card(
                    securitySchemes={
                        "oauth": {
                            "type": "oauth2",
                            "flows": {
                                "clientCredentials": {
                                    "tokenUrl": token_url,
                                    "scopes": {"invoke": "Invoke agent"},
                                }
                            },
                        }
                    },
                    security=[{"oauth": ["invoke"]}],
                ),
            )
        if request.url.host == "identity.test":
            assert str(request.url) == token_url
            assert request.headers["authorization"].startswith("Basic ")
            assert b"grant_type=client_credentials" in request.content
            assert b"scope=invoke" in request.content
            return httpx.Response(
                200, json={"access_token": "issued-token", "token_type": "Bearer"}
            )
        assert request.headers["authorization"] == "Bearer issued-token"
        rpc = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": rpc["id"],
                "result": {
                    "kind": "message",
                    "messageId": "response",
                    "contextId": "ctx",
                    "role": "agent",
                    "parts": [{"kind": "text", "text": "authorized"}],
                },
            },
        )

    client = A2ARemoteClient(
        "https://remote.test",
        "client-secret",
        auth=RemoteAgentAuth(kind="oauth2", client_id="client", token_url=token_url),
        transport=httpx.MockTransport(handler),
    )
    assert (await client.invoke("hello")).text == "authorized"


@pytest.mark.asyncio
async def test_credentials_are_not_sent_to_unapproved_rpc_origin() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert "authorization" not in request.headers
        return httpx.Response(
            200,
            json=agent_card(
                additionalInterfaces=[
                    {"url": "https://elsewhere.test/rpc", "transport": "JSONRPC"}
                ],
            ),
        )

    client = A2ARemoteClient(
        "https://remote.test", "secret", transport=httpx.MockTransport(handler)
    )
    with pytest.raises(RemoteAgentUnreachableError, match="one origin"):
        await client.invoke("hello")
