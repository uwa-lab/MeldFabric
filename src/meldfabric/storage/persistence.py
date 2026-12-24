"""Revision-owned Strands session and memory database adapters."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections.abc import Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from filelock import AsyncFileLock
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from meldfabric.config.database import ControlDatabaseSpec
from meldfabric.config.models import (
    ContextOffloaderPluginResource,
    DatabaseConnection,
    WorkspaceConfig,
)
from meldfabric.domain import DatabaseEngine
from meldfabric.errors import AgentNotReadyError, ConfigurationError
from meldfabric.runtime.logging import log_event, resource_name
from meldfabric.storage.database import AsyncDatabase
from meldfabric.storage.secrets import SecretReader
from meldfabric.storage.strands import SQLStorage


def parse_storage_database_url(value: str, *, reference: str) -> DatabaseConnection:
    try:
        url = make_url(value.strip())
        driver = {
            "sqlite": "sqlite+aiosqlite",
            "sqlite+aiosqlite": "sqlite+aiosqlite",
            "postgres": "postgresql+asyncpg",
            "postgresql": "postgresql+asyncpg",
            "postgresql+asyncpg": "postgresql+asyncpg",
            "postgresql+psycopg": "postgresql+psycopg",
            "mysql": "mysql+asyncmy",
            "mysql+pymysql": "mysql+asyncmy",
            "mysql+asyncmy": "mysql+asyncmy",
        }[url.drivername]
        engine = DatabaseEngine(driver.split("+", 1)[0])
        if not url.database or url.database == ":memory:":
            raise ValueError("database must be named")
    except (ArgumentError, ValueError, KeyError):
        raise ConfigurationError(
            "enter a SQLite file URL or a MySQL or PostgreSQL URL with a database name"
        ) from None
    return DatabaseConnection(
        id=reference,
        name=reference,
        engine=engine,
        url=url.set(drivername=driver).render_as_string(hide_password=False),
    )


@dataclass(slots=True)
class PersistenceRevision:
    revision: int
    stack: AsyncExitStack = field(default_factory=AsyncExitStack)
    strands_storages: dict[str, SQLStorage] = field(default_factory=dict)
    strands_databases: dict[str, AsyncDatabase] = field(default_factory=dict)
    issues: list[dict[str, Any]] = field(default_factory=list)


class PersistenceManager:
    """Build adapters per configuration generation and retire them after use."""

    def __init__(
        self,
        *,
        config_dir: Path,
        agent_database: ControlDatabaseSpec | None = None,
        secrets_getter: Callable[[int], SecretReader | None] | None = None,
    ) -> None:
        self.agent_database = agent_database
        self.config_dir = config_dir
        self._secrets_getter = secrets_getter
        self._revisions: dict[int, PersistenceRevision] = {}
        self._current_revision: int | None = None
        self._lock = asyncio.Lock()

    @property
    def current(self) -> PersistenceRevision | None:
        if self._current_revision is None:
            return None
        return self._revisions.get(self._current_revision)

    async def initialize(self, config: WorkspaceConfig) -> None:
        await self.initialize_revision(config, make_current=True)

    @staticmethod
    def _uses(config: WorkspaceConfig) -> dict[str, set[str]]:
        uses: dict[str, set[str]] = {}
        for agent in config.agents:
            if agent.enabled:
                for field in ("session_manager", "memory_manager"):
                    binding = getattr(agent, field)
                    if binding is not None:
                        uses.setdefault(binding.database_ref, set()).add(
                            f"agents/{agent.id}/{field}"
                        )
        for orchestration in config.orchestrations:
            session = getattr(orchestration, "session_manager", None)
            if orchestration.enabled and session is not None:
                uses.setdefault(session.database_ref, set()).add(
                    f"orchestrations/{orchestration.id}"
                )
        for plugin in config.resources.plugins:
            if plugin.enabled and isinstance(plugin, ContextOffloaderPluginResource):
                uses.setdefault(plugin.database_ref, set()).add(f"plugins/{plugin.id}")
        return uses

    @classmethod
    def changed_references(cls, previous: WorkspaceConfig, candidate: WorkspaceConfig) -> set[str]:
        old = {database.id: database for database in previous.resources.databases}
        current = {database.id: database for database in candidate.resources.databases}
        old_uses = cls._uses(previous)
        default = candidate.default_database_ref
        required = {
            ref
            for ref, paths in cls._uses(candidate).items()
            if paths - old_uses.get(ref, set()) or old.get(ref) != current.get(ref)
        }
        if default in current and (
            default != previous.default_database_ref or old.get(default) != current[default]
        ):
            required.add(default)
        return required

    async def initialize_revision(
        self,
        config: WorkspaceConfig,
        *,
        make_current: bool = True,
        required: set[str] | None = None,
    ) -> PersistenceRevision:
        async with self._lock:
            revision = config.config_generation
            existing = self._revisions.get(revision)
            if existing is None:
                bundle = await self.prepare_revision(config, revision, required=required)
            else:
                self._check_required(existing, required)
                bundle = existing
            self.install_prepared(bundle)
            if make_current:
                self._current_revision = revision
            return bundle

    async def prepare_revision(
        self, config: WorkspaceConfig, revision: int, *, required: set[str] | None
    ) -> PersistenceRevision:
        """Build an unpublished bundle using the source configuration's pinned credentials."""
        bundle = PersistenceRevision(revision=revision)
        try:
            uses = self._uses(config)
            if required and config.default_database_ref in required:
                uses.setdefault(config.default_database_ref, set()).add("system/database")
            names = {db.id: resource_name(db) for db in config.resources.databases}
            for reference, paths in uses.items():
                name = names.get(reference, reference)
                try:
                    await self._open_strands_storage(bundle, config, reference)
                    log_event(
                        "Storage",
                        f'Agent storage ready "{name}"',
                        database_id=reference,
                        config=revision,
                    )
                except Exception as exc:
                    log_event(
                        "Storage",
                        f'Agent storage unavailable "{name}"',
                        database_id=reference,
                        level=logging.WARNING,
                        error=type(exc).__name__,
                    )
                    bundle.issues.append(
                        {
                            "code": "STRANDS_STORAGE_UNAVAILABLE",
                            "message": f"Storage setup failed ({type(exc).__name__})",
                            "database_ref": reference,
                            "usages": sorted(paths),
                        }
                    )
            self._check_required(bundle, required)
            return bundle
        except BaseException:
            await bundle.stack.aclose()
            raise

    @staticmethod
    def _check_required(bundle: PersistenceRevision, required: set[str] | None) -> None:
        failures = [
            issue for issue in bundle.issues if required and issue["database_ref"] in required
        ]
        if failures:
            raise ConfigurationError(
                "storage database could not be prepared",
                details={"issues": failures},
            )

    def install_prepared(self, bundle: PersistenceRevision) -> None:
        self._revisions[bundle.revision] = bundle

    def for_revision(self, revision: int) -> PersistenceRevision:
        try:
            return self._revisions[revision]
        except KeyError as exc:
            raise ConfigurationError(
                f"persistence adapters for configuration revision {revision} are not initialized"
            ) from exc

    def activate(self, revision: int) -> None:
        self.for_revision(revision)
        self._current_revision = revision

    async def strands_storage_for_database(
        self, config: WorkspaceConfig, database_ref: str
    ) -> SQLStorage:
        async with self._lock:
            bundle = self.for_revision(config.config_generation)
            if database_ref not in bundle.strands_storages:
                await self._open_strands_storage(bundle, config, database_ref)
            return bundle.strands_storages[database_ref]

    async def strands_database_for_database(
        self, config: WorkspaceConfig, database_ref: str
    ) -> AsyncDatabase:
        bundle = self.for_revision(config.config_generation)
        if database_ref not in bundle.strands_databases:
            await self.strands_storage_for_database(config, database_ref)
        return bundle.strands_databases[database_ref]

    async def resolve(
        self, config: WorkspaceConfig, reference: str
    ) -> DatabaseConnection | ControlDatabaseSpec:
        database = next((item for item in config.resources.databases if item.id == reference), None)
        if database is None or not database.enabled:
            raise AgentNotReadyError("storage database connection is unavailable")
        if database.use_agent_database:
            if self.agent_database is None:
                raise AgentNotReadyError("deployment Agent database connection is unavailable")
            return self.agent_database
        secret_ref = database.database_secret_ref
        if secret_ref is None:
            return database
        secrets = self._secrets_getter(config.config_generation) if self._secrets_getter else None
        value = await secrets.get_secret(secret_ref) if secrets is not None else None
        if value is None:
            raise AgentNotReadyError("storage database connection is unavailable")
        try:
            stored = json.loads(value)
            if database.engine == DatabaseEngine.CUSTOM:
                engine = stored["engine"]
                options = database.options or stored.get("options", {})
            else:
                engine, options = database.engine, database.options
            return DatabaseConnection.model_validate(
                {
                    **database.model_dump(),
                    "url": stored["url"],
                    "engine": engine,
                    "options": options,
                }
            )
        except (KeyError, TypeError, ValueError):
            raise ConfigurationError("saved database connection is invalid") from None

    async def _open_strands_storage(
        self, bundle: PersistenceRevision, config: WorkspaceConfig, reference: str
    ) -> None:
        database = await self.resolve(config, reference)
        runtime_database = await asyncio.to_thread(
            AsyncDatabase, database, config_dir=self.config_dir, bridge_safe=True
        )
        storage = SQLStorage(runtime_database, namespace="meldfabric")
        try:
            await self._setup_schema(storage, database, runtime_database)
        except BaseException:
            await runtime_database.close()
            raise
        bundle.strands_storages[reference] = storage
        bundle.strands_databases[reference] = runtime_database
        bundle.stack.push_async_callback(runtime_database.close)

    async def _setup_schema(
        self,
        storage: SQLStorage,
        database: DatabaseConnection | ControlDatabaseSpec,
        runtime_database: AsyncDatabase,
    ) -> None:
        """Serialize first-use DDL across processes and Pods."""

        database_name = runtime_database.engine.url.database
        if database.engine == DatabaseEngine.SQLITE:
            if database_name is None or database_name == ":memory:":
                await storage.initialize()
                return
            async with AsyncFileLock(database_name + ".strands-setup.lock", timeout=30):
                await storage.initialize()
            return

        from sqlalchemy import text

        identity = f"meldfabric:strands:{database_name}"
        lock_database = await asyncio.to_thread(
            AsyncDatabase,
            database,
            config_dir=self.config_dir,
        )
        try:
            async with lock_database.engine.connect() as connection:
                if database.engine == DatabaseEngine.POSTGRESQL:
                    lock_id = int(hashlib.sha256(identity.encode()).hexdigest()[:15], 16)
                    await connection.execute(
                        text("SELECT pg_advisory_lock(:lock_id)"), {"lock_id": lock_id}
                    )
                    try:
                        await storage.initialize()
                    finally:
                        await connection.execute(
                            text("SELECT pg_advisory_unlock(:lock_id)"),
                            {"lock_id": lock_id},
                        )
                    return
                if database.engine == DatabaseEngine.MYSQL:
                    lock_name = "meldfabric:" + hashlib.sha256(identity.encode()).hexdigest()[:48]
                    acquired = await connection.scalar(
                        text("SELECT GET_LOCK(:name, 30)"), {"name": lock_name}
                    )
                    if acquired != 1:
                        raise TimeoutError("timed out acquiring the Strands schema lock")
                    try:
                        await storage.initialize()
                    finally:
                        await connection.execute(
                            text("SELECT RELEASE_LOCK(:name)"), {"name": lock_name}
                        )
                    return
                await storage.initialize()
        finally:
            await lock_database.close()

    async def prune(self, active_revisions: set[int]) -> None:
        async with self._lock:
            retired = [
                revision
                for revision in self._revisions
                if revision not in active_revisions and revision != self._current_revision
            ]
            for revision in retired:
                bundle = self._revisions.pop(revision)
                await bundle.stack.aclose()

    async def close(self) -> None:
        async with self._lock:
            bundles = list(self._revisions.values())
            self._revisions.clear()
            self._current_revision = None
            for bundle in bundles:
                await bundle.stack.aclose()

    def status(self) -> dict[str, Any]:
        current = self.current
        return {
            "revision": self._current_revision,
            "active_revisions": sorted(self._revisions),
            "strands_storages": (sorted(current.strands_storages) if current is not None else []),
            "strands_memory_databases": (
                sorted(current.strands_databases) if current is not None else []
            ),
            "issues": list(current.issues) if current is not None else [],
        }
