"""PDF parsing backends (M2 + M11.2 LiteParse optional).

Public API remains `parse_pdf`, `extract_page_text`, `PAGE_SEPARATOR`, etc.
"""

from app.services.parsing.existing_parser import (
    PAGE_SEPARATOR,
    build_canonical_text,
    extract_page_text,
    page_offset_map,
)
from app.services.parsing.parser_factory import parse_pdf, resolve_parser_backend

__all__ = [
    "PAGE_SEPARATOR",
    "build_canonical_text",
    "page_offset_map",
    "extract_page_text",
    "parse_pdf",
    "resolve_parser_backend",
]
