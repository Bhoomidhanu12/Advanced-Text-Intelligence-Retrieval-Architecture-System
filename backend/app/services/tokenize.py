"""Shared text preprocessing for sparse indexing and querying (M4).

Tokenizer version: tokenizer_v1 (provisional).
- Unicode NFKC normalization
- Case fold to lowercase
- Whitespace collapse
- Token pattern preserves technical tokens (C++, C#, machine-learning, API, numbers)
- No stop-word removal
- No stemming
Same pipeline MUST be used for corpus indexing and queries.
"""

from __future__ import annotations

import re
import unicodedata

TOKENIZER_VERSION = "tokenizer_v1"

# Keep letters/digits plus limited tech punctuation inside tokens.
# Splits on other punctuation/whitespace while preserving e.g. c++, c#, ml terms.
# Unicode letter/digit classes via [^\W_] (word chars minus underscore).
# Longer/more-specific forms first so machine-learning and c++ are kept intact.
_TOKEN_RE = re.compile(
    r"[^\W_]+(?:-[^\W_]+)+"
    r"|[^\W_]+(?:[+#]+)+"
    r"|[^\W_]+(?:\.[^\W_]+)+"
    r"|[^\W_]+",
    re.UNICODE,
)


def normalize_text(text: str) -> str:
    if not text:
        return ""
    normalized = unicodedata.normalize("NFKC", text)
    normalized = normalized.casefold()
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized


def tokenize(text: str) -> list[str]:
    """Return token list; empty input → empty list. Repeated tokens preserved (TF)."""
    normalized = normalize_text(text)
    if not normalized:
        return []
    return _TOKEN_RE.findall(normalized)


def tokenize_unique_ordered(text: str) -> list[str]:
    """Deduplicated tokens preserving first-seen order (for diagnostics)."""
    seen: set[str] = set()
    out: list[str] = []
    for tok in tokenize(text):
        if tok not in seen:
            seen.add(tok)
            out.append(tok)
    return out
