"""Async SQLAlchemy database resource adapter."""

from __future__ import annotations

import asyncio
import sqlite3
import time
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from pathlib import Path
from typing import TypeVar

from sqlalchemy import event
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from meldfabric.config.database import ControlDatabaseSpec
from meldfabric.config.models import DatabaseConnection
from meldfabric.domain import DatabaseEngine
from meldfabric.errors import AgentStorageUnavailableError, ConfigurationError
from meldfabric.storage.runtime import DatabaseRuntime

_T = TypeVar("_T")

# Strands propagates context into the threads used for synchronous session callbacks.
# A storage object can serve unrelated runs concurrently, so never attach the current
# writer to the shared database or storage instance.
run_write_guard: ContextVar[Callable[[], None] | None] = ContextVar("run_write_guard", default=None)


async def _configure_sqlite(connection) -> None:
    await connection.execute("PRAGMA busy_timeout=30000")
    deadline = time.monotonic() + 30
    while True:
        try:
            async with connection.execute("PRAGMA journal_mode") as cursor:
                current = (await cursor.fetchone())[0].lower()
            if current not in {"wal", "memory"}:
                async with connection.execute("PRAGMA journal_mode=WAL") as cursor:
                    await cursor.fetchone()
            return
        except sqlite3.OperationalError as exc:
            # Concurrent first connections can both observe DELETE mode. SQLite
            # may reject that upgrade immediately despite busy_timeout. Yield and
            # re-read the persisted mode rather than failing worker initialization.
            code = getattr(exc, "sqlite_errorcode", 0) & 0xFF
            if code not in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}:
                raise
            if time.monotonic() >= deadline:
                raise
            await asyncio.sleep(0.05)


def resolve_database_url(connection: DatabaseConnection, *, config_dir: Path) -> str:
    """Resolve a relative SQLite URL against the configuration directory."""

    url = connection.url
    if connection.engine is not DatabaseEngine.SQLITE:
        return url
    prefixes = ("sqlite+aiosqlite:///", "sqlite:///")
    prefix = next((item for item in prefixes if url.startswith(item)), None)
    if prefix is None:
        raise ConfigurationError(
            f"SQLite database resource {connection.id!r} must use sqlite+aiosqlite:/// URL"
        )
    raw_path = url[len(prefix) :]
    if raw_path == ":memory:":
        return "sqlite+aiosqlite:///:memory:"
    path = Path(raw_path)
    if not path.is_absolute():
        path = (config_dir / path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite+aiosqlite:///{path}"


def async_database_url(
    connection: DatabaseConnection | ControlDatabaseSpec, config_dir: Path | None
) -> URL:
    if isinstance(connection, ControlDatabaseSpec):
        driver = {
            "sqlite": "sqlite+aiosqlite",
            "postgresql": "postgresql+asyncpg",
            "mysql": "mysql+asyncmy",
        }[connection.engine]
        return connection.url.set(drivername=driver)
    if config_dir is None:
        raise ValueError("config_dir is required for database resources")
    return make_url(resolve_database_url(connection, config_dir=config_dir))


class AsyncDatabase:
    """A local system engine or a worker-owned pool for Agent persistence."""

    def __init__(
        self,
        connection: DatabaseConnection | ControlDatabaseSpec,
        *,
        config_dir: Path | None = None,
        runtime: DatabaseRuntime | None = None,
    ) -> None:
        self.connection = connection
        self._runtime = runtime
        self._closed = False
        self._active: set[asyncio.Task[object]] = set()
        self.engine: AsyncEngine = create_async_engine(
            async_database_url(connection, config_dir),
            pool_pre_ping=True,
            **connection.options,
        )
        if connection.engine == DatabaseEngine.SQLITE:
            # Runtime polling reads, run bookkeeping and checkpoints can share one
            # SQLite resource across workers. WAL allows readers during a write.
            @event.listens_for(self.engine.sync_engine, "connect")
            def configure_sqlite(dbapi_connection, _record):
                dbapi_connection.run_async(_configure_sqlite)

        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)

    def session(self) -> AsyncSession:
        return self.sessions()

    async def run(self, operation: Callable[[], Awaitable[_T]]) -> _T:
        """Keep connection checkout, transaction and release on the same loop."""

        async def execute() -> _T:
            if self._closed:
                raise AgentStorageUnavailableError("This Agent storage pool has retired.")
            task = asyncio.current_task()
            assert task is not None
            self._active.add(task)
            try:
                return await operation()
            except PoolTimeout as exc:
                raise AgentStorageUnavailableError(
                    "Timed out waiting for an Agent database connection."
                ) from exc
            except Exception as exc:
                # PostgreSQL may reject the initial connection before SQLAlchemy
                # wraps the driver exception. Use the standard SQLSTATE in that case.
                state = getattr(exc, "sqlstate", None) or ""
                if (
                    isinstance(exc, (OperationalError, InterfaceError, OSError))
                    or state.startswith("08")
                    or state in {"53300", "57P03"}
                ):
                    raise AgentStorageUnavailableError(
                        "The Agent database is unavailable."
                    ) from exc
                raise
            finally:
                self._active.discard(task)

        if self._runtime is None:
            return await execute()
        return await self._runtime.run(execute)

    async def read(self, operation: Callable[[AsyncSession], Awaitable[_T]]) -> _T:
        async def query() -> _T:
            async with self.session() as session:
                return await operation(session)

        return await self.run(query)

    async def write(self, operation: Callable[[AsyncSession], Awaitable[_T]]) -> _T:
        """Fence late writes, including a deadline crossed during database I/O."""

        async def transaction() -> _T:
            guard = run_write_guard.get()
            if guard is not None:
                guard()
            async with self.session() as session, session.begin():
                result = await operation(session)
                if guard is not None:
                    await session.flush()
                    guard()
                return result

        return await self.run(transaction)

    async def close(self) -> None:
        if self._runtime is None:
            await self.engine.dispose()
            return

        async def retire() -> None:
            self._closed = True
            if self._active:
                _, pending = await asyncio.wait(self._active, timeout=5)
                for task in pending:
                    task.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)
            await self.engine.dispose()

        # Retiring the final reference must finish even if the caller disconnects.
        await self._runtime.run(retire, cancellable=False)
