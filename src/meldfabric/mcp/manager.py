"""Lazy MCP client construction, discovery, and compiled tool caching."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from meldfabric.config.models import AgentDefinition, MCPServer, WorkspaceConfig
from meldfabric.domain.names import TOOL_NAME_PATTERN
from meldfabric.errors import AgentNotReadyError, OptionalDependencyError
from meldfabric.runtime.logging import elapsed_ms, log_event, resource_name

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from strands.tools.mcp import MCPClient
    from strands.types.tools import AgentTool

    from meldfabric.storage import SecretReader


@dataclass(frozen=True, slots=True)
class MCPServerStatus:
    server_id: str
    reachable: bool
    tools: tuple[dict[str, Any], ...]
    error: str | None = None


@dataclass(frozen=True, slots=True)
class _Connection:
    client: MCPClient
    tools: tuple[AgentTool, ...]


class MCPManager:
    def __init__(
        self,
        *,
        secrets_getter: Callable[[int], SecretReader | None],
    ) -> None:
        self._secrets_getter = secrets_getter
        self._locks: dict[tuple[int, str], asyncio.Lock] = {}
        self._connections: dict[tuple[int, str], _Connection] = {}

    async def strands_tools_for_agent(
        self,
        config: WorkspaceConfig,
        agent: AgentDefinition,
    ) -> list[AgentTool]:
        """Keep native MCP tools and their owning client together for the active revision."""
        servers = {item.id: item for item in config.resources.mcp_servers}
        tools: list[AgentTool] = []
        sources: dict[str, str] = {}
        for binding in agent.mcp_bindings:
            if not binding.enabled:
                continue
            server = servers.get(binding.mcp_ref)
            if server is None or not server.enabled:
                raise AgentNotReadyError(
                    f"MCP server {binding.mcp_ref!r} is unavailable",
                    details={"agent_id": agent.id, "mcp_ref": binding.mcp_ref},
                )
            connection = await self._strands_client(config.config_generation, server)
            for tool in connection.tools:
                name = tool.tool_name
                if name in sources:
                    raise AgentNotReadyError(
                        f"Agent {agent.name!r} cannot use MCP tool {name!r} from both "
                        f"{sources[name]!r} and {server.name!r}. Select one server.",
                        details={"agent_id": agent.id, "mcp_ref": server.id},
                    )
                sources[name] = server.name
                tools.append(tool)
        return tools

    async def _strands_client(self, revision: int, server: MCPServer) -> _Connection:
        key = (revision, server.id)
        if key in self._connections:
            return self._connections[key]
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            if key in self._connections:
                return self._connections[key]
            started = time.perf_counter()
            client = await self._build_strands_client(revision, server)
            try:
                loaded = await self._load_tools(client)
                self._validate_names(server, loaded)
            except Exception:
                log_event(
                    "MCP",
                    f'Connection failed for "{resource_name(server)}"',
                    id=server.id,
                    level=logging.ERROR,
                    exc_info=True,
                    duration_ms=elapsed_ms(started),
                )
                await asyncio.to_thread(client.stop, None, None, None)
                raise
            self._connections[key] = _Connection(client, loaded)
            log_event(
                "MCP",
                f'Connected to "{resource_name(server)}"',
                id=server.id,
                tools=len(loaded),
                duration_ms=elapsed_ms(started),
            )
            return self._connections[key]

    async def _build_strands_client(self, revision: int, server: MCPServer) -> MCPClient:
        try:
            from strands.tools.mcp import MCPClient
        except ImportError as exc:
            raise OptionalDependencyError(
                "MCP support is unavailable in the installed Strands runtime; "
                "reinstall meldfabric with its core dependencies"
            ) from exc

        headers = dict(server.headers)
        if server.credential_secret_ref is not None:
            repository = self._secrets_getter(revision)
            if repository is None:
                raise AgentNotReadyError(
                    "the control secret store is not ready, so MCP credentials cannot be loaded",
                    details={"mcp_ref": server.id},
                )
            credential = await repository.get_secret(server.credential_secret_ref)
            if credential is None:
                raise AgentNotReadyError(
                    f"MCP credential {server.credential_secret_ref!r} was not found",
                    details={"mcp_ref": server.id},
                )
            headers[server.credential_header] = (
                f"{server.credential_scheme} {credential}"
                if server.credential_scheme
                else credential
            )
        return MCPClient(
            url=server.url,
            headers=headers or None,
            startup_timeout=max(1, int(server.timeout_seconds)),
            application_name="meldfabric",
        )

    async def test_server(self, revision: int, server: MCPServer) -> MCPServerStatus:
        started = time.perf_counter()
        client: MCPClient | None = None
        tools: tuple[dict[str, Any], ...] = ()
        try:
            # Diagnostics are deliberately isolated from the revision-scoped runtime cache.
            client = await self._build_strands_client(revision, server)
            loaded = await self._load_tools(client)
            tools = tuple(
                {
                    "name": item.tool_name,
                    "description": item.tool_spec.get("description", ""),
                    "args_schema": item.tool_spec.get("inputSchema"),
                }
                for item in loaded
            )
            self._validate_names(server, loaded)
        except Exception as exc:
            log_event(
                "MCP",
                f'Probe failed for "{resource_name(server)}"',
                id=server.id,
                level=logging.WARNING,
                error=type(exc).__name__,
                duration_ms=elapsed_ms(started),
            )
            return MCPServerStatus(
                server_id=server.id,
                reachable=bool(tools),
                tools=tools,
                error=f"{type(exc).__name__}: {exc}",
            )
        finally:
            if client is not None:
                await asyncio.gather(
                    asyncio.to_thread(client.stop, None, None, None),
                    return_exceptions=True,
                )
        log_event(
            "MCP",
            f'Probe succeeded for "{resource_name(server)}"',
            id=server.id,
            tools=len(tools),
            duration_ms=elapsed_ms(started),
        )
        return MCPServerStatus(
            server_id=server.id,
            reachable=True,
            tools=tools,
        )

    @staticmethod
    async def _load_tools(client: MCPClient) -> tuple[AgentTool, ...]:
        # Strands starts the client and lists tools synchronously inside load_tools.
        return tuple(await asyncio.to_thread(lambda: asyncio.run(client.load_tools())))

    @staticmethod
    def _validate_names(server: MCPServer, tools: tuple[AgentTool, ...]) -> None:
        names: set[str] = set()
        for tool in tools:
            name = tool.tool_name
            if not re.fullmatch(TOOL_NAME_PATTERN, name):
                raise AgentNotReadyError(
                    f"MCP server {server.name!r} exposes tool {name!r}. "
                    f"MeldFabric model tool names must match {TOOL_NAME_PATTERN}.",
                    details={"mcp_ref": server.id, "tool_name": name},
                )
            if name in names:
                raise AgentNotReadyError(
                    f"MCP server {server.name!r} returned duplicate tool name {name!r}",
                    details={"mcp_ref": server.id, "tool_name": name},
                )
            names.add(name)

    async def prune(self, active_revisions: set[int]) -> None:
        retired = []
        for key in list(self._locks):
            if key[0] not in active_revisions:
                self._locks.pop(key)
                if connection := self._connections.pop(key, None):
                    retired.append(connection.client)
        await asyncio.gather(
            *(asyncio.to_thread(client.stop, None, None, None) for client in retired),
            return_exceptions=True,
        )

    async def aclose(self) -> None:
        if self._connections:
            logger.debug("Closing MCP clients count=%d", len(self._connections))
        await self.prune(set())
