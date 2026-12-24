"""Default configuration factory."""

from __future__ import annotations

import uuid

from meldfabric.config.models import WorkspaceConfig, WorkspaceInfo


def create_default_config() -> WorkspaceConfig:
    """Create a minimal, management-ready workspace with no inference model."""

    return WorkspaceConfig(
        workspace=WorkspaceInfo(
            id=f"ws_{uuid.uuid4().hex}",
            name="MeldFabric",
        ),
    )
