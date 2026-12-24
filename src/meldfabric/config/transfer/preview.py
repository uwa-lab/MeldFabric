"""Safe labels and dependency IDs for configuration selectors."""

from typing import Any

from meldfabric.config.models import WorkspaceConfig
from meldfabric.config.publication import target_names
from meldfabric.config.references import dependencies, resource_groups
from meldfabric.config.transfer.conflicts import differences


def configuration_summary(config: WorkspaceConfig, *, settings: bool = True) -> dict[str, Any]:
    """Allow-list labels only. Do not expose prompts, paths, URLs or arbitrary parameters."""
    targets = target_names(config)
    edges = dependencies(config.model_dump(mode="json"))

    def describe(group: str, item: Any) -> dict[str, Any]:
        detail = ""
        if group == "endpoints":
            detail = f"{targets[item.target_ref]} · {', '.join(item.protocols)}"
        elif group == "orchestrations":
            detail = item.kind
        elif group == "databases":
            detail = item.engine.value
        return {
            "id": item.id,
            "dependencies": sorted(edges[item.id]),
            "name": item.display_name or item.name,
            "enabled": item.enabled,
            "detail": detail,
        }

    return {
        "workspace": config.workspace.name,
        "settings": settings,
        "generation": config.config_generation,
        "groups": {
            group: [describe(group, item) for item in items]
            for group, items in resource_groups(config).items()
            if items
        },
    }


def changes_since(
    previous: WorkspaceConfig,
    candidate: WorkspaceConfig,
    imported: set[str],
    previous_values: dict[str, str],
    base_values: dict[str, str],
    incoming_values: dict[str, str],
) -> dict[str, list[dict[str, str]]]:
    old, new = resource_groups(previous), resource_groups(candidate)
    result: dict[str, list[dict[str, str]]] = {"added": [], "updated": [], "removed": []}
    for group, items in new.items():
        previous_by_id = {item.id: item for item in old[group]}
        for row in items:
            local = previous_by_id.pop(row.id, None)
            if local is not None and not differences(
                group,
                local.model_dump(mode="json"),
                row.model_dump(mode="json"),
                previous_values,
                incoming_values if row.id in imported else base_values,
            ):
                continue
            action = "added" if local is None else "updated"
            result[action].append(
                {"id": row.id, "name": row.display_name or row.name, "group": group}
            )
        result["removed"].extend(
            {"id": row.id, "name": row.display_name or row.name, "group": group}
            for row in previous_by_id.values()
        )
    if candidate.workspace != previous.workspace or candidate.runtime != previous.runtime:
        result["updated"].append(
            {"id": "@workspace", "name": candidate.workspace.name, "group": "workspace"}
        )
    return result
