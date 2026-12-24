"""Portable, encrypted configuration files. Only the selected generation travels."""

from __future__ import annotations

import base64
import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from meldfabric._version import __version__
from meldfabric.config.documents import credential_bindings
from meldfabric.config.models import WorkspaceConfig
from meldfabric.config.schema import ControlGenerationSecretRef, ControlSecretVersion
from meldfabric.config.sql_types import utc_now
from meldfabric.config.transfer.selection import Selection
from meldfabric.config.types import EncryptedSecretWrite
from meldfabric.errors import ConfigurationError
from meldfabric.security.crypto import SecretCipher, SecretDecryptionError

if TYPE_CHECKING:
    from meldfabric.config.repository import ConfigRepository

_PACKAGE_CONTEXT = "MeldFabric configuration package"
_FORMAT_VERSION = 2


class _Package(BaseModel):
    format_version: int
    version: str
    exported_at: datetime
    document: dict[str, Any]
    credentials: dict[str, str]
    skills: dict[str, str]


@dataclass(frozen=True, slots=True)
class ImportedConfig:
    config: WorkspaceConfig
    exported_at: datetime
    version: str
    base_generation: int | None
    writes: tuple[EncryptedSecretWrite, ...]
    packages: tuple[bytes, ...]


def _package_digests(config: WorkspaceConfig) -> set[str]:
    return {s.package_digest for s in config.resources.skill_sources if s.package_digest}


def read_credentials(
    repository: ConfigRepository,
    config: WorkspaceConfig,
    cipher: SecretCipher,
    *,
    candidates: set[str] | None = None,
) -> dict[str, str]:
    refs = {
        reference
        for item, _, _, reference in credential_bindings(config)
        if candidates is None or item.id in candidates
    }
    if not refs:
        return {}
    ref = ControlGenerationSecretRef
    version = ControlSecretVersion
    query = (
        select(version)
        .join(ref, (ref.secret_id == version.secret_id) & (ref.secret_version == version.version))
        .where(
            ref.workspace_id == config.workspace.id,
            ref.generation == config.config_generation,
            ref.secret_id.in_(refs),
        )
    )
    with Session(repository.engine) as session:
        pinned = {row.secret_id: row for row in session.scalars(query)}
        result = {}
        for reference in refs:
            row = pinned.get(reference)
            if row is None:
                raise ConfigurationError("A credential is missing from this configuration version")
            result[reference] = cipher.decrypt(
                row.encrypted_value, associated_data=f"{reference}:{row.kind}"
            )
        return result


def export_package(
    repository: ConfigRepository,
    config: WorkspaceConfig,
    cipher: SecretCipher,
    selection: list[str] | None = None,
) -> dict[str, str]:
    selected = Selection(config, selection)
    config = WorkspaceConfig.model_validate(selected.filtered())
    document = config.model_dump(
        mode="json", exclude={"workspace": {"id"}, "default_database_ref": True}
    )
    if not selected.settings:
        del document["workspace"], document["runtime"]
    package = _Package(
        format_version=_FORMAT_VERSION,
        version=__version__,
        exported_at=utc_now(),
        document=document,
        credentials=read_credentials(repository, config, cipher),
        skills={
            digest: base64.b64encode(
                repository.read_skill_package(config.workspace.id, digest)
            ).decode("ascii")
            for digest in _package_digests(config)
        },
    )
    key = secrets.token_bytes(32)
    encrypted = SecretCipher(key).encrypt(
        package.model_dump_json(), associated_data=_PACKAGE_CONTEXT
    )
    return {
        "package": base64.b64encode(encrypted).decode("ascii"),
        "key": base64.urlsafe_b64encode(key).decode("ascii"),
        "filename": f"meldfabric-v{config.config_generation}-{package.exported_at:%Y%m%d}.mfc",
    }


@dataclass(repr=False)
class PackageContents:
    config: WorkspaceConfig
    settings: bool
    exported_at: datetime
    version: str
    credentials: dict[str, str]
    archives: dict[str, bytes]

    def prepare(
        self,
        candidate: WorkspaceConfig,
        imported: set[str],
        cipher: SecretCipher,
        base: int | None,
    ) -> ImportedConfig:
        # Scope secret identities to incoming rows. Equal source and local IDs are unrelated.
        writes: dict[str, EncryptedSecretWrite] = {}
        for resource, field, kind, reference in credential_bindings(candidate):
            if resource.id not in imported:
                continue
            if reference not in writes:
                local_id = f"secret_{uuid.uuid4().hex}"
                writes[reference] = EncryptedSecretWrite(
                    secret_id=local_id,
                    kind=kind,
                    encrypted_value=cipher.encrypt(
                        self.credentials[reference], associated_data=f"{local_id}:{kind}"
                    ),
                )
            write = writes[reference]
            if write.kind != kind:
                raise ConfigurationError("Inconsistent credential types in configuration package")
            setattr(resource, field, write.secret_id)
        digests = {s.package_digest for s in candidate.resources.skill_sources if s.id in imported}
        archives = tuple(self.archives[d] for d in digests if d)
        return ImportedConfig(
            candidate, self.exported_at, self.version, base, tuple(writes.values()), archives
        )


def read_package(content: str, key: str, workspace_id: str) -> PackageContents:
    try:
        decoded = base64.b64decode(key.strip(), altchars=b"-_", validate=True)
        if len(decoded) != 32:
            raise ValueError
        plaintext = SecretCipher(decoded).decrypt(
            base64.b64decode(content.strip(), validate=True), associated_data=_PACKAGE_CONTEXT
        )
    except (ValueError, SecretDecryptionError):
        raise ConfigurationError("Incorrect package key or damaged configuration file") from None
    try:
        package = _Package.model_validate_json(plaintext)
        if package.format_version not in (1, _FORMAT_VERSION):
            raise ConfigurationError("Unsupported configuration package format")
        if (
            package.document.get("schema_version")
            != WorkspaceConfig.model_fields["schema_version"].default
        ):
            raise ConfigurationError("Unsupported configuration schema version")
        settings = "workspace" in package.document
        package.document.setdefault("workspace", {})["id"] = workspace_id
        config = WorkspaceConfig.model_validate(package.document)
        if _package_digests(config) != package.skills.keys():
            raise ConfigurationError("The Skill package list does not match the configuration")
        if any(item.url for item in config.resources.databases):
            raise ConfigurationError("Database credentials must be stored separately")
        if {r for _, _, _, r in credential_bindings(config)} != package.credentials.keys():
            raise ConfigurationError("Credentials do not match the configuration")
        archives = {}
        for digest, encoded in package.skills.items():
            archive = base64.b64decode(encoded, validate=True)
            if hashlib.sha256(archive).hexdigest() != digest:
                raise ConfigurationError("Invalid Skill package checksum")
            archives[digest] = archive
        return PackageContents(
            config, settings, package.exported_at, package.version, package.credentials, archives
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ConfigurationError("Invalid or incomplete configuration package") from None
