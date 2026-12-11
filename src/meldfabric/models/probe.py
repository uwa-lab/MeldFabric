"""Stateless model configuration checks for the authenticated administrator."""

from __future__ import annotations

import asyncio
from typing import Any

from meldfabric.config.models import ModelProvider, ModelResource
from meldfabric.models.diagnostics import model_diagnostic_error
from meldfabric.models.registry import ModelAdapterRegistry


async def probe_model(
    adapters: ModelAdapterRegistry,
    provider: ModelProvider,
    model: ModelResource,
    *,
    api_key: str | None,
) -> dict[str, Any]:
    adapter = adapters.get(provider.adapter)
    tools_enabled = model.capabilities.tool_calling is not False
    try:
        if model.category == "embedding":
            result = await adapters.invoke(
                provider, model, {"input": "Model connection check"}, api_key=api_key
            )
            return {
                "ok": True,
                "protocol": "embeddings",
                "dimensions": len(result["data"][0]["embedding"]),
            }
        if model.category == "rerank":
            result = await adapters.invoke(
                provider,
                model,
                {
                    "query": "What is the capital of France?",
                    "documents": ["Paris is the capital of France.", "Ice melts when heated."],
                },
                api_key=api_key,
            )
            return {"ok": True, "protocol": "rerank", "ranked_documents": len(result["results"])}

        from strands import Agent, tool

        native_model = await asyncio.to_thread(
            adapter.build_strands,
            provider,
            model,
            api_key=api_key,
        )

        @tool(name="configuration_probe")
        def configuration_probe() -> str:
            """A harmless tool exposed only while testing model configuration."""

            return "OK"

        agent = await asyncio.to_thread(
            Agent,
            model=native_model,
            tools=[configuration_probe] if tools_enabled else [],
            system_prompt="Reply briefly with OK. Do not call any tools.",
            callback_handler=None,
        )
        received = False
        try:
            # Consume the stream too: a successful HTTP header alone is insufficient.
            async with asyncio.timeout(model.timeout_seconds or provider.timeout_seconds):
                async for event in agent.stream_async("Reply with OK."):
                    received |= bool(event.get("data") or event.get("result"))
        finally:
            await agent.shutdown_async()
        if not received:
            return {
                "ok": False,
                "error": {
                    "code": "MODEL_EMPTY_RESPONSE",
                    "message": "The model returned no content",
                },
            }
    except Exception as exc:
        return {"ok": False, "error": model_diagnostic_error(exc, provider, api_key=api_key)}
    return {
        "ok": True,
        "protocol": model.protocol,
        "tools": tools_enabled,
    }
