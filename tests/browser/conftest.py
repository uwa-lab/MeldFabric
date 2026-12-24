from __future__ import annotations

import socket
import time
from contextlib import contextmanager
from functools import partial

import pytest
import uvicorn
from anyio.from_thread import start_blocking_portal
from playwright.sync_api import sync_playwright

from tests.support.workspace import configure_strands_workspace


@pytest.fixture(scope="package")
def browser():
    """Share Chromium only. Each new page gets its own isolated browser context."""
    with sync_playwright() as playwright, playwright.chromium.launch() as chromium:
        yield chromium


@pytest.fixture
def admin_page(browser, isolated_registration_catalog):
    @contextmanager
    def open_page(kit, model=None, *, include_orchestrations=True, **page_options):
        # Keep setup and Uvicorn on one loop, separate from Playwright's sync API.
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
                        pytest.fail("Admin server exited before startup")
                    assert time.monotonic() < deadline
                    time.sleep(0.01)
                with browser.new_page(**page_options) as page:
                    yield page, origin
            finally:
                server.should_exit = True
                task.result(timeout=10)

    return open_page
