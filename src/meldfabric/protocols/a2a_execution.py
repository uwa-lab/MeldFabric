"""Adapt official A2A tasks to revision-aware Strands execution."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from contextlib import suppress
from typing import TYPE_CHECKING, Any

from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.tasks import TaskUpdater
from a2a.types import (
    DataPart,
    FilePart,
    InvalidParamsError,
    Message,
    Part,
    Role,
    Task,
    TaskNotCancelableError,
    TaskState,
    TextPart,
)
from a2a.utils import new_task
from a2a.utils.errors import ServerError

from meldfabric.agents.types import NativeExecutionResult
from meldfabric.domain.identity import identity_digest
from meldfabric.domain.serialization import jsonable
from meldfabric.errors import RunCancelledError, RunConflictError, RunNotFoundError
from meldfabric.protocols.access import a2a_access

if TYPE_CHECKING:
    from meldfabric.app import AgentKit

logger = logging.getLogger(__name__)

NEW_CONTEXT = "meldfabric.new_context"
WAITING_STATES = {TaskState.input_required, TaskState.auth_required}


def a2a_conversation(key_id: str, context_id: str) -> str:
    return "a2a_" + identity_digest(key_id, context_id)


def run_metadata(task: Task) -> dict[str, Any]:
    value = (task.metadata or {}).get("meldfabric")
    return value if isinstance(value, dict) else {}


class RuntimeA2AExecutor(AgentExecutor):
    """Join SDK tasks to the same revision-aware Strands execution as other endpoints."""

    def __init__(self, agent_kit: AgentKit) -> None:
        self.agent_kit = agent_kit

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        revision = a2a_access.get().snapshot.revision
        with self.agent_kit.snapshots.pin(revision):
            await self._execute(context, event_queue)

    async def _execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        message = context.message
        if message is None or not message.parts:
            raise ServerError(InvalidParamsError(message="A2A message contains no content parts"))
        access = a2a_access.get()
        runtime = self.agent_kit.agent_runtime
        existing = context.current_task
        task = existing or new_task(message)
        thread_id = a2a_conversation(access.key.id, task.context_id)
        entries = self._resume_entries(message)
        if existing is None and entries is not None:
            raise ServerError(InvalidParamsError(message="Interrupt responses require a taskId"))
        identity = {"endpoint_id": access.endpoint.id, "user_id": thread_id, "thread_id": thread_id}
        # A server-generated context cannot select a previous execution.
        # Admission still checks the exact thread atomically with the lease.
        revision = access.snapshot.revision
        if not (context.call_context and context.call_context.state.get(NEW_CONTEXT)):
            try:
                revision = await runtime.revision_for_stream(
                    **identity, resume=entries is not None, admitted_revision=revision
                )
            except RunConflictError as exc:
                raise ServerError(InvalidParamsError(message=str(exc))) from exc

        run_id = f"run_{uuid.uuid4().hex}"
        metadata = {"meldfabric": {"runId": run_id, "configGeneration": revision}}
        updater = TaskUpdater(event_queue, task.id, task.context_id)
        if existing is None:
            task.metadata = metadata
            await event_queue.enqueue_event(task)
        await updater.update_status(TaskState.working, metadata=metadata)

        artifact_id = f"artifact_{uuid.uuid4().hex}"
        streamed = False
        final: NativeExecutionResult | None = None
        try:
            async for event in runtime.stream(
                access.endpoint.id,
                {"messages": [] if entries is not None else [self._runtime_message(message)]},
                user_id=thread_id,
                thread_id=thread_id,
                run_id=run_id,
                revision=revision,
                resume_entries=entries,
            ):
                if isinstance(event, NativeExecutionResult):
                    final = event
                elif (
                    isinstance(event, dict)
                    and isinstance(delta := event.get("data"), str)
                    and delta
                ):
                    await updater.add_artifact(
                        [Part(root=TextPart(text=delta))],
                        artifact_id=artifact_id,
                        name="agent_response",
                        append=streamed,
                        last_chunk=False,
                    )
                    streamed = True
            if final is None:
                raise RuntimeError("Strands A2A execution completed without a result")
            if final.interrupts:
                config = self.agent_kit.snapshots.snapshot(revision).config
                target = next(
                    item for item in config.agents if item.id == access.endpoint.target_ref
                )
                if target.session_manager is None:
                    await runtime.abandon_interrupted_run(run_id, **identity)
                    await updater.failed(
                        message=updater.new_agent_message(
                            [
                                Part(
                                    root=TextPart(
                                        text="Enable a session manager to resume this Agent."
                                    )
                                )
                            ]
                        )
                    )
                    return
                await updater.requires_input(
                    message=updater.new_agent_message(
                        [
                            Part(
                                root=TextPart(text="Agent requires input before it can continue.")
                            ),
                            Part(
                                root=DataPart(
                                    data={
                                        "interrupts": [
                                            {
                                                "interruptId": item["id"],
                                                "name": item.get("name"),
                                                "reason": jsonable(item.get("reason")),
                                            }
                                            for item in final.interrupts
                                        ],
                                    }
                                )
                            ),
                        ]
                    ),
                    final=True,
                )
                return
            parts = (
                [Part(root=TextPart(text=""))] if streamed else self._result_parts(final.as_dict())
            )
            await updater.add_artifact(
                parts,
                artifact_id=artifact_id,
                name="agent_response",
                append=streamed,
                last_chunk=True,
            )
            await updater.complete()
            logger.info("A2A task completed task_id=%s", task.id)
        except (Exception, asyncio.CancelledError) as exc:
            if entries is not None:
                try:
                    paused_run = await runtime.interrupted_run_id(**identity)
                    if paused_run is not None:
                        await runtime.abandon_interrupted_run(paused_run, **identity)
                except Exception:
                    logger.exception("Failed to discard the stopped A2A continuation %s", task.id)
            with suppress(RuntimeError):
                if isinstance(exc, (RunCancelledError, asyncio.CancelledError)):
                    await updater.cancel()
                else:
                    logger.error("A2A task failed task_id=%s error=%s", task.id, type(exc).__name__)
                    await updater.failed(
                        message=updater.new_agent_message(
                            [Part(root=TextPart(text="Agent execution failed."))]
                        )
                    )
            if isinstance(exc, asyncio.CancelledError):
                raise

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        task = context.current_task
        if task is None:
            raise ServerError(TaskNotCancelableError())
        access = a2a_access.get()
        runtime = self.agent_kit.agent_runtime
        thread_id = a2a_conversation(access.key.id, task.context_id)
        run_id = str(run_metadata(task).get("runId") or task.id)
        scope = {"endpoint_id": access.endpoint.id, "user_id": thread_id, "thread_id": thread_id}
        try:
            if task.status.state in WAITING_STATES:
                await runtime.abandon_interrupted_run(run_id, **scope)
            else:
                await runtime.cancel_run(run_id, **scope)
        except (RunNotFoundError, RunConflictError) as exc:
            raise ServerError(TaskNotCancelableError(message=str(exc))) from exc
        await TaskUpdater(event_queue, task.id, task.context_id).cancel()

    @classmethod
    def validate_resume(cls, task: Task, message: Message) -> None:
        entries = cls._resume_entries(message)
        if task.status.state != TaskState.input_required or not entries:
            raise ServerError(InvalidParamsError(message="The task requires interrupt responses"))
        status_message = task.status.message
        pending = {
            entry["interruptId"]
            for part in (status_message.parts if status_message else [])
            if isinstance(part.root, DataPart)
            for entry in part.root.data.get("interrupts", [])
        }
        if any(entry["interrupt_id"] not in pending for entry in entries):
            raise ServerError(InvalidParamsError(message="Unknown interrupt ID for this A2A task"))

    @staticmethod
    def _resume_entries(message: Message) -> list[dict[str, Any]] | None:
        entries: list[dict[str, Any]] = []
        unrelated = 0
        seen: set[str] = set()
        for part in message.parts:
            root = part.root
            response = (
                root.data.get("interruptResponse")
                if isinstance(root, DataPart) and isinstance(root.data, dict)
                else None
            )
            if response is None:
                unrelated += 1
                continue
            if not isinstance(response, dict):
                raise ServerError(
                    error=InvalidParamsError(message="interruptResponse must be an object")
                ) from None
            interrupt_id = response.get("interruptId")
            if not isinstance(interrupt_id, str) or not interrupt_id:
                raise ServerError(
                    error=InvalidParamsError(message="interruptResponse requires interruptId")
                ) from None
            if interrupt_id in seen or response.get("response") is None:
                raise ServerError(
                    error=InvalidParamsError(
                        message="interrupt responses must be unique and non-null"
                    )
                ) from None
            seen.add(interrupt_id)
            entries.append(
                {
                    "interrupt_id": interrupt_id,
                    "status": "resolved",
                    "payload": response["response"],
                }
            )
        if not entries:
            return None
        if unrelated:
            raise ServerError(
                error=InvalidParamsError(
                    message="interrupt responses cannot be mixed with other content"
                )
            ) from None
        return entries

    @staticmethod
    def _runtime_message(message: Message) -> dict[str, Any]:
        content: list[dict[str, Any]] = []
        for part in message.parts:
            root = part.root
            if isinstance(root, TextPart):
                content.append({"type": "text", "text": root.text})
            elif isinstance(root, DataPart):
                content.append({"type": "text", "text": json.dumps(root.data, ensure_ascii=False)})
            elif isinstance(root, FilePart):
                file = root.file
                raw = getattr(file, "bytes", None)
                uri = getattr(file, "uri", None)
                mime = getattr(file, "mime_type", None) or "application/octet-stream"
                name = getattr(file, "name", None) or "file"
                if raw and str(mime).startswith("image/"):
                    content.append(
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{mime};base64,{raw}"},
                        }
                    )
                elif raw:
                    content.append(
                        {
                            "type": "input_file",
                            "file": {
                                "filename": name,
                                "file_data": f"data:{mime};base64,{raw}",
                            },
                        }
                    )
                else:
                    content.append(
                        {
                            "type": "text",
                            "text": f"[File: {name} ({mime})] {uri or ''}".strip(),
                        }
                    )
        return {
            "id": message.message_id,
            "role": "user" if message.role == Role.user else "assistant",
            "content": content,
        }

    @staticmethod
    def _result_parts(result: dict[str, Any]) -> list[Part]:
        messages = result.get("messages")
        if isinstance(messages, list):
            for message in reversed(messages):
                role = message.get("role") if isinstance(message, dict) else None
                content = message.get("content") if isinstance(message, dict) else None
                if role != "assistant" or not isinstance(content, list):
                    continue
                parts: list[Part] = []
                for block in content:
                    if isinstance(block, dict) and isinstance(block.get("text"), str):
                        parts.append(Part(root=TextPart(text=block["text"])))
                    elif isinstance(block, dict):
                        parts.append(Part(root=DataPart(data=block)))
                if parts:
                    return parts
        return [Part(root=DataPart(data={"result": jsonable(result)}))]
