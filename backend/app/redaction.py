"""Redaction of filesystem paths and credential-like strings from text shown to API clients.

Applied to exception-derived text (backend load/inference errors, AppError messages) so that
responses never expose local paths, tokens or environment-style secrets. Server logs keep the
raw text; only client-facing payloads are redacted. Structured error codes are never touched.
"""

from __future__ import annotations

import re
from typing import Any

MAX_TEXT_CHARS = 500
PATH_PLACEHOLDER = "<path>"
SECRET_PLACEHOLDER = "<redacted>"

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # key=value / key: value where the key looks sensitive (HF_TOKEN=..., api_key: ..., password=...)
    (
        re.compile(
            r"(?i)\b([A-Za-z0-9_\-]*(?:token|secret|password|passwd|api[_\-]?key|credential|authorization)"
            r"[A-Za-z0-9_\-]*)\s*[=:]\s*(?:Bearer\s+)?[^\s'\",;]+"
        ),
        r"\1=" + SECRET_PLACEHOLDER,
    ),
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-~+/=]{8,}"), "Bearer " + SECRET_PLACEHOLDER),
    (re.compile(r"\bhf_[A-Za-z0-9]{10,}"), SECRET_PLACEHOLDER),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}"), SECRET_PLACEHOLDER),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), SECRET_PLACEHOLDER),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"), SECRET_PLACEHOLDER),
    # paths
    (re.compile(r"(?i)file:///?[^\s'\",;)\]]+"), PATH_PLACEHOLDER),
    (re.compile(r"\\\\[^\s'\",;)\]]+"), PATH_PLACEHOLDER),  # UNC
    (re.compile(r"\b[A-Za-z]:[\\/][^\s'\",;)\]]*"), PATH_PLACEHOLDER),  # C:\... or C:/...
    (re.compile(r"(?<![\w:/.\-])~[\\/][^\s'\",;)\]]*"), PATH_PLACEHOLDER),
    # POSIX absolute path with >= 2 segments; API routes (/api/...) are left intact
    (
        re.compile(r"(?<![\w:/.\-~])/(?!api/)[^\s/'\",;:)\]]+(?:/[^\s/'\",;:)\]]+)+/?"),
        PATH_PLACEHOLDER,
    ),
]


def redact_text(text: str | None, *, max_chars: int = MAX_TEXT_CHARS) -> str | None:
    if text is None:
        return None
    out = str(text)
    for pattern, repl in _PATTERNS:
        out = pattern.sub(repl, out)
    if len(out) > max_chars:
        out = out[: max_chars - 1] + "…"
    return out


def redact_model_id(model_id: str | None) -> str | None:
    """Hub ids (org/name) pass through; local paths collapse to '<path>/basename'."""
    if not model_id:
        return model_id
    looks_local = bool(
        re.match(r"^[A-Za-z]:[\\/]", model_id)
        or model_id.startswith(("/", "\\\\", "~", "./", "../", ".\\", "..\\"))
        or "\\" in model_id
    )
    if not looks_local:
        return redact_text(model_id, max_chars=200)
    base = re.split(r"[\\/]", model_id.rstrip("\\/"))[-1] or "model"
    return f"{PATH_PLACEHOLDER}/{base}"


def redact_details(value: Any) -> Any:
    """Redact string values inside a (small) details structure; keys and codes are untouched."""
    if isinstance(value, str):
        return redact_text(value, max_chars=1000)
    if isinstance(value, dict):
        return {k: redact_details(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_details(v) for v in value]
    return value
