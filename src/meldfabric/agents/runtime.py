"""Revision-aware compiled Agent cache and invocation service."""

from __future__ import annotations

import asyncio
import logging
import os
import socket
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from meldfabric.agents.concurrency import KeyedAsyncLock
from meldfabric.agents.logging_hooks import RunLog
from meldfabric.agents.types import ActiveRun, NativeExecutionResult, PausedRun
from meldfabric.domain.identity import identity_digest
from meldfabric.errors import (
    AgentDisabledError,
    AgentNotFoundError,
    ConfigurationRevisionUnavailableError,
    OptionalDependencyError,
    RunAlreadyActiveError,
    RunCancelledError,
    RunConflictError,
    RunIdAlreadyUsedError,
    RunLeaseLostError,
    RunNotFoundError,
    ServiceSuspendedError,
    ThreadAwaitingResumeError,
    ThreadBusyError,
    public_run_error,
)
from meldfabric.identity import UserIdentity
from meldfabric.runtime.logging import log_context, log_event, resource_name
from meldfabric.storage import RuntimeLease

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from meldfabric.agents.native_compiler import StrandsCompiledExecutable
    from meldfabric.app import AgentKit
    from meldfabric.storage import SystemRepository


class AgentRuntimeManager:
    lease_ttl_seconds = 45
    lease_renew_interval_seconds = 10
    lease_abort_margin_seconds = 10
    coordination_io_timeout_seconds = 5
    instance_heartbeat_interval_seconds = 3

    def __init__(self, agent_kit: AgentKit, *, config_dir: Path) -> None:
        self.agent_kit = agent_kit
        self.config_dir = config_dir
        self._compiled: dict[tuple[int, str, str, int, int], StrandsCompiledExecutable] = {}
        self._locks: dict[tuple[int, str, str, int, int], asyncio.Lock] = {}
        self._active_runs: dict[tuple[str, str, str, str], ActiveRun] = {}
        self._paused_runs: dict[tuple[str, str, str], PausedRun] = {}
        # Runtime state is owned by a logical Agent thread.  A keyed lock keeps
        # start/resume/finish transitions atomic for that thread without serializing
        # unrelated users and conversations in this process.  Cross-process exclusion
        # remains the responsibility of the database-backed thread lease.
        self._run_locks: KeyedAsyncLock[tuple[str, str, str]] = KeyedAsyncLock()
        self.instance_id = f"inst_{uuid.uuid4().hex}"
        self._hostname = socket.gethostname()
        self._process_id = os.getpid()
        self._instance_heartbeat_task: asyncio.Task[None] | None = None
        self._maintenance_task: asyncio.Task[None] | None = None
        self._maintenance_interval_override: float | None = None
        self._lifecycle_references = 0

    @property
    def maintenance_interval_seconds(self) -> float:
        if self._maintenance_interval_override is not None:
            return self._maintenance_interval_override
        return float(self.agent_kit.runtime_config.runtime.maintenance_interval_seconds)

    @maintenance_interval_seconds.setter
    def maintenance_interval_seconds(self, value: float) -> None:
        """Allow focused runtime tests to shorten the otherwise configured interval."""

        self._maintenance_interval_override = value

    @property
    def active_run_count(self) -> int:
        return len(self._active_runs)

    @property
    def started(self) -> bool:
        return self._instance_heartbeat_task is not None

    async def start(self) -> None:
        self._lifecycle_references += 1
        if self._instance_heartbeat_task is not None:
            return
        try:
            await self.agent_kit.asynchronize_configuration()
            repository = await self.agent_kit.storage.control_repository(
                self.agent_kit.runtime_config
            )
            await self._register_instance(repository)
            self._instance_heartbeat_task = asyncio.create_task(
                self._instance_heartbeat_loop(repository),
                name=f"meldfabric-runtime-heartbeat-{self.instance_id}",
            )
            self._maintenance_task = asyncio.create_task(
                self._maintenance_loop(repository),
                name=f"meldfabric-runtime-maintenance-{self.instance_id}",
            )
        except Exception:
            self._lifecycle_references -= 1
            raise

    async def close(self) -> None:
        if self._lifecycle_references > 0:
            self._lifecycle_references -= 1
        if self._lifecycle_references > 0:
            return
        task = self._instance_heartbeat_task
        self._instance_heartbeat_task = None
        maintenance = self._maintenance_task
        self._maintenance_task = None
        tasks = [item for item in (task, maintenance) if item is not None]
        for item in tasks:
            item.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        secrets = self.agent_kit.storage.secrets
        if secrets is not None:
            try:
                await secrets.flush_key_usage()
            except Exception:
                logger.exception("Failed to flush inbound key usage during shutdown")
        repository = self.agent_kit.storage.system
        if repository is not None:
            try:
                await repository.stop_runtime_instance(self.instance_id)
            except Exception:
                logger.exception("Failed to mark runtime instance %s stopped", self.instance_id)

    async def _register_instance(self, repository: SystemRepository) -> None:
        await repository.register_runtime_instance(
            instance_id=self.instance_id,
            workspace_id=self.agent_kit.runtime_config.workspace.id,
            hostname=self._hostname,
            process_id=self._process_id,
            config_generation=self.agent_kit.snapshots.current.revision,
            catalog_digest=self.agent_kit.catalog_digest,
        )

    async def _instance_heartbeat_loop(self, repository: SystemRepository) -> None:
        failures = 0
        while True:
            try:
                await asyncio.sleep(self.instance_heartbeat_interval_seconds)
                suspended = await repository.runtime_instance_is_suspended(self.instance_id)
                if suspended:
                    if not self.agent_kit.runtime_suspended:
                        logger.info("Worker suspended")
                    self.agent_kit._runtime_suspended = True
                    await repository.heartbeat_runtime_instance(
                        instance_id=self.instance_id,
                        config_generation=self.agent_kit.snapshots.current.revision,
                        catalog_digest=self.agent_kit.catalog_digest,
                        status="suspended",
                    )
                else:
                    status = (
                        "configuration_error"
                        if self.agent_kit.last_reload_error is not None
                        else "ready"
                    )
                    present = await repository.heartbeat_runtime_instance(
                        instance_id=self.instance_id,
                        config_generation=self.agent_kit.snapshots.current.revision,
                        catalog_digest=self.agent_kit.catalog_digest,
                        status=status,
                    )
                    if not present:
                        await self._register_instance(repository)
                if failures:
                    logger.info("Heartbeat recovered failures=%d", failures)
                    failures = 0
            except asyncio.CancelledError:
                raise
            except Exception:
                failures += 1
                if failures == 1 or failures % 20 == 0:
                    logger.exception("Runtime heartbeat failed failures=%d", failures)

    async def _maintenance_loop(self, repository: SystemRepository) -> None:
        """Run eventual-consistency work outside the liveness heartbeat."""

        while True:
            await asyncio.sleep(self.maintenance_interval_seconds)
            try:
                await self.agent_kit.asynchronize_configuration()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception(
                    "Runtime instance %s failed to synchronize configuration",
                    self.instance_id,
                )
            secrets = self.agent_kit.storage.secrets
            if secrets is not None:
                try:
                    count = await secrets.flush_key_usage()
                    if count:
                        logger.debug("Key usage flushed count=%d", count)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("Failed to flush inbound key usage")
            try:
                cleaned = await repository.cleanup_expired_runtime_state()
                if any(cleaned.values()):
                    logger.info("Expired runtime state cleaned counts=%s", cleaned)
                async with self.agent_kit._async_patch_lock:
                    await self.aprune()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Failed to clean expired runtime coordination state")

    async def compiled_endpoint(
        self,
        revision: int,
        endpoint_id: str,
    ) -> StrandsCompiledExecutable:
        snapshot = self.agent_kit.snapshots.snapshot(revision)
        endpoint = next(
            (item for item in snapshot.config.endpoints if item.id == endpoint_id), None
        )
        if endpoint is None:
            raise AgentNotFoundError(f"published endpoint {endpoint_id!r} does not exist")
        if not endpoint.enabled:
            raise AgentDisabledError(f"published endpoint {endpoint_id!r} is disabled")
        registry = self.agent_kit.tool_registry
        tool_generation, definitions = registry.snapshot(
            revision,
            refresh=revision == self.agent_kit.snapshots.current.revision,
        )
        key = (
            revision,
            endpoint.target_type,
            endpoint.target_ref,
            self.agent_kit.registrations.generation,
            tool_generation,
        )
        existing = self._compiled.get(key)
        if existing is not None:
            return existing
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            existing = self._compiled.get(key)
            if existing is not None:
                return existing
            try:
                from meldfabric.agents.native_compiler import NativeStrandsCompiler
            except ImportError as exc:
                raise OptionalDependencyError(
                    "Core dependencies are missing; reinstall meldfabric with dependencies"
                ) from exc
            storage = await self.agent_kit.storage.initialize_revision(
                snapshot.config,
                make_current=False,
            )
            persistence = await self.agent_kit.persistence.initialize_revision(
                snapshot.config,
                make_current=False,
            )
            compiler = NativeStrandsCompiler(
                model_adapters=self.agent_kit.model_adapters,
                secrets=storage.secrets,
                strands_storages=persistence.strands_storages,
                strands_databases=persistence.strands_databases,
                registration_runtime=self.agent_kit.registrations,
                mcp_manager=self.agent_kit.mcp,
                remote_agent_manager=self.agent_kit.remote_agents,
                skill_manager=self.agent_kit.skills,
                tool_definitions=definitions,
            )
            compiled = await compiler.compile_target(
                snapshot.config,
                target_type=endpoint.target_type,
                target_ref=endpoint.target_ref,
            )
            self.agent_kit.features.require_agent(
                snapshot.config,
                compiled.primary_agent_id,
            )
            self._compiled[key] = compiled
            log_event(
                "Endpoint",
                f'Compiled "{resource_name(endpoint)}"',
                level=logging.DEBUG,
                target_id=endpoint.target_ref,
                config=revision,
            )
            return compiled

    async def invoke(
        self,
        endpoint_id: str,
        messages: list[dict[str, Any]],
        *,
        user_id: str,
        thread_id: str,
        identity: UserIdentity | None = None,
        revision: int | None = None,
    ) -> tuple[dict[str, Any], int, str]:
        if revision is None:
            revision = self.agent_kit.snapshots.current.revision
        run_id = f"run_{uuid.uuid4().hex}"
        latest_result: dict[str, Any] = {}

        async for event in self.stream(
            endpoint_id,
            {"messages": messages},
            user_id=user_id,
            thread_id=thread_id,
            run_id=run_id,
            identity=identity,
            revision=revision,
        ):
            if isinstance(event, NativeExecutionResult):
                latest_result = event.as_dict()
        return latest_result, revision, run_id

    async def stream(
        self,
        endpoint_id: str,
        runtime_input: Any,
        *,
        user_id: str,
        thread_id: str,
        run_id: str,
        identity: UserIdentity | None = None,
        revision: int | None = None,
        resume_entries: list[dict[str, Any]] | None = None,
    ):
        activity = RunLog(run_id, endpoint_id)
        terminal_seen = False
        orchestration_result = None
        iterator = self._stream_impl(
            endpoint_id,
            runtime_input,
            activity=activity,
            run_id=run_id,
            user_id=user_id,
            thread_id=thread_id,
            identity=identity,
            revision=revision,
            resume_entries=resume_entries,
        )
        try:
            async for item in iterator:
                if isinstance(item, dict) and item.get("type") == "multiagent_result":
                    orchestration_result = item.get("result")
                if isinstance(item, NativeExecutionResult):
                    terminal_seen = True
                    status = "interrupted" if item.interrupts else "completed"
                    if orchestration_result is not None:
                        status = orchestration_result.status.value
                    usage = (
                        getattr(orchestration_result or item.metrics, "accumulated_usage", None)
                        or {}
                    )
                    if item.interrupts:
                        log_event(
                            "Interaction",
                            "Waiting for input",
                            run_id=run_id,
                            count=len(item.interrupts),
                        )
                    activity.finish(
                        status,
                        level=logging.ERROR if status == "failed" else logging.INFO,
                        stop_reason=item.stop_reason,
                        interrupts=len(item.interrupts) or None,
                        input_tokens=usage.get("inputTokens"),
                        output_tokens=usage.get("outputTokens"),
                    )
                yield item
        except (RunCancelledError, asyncio.CancelledError, GeneratorExit):
            if not terminal_seen:
                activity.finish("cancelled")
            raise
        except Exception as exc:
            public = public_run_error(exc)
            rejected = isinstance(
                exc,
                (RunConflictError, AgentDisabledError, AgentNotFoundError, ServiceSuspendedError),
            ) and not isinstance(exc, RunLeaseLostError)
            activity.finish(
                "rejected" if rejected else "failed",
                code=public.code,
                level=logging.WARNING if rejected else logging.ERROR,
                exc_info=not rejected,
            )
            if public is exc:
                raise
            raise public from exc
        finally:
            await iterator.aclose()

    async def _stream_impl(
        self,
        endpoint_id: str,
        runtime_input: Any,
        *,
        activity: RunLog,
        run_id: str,
        user_id: str,
        thread_id: str,
        identity: UserIdentity | None = None,
        revision: int | None = None,
        resume_entries: list[dict[str, Any]] | None = None,
    ):
        if self.agent_kit.runtime_suspended:
            raise ServiceSuspendedError(
                "this service is suspended until the runtime process restarts"
            )
        if not self.agent_kit.accepts_new_runs:
            error = self.agent_kit.last_reload_error
            raise ConfigurationRevisionUnavailableError(
                "this runtime instance could not adopt the active configuration generation",
                details={
                    "local_generation": self.agent_kit.snapshots.current.revision,
                    "exception_type": type(error).__name__ if error is not None else None,
                },
            )
        selected_revision = revision or self.agent_kit.snapshots.current.revision
        pause_key = (endpoint_id, user_id, thread_id)
        interrupt_ids: set[str] = set()
        completed = False
        terminal: NativeExecutionResult | None = None
        async with self._pinned_snapshot(selected_revision) as snapshot:
            with log_context(run_id=run_id, endpoint_id=endpoint_id):
                compiled = await self.compiled_endpoint(snapshot.revision, endpoint_id)
            endpoint = next(item for item in snapshot.config.endpoints if item.id == endpoint_id)
            activity.endpoint = resource_name(endpoint)
            agent = next(
                item for item in snapshot.config.agents if item.id == compiled.primary_agent_id
            )
            session_database_ref = (
                agent.session_manager.database_ref if agent.session_manager is not None else None
            )
            if endpoint.target_type == "orchestration":
                orchestration = next(
                    item
                    for item in snapshot.config.orchestrations
                    if item.id == endpoint.target_ref
                )
                orchestration_session = getattr(orchestration, "session_manager", None)
                session_database_ref = (
                    orchestration_session.database_ref
                    if orchestration_session is not None
                    else None
                )
            metadata = {
                "workspace_id": snapshot.config.workspace.id,
                "agent_id": agent.id,
                "config_generation": snapshot.revision,
                "run_id": run_id,
                "user_id": user_id,
                "thread_id": thread_id,
            }
            trace_attributes = {
                "meldfabric.workspace.id": snapshot.config.workspace.id,
                "meldfabric.agent.id": agent.id,
                "meldfabric.config.generation": snapshot.revision,
                "meldfabric.run.id": run_id,
            }
            session_identity = (snapshot.config.workspace.id, endpoint_id, user_id, thread_id)
            internal_thread_id = "meldfabric_" + identity_digest(*session_identity)
            system_repository = self.agent_kit.storage.ready_system_for(snapshot.revision)
            async with self._exclusive_thread(
                snapshot.config.workspace.id,
                endpoint_id,
                user_id,
                thread_id,
                run_id=run_id,
            ) as lease:
                if system_repository is not None:
                    # Preserve earlier checkpoints only when their recorded owner matches
                    # all identity fields; a delimiter collision must never adopt them.
                    existing_thread = await system_repository.find_agent_session(
                        workspace_id=snapshot.config.workspace.id,
                        agent_id=endpoint_id,
                        user_id=user_id,
                        external_thread_id=thread_id,
                    )
                    if existing_thread is not None:
                        internal_thread_id = existing_thread
                    await system_repository.record_agent_session(
                        workspace_id=snapshot.config.workspace.id,
                        agent_id=endpoint_id,
                        user_id=user_id,
                        external_thread_id=thread_id,
                        internal_thread_id=internal_thread_id,
                        session_database_ref=session_database_ref,
                        memory_database_ref=(
                            agent.memory_manager.database_ref
                            if agent.memory_manager is not None
                            else None
                        ),
                    )
                effective_input = runtime_input
                if resume_entries is not None:
                    effective_input = await compiled.resume_input(
                        resume_entries,
                        user_id=user_id,
                        thread_id=internal_thread_id,
                    )
                control = await self._register_run(
                    run_id=run_id,
                    endpoint_id=endpoint_id,
                    user_id=user_id,
                    thread_id=thread_id,
                    resume=resume_entries is not None,
                    revision=selected_revision,
                    workspace_id=snapshot.config.workspace.id,
                    internal_thread_id=internal_thread_id,
                    system_repository=system_repository,
                    lease=lease,
                )
                target = orchestration if endpoint.target_type == "orchestration" else agent
                verb = "resumed" if resume_entries is not None else "started"
                if resume_entries is not None:
                    log_event(
                        "Interaction", "Input received", run_id=run_id, count=len(resume_entries)
                    )
                log_event(
                    "Endpoint",
                    f'Run {verb} · "{activity.endpoint}" → "{resource_name(target)}"',
                    run_id=run_id,
                    origin_run_id=control.origin_run_id or None,
                    endpoint_id=endpoint_id,
                    target_id=endpoint.target_ref,
                    kind=orchestration.kind if endpoint.target_type == "orchestration" else "agent",
                    config=snapshot.revision,
                    session_ref=identity_digest(*session_identity)[:16],
                )
                iterator = compiled.stream(
                    effective_input,
                    user_id=user_id,
                    thread_id=internal_thread_id,
                    metadata=metadata,
                    trace_attributes=trace_attributes,
                    identity=identity,
                    endpoint_id=endpoint_id,
                    run_id=run_id,
                    origin_run_id=control.origin_run_id,
                ).__aiter__()
                events: asyncio.Queue[tuple[str, Any]] = asyncio.Queue(maxsize=1)

                async def consume_stream() -> None:
                    """Keep every Strands ``anext`` call in one asyncio context.

                    Strands and OpenTelemetry attach context variables for the lifetime of
                    an async generator.  Calling successive ``anext`` operations from newly
                    created tasks detaches those tokens in a different context.  A dedicated
                    producer task preserves the context while this method independently waits
                    for distributed cancellation requests.
                    """

                    try:
                        async for streamed_item in iterator:
                            await events.put(("item", streamed_item))
                    except asyncio.CancelledError:
                        raise
                    except BaseException as exc:
                        await events.put(("error", exc))
                    else:
                        await events.put(("done", None))
                    finally:
                        close = getattr(iterator, "aclose", None)
                        if close is not None:
                            await close()

                # Tasks copy context at creation. Never hold a ContextVar token across
                # generator yields, as the caller may advance it from a different task.
                with activity.observe(snapshot.revision):
                    producer = asyncio.create_task(
                        consume_stream(),
                        name=f"meldfabric-strands-stream-{run_id}",
                    )
                cancellation = asyncio.create_task(self._wait_for_cancellation(control))
                next_event: asyncio.Task[tuple[str, Any]] | None = None
                try:
                    while True:
                        next_event = asyncio.create_task(events.get())
                        done, _pending = await asyncio.wait(
                            {next_event, cancellation},
                            return_when=asyncio.FIRST_COMPLETED,
                        )
                        if cancellation in done:
                            next_event.cancel()
                            await asyncio.gather(next_event, return_exceptions=True)
                            producer.cancel()
                            await asyncio.gather(producer, return_exceptions=True)
                            if control.abort_error is not None:
                                raise control.abort_error
                            raise RunCancelledError(
                                f"run {run_id!r} was cancelled",
                                details={"run_id": run_id},
                            )
                        event_kind, item = next_event.result()
                        if event_kind == "done":
                            if terminal is not None:
                                for interrupt in terminal.interrupts:
                                    interrupt_id = interrupt.get("id") or interrupt.get(
                                        "interruptId"
                                    )
                                    if interrupt_id:
                                        interrupt_ids.add(str(interrupt_id))
                            completed = True
                            break
                        if event_kind == "error":
                            raise item
                        if isinstance(item, NativeExecutionResult):
                            terminal = item
                        else:
                            yield item
                finally:
                    cancellation.cancel()
                    await asyncio.gather(cancellation, return_exceptions=True)
                    if next_event is not None and not next_event.done():
                        next_event.cancel()
                        await asyncio.gather(next_event, return_exceptions=True)
                    if not producer.done():
                        producer.cancel()
                    await asyncio.gather(producer, return_exceptions=True)
                    try:
                        finished = await self._finish_run(
                            control,
                            pause_key=pause_key,
                            revision=snapshot.revision,
                            interrupt_ids=interrupt_ids,
                            completed=completed,
                            was_resume=resume_entries is not None,
                        )
                    except Exception:
                        if completed:
                            raise
                        logger.exception("Failed to persist the outcome of run %s", run_id)
                    else:
                        if finished and not interrupt_ids and (completed or resume_entries is None):
                            try:
                                await self.agent_kit.remote_agents.close_interactions(
                                    snapshot.config, internal_thread_id
                                )
                            except Exception:
                                logger.exception(
                                    "Failed to close remote interactions for %s", run_id
                                )
            if terminal is not None:
                yield terminal

    @asynccontextmanager
    async def coordination_lease(self, scope: str, key: str, *, ttl_seconds: int = 45):
        """Acquire an existing SQL lease for a narrow, non-Agent operation."""
        config = self.agent_kit.runtime_config
        async with self._exclusive_thread(
            config.workspace.id,
            f"operation:{scope}",
            "-",
            key,
            ttl_seconds=ttl_seconds,
        ):
            yield

    @asynccontextmanager
    async def _exclusive_thread(
        self,
        workspace_id: str,
        endpoint_id: str,
        user_id: str,
        thread_id: str,
        *,
        run_id: str | None = None,
        ttl_seconds: int | None = None,
    ):
        repository = await self.agent_kit.storage.control_repository(self.agent_kit.runtime_config)
        await self._register_instance(repository)
        lease = await repository.acquire_thread_lease(
            workspace_id=workspace_id,
            agent_id=endpoint_id,
            user_id=user_id,
            external_thread_id=thread_id,
            owner_instance_id=self.instance_id,
            run_id=run_id or f"lease_{uuid.uuid4().hex}",
            ttl_seconds=ttl_seconds or self.lease_ttl_seconds,
        )
        try:
            yield lease
        finally:
            try:
                await repository.release_thread_lease(lease)
            except Exception:
                # The lease expires even when cleanup cannot reach the database.
                logger.exception("Failed to release thread lease %s", lease.id)

    async def revision_for_stream(
        self,
        *,
        endpoint_id: str,
        user_id: str,
        thread_id: str,
        resume: bool,
        admitted_revision: int | None = None,
    ) -> int:
        pause_key = (endpoint_id, user_id, thread_id)
        async with self._run_locks.hold(pause_key):
            paused, _ = await self._paused_run_locked(pause_key)
            if resume:
                if paused is None:
                    raise RunConflictError(
                        "cannot resume a thread without an interrupted run",
                        details={"endpoint_id": endpoint_id, "thread_id": thread_id},
                    )
                if admitted_revision is not None:
                    current, previous = (
                        next(
                            (
                                item
                                for item in self.agent_kit.snapshots.snapshot(
                                    revision
                                ).config.endpoints
                                if item.id == endpoint_id
                            ),
                            None,
                        )
                        for revision in (admitted_revision, paused.revision)
                    )
                    if (
                        current is None
                        or previous is None
                        or (current.target_type, current.target_ref)
                        != (previous.target_type, previous.target_ref)
                    ):
                        raise RunConflictError(
                            "the published endpoint target changed during the run"
                        )
                return paused.revision
            if paused is not None:
                raise RunConflictError(
                    "the thread has a pending interrupt and must be resumed or abandoned",
                    details={
                        "endpoint_id": endpoint_id,
                        "thread_id": thread_id,
                        "paused_run_id": paused.run_id,
                    },
                )
            return admitted_revision or self.agent_kit.snapshots.current.revision

    async def interrupted_run_id(
        self,
        *,
        endpoint_id: str,
        user_id: str,
        thread_id: str,
    ) -> str | None:
        pause_key = (endpoint_id, user_id, thread_id)
        async with self._run_locks.hold(pause_key):
            paused, _ = await self._paused_run_locked(pause_key)
            return paused.run_id if paused is not None else None

    async def _paused_run_locked(
        self, pause_key: tuple[str, str, str]
    ) -> tuple[PausedRun | None, SystemRepository | None]:
        endpoint_id, user_id, thread_id = pause_key
        retained = self._paused_runs.get(pause_key)
        for repository in self.agent_kit.storage.all_system_repositories():
            stored = await repository.get_paused_agent_run(
                workspace_id=self.agent_kit.runtime_config.workspace.id,
                agent_id=endpoint_id,
                user_id=user_id,
                external_thread_id=thread_id,
            )
            if stored is None:
                continue
            if retained is not None and retained.record_id == stored.id:
                return retained, repository
            await self.agent_kit.restore_runtime_snapshot(stored.config_generation, retain=True)
            paused = PausedRun(
                stored.run_id, stored.config_generation, stored.id, stored.parent_run_id
            )
            self._paused_runs[pause_key] = paused
            if retained is not None:
                self.agent_kit.snapshots.release(retained.revision)
            return paused, repository
        if retained is not None:
            if retained.record_id is None:
                return retained, None
            self._paused_runs.pop(pause_key)
            self.agent_kit.snapshots.release(retained.revision)
        return None, None

    async def cancel_run(
        self,
        run_id: str,
        *,
        endpoint_id: str,
        user_id: str | None = None,
        thread_id: str | None = None,
    ) -> None:
        lock_key: tuple[str, str, str] | None = None
        if thread_id is not None and user_id is not None:
            lock_key = (endpoint_id, user_id, thread_id)
        else:
            # A caller may omit ``thread_id`` when its run id is unambiguous.  Use the
            # local run index to recover the same session-scoped lock when possible;
            # a run owned by another process is coordinated by the database update.
            matches = self._matching_active_runs(
                run_id,
                endpoint_id=endpoint_id,
                user_id=user_id,
                thread_id=thread_id,
            )
            if len(matches) > 1:
                raise RunConflictError(
                    "run id is ambiguous; provide user identity and thread_id",
                    details={"run_id": run_id, "endpoint_id": endpoint_id},
                )
            if len(matches) == 1:
                matched = matches[0]
                lock_key = (matched.endpoint_id, matched.user_id, matched.thread_id)

        if lock_key is None:
            await self._cancel_run_locked(
                run_id,
                endpoint_id=endpoint_id,
                user_id=user_id,
                thread_id=thread_id,
            )
            return
        async with self._run_locks.hold(lock_key):
            await self._cancel_run_locked(
                run_id,
                endpoint_id=endpoint_id,
                user_id=user_id,
                thread_id=thread_id,
            )

    async def _cancel_run_locked(
        self,
        run_id: str,
        *,
        endpoint_id: str,
        user_id: str | None,
        thread_id: str | None,
    ) -> None:
        matches = self._matching_active_runs(
            run_id,
            endpoint_id=endpoint_id,
            user_id=user_id,
            thread_id=thread_id,
        )
        if len(matches) > 1:
            raise RunConflictError(
                "run id is ambiguous; provide user identity and thread_id",
                details={"run_id": run_id, "endpoint_id": endpoint_id},
            )
        # Notify a run owned by this process before waiting for database I/O.  Its
        # cancellation watcher can stop inference immediately while the durable flag is
        # propagated for other processes.
        for control in matches:
            control.cancel_requested.set()

        persisted = 0
        for repository in self.agent_kit.storage.all_system_repositories():
            persisted += await repository.request_run_cancellation(
                workspace_id=self.agent_kit.runtime_config.workspace.id,
                agent_id=endpoint_id,
                user_id=user_id,
                run_id=run_id,
                external_thread_id=thread_id,
            )
        if not matches and persisted == 0:
            raise RunNotFoundError(
                f"active run {run_id!r} was not found",
                details={"run_id": run_id, "endpoint_id": endpoint_id},
            )

        log_event("Endpoint", "Run cancellation requested", run_id=run_id, endpoint_id=endpoint_id)

    def _matching_active_runs(
        self,
        run_id: str,
        *,
        endpoint_id: str,
        user_id: str | None,
        thread_id: str | None,
    ) -> list[ActiveRun]:
        return [
            item
            for item in self._active_runs.values()
            if item.run_id == run_id
            and item.endpoint_id == endpoint_id
            and (user_id is None or item.user_id == user_id)
            and (thread_id is None or item.thread_id == thread_id)
        ]

    async def abandon_interrupted_run(
        self,
        run_id: str,
        *,
        endpoint_id: str,
        user_id: str,
        thread_id: str,
    ) -> None:
        """Cancel a persisted input-required run without attempting to resume it."""

        workspace_id = self.agent_kit.runtime_config.workspace.id
        pause_key = (endpoint_id, user_id, thread_id)
        async with (
            self._exclusive_thread(workspace_id, endpoint_id, user_id, thread_id),
            self._run_locks.hold(pause_key),
        ):
            paused, repository = await self._paused_run_locked(pause_key)
            if paused is None or paused.run_id != run_id:
                raise RunNotFoundError(
                    f"interrupted run {run_id!r} was not found",
                    details={"run_id": run_id, "endpoint_id": endpoint_id},
                )
            internal_thread_id = None
            if repository is not None:
                internal_thread_id = await repository.find_agent_session(
                    workspace_id=workspace_id,
                    agent_id=endpoint_id,
                    user_id=user_id,
                    external_thread_id=thread_id,
                )
            if internal_thread_id is None:
                internal_thread_id = "meldfabric_" + identity_digest(workspace_id, *pause_key)
            compiled = await self.compiled_endpoint(paused.revision, endpoint_id)
            await compiled.abandon_interrupt(user_id=user_id, thread_id=internal_thread_id)
            config = self.agent_kit.snapshots.snapshot(paused.revision).config
            await self.agent_kit.remote_agents.close_interactions(config, internal_thread_id)
            if repository is not None and paused.record_id is not None:
                await repository.finish_agent_run(paused.record_id, status="cancelled")
            self._paused_runs.pop(pause_key)
            self.agent_kit.snapshots.release(paused.revision)
        log_event("Interaction", "Interrupt abandoned", run_id=run_id, endpoint_id=endpoint_id)
        await self.aprune()

    async def _register_run(
        self,
        *,
        run_id: str,
        endpoint_id: str,
        user_id: str,
        thread_id: str,
        resume: bool,
        revision: int,
        workspace_id: str,
        internal_thread_id: str,
        system_repository: SystemRepository | None,
        lease: RuntimeLease,
    ) -> ActiveRun:
        pause_key = (endpoint_id, user_id, thread_id)
        async with self._run_locks.hold(pause_key):
            if any(
                item.run_id == run_id
                and item.endpoint_id == endpoint_id
                and item.user_id == user_id
                and item.thread_id == thread_id
                for item in self._active_runs.values()
            ):
                raise RunAlreadyActiveError(
                    f"run id {run_id!r} is already active",
                    details={"run_id": run_id},
                )
            if any(
                item.endpoint_id == endpoint_id
                and item.user_id == user_id
                and item.thread_id == thread_id
                for item in self._active_runs.values()
            ):
                raise ThreadBusyError(
                    "another run is already active for this Agent thread",
                    details={"endpoint_id": endpoint_id, "thread_id": thread_id},
                )
            paused, _ = await self._paused_run_locked(pause_key)
            if resume and (paused is None or paused.revision != revision):
                raise RunConflictError("the interrupted run revision is no longer available")
            if not resume and paused is not None:
                raise ThreadAwaitingResumeError(
                    "the thread has a pending interrupt",
                    details={
                        "endpoint_id": endpoint_id,
                        "thread_id": thread_id,
                        "paused_run_id": paused.run_id,
                    },
                )
            control = ActiveRun(
                run_id=run_id,
                endpoint_id=endpoint_id,
                user_id=user_id,
                thread_id=thread_id,
                cancel_requested=asyncio.Event(),
                lease=lease,
                origin_run_id=(
                    paused.origin_run_id or paused.run_id if resume and paused else None
                ),
            )
            if system_repository is not None:
                stored = await system_repository.start_agent_run(
                    workspace_id=workspace_id,
                    agent_id=endpoint_id,
                    user_id=user_id,
                    external_thread_id=thread_id,
                    internal_thread_id=internal_thread_id,
                    run_id=run_id,
                    config_generation=revision,
                    parent_run_id=control.origin_run_id,
                    owner_instance_id=self.instance_id,
                    fencing_token=lease.fencing_token,
                )
                if stored is None:
                    raise RunIdAlreadyUsedError(
                        "run id has already been used on this thread",
                        details={"run_id": run_id, "thread_id": thread_id},
                    )
                control.record_id = stored.id
                control.system_repository = system_repository
            active_key = (endpoint_id, user_id, thread_id, run_id)
            self._active_runs[active_key] = control
            return control

    async def _finish_run(
        self,
        control: ActiveRun,
        *,
        pause_key: tuple[str, str, str],
        revision: int,
        interrupt_ids: set[str],
        completed: bool,
        was_resume: bool,
    ) -> bool:
        async with self._run_locks.hold(pause_key):
            active_key = (
                control.endpoint_id,
                control.user_id,
                control.thread_id,
                control.run_id,
            )
            self._active_runs.pop(active_key, None)
            previous = self._paused_runs.get(pause_key)
            repository = control.system_repository
            if repository is not None and control.record_id is not None:
                if interrupt_ids:
                    status = "interrupted"
                elif completed:
                    status = "completed"
                elif control.cancel_requested.is_set():
                    status = "cancelled"
                else:
                    status = "failed"
                finished = await repository.finish_agent_run(
                    control.record_id,
                    status=status,
                    interrupt_ids=sorted(interrupt_ids),
                    terminal_reason=(
                        "RUN_LEASE_LOST"
                        if isinstance(control.abort_error, RunLeaseLostError)
                        else None
                    ),
                    lease=control.lease,
                    superseded_record_id=(
                        previous.record_id
                        if was_resume and (completed or interrupt_ids) and previous is not None
                        else None
                    ),
                )
                if not finished:
                    if completed:
                        raise RunLeaseLostError(
                            "the run lost its thread lease before the result could be recorded",
                            details={"run_id": control.run_id},
                        )
                    return False
            if interrupt_ids:
                if previous is None:
                    self.agent_kit.snapshots.retain(revision)
                self._paused_runs[pause_key] = PausedRun(
                    run_id=control.run_id,
                    revision=revision,
                    record_id=control.record_id,
                    origin_run_id=control.origin_run_id,
                )
            elif completed and was_resume and previous is not None:
                self._paused_runs.pop(pause_key, None)
                self.agent_kit.snapshots.release(previous.revision)
            return True

    async def _wait_for_cancellation(self, control: ActiveRun) -> None:
        next_renewal = time.monotonic() + self.lease_renew_interval_seconds
        last_successful_renewal = time.monotonic()
        while True:
            if control.cancel_requested.is_set():
                return
            repository = control.system_repository
            now = time.monotonic()
            safe_lease_age = max(
                self.lease_renew_interval_seconds,
                self.lease_ttl_seconds - self.lease_abort_margin_seconds,
            )
            if (
                repository is not None
                and control.lease is not None
                and now - last_successful_renewal >= safe_lease_age
            ):
                control.abort_error = RunLeaseLostError(
                    "the execution lease for this Agent thread was lost",
                    details={
                        "run_id": control.run_id,
                        "endpoint_id": control.endpoint_id,
                        "thread_id": control.thread_id,
                    },
                )
                control.cancel_requested.set()
                return
            if repository is not None and control.lease is not None and now >= next_renewal:
                lease_rejected = False
                try:
                    renewed = await asyncio.wait_for(
                        repository.renew_thread_lease(
                            control.lease,
                            ttl_seconds=self.lease_ttl_seconds,
                            config_generation=self.agent_kit.snapshots.current.revision,
                        ),
                        timeout=self.coordination_io_timeout_seconds,
                    )
                except Exception:
                    renewed = None
                    logger.exception("Failed to renew thread lease %s", control.lease.id)
                else:
                    lease_rejected = renewed is None
                if renewed is not None:
                    control.lease = renewed
                    last_successful_renewal = time.monotonic()
                elif lease_rejected:
                    # A completed conditional update returning no row is definitive:
                    # this owner was fenced or the lease already expired. Unlike an I/O
                    # failure, there is no safe grace period left.
                    control.abort_error = RunLeaseLostError(
                        "the execution lease for this Agent thread was lost",
                        details={
                            "run_id": control.run_id,
                            "endpoint_id": control.endpoint_id,
                            "thread_id": control.thread_id,
                        },
                    )
                    control.cancel_requested.set()
                    return
                next_renewal = time.monotonic() + self.lease_renew_interval_seconds
            if repository is not None and control.record_id is not None:
                try:
                    cancellation_requested = await asyncio.wait_for(
                        repository.is_run_cancellation_requested(control.record_id),
                        timeout=self.coordination_io_timeout_seconds,
                    )
                except Exception:
                    # Cancellation polling shares the coordination database with lease
                    # renewal. A transient outage must not be mistaken for a user cancel;
                    # the renewal deadline above is the authority for safely aborting.
                    cancellation_requested = False
                if cancellation_requested:
                    control.cancel_requested.set()
                    return
            try:
                await asyncio.wait_for(
                    control.cancel_requested.wait(),
                    timeout=min(0.25, self.lease_renew_interval_seconds),
                )
            except TimeoutError:
                continue
            return

    def prune(self) -> None:
        active = set(self.agent_kit.snapshots.active_revisions())
        for key in list(self._compiled):
            if key[0] not in active:
                self._compiled.pop(key, None)
                self._locks.pop(key, None)

    async def aprune(self) -> None:
        self.prune()
        active = set(self.agent_kit.snapshots.active_revisions())
        await self.agent_kit.mcp.prune(active)
        self.agent_kit.remote_agents.prune(active)
        self.agent_kit.tool_registry.prune(active)
        await self.agent_kit.storage.prune(active)
        await self.agent_kit.persistence.prune(active)

    @asynccontextmanager
    async def _pinned_snapshot(self, revision: int):
        try:
            with self.agent_kit.snapshots.pin(revision) as snapshot:
                yield snapshot
        finally:
            async with self.agent_kit._async_patch_lock:
                await self.aprune()
