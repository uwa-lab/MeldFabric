"""Shared fixtures for tests that emulate separate service processes."""

import pytest


@pytest.fixture
def isolated_registration_catalog(monkeypatch):
    """Keep decorator registrations local to one test, including its service restarts."""
    from meldfabric.registrations import CodeRegistrationCatalog, catalog

    # Imported decorators and runtimes already hold references to this singleton.
    for name, value in vars(CodeRegistrationCatalog()).items():
        monkeypatch.setattr(catalog, name, value)
