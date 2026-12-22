"""Workspace-scoped service logging. Importing the library configures no handlers."""

from __future__ import annotations

import logging
import threading
import time
import traceback
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from logging.handlers import QueueHandler, QueueListener
from queue import Queue
from typing import TYPE_CHECKING, Any

from concurrent_log_handler import ConcurrentRotatingFileHandler

if TYPE_CHECKING:
    from meldfabric.app import AgentKit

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


class _Formatter(logging.Formatter):
    """Format on the originating task, before passing plain text to the writer."""

    def converter(self, timestamp: float | None = None) -> time.struct_time:
        return time.gmtime(timestamp)

    def formatException(self, ei: Any) -> str:
        # Provider and SQL exceptions can include entire requests, parameters and credentials.
        frames = [
            f"{frame.f_globals.get('__name__')}.{frame.f_code.co_name}:{line}"
            for frame, line in traceback.walk_tb(ei[2])
        ]
        return f"error={ei[0].__name__} at={' > '.join(frames[-6:])}"

    def format(self, record: logging.LogRecord) -> str:
        fields = " ".join(f"{key}={value}" for key, value in (_context.get() or {}).items())
        line = f"{super().format(record)} {fields}"
        return line.replace("\n", r"\n").replace("\r", r"\r").replace("\x1b", r"\x1b")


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
            outputs.append(output)
        except OSError:
            _package.warning("Workspace log directory unavailable, using stderr")
        if kit.debug or not outputs:
            outputs.append(logging.StreamHandler())
        queue: Queue[logging.LogRecord] = Queue()
        handler = QueueHandler(queue)
        handler.setLevel(logging.DEBUG if kit.debug else logging.INFO)
        handler.addFilter(lambda _: (_context.get() or {}).get("instance_id") == instance_id)
        handler.setFormatter(
            _Formatter(
                "%(asctime)s.%(msecs)03dZ %(levelname)s pid=%(process)d %(name)s %(message)s",
                datefmt="%Y-%m-%dT%H:%M:%S",
            )
        )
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
