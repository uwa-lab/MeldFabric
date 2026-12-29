from __future__ import annotations

from types import SimpleNamespace

import pytest

from meldfabric.config.defaults import create_default_config
from meldfabric.config.models import AgentDefinition, MCPBinding, MCPServer
from meldfabric.errors import AgentNotReadyError
from meldfabric.mcp.manager import MCPManager


class FakeMCPClient:
    def __init__(self, *names: str) -> None:
        self.stop_calls = 0
        self.tools = [
            SimpleNamespace(
                tool_name=name,
                tool_spec={
                    "name": name,
                    "description": "Search",
                    "inputSchema": {"type": "object"},
                },
            )
            for name in names
        ]

    async def load_tools(self):
        return self.tools

    def stop(self, *_args) -> None:
        self.stop_calls += 1


@pytest.mark.asyncio
async def test_mcp_diagnostic_is_isolated_from_runtime_cache(monkeypatch) -> None:
    manager = MCPManager(secrets_getter=lambda _revision: None)
    server = MCPServer(id="mcp_test", name="test", url="http://mcp.invalid")
    clients: list[FakeMCPClient] = []

    async def build(_revision, _server):
        client = FakeMCPClient("Search-1")
        clients.append(client)
        return client

    monkeypatch.setattr(manager, "_build_strands_client", build)

    await manager._strands_client(1, server)
    runtime_client = clients[0]
    status = await manager.test_server(1, server)

    assert status.reachable is True
    assert status.tools[0]["name"] == "Search-1"
    assert runtime_client.stop_calls == 0
    assert clients[1].stop_calls == 1
    await manager.aclose()
    assert runtime_client.stop_calls == 1


@pytest.mark.asyncio
async def test_mcp_uses_native_tools_without_aliases_or_server_prefixes(monkeypatch) -> None:
    manager = MCPManager(secrets_getter=lambda _revision: None)
    server = MCPServer(name="文档 服务", url="http://mcp.invalid")
    fake = FakeMCPClient("Find-Book", "Search_1")

    def build(**options):
        assert "prefix" not in options
        return fake

    monkeypatch.setattr("strands.tools.mcp.MCPClient", build)
    config = create_default_config()
    config.resources.mcp_servers = [server]
    agent = AgentDefinition(name="书籍", mcp_bindings=[MCPBinding(mcp_ref=server.id)])
    tools = await manager.strands_tools_for_agent(config, agent)
    assert tools == fake.tools
    assert [tool.tool_spec["name"] for tool in tools] == ["Find-Book", "Search_1"]

    other = MCPServer(name="目录", url="http://other.invalid")
    config.resources.mcp_servers.append(other)
    agent.mcp_bindings.append(MCPBinding(mcp_ref=other.id))
    with pytest.raises(AgentNotReadyError, match=r"Find-Book.*文档 服务.*目录"):
        await manager.strands_tools_for_agent(config, agent)
    await manager.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("names", [("find.doc",), ("find", "find")])
async def test_mcp_name_errors_identify_server_and_original_name(monkeypatch, names) -> None:
    manager = MCPManager(secrets_getter=lambda _revision: None)
    server = MCPServer(name="文档 服务", url="http://mcp.invalid")
    client = FakeMCPClient(*names)

    async def build(_revision, _server):
        return client

    monkeypatch.setattr(manager, "_build_strands_client", build)
    status = await manager.test_server(1, server)
    assert status.reachable
    assert tuple(item["name"] for item in status.tools) == names
    assert status.error and server.name in status.error and repr(names[0]) in status.error
    with pytest.raises(AgentNotReadyError) as error:
        await manager._strands_client(1, server)
    assert str(error.value) in status.error
    assert client.stop_calls == 2
