from __future__ import annotations

import socket
import time
from contextlib import contextmanager
from functools import partial

import pytest
import uvicorn
from anyio.from_thread import start_blocking_portal

from tests.support.workspace import configure_strands_workspace


@contextmanager
def live_service(kit, model=None, *, include_orchestrations=True):
    """Keep workspace setup, HTTP serving and database shutdown on the same event loop."""
    with start_blocking_portal() as portal, socket.socket() as sock:
        if model is not None:
            portal.call(
                partial(
                    configure_strands_workspace,
                    kit,
                    model,
                    include_orchestrations=include_orchestrations,
                )
            )
        sock.bind(("127.0.0.1", 0))
        origin = f"http://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(kit.create_app(), log_level="error"))
        task = portal.start_task_soon(server.serve, [sock])
        try:
            deadline = time.monotonic() + 10
            while not server.started:
                if task.done():
                    task.result()
                    pytest.fail("Test service exited before startup")
                assert time.monotonic() < deadline, "Test service startup timed out"
                time.sleep(0.01)
            yield origin
        finally:
            server.should_exit = True
            task.result(timeout=10)
