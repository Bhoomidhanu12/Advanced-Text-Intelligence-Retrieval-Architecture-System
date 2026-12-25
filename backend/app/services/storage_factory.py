"""Select metadata and vector backends from settings. Defaults stay filesystem + NumPy."""

from __future__ import annotations

import logging

from app.config import Settings
from app.errors import AppError
from app.services.metadata_backend import (
    FilesystemMetadataBackend,
    MetadataBackend,
    PostgresMetadataBackend,
)
from app.services.vector_backend import NumpyVectorBackend, QdrantVectorBackend, VectorBackend

logger = logging.getLogger(__name__)

_metadata_backend: MetadataBackend | None = None
_metadata_key: tuple | None = None
_vector_backend: VectorBackend | None = None
_vector_key: tuple | None = None
_migrated_keys: set[tuple] = set()


def reset_storage_backends() -> None:
    global _metadata_backend, _metadata_key, _vector_backend, _vector_key
    closer = getattr(_vector_backend, "close", None)
    if callable(closer):
        closer()
    _metadata_backend = None
    _metadata_key = None
    _vector_backend = None
    _vector_key = None
    _migrated_keys.clear()


def get_metadata_backend(settings: Settings) -> MetadataBackend:
    global _metadata_backend, _metadata_key
    key = (
        settings.document_metadata_backend,
        str(settings.data_dir),
        settings.database_url,
        settings.storage_dual_write_filesystem,
    )
    if _metadata_backend is not None and _metadata_key == key:
        return _metadata_backend
    if settings.document_metadata_backend == "postgres":
        backend: MetadataBackend = PostgresMetadataBackend(settings)
    elif settings.document_metadata_backend == "filesystem":
        backend = FilesystemMetadataBackend(settings)
    else:
        raise AppError(
            "storage_unavailable",
            f"Unknown document metadata backend: {settings.document_metadata_backend}",
            status_code=503,
        )
    backend.ping()
    _metadata_backend = backend
    _metadata_key = key
    return backend


def get_vector_backend(settings: Settings) -> VectorBackend:
    global _vector_backend, _vector_key
    key = (
        settings.vector_store_backend,
        settings.qdrant_url,
        str(settings.qdrant_path) if settings.qdrant_path else None,
        settings.qdrant_collection,
        bool(settings.qdrant_api_key),
    )
    if _vector_backend is not None and _vector_key == key:
        return _vector_backend
    if settings.vector_store_backend == "qdrant":
        backend: VectorBackend = QdrantVectorBackend(settings)
    elif settings.vector_store_backend == "numpy":
        backend = NumpyVectorBackend()
    else:
        raise AppError(
            "vector_store_unavailable",
            f"Unknown vector store backend: {settings.vector_store_backend}",
            status_code=503,
        )
    backend.ping()
    _vector_backend = backend
    _vector_key = key
    return backend


def filesystem_catalog(settings: Settings) -> FilesystemMetadataBackend:
    return FilesystemMetadataBackend(settings)


def migrate_filesystem_catalog(settings: Settings) -> int:
    """Copy existing filesystem metadata/parse/chunks into PostgreSQL when selected."""
    if settings.document_metadata_backend != "postgres" or not settings.storage_migrate_on_start:
        return 0
    key = ("meta", str(settings.data_dir), settings.database_url)
    if key in _migrated_keys:
        return 0
    source = filesystem_catalog(settings)
    target = get_metadata_backend(settings)
    copied = 0
    for meta in source.list_metadata():
        if target.read_metadata(meta.document_id) is None:
            target.write_metadata(meta)
            copied += 1
        parse = source.read_parse(meta.document_id)
        if parse is not None and target.read_parse(meta.document_id) is None:
            target.write_parse(parse)
        chunks = source.read_chunks(meta.document_id)
        if chunks is not None and target.read_chunks(meta.document_id) is None:
            target.write_chunks(chunks)
    _migrated_keys.add(key)
    if copied:
        logger.info("Migrated %s filesystem document records into PostgreSQL", copied)
    return copied


def migrate_numpy_vectors_to_qdrant(settings: Settings) -> int:
    """Copy existing NumPy dense indexes into Qdrant when that replica is selected."""
    if settings.vector_store_backend != "qdrant" or not settings.storage_migrate_on_start:
        return 0
    key = ("vectors", str(settings.data_dir), settings.qdrant_url, settings.qdrant_collection)
    if key in _migrated_keys:
        return 0
    from app.services.dense_index import DenseIndexService
    from app.services.embeddings import get_embedding_backend

    index = DenseIndexService(settings, get_embedding_backend(settings))
    replica = get_vector_backend(settings)
    copied = 0
    for document_id in index.list_indexed_document_ids():
        artifact = index.get_document_index(document_id)
        vectors = index.get_vectors(document_id)
        if artifact is None or vectors is None:
            continue
        replica.upsert_document(artifact, vectors)
        copied += 1
    _migrated_keys.add(key)
    if copied:
        logger.info("Migrated %s NumPy dense indexes into Qdrant", copied)
    return copied


def _reachable(ping) -> bool:
    try:
        ping()
        return True
    except Exception:  # noqa: BLE001 — health reports reachability; search still fails loudly
        return False


def storage_status(settings: Settings) -> dict[str, str | bool]:
    """Configured storage plus a live reachability probe. Does not load models."""
    metadata_ok = _reachable(lambda: get_metadata_backend(settings).ping())
    vector_ok = _reachable(lambda: get_vector_backend(settings).ping())
    return {
        "document_metadata_backend": settings.document_metadata_backend,
        "vector_store_backend": settings.vector_store_backend,
        "search_vector_backend": settings.vector_store_backend,
        "document_metadata_reachable": metadata_ok,
        "vector_store_reachable": vector_ok,
    }
