"""Shared encryption settings for workspace configuration."""

from __future__ import annotations

from pathlib import Path

from meldfabric.security.crypto import SecretCipher

DATABASE_SECRET_KIND = "database_connection"


def workspace_secret_cipher(state_dir: Path, workspace_id: str) -> SecretCipher:
    return SecretCipher.from_environment(
        "MELDFABRIC_MASTER_KEY", default_path=state_dir / "keys" / f"{workspace_id}.key"
    )
