"""Runtime values shared by the Agent compiler, executor, and protocols."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from meldfabric.domain.serialization import jsonable
from meldfabric.errors import RunLeaseLostError

if TYPE_CHECKING:
    from meldfabric.storage import RuntimeLease, SystemRepository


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
class PausedRun:
    run_id: str
    revision: int
    record_id: str | None = None
    origin_run_id: str | None = None


@dataclass(slots=True)
class ActiveRun:
    run_id: str
    endpoint_id: str
    user_id: str
    thread_id: str
    record_id: str
    revision: int
    system_repository: SystemRepository
    lease: RuntimeLease
    internal_thread_id: str
    origin_run_id: str | None = None
    abort_error: Exception | None = None
    abandoned: bool = False
    cancel_requested: bool = False
    cancel_native: Callable[[], None] | None = None
    deadline: asyncio.TimerHandle | None = None
    write_until: float = 0.0
    events: asyncio.Queue[tuple[str, Any]] = field(default_factory=lambda: asyncio.Queue(maxsize=1))

    @property
    def key(self) -> tuple[str, str, str]:
        return self.endpoint_id, self.user_id, self.thread_id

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


__all__ = ["ActiveRun", "NativeExecutionResult", "PausedRun"]
