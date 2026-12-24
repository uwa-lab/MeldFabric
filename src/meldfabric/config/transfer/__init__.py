"""Transfer API. Import previews and commits use the same stateless plan."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from meldfabric.config.documents import credential_bindings
from meldfabric.config.models import WorkspaceConfig
from meldfabric.config.references import dependencies, resource_groups
from meldfabric.config.transfer.conflicts import affected
from meldfabric.config.transfer.merge import build_plan
from meldfabric.config.transfer.package import (
    ImportedConfig,
    export_package,
    read_credentials,
    read_package,
)
from meldfabric.config.transfer.preview import changes_since, configuration_summary
from meldfabric.config.transfer.selection import ImportOptions
from meldfabric.errors import ConfigurationConflictError, ConfigurationError
from meldfabric.security.crypto import SecretCipher

if TYPE_CHECKING:
    from meldfabric.config.repository import ConfigRepository

__all__ = [
    "ImportedConfig",
    "configuration_summary",
    "export_package",
    "plan_import",
    "resource_groups",
]


def plan_import(
    repository: ConfigRepository,
    cipher: SecretCipher,
    content: str,
    key: str,
    expected_generation: int,
    options: ImportOptions,
) -> tuple[dict[str, Any], ImportedConfig | None]:
    state = repository.generation_state()
    if state.latest_generation != expected_generation:
        raise ConfigurationConflictError("Configuration changed. Refresh and try again.")
    source = read_package(content, key, state.workspace_id)
    merge = options.strategy == "merge"
    number = (options.base_generation or expected_generation) if merge else expected_generation
    if number > expected_generation:
        raise ConfigurationError("The selected base version does not exist")
    latest = repository.load_generation(state.workspace_id, expected_generation)
    base = (
        latest
        if number == expected_generation
        else repository.load_generation(state.workspace_id, number)
    )
    credentials = read_credentials(repository, base, cipher) if merge else {}
    plan = build_plan(source, base, options, credentials, latest_generation=expected_generation)
    preview: dict[str, Any] = {
        "summary": configuration_summary(source.config, settings=source.settings),
        "version": source.version,
        "exported_at": source.exported_at,
        "has_draft": state.active_generation != expected_generation,
        "base_generation": number if merge else None,
        "conflicts": plan.conflicts,
        "issues": plan.issues,
        "selected": plan.selected,
        "reused": plan.reused,
        "outcomes": plan.outcomes,
        "ready": plan.candidate is not None,
    }
    if not plan.candidate:
        return preview, None
    candidate = plan.candidate
    # Compare by credential content before generating new local IDs for selected imports.
    credential_owners = {item.id for item, _, _, _ in credential_bindings(candidate)}

    def changes(previous: WorkspaceConfig):
        values = (
            credentials
            if merge and previous.config_generation == number
            else read_credentials(repository, previous, cipher, candidates=credential_owners)
        )
        return changes_since(
            previous, candidate, plan.imported, values, credentials, source.credentials
        )

    preview["changes"] = changes(latest)
    active = (
        latest
        if state.active_generation == expected_generation
        else repository.load_generation(state.workspace_id, state.active_generation)
    )
    delta = preview["changes"] if active is latest else changes(active)
    active_ids = {e.id for e in active.endpoints}
    changed = {item["id"] for item in delta["updated"] if item["group"] != "endpoints"}
    indirect = affected(dependencies(candidate.model_dump(mode="json")), changed)
    impact = repository.publication_impact(
        expected_generation=expected_generation, candidate=candidate
    )
    impact["indirect"] = [
        item.display_name or item.name
        for item in candidate.endpoints
        if item.id in indirect and item.id in active_ids
    ]
    preview["impact"] = impact
    return preview, source.prepare(candidate, plan.imported, cipher, number if merge else None)
