"""Runtime values shared by the Agent compiler, executor, and protocols."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from meldfabric.domain.serialization import jsonable
from meldfabric.errors import InterruptResumeError, RunLeaseLostError

if TYPE_CHECKING:
    from meldfabric.storage import RuntimeLease, StoredAgentRun, SystemRepository


@dataclass(frozen=True, slots=True)
class NativeExecutionResult:
    executable_id: str
    output: str
    messages: list[dict[str, Any]]
    state: dict[str, Any]
    stop_reason: str | None
    interrupts: list[dict[str, Any]]
    structured_output: Any = None
    metrics: Any = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "executable_id": self.executable_id,
            "output": self.output,
            "messages": self.messages,
            "state": self.state,
            "stop_reason": self.stop_reason,
            "interrupts": self.interrupts,
            "structured_output": jsonable(self.structured_output),
            "metrics": jsonable(self.metrics),
        }


@dataclass(frozen=True, slots=True)
class ResumeInput:
    """An already validated reply to one particular persisted interruption."""

    paused: StoredAgentRun
    responses: list[dict[str, Any]]

    @classmethod
    def prepare(cls, paused: StoredAgentRun, entries: list[dict[str, Any]]) -> ResumeInput:
        responses = []
        seen: set[str] = set()
        for entry in entries:
            interrupt_id = str(entry.get("interrupt_id") or "")
            if not interrupt_id or interrupt_id in seen:
                raise InterruptResumeError("interrupt responses require unique interrupt ids")
            if interrupt_id not in paused.interrupt_ids:
                raise InterruptResumeError("the interrupt id does not belong to this pending run")
            seen.add(interrupt_id)
            payload = entry.get("payload")
            if entry.get("status") == "cancelled":
                payload = False
            if payload is None:
                raise InterruptResumeError("interrupt response payload cannot be null")
            responses.append(
                {
                    "interruptResponse": {
                        "interruptId": interrupt_id,
                        "response": payload,
                    }
                }
            )
        if not responses:
            raise InterruptResumeError("at least one interrupt response is required")
        return cls(paused, responses)


@dataclass(slots=True)
class ActiveRun:
    record: StoredAgentRun
    lease: RuntimeLease
    system_repository: SystemRepository
    resuming: StoredAgentRun | None = None
    abort_error: Exception | None = None
    abandoned: bool = False
    cancel_requested: bool = False
    cancel_native: Callable[[], None] | None = None
    deadline: asyncio.TimerHandle | None = None
    write_until: float = 0.0
    events: asyncio.Queue[tuple[str, Any]] = field(default_factory=lambda: asyncio.Queue(maxsize=1))

    @property
    def run_id(self) -> str:
        return self.record.run_id

    @property
    def key(self) -> tuple[str, str, str]:
        return self.lease.agent_id, self.lease.user_id, self.lease.thread_id

    def check_writer(self) -> None:
        if time.monotonic() >= self.write_until or self.abort_error is not None or self.abandoned:
            raise RunLeaseLostError("the run no longer owns this session")

    def request_cancel(self, error: Exception | None = None) -> None:
        if error is not None:
            self.abort_error = error
        if self.cancel_requested:
            return
        self.cancel_requested = True
        if self.events.empty():
            self.events.put_nowait(("cancel", None))
        if self.cancel_native is not None:
            self.cancel_native()


__all__ = ["ActiveRun", "NativeExecutionResult", "ResumeInput"]
