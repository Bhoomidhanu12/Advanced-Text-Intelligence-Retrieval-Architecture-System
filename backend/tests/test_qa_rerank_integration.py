"""POST /api/qa/answer with retrieval_mode="rerank" — end-to-end with mock backends.

Mock backends make these tests deterministic. They verify wiring, provenance,
error handling and honest backend reporting; they say nothing about model quality.
"""

from __future__ import annotations

import sys

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.services.ids import text_hash
from app.services.reranker import RerankerBackend

PAGES = [
    "Alpha section explains the central argument with clear reasoning.",
    "Beta section discusses the quokka habitat in considerable detail and length overall.",
    "Gamma section covers the budget.",
]
QUERY = "section central argument reasoning quokka budget"


def _prepare(client: TestClient, pages: list[str] = PAGES) -> str:
    doc = pymupdf.open()
    for text in pages:
        doc.new_page().insert_text((72, 72), text)
    doc.set_toc([[1, f"Sec{i + 1}", i + 1] for i in range(len(pages))])
    data = doc.tobytes()
    doc.close()
    up = client.post("/api/documents", files={"file": ("q.pdf", data, "application/pdf")})
    assert up.status_code == 201
    doc_id = up.json()["document_id"]
    for step in ("parse", "chunks", "index", "dense-index"):
        assert client.post(f"/api/documents/{doc_id}/{step}").status_code == 200, step
    return doc_id


def _qa(client: TestClient, doc_id: str, **over):
    body = {
        "query": QUERY,
        "document_ids": [doc_id],
        "retrieval_mode": "rerank",
        "candidate_top_k": 10,
        "evidence_top_k": 5,
    }
    body.update(over)
    return client.post("/api/qa/answer", json=body)


def _err(resp) -> dict:
    body = resp.json()
    assert set(body) == {"error"}, body
    assert set(body["error"]) >= {"code", "message", "details"}
    return body["error"]


class _BadScores(RerankerBackend):
    backend_name = "mock"
    kind = "mock"

    def __init__(self, scores_fn) -> None:
        self.model_id = "mock/bad-scores"
        self._fn = scores_fn

    def score_pairs(self, pairs):
        return self._fn(pairs)


class _LengthReranker(RerankerBackend):
    """Deterministic: longer passage = more relevant (differs from BM25/RRF order)."""

    backend_name = "mock"
    kind = "mock"
    model_id = "mock/length-reranker"

    def score_pairs(self, pairs):
        return [float(len(doc)) for _q, doc in pairs]


# ------------------------------------------------------------------ success + provenance


def test_rerank_success_end_to_end(client: TestClient) -> None:
    doc_id = _prepare(client)
    r = _qa(client, doc_id)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["retrieval_mode"] == "rerank"
    assert body["status"] == "answered"
    assert body["claims"] and body["citations"]
    ranks = [e["rerank_rank"] for e in body["evidence"]]
    assert ranks and all(isinstance(x, int) for x in ranks)
    assert ranks == sorted(ranks)
    by = {b["component"]: b for b in body["backends"]}
    assert set(by) == {"embedding", "reranker", "llm"}
    assert by["reranker"]["kind"] == "mock" and by["reranker"]["inference_succeeded"] is True
    assert by["llm"]["kind"] == "mock" and by["llm"]["inference_succeeded"] is True
    assert body["metadata"]["llm_invoked"] is True


def test_rerank_mode_preserves_original_ranks_and_provenance(client: TestClient, settings) -> None:
    doc_id = _prepare(client)
    direct = client.post(
        "/api/search/rerank",
        json={"query": QUERY, "document_ids": [doc_id], "top_k": 10, "candidate_top_k": 10},
    )
    assert direct.status_code == 200
    direct_by_chunk = {h["chunk_id"]: h for h in direct.json()["results"]}

    body = _qa(client, doc_id).json()
    from app.services.storage import DocumentStore

    chunks = {c.chunk_id: c for c in DocumentStore(settings).get_chunks(doc_id).chunks}
    assert body["evidence"]
    for ev in body["evidence"]:
        src = direct_by_chunk[ev["chunk_id"]]
        # component ranks / scores are never overwritten by the reranker
        assert ev["bm25_rank"] == src["bm25_rank"]
        assert ev["dense_rank"] == src["dense_rank"]
        assert ev["hybrid_score"] == pytest.approx(src["hybrid_score"])
        assert ev["rerank_rank"] == src["rerank_rank"]
        assert ev["rerank_score"] == pytest.approx(src["rerank_score"])
        assert ev["contributing_retrievers"] == src["contributing_retrievers"]
        # M3 provenance copied verbatim from the stored chunk
        chunk = chunks[ev["chunk_id"]]
        assert ev["document_id"] == doc_id
        assert ev["section_path"] == chunk.section_path
        assert ev["physical_page_indices"] == chunk.physical_page_indices
        assert ev["page_labels"] == chunk.page_labels
        assert ev["text_hash"] == chunk.text_hash == text_hash(ev["source_text"])
        assert ev["source_text"] == chunk.text


def test_citations_come_from_evidence_and_chunks(client: TestClient) -> None:
    doc_id = _prepare(client)
    body = _qa(client, doc_id).json()
    evidence_ids = {e["evidence_id"] for e in body["evidence"]}
    chunk_ids = {e["chunk_id"] for e in body["evidence"]}
    assert body["citations"]
    for c in body["citations"]:
        assert c["evidence_id"] in evidence_ids
        assert c["chunk_id"] in chunk_ids
        assert c["document_id"] == doc_id
        assert c["display_label"]
    for claim in body["claims"]:
        assert claim["supporting_evidence_ids"]
        assert set(claim["supporting_evidence_ids"]) <= evidence_ids
        assert set(claim["citation_ids"]) <= {c["citation_id"] for c in body["citations"]}


def test_reranker_changes_evidence_order_but_not_original_ranks(
    client: TestClient, monkeypatch
) -> None:
    doc_id = _prepare(client)
    hybrid = _qa(client, doc_id, retrieval_mode="hybrid", evidence_top_k=5).json()
    hybrid_ranks = {e["chunk_id"]: e["bm25_rank"] for e in hybrid["evidence"]}

    monkeypatch.setattr(
        "app.services.rerank_service.get_reranker_backend", lambda _s: _LengthReranker()
    )
    body = _qa(client, doc_id, evidence_top_k=5).json()
    assert body["status"] == "answered"
    lengths = [len(e["source_text"]) for e in body["evidence"]]
    assert lengths == sorted(lengths, reverse=True)  # evidence follows rerank order
    assert [e["rerank_rank"] for e in body["evidence"]] == list(range(1, len(lengths) + 1))
    for e in body["evidence"]:  # fused/component ranks survive the rerank
        assert e["bm25_rank"] == hybrid_ranks.get(e["chunk_id"], e["bm25_rank"])
    reranker = {b["component"]: b for b in body["backends"]}["reranker"]
    assert reranker["model_id"] == "mock/length-reranker"  # instance identity, not config


# ------------------------------------------------------------------ empty candidates


def test_empty_candidates_abstain_without_invoking_llm(client: TestClient) -> None:
    doc_id = _prepare(client)
    r = _qa(client, doc_id, section_path_contains="no-such-section-zzz")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "insufficient_evidence"
    assert body["claims"] == [] and body["citations"] == [] and body["evidence"] == []
    assert body["metadata"]["reason"] == "no_usable_evidence"
    assert body["metadata"]["llm_invoked"] is False
    assert "llm" not in {b["component"] for b in body["backends"]}


def test_query_with_no_lexical_or_dense_hits_abstains(client: TestClient) -> None:
    doc_id = _prepare(client, ["Completely unrelated tomato soup recipe."])
    r = _qa(client, doc_id, query="xylophone zeppelin", section_path_contains="absent")
    assert r.status_code == 200
    assert r.json()["status"] == "insufficient_evidence"


# ------------------------------------------------------------------ reranker unavailable / disabled


def test_reranker_unavailable_is_503_not_mock(client: TestClient, monkeypatch) -> None:
    doc_id = _prepare(client)
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    monkeypatch.setenv("RERANKER_BACKEND", "cross_encoder")
    get_settings.cache_clear()
    from app.services.reranker import reset_reranker_backend

    reset_reranker_backend()
    r = _qa(client, doc_id)
    assert r.status_code == 503, r.text
    assert _err(r)["code"] == "reranker_unavailable"
    # status endpoint agrees and does not claim a loaded model
    rr = {b["component"]: b for b in client.get("/api/system/backends").json()["backends"]}["reranker"]
    assert rr["kind"] == "unavailable" and rr["model_loaded"] is False


def test_hybrid_mode_still_works_when_reranker_unavailable(client, monkeypatch) -> None:
    doc_id = _prepare(client)
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    monkeypatch.setenv("RERANKER_BACKEND", "cross_encoder")
    get_settings.cache_clear()
    r = _qa(client, doc_id, retrieval_mode="hybrid")
    assert r.status_code == 200, r.text  # explicit mode choice, not a silent fallback
    assert r.json()["retrieval_mode"] == "hybrid"
    assert "reranker" not in {b["component"] for b in r.json()["backends"]}


def test_reranker_disabled_is_403(client: TestClient, monkeypatch) -> None:
    doc_id = _prepare(client)
    monkeypatch.setenv("RERANKER_ENABLED", "false")
    get_settings.cache_clear()
    r = _qa(client, doc_id)
    assert r.status_code == 403
    assert _err(r)["code"] == "reranker_disabled"


# ------------------------------------------------------------------ invalid scores


@pytest.mark.parametrize(
    "scores_fn,label",
    [
        (lambda pairs: [float("nan")] * len(pairs), "nan"),
        (lambda pairs: [float("inf")] + [0.0] * (len(pairs) - 1), "inf"),
        (lambda pairs: [0.5] * (len(pairs) + 1), "too_many"),
        (lambda pairs: [], "too_few"),
    ],
)
def test_invalid_reranker_scores_fail_loudly(
    client: TestClient, monkeypatch, scores_fn, label: str
) -> None:
    doc_id = _prepare(client)
    monkeypatch.setattr(
        "app.services.rerank_service.get_reranker_backend", lambda _s: _BadScores(scores_fn)
    )
    r = _qa(client, doc_id)
    assert r.status_code == 500, (label, r.text)
    assert _err(r)["code"] == "reranker_inference_failed"


def test_reranker_exception_is_recorded_as_failed_inference(client, monkeypatch) -> None:
    doc_id = _prepare(client)
    bad = _BadScores(lambda pairs: [float("nan")] * len(pairs))
    monkeypatch.setattr("app.services.rerank_service.get_reranker_backend", lambda _s: bad)
    assert _qa(client, doc_id).status_code == 500
    from app.services.backend_status import stats_of

    s = stats_of(bad)
    assert s.failures >= 1 and s.last_error  # NaN recorded even though score_pairs returned


# ------------------------------------------------------------------ error handling


def test_empty_and_blank_query_400(client: TestClient) -> None:
    doc_id = _prepare(client)
    for q in ("", "   "):
        r = _qa(client, doc_id, query=q)
        assert r.status_code == 400
        assert _err(r)["code"] == "invalid_query"


def test_query_too_long_400(client: TestClient) -> None:
    doc_id = _prepare(client)
    r = _qa(client, doc_id, query="x" * 5000)
    assert r.status_code == 400
    assert _err(r)["code"] == "query_too_long"


def test_unknown_document_404(client: TestClient) -> None:
    _prepare(client)
    r = _qa(client, "does-not-exist")
    assert r.status_code == 404
    assert _err(r)["code"] == "document_not_found"


def test_unsupported_retrieval_mode_422(client: TestClient) -> None:
    doc_id = _prepare(client)
    assert _qa(client, doc_id, retrieval_mode="bm25").status_code == 422


def test_missing_dense_index_is_409_not_degraded(client: TestClient) -> None:
    doc_id = _prepare(client)
    assert client.delete(f"/api/documents/{doc_id}/dense-index").status_code in (200, 204)
    r = _qa(client, doc_id)
    assert r.status_code == 409
    assert _err(r)["code"] in ("dense_index_unavailable", "hybrid_indexes_unavailable")


def test_llm_disabled_is_403(client: TestClient, monkeypatch) -> None:
    doc_id = _prepare(client)
    monkeypatch.setenv("LLM_ENABLED", "false")
    get_settings.cache_clear()
    r = _qa(client, doc_id)
    assert r.status_code == 403


def test_generation_failure_is_reported_with_failed_llm_inference(
    client: TestClient, monkeypatch
) -> None:
    from app.errors import AppError
    from app.services.llm import MockLLMGenerator

    def boom(self, question, evidence):
        raise AppError("llm_generation_failed", "boom", status_code=500)

    monkeypatch.setattr(MockLLMGenerator, "generate_json", boom)
    doc_id = _prepare(client)
    r = _qa(client, doc_id)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "generation_error"
    assert body["claims"] == [] and body["citations"] == []
    llm = {b["component"]: b for b in body["backends"]}["llm"]
    assert llm["inference_succeeded"] is False and llm["inference_failures"] >= 1
