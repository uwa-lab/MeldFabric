"""Admin-only configuration import and export, stateless across workers."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from meldfabric.config.publication import confirm_impact
from meldfabric.config.transfer import configuration_summary, export_package, import_package
from meldfabric.errors import AgentKitError
from meldfabric.management.schemas import (
    ConfigExportRequest,
    ConfigImportPreview,
    ConfigImportRequest,
)
from meldfabric.runtime.logging import log_event

if TYPE_CHECKING:
    from meldfabric.app import AgentKit


def transfer_router(kit: AgentKit) -> APIRouter:
    router = APIRouter(prefix="/admin/config", tags=["configuration"])
    repository = kit.repository
    workspace_id = kit.runtime_config.workspace.id

    @router.get("/generations")
    async def generations(before: int | None = None):
        return await asyncio.to_thread(repository.list_generations, before=before)

    @router.get("/generations/{generation}/summary")
    async def summary(generation: int):
        config = await asyncio.to_thread(repository.load_generation, workspace_id, generation)
        return configuration_summary(config)

    @router.post("/export")
    async def export_configuration(payload: ConfigExportRequest):
        if not await kit.verify_admin_key(payload.admin_key.get_secret_value()):
            raise HTTPException(status_code=403, detail="Administrator key verification failed")
        config = await asyncio.to_thread(
            repository.load_generation, workspace_id, payload.generation
        )
        secrets = await kit.storage.require_secrets(kit.runtime_config)
        result = await asyncio.to_thread(export_package, repository, config, secrets.cipher)
        log_event("Config", "Exported encrypted configuration", source=payload.generation)
        return JSONResponse(result, headers={"Cache-Control": "no-store"})

    async def read_package(payload: ConfigImportPreview):
        secrets = await kit.storage.require_secrets(kit.runtime_config)
        return await asyncio.to_thread(
            import_package,
            payload.package.get_secret_value(),
            payload.key.get_secret_value(),
            workspace_id,
            secrets.cipher,
        )

    @router.post("/import/preview")
    async def preview_import(payload: ConfigImportPreview):
        package = await read_package(payload)
        impact = await asyncio.to_thread(
            repository.publication_impact,
            expected_generation=payload.expected_generation,
            candidate=package.config,
        )
        return {
            "summary": configuration_summary(package.config),
            "version": package.version,
            "exported_at": package.exported_at,
            "impact": impact,
        }

    @router.post("/import")
    async def import_configuration(payload: ConfigImportRequest):
        package = await read_package(payload)
        if payload.apply:
            impact = await asyncio.to_thread(
                repository.publication_impact,
                expected_generation=payload.expected_generation,
                candidate=package.config,
            )
            confirm_impact(impact, payload.confirmation)
        loaded = await kit.aimport_config(
            package,
            expected_generation=payload.expected_generation,
            expected_catalog_digest=payload.expected_catalog_digest,
            snapshot_before=payload.snapshot_before,
        )
        generation = loaded.config.config_generation
        if payload.apply:
            try:
                await kit.aapply_latest_config(
                    expected_generation=generation,
                    expected_catalog_digest=payload.expected_catalog_digest,
                    confirmation=payload.confirmation,
                )
            except AgentKitError as exc:
                return {
                    "saved_generation": generation,
                    "applied": False,
                    "apply_error": exc.message,
                }
        return {"saved_generation": generation, "applied": payload.apply}

    return router
