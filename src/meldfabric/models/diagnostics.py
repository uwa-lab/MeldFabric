"""Readable, credential-redacted model errors for administrator diagnostics."""

from __future__ import annotations

import re
from contextlib import suppress

import httpx

from meldfabric.config.models import ModelProvider
from meldfabric.errors import ModelServiceError, ModelTimeoutError, public_run_error


def model_diagnostic_error(
    exc: Exception, provider: ModelProvider, *, api_key: str | None
) -> dict[str, str]:
    from openai import APIStatusError

    error = public_run_error(exc)
    body = None
    if isinstance(exc, APIStatusError):
        body = exc.body
    elif isinstance(exc, httpx.HTTPStatusError):
        error = ModelServiceError(
            f"The model service returned HTTP {exc.response.status_code} "
            f"({exc.response.reason_phrase})"
        )
        with suppress(ValueError):
            body = exc.response.json()
    elif isinstance(exc, (TimeoutError, httpx.TimeoutException)):
        error = ModelTimeoutError("The model service request timed out")
    elif isinstance(exc, httpx.RequestError):
        error = ModelServiceError(f"Cannot connect to the model service: {type(exc).__name__}")
    elif isinstance(exc, (TypeError, ValueError)):
        error = ModelServiceError(f"Invalid model configuration or response: {exc}")

    message = error.message
    if isinstance(body, dict):
        upstream = body.get("error", body)
        if isinstance(upstream, dict) and isinstance(upstream.get("message"), str):
            message = upstream["message"]
    for value in (api_key, provider.base_url, *provider.headers.values()):
        if value:
            message = message.replace(value, "[REDACTED]")
    message = re.sub(r"(?i)\bBearer\s+\S+|\bsk-[\w-]+", "[REDACTED]", message)
    return {"code": error.code, "message": message[:2000]}
