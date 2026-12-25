"""Section-aware chunking with stable IDs and provenance (M3)."""

from __future__ import annotations

import logging
import re

from app.errors import AppError
from app.models.structure import ChunkManifest, ChunkRecord, ParseResult, StructureNode
from app.services.ids import CHUNKING_CONFIG_VERSION, stable_chunk_id, text_hash
from app.services.parsing import PAGE_SEPARATOR, build_canonical_text, page_offset_map

logger = logging.getLogger(__name__)

CHUNKING_STRATEGY = "section_aware_v1"


def generate_chunks(
    parse: ParseResult,
    *,
    max_chars: int = 1200,
    overlap: int = 150,
    source_sha256: str | None = None,
) -> ChunkManifest:
    if max_chars < 64:
        raise AppError("invalid_chunk_config", "max_chars must be >= 64", status_code=400)
    if overlap < 0 or overlap >= max_chars:
        raise AppError(
            "invalid_chunk_config",
            "overlap must be >= 0 and < max_chars",
            status_code=400,
        )

    if parse.page_count > 0 and not parse.page_texts:
        raise AppError(
            "parse_incomplete",
            "Parse result missing page_texts; re-run parse",
            status_code=400,
        )

    warnings: list[str] = list(parse.warnings[:]) if parse.warnings else []
    if parse.structure_confidence == "low":
        warnings.append("Low structure confidence; chunks may be page-unit based")

    by_id = {n.node_id: n for n in parse.nodes}
    content_nodes = _content_nodes(parse.nodes)
    content_nodes = _append_orphan_page_nodes(parse, content_nodes, warnings)

    if not content_nodes:
        warnings.append("No content nodes; no chunks generated")
        return ChunkManifest(
            document_id=parse.document_id,
            chunking_strategy=CHUNKING_STRATEGY,
            chunking_config_version=CHUNKING_CONFIG_VERSION,
            max_chars=max_chars,
            overlap=overlap,
            chunk_count=0,
            warnings=_dedupe(warnings),
            chunks=[],
            source_sha256=source_sha256,
        )

    canonical = build_canonical_text(parse.page_texts)
    page_ranges = page_offset_map(parse.page_texts)
    chunks: list[ChunkRecord] = []
    covered_chars = 0

    for node in content_nodes:
        section_path = _section_path(node, by_id)
        start_p = node.start_physical_page_index
        end_p = node.end_physical_page_index
        if start_p > end_p:
            start_p, end_p = end_p, start_p
            warnings.append(f"Corrected inverted page span for node {node.node_id}")

        page_indices = list(range(start_p, end_p + 1))
        if not page_indices:
            continue

        section_parts: list[str] = []
        for pi in page_indices:
            if 0 <= pi < len(parse.page_texts):
                section_parts.append(parse.page_texts[pi])
            else:
                warnings.append(f"Missing page_texts for physical page {pi}")
                section_parts.append("")

        section_text = PAGE_SEPARATOR.join(section_parts)
        if not section_text.strip():
            warnings.append(
                f"Empty text for node {node.node_id} pages {start_p}-{end_p}; skipped"
            )
            continue

        canon_start = page_ranges[page_indices[0]][0]
        pieces = _split_section(section_text, max_chars=max_chars, overlap=overlap)

        for idx, (piece, local_start, local_end) in enumerate(pieces):
            abs_start = canon_start + local_start
            abs_end = canon_start + local_end
            abs_start = max(0, min(abs_start, len(canonical)))
            abs_end = max(abs_start, min(abs_end, len(canonical)))

            covered_pages = _pages_for_span(abs_start, abs_end, page_ranges)
            if not covered_pages:
                covered_pages = page_indices[:]

            labels = [_label_for_page(parse, pi) for pi in covered_pages]
            th = text_hash(piece)
            cid = stable_chunk_id(
                parse.document_id,
                node_id=node.node_id,
                chunk_index=idx,
                text=piece,
                max_chars=max_chars,
                overlap=overlap,
            )
            covered_chars += len(piece)
            chunks.append(
                ChunkRecord(
                    chunk_id=cid,
                    document_id=parse.document_id,
                    node_id=node.node_id,
                    parent_node_id=node.parent_node_id,
                    section_title=node.title,
                    section_path=section_path,
                    physical_page_indices=covered_pages,
                    page_labels=labels,
                    start_physical_page_index=covered_pages[0],
                    end_physical_page_index=covered_pages[-1],
                    text=piece,
                    text_hash=th,
                    chunk_index=idx,
                    source_start_offset=abs_start,
                    source_end_offset=abs_end,
                    chunking_strategy=CHUNKING_STRATEGY,
                    chunking_config_version=CHUNKING_CONFIG_VERSION,
                )
            )

    # Never silently discard: if leaves produced nothing but text exists, fall back to whole-doc
    if not chunks and any(t.strip() for t in parse.page_texts):
        warnings.append(
            "Leaf/section chunking produced no chunks; falling back to document-level split"
        )
        chunks = _fallback_document_chunks(
            parse,
            canonical=canonical,
            page_ranges=page_ranges,
            max_chars=max_chars,
            overlap=overlap,
        )

    if covered_chars == 0 and chunks:
        covered_chars = sum(len(c.text) for c in chunks)

    return ChunkManifest(
        document_id=parse.document_id,
        chunking_strategy=CHUNKING_STRATEGY,
        chunking_config_version=CHUNKING_CONFIG_VERSION,
        max_chars=max_chars,
        overlap=overlap,
        chunk_count=len(chunks),
        warnings=_dedupe(warnings),
        chunks=chunks,
        source_sha256=source_sha256,
    )


def _content_nodes(nodes: list[StructureNode]) -> list[StructureNode]:
    """Prefer leaf nodes so parent spans are not duplicated into chunks."""
    leaves = [n for n in nodes if not n.children]
    return leaves if leaves else list(nodes)


def _append_orphan_page_nodes(
    parse: ParseResult,
    content_nodes: list[StructureNode],
    warnings: list[str],
) -> list[StructureNode]:
    """Attach synthetic leaf nodes for pages not covered by any content node.

    Ensures extracted text is never silently discarded when hierarchy gaps exist.
    """
    from app.models.structure import HeadingSource, NodeType
    from app.services.ids import stable_page_unit_id

    covered: set[int] = set()
    for node in content_nodes:
        start_p = min(node.start_physical_page_index, node.end_physical_page_index)
        end_p = max(node.start_physical_page_index, node.end_physical_page_index)
        covered.update(range(start_p, end_p + 1))

    orphans: list[StructureNode] = []
    for i, text in enumerate(parse.page_texts):
        if i in covered:
            continue
        if not text.strip():
            continue
        warnings.append(f"Orphan page {i} not covered by hierarchy; added page-unit chunk source")
        orphans.append(
            StructureNode(
                node_id=stable_page_unit_id(parse.document_id, i),
                document_id=parse.document_id,
                parent_node_id=None,
                title=f"Orphan page {i + 1}",
                level=1,
                node_type=NodeType.leaf_section,
                start_physical_page_index=i,
                end_physical_page_index=i,
                start_page_label=_label_for_page(parse, i),
                end_page_label=_label_for_page(parse, i),
                source=HeadingSource.page_unit,
                confidence="low",
            )
        )
    return [*content_nodes, *orphans]


def _section_path(node: StructureNode, by_id: dict[str, StructureNode]) -> str:
    parts: list[str] = []
    cur: StructureNode | None = node
    guard = 0
    while cur is not None and guard < 64:
        parts.append(cur.title)
        cur = by_id.get(cur.parent_node_id) if cur.parent_node_id else None
        guard += 1
    parts.reverse()
    return " / ".join(parts)


def _split_section(
    text: str, *, max_chars: int, overlap: int
) -> list[tuple[str, int, int]]:
    """Return (text, start_offset, end_offset) within section_text."""
    if len(text) <= max_chars:
        return [(text, 0, len(text))]

    paragraphs = re.split(r"(\n\s*\n)", text)
    # Rebuild with separators retained for offset fidelity
    units: list[str] = []
    buf = ""
    for part in paragraphs:
        if re.fullmatch(r"\n\s*\n", part or ""):
            buf += part
            continue
        if not part:
            continue
        candidate = buf + part if buf else part
        if len(candidate) <= max_chars:
            buf = candidate
        else:
            if buf.strip():
                units.append(buf)
            elif buf:
                units.append(buf)
            if len(part) > max_chars:
                units.extend(_hard_split_strings(part, max_chars=max_chars, overlap=overlap))
                buf = ""
            else:
                buf = part
    if buf:
        units.append(buf)

    # Map units back to offsets by sequential search from cursor
    results: list[tuple[str, int, int]] = []
    cursor = 0
    for unit in units:
        pos = text.find(unit, cursor)
        if pos < 0:
            pos = cursor
        start = pos
        end = pos + len(unit)
        results.append((unit, start, end))
        cursor = end
    return results or [(text, 0, len(text))]


def _hard_split_strings(text: str, *, max_chars: int, overlap: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    out: list[str] = []
    start = 0
    n = len(text)
    while start < n:
        end = min(start + max_chars, n)
        out.append(text[start:end])
        if end >= n:
            break
        start = max(end - overlap, start + 1)
    return out


def _pages_for_span(
    start: int,
    end: int,
    page_ranges: list[tuple[int, int]],
) -> list[int]:
    hit: list[int] = []
    for i, (ps, pe) in enumerate(page_ranges):
        if pe <= start or ps >= end:
            continue
        hit.append(i)
    return hit


def _label_for_page(parse: ParseResult, physical_page_index: int) -> str | None:
    for p in parse.pages:
        if p.physical_page_index == physical_page_index:
            return p.printed_page_label
    return None


def _fallback_document_chunks(
    parse: ParseResult,
    *,
    canonical: str,
    page_ranges: list[tuple[int, int]],
    max_chars: int,
    overlap: int,
) -> list[ChunkRecord]:
    node_id = parse.nodes[0].node_id if parse.nodes else "document"
    parent = parse.nodes[0].parent_node_id if parse.nodes else None
    title = parse.nodes[0].title if parse.nodes else "Document"
    pieces = _split_section(canonical, max_chars=max_chars, overlap=overlap)
    out: list[ChunkRecord] = []
    for idx, (piece, start, end) in enumerate(pieces):
        covered = _pages_for_span(start, end, page_ranges) or [0]
        labels = [_label_for_page(parse, pi) for pi in covered]
        out.append(
            ChunkRecord(
                chunk_id=stable_chunk_id(
                    parse.document_id,
                    node_id=node_id,
                    chunk_index=idx,
                    text=piece,
                    max_chars=max_chars,
                    overlap=overlap,
                ),
                document_id=parse.document_id,
                node_id=node_id,
                parent_node_id=parent,
                section_title=title,
                section_path=title,
                physical_page_indices=covered,
                page_labels=labels,
                start_physical_page_index=covered[0],
                end_physical_page_index=covered[-1],
                text=piece,
                text_hash=text_hash(piece),
                chunk_index=idx,
                source_start_offset=start,
                source_end_offset=end,
                chunking_strategy=CHUNKING_STRATEGY,
                chunking_config_version=CHUNKING_CONFIG_VERSION,
            )
        )
    return out


def _dedupe(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))
