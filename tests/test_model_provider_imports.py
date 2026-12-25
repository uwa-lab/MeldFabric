from __future__ import annotations

import asyncio
import builtins

import pytest

from meldfabric.config.models import ModelProvider, ModelResource
from meldfabric.errors import OptionalDependencyError
from meldfabric.models.registry import ModelAdapterRegistry, OpenAICompatibleAdapter


@pytest.mark.parametrize("protocol", ["chat_completions", "responses"])
def test_only_responses_requires_the_responses_sdk(monkeypatch, protocol):
    original_import = builtins.__import__

    def import_without_responses(name, *args, **kwargs):
        if name == "strands.models.openai_responses":
            raise ImportError("Responses requires openai>=2.0.0")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", import_without_responses)
    provider = ModelProvider(name="test", base_url="https://model.invalid/v1")
    model = ModelResource(provider_ref=provider.id, model_name="test", protocol=protocol)
    adapter = OpenAICompatibleAdapter()
    if protocol == "responses":
        with pytest.raises(OptionalDependencyError, match=r"openai>=2\.0\.0"):
            adapter.build_strands(provider, model, api_key="test-key")
    else:
        native = adapter.build_strands(provider, model, api_key="test-key")
        assert native.get_config()["model_id"] == "test"


@pytest.mark.asyncio
async def test_concurrent_model_calls_reuse_only_their_revisions_client(monkeypatch):
    clients = []

    class Client:
        def __init__(self, **kwargs):
            self.closed = False
            clients.append(self)

        async def close(self):
            self.closed = True

    class Secrets:
        async def get_secret(self, secret_id):
            return "test-key"

    monkeypatch.setattr("openai.AsyncOpenAI", Client)
    registry = ModelAdapterRegistry()
    provider = ModelProvider(
        name="test", base_url="https://model.invalid/v1", api_key_secret_ref="test-key"
    )
    model = ModelResource(provider_ref=provider.id, model_name="test", protocol="chat_completions")

    async def build(revision):
        return await registry.build_strands(provider, model, secrets=Secrets(), revision=revision)

    models = await asyncio.gather(*(build(1) for _ in range(20)))
    assert len(clients) == 1
    assert len({id(item) for item in models}) == 20
    await build(2)
    await registry.prune_clients({1, 2})
    assert [client.closed for client in clients] == [False, False]
    await registry.prune_clients({2})
    await build(2)
    assert [client.closed for client in clients] == [True, False]
    await registry.prune_clients(set())
    assert all(client.closed for client in clients)
