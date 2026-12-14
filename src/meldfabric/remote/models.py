"""Application values used for A2A discovery and delegation."""

from typing import Any

from pydantic import BaseModel, Field

from meldfabric.config.models import RemoteAgentAuth


class RemoteAgentDescriptor(BaseModel):
    name: str
    description: str
    url: str
    protocol_version: str
    streaming: bool
    auth_options: list[RemoteAgentAuth]


class RemoteRunResult(BaseModel):
    context_id: str | None = None
    task_id: str | None = None
    text: str = ""
    input_required: bool = False
    status_message_id: str | None = None
    interrupts: list[dict[str, Any]] = Field(default_factory=list)
