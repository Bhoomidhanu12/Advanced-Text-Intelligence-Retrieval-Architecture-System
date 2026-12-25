"""Document storage facade.

PDFs stay on the local filesystem. Metadata, parse results and chunk manifests
use the configured catalog backend. The default remains filesystem JSON so the
current application keeps working. PostgreSQL is an optional durable catalog.
"""

from __future__ import annotations

import logging
import shutil
from datetime import datetime, timezone
from pathlib import Path

from app.config import Settings
from app.errors import AppError
from app.services.atomic import atomic_write_bytes, atomic_write_text
from app.models.documents import DocumentMetadata, ProcessingStatus
from app.models.structure import ChunkManifest, ChunkRecord, ParseResult
from app.services.storage_factory import (
    filesystem_catalog,
    get_metadata_backend,
    migrate_filesystem_catalog,
)

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class DocumentStore:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.settings.documents_dir.mkdir(parents=True, exist_ok=True)
        self.settings.metadata_dir.mkdir(parents=True, exist_ok=True)
        self._files = filesystem_catalog(settings)
        self._catalog = get_metadata_backend(settings)
        migrate_filesystem_catalog(settings)

    def _meta_path(self, document_id: str) -> Path:
        # document_id is UUID hex — never use user filename in paths
        safe = document_id.replace("..", "").replace("/", "").replace("\\", "")
        if safe != document_id or not document_id:
            raise AppError("invalid_document_id", "Invalid document id", status_code=400)
        return self.settings.metadata_dir / f"{safe}.json"

    def _doc_dir(self, document_id: str) -> Path:
        safe = document_id.replace("..", "").replace("/", "").replace("\\", "")
        if safe != document_id or not document_id:
            raise AppError("invalid_document_id", "Invalid document id", status_code=400)
        return self.settings.documents_dir / safe

    def artifact_path(self, document_id: str, filename: str) -> Path:
        return self._doc_dir(document_id) / filename

    def pdf_path(self, document_id: str) -> Path:
        return self._doc_dir(document_id) / "original.pdf"

    def save_new(
        self,
        document_id: str,
        original_filename: str,
        content_type: str,
        data: bytes,
        sha256: str,
        profile: str,
    ) -> DocumentMetadata:
        doc_dir = self._doc_dir(document_id)
        doc_dir.mkdir(parents=True, exist_ok=False)
        pdf_path = self.pdf_path(document_id)
        atomic_write_bytes(pdf_path, data)

        now = _utc_now()
        meta = DocumentMetadata(
            document_id=document_id,
            original_filename=original_filename,
            content_type=content_type,
            size_bytes=len(data),
            sha256=sha256,
            status=ProcessingStatus.uploaded,
            created_at=now,
            updated_at=now,
            profile=profile,
        )
        self.write_metadata(meta)
        logger.info("Stored document %s (%s bytes)", document_id, len(data))
        return meta

    def write_metadata(self, meta: DocumentMetadata) -> None:
        meta.updated_at = _utc_now()
        if self._keep_filesystem_copy():
            self._files.write_metadata(meta)
        if self._catalog.name != "filesystem" or not self._keep_filesystem_copy():
            self._catalog.write_metadata(meta)

    def get_metadata(self, document_id: str) -> DocumentMetadata:
        meta = self._catalog.read_metadata(document_id)
        if meta is None and self._catalog.name != "filesystem":
            meta = self._files.read_metadata(document_id)
            if meta is not None:
                self._catalog.write_metadata(meta)
        if meta is None:
            raise AppError("document_not_found", "Document not found", status_code=404)
        return meta

    def list_metadata(self) -> list[DocumentMetadata]:
        items = {m.document_id: m for m in self._catalog.list_metadata()}
        if self._catalog.name != "filesystem":
            for meta in self._files.list_metadata():
                items.setdefault(meta.document_id, meta)
        return [items[k] for k in sorted(items)]

    def delete(self, document_id: str) -> None:
        meta_path = self._meta_path(document_id)
        doc_dir = self._doc_dir(document_id)
        catalog_hit = self._catalog.read_metadata(document_id) is not None
        file_hit = self._files.read_metadata(document_id) is not None
        if not catalog_hit and not file_hit and not meta_path.exists() and not doc_dir.exists():
            raise AppError("document_not_found", "Document not found", status_code=404)
        # Ensure BM25 + dense registries drop this document even if rmtree removes artifacts
        self.invalidate_index(document_id)
        self.invalidate_dense_index(document_id)
        self.delete_evidence(document_id)
        if doc_dir.exists():
            shutil.rmtree(doc_dir)
        if meta_path.exists():
            meta_path.unlink()
        self._files.delete_document(document_id)
        if self._catalog.name != "filesystem":
            self._catalog.delete_document(document_id)
        logger.info("Deleted document %s", document_id)

    def mark_failed(self, document_id: str, code: str, message: str) -> DocumentMetadata:
        meta = self.get_metadata(document_id)
        meta.status = ProcessingStatus.failed
        meta.error_code = code
        meta.error_message = message
        self.write_metadata(meta)
        return meta

    def mark_ready(self, document_id: str, page_count: int, warnings: list[str] | None = None) -> DocumentMetadata:
        meta = self.get_metadata(document_id)
        meta.status = ProcessingStatus.ready
        meta.page_count = page_count
        meta.error_code = None
        meta.error_message = None
        if warnings:
            meta.warnings = warnings
        self.write_metadata(meta)
        return meta

    def parse_path(self, document_id: str) -> Path:
        return self._doc_dir(document_id) / "parse.json"

    def save_parse_result(self, result: ParseResult) -> None:
        path = self.parse_path(result.document_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        if self._keep_filesystem_copy():
            self._files.write_parse(result)
        if self._catalog.name != "filesystem" or not self._keep_filesystem_copy():
            self._catalog.write_parse(result)
        # Reparse invalidates derived chunks + sparse/dense indexes (document identity retained)
        self.invalidate_chunks(result.document_id)
        self.invalidate_index(result.document_id)
        self.invalidate_dense_index(result.document_id)
        self.invalidate_evidence(result.document_id)
        meta = self.get_metadata(result.document_id)
        meta.parse_status = "parsed"
        meta.structure_confidence = result.structure_confidence
        meta.chunk_status = None
        meta.chunk_count = None
        meta.index_status = None
        meta.indexed_chunk_count = None
        meta.dense_index_status = None
        meta.dense_indexed_chunk_count = None
        meta.warnings = list(dict.fromkeys([*meta.warnings, *result.warnings]))
        meta.page_count = result.page_count
        self.write_metadata(meta)

    def get_parse_result(self, document_id: str) -> ParseResult:
        result = self._catalog.read_parse(document_id)
        if result is None and self._catalog.name != "filesystem":
            result = self._files.read_parse(document_id)
            if result is not None:
                self._catalog.write_parse(result)
        if result is None:
            raise AppError("parse_not_found", "Parse result not found; run parse first", status_code=404)
        return result

    def chunks_path(self, document_id: str) -> Path:
        return self._doc_dir(document_id) / "chunks.json"

    def invalidate_chunks(self, document_id: str) -> None:
        path = self.chunks_path(document_id)
        existed = path.exists()
        self._files.delete_chunks(document_id)
        if self._catalog.name != "filesystem":
            self._catalog.delete_chunks(document_id)
        if existed:
            logger.info("Invalidated chunks for %s after reparse", document_id)

    def invalidate_index(self, document_id: str) -> None:
        """Remove BM25 index artifact + registry entry for a document."""
        from app.services.bm25_index import BM25IndexService

        BM25IndexService(self.settings).remove_document(document_id)

    def invalidate_dense_index(self, document_id: str) -> None:
        """Remove dense vector index artifact + registry entry for a document."""
        from app.services.dense_index import DenseIndexService
        from app.services.embeddings import get_embedding_backend

        DenseIndexService(self.settings, get_embedding_backend(self.settings)).remove_document(
            document_id
        )

    def invalidate_evidence(self, document_id: str) -> None:
        from app.services.evidence_store import EvidenceStore

        EvidenceStore(self.settings).invalidate_document(document_id)

    def delete_evidence(self, document_id: str) -> None:
        from app.services.agent.trace_store import AgentTraceStore
        from app.services.evidence_store import EvidenceStore

        EvidenceStore(self.settings).delete_document(document_id)
        AgentTraceStore(self.settings).delete_for_document(document_id)

    def save_chunks(self, manifest: ChunkManifest) -> None:
        path = self.chunks_path(manifest.document_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Chunk identity may change — invalidate prior evidence before writing
        self.invalidate_evidence(manifest.document_id)
        if self._keep_filesystem_copy():
            self._files.write_chunks(manifest)
        if self._catalog.name != "filesystem" or not self._keep_filesystem_copy():
            self._catalog.write_chunks(manifest)
        meta = self.get_metadata(manifest.document_id)
        meta.chunk_status = "chunked"
        meta.chunk_count = manifest.chunk_count
        meta.warnings = list(dict.fromkeys([*meta.warnings, *manifest.warnings]))
        self.write_metadata(meta)
        # Incremental index update: replace document's sparse records with latest chunks
        self._refresh_bm25_index(manifest, source_sha256=meta.sha256)
        # Dense: rebuild only if a dense index already exists (avoid surprise model loads)
        self._refresh_dense_index_if_present(manifest, source_sha256=meta.sha256)

    def _refresh_bm25_index(self, manifest: ChunkManifest, *, source_sha256: str) -> None:
        from app.services.bm25_index import BM25IndexService

        index = BM25IndexService(self.settings)
        artifact, _ = index.build_from_manifest(manifest, source_sha256=source_sha256)
        meta = self.get_metadata(manifest.document_id)
        meta.index_status = "indexed"
        meta.indexed_chunk_count = artifact.chunk_count
        meta.warnings = list(dict.fromkeys([*meta.warnings, *artifact.warnings]))
        self.write_metadata(meta)

    def _refresh_dense_index_if_present(
        self, manifest: ChunkManifest, *, source_sha256: str
    ) -> None:
        from app.services.dense_index import DenseIndexService
        from app.services.embeddings import get_embedding_backend

        backend = get_embedding_backend(self.settings)
        index = DenseIndexService(self.settings, backend)
        if index.get_document_index(manifest.document_id) is None:
            return
        if backend.kind == "unavailable":
            # Cannot rebuild without the real backend. Leave the old artifact in place: its
            # chunk ids no longer match, so is_stale() reports it and hybrid returns 409.
            meta = self.get_metadata(manifest.document_id)
            # The retained artifact no longer matches the new chunks: do not keep advertising it
            # as a completed dense index. (Artifact kept on disk; no staleness is computed.)
            meta.dense_index_status = None
            meta.dense_indexed_chunk_count = None
            meta.warnings = list(
                dict.fromkeys(
                    [
                        *meta.warnings,
                        "Dense index not refreshed: embedding backend unavailable "
                        f"({getattr(backend, 'load_error_code', 'unavailable')}). "
                        "Rebuild the dense index once it is available.",
                    ]
                )
            )
            self.write_metadata(meta)
            return
        artifact, _ = index.build_from_manifest(manifest, source_sha256=source_sha256)
        meta = self.get_metadata(manifest.document_id)
        meta.dense_index_status = "indexed"
        meta.dense_indexed_chunk_count = artifact.chunk_count
        meta.warnings = list(dict.fromkeys([*meta.warnings, *artifact.warnings]))
        self.write_metadata(meta)

    def get_chunks(self, document_id: str) -> ChunkManifest:
        manifest = self._catalog.read_chunks(document_id)
        if manifest is None and self._catalog.name != "filesystem":
            manifest = self._files.read_chunks(document_id)
            if manifest is not None:
                self._catalog.write_chunks(manifest)
        if manifest is None:
            raise AppError(
                "chunks_not_found",
                "Chunks not found; run chunk generation first",
                status_code=404,
            )
        return manifest

    def _keep_filesystem_copy(self) -> bool:
        return (
            self.settings.document_metadata_backend == "filesystem"
            or self.settings.storage_dual_write_filesystem
        )

    def get_chunk(self, document_id: str, chunk_id: str) -> ChunkRecord:
        manifest = self.get_chunks(document_id)
        for chunk in manifest.chunks:
            if chunk.chunk_id == chunk_id:
                return chunk
        raise AppError("chunk_not_found", "Chunk not found", status_code=404)
