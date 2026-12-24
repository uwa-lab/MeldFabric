"""Declared resource edges. Local graph IDs, registration IDs and user JSON are opaque."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from meldfabric.config.models import ResourcesConfig, WorkspaceConfig

BINDINGS = {
    "tool_bindings": "tool_ref",
    "mcp_bindings": "mcp_ref",
    "remote_tool_bindings": "remote_agent_ref",
    "plugin_bindings": "plugin_ref",
    "hook_bindings": "hook_ref",
    "intervention_bindings": "intervention_ref",
}


def resource_groups(config: WorkspaceConfig) -> dict[str, list[Any]]:
    return {
        "agents": config.agents,
        "orchestrations": config.orchestrations,
        "endpoints": config.endpoints,
        **{key: getattr(config.resources, key) for key in ResourcesConfig.model_fields},
    }


def document_groups(document: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    return {key: document[key] for key in ("agents", "orchestrations", "endpoints")} | document[
        "resources"
    ]


@dataclass(frozen=True)
class Reference:
    owner: dict[str, Any]
    field: str
    index: int | None = None

    @property
    def target(self) -> str:
        value = self.owner[self.field]
        return value if self.index is None else value[self.index]

    def replace(self, target: str) -> None:
        if self.index is None:
            self.owner[self.field] = target
        else:
            self.owner[self.field][self.index] = target


def references(group: str, item: dict[str, Any]) -> Iterator[Reference]:
    if group == "models":
        yield Reference(item, "provider_ref")
    if group == "endpoints":
        yield Reference(item, "target_ref")
    if group == "plugins" and item["kind"] == "context_offloader":
        yield Reference(item, "database_ref")
    if group == "interventions":
        for index in range(len(item.get("tool_refs", []))):
            yield Reference(item, "tool_refs", index)
    if group in ("agents", "orchestrations"):
        for field in ("memory_manager", "session_manager"):
            if storage := item.get(field):
                yield Reference(storage, "database_ref")
    if group == "agents":
        if item.get("model_ref"):
            yield Reference(item, "model_ref")
        for collection, field in BINDINGS.items():
            for binding in item[collection]:
                yield Reference(binding, field)
        for skill in item["skill_source_refs"]:
            yield Reference(skill, "skill_source_ref")
    if group == "orchestrations":
        for key in ("coordinator_ref", "entry_agent_ref"):
            if item.get(key):
                yield Reference(item, key)
        for index in range(len(item.get("agent_refs", []))):
            yield Reference(item, "agent_refs", index)
        for key in ("members", "tasks"):
            for member in item.get(key, []):
                yield Reference(member, "agent_ref")
        for node in item.get("nodes", []):
            yield Reference(node, "target_ref")


def dependencies(document: dict[str, Any]) -> dict[str, set[str]]:
    return {
        item["id"]: {ref.target for ref in references(group, item)}
        for group, items in document_groups(document).items()
        for item in items
    }


def reachable(
    edges: dict[str, set[str]], roots: set[str], *, stop: set[str] | None = None
) -> set[str]:
    """Do not bring dependencies of a resource resolved to an existing local one."""
    selected: set[str] = set()
    pending = list(roots)
    while pending:
        key = pending.pop()
        if key not in edges or key in selected:
            continue
        selected.add(key)
        if not stop or key not in stop:
            pending.extend(edges[key])
    return selected
