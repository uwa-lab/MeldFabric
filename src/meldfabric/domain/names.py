"""Validate names and identifiers without rewriting caller-provided values."""

from __future__ import annotations

import re
import unicodedata

IDENTIFIER_PATTERN = r"[A-Za-z][A-Za-z0-9_.-]{0,127}"
TOOL_NAME_PATTERN = r"[a-zA-Z0-9_-]{1,64}"


def resource_name(value: str) -> str:
    """Preserve user-facing names verbatim, including Unicode and spaces."""
    if not value.strip():
        raise ValueError("name must not be blank")
    if any(unicodedata.category(char) == "Cc" for char in value):
        raise ValueError("name must not contain control characters")
    return value


def resolve_agent_tool_name(alias: str | None, agent: str, owner: str) -> str:
    """Only a delegation tool needs a provider-compatible name."""
    if alias is not None:
        return alias
    if not re.fullmatch(TOOL_NAME_PATTERN, agent):
        raise ValueError(
            f"Set a tool name for Agent {agent!r} in {owner!r}. "
            f"Tool names must match {TOOL_NAME_PATTERN}."
        )
    return agent


def version_name(value: str) -> str:
    if not 1 <= len(value) <= 128:
        raise ValueError("Prompt version names must contain 1-128 characters")
    if any(c.isspace() or unicodedata.category(c) == "Cc" for c in value):
        raise ValueError("Prompt version names cannot contain whitespace or control characters")
    return value


def http_header_name(value: str) -> str:
    if not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", value):
        raise ValueError("HTTP header name must be a valid token without whitespace")
    return value


def http_headers(value: dict[str, str]) -> dict[str, str]:
    seen: set[str] = set()
    for key, item in value.items():
        http_header_name(key)
        if "\r" in item or "\n" in item:
            raise ValueError("HTTP header values must not contain CR or LF")
        if key.lower() in seen:
            raise ValueError("duplicate HTTP header names (case-insensitive)")
        seen.add(key.lower())
    return value


def management_path(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("management.path must be a string")
    if not value.startswith("/") or value == "/":
        raise ValueError("management.path must be an absolute non-root URL path")
    if any(part in {"", ".", ".."} for part in value[1:].split("/")):
        raise ValueError("management.path must not contain empty, '.' or '..' segments")
    if not re.fullmatch(r"/[A-Za-z0-9_./~-]+", value):
        raise ValueError(
            "management.path requires URL-safe ASCII segments without query or fragment"
        )
    return value
