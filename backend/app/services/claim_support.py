"""Conservative check of whether a claim is supported by the passages it was generated from.

No model on this stack does entailment reliably, so only conditions that can be decided
exactly are used:

- FULLY_SUPPORTED: the claim is a whole sentence (or formula line) of a supplied passage,
  and any mathematical notation in it survives the page layout check (``formula_check``).
- PARTIALLY_SUPPORTED: it contains such a sentence plus text that is not in the passage.
- CONTRADICTED: it is a passage sentence with a negation added or removed, or with one
  word replaced by its opposite.
- UNSUPPORTED: it states a number that appears in none of the passages.
- UNVERIFIED: anything else, including every paraphrase.

"Supported" means the passage says it, not that it answers the question. A stronger
verifier can replace ``assess_claim`` without changing callers.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from app.models.evidence import EvidenceRecord
from app.models.qa import ClaimSupportStatus
from app.services.formula_check import PageLayout, formula_problem

MIN_QUOTE_CHARS = 25
_SHORT_LINE = 50  # wrapped prose lines are longer; shorter ones end a heading or paragraph
_NEGATORS = {"not", "no", "never", "cannot", "without", "nor", "neither"}
_NUMBER_WORDS = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
    "seven": "7", "eight": "8", "nine": "9", "ten": "10", "eleven": "11", "twelve": "12",
}
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_ABBREVIATION = re.compile(r"\b(?:al|vs|e\.g|i\.e|Fig|Sec|Eq|cf)\.$")


@dataclass(frozen=True)
class Assessment:
    status: ClaimSupportStatus
    # Passages that contain the quote; empty unless the status rests on one.
    evidence_ids: tuple[str, ...] = ()
    limitation: str | None = None
    # Set for partial support: what the passage says, and what it does not.
    supported_text: str | None = None
    unsupported_text: str | None = None


def normalize(text: str, *, keep_hyphen: bool = False) -> str:
    text = unicodedata.normalize("NFKC", text or "").replace("\u2212", "-")
    # A hyphen at a line break is either a split word or a compound such as "position-wise".
    text = re.sub(r"(?<=[a-z])-\s*\n\s*(?=[a-z])", "-" if keep_hyphen else "", text)
    text = " ".join(text.split())
    return re.sub(r"\s+([.,;:?!)])", r"\1", text)


def _paragraph_starts(text: str, keep_hyphen: bool = False) -> set[int]:
    """Offsets in the normalized passage that follow a short line (heading or paragraph end)."""
    starts: set[int] = set()
    lines = text.split("\n")
    for index in range(1, len(lines)):
        if len(lines[index - 1].strip()) < _SHORT_LINE:
            head = normalize("\n".join(lines[:index]), keep_hyphen=keep_hyphen)
            starts.add(len(head) + 1 if head else 0)
    return starts


def _starts_sentence(passage: str, position: int, paragraph_starts: set[int]) -> bool:
    if position == 0 or position in paragraph_starts:
        return True
    before = passage[:position].rstrip()
    return before.endswith((".", "?", "!")) and not _ABBREVIATION.search(before)


def quotes(claim: str, passage_text: str) -> bool:
    """True if the claim is a complete sentence, or complete formula lines, of the passage."""
    return any(_quotes(claim, passage_text, keep) for keep in (False, True))


def _quotes(claim: str, passage_text: str, keep_hyphen: bool) -> bool:
    claim_text = normalize(claim).rstrip(".?!")
    passage = normalize(passage_text, keep_hyphen=keep_hyphen)
    if len(claim_text) < MIN_QUOTE_CHARS:
        return False
    if "=" in claim_text:  # displayed formulas carry no sentence punctuation
        lines = [normalize(x) for x in passage_text.split("\n") if x.strip()]
        for first in range(len(lines)):
            for last in range(first + 1, min(first + 5, len(lines)) + 1):
                if " ".join(lines[first:last]).rstrip(".?!") == claim_text:
                    return True
    paragraph_starts = _paragraph_starts(passage_text, keep_hyphen)
    position = passage.find(claim_text)
    while position >= 0:
        end = position + len(claim_text)
        ends_sentence = end < len(passage) and passage[end] in ".?!" and (end + 1 == len(passage) or passage[end + 1] == " ")
        if claim_text[:1].isupper() and ends_sentence and _starts_sentence(passage, position, paragraph_starts):
            return True
        position = passage.find(claim_text, position + 1)
    return False


def _words(sentence: str) -> list[str]:
    text = normalize(sentence).casefold().replace("can't", "cannot").replace("n't", " not")
    text = text.replace("cannot", "can not")
    return re.findall(r"[\w√]+", text)


def _sentences(passage_text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.?!])\s+(?=[A-Z])", normalize(passage_text)) if s]


def _negation_flipped(claim: str, passage_text: str) -> bool:
    claimed = _words(claim)
    bare = [w for w in claimed if w not in _NEGATORS]
    for sentence in _sentences(passage_text):
        words = _words(sentence)
        if [w for w in words if w not in _NEGATORS] == bare and len(bare) >= 4:
            if (sum(w in _NEGATORS for w in words) - sum(w in _NEGATORS for w in claimed)) % 2:
                return True
    return False


_OPPOSITES = [
    ("increase", "decrease"), ("increases", "decreases"), ("increasing", "decreasing"), ("increased", "decreased"),
    ("more", "less"), ("more", "fewer"), ("larger", "smaller"), ("large", "small"), ("higher", "lower"),
    ("faster", "slower"), ("before", "after"), ("enables", "prevents"), ("enable", "prevent"),
    ("allows", "prevents"), ("causes", "prevents"), ("causes", "counteracts"), ("necessary", "sufficient"),
    ("encoder", "decoder"), ("same", "different"), ("shared", "separate"), ("share", "separate"),
    ("with", "without"), ("above", "below"), ("maximum", "minimum"), ("all", "none"),
]
_OPPOSITE_PAIRS = {frozenset(p) for p in _OPPOSITES}


def _opposite_swapped(claim: str, passage_text: str) -> bool:
    """A source sentence repeated with exactly one word replaced by its opposite."""
    claimed = _words(claim)
    if len(claimed) < 4:
        return False
    for sentence in _sentences(passage_text):
        words = _words(sentence)
        if len(words) != len(claimed):
            continue
        differing = [frozenset((a, b)) for a, b in zip(words, claimed) if a != b]
        if len(differing) == 1 and differing[0] in _OPPOSITE_PAIRS:
            return True
    return False


def _numbers(text: str) -> set[str]:
    cleaned = normalize(text)
    found = {n.replace(",", "") for n in _NUMBER.findall(cleaned)}
    return found | {_NUMBER_WORDS[w] for w in re.findall(r"[a-z]+", cleaned.casefold()) if w in _NUMBER_WORDS}


def assess_claim(
    claim: str,
    evidence: list[EvidenceRecord],
    layouts: dict[str, PageLayout | None] | None = None,
) -> Assessment:
    """``evidence`` must be exactly what the model was given for this claim.

    ``layouts`` maps evidence ids to their source page layout. Without it, no formula
    can be fully supported.
    """
    result = _assess_text(claim, evidence)
    if result.status not in (ClaimSupportStatus.fully_supported, ClaimSupportStatus.partially_supported):
        return result
    # Matching the extracted text proves nothing about notation the extraction damaged.
    problems = [formula_problem(claim, (layouts or {}).get(e)) for e in result.evidence_ids]
    if all(problems):
        return Assessment(ClaimSupportStatus.unverified, limitation=problems[0])
    holders = tuple(e for e, problem in zip(result.evidence_ids, problems) if not problem)
    return Assessment(result.status, holders, result.limitation, result.supported_text, result.unsupported_text)


def _assess_text(claim: str, evidence: list[EvidenceRecord]) -> Assessment:
    if not evidence:
        return Assessment(ClaimSupportStatus.unsupported, limitation="No source passage")
    holders = tuple(e.evidence_id for e in evidence if quotes(claim, e.source_text))
    if holders:
        return Assessment(ClaimSupportStatus.fully_supported, holders)
    if any(_negation_flipped(claim, e.source_text) for e in evidence):
        return Assessment(ClaimSupportStatus.contradicted, limitation="Reverses a sentence in the source passage")
    if any(_opposite_swapped(claim, e.source_text) for e in evidence):
        return Assessment(ClaimSupportStatus.contradicted, limitation="Says the opposite of a sentence in the source passage")
    # Digits only: "one of the" in a claim is not a factual number.
    stated = {n.replace(",", "") for n in _NUMBER.findall(normalize(claim))}
    missing = stated - set().union(*(_numbers(e.source_text) for e in evidence))
    if missing:
        return Assessment(
            ClaimSupportStatus.unsupported,
            limitation="States a number that is not in the source passage: " + ", ".join(sorted(missing)),
        )
    claim_text = normalize(claim)
    parts = [p for p in re.split(r"(?<=[.?!;])\s+|,\s+(?=(?:and|which|because|so)\b)", claim_text) if p]
    if len(parts) > 1:
        quoted = tuple(e.evidence_id for e in evidence if any(quotes(p, e.source_text) for p in parts))
        if quoted:
            said = [p for p in parts if any(quotes(p, e.source_text) for e in evidence)]
            rest = " ".join(p for p in parts if p not in said)
            return Assessment(
                ClaimSupportStatus.partially_supported, quoted, "Only part of this is quoted from the source",
                " ".join(said), rest,
            )
    return Assessment(ClaimSupportStatus.unverified, limitation="Not a quotation; support has not been checked")
