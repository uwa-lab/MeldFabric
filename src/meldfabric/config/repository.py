"""Transactional configuration repository backed by the control database."""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
import sys
import threading
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select, text, update
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from meldfabric.config.connections import create_control_engine
from meldfabric.config.database import ControlDatabaseSpec
from meldfabric.config.defaults import create_default_config
from meldfabric.config.documents import (
    DATABASE_SECRET_KIND,
    EncryptionSettings,
    credential_bindings,
)
from meldfabric.config.http_startup import HTTPStartupSettings, StoredHTTPStartupSettings
from meldfabric.config.models import ModelProvider, WorkspaceConfig
from meldfabric.config.publication import endpoint_impact, publish_endpoint_changes
from meldfabric.config.schema import (
    ControlAdminCredential,
    ControlConfigGeneration,
    ControlConfigSnapshot,
    ControlGenerationSecretRef,
    ControlHTTPStartupSettings,
    ControlModelDiscovery,
    ControlSecretVersion,
    ControlSkillPackage,
    ControlWorkspace,
)
from meldfabric.config.sql_types import utc_now
from meldfabric.config.types import (
    ConfigSnapshot,
    EncryptedSecretWrite,
    GenerationState,
    LoadedWorkspace,
)
from meldfabric.config.workspace_snapshots import RestoreOptions, SnapshotContext
from meldfabric.errors import (
    ConfigurationConflictError,
    ConfigurationError,
    ControlDatabaseCorruptError,
    ControlDatabaseUnavailableError,
    HTTPStartupSettingsConflictError,
)
from meldfabric.migrations.control import migration_transaction, upgrade_locked_schema
from meldfabric.security import hash_inbound_key, verify_inbound_key
from meldfabric.security.crypto import SecretCipher, SecretDecryptionError, supplied_key
from meldfabric.storage.schema import SecretRecord

logger = logging.getLogger(__name__)

DEFAULT_ADMIN_KEY_ENV = "MELDFABRIC_ADMIN_KEY"


def generate_admin_key() -> str:
    return f"meldfabric_admin_{secrets.token_urlsafe(32)}"


def _canonical(document: dict[str, Any]) -> bytes:
    return json.dumps(document, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode(
        "utf-8"
    )


def _fingerprint(document: dict[str, Any]) -> str:
    return hashlib.sha256(_canonical(document)).hexdigest()


def _discovery_fingerprint(
    session: Session, config: WorkspaceConfig, provider: ModelProvider
) -> str:
    reference = (
        session.get(
            ControlGenerationSecretRef,
            (config.workspace.id, config.config_generation, provider.api_key_secret_ref),
        )
        if provider.api_key_secret_ref
        else None
    )
    return _fingerprint(
        {
            "adapter": provider.adapter,
            "base_url": provider.base_url,
            "timeout_seconds": provider.timeout_seconds,
            "headers": provider.headers,
            "secret_ref": provider.api_key_secret_ref,
            "secret_version": reference.secret_version if reference is not None else None,
        }
    )


class ConfigRepository:
    """Own the authoritative control-plane configuration for one workspace."""

    def __init__(
        self,
        database: str | ControlDatabaseSpec | None = None,
        *,
        state_dir: str | Path = ".meldfabric",
        database_options: dict[str, Any] | None = None,
        encryption: EncryptionSettings | None = None,
    ) -> None:
        self.database = (
            database
            if isinstance(database, ControlDatabaseSpec)
            else ControlDatabaseSpec.resolve(
                database, state_dir=state_dir, options=database_options
            )
        )
        self.state_dir = self.database.state_dir
        self.encryption = encryption or EncryptionSettings()
        self._cipher: SecretCipher | None = None
        self._process_lock = threading.RLock()
        try:
            self.engine = create_control_engine(self.database)
        except (SQLAlchemyError, OSError, ImportError) as exc:
            raise ControlDatabaseUnavailableError(
                "cannot initialize the MeldFabric system database",
                details={
                    "database": self.database.display,
                    "exception_type": type(exc).__name__,
                },
            ) from exc

    @property
    def path(self) -> Path:
        """Filesystem base for runtime artifacts; this is never a YAML path."""

        return self.state_dir

    @contextmanager
    def _write_connection(self) -> Iterator[Connection]:
        """Acquire a database-native serialized write transaction."""

        with self._process_lock, self.engine.connect() as connection:
            mysql_lock = False
            transaction = None
            lock_name = f"meldfabric:{self.database.fingerprint[:48]}"
            try:
                if self.database.engine == "sqlite":
                    connection.exec_driver_sql("BEGIN IMMEDIATE")
                else:
                    transaction = connection.begin()
                    if self.database.engine == "postgresql":
                        connection.execute(
                            text("SELECT pg_advisory_xact_lock(:lock_id)"),
                            {"lock_id": int(self.database.fingerprint[:15], 16)},
                        )
                    elif self.database.engine == "mysql":
                        acquired = connection.execute(
                            text("SELECT GET_LOCK(:name, 30)"), {"name": lock_name}
                        ).scalar_one()
                        if acquired != 1:
                            raise ControlDatabaseUnavailableError(
                                "timed out waiting for the system database write lock"
                            )
                        mysql_lock = True
                yield connection
                if transaction is not None:
                    transaction.commit()
                else:
                    connection.commit()
            except Exception:
                if transaction is not None and transaction.is_active:
                    transaction.rollback()
                elif connection.in_transaction():
                    connection.rollback()
                raise
            finally:
                if mysql_lock:
                    connection.execute(text("SELECT RELEASE_LOCK(:name)"), {"name": lock_name})

    def initialize(self) -> LoadedWorkspace:
        """Prepare the schema and initialize the workspace without HTTP credentials."""
        try:
            with (
                self.engine.connect() as connection,
                migration_transaction(connection),
                Session(bind=connection) as session,
            ):
                upgrade_locked_schema(connection)
                workspace = session.execute(select(ControlWorkspace)).scalar_one_or_none()
                config = (
                    self._initialize_workspace(session)
                    if workspace is None
                    else self._load_active(session, workspace)
                )
        except (SQLAlchemyError, OSError) as exc:
            raise ControlDatabaseUnavailableError(
                "cannot initialize the MeldFabric system database",
                details={"database": self.database.display},
            ) from exc
        return self._loaded_workspace(config)

    def _initialize_workspace(self, session: Session) -> WorkspaceConfig:
        config = create_default_config()
        session.add(
            ControlWorkspace(
                id=config.workspace.id,
                active_generation=config.config_generation,
                config_schema_version=config.schema_version,
            )
        )
        self._write_generation(
            session,
            config,
            parent_generation=None,
            reason="initialize",
            fingerprint=_fingerprint(config.model_dump(mode="json")),
        )
        session.flush()
        return config

    def initialize_http_settings(self, workspace_id: str) -> StoredHTTPStartupSettings:
        with self._write_connection() as connection, Session(bind=connection) as session:
            row = session.get(ControlHTTPStartupSettings, workspace_id)
            if row is None:
                row = ControlHTTPStartupSettings(
                    workspace_id=workspace_id, **HTTPStartupSettings().model_dump()
                )
                session.add(row)
                session.flush()
            return StoredHTTPStartupSettings(
                HTTPStartupSettings.model_validate(row, from_attributes=True), row.revision
            )

    def initialize_encryption(self, workspace_id: str) -> SecretCipher:
        """Bind credentials and resource connection writes to the same workspace key."""
        with self._write_connection() as connection, Session(bind=connection) as session:
            workspace = session.get(ControlWorkspace, workspace_id)
            if workspace is None:
                raise ControlDatabaseCorruptError("control workspace record is missing")
            return self._workspace_cipher(session, workspace)

    def _workspace_cipher(self, session: Session, workspace: ControlWorkspace) -> SecretCipher:
        cipher = self._cipher or SecretCipher.from_environment(
            self.encryption.env,
            encryption_key=self.encryption.key,
            default_path=self.state_dir / "keys" / f"{workspace.id}.key",
            allow_create=workspace.encryption_key_fingerprint is None,
        )
        if workspace.encryption_key_fingerprint is None:
            # Independent processes may reach first use with different deployment keys.
            session.execute(
                update(ControlWorkspace)
                .where(
                    ControlWorkspace.id == workspace.id,
                    ControlWorkspace.encryption_key_fingerprint.is_(None),
                )
                .values(encryption_key_fingerprint=cipher.fingerprint)
            )
            session.refresh(workspace, ["encryption_key_fingerprint"], with_for_update=True)
        if workspace.encryption_key_fingerprint != cipher.fingerprint:
            raise SecretDecryptionError(
                "The encryption key does not match this workspace. Restore the original key.",
                details={"workspace_id": workspace.id, "action": "restore_original_encryption_key"},
            )
        self._cipher = cipher
        return cipher

    def initialize_admin_key(
        self,
        workspace_id: str,
        *,
        admin_key: str | None,
        admin_key_env: str = DEFAULT_ADMIN_KEY_ENV,
    ) -> str | None:
        with self._write_connection() as connection, Session(bind=connection) as session:
            if session.get(ControlAdminCredential, workspace_id) is not None:
                return None
            supplied = supplied_key(admin_key, admin_key_env)
            value = supplied or generate_admin_key()
            session.add(
                ControlAdminCredential(
                    workspace_id=workspace_id,
                    key_hash=hash_inbound_key(value),
                )
            )
            session.flush()
        if not supplied:
            # The one-time reveal must never pass through persistent log handlers.
            print(
                f"Generated MeldFabric administrator key (shown once): {value}",
                file=sys.stderr,
                flush=True,
            )
        logger.info("Administrator credential initialized generated=%s", not supplied)
        return value

    def _loaded_workspace(self, config: WorkspaceConfig) -> LoadedWorkspace:
        return LoadedWorkspace(config=config, state_dir=self.state_dir, database=self.database)

    @staticmethod
    def _http_startup_row(session: Session, workspace_id: str) -> ControlHTTPStartupSettings:
        row = session.get(ControlHTTPStartupSettings, workspace_id)
        if row is None:
            raise ControlDatabaseCorruptError(
                "workspace HTTP startup settings are missing",
                details={"workspace_id": workspace_id},
            )
        return row

    def load_http_startup_settings(self, workspace_id: str) -> StoredHTTPStartupSettings:
        with Session(self.engine) as session:
            row = self._http_startup_row(session, workspace_id)
            return StoredHTTPStartupSettings(
                HTTPStartupSettings.model_validate(row, from_attributes=True), row.revision
            )

    def save_http_startup_settings(
        self, workspace_id: str, patch: dict[str, Any], *, expected_revision: int
    ) -> StoredHTTPStartupSettings:
        with self._write_connection() as connection, Session(bind=connection) as session:
            row = self._http_startup_row(session, workspace_id)
            if row.revision != expected_revision:
                raise HTTPStartupSettingsConflictError(
                    "HTTP startup settings changed before this update was saved",
                    details={
                        "expected_revision": expected_revision,
                        "current_revision": row.revision,
                    },
                )
            current = HTTPStartupSettings.model_validate(row, from_attributes=True)
            try:
                updated = HTTPStartupSettings.model_validate(current.model_dump() | patch)
            except ValidationError as exc:
                raise ConfigurationError(
                    "HTTP startup settings are invalid",
                    details={"errors": exc.errors(include_url=False)},
                ) from exc
            if updated != current:
                for key in patch:
                    setattr(row, key, getattr(updated, key))
                row.revision += 1
                session.flush()
            return StoredHTTPStartupSettings(updated, row.revision)

    def load(self) -> LoadedWorkspace:
        """Load the latest saved workspace configuration."""
        with Session(self.engine) as session:
            workspace = session.execute(select(ControlWorkspace)).scalar_one_or_none()
            if workspace is None:
                raise ControlDatabaseCorruptError("workspace record is missing")
            return self._loaded_workspace(self._load_latest(session, workspace))

    def load_active(self) -> LoadedWorkspace:
        """Load the explicitly published configuration used by Agent runtimes."""
        with Session(self.engine) as session:
            workspace = session.execute(select(ControlWorkspace)).scalar_one_or_none()
            if workspace is None:
                raise ControlDatabaseCorruptError("workspace record is missing")
            return self._loaded_workspace(self._load_active(session, workspace))

    def generation_state(self) -> GenerationState:
        """Return the compact saved/published generation state for coordination loops."""

        with Session(self.engine) as session:
            workspace = session.scalar(select(ControlWorkspace))
            if workspace is None:
                raise ControlDatabaseCorruptError("workspace record is missing")
            latest = self._latest_generation_number(session, workspace.id)
            return GenerationState(
                workspace_id=workspace.id,
                latest_generation=latest,
                active_generation=workspace.active_generation,
            )

    def load_config(self) -> WorkspaceConfig:
        return self.load().config

    def load_generation(self, workspace_id: str, generation: int) -> WorkspaceConfig:
        with Session(self.engine) as session:
            return self._load_generation(session, workspace_id, generation)

    def list_generations(self, *, before: int | None = None) -> dict[str, Any]:
        with Session(self.engine) as session:
            workspace = session.scalars(select(ControlWorkspace)).one()
            latest = self._latest_generation_number(session, workspace.id)
            row = ControlConfigGeneration
            query = select(row.generation, row.created_at).filter_by(workspace_id=workspace.id)
            limit = 10
            if before is None:
                limit = max(limit, latest - workspace.active_generation + 1)
            else:
                query = query.where(row.generation < before)
            rows = (
                session.execute(query.order_by(row.generation.desc()).limit(limit + 1))
                .mappings()
                .all()
            )
            return {
                "active_generation": workspace.active_generation,
                "latest_generation": latest,
                "items": [dict(item) for item in rows[:limit]],
                "has_more": len(rows) > limit,
            }

    def publication_impact(
        self, *, expected_generation: int, candidate: WorkspaceConfig | None = None
    ) -> dict[str, Any]:
        with Session(self.engine) as session:
            workspace = session.scalars(select(ControlWorkspace)).one()
            if self._latest_generation_number(session, workspace.id) != expected_generation:
                raise ConfigurationConflictError("Configuration changed. Refresh and try again.")
            return endpoint_impact(
                session,
                self._load_active(session, workspace),
                candidate or self._load_generation(session, workspace.id, expected_generation),
            )

    def load_model_discovery(
        self, config: WorkspaceConfig, provider: ModelProvider
    ) -> dict[str, Any] | None:
        with Session(self.engine) as session:
            record = session.get(ControlModelDiscovery, (config.workspace.id, provider.id))
            if record is None or record.connection_fingerprint != _discovery_fingerprint(
                session, config, provider
            ):
                return None
            return {"model_ids": record.model_ids, "discovered_at": record.discovered_at}

    def save_model_discovery(
        self, config: WorkspaceConfig, provider: ModelProvider, model_ids: Sequence[str]
    ) -> dict[str, Any] | None:
        with self._write_connection() as connection, Session(bind=connection) as session:
            workspace = session.get(ControlWorkspace, config.workspace.id)
            if workspace is None:
                raise ControlDatabaseCorruptError("workspace record is missing")
            latest = self._load_latest(session, workspace)
            current = next(
                (item for item in latest.resources.model_providers if item.id == provider.id), None
            )
            fingerprint = _discovery_fingerprint(session, config, provider)
            if current is None or fingerprint != _discovery_fingerprint(session, latest, current):
                return None

            record = session.get(ControlModelDiscovery, (workspace.id, provider.id))
            if record is None:
                record = ControlModelDiscovery(workspace_id=workspace.id, provider_id=provider.id)
                session.add(record)
            record.connection_fingerprint = fingerprint
            record.model_ids = list(dict.fromkeys(model_ids))
            record.discovered_at = utc_now()
            session.flush()
            return {"model_ids": record.model_ids, "discovered_at": record.discovered_at}

    def read_skill_package(self, workspace_id: str, digest: str) -> bytes:
        with Session(self.engine) as session:
            package = session.get(ControlSkillPackage, (workspace_id, digest))
            if package is None:
                raise ConfigurationError("Skill package is missing from the system database")
            return package.archive

    def save(
        self,
        candidate: WorkspaceConfig,
        *,
        expected_generation: int,
        expected_active_generation: int | None = None,
        reason: str = "save",
        created_by: str | None = None,
        secret_source_generation: int | None = None,
        secret_writes: Sequence[EncryptedSecretWrite] = (),
        skill_packages: Sequence[bytes] = (),
        snapshot_before: bool = False,
        restore_credentials: bool = False,
        refresh_credentials: bool = False,
    ) -> LoadedWorkspace:
        with self._write_connection() as connection, Session(bind=connection) as session:
            workspace = session.get(ControlWorkspace, candidate.workspace.id, with_for_update=True)
            if workspace is None:
                raise ControlDatabaseCorruptError("active workspace record is missing")
            if (
                expected_active_generation is not None
                and workspace.active_generation != expected_active_generation
            ):
                raise ConfigurationConflictError(
                    "active configuration changed during draft recovery"
                )
            latest_generation = self._latest_generation_number(session, workspace.id)
            if latest_generation != expected_generation:
                raise ConfigurationConflictError(
                    "configuration changed before this update was saved",
                    details={
                        "expected_generation": expected_generation,
                        "current_generation": latest_generation,
                    },
                )
            if snapshot_before:
                context = self._snapshot_context(session, workspace)
                self._create_snapshot(session, workspace, context, label="导入前的运行配置")
            return self._persist_generation(
                session,
                workspace,
                candidate,
                expected_generation=expected_generation,
                reason=reason,
                created_by=created_by,
                secret_source_generation=secret_source_generation,
                restore_credentials=restore_credentials,
                secret_writes=secret_writes,
                skill_packages=skill_packages,
                refresh_credentials=refresh_credentials,
            )

    def _persist_generation(
        self,
        session: Session,
        workspace: ControlWorkspace,
        candidate: WorkspaceConfig,
        *,
        expected_generation: int,
        reason: str,
        created_by: str | None = None,
        secret_source_generation: int | None = None,
        secret_writes: Sequence[EncryptedSecretWrite] = (),
        skill_packages: Sequence[bytes] = (),
        refresh_credentials: bool = False,
        restore_credentials: bool = False,
    ) -> LoadedWorkspace:
        source = secret_source_generation or expected_generation
        expected_next = expected_generation + 1
        if candidate.config_generation != expected_next:
            candidate = candidate.model_copy(update={"config_generation": expected_next})
        packages = {
            source.package_digest
            for source in candidate.resources.skill_sources
            if source.package_digest is not None
        }
        missing = packages.copy()
        if packages:
            query = select(ControlSkillPackage.digest).filter_by(workspace_id=workspace.id)
            missing.difference_update(
                session.scalars(query.where(ControlSkillPackage.digest.in_(packages)))
            )
        for skill_package in skill_packages:
            digest = hashlib.sha256(skill_package).hexdigest()
            if digest not in packages:
                raise ConfigurationError("The uploaded Skill package has no source reference")
            if digest in missing:
                session.add(
                    ControlSkillPackage(
                        workspace_id=workspace.id, digest=digest, archive=skill_package
                    )
                )
                missing.remove(digest)
        if missing:
            raise ConfigurationError("A Skill source references a missing package")
        candidate, secret_writes = self._prepare_database_secret_writes(
            session,
            workspace,
            candidate,
            source,
            secret_writes,
        )
        document = candidate.model_dump(mode="json")
        fingerprint = _fingerprint(document)
        self._write_generation(
            session,
            candidate,
            parent_generation=expected_generation,
            reason=reason,
            fingerprint=fingerprint,
            created_by=created_by,
        )
        written = self._write_secrets(session, secret_writes)
        self._capture_secret_refs(
            session,
            candidate,
            source_generation=source,
            refresh_credentials=refresh_credentials,
            restore_current=restore_credentials,
            written=written,
        )
        workspace.config_schema_version = candidate.schema_version
        session.flush()
        return self._loaded_workspace(candidate)

    def _prepare_database_secret_writes(
        self,
        session: Session,
        workspace: ControlWorkspace,
        candidate: WorkspaceConfig,
        source_generation: int,
        writes: Sequence[EncryptedSecretWrite],
    ) -> tuple[WorkspaceConfig, Sequence[EncryptedSecretWrite]]:
        pending_values: dict[str, str] = {}
        databases = []
        for database in candidate.resources.databases:
            if database.url:
                ref = f"database_{uuid.uuid4().hex}"
                pending_values[ref] = database.model_dump_json(include={"url", "engine", "options"})
                database = database.model_copy(update={"url": "", "database_secret_ref": ref})
            databases.append(database)
        if pending_values:
            candidate = candidate.model_copy(
                update={
                    "resources": candidate.resources.model_copy(update={"databases": databases})
                }
            )

        refs = {
            database.database_secret_ref for database in databases if database.database_secret_ref
        }
        supplied = {write.secret_id for write in writes if write.kind == DATABASE_SECRET_KIND}
        pending = refs - supplied - pending_values.keys()
        if pending:
            pinned = session.scalars(
                select(ControlGenerationSecretRef.secret_id)
                .join(
                    ControlSecretVersion,
                    (
                        (ControlSecretVersion.secret_id == ControlGenerationSecretRef.secret_id)
                        & (
                            ControlSecretVersion.version
                            == ControlGenerationSecretRef.secret_version
                        )
                    ),
                )
                .where(
                    ControlGenerationSecretRef.workspace_id == workspace.id,
                    ControlGenerationSecretRef.generation == source_generation,
                    ControlGenerationSecretRef.secret_id.in_(pending),
                    ControlSecretVersion.kind == DATABASE_SECRET_KIND,
                )
            )
            pending.difference_update(pinned)
        if pending:
            raise ConfigurationError("database connection must be configured with a connection URL")
        if not pending_values:
            return candidate, writes
        cipher = self._workspace_cipher(session, workspace)
        return candidate, (
            *writes,
            *(
                EncryptedSecretWrite(
                    secret_id=ref,
                    kind=DATABASE_SECRET_KIND,
                    encrypted_value=cipher.encrypt(
                        value, associated_data=f"{ref}:{DATABASE_SECRET_KIND}"
                    ),
                )
                for ref, value in sorted(pending_values.items())
            ),
        )

    @staticmethod
    def _write_secrets(
        session: Session,
        writes: Sequence[EncryptedSecretWrite],
    ) -> dict[str, int]:
        """Persist encrypted values inside the generation transaction.

        The control repository already serializes writes across processes.  Reusing that
        transaction makes version allocation and generation creation one atomic operation.
        """

        versions: dict[str, int] = {}
        for write in writes:
            if write.secret_id in versions:
                raise ConfigurationError(
                    "one configuration mutation cannot write the same secret twice",
                    details={"secret_id": write.secret_id},
                )
            current_version = session.scalar(
                select(func.max(ControlSecretVersion.version)).where(
                    ControlSecretVersion.secret_id == write.secret_id
                )
            )
            versions[write.secret_id] = int(current_version or 0) + 1
            session.add(
                ControlSecretVersion(
                    secret_id=write.secret_id,
                    version=versions[write.secret_id],
                    kind=write.kind,
                    encrypted_value=write.encrypted_value,
                )
            )
            current = session.get(SecretRecord, write.secret_id)
            if current is None:
                session.add(
                    SecretRecord(
                        id=write.secret_id,
                        kind=write.kind,
                        encrypted_value=write.encrypted_value,
                        scopes=[],
                    )
                )
            else:
                current.kind = write.kind
                current.encrypted_value = write.encrypted_value
                current.key_hash = None
                current.status = "active"

        return versions

    def activate_latest(
        self, *, expected_generation: int, confirmation: str | None = None
    ) -> LoadedWorkspace:
        """Publish the latest saved generation as the global runtime target."""

        with self._write_connection() as connection, Session(bind=connection) as session:
            workspace = session.scalar(select(ControlWorkspace).with_for_update())
            if workspace is None:
                raise ControlDatabaseCorruptError("workspace record is missing")
            if workspace.active_generation == expected_generation:
                return self._loaded_workspace(self._load_active(session, workspace))
            latest_generation = self._latest_generation_number(session, workspace.id)
            if latest_generation != expected_generation:
                raise ConfigurationConflictError(
                    "configuration changed before it was applied",
                    details={
                        "expected_generation": expected_generation,
                        "current_generation": latest_generation,
                    },
                )
            config = self._load_generation(session, workspace.id, latest_generation)
            publish_endpoint_changes(
                session, self._load_active(session, workspace), config, confirmation
            )
            workspace.active_generation = latest_generation
            session.flush()
            return self._loaded_workspace(config)

    def verify_admin_key(self, value: str) -> bool:
        if not value:
            return False
        with Session(self.engine) as session:
            credentials = list(session.scalars(select(ControlAdminCredential)).all())
            return len(credentials) == 1 and verify_inbound_key(value, credentials[0].key_hash)

    def set_admin_key(self, *, current_key: str, new_key: str) -> None:
        with self._write_connection() as connection, Session(bind=connection) as session:
            credential = session.scalar(select(ControlAdminCredential))
            if credential is None:
                raise ControlDatabaseCorruptError("administrator credential is missing")
            if not verify_inbound_key(current_key, credential.key_hash):
                raise ConfigurationError("administrator key verification failed")
            credential.key_hash = hash_inbound_key(new_key)
            credential.rotation_counter += 1
            session.flush()

    @staticmethod
    def _snapshot_row(session: Session, version: int) -> ControlConfigSnapshot:
        row = session.scalar(select(ControlConfigSnapshot).filter_by(version=version))
        if row is None:
            raise ConfigurationError(f"configuration snapshot version {version} does not exist")
        return row

    def _snapshot_context(self, session: Session, workspace: ControlWorkspace) -> SnapshotContext:
        return SnapshotContext(
            session,
            self._load_active(session, workspace),
            self._latest_generation_number(session, workspace.id),
        )

    def snapshot_source(self, version: int) -> WorkspaceConfig:
        with Session(self.engine) as session:
            row = self._snapshot_row(session, version)
            return self._load_generation(session, row.workspace_id, row.source_generation)

    def snapshot_preview(
        self, version: int | None = None
    ) -> tuple[WorkspaceConfig, dict[str, Any]]:
        with Session(self.engine) as session:
            workspace = session.scalars(select(ControlWorkspace)).one()
            context = self._snapshot_context(session, workspace)
            row = self._snapshot_row(session, version) if version is not None else None
            target = (
                self._load_generation(session, workspace.id, row.source_generation)
                if row
                else context.active
            )
            return target, context.preview(session, target, row)

    def create_snapshot(
        self,
        *,
        label: str | None = None,
        note: str | None = None,
        created_by: str | None = None,
        expected_generation: int | None = None,
        confirmation: str | None = None,
    ) -> ConfigSnapshot:
        with self._write_connection() as connection, Session(bind=connection) as session:
            workspace = session.scalars(select(ControlWorkspace).with_for_update()).one()
            context = self._snapshot_context(session, workspace)
            if expected_generation is not None and context.latest != expected_generation:
                raise ConfigurationConflictError(
                    "Configuration changed. Review the snapshot again."
                )
            context.check(None, confirmation)
            return self._create_snapshot(
                session, workspace, context, label=label, note=note, created_by=created_by
            )

    def _create_snapshot(
        self,
        session: Session,
        workspace: ControlWorkspace,
        context: SnapshotContext,
        *,
        label: str | None,
        note: str | None = None,
        created_by: str | None = None,
    ) -> ConfigSnapshot:
        version = workspace.last_snapshot_version + 1
        record = ControlConfigSnapshot(
            id=f"snap_{uuid.uuid4().hex}",
            workspace_id=workspace.id,
            version=version,
            source_generation=workspace.active_generation,
            system_state=context.capture(),
            label=label,
            note=note,
            fingerprint=_fingerprint(context.active.model_dump(mode="json")),
            created_by=created_by,
        )
        session.add(record)
        workspace.last_snapshot_version = version
        session.flush()
        session.refresh(record)
        return self._snapshot_value(record)

    def list_snapshots(self) -> list[ConfigSnapshot]:
        with Session(self.engine) as session:
            rows = list(
                session.scalars(
                    select(ControlConfigSnapshot).order_by(ControlConfigSnapshot.version.desc())
                ).all()
            )
            return [self._snapshot_value(row) for row in rows]

    def delete_snapshot(self, version: int) -> None:
        with self._write_connection() as connection, Session(bind=connection) as session:
            session.delete(self._snapshot_row(session, version))
            session.flush()

    def restore_snapshot(
        self,
        version: int,
        *,
        expected_generation: int,
        confirmation: str | None = None,
        options: RestoreOptions | None = None,
    ) -> LoadedWorkspace:
        """Commit the recovery point, new generation, access grants and publication together."""
        options = options or RestoreOptions(snapshot_before=False)
        with self._write_connection() as connection, Session(bind=connection) as session:
            workspace = session.scalars(select(ControlWorkspace).with_for_update()).one()
            snapshot = self._snapshot_row(session, version)
            target = self._load_generation(session, workspace.id, snapshot.source_generation)
            context = self._snapshot_context(session, workspace)
            if context.latest != expected_generation:
                raise ConfigurationConflictError("Configuration changed. Review the restore again.")
            context.check(version, confirmation)
            if options.snapshot_before:
                self._create_snapshot(
                    session, workspace, context, label=f"恢复 v{version} 前的运行配置"
                )
            context.restore(target, snapshot.system_state, options)
            loaded = self._persist_generation(
                session,
                workspace,
                target,
                expected_generation=expected_generation,
                reason=f"restore-snapshot:{version}",
                secret_source_generation=snapshot.source_generation,
                restore_credentials=True,
            )
            workspace.active_generation = loaded.config.config_generation
            session.flush()
            return loaded

    def _load_active(self, session: Session, workspace: ControlWorkspace) -> WorkspaceConfig:
        return self._load_generation(session, workspace.id, workspace.active_generation)

    def _load_latest(self, session: Session, workspace: ControlWorkspace) -> WorkspaceConfig:
        latest = self._latest_generation_number(session, workspace.id)
        return self._load_generation(session, workspace.id, latest)

    @staticmethod
    def _latest_generation_number(session: Session, workspace_id: str) -> int:
        latest = session.scalar(
            select(func.max(ControlConfigGeneration.generation)).where(
                ControlConfigGeneration.workspace_id == workspace_id
            )
        )
        if latest is None:
            raise ControlDatabaseCorruptError("workspace has no configuration generations")
        return int(latest)

    def _load_generation(
        self,
        session: Session,
        workspace_id: str,
        generation_number: int,
    ) -> WorkspaceConfig:
        generation = session.get(
            ControlConfigGeneration,
            (workspace_id, generation_number),
        )
        if generation is None:
            raise ControlDatabaseCorruptError(
                "workspace points to a missing configuration generation",
                details={
                    "workspace_id": workspace_id,
                    "config_generation": generation_number,
                },
            )
        if _fingerprint(generation.document) != generation.fingerprint:
            raise ControlDatabaseCorruptError("stored configuration generation checksum is invalid")
        config = self._validate(
            generation.document,
            source=f"generation {generation_number}",
        )
        if config.config_generation != generation_number:
            raise ControlDatabaseCorruptError("configuration generation metadata is inconsistent")
        return config

    @staticmethod
    def _validate(document: dict[str, Any], *, source: str) -> WorkspaceConfig:
        try:
            stored_version = document.get("schema_version")
            expected_version = WorkspaceConfig.model_fields["schema_version"].default
            if stored_version != expected_version:
                raise ControlDatabaseCorruptError(
                    "stored configuration format is unsupported",
                    details={
                        "schema_version": stored_version,
                        "expected_version": expected_version,
                    },
                )
            config = WorkspaceConfig.model_validate(document)
            return config
        except ValidationError as exc:
            raise ControlDatabaseCorruptError(
                f"stored configuration {source} is invalid",
                details={"errors": exc.errors(include_url=False)},
            ) from exc
        except (AttributeError, ConfigurationError, KeyError, TypeError) as exc:
            raise ControlDatabaseCorruptError(f"stored configuration {source} is invalid") from exc

    @staticmethod
    def _write_generation(
        session: Session,
        config: WorkspaceConfig,
        *,
        parent_generation: int | None,
        reason: str,
        fingerprint: str,
        created_by: str | None = None,
    ) -> None:
        session.add(
            ControlConfigGeneration(
                workspace_id=config.workspace.id,
                generation=config.config_generation,
                parent_generation=parent_generation,
                document=config.model_dump(mode="json"),
                fingerprint=fingerprint,
                reason=reason,
                created_by=created_by,
            )
        )

    @staticmethod
    def _capture_secret_refs(
        session: Session,
        config: WorkspaceConfig,
        *,
        source_generation: int,
        refresh_credentials: bool,
        restore_current: bool,
        written: dict[str, int],
    ) -> None:
        secret_ids = {ref for _, _, _, ref in credential_bindings(config)}
        if not secret_ids:
            return
        # An ordinary edit inherits its base revision, even when a newer credential
        # exists in another revision. Only explicit writes can supersede that pin.
        pins = dict(
            session.execute(
                select(
                    ControlGenerationSecretRef.secret_id, ControlGenerationSecretRef.secret_version
                ).filter_by(workspace_id=config.workspace.id, generation=source_generation)
            )
            .tuples()
            .all()
        )
        for secret_id in sorted(secret_ids):
            version = written.get(secret_id, pins.get(secret_id))
            if secret_id not in written and (
                refresh_credentials or (version is None and not restore_current)
            ):
                # For explicit credential-only updates and first bindings, use the
                # current value, which may itself have been restored from history.
                version = session.scalar(
                    select(ControlSecretVersion.version)
                    .join(
                        SecretRecord,
                        (SecretRecord.id == ControlSecretVersion.secret_id)
                        & (SecretRecord.encrypted_value == ControlSecretVersion.encrypted_value),
                    )
                    .where(ControlSecretVersion.secret_id == secret_id)
                )
            if version is None:
                continue
            reference = ControlGenerationSecretRef(
                workspace_id=config.workspace.id,
                generation=config.config_generation,
                secret_id=secret_id,
                secret_version=version,
            )
            session.add(reference)
            if not restore_current:
                continue
            secret_version = session.get(
                ControlSecretVersion,
                (reference.secret_id, reference.secret_version),
            )
            if secret_version is None:
                raise ControlDatabaseCorruptError(
                    "configuration generation references a missing secret version",
                    details={"secret_id": reference.secret_id},
                )
            current = session.get(SecretRecord, reference.secret_id)
            if current is None:
                current = SecretRecord(
                    id=reference.secret_id,
                    kind=secret_version.kind,
                    encrypted_value=secret_version.encrypted_value,
                    scopes=[],
                )
                session.add(current)
            else:
                current.kind = secret_version.kind
                current.encrypted_value = secret_version.encrypted_value
                current.status = "active"

    @staticmethod
    def _snapshot_value(record: ControlConfigSnapshot) -> ConfigSnapshot:
        return ConfigSnapshot(
            id=record.id,
            version=record.version,
            source_generation=record.source_generation,
            legacy=record.system_state is None,
            label=record.label,
            note=record.note,
            fingerprint=record.fingerprint,
            created_at=record.created_at,
        )

    def dispose(self) -> None:
        self.engine.dispose()
