"""Revision-aware workspace storage lifecycle and database resource reuse."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from meldfabric.config.database import ControlDatabaseSpec
from meldfabric.config.models import DatabaseConnection, WorkspaceConfig
from meldfabric.errors import ConfigurationError
from meldfabric.migrations.control import control_revision
from meldfabric.runtime.logging import elapsed_ms, log_event, resource_name
from meldfabric.storage.database import AsyncDatabase
from meldfabric.storage.playground import PlaygroundRepository
from meldfabric.storage.secrets import GenerationSecretRepository, SecretRepository
from meldfabric.storage.system import SystemRepository

if TYPE_CHECKING:
    from meldfabric.config.repository import ConfigRepository


@dataclass(slots=True)
class StorageRevision:
    revision: int
    system: SystemRepository | None = None
    secrets: GenerationSecretRepository | None = None
    issues: list[dict[str, Any]] = field(default_factory=list)


class StorageManager:
    """Keeps old database handles alive while their Runtime Snapshot is pinned."""

    def __init__(self, control_database: ControlDatabaseSpec | ConfigRepository) -> None:
        if isinstance(control_database, ControlDatabaseSpec):
            from meldfabric.config.repository import ConfigRepository

            self._repository = ConfigRepository(control_database)
            self._owns_repository = True
        else:
            self._repository = control_database
            self._owns_repository = False
        self.control_database = self._repository.database
        self.config_dir = self.control_database.state_dir
        self._revisions: dict[int, StorageRevision] = {}
        self._current_revision: int | None = None
        self._lock = asyncio.Lock()
        self._control = AsyncDatabase(self.control_database)
        self._control_schema_revision: str | None = None
        self._control_system: SystemRepository | None = None
        self._playground: PlaygroundRepository | None = None
        self._control_secrets: SecretRepository | None = None
        self._workspace_id: str | None = None

    @property
    def current(self) -> StorageRevision | None:
        if self._current_revision is None:
            return None
        return self._revisions.get(self._current_revision)

    @property
    def system(self) -> SystemRepository | None:
        return self._control_system

    @property
    def secrets(self) -> SecretRepository | None:
        return self._control_secrets

    @property
    def playground(self) -> PlaygroundRepository | None:
        return self._playground

    @property
    def issues(self) -> list[dict[str, Any]]:
        current = self.current
        return list(current.issues) if current is not None else []

    async def initialize(self, config: WorkspaceConfig) -> None:
        await self.initialize_revision(config, make_current=True)

    async def require_secrets(self, config: WorkspaceConfig) -> SecretRepository:
        """Return a ready repository or report the actual missing prerequisite.

        Retry a previously unavailable repository after its key file or environment
        is repaired, without requiring an unrelated configuration revision.
        Never replace the cipher of an already-initialized repository.
        """
        await self.initialize_revision(config, make_current=False)
        if self._control_secrets is None:
            raise ConfigurationError("control secret repository is not initialized")
        return self._control_secrets

    async def initialize_revision(
        self,
        config: WorkspaceConfig,
        *,
        make_current: bool = True,
    ) -> StorageRevision:
        async with self._lock:
            if self._workspace_id is not None and self._workspace_id != config.workspace.id:
                raise ConfigurationError("storage manager cannot span multiple workspaces")
            self._workspace_id = config.workspace.id
            existing = self._revisions.get(config.config_generation)
            if existing is not None:
                if make_current:
                    self._current_revision = config.config_generation
                return existing

            if self._control_system is None:
                async with self._control.engine.connect() as connection:
                    self._control_schema_revision = await connection.run_sync(control_revision)
                system = SystemRepository(self._control)
                await system.cleanup_expired_runtime_state()
                self._control_system = system
                self._playground = PlaygroundRepository(self._control)
            if self._control_secrets is None:
                cipher = await asyncio.to_thread(
                    self._repository.initialize_encryption, config.workspace.id
                )
                self._control_secrets = SecretRepository(self._control, cipher)
            bundle = StorageRevision(
                revision=config.config_generation,
                system=self._control_system,
                secrets=GenerationSecretRepository(
                    self._control_secrets,
                    workspace_id=config.workspace.id,
                    generation=config.config_generation,
                ),
            )
            self._revisions[config.config_generation] = bundle
            if make_current:
                self._current_revision = config.config_generation
            return bundle

    def for_revision(self, revision: int) -> StorageRevision:
        try:
            return self._revisions[revision]
        except KeyError as exc:
            raise ConfigurationError(
                f"storage resources for configuration revision {revision} are not initialized"
            ) from exc

    def activate(self, revision: int) -> None:
        self.for_revision(revision)
        self._current_revision = revision

    def secrets_for(self, revision: int) -> GenerationSecretRepository | None:
        bundle = self._revisions.get(revision)
        if bundle is not None and bundle.secrets is not None:
            return bundle.secrets
        if self._control_secrets is None or self._workspace_id is None:
            return None
        return GenerationSecretRepository(
            self._control_secrets,
            workspace_id=self._workspace_id,
            generation=revision,
        )

    def system_for(self, revision: int) -> SystemRepository | None:
        return self.for_revision(revision).system

    def ready_system_for(self, revision: int) -> SystemRepository | None:
        bundle = self._revisions.get(revision)
        return bundle.system if bundle is not None else None

    def all_system_repositories(self) -> tuple[SystemRepository, ...]:
        return (self._control_system,) if self._control_system is not None else ()

    async def control_repository(self, config: WorkspaceConfig) -> SystemRepository:
        await self.initialize_revision(config, make_current=False)
        if self._control_system is None:
            raise ConfigurationError("control system repository is not initialized")
        return self._control_system

    async def prune(self, active_revisions: set[int]) -> None:
        async with self._lock:
            retired = [
                revision
                for revision in self._revisions
                if revision not in active_revisions and revision != self._current_revision
            ]
            for revision in retired:
                self._revisions.pop(revision)

    async def close(self) -> None:
        async with self._lock:
            self._revisions.clear()
            self._current_revision = None
            self._workspace_id = None
            self._control_schema_revision = None
            self._control_system = None
            self._playground = None
            self._control_secrets = None
            await self._control.close()
            if self._owns_repository:
                await asyncio.to_thread(self._repository.dispose)

    async def test_database(
        self, connection: DatabaseConnection | ControlDatabaseSpec
    ) -> dict[str, Any]:
        """Open an isolated connection and execute a side-effect-free health query."""

        from sqlalchemy import text

        started = time.perf_counter()
        target = (
            f'"{resource_name(connection)}"'
            if isinstance(connection, DatabaseConnection)
            else "deployment database"
        )
        database: AsyncDatabase | None = None
        try:
            database = await asyncio.to_thread(
                AsyncDatabase, connection, config_dir=self.config_dir
            )
            async with database.engine.connect() as sql_connection:
                await sql_connection.execute(text("SELECT 1"))
        except Exception as exc:
            log_event(
                "Database",
                f"Probe failed for {target}",
                engine=connection.engine,
                level=logging.WARNING,
                error=type(exc).__name__,
                duration_ms=elapsed_ms(started),
            )
            return {
                "reachable": False,
                "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                "error": f"Database connection failed ({type(exc).__name__})",
            }
        finally:
            if database is not None:
                await database.close()
        log_event(
            "Database",
            f"Probe succeeded for {target}",
            engine=connection.engine,
            duration_ms=elapsed_ms(started),
        )
        return {
            "reachable": True,
            "latency_ms": round((time.perf_counter() - started) * 1000, 2),
            "error": None,
        }

    def status(self) -> dict[str, Any]:
        current = self.current
        return {
            "revision": self._current_revision,
            "active_revisions": sorted(self._revisions),
            "control_database": "ready" if self._control_system is not None else "not_ready",
            "control_schema_revision": self._control_schema_revision,
            "secret_store": "ready" if self._control_secrets is not None else "not_ready",
            "issues": list(current.issues) if current is not None else [],
        }
