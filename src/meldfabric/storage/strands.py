"""SQL-backed Strands storage for sessions, snapshots, and plugin state."""

from __future__ import annotations

import builtins
import hashlib
import logging
from datetime import datetime
from typing import Any

from filelock import AsyncFileLock
from sqlalchemy import JSON, DateTime, LargeBinary, String, Text, delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from meldfabric.storage.database import AsyncDatabase

logger = logging.getLogger(__name__)


class StrandsStorageBase(DeclarativeBase):
    """Tables installed in user-selected runtime databases."""


class StrandsStorageRecord(StrandsStorageBase):
    """Opaque Strands bytes keyed within a MeldFabric-owned logical namespace."""

    __tablename__ = "meldfabric_strands_storage"

    namespace: Mapped[str] = mapped_column(String(255), primary_key=True)
    key_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    storage_key: Mapped[str] = mapped_column(Text)
    payload: Mapped[bytes] = mapped_column(LargeBinary)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )


class StrandsMemoryRecord(StrandsStorageBase):
    """One idempotent long-term memory entry in an isolated MeldFabric scope."""

    __tablename__ = "meldfabric_strands_memory"

    namespace: Mapped[str] = mapped_column(String(255), primary_key=True)
    scope_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    entry_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    scope_key: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    entry_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )


async def initialize_schema(database: AsyncDatabase) -> None:
    """Serialize first-use DDL across workers using one connection, even with pool_size=1."""

    async def create() -> None:
        engine = database.engine
        name = engine.url.database
        create_all = StrandsStorageBase.metadata.create_all
        if engine.dialect.name == "sqlite" and name and name != ":memory:":
            async with (
                AsyncFileLock(name + ".strands-setup.lock", timeout=30),
                engine.begin() as connection,
            ):
                await connection.run_sync(create_all)
            return

        identity = hashlib.sha256(f"meldfabric:strands:{name}".encode()).hexdigest()
        async with engine.begin() as connection:
            if engine.dialect.name == "postgresql":
                await connection.execute(
                    text("SELECT pg_advisory_xact_lock(:id)"), {"id": int(identity[:15], 16)}
                )
            if engine.dialect.name == "mysql":
                lock = {"name": "meldfabric:" + identity[:48]}
                if await connection.scalar(text("SELECT GET_LOCK(:name, 30)"), lock) != 1:
                    raise TimeoutError("timed out acquiring the Strands schema lock")
                try:
                    await connection.run_sync(create_all)
                finally:
                    await connection.execute(text("SELECT RELEASE_LOCK(:name)"), lock)
            else:
                await connection.run_sync(create_all)

    await database.run(create)


class SQLStorage:
    """Implement the Strands ``Storage`` protocol on a MeldFabric database resource.

    Strands intentionally treats keys and payloads as opaque.  Keeping one compact
    table lets sessions, context offloading, plugin state, and future SDK features use
    the same database resource without coupling this library to their JSON formats.
    The database-level thread lease remains the single-writer guarantee for a live
    conversation; this class only makes individual writes transactional.
    """

    def __init__(self, database: AsyncDatabase, *, namespace: str) -> None:
        if not namespace or len(namespace) > 255:
            raise ValueError("Strands SQL storage namespace must contain 1-255 characters")
        self.database = database
        self.namespace = namespace
        self._initialized = False

    async def initialize(self) -> None:
        if self._initialized:
            return
        await initialize_schema(self.database)
        self._initialized = True

    async def write(self, key: str, data: bytes) -> None:
        self._validate_key(key)
        if not isinstance(data, bytes):
            raise TypeError("Strands storage payload must be bytes")
        await self.initialize()
        digest = self._key_hash(key)

        async def save(session: AsyncSession) -> None:
            record = await session.get(StrandsStorageRecord, (self.namespace, digest))
            if record is None:
                session.add(
                    StrandsStorageRecord(
                        namespace=self.namespace,
                        key_hash=digest,
                        storage_key=key,
                        payload=data,
                    )
                )
            else:
                self._verify_key(record, key)
                record.payload = data

        await self.database.write(save)
        logger.debug("Session storage write completed bytes=%d", len(data))

    async def read(self, key: str) -> bytes | None:
        self._validate_key(key)
        await self.initialize()

        async def load(session: AsyncSession) -> bytes | None:
            record = await session.get(
                StrandsStorageRecord,
                (self.namespace, self._key_hash(key)),
            )
            logger.debug("Session storage read found=%s", record is not None)
            if record is None:
                return None
            self._verify_key(record, key)
            return bytes(record.payload)

        return await self.database.read(load)

    async def delete(self, key: str) -> None:
        self._validate_key(key)
        await self.initialize()

        async def remove(session: AsyncSession) -> None:
            record = await session.get(
                StrandsStorageRecord,
                (self.namespace, self._key_hash(key)),
            )
            if record is not None:
                self._verify_key(record, key)
                await session.delete(record)

        await self.database.write(remove)

    async def list(self, query: str = "") -> list[str]:
        if not isinstance(query, str):
            raise TypeError("Strands SQL storage list query must be a string prefix")
        await self.initialize()

        async def matching(session: AsyncSession) -> list[str]:
            keys = (
                await session.scalars(
                    select(StrandsStorageRecord.storage_key).where(
                        StrandsStorageRecord.namespace == self.namespace
                    )
                )
            ).all()
            return sorted(key for key in keys if key.startswith(query))

        return await self.database.read(matching)

    async def search(self, query: str) -> builtins.list[Any]:
        # Use the SDK's stable keyword strategy rather than duplicating its scoring.
        from strands.storage.search import KeywordSearchStrategy

        return await KeywordSearchStrategy().search(self, query)

    async def clear(self) -> None:
        """Remove this namespace without touching unrelated MeldFabric data."""

        await self.initialize()

        async def remove(session: AsyncSession) -> None:
            await session.execute(
                delete(StrandsStorageRecord).where(StrandsStorageRecord.namespace == self.namespace)
            )

        await self.database.write(remove)

    async def delete_prefix(self, prefix: str) -> int:
        """Delete keys under one SDK-owned scope and return the removed count."""

        if not prefix:
            raise ValueError("Strands storage delete prefix must not be empty")
        keys = await self.list(prefix)
        if not keys:
            return 0

        async def remove(session: AsyncSession) -> None:
            await session.execute(
                delete(StrandsStorageRecord).where(
                    StrandsStorageRecord.namespace == self.namespace,
                    StrandsStorageRecord.key_hash.in_([self._key_hash(key) for key in keys]),
                )
            )

        await self.database.write(remove)
        return len(keys)

    @staticmethod
    def _validate_key(key: str) -> None:
        if not isinstance(key, str) or not key:
            raise ValueError("Strands storage key must be a non-empty string")

    @staticmethod
    def _key_hash(key: str) -> str:
        return hashlib.sha256(key.encode("utf-8")).hexdigest()

    @staticmethod
    def _verify_key(record: StrandsStorageRecord, key: str) -> None:
        if record.storage_key != key:
            raise RuntimeError("SHA-256 collision detected in Strands SQL storage")
