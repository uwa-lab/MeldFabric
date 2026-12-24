"""Compare resource configuration without exposing credential values to the client."""

from __future__ import annotations

from typing import Any

from meldfabric.config.documents import CREDENTIAL_FIELDS
from meldfabric.config.references import BINDINGS, reachable, references
from meldfabric.config.transfer.selection import SETTINGS

Row = dict[str, Any]


def label(row: Row) -> str:
    return row.get("display_name") or row["name"]


def differences(
    group: str,
    local: Row,
    incoming: Row,
    local_credentials: dict[str, str],
    incoming_credentials: dict[str, str],
) -> list[str]:
    ignored = {"id", "python_path", "registration_digest"}
    changes = []
    if group in CREDENTIAL_FIELDS:
        key = CREDENTIAL_FIELDS[group][0]
        ignored.add(key)
        if local_credentials.get(local.get(key) or "") != incoming_credentials.get(
            incoming.get(key) or ""
        ):
            changes.append("credentials")
    for field in sorted((local.keys() | incoming.keys()) - ignored):
        if local.get(field) != incoming.get(field):
            changes.append(field)
    return changes


def affected(edges: dict[str, set[str]], changed: set[str]) -> set[str]:
    reverse: dict[str, set[str]] = {key: set() for key in edges}
    for key, targets in edges.items():
        for target in targets:
            if target in reverse:
                reverse[target].add(key)
    return reachable(reverse, changed) - changed


def describe_conflict(
    group: str,
    local: Row,
    incoming: Row,
    changes: list[str],
    *,
    name_taken: bool,
    local_names: dict[str, str] | None = None,
    incoming_names: dict[str, str] | None = None,
    dependents: list[str],
) -> Row:
    same_id = local["id"] == incoming["id"]
    actions = ["keep", "replace"]
    if group == "tools":
        if not same_id:
            # A different registered function cannot be substituted by name.
            actions = []
        elif name_taken and local["name"] != incoming["name"]:
            actions = ["keep"]
    elif group == "models":
        if not name_taken:
            actions.append("copy")
        elif local["name"] != incoming["name"]:
            actions = ["keep"]
    elif group != SETTINGS:
        actions.append("copy")
    # Never include arbitrary JSON, prompts, paths, headers, URLs or secret IDs in previews.
    safe = (
        "name",
        "enabled",
        "kind",
        "model_name",
        "protocol",
        "category",
        "timeout_seconds",
        "temperature",
        "engine",
        "timezone",
        "maintenance_interval_seconds",
    )

    def describe(row: Row, names: dict[str, str] | None) -> Row:
        values: Row = {k: row.get(k) for k in safe if k in changes}
        targets: dict[str, list[str]] = {}
        if names is not None:
            for ref in references(group, row):
                if (
                    ref.field in changes
                    or any(BINDINGS.get(field) == ref.field for field in changes)
                    or (ref.field == "agent_ref" and ("members" in changes or "tasks" in changes))
                ):
                    targets.setdefault(ref.field, []).append(names.get(ref.target, ref.target))
            values.update(targets)
            if "prompt" in changes:
                values["prompt"] = row["prompt"]["selected_version"]
            if "protocols" in changes:
                values["protocols"] = row["protocols"]

        return {
            "id": row["id"],
            "name": label(row),
            "values": values,
        }

    return {
        "id": incoming["id"],
        "group": group,
        "local": describe(local, local_names),
        "incoming": describe(incoming, incoming_names),
        "reason": "identity_and_name"
        if same_id and name_taken and local["name"] != incoming["name"]
        else "identity"
        if same_id
        else "name",
        "changes": changes,
        "actions": actions,
        "rename": group not in ("models", "tools", SETTINGS),
        "name_taken": name_taken,
        "dependents": dependents,
    }
