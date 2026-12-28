"""Publish MeldFabric Agents through the official A2A 0.3 SDK."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any

from a2a.server.apps import A2AFastAPIApplication
from a2a.server.context import ServerCallContext
from a2a.server.events import Event
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.tasks import TaskStore
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentSkill,
    HTTPAuthSecurityScheme,
    InvalidParamsError,
    Message,
    MessageSendParams,
    SecurityScheme,
    Task,
    TaskArtifactUpdateEvent,
    TaskIdParams,
    TaskNotFoundError,
    TaskState,
    TaskStatusUpdateEvent,
)
from a2a.utils.constants import AGENT_CARD_WELL_KNOWN_PATH
from a2a.utils.errors import ServerError
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import Receive, Scope, Send

from meldfabric._version import __version__
from meldfabric.domain.identity import identity_digest
from meldfabric.errors import RunConflictError
from meldfabric.protocols.a2a_execution import (
    NEW_CONTEXT,
    WAITING_STATES,
    RuntimeA2AExecutor,
    a2a_conversation,
    run_metadata,
)
from meldfabric.protocols.access import PublishedAccess, a2a_access, authorize_published_endpoint

if TYPE_CHECKING:
    from meldfabric.app import AgentKit
    from meldfabric.storage import SystemRepository

A2A_VERSION = "0.3.0"
A2A_PROTOCOL = "a2a/0.3"
_ACTIVE_STATES = {TaskState.submitted, TaskState.working}
_PROGRESS_INTERVAL = 0.5
_ARTIFACT_CHECKPOINT = "meldfabric.artifact_checkpoint"


class MeldFabricTaskStore(TaskStore):
    """Store official A2A tasks, scoped to their authorized endpoint and key."""

    def __init__(self, agent_kit: AgentKit) -> None:
        self.agent_kit = agent_kit

    async def save(self, task: Task, context: ServerCallContext | None = None) -> None:
        access = a2a_access.get()
        runtime = self.agent_kit.agent_runtime
        metadata = run_metadata(task)
        run_id = str(metadata.get("runId") or task.id)
        # The SDK retains the complete task and streams every delta to the caller.
        # Persist intermediate text at the cadence used by remote subscribers.
        # Status transitions, including interrupts and termination, always commit.
        progress = task.status.state == TaskState.working and bool(task.artifacts)
        if progress and context is not None:
            last = context.state.get(_ARTIFACT_CHECKPOINT)
            if last and last[:2] == (task.id, run_id) and time.monotonic() < last[2]:
                return

        thread_id = a2a_conversation(access.key.id, task.context_id)
        stored = await self._repository().put_a2a_task(
            task_id=task.id,
            workspace_id=self.agent_kit.runtime_config.workspace.id,
            agent_id=access.endpoint.id,
            access_key_id=access.key.id,
            user_id=thread_id,
            context_id=task.context_id,
            thread_id=thread_id,
            run_id=run_id,
            config_generation=int(metadata.get("configGeneration") or access.snapshot.revision),
            state=task.status.state.value,
            task=task.model_dump(mode="json", by_alias=True, exclude_none=True),
            owner_instance_id=(
                runtime.instance_id if task.status.state in _ACTIVE_STATES else None
            ),
        )
        if stored.state != task.status.state.value:
            current = Task.model_validate(stored.task)
            task.status = current.status
            task.artifacts = current.artifacts
            task.history = current.history
            task.metadata = current.metadata
        elif progress and context is not None:
            context.state[_ARTIFACT_CHECKPOINT] = (
                task.id,
                run_id,
                time.monotonic() + _PROGRESS_INTERVAL,
            )

    async def get(self, task_id: str, context: Any | None = None) -> Task | None:
        del context
        access = a2a_access.get()
        stored = await self._repository().get_a2a_task(
            task_id, agent_id=access.endpoint.id, access_key_id=access.key.id
        )
        return Task.model_validate(stored.task) if stored is not None else None

    async def delete(self, task_id: str, context: Any | None = None) -> None:
        del context
        access = a2a_access.get()
        await self._repository().delete_a2a_task(
            task_id, agent_id=access.endpoint.id, access_key_id=access.key.id
        )

    async def has_context(self, context_id: str) -> bool:
        access = a2a_access.get()
        return await self._repository().has_a2a_context(
            context_id, agent_id=access.endpoint.id, access_key_id=access.key.id
        )

    def _repository(self) -> SystemRepository:
        repository = self.agent_kit.storage.system
        if repository is None:
            raise RuntimeError("the MeldFabric system database is not available")
        return repository


class MeldFabricRequestHandler(DefaultRequestHandler):
    """Serialize admission to a suspended task across workers before using SDK queues."""

    def __init__(self, agent_kit: AgentKit) -> None:
        self.agent_kit = agent_kit
        self.workspace_task_store = MeldFabricTaskStore(agent_kit)
        self._polls: dict[tuple[str, str, str], asyncio.Task[Task | None]] = {}
        super().__init__(
            agent_executor=RuntimeA2AExecutor(agent_kit),
            task_store=self.workspace_task_store,
        )

    @asynccontextmanager
    async def _admit(self, task_id: str | None):
        if not task_id:
            yield
            return
        access = a2a_access.get()
        key = identity_digest(access.endpoint.id, access.key.id, task_id)
        try:
            async with self.agent_kit.agent_runtime.coordination_lease("a2a-task", key):
                yield
        except RunConflictError as exc:
            raise ServerError(
                InvalidParamsError(message="This A2A task is already being updated")
            ) from exc

    async def on_message_send(
        self, params: MessageSendParams, context: ServerCallContext | None = None
    ) -> Message | Task:
        async with self._admit(params.message.task_id):
            await self._validate_message(params.message, context)
            result = await super().on_message_send(params, context)
            if isinstance(result, Task) and result.status.state in WAITING_STATES:
                await self._wait_for_queue_cleanup(result.id)
            return result

    async def on_message_send_stream(
        self, params: MessageSendParams, context: ServerCallContext | None = None
    ) -> AsyncGenerator[Event]:
        async with self._admit(params.message.task_id):
            await self._validate_message(params.message, context)
            source = super().on_message_send_stream(params, context)
            paused_event = None
            try:
                async for event in source:
                    if (
                        isinstance(event, TaskStatusUpdateEvent)
                        and event.status.state in WAITING_STATES
                    ):
                        paused_event = event
                    else:
                        yield event
            finally:
                await source.aclose()
            if paused_event is not None:
                await self._wait_for_queue_cleanup(paused_event.task_id)
                yield paused_event

    async def on_cancel_task(
        self, params: TaskIdParams, context: ServerCallContext | None = None
    ) -> Task | None:
        task = await self.task_store.get(params.id, context)
        if task is not None and task.status.state in WAITING_STATES:
            async with self._admit(params.id):
                return await super().on_cancel_task(params, context)
        return await super().on_cancel_task(params, context)

    async def _validate_message(self, message: Message, context: ServerCallContext | None) -> None:
        if context is not None:
            # The SDK fills in missing identifiers before invoking the executor.
            context.state[NEW_CONTEXT] = not message.task_id and not message.context_id
        if message.task_id is None:
            if message.context_id and not await self.workspace_task_store.has_context(
                message.context_id
            ):
                raise ServerError(InvalidParamsError(message="Unknown A2A context"))
            return
        if task := await self.task_store.get(message.task_id, context):
            if message.context_id is not None and message.context_id != task.context_id:
                raise ServerError(InvalidParamsError(message="A2A task and context do not match"))
            message.context_id = task.context_id
            if task.status.state in _ACTIVE_STATES:
                raise ServerError(InvalidParamsError(message="This A2A task is already running"))
            if task.status.state in WAITING_STATES:
                RuntimeA2AExecutor.validate_resume(task, message)

    async def _next_progress(self, task_id: str) -> Task | None:
        """Share just the next read for subscribers to the same authorized task."""
        access = a2a_access.get()
        key = (access.endpoint.id, access.key.id, task_id)

        poll = self._polls.get(key)
        if poll is None:

            async def read() -> Task | None:
                await asyncio.sleep(_PROGRESS_INTERVAL)
                return await self.task_store.get(task_id)

            def finished(done: asyncio.Task[Task | None]) -> None:
                self._polls.pop(key, None)
                if not done.cancelled():
                    done.exception()  # All subscribers may have disconnected.

            poll = self._polls[key] = asyncio.create_task(read())
            poll.add_done_callback(finished)
        return await asyncio.shield(poll)

    async def on_resubscribe_to_task(
        self, params: TaskIdParams, context: ServerCallContext | None = None
    ) -> AsyncGenerator[Event]:
        # SDK queues are local to a worker. Follow committed snapshots without a
        # second queue consumer writing the same artifact changes to the store.
        task = await self.task_store.get(params.id, context)
        if task is None:
            raise ServerError(TaskNotFoundError())
        if task.status.state not in _ACTIVE_STATES:
            raise ServerError(InvalidParamsError(message="This A2A task is not running"))
        yield task
        while task.status.state in _ACTIVE_STATES:
            current = await self._next_progress(params.id)
            if current is None:
                raise ServerError(TaskNotFoundError())
            before = {artifact.artifact_id: artifact for artifact in task.artifacts or []}
            for artifact in current.artifacts or []:
                if artifact != before.get(artifact.artifact_id):
                    yield TaskArtifactUpdateEvent(
                        task_id=current.id,
                        context_id=current.context_id,
                        artifact=artifact,
                        append=False,
                    )
            if current.status != task.status:
                yield TaskStatusUpdateEvent(
                    task_id=current.id,
                    context_id=current.context_id,
                    status=current.status,
                    final=current.status.state not in _ACTIVE_STATES,
                    metadata=current.metadata,
                )
            task = current

    async def _wait_for_queue_cleanup(self, task_id: str) -> None:
        # The SDK schedules queue cleanup after it returns an input-required result.
        async with asyncio.timeout(5):
            while await self._queue_manager.get(task_id) is not None:
                await asyncio.sleep(0.01)


class NativeA2AGateway:
    """Authorize a published endpoint, then dispatch through a single SDK JSON-RPC app."""

    def __init__(self, agent_kit: AgentKit) -> None:
        self.agent_kit = agent_kit
        self.rpc_app = A2AFastAPIApplication(
            agent_card=AgentCard(
                name="MeldFabric",
                description="MeldFabric A2A gateway",
                url="/",
                version=__version__,
                capabilities=AgentCapabilities(streaming=True),
                skills=[],
                default_input_modes=["text/plain"],
                default_output_modes=["text/plain"],
            ),
            http_handler=MeldFabricRequestHandler(agent_kit),
        ).build(docs_url=None, redoc_url=None, openapi_url=None)

    def agent_card(self, access: PublishedAccess, *, url: str) -> AgentCard:
        agent = next(
            item for item in access.snapshot.config.agents if item.id == access.endpoint.target_ref
        )
        name = agent.display_name or agent.name
        description = agent.description or name
        modes = ["text/plain", "application/json"]
        return AgentCard(
            name=name,
            description=description,
            url=url.rstrip("/") + "/",
            protocol_version=A2A_VERSION,
            version=__version__,
            capabilities=AgentCapabilities(streaming=True),
            default_input_modes=modes,
            default_output_modes=modes,
            skills=[
                AgentSkill(
                    id=agent.id,
                    name=name,
                    description=description,
                    tags=["agent"],
                    input_modes=modes,
                    output_modes=modes,
                )
            ],
            security_schemes={
                "remoteAccessKey": SecurityScheme(root=HTTPAuthSecurityScheme(scheme="bearer"))
            },
            security=[{"remoteAccessKey": []}],
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return
        request = Request(scope)
        root = str(scope.get("root_path") or "").rstrip("/")
        path = scope["path"]
        if root and path.startswith(root + "/"):
            path = path[len(root) :]
        endpoint_id, _, suffix = path.strip("/").partition("/")
        is_card = request.method == "GET" and suffix == AGENT_CARD_WELL_KNOWN_PATH.lstrip("/")
        if not endpoint_id or (not is_card and (request.method != "POST" or suffix)):
            await JSONResponse({"detail": "Not Found"}, status_code=404)(scope, receive, send)
            return
        try:
            access = await authorize_published_endpoint(
                self.agent_kit,
                request.headers.get("Authorization"),
                scope="discover" if is_card else "invoke",
                protocol="a2a",
                endpoint_id=endpoint_id,
            )
        except HTTPException as exc:
            await JSONResponse(
                {"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers
            )(scope, receive, send)
            return
        if is_card:
            url = str(request.url.replace(path=f"{root}/{endpoint_id}", query=""))
            card = self.agent_card(access, url=url)
            await JSONResponse(
                card.model_dump(mode="json", by_alias=True, exclude_none=True),
                headers={"Cache-Control": "private", "Vary": "Authorization"},
            )(scope, receive, send)
            return
        token = a2a_access.set(access)
        try:
            await self.rpc_app({**scope, "path": "/", "raw_path": b"/"}, receive, send)
        finally:
            a2a_access.reset(token)
