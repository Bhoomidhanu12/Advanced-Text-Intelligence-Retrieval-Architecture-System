"""Bounded generation calls with server-owned provenance.

Each call gets a small set of passages (one by default). Whatever the model writes in
that call is attributed to exactly those passages: the model is never shown, asked for
or trusted with citation identifiers.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

from app.errors import AppError
from app.models.evidence import EvidenceRecord
from app.models.qa import GenerationRecord, WithheldClaim
from app.services.backend_status import run_tracked

NOT_FOUND = "NOT_FOUND"
MAX_STATEMENTS_PER_CALL = 8
CALL_ERRORS = ("llm_empty_response", "llm_malformed_response", "llm_generation_failed")
# The model often writes "-Text" with no space; "-0.5" keeps its sign.
_BULLET = re.compile(r"^\s*(?:[-*•](?:\s+|(?=[A-Za-z]))|\d{1,2}[.)]\s+)")
_SENTENCE = re.compile(r"(?<=[.?!])(?<!\bal\.)(?<!\bvs\.)(?<!\be\.g\.)(?<!\bi\.e\.)(?<!\bFig\.)(?<!\bEq\.)\s+(?=[A-Z])")


@dataclass
class Unit:
    """One model call: which requested part it serves and exactly what it is given."""

    part: int | None
    question: str
    evidence: list[EvidenceRecord]


@dataclass
class Outcome:
    claims: list[dict] = field(default_factory=list)  # carry server-attached evidence ids
    withheld: list[WithheldClaim] = field(default_factory=list)
    records: list[GenerationRecord] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[AppError] = field(default_factory=list)
    conflicting: bool = False

    @property
    def all_failed(self) -> bool:
        return bool(self.errors) and len(self.errors) == len(self.records)


def parse_statements(reply: str, *, truncated: bool = False) -> tuple[list[str], list[str]]:
    """Plain-text reply -> (complete statements, incomplete ones). LaTeX and newlines are just text."""
    text = re.sub(r"^\s*```\w*\s*$", "", reply or "", flags=re.M).strip()
    if not text:
        raise AppError("llm_empty_response", "Model returned an empty response", status_code=500)
    if re.fullmatch(rf"\W*{NOT_FOUND}\W*", text):
        return [], []
    if text.startswith(("{", "[{")):
        raise AppError("llm_malformed_response", "Model returned JSON instead of statements", status_code=500)

    items: list[list[str]] = []
    open_item = False
    for line in text.splitlines():
        if not line.strip() or NOT_FOUND in line:
            open_item = False
        elif _BULLET.match(line):
            items.append([_BULLET.sub("", line, count=1)])
            open_item = True
        elif open_item:
            items[-1].append(line)
        else:
            items.append([line])
            open_item = True

    statements: list[str] = []
    for item in items:
        joined = "\n".join(item).strip()
        if joined.endswith(":") and len(joined) < 80:  # "Here are the sentences:"
            continue
        # A formula block keeps its line breaks; prose is split into sentences.
        pieces = [joined] if "=" in joined and not re.search(r"[.?!]\s", joined) else _SENTENCE.split(" ".join(joined.split()))
        statements.extend(p.strip() for p in pieces if len(p.strip()) > 2 and not p.strip().endswith("?"))

    incomplete: list[str] = []
    if truncated and statements and not statements[-1].endswith((".", "!")):
        incomplete.append(statements.pop())
    if not statements and not incomplete:
        raise AppError("llm_malformed_response", "No statements could be read from the model reply", status_code=500)
    return statements[:MAX_STATEMENTS_PER_CALL], incomplete


def run_units(llm, units: list[Unit], *, budget_seconds: float, on_progress=None) -> Outcome:
    outcome = Outcome()
    started = time.perf_counter()
    for number, unit in enumerate(units, start=1):
        if time.perf_counter() - started > budget_seconds:
            outcome.warnings.append(f"Generation time budget reached; {len(units) - number + 1} call(s) not made")
            break
        run_unit(llm, unit, outcome)
        if on_progress:
            on_progress(number)
    return outcome


def run_unit(llm, unit: Unit, outcome: Outcome) -> int:
    """Run one call and merge it into ``outcome``. Returns how many claims it added."""
    supplied = [e.evidence_id for e in unit.evidence]
    record = GenerationRecord(part=unit.part, question=unit.question, evidence_ids=supplied)
    outcome.records.append(record)
    began = time.perf_counter()
    try:
        raw = run_tracked(llm, lambda: llm.generate_json(unit.question, unit.evidence))
    except AppError as exc:
        if exc.code not in CALL_ERRORS:
            raise
        record.outcome, record.error_code = "failed", exc.code
        record.raw_output = str((exc.details or {}).get("raw") or "") or None
        record.seconds = round(time.perf_counter() - began, 1)
        outcome.errors.append(exc)
        outcome.warnings.append(exc.message)
        return 0
    record.seconds = round(time.perf_counter() - began, 1)
    record.raw_output = raw.get("_raw")
    record.output_tokens = raw.get("_output_tokens")
    record.truncated = bool(raw.get("_truncated") or raw.get("_recovered"))
    if record.truncated:
        outcome.warnings.append("A model reply was incomplete or malformed; only its complete statements were kept")

    proposed = [c for c in raw.get("claims") or [] if isinstance(c, dict)]
    for text in raw.get("_incomplete") or []:
        outcome.withheld.append(WithheldClaim(claim_text=text, part=unit.part, reason="Cut off by the reply limit", evidence_ids=supplied))
    if not proposed and str(raw.get("status")) == "answered" and not str(raw.get("answer") or "").strip():
        error = AppError("llm_empty_response", "Model returned empty answer text", status_code=500)
        record.outcome, record.error_code = "failed", error.code
        outcome.errors.append(error)
        outcome.warnings.append(error.message)
        return 0
    outcome.conflicting |= str(raw.get("status")) == "conflicting_evidence"

    added = 0
    for claim in proposed:
        text = str(claim.get("claim_text") or "").strip()
        if not text:
            continue
        # A backend that names evidence is checked against this call; otherwise the server attaches it.
        named = [x for x in claim.get("supporting_evidence_ids") or [] if isinstance(x, str)]
        for unknown in (x for x in named if x not in supplied):
            outcome.warnings.append(f"Rejected claim evidence_id: {unknown}")
        ids = [x for x in named if x in supplied] if named else supplied
        if not ids:
            outcome.withheld.append(WithheldClaim(claim_text=text, part=unit.part, reason="Cites evidence that was not supplied", evidence_ids=named))
            outcome.warnings.append("Removed a claim that cited no supplied evidence")
            continue
        outcome.claims.append({"claim_id": f"c{len(outcome.claims) + 1}", "claim_text": text, "supporting_evidence_ids": ids, "part": unit.part})
        added += 1
    record.outcome = "statements" if added else "no_answer"
    return added
