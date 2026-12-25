"""Deterministic identifier helpers for structure nodes and chunks.

Stability contract (provisional):
- Stable for unchanged document_id + unchanged structural inputs + unchanged algo version.
- Content changes (text) change text_hash and therefore chunk_id.
- Chunking config changes change chunk_id.
- Document identity (document_id) is independent of chunk_id.
- Not stable across document_id reassignment (new upload = new document_id).
"""

from __future__ import annotations

import hashlib
import re

NODE_ID_ALGO = "node_v1"
CHUNK_ID_ALGO = "chunk_v1"
CHUNKING_CONFIG_VERSION = "1"


def _sha(payload: str, n: int = 16) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:n]


def normalize_title(title: str) -> str:
    t = title.strip().lower()
    t = re.sub(r"\s+", " ", t)
    return t


def stable_node_id(
    document_id: str,
    *,
    source: str,
    level: int,
    title: str,
    start_physical_page_index: int,
) -> str:
    payload = (
        f"{NODE_ID_ALGO}|{document_id}|{source}|{level}|"
        f"{normalize_title(title)}|{start_physical_page_index}"
    )
    return _sha(payload, 16)


def stable_page_unit_id(document_id: str, physical_page_index: int) -> str:
    payload = f"{NODE_ID_ALGO}|{document_id}|page_unit|{physical_page_index}"
    return _sha(payload, 16)


def text_hash(text: str) -> str:
    return _sha(text, 16)


def stable_chunk_id(
    document_id: str,
    *,
    node_id: str,
    chunk_index: int,
    text: str,
    max_chars: int,
    overlap: int,
    config_version: str = CHUNKING_CONFIG_VERSION,
) -> str:
    th = text_hash(text)
    payload = (
        f"{CHUNK_ID_ALGO}|{document_id}|{node_id}|{chunk_index}|{th}|"
        f"{config_version}|{max_chars}|{overlap}"
    )
    return _sha(payload, 20)


EVIDENCE_ID_ALGO = "evidence_v1"
CITATION_ID_ALGO = "citation_v1"


def stable_evidence_id(
    document_id: str,
    *,
    chunk_id: str,
    source_start_offset: int | None,
    source_end_offset: int | None,
    text_hash_value: str,
) -> str:
    """Deterministic evidence identity from source boundaries + text hash."""
    start = "" if source_start_offset is None else str(source_start_offset)
    end = "" if source_end_offset is None else str(source_end_offset)
    payload = (
        f"{EVIDENCE_ID_ALGO}|{document_id}|{chunk_id}|{start}|{end}|{text_hash_value}"
    )
    return _sha(payload, 20)


def stable_citation_id(evidence_id: str) -> str:
    return _sha(f"{CITATION_ID_ALGO}|{evidence_id}", 20)
