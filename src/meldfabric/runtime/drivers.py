"""Embedded FastAPI deployment driver for the Strands runtime."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from meldfabric.config.http_startup import ResolvedHTTPStartupSettings
from meldfabric.config.repository import DEFAULT_ADMIN_KEY_ENV
from meldfabric.errors import ConfigurationError, OptionalDependencyError
from meldfabric.identity import ClaimedIdentityResolver
from meldfabric.runtime.management_access import ManagementAccess, shared_management_access

if TYPE_CHECKING:
    from meldfabric.app import AgentKit


BOOTSTRAP_SYSTEM_DATABASE_ENV = "MELDFABRIC_BOOTSTRAP_SYSTEM_DATABASE"
BOOTSTRAP_AGENT_DATABASE_ENV = "MELDFABRIC_BOOTSTRAP_AGENT_DATABASE"
BOOTSTRAP_ENCRYPTION_KEY_ENV = "MELDFABRIC_BOOTSTRAP_ENCRYPTION_KEY"
BOOTSTRAP_ENCRYPTION_KEY_NAME_ENV = "MELDFABRIC_BOOTSTRAP_ENCRYPTION_KEY_NAME"
logger = logging.getLogger(__name__)
BOOTSTRAP_DEBUG_ENV = "MELDFABRIC_BOOTSTRAP_DEBUG"
BOOTSTRAP_STATE_DIR_ENV = "MELDFABRIC_BOOTSTRAP_STATE_DIR"
BOOTSTRAP_DATABASE_OPTIONS_ENV = "MELDFABRIC_BOOTSTRAP_DATABASE_OPTIONS"
BOOTSTRAP_IDENTITY_RESOLVER_ENV = "MELDFABRIC_BOOTSTRAP_IDENTITY_RESOLVER"
BOOTSTRAP_CAPABILITY_REGISTRY_ENV = "MELDFABRIC_BOOTSTRAP_CAPABILITY_REGISTRY"
BOOTSTRAP_REGISTRATION_MODULES_ENV = "MELDFABRIC_BOOTSTRAP_REGISTRATION_MODULES"
BOOTSTRAP_HTTP_STARTUP_ENV = "MELDFABRIC_BOOTSTRAP_HTTP_STARTUP"
BOOTSTRAP_MANAGEMENT_ACCESS_ENV = "MELDFABRIC_BOOTSTRAP_MANAGEMENT_ACCESS"


@runtime_checkable
class RuntimeDriver(Protocol):
    name: str
    capabilities: frozenset[str]

    def create_app(self) -> Any: ...

    def run(
        self,
        *,
        host: str | None = None,
        port: int | None = None,
        workers: int | None = None,
        management_path: str | None = None,
        management_enabled: bool = True,
        admin_key: str | None = None,
        admin_key_env: str = DEFAULT_ADMIN_KEY_ENV,
    ) -> None: ...


class EmbeddedFastAPIDriver:
    """Run the complete Strands control and data plane in FastAPI."""

    name = "embedded_fastapi"
    capabilities = frozenset(
        {
            "a2a",
            "ag_ui",
            "explicit_config_apply",
            "management_api",
            "multi_worker",
            "per_agent_persistence",
            "strands_plugins",
        }
    )

    def __init__(self, agent_kit: AgentKit) -> None:
        self.agent_kit = agent_kit

    def create_app(self) -> Any:
        return self.agent_kit.create_app()

    def run(
        self,
        *,
        host: str | None = None,
        port: int | None = None,
        workers: int | None = None,
        management_path: str | None = None,
        management_enabled: bool = True,
        admin_key: str | None = None,
        admin_key_env: str = DEFAULT_ADMIN_KEY_ENV,
    ) -> None:
        if not isinstance(management_enabled, bool):
            raise TypeError("management_enabled must be a bool")
        try:
            import uvicorn
        except ImportError as exc:
            raise OptionalDependencyError(
                "Core dependencies are missing; reinstall meldfabric with dependencies"
            ) from exc

        from meldfabric.management import create_management_app

        self.agent_kit._prepare_workspace()
        saved = self.agent_kit.repository.initialize_http_settings(
            self.agent_kit.runtime_config.workspace.id
        )
        startup = ResolvedHTTPStartupSettings.resolve(
            saved.values, host=host, port=port, workers=workers, management_path=management_path
        )
        settings = startup.values
        logger.info(
            "HTTP server starting host=%s port=%d workers=%d management=%s",
            settings.host,
            settings.port,
            settings.workers,
            management_enabled,
        )
        if settings.workers == 1:
            app = create_management_app(
                self.agent_kit,
                startup=startup,
                management_access=ManagementAccess(management_enabled),
                admin_key=admin_key,
                admin_key_env=admin_key_env,
            )
            uvicorn.run(
                app, host=settings.host, port=settings.port, access_log=False, log_config=None
            )
            return

        environment = bootstrap_environment(self.agent_kit)
        # Fail in the supervisor before Uvicorn can repeatedly respawn failing workers.
        self.agent_kit.repository.initialize_encryption(self.agent_kit.runtime_config.workspace.id)
        if management_enabled:
            self.agent_kit._prepare_management(admin_key, admin_key_env)
        self.agent_kit.repository.dispose()
        environment[BOOTSTRAP_HTTP_STARTUP_ENV] = startup.model_dump_json()
        with shared_management_access(management_enabled) as name:
            environment[BOOTSTRAP_MANAGEMENT_ACCESS_ENV] = name
            with _temporary_environment(environment):
                uvicorn.run(
                    "meldfabric.runtime.bootstrap:create_embedded_app",
                    factory=True,
                    access_log=False,
                    log_config=None,
                    host=settings.host,
                    port=settings.port,
                    workers=settings.workers,
                )


@contextmanager
def _temporary_environment(values: dict[str, str]) -> Iterator[None]:
    previous = {key: os.environ.get(key) for key in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def bootstrap_environment(agent_kit: AgentKit) -> dict[str, str]:
    """Return the deployment configuration needed to reconstruct one worker."""

    environment = {
        BOOTSTRAP_SYSTEM_DATABASE_ENV: agent_kit.repository.database.url.render_as_string(
            hide_password=False
        ),
        BOOTSTRAP_AGENT_DATABASE_ENV: (
            agent_kit.agent_database.url.render_as_string(hide_password=False)
            if agent_kit._agent_db_explicit
            else ""
        ),
        BOOTSTRAP_DEBUG_ENV: "1" if agent_kit.debug else "0",
        BOOTSTRAP_ENCRYPTION_KEY_ENV: agent_kit.repository.encryption.key or "",
        BOOTSTRAP_ENCRYPTION_KEY_NAME_ENV: agent_kit.repository.encryption.env,
        BOOTSTRAP_STATE_DIR_ENV: str(agent_kit.repository.state_dir),
        BOOTSTRAP_DATABASE_OPTIONS_ENV: json.dumps(agent_kit.repository.database.options),
    }
    if agent_kit.identity_resolver_path:
        environment[BOOTSTRAP_IDENTITY_RESOLVER_ENV] = agent_kit.identity_resolver_path
    elif not isinstance(agent_kit.identity_resolver, ClaimedIdentityResolver):
        raise ConfigurationError(
            "multi-process deployments require custom identity resolvers to be configured "
            "with identity_resolver_path"
        )
    if agent_kit.capability_registry_path:
        environment[BOOTSTRAP_CAPABILITY_REGISTRY_ENV] = agent_kit.capability_registry_path
    elif agent_kit._capability_registry_explicit:
        raise ConfigurationError(
            "multi-process deployments require custom capability registries to be configured "
            "with capability_registry_path"
        )
    modules = agent_kit.registrations.modules()
    unavailable = [module for module in modules if module in {"__main__", "__mp_main__"}]
    if unavailable:
        raise ConfigurationError(
            "multi-process deployments require decorated capabilities to live in importable "
            "Python modules rather than __main__",
            details={"modules": unavailable},
        )
    environment[BOOTSTRAP_REGISTRATION_MODULES_ENV] = json.dumps(list(modules))
    return environment


def driver_for(agent_kit: AgentKit, name: str | None = None) -> RuntimeDriver:
    selected = name or agent_kit.runtime_config.runtime.driver
    drivers: Mapping[str, type[EmbeddedFastAPIDriver]] = {
        EmbeddedFastAPIDriver.name: EmbeddedFastAPIDriver,
    }
    try:
        return drivers[selected](agent_kit)
    except KeyError as exc:
        raise ConfigurationError(
            f"unknown runtime driver {selected!r}", details={"driver": selected}
        ) from exc
