"""Question complexity analysis (M10)."""

from __future__ import annotations

import re

from app.models.agent import ComplexityLevel

_COMPARE = re.compile(
    r"\b(compare|versus|vs\.?|difference|differ|across|contrast)\b", re.I
)
_MULTI_HOP = re.compile(
    r"\b(how does .+ develop|based on|given that|which then|as a result)\b", re.I
)
_AND_PARTS = re.compile(r"\band\b|\bthen\b|;", re.I)


def analyze_complexity(question: str) -> ComplexityLevel:
    q = (question or "").strip()
    if not q:
        return ComplexityLevel.simple
    if _COMPARE.search(q):
        return ComplexityLevel.comparative
    if _MULTI_HOP.search(q):
        return ComplexityLevel.multi_hop
    # Multi-part: multiple clauses with "and" asking for distinct things
    if _AND_PARTS.search(q) and ("?" in q or len(q.split()) > 12):
        # Avoid splitting simple "X and Y" noun phrases only
        if re.search(r"\b(explain|describe|how|what|why|compare)\b", q, re.I):
            return ComplexityLevel.multi_part
    return ComplexityLevel.simple
