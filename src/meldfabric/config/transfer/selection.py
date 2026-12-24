"""Selection is always resolved against the immutable source version."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from meldfabric.config.models import WorkspaceConfig
from meldfabric.config.references import dependencies, document_groups, reachable
from meldfabric.errors import ConfigurationError

SETTINGS = "@workspace"


class Resolution(BaseModel):
    action: Literal["keep", "replace", "copy"]
    target_id: str
    name: str | None = Field(default=None, max_length=128)


class ImportOptions(BaseModel):
    strategy: Literal["merge", "replace"] = "merge"
    base_generation: int | None = Field(default=None, ge=1)
    selection: list[str] | None = None
    resolutions: dict[str, Resolution] = Field(default_factory=dict)


class Selection:
    def __init__(
        self, config: WorkspaceConfig, selection: list[str] | None, *, settings: bool = True
    ):
        self.document = config.model_dump(mode="json")
        self.edges = dependencies(self.document)
        available = set(self.edges)
        if settings:
            available.add(SETTINGS)
        self.roots = available if selection is None else set(selection)
        if not self.roots or self.roots - available:
            raise ConfigurationError("Select at least one item from the source configuration")
        self.settings = SETTINGS in self.roots

    def ids(self, reused: set[str] | None = None) -> set[str]:
        return reachable(self.edges, self.roots, stop=reused)

    def filtered(self) -> dict[str, Any]:
        ids = self.ids()
        for items in document_groups(self.document).values():
            items[:] = [item for item in items if item["id"] in ids]
        return self.document
