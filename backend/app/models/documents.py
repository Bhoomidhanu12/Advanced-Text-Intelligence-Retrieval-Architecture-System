"""Document domain models."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class ProcessingStatus(str, Enum):
    uploaded = "uploaded"
    validating = "validating"
    ready = "ready"
    failed = "failed"
    deleted = "deleted"


class DocumentMetadata(BaseModel):
    document_id: str
    original_filename: str
    content_type: str
    size_bytes: int
    sha256: str
    status: ProcessingStatus = ProcessingStatus.uploaded
    created_at: datetime
    updated_at: datetime
    page_count: int | None = None
    error_code: str | None = None
    error_message: str | None = None
    profile: str = "cpu"
    parse_status: str | None = None
    structure_confidence: str | None = None
    chunk_status: str | None = None
    chunk_count: int | None = None
    index_status: str | None = None
    indexed_chunk_count: int | None = None
    dense_index_status: str | None = None
    dense_indexed_chunk_count: int | None = None
    warnings: list[str] = Field(default_factory=list)
    extra: dict[str, Any] = Field(default_factory=dict)


StageState = Literal["not_run", "recorded", "missing_artifact", "unknown"]


class StageStatus(BaseModel):
    """One pipeline stage, as established from stored metadata and an on-disk artifact check.

    - not_run:          metadata for the stage is null (never run, or reset by a reparse/rechunk)
    - recorded:         completion metadata exists AND the stage's artifact file exists
    - missing_artifact: completion metadata exists but the artifact file is absent
    - unknown:          metadata holds a value this API does not recognise as completion

    "recorded" does NOT mean the artifact is fresh against the current chunks, that models are
    available, or that retrieval will succeed. No staleness is computed.
    """

    state: StageState
    source: Literal["metadata", "metadata+artifact_check"]
    recorded_status: str | None = None
    count: int | None = None
    artifact_checked: bool = False
    note: str | None = None


class PipelineStatus(BaseModel):
    parse: StageStatus
    chunks: StageStatus
    bm25: StageStatus
    dense: StageStatus
    note: str = (
        "Derived from stored metadata plus a file-existence check; no models are loaded and no "
        "index freshness is computed. 'recorded' is not a guarantee that search will succeed."
    )


class DocumentSummary(BaseModel):
    document_id: str
    original_filename: str
    size_bytes: int
    status: ProcessingStatus
    created_at: datetime
    page_count: int | None = None
    error_message: str | None = None
    # --- additive pipeline fields (null = not recorded) ---
    parse_status: str | None = None
    structure_confidence: str | None = None
    chunk_status: str | None = None
    chunk_count: int | None = None
    index_status: str | None = None
    indexed_chunk_count: int | None = None
    dense_index_status: str | None = None
    dense_indexed_chunk_count: int | None = None
    pipeline: PipelineStatus | None = None


class DocumentDetail(DocumentMetadata):
    """GET /documents/{id}: DocumentMetadata plus the derived pipeline object (additive)."""

    pipeline: PipelineStatus | None = None


class DocumentListResponse(BaseModel):
    documents: list[DocumentSummary]
    count: int
