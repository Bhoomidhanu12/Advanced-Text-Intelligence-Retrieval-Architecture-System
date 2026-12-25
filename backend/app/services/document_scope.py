"""Keep pipeline results inside the caller's document selection.

Retrievers already filter natively (BM25 corpus selection, Qdrant payload filter, NumPy
collect). This guard re-checks each later hand-off so that a faulty index or vector store
cannot leak another document's text into an answer.
"""

from __future__ import annotations

import logging
from typing import Protocol, Sequence, TypeVar

logger = logging.getLogger(__name__)


class _HasDocumentId(Protocol):
    document_id: str


T = TypeVar("T", bound=_HasDocumentId)


def restrict_to_documents(
    items: Sequence[T],
    document_ids: Sequence[str] | None,
    *,
    stage: str,
    warnings: list[str],
) -> list[T]:
    """Drop items from unselected documents. An empty selection means "unscoped" (legacy APIs)."""
    if not document_ids:
        return list(items)
    allowed = set(document_ids)
    kept = [item for item in items if item.document_id in allowed]
    dropped = len(items) - len(kept)
    if dropped:
        logger.error("Dropped %s out-of-selection result(s) at %s", dropped, stage)
        warnings.append(f"Dropped {dropped} result(s) from unselected documents at {stage}")
    return kept
