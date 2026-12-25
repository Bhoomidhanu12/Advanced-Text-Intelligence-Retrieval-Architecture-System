"""M6: Hybrid RRF fusion, API, index errors, labelled eval fixture."""

from __future__ import annotations

import time

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.models.retrieval import RetrievalHit
from app.models.retrieval import DenseDocumentIndexArtifact
from app.services.eval_metrics import mrr_at_k, ndcg_at_k, recall_at_k
from app.services.rrf import reciprocal_rank_fusion, rrf_contribution


def _hit(
    chunk_id: str,
    *,
    rank: int,
    score: float,
    method: str,
    document_id: str = "doc",
) -> RetrievalHit:
    return RetrievalHit(
        chunk_id=chunk_id,
        document_id=document_id,
        rank=rank,
        score=score,
        score_type=method,
        bm25_score=score if method == "bm25" else None,
        dense_score=score if method == "dense" else None,
        text=f"text-{chunk_id}",
        section_title="S",
        section_path="S",
        physical_page_indices=[0],
        page_labels=[None],
        start_physical_page_index=0,
        end_physical_page_index=0,
        node_id="n",
        chunk_index=0,
        text_hash=chunk_id,
        retrieval_method=method,
    )


def test_rrf_calculation_both_lists() -> None:
    # ranks start at 1
    bm25 = [_hit("A", rank=1, score=9.0, method="bm25"), _hit("B", rank=2, score=5.0, method="bm25")]
    dense = [_hit("B", rank=1, score=0.9, method="dense"), _hit("A", rank=2, score=0.5, method="dense")]
    k = 60
    fused = reciprocal_rank_fusion(bm25_hits=bm25, dense_hits=dense, k=k, top_k=10)
    by_id = {h.chunk_id: h for h in fused}
    expected_a = rrf_contribution(1, k) + rrf_contribution(2, k)
    expected_b = rrf_contribution(2, k) + rrf_contribution(1, k)
    assert by_id["A"].hybrid_score == pytest.approx(expected_a)
    assert by_id["B"].hybrid_score == pytest.approx(expected_b)
    assert by_id["A"].bm25_rank == 1
    assert by_id["A"].dense_rank == 2
    assert by_id["B"].bm25_rank == 2
    assert by_id["B"].dense_rank == 1
    assert set(by_id["A"].contributing_retrievers) == {"bm25", "dense"}


def test_rrf_only_bm25_or_only_dense() -> None:
    only_bm25 = reciprocal_rank_fusion(
        bm25_hits=[_hit("X", rank=1, score=3.0, method="bm25")],
        dense_hits=[],
        k=60,
        top_k=5,
    )
    assert len(only_bm25) == 1
    assert only_bm25[0].chunk_id == "X"
    assert only_bm25[0].bm25_rank == 1
    assert only_bm25[0].dense_rank is None
    assert only_bm25[0].dense_score is None
    assert only_bm25[0].contributing_retrievers == ["bm25"]
    assert only_bm25[0].hybrid_score == pytest.approx(rrf_contribution(1, 60))

    only_dense = reciprocal_rank_fusion(
        bm25_hits=[],
        dense_hits=[_hit("Y", rank=1, score=0.8, method="dense")],
        k=60,
        top_k=5,
    )
    assert only_dense[0].chunk_id == "Y"
    assert only_dense[0].bm25_rank is None
    assert only_dense[0].bm25_score is None
    assert only_dense[0].dense_rank == 1


def test_rrf_both_empty_and_dedupe() -> None:
    assert reciprocal_rank_fusion(bm25_hits=[], dense_hits=[], k=60, top_k=5) == []
    # Duplicate chunk ids within a list: last write wins for rank fields; still one result
    bm25 = [
        _hit("A", rank=1, score=1.0, method="bm25"),
        _hit("A", rank=2, score=0.5, method="bm25"),  # should not happen in practice
    ]
    fused = reciprocal_rank_fusion(bm25_hits=bm25, dense_hits=[], k=60, top_k=5)
    assert len(fused) == 1
    assert fused[0].chunk_id == "A"


def test_rrf_deterministic_tie_break() -> None:
    # Same hybrid score → lower chunk_id wins
    bm25 = [_hit("b", rank=1, score=1.0, method="bm25")]
    dense = [_hit("a", rank=1, score=1.0, method="dense")]
    fused = reciprocal_rank_fusion(bm25_hits=bm25, dense_hits=dense, k=60, top_k=2)
    assert fused[0].hybrid_score == pytest.approx(fused[1].hybrid_score)
    assert fused[0].chunk_id == "a"
    assert fused[1].chunk_id == "b"


def test_rrf_configurable_k() -> None:
    bm25 = [_hit("A", rank=1, score=1.0, method="bm25")]
    a60 = reciprocal_rank_fusion(bm25_hits=bm25, dense_hits=[], k=60, top_k=1)[0]
    a10 = reciprocal_rank_fusion(bm25_hits=bm25, dense_hits=[], k=10, top_k=1)[0]
    assert a10.hybrid_score > a60.hybrid_score


def test_labelled_hybrid_eval_fixture() -> None:
    """Deterministic labelled ranking lists — not live model quality claims."""
    relevant = {"gold"}
    # BM25 buries gold at rank 3; dense puts gold at 1 but also ranks a distractor high.
    # Hybrid should keep gold first (both lists) while BM25 alone has weak MRR.
    bm25 = [
        _hit("noise1", rank=1, score=5.0, method="bm25"),
        _hit("noise2", rank=2, score=4.0, method="bm25"),
        _hit("gold", rank=3, score=3.0, method="bm25"),
    ]
    dense = [
        _hit("gold", rank=1, score=0.95, method="dense"),
        _hit("noise3", rank=2, score=0.4, method="dense"),
        _hit("noise4", rank=3, score=0.2, method="dense"),
    ]
    hybrid = reciprocal_rank_fusion(bm25_hits=bm25, dense_hits=dense, k=60, top_k=3)
    bm25_ids = [h.chunk_id for h in bm25]
    dense_ids = [h.chunk_id for h in dense]
    hybrid_ids = [h.chunk_id for h in hybrid]

    metrics = {
        "bm25": {
            "recall@3": recall_at_k(relevant, bm25_ids, 3),
            "mrr@3": mrr_at_k(relevant, bm25_ids, 3),
            "ndcg@3": ndcg_at_k(relevant, bm25_ids, 3),
        },
        "dense": {
            "recall@3": recall_at_k(relevant, dense_ids, 3),
            "mrr@3": mrr_at_k(relevant, dense_ids, 3),
            "ndcg@3": ndcg_at_k(relevant, dense_ids, 3),
        },
        "hybrid": {
            "recall@3": recall_at_k(relevant, hybrid_ids, 3),
            "mrr@3": mrr_at_k(relevant, hybrid_ids, 3),
            "ndcg@3": ndcg_at_k(relevant, hybrid_ids, 3),
        },
    }
    assert metrics["bm25"]["mrr@3"] == pytest.approx(1 / 3)
    assert metrics["dense"]["mrr@3"] == pytest.approx(1.0)
    assert metrics["hybrid"]["mrr@3"] == pytest.approx(1.0)
    assert metrics["hybrid"]["recall@3"] == 1.0
    assert hybrid_ids[0] == "gold"
    assert metrics["hybrid"]["ndcg@3"] >= metrics["bm25"]["ndcg@3"]
    # gold gets both contributions; noise1 only BM25 → gold wins
    assert hybrid[0].contributing_retrievers == ["bm25", "dense"]


def _upload(client: TestClient, data: bytes, name: str = "doc.pdf") -> str:
    up = client.post("/api/documents", files={"file": (name, data, "application/pdf")})
    assert up.status_code == 201, up.text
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


def _prepare_hybrid(client: TestClient, pages: list[str], toc: list | None = None) -> str:
    doc_id = _upload(client, _pdf(pages, toc))
    assert client.post(f"/api/documents/{doc_id}/parse").status_code == 200
    assert client.post(f"/api/documents/{doc_id}/chunks").status_code == 200
    # BM25 auto on chunk; dense explicit
    assert client.post(f"/api/documents/{doc_id}/dense-index").status_code == 200
    return doc_id


def test_hybrid_api_and_provenance(client: TestClient) -> None:
    page = "Central argument explanation hybridrrfphrase for the author."
    doc_id = _prepare_hybrid(
        client,
        [page, "Unrelated gardening tips"],
        toc=[[1, "Argument", 1], [1, "Garden", 2]],
    )
    resp = client.post(
        "/api/search/hybrid",
        json={
            "query": page,
            "top_k": 5,
            "bm25_top_k": 10,
            "dense_top_k": 10,
            "rrf_k": 60,
            "document_ids": [doc_id],
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["retrieval_method"] == "hybrid"
    assert body["fusion_method"] == "rrf"
    assert body["rrf_k"] == 60
    assert body["total_results"] >= 1
    r0 = body["results"][0]
    for key in (
        "chunk_id",
        "document_id",
        "hybrid_score",
        "bm25_rank",
        "dense_rank",
        "bm25_score",
        "dense_score",
        "contributing_retrievers",
        "section_title",
        "section_path",
        "physical_page_indices",
        "page_labels",
        "text_hash",
        "node_id",
    ):
        assert key in r0
    assert r0["retrieval_method"] == "hybrid"
    assert r0["score_type"] == "rrf"
    assert r0["source_start_offset"] is not None


def test_hybrid_configurable_counts(client: TestClient) -> None:
    doc_id = _prepare_hybrid(client, ["configurable counts phrase alpha"])
    body = client.post(
        "/api/search/hybrid",
        json={
            "query": "configurable counts phrase alpha",
            "top_k": 1,
            "bm25_top_k": 5,
            "dense_top_k": 5,
            "rrf_k": 10,
            "document_ids": [doc_id],
        },
    ).json()
    assert body["top_k"] == 1
    assert body["bm25_top_k"] == 5
    assert body["dense_top_k"] == 5
    assert body["rrf_k"] == 10
    assert body["total_results"] <= 1


def test_hybrid_document_and_section_filter(client: TestClient) -> None:
    d1 = _prepare_hybrid(
        client,
        ["Hybrid filter phrase one"],
        toc=[[1, "Hybrid Section", 1]],
    )
    d2 = _prepare_hybrid(client, ["Other document soil moisture"])
    body = client.post(
        "/api/search/hybrid",
        json={
            "query": "Hybrid filter phrase one",
            "top_k": 5,
            "document_ids": [d1],
            "section_path_contains": "Hybrid",
        },
    ).json()
    assert all(r["document_id"] == d1 for r in body["results"])
    assert d2 not in {r["document_id"] for r in body["results"]}


def test_missing_and_stale_index_errors(client: TestClient, settings) -> None:
    doc_id = _upload(client, _pdf(["missing index content"]))
    client.post(f"/api/documents/{doc_id}/parse")
    client.post(f"/api/documents/{doc_id}/chunks")
    # BM25 present, dense missing
    missing = client.post(
        "/api/search/hybrid",
        json={"query": "missing index content", "document_ids": [doc_id]},
    )
    assert missing.status_code == 409
    assert missing.json()["error"]["code"] == "dense_index_unavailable"

    assert client.post(f"/api/documents/{doc_id}/dense-index").status_code == 200

    # Stale dense: rewrite artifact model id
    path = settings.documents_dir / doc_id / "dense_index.json"
    art = DenseDocumentIndexArtifact.model_validate_json(path.read_text(encoding="utf-8"))
    art.embedding_model_id = "stale-model/x"
    path.write_text(art.model_dump_json(indent=2), encoding="utf-8")

    stale = client.post(
        "/api/search/hybrid",
        json={"query": "missing index content", "document_ids": [doc_id]},
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "stale_dense_index"


def test_empty_query(client: TestClient) -> None:
    resp = client.post("/api/search/hybrid", json={"query": "  "})
    assert resp.status_code == 400


def test_bm25_and_dense_regression(client: TestClient) -> None:
    doc_id = _prepare_hybrid(client, ["regression uniquezebra lexical term"])
    bm = client.post(
        "/api/search",
        json={"query": "uniquezebra", "top_k": 3, "document_ids": [doc_id]},
    )
    assert bm.status_code == 200
    assert bm.json()["retrieval_method"] == "bm25"

    dens = client.post(
        "/api/search/dense",
        json={"query": "regression uniquezebra lexical term", "top_k": 3, "document_ids": [doc_id]},
    )
    assert dens.status_code == 200
    assert dens.json()["retrieval_method"] == "dense"

    hy = client.post(
        "/api/search/hybrid",
        json={"query": "regression uniquezebra lexical term", "document_ids": [doc_id]},
    )
    assert hy.status_code == 200
    assert hy.json()["retrieval_method"] == "hybrid"


def test_hybrid_latency_measurements(client: TestClient) -> None:
    """Synthetic/mocked timing — not production claims."""
    doc_id = _prepare_hybrid(client, ["latency measurement hybrid phrase"])
    t0 = time.perf_counter()
    body = client.post(
        "/api/search/hybrid",
        json={
            "query": "latency measurement hybrid phrase",
            "document_ids": [doc_id],
            "bm25_top_k": 20,
            "dense_top_k": 20,
            "top_k": 5,
        },
    ).json()
    wall = (time.perf_counter() - t0) * 1000
    assert body["bm25_duration_ms"] >= 0
    assert body["dense_duration_ms"] >= 0
    assert body["search_duration_ms"] >= 0
    assert wall < 15_000
    assert body["bm25_result_count"] >= 0
    assert body["total_results"] <= body["top_k"]
