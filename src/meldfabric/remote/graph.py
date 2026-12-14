"""Expose a single A2A invocation as a Strands Graph node."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Any, cast

from strands.agent.agent_result import AgentResult
from strands.telemetry.metrics import EventLoopMetrics
from strands.types._events import AgentResultEvent
from strands.types.agent import AgentInput

from meldfabric.errors import RemoteAgentError, RemoteInteractionNotSupportedError
from meldfabric.remote.a2a_client import A2ARemoteClient

logger = logging.getLogger(__name__)


class RemoteGraphNode:
    def __init__(self, client: A2ARemoteClient, *, name: str) -> None:
        self.client = client
        self.name = name

    def __call__(self, prompt: AgentInput = None, **kwargs: Any) -> AgentResult:
        return asyncio.run(self.invoke_async(prompt, **kwargs))

    async def invoke_async(self, prompt: AgentInput = None, **kwargs: Any) -> AgentResult:
        del kwargs
        if isinstance(prompt, str):
            text = prompt
        elif isinstance(prompt, list):
            blocks = cast(list[dict[str, Any]], prompt)
            text = "\n".join(
                value for block in blocks if isinstance(value := block.get("text"), str)
            )
        else:
            raise ValueError("A2A Graph nodes require text input")
        result = await self.client.invoke(text)
        if result.input_required:
            if result.task_id:
                try:
                    await self.client.cancel(task_id=result.task_id)
                except RemoteAgentError:
                    logger.warning("Could not cancel remote Graph task %s", result.task_id)
            raise RemoteInteractionNotSupportedError(
                "An A2A Graph node cannot resume a remote task awaiting input"
            )
        return AgentResult(
            stop_reason="end_turn",
            message={"role": "assistant", "content": [{"text": result.text}]},
            metrics=EventLoopMetrics(),
            state={},
        )

    async def stream_async(
        self, prompt: AgentInput = None, **kwargs: Any
    ) -> AsyncIterator[AgentResultEvent]:
        yield AgentResultEvent(await self.invoke_async(prompt, **kwargs))
