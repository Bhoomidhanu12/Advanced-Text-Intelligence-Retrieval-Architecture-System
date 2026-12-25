"""Document structure and chunking APIs (M3)."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.api.dependencies import get_store
from app.config import Settings, get_settings
from app.errors import AppError
from app.models.structure import (
    ChunkManifest,
    ChunkRecord,
    PageInfo,
    ParseResult,
    StructureNode,
)
from app.services.chunking import generate_chunks
from app.services.storage import DocumentStore

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/documents", tags=["structure"])


class StructureResponse(BaseModel):
    document_id: str
    page_count: int
    pages: list[PageInfo]
    nodes: list[StructureNode]
    warnings: list[str] = Field(default_factory=list)
    structure_confidence: str
    has_native_bookmarks: bool
    text_extractable: bool
    hierarchy_strategy: str


class SectionListResponse(BaseModel):
    document_id: str
    sections: list[StructureNode]
    count: int


class ChunkListResponse(BaseModel):
    document_id: str
    chunking_strategy: str
    chunking_config_version: str
    max_chars: int
    overlap: int
    chunk_count: int
    warnings: list[str] = Field(default_factory=list)
    chunks: list[ChunkRecord]


class ChunkProvenanceResponse(BaseModel):
    chunk_id: str
    document_id: str
    node_id: str
    parent_node_id: str | None
    section_title: str
    section_path: str
    physical_page_indices: list[int]
    page_labels: list[str | None]
    start_physical_page_index: int
    end_physical_page_index: int
    source_start_offset: int
    source_end_offset: int
    offsets_coordinate_system: str
    text_hash: str
    chunk_index: int
    chunking_strategy: str
    chunking_config_version: str
    text_preview: str


def _structure_from_parse(parse: ParseResult) -> StructureResponse:
    return StructureResponse(
        document_id=parse.document_id,
        page_count=parse.page_count,
        pages=parse.pages,
        nodes=parse.nodes,
        warnings=parse.warnings,
        structure_confidence=parse.structure_confidence,
        has_native_bookmarks=parse.has_native_bookmarks,
        text_extractable=parse.text_extractable,
        hierarchy_strategy=parse.hierarchy_strategy,
    )


@router.get("/{document_id}/structure", response_model=StructureResponse)
def get_structure(document_id: str, store: DocumentStore = Depends(get_store)) -> StructureResponse:
    """Retrieve document hierarchy (requires prior parse)."""
    store.get_metadata(document_id)
    parse = store.get_parse_result(document_id)
    return _structure_from_parse(parse)


@router.post("/{document_id}/structure", response_model=StructureResponse)
def ensure_structure(
    document_id: str,
    store: DocumentStore = Depends(get_store),
) -> StructureResponse:
    """Return existing structure or trigger parse if missing."""
    from app.services.parsing import parse_pdf

    store.get_metadata(document_id)
    try:
        parse = store.get_parse_result(document_id)
    except AppError as exc:
        if exc.code != "parse_not_found":
            raise
        pdf = store.pdf_path(document_id)
        if not pdf.exists():
            raise AppError("pdf_missing", "Stored PDF file is missing", status_code=404) from exc
        parse = parse_pdf(document_id, str(pdf))
        store.save_parse_result(parse)
        logger.info("Generated structure via parse for %s", document_id)
    return _structure_from_parse(parse)


@router.get("/{document_id}/sections", response_model=SectionListResponse)
def list_sections(document_id: str, store: DocumentStore = Depends(get_store)) -> SectionListResponse:
    store.get_metadata(document_id)
    parse = store.get_parse_result(document_id)
    return SectionListResponse(
        document_id=document_id,
        sections=parse.nodes,
        count=len(parse.nodes),
    )


@router.post("/{document_id}/chunks", response_model=ChunkManifest)
def create_chunks(
    document_id: str,
    max_chars: int | None = Query(default=None, ge=64, le=50_000),
    overlap: int | None = Query(default=None, ge=0, le=10_000),
    force: bool = Query(default=False),
    store: DocumentStore = Depends(get_store),
    settings: Settings = Depends(get_settings),
) -> ChunkManifest:
    meta = store.get_metadata(document_id)
    parse = store.get_parse_result(document_id)

    use_max = max_chars if max_chars is not None else settings.chunk_max_chars
    use_overlap = overlap if overlap is not None else settings.chunk_overlap

    if not force:
        try:
            existing = store.get_chunks(document_id)
            if (
                existing.max_chars == use_max
                and existing.overlap == use_overlap
                and existing.source_sha256 == meta.sha256
            ):
                logger.info("Returning cached chunks for %s", document_id)
                return existing
        except AppError as exc:
            if exc.code != "chunks_not_found":
                raise

    try:
        manifest = generate_chunks(
            parse,
            max_chars=use_max,
            overlap=use_overlap,
            source_sha256=meta.sha256,
        )
    except AppError:
        raise
    except Exception as exc:
        logger.exception("Chunk generation failed for %s", document_id)
        raise AppError(
            "chunk_generation_failed",
            f"Chunk generation failed: {exc}",
            status_code=500,
        ) from exc

    store.save_chunks(manifest)
    logger.info(
        "Chunked %s: chunks=%s max_chars=%s overlap=%s",
        document_id,
        manifest.chunk_count,
        use_max,
        use_overlap,
    )
    return manifest


@router.get("/{document_id}/chunks", response_model=ChunkListResponse)
def list_chunks(document_id: str, store: DocumentStore = Depends(get_store)) -> ChunkListResponse:
    store.get_metadata(document_id)
    manifest = store.get_chunks(document_id)
    return ChunkListResponse(
        document_id=manifest.document_id,
        chunking_strategy=manifest.chunking_strategy,
        chunking_config_version=manifest.chunking_config_version,
        max_chars=manifest.max_chars,
        overlap=manifest.overlap,
        chunk_count=manifest.chunk_count,
        warnings=manifest.warnings,
        chunks=manifest.chunks,
    )


@router.get("/{document_id}/chunks/{chunk_id}", response_model=ChunkRecord)
def get_chunk(
    document_id: str,
    chunk_id: str,
    store: DocumentStore = Depends(get_store),
) -> ChunkRecord:
    store.get_metadata(document_id)
    return store.get_chunk(document_id, chunk_id)


@router.get(
    "/{document_id}/chunks/{chunk_id}/provenance",
    response_model=ChunkProvenanceResponse,
)
def get_chunk_provenance(
    document_id: str,
    chunk_id: str,
    store: DocumentStore = Depends(get_store),
) -> ChunkProvenanceResponse:
    store.get_metadata(document_id)
    chunk = store.get_chunk(document_id, chunk_id)
    preview = chunk.text if len(chunk.text) <= 240 else chunk.text[:240] + "…"
    return ChunkProvenanceResponse(
        chunk_id=chunk.chunk_id,
        document_id=chunk.document_id,
        node_id=chunk.node_id,
        parent_node_id=chunk.parent_node_id,
        section_title=chunk.section_title,
        section_path=chunk.section_path,
        physical_page_indices=chunk.physical_page_indices,
        page_labels=chunk.page_labels,
        start_physical_page_index=chunk.start_physical_page_index,
        end_physical_page_index=chunk.end_physical_page_index,
        source_start_offset=chunk.source_start_offset,
        source_end_offset=chunk.source_end_offset,
        offsets_coordinate_system=chunk.offsets_coordinate_system,
        text_hash=chunk.text_hash,
        chunk_index=chunk.chunk_index,
        chunking_strategy=chunk.chunking_strategy,
        chunking_config_version=chunk.chunking_config_version,
        text_preview=preview,
    )
