"""Read-only Strands observers, instantiated with each execution."""

from __future__ import annotations

import logging
import time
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

from meldfabric.runtime.logging import elapsed_ms

logger = logging.getLogger(__name__)


class AgentLogHooks(HookProvider):
    def __init__(self, agent_id: str, model_id: str | None) -> None:
        self.agent_id = agent_id
        self.model_id = model_id
        self.model_start = 0.0

    def register_hooks(self, registry: HookRegistry, **_kwargs: Any) -> None:
        registry.add_callback(BeforeModelCallEvent, self.before_model, order=HookOrder.SDK_LAST)
        registry.add_callback(AfterModelCallEvent, self.after_model, order=HookOrder.SDK_LAST)
        # Capture intent before an intervention can interrupt the tool call.
        registry.add_callback(BeforeToolCallEvent, self.before_tool, order=HookOrder.SDK_FIRST)
        registry.add_callback(AfterToolCallEvent, self.after_tool, order=HookOrder.SDK_LAST)

    def before_model(self, event: BeforeModelCallEvent) -> None:
        self.model_start = time.perf_counter()
        logger.debug(
            "Model request %s agent_id=%s model_id=%s",
            "blocked" if event.cancel else "started",
            self.agent_id,
            self.model_id,
        )

    def after_model(self, event: AfterModelCallEvent) -> None:
        exc = event.exception
        status = "retry" if event.retry else "failed" if exc else "completed"
        logger.log(
            logging.WARNING if exc or event.retry else logging.INFO,
            "Model request %s agent_id=%s model_id=%s duration_ms=%s error=%s status=%s",
            status,
            self.agent_id,
            self.model_id,
            elapsed_ms(self.model_start) if self.model_start else "-",
            type(exc).__name__ if exc else "-",
            getattr(exc, "status_code", "-"),
        )

    def before_tool(self, event: BeforeToolCallEvent) -> None:
        logger.info(
            "Tool requested agent_id=%s tool=%s call_id=%s",
            self.agent_id,
            event.tool_use.get("name"),
            event.tool_use.get("toolUseId"),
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
        logger.log(
            logging.WARNING if status in {"retry", "failed"} else logging.INFO,
            "Tool %s agent_id=%s tool=%s call_id=%s duration_ms=%s error=%s",
            status,
            self.agent_id,
            event.tool_use.get("name"),
            event.tool_use.get("toolUseId"),
            round(event.duration * 1000) if event.duration is not None else "-",
            type(event.exception).__name__ if event.exception else "-",
        )


class NodeLogHooks(HookProvider):
    """Graph can buffer stream events until after the model runs. Observe admission directly."""

    def register_hooks(self, registry: HookRegistry, **_kwargs: Any) -> None:
        registry.add_callback(BeforeNodeCallEvent, self.before_node)

    def before_node(self, event: BeforeNodeCallEvent) -> None:
        logger.info("Node started node_id=%s", event.node_id)


def log_node_event(event: dict[str, Any]) -> None:
    """The native stream includes node status and handoffs omitted by AfterNodeCallEvent."""
    match event.get("type"):
        case "multiagent_node_stop":
            result = event["node_result"]
            status = result.status.value
            logger.log(
                logging.ERROR if status == "failed" else logging.INFO,
                "Node %s node_id=%s duration_ms=%d error=%s",
                status,
                event["node_id"],
                result.execution_time,
                type(result.result).__name__ if isinstance(result.result, Exception) else "-",
            )
        case "multiagent_handoff":
            logger.info("Node handoff from=%s to=%s", event["from_node_ids"], event["to_node_ids"])
        case "multiagent_node_cancel" | "multiagent_node_interrupt":
            logger.info("Node stopped node_id=%s reason=%s", event["node_id"], event["type"])
