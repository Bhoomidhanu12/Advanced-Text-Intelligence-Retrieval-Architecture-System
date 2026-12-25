"""FastAPI application entrypoint."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api import (
    conversation,
    dense,
    documents,
    evidence,
    health,
    hybrid,
    parsing,
    qa,
    rerank,
    retrieval,
    structure,
    system,
)
from app.config import get_settings
from app.errors import AppError, register_exception_handlers
from app.logging_config import configure_logging
from app.middleware import RequestContextMiddleware, RequestGuardMiddleware
from app.services.atomic import sweep_stale_temp_files
from app.services.storage_factory import (
    get_metadata_backend,
    get_vector_backend,
    migrate_filesystem_catalog,
    migrate_numpy_vectors_to_qdrant,
    reset_storage_backends,
    storage_status,
)

logger = logging.getLogger(__name__)


def _connect_with_retry(connect: Callable[[], object], retries: int, delay_seconds: float = 2.0) -> None:
    """Connecting is read-only, so it is safe to repeat while a database container starts."""
    for attempt in range(retries + 1):
        try:
            connect()
            return
        except AppError as exc:
            if attempt == retries:
                raise
            logger.warning("Storage not ready (%s); retry %s of %s", exc.code, attempt + 1, retries)
            time.sleep(delay_seconds)


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    # D1: report the resolved data root (a path, no secrets) and clear temp files left by interrupted writes.
    logger.info("Data root: %s", settings.data_dir)
    swept = sweep_stale_temp_files(settings.data_dir)
    if swept:
        logger.info("Removed %s stale temporary file(s) from interrupted writes", swept)
    # Fail loudly if a durable backend was selected but is unreachable. Defaults stay filesystem+numpy.
    _connect_with_retry(lambda: get_metadata_backend(settings), settings.storage_startup_retries)
    _connect_with_retry(lambda: get_vector_backend(settings), settings.storage_startup_retries)
    migrate_filesystem_catalog(settings)
    migrate_numpy_vectors_to_qdrant(settings)
    logger.info("Storage backends: %s", storage_status(settings))
    yield
    unfinished = await asyncio.to_thread(conversation.wait_for_workers, settings.shutdown_grace_seconds)
    if unfinished:
        logger.warning("Shutting down with %s question(s) still running; their answers are lost", unfinished)
    reset_storage_backends()
    logger.info("Shutdown complete")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        lifespan=lifespan,
        docs_url="/docs" if settings.api_docs_enabled else None,
        redoc_url="/redoc" if settings.api_docs_enabled else None,
        openapi_url="/openapi.json" if settings.api_docs_enabled else None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    # added after CORS, so these run first: request id, then the guard
    app.add_middleware(RequestGuardMiddleware, settings=settings)
    app.add_middleware(RequestContextMiddleware)
    register_exception_handlers(app)
    app.include_router(health.router, prefix="/api")
    app.include_router(system.router, prefix="/api")
    app.include_router(documents.router, prefix="/api")
    app.include_router(parsing.router, prefix="/api")
    app.include_router(structure.router, prefix="/api")
    app.include_router(retrieval.router, prefix="/api")
    app.include_router(dense.router, prefix="/api")
    app.include_router(hybrid.router, prefix="/api")
    app.include_router(rerank.router, prefix="/api")
    app.include_router(evidence.router, prefix="/api")
    app.include_router(qa.router, prefix="/api")
    app.include_router(conversation.router, prefix="/api")
    return app


app = create_app()
