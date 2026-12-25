"""System/backends status endpoint (honest backend reporting)."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.config import Settings, get_settings
from app.models.backend import BackendReport
from app.services.backend_status import system_report

router = APIRouter(tags=["system"])


@router.get("/system/backends", response_model=BackendReport)
def system_backends(settings: Settings = Depends(get_settings)) -> BackendReport:
    """Effective embedding / reranker / LLM backends.

    Derived from live instances when loaded, otherwise from configuration plus a
    non-loading dependency probe. Never loads or downloads a model.
    """
    return system_report(settings)
