"""Encryption settings and credential bindings for workspace configuration."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from meldfabric.errors import ConfigurationError

if TYPE_CHECKING:
    from meldfabric.config.models import BaseResource, WorkspaceConfig

DATABASE_SECRET_KIND = "database_connection"
DEFAULT_ENCRYPTION_KEY_ENV = "MELDFABRIC_MASTER_KEY"

SERVICE_CREDENTIAL_FIELDS = {
    "mcp_servers": ("credential_secret_ref", "mcp_credential"),
    "remote_agents": ("credential_secret_ref", "remote_agent_key"),
}
MODEL_SECRET_KIND = "model_provider_api_key"
_CREDENTIAL_FIELDS = {
    "databases": ("database_secret_ref", DATABASE_SECRET_KIND),
    "model_providers": ("api_key_secret_ref", MODEL_SECRET_KIND),
    **SERVICE_CREDENTIAL_FIELDS,
}


def credential_bindings(config: WorkspaceConfig) -> Iterator[tuple[BaseResource, str, str, str]]:
    """Only typed resource references select credentials, never arbitrary plugin data."""
    for collection, (attribute, kind) in _CREDENTIAL_FIELDS.items():
        for resource in getattr(config.resources, collection):
            if ref := getattr(resource, attribute):
                yield resource, attribute, kind, ref


@dataclass(frozen=True, slots=True)
class EncryptionSettings:
    """Launch options only. These must never be part of a configuration generation."""

    key: str | None = field(default=None, repr=False)
    env: str = DEFAULT_ENCRYPTION_KEY_ENV

    def __post_init__(self) -> None:
        if self.key is not None and (
            not isinstance(self.key, str) or not self.key.strip() or "\0" in self.key
        ):
            raise ConfigurationError("encryption_key must be a non-empty string")
        if (
            not isinstance(self.env, str)
            or not self.env.strip()
            or any(char in self.env for char in ("=", "\0"))
        ):
            raise ConfigurationError("encryption_key_env must be a valid environment variable name")
