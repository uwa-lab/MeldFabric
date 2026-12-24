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
from meldfabric.config.publication import target_names
from meldfabric.config.schema import ControlGenerationSecretRef, ControlSecretVersion
from meldfabric.config.sql_types import utc_now
from meldfabric.config.types import EncryptedSecretWrite
from meldfabric.errors import ConfigurationError
from meldfabric.security.crypto import SecretCipher, SecretDecryptionError

if TYPE_CHECKING:
    from meldfabric.config.repository import ConfigRepository

_PACKAGE_CONTEXT = "MeldFabric configuration package"
_FORMAT_VERSION = 1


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
    writes: tuple[EncryptedSecretWrite, ...]
    packages: tuple[bytes, ...]


def _package_digests(config: WorkspaceConfig) -> set[str]:
    return {s.package_digest for s in config.resources.skill_sources if s.package_digest}


def _read_credentials(
    repository: ConfigRepository, config: WorkspaceConfig, cipher: SecretCipher
) -> dict[str, str]:
    ref = ControlGenerationSecretRef
    version = ControlSecretVersion
    query = (
        select(version)
        .join(ref, (ref.secret_id == version.secret_id) & (ref.secret_version == version.version))
        .where(
            ref.workspace_id == config.workspace.id,
            ref.generation == config.config_generation,
        )
    )
    with Session(repository.engine) as session:
        pinned = {row.secret_id: row for row in session.scalars(query)}
        result = {}
        for _, _, _, reference in credential_bindings(config):
            row = pinned.get(reference)
            if row is None:
                raise ConfigurationError("A credential is missing from this configuration version")
            result[reference] = cipher.decrypt(
                row.encrypted_value, associated_data=f"{reference}:{row.kind}"
            )
        return result


def export_package(
    repository: ConfigRepository, config: WorkspaceConfig, cipher: SecretCipher
) -> dict[str, str]:
    package = _Package(
        format_version=_FORMAT_VERSION,
        version=__version__,
        exported_at=utc_now(),
        document=config.model_dump(mode="json", exclude={"workspace": {"id"}}),
        credentials=_read_credentials(repository, config, cipher),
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


def import_package(
    content: str, key: str, workspace_id: str, cipher: SecretCipher
) -> ImportedConfig:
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
        if package.format_version != _FORMAT_VERSION:
            raise ConfigurationError("Unsupported configuration package format")
        if (
            package.document.get("schema_version")
            != WorkspaceConfig.model_fields["schema_version"].default
        ):
            raise ConfigurationError("Unsupported configuration schema version")
        package.document["workspace"]["id"] = workspace_id
        config = WorkspaceConfig.model_validate(package.document)
        config.validate_default_database()
        if _package_digests(config) != package.skills.keys():
            raise ConfigurationError("The Skill package list does not match the configuration")
        archives = []
        for digest, encoded in package.skills.items():
            archive = base64.b64decode(encoded, validate=True)
            if hashlib.sha256(archive).hexdigest() != digest:
                raise ConfigurationError("Invalid Skill package checksum")
            archives.append(archive)
        # Never let a file choose a secret identifier in the destination database.
        writes: dict[str, EncryptedSecretWrite] = {}
        for resource, field, kind, reference in credential_bindings(config):
            if reference not in writes:
                local_id = f"secret_{uuid.uuid4().hex}"
                writes[reference] = EncryptedSecretWrite(
                    secret_id=local_id,
                    kind=kind,
                    encrypted_value=cipher.encrypt(
                        package.credentials[reference], associated_data=f"{local_id}:{kind}"
                    ),
                )
            write = writes[reference]
            if write.kind != kind:
                raise ConfigurationError("Inconsistent credential types in configuration package")
            setattr(resource, field, write.secret_id)
        return ImportedConfig(
            config, package.exported_at, package.version, tuple(writes.values()), tuple(archives)
        )
    except (ValueError, KeyError, TypeError):
        raise ConfigurationError("Invalid or incomplete configuration package") from None


def resource_groups(config: WorkspaceConfig) -> dict[str, list[Any]]:
    return {
        "agents": config.agents,
        "orchestrations": config.orchestrations,
        "endpoints": config.endpoints,
        **{key: getattr(config.resources, key) for key in type(config.resources).model_fields},
    }


def configuration_summary(config: WorkspaceConfig) -> dict[str, Any]:
    """Allow-list labels only. Do not expose prompts, paths, URLs or arbitrary parameters."""
    targets = target_names(config)

    def describe(group: str, item: Any) -> dict[str, Any]:
        detail = ""
        if group == "endpoints":
            detail = f"{targets[item.target_ref]} · {', '.join(item.protocols)}"
        elif group == "orchestrations":
            detail = item.kind
        elif group == "databases" and not item.use_agent_database:
            detail = item.engine.value
        return {"name": item.display_name or item.name, "enabled": item.enabled, "detail": detail}

    return {
        "workspace": config.workspace.name,
        "generation": config.config_generation,
        "groups": {
            group: [describe(group, item) for item in items]
            for group, items in resource_groups(config).items()
            if items
        },
    }
