"""High-level AgentKit application entry point."""

from __future__ import annotations

import asyncio
import logging
import threading
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from typing import Any

from meldfabric.agents.runtime import AgentRuntimeManager
from meldfabric.config import (
    ConfigRepository,
    ConfigStore,
    GenerationState,
    LoadedWorkspace,
    ReconciliationReport,
    WorkspaceConfig,
    reconcile_workspace,
)
from meldfabric.config.change_logging import log_config_changes
from meldfabric.config.database import resolve_database_service
from meldfabric.config.documents import DEFAULT_ENCRYPTION_KEY_ENV, EncryptionSettings
from meldfabric.config.models import ModelCategory
from meldfabric.config.repository import DEFAULT_ADMIN_KEY_ENV
from meldfabric.config.structured import validate_workspace_structured_data
from meldfabric.config.transfer import ImportedConfig
from meldfabric.config.types import EncryptedSecretWrite
from meldfabric.config.workspace_snapshots import RestoreOptions
from meldfabric.domain.loading import load_instance
from meldfabric.errors import (
    AgentKitError,
    CodeCatalogConflictError,
    ConfigurationConflictError,
    ModelInputUnsupportedError,
    ModelNotConfiguredError,
)
from meldfabric.identity import (
    ClaimedIdentityResolver,
    IdentityResolver,
    load_identity_resolver,
)
from meldfabric.mcp import MCPManager
from meldfabric.models import ModelAdapterRegistry
from meldfabric.registrations.runtime import RegistrationRuntime
from meldfabric.remote import RemoteAgentManager
from meldfabric.resources import CapabilityRegistry
from meldfabric.resources.features import FeatureRegistry
from meldfabric.runtime import RuntimeDriver, RuntimeSnapshot, SnapshotRegistry, driver_for
from meldfabric.runtime.logging import log_event, resource_name, workspace_logs
from meldfabric.skills import SkillManager
from meldfabric.storage import PersistenceManager, StorageManager
from meldfabric.tools import WorkspaceToolRegistry

logger = logging.getLogger(__name__)


class AgentKit:
    """Configuration-driven MeldFabric workspace.

    Instantiation resolves the workspace location. The HTTP entry point owns startup.
    For stored credentials, encryption_key takes precedence over encryption_key_env
    (default MELDFABRIC_MASTER_KEY), then the workspace key file. Keep the same key
    across deployments and restores. The HTTP administrator key is independent.
    """

    def __init__(
        self,
        system_db: str | None = None,
        *,
        agent_db: str | None = None,
        state_dir: str | Path = ".meldfabric",
        encryption_key: str | None = None,
        encryption_key_env: str = DEFAULT_ENCRYPTION_KEY_ENV,
        debug: bool = True,
        database_options: dict[str, Any] | None = None,
        capability_registry: CapabilityRegistry | None = None,
        capability_registry_path: str | None = None,
        identity_resolver: IdentityResolver | None = None,
        identity_resolver_path: str | None = None,
    ) -> None:
        if not isinstance(debug, bool):
            raise TypeError("debug must be a bool")
        encryption = EncryptionSettings(encryption_key, encryption_key_env)
        self.debug = debug
        if identity_resolver is not None and identity_resolver_path is not None:
            raise ValueError("provide identity_resolver or identity_resolver_path, not both")
        if capability_registry is not None and capability_registry_path is not None:
            raise ValueError("provide capability_registry or capability_registry_path, not both")
        self.capability_registry_path = capability_registry_path
        self._capability_registry_explicit = capability_registry is not None
        if capability_registry_path is not None:
            capability_registry = load_instance(
                capability_registry_path, CapabilityRegistry, parameter="capability_registry_path"
            )
        self.capabilities = capability_registry or CapabilityRegistry()
        self.identity_resolver_path = identity_resolver_path
        self.identity_resolver = (
            identity_resolver
            or (load_identity_resolver(identity_resolver_path) if identity_resolver_path else None)
            or ClaimedIdentityResolver()
        )
        self.model_adapters = ModelAdapterRegistry()
        self.registrations = RegistrationRuntime()
        system_database, agent_database = resolve_database_service(
            system_db,
            agent_url=agent_db,
            state_dir=state_dir,
            options=database_options,
        )
        self.repository = ConfigRepository(system_database, encryption=encryption)
        self.agent_database = agent_database
        self._agent_db_explicit = agent_db is not None
        path = system_database.sqlite_path
        if path is not None and not path.is_file():
            try:
                path.touch(exist_ok=False)
            except FileExistsError:
                if not path.is_file():
                    raise
        self.tool_registry = WorkspaceToolRegistry()
        self.config_store = ConfigStore(self.repository, capabilities=self.capabilities)
        self.snapshots = SnapshotRegistry()
        self.storage = StorageManager(self.repository)
        self.skills = SkillManager(
            config_dir=self.repository.state_dir, read_package=self.repository.read_skill_package
        )
        self.features = FeatureRegistry(
            self.capabilities,
            registrations=self.registrations.names,
        )
        self.config_store.feature_validator = self.features.validate_transition
        self.config_store.candidate_processor = self._reconcile_candidate
        self.mcp = MCPManager(secrets_getter=self.storage.secrets_for)
        self.agent_runtime = AgentRuntimeManager(self, config_dir=self.repository.state_dir)
        self.remote_agents = RemoteAgentManager(
            secrets_getter=self.storage.secrets_for,
            mapping_repository_getter=self.storage.control_repository,
            coordination_lease=self.agent_runtime.coordination_lease,
        )
        self.persistence = PersistenceManager(
            config_dir=self.repository.state_dir,
            agent_database=agent_database,
            secrets_getter=self.storage.secrets_for,
        )
        self._async_patch_lock = asyncio.Lock()
        self._last_reload_error: Exception | None = None
        self._runtime_suspended = False
        self.config_store.structured_validator = self._validate_structured_config
        self._workspace_lock = threading.Lock()
        self._workspace_ready = False
        self._draft_error: AgentKitError | None = None
        self._revealed_admin_key: str | None = None

    def _prepare_workspace(self) -> None:
        with self._workspace_lock:
            if self._workspace_ready:
                return
            logger.info(
                "Preparing workspace system_db=%s agent_db=%s",
                self.repository.database.engine,
                self.agent_database.engine,
            )
            raw = self.config_store.initialize()
            active, self._active_reconciliation = self._reconcile_loaded(raw)
            self._loaded_raw = raw
            self._loaded = active
            self._latest_reconciliation = self._active_reconciliation
            self.tool_registry.capture(active.config.config_generation)
            self.snapshots.publish(RuntimeSnapshot.compile(active.config))
            self._workspace_ready = True
            self._log_reconciliation("active", self._active_reconciliation)
            config = active.config
            log_event(
                "Workspace",
                f'Loaded "{config.workspace.name}"',
                active=config.config_generation,
                agents=len(config.agents),
                orchestrations=len(config.orchestrations),
                endpoints=len(config.endpoints),
                models=len(config.resources.models),
            )
            capabilities = {
                "tool": [tool.name for tool in config.resources.tools],
                **self.registrations.names(),
            }
            summary = ", ".join(f"{kind}={len(items)}" for kind, items in capabilities.items())
            log_event("Workspace", f"Registered capabilities · {summary}")
            if self.debug:
                for kind, ids in capabilities.items():
                    if not ids:
                        continue
                    labels = ids
                    if kind != "tool":
                        labels = [
                            entry.name if (entry := self.registrations.get(kind, key)) else key
                            for key in ids
                        ]
                    log_event(
                        "Workspace", f"Registered {kind} · {', '.join(labels)}", level=logging.DEBUG
                    )

    def _prepare_management(
        self, admin_key: str | None, admin_key_env: str = DEFAULT_ADMIN_KEY_ENV
    ) -> None:
        revealed = self.repository.initialize_admin_key(
            self.runtime_config.workspace.id,
            admin_key=admin_key,
            admin_key_env=admin_key_env,
        )
        if revealed is not None:
            self._revealed_admin_key = revealed

    @asynccontextmanager
    async def _runtime_lifespan(self):
        """Own resource initialization and cleanup for a single HTTP Worker."""
        async with AsyncExitStack() as cleanup:
            cleanup.callback(self.repository.dispose)
            cleanup.push_async_callback(self.storage.close)
            cleanup.push_async_callback(self.persistence.close)
            cleanup.push_async_callback(self.mcp.aclose)
            cleanup.push_async_callback(self.agent_runtime.close)
            self.tool_registry.capture(self.runtime_config.config_generation)
            await self.storage.initialize(self.runtime_config)
            await self.persistence.initialize(self.runtime_config)
            await self.agent_runtime.start()
            log_event("Runtime", "Worker ready", active=self.runtime_config.config_generation)
            try:
                yield
            finally:
                logger.info("Worker stopping")
        logger.info("Worker stopped")

    def _validate_structured_config(self, config: WorkspaceConfig) -> None:
        validate_workspace_structured_data(
            config,
            registration_get=self.registrations.get,
            model_parameter_schemas=self.model_adapters.parameter_schemas(),
        )

    def _reconcile_candidate(self, config: WorkspaceConfig) -> WorkspaceConfig:
        return reconcile_workspace(config, self.registrations.definitions()).config

    @property
    def config(self) -> WorkspaceConfig:
        """Return the latest saved configuration used by the management plane."""

        if not self._workspace_ready:
            raise RuntimeError("the MeldFabric workspace has not been initialized")
        if self._draft_error is not None:
            raise self._draft_error
        return self._loaded.config

    @property
    def raw_config(self) -> WorkspaceConfig:
        """Return the unmodified latest generation as stored in the control database."""

        return self._loaded_raw.config

    @property
    def catalog_digest(self) -> str:
        return self.registrations.digest()

    @property
    def reconciliation_reports(self) -> dict[str, ReconciliationReport]:
        return {
            "active": self._active_reconciliation,
            "latest": self._latest_reconciliation,
        }

    @property
    def runtime_config(self) -> WorkspaceConfig:
        """Return the explicitly applied configuration used by new Agent runs."""

        return self.snapshots.current.config

    async def aembed(self, model_ref: str, texts: str | list[str]) -> list[list[float]]:
        """Generate one embedding per text using an applied model, in input order."""
        inputs = [texts] if isinstance(texts, str) else texts
        if not inputs or any(not text.strip() for text in inputs):
            raise ModelInputUnsupportedError("Embedding requires non-empty text")
        response = await self._invoke_model(model_ref, "embedding", {"input": inputs})
        rows = sorted(response["data"], key=lambda item: item["index"])
        return [row["embedding"] for row in rows]

    async def arerank(
        self,
        model_ref: str,
        query: str,
        documents: list[str],
        *,
        top_n: int | None = None,
    ) -> list[dict[str, Any]]:
        """Return ranked results with each document's original index and relevance score."""
        if not query.strip() or not documents or any(not text.strip() for text in documents):
            raise ModelInputUnsupportedError("Rerank requires a query and non-empty documents")
        arguments: dict[str, Any] = {"query": query, "documents": documents}
        if top_n is not None:
            if type(top_n) is not int or top_n < 1:
                raise ModelInputUnsupportedError("top_n must be a positive integer")
            arguments["top_n"] = top_n
        response = await self._invoke_model(model_ref, "rerank", arguments)
        results: list[dict[str, Any]] = response["results"]
        return results

    async def _invoke_model(
        self, model_ref: str, category: ModelCategory, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        with workspace_logs(self):
            await asyncio.to_thread(self._prepare_workspace)
            config = self.runtime_config
            model = next((item for item in config.resources.models if item.id == model_ref), None)
            if model is None or not model.enabled:
                raise ModelNotConfiguredError(f"model resource {model_ref!r} is unavailable")
            if model.category != category:
                raise ModelInputUnsupportedError(f"model resource {model_ref!r} must be {category}")
            provider = next(
                (
                    item
                    for item in config.resources.model_providers
                    if item.id == model.provider_ref
                ),
                None,
            )
            if provider is None or not provider.enabled:
                raise ModelNotConfiguredError(
                    f"model provider {model.provider_ref!r} is unavailable"
                )
            secrets = self.storage.secrets_for(config.config_generation)
            if secrets is None and provider.api_key_secret_ref:
                await self.storage.require_secrets(config)
                secrets = self.storage.secrets_for(config.config_generation)
            api_key = await self.model_adapters.resolve_api_key(provider, secrets=secrets)
            name = resource_name(model)
            log_event("Model", f'Request started for "{name}"', id=model_ref, category=category)
            try:
                result = await self.model_adapters.invoke(
                    provider, model, arguments, api_key=api_key
                )
            except Exception:
                log_event(
                    "Model",
                    f'Request failed for "{name}"',
                    id=model_ref,
                    category=category,
                    level=logging.ERROR,
                    exc_info=True,
                )
                raise
            log_event("Model", f'Request completed for "{name}"', id=model_ref, category=category)
            return result

    @property
    def admin_key(self) -> str | None:
        """Return a newly generated/initialized key only during its one-time reveal."""

        return self._revealed_admin_key

    async def verify_admin_key(self, value: str) -> bool:
        """Verify the administrator credential without blocking the event loop."""

        return await asyncio.to_thread(self.repository.verify_admin_key, value)

    @property
    def last_reload_error(self) -> Exception | None:
        return self._last_reload_error

    @property
    def runtime_suspended(self) -> bool:
        """Whether this concrete runtime instance rejects all non-health traffic."""

        return self._runtime_suspended

    @property
    def accepts_new_runs(self) -> bool:
        return self._last_reload_error is None

    async def asuspend_runtime(self) -> None:
        """Suspend every currently registered instance until each process restarts."""

        repository = self.storage.system
        if repository is None:
            repository = await self.storage.control_repository(self.runtime_config)
        await repository.suspend_runtime_instances(self.runtime_config.workspace.id)
        self._runtime_suspended = True
        log_event("Runtime", "Suspension requested")

    async def asynchronize_management_configuration(self) -> GenerationState:
        """Refresh the saved draft without modifying the runtime snapshot."""
        async with self._async_patch_lock:
            state = await asyncio.to_thread(self.repository.generation_state)
            if self._draft_error is not None or (
                state.latest_generation != self._loaded.config.config_generation
            ):
                try:
                    loaded = await asyncio.to_thread(self.config_store.load)
                    self._publish_latest(loaded)
                except AgentKitError as exc:
                    self._draft_error = exc
                    raise
            return state

    @property
    def draft_error(self) -> AgentKitError | None:
        return self._draft_error

    async def asynchronize_configuration(self) -> GenerationState:
        """Reconcile one process with the lightweight database generation pointers."""

        async with self._async_patch_lock:
            for _attempt in range(5):
                state = await asyncio.to_thread(self.repository.generation_state)
                if state.active_generation == self.snapshots.current.revision:
                    self._last_reload_error = None
                    return state
                try:
                    active_config = await asyncio.to_thread(
                        self.repository.load_generation,
                        state.workspace_id,
                        state.active_generation,
                    )
                    active_raw = LoadedWorkspace(
                        config=active_config,
                        state_dir=self.repository.state_dir,
                        database=self.repository.database,
                    )
                    active, active_report = self._reconcile_loaded(active_raw)
                    async with self._runtime_transition():
                        await self._prepare_runtime(active.config)
                        confirmed = await asyncio.to_thread(self.repository.generation_state)
                        if confirmed.active_generation != state.active_generation:
                            continue
                        await self._activate_runtime(active)
                except Exception as exc:
                    self._last_reload_error = exc
                    raise
                log_event("Config", "Synchronized configuration", active=state.active_generation)
                self._active_reconciliation = active_report
                return confirmed
            raise ConfigurationConflictError(
                "active configuration kept changing while this instance prepared it",
                details={"local_generation": self.snapshots.current.revision},
            )

    async def restore_runtime_snapshot(
        self,
        revision: int,
    ) -> RuntimeSnapshot:
        """Restore a protected historical revision for a resumable interrupted run."""

        try:
            existing = self.snapshots.snapshot(revision)
        except KeyError:
            raw_config = await asyncio.to_thread(
                self.repository.load_generation,
                self.runtime_config.workspace.id,
                revision,
            )
            loaded, report = self._reconcile_loaded(
                LoadedWorkspace(
                    config=raw_config,
                    state_dir=self.repository.state_dir,
                    database=self.repository.database,
                )
            )
            self._log_reconciliation(f"historical:{revision}", report)
            config = loaded.config
            self.tool_registry.capture(revision)
            existing = RuntimeSnapshot.compile(config)
            self.snapshots.restore(existing)
        return existing

    async def apatch_config(
        self,
        patch: dict[str, Any],
        *,
        expected_generation: int | None = None,
        expected_catalog_digest: str | None = None,
        secret_writes: tuple[EncryptedSecretWrite, ...] = (),
        skill_packages: tuple[bytes, ...] = (),
    ) -> LoadedWorkspace:
        """Persist a new management generation without changing the runtime."""

        async with self._async_patch_lock:
            self._assert_catalog_digest(expected_catalog_digest)
            await self._assert_cluster_catalog_consistency()
            previous = self.config
            loaded = await asyncio.to_thread(
                self.config_store.patch,
                patch,
                expected_generation=expected_generation,
                base_config=previous,
                secret_writes=secret_writes,
                skill_packages=skill_packages,
            )
            self._publish_latest(loaded)
            log_config_changes(
                previous,
                self.config,
                active=self.runtime_config.config_generation,
                secret_ids={write.secret_id for write in secret_writes},
            )
            return self._loaded

    async def aimport_config(
        self,
        package: ImportedConfig,
        *,
        expected_generation: int,
        expected_catalog_digest: str,
        snapshot_before: bool,
    ) -> LoadedWorkspace:
        """Commit the original document, including currently unavailable registrations."""
        async with self._async_patch_lock:
            self._assert_catalog_digest(expected_catalog_digest)
            await self._assert_cluster_catalog_consistency()
            candidate = package.config.model_copy(
                update={"config_generation": expected_generation + 1}
            )
            effective = self._reconcile_candidate(candidate)
            self.capabilities.validate_workspace(effective, allow_unavailable=True)
            self._validate_structured_config(effective)
            loaded = await asyncio.to_thread(
                self.repository.save,
                candidate,
                expected_generation=expected_generation,
                reason=f"import:{package.config.config_generation}",
                snapshot_before=snapshot_before,
                secret_source_generation=package.base_generation,
                secret_writes=package.writes,
                skill_packages=package.packages,
            )
            self._publish_latest(loaded)
            log_event("Config", "Imported configuration", saved=loaded.config.config_generation)
            return self._loaded

    async def aapply_latest_config(
        self,
        *,
        expected_generation: int,
        expected_catalog_digest: str | None = None,
        confirmation: str | None = None,
    ) -> LoadedWorkspace:
        """Explicitly publish and atomically activate the latest saved generation."""

        async with self._async_patch_lock, self._runtime_transition():
            self._assert_catalog_digest(expected_catalog_digest)
            await self._assert_cluster_catalog_consistency()
            state = await asyncio.to_thread(self.repository.generation_state)
            already_applied = state.active_generation == expected_generation
            if already_applied:
                raw = await asyncio.to_thread(
                    self.repository.load_generation, state.workspace_id, expected_generation
                )
                candidate = LoadedWorkspace(
                    raw, self.repository.state_dir, self.repository.database
                )
            else:
                candidate = await asyncio.to_thread(self.config_store.load)
                if candidate.config.config_generation != expected_generation:
                    raise ConfigurationConflictError(
                        "configuration changed before it was applied",
                        details={
                            "expected_generation": expected_generation,
                            "current_generation": candidate.config.config_generation,
                        },
                    )
            prepared, report = self._reconcile_loaded(candidate)
            if not already_applied:
                previous = self.runtime_config
                if previous.config_generation != state.active_generation:
                    previous = await asyncio.to_thread(
                        self.repository.load_generation, state.workspace_id, state.active_generation
                    )
                required = self.persistence.changed_references(previous, prepared.config)
                await self._prepare_runtime(prepared.config, required_storage=required)
            await asyncio.to_thread(
                self.repository.activate_latest,
                expected_generation=expected_generation,
                confirmation=confirmation,
            )
            if not already_applied:
                log_event(
                    "Config",
                    f"Configuration published v{state.active_generation} → v{expected_generation}",
                )
            try:
                if prepared.config.config_generation > self.snapshots.current.revision:
                    if already_applied:
                        await self._prepare_runtime(prepared.config)
                    await self._activate_runtime(prepared)
                self._active_reconciliation = report
            except Exception as exc:
                self._last_reload_error = exc
                logger.exception(
                    "Configuration activation failed target=%d local=%d",
                    expected_generation,
                    self.snapshots.current.revision,
                )
            return prepared

    async def arebuild_draft(
        self, *, expected_generation: int, expected_catalog_digest: str
    ) -> LoadedWorkspace:
        """Replace an unreadable draft with a new copy of the published configuration."""
        async with self._async_patch_lock:
            self._assert_catalog_digest(expected_catalog_digest)
            await self._assert_cluster_catalog_consistency()
            state = await asyncio.to_thread(self.repository.generation_state)
            active = await asyncio.to_thread(
                self.repository.load_generation, state.workspace_id, state.active_generation
            )
            candidate = self._reconcile_candidate(active)
            self._validate_structured_config(candidate)
            loaded = await asyncio.to_thread(
                self.repository.save,
                candidate,
                expected_generation=expected_generation,
                expected_active_generation=state.active_generation,
                secret_source_generation=state.active_generation,
                restore_credentials=True,
                reason="rebuild-draft",
            )
            self._publish_latest(loaded)
            logger.info("Draft rebuilt generation=%d", loaded.config.config_generation)
            return self._loaded

    async def acreate_config_snapshot(
        self,
        *,
        label: str | None = None,
        note: str | None = None,
        expected_generation: int | None = None,
        confirmation: str | None = None,
    ):
        snapshot = await asyncio.to_thread(
            self.repository.create_snapshot,
            label=label,
            note=note,
            confirmation=confirmation,
            expected_generation=expected_generation,
        )

        log_event(
            "Snapshot", f"Created snapshot v{snapshot.version}", config=snapshot.source_generation
        )
        return snapshot

    async def arestore_config_snapshot(
        self,
        version: int,
        *,
        expected_generation: int,
        expected_catalog_digest: str,
        confirmation: str,
        options: RestoreOptions,
    ) -> LoadedWorkspace:
        async with self._async_patch_lock, self._runtime_transition():
            self._assert_catalog_digest(expected_catalog_digest)
            await self._assert_cluster_catalog_consistency()
            source = await asyncio.to_thread(self.repository.snapshot_source, version)
            effective = self._reconcile_candidate(source)
            self.capabilities.validate_workspace(effective, allow_unavailable=True)
            self._validate_structured_config(effective)
            # A revision number is only allocated at commit. Never put an uncommitted
            # bundle in the revision cache: another worker could win the same number.
            await self.storage.require_secrets(self.runtime_config)
            bundle = await self.persistence.prepare_revision(
                effective,
                expected_generation + 1,
                required=self.persistence.changed_references(self.runtime_config, effective),
            )
            try:
                loaded = await asyncio.to_thread(
                    self.repository.restore_snapshot,
                    version,
                    expected_generation=expected_generation,
                    confirmation=confirmation,
                    options=options,
                )
            except BaseException:
                await bundle.stack.aclose()
                raise
            self.persistence.install_prepared(bundle)
            self._publish_latest(loaded)
            await self.storage.initialize_revision(self.config, make_current=False)
            await self._activate_runtime(self._loaded)
            self._active_reconciliation = self._latest_reconciliation
            log_event(
                "Snapshot",
                f"Restored and published snapshot v{version}",
                source=source.config_generation,
                active=self.runtime_config.config_generation,
            )
            return self._loaded

    async def atouch_config(self, *, reason: str) -> LoadedWorkspace:
        """Create a generation after a configuration-bound secret-only change."""

        async with self._async_patch_lock:
            await self._assert_cluster_catalog_consistency()
            current = self.config
            candidate = current.model_copy(
                update={"config_generation": current.config_generation + 1}
            )
            loaded = await asyncio.to_thread(
                self.repository.save,
                candidate,
                expected_generation=current.config_generation,
                reason=reason,
                refresh_credentials=True,
            )
            self._publish_latest(loaded)
            logger.info(
                "Configuration credentials updated generation=%d", loaded.config.config_generation
            )
            return self._loaded

    def _publish_latest(self, loaded: LoadedWorkspace) -> None:
        if (
            hasattr(self, "_loaded_raw")
            and loaded.config.config_generation < self._loaded_raw.config.config_generation
        ):
            return
        effective, report = self._reconcile_loaded(loaded)
        self.tool_registry.capture(effective.config.config_generation)
        self._loaded_raw = loaded
        self._loaded = effective
        self._draft_error = None
        self._latest_reconciliation = report

    def _reconcile_loaded(
        self, loaded: LoadedWorkspace
    ) -> tuple[LoadedWorkspace, ReconciliationReport]:
        result = reconcile_workspace(
            loaded.config,
            self.registrations.definitions(),
        )
        self._validate_structured_config(result.config)
        return (
            LoadedWorkspace(
                config=result.config,
                state_dir=loaded.state_dir,
                database=loaded.database,
            ),
            result.report,
        )

    def _assert_catalog_digest(self, expected: str | None) -> None:
        if expected is None:
            return
        current = self.catalog_digest
        if expected != current:
            raise CodeCatalogConflictError(
                "Tool or extension definitions differ from those loaded on this page. "
                "Refresh the page and try again.",
                details={
                    "expected_catalog_digest": expected,
                    "current_catalog_digest": current,
                },
            )

    @staticmethod
    def _log_reconciliation(label: str, report: ReconciliationReport) -> None:
        if not report.issues:
            return
        for issue in report.issues:
            log_event(
                "Config",
                f'{issue.registration_kind} "{issue.subject_name}" · {issue.code}',
                level=logging.WARNING,
                view=label,
                config=report.config_generation,
                id=issue.resource_id,
                registration_id=issue.registration_id,
                affected=", ".join(effect.entity_name for effect in issue.effects) or None,
            )

    async def _assert_cluster_catalog_consistency(self) -> None:
        """Block shared configuration changes when ready instances disagree on registrations."""

        repository = self.storage.system
        if repository is None:
            return
        status = await repository.runtime_coordination_status()
        ready = [item for item in status["instances"] if item["status"] == "ready"]
        current = self.catalog_digest
        inconsistent = [item for item in ready if item.get("catalog_digest") != current]
        if inconsistent:
            first = inconsistent[0]
            peer = f"{first['hostname']} (PID {first['process_id']})"
            if len(inconsistent) > 1:
                peer += f" (+{len(inconsistent) - 1} more)"
            raise CodeCatalogConflictError(
                f"Configuration changes blocked. This service and {peer} share a system "
                "database but have different tool or extension definitions.\n"
                "Load matching definitions or use separate system databases.",
                details={
                    "current_catalog_digest": current,
                    "instances": [
                        {
                            "id": item["id"],
                            "hostname": item["hostname"],
                            "process_id": item["process_id"],
                            "catalog_digest": item.get("catalog_digest"),
                        }
                        for item in inconsistent
                    ],
                },
            )

    @asynccontextmanager
    async def _runtime_transition(self):
        """Keep only published or pinned resources, including on a failed or superseded apply."""
        try:
            yield
        finally:
            try:
                await self.agent_runtime.aprune()
            except Exception:
                logger.exception("Could not release resources from retired configurations")

    async def _prepare_runtime(
        self, config: WorkspaceConfig, *, required_storage: set[str] | None = None
    ) -> None:
        await self.storage.initialize_revision(config, make_current=False)
        await self.persistence.initialize_revision(
            config, make_current=False, required=required_storage
        )

    async def _activate_runtime(self, loaded: LoadedWorkspace) -> None:
        revision = loaded.config.config_generation
        if revision != self.snapshots.current.revision:
            if revision < self.snapshots.current.revision:
                raise RuntimeError("runtime generation cannot move backwards")
            previous = self.snapshots.current.revision
            next_snapshot = RuntimeSnapshot.compile(loaded.config)
            self.tool_registry.capture(revision)
            if self.storage.secrets is not None:
                await self.storage.secrets.clear_verification_cache()
            self.storage.activate(revision)
            self.persistence.activate(revision)
            self.snapshots.publish(next_snapshot)
            log_event("Config", f"Runtime configuration activated v{previous} → v{revision}")
        self._last_reload_error = None

    def create_app(
        self,
        *,
        admin_key: str | None = None,
        admin_key_env: str = DEFAULT_ADMIN_KEY_ENV,
        management_enabled: bool = True,
    ):
        """Create an ASGI application for a separately managed HTTP server."""
        from meldfabric.management import create_management_app
        from meldfabric.runtime.management_access import ManagementAccess

        return create_management_app(
            self,
            admin_key=admin_key,
            admin_key_env=admin_key_env,
            management_access=ManagementAccess(management_enabled),
        )

    def runtime_driver(self, name: str | None = None) -> RuntimeDriver:
        return driver_for(self, name)

    def tool_catalog(self) -> list[dict[str, Any]]:
        """Merge imported code definitions with persisted administrative overrides."""

        _, definitions = self.tool_registry.snapshot(self.config.config_generation, refresh=True)
        overrides = {item.id: item for item in self.config.resources.tools}
        result: list[dict[str, Any]] = []
        for tool_id in sorted(definitions.keys() | overrides.keys()):
            definition = definitions.get(tool_id)
            override = overrides.get(tool_id)
            if definition is None and override is None:
                continue
            code_description = definition.description if definition else ""
            description_override = (
                override.description if override and override.description else None
            )
            parameter_overrides = dict(override.parameter_descriptions) if override else {}
            input_schema = definition.input_schema if definition else None
            properties = input_schema.get("properties", {}) if input_schema else {}
            required = set(input_schema.get("required", ())) if input_schema else set()
            parameters = []
            for parameter_name, parameter_schema in properties.items():
                code_parameter_description = (
                    parameter_schema.get("description", "")
                    if isinstance(parameter_schema, dict)
                    else ""
                )
                parameters.append(
                    {
                        "name": parameter_name,
                        "schema": parameter_schema,
                        "required": parameter_name in required,
                        "description": parameter_overrides.get(
                            parameter_name, code_parameter_description
                        ),
                        "description_default": code_parameter_description,
                        "description_overridden": parameter_name in parameter_overrides,
                    }
                )
            if override is not None:
                tool_name = override.name
                display_name = override.display_name
                python_path = override.python_path
            else:
                if definition is None:  # Guarded above; keeps the data boundary explicit.
                    continue
                tool_name = definition.name
                display_name = definition.display_name
                python_path = definition.python_path
            result.append(
                {
                    "id": tool_id,
                    "registration_id": tool_id,
                    "registration_digest": (override.registration_digest if override else None),
                    "name": tool_name,
                    "display_name": display_name,
                    "description": (
                        description_override
                        if description_override is not None
                        else code_description
                    ),
                    "description_default": code_description,
                    "description_overridden": description_override is not None,
                    "python_path": definition.python_path if definition else python_path,
                    "enabled": override.enabled if override else True,
                    "available": definition is not None,
                    "parameter_descriptions": parameter_overrides,
                    "parameters": parameters,
                    "input_schema": input_schema,
                    "return_schema": definition.return_schema if definition else None,
                    "managed_by": "code",
                    "bindings": self._tool_bindings(tool_id),
                }
            )
        return result

    def _tool_bindings(self, tool_id: str) -> list[dict[str, str]]:
        bindings: list[dict[str, str]] = []
        for agent in self.config.agents:
            for binding in agent.tool_bindings:
                if binding.tool_ref == tool_id:
                    bindings.append({"agent_id": agent.id, "binding_id": binding.id})
        return bindings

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
        """Serve Agent endpoints with optional per-launch HTTP settings and management access."""
        with workspace_logs(self):
            try:
                self._prepare_workspace()
                self.runtime_driver().run(
                    host=host,
                    port=port,
                    workers=workers,
                    management_path=management_path,
                    management_enabled=management_enabled,
                    admin_key=admin_key,
                    admin_key_env=admin_key_env,
                )
            except (Exception, SystemExit):
                logger.exception("HTTP service failed")
                raise
