"""Describe committed edits using the old and new workspace, without logging submitted data."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from meldfabric.config.models import (
    AgentDefinition,
    BaseResource,
    DatabaseConnection,
    ModelResource,
    PublishedEndpoint,
    WorkspaceConfig,
)
from meldfabric.runtime.logging import log_event, resource_name

_AREAS = {
    "model_providers": "Provider",
    "models": "Model",
    "databases": "Database",
    "tools": "Tool",
    "mcp_servers": "MCP",
    "skill_sources": "Skill",
    "plugins": "Plugin",
    "hooks": "Hook",
    "interventions": "Intervention",
    "remote_agents": "Remote",
    "agents": "Agent",
    "orchestrations": "Orchestration",
    "endpoints": "Endpoint",
}
_BINDINGS = {
    "tool_bindings": ("tool", "tool_ref"),
    "mcp_bindings": ("MCP", "mcp_ref"),
    "plugin_bindings": ("plugin", "plugin_ref"),
    "hook_bindings": ("hook", "hook_ref"),
    "intervention_bindings": ("intervention", "intervention_ref"),
    "remote_tool_bindings": ("remote agent", "remote_agent_ref"),
    "skill_source_refs": ("skill", "skill_source_ref"),
}
_CREDENTIALS = {
    "api_key_secret_ref": "API key",
    "credential_secret_ref": "credentials",
    "database_secret_ref": "database credentials",
}
# All other fields are reported by name only. Never stringify arbitrary configuration values.
_SAFE_SETTINGS = {"temperature", "timeout_seconds", "top_p", "max_retries", "protocol"}


def _resources(config: WorkspaceConfig) -> dict[str, tuple[str, BaseResource]]:
    result = {}
    for owner, groups in (
        (config.resources, type(config.resources).model_fields),
        (config, ("agents", "orchestrations", "endpoints")),
    ):
        for group in groups:
            for item in getattr(owner, group):
                result[item.id] = (_AREAS.get(group, "Resource"), item)
    return result


def _binding_changes(
    field: str, before: list[Any], after: list[Any], names: dict[str, str]
) -> Iterator[str]:
    kind, ref = _BINDINGS[field]

    def index(items: list[Any]) -> dict[tuple[str, str], Any]:
        return {(getattr(item, ref), getattr(item, "skill_name", "")): item for item in items}

    old, new = index(before), index(after)
    if old == new:
        yield f"reordered {kind} bindings"
    for key in sorted(old.keys() | new.keys()):
        if old.get(key) == new.get(key):
            continue
        reference, skill = key
        name = names.get(reference, reference)
        if skill:
            name = f"{name}/{skill}"
        if key not in old:
            verb = "attached"
        elif key not in new:
            verb = "detached"
        elif old[key].enabled != new[key].enabled:
            verb = "enabled" if new[key].enabled else "disabled"
        else:
            verb = "updated"
        yield f'{verb} {kind} "{name}"'


def _edits(
    old: BaseResource, new: BaseResource, names: dict[str, str], secret_ids: set[str]
) -> Iterator[str]:
    changed = [
        key
        for key in type(new).model_fields
        if getattr(old, key, None) != getattr(new, key)
        or (key in _CREDENTIALS and getattr(new, key) in secret_ids)
    ]
    other = []
    for field in changed:
        before, after = getattr(old, field, None), getattr(new, field)
        if field in {"name", "display_name"}:
            continue
        if field == "enabled":
            yield "enabled" if after else "disabled"
        elif field in _CREDENTIALS:
            yield f"{'updated' if after else 'removed'} {_CREDENTIALS[field]}"
        elif field in _SAFE_SETTINGS:
            original = before if before is not None else "default"
            updated = after if after is not None else "default"
            yield f"{field} {original} → {updated}"
        elif field in _BINDINGS:
            yield from _binding_changes(field, before or [], after, names)
        elif field in {"model_ref", "target_ref"}:
            label = field.removesuffix("_ref")
            source = names.get(before, before) if before else "unset"
            target = names.get(after, after) if after else "unset"
            yield f'{label} "{source}" → "{target}"'
        elif field == "prompt":
            yield f'updated system prompt (selected "{after.selected_version}")'
        else:
            other.append(field)
    if other:
        yield "updated " + ", ".join(other)


def log_config_changes(
    previous: WorkspaceConfig, current: WorkspaceConfig, *, active: int, secret_ids: set[str]
) -> None:
    before, after = _resources(previous), _resources(current)
    resources = before | after
    names = {key: resource_name(item) for key, (_, item) in resources.items()}
    saved = current.config_generation
    reported = False
    for key, (area, item) in resources.items():
        name = names[key]
        if key not in after:
            message = f'Deleted "{name}"'
        elif key not in before:
            message = f'Created "{name}"'
            if isinstance(item, ModelResource):
                message = f'Registered "{name}" ({item.protocol or item.category})'
            elif isinstance(item, DatabaseConnection):
                message += f" ({item.engine})"
            elif isinstance(item, AgentDefinition) and item.model_ref:
                message += f' with "{names.get(item.model_ref, item.model_ref)}"'
            elif area == "Orchestration" and hasattr(item, "kind"):
                message += f" ({item.kind})"
            elif isinstance(item, PublishedEndpoint):
                message += f' → "{names.get(item.target_ref, item.target_ref)}"'
        else:
            old = before[key][1]
            if old == item and not secret_ids:
                continue
            changes = list(_edits(old, item, names, secret_ids))
            if resource_name(old) != name:
                message = f'Renamed "{resource_name(old)}" → "{name}"'
            elif old.name != item.name:
                message = f'Renamed "{old.name}" → "{item.name}"'
            elif changes:
                message = f'"{name}"'
            elif old != item:
                message = f'Updated "{name}"'
            else:
                continue
            if changes:
                message += " · " + " · ".join(changes)
        log_event(area, message, id=key, saved=saved, active=active)
        reported = True
    for field in ("workspace", "runtime", "default_database_ref"):
        if getattr(previous, field) != getattr(current, field):
            log_event(
                "Config", f"Updated {field.replace('_', ' ')} settings", saved=saved, active=active
            )
            reported = True
    if not reported:
        log_event("Config", "Configuration saved", saved=saved, active=active)
