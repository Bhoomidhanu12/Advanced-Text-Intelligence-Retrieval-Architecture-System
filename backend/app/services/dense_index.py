"""Dense vector index: NumPy persistence + provenance sidecar (M5).

Choice: filesystem NumPy (.npy) + JSON metadata per document.
Justified vs FAISS/Chroma/Qdrant for current scale: no extra service, CPU-friendly,
document-isolated, easy stale invalidation. Not a production ANN claim.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from app.config import Settings
from app.errors import AppError
from app.services.atomic import atomic_save_npy, atomic_write_text
from app.models.retrieval import (
    DENSE_INDEX_SCHEMA_VERSION,
    EMBEDDING_CONFIG_VERSION,
    DenseChunkMeta,
    DenseDocumentIndexArtifact,
)
from app.models.structure import ChunkManifest, ChunkRecord
from app.services.embeddings import EmbeddingBackend, get_embedding_backend
from app.services.storage_factory import get_vector_backend

logger = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class DenseIndexService:
    def __init__(self, settings: Settings, backend: EmbeddingBackend | None = None) -> None:
        self.settings = settings
        self.backend = backend or get_embedding_backend(settings)
        self._registry_dir = settings.data_dir / "dense"
        self._registry_dir.mkdir(parents=True, exist_ok=True)
        self._registry_path = self._registry_dir / "registry.json"
        self._cache: dict[str, DenseDocumentIndexArtifact] = {}
        self._vectors: dict[str, np.ndarray] = {}
        self._load_from_disk()

    def meta_path(self, document_id: str) -> Path:
        return self.settings.documents_dir / self._safe_id(document_id) / "dense_index.json"

    def vectors_path(self, document_id: str) -> Path:
        return self.settings.documents_dir / self._safe_id(document_id) / "dense_vectors.npy"

    def build_from_manifest(
        self,
        manifest: ChunkManifest,
        *,
        source_sha256: str | None = None,
    ) -> tuple[DenseDocumentIndexArtifact, float]:
        # Real mode must fail clearly; never index with substitute vectors.
        self.backend.ensure_available()
        t0 = time.perf_counter()
        warnings: list[str] = []
        usable: list[ChunkRecord] = []
        for chunk in manifest.chunks:
            if not chunk.text or not chunk.text.strip():
                warnings.append(f"Skipped empty chunk {chunk.chunk_id}")
                continue
            usable.append(chunk)

        if not usable:
            artifact = DenseDocumentIndexArtifact(
                document_id=manifest.document_id,
                embedding_model_id=self.backend.model_id,
                embedding_model_revision=self.backend.model_revision,
                embedding_dimension=self.backend.dimension,
                normalize_embeddings=self.backend.normalize,
                device=getattr(self.backend, "device", "cpu"),
                chunking_config_version=manifest.chunking_config_version,
                source_sha256=source_sha256 or manifest.source_sha256,
                chunk_count=0,
                indexed_chunk_ids=[],
                records=[],
                warnings=warnings or ["No embeddable chunks"],
                built_at=_utc_now_iso(),
            )
            self._persist(artifact, np.zeros((0, self.backend.dimension), dtype=np.float32))
            return artifact, (time.perf_counter() - t0) * 1000

        texts = [c.text for c in usable]
        vectors = self.backend.embed_documents(texts)
        if vectors.shape != (len(usable), self.backend.dimension):
            raise AppError(
                "embedding_shape_error",
                f"Expected ({len(usable)}, {self.backend.dimension}), got {vectors.shape}",
                status_code=500,
            )

        records = [_meta_from_chunk(c) for c in usable]
        artifact = DenseDocumentIndexArtifact(
            document_id=manifest.document_id,
            index_schema_version=DENSE_INDEX_SCHEMA_VERSION,
            embedding_config_version=EMBEDDING_CONFIG_VERSION,
            embedding_model_id=self.backend.model_id,
            embedding_model_revision=self.backend.model_revision,
            embedding_dimension=self.backend.dimension,
            normalize_embeddings=self.backend.normalize,
            similarity_metric="cosine",
            device=str(getattr(self.backend, "device", resolve_device_label(self.settings))),
            chunking_config_version=manifest.chunking_config_version,
            source_sha256=source_sha256 or manifest.source_sha256,
            chunk_count=len(records),
            indexed_chunk_ids=[r.chunk_id for r in records],
            records=records,
            warnings=warnings,
            built_at=_utc_now_iso(),
        )
        self._persist(artifact, vectors.astype(np.float32))
        elapsed = (time.perf_counter() - t0) * 1000
        logger.info(
            "Built dense index for %s: chunks=%s dim=%s duration_ms=%.2f",
            manifest.document_id,
            artifact.chunk_count,
            artifact.embedding_dimension,
            elapsed,
        )
        return artifact, elapsed

    def get_document_index(self, document_id: str) -> DenseDocumentIndexArtifact | None:
        if document_id in self._cache:
            return self._cache[document_id]
        path = self.meta_path(document_id)
        if not path.exists():
            return None
        artifact = DenseDocumentIndexArtifact.model_validate_json(path.read_text(encoding="utf-8"))
        self._cache[document_id] = artifact
        if document_id not in self._vectors:
            vpath = self.vectors_path(document_id)
            if vpath.exists():
                self._vectors[document_id] = np.load(vpath)
        return artifact

    def get_vectors(self, document_id: str) -> np.ndarray | None:
        if document_id in self._vectors:
            return self._vectors[document_id]
        artifact = self.get_document_index(document_id)
        if artifact is None:
            return None
        vpath = self.vectors_path(document_id)
        if not vpath.exists():
            return None
        arr = np.load(vpath)
        self._vectors[document_id] = arr
        return arr

    def remove_document(self, document_id: str) -> bool:
        removed = False
        meta = self.meta_path(document_id)
        vec = self.vectors_path(document_id)
        if meta.exists():
            meta.unlink()
            removed = True
        if vec.exists():
            vec.unlink()
            removed = True
        self._cache.pop(document_id, None)
        self._vectors.pop(document_id, None)
        self._rewrite_registry()
        get_vector_backend(self.settings).delete_document(document_id)
        if removed:
            logger.info("Removed dense index for %s", document_id)
        return removed

    def list_indexed_document_ids(self) -> list[str]:
        return sorted(self._cache.keys())

    def collect(
        self,
        *,
        document_ids: list[str] | None = None,
        section_path_contains: str | None = None,
    ) -> tuple[list[DenseChunkMeta], np.ndarray]:
        ids = document_ids or self.list_indexed_document_ids()
        needle = section_path_contains.casefold() if section_path_contains else None
        metas: list[DenseChunkMeta] = []
        rows: list[np.ndarray] = []
        dim = self.backend.dimension
        for doc_id in ids:
            artifact = self.get_document_index(doc_id)
            vectors = self.get_vectors(doc_id)
            if artifact is None or vectors is None:
                continue
            if artifact.embedding_dimension != dim:
                # Incompatible — skip rather than mix
                logger.warning(
                    "Skipping %s: dim %s != active backend dim %s",
                    doc_id,
                    artifact.embedding_dimension,
                    dim,
                )
                continue
            if artifact.embedding_model_id != self.backend.model_id:
                logger.warning(
                    "Skipping %s: model %s != active %s",
                    doc_id,
                    artifact.embedding_model_id,
                    self.backend.model_id,
                )
                continue
            if vectors.shape[0] != len(artifact.records):
                logger.warning("Skipping %s: vector/record count mismatch", doc_id)
                continue
            for i, rec in enumerate(artifact.records):
                if needle and needle not in rec.section_path.casefold():
                    continue
                metas.append(rec)
                rows.append(vectors[i])
        if not rows:
            return [], np.zeros((0, dim), dtype=np.float32)
        return metas, np.stack(rows, axis=0).astype(np.float32)

    def is_stale(
        self,
        document_id: str,
        *,
        current_chunk_ids: list[str],
        source_sha256: str | None = None,
    ) -> bool:
        artifact = self.get_document_index(document_id)
        if artifact is None:
            return True
        if sorted(artifact.indexed_chunk_ids) != sorted(current_chunk_ids):
            return True
        if source_sha256 and artifact.source_sha256 and artifact.source_sha256 != source_sha256:
            return True
        if artifact.embedding_model_id != self.backend.model_id:
            return True
        if artifact.embedding_dimension != self.backend.dimension:
            return True
        if artifact.embedding_config_version != EMBEDDING_CONFIG_VERSION:
            return True
        if artifact.index_schema_version != DENSE_INDEX_SCHEMA_VERSION:
            return True
        if artifact.normalize_embeddings != self.backend.normalize:
            return True
        rev = self.backend.model_revision
        if rev and artifact.embedding_model_revision and artifact.embedding_model_revision != rev:
            return True
        return False

    def index_dir_bytes(self) -> int:
        total = 0
        if self._registry_path.exists():
            total += self._registry_path.stat().st_size
        for doc_id in self.list_indexed_document_ids():
            for path in (self.meta_path(doc_id), self.vectors_path(doc_id)):
                if path.exists():
                    total += path.stat().st_size
        return total

    def _persist(self, artifact: DenseDocumentIndexArtifact, vectors: np.ndarray) -> None:
        meta_path = self.meta_path(artifact.document_id)
        vec_path = self.vectors_path(artifact.document_id)
        meta_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(meta_path, artifact.model_dump_json(indent=2))
        atomic_save_npy(vec_path, vectors.astype(np.float32))
        self._cache[artifact.document_id] = artifact
        self._vectors[artifact.document_id] = vectors.astype(np.float32)
        self._rewrite_registry()
        # NumPy files remain the default exact-cosine path and comparison baseline.
        # When VECTOR_STORE_BACKEND=qdrant, the same MiniLM vectors are upserted for search.
        get_vector_backend(self.settings).upsert_document(artifact, vectors.astype(np.float32))

    def _rewrite_registry(self) -> None:
        payload = {
            "index_schema_version": DENSE_INDEX_SCHEMA_VERSION,
            "embedding_config_version": EMBEDDING_CONFIG_VERSION,
            "embedding_model_id": self.backend.model_id,
            "embedding_dimension": self.backend.dimension,
            "documents": {
                doc_id: {
                    "chunk_count": art.chunk_count,
                    "built_at": art.built_at,
                    "source_sha256": art.source_sha256,
                    "embedding_model_id": art.embedding_model_id,
                    "embedding_dimension": art.embedding_dimension,
                }
                for doc_id, art in sorted(self._cache.items())
            },
        }
        atomic_write_text(self._registry_path, json.dumps(payload, indent=2))

    def _load_from_disk(self) -> None:
        root = self.settings.documents_dir
        if not root.exists():
            return
        for path in root.glob("*/dense_index.json"):
            try:
                artifact = DenseDocumentIndexArtifact.model_validate_json(
                    path.read_text(encoding="utf-8")
                )
                self._cache[artifact.document_id] = artifact
                vpath = self.vectors_path(artifact.document_id)
                if vpath.exists():
                    self._vectors[artifact.document_id] = np.load(vpath)
            except Exception:
                logger.exception("Failed loading dense index %s", path)
        if self._cache:
            self._rewrite_registry()

    @staticmethod
    def _safe_id(document_id: str) -> str:
        safe = document_id.replace("..", "").replace("/", "").replace("\\", "")
        if safe != document_id or not document_id:
            raise AppError("invalid_document_id", "Invalid document id", status_code=400)
        return safe


def _meta_from_chunk(chunk: ChunkRecord) -> DenseChunkMeta:
    return DenseChunkMeta(
        chunk_id=chunk.chunk_id,
        document_id=chunk.document_id,
        node_id=chunk.node_id,
        parent_node_id=chunk.parent_node_id,
        section_title=chunk.section_title,
        section_path=chunk.section_path,
        physical_page_indices=list(chunk.physical_page_indices),
        page_labels=list(chunk.page_labels),
        start_physical_page_index=chunk.start_physical_page_index,
        end_physical_page_index=chunk.end_physical_page_index,
        text=chunk.text,
        text_hash=chunk.text_hash,
        chunk_index=chunk.chunk_index,
    )


def resolve_device_label(settings: Settings) -> str:
    from app.services.embeddings import resolve_device

    return resolve_device(settings)
