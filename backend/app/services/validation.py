"""PDF upload validation — do not trust filename or Content-Type alone."""

from __future__ import annotations

import logging
import re
import threading

from app.config import Settings
from app.errors import AppError

logger = logging.getLogger(__name__)

PDF_MAGIC = b"%PDF-"
# PyMuPDF is not thread-safe; uploads are validated one at a time.
_PDF_LOCK = threading.Lock()
# Trailer can be sparse; presence of magic + parseable page tree is authoritative.


def sanitize_filename(name: str) -> str:
    base = name.replace("\\", "/").split("/")[-1]
    base = re.sub(r"[^\w.\- ()\[\]]+", "_", base).strip(" .")
    return base[:180] or "upload.pdf"


def validate_pdf_bytes(data: bytes, settings: Settings, declared_content_type: str | None) -> int:
    """Validate PDF bytes and return the page count."""
    with _PDF_LOCK:
        return _validate(data, settings, declared_content_type)


def _validate(data: bytes, settings: Settings, declared_content_type: str | None) -> int:
    """Validate PDF bytes. Returns page count.

    Uses magic bytes + PyMuPDF open. Rejects encrypted/corrupt files.
    """
    if not data:
        raise AppError("empty_upload", "Uploaded file is empty", status_code=400)

    if len(data) > settings.max_upload_bytes:
        raise AppError(
            "file_too_large",
            f"File exceeds provisional max size of {settings.max_upload_bytes} bytes",
            status_code=413,
            details={"max_upload_bytes": settings.max_upload_bytes, "provisional": True},
        )

    if not data.lstrip().startswith(PDF_MAGIC) and not data.startswith(PDF_MAGIC):
        # Allow leading whitespace rarely seen; still require %PDF-
        if b"%PDF-" not in data[:1024]:
            raise AppError(
                "invalid_pdf_magic",
                "File content is not a PDF (magic-byte check failed)",
                status_code=400,
                details={"declared_content_type": declared_content_type},
            )

    try:
        import pymupdf
    except ImportError as exc:
        raise AppError(
            "parser_unavailable",
            "PDF parser (PyMuPDF) is not installed",
            status_code=500,
        ) from exc

    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise AppError(
            "corrupt_pdf",
            "PDF could not be opened (corrupt or unsupported)",
            status_code=400,
            details={"reason": str(exc)},
        ) from exc

    try:
        if doc.is_encrypted:
            raise AppError("encrypted_pdf", "Encrypted PDFs are not accepted", status_code=400)
        page_count = doc.page_count
        if page_count <= 0:
            raise AppError("empty_pdf", "PDF has no pages", status_code=400)
        if page_count > settings.max_pdf_pages:
            raise AppError(
                "too_many_pages",
                f"PDF exceeds provisional max page count of {settings.max_pdf_pages}",
                status_code=413,
                details={"max_pdf_pages": settings.max_pdf_pages, "provisional": True},
            )
        return page_count
    finally:
        doc.close()
