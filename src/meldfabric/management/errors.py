"""One English error response for request, configuration and HTTP failures."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from meldfabric.errors import format_error_message


def validation_details(errors: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Keep field locations and reasons without echoing the submitted configuration."""
    return {
        "errors": [
            {"type": error["type"], "loc": list(error["loc"]), "msg": error["msg"]}
            for error in errors
        ]
    }


def error_payload(
    code: str, message: str, details: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    details = dict(details or {})
    if errors := details.get("errors"):
        details.update(validation_details(errors))
    return {
        "error": {
            "code": code,
            "message": format_error_message(message, details),
            "details": details,
        }
    }
