"""Short, ownership-checked transactions for distributed inference."""

from __future__ import annotations

import asyncio
import hashlib
import random
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager, nullcontext
from datetime import UTC, datetime, timedelta
from functools import wraps
from typing import ParamSpec, TypeVar

from sqlalchemy import delete, func, insert, select, tuple_, update
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.ext.asyncio import AsyncSession

from meldfabric.domain.identity import identity_digest
from meldfabric.errors import (
    ControlDatabaseUnavailableError,
    RunAlreadyActiveError,
    RunConflictError,
    RunIdAlreadyUsedError,
    ThreadAwaitingResumeError,
    ThreadBusyError,
)
from meldfabric.storage.database import AsyncDatabase
from meldfabric.storage.schema import AgentRunRecord, AgentSessionRecord, ThreadLeaseRecord
from meldfabric.storage.sql import affected_rows
from meldfabric.storage.types import RuntimeLease, StoredAgentRun

_P = ParamSpec("_P")
_R = TypeVar("_R")


def _rolled_back(exc: DBAPIError) -> bool:
    """Only replay a transaction known to have been rolled back by the server."""
    orig = exc.orig
    return bool(
        (orig is not None and orig.args and orig.args[0] == 1213)
        or getattr(orig, "sqlstate", None) in {"40P01", "40001"}
    )


def coordination_transaction(fn: Callable[_P, Awaitable[_R]]) -> Callable[_P, Awaitable[_R]]:
    """Retry short SQL transactions only. Never include tools or model execution."""

    @wraps(fn)
    async def run(*args: _P.args, **kwargs: _P.kwargs) -> _R:
        try:
            async with asyncio.timeout(5):
                attempt = 0
                while True:
                    try:
                        return await fn(*args, **kwargs)
                    except DBAPIError as exc:
                        if attempt == 2 or not _rolled_back(exc):
                            raise
                        await asyncio.sleep(random.uniform(0.005, 0.025) * (2**attempt))
                        attempt += 1
        except (DBAPIError, PoolTimeout, TimeoutError) as exc:
            raise ControlDatabaseUnavailableError(
                "The control database could not coordinate this run. Check its availability."
            ) from exc

    return run


def _duplicate(exc: IntegrityError) -> bool:
    orig = exc.orig
    return bool(
        (orig is not None and orig.args and orig.args[0] == 1062)
        or getattr(orig, "sqlstate", None) == "23505"
        or getattr(orig, "sqlite_errorcode", None) in {1555, 2067}
    )


def _ownership(lease: RuntimeLease):
    return (
        ThreadLeaseRecord.id == lease.id,
        ThreadLeaseRecord.owner_instance_id == lease.owner_instance_id,
        ThreadLeaseRecord.run_id == lease.run_id,
        ThreadLeaseRecord.fencing_token == lease.fencing_token,
    )


class RunRepository:
    def __init__(self, database: AsyncDatabase) -> None:
        self.database = database
        # WAL still admits only one SQLite writer. Queue short local writes fairly
        # rather than making pooled connections block one another in busy_timeout.
        self._writer = asyncio.Lock() if database.engine.dialect.name == "sqlite" else nullcontext()

    @asynccontextmanager
    async def _write_transaction(self) -> AsyncIterator[AsyncSession]:
        async with self._writer, self.database.session() as session, session.begin():
            yield session

    @staticmethod
    def thread_lease_id(
        workspace_id: str,
        agent_id: str,
        user_id: str,
        external_thread_id: str,
    ) -> str:
        return identity_digest(workspace_id, agent_id, user_id, external_thread_id)

    @staticmethod
    def _clock(session):
        dialect = session.bind.dialect.name
        if dialect == "mysql":
            return func.utc_timestamp()
        if dialect == "postgresql":
            return func.timezone("UTC", func.clock_timestamp())
        return func.current_timestamp()

    @classmethod
    async def _database_now(cls, session) -> datetime:
        value = await session.scalar(select(cls._clock(session)))
        if isinstance(value, str):
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if not isinstance(value, datetime):
            raise TypeError("the control database did not return a valid UTC timestamp")
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC).replace(microsecond=0)

    async def _claim(
        self,
        session: AsyncSession,
        *,
        workspace_id: str,
        agent_id: str,
        user_id: str,
        external_thread_id: str,
        owner_instance_id: str,
        run_id: str,
        ttl_seconds: int,
    ) -> RuntimeLease:
        """First write in the transaction. Never lock an empty index gap before INSERT."""
        key = self.thread_lease_id(workspace_id, agent_id, user_id, external_thread_id)
        for _ in range(3):
            now = await self._database_now(session)
            expires = now + timedelta(seconds=ttl_seconds)
            lease = RuntimeLease(
                key,
                workspace_id,
                agent_id,
                user_id,
                external_thread_id,
                owner_instance_id,
                run_id,
                1,
                expires,
            )
            try:
                await session.execute(
                    insert(ThreadLeaseRecord).values(
                        id=key,
                        workspace_id=workspace_id,
                        agent_id=agent_id,
                        user_id=user_id,
                        external_thread_id=external_thread_id,
                        owner_instance_id=owner_instance_id,
                        run_id=run_id,
                        fencing_token=1,
                        expires_at=expires,
                        created_at=now,
                        updated_at=now,
                    )
                )
                return lease
            except IntegrityError as exc:
                if not _duplicate(exc):
                    raise
                await session.rollback()

            # A competing request committed the row. Take it over only while expired.
            now = await self._database_now(session)
            expires = now + timedelta(seconds=ttl_seconds)
            taken = await session.execute(
                update(ThreadLeaseRecord)
                .where(ThreadLeaseRecord.id == key, ThreadLeaseRecord.expires_at <= now)
                .values(
                    owner_instance_id=owner_instance_id,
                    run_id=run_id,
                    fencing_token=ThreadLeaseRecord.fencing_token + 1,
                    expires_at=expires,
                    updated_at=now,
                )
            )
            current = await session.get(ThreadLeaseRecord, key)
            if current is None:
                # A concurrent release won. Drop any gap lock before trying INSERT again.
                await session.rollback()
                continue
            if affected_rows(taken):
                await session.execute(
                    update(AgentRunRecord)
                    .where(
                        AgentRunRecord.workspace_id == workspace_id,
                        AgentRunRecord.agent_id == agent_id,
                        AgentRunRecord.user_id == user_id,
                        AgentRunRecord.external_thread_id == external_thread_id,
                        AgentRunRecord.status == "running",
                    )
                    .values(
                        status="abandoned", terminal_reason="THREAD_LEASE_EXPIRED", updated_at=now
                    )
                )
                return self._runtime_lease(current)
            if current.run_id == run_id:
                raise RunAlreadyActiveError(
                    f"run id {run_id!r} is already active",
                    details={
                        "run_id": run_id,
                        "agent_id": agent_id,
                        "thread_id": external_thread_id,
                    },
                )
            raise ThreadBusyError(
                "another run is already active for this Agent thread",
                details={
                    "agent_id": agent_id,
                    "thread_id": external_thread_id,
                    "active_run_id": current.run_id,
                },
            )
        raise ThreadBusyError("the thread changed ownership during admission")

    @coordination_transaction
    async def acquire_thread_lease(
        self,
        *,
        workspace_id: str,
        agent_id: str,
        user_id: str,
        external_thread_id: str,
        owner_instance_id: str,
        run_id: str,
        ttl_seconds: int,
    ) -> RuntimeLease:
        """Acquire an independent, short-lived operation lease."""
        async with self._writer, self.database.session() as session:
            lease = await self._claim(
                session,
                workspace_id=workspace_id,
                agent_id=agent_id,
                user_id=user_id,
                external_thread_id=external_thread_id,
                owner_instance_id=owner_instance_id,
                run_id=run_id,
                ttl_seconds=ttl_seconds,
            )
            await session.commit()
            return lease

    @coordination_transaction
    async def release_thread_lease(self, lease: RuntimeLease) -> bool:
        async with self._write_transaction() as session:
            return bool(
                affected_rows(
                    await session.execute(delete(ThreadLeaseRecord).where(*_ownership(lease)))
                )
            )

    @coordination_transaction
    async def renew_thread_leases(
        self, owner: str, leases: Sequence[RuntimeLease], *, ttl_seconds: int
    ) -> set[str]:
        """Renew a bounded batch, identifying any missing or superseded claims."""
        if not leases:
            return set()
        async with self._write_transaction() as session:
            now = await self._database_now(session)
            identity = tuple_(
                ThreadLeaseRecord.id, ThreadLeaseRecord.run_id, ThreadLeaseRecord.fencing_token
            )
            matches = (
                ThreadLeaseRecord.owner_instance_id == owner,
                identity.in_([(lease.id, lease.run_id, lease.fencing_token) for lease in leases]),
                ThreadLeaseRecord.expires_at > now,
            )
            result = await session.execute(
                update(ThreadLeaseRecord)
                .where(*matches)
                .values(expires_at=now + timedelta(seconds=ttl_seconds), updated_at=now)
            )
            if affected_rows(result) == len(leases):
                return {lease.id for lease in leases}
            return set(await session.scalars(select(ThreadLeaseRecord.id).where(*matches)))

    @coordination_transaction
    async def cancellation_requests(self, owner: str) -> set[str]:
        async with self.database.session() as session:
            return set(
                await session.scalars(
                    select(AgentRunRecord.id).where(
                        AgentRunRecord.owner_instance_id == owner,
                        AgentRunRecord.status == "running",
                        AgentRunRecord.cancel_requested.is_(True),
                    )
                )
            )

    @staticmethod
    def _session_query(workspace_id: str, agent_id: str, user_id: str, thread_id: str):
        return (
            select(AgentSessionRecord.internal_thread_id)
            .where(
                AgentSessionRecord.workspace_id == workspace_id,
                AgentSessionRecord.agent_id == agent_id,
                AgentSessionRecord.user_id == user_id,
                AgentSessionRecord.external_thread_id == thread_id,
                ~AgentSessionRecord.internal_thread_id.startswith(
                    "meldfabric_namespace_", autoescape=True
                ),
            )
            .limit(1)
        )

    async def find_agent_session(
        self, *, workspace_id: str, agent_id: str, user_id: str, external_thread_id: str
    ) -> str | None:
        async with self.database.session() as session:
            stored = await session.scalar(
                self._session_query(workspace_id, agent_id, user_id, external_thread_id)
            )
            if stored is not None:
                return stored
            # Stateless runs already carry the mapping. They need no separate session row.
            return await session.scalar(
                select(AgentRunRecord.internal_thread_id)
                .where(
                    AgentRunRecord.workspace_id == workspace_id,
                    AgentRunRecord.agent_id == agent_id,
                    AgentRunRecord.user_id == user_id,
                    AgentRunRecord.external_thread_id == external_thread_id,
                )
                .limit(1)
            )

    @staticmethod
    def _paused_query(workspace_id: str, agent_id: str, user_id: str, thread_id: str):
        return (
            select(AgentRunRecord)
            .where(
                AgentRunRecord.workspace_id == workspace_id,
                AgentRunRecord.agent_id == agent_id,
                AgentRunRecord.user_id == user_id,
                AgentRunRecord.external_thread_id == thread_id,
                AgentRunRecord.status == "interrupted",
            )
            .order_by(AgentRunRecord.updated_at.desc(), AgentRunRecord.created_at.desc())
            .limit(1)
        )

    @coordination_transaction
    async def admit_run(
        self,
        *,
        workspace_id: str,
        agent_id: str,
        user_id: str,
        external_thread_id: str,
        owner_instance_id: str,
        run_id: str,
        ttl_seconds: int,
        config_generation: int,
        session_database_ref: str | None,
        memory_database_ref: str | None,
        resume_record_id: str | None,
    ) -> tuple[RuntimeLease, StoredAgentRun]:
        """Lease, check pending input and persist run identity in one transaction."""
        async with self._writer, self.database.session() as session:
            lease = await self._claim(
                session,
                workspace_id=workspace_id,
                agent_id=agent_id,
                user_id=user_id,
                external_thread_id=external_thread_id,
                owner_instance_id=owner_instance_id,
                run_id=run_id,
                ttl_seconds=ttl_seconds,
            )
            key = workspace_id, agent_id, user_id, external_thread_id
            paused = await session.scalar(self._paused_query(*key))
            if resume_record_id is not None:
                if (
                    paused is None
                    or paused.id != resume_record_id
                    or paused.config_generation != config_generation
                ):
                    raise RunConflictError("the interrupted run is no longer available")
            elif paused is not None:
                raise ThreadAwaitingResumeError(
                    "the thread has a pending interrupt",
                    details={
                        "endpoint_id": agent_id,
                        "thread_id": external_thread_id,
                        "paused_run_id": paused.run_id,
                    },
                )

            internal = paused.internal_thread_id if paused else "meldfabric_" + lease.id
            if session_database_ref is not None or memory_database_ref is not None:
                existing = await session.scalar(self._session_query(*key))
                if existing is not None:
                    internal = existing
                else:
                    session.add(
                        AgentSessionRecord(
                            id=hashlib.sha256(internal.encode()).hexdigest(),
                            workspace_id=workspace_id,
                            agent_id=agent_id,
                            user_id=user_id,
                            external_thread_id=external_thread_id,
                            internal_thread_id=internal,
                            session_database_ref=session_database_ref,
                            memory_database_ref=memory_database_ref,
                        )
                    )
                    await session.flush()
            record = AgentRunRecord(
                id=identity_digest(*key, run_id),
                workspace_id=workspace_id,
                agent_id=agent_id,
                user_id=user_id,
                external_thread_id=external_thread_id,
                internal_thread_id=internal,
                run_id=run_id,
                config_generation=config_generation,
                status="running",
                owner_instance_id=owner_instance_id,
                fencing_token=lease.fencing_token,
                cancel_requested=False,
                interrupt_ids=[],
                parent_run_id=(paused.parent_run_id or paused.run_id) if paused else None,
            )
            session.add(record)
            try:
                await session.flush()
            except IntegrityError as exc:
                if not _duplicate(exc):
                    raise
                raise RunIdAlreadyUsedError(
                    "run id has already been used on this thread",
                    details={"run_id": run_id, "thread_id": external_thread_id},
                ) from exc
            await session.commit()
            return lease, self._stored_run(record)

    @coordination_transaction
    async def finish_agent_run(
        self,
        record_id: str,
        *,
        status: str,
        interrupt_ids: list[str] | None = None,
        terminal_reason: str | None = None,
        lease: RuntimeLease | None = None,
        superseded_record_id: str | None = None,
    ) -> bool:
        """Commit the outcome and release the exact lease in the same transaction."""
        async with self._write_transaction() as session:
            conditions = [AgentRunRecord.id == record_id]
            if lease is None:
                # Only a paused run can be abandoned without its original lease.
                conditions.append(AgentRunRecord.status == "interrupted")
            else:
                # Compare on the server at deletion time, including when a
                # competing claimant has been waiting on the same row.
                expiry = ThreadLeaseRecord.expires_at
                valid = (
                    func.datetime(expiry) if session.get_bind().dialect.name == "sqlite" else expiry
                ) > self._clock(session)
                released = await session.execute(
                    delete(ThreadLeaseRecord).where(*_ownership(lease), valid)
                )
                if not affected_rows(released):
                    return False
                conditions.extend(
                    [
                        AgentRunRecord.status == "running",
                        AgentRunRecord.run_id == lease.run_id,
                        AgentRunRecord.owner_instance_id == lease.owner_instance_id,
                        AgentRunRecord.fencing_token == lease.fencing_token,
                    ]
                )
            result = await session.execute(
                update(AgentRunRecord)
                .where(*conditions)
                .values(
                    status=status,
                    interrupt_ids=interrupt_ids or [],
                    terminal_reason=terminal_reason,
                )
            )
            if not affected_rows(result):
                await session.rollback()
                return False
            if superseded_record_id is not None:
                await session.execute(
                    update(AgentRunRecord)
                    .where(
                        AgentRunRecord.id == superseded_record_id,
                        AgentRunRecord.status == "interrupted",
                    )
                    .values(status="resumed", interrupt_ids=[])
                )
            return True

    @coordination_transaction
    async def get_paused_agent_run(
        self, *, workspace_id: str, agent_id: str, user_id: str, external_thread_id: str
    ) -> StoredAgentRun | None:
        async with self.database.session() as session:
            record = await session.scalar(
                self._paused_query(workspace_id, agent_id, user_id, external_thread_id)
            )
            return self._stored_run(record) if record is not None else None

    @coordination_transaction
    async def request_run_cancellation(
        self,
        *,
        workspace_id: str,
        agent_id: str,
        run_id: str,
        user_id: str | None = None,
        external_thread_id: str | None = None,
    ) -> int:
        async with self._write_transaction() as session:
            if user_id is not None and external_thread_id is not None:
                record_id = identity_digest(
                    workspace_id, agent_id, user_id, external_thread_id, run_id
                )
            else:
                statement = select(AgentRunRecord.id).where(
                    AgentRunRecord.workspace_id == workspace_id,
                    AgentRunRecord.agent_id == agent_id,
                    AgentRunRecord.run_id == run_id,
                    AgentRunRecord.status == "running",
                )
                if external_thread_id is not None:
                    statement = statement.where(
                        AgentRunRecord.external_thread_id == external_thread_id
                    )
                if user_id is not None:
                    statement = statement.where(AgentRunRecord.user_id == user_id)
                matches = (await session.scalars(statement.limit(2))).all()
                if not matches:
                    return 0
                if len(matches) > 1:
                    raise RunConflictError(
                        "run id is ambiguous; provide a user identity and thread_id",
                        details={"run_id": run_id},
                    )
                record_id = matches[0]
            result = await session.execute(
                update(AgentRunRecord)
                .where(AgentRunRecord.id == record_id, AgentRunRecord.status == "running")
                .values(cancel_requested=True)
            )
            return affected_rows(result)

    @staticmethod
    def _stored_run(record: AgentRunRecord) -> StoredAgentRun:
        return StoredAgentRun(
            id=record.id,
            run_id=record.run_id,
            agent_id=record.agent_id,
            user_id=record.user_id,
            external_thread_id=record.external_thread_id,
            internal_thread_id=record.internal_thread_id,
            config_generation=record.config_generation,
            status=record.status,
            cancel_requested=record.cancel_requested,
            interrupt_ids=tuple(record.interrupt_ids or []),
            owner_instance_id=record.owner_instance_id,
            fencing_token=record.fencing_token,
            terminal_reason=record.terminal_reason,
            parent_run_id=record.parent_run_id,
        )

    @staticmethod
    def _runtime_lease(record: ThreadLeaseRecord) -> RuntimeLease:
        return RuntimeLease(
            id=record.id,
            workspace_id=record.workspace_id,
            agent_id=record.agent_id,
            user_id=record.user_id,
            thread_id=record.external_thread_id,
            owner_instance_id=record.owner_instance_id,
            run_id=record.run_id,
            fencing_token=record.fencing_token,
            expires_at=record.expires_at,
        )
