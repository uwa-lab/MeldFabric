"""Import-path loading for trusted deployment objects."""

from __future__ import annotations

import importlib
import inspect
from typing import Any

from meldfabric.errors import ConfigurationError


def load_instance(path: str, expected_type: type[Any], *, parameter: str) -> Any:
    """Resolve an instance, class or zero-argument factory from ``module:attribute``."""

    module_name, separator, attribute = path.partition(":")
    if not separator or not module_name or not attribute:
        raise ConfigurationError(
            f"{parameter} must use the form 'module:attribute'", details={parameter: path}
        )
    try:
        candidate: Any = importlib.import_module(module_name)
        for name in attribute.split("."):
            candidate = getattr(candidate, name)
        if inspect.isclass(candidate) or not isinstance(candidate, expected_type):
            candidate = candidate()
        if not isinstance(candidate, expected_type):
            raise TypeError(f"expected an instance of {expected_type.__name__}")
    except Exception as exc:
        raise ConfigurationError(
            f"failed to load {parameter} {path!r}: {exc}", details={parameter: path}
        ) from exc
    return candidate
