"""Structured question decomposition (M10)."""

from __future__ import annotations

import re

from app.errors import AppError
from app.models.agent import ComplexityLevel, Subquestion, SubquestionStatus
from app.services.agent.ids import stable_subquestion_id
from app.services.agent.query_analyzer import analyze_complexity
from app.services.question_parts import identify_subquestions


def decompose_question(
    question: str,
    *,
    execution_id: str,
    max_subquestions: int,
) -> tuple[ComplexityLevel, list[Subquestion], list[str]]:
    """Return complexity, subquestions, warnings. Simple questions → single subquestion."""
    warnings: list[str] = []
    q = (question or "").strip()
    if not q:
        raise AppError("invalid_query", "Query must be a non-empty string", status_code=400)

    complexity = analyze_complexity(q)
    identified = identify_subquestions(q)
    if len(identified) > 1 and complexity == ComplexityLevel.simple:
        complexity = ComplexityLevel.multi_part
    if complexity == ComplexityLevel.simple:
        sq = Subquestion(
            subquestion_id=stable_subquestion_id(execution_id, 0, q),
            text=q,
            purpose="answer_original",
            status=SubquestionStatus.pending,
        )
        return complexity, [sq], warnings

    parts = identified if len(identified) > 1 else _split_parts(q, complexity)
    # Deduplicate
    seen: set[str] = set()
    unique: list[str] = []
    for p in parts:
        key = re.sub(r"\s+", " ", p.strip().lower())
        if not key or key in seen:
            warnings.append(f"Dropped redundant subquestion: {p[:60]}")
            continue
        # Reject instruction-like injections from question itself still OK;
        # do not invent requirements
        seen.add(key)
        unique.append(p.strip())

    if not unique:
        unique = [q]
        warnings.append("Decomposition produced no parts; using original question")

    if len(unique) > max_subquestions:
        warnings.append(
            f"Grouped {len(unique)} subquestions into {max_subquestions} to fit "
            "max_subquestions; none dropped"
        )
        unique = _group(unique, max_subquestions)

    subquestions: list[Subquestion] = []
    for i, text in enumerate(unique):
        deps = [subquestions[i - 1].subquestion_id] if i > 0 and complexity == ComplexityLevel.multi_hop else []
        subquestions.append(
            Subquestion(
                subquestion_id=stable_subquestion_id(execution_id, i, text),
                text=text,
                purpose=_purpose(complexity, i),
                dependency_ids=deps,
                status=SubquestionStatus.pending,
            )
        )
    return complexity, subquestions, warnings


def validate_decomposition(subquestions: list[Subquestion], *, max_subquestions: int) -> None:
    if not subquestions:
        raise AppError("invalid_decomposition", "Decomposition empty", status_code=400)
    if len(subquestions) > max_subquestions:
        raise AppError(
            "invalid_decomposition",
            f"Too many subquestions ({len(subquestions)} > {max_subquestions})",
            status_code=400,
        )
    ids = [s.subquestion_id for s in subquestions]
    if len(ids) != len(set(ids)):
        raise AppError("invalid_decomposition", "Duplicate subquestion IDs", status_code=400)
    for s in subquestions:
        if not s.text.strip():
            raise AppError("invalid_decomposition", "Empty subquestion text", status_code=400)


def _purpose(complexity: ComplexityLevel, index: int) -> str:
    if complexity == ComplexityLevel.comparative:
        return "compare_aspect" if index else "compare_basis"
    if complexity == ComplexityLevel.multi_hop:
        return "hop_step"
    return "answer_part"


def _split_parts(question: str, complexity: ComplexityLevel) -> list[str]:
    q = question.strip()
    if complexity == ComplexityLevel.comparative:
        # "Compare A and B ..." / "Compare A across B"
        m = re.match(
            r"(?i)^\s*compare\s+(.+?)\s+(?:and|versus|vs\.?|across|with)\s+(.+?)(?:\s+and\s+explain\s+(.+))?$",
            q.rstrip("?"),
        )
        if m:
            a, b, extra = m.group(1), m.group(2), m.group(3)
            parts = [f"What is {a.strip()}?", f"What is {b.strip()}?"]
            if extra:
                parts.append(extra.strip() + ("?" if not extra.strip().endswith("?") else ""))
            else:
                parts.append(f"How do {a.strip()} and {b.strip()} relate or differ?")
            return parts
        # Fallback: keep original + aspect
        return [q, "What supporting details develop the comparison?"]

    # Parts could not be identified with confidence: keep the question whole.
    return [q]


def _group(parts: list[str], limit: int) -> list[str]:
    """Join consecutive parts into ``limit`` groups without cutting any of them."""
    size, extra = divmod(len(parts), limit)
    groups, start = [], 0
    for i in range(limit):
        end = start + size + (1 if i < extra else 0)
        groups.append("\n".join(parts[start:end]))
        start = end
    return groups
