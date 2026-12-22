"""Read-only Strands observers. A run can include several agents and concurrent nodes."""

from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from strands.hooks import (
    AfterModelCallEvent,
    AfterToolCallEvent,
    BeforeModelCallEvent,
    BeforeNodeCallEvent,
    BeforeToolCallEvent,
    HookOrder,
    HookProvider,
    HookRegistry,
)

from meldfabric.runtime.logging import elapsed_ms, log_context, log_event


@dataclass
class RunLog:
    run_id: str
    endpoint_id: str
    endpoint: str = ""
    model_calls: int = 0
    tool_calls: int = 0
    started: float = field(default_factory=time.perf_counter)

    @contextmanager
    def observe(self, revision: int) -> Iterator[None]:
        token = _run.set(self)
        try:
            with log_context(
                run_id=self.run_id, endpoint_id=self.endpoint_id, config=str(revision)
            ):
                yield
        finally:
            _run.reset(token)

    def finish(
        self,
        status: str,
        *,
        level: int = logging.INFO,
        exc_info: bool = False,
        **fields: str | int | None,
    ) -> None:
        label = f' for "{self.endpoint}"' if self.endpoint else ""
        log_event(
            "Endpoint",
            f"Run {status}{label}",
            level=level,
            exc_info=exc_info,
            run_id=self.run_id,
            endpoint_id=self.endpoint_id,
            duration_ms=elapsed_ms(self.started),
            model_calls=self.model_calls,
            tool_calls=self.tool_calls,
            **fields,
        )


_run: ContextVar[RunLog | None] = ContextVar("meldfabric_run_log", default=None)


class AgentLogHooks(HookProvider):
    def __init__(self, agent: str, model: str, agent_id: str, model_id: str | None) -> None:
        self.agent = agent
        self.model = model
        self.agent_id = agent_id
        self.model_id = model_id
        self.model_start = 0.0

    def register_hooks(self, registry: HookRegistry, **_kwargs: Any) -> None:
        registry.add_callback(BeforeModelCallEvent, self.before_model, order=HookOrder.SDK_LAST)
        registry.add_callback(AfterModelCallEvent, self.after_model, order=HookOrder.SDK_LAST)
        # An intervention may suspend execution before a tool is dispatched.
        registry.add_callback(BeforeToolCallEvent, self.before_tool, order=HookOrder.SDK_FIRST)
        registry.add_callback(AfterToolCallEvent, self.after_tool, order=HookOrder.SDK_LAST)

    def before_model(self, event: BeforeModelCallEvent) -> None:
        self.model_start = time.perf_counter()
        run = _run.get()
        if run and not event.cancel:
            run.model_calls += 1
        status = "blocked" if event.cancel else "started"
        log_event(
            "Model",
            f'Request {status} · "{self.agent}" → "{self.model}"',
            agent_id=self.agent_id,
            model_id=self.model_id,
        )

    def after_model(self, event: AfterModelCallEvent) -> None:
        exc = event.exception
        status = "retry" if event.retry else "failed" if exc else "completed"
        log_event(
            "Model",
            f'Request {status} · "{self.agent}" → "{self.model}"',
            level=logging.WARNING if exc or event.retry else logging.INFO,
            agent_id=self.agent_id,
            model_id=self.model_id,
            duration_ms=elapsed_ms(self.model_start) if self.model_start else None,
            error=type(exc).__name__ if exc else None,
            status=getattr(exc, "status_code", None),
        )

    def before_tool(self, event: BeforeToolCallEvent) -> None:
        log_event(
            "Tool",
            f'"{self.agent}" requested "{event.tool_use.get("name")}"',
            agent_id=self.agent_id,
            call_id=event.tool_use.get("toolUseId"),
        )

    def after_tool(self, event: AfterToolCallEvent) -> None:
        if event.cancel_message is not None:
            status = "blocked"
        elif event.retry:
            status = "retry"
        elif event.exception or event.result.get("status") == "error":
            status = "failed"
        else:
            status = "completed"
        run = _run.get()
        if run and status != "blocked":
            run.tool_calls += 1
        log_event(
            "Tool",
            f'"{event.tool_use.get("name")}" {status} for "{self.agent}"',
            level=logging.WARNING if status in {"retry", "failed"} else logging.INFO,
            agent_id=self.agent_id,
            call_id=event.tool_use.get("toolUseId"),
            duration_ms=round(event.duration * 1000) if event.duration is not None else None,
            error=type(event.exception).__name__ if event.exception else None,
        )


class NodeLogHooks(HookProvider):
    """Observe node admission directly and read outcomes from the native event stream."""

    def __init__(self, area: str, names: dict[str, str]) -> None:
        self.area = area
        self.names = names

    def register_hooks(self, registry: HookRegistry, **_kwargs: Any) -> None:
        registry.add_callback(BeforeNodeCallEvent, self.before_node)

    def before_node(self, event: BeforeNodeCallEvent) -> None:
        name = self.names.get(event.node_id, event.node_id)
        log_event(self.area, f'Node started "{name}"', node_id=event.node_id)

    def on_stream(self, event: dict[str, Any]) -> None:
        kind = event.get("type")
        if kind == "multiagent_handoff":

            def labels(keys: list[str]) -> str:
                return ", ".join(self.names.get(key, key) for key in keys)

            source = labels(event["from_node_ids"])
            target = labels(event["to_node_ids"])
            log_event(self.area, f'Node handoff "{source}" → "{target}"')
        elif kind == "multiagent_node_stop":
            key = event["node_id"]
            result = event["node_result"]
            status = result.status.value
            log_event(
                self.area,
                f'Node {status} "{self.names.get(key, key)}"',
                level=logging.ERROR if status == "failed" else logging.INFO,
                node_id=key,
                duration_ms=result.execution_time,
                error=type(result.result).__name__
                if isinstance(result.result, Exception)
                else None,
            )
        elif kind in {"multiagent_node_cancel", "multiagent_node_interrupt"}:
            key = event["node_id"]
            reason = "cancelled" if kind == "multiagent_node_cancel" else "interrupted"
            log_event(self.area, f'Node {reason} "{self.names.get(key, key)}"', node_id=key)
