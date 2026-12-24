"""Build a candidate version from a selection. Only incoming references can be rewritten."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from graphlib import TopologicalSorter

from pydantic import ValidationError

from meldfabric.config.models import WorkspaceConfig
from meldfabric.config.references import (
    BINDINGS,
    dependencies,
    document_groups,
    references,
    resource_groups,
)
from meldfabric.config.transfer.conflicts import (
    Row,
    affected,
    describe_conflict,
    differences,
    label,
)
from meldfabric.config.transfer.package import PackageContents
from meldfabric.config.transfer.selection import SETTINGS, ImportOptions, Selection
from meldfabric.domain.names import model_name
from meldfabric.errors import ConfigurationError, format_error_message


@dataclass
class Plan:
    candidate: WorkspaceConfig | None
    imported: set[str]
    conflicts: list[Row]
    reused: list[str]
    selected: list[str]
    issues: list[str]
    outcomes: dict[str, Row] = field(default_factory=dict)


def _index(document: Row) -> dict[str, tuple[str, Row]]:
    return {
        row["id"]: (group, row) for group, rows in document_groups(document).items() for row in rows
    }


def _settings(document: Row) -> Row:
    return {**document["workspace"], **document["runtime"], "id": SETTINGS}


def _bindings(agent: Row):
    for key in BINDINGS:
        yield from agent[key]


def _name(group: str, name: str) -> str:
    if not name.strip():
        raise ConfigurationError("Enter a non-empty resource name")
    if group in ("model_providers", "databases", "skill_sources"):
        return name.strip()
    return model_name(name)


def _fresh_id(prefix: str, source_id: str, used: set[str]) -> str:
    # Preview and execution allocate the same IDs independently, even across workers.
    counter = 0
    while True:
        token = uuid.uuid5(uuid.NAMESPACE_URL, f"meldfabric/{prefix}/{source_id}/{counter}")
        candidate = f"{prefix}_{token.hex}"
        if candidate not in used:
            used.add(candidate)
            return candidate
        counter += 1


def build_plan(
    source: PackageContents,
    base: WorkspaceConfig,
    options: ImportOptions,
    local_credentials: dict[str, str],
    *,
    latest_generation: int | None = None,
) -> Plan:
    selection = Selection(source.config, options.selection, settings=source.settings)
    allocation = f"{base.workspace.id}/{latest_generation or base.config_generation}"
    incoming = _index(selection.document)
    result = base.model_dump(mode="json")
    if options.strategy == "replace":
        for rows in document_groups(result).values():
            rows.clear()
    local = _index(result)
    edges = dependencies(result)
    owners = {key: label(row) for key, (_, row) in local.items()}
    names = {(group, row["name"]): row for group, row in local.values()}
    resolved_names = owners.copy()
    by_binding = {b["id"]: a["id"] for a in result["agents"] for b in _bindings(a)}
    used = set(local) | set(by_binding) | set(incoming)
    used.update(b["id"] for a in selection.document["agents"] for b in _bindings(a))
    mapped: dict[str, str] = {}
    conflicts: dict[str, Row] = {}
    reused: set[str] = set()
    resolved: set[str] = set()
    issues: dict[str, str] = {}
    planned: dict[str, tuple[str, Row]] = {}
    roots = selection.ids()
    order = TopologicalSorter(
        {key: sorted(targets & roots) for key, targets in selection.edges.items() if key in roots}
    )
    for key in order.static_order():
        group, row = incoming[key]
        for ref in references(group, row):
            if ref.target in mapped:
                ref.replace(mapped[ref.target])
        if group == "models":
            provider = row["provider_ref"]
            provider_row = planned[provider][1] if provider in planned else local[provider][1]
            row["name"] = row["display_name"] = f"{provider_row['name']}/{row['model_name']}"
        local_group, same_id = local.get(key, ("", None))
        wrong_kind = (same_id is not None and local_group != group) or key in by_binding
        if wrong_kind and group == "tools":
            issues[key] = "A tool registration ID is already used by another local resource."
            continue
        same_name = names.get((group, row["name"]))
        target = same_name if wrong_kind else same_id or same_name
        dest = key
        duplicate = wrong_kind
        if target is not None:
            changes = differences(group, target, row, local_credentials, source.credentials)
            if not changes and target["id"] == key:
                mapped[key] = key
                reused.add(key)
                continue
            conflict = describe_conflict(
                group,
                target,
                row,
                changes,
                name_taken=same_name is not None,
                local_names=owners,
                incoming_names=resolved_names,
                dependents=sorted(owners[i] for i in affected(edges, {target["id"]})),
            )
            conflicts[key] = conflict
            choice = options.resolutions.get(key)
            if (
                not choice
                or choice.target_id != target["id"]
                or choice.action not in conflict["actions"]
            ):
                mapped[key] = target["id"]
                continue
            resolved.add(key)
            if choice.action == "keep":
                mapped[key] = target["id"]
                reused.add(key)
                continue
            if choice.action == "replace":
                dest = target["id"]
                duplicate = False
            else:
                duplicate = key in local or key in by_binding
            if choice.name is not None:
                if not conflict["rename"]:
                    issues[key] = "This resource cannot be renamed."
                else:
                    row["name"] = _name(group, choice.name)
                    row["display_name"] = choice.name.strip()
            collision = names.get((group, row["name"]))
            if collision and (duplicate or collision["id"] != dest):
                issues[key] = "The new resource name is already in use."
        if duplicate:
            dest = _fresh_id("res", f"{allocation}/{key}", used)
        if group == "agents":
            for binding in _bindings(row):
                identity = binding["id"]
                if duplicate or identity in local or by_binding.get(identity, dest) != dest:
                    binding["id"] = _fresh_id("bind", f"{allocation}/{identity}", used)
        mapped[key] = row["id"] = dest
        planned[dest] = (group, row)
        resolved_names[dest] = label(row)

    selected = selection.ids(reused & resolved)
    if selection.settings:
        roots.add(SETTINGS)
        selected.add(SETTINGS)
        mapped[SETTINGS] = SETTINGS
        local_settings, settings = _settings(result), _settings(selection.document)
        apply_settings = options.strategy == "replace" or settings != local_settings
        if options.strategy == "merge" and apply_settings:
            changes = differences(SETTINGS, local_settings, settings, {}, {})
            conflicts[SETTINGS] = describe_conflict(
                SETTINGS,
                local_settings,
                settings,
                changes,
                name_taken=False,
                dependents=[],
            )
            decision = options.resolutions.get(SETTINGS)
            if (
                decision
                and decision.target_id == SETTINGS
                and decision.action in ("keep", "replace")
            ):
                resolved.add(SETTINGS)
                apply_settings = decision.action == "replace"
        if apply_settings:
            result["workspace"] = selection.document["workspace"]
            result["runtime"] = selection.document["runtime"]
        else:
            reused.add(SETTINGS)

    pending = [c for k, c in conflicts.items() if k in selected]
    errors = [msg for k, msg in issues.items() if k in selected]
    plan = Plan(None, set(), pending, sorted(reused & selected), sorted(selected), errors)
    if errors or (conflicts.keys() & selected) - resolved:
        return plan
    groups = document_groups(result)
    claimed: set[str] = set()
    for key in incoming:
        if key not in selected:
            continue
        dest = mapped[key]
        if dest in claimed:
            plan.issues.append(
                "Two imported resources resolve to the same local ID. Keep separate copies."
            )
            return plan
        claimed.add(dest)
        if key in reused:
            continue
        group, row = planned[dest]
        if dest in local:
            previous = local[dest][1]
            groups[group][groups[group].index(previous)] = row
        else:
            groups[group].append(row)
        plan.imported.add(dest)
    try:
        plan.candidate = WorkspaceConfig.model_validate(result)
    except ValidationError as exc:
        plan.issues.append(
            format_error_message(
                "Invalid merged configuration", {"errors": exc.errors(include_url=False)}
            )
        )
        return plan

    # Report the actual decisions after dependency pruning and name normalization.
    # An item reused from an older base may still differ from the latest version.
    names_by_id = {
        item.id: item.display_name or item.name
        for items in resource_groups(plan.candidate).values()
        for item in items
    }
    names_by_id[SETTINGS] = plan.candidate.workspace.name
    for key in sorted(roots):
        if key not in selected:
            plan.outcomes[key] = {"action": "skipped"}
            continue
        dest = mapped[key]
        if key in resolved:
            action: str = options.resolutions[key].action
        elif key in reused:
            action = "reuse"
        elif options.strategy == "replace":
            action = "import"
        elif dest != key:
            action = "remap"
        else:
            action = "add"
        plan.outcomes[key] = {
            "action": action,
            "target_id": dest,
            "target_name": names_by_id[dest],
        }
    return plan
