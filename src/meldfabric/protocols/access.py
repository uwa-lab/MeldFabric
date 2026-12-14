"""Authorization shared by the published protocol entry points."""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from fastapi import HTTPException

if TYPE_CHECKING:
    from starlette.types import ASGIApp, Receive, Scope, Send

    from meldfabric.app import AgentKit
    from meldfabric.config.models import PublishedEndpoint
    from meldfabric.runtime.snapshots import RuntimeSnapshot
    from meldfabric.storage.secrets import VerifiedInboundKey


@dataclass(frozen=True, slots=True)
class PublishedAccess:
    key: VerifiedInboundKey
    endpoint: PublishedEndpoint
    snapshot: RuntimeSnapshot


a2a_access: ContextVar[PublishedAccess] = ContextVar("meldfabric_a2a_access")
_request_snapshot: ContextVar[RuntimeSnapshot | None] = ContextVar(
    "meldfabric_request_snapshot", default=None
)


class PublishedSnapshotMiddleware:
    """Retain the HTTP admission snapshot through the last response body frame."""

    def __init__(self, app: ASGIApp, *, agent_kit: AgentKit) -> None:
        self.app = app
        self.agent_kit = agent_kit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            path = scope["path"]
            root = str(scope.get("root_path") or "").rstrip("/")
            if root and path.startswith(root + "/"):
                path = path[len(root) :]
            if path.startswith(("/api/", "/a2a/")) or path == "/.well-known/agent-card.json":
                with self.agent_kit.snapshots.pin_current() as snapshot:
                    token = _request_snapshot.set(snapshot)
                    try:
                        await self.app(scope, receive, send)
                    finally:
                        _request_snapshot.reset(token)
                return
        await self.app(scope, receive, send)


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
    snapshot = _request_snapshot.get() or agent_kit.snapshots.current
    endpoint = next(
        (item for item in snapshot.config.endpoints if item.id == record.agent_id), None
    )
    if endpoint is None or not endpoint.enabled:
        raise HTTPException(404, {"code": "ENDPOINT_NOT_FOUND"})
    protocols = {"rest", "ag_ui"} if protocol == "execution" else {protocol}
    if protocols.isdisjoint(endpoint.protocols):
        raise HTTPException(403, {"code": "PROTOCOL_NOT_PUBLISHED"})
    return PublishedAccess(record, endpoint, snapshot)
