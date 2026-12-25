"""Health and readiness endpoints."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app import __version__
from app.config import get_settings
from app.services.backend_status import system_report
from app.services.readiness import readiness
from app.services.storage_factory import storage_status

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict:
    settings = get_settings()
    return {
        "status": "ok",
        "version": __version__,
        "app": settings.app_name,
        "env": settings.app_env,
        "hardware_profile": settings.hardware_profile,
        # Effective backend kinds (real | mock | unavailable); see /api/system/backends
        "backend_kinds": {
            i.component: i.kind
            for i in system_report(settings).backends
        },
        # Additive storage status; search_vector_backend matches the selected store.
        "storage": storage_status(settings),
    }


@router.get("/ready")
def ready() -> JSONResponse:
    """200 when storage is usable and no configured model is unavailable, else 503."""
    ok, report = readiness(get_settings())
    return JSONResponse(status_code=200 if ok else 503, content={"ready": ok, **report})
