"""Adapt a workspace output schema to Strands' native structured-output lifecycle."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from jsonschema import Draft202012Validator
from pydantic import BaseModel, ConfigDict, model_validator
from strands import Agent
from strands.middleware import InvokeModelContext, InvokeModelStage

from meldfabric.config.models import StructuredOutputConfig
from meldfabric.config.output_schema import apply_defaults, output_schema
from meldfabric.config.structured import validate_json_value

# Strands otherwise allows an unbounded number of invalid output tool calls.
OUTPUT_ATTEMPTS = 3


def build_output_model(config: StructuredOutputConfig) -> type[BaseModel] | None:
    if not config.enabled:
        return None
    schema = output_schema(config.json_schema)
    validator = Draft202012Validator(schema)

    class SchemaOutput(BaseModel):
        # The schema owns field names, extra keys and types. Never coerce model output.
        model_config = ConfigDict(extra="allow")

        @classmethod
        def model_json_schema(cls, *args: Any, **kwargs: Any) -> dict[str, Any]:
            return deepcopy(schema)

        @model_validator(mode="before")
        @classmethod
        def validate_output(cls, value: Any) -> Any:
            data = apply_defaults(validate_json_value(value), schema)
            if error := next(validator.iter_errors(data), None):
                raise ValueError(f"{error.json_path}: {error.message}")
            return data

    SchemaOutput.__name__ = config.name
    SchemaOutput.__doc__ = config.description or schema.get("description")
    return SchemaOutput


def bind_output_schema(agent: Agent, model: type[BaseModel]) -> None:
    # Strands 1.64 flattens its tool schema, dropping additionalProperties and
    # making optional properties nullable. Use public middleware to send the same
    # contract we validate, without modifying the SDK's shared tool cache.
    def supply_schema(context: InvokeModelContext) -> InvokeModelContext:
        for tool in context.tool_specs:
            if tool["name"] == model.__name__:
                tool["inputSchema"] = {"json": model.model_json_schema()}
        return context

    agent.add_middleware(InvokeModelStage.Input, supply_schema)
