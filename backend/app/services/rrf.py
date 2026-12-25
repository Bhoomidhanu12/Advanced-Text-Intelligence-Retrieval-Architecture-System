"""Reciprocal Rank Fusion (RRF) for hybrid retrieval (M6).

score(chunk) = Σ 1 / (k + rank_r) over retrievers r that return the chunk.

RRF scores are rank-fusion scores — not probabilities, calibrated confidence,
or comparable absolute relevance units across queries.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.models.retrieval import (
    RETRIEVAL_METHOD_BM25,
    RETRIEVAL_METHOD_DENSE,
    RETRIEVAL_METHOD_HYBRID,
    RetrievalHit,
)


@dataclass
class _Acc:
    hit: RetrievalHit
    hybrid_score: float = 0.0
    bm25_rank: int | None = None
    dense_rank: int | None = None
    bm25_score: float | None = None
    dense_score: float | None = None
    contributors: list[str] = field(default_factory=list)


def reciprocal_rank_fusion(
    *,
    bm25_hits: list[RetrievalHit],
    dense_hits: list[RetrievalHit],
    k: int = 60,
    top_k: int = 10,
) -> list[RetrievalHit]:
    """Fuse two independently ranked lists by stable chunk_id.

    Ranks are taken from each hit's ``rank`` field (1-based).
    Missing lists contribute nothing (not a zero score).
    Tie-break: higher hybrid_score, then lower chunk_id.
    """
    if k < 1:
        raise ValueError("rrf k must be >= 1")
    if top_k < 1:
        raise ValueError("top_k must be >= 1")

    acc: dict[str, _Acc] = {}

    def _contribute(hits: list[RetrievalHit], retriever: str) -> None:
        for hit in hits:
            cid = hit.chunk_id
            contribution = 1.0 / (k + hit.rank)
            if cid not in acc:
                # Clone base provenance from first appearance
                base = hit.model_copy(deep=True)
                acc[cid] = _Acc(hit=base)
            entry = acc[cid]
            entry.hybrid_score += contribution
            if retriever not in entry.contributors:
                entry.contributors.append(retriever)
            if retriever == RETRIEVAL_METHOD_BM25:
                entry.bm25_rank = hit.rank
                entry.bm25_score = hit.bm25_score if hit.bm25_score is not None else hit.score
            elif retriever == RETRIEVAL_METHOD_DENSE:
                entry.dense_rank = hit.rank
                entry.dense_score = hit.dense_score if hit.dense_score is not None else hit.score
                # Prefer denser text/provenance already present; fill gaps from dense hit
                _fill_missing_provenance(entry.hit, hit)

    _contribute(bm25_hits, RETRIEVAL_METHOD_BM25)
    _contribute(dense_hits, RETRIEVAL_METHOD_DENSE)

    ordered = sorted(
        acc.values(),
        key=lambda e: (-e.hybrid_score, e.hit.chunk_id),
    )[:top_k]

    results: list[RetrievalHit] = []
    for rank, entry in enumerate(ordered, start=1):
        hit = entry.hit
        hit.rank = rank
        hit.score = entry.hybrid_score
        hit.score_type = "rrf"
        hit.hybrid_score = entry.hybrid_score
        hit.bm25_rank = entry.bm25_rank
        hit.dense_rank = entry.dense_rank
        hit.bm25_score = entry.bm25_score
        hit.dense_score = entry.dense_score
        hit.contributing_retrievers = list(entry.contributors)
        hit.retrieval_method = RETRIEVAL_METHOD_HYBRID
        results.append(hit)
    return results


def rrf_contribution(rank: int, k: int = 60) -> float:
    """Single-list RRF contribution for a 1-based rank."""
    return 1.0 / (k + rank)


def _fill_missing_provenance(target: RetrievalHit, source: RetrievalHit) -> None:
    if not target.text and source.text:
        target.text = source.text
    if not target.section_path and source.section_path:
        target.section_path = source.section_path
    if not target.section_title and source.section_title:
        target.section_title = source.section_title
    if target.source_start_offset is None and source.source_start_offset is not None:
        target.source_start_offset = source.source_start_offset
    if target.source_end_offset is None and source.source_end_offset is not None:
        target.source_end_offset = source.source_end_offset
