"""The JSON Schema contract shared by the Agent editor and Strands runtime."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from jsonschema import Draft202012Validator

from meldfabric.config.structured import resolve_local_reference, validate_json_schema
from meldfabric.errors import ConfigurationError

Schema = dict[str, Any]


def output_schema(source: Schema, *, enabled: bool = True) -> Schema:
    """Return an inline copy for Strands. Keep the original document in the configuration."""
    document = validate_json_schema(
        source, source="structured output JSON schema", require_object=True
    )
    if not enabled:
        return document
    remaining = 4096

    def expand(node: Any, path: str, trail: tuple[str, ...] = ()) -> Any:
        nonlocal remaining
        remaining -= 1
        if remaining < 0 or len(trail) > 64:
            raise ConfigurationError(
                "Structured output schema is too large after resolving references"
            )
        if isinstance(node, bool):
            return node
        if "$dynamicRef" in node:
            raise ConfigurationError(f"{path}: dynamic references are not supported")
        if "$ref" in node:
            ref = node["$ref"]
            if ref in trail:
                raise ConfigurationError(f"{path}: recursive output schemas are not supported")
            if node.keys() - {"$ref", "title", "description", "default", "examples"}:
                raise ConfigurationError(f"{path}: put constraints in the referenced schema")
            target = resolve_local_reference(document, ref)
            if not isinstance(target, dict):
                raise ConfigurationError(f"{path}: expected a schema object at {ref}")
            return expand(
                {**target, **{k: v for k, v in node.items() if k != "$ref"}}, path, (*trail, ref)
            )

        result = dict(node)
        for key in ("$defs", "definitions"):
            result.pop(key, None)
        for key in ("properties", "patternProperties", "dependentSchemas"):
            if key in node:
                result[key] = {
                    name: expand(child, f"{path}.{name}", trail)
                    for name, child in node[key].items()
                }
        for key in (
            "items",
            "additionalProperties",
            "contains",
            "propertyNames",
            "not",
            "if",
            "then",
            "else",
            "unevaluatedProperties",
            "unevaluatedItems",
        ):
            if key in node:
                result[key] = expand(node[key], f"{path}.{key}", trail)
        for key in ("anyOf", "oneOf", "allOf", "prefixItems"):
            if key in node:
                result[key] = [
                    expand(child, f"{path}.{key}[{i}]", trail) for i, child in enumerate(node[key])
                ]
        for name, field in result.get("properties", {}).items():
            if not name.strip() or not isinstance(field, dict):
                raise ConfigurationError(
                    f"{path}: each output field needs a name and a schema object"
                )
        if "properties" in result:
            missing = set(result.get("required", ())) - result["properties"].keys()
            if missing:
                raise ConfigurationError(f"{path}: undefined required field {sorted(missing)[0]!r}")
        if any(not isinstance(option, dict) for option in result.get("anyOf", ())):
            raise ConfigurationError(f"{path}: anyOf requires schema objects for structured output")
        for low, high in (
            ("minimum", "maximum"),
            ("minLength", "maxLength"),
            ("minItems", "maxItems"),
        ):
            if low in result and high in result and result[low] > result[high]:
                raise ConfigurationError(f"{path}: {low} must not exceed {high}")
        if "default" in result:
            error = next(Draft202012Validator(result).iter_errors(result["default"]), None)
            if error:
                raise ConfigurationError(f"{path}: invalid default. {error.message}")
        return result

    schema: Schema = expand(document, "$")
    if schema.get("type") != "object" or not schema.get("properties"):
        raise ConfigurationError(
            "Structured output requires type 'object' and at least one field in properties"
        )
    return schema


def apply_defaults(value: Any, schema: Schema) -> Any:
    """Fill omitted optional properties, never explicit null or missing required fields."""
    if value is None:
        return None
    for keyword in ("anyOf", "oneOf"):
        variants = [
            v for v in schema.get(keyword, []) if isinstance(v, dict) and v.get("type") != "null"
        ]
        if len(variants) == 1:
            value = apply_defaults(value, variants[0])
    if isinstance(value, list):
        prefix = schema.get("prefixItems", ())
        result = []
        for i, item in enumerate(value):
            child = prefix[i] if i < len(prefix) else schema.get("items")
            result.append(apply_defaults(item, child) if isinstance(child, dict) else item)
        return result
    if not isinstance(value, dict):
        return value
    data = dict(value)
    properties = schema.get("properties", {})
    additional = schema.get("additionalProperties")
    if isinstance(additional, dict) and not schema.get("patternProperties"):
        for name in data.keys() - properties.keys():
            data[name] = apply_defaults(data[name], additional)
    for name, field in properties.items():
        if name in data:
            data[name] = apply_defaults(data[name], field)
        elif "default" in field and name not in schema.get("required", ()):
            data[name] = apply_defaults(deepcopy(field["default"]), field)
    return data
