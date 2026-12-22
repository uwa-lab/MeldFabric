"""A2A 0.3 discovery, authentication and JSON-RPC through the official SDK."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
from a2a.client import A2ACardResolver, Client, ClientConfig, ClientFactory
from a2a.client.errors import A2AClientHTTPError
from a2a.types import (
    AgentCard,
    DataPart,
    FilePart,
    Message,
    Part,
    Role,
    Task,
    TaskIdParams,
    TaskQueryParams,
    TaskState,
    TextPart,
    TransportProtocol,
)

from meldfabric.config.models import RemoteAgentAuth
from meldfabric.errors import (
    RemoteAgentError,
    RemoteAgentUnreachableError,
    RemoteInteractionNotSupportedError,
    RemoteTaskFailedError,
)
from meldfabric.remote.auth import credential_headers, discovery_options, select_auth
from meldfabric.remote.models import RemoteAgentDescriptor, RemoteRunResult
from meldfabric.runtime.logging import elapsed_ms, log_event

logger = logging.getLogger(__name__)


class A2ARemoteClient:
    def __init__(
        self,
        base_url: str,
        credential: str | None = None,
        *,
        auth: RemoteAgentAuth | None = None,
        timeout_seconds: float = 60.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url
        self.credential = credential
        self.auth = auth or RemoteAgentAuth()
        self.timeout_seconds = timeout_seconds
        self.transport = transport
        self._card: AgentCard | None = None

    async def agent_card(self) -> AgentCard:
        if self._card is not None:
            return self._card
        url = self._url(self.base_url)
        origin = str(url.copy_with(raw_path=b"/"))
        card_path = url.raw_path.decode("ascii") if url.raw_path != b"/" else None
        try:
            if self.auth.kind in {"auto", "none"}:
                try:
                    card = await self._fetch_card(origin, card_path)
                except A2AClientHTTPError as exc:
                    if exc.status_code not in {401, 403} or self.auth.kind != "auto":
                        raise
                    if not self.credential:
                        raise self._error("A2A Agent Card requires discovery credentials") from exc
                    card = await self._fetch_card(origin, card_path, RemoteAgentAuth(kind="bearer"))
            else:
                try:
                    card = await self._fetch_card(origin, card_path)
                except A2AClientHTTPError as exc:
                    if exc.status_code not in {401, 403}:
                        raise
                    card = await self._fetch_card(origin, card_path, self.auth)
        except A2AClientHTTPError as exc:
            raise self._error(f"A2A Agent Card discovery failed (HTTP {exc.status_code})") from exc
        except RemoteAgentUnreachableError:
            raise
        except Exception as exc:
            raise self._error("A2A Agent Card discovery failed") from exc

        if str(card.protocol_version).split(".")[:2] != ["0", "3"]:
            raise self._error(f"Unsupported A2A protocol version: {card.protocol_version}")
        # Use one validated binding for both credential checks and SDK dispatch.
        rpc_url = self._rpc_url(card)
        self._card = card.model_copy(
            update={
                "url": str(rpc_url),
                "preferred_transport": TransportProtocol.jsonrpc,
                "additional_interfaces": [],
            }
        )
        log_event(
            "A2A",
            f'Discovered "{card.name}"',
            protocol=card.protocol_version,
            streaming=bool(card.capabilities.streaming),
        )
        return self._card

    async def _fetch_card(
        self, origin: str, path: str | None, auth: RemoteAgentAuth | None = None
    ) -> AgentCard:
        headers = (
            await credential_headers(auth, self.credential, self.timeout_seconds, self.transport)
            if auth is not None
            else {}
        )
        async with self._http_client(headers) as client:
            resolver = A2ACardResolver(httpx_client=client, base_url=origin)
            return await resolver.get_agent_card(relative_card_path=path)

    async def discover(self) -> RemoteAgentDescriptor:
        card = await self.agent_card()
        return RemoteAgentDescriptor(
            name=card.name,
            description=card.description,
            url=str(self._rpc_url(card)),
            protocol_version=card.protocol_version or "0.3.0",
            streaming=bool(card.capabilities.streaming),
            auth_options=discovery_options(card),
        )

    async def client_config(self, *, streaming: bool) -> ClientConfig:
        card = await self.agent_card()
        auth = select_auth(card, self.auth, self.credential)
        card_url, rpc_url = self._url(self.base_url), self._rpc_url(card)
        if auth.kind != "none" and (card_url.scheme, card_url.netloc) != (
            rpc_url.scheme,
            rpc_url.netloc,
        ):
            raise self._error("Credentialed A2A calls require the Card and JSON-RPC on one origin")
        headers = await credential_headers(
            auth, self.credential, self.timeout_seconds, self.transport
        )
        return ClientConfig(
            httpx_client=self._http_client(headers),
            streaming=streaming,
            supported_transports=[TransportProtocol.jsonrpc],
            accepted_output_modes=card.default_output_modes,
        )

    async def invoke(self, content: str, *, context_id: str | None = None) -> RemoteRunResult:
        return await self.send([Part(root=TextPart(text=content))], context_id=context_id)

    async def resume(
        self, *, task_id: str, context_id: str, parts: list[Part], message_id: str | None = None
    ) -> RemoteRunResult:
        return await self.send(parts, context_id=context_id, task_id=task_id, message_id=message_id)

    async def get_task(self, task_id: str, *, wait: bool = False) -> Task:
        try:
            async with asyncio.timeout(self.timeout_seconds), self._client() as client:
                task = await client.get_task(TaskQueryParams(id=task_id))
                return await self._wait_for_task(client, task) if wait else task
        except RemoteAgentUnreachableError:
            raise
        except Exception as exc:
            raise self._error("Could not retrieve the A2A task") from exc

    async def cancel(self, *, task_id: str) -> None:
        try:
            async with asyncio.timeout(self.timeout_seconds), self._client() as client:
                await client.cancel_task(TaskIdParams(id=task_id))
        except RemoteAgentUnreachableError:
            raise
        except Exception as exc:
            raise self._error("A2A task cancellation failed") from exc

    async def send(
        self,
        parts: list[Part],
        *,
        context_id: str | None = None,
        task_id: str | None = None,
        message_id: str | None = None,
    ) -> RemoteRunResult:
        started = time.perf_counter()
        logger.debug("A2A message sending resume=%s", task_id is not None)
        message = Message(
            message_id=message_id or str(uuid4()),
            role=Role.user,
            parts=parts,
            context_id=context_id,
            task_id=task_id,
        )
        try:
            result: Message | Task | None = None
            async with asyncio.timeout(self.timeout_seconds), self._client() as client:
                async for event in client.send_message(message):
                    result = event[0] if isinstance(event, tuple) else event
                if isinstance(result, Task):
                    result = await self._wait_for_task(client, result)
            if result is None:
                raise self._error("A2A endpoint returned no response")
            if isinstance(result, Task) and task_id is not None and result.id != task_id:
                raise self._error("The A2A response refers to a different task")
            if context_id is not None and result.context_id not in {None, context_id}:
                raise self._error("The A2A response refers to a different context")
            reply = self.task_result(result)
            logger.info(
                "A2A response task_id=%s input_required=%s duration_ms=%d",
                reply.task_id,
                reply.input_required,
                elapsed_ms(started),
            )
            return reply
        except RemoteAgentError as exc:
            logger.warning("A2A task failed code=%s duration_ms=%d", exc.code, elapsed_ms(started))
            raise
        except Exception as exc:
            logger.warning(
                "A2A delivery failed error=%s duration_ms=%d",
                type(exc).__name__,
                elapsed_ms(started),
            )
            raise self._error("A2A message delivery failed") from exc

    @staticmethod
    async def _wait_for_task(client: Client, task: Task) -> Task:
        while task.status.state in {TaskState.submitted, TaskState.working}:
            await asyncio.sleep(0.25)
            task = await client.get_task(TaskQueryParams(id=task.id))
        return task

    @asynccontextmanager
    async def _client(self):
        card = await self.agent_card()
        config = await self.client_config(streaming=False)
        assert config.httpx_client is not None
        async with config.httpx_client:
            yield ClientFactory(config).create(card)

    def _http_client(self, headers: dict[str, str]) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=self.timeout_seconds,
            transport=self.transport,
            headers=headers,
            follow_redirects=False,
        )

    def task_result(self, value: Task | Message) -> RemoteRunResult:
        if isinstance(value, Message):
            return RemoteRunResult(context_id=value.context_id, text=self._text(value.parts))
        message_parts = value.status.message.parts if value.status.message else []
        if value.status.state == TaskState.input_required:
            interrupts = [
                {"id": entry["interruptId"], "reason": entry.get("reason")}
                for part in message_parts
                if isinstance(part.root, DataPart)
                and isinstance(entries := part.root.data.get("interrupts"), list)
                for entry in entries
                if isinstance(entry, dict) and isinstance(entry.get("interruptId"), str)
            ]
            return RemoteRunResult(
                task_id=value.id,
                context_id=value.context_id,
                input_required=True,
                status_message_id=value.status.message.message_id if value.status.message else None,
                text=self._text(
                    [part for part in message_parts if isinstance(part.root, TextPart)]
                ),
                interrupts=interrupts,
            )
        if value.status.state == TaskState.auth_required:
            raise RemoteInteractionNotSupportedError(
                "The A2A task requires additional authorization"
            )
        if value.status.state != TaskState.completed:
            raise RemoteTaskFailedError(
                f"A2A task ended in state {value.status.state.value!r}",
                details={"task_id": value.id, "state": value.status.state.value},
            )
        parts = [part for artifact in value.artifacts or [] for part in artifact.parts]
        return RemoteRunResult(
            task_id=value.id, context_id=value.context_id, text=self._text(parts or message_parts)
        )

    @staticmethod
    def _text(parts: list[Part]) -> str:
        values: list[str] = []
        for part in parts:
            if isinstance(part.root, TextPart):
                if part.root.text:
                    values.append(part.root.text)
            elif isinstance(part.root, DataPart):
                values.append(json.dumps(part.root.data, ensure_ascii=False))
            elif isinstance(part.root, FilePart):
                values.append(json.dumps(part.root.file.model_dump(exclude_none=True)))
        return "\n".join(values)

    def _rpc_url(self, card: AgentCard) -> httpx.URL:
        for interface in reversed(card.additional_interfaces or []):
            if interface.transport == TransportProtocol.jsonrpc:
                return self._url(interface.url)
        if (card.preferred_transport or TransportProtocol.jsonrpc) == TransportProtocol.jsonrpc:
            return self._url(card.url)
        raise self._error("A2A Agent Card does not offer JSON-RPC")

    def _url(self, value: str) -> httpx.URL:
        try:
            url = httpx.URL(value)
        except (ValueError, httpx.InvalidURL) as exc:
            raise self._error("Invalid A2A URL") from exc
        if url.scheme not in {"https", "http"} or not url.host or url.userinfo or url.fragment:
            raise self._error("A2A requires an HTTP(S) URL without credentials or a fragment")
        return url

    @staticmethod
    def _error(message: str) -> RemoteAgentUnreachableError:
        return RemoteAgentUnreachableError(message)
