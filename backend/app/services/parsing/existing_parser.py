"""PDF parsing: text, pages, native bookmarks, inferred headings.

Hierarchy reconciliation (provisional):
- If native bookmarks exist, they define the primary hierarchy.
- Inferred headings are NOT merged into native trees (avoids silent conflict).
- When native TOC is absent, inferred headings are used with medium/low confidence.
- When neither yields structure, degrade to explicit page-level units.
"""

from __future__ import annotations

import logging
import re

import pymupdf

from app.errors import AppError
from app.models.structure import (
    HeadingSource,
    NodeType,
    PageInfo,
    ParseResult,
    StructureNode,
)
from app.services.ids import stable_node_id, stable_page_unit_id

logger = logging.getLogger(__name__)

_HEADING_RE = re.compile(
    r"^(?P<title>(?:Chapter\s+\d+[\.:)]?\s+.+)|(?:\d+(?:\.\d+){0,3}\s+.+)|(?:[A-Z][A-Z0-9 ,;:'\-]{6,80}))$"
)

# Canonical document text joins pages with form-feed for offset mapping
PAGE_SEPARATOR = "\f"


def level_to_node_type(level: int, is_leaf: bool) -> NodeType:
    if is_leaf:
        return NodeType.leaf_section
    if level <= 1:
        return NodeType.chapter
    if level == 2:
        return NodeType.section
    return NodeType.subsection


def parse_pdf(document_id: str, pdf_path: str) -> ParseResult:
    """Existing PyMuPDF extraction backend (default)."""
    try:
        doc = pymupdf.open(pdf_path)
    except Exception as exc:
        raise AppError("parse_failed", f"Could not open PDF for parsing: {exc}", status_code=400) from exc

    warnings: list[str] = []
    pages: list[PageInfo] = []
    page_texts: list[str] = []
    total_chars = 0

    try:
        if doc.is_encrypted:
            raise AppError("encrypted_pdf", "Encrypted PDFs are not accepted", status_code=400)

        if doc.page_count <= 0:
            raise AppError("empty_pdf", "PDF has no pages", status_code=400)

        for i in range(doc.page_count):
            page = doc[i]
            label = None
            try:
                label = page.get_label() or None
            except Exception:
                label = None
            text = page.get_text("text") or ""
            page_texts.append(text)
            total_chars += len(text.strip())
            pages.append(
                PageInfo(
                    physical_page_index=i,
                    printed_page_label=label if label else None,
                    char_count=len(text),
                )
            )

        text_extractable = total_chars > 40
        if not text_extractable:
            warnings.append("Little or no extractable text; document may be scanned/image-only")

        toc = doc.get_toc(simple=True) or []
        has_native = len(toc) > 0
        nodes: list[StructureNode] = []
        hierarchy_strategy = "native_preferred"

        if has_native:
            nodes = _nodes_from_toc(document_id, toc, pages)
            # Diagnostic only — do not merge inferred into native tree
            inferred = _infer_headings(document_id, doc, pages)
            if inferred:
                warnings.append(
                    "Native bookmarks present; inferred headings computed for diagnostics only "
                    f"({len(inferred)} candidates) and not merged into primary hierarchy"
                )
            confidence = "high"
            hierarchy_strategy = "native_bookmarks"
        else:
            warnings.append("No native PDF bookmarks; attempting inferred headings")
            nodes = _infer_headings(document_id, doc, pages)
            hierarchy_strategy = "inferred_headings"
            if nodes:
                confidence = "medium"
            else:
                confidence = "low"
                warnings.append("No inferred headings found; structure confidence low")

        if not nodes:
            nodes = _page_units(document_id, pages)
            hierarchy_strategy = "page_units"
            confidence = "low"
            warnings.append("Degraded to page-level units; hierarchy uncertain")

        _finalize_node_types(nodes)

        result = ParseResult(
            document_id=document_id,
            page_count=doc.page_count,
            pages=pages,
            nodes=nodes,
            warnings=warnings,
            structure_confidence=confidence,
            has_native_bookmarks=has_native,
            text_extractable=text_extractable,
            hierarchy_strategy=hierarchy_strategy,
            page_texts=page_texts,
            parser_backend="existing",
            parser_model="pymupdf",
            parser_version=getattr(pymupdf, "VersionBind", None),
            pages_with_text=sum(1 for t in page_texts if t.strip()),
            empty_pages=sum(1 for t in page_texts if not t.strip()),
            ocr_status="not_applicable",
        )
        return result
    finally:
        doc.close()


def read_pdf_shell_metadata(pdf_path: str) -> tuple[int, list[str | None], list, bool]:
    """Return page_count, printed labels (by index), TOC, has_native_bookmarks via PyMuPDF."""
    try:
        doc = pymupdf.open(pdf_path)
    except Exception as exc:
        raise AppError("parse_failed", f"Could not open PDF for parsing: {exc}", status_code=400) from exc
    try:
        if doc.is_encrypted:
            raise AppError("encrypted_pdf", "Encrypted PDFs are not accepted", status_code=400)
        if doc.page_count <= 0:
            raise AppError("empty_pdf", "PDF has no pages", status_code=400)
        labels: list[str | None] = []
        for i in range(doc.page_count):
            label = None
            try:
                label = doc[i].get_label() or None
            except Exception:
                label = None
            labels.append(label if label else None)
        toc = doc.get_toc(simple=True) or []
        return doc.page_count, labels, toc, len(toc) > 0
    finally:
        doc.close()


def assemble_structure(
    document_id: str,
    *,
    page_count: int,
    page_texts: list[str],
    printed_labels: list[str | None],
    toc: list,
    has_native: bool,
) -> tuple[list[PageInfo], list[StructureNode], list[str], str, str, bool]:
    """Build pages/nodes using existing hierarchy rules. Bookmarks from native TOC only."""
    if len(page_texts) != page_count:
        raise AppError(
            "page_alignment_error",
            f"page_texts length {len(page_texts)} != page_count {page_count}",
            status_code=500,
        )
    if len(printed_labels) != page_count:
        raise AppError(
            "page_alignment_error",
            f"printed_labels length {len(printed_labels)} != page_count {page_count}",
            status_code=500,
        )

    warnings: list[str] = []
    pages = [
        PageInfo(
            physical_page_index=i,
            printed_page_label=printed_labels[i],
            char_count=len(page_texts[i]),
        )
        for i in range(page_count)
    ]
    total_chars = sum(len(t.strip()) for t in page_texts)
    text_extractable = total_chars > 40
    if not text_extractable:
        warnings.append("Little or no extractable text; document may be scanned/image-only")

    hierarchy_strategy = "native_preferred"
    if has_native:
        nodes = _nodes_from_toc(document_id, toc, pages)
        inferred = _infer_headings_from_texts(document_id, page_texts, pages)
        if inferred:
            warnings.append(
                "Native bookmarks present; inferred headings computed for diagnostics only "
                f"({len(inferred)} candidates) and not merged into primary hierarchy"
            )
        confidence = "high"
        hierarchy_strategy = "native_bookmarks"
    else:
        warnings.append("No native PDF bookmarks; attempting inferred headings")
        nodes = _infer_headings_from_texts(document_id, page_texts, pages)
        hierarchy_strategy = "inferred_headings"
        if nodes:
            confidence = "medium"
        else:
            confidence = "low"
            warnings.append("No inferred headings found; structure confidence low")

    if not nodes:
        nodes = _page_units(document_id, pages)
        hierarchy_strategy = "page_units"
        confidence = "low"
        warnings.append("Degraded to page-level units; hierarchy uncertain")

    _finalize_node_types(nodes)
    return pages, nodes, warnings, confidence, hierarchy_strategy, text_extractable


def _infer_headings_from_texts(
    document_id: str,
    page_texts: list[str],
    pages: list[PageInfo],
) -> list[StructureNode]:
    """Same heading heuristics as `_infer_headings`, but over provided page texts."""
    candidates: list[tuple[int, str, int]] = []
    for i, text in enumerate(page_texts):
        for line in (text or "").splitlines()[:12]:
            line = line.strip()
            if not line or len(line) < 4:
                continue
            m = _HEADING_RE.match(line)
            if not m:
                continue
            title = m.group("title").strip()
            if title.isupper() and len(title) > 8:
                level = 1
            elif re.match(r"^\d+\.\d+", title):
                level = 2
            elif re.match(r"^\d+\s+", title) or title.lower().startswith("chapter"):
                level = 1
            else:
                level = 2
            candidates.append((i, title[:120], level))
            break

    if not candidates:
        return []

    nodes: list[StructureNode] = []
    stack: list[tuple[int, str]] = []
    by_id: dict[str, StructureNode] = {}
    for page_idx, title, level in candidates:
        nid = stable_node_id(
            document_id,
            source=HeadingSource.inferred_heading.value,
            level=level,
            title=title,
            start_physical_page_index=page_idx,
        )
        while stack and stack[-1][0] >= level:
            stack.pop()
        parent_id = stack[-1][1] if stack else None
        node = StructureNode(
            node_id=nid,
            document_id=document_id,
            parent_node_id=parent_id,
            title=title,
            level=level,
            node_type=level_to_node_type(level, is_leaf=False),
            start_physical_page_index=page_idx,
            end_physical_page_index=page_idx,
            start_page_label=_label_for(pages, page_idx),
            end_page_label=_label_for(pages, page_idx),
            source=HeadingSource.inferred_heading,
            confidence="medium",
        )
        nodes.append(node)
        by_id[nid] = node
        if parent_id and parent_id in by_id:
            by_id[parent_id].children.append(nid)
        stack.append((level, nid))

    for i, node in enumerate(nodes):
        end = len(page_texts) - 1
        for j in range(i + 1, len(nodes)):
            if nodes[j].level <= node.level:
                end = max(node.start_physical_page_index, nodes[j].start_physical_page_index - 1)
                break
        node.end_physical_page_index = end
        node.end_page_label = _label_for(pages, end)

    return nodes


def build_canonical_text(page_texts: list[str]) -> str:
    return PAGE_SEPARATOR.join(page_texts)


def page_offset_map(page_texts: list[str]) -> list[tuple[int, int]]:
    """Return (start, end) offsets into canonical text for each physical page."""
    ranges: list[tuple[int, int]] = []
    cursor = 0
    sep_len = len(PAGE_SEPARATOR)
    for i, text in enumerate(page_texts):
        start = cursor
        end = cursor + len(text)
        ranges.append((start, end))
        cursor = end
        if i < len(page_texts) - 1:
            cursor += sep_len
    return ranges


def _label_for(pages: list[PageInfo], idx: int | None) -> str | None:
    if idx is None:
        return None
    for p in pages:
        if p.physical_page_index == idx:
            return p.printed_page_label
    return None


def _nodes_from_toc(
    document_id: str,
    toc: list,
    pages: list[PageInfo],
) -> list[StructureNode]:
    page_count = len(pages)
    nodes: list[StructureNode] = []
    stack: list[tuple[int, str]] = []
    by_id: dict[str, StructureNode] = {}

    for level, title, page in toc:
        level = int(level)
        page_idx = max(0, int(page) - 1)
        if page_idx >= page_count:
            page_idx = page_count - 1
        title_s = str(title).strip() or f"Untitled L{level} p{page_idx}"
        nid = stable_node_id(
            document_id,
            source=HeadingSource.native_bookmark.value,
            level=level,
            title=title_s,
            start_physical_page_index=page_idx,
        )
        while stack and stack[-1][0] >= level:
            stack.pop()
        parent_id = stack[-1][1] if stack else None
        node = StructureNode(
            node_id=nid,
            document_id=document_id,
            parent_node_id=parent_id,
            title=title_s,
            level=level,
            node_type=level_to_node_type(level, is_leaf=False),
            start_physical_page_index=page_idx,
            end_physical_page_index=page_idx,
            start_page_label=_label_for(pages, page_idx),
            end_page_label=_label_for(pages, page_idx),
            source=HeadingSource.native_bookmark,
            confidence="high",
        )
        nodes.append(node)
        by_id[nid] = node
        if parent_id and parent_id in by_id:
            by_id[parent_id].children.append(nid)
        stack.append((level, nid))

    for i, node in enumerate(nodes):
        end = page_count - 1
        for j in range(i + 1, len(nodes)):
            if nodes[j].level <= node.level:
                end = max(node.start_physical_page_index, nodes[j].start_physical_page_index - 1)
                break
        node.end_physical_page_index = end
        node.end_page_label = _label_for(pages, end)

    return nodes


def _infer_headings(
    document_id: str,
    doc: pymupdf.Document,
    pages: list[PageInfo],
) -> list[StructureNode]:
    candidates: list[tuple[int, str, int]] = []
    for i in range(doc.page_count):
        text = doc[i].get_text("text") or ""
        for line in text.splitlines()[:12]:
            line = line.strip()
            if not line or len(line) < 4:
                continue
            m = _HEADING_RE.match(line)
            if not m:
                continue
            title = m.group("title").strip()
            if title.isupper() and len(title) > 8:
                level = 1
            elif re.match(r"^\d+\.\d+", title):
                level = 2
            elif re.match(r"^\d+\s+", title) or title.lower().startswith("chapter"):
                level = 1
            else:
                level = 2
            candidates.append((i, title[:120], level))
            break

    if not candidates:
        return []

    nodes: list[StructureNode] = []
    stack: list[tuple[int, str]] = []
    by_id: dict[str, StructureNode] = {}
    for page_idx, title, level in candidates:
        nid = stable_node_id(
            document_id,
            source=HeadingSource.inferred_heading.value,
            level=level,
            title=title,
            start_physical_page_index=page_idx,
        )
        while stack and stack[-1][0] >= level:
            stack.pop()
        parent_id = stack[-1][1] if stack else None
        node = StructureNode(
            node_id=nid,
            document_id=document_id,
            parent_node_id=parent_id,
            title=title,
            level=level,
            node_type=level_to_node_type(level, is_leaf=False),
            start_physical_page_index=page_idx,
            end_physical_page_index=page_idx,
            start_page_label=_label_for(pages, page_idx),
            end_page_label=_label_for(pages, page_idx),
            source=HeadingSource.inferred_heading,
            confidence="medium",
        )
        nodes.append(node)
        by_id[nid] = node
        if parent_id and parent_id in by_id:
            by_id[parent_id].children.append(nid)
        stack.append((level, nid))

    for i, node in enumerate(nodes):
        end = doc.page_count - 1
        for j in range(i + 1, len(nodes)):
            if nodes[j].level <= node.level:
                end = max(node.start_physical_page_index, nodes[j].start_physical_page_index - 1)
                break
        node.end_physical_page_index = end
        node.end_page_label = _label_for(pages, end)

    return nodes


def _page_units(document_id: str, pages: list[PageInfo]) -> list[StructureNode]:
    nodes: list[StructureNode] = []
    for p in pages:
        nid = stable_page_unit_id(document_id, p.physical_page_index)
        nodes.append(
            StructureNode(
                node_id=nid,
                document_id=document_id,
                parent_node_id=None,
                title=f"Page {p.physical_page_index + 1}",
                level=1,
                node_type=NodeType.leaf_section,
                start_physical_page_index=p.physical_page_index,
                end_physical_page_index=p.physical_page_index,
                start_page_label=p.printed_page_label,
                end_page_label=p.printed_page_label,
                source=HeadingSource.page_unit,
                confidence="low",
            )
        )
    return nodes


def _finalize_node_types(nodes: list[StructureNode]) -> None:
    for node in nodes:
        is_leaf = len(node.children) == 0
        if node.source == HeadingSource.page_unit:
            node.node_type = NodeType.leaf_section
        else:
            node.node_type = level_to_node_type(node.level, is_leaf=is_leaf)


def extract_page_text(pdf_path: str, physical_page_index: int) -> str:
    doc = pymupdf.open(pdf_path)
    try:
        if physical_page_index < 0 or physical_page_index >= doc.page_count:
            raise AppError("page_out_of_range", "Page index out of range", status_code=404)
        return doc[physical_page_index].get_text("text") or ""
    finally:
        doc.close()
