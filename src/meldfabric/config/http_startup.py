"""Persistent HTTP settings and their resolved per-launch values."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from meldfabric.domain.names import management_path

_RESERVED_PREFIXES = (
    "/api",
    "/a2a",
    "/.well-known",
    "/health",
    "/ready",
    "/docs",
    "/redoc",
    "/openapi.json",
)


class HTTPStartupSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    host: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)] = (
        "127.0.0.1"
    )
    port: int = Field(default=8000, ge=1, le=65535)
    workers: int = Field(default=1, ge=1)
    management_path: str = Field(default="/admin", max_length=255)

    @field_validator("management_path", mode="before")
    @classmethod
    def validate_management_path(cls, value: str) -> str:
        path = management_path(value)
        if any(path == prefix or path.startswith(prefix + "/") for prefix in _RESERVED_PREFIXES):
            raise ValueError("the management path overlaps a reserved HTTP route")
        return path


@dataclass(frozen=True)
class StoredHTTPStartupSettings:
    values: HTTPStartupSettings
    revision: int


class ResolvedHTTPStartupSettings(BaseModel):
    model_config = ConfigDict(frozen=True)

    values: HTTPStartupSettings
    locked_fields: frozenset[str]

    @classmethod
    def resolve(
        cls, saved: HTTPStartupSettings, **overrides: str | int | None
    ) -> ResolvedHTTPStartupSettings:
        specified = {key: value for key, value in overrides.items() if value is not None}
        return cls(
            values=HTTPStartupSettings.model_validate(saved.model_dump() | specified),
            locked_fields=frozenset(specified),
        )

    def for_management(self, saved: StoredHTTPStartupSettings) -> dict[str, Any]:
        running = self.values.model_dump()
        displayed = saved.values.model_dump() | {key: running[key] for key in self.locked_fields}
        return {
            "values": displayed,
            "locked_fields": sorted(self.locked_fields),
            "revision": saved.revision,
            "restart_required": displayed != running,
        }
