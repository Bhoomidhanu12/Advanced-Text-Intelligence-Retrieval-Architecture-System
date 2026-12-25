"""Backend stabilization: M10 verification retries and M7 reranking invariants.

All backends are mock/structural (see conftest.py). These tests validate
contracts and control flow only; they say nothing about MiniLM / CrossEncoder /
Qwen quality.
"""

from __future__ import annotations

import random

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.errors import AppError
from app.models.agent import VerificationOutcome
from app.models.evidence import CitationRecord, EvidenceRecord, EvidenceValidationStatus
from app.models.qa import AnswerClaim
from app.models.retrieval import HybridSearchResponse, RetrievalHit
from app.services.agent.claim_verifier import ClaimVerifier
from app.services.ids import text_hash
from app.services.rerank_service import RerankService
from app.services.reranker import MockRerankerBackend, RerankerBackend

# ---------------------------------------------------------------- helpers


def _ev(eid: str, text: str) -> EvidenceRecord:
    return EvidenceRecord(
        evidence_id=eid,
        document_id="d1",
        chunk_id=f"c-{eid}",
        source_text=text,
        text_hash=text_hash(text),
        validation_status=EvidenceValidationStatus.valid,
        physical_page_indices=[0],
        page_labels=["1"],
        section_path="Ch / Sec",
    )


def _cit(eid: str) -> CitationRecord:
    return CitationRecord(
        citation_id=f"cit-{eid}",
        evidence_id=eid,
        document_id="d1",
        chunk_id=f"c-{eid}",
        display_label="Doc - Ch / Sec - pp. 1",
        validation_status=EvidenceValidationStatus.valid,
    )


def _claim(cid: str, text: str, eid: str = "e1") -> AnswerClaim:
    return AnswerClaim(
        claim_id=cid,
        claim_text=text,
        supporting_evidence_ids=[eid],
        citation_ids=[f"cit-{eid}"],
    )


GOOD_TEXT = "The central argument thesis is clearly stated"
GOOD_EVIDENCE = {"e1": _ev("e1", GOOD_TEXT + " here.")}
GOOD_CITATIONS = {"cit-e1": _cit("e1")}


def _hit(chunk_id: str, text: str, *, rank: int, hybrid: float) -> RetrievalHit:
    return RetrievalHit(
        chunk_id=chunk_id,
        document_id="doc",
        rank=rank,
        score=hybrid,
        score_type="rrf",
        hybrid_score=hybrid,
        bm25_rank=rank,
        dense_rank=(rank % 3) + 1,
        bm25_score=1.5 - 0.1 * rank,
        dense_score=0.9 - 0.05 * rank,
        contributing_retrievers=["bm25", "dense"],
        text=text,
        section_title="S",
        section_path="Ch / S",
        physical_page_indices=[rank],
        page_labels=[str(rank + 1)],
        start_physical_page_index=rank,
        end_physical_page_index=rank,
        node_id=f"n{rank}",
        parent_node_id="root",
        chunk_index=rank,
        text_hash=f"h-{chunk_id}",
        retrieval_method="hybrid",
        source_start_offset=rank * 100,
        source_end_offset=rank * 100 + len(text),
    )


def _candidates() -> list[RetrievalHit]:
    texts = [
        "tomato gardening tips for spring",
        "the author explains the central argument clearly",
        "argument about something else entirely",
        "central argument central argument author explanation",
        "unrelated weather report",
    ]
    return [
        _hit(f"chunk{i}", t, rank=i + 1, hybrid=1.0 / (60 + i + 1)) for i, t in enumerate(texts)
    ]


def _service(settings: Settings, backend: RerankerBackend | None = None) -> RerankService:
    svc = RerankService(settings, hybrid=None)  # type: ignore[arg-type]
    svc._backend = backend or MockRerankerBackend(settings)
    return svc


QUERY = "central argument author explanation"

# ------------------------------------------------ M10 verification retries


class _CountingVerifier(ClaimVerifier):
    """Fails ``fail_times`` times per claim, then behaves normally."""

    def __init__(self, settings: Settings, fail_times: int) -> None:
        super().__init__(settings)
        self.fail_times = fail_times
        self.calls: dict[str, int] = {}

    def verify_claim(self, claim, evidence_by_id, citations_by_id):  # type: ignore[override]
        n = self.calls.get(claim.claim_id, 0) + 1
        self.calls[claim.claim_id] = n
        if n <= self.fail_times:
            raise RuntimeError(f"transient backend failure #{n}")
        return super().verify_claim(claim, evidence_by_id, citations_by_id)


def test_retry_recovers_from_transient_verifier_failure(settings: Settings) -> None:
    v = _CountingVerifier(settings, fail_times=1)
    recs = v.verify_claims(
        [_claim("c1", GOOD_TEXT)], GOOD_EVIDENCE, GOOD_CITATIONS, max_attempts=2
    )
    assert v.calls == {"c1": 2}
    assert recs[0].outcome == VerificationOutcome.supported
    assert recs[0].attempts == 2
    assert recs[0].error is None
    assert any("attempt 2/2" in w for w in recs[0].warnings)


def test_retry_exhaustion_fails_closed(settings: Settings) -> None:
    v = _CountingVerifier(settings, fail_times=99)
    recs = v.verify_claims(
        [_claim("c1", GOOD_TEXT)], GOOD_EVIDENCE, GOOD_CITATIONS, max_attempts=3
    )
    assert v.calls == {"c1": 3}  # exactly max_attempts, no more
    rec = recs[0]
    assert rec.outcome == VerificationOutcome.unverifiable
    assert rec.attempts == 3
    assert rec.error and "RuntimeError" in rec.error
    assert rec.evidence_ids_examined == []  # nothing was actually examined
    assert any("Verifier error after 3 attempt(s)" in w for w in rec.warnings)


def test_max_attempts_one_means_no_retry(settings: Settings) -> None:
    v = _CountingVerifier(settings, fail_times=99)
    recs = v.verify_claims(
        [_claim("c1", GOOD_TEXT)], GOOD_EVIDENCE, GOOD_CITATIONS, max_attempts=1
    )
    assert v.calls == {"c1": 1}
    assert recs[0].outcome == VerificationOutcome.unverifiable


def test_deterministic_outcomes_are_never_retried(settings: Settings) -> None:
    v = _CountingVerifier(settings, fail_times=0)
    unsupported = _claim("c1", "Completely different zebra quantum topic words")
    recs = v.verify_claims([unsupported], GOOD_EVIDENCE, GOOD_CITATIONS, max_attempts=5)
    assert recs[0].outcome == VerificationOutcome.unsupported
    assert v.calls == {"c1": 1}
    assert recs[0].attempts == 1


def test_retries_are_per_claim_and_isolated(settings: Settings) -> None:
    class _FailsOnlyC1(ClaimVerifier):
        calls: dict[str, int] = {}

        def verify_claim(self, claim, evidence_by_id, citations_by_id):  # type: ignore[override]
            self.calls[claim.claim_id] = self.calls.get(claim.claim_id, 0) + 1
            if claim.claim_id == "c1":
                raise RuntimeError("boom")
            return super().verify_claim(claim, evidence_by_id, citations_by_id)

    v = _FailsOnlyC1(settings)
    v.calls = {}
    recs = v.verify_claims(
        [_claim("c1", GOOD_TEXT), _claim("c2", GOOD_TEXT)],
        GOOD_EVIDENCE,
        GOOD_CITATIONS,
        max_attempts=2,
    )
    assert [r.claim_id for r in recs] == ["c1", "c2"]  # order preserved
    assert recs[0].outcome == VerificationOutcome.unverifiable
    assert recs[1].outcome == VerificationOutcome.supported
    assert v.calls == {"c1": 2, "c2": 1}


def test_no_silent_claim_truncation(settings: Settings) -> None:
    """Regression: old code capped claims at max_attempts * 50."""
    v = ClaimVerifier(settings)
    claims = [_claim(f"c{i}", GOOD_TEXT) for i in range(120)]
    recs = v.verify_claims(claims, GOOD_EVIDENCE, GOOD_CITATIONS, max_attempts=1)
    assert len(recs) == 120
    assert {r.claim_id for r in recs} == {c.claim_id for c in claims}


def _prepare(client: TestClient, page: str) -> str:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), page)
    doc.set_toc([[1, "Sec1", 1]])
    data = doc.tobytes()
    doc.close()
    up = client.post("/api/documents", files={"file": ("a.pdf", data, "application/pdf")})
    assert up.status_code == 201
    doc_id = up.json()["document_id"]
    assert client.post(f"/api/documents/{doc_id}/parse").status_code == 200
    assert client.post(f"/api/documents/{doc_id}/chunks").status_code == 200
    assert client.post(f"/api/documents/{doc_id}/dense-index").status_code == 200
    return doc_id


PAGE = "Stabilize uniquephrase central argument is verified completely."


def test_agentic_verifier_outage_reports_verification_failed(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A verifier fault is not 'insufficient evidence'; no unverified claim is shown."""
    doc_id = _prepare(client, PAGE)

    def _boom(self, claim, evidence_by_id, citations_by_id):  # noqa: ANN001
        raise RuntimeError("verifier backend down")

    monkeypatch.setattr(ClaimVerifier, "verify_claim", _boom)
    resp = client.post(
        "/api/qa/agentic",
        json={"query": PAGE, "document_ids": [doc_id], "max_iterations": 3},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "verification_failed"
    assert body["stopping_reason"] == "verification_failed"
    assert body["claims"] == []
    assert body["citations"] == []
    assert body["iteration_count"] == 1  # did not burn the iteration budget
    assert "could not be completed" in body["answer"]
    summaries = body["verification_summaries"]
    assert summaries and all(s["outcome"] == "unverifiable" for s in summaries)
    assert all(s["attempts"] == 2 for s in summaries)  # AGENT_MAX_VERIFY_ATTEMPTS default
    assert any("Verifier failed" in w for w in body["warnings"])


def test_agentic_transient_verifier_failure_recovers(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    doc_id = _prepare(client, PAGE)
    real = ClaimVerifier.verify_claim
    seen: dict[str, int] = {}

    def _flaky(self, claim, evidence_by_id, citations_by_id):  # noqa: ANN001
        seen[claim.claim_id] = seen.get(claim.claim_id, 0) + 1
        if seen[claim.claim_id] == 1:
            raise RuntimeError("transient")
        return real(self, claim, evidence_by_id, citations_by_id)

    monkeypatch.setattr(ClaimVerifier, "verify_claim", _flaky)
    resp = client.post(
        "/api/qa/agentic",
        json={"query": PAGE, "document_ids": [doc_id], "max_iterations": 3},
    )
    body = resp.json()
    assert resp.status_code == 200, resp.text
    assert body["status"] != "verification_failed"
    assert body["claims"], "claim should survive after the retry succeeds"
    assert all(s["error"] is None for s in body["verification_summaries"])
    assert any(s["attempts"] == 2 for s in body["verification_summaries"])


# ------------------------------------------------ M7 reranking invariants


def test_rerank_ordering_ranks_and_tiebreak(settings: Settings) -> None:
    svc = _service(settings)
    ranked = svc.rerank_candidates(QUERY, _candidates(), top_k=5)
    assert [h.rerank_rank for h in ranked] == [1, 2, 3, 4, 5]
    assert [h.rank for h in ranked] == [1, 2, 3, 4, 5]
    scores = [h.rerank_score for h in ranked]
    assert scores == sorted(scores, reverse=True)
    assert all(h.score == h.rerank_score for h in ranked)
    assert all(h.score_type == "cross_encoder" for h in ranked)
    assert all(h.retrieval_method == "rerank" for h in ranked)
    assert all(h.reranker_model.startswith("mock/") for h in ranked)  # labelled mock


def test_rerank_output_is_subset_without_duplicates(settings: Settings) -> None:
    """Reranking cannot recover or invent chunks that were never retrieved."""
    cands = _candidates()
    ranked = _service(settings).rerank_candidates(QUERY, cands, top_k=3)
    ids = [h.chunk_id for h in ranked]
    assert len(ids) == 3 == len(set(ids))
    assert set(ids) <= {c.chunk_id for c in cands}


def test_rerank_top_k_larger_than_candidates(settings: Settings) -> None:
    ranked = _service(settings).rerank_candidates(QUERY, _candidates(), top_k=50)
    assert len(ranked) == 5


def test_rerank_preserves_prior_provenance_and_scores(settings: Settings) -> None:
    cands = _candidates()
    before = {c.chunk_id: c.model_copy(deep=True) for c in cands}
    ranked = _service(settings).rerank_candidates(QUERY, cands, top_k=5)
    preserved = (
        "chunk_id document_id hybrid_score bm25_rank dense_rank bm25_score dense_score "
        "contributing_retrievers text text_hash section_title section_path "
        "physical_page_indices page_labels start_physical_page_index "
        "end_physical_page_index node_id parent_node_id chunk_index "
        "source_start_offset source_end_offset"
    ).split()
    for h in ranked:
        orig = before[h.chunk_id]
        for field in preserved:
            assert getattr(h, field) == getattr(orig, field), field


def test_rerank_does_not_mutate_inputs(settings: Settings) -> None:
    cands = _candidates()
    snapshot = [c.model_dump() for c in cands]
    _service(settings).rerank_candidates(QUERY, cands, top_k=5)
    assert [c.model_dump() for c in cands] == snapshot
    assert all(c.rerank_score is None and c.rerank_rank is None for c in cands)


def test_rerank_is_input_order_independent(settings: Settings) -> None:
    svc = _service(settings)
    base = [h.chunk_id for h in svc.rerank_candidates(QUERY, _candidates(), top_k=5)]
    for seed in range(5):
        shuffled = _candidates()
        random.Random(seed).shuffle(shuffled)
        got = [h.chunk_id for h in svc.rerank_candidates(QUERY, shuffled, top_k=5)]
        assert got == base


class _ConstantBackend(RerankerBackend):
    backend_name = "mock"
    model_id = "mock/constant"

    def score_pairs(self, pairs):  # type: ignore[override]
        return [0.5] * len(pairs)


def test_rerank_ties_break_by_chunk_id(settings: Settings) -> None:
    cands = _candidates()
    cands.reverse()
    ranked = _service(settings, _ConstantBackend()).rerank_candidates(QUERY, cands, top_k=5)
    ids = [h.chunk_id for h in ranked]
    assert ids == sorted(ids)


class _ShortBackend(RerankerBackend):
    backend_name = "mock"
    model_id = "mock/short"

    def score_pairs(self, pairs):  # type: ignore[override]
        return [0.1] * (len(pairs) - 1)


def test_rerank_score_count_mismatch_is_an_error(settings: Settings) -> None:
    with pytest.raises(AppError) as exc:
        _service(settings, _ShortBackend()).rerank_candidates(QUERY, _candidates(), top_k=3)
    assert exc.value.code == "reranker_inference_failed"
    assert exc.value.status_code == 500


def test_rerank_empty_and_invalid_top_k(settings: Settings) -> None:
    svc = _service(settings)
    assert svc.rerank_candidates(QUERY, [], top_k=3) == []
    with pytest.raises(AppError) as exc:
        svc.rerank_candidates(QUERY, _candidates(), top_k=0)
    assert exc.value.code == "invalid_top_k"


class _NaNBackend(RerankerBackend):
    backend_name = "mock"
    model_id = "mock/nan"

    def score_pairs(self, pairs):  # type: ignore[override]
        return [float("nan") if i == 1 else 0.5 + i for i in range(len(pairs))]


def test_rerank_rejects_non_finite_scores(settings: Settings) -> None:
    """NaN breaks sort ordering; it must fail loudly, not yield an arbitrary order."""
    with pytest.raises(AppError) as exc:
        _service(settings, _NaNBackend()).rerank_candidates(QUERY, _candidates(), top_k=5)
    assert exc.value.code == "reranker_inference_failed"


class _StubHybrid:
    def __init__(self, cands: list[RetrievalHit]) -> None:
        self.cands = cands
        self.last_request = None

    def search(self, req):  # noqa: ANN001
        self.last_request = req
        return HybridSearchResponse(
            query=req.query,
            rrf_k=req.rrf_k,
            top_k=req.top_k,
            bm25_top_k=req.bm25_top_k,
            dense_top_k=req.dense_top_k,
            bm25_result_count=len(self.cands),
            dense_result_count=len(self.cands),
            bm25_duration_ms=0.0,
            dense_duration_ms=0.0,
            fusion_duration_ms=0.0,
            search_duration_ms=0.0,
            total_candidates=len(self.cands),
            total_results=len(self.cands),
            results=self.cands[: req.top_k],
        )


def test_rerank_search_caps_candidates_and_reports_backend(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.models.retrieval import RerankSearchRequest

    settings.reranker_max_candidates = 3
    stub = _StubHybrid(_candidates())
    svc = RerankService(settings, hybrid=stub, backend=MockRerankerBackend(settings))  # type: ignore[arg-type]
    resp = svc.search(RerankSearchRequest(query=QUERY, candidate_top_k=200, top_k=2))
    assert stub.last_request.top_k == 3  # clamped to reranker_max_candidates
    assert resp.candidate_top_k == 3
    assert resp.candidate_count == 3
    assert resp.total_results == 2
    assert resp.reranker_backend == "mock"
    assert resp.reranker_model.startswith("mock/")
    assert {h.chunk_id for h in resp.results} <= {c.chunk_id for c in stub.cands[:3]}


def test_rerank_search_disabled_and_bad_mode(settings: Settings) -> None:
    from app.models.retrieval import RerankSearchRequest

    svc = RerankService(
        settings, hybrid=_StubHybrid(_candidates()), backend=MockRerankerBackend(settings)  # type: ignore[arg-type]
    )
    with pytest.raises(AppError) as exc:
        svc.search(RerankSearchRequest(query="  ", top_k=2))
    assert exc.value.code == "invalid_query"
    settings.reranker_enabled = False
    with pytest.raises(AppError) as exc:
        svc.search(RerankSearchRequest(query=QUERY, top_k=2))
    assert exc.value.code == "reranker_disabled"
    assert exc.value.status_code == 403
