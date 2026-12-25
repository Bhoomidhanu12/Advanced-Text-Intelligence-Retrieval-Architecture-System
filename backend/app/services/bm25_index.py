"""BM25 sparse index lifecycle over M3 chunks.

Implementation: rank_bm25.BM25Okapi (Okapi BM25).
Provisional defaults: k1=1.5, b=0.75 (standard literature defaults; not locked).

Persistence: per-document artifact at documents/{id}/bm25_index.json
plus registry at data/bm25/registry.json for global stats / restart recovery.
Text is stored on IndexedChunkRecord for provenance round-trip; tokens are
persisted to avoid re-tokenizing on every search load.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path

from rank_bm25 import BM25Okapi

from app.config import Settings
from app.errors import AppError
from app.services.atomic import atomic_write_text
from app.models.retrieval import (
    INDEX_SCHEMA_VERSION,
    DocumentIndexArtifact,
    IndexedChunkRecord,
)
from app.models.structure import ChunkManifest, ChunkRecord
from app.services.tokenize import TOKENIZER_VERSION, tokenize

logger = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class BM25IndexService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.k1 = settings.bm25_k1
        self.b = settings.bm25_b
        self._registry_dir = settings.data_dir / "bm25"
        self._registry_dir.mkdir(parents=True, exist_ok=True)
        self._registry_path = self._registry_dir / "registry.json"
        # In-memory cache: document_id -> artifact
        self._cache: dict[str, DocumentIndexArtifact] = {}
        self._load_registry_into_cache()

    def index_path(self, document_id: str) -> Path:
        safe = self._safe_id(document_id)
        return self.settings.documents_dir / safe / "bm25_index.json"

    def build_from_manifest(
        self,
        manifest: ChunkManifest,
        *,
        source_sha256: str | None = None,
    ) -> tuple[DocumentIndexArtifact, float]:
        t0 = time.perf_counter()
        warnings: list[str] = []
        records: list[IndexedChunkRecord] = []
        for chunk in manifest.chunks:
            if not chunk.text or not chunk.text.strip():
                warnings.append(f"Skipped empty chunk {chunk.chunk_id}")
                continue
            tokens = tokenize(chunk.text)
            if not tokens:
                warnings.append(f"Skipped token-empty chunk {chunk.chunk_id}")
                continue
            records.append(_record_from_chunk(chunk, tokens))

        artifact = DocumentIndexArtifact(
            document_id=manifest.document_id,
            index_schema_version=INDEX_SCHEMA_VERSION,
            tokenizer_version=TOKENIZER_VERSION,
            chunking_config_version=manifest.chunking_config_version,
            source_sha256=source_sha256 or manifest.source_sha256,
            bm25_k1=self.k1,
            bm25_b=self.b,
            chunk_count=len(records),
            indexed_chunk_ids=[r.chunk_id for r in records],
            records=records,
            warnings=warnings,
            built_at=_utc_now_iso(),
        )
        self._persist(artifact)
        elapsed_ms = (time.perf_counter() - t0) * 1000
        logger.info(
            "Built BM25 index for %s: chunks=%s duration_ms=%.2f",
            manifest.document_id,
            artifact.chunk_count,
            elapsed_ms,
        )
        return artifact, elapsed_ms

    def get_document_index(self, document_id: str) -> DocumentIndexArtifact | None:
        if document_id in self._cache:
            return self._cache[document_id]
        path = self.index_path(document_id)
        if not path.exists():
            return None
        artifact = DocumentIndexArtifact.model_validate_json(path.read_text(encoding="utf-8"))
        self._cache[document_id] = artifact
        return artifact

    def remove_document(self, document_id: str) -> bool:
        removed = False
        path = self.index_path(document_id)
        if path.exists():
            path.unlink()
            removed = True
        if document_id in self._cache:
            del self._cache[document_id]
            removed = True
        self._rewrite_registry()
        if removed:
            logger.info("Removed BM25 index for %s", document_id)
        return removed

    def list_indexed_document_ids(self) -> list[str]:
        return sorted(self._cache.keys())

    def collect_records(
        self,
        *,
        document_ids: list[str] | None = None,
        section_path_contains: str | None = None,
    ) -> list[IndexedChunkRecord]:
        ids = document_ids or self.list_indexed_document_ids()
        out: list[IndexedChunkRecord] = []
        needle = section_path_contains.casefold() if section_path_contains else None
        for doc_id in ids:
            artifact = self.get_document_index(doc_id)
            if artifact is None:
                continue
            for rec in artifact.records:
                if needle and needle not in rec.section_path.casefold():
                    continue
                out.append(rec)
        return out

    def make_bm25(self, records: list[IndexedChunkRecord]) -> BM25Okapi | None:
        if not records:
            return None
        corpus = [r.tokens for r in records]
        # rank_bm25 uses corpus doc lengths; empty token docs should already be filtered
        return BM25Okapi(corpus, k1=self.k1, b=self.b)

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
        if artifact.tokenizer_version != TOKENIZER_VERSION:
            return True
        if artifact.index_schema_version != INDEX_SCHEMA_VERSION:
            return True
        if artifact.bm25_k1 != self.k1 or artifact.bm25_b != self.b:
            return True
        return False

    def index_dir_bytes(self) -> int:
        total = 0
        if self._registry_path.exists():
            total += self._registry_path.stat().st_size
        for doc_id in self.list_indexed_document_ids():
            path = self.index_path(doc_id)
            if path.exists():
                total += path.stat().st_size
        return total

    def _persist(self, artifact: DocumentIndexArtifact) -> None:
        path = self.index_path(artifact.document_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(path, artifact.model_dump_json(indent=2))
        self._cache[artifact.document_id] = artifact
        self._rewrite_registry()

    def _rewrite_registry(self) -> None:
        payload = {
            "index_schema_version": INDEX_SCHEMA_VERSION,
            "tokenizer_version": TOKENIZER_VERSION,
            "bm25_k1": self.k1,
            "bm25_b": self.b,
            "documents": {
                doc_id: {
                    "chunk_count": art.chunk_count,
                    "built_at": art.built_at,
                    "source_sha256": art.source_sha256,
                }
                for doc_id, art in sorted(self._cache.items())
            },
        }
        atomic_write_text(self._registry_path, json.dumps(payload, indent=2))

    def _load_registry_into_cache(self) -> None:
        # Recover from per-document artifacts under documents_dir
        docs_root = self.settings.documents_dir
        if not docs_root.exists():
            return
        for path in docs_root.glob("*/bm25_index.json"):
            try:
                artifact = DocumentIndexArtifact.model_validate_json(
                    path.read_text(encoding="utf-8")
                )
                self._cache[artifact.document_id] = artifact
            except Exception:
                logger.exception("Failed loading BM25 index %s", path)
        if self._cache:
            self._rewrite_registry()

    @staticmethod
    def _safe_id(document_id: str) -> str:
        safe = document_id.replace("..", "").replace("/", "").replace("\\", "")
        if safe != document_id or not document_id:
            raise AppError("invalid_document_id", "Invalid document id", status_code=400)
        return safe


def _record_from_chunk(chunk: ChunkRecord, tokens: list[str]) -> IndexedChunkRecord:
    return IndexedChunkRecord(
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
        tokens=tokens,
    )


def score_corpus(
    bm25: BM25Okapi,
    query_tokens: list[str],
) -> list[float]:
    if not query_tokens:
        return [0.0] * len(bm25.doc_len)
    return list(bm25.get_scores(query_tokens))
