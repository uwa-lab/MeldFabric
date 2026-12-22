"""Strands-native management, health, and publication APIs."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
import uuid
from collections.abc import AsyncGenerator, Iterator
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any

from a2a.utils.constants import AGENT_CARD_WELL_KNOWN_PATH
from pydantic import ValidationError
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.formparsers import MultiPartException, MultiPartParser

from meldfabric._version import __version__
from meldfabric.config.backup import ControlBackupService
from meldfabric.config.database import ControlDatabaseSpec
from meldfabric.config.http_startup import ResolvedHTTPStartupSettings
from meldfabric.config.models import (
    DatabaseConnection,
    ModelResource,
    SkillSource,
    ToolResource,
    WorkspaceConfig,
)
from meldfabric.config.repository import DEFAULT_ADMIN_KEY_ENV
from meldfabric.config.structured import (
    structured_schema_catalog,
)
from meldfabric.domain.serialization import jsonable
from meldfabric.errors import (
    AgentKitError,
    ConfigurationConflictError,
    ConfigurationError,
    ControlDatabaseUnavailableError,
    HTTPStartupFieldsLockedError,
    OptionalDependencyError,
)
from meldfabric.identity import UserIdentity
from meldfabric.management.entities import (
    AGENT_ADAPTER,
    ENDPOINT_ADAPTER,
    ORCHESTRATION_ADAPTER,
    RESOURCE_ADAPTERS,
    entity_patch,
    new_entity_id,
    replace_entity,
    validate_graph_conditions,
    validate_registered_resource,
)
from meldfabric.management.errors import error_payload
from meldfabric.management.mutations import deletion_patch
from meldfabric.management.playground import (
    PlaygroundTranscriptCollector,
    playground_user_id,
    runtime_messages,
    serialize_conversation,
    serialize_message,
)
from meldfabric.management.references import resource_references
from meldfabric.management.request_logging import RequestLoggingMiddleware, validation_summary
from meldfabric.management.schemas import (
    AdminKeyUpdateRequest,
    AgentDatabaseTestRequest,
    BackupRequest,
    CatalogDigest,
    ConfigApplyRequest,
    ConfigPatchRequest,
    CreateEndpointKeyRequest,
    EntityMutationRequest,
    HTTPStartupPatchRequest,
    InvokeRequest,
    KeyStatusRequest,
    ModelImportRequest,
    ModelPreviewRequest,
    PlaygroundConversationCreateRequest,
    PlaygroundResumeRequest,
    PlaygroundRunRequest,
    ProviderPreviewRequest,
    RemoteDiscoveryRequest,
    RuntimeSuspendRequest,
    SecretRequest,
    SnapshotCreateRequest,
    SnapshotRestoreRequest,
    SystemDatabaseTestRequest,
    ToolOverrideRequest,
)
from meldfabric.management.web import admin_asset, admin_html
from meldfabric.models.probe import probe_model
from meldfabric.protocols.a2a import NativeA2AGateway
from meldfabric.protocols.access import PublishedSnapshotMiddleware, authorize_published_endpoint
from meldfabric.protocols.ag_ui import (
    AGUIRunInput,
    encode_sse,
    transcode_runtime_events,
    transcode_runtime_stream,
)
from meldfabric.remote import A2ARemoteClient
from meldfabric.runtime.logging import elapsed_ms, log_event, resource_name, workspace_logs
from meldfabric.runtime.management_access import ManagementAccess
from meldfabric.skills.manager import (
    MAX_SKILL_UPLOAD_BYTES,
    SkillImportPackage,
    uploaded_skills,
)
from meldfabric.storage.persistence import parse_storage_database_url

if TYPE_CHECKING:
    from fastapi import FastAPI

    from meldfabric.app import AgentKit

logger = logging.getLogger(__name__)


def create_management_app(
    agent_kit: AgentKit,
    *,
    startup: ResolvedHTTPStartupSettings | None = None,
    management_access: ManagementAccess | None = None,
    admin_key: str | None = None,
    admin_key_env: str = DEFAULT_ADMIN_KEY_ENV,
) -> FastAPI:
    """Build the combined Strands control and publication service."""
    try:
        from fastapi import Depends, FastAPI, Header, HTTPException, Request
        from fastapi.exceptions import RequestValidationError
        from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
    except ImportError as exc:
        raise OptionalDependencyError("FastAPI is required to create the service") from exc
    # FastAPI resolves postponed route annotations from module globals.
    globals()["Request"] = Request

    with workspace_logs(agent_kit):
        agent_kit._prepare_workspace()
        workspace_id = agent_kit.runtime_config.workspace.id
        if startup is None:
            saved = agent_kit.repository.initialize_http_settings(workspace_id)
            startup = ResolvedHTTPStartupSettings.resolve(saved.values)
        http_startup = startup
        access = management_access if management_access is not None else ManagementAccess()
        management_path = http_startup.values.management_path
        if access.enabled:
            agent_kit._prepare_management(admin_key, admin_key_env)
    a2a_gateway = NativeA2AGateway(agent_kit)

    @asynccontextmanager
    async def lifespan(_app):
        with workspace_logs(agent_kit) as logs:
            try:
                async with agent_kit._runtime_lifespan():
                    yield
            except Exception:
                logger.exception("Worker lifecycle failed")
                raise
            finally:
                access.close()
                # Uvicorn can re-raise SIGTERM immediately after lifespan shutdown.
                await asyncio.to_thread(logs.join)

    app = FastAPI(
        title="MeldFabric",
        version=__version__,
        description="Strands-native Agent runtime and control plane",
        lifespan=lifespan,
    )
    app.add_middleware(PublishedSnapshotMiddleware, agent_kit=agent_kit)

    @app.middleware("http")
    async def route_management_prefix(request: Request, call_next):
        path = request.scope.get("path", "")
        root_path = request.scope.get("root_path", "")
        if root_path and path.startswith(root_path + "/"):
            path = path[len(root_path) :]
        if agent_kit.runtime_suspended and path not in {"/health", "/health/live"}:
            return JSONResponse(
                status_code=503,
                content={
                    "error": {
                        "code": "SERVICE_SUSPENDED",
                        "message": "Service access is suspended until the process restarts",
                        "details": {"action": "restart_service"},
                    }
                },
            )
        canonical = path == "/admin" or path.startswith("/admin/")
        configured = path == management_path or path.startswith(management_path + "/")
        if not access.enabled:
            if canonical or configured or path == "/health/management":
                return JSONResponse(
                    status_code=404,
                    content={
                        "error": {
                            "code": "MANAGEMENT_DISABLED",
                            "message": "Management is disabled",
                        }
                    },
                )
            if path == "/openapi.json" and request.method == "GET":
                schema = app.openapi()
                paths = {
                    url: spec
                    for url, spec in schema["paths"].items()
                    if not url.startswith("/admin/") and url != "/health/management"
                }
                return JSONResponse({**schema, "paths": paths})
        if management_path != "/admin" and configured:
            suffix = path[len(management_path) :]
            request.scope["path"] = "/admin" + suffix
            request.scope["raw_path"] = request.scope["path"].encode()
        elif management_path != "/admin" and canonical:
            return JSONResponse(status_code=404, content={"detail": "Not Found"})
        return await call_next(request)

    app.add_middleware(RequestLoggingMiddleware, agent_kit=agent_kit)

    async def require_admin_key(
        authorization: str | None = Header(default=None),
        x_admin_key: str | None = Header(default=None),
    ) -> str:
        provided = x_admin_key
        if authorization and authorization.lower().startswith("bearer "):
            provided = authorization[7:].strip()
        if not provided or not await agent_kit.verify_admin_key(provided):
            raise HTTPException(status_code=401, detail={"code": "ADMIN_UNAUTHORIZED"})
        return provided

    async def require_draft(_key: str = Depends(require_admin_key)) -> None:
        await agent_kit.asynchronize_management_configuration()

    @app.exception_handler(AgentKitError)
    async def handle_agent_error(_request: Request, exc: AgentKitError):
        _request.scope["meldfabric.error_code"] = exc.code
        if isinstance(exc, ConfigurationError) and exc.details.get("errors"):
            _request.scope["meldfabric.validation"] = validation_summary(exc.details["errors"])
        status = {
            "AGENT_NOT_FOUND": 404,
            "AGENT_DISABLED": 403,
            "AGENT_NOT_READY": 503,
            "SERVICE_SUSPENDED": 503,
            "CONFIG_GENERATION_CONFLICT": 409,
            "STARTUP_SETTINGS_CONFLICT": 409,
            "STARTUP_FIELDS_LOCKED": 409,
            "CODE_CATALOG_CONFLICT": 409,
            "RUN_CONFLICT": 409,
            "THREAD_BUSY": 409,
            "RUN_ALREADY_ACTIVE": 409,
            "RUN_ID_ALREADY_USED": 409,
            "RUN_NOT_FOUND": 404,
            "MODEL_SERVICE_ERROR": 502,
            "MODEL_TIMEOUT": 504,
            ControlDatabaseUnavailableError.code: 503,
        }.get(exc.code, 422)
        return JSONResponse(
            status_code=status,
            content=jsonable(error_payload(exc.code, exc.message, exc.details)),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_request_error(_request: Request, exc: RequestValidationError):
        _request.scope["meldfabric.error_code"] = "REQUEST_VALIDATION_FAILED"
        _request.scope["meldfabric.validation"] = validation_summary(exc.errors())
        return JSONResponse(
            status_code=422,
            content=error_payload(
                "REQUEST_VALIDATION_FAILED",
                "Request validation failed",
                {"errors": exc.errors()},
            ),
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(_request: Request, exc: StarletteHTTPException):
        detail = exc.detail
        if isinstance(detail, dict):
            code = detail.get("code", f"HTTP_{exc.status_code}")
            message = detail.get("message") or code.replace("_", " ").capitalize()
            details = detail.get("details")
        else:
            code, message, details = f"HTTP_{exc.status_code}", str(detail), None
        _request.scope["meldfabric.error_code"] = code
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(code, message, details),
            headers=exc.headers,
        )

    @app.get("/health", tags=["system"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/live", tags=["system"])
    def live() -> dict[str, str]:
        return {"status": "live"}

    @app.get("/health/management", tags=["system"])
    async def management_health():
        state = await asyncio.to_thread(agent_kit.repository.generation_state)
        return {
            "status": "ready",
            "latest_generation": state.latest_generation,
            "active_generation": state.active_generation,
        }

    @app.get("/health/business", tags=["system"])
    def business_health():
        if agent_kit.last_reload_error is not None:
            return JSONResponse(status_code=503, content={"status": "not_ready"})
        return {"status": "ready", "config_generation": agent_kit.snapshots.current.revision}

    async def configuration_status() -> dict[str, Any]:
        try:
            state = await agent_kit.asynchronize_management_configuration()
        except AgentKitError:
            state = await asyncio.to_thread(agent_kit.repository.generation_state)
        draft_error = agent_kit.draft_error
        runtime = (
            await agent_kit.storage.system.runtime_coordination_status()
            if agent_kit.storage.system is not None
            else {"instances": [], "active_leases": []}
        )
        instances = [
            item for item in runtime["instances"] if item["status"] not in {"lost", "stopped"}
        ]
        catalog_consistent = all(
            item.get("catalog_digest") == agent_kit.catalog_digest
            for item in instances
            if item["status"] == "ready"
        )
        return {
            "latest_generation": state.latest_generation,
            "active_generation": state.active_generation,
            "local_generation": agent_kit.snapshots.current.revision,
            "has_unapplied_changes": state.latest_generation != state.active_generation,
            "draft_error": (
                {"code": draft_error.code, "message": draft_error.message}
                if draft_error is not None
                else None
            ),
            "code_catalog_digest": agent_kit.catalog_digest,
            "catalog_consistent": catalog_consistent,
            "fully_applied": catalog_consistent
            and bool(instances)
            and all(
                item["status"] == "ready" and item["config_generation"] == state.active_generation
                for item in instances
            ),
            "instances": instances,
        }

    @app.get("/admin", response_class=HTMLResponse, include_in_schema=False)
    @app.get("/admin/", response_class=HTMLResponse, include_in_schema=False)
    @app.get("/admin/ui", response_class=HTMLResponse, include_in_schema=False)
    @app.get("/admin/ui/{page:path}", response_class=HTMLResponse, include_in_schema=False)
    def admin_web(request: Request):
        return HTMLResponse(
            admin_html(management_path, request.scope.get("root_path", "")),
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/admin/static/{path:path}", include_in_schema=False)
    def admin_static(path: str):
        asset = admin_asset(path)
        if asset is None:
            raise HTTPException(status_code=404, detail="Not Found")
        content, media_type = asset
        return Response(
            content,
            media_type=media_type,
            headers={"Cache-Control": "public, max-age=31536000, immutable"},
        )

    admin = [Depends(require_admin_key)]
    draft_admin = [Depends(require_draft)]

    def database_resource(config: WorkspaceConfig, reference: str) -> DatabaseConnection:
        database = next((item for item in config.resources.databases if item.id == reference), None)
        if database is None:
            raise HTTPException(status_code=404, detail={"code": "DATABASE_NOT_FOUND"})
        return database

    async def probe_database(config: WorkspaceConfig, url: str, reference: str | None):
        connection: DatabaseConnection | ControlDatabaseSpec
        if url.strip():
            connection = parse_storage_database_url(url, reference="database_probe")
        elif reference is None:
            raise ConfigurationError("enter a storage database connection URL")
        else:
            connection = await agent_kit.persistence.resolve(config, reference)
        return await agent_kit.storage.test_database(connection)

    @app.get("/admin/system/database", dependencies=admin, tags=["system"])
    def get_system_database():
        system = agent_kit.repository.database
        agent_storage = agent_kit.agent_database
        system_address = system.service_address
        agent_address = agent_storage.service_address
        if system_address == agent_address:
            return {
                "service": {"engine": system.engine, "address": system_address},
                "system_db": {"name": system.name},
                "agent_db": {"name": agent_storage.name},
            }
        return {
            "service": None,
            "system_db": {"name": system.name, "address": system_address},
            "agent_db": {"name": agent_storage.name, "address": agent_address},
        }

    @app.post("/admin/system/database/test", dependencies=admin, tags=["system"])
    async def test_system_database(payload: SystemDatabaseTestRequest):
        database = (
            agent_kit.repository.database
            if payload.target == "system_db"
            else agent_kit.agent_database
        )
        return await agent_kit.storage.test_database(database)

    @app.get("/admin/system/startup-settings", dependencies=admin, tags=["system"])
    async def get_http_startup_settings():
        saved = await asyncio.to_thread(
            agent_kit.repository.load_http_startup_settings, workspace_id
        )
        return http_startup.for_management(saved)

    @app.patch("/admin/system/startup-settings", dependencies=admin, tags=["system"])
    async def update_http_startup_settings(payload: HTTPStartupPatchRequest):
        locked = sorted(http_startup.locked_fields.intersection(payload.patch))
        if locked:
            raise HTTPStartupFieldsLockedError(
                "These HTTP startup settings are specified in code", details={"fields": locked}
            )
        saved = await asyncio.to_thread(
            agent_kit.repository.save_http_startup_settings,
            workspace_id,
            payload.patch,
            expected_revision=payload.expected_revision,
        )
        logger.info(
            "HTTP startup settings saved revision=%d fields=%s",
            saved.revision,
            ",".join(sorted(payload.patch)),
        )
        return http_startup.for_management(saved)

    @app.post("/admin/runtime/management/disable", dependencies=admin, tags=["runtime"])
    async def disable_management():
        access.enabled = False
        logger.info("Management access disabled")
        return {"enabled": False}

    @app.get("/admin/config", dependencies=draft_admin, tags=["configuration"])
    def get_config():
        return agent_kit.config.model_dump(mode="json")

    @app.get("/admin/config-schema", dependencies=admin, tags=["configuration"])
    def config_schema():
        return WorkspaceConfig.model_json_schema()

    @app.post("/admin/config/preview", dependencies=draft_admin, tags=["configuration"])
    async def preview_config(payload: ConfigPatchRequest):
        agent_kit._assert_catalog_digest(payload.expected_catalog_digest)
        preview = await asyncio.to_thread(
            agent_kit.config_store.preview_patch,
            payload.patch,
            expected_generation=payload.expected_generation,
            base_config=agent_kit.config,
        )
        preview.validate_default_database()
        document = preview.model_dump(mode="json")
        for database in document["resources"]["databases"]:
            database["url"] = ""
        return document

    @app.patch("/admin/config", dependencies=draft_admin, tags=["configuration"])
    async def patch_config(payload: ConfigPatchRequest):
        loaded = await agent_kit.apatch_config(
            payload.patch,
            expected_generation=payload.expected_generation,
            expected_catalog_digest=payload.expected_catalog_digest,
        )
        return loaded.config.model_dump(mode="json")

    @app.get("/admin/runtime/config-status", dependencies=admin, tags=["runtime"])
    async def get_config_status():
        return await configuration_status()

    @app.post("/admin/runtime/apply", dependencies=admin, tags=["runtime"])
    async def apply_config(payload: ConfigApplyRequest):
        await agent_kit.aapply_latest_config(
            expected_generation=payload.expected_generation,
            expected_catalog_digest=payload.expected_catalog_digest,
        )
        return await configuration_status()

    @app.post("/admin/config/rebuild-draft", dependencies=admin, tags=["configuration"])
    async def rebuild_draft(payload: SnapshotRestoreRequest):
        if not payload.confirm:
            raise ConfigurationError("draft recovery requires explicit confirmation")
        restored = await agent_kit.arebuild_draft(
            expected_generation=payload.expected_generation,
            expected_catalog_digest=payload.expected_catalog_digest,
        )
        return restored.config.model_dump(mode="json")

    @app.get("/admin/runtime/reconciliation", dependencies=admin, tags=["runtime"])
    def reconciliation_status():
        return {
            plane: report.summary() for plane, report in agent_kit.reconciliation_reports.items()
        }

    @app.post("/admin/runtime/suspend", dependencies=admin, tags=["runtime"])
    async def suspend_runtime(payload: RuntimeSuspendRequest):
        if not payload.confirm:
            raise ConfigurationError("runtime suspension requires explicit confirmation")
        await agent_kit.asuspend_runtime()
        return {
            "suspended": True,
            "message": "service access remains suspended until the process restarts",
        }

    @app.get("/admin/runtime/capabilities", dependencies=draft_admin, tags=["runtime"])
    def capabilities():
        return {
            **agent_kit.features.catalog(),
            "code_registrations": agent_kit.registrations.catalog(),
            "code_catalog_digest": agent_kit.registrations.digest(),
            "structured_schemas": structured_schema_catalog(
                model_parameter_schemas=agent_kit.model_adapters.parameter_schemas(),
            ),
            "issues": agent_kit.features.issues(agent_kit.config),
            "agent_runtime": {
                "framework": "strands_agents",
                "executables": ["agent", "agent_as_tool", "swarm", "graph", "workflow"],
                "components": [
                    "conversation_manager",
                    "context_manager",
                    "session_manager",
                    "memory_manager",
                    "plugins",
                    "hooks",
                    "interventions",
                    "retry_strategy",
                    "structured_output",
                    "background_tasks",
                ],
            },
        }

    @app.get("/admin/overview", dependencies=draft_admin, tags=["management"])
    def overview():
        config = agent_kit.config
        return {
            "workspace": config.workspace.model_dump(mode="json"),
            "counts": {
                "agents": len(config.agents),
                "orchestrations": len(config.orchestrations),
                "endpoints": len(config.endpoints),
                "models": len(config.resources.models),
                "tools": len(agent_kit.tool_catalog()),
                "databases": len(config.resources.databases),
            },
            "config_generation": config.config_generation,
        }

    def playground_repository():
        repository = agent_kit.storage.playground
        if repository is None:
            raise ConfigurationError("Playground storage is not initialized")
        return repository

    def playground_endpoint_status(endpoint_id: str) -> dict[str, Any]:
        latest = next(
            (item for item in agent_kit.config.endpoints if item.id == endpoint_id),
            None,
        )
        runtime = next(
            (item for item in agent_kit.runtime_config.endpoints if item.id == endpoint_id),
            None,
        )
        source = latest or runtime
        changed = bool(
            latest is not None
            and runtime is not None
            and latest.model_dump(mode="json") != runtime.model_dump(mode="json")
        )
        return {
            "id": endpoint_id,
            "name": source.name if source is not None else endpoint_id,
            "display_name": source.display_name if source is not None else None,
            "description": source.description if source is not None else "",
            "target_type": source.target_type if source is not None else None,
            "target_ref": source.target_ref if source is not None else None,
            "protocols": list(source.protocols) if source is not None else [],
            "exists_in_latest": latest is not None,
            "latest_enabled": bool(latest and latest.enabled),
            "exists_in_runtime": runtime is not None,
            "runtime_enabled": bool(runtime and runtime.enabled),
            "configuration_changed": changed,
            "runnable": bool(runtime and runtime.enabled),
        }

    async def require_playground_conversation(conversation_id: str):
        conversation = await playground_repository().get_conversation(
            agent_kit.config.workspace.id,
            conversation_id,
        )
        if conversation is None:
            raise HTTPException(status_code=404, detail={"code": "CONVERSATION_NOT_FOUND"})
        return conversation

    def require_playground_runtime_endpoint(conversation):
        endpoint = next(
            (
                item
                for item in agent_kit.runtime_config.endpoints
                if item.id == conversation.endpoint_id
            ),
            None,
        )
        if endpoint is None or not endpoint.enabled:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "ENDPOINT_NOT_APPLIED",
                    "message": "该端点不在当前运行配置中。请先应用可用的配置",
                },
            )
        return endpoint

    def playground_streaming_response(
        *,
        conversation,
        endpoint,
        runtime_input: dict[str, Any],
        revision: int,
        run_id: str,
        parent_run_id: str | None = None,
        resume_entries: list[dict[str, Any]] | None = None,
    ):
        repository = playground_repository()
        workspace_id = agent_kit.config.workspace.id
        stream = agent_kit.agent_runtime.stream(
            endpoint.id,
            runtime_input,
            user_id=conversation.user_id,
            thread_id=conversation.thread_id,
            run_id=run_id,
            identity=UserIdentity(
                user_id=conversation.user_id,
                attributes={"source": "management_playground"},
            ),
            revision=revision,
            resume_entries=resume_entries,
        )
        collector = PlaygroundTranscriptCollector(run_id)

        async def response_stream():
            try:
                async for event in transcode_runtime_events(
                    stream,
                    thread_id=conversation.thread_id,
                    run_id=run_id,
                    parent_run_id=parent_run_id,
                    config_generation=revision,
                ):
                    collector.accept(event)
                    yield encode_sse(event)
            finally:
                disconnected = collector.disconnected_entry()
                if disconnected is not None:
                    collector.entries.append(disconnected)
                entries = [
                    item
                    for item in collector.entries
                    if item["kind"] != "message" or item["content"].strip()
                ]
                if entries:
                    try:
                        await repository.append_messages(
                            workspace_id=workspace_id,
                            conversation_id=conversation.id,
                            messages=entries,
                        )
                    except Exception:
                        logger.exception(
                            "Failed to persist Playground transcript for run %s",
                            run_id,
                        )

        return StreamingResponse(
            response_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "X-Accel-Buffering": "no",
                "X-MeldFabric-Playground-Run-ID": run_id,
            },
        )

    @app.get("/admin/playground/endpoints", dependencies=draft_admin, tags=["playground"])
    def playground_endpoints():
        return {
            "items": [
                playground_endpoint_status(endpoint.id) for endpoint in agent_kit.config.endpoints
            ],
            "latest_generation": agent_kit.config.config_generation,
            "runtime_generation": agent_kit.runtime_config.config_generation,
        }

    @app.get("/admin/playground/conversations", dependencies=draft_admin, tags=["playground"])
    async def playground_conversations(limit: int = 200):
        records = await playground_repository().list_conversations(
            agent_kit.config.workspace.id,
            limit=limit,
        )
        return {
            "items": [
                serialize_conversation(
                    record,
                    playground_endpoint_status(record.endpoint_id),
                )
                for record in records
            ]
        }

    @app.post("/admin/playground/conversations", dependencies=draft_admin, tags=["playground"])
    async def create_playground_conversation(payload: PlaygroundConversationCreateRequest):
        endpoint = next(
            (item for item in agent_kit.config.endpoints if item.id == payload.endpoint_id),
            None,
        )
        if endpoint is None:
            raise HTTPException(status_code=404, detail={"code": "ENDPOINT_NOT_FOUND"})
        status = playground_endpoint_status(endpoint.id)
        if not endpoint.enabled:
            raise HTTPException(status_code=409, detail={"code": "ENDPOINT_DISABLED"})
        if not status["runnable"]:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "ENDPOINT_NOT_APPLIED",
                    "message": "该端点尚未应用。请先应用最新的配置更新",
                },
            )
        record = await playground_repository().create_conversation(
            workspace_id=agent_kit.config.workspace.id,
            endpoint_id=endpoint.id,
            endpoint_name=endpoint.display_name or endpoint.name,
            user_id=playground_user_id(agent_kit.config.workspace.id),
            generation=agent_kit.runtime_config.config_generation,
        )
        return serialize_conversation(record, status)

    @app.get(
        "/admin/playground/conversations/{conversation_id}",
        dependencies=draft_admin,
        tags=["playground"],
    )
    async def get_playground_conversation(conversation_id: str):
        repository = playground_repository()
        workspace_id = agent_kit.config.workspace.id
        record = await repository.get_conversation(workspace_id, conversation_id)
        if record is None:
            raise HTTPException(status_code=404, detail={"code": "CONVERSATION_NOT_FOUND"})
        messages = await repository.list_messages(workspace_id, conversation_id)
        return {
            "conversation": serialize_conversation(
                record,
                playground_endpoint_status(record.endpoint_id),
            ),
            "messages": [serialize_message(item) for item in messages],
        }

    @app.delete(
        "/admin/playground/conversations/{conversation_id}",
        dependencies=draft_admin,
        tags=["playground"],
    )
    async def delete_playground_conversation(conversation_id: str):
        conversation = await require_playground_conversation(conversation_id)
        interrupted_run = await agent_kit.agent_runtime.interrupted_run_id(
            endpoint_id=conversation.endpoint_id,
            user_id=conversation.user_id,
            thread_id=conversation.thread_id,
        )
        if interrupted_run is not None:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "CONVERSATION_WAITING_FOR_INPUT",
                    "message": "请先响应或结束当前等待。完成后再删除调试历史",
                },
            )
        deleted = await playground_repository().delete_conversation(
            agent_kit.config.workspace.id,
            conversation_id,
        )
        if not deleted:
            raise HTTPException(status_code=404, detail={"code": "CONVERSATION_NOT_FOUND"})
        return {
            "deleted_id": conversation_id,
            "agent_session_and_memory_retained": True,
        }

    @app.post(
        "/admin/playground/conversations/{conversation_id}/runs",
        dependencies=draft_admin,
        tags=["playground"],
    )
    async def run_playground_conversation(
        conversation_id: str,
        payload: PlaygroundRunRequest,
    ):
        content = payload.content.strip()
        if not content:
            raise ConfigurationError("Playground message cannot be blank")
        repository = playground_repository()
        workspace_id = agent_kit.config.workspace.id
        conversation = await require_playground_conversation(conversation_id)
        endpoint = require_playground_runtime_endpoint(conversation)
        revision = await agent_kit.agent_runtime.revision_for_stream(
            endpoint_id=endpoint.id,
            user_id=conversation.user_id,
            thread_id=conversation.thread_id,
            resume=False,
        )
        run_id = f"playground_run_{uuid.uuid4().hex}"
        message_id = payload.message_id or f"message_{uuid.uuid4().hex}"
        appended = await repository.append_messages(
            workspace_id=workspace_id,
            conversation_id=conversation.id,
            messages=[
                {
                    "id": message_id,
                    "run_id": run_id,
                    "kind": "message",
                    "role": "user",
                    "content": content,
                }
            ],
        )
        if not appended:
            raise HTTPException(
                status_code=409,
                detail={"code": "MESSAGE_ALREADY_EXISTS"},
            )
        stored_messages = await repository.list_messages(workspace_id, conversation.id)
        return playground_streaming_response(
            conversation=conversation,
            endpoint=endpoint,
            runtime_input={"messages": runtime_messages(stored_messages)},
            revision=revision,
            run_id=run_id,
        )

    @app.post(
        "/admin/playground/conversations/{conversation_id}/resume",
        dependencies=draft_admin,
        tags=["playground"],
    )
    async def resume_playground_conversation(
        conversation_id: str,
        payload: PlaygroundResumeRequest,
    ):
        repository = playground_repository()
        workspace_id = agent_kit.config.workspace.id
        conversation = await require_playground_conversation(conversation_id)
        endpoint = require_playground_runtime_endpoint(conversation)
        parent_run_id = await agent_kit.agent_runtime.interrupted_run_id(
            endpoint_id=endpoint.id,
            user_id=conversation.user_id,
            thread_id=conversation.thread_id,
        )
        revision = await agent_kit.agent_runtime.revision_for_stream(
            endpoint_id=endpoint.id,
            user_id=conversation.user_id,
            thread_id=conversation.thread_id,
            resume=True,
        )
        run_id = f"playground_run_{uuid.uuid4().hex}"
        response_value = False if payload.status == "cancelled" else payload.payload
        label = "已拒绝" if payload.status == "cancelled" else str(response_value)
        appended = await repository.append_messages(
            workspace_id=workspace_id,
            conversation_id=conversation.id,
            messages=[
                {
                    "id": f"response_{uuid.uuid4().hex}",
                    "run_id": run_id,
                    "kind": "interrupt_response",
                    "role": "user",
                    "content": label,
                    "payload": {
                        "interrupt_id": payload.interrupt_id,
                        "status": payload.status,
                        "response": response_value,
                    },
                }
            ],
        )
        if not appended:
            raise HTTPException(status_code=409, detail={"code": "MESSAGE_ALREADY_EXISTS"})
        return playground_streaming_response(
            conversation=conversation,
            endpoint=endpoint,
            runtime_input={"messages": []},
            revision=revision,
            run_id=run_id,
            parent_run_id=parent_run_id,
            resume_entries=[
                {
                    "interrupt_id": payload.interrupt_id,
                    "status": payload.status,
                    "payload": response_value,
                }
            ],
        )

    @app.post(
        "/admin/playground/conversations/{conversation_id}/interrupt/abandon",
        dependencies=draft_admin,
        tags=["playground"],
    )
    async def abandon_playground_interrupt(conversation_id: str):
        conversation = await require_playground_conversation(conversation_id)
        run_id = await agent_kit.agent_runtime.interrupted_run_id(
            endpoint_id=conversation.endpoint_id,
            user_id=conversation.user_id,
            thread_id=conversation.thread_id,
        )
        if run_id is None:
            raise HTTPException(status_code=409, detail={"code": "INTERRUPT_NOT_FOUND"})
        await agent_kit.agent_runtime.abandon_interrupted_run(
            run_id,
            endpoint_id=conversation.endpoint_id,
            user_id=conversation.user_id,
            thread_id=conversation.thread_id,
        )
        await playground_repository().append_messages(
            workspace_id=agent_kit.config.workspace.id,
            conversation_id=conversation.id,
            messages=[
                {
                    "id": f"status_{uuid.uuid4().hex}",
                    "run_id": run_id,
                    "kind": "status",
                    "role": "system",
                    "content": "已结束等待",
                    "payload": {"status": "abandoned_interrupt", "run_id": run_id},
                }
            ],
        )
        return {"run_id": run_id, "status": "abandoned"}

    @app.post(
        "/admin/playground/conversations/{conversation_id}/runs/{run_id}/cancel",
        dependencies=draft_admin,
        tags=["playground"],
    )
    async def cancel_playground_run(conversation_id: str, run_id: str):
        conversation = await playground_repository().get_conversation(
            agent_kit.config.workspace.id,
            conversation_id,
        )
        if conversation is None:
            raise HTTPException(status_code=404, detail={"code": "CONVERSATION_NOT_FOUND"})
        await agent_kit.agent_runtime.cancel_run(
            run_id,
            endpoint_id=conversation.endpoint_id,
            user_id=conversation.user_id,
            thread_id=conversation.thread_id,
        )
        return {"run_id": run_id, "status": "cancellation_requested"}

    @app.get("/admin/agents", dependencies=draft_admin, tags=["agents"])
    def list_agents():
        return {"items": [item.model_dump(mode="json") for item in agent_kit.config.agents]}

    @app.post("/admin/agents/database/test", dependencies=draft_admin, tags=["agents"])
    async def test_agent_database(payload: AgentDatabaseTestRequest):
        config = agent_kit.config
        url = payload.database_url.get_secret_value() if payload.database_url else ""
        reference = None
        if not url.strip() and payload.agent_id is not None:
            agent = next((item for item in config.agents if item.id == payload.agent_id), None)
            if agent is None:
                raise HTTPException(status_code=404, detail={"code": "AGENT_NOT_FOUND"})
            binding = getattr(agent, payload.field)
            if binding is not None and binding.database_ref != config.default_database_ref:
                reference = binding.database_ref
        return await probe_database(config, url, reference)

    async def save_agent(payload: EntityMutationRequest, entity_id: str | None = None):
        raw = {**payload.resource, "id": entity_id or new_entity_id("agents")}
        databases = []
        for field in ("session_manager", "memory_manager"):
            value = raw.get(field)
            if not isinstance(value, dict):
                continue
            binding = dict(value)
            raw[field] = binding
            url = binding.pop("database_url", "")
            if not isinstance(url, str):
                raise ConfigurationError("enter a storage database connection URL")
            if url.strip():
                database = parse_storage_database_url(url, reference=new_entity_id("databases"))
                databases.append(database)
                binding["database_ref"] = database.id
            else:
                binding.setdefault("database_ref", agent_kit.config.default_database_ref)
        try:
            entity = AGENT_ADAPTER.validate_python(raw)
        except ValidationError as exc:
            raise ConfigurationError(
                "Agent configuration is invalid",
                details={"errors": exc.errors(include_url=False)},
            ) from exc
        agents = agent_kit.config.agents
        patch = entity_patch(
            "agents", [*agents, entity] if entity_id is None else replace_entity(agents, entity)
        )
        if databases:
            patch.update(
                entity_patch("databases", [*agent_kit.config.resources.databases, *databases])
            )
        loaded = await agent_kit.apatch_config(
            patch,
            expected_generation=payload.expected_generation,
            expected_catalog_digest=payload.expected_catalog_digest,
        )
        return entity.model_dump(mode="json") | {
            "config_generation": loaded.config.config_generation
        }

    @app.post("/admin/agents", dependencies=draft_admin, tags=["agents"])
    async def create_agent(payload: EntityMutationRequest):
        return await save_agent(payload)

    @app.put("/admin/agents/{entity_id}", dependencies=draft_admin, tags=["agents"])
    async def put_agent(entity_id: str, payload: EntityMutationRequest):
        return await save_agent(payload, entity_id)

    @app.delete("/admin/agents/{entity_id}", dependencies=draft_admin, tags=["agents"])
    async def delete_agent(
        entity_id: str,
        expected_catalog_digest: CatalogDigest,
        expected_generation: int | None = None,
    ):
        patch, removed_endpoints = deletion_patch(agent_kit.config, "agents", entity_id)
        loaded = await agent_kit.apatch_config(
            patch,
            expected_generation=expected_generation,
            expected_catalog_digest=expected_catalog_digest,
        )
        repository = await agent_kit.storage.require_secrets(agent_kit.config)
        for endpoint_id in removed_endpoints:
            await repository.revoke_keys_for_agent(endpoint_id)
        return {
            "deleted_id": entity_id,
            "config_generation": loaded.config.config_generation,
            "removed_endpoint_ids": sorted(removed_endpoints),
            "durable_state_retained": True,
        }

    @app.get("/admin/orchestrations", dependencies=draft_admin, tags=["orchestrations"])
    def list_orchestrations():
        return {"items": [item.model_dump(mode="json") for item in agent_kit.config.orchestrations]}

    @app.post("/admin/orchestrations", dependencies=draft_admin, tags=["orchestrations"])
    async def create_orchestration(payload: EntityMutationRequest):
        raw = {key: value for key, value in payload.resource.items() if key != "id"}
        raw["id"] = new_entity_id("orchestrations")
        try:
            entity = ORCHESTRATION_ADAPTER.validate_python(raw)
        except ValidationError as exc:
            raise ConfigurationError(
                "orchestration configuration is invalid",
                details={"errors": exc.errors(include_url=False)},
            ) from exc
        validate_graph_conditions(agent_kit, entity)
        loaded = await agent_kit.apatch_config(
            entity_patch("orchestrations", [*agent_kit.config.orchestrations, entity]),
            expected_generation=payload.expected_generation,
            expected_catalog_digest=payload.expected_catalog_digest,
        )
        return entity.model_dump(mode="json") | {
            "config_generation": loaded.config.config_generation
        }

    @app.put("/admin/orchestrations/{entity_id}", dependencies=draft_admin, tags=["orchestrations"])
    async def put_orchestration(entity_id: str, payload: EntityMutationRequest):
        try:
            entity = ORCHESTRATION_ADAPTER.validate_python({**payload.resource, "id": entity_id})
        except ValidationError as exc:
            raise ConfigurationError(
                "orchestration configuration is invalid",
                details={"errors": exc.errors(include_url=False)},
            ) from exc
        validate_graph_conditions(agent_kit, entity, allow_unavailable=entity.enabled is False)
        loaded = await agent_kit.apatch_config(
            entity_patch("orchestrations", replace_entity(agent_kit.config.orchestrations, entity)),
            expected_generation=payload.expected_generation,
            expected_catalog_digest=payload.expected_catalog_digest,
        )
        return entity.model_dump(mode="json") | {
            "config_generation": loaded.config.config_generation
        }

    @app.delete(
        "/admin/orchestrations/{entity_id}", dependencies=draft_admin, tags=["orchestrations"]
    )
    async def delete_orchestration(
        entity_id: str,
        expected_catalog_digest: CatalogDigest,
        expected_generation: int | None = None,
    ):
        patch, removed_endpoints = deletion_patch(agent_kit.config, "orchestrations", entity_id)
        loaded = await agent_kit.apatch_config(
            patch,
            expected_generation=expected_generation,
            expected_catalog_digest=expected_catalog_digest,
        )
        repository = await agent_kit.storage.require_secrets(agent_kit.config)
        for endpoint_id in removed_endpoints:
            await repository.revoke_keys_for_agent(endpoint_id)
        return {
            "deleted_id": entity_id,
            "config_generation": loaded.config.config_generation,
            "removed_endpoint_ids": sorted(removed_endpoints),
        }

    @app.get("/admin/endpoints", dependencies=draft_admin, tags=["endpoints"])
    def list_endpoints():
        return {"items": [item.model_dump(mode="json") for item in agent_kit.config.endpoints]}

    @app.post("/admin/endpoints", dependencies=draft_admin, tags=["endpoints"])
    async def create_endpoint(payload: EntityMutationRequest):
        raw = {key: value for key, value in payload.resource.items() if key != "id"}
        raw["id"] = new_entity_id("endpoints")
        try:
            entity = ENDPOINT_ADAPTER.validate_python(raw)
        except ValidationError as exc:
            raise ConfigurationError(
                "endpoint configuration is invalid",
                details={"errors": exc.errors(include_url=False)},
            ) from exc
        loaded = await agent_kit.apatch_config(
            entity_patch("endpoints", [*agent_kit.config.endpoints, entity]),
            expected_generation=payload.expected_generation,
            expected_catalog_digest=payload.expected_catalog_digest,
        )
        return entity.model_dump(mode="json") | {
            "config_generation": loaded.config.config_generation
        }

    @app.put("/admin/endpoints/{entity_id}", dependencies=draft_admin, tags=["endpoints"])
    async def put_endpoint(entity_id: str, payload: EntityMutationRequest):
        try:
            entity = ENDPOINT_ADAPTER.validate_python({**payload.resource, "id": entity_id})
        except ValidationError as exc:
            raise ConfigurationError(
                "endpoint configuration is invalid",
                details={"errors": exc.errors(include_url=False)},
            ) from exc
        loaded = await agent_kit.apatch_config(
            entity_patch("endpoints", replace_entity(agent_kit.config.endpoints, entity)),
            expected_generation=payload.expected_generation,
            expected_catalog_digest=payload.expected_catalog_digest,
        )
        return entity.model_dump(mode="json") | {
            "config_generation": loaded.config.config_generation
        }

    @app.delete("/admin/endpoints/{entity_id}", dependencies=draft_admin, tags=["endpoints"])
    async def delete_endpoint(
        entity_id: str,
        expected_catalog_digest: CatalogDigest,
        expected_generation: int | None = None,
    ):
        patch, removed_endpoints = deletion_patch(agent_kit.config, "endpoints", entity_id)
        loaded = await agent_kit.apatch_config(
            patch,
            expected_generation=expected_generation,
            expected_catalog_digest=expected_catalog_digest,
        )
        repository = await agent_kit.storage.require_secrets(agent_kit.config)
        for endpoint_id in removed_endpoints:
            await repository.revoke_keys_for_agent(endpoint_id)
        return {
            "deleted_id": entity_id,
            "config_generation": loaded.config.config_generation,
        }

    @app.get("/admin/resources/{collection}", dependencies=draft_admin, tags=["resources"])
    def list_resources(collection: str):
        if collection == "tools":
            return {"items": agent_kit.tool_catalog()}
        if collection not in RESOURCE_ADAPTERS:
            raise HTTPException(status_code=404, detail={"code": "RESOURCE_TYPE_NOT_FOUND"})
        return {
            "items": [
                item.model_dump(mode="json")
                for item in getattr(agent_kit.config.resources, collection)
            ]
        }

    @app.put(
        "/admin/resources/{collection}/{entity_id}", dependencies=draft_admin, tags=["resources"]
    )
    async def put_resource(collection: str, entity_id: str, payload: EntityMutationRequest):
        adapter = RESOURCE_ADAPTERS.get(collection)
        if adapter is None:
            raise HTTPException(status_code=404, detail={"code": "RESOURCE_TYPE_NOT_FOUND"})
        raw = {**payload.resource, "id": entity_id}
        if collection == "databases":
            if entity_id == agent_kit.config.default_database_ref:
                raise ConfigurationError("the default Agent database uses deployment settings")
            existing = database_resource(agent_kit.config, entity_id)
            if raw.get("url"):
                raw["database_secret_ref"] = None
            else:
                raw.update(
                    url="",
                    database_secret_ref=existing.database_secret_ref,
                )
        try:
            entity = adapter.validate_python(raw)
        except ValidationError as exc:
            raise ConfigurationError(
                "resource configuration is invalid",
                details={"errors": exc.errors(include_url=False)},
            ) from exc
        validate_registered_resource(agent_kit, entity, allow_unavailable=entity.enabled is False)
        values = list(getattr(agent_kit.config.resources, collection))
        loaded = await agent_kit.apatch_config(
            entity_patch(collection, replace_entity(values, entity)),
            expected_generation=payload.expected_generation,
            expected_catalog_digest=payload.expected_catalog_digest,
        )
        if collection == "databases":
            entity = database_resource(loaded.config, entity.id)
        return entity.model_dump(mode="json") | {
            "config_generation": loaded.config.config_generation
        }

    @app.post("/admin/resources/{collection}", dependencies=draft_admin, tags=["resources"])
    async def create_resource(collection: str, payload: EntityMutationRequest):
        if collection == "tools":
            raise HTTPException(status_code=405, detail={"code": "CODE_MANAGED_RESOURCE"})
        adapter = RESOURCE_ADAPTERS.get(collection)
        if adapter is None:
            raise HTTPException(status_code=404, detail={"code": "RESOURCE_TYPE_NOT_FOUND"})
        raw = {key: value for key, value in payload.resource.items() if key != "id"}
        raw["id"] = new_entity_id(collection)
        try:
            entity = adapter.validate_python(raw)
        except ValidationError as exc:
            raise ConfigurationError(
                "resource configuration is invalid",
                details={"errors": exc.errors(include_url=False)},
            ) from exc
        if collection == "databases" and not entity.url:
            raise ConfigurationError("enter a storage database connection URL")
        validate_registered_resource(agent_kit, entity)
        values = list(getattr(agent_kit.config.resources, collection))
        loaded = await agent_kit.apatch_config(
            entity_patch(collection, [*values, entity]),
            expected_generation=payload.expected_generation,
            expected_catalog_digest=payload.expected_catalog_digest,
        )
        if collection == "databases":
            entity = database_resource(loaded.config, entity.id)
        return entity.model_dump(mode="json") | {
            "config_generation": loaded.config.config_generation
        }

    @app.delete(
        "/admin/resources/{collection}/{entity_id}",
        dependencies=draft_admin,
        tags=["resources"],
    )
    async def delete_resource(
        collection: str,
        entity_id: str,
        expected_catalog_digest: CatalogDigest,
        expected_generation: int | None = None,
    ):
        if collection == "databases" and entity_id == agent_kit.config.default_database_ref:
            raise ConfigurationError("the default Agent database uses deployment settings")
        patch, removed_endpoints = deletion_patch(agent_kit.config, collection, entity_id)
        loaded = await agent_kit.apatch_config(
            patch,
            expected_generation=expected_generation,
            expected_catalog_digest=expected_catalog_digest,
        )
        repository = await agent_kit.storage.require_secrets(agent_kit.config)
        for endpoint_id in removed_endpoints:
            await repository.revoke_keys_for_agent(endpoint_id)
        return {
            "deleted_id": entity_id,
            "config_generation": loaded.config.config_generation,
            "removed_endpoint_ids": sorted(removed_endpoints),
        }

    @app.patch("/admin/resources/tools/{tool_id}", dependencies=draft_admin, tags=["resources"])
    async def update_tool(tool_id: str, payload: ToolOverrideRequest):
        catalog = {item["id"]: item for item in agent_kit.tool_catalog()}
        if tool_id not in catalog:
            raise HTTPException(status_code=404, detail={"code": "TOOL_NOT_FOUND"})
        current = next(
            (item for item in agent_kit.config.resources.tools if item.id == tool_id), None
        )
        raw = (
            current.model_dump(mode="json")
            if current
            else {
                "id": tool_id,
                "name": catalog[tool_id]["name"],
                "python_path": catalog[tool_id]["python_path"],
            }
        )
        for field in (
            "enabled",
            "display_name",
            "description",
            "parameter_descriptions",
        ):
            value = getattr(payload, field)
            if value is not None:
                raw[field] = value
        entity = ToolResource.model_validate(raw)
        loaded = await agent_kit.apatch_config(
            entity_patch("tools", replace_entity(agent_kit.config.resources.tools, entity)),
            expected_generation=payload.expected_generation,
            expected_catalog_digest=payload.expected_catalog_digest,
        )
        return next(item for item in agent_kit.tool_catalog() if item["id"] == tool_id) | {
            "config_generation": loaded.config.config_generation
        }

    @app.get(
        "/admin/resource-references/{target_id}", dependencies=draft_admin, tags=["management"]
    )
    def references(target_id: str):
        return resource_references(agent_kit.config.model_dump(mode="json"), target_id)

    @app.get(
        "/admin/agents/{agent_id}/remote-topology",
        dependencies=draft_admin,
        tags=["agents"],
    )
    async def agent_remote_topology(agent_id: str):
        agent = next((item for item in agent_kit.config.agents if item.id == agent_id), None)
        if agent is None:
            raise HTTPException(status_code=404, detail={"code": "AGENT_NOT_FOUND"})
        return agent_kit.remote_agents.topology(agent_kit.config, agent)

    @app.post("/admin/endpoints/{endpoint_id}/keys", dependencies=draft_admin, tags=["endpoints"])
    async def create_endpoint_key(
        endpoint_id: str, payload: CreateEndpointKeyRequest, request: Request
    ):
        endpoint = next(
            (item for item in agent_kit.config.endpoints if item.id == endpoint_id), None
        )
        if endpoint is None:
            raise HTTPException(status_code=404, detail={"code": "ENDPOINT_NOT_FOUND"})
        if payload.kind == "remote_access" and "a2a" not in endpoint.protocols:
            raise ConfigurationError("Enable A2A on this endpoint before creating an A2A Key")
        active_protocols = next(
            (
                item.protocols
                for item in agent_kit.runtime_config.endpoints
                if item.id == endpoint_id and item.enabled
            ),
            [],
        )
        if payload.kind == "remote_access":
            connections = [
                {
                    "protocol": "a2a",
                    "url": str(request.url_for("a2a", path=f"{endpoint_id}/")),
                    "agent_card_url": str(
                        request.url_for("a2a", path=f"{endpoint_id}{AGENT_CARD_WELL_KNOWN_PATH}")
                    ),
                    "published": "a2a" in active_protocols,
                }
            ]
        else:
            connections = [
                {
                    "protocol": protocol,
                    "url": str(request.url_for(route, endpoint_id=endpoint_id)),
                    "published": protocol in active_protocols,
                }
                for protocol, route in (("rest", "invoke_named"), ("ag_ui", "agui_named"))
                if protocol in endpoint.protocols
            ]
        repository = await agent_kit.storage.require_secrets(agent_kit.config)
        scopes = payload.scopes or (
            ["invoke"] if payload.kind == "agent_api" else ["discover", "invoke"]
        )
        created = await repository.create_inbound_key(
            kind=payload.kind,
            agent_id=endpoint_id,
            scopes=scopes,
            expires_at=payload.expires_at,
        )
        log_event(
            "Endpoint",
            f'Created {payload.kind} key for "{resource_name(endpoint)}"',
            key_id=created.id,
            endpoint_id=endpoint_id,
        )
        return {
            "id": created.id,
            "value": created.value,
            "prefix": created.prefix,
            "endpoint_id": endpoint_id,
            "kind": payload.kind,
            "scopes": scopes,
            "connections": connections,
        }

    @app.get("/admin/endpoints/{endpoint_id}/keys", dependencies=draft_admin, tags=["endpoints"])
    async def list_endpoint_keys(endpoint_id: str, include_inactive: bool = False):
        repository = await agent_kit.storage.require_secrets(agent_kit.config)
        records = await repository.list_keys(
            agent_id=endpoint_id,
            statuses=None if include_inactive else {"active"},
        )
        return {
            "items": [
                {
                    "id": item.id,
                    "prefix": item.key_prefix,
                    "kind": item.kind,
                    "scopes": item.scopes,
                    "status": item.status,
                    "created_at": item.created_at,
                    "expires_at": item.expires_at,
                    "last_used_at": item.last_used_at,
                }
                for item in records
            ]
        }

    @app.patch("/admin/keys/{key_id}", dependencies=admin, tags=["endpoints"])
    async def update_key(key_id: str, payload: KeyStatusRequest):
        repository = await agent_kit.storage.require_secrets(agent_kit.config)
        if not await repository.set_key_status(key_id, payload.status):
            raise HTTPException(status_code=404, detail={"code": "KEY_NOT_FOUND"})
        log_event("Endpoint", "Updated access key", key_id=key_id, status=payload.status)
        return {"id": key_id, "status": payload.status}

    @app.put(
        "/admin/resources/model-providers/{provider_id}/secret",
        dependencies=draft_admin,
        tags=["models"],
    )
    async def provider_secret(provider_id: str, payload: SecretRequest):
        provider = next(
            (item for item in agent_kit.config.resources.model_providers if item.id == provider_id),
            None,
        )
        if provider is None:
            raise HTTPException(status_code=404, detail={"code": "MODEL_PROVIDER_NOT_FOUND"})
        secret_ref = provider.api_key_secret_ref or f"secret_model_{uuid.uuid4().hex}"
        repository = await agent_kit.storage.require_secrets(agent_kit.config)
        secret_write = repository.prepare_secret_write(
            secret_ref,
            kind="model_provider_api_key",
            value=payload.value.get_secret_value(),
        )
        updated = provider.model_copy(update={"api_key_secret_ref": secret_ref})
        loaded = await agent_kit.apatch_config(
            entity_patch(
                "model_providers",
                replace_entity(agent_kit.config.resources.model_providers, updated),
            ),
            expected_generation=payload.expected_generation,
            expected_catalog_digest=payload.expected_catalog_digest,
            secret_writes=(secret_write,),
        )
        return {
            "provider_id": provider_id,
            "configured": True,
            "resource": updated.model_dump(mode="json"),
            "config_generation": loaded.config.config_generation,
        }

    @app.put(
        "/admin/resources/{collection}/{resource_id}/secret",
        dependencies=draft_admin,
        tags=["security"],
    )
    async def resource_secret(
        collection: str,
        resource_id: str,
        payload: SecretRequest,
    ):
        secret_fields = {
            "mcp_servers": ("credential_secret_ref", "mcp_credential"),
            "remote_agents": ("credential_secret_ref", "remote_agent_key"),
        }
        if collection not in secret_fields:
            raise HTTPException(status_code=404, detail={"code": "SECRET_RESOURCE_TYPE_NOT_FOUND"})
        values = list(getattr(agent_kit.config.resources, collection))
        resource = next((item for item in values if item.id == resource_id), None)
        if resource is None:
            raise HTTPException(status_code=404, detail={"code": "RESOURCE_NOT_FOUND"})
        field, kind = secret_fields[collection]
        stored_ref = getattr(resource, field)
        if collection == "remote_agents":
            stored_ref = None
        secret_ref = stored_ref or f"secret_{kind}_{uuid.uuid4().hex}"
        repository = await agent_kit.storage.require_secrets(agent_kit.config)
        secret_write = repository.prepare_secret_write(
            secret_ref,
            kind=kind,
            value=payload.value.get_secret_value(),
        )
        updated = resource.model_copy(update={field: secret_ref})
        loaded = await agent_kit.apatch_config(
            entity_patch(collection, replace_entity(values, updated)),
            expected_generation=payload.expected_generation,
            expected_catalog_digest=payload.expected_catalog_digest,
            secret_writes=(secret_write,),
        )
        return {
            "resource_id": resource_id,
            "configured": True,
            "resource": updated.model_dump(mode="json"),
            "config_generation": loaded.config.config_generation,
        }

    @app.get(
        "/admin/resources/databases/{database_id}/capabilities",
        dependencies=draft_admin,
        tags=["resources"],
    )
    def database_capabilities(database_id: str):
        database = next(
            (item for item in agent_kit.config.resources.databases if item.id == database_id),
            None,
        )
        if database is None:
            raise HTTPException(status_code=404, detail={"code": "DATABASE_NOT_FOUND"})
        capabilities = agent_kit.capabilities.database_capabilities(database)
        return {
            "database_id": database_id,
            "capabilities": sorted(item.value for item in capabilities),
        }

    @app.post(
        "/admin/resources/databases/{database_id}/test",
        dependencies=draft_admin,
        tags=["resources"],
    )
    async def test_database(database_id: str):
        config = agent_kit.config
        resource = database_resource(config, database_id)
        result = await probe_database(config, "", database_id)
        return {
            **result,
            "database_id": database_id,
            "capabilities": sorted(
                item.value for item in agent_kit.capabilities.database_capabilities(resource)
            ),
        }

    @app.post(
        "/admin/resources/model-providers/discover-preview",
        dependencies=draft_admin,
        tags=["models"],
    )
    async def discover_models(payload: ProviderPreviewRequest):
        config = agent_kit.config
        provider = payload.resource
        persist = payload.api_key is None and provider in config.resources.model_providers
        adapter = agent_kit.model_adapters.get(provider.adapter)
        api_key = payload.api_key.get_secret_value() if payload.api_key else None
        if api_key is None and provider.api_key_secret_ref:
            repository = await agent_kit.storage.require_secrets(config)
            if persist:
                api_key = await repository.get_secret_for_generation(
                    provider.api_key_secret_ref,
                    workspace_id=config.workspace.id,
                    generation=config.config_generation,
                )
            else:
                api_key = await repository.get_secret(provider.api_key_secret_ref)
        started = time.perf_counter()
        try:
            items = await adapter.discover(provider, api_key=api_key)
        except Exception as exc:
            log_event(
                "Provider",
                f'Model discovery failed for "{resource_name(provider)}"',
                level=logging.WARNING,
                id=provider.id,
                error=type(exc).__name__,
                duration_ms=elapsed_ms(started),
            )
            raise
        count = f"{len(items)} model" if len(items) == 1 else f"{len(items)} models"
        log_event(
            "Provider",
            f'Discovered {count} from "{resource_name(provider)}"',
            id=provider.id,
            duration_ms=elapsed_ms(started),
        )
        result: dict[str, Any] = {"items": [jsonable(item) for item in items]}
        if persist:
            result["discovery"] = await asyncio.to_thread(
                agent_kit.repository.save_model_discovery,
                config,
                provider,
                [item.id for item in items],
            )
        return result

    @app.get(
        "/admin/resources/model-providers/{provider_id}/discovery",
        dependencies=draft_admin,
        tags=["models"],
    )
    def get_model_discovery(provider_id: str):
        config = agent_kit.config
        provider = next(
            (item for item in config.resources.model_providers if item.id == provider_id), None
        )
        if provider is None:
            raise HTTPException(status_code=404, detail={"code": "MODEL_PROVIDER_NOT_FOUND"})
        return agent_kit.repository.load_model_discovery(config, provider)

    @app.post(
        "/admin/resources/model-providers/{provider_id}/models",
        dependencies=draft_admin,
        tags=["models"],
    )
    async def import_models(provider_id: str, payload: ModelImportRequest):
        resources = agent_kit.config.resources
        provider = next(
            (item for item in resources.model_providers if item.id == provider_id), None
        )
        if provider is None:
            raise HTTPException(status_code=404, detail={"code": "MODEL_PROVIDER_NOT_FOUND"})
        additions = [
            ModelResource(
                id=new_entity_id("models"),
                name=item.model_name,
                enabled=provider.enabled,
                provider_ref=provider.id,
                model_name=item.model_name,
                category=item.category,
                capabilities=item.capabilities,
            )
            for item in payload.models
        ]
        loaded = await agent_kit.apatch_config(
            entity_patch("models", [*resources.models, *additions]),
            expected_generation=payload.expected_generation,
            expected_catalog_digest=payload.expected_catalog_digest,
        )
        added_ids = {model.id for model in additions}
        return {
            "items": [
                model.model_dump(mode="json")
                for model in loaded.config.resources.models
                if model.id in added_ids
            ],
            "config_generation": loaded.config.config_generation,
        }

    @app.post(
        "/admin/resources/model-providers/test-preview", dependencies=draft_admin, tags=["models"]
    )
    async def test_model(payload: ModelPreviewRequest):
        api_key = payload.api_key.get_secret_value() if payload.api_key else None
        if api_key is None and payload.resource.api_key_secret_ref:
            repository = await agent_kit.storage.require_secrets(agent_kit.config)
            api_key = await repository.get_secret(payload.resource.api_key_secret_ref)
        started = time.perf_counter()
        result = await probe_model(
            agent_kit.model_adapters, payload.resource, payload.model, api_key=api_key
        )
        outcome = "succeeded" if result["ok"] else "failed"
        log_event(
            "Model",
            f'Probe {outcome} for "{payload.resource.name}/{payload.model.model_name}"',
            level=logging.INFO if result["ok"] else logging.WARNING,
            id=payload.model.id,
            code=result.get("error", {}).get("code"),
            duration_ms=elapsed_ms(started),
        )
        return result

    @app.post(
        "/admin/resources/skill-sources/{source_id}/scan",
        dependencies=draft_admin,
        tags=["extensions"],
    )
    def scan_skill_source(source_id: str):
        config = agent_kit.config
        source = next(
            (item for item in config.resources.skill_sources if item.id == source_id),
            None,
        )
        if source is None:
            raise HTTPException(status_code=404, detail={"code": "SKILL_SOURCE_NOT_FOUND"})
        scan = agent_kit.skills.scan_source(source, workspace_id=config.workspace.id)
        log_event(
            "Skill",
            f'Scanned "{resource_name(source)}"',
            level=logging.WARNING if scan.errors else logging.INFO,
            id=source_id,
            status=scan.status,
            found=len(scan.skills),
            errors=len(scan.errors),
        )
        return scan.as_dict()

    async def read_skill_import(
        request: Request,
    ) -> tuple[str, list[tuple[str, bytes]], set[str]]:
        if request.headers.get("content-type", "").partition(";")[0] != "multipart/form-data":
            raise HTTPException(status_code=415, detail="Submit a Skill import form")

        async def upload_stream() -> AsyncGenerator[bytes, None]:
            size = 0
            async for chunk in request.stream():
                size += len(chunk)
                # Allow multipart headers and selection fields beside the file contents.
                if size > MAX_SKILL_UPLOAD_BYTES + 64 * 1024:
                    raise HTTPException(
                        status_code=413, detail="Skill uploads are limited to 10 MiB"
                    )
                yield chunk

        try:
            form = await MultiPartParser(request.headers, upload_stream()).parse()
        except MultiPartException as exc:
            raise ConfigurationError(exc.message) from exc
        try:
            path = form.get("path", "")
            files = form.getlist("files")
            if not isinstance(path, str) or bool(path.strip()) == bool(files):
                raise ConfigurationError("Enter a server path or upload Skill files")
            selected = form.getlist("selected")
            if not all(isinstance(item, str) and len(item) == 64 for item in selected):
                raise ConfigurationError("Invalid Skill selection")
            uploads = []
            remaining = MAX_SKILL_UPLOAD_BYTES
            for file in files:
                if not isinstance(file, UploadFile) or not file.filename:
                    raise ConfigurationError("Choose Markdown or ZIP files")
                content = await file.read(remaining + 1)
                remaining -= len(content)
                if remaining < 0:
                    raise HTTPException(
                        status_code=413, detail="Skill uploads are limited to 10 MiB"
                    )
                uploads.append((file.filename, content))
            return path.strip(), uploads, {item for item in selected if isinstance(item, str)}
        finally:
            await form.close()

    def skill_import_candidates(
        path: str, uploads: list[tuple[str, bytes]]
    ) -> Iterator[tuple[SkillImportPackage | str, int | None]]:
        if path:
            for candidate in agent_kit.skills.local_skills(path):
                yield candidate, None
        for index, (filename, content) in enumerate(uploads):
            for candidate in uploaded_skills(content, filename):
                yield candidate, index

    def skill_source_names() -> set[str]:
        names = set()
        for source in agent_kit.config.resources.skill_sources:
            names.add(source.name)
            name = source.metadata.get("skill_name")
            if source.package_digest and isinstance(name, str):
                names.add(name)
        return names

    @app.post(
        "/admin/resources/skill-sources/import-preview",
        dependencies=draft_admin,
        tags=["extensions"],
    )
    async def preview_skill_import(request: Request):
        path, uploads, _ = await read_skill_import(request)
        names = skill_source_names()

        def preview():
            items: dict[str, dict[str, Any]] = {}
            errors = []
            for candidate, file_index in skill_import_candidates(path, uploads):
                if isinstance(candidate, str):
                    errors.append(candidate)
                    continue
                digest = candidate.digest
                items.setdefault(
                    digest,
                    {
                        "id": digest,
                        "name": candidate.name,
                        "description": candidate.description,
                        "origin": candidate.origin,
                        "file_index": file_index,
                        "registered": candidate.name in names,
                    },
                )
            return {"items": list(items.values()), "errors": errors}

        return await asyncio.to_thread(preview)

    @app.post(
        "/admin/resources/skill-sources/import", dependencies=draft_admin, tags=["extensions"]
    )
    async def import_skill_packages(
        request: Request, expected_generation: int, expected_catalog_digest: CatalogDigest
    ):
        path, uploads, selected = await read_skill_import(request)
        if not selected:
            raise ConfigurationError("Select at least one Skill to import")

        def selected_packages() -> dict[str, SkillImportPackage]:
            packages = {}
            for candidate, _ in skill_import_candidates(path, uploads):
                if isinstance(candidate, SkillImportPackage):
                    digest = candidate.digest
                    if digest in selected:
                        packages[digest] = candidate
                    if packages.keys() == selected:
                        break
            if packages.keys() != selected:
                raise ConfigurationConflictError(
                    "Selected Skills changed. Preview the source again."
                )
            return packages

        packages = await asyncio.to_thread(selected_packages)
        names = skill_source_names()
        items = []
        for digest, candidate in packages.items():
            if candidate.name in names:
                raise ConfigurationConflictError(f"A Skill named {candidate.name!r} already exists")
            names.add(candidate.name)
            items.append(
                SkillSource(
                    id=new_entity_id("skill_sources"),
                    name=candidate.name,
                    package_digest=digest,
                    metadata={"skill_name": candidate.name, "description": candidate.description},
                )
            )
        loaded = await agent_kit.apatch_config(
            entity_patch("skill_sources", [*agent_kit.config.resources.skill_sources, *items]),
            expected_generation=expected_generation,
            expected_catalog_digest=expected_catalog_digest,
            skill_packages=tuple(package.archive for package in packages.values()),
        )
        return {
            "items": [item.model_dump(mode="json") for item in items],
            "config_generation": loaded.config.config_generation,
        }

    @app.post(
        "/admin/resources/mcp-servers/{server_id}/test",
        dependencies=draft_admin,
        tags=["extensions"],
    )
    async def test_mcp(server_id: str):
        server = next(
            (item for item in agent_kit.config.resources.mcp_servers if item.id == server_id),
            None,
        )
        if server is None:
            raise HTTPException(status_code=404, detail={"code": "MCP_SERVER_NOT_FOUND"})
        return jsonable(await agent_kit.mcp.test_server(agent_kit.config.config_generation, server))

    @app.post(
        "/admin/resources/remote-agents/discover", dependencies=draft_admin, tags=["extensions"]
    )
    async def discover_remote(payload: RemoteDiscoveryRequest):
        credential = payload.credential.get_secret_value() if payload.credential else None
        if payload.resource_id and credential is None and payload.auth.kind != "none":
            resource = next(
                (
                    item
                    for item in agent_kit.config.resources.remote_agents
                    if item.id == payload.resource_id and item.base_url == payload.base_url
                ),
                None,
            )
            if resource is not None:
                credential = await agent_kit.remote_agents.credential_for(
                    resource, revision=agent_kit.config.config_generation
                )
        client = A2ARemoteClient(
            payload.base_url, credential, auth=payload.auth, timeout_seconds=payload.timeout_seconds
        )
        return (await client.discover()).model_dump(mode="json")

    @app.post(
        "/admin/resources/remote-agents/{resource_id}/discover",
        dependencies=draft_admin,
        tags=["extensions"],
    )
    async def discover_saved_remote(resource_id: str):
        resource = next(
            (item for item in agent_kit.config.resources.remote_agents if item.id == resource_id),
            None,
        )
        if resource is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "REMOTE_AGENT_NOT_FOUND"},
            )
        descriptor = await agent_kit.remote_agents.discover_resource(
            agent_kit.config.config_generation,
            resource,
            refresh=True,
        )
        return descriptor.model_dump(mode="json")

    @app.get("/admin/config/snapshots", dependencies=admin, tags=["configuration"])
    async def snapshots():
        return {
            "items": [
                jsonable(item)
                for item in await asyncio.to_thread(agent_kit.repository.list_snapshots)
            ]
        }

    @app.post("/admin/config/snapshots", dependencies=draft_admin, tags=["configuration"])
    async def create_snapshot(payload: SnapshotCreateRequest):
        return jsonable(
            await agent_kit.acreate_config_snapshot(
                label=payload.label,
                note=payload.note,
                expected_generation=payload.expected_generation,
            )
        )

    @app.post(
        "/admin/config/snapshots/{version}/restore", dependencies=admin, tags=["configuration"]
    )
    async def restore_snapshot(version: int, payload: SnapshotRestoreRequest):
        if not payload.confirm:
            raise ConfigurationError("snapshot restore requires explicit confirmation")
        loaded = await agent_kit.arestore_config_snapshot(
            version,
            expected_generation=payload.expected_generation,
            expected_catalog_digest=payload.expected_catalog_digest,
        )
        return loaded.config.model_dump(mode="json")

    @app.delete("/admin/config/snapshots/{version}", dependencies=admin, tags=["configuration"])
    async def delete_snapshot(version: int):
        await asyncio.to_thread(agent_kit.repository.delete_snapshot, version)
        log_event("Snapshot", f"Deleted snapshot v{version}")
        return {"deleted_version": version}

    @app.put("/admin/security/admin-key", dependencies=admin, tags=["security"])
    async def update_admin_key(
        payload: AdminKeyUpdateRequest, current_key: str = Depends(require_admin_key)
    ):
        if not payload.confirm:
            raise ConfigurationError("administrator key update requires confirmation")
        await asyncio.to_thread(
            agent_kit.repository.set_admin_key,
            current_key=current_key,
            new_key=payload.new_key.get_secret_value(),
        )
        logger.info("Administrator credential updated")
        return {"updated": True}

    @app.post("/admin/system/backups", dependencies=admin, tags=["configuration"])
    async def backup_control_database(payload: BackupRequest):
        if not await agent_kit.verify_admin_key(payload.admin_key.get_secret_value()):
            raise HTTPException(status_code=401, detail={"code": "ADMIN_UNAUTHORIZED"})
        target_spec = ControlDatabaseSpec.resolve(
            payload.url.get_secret_value(),
            state_dir=agent_kit.repository.state_dir,
            options=payload.options,
        )
        if target_spec.engine != payload.engine:
            raise ConfigurationError(
                "backup database type does not match the connection URL",
                details={
                    "selected_engine": payload.engine,
                    "url_engine": target_spec.engine,
                },
            )
        logger.info("Control backup started dialect=%s", target_spec.engine)
        service = ControlBackupService(agent_kit.repository.engine, agent_kit.repository.database)
        result = await asyncio.to_thread(
            service.backup,
            target_spec,
            overwrite=payload.overwrite,
        )
        logger.info("Control backup completed dialect=%s", target_spec.engine)
        return jsonable(result)

    async def invoke_endpoint(
        payload: InvokeRequest,
        request: Request,
        authorization: str | None,
        x_user_id: str | None,
        expected_endpoint_id: str | None = None,
    ):
        access = await authorize_published_endpoint(
            agent_kit,
            authorization,
            scope="invoke",
            endpoint_id=expected_endpoint_id,
            protocol="rest",
        )
        endpoint = access.endpoint
        identity = await agent_kit.identity_resolver.resolve(
            request, claimed_user_id=x_user_id or payload.user_id
        )
        result, revision, run_id = await agent_kit.agent_runtime.invoke(
            endpoint.id,
            payload.messages,
            user_id=identity.user_id,
            thread_id=payload.thread_id,
            identity=identity,
            revision=access.snapshot.revision,
        )
        return {
            "run_id": run_id,
            "endpoint_id": endpoint.id,
            "user_id": identity.user_id,
            "thread_id": payload.thread_id,
            "config_generation": revision,
            "status": "interrupted" if result.get("interrupts") else "completed",
            "result": result,
        }

    @app.post("/api/invoke", tags=["execution"])
    async def invoke_by_key(
        payload: InvokeRequest,
        request: Request,
        authorization: str | None = Header(default=None),
        x_user_id: str | None = Header(default=None),
    ):
        return await invoke_endpoint(payload, request, authorization, x_user_id)

    @app.post("/api/endpoints/{endpoint_id}/runs", tags=["execution"])
    async def invoke_named(
        endpoint_id: str,
        payload: InvokeRequest,
        request: Request,
        authorization: str | None = Header(default=None),
        x_user_id: str | None = Header(default=None),
    ):
        return await invoke_endpoint(
            payload, request, authorization, x_user_id, expected_endpoint_id=endpoint_id
        )

    async def agui_endpoint(
        payload: AGUIRunInput,
        request: Request,
        authorization: str | None,
        x_user_id: str | None,
        expected_endpoint_id: str | None = None,
    ):
        access = await authorize_published_endpoint(
            agent_kit,
            authorization,
            scope="invoke",
            endpoint_id=expected_endpoint_id,
            protocol="ag_ui",
        )
        endpoint = access.endpoint
        identity = await agent_kit.identity_resolver.resolve(
            request, claimed_user_id=payload.user_id(x_user_id)
        )
        resume = payload.resume_entries()
        revision = await agent_kit.agent_runtime.revision_for_stream(
            endpoint_id=endpoint.id,
            user_id=identity.user_id,
            thread_id=payload.thread_id,
            resume=resume is not None,
            admitted_revision=access.snapshot.revision,
        )
        stream = agent_kit.agent_runtime.stream(
            endpoint.id,
            payload.runtime_input(),
            user_id=identity.user_id,
            thread_id=payload.thread_id,
            run_id=payload.run_id,
            identity=identity,
            revision=revision,
            resume_entries=resume,
        )
        return StreamingResponse(
            transcode_runtime_stream(
                stream,
                thread_id=payload.thread_id,
                run_id=payload.run_id,
                parent_run_id=payload.parent_run_id,
                config_generation=revision,
            ),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
        )

    @app.post("/api/ag-ui", tags=["ag-ui"])
    async def agui(
        payload: AGUIRunInput,
        request: Request,
        authorization: str | None = Header(default=None),
        x_user_id: str | None = Header(default=None),
    ):
        return await agui_endpoint(payload, request, authorization, x_user_id)

    @app.post("/api/endpoints/{endpoint_id}/ag-ui", tags=["ag-ui"])
    async def agui_named(
        endpoint_id: str,
        payload: AGUIRunInput,
        request: Request,
        authorization: str | None = Header(default=None),
        x_user_id: str | None = Header(default=None),
    ):
        return await agui_endpoint(payload, request, authorization, x_user_id, endpoint_id)

    @app.post("/api/runs/{run_id}/cancel", tags=["execution"])
    async def cancel_run(
        run_id: str,
        request: Request,
        thread_id: str | None = None,
        authorization: str | None = Header(default=None),
        x_user_id: str | None = Header(default=None),
    ):
        access = await authorize_published_endpoint(
            agent_kit, authorization, scope="invoke", protocol="execution"
        )
        endpoint = access.endpoint
        identity = await agent_kit.identity_resolver.resolve(request, claimed_user_id=x_user_id)
        await agent_kit.agent_runtime.cancel_run(
            run_id, endpoint_id=endpoint.id, user_id=identity.user_id, thread_id=thread_id
        )
        return {"run_id": run_id, "status": "cancellation_requested"}

    @app.get("/.well-known/agent-card.json", tags=["a2a"])
    async def a2a_card(
        request: Request,
        authorization: str | None = Header(default=None),
        if_none_match: str | None = Header(default=None),
    ):
        access = await authorize_published_endpoint(
            agent_kit, authorization, scope="discover", protocol="a2a"
        )
        card = a2a_gateway.agent_card(
            access, url=f"{str(request.base_url).rstrip('/')}/a2a/{access.endpoint.id}"
        ).model_dump(mode="json", by_alias=True, exclude_none=True)
        canonical = json.dumps(card, sort_keys=True, separators=(",", ":"))
        etag = f'"{hashlib.sha256(canonical.encode()).hexdigest()}"'
        headers = {
            "Cache-Control": "private, max-age=60",
            "ETag": etag,
            "Vary": "Authorization",
        }
        if if_none_match == etag:
            return Response(status_code=304, headers=headers)
        return JSONResponse(card, headers=headers)

    app.mount("/a2a", a2a_gateway, name="a2a")

    @app.get("/ready", tags=["system"])
    async def ready():
        snapshot = agent_kit.snapshots.current
        endpoints = []
        for endpoint in snapshot.config.endpoints:
            reasons: list[dict[str, Any]] = []
            if not endpoint.enabled:
                reasons.append({"code": "ENDPOINT_DISABLED", "message": "endpoint is disabled"})
            elif endpoint.enabled:
                try:
                    await agent_kit.agent_runtime.compiled_endpoint(snapshot.revision, endpoint.id)
                except Exception as exc:
                    reasons.append(
                        {
                            "code": getattr(exc, "code", "ENDPOINT_NOT_READY"),
                            "message": getattr(exc, "message", str(exc)),
                        }
                    )
            endpoints.append(
                {
                    "id": endpoint.id,
                    "name": endpoint.display_name or endpoint.name,
                    "enabled": endpoint.enabled,
                    "ready": endpoint.enabled and not reasons,
                    "reasons": reasons,
                }
            )
        return {
            "status": "degraded"
            if any(item["enabled"] and not item["ready"] for item in endpoints)
            or agent_kit.storage.issues
            else "ready",
            "config_generation": snapshot.revision,
            "storage": agent_kit.storage.status(),
            "persistence": agent_kit.persistence.status(),
            "tool_registration_issues": [
                jsonable(item) for item in agent_kit.tool_registry.issues(snapshot.revision)
            ],
            "endpoints": endpoints,
        }

    return app
