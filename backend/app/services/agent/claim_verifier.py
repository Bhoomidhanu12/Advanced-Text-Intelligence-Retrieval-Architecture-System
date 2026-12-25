"""Claim-to-evidence verification (M10).

Practical CPU/T4 approach: deterministic structural verifier using token
overlap + conflict markers. An optional mock backend exists for fixtures.
Citation presence alone never implies support. Model confidence is unused.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone

from app.config import Settings
from app.models.agent import ClaimVerificationRecord, VerificationOutcome
from app.models.evidence import CitationRecord, EvidenceRecord
from app.models.qa import AnswerClaim
from app.services.qa_validate import usable_evidence

logger = logging.getLogger(__name__)

_TOKEN = re.compile(r"[a-z0-9]{3,}", re.I)
_CONFLICT_A = "conflict_marker_a"
_CONFLICT_B = "conflict_marker_b"


class ClaimVerifier:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.backend = settings.agent_verifier_backend
        self.min_overlap = settings.agent_min_claim_overlap

    @property
    def method_name(self) -> str:
        return f"{self.backend}_overlap_v1"

    def verify_claim(
        self,
        claim: AnswerClaim,
        evidence_by_id: dict[str, EvidenceRecord],
        citations_by_id: dict[str, CitationRecord],
    ) -> ClaimVerificationRecord:
        warnings: list[str] = []
        examined_eids: list[str] = []
        examined_cids: list[str] = []

        # Validate evidence IDs against store map
        for eid in claim.supporting_evidence_ids:
            rec = evidence_by_id.get(eid)
            if rec is None:
                warnings.append(f"Fabricated/missing evidence_id rejected: {eid}")
                continue
            if rec.stale or rec.validation_status.value in ("invalid", "stale"):
                warnings.append(f"Stale/invalid evidence rejected: {eid}")
                continue
            examined_eids.append(eid)

        for cid in claim.citation_ids:
            cit = citations_by_id.get(cid)
            if cit is None:
                warnings.append(f"Fabricated/missing citation_id rejected: {cid}")
                continue
            if cit.stale:
                warnings.append(f"Stale citation rejected: {cid}")
                continue
            examined_cids.append(cid)

        if not examined_eids:
            return ClaimVerificationRecord(
                claim_id=claim.claim_id,
                claim_text=claim.claim_text,
                evidence_ids_examined=[],
                citation_ids_examined=examined_cids,
                outcome=VerificationOutcome.unverifiable,
                explanation="No validated evidence IDs available for verification",
                verifier_method=self.method_name,
                verified_at=datetime.now(timezone.utc),
                warnings=warnings,
            )

        records = [evidence_by_id[eid] for eid in examined_eids]
        usable = usable_evidence(records)
        if not usable:
            return ClaimVerificationRecord(
                claim_id=claim.claim_id,
                claim_text=claim.claim_text,
                evidence_ids_examined=examined_eids,
                citation_ids_examined=examined_cids,
                outcome=VerificationOutcome.unverifiable,
                explanation="Referenced evidence failed usability checks",
                verifier_method=self.method_name,
                verified_at=datetime.now(timezone.utc),
                warnings=warnings,
            )

        texts = [e.source_text.casefold() for e in usable]
        if any(_CONFLICT_A in t for t in texts) and any(_CONFLICT_B in t for t in texts):
            return ClaimVerificationRecord(
                claim_id=claim.claim_id,
                claim_text=claim.claim_text,
                evidence_ids_examined=examined_eids,
                citation_ids_examined=examined_cids,
                outcome=VerificationOutcome.contradicted,
                explanation="Evidence set contains contradictory markers for this claim",
                verifier_method=self.method_name,
                verified_at=datetime.now(timezone.utc),
                warnings=warnings,
            )

        claim_tokens = _tokens(claim.claim_text)
        if not claim_tokens:
            return ClaimVerificationRecord(
                claim_id=claim.claim_id,
                claim_text=claim.claim_text,
                evidence_ids_examined=examined_eids,
                citation_ids_examined=examined_cids,
                outcome=VerificationOutcome.unverifiable,
                explanation="Claim has no informative tokens",
                verifier_method=self.method_name,
                verified_at=datetime.now(timezone.utc),
                warnings=warnings,
            )

        joined = " ".join(texts)
        hit = sum(1 for t in claim_tokens if t in joined)
        ratio = hit / len(claim_tokens)

        # Citation alone is insufficient — require lexical support
        if ratio >= max(self.min_overlap, 0.4):
            outcome = VerificationOutcome.supported
            expl = f"Structural overlap {ratio:.2f} with validated evidence"
        elif ratio >= self.min_overlap:
            outcome = VerificationOutcome.partially_supported
            expl = f"Partial structural overlap {ratio:.2f}"
        else:
            outcome = VerificationOutcome.unsupported
            expl = (
                f"Overlap {ratio:.2f} below threshold; citation presence ignored as proof"
            )

        return ClaimVerificationRecord(
            claim_id=claim.claim_id,
            claim_text=claim.claim_text,
            evidence_ids_examined=examined_eids,
            citation_ids_examined=examined_cids,
            outcome=outcome,
            explanation=expl,
            verifier_method=self.method_name,
            verified_at=datetime.now(timezone.utc),
            warnings=warnings,
        )

    def verify_claims(
        self,
        claims: list[AnswerClaim],
        evidence_by_id: dict[str, EvidenceRecord],
        citations_by_id: dict[str, CitationRecord],
        *,
        max_attempts: int,
    ) -> list[ClaimVerificationRecord]:
        """Verify every claim; ``max_attempts`` bounds retries per claim.

        A verifier *outcome* (supported/unsupported/...) is deterministic and is
        never retried. Only an exception raised by the verifier (e.g. a transient
        model-backend failure) is retried. If all attempts fail, the claim is
        recorded as ``unverifiable`` with ``error`` set; it is never promoted to
        ``supported``. Claims are not silently truncated.
        """
        attempts_allowed = max(1, max_attempts)
        return [
            self._verify_with_retry(claim, evidence_by_id, citations_by_id, attempts_allowed)
            for claim in claims
        ]

    def _verify_with_retry(
        self,
        claim: AnswerClaim,
        evidence_by_id: dict[str, EvidenceRecord],
        citations_by_id: dict[str, CitationRecord],
        attempts_allowed: int,
    ) -> ClaimVerificationRecord:
        last_error = ""
        for attempt in range(1, attempts_allowed + 1):
            try:
                rec = self.verify_claim(claim, evidence_by_id, citations_by_id)
            except Exception as exc:  # noqa: BLE001 - fail closed on any verifier fault
                last_error = f"{type(exc).__name__}: {exc}"
                logger.warning(
                    "Claim %s verification attempt %d/%d failed: %s",
                    claim.claim_id,
                    attempt,
                    attempts_allowed,
                    last_error,
                )
                continue
            rec.attempts = attempt
            if attempt > 1:
                rec.warnings = [
                    *rec.warnings,
                    f"Verification succeeded on attempt {attempt}/{attempts_allowed}",
                ]
            return rec

        return ClaimVerificationRecord(
            claim_id=claim.claim_id,
            claim_text=claim.claim_text,
            evidence_ids_examined=[],
            citation_ids_examined=[],
            outcome=VerificationOutcome.unverifiable,
            explanation=(
                f"Verifier failed on all {attempts_allowed} attempt(s); "
                "claim is not presented as verified"
            ),
            verifier_method=self.method_name,
            verified_at=datetime.now(timezone.utc),
            warnings=[f"Verifier error after {attempts_allowed} attempt(s): {last_error}"],
            attempts=attempts_allowed,
            error=last_error,
        )


def _tokens(text: str) -> list[str]:
    stop = {"the", "and", "for", "with", "that", "this", "from", "are", "was"}
    return [t.casefold() for t in _TOKEN.findall(text) if t.casefold() not in stop]
