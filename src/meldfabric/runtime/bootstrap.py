"""Import-string compatible application factories for multi-process servers."""

from __future__ import annotations

import json
import os

from meldfabric.app import AgentKit
from meldfabric.config.documents import DEFAULT_ENCRYPTION_KEY_ENV
from meldfabric.config.http_startup import ResolvedHTTPStartupSettings
from meldfabric.errors import ConfigurationError
from meldfabric.management import create_management_app
from meldfabric.registrations import catalog
from meldfabric.runtime.drivers import (
    BOOTSTRAP_AGENT_DATABASE_ENV,
    BOOTSTRAP_CAPABILITY_REGISTRY_ENV,
    BOOTSTRAP_DATABASE_OPTIONS_ENV,
    BOOTSTRAP_DEBUG_ENV,
    BOOTSTRAP_ENCRYPTION_KEY_ENV,
    BOOTSTRAP_ENCRYPTION_KEY_NAME_ENV,
    BOOTSTRAP_HTTP_STARTUP_ENV,
    BOOTSTRAP_IDENTITY_RESOLVER_ENV,
    BOOTSTRAP_MANAGEMENT_ACCESS_ENV,
    BOOTSTRAP_REGISTRATION_MODULES_ENV,
    BOOTSTRAP_STATE_DIR_ENV,
    BOOTSTRAP_SYSTEM_DATABASE_ENV,
)
from meldfabric.runtime.management_access import ManagementAccess


def agent_kit_from_environment() -> AgentKit:
    system_db = os.getenv(BOOTSTRAP_SYSTEM_DATABASE_ENV)
    if not system_db:
        raise ConfigurationError(
            f"{BOOTSTRAP_SYSTEM_DATABASE_ENV} must identify the MeldFabric system database"
        )
    raw_modules = os.getenv(BOOTSTRAP_REGISTRATION_MODULES_ENV, "[]")
    try:
        modules = json.loads(raw_modules)
        if not isinstance(modules, list) or not all(isinstance(item, str) for item in modules):
            raise TypeError("registration module manifest must be a list of strings")
        catalog.load_modules(modules)
    except Exception as exc:
        raise ConfigurationError(
            "failed to import decorated capability modules in the worker",
            details={"reason": str(exc)},
        ) from exc
    return AgentKit(
        system_db=system_db,
        encryption_key=os.getenv(BOOTSTRAP_ENCRYPTION_KEY_ENV) or None,
        encryption_key_env=os.getenv(BOOTSTRAP_ENCRYPTION_KEY_NAME_ENV, DEFAULT_ENCRYPTION_KEY_ENV),
        debug=os.getenv(BOOTSTRAP_DEBUG_ENV, "1") == "1",
        agent_db=os.getenv(BOOTSTRAP_AGENT_DATABASE_ENV) or None,
        state_dir=os.getenv(BOOTSTRAP_STATE_DIR_ENV, ".meldfabric"),
        database_options=json.loads(os.getenv(BOOTSTRAP_DATABASE_OPTIONS_ENV, "{}")),
        identity_resolver_path=os.getenv(BOOTSTRAP_IDENTITY_RESOLVER_ENV),
        capability_registry_path=os.getenv(BOOTSTRAP_CAPABILITY_REGISTRY_ENV),
    )


def create_embedded_app():
    kit = agent_kit_from_environment()
    startup_payload = os.getenv(BOOTSTRAP_HTTP_STARTUP_ENV)
    access_name = os.getenv(BOOTSTRAP_MANAGEMENT_ACCESS_ENV)
    if startup_payload is None and access_name is None:
        return kit.create_app()
    if not startup_payload or not access_name:
        raise ConfigurationError("worker HTTP startup settings or management access are missing")
    startup = ResolvedHTTPStartupSettings.model_validate_json(startup_payload)
    access = ManagementAccess.attach(access_name)
    try:
        return create_management_app(kit, startup=startup, management_access=access)
    except BaseException:
        access.close()
        raise
