"""Shared encryption settings for workspace configuration."""

from __future__ import annotations

from dataclasses import dataclass, field

from meldfabric.errors import ConfigurationError

DATABASE_SECRET_KIND = "database_connection"
DEFAULT_ENCRYPTION_KEY_ENV = "MELDFABRIC_MASTER_KEY"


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
