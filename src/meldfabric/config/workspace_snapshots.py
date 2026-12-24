"""Workspace state captured alongside an immutable published configuration."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, defer

from meldfabric._version import __version__
from meldfabric.config.documents import credential_bindings
from meldfabric.config.http_startup import HTTPStartupSettings
from meldfabric.config.models import WorkspaceConfig
from meldfabric.config.schema import (
    ControlAdminCredential,
    ControlConfigSnapshot,
    ControlGenerationSecretRef,
    ControlHTTPStartupSettings,
)
from meldfabric.config.sql_types import utc_now
from meldfabric.config.transfer import configuration_summary, resource_groups
from meldfabric.errors import ConfigurationConflictError, ConfigurationError
from meldfabric.security import verify_inbound_key
from meldfabric.storage.schema import SecretRecord


@dataclass(frozen=True, slots=True)
class RestoreOptions:
    snapshot_before: bool = True
    current_admin_key: str | None = field(default=None, repr=False)
    snapshot_admin_key: str | None = field(default=None, repr=False)


def _resource_changes(
    session: Session, active: WorkspaceConfig, target: WorkspaceConfig
) -> dict[str, Any]:
    def credentials(config: WorkspaceConfig) -> dict[str, int | None]:
        pins = dict(
            session.execute(
                select(
                    ControlGenerationSecretRef.secret_id, ControlGenerationSecretRef.secret_version
                ).filter_by(workspace_id=config.workspace.id, generation=config.config_generation)
            )
            .tuples()
            .all()
        )
        return {item.id: pins.get(ref) for item, _, _, ref in credential_bindings(config)}

    old_groups = resource_groups(active)
    old_pins, new_pins = credentials(active), credentials(target)
    result = {}
    for group, items in resource_groups(target).items():
        old = {item.id: item for item in old_groups[group]}
        new = {item.id: item for item in items}
        changes: dict[str, list[str]] = {"added": [], "removed": [], "changed": []}
        for key in sorted(old.keys() | new.keys()):
            if key not in old:
                action = "added"
            elif key not in new:
                action = "removed"
            elif old[key] != new[key] or old_pins.get(key) != new_pins.get(key):
                action = "changed"
            else:
                continue
            item = new.get(key) or old[key]
            changes[action].append(item.display_name or item.name)
        if any(changes.values()):
            result[group] = changes
    return result


class SnapshotContext:
    """Read the same workspace state for preview, capture and transactional restore."""

    def __init__(self, session: Session, active: WorkspaceConfig, latest: int):
        self.active = active
        self.latest = latest
        self.admin = session.get(ControlAdminCredential, active.workspace.id)
        self.http = session.get(ControlHTTPStartupSettings, active.workspace.id)
        self.http_values = (
            HTTPStartupSettings.model_validate(self.http, from_attributes=True).model_dump()
            if self.http
            else None
        )
        self.keys = {
            row.id: row
            for row in session.scalars(
                select(SecretRecord)
                .options(defer(SecretRecord.key_hash), defer(SecretRecord.encrypted_value))
                .where(SecretRecord.key_hash.is_not(None), SecretRecord.agent_id.is_not(None))
                .order_by(SecretRecord.id)
            )
        }
        now = utc_now()
        self.expired = {
            key.id for key in self.keys.values() if key.expires_at and key.expires_at <= now
        }

    def confirmation(self, version: int | None) -> str:
        # Usage timestamps are deliberately absent: traffic must not invalidate a preview.
        state = [
            version,
            self.active.config_generation,
            self.latest,
            self.admin.rotation_counter if self.admin else None,
            self.http.revision if self.http else None,
            [
                (k.id, k.status, k.revoked_by_publication, k.id in self.expired)
                for k in self.keys.values()
            ],
        ]
        return hashlib.sha256(json.dumps(state).encode()).hexdigest()

    def check(self, version: int | None, confirmation: str | None) -> None:
        if confirmation is not None and confirmation != self.confirmation(version):
            raise ConfigurationConflictError(
                "Workspace settings or access keys changed. Review the snapshot again."
            )

    def capture(self) -> dict[str, Any]:
        endpoints = {endpoint.id for endpoint in self.active.endpoints}
        return {
            "version": __version__,
            "http": self.http_values,
            "admin_hash": self.admin.key_hash if self.admin else None,
            # Key identity, endpoint, scopes and absolute expiry are immutable. Never copy
            # bearer values or key hashes. Manual revocation remains authoritative.
            "grants": {
                key.id: key.status
                for key in self.keys.values()
                if key.agent_id in endpoints
                and key.status != "revoked"
                and key.id not in self.expired
            },
        }

    def _plan(self, target: WorkspaceConfig, saved: dict[str, Any] | None) -> dict[str, str]:
        """Map each affected key to the state shown in the preview and applied on restore."""
        endpoints = {item.id for item in target.endpoints}
        grants = saved["grants"] if saved else {}
        actions = {}
        for key in self.keys.values():
            if key.status == "revoked" and not key.revoked_by_publication:
                if key.id in grants:
                    actions[key.id] = "revoked"
            elif key.id in self.expired:
                if key.id in grants:
                    actions[key.id] = "expired"
            elif key.agent_id not in endpoints:
                if key.status != "revoked":
                    actions[key.id] = "detach"
            elif saved is not None:
                state = grants.get(key.id)
                if state == "active" and key.status != "active":
                    actions[key.id] = "enable"
                elif (state != "active" and key.status == "active") or (
                    state == "disabled" and key.revoked_by_publication
                ):
                    actions[key.id] = "disable"
        return actions

    def preview(
        self, session: Session, target: WorkspaceConfig, snapshot: ControlConfigSnapshot | None
    ) -> dict[str, Any]:
        saved = snapshot.system_state if snapshot else self.capture()
        settings = saved or {}
        names = {
            item.id: item.display_name or item.name
            for item in [*self.active.endpoints, *target.endpoints]
        }

        def describe(key: SecretRecord) -> dict[str, Any]:
            return {
                "endpoint": names.get(key.agent_id or "", key.agent_id),
                "prefix": key.key_prefix,
                "kind": key.kind,
                "scopes": key.scopes,
                "expires_at": key.expires_at,
            }

        result = {
            "summary": configuration_summary(target),
            "active_generation": self.active.config_generation,
            "latest_generation": self.latest,
            "confirmation": self.confirmation(snapshot.version if snapshot else None),
            "legacy": saved is None,
            "version": settings.get("version"),
            "http": settings.get("http"),
            "has_admin": bool(settings.get("admin_hash")),
            "grants": [
                {**describe(self.keys[key_id]), "status": status}
                for key_id, status in settings.get("grants", {}).items()
                if key_id in self.keys
            ],
        }
        if snapshot:
            result["impact"] = {
                "resources": _resource_changes(session, self.active, target),
                "keys": [
                    {**describe(self.keys[key]), "action": action}
                    for key, action in self._plan(target, saved).items()
                ],
                "http_changed": bool(saved and saved["http"] != self.http_values),
                "admin_changed": bool(
                    saved
                    and self.admin
                    and saved["admin_hash"]
                    and saved["admin_hash"] != self.admin.key_hash
                ),
                "workspace_changed": self.active.workspace != target.workspace,
                "runtime_changed": self.active.runtime != target.runtime,
            }
        return result

    def restore(
        self, target: WorkspaceConfig, saved: dict[str, Any] | None, options: RestoreOptions
    ) -> None:
        if options.snapshot_admin_key is not None:
            if not (
                self.admin
                and saved
                and saved["admin_hash"]
                and options.current_admin_key
                and verify_inbound_key(options.current_admin_key, self.admin.key_hash)
                and verify_inbound_key(options.snapshot_admin_key, saved["admin_hash"])
            ):
                raise ConfigurationError("Current or snapshot administrator key is incorrect.")
            self.admin.key_hash = saved["admin_hash"]
            self.admin.rotation_counter += 1

        if self.http and saved and saved["http"]:
            values = HTTPStartupSettings.model_validate(saved["http"])
            if values != HTTPStartupSettings.model_validate(self.http, from_attributes=True):
                for name, value in values.model_dump().items():
                    setattr(self.http, name, value)
                self.http.revision += 1

        for key_id, action in self._plan(target, saved).items():
            key = self.keys[key_id]
            if action in {"expired", "revoked"}:
                continue
            key.status = {"enable": "active", "disable": "disabled", "detach": "revoked"}[action]
            key.revoked_by_publication = action == "detach"
