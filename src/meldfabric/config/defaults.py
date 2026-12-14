"""Default configuration factory."""

from __future__ import annotations

import uuid

from meldfabric.config.models import (
    DEFAULT_DATABASE_REF,
    DatabaseConnection,
    ResourcesConfig,
    WorkspaceConfig,
    WorkspaceInfo,
)
from meldfabric.domain import DatabaseEngine


def create_default_config() -> WorkspaceConfig:
    """Create a minimal, management-ready workspace with no inference model."""

    return WorkspaceConfig(
        workspace=WorkspaceInfo(
            id=f"ws_{uuid.uuid4().hex}",
            name="MeldFabric",
        ),
        resources=ResourcesConfig(
            databases=[
                DatabaseConnection(
                    id=DEFAULT_DATABASE_REF,
                    name="default_agent_database",
                    display_name="默认 Agent 存储库",
                    engine=DatabaseEngine.SQLITE,
                    use_agent_database=True,
                )
            ]
        ),
    )
