"""Authorization shared by the published protocol entry points."""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from fastapi import HTTPException

if TYPE_CHECKING:
    from meldfabric.app import AgentKit
    from meldfabric.config.models import PublishedEndpoint
    from meldfabric.storage.secrets import VerifiedInboundKey


@dataclass(frozen=True, slots=True)
class PublishedAccess:
    key: VerifiedInboundKey
    endpoint: PublishedEndpoint


a2a_access: ContextVar[PublishedAccess] = ContextVar("meldfabric_a2a_access")


async def authorize_published_endpoint(
    agent_kit: AgentKit,
    authorization: str | None,
    *,
    scope: str,
    protocol: Literal["a2a", "rest", "ag_ui", "execution"],
    endpoint_id: str | None = None,
) -> PublishedAccess:
    raw = (
        authorization[7:].strip()
        if authorization and authorization.lower().startswith("bearer ")
        else None
    )
    repository = agent_kit.storage.secrets
    record = await repository.verify_key(raw, required_scope=scope) if raw and repository else None
    if record is None:
        raise HTTPException(401, {"code": "ENDPOINT_KEY_INVALID"}, {"WWW-Authenticate": "Bearer"})
    expected_kind = "remote_access" if protocol == "a2a" else "agent_api"
    if record.kind != expected_kind or (endpoint_id is not None and record.agent_id != endpoint_id):
        raise HTTPException(403, {"code": "ENDPOINT_KEY_SCOPE_MISMATCH"})
    endpoint = next(
        (item for item in agent_kit.runtime_config.endpoints if item.id == record.agent_id), None
    )
    if endpoint is None or not endpoint.enabled:
        raise HTTPException(404, {"code": "ENDPOINT_NOT_FOUND"})
    protocols = {"rest", "ag_ui"} if protocol == "execution" else {protocol}
    if protocols.isdisjoint(endpoint.protocols):
        raise HTTPException(403, {"code": "PROTOCOL_NOT_PUBLISHED"})
    return PublishedAccess(record, endpoint)
