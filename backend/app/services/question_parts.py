"""Split a question into the separate things it asks for.

Rule-based and deliberately conservative: when the parts cannot be identified with
confidence, the original question is returned whole. Nothing is ever cut mid-item,
and the full question is always sent to the model alongside any list of parts.
"""

from __future__ import annotations

import re

# Must match the format written by ``conversation_service.build_retrieval_query``.
CURRENT_QUESTION_MARKER = "Current question: "

_LIST_LINE = re.compile(r"^\s*(?:\(?\d{1,2}[.)]|\(?[a-h]\)|[-*•])\s+(\S.*)$")
_INLINE_NUMBER = re.compile(r"(?:^|(?<=\s))(\d{1,2})[.)]\s+(?=\S)")
_ASK = r"(?:explain|describe|discuss|define|compare|contrast|summari[sz]e|analy[sz]e|list|outline|identify|state|show|derive|how|what|why|when|where|which|who)"
_REQUEST = re.compile(rf"^(?:(?:also|and|then|please|finally|additionally),?\s+)*{_ASK}\b", re.I)
_JOINED_REQUEST = re.compile(rf",?\s+and\s+(?=(?:also\s+)?{_ASK}\b)", re.I)
_SENTENCE_END = re.compile(r"(?<=[.?!])(?<!\bvs\.)(?<!\be\.g\.)(?<!\bi\.e\.)(?<!\bal\.)(?<!\bFig\.)(?<!\bSec\.)\s+(?=[A-Z0-9])")
_ROLES = re.compile(r"^(?:also\s+)?(describe|explain|discuss)\s+the\s+(role|purpose|function)s?\s+of\s+(.+?)[.?]?$", re.I)
_PAIR = re.compile(
    r"\bthe\s+([A-Za-z][\w-]*)\s+and\s+(?:the\s+)?([A-Za-z][\w-]*)\s+"
    r"(stacks|layers|networks|models|mechanisms|encodings|phases|stages)\b",
    re.I,
)
# A question about how two things relate must stay whole.
_RELATES = re.compile(r"\b(?:between|compar\w*|contrast|differ\w*|versus|vs|relat\w*|interact\w*|connect\w*)\b", re.I)
_QUALIFIER = re.compile(r"\b(?:in|within|for|during|on|to|between|with)\b", re.I)


def current_question(text: str) -> str:
    """The question being asked now, without any prior-conversation preamble."""
    _head, marker, tail = (text or "").rpartition("\n" + CURRENT_QUESTION_MARKER)
    return (tail if marker else text or "").strip()


def identify_subquestions(question: str) -> list[str]:
    """Return every identifiable request, or ``[question]`` when unsure."""
    text = (question or "").strip()
    if not text:
        return []
    parts = _from_list_lines(text) or _from_inline_numbers(text) or _from_sentences(text)
    unique: dict[str, str] = {}
    for part in (piece for found in parts for piece in _expand_pairs(found)):
        cleaned = " ".join(part.split())
        if cleaned:
            unique.setdefault(cleaned.casefold(), cleaned)
    return list(unique.values()) if len(unique) >= 2 else [text]


def _from_list_lines(text: str) -> list[str]:
    items: list[list[str]] = []
    before: list[str] = []
    after: list[str] = []
    open_item = False
    for line in text.splitlines():
        found = _LIST_LINE.match(line)
        if found:
            items.append([found.group(1)])
            open_item = True
        elif not line.strip():
            open_item = False
        elif open_item:
            items[-1].append(line.strip())
        else:
            (after if items else before).append(line.strip())
    if len(items) < 2:
        return []
    # Text before a list is usually its topic; keep only explicit questions from it.
    asked_before = [s for s in _sentences(" ".join(before)) if s.endswith("?")]
    asked_after = [s for s in _sentences(" ".join(after)) if _is_request(s)]
    return [*asked_before, *(" ".join(item) for item in items), *asked_after]


def _from_inline_numbers(text: str) -> list[str]:
    """``Explain: 1. A 2. B`` - only when the numbers count up from 1."""
    markers = []
    for match in _INLINE_NUMBER.finditer(text):
        if int(match.group(1)) == len(markers) + 1:
            markers.append(match)
    if len(markers) < 2:
        return []
    ends = [m.start() for m in markers[1:]] + [len(text)]
    return [text[m.end() : end].strip(" ,;") for m, end in zip(markers, ends)]


def _from_sentences(text: str) -> list[str]:
    parts: list[str] = []
    for sentence in _sentences(" ".join(text.split())):
        if not _is_request(sentence):
            continue
        # "the difference between what A does and what B does" is one request.
        pieces = [sentence] if re.search(r"\bbetween\b", sentence, re.I) else _JOINED_REQUEST.split(sentence)
        for piece in pieces:
            parts.extend(_expand_roles(piece.strip()))
    return parts


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_END.split(text) if s.strip()]


def _is_request(sentence: str) -> bool:
    return sentence.endswith("?") or bool(_REQUEST.match(sentence))


def _expand_pairs(sentence: str) -> list[str]:
    """``the encoder and decoder stacks`` - one part each, so neither can be dropped silently."""
    found = _PAIR.search(sentence)
    if not found or _RELATES.search(sentence):
        return [sentence]
    first, second, noun = found.groups()
    return [f"{sentence[: found.start()]}the {name} {noun}{sentence[found.end() :]}" for name in (first, second)]


def _expand_roles(sentence: str) -> list[str]:
    """``Describe the roles of A, B and C`` - one part per concept, only if unambiguous."""
    found = _ROLES.match(sentence)
    if not found:
        return [sentence]
    verb, noun, listing = found.groups()
    if "," not in listing or _QUALIFIER.search(listing):
        return [sentence]
    names = [n.strip() for n in re.split(r",\s*(?:and\s+)?|\s+and\s+", listing) if n.strip()]
    if any(len(n.split()) > 6 for n in names):
        return [sentence]
    return [f"{verb.capitalize()} the {noun.lower()} of {name}" for name in names]
