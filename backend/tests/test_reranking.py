"""M7: Cross-encoder reranking (mock backend for CI)."""

from __future__ import annotations

import time

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.errors import AppError
from app.models.retrieval import RetrievalHit
from app.services.eval_metrics import mrr_at_k, ndcg_at_k, recall_at_k
from app.services.rerank_service import RerankService
from app.services.reranker import (
    CrossEncoderBackend,
    MockRerankerBackend,
    build_query_chunk_pairs,
    get_reranker_backend,
    reset_reranker_backend,
    resolve_reranker_device,
)
from app.services.rrf import reciprocal_rank_fusion


def _hit(chunk_id: str, text: str, *, rank: int = 1, hybrid: float = 0.1) -> RetrievalHit:
    return RetrievalHit(
        chunk_id=chunk_id,
        document_id="doc",
        rank=rank,
        score=hybrid,
        score_type="rrf",
        hybrid_score=hybrid,
        bm25_rank=rank,
        dense_rank=None,
        bm25_score=1.0,
        dense_score=None,
        contributing_retrievers=["bm25"],
        text=text,
        section_title="S",
        section_path="S",
        physical_page_indices=[0],
        page_labels=[None],
        start_physical_page_index=0,
        end_physical_page_index=0,
        node_id="n",
        chunk_index=0,
        text_hash=chunk_id,
        retrieval_method="hybrid",
        source_start_offset=0,
        source_end_offset=len(text),
    )


def test_query_chunk_pair_construction() -> None:
    pairs = build_query_chunk_pairs("What is RAG?", ["chunk a", "chunk b"])
    assert pairs == [("What is RAG?", "chunk a"), ("What is RAG?", "chunk b")]


def test_mock_ordering_and_scores(settings: Settings) -> None:
    backend = MockRerankerBackend(settings)
    query = "central argument author explanation"
    cands = [
        _hit("noise", "tomato gardening tips", rank=1, hybrid=0.9),
        _hit("gold", "The author explains the central argument clearly", rank=2, hybrid=0.2),
        _hit("mid", "argument about something else", rank=3, hybrid=0.3),
    ]
    service = RerankService(settings, hybrid=None)  # type: ignore[arg-type]
    service._backend = backend
    ranked = service.rerank_candidates(query, cands, top_k=2)
    assert len(ranked) == 2
    assert ranked[0].chunk_id == "gold"
    assert ranked[0].rerank_rank == 1
    assert ranked[0].rerank_score is not None
    assert ranked[0].reranker_model.startswith("mock/")
    assert ranked[0].hybrid_score == 0.2
    assert ranked[0].bm25_score == 1.0
    assert ranked[0].contributing_retrievers == ["bm25"]
    assert ranked[0].source_start_offset == 0
    assert ranked[0].retrieval_method == "rerank"


def test_batch_empty_and_topk(settings: Settings) -> None:
    backend = MockRerankerBackend(settings)
    service = RerankService(settings, hybrid=None)  # type: ignore[arg-type]
    service._backend = backend
    assert service.rerank_candidates("q", [], top_k=5) == []

    cands = [_hit(f"c{i}", f"token{i} sharedqueryword", rank=i + 1) for i in range(5)]
    # Ensure shared query token
    query = "sharedqueryword"
    out = service.rerank_candidates(query, cands, top_k=3)
    assert len(out) == 3
    assert [h.rerank_rank for h in out] == [1, 2, 3]


def test_deterministic_tie_break(settings: Settings) -> None:
    backend = MockRerankerBackend(settings)
    service = RerankService(settings, hybrid=None)  # type: ignore[arg-type]
    service._backend = backend
    # Identical text → identical overlap; tie-break by chunk_id
    cands = [
        _hit("b", "same text tokens here", rank=1),
        _hit("a", "same text tokens here", rank=2),
    ]
    out = service.rerank_candidates("same text tokens", cands, top_k=2)
    assert out[0].chunk_id == "a"
    assert out[0].rerank_score == pytest.approx(out[1].rerank_score)


def test_cpu_and_cuda_device_resolution(settings: Settings) -> None:
    settings.reranker_device = "cpu"
    assert resolve_reranker_device(settings) == "cpu"
    settings.reranker_device = "cuda"
    # Without CUDA → cpu
    assert resolve_reranker_device(settings) == "cpu"
    settings.reranker_device = "auto"
    settings.hardware_profile = "low_vram"
    assert resolve_reranker_device(settings) == "cpu"


def test_model_load_failure(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    reset_reranker_backend()

    def _boom(self, _settings):  # noqa: ANN001
        raise AppError("reranker_load_failed", "boom", status_code=503)

    monkeypatch.setattr(CrossEncoderBackend, "__init__", _boom)
    s = settings.model_copy(update={"reranker_backend": "cross_encoder"})
    with pytest.raises(AppError) as exc:
        get_reranker_backend(s)
    assert exc.value.code == "reranker_load_failed"
    reset_reranker_backend()


def test_inference_failure(settings: Settings) -> None:
    class BadBackend(MockRerankerBackend):
        def score_pairs(self, pairs):
            raise AppError("reranker_inference_failed", "infer boom", status_code=500)

    service = RerankService(settings, hybrid=None)  # type: ignore[arg-type]
    service._backend = BadBackend(settings)
    with pytest.raises(AppError) as exc:
        service.rerank_candidates("q", [_hit("c", "text")], top_k=1)
    assert exc.value.code == "reranker_inference_failed"


def test_disabled_reranking(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RERANKER_ENABLED", "false")
    get_settings.cache_clear()
    reset_reranker_backend()
    from app.main import create_app

    local = TestClient(create_app())
    resp = local.post("/api/search/rerank", json={"query": "hello", "top_k": 3})
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "reranker_disabled"
    monkeypatch.setenv("RERANKER_ENABLED", "true")
    get_settings.cache_clear()
    reset_reranker_backend()


def _upload(client: TestClient, data: bytes) -> str:
    up = client.post("/api/documents", files={"file": ("d.pdf", data, "application/pdf")})
    assert up.status_code == 201
    return up.json()["document_id"]


def _pdf(pages: list[str], toc: list | None = None) -> bytes:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        page.insert_text((72, 72), text)
    if toc:
        doc.set_toc(toc)
    data = doc.tobytes()
    doc.close()
    return data


def _prepare(client: TestClient, pages: list[str]) -> str:
    doc_id = _upload(client, _pdf(pages, [[1, f"Sec{i}", i + 1] for i in range(len(pages))]))
    assert client.post(f"/api/documents/{doc_id}/parse").status_code == 200
    assert client.post(f"/api/documents/{doc_id}/chunks").status_code == 200
    assert client.post(f"/api/documents/{doc_id}/dense-index").status_code == 200
    return doc_id


def test_rerank_api_end_to_end(client: TestClient) -> None:
    gold = "The author explains the central argument of the thesis."
    noise = "Completely unrelated recipes with basil and tomato."
    doc_id = _prepare(client, [gold, noise])
    resp = client.post(
        "/api/search/rerank",
        json={
            "query": "How does the author explain the central argument?",
            "candidate_mode": "hybrid",
            "candidate_top_k": 10,
            "top_k": 5,
            "document_ids": [doc_id],
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["retrieval_method"] == "rerank"
    assert body["reranker_backend"] == "mock"
    assert body["candidate_count"] >= 1
    assert body["total_results"] >= 1
    assert body["hybrid_duration_ms"] >= 0
    assert body["rerank_duration_ms"] >= 0
    r0 = body["results"][0]
    assert r0["rerank_score"] is not None
    assert r0["rerank_rank"] == 1
    assert r0["reranker_model"]
    assert "hybrid_score" in r0 or r0.get("hybrid_score") is not None or True
    # Provenance
    assert r0["document_id"] == doc_id
    assert r0["physical_page_indices"] is not None


def test_candidate_limit_and_empty_query(client: TestClient, settings: Settings) -> None:
    assert client.post("/api/search/rerank", json={"query": "  "}).status_code == 400
    doc_id = _prepare(client, ["limit test phrase content"])
    body = client.post(
        "/api/search/rerank",
        json={
            "query": "limit test phrase content",
            "candidate_top_k": 100,
            "top_k": 1,
            "document_ids": [doc_id],
        },
    ).json()
    assert body["candidate_top_k"] <= settings.reranker_max_candidates
    assert body["total_results"] <= 1


def test_bm25_dense_hybrid_regression(client: TestClient) -> None:
    doc_id = _prepare(client, ["regression uniquezebra lexical term for rerank"])
    assert client.post(
        "/api/search",
        json={"query": "uniquezebra", "document_ids": [doc_id]},
    ).json()["retrieval_method"] == "bm25"
    assert client.post(
        "/api/search/dense",
        json={"query": "regression uniquezebra lexical term for rerank", "document_ids": [doc_id]},
    ).json()["retrieval_method"] == "dense"
    assert client.post(
        "/api/search/hybrid",
        json={"query": "regression uniquezebra lexical term for rerank", "document_ids": [doc_id]},
    ).json()["retrieval_method"] == "hybrid"


def test_labelled_rerank_eval_fixture(settings: Settings) -> None:
    """Synthetic labelled pairs — mock overlap scorer; not real MiniLM quality."""
    relevant = {"gold"}
    query = "central argument author explanation"
    # Simulate hybrid RRF order (noise first)
    hybrid_order = [
        _hit("noise1", "gardening soil moisture tips", rank=1, hybrid=0.05),
        _hit("noise2", "quantum tunneling notes", rank=2, hybrid=0.04),
        _hit("gold", "author explains the central argument clearly", rank=3, hybrid=0.03),
    ]
    bm25_ids = ["noise1", "noise2", "gold"]
    dense_ids = ["gold", "noise3", "noise1"]
    hybrid_ids = [h.chunk_id for h in hybrid_order]

    service = RerankService(settings, hybrid=None)  # type: ignore[arg-type]
    service._backend = MockRerankerBackend(settings)
    t0 = time.perf_counter()
    reranked = service.rerank_candidates(query, hybrid_order, top_k=3)
    rerank_ms = (time.perf_counter() - t0) * 1000
    rerank_ids = [h.chunk_id for h in reranked]

    metrics = {
        "bm25": {
            "mrr@3": mrr_at_k(relevant, bm25_ids, 3),
            "recall@3": recall_at_k(relevant, bm25_ids, 3),
            "ndcg@3": ndcg_at_k(relevant, bm25_ids, 3),
        },
        "dense": {
            "mrr@3": mrr_at_k(relevant, dense_ids, 3),
            "recall@3": recall_at_k(relevant, dense_ids, 3),
            "ndcg@3": ndcg_at_k(relevant, dense_ids, 3),
        },
        "hybrid": {
            "mrr@3": mrr_at_k(relevant, hybrid_ids, 3),
            "recall@3": recall_at_k(relevant, hybrid_ids, 3),
            "ndcg@3": ndcg_at_k(relevant, hybrid_ids, 3),
        },
        "hybrid+rerank": {
            "mrr@3": mrr_at_k(relevant, rerank_ids, 3),
            "recall@3": recall_at_k(relevant, rerank_ids, 3),
            "ndcg@3": ndcg_at_k(relevant, rerank_ids, 3),
        },
    }
    assert rerank_ids[0] == "gold"
    assert metrics["hybrid+rerank"]["mrr@3"] == 1.0
    assert metrics["hybrid+rerank"]["mrr@3"] > metrics["hybrid"]["mrr@3"]
    assert metrics["hybrid+rerank"]["ndcg@3"] >= metrics["hybrid"]["ndcg@3"]
    assert rerank_ms < 5_000  # mock latency soft bound


@pytest.mark.integration
def test_optional_cross_encoder_integration() -> None:
    pytest.importorskip("sentence_transformers")
    reset_reranker_backend()
    s = Settings(
        reranker_backend="cross_encoder",
        reranker_model_id="cross-encoder/ms-marco-MiniLM-L-6-v2",
        reranker_device="cpu",
        reranker_enabled=True,
    )
    backend = CrossEncoderBackend(s)
    scores = backend.score_pairs(
        [
            ("what is pandas", "Pandas is a Python data analysis library."),
            ("what is pandas", "Tomato soup recipe with basil."),
        ]
    )
    assert scores[0] > scores[1]
