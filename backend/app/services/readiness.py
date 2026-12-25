"""Readiness: can this process serve requests right now? Never loads or downloads a model."""

from __future__ import annotations

import logging
import tempfile

from app.config import Settings
from app.services.backend_status import system_report
from app.services.storage_factory import storage_status

logger = logging.getLogger(__name__)


def _data_dir_writable(settings: Settings) -> bool:
    try:
        with tempfile.TemporaryFile(dir=settings.data_dir):
            return True
    except OSError:
        logger.exception("Data directory is not writable")
        return False


def readiness(settings: Settings) -> tuple[bool, dict]:
    storage = storage_status(settings)
    models = {
        info.component: {"kind": info.kind, "state": info.state}
        for info in system_report(settings).backends
    }
    checks = {
        "data_dir_writable": _data_dir_writable(settings),
        "document_metadata_reachable": bool(storage["document_metadata_reachable"]),
        "vector_store_reachable": bool(storage["vector_store_reachable"]),
        "models_available": all(m["kind"] != "unavailable" for m in models.values()),
    }
    return all(checks.values()), {"checks": checks, "models": models}
