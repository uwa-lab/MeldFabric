"""HTTP request models for the management and publication API."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, SecretStr, StringConstraints, model_validator

from meldfabric.config.models import (
    Identifier,
    ModelCapabilities,
    ModelCategory,
    ModelName,
    ModelProvider,
    ModelResource,
    RemoteAgentAuth,
    ResourceName,
)
from meldfabric.config.transfer.selection import ImportOptions

CatalogDigest = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class ConfigPatchRequest(BaseModel):
    patch: dict[str, Any] = Field(default_factory=dict)
    expected_generation: int | None = None
    expected_catalog_digest: CatalogDigest


class ConfigApplyRequest(BaseModel):
    confirmation: str | None = None
    expected_generation: int
    expected_catalog_digest: CatalogDigest


class HTTPStartupPatchRequest(BaseModel):
    patch: dict[str, Any]
    expected_revision: int = Field(ge=1)


class RuntimeSuspendRequest(BaseModel):
    confirm: bool = False


class EntityMutationRequest(BaseModel):
    resource: dict[str, Any]
    expected_generation: int | None = None
    expected_catalog_digest: CatalogDigest


class SystemDatabaseTestRequest(BaseModel):
    model_config = {"extra": "forbid"}

    target: Literal["system_db", "agent_db"]


class OutputSchemaPreviewRequest(BaseModel):
    kind: Literal["schema", "example", "python"]
    source: str = Field(min_length=1, max_length=131072)


class AgentDatabaseTestRequest(BaseModel):
    field: Literal["session_manager", "memory_manager"]
    agent_id: Identifier | None = None
    database_url: SecretStr | None = None


class ToolOverrideRequest(BaseModel):
    enabled: bool | None = None
    display_name: ResourceName | None = None
    description: str | None = None
    parameter_descriptions: dict[str, str] | None = None
    expected_generation: int | None = None
    expected_catalog_digest: CatalogDigest


class CreateEndpointKeyRequest(BaseModel):
    kind: Literal["agent_api", "remote_access"] = "agent_api"
    scopes: list[str] | None = None
    expires_at: datetime | None = None


class KeyStatusRequest(BaseModel):
    status: Literal["active", "disabled", "revoked"]


class SecretRequest(BaseModel):
    value: SecretStr
    expected_generation: int | None = None
    expected_catalog_digest: CatalogDigest


class ProviderPreviewRequest(BaseModel):
    resource: ModelProvider
    api_key: SecretStr | None = None


class ModelPreviewRequest(ProviderPreviewRequest):
    model: ModelResource


class ModelImportItem(BaseModel):
    model_name: ModelName
    category: ModelCategory
    capabilities: ModelCapabilities = Field(default_factory=ModelCapabilities)


class ModelImportRequest(BaseModel):
    models: list[ModelImportItem] = Field(min_length=1)
    expected_generation: int = Field(ge=1)
    expected_catalog_digest: CatalogDigest


class RemoteDiscoveryRequest(BaseModel):
    base_url: str = Field(min_length=1)
    credential: SecretStr | None = None
    auth: RemoteAgentAuth = Field(default_factory=RemoteAgentAuth)
    resource_id: str | None = None
    timeout_seconds: float = Field(default=60, gt=0)


class InvokeRequest(BaseModel):
    messages: list[dict[str, Any]] = Field(min_length=1)
    user_id: str | None = None
    thread_id: str = Field(min_length=1)


class PlaygroundConversationCreateRequest(BaseModel):
    endpoint_id: str = Field(min_length=1, max_length=128)


class PlaygroundRunRequest(BaseModel):
    content: str = Field(min_length=1, max_length=200_000)
    message_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$",
    )


class PlaygroundResumeRequest(BaseModel):
    interrupt_id: str = Field(min_length=1, max_length=256)
    status: Literal["resolved", "cancelled"] = "resolved"
    payload: Any = None

    @model_validator(mode="after")
    def resolved_payload_is_present(self) -> PlaygroundResumeRequest:
        if self.status == "resolved" and self.payload is None:
            raise ValueError("a resolved interrupt requires a response payload")
        return self


class SnapshotCreateRequest(BaseModel):
    confirmation: CatalogDigest
    label: str | None = Field(default=None, max_length=256)
    note: str | None = Field(default=None, max_length=4000)
    expected_generation: int | None = None


class DraftRecoveryRequest(BaseModel):
    confirm: bool = False
    expected_generation: int = Field(ge=1)
    expected_catalog_digest: CatalogDigest


class SnapshotRestoreRequest(DraftRecoveryRequest):
    confirmation: CatalogDigest
    snapshot_before: bool = True
    restore_admin: bool = False
    current_admin_key: SecretStr | None = None
    snapshot_admin_key: SecretStr | None = None


class AdminKeyUpdateRequest(BaseModel):
    confirm: bool = False
    new_key: SecretStr = Field(min_length=16, max_length=1024)


class ConfigExportRequest(BaseModel):
    selection: list[str] | None = None
    generation: int = Field(ge=1)
    admin_key: SecretStr


class ConfigImportPreview(ImportOptions):
    package: SecretStr = Field(min_length=1)
    key: SecretStr = Field(min_length=1)
    expected_generation: int = Field(ge=1)


class ConfigImportRequest(ConfigImportPreview):
    expected_catalog_digest: CatalogDigest
    snapshot_before: bool = True
    apply: bool = False
    confirmation: str | None = None


__all__ = [
    "AdminKeyUpdateRequest",
    "CatalogDigest",
    "ConfigApplyRequest",
    "ConfigExportRequest",
    "ConfigImportPreview",
    "ConfigImportRequest",
    "ConfigPatchRequest",
    "CreateEndpointKeyRequest",
    "EntityMutationRequest",
    "InvokeRequest",
    "KeyStatusRequest",
    "ModelPreviewRequest",
    "PlaygroundConversationCreateRequest",
    "PlaygroundResumeRequest",
    "PlaygroundRunRequest",
    "ProviderPreviewRequest",
    "RemoteDiscoveryRequest",
    "RuntimeSuspendRequest",
    "SecretRequest",
    "SnapshotCreateRequest",
    "SnapshotRestoreRequest",
    "ToolOverrideRequest",
]
