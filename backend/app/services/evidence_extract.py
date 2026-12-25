"""Evidence extraction from retrieval hits (M8).

Default mode: full-chunk. Sentence-level extraction is deferred unless boundaries
are reliable — uncertain splits must not fabricate offsets.
"""

from __future__ import annotations

import logging

from app.models.evidence import EvidenceRecord, EvidenceValidationStatus
from app.models.retrieval import RetrievalHit
from app.services.ids import stable_evidence_id, text_hash

logger = logging.getLogger(__name__)


def extract_from_hits(
    hits: list[RetrievalHit],
    *,
    query: str,
    extraction_mode: str = "chunk",
    evidence_top_k: int = 10,
) -> list[EvidenceRecord]:
    if extraction_mode != "chunk":
        # Only chunk mode is production-safe in M8
        logger.warning("Unsupported extraction_mode=%s; using chunk", extraction_mode)
        extraction_mode = "chunk"

    seen_chunk_keys: set[str] = set()
    records: list[EvidenceRecord] = []
    for hit in hits:
        if not hit.text or not hit.text.strip():
            # Defer to validation as invalid empty evidence
            key = f"{hit.document_id}:{hit.chunk_id}:empty"
            if key in seen_chunk_keys:
                continue
            seen_chunk_keys.add(key)
            th = text_hash("")
            eid = stable_evidence_id(
                hit.document_id,
                chunk_id=hit.chunk_id,
                source_start_offset=hit.source_start_offset,
                source_end_offset=hit.source_end_offset,
                text_hash_value=th,
            )
            records.append(
                _record_from_hit(
                    hit,
                    evidence_id=eid,
                    source_text="",
                    text_hash_value=th,
                    query=query,
                    extraction_mode=extraction_mode,
                    extra_warnings=["Empty source text from retrieval hit"],
                )
            )
            continue

        # Deduplicate same chunk + same offset span
        key = (
            f"{hit.document_id}:{hit.chunk_id}:"
            f"{hit.source_start_offset}:{hit.source_end_offset}:{text_hash(hit.text)}"
        )
        if key in seen_chunk_keys:
            continue
        seen_chunk_keys.add(key)

        th = text_hash(hit.text)
        eid = stable_evidence_id(
            hit.document_id,
            chunk_id=hit.chunk_id,
            source_start_offset=hit.source_start_offset,
            source_end_offset=hit.source_end_offset,
            text_hash_value=th,
        )
        records.append(
            _record_from_hit(
                hit,
                evidence_id=eid,
                source_text=hit.text,  # exact preservation — no rewrite
                text_hash_value=th,
                query=query,
                extraction_mode=extraction_mode,
            )
        )
        if len(records) >= evidence_top_k:
            break
    return records


def _record_from_hit(
    hit: RetrievalHit,
    *,
    evidence_id: str,
    source_text: str,
    text_hash_value: str,
    query: str,
    extraction_mode: str,
    extra_warnings: list[str] | None = None,
) -> EvidenceRecord:
    warnings = list(extra_warnings or [])
    if not hit.section_title:
        warnings.append("Missing section_title")
    if not hit.section_path:
        warnings.append("Missing section_path")
    if not hit.physical_page_indices:
        warnings.append("Missing physical_page_indices")
    if hit.page_labels and all(label is None for label in hit.page_labels):
        warnings.append("Printed page labels unavailable")
    if hit.source_start_offset is None or hit.source_end_offset is None:
        warnings.append("Character offsets unavailable")

    return EvidenceRecord(
        evidence_id=evidence_id,
        document_id=hit.document_id,
        chunk_id=hit.chunk_id,
        node_id=hit.node_id,
        section_title=hit.section_title or None,
        section_path=hit.section_path or None,
        source_text=source_text,
        physical_page_indices=list(hit.physical_page_indices or []),
        page_labels=list(hit.page_labels or []),
        start_physical_page_index=hit.start_physical_page_index,
        end_physical_page_index=hit.end_physical_page_index,
        source_start_offset=hit.source_start_offset,
        source_end_offset=hit.source_end_offset,
        text_hash=text_hash_value,
        extraction_mode=extraction_mode,
        retrieval_method=hit.retrieval_method,
        bm25_rank=hit.bm25_rank,
        dense_rank=hit.dense_rank,
        bm25_score=hit.bm25_score,
        dense_score=hit.dense_score,
        hybrid_score=hit.hybrid_score,
        rerank_score=hit.rerank_score,
        rerank_rank=hit.rerank_rank,
        contributing_retrievers=list(hit.contributing_retrievers or []),
        validation_status=EvidenceValidationStatus.valid,  # set by validator
        warnings=warnings,
        query=query,
        stale=False,
    )
