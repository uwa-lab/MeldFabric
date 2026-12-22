"""Log completed HTTP operations without reading bodies, query strings or credentials."""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING
from uuid import uuid4

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from meldfabric.runtime.logging import elapsed_ms, log_context

if TYPE_CHECKING:
    from meldfabric.app import AgentKit

logger = logging.getLogger(__name__)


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
                logger.exception(
                    "HTTP request failed operation=%s status=%d",
                    getattr(scope.get("route"), "name", "-"),
                    status,
                )
                raise
            operation = getattr(scope.get("route"), "name", None)
            if not operation:
                operation = "a2a" if scope["path"].startswith("/a2a/") else "unmatched"
            if status < 400 and scope["method"] in {"GET", "HEAD", "OPTIONS"}:
                return
            level = (
                logging.ERROR
                if status >= 500
                else logging.WARNING
                if status >= 400
                else logging.INFO
            )
            logger.log(
                level,
                "HTTP %s operation=%s status=%d code=%s duration_ms=%d",
                scope["method"],
                operation,
                status,
                scope.get("meldfabric.error_code", "-"),
                elapsed_ms(started),
            )
