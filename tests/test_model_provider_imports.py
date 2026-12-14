from __future__ import annotations

import builtins

import pytest

from meldfabric.config.models import ModelProvider, ModelResource
from meldfabric.errors import OptionalDependencyError
from meldfabric.models.registry import OpenAICompatibleAdapter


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
