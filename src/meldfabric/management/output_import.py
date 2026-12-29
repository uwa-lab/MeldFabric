"""Preview output schemas without executing code or saving pasted examples."""

from __future__ import annotations

import ast
import json
from typing import Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, create_model
from pydantic.errors import PydanticUserError
from pydantic_core import SchemaError

from meldfabric.config.output_schema import Schema, output_schema
from meldfabric.config.structured import validate_json_value
from meldfabric.errors import ConfigurationError

_TYPES = {"str": str, "int": int, "float": float, "bool": bool, "None": type(None)}
_FIELD_OPTIONS = {
    "default",
    "description",
    "title",
    "min_length",
    "max_length",
    "pattern",
    "gt",
    "ge",
    "lt",
    "le",
    "multiple_of",
    "examples",
}


def _annotation(node: ast.expr, models: dict[str, type[BaseModel]]) -> Any:
    if isinstance(node, ast.Name):
        if node.id in _TYPES:
            return _TYPES[node.id]
        if node.id in models:
            return models[node.id]
    if isinstance(node, ast.Constant) and node.value is None:
        return type(None)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return _annotation(node.left, models) | _annotation(node.right, models)
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
        kind = node.value.id
        args = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        if kind == "Literal":
            constants = tuple(validate_json_value(ast.literal_eval(arg)) for arg in args)
            if all(isinstance(value, (str, bool, int)) for value in constants):
                return Literal.__getitem__(constants)
        elif kind in ("list", "List") and len(args) == 1:
            return list.__class_getitem__(_annotation(args[0], models))
        elif kind in ("dict", "Dict") and len(args) == 2 and _annotation(args[0], models) is str:
            return dict.__class_getitem__((str, _annotation(args[1], models)))
        elif kind == "Optional" and len(args) == 1:
            return _annotation(args[0], models) | None
        elif kind == "Union":
            return Union.__getitem__(tuple(_annotation(arg, models) for arg in args))
    raise ValueError(
        f"Line {node.lineno}: unsupported type. Declare nested models first or paste JSON Schema"
    )


def _literal(node: ast.expr) -> Any:
    if isinstance(node, ast.Constant) and node.value is Ellipsis:
        return ...
    try:
        return validate_json_value(ast.literal_eval(node))
    except (ValueError, TypeError) as exc:
        raise ValueError(f"Line {node.lineno}: expected a literal value") from exc


def _field(node: ast.expr | None) -> Any:
    if node is None:
        return ...
    if not isinstance(node, ast.Call):
        return _literal(node)
    if not isinstance(node.func, ast.Name) or node.func.id != "Field" or len(node.args) > 1:
        raise ValueError(f"Line {node.lineno}: only Field(...) declarations are supported")
    options = {}
    for item in node.keywords:
        if not item.arg or item.arg not in _FIELD_OPTIONS or item.arg in options:
            raise ValueError(
                f"Line {item.lineno}: unsupported or repeated Field argument {item.arg!r}"
            )
        options[item.arg] = _literal(item.value)
    if node.args:
        if "default" in options:
            raise ValueError(f"Line {node.lineno}: duplicate default")
        options["default"] = _literal(node.args[0])
    return Field(**options)


def _model_config(node: ast.expr) -> ConfigDict:
    match node:
        case (
            ast.Call(
                func=ast.Name(id="ConfigDict"),
                args=[],
                keywords=[ast.keyword(arg="extra", value=value)],
            )
            | ast.Dict(keys=[ast.Constant(value="extra")], values=[value])
        ):
            extra = _literal(value)
        case _:
            raise ValueError(f"Line {node.lineno}: only model_config with 'extra' is supported")
    if extra not in ("allow", "forbid"):
        raise ValueError(f"Line {node.lineno}: extra must be 'allow' or 'forbid'")
    return ConfigDict(extra=extra)


def _python_schema(source: str) -> Schema:
    """Only known types and literal values reach Pydantic. Never resolve imports or forward refs."""
    models: dict[str, type[BaseModel]] = {}
    for node in ast.parse(source).body:
        if isinstance(node, ast.ImportFrom) and node.module in ("pydantic", "typing", "__future__"):
            continue
        if not (
            isinstance(node, ast.ClassDef)
            and len(node.bases) == 1
            and isinstance(node.bases[0], ast.Name)
            and node.bases[0].id == "BaseModel"
            and not node.decorator_list
            and not node.keywords
        ):
            raise ValueError(f"Line {node.lineno}: expected a BaseModel class")
        if node.name in models or node.name in _TYPES:
            raise ValueError(f"Line {node.lineno}: duplicate or reserved class name {node.name!r}")
        fields: dict[str, Any] = {}
        config = None
        for child in node.body:
            if (
                isinstance(child, ast.Expr)
                and isinstance(child.value, ast.Constant)
                and isinstance(child.value.value, str)
            ):
                continue
            if (
                isinstance(child, ast.Assign)
                and len(child.targets) == 1
                and isinstance(child.targets[0], ast.Name)
                and child.targets[0].id == "model_config"
            ):
                if config is not None:
                    raise ValueError(f"Line {child.lineno}: duplicate model_config")
                config = _model_config(child.value)
                continue
            if not isinstance(child, ast.AnnAssign) or not isinstance(child.target, ast.Name):
                raise ValueError(f"Line {child.lineno}: expected a typed field declaration")
            name = child.target.id
            if name.startswith("_") or name in fields or hasattr(BaseModel, name):
                raise ValueError(f"Line {child.lineno}: duplicate or reserved field {name!r}")
            fields[name] = (_annotation(child.annotation, models), _field(child.value))
        # Match newly authored objects and examples. A dict[str, T] keeps its value schema.
        models[node.name] = create_model(
            node.name,
            __doc__=ast.get_docstring(node),
            __config__=config or ConfigDict(extra="forbid"),
            **fields,
        )
    if not models:
        raise ValueError("Paste a Pydantic BaseModel declaration")
    return list(models.values())[-1].model_json_schema()


def _infer(values: list[Any]) -> Schema:
    """Infer all array entries together. Only keys common to every item are required."""
    if not values:
        return {}
    kinds = {
        str: "string",
        int: "integer",
        float: "number",
        bool: "boolean",
        dict: "object",
        list: "array",
        type(None): "null",
    }
    groups: dict[str, list[Any]] = {}
    for value in values:
        groups.setdefault(kinds[type(value)], []).append(value)
    if "number" in groups:
        groups["number"].extend(groups.pop("integer", []))
    if len(groups) > 1:
        return {"anyOf": [_infer(group) for group in groups.values()]}
    kind = next(iter(groups))
    if kind == "array":
        return {"type": kind, "items": _infer([item for value in values for item in value])}
    if kind != "object":
        return {"type": kind}
    columns: dict[str, list[Any]] = {}
    for value in values:
        for name, field in value.items():
            columns.setdefault(name, []).append(field)
    return {
        "type": kind,
        "properties": {name: _infer(column) for name, column in columns.items()},
        "required": [name for name, column in columns.items() if len(column) == len(values)],
        "additionalProperties": False,
    }


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key {key!r}")
        result[key] = value
    return result


def preview_output_schema(kind: Literal["schema", "example", "python"], source: str) -> Schema:
    try:
        if kind == "python":
            return output_schema(_python_schema(source))
        data = validate_json_value(json.loads(source, object_pairs_hook=_unique_object))
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object at the root")
        if kind == "example":
            data = _infer([data])
        output_schema(data)
        return data
    except (
        SyntaxError,
        ValueError,
        TypeError,
        RecursionError,
        OverflowError,
        PydanticUserError,
        SchemaError,
    ) as exc:
        raise ConfigurationError(f"Cannot import structured output: {exc}") from exc
