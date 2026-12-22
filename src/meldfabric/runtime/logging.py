"""Workspace-scoped service logging. Importing the library configures no handlers."""

from __future__ import annotations

import logging
import os
import re
import threading
import time
import traceback
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from copy import copy
from dataclasses import dataclass
from datetime import datetime
from logging.handlers import QueueHandler, QueueListener
from queue import Queue
from typing import TYPE_CHECKING

from concurrent_log_handler import ConcurrentRotatingFileHandler

if TYPE_CHECKING:
    from meldfabric.app import AgentKit
    from meldfabric.config.models import BaseResource

_context: ContextVar[dict[str, str] | None] = ContextVar("meldfabric_log_context", default=None)
_package = logging.getLogger("meldfabric")


@contextmanager
def log_context(**fields: str) -> Iterator[None]:
    token = _context.set({**(_context.get() or {}), **fields})
    try:
        yield
    finally:
        _context.reset(token)


def elapsed_ms(start: float) -> int:
    return round((time.perf_counter() - start) * 1000)


def log_event(
    area: str,
    message: str,
    *,
    level: int = logging.INFO,
    exc_info: bool = False,
    **fields: str | int | float | None,
) -> None:
    """Emit a human-readable event and explicitly selected, non-sensitive details."""
    _package.log(
        level, message, extra={"area": area, "details": fields}, exc_info=exc_info, stacklevel=2
    )


def resource_name(resource: BaseResource) -> str:
    return resource.display_name or resource.name or resource.id


class _WorkspaceQueue(QueueHandler):
    """Capture task-local fields and discard raw exceptions before crossing threads."""

    def __init__(self, queue: Queue[logging.LogRecord], kit: AgentKit) -> None:
        super().__init__(queue)
        self.kit = kit

    def prepare(self, record: logging.LogRecord) -> logging.LogRecord:
        item = copy(record)
        item.msg, item.args = record.getMessage(), None
        item.exc_info = item.exc_text = item.stack_info = None
        context = dict(_context.get() or {})
        workspace = context.pop("workspace_id", None)
        if not workspace and self.kit._workspace_ready:
            workspace = self.kit.runtime_config.workspace.id
        item.__dict__["workspace"] = workspace or "startup"
        details = {**getattr(record, "details", {}), **context}
        item.__dict__["details"] = details
        if record.exc_info and record.exc_info[0]:
            # SQL and provider exceptions can include credentials and entire requests.
            details["error"] = record.exc_info[0].__name__
            frames = [
                f"{frame.f_globals.get('__name__')}.{frame.f_code.co_name}:{line}"
                for frame, line in traceback.walk_tb(record.exc_info[2])
            ]
            if frames:
                details["at"] = " > ".join(frames[-6:])
        return item


_ID = re.compile(r"^([\w-]*?_)?([0-9a-f]{8})[0-9a-f]{24}$", re.ASCII | re.IGNORECASE)
_AREAS = {
    "agents": "Agent",
    "app": "Runtime",
    "config": "Config",
    "management": "Admin",
    "mcp": "MCP",
    "migrations": "Database",
    "protocols": "A2A",
    "registrations": "Extension",
    "remote": "A2A",
    "runtime": "Runtime",
    "skills": "Skill",
    "storage": "Storage",
}
_COLORS = {"DEBUG": 90, "INFO": 32, "WARN": 33, "ERROR": 31, "FATAL": 31}


def _clean(value: str) -> str:
    return (
        value.replace("\n", r"\n")
        .replace("\r", r"\r")
        .replace("\x1b", r"\x1b")
        .replace("\t", r"\t")
    )


class _Formatter(logging.Formatter):
    def __init__(self, *, console: bool = False, color: bool = False) -> None:
        super().__init__()
        self.console = console
        self.color = color

    def _paint(self, value: str, code: int) -> str:
        return f"\x1b[{code}m{value}\x1b[0m" if self.color else value

    def format(self, record: logging.LogRecord) -> str:
        stamp = (
            datetime.fromtimestamp(record.created)
            .astimezone()
            .isoformat(" ", timespec="milliseconds")
        )
        workspace = record.__dict__["workspace"]
        fields = record.__dict__["details"].copy()
        if self.console:
            stamp = stamp[11:23]
            workspace = _ID.sub(r"\1\2", workspace)
            for key in ("instance_id", "at", "session_ref", "binding_id"):
                fields.pop(key, None)
            if "run_id" in fields:
                for key in ("endpoint_id", "agent_id", "model_id", "target_id", "config"):
                    fields.pop(key, None)
            if record.levelno < logging.WARNING:
                fields.pop("request_id", None)
        else:
            fields["pid"] = record.process
        area = getattr(record, "area", None) or _AREAS.get(
            record.name.partition(".")[2].split(".")[0], "Runtime"
        )
        level = {"WARNING": "WARN", "CRITICAL": "FATAL"}.get(record.levelname, record.levelname)
        header = " ".join(
            (
                self._paint(f"[{_clean(workspace)}] [{stamp}]", 90),
                self._paint(f"[{level:<5}]", _COLORS.get(level, 90)),
                self._paint(f"[{area:<13}]", 36),
            )
        )
        parts = []
        if run := fields.pop("run_id", None):
            fields = {"run_id": run, **fields}
        for key, value in fields.items():
            if value is None:
                continue
            if self.console and key == "duration_ms":
                parts.append(f"{value}ms" if value < 1000 else f"{value / 1000:.2f}s")
                continue
            text = str(value)
            if self.console and (key == "id" or key.endswith("_id")):
                text = _ID.sub(r"\1\2", text)
            parts.append(f"{key}={_clean(text)}")
        suffix = self._paint(" | " + " ".join(parts), 90) if parts else ""
        return f"{header} {_clean(record.getMessage())}{suffix}"


@dataclass
class _Writer:
    queue: Queue[logging.LogRecord]
    stack: ExitStack
    users: int = 0


_writers: dict[str, _Writer] = {}
_lock = threading.Lock()
_restore = ExitStack()


def _start_writer(kit: AgentKit) -> _Writer:
    instance_id = kit.agent_runtime.instance_id
    directory = kit.repository.state_dir / "log"
    with ExitStack() as stack:
        outputs: list[logging.Handler] = []
        try:
            directory.mkdir(exist_ok=True)
            output = ConcurrentRotatingFileHandler(
                str(directory / "meldfabric.log"),
                maxBytes=50 * 1024 * 1024,
                backupCount=5,
                encoding="utf-8",
            )
            stack.callback(output.close)
            output.setFormatter(_Formatter())
            outputs.append(output)
        except OSError:
            _package.warning("Workspace log directory unavailable, using stderr")
        if kit.debug or not outputs:
            console = logging.StreamHandler()
            color = (
                getattr(console.stream, "isatty", lambda: False)() and "NO_COLOR" not in os.environ
            )
            console.setFormatter(_Formatter(console=True, color=color))
            outputs.append(console)
        queue: Queue[logging.LogRecord] = Queue()
        handler = _WorkspaceQueue(queue, kit)
        handler.setLevel(logging.DEBUG if kit.debug else logging.INFO)
        handler.addFilter(lambda _: (_context.get() or {}).get("instance_id") == instance_id)
        listener = QueueListener(queue, *outputs)
        listener.start()
        stack.callback(listener.stop)
        stack.callback(handler.close)
        _package.addHandler(handler)
        stack.callback(_package.removeHandler, handler)
        return _Writer(queue, stack.pop_all())


@contextmanager
def workspace_logs(kit: AgentKit) -> Iterator[Queue[logging.LogRecord]]:
    """Share a single writer across overlapping calls, including run() and ASGI lifespan."""
    key = kit.agent_runtime.instance_id
    with _lock:
        if key not in _writers:
            writer = _start_writer(kit)
            if not _writers:
                _restore.callback(_package.setLevel, _package.level)
                _restore.callback(setattr, _package, "propagate", _package.propagate)
                _package.setLevel(logging.DEBUG)
                _package.propagate = False
            _writers[key] = writer
        writer = _writers[key]
        writer.users += 1
    try:
        with log_context(instance_id=key):
            yield writer.queue
    finally:
        with _lock:
            writer.users -= 1
            if not writer.users:
                _writers.pop(key)
                writer.stack.close()
            if not _writers:
                _restore.close()
