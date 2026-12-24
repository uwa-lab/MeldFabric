"""Compare a proposed publication with the live endpoints and local grants."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from meldfabric.config.models import WorkspaceConfig
from meldfabric.errors import ConfigurationConflictError
from meldfabric.storage.schema import SecretRecord


def target_names(config: WorkspaceConfig) -> dict[str, str]:
    return {
        item.id: item.display_name or item.name for item in [*config.agents, *config.orchestrations]
    }


def endpoint_impact(
    session: Session, active: WorkspaceConfig, candidate: WorkspaceConfig
) -> dict[str, Any]:
    old = {item.id: item for item in active.endpoints}
    new = {item.id: item for item in candidate.endpoints}
    previous_names = target_names(active)
    next_names = target_names(candidate)
    grants: dict[str, list[str]] = defaultdict(list)
    for endpoint_id, key_id in session.execute(
        select(SecretRecord.agent_id, SecretRecord.id)
        .where(
            SecretRecord.key_hash.is_not(None),
            SecretRecord.agent_id.is_not(None),
            SecretRecord.status != "revoked",
        )
        .order_by(SecretRecord.id)
    ):
        grants[endpoint_id].append(key_id)

    # A key can be issued for a draft endpoint before its first publication.
    removed = [
        {
            "id": ref,
            "name": (old[ref].display_name or old[ref].name) if ref in old else ref,
            "keys": len(grants.get(ref, ())),
        }
        for ref in sorted((old.keys() | grants.keys()) - new.keys())
    ]
    changed = [
        {
            "id": ref,
            "name": new[ref].display_name or new[ref].name,
            "before": previous_names[old[ref].target_ref],
            "after": next_names[new[ref].target_ref],
            "before_id": old[ref].target_ref,
            "after_id": new[ref].target_ref,
            "keys": len(grants.get(ref, ())),
        }
        for ref in sorted(old.keys() & new.keys())
        if (old[ref].target_type, old[ref].target_ref)
        != (new[ref].target_type, new[ref].target_ref)
    ]
    confirmation = None
    if removed or changed:
        affected = {item["id"]: grants.get(str(item["id"]), []) for item in removed + changed}
        fingerprint = json.dumps(
            [active.config_generation, removed, changed, affected], sort_keys=True
        )
        confirmation = hashlib.sha256(fingerprint.encode()).hexdigest()
    return {
        "added": len(new.keys() - old.keys()),
        "retained": len(new.keys() & old.keys()),
        "retained_keys": sum(len(grants.get(ref, ())) for ref in new),
        "removed": removed,
        "changed": changed,
        "confirmation": confirmation,
    }


def confirm_impact(impact: dict[str, Any], confirmation: str | None) -> None:
    if impact["confirmation"] != confirmation:
        raise ConfigurationConflictError(
            "Review the affected endpoints and keys before applying the update.",
            details={"impact": impact},
        )


def publish_endpoint_changes(
    session: Session, active: WorkspaceConfig, candidate: WorkspaceConfig, confirmation: str | None
) -> None:
    impact = endpoint_impact(session, active, candidate)
    confirm_impact(impact, confirmation)
    if impact["removed"]:
        session.execute(
            update(SecretRecord)
            .where(
                SecretRecord.agent_id.in_([item["id"] for item in impact["removed"]]),
                SecretRecord.key_hash.is_not(None),
                SecretRecord.status != "revoked",
            )
            .values(status="revoked", revoked_by_publication=True)
        )
