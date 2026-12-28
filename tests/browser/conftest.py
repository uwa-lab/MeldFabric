from __future__ import annotations

from contextlib import contextmanager

import pytest
from playwright.sync_api import sync_playwright

from tests.support.server import live_service


@pytest.fixture(scope="package")
def browser():
    """Share Chromium only. Each new page gets its own isolated browser context."""
    with sync_playwright() as playwright, playwright.chromium.launch() as chromium:
        yield chromium


@pytest.fixture
def admin_page(browser, isolated_registration_catalog):
    @contextmanager
    def open_page(
        kit, model=None, *, include_orchestrations=True, reduced_motion="reduce", **page_options
    ):
        with (
            live_service(kit, model, include_orchestrations=include_orchestrations) as origin,
            browser.new_page(reduced_motion=reduced_motion, **page_options) as page,
        ):
            yield page, origin

    return open_page
