"""Stable error types used across MeldFabric."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def format_error_message(message: str, details: Mapping[str, Any]) -> str:
    """Include validation reasons in a readable message shared by API error paths."""
    if errors := details.get("errors"):
        reasons = []
        for error in errors:
            path = error["loc"]
            if path and path[0] == "body":
                path = path[1:]
            location = ".".join(str(part) for part in path)
            reason = error["msg"].removeprefix("Value error, ")
            reasons.append(f"{location}: {reason}" if location else reason)
        return f"{message}:\n" + "\n".join(dict.fromkeys(reasons))
    if reason := details.get("message") or details.get("reason"):
        location = ".".join(str(part) for part in details.get("path", []))
        reason = f"{location}: {reason}" if location else str(reason)
        if reason != message:
            return f"{message}:\n{reason}"
    return message


class AgentKitError(Exception):
    """Base class for errors that are safe to map to a stable API error code."""

    code = "AGENT_KIT_ERROR"

    def __init__(
        self,
        message: str,
        *,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.details = dict(details or {})


class ConfigurationError(AgentKitError):
    code = "CONFIG_VALIDATION_FAILED"


class ConfigurationConflictError(ConfigurationError):
    code = "CONFIG_GENERATION_CONFLICT"


class CodeCatalogConflictError(ConfigurationConflictError):
    code = "CODE_CATALOG_CONFLICT"


class HTTPStartupSettingsConflictError(ConfigurationConflictError):
    code = "STARTUP_SETTINGS_CONFLICT"


class HTTPStartupFieldsLockedError(ConfigurationConflictError):
    code = "STARTUP_FIELDS_LOCKED"


class ControlDatabaseError(AgentKitError):
    code = "SYSTEM_DATABASE_ERROR"


class ControlDatabaseUnavailableError(ControlDatabaseError):
    code = "SYSTEM_DATABASE_UNAVAILABLE"


class AgentStorageUnavailableError(AgentKitError):
    code = "AGENT_STORAGE_UNAVAILABLE"


class ControlDatabaseCorruptError(ControlDatabaseError):
    code = "SYSTEM_DATABASE_CORRUPT"


class ResourceNotFoundError(ConfigurationError):
    code = "RESOURCE_NOT_FOUND"


class ResourceCapabilityError(ConfigurationError):
    code = "RESOURCE_CAPABILITY_MISMATCH"


class ToolRegistrationError(AgentKitError):
    code = "TOOL_REGISTRATION_FAILED"


class CodeRegistrationError(AgentKitError):
    """A trusted Python capability has an invalid or conflicting declaration."""

    code = "CODE_REGISTRATION_FAILED"


class ToolResultError(AgentKitError):
    code = "TOOL_RESULT_INVALID"


class OptionalDependencyError(AgentKitError):
    code = "OPTIONAL_DEPENDENCY_MISSING"


class AgentNotFoundError(AgentKitError):
    code = "AGENT_NOT_FOUND"


class AgentDisabledError(AgentKitError):
    code = "AGENT_DISABLED"


class AgentNotReadyError(AgentKitError):
    code = "AGENT_NOT_READY"


class ServiceSuspendedError(AgentNotReadyError):
    code = "SERVICE_SUSPENDED"


class ConfigurationRevisionUnavailableError(AgentNotReadyError):
    code = "CONFIG_REVISION_UNAVAILABLE"


class ModelNotConfiguredError(AgentNotReadyError):
    code = "MODEL_NOT_CONFIGURED"


class ModelCredentialMissingError(AgentNotReadyError):
    code = "MODEL_CREDENTIAL_MISSING"


class ModelServiceError(AgentKitError):
    code = "MODEL_SERVICE_ERROR"


class ModelInputUnsupportedError(AgentKitError):
    code = "MODEL_INPUT_UNSUPPORTED"


class ModelTimeoutError(ModelServiceError):
    code = "MODEL_TIMEOUT"


class AgentRunError(AgentKitError):
    code = "AGENT_RUN_FAILED"


def public_run_error(exc: Exception) -> AgentKitError:
    """Never expose provider response bodies, credentials or tracebacks to callers."""
    if isinstance(exc, AgentKitError):
        return exc
    from openai import APIConnectionError, APIError, APITimeoutError

    details = {"exception_type": type(exc).__name__}
    if isinstance(exc, APITimeoutError):
        return ModelTimeoutError(
            "The model service timed out; check model timeout settings", details=details
        )
    if isinstance(exc, APIConnectionError):
        return ModelServiceError("Cannot connect to the model service", details=details)
    if isinstance(exc, APIError):
        status = getattr(exc, "status_code", None)
        if status is not None:
            details["upstream_status"] = status
        return ModelServiceError(
            "The model service rejected or failed the request; check model protocol, "
            "parameters and credentials",
            details=details,
        )
    return AgentRunError(
        "Agent execution failed; inspect the service log for details", details=details
    )


class PromptRenderError(AgentKitError):
    code = "PROMPT_RENDER_FAILED"


class IdentityResolutionError(AgentKitError):
    code = "IDENTITY_RESOLUTION_FAILED"


class RemoteAgentError(AgentKitError):
    code = "REMOTE_AGENT_ERROR"


class RemoteAgentUnreachableError(RemoteAgentError):
    code = "REMOTE_AGENT_UNREACHABLE"


class RemoteInteractionNotSupportedError(RemoteAgentError):
    code = "REMOTE_INTERACTION_NOT_SUPPORTED"


class RemoteTaskFailedError(RemoteAgentError):
    code = "REMOTE_TASK_FAILED"


class RunConflictError(AgentKitError):
    code = "RUN_CONFLICT"


class ThreadBusyError(RunConflictError):
    code = "THREAD_BUSY"


class RunAlreadyActiveError(RunConflictError):
    code = "RUN_ALREADY_ACTIVE"


class RunIdAlreadyUsedError(RunConflictError):
    code = "RUN_ID_ALREADY_USED"


class ThreadAwaitingResumeError(RunConflictError):
    code = "THREAD_AWAITING_RESUME"


class RunLeaseLostError(RunConflictError):
    code = "RUN_LEASE_LOST"


class RunNotFoundError(AgentKitError):
    code = "RUN_NOT_FOUND"


class InterruptResumeError(AgentKitError):
    code = "INTERRUPT_RESUME_INVALID"


class InterruptStateError(RunConflictError):
    code = "INTERRUPT_STATE_MISMATCH"


class RunCancelledError(AgentKitError):
    code = "RUN_CANCELLED"
