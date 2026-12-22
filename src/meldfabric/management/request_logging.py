"""Log completed HTTP operations without reading bodies, query strings or credentials."""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping, Sequence
from http import HTTPStatus
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from meldfabric.runtime.logging import elapsed_ms, log_context, log_event

if TYPE_CHECKING:
    from meldfabric.app import AgentKit


def validation_summary(errors: Sequence[Mapping[str, Any]]) -> str | None:
    """Report the first failing field and rule, never the submitted value or exception text."""
    if not errors:
        return None
    error = errors[0]
    rule = error["type"]
    if rule == "duplicate_name":
        # The workspace validator constructs this message from resource names alone.
        return str(error["msg"])
    path = ".".join(str(part) for part in error["loc"] if part != "body")
    reason = rule.replace("_", " ")
    return f"{path} ({reason})" if path else reason


class RequestLoggingMiddleware:
    def __init__(self, app: ASGIApp, *, agent_kit: AgentKit) -> None:
        self.app = app
        self.instance_id = agent_kit.agent_runtime.instance_id
        self.workspace_id = agent_kit.runtime_config.workspace.id

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = uuid4().hex
        started = time.perf_counter()
        status = 0

        async def send_response(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
            await send(message)

        with log_context(
            instance_id=self.instance_id, workspace_id=self.workspace_id, request_id=request_id
        ):
            try:
                await self.app(scope, receive, send_response)
            except Exception:
                log_event(
                    "HTTP",
                    f"{scope['method']} {getattr(scope.get('route'), 'name', 'unmatched')} failed",
                    level=logging.ERROR,
                    exc_info=True,
                    status=status or None,
                    duration_ms=elapsed_ms(started),
                )
                raise
            operation = getattr(scope.get("route"), "name", None)
            if not operation:
                operation = "a2a" if scope["path"].startswith("/a2a/") else "unmatched"
            if status < 400 and scope["method"] in {"GET", "HEAD", "OPTIONS"}:
                return
            level = logging.DEBUG
            if status >= 400:
                level = logging.ERROR if status >= 500 else logging.WARNING
            try:
                reason = HTTPStatus(status).phrase
            except ValueError:
                reason = ""
            log_event(
                "HTTP",
                f"{scope['method']} {operation} · {status} {reason}".rstrip(),
                level=level,
                code=scope.get("meldfabric.error_code"),
                reason=scope.get("meldfabric.validation"),
                duration_ms=elapsed_ms(started),
            )
