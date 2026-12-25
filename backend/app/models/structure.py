"""Parsed document structure and chunk models (M2/M3)."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class HeadingSource(str, Enum):
    native_bookmark = "native_bookmark"
    inferred_heading = "inferred_heading"
    page_unit = "page_unit"


class NodeType(str, Enum):
    document = "document"
    chapter = "chapter"
    section = "section"
    subsection = "subsection"
    leaf_section = "leaf_section"


class PageInfo(BaseModel):
    physical_page_index: int  # 0-based
    printed_page_label: str | None = None
    char_count: int = 0


class StructureNode(BaseModel):
    node_id: str
    document_id: str
    parent_node_id: str | None = None
    title: str
    level: int
    node_type: NodeType
    start_physical_page_index: int
    end_physical_page_index: int
    start_page_label: str | None = None
    end_page_label: str | None = None
    source: HeadingSource
    confidence: str | None = None  # high|medium|low when inferred/uncertain
    children: list[str] = Field(default_factory=list)

    # Backward-compatible aliases used by early M2 consumers
    @property
    def parent_id(self) -> str | None:
        return self.parent_node_id

    @property
    def start_page(self) -> int:
        return self.start_physical_page_index

    @property
    def end_page(self) -> int:
        return self.end_physical_page_index


class ParseResult(BaseModel):
    document_id: str
    page_count: int
    pages: list[PageInfo]
    nodes: list[StructureNode]
    warnings: list[str] = Field(default_factory=list)
    structure_confidence: str  # high | medium | low
    has_native_bookmarks: bool
    text_extractable: bool
    hierarchy_strategy: str = "native_preferred"
    # Canonical page texts in physical order (for offsets / chunking)
    page_texts: list[str] = Field(default_factory=list)
    # Optional M11.2 parser metadata (backward compatible; defaults for old payloads)
    parser_backend: str | None = None
    parser_model: str | None = None
    parser_version: str | None = None
    extraction_duration_ms: float | None = None
    pages_with_text: int | None = None
    empty_pages: int | None = None
    ocr_status: str | None = None


class ChunkRecord(BaseModel):
    chunk_id: str
    document_id: str
    node_id: str
    parent_node_id: str | None = None
    section_title: str
    section_path: str
    physical_page_indices: list[int]
    page_labels: list[str | None]
    start_physical_page_index: int
    end_physical_page_index: int
    text: str
    text_hash: str
    chunk_index: int
    # Offsets into canonical document text (pages joined by FORM FEED \f)
    source_start_offset: int
    source_end_offset: int
    chunking_strategy: str
    chunking_config_version: str
    offsets_coordinate_system: str = "canonical_document_text_v1"


class ChunkManifest(BaseModel):
    document_id: str
    chunking_strategy: str
    chunking_config_version: str
    max_chars: int
    overlap: int
    chunk_count: int
    warnings: list[str] = Field(default_factory=list)
    chunks: list[ChunkRecord]
    # Document identity hash of source PDF bytes (from metadata) for change detection notes
    source_sha256: str | None = None
