"""Revision-aware compiled Agent cache and invocation service."""

from __future__ import annotations

import asyncio
import logging
import os
import socket
import time
import uuid
from contextlib import aclosing, asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from anyio import CancelScope

from meldfabric.agents.concurrency import KeyedAsyncLock
from meldfabric.agents.coordination import RunCoordinator
from meldfabric.agents.execution import stream_events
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
    RunLeaseLostError,
    RunNotFoundError,
    ServiceSuspendedError,
    ThreadBusyError,
    public_run_error,
)
from meldfabric.identity import UserIdentity
from meldfabric.runtime.logging import log_context, log_event, resource_name

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from meldfabric.agents.native_compiler import StrandsCompiledExecutable
    from meldfabric.app import AgentKit
    from meldfabric.config.models import WorkspaceConfig
    from meldfabric.storage import SystemRepository


class AgentRuntimeManager:
    instance_heartbeat_interval_seconds = 3

    def __init__(self, agent_kit: AgentKit, *, config_dir: Path) -> None:
        self.agent_kit = agent_kit
        self.config_dir = config_dir
        self._compiled: dict[tuple[int, str, str, int, int], StrandsCompiledExecutable] = {}
        self._locks: dict[tuple[int, str, str, int, int], asyncio.Lock] = {}
        self._paused_runs: dict[tuple[str, str, str], PausedRun] = {}
        # Runtime state is owned by a logical Agent thread.  A keyed lock keeps
        # start/resume/finish transitions atomic for that thread without serializing
        # unrelated users and conversations in this process.  Cross-process exclusion
        # remains the responsibility of the database-backed thread lease.
        self._run_locks: KeyedAsyncLock[tuple[str, str, str]] = KeyedAsyncLock()
        self.instance_id = f"inst_{uuid.uuid4().hex}"
        self.coordinator = RunCoordinator(self.instance_id)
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
        return len(self.coordinator.active)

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
            self.coordinator.start(repository)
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
        await self.coordinator.close()
        self._compiled.clear()
        self._locks.clear()
        task = self._instance_heartbeat_task
        self._instance_heartbeat_task = None
        maintenance = self._maintenance_task
        self._maintenance_task = None
        tasks = [item for item in (task, maintenance) if item is not None]
        for item in tasks:
            item.cancel()
        if tasks:
            _, pending = await asyncio.wait(tasks, timeout=5)
            if pending:
                logger.error("Worker maintenance did not stop in time")
        await self.agent_kit.model_adapters.prune_clients(set())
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
        while self._lifecycle_references:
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

        while self._lifecycle_references:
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
            control = await self._register_run(
                pause_key=pause_key,
                run_id=run_id,
                resume=resume_entries is not None,
                revision=selected_revision,
                workspace_id=snapshot.config.workspace.id,
                repository=self.agent_kit.storage.for_revision(snapshot.revision).system,
                session_database_ref=session_database_ref,
                memory_database_ref=agent.memory_manager.database_ref
                if agent.memory_manager
                else None,
            )
            internal_thread_id = control.internal_thread_id
            try:
                effective_input = runtime_input
                if resume_entries is not None:
                    effective_input = await compiled.resume_input(
                        resume_entries, user_id=user_id, thread_id=internal_thread_id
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
                    control=control,
                ).__aiter__()
                async with aclosing(stream_events(iterator, control, activity)) as events:
                    async for item in events:
                        if isinstance(item, NativeExecutionResult):
                            terminal = item
                        else:
                            yield item
                if terminal is not None:
                    interrupt_ids = {
                        str(key)
                        for interrupt in terminal.interrupts
                        if (key := interrupt.get("id") or interrupt.get("interruptId"))
                    }
                completed = True
            finally:
                with CancelScope(shield=True):
                    await self._finalize_run(
                        control,
                        snapshot.config,
                        interrupt_ids=interrupt_ids,
                        completed=completed,
                        was_resume=resume_entries is not None,
                    )
            if terminal is not None:
                yield terminal

    async def _finalize_run(
        self,
        control: ActiveRun,
        config: WorkspaceConfig,
        *,
        interrupt_ids: set[str],
        completed: bool,
        was_resume: bool,
    ) -> None:
        if control.abandoned:
            self.coordinator.remove(control)
            return

        try:
            if (
                config.resources.remote_agents
                and not interrupt_ids
                and (completed or not was_resume)
                and control.abort_error is None
            ):
                async with asyncio.timeout(5):
                    await self.agent_kit.remote_agents.close_interactions(
                        config, control.internal_thread_id
                    )
        except Exception:
            logger.exception("Failed to close remote interactions for %s", control.run_id)
        finally:
            self.coordinator.remove(control)
            try:
                await self._finish_run(
                    control,
                    interrupt_ids=interrupt_ids if control.abort_error is None else set(),
                    completed=completed and control.abort_error is None,
                    was_resume=was_resume,
                )
            except Exception:
                if completed:
                    raise
                logger.exception("Failed to persist the outcome of run %s", control.run_id)
        if completed and control.abort_error is not None:
            raise control.abort_error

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
        lease = await repository.acquire_thread_lease(
            workspace_id=workspace_id,
            agent_id=endpoint_id,
            user_id=user_id,
            external_thread_id=thread_id,
            owner_instance_id=self.instance_id,
            run_id=run_id or f"lease_{uuid.uuid4().hex}",
            ttl_seconds=ttl_seconds or self.coordinator.ttl_seconds,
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
        # Only a fully scoped identity is unique across workers. For partial
        # identities the database must check ambiguity even when a local run fits.
        if user_id is not None and thread_id is not None:
            key = endpoint_id, user_id, thread_id
            async with self._run_locks.hold(key):
                control = self.coordinator.active.get(key)
                if control is not None and control.run_id == run_id:
                    control.request_cancel()
                    log_event(
                        "Endpoint",
                        "Run cancellation requested",
                        run_id=run_id,
                        endpoint_id=endpoint_id,
                    )
                    return

        repository = await self.agent_kit.storage.control_repository(self.agent_kit.runtime_config)
        requested = await repository.request_run_cancellation(
            workspace_id=self.agent_kit.runtime_config.workspace.id,
            agent_id=endpoint_id,
            user_id=user_id,
            run_id=run_id,
            external_thread_id=thread_id,
        )
        if not requested:
            raise RunNotFoundError(
                f"active run {run_id!r} was not found",
                details={"run_id": run_id, "endpoint_id": endpoint_id},
            )
        log_event("Endpoint", "Run cancellation requested", run_id=run_id, endpoint_id=endpoint_id)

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
            if (
                repository is not None
                and paused.record_id is not None
                and not await repository.finish_agent_run(paused.record_id, status="cancelled")
            ):
                raise RunConflictError("the interrupted run is no longer available")
            self._paused_runs.pop(pause_key)
            self.agent_kit.snapshots.release(paused.revision)
        log_event("Interaction", "Interrupt abandoned", run_id=run_id, endpoint_id=endpoint_id)
        await self.aprune()

    async def _register_run(
        self,
        *,
        pause_key: tuple[str, str, str],
        run_id: str,
        resume: bool,
        revision: int,
        workspace_id: str,
        repository: SystemRepository,
        session_database_ref: str | None,
        memory_database_ref: str | None,
    ) -> ActiveRun:
        endpoint_id, user_id, thread_id = pause_key
        async with self._run_locks.hold(pause_key):
            current = self.coordinator.active.get(pause_key)
            if current is not None:
                if current.run_id == run_id:
                    raise RunAlreadyActiveError(
                        f"run id {run_id!r} is already active", details={"run_id": run_id}
                    )
                raise ThreadBusyError(
                    "another run is already active for this Agent thread",
                    details={
                        "endpoint_id": endpoint_id,
                        "thread_id": thread_id,
                        "active_run_id": current.run_id,
                    },
                )
            paused = None
            if resume:
                paused, _ = await self._paused_run_locked(pause_key)
                if paused is None or paused.revision != revision or paused.record_id is None:
                    raise RunConflictError("the interrupted run revision is no longer available")
            started = time.monotonic()
            lease, record = await repository.admit_run(
                workspace_id=workspace_id,
                agent_id=endpoint_id,
                user_id=user_id,
                external_thread_id=thread_id,
                owner_instance_id=self.instance_id,
                run_id=run_id,
                config_generation=revision,
                ttl_seconds=self.coordinator.ttl_seconds,
                session_database_ref=session_database_ref,
                memory_database_ref=memory_database_ref,
                resume_record_id=paused.record_id if paused else None,
            )
            if not resume and (stale := self._paused_runs.pop(pause_key, None)):
                self.agent_kit.snapshots.release(stale.revision)
            control = ActiveRun(
                run_id=run_id,
                endpoint_id=endpoint_id,
                user_id=user_id,
                record_id=record.id,
                system_repository=repository,
                lease=lease,
                revision=revision,
                thread_id=thread_id,
                internal_thread_id=record.internal_thread_id,
                origin_run_id=record.parent_run_id,
            )
            self.coordinator.add(control, started)
            return control

    async def _finish_run(
        self,
        control: ActiveRun,
        *,
        interrupt_ids: set[str],
        completed: bool,
        was_resume: bool,
    ) -> None:
        pause_key = control.key
        revision = control.revision
        async with self._run_locks.hold(pause_key):
            previous = self._paused_runs.get(pause_key)
            repository = control.system_repository
            if interrupt_ids:
                status = "interrupted"
            elif completed:
                status = "completed"
            elif control.cancel_requested:
                status = "cancelled"
            else:
                status = "failed"
            finished = await repository.finish_agent_run(
                control.record_id,
                status=status,
                interrupt_ids=sorted(interrupt_ids),
                terminal_reason=(
                    "RUN_LEASE_LOST" if isinstance(control.abort_error, RunLeaseLostError) else None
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
                return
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

    def prune(self) -> None:
        active = set(self.agent_kit.snapshots.active_revisions())
        for key in list(self._compiled):
            if key[0] not in active:
                self._compiled.pop(key, None)
                self._locks.pop(key, None)

    async def aprune(self) -> None:
        self.prune()
        active = set(self.agent_kit.snapshots.active_revisions())
        await self.agent_kit.model_adapters.prune_clients(active)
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
            if revision not in self.agent_kit.snapshots.active_revisions():
                async with self.agent_kit._async_patch_lock:
                    await self.aprune()
