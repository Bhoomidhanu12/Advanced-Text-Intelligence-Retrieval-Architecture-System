"""M5: dense retrieval with mock embeddings (no model download)."""

from __future__ import annotations

import numpy as np
import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.models.retrieval import DenseChunkMeta, DenseDocumentIndexArtifact
from app.services.dense_retrieval import _rank_dense
from app.services.embeddings import (
    MockEmbeddingBackend,
    cosine_similarity_matrix,
    l2_normalize,
    reset_embedding_backend,
    resolve_device,
)
from app.services.dense_index import DenseIndexService


def _upload(client: TestClient, data: bytes, name: str = "doc.pdf") -> str:
    up = client.post("/api/documents", files={"file": (name, data, "application/pdf")})
    assert up.status_code == 201, up.text
    return up.json()["document_id"]


def _pdf_bytes(pages: list[str], toc: list | None = None) -> bytes:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        page.insert_text((72, 72), text)
    if toc:
        doc.set_toc(toc)
    data = doc.tobytes()
    doc.close()
    return data


def _chunk_and_dense(client: TestClient, pages: list[str], toc: list | None = None) -> str:
    doc_id = _upload(client, _pdf_bytes(pages, toc))
    assert client.post(f"/api/documents/{doc_id}/parse").status_code == 200
    assert client.post(f"/api/documents/{doc_id}/chunks").status_code == 200
    built = client.post(f"/api/documents/{doc_id}/dense-index")
    assert built.status_code == 200, built.text
    assert built.json()["indexed"] is True
    return doc_id


def test_embedding_generation_and_dimension(settings) -> None:
    backend = MockEmbeddingBackend(settings)
    vecs = backend.embed_documents(["alpha", "beta", ""])
    assert vecs.shape == (3, settings.embedding_dimension)
    assert np.allclose(np.linalg.norm(vecs[0]), 1.0, atol=1e-5)
    assert np.allclose(vecs[2], 0.0)


def test_deterministic_preprocessing(settings) -> None:
    backend = MockEmbeddingBackend(settings)
    a = backend.embed_query("Same Query Text")
    b = backend.embed_query("Same Query Text")
    assert np.allclose(a, b)


def test_vector_normalization() -> None:
    raw = np.asarray([[3.0, 4.0]], dtype=np.float32)
    normed = l2_normalize(raw)
    assert abs(float(np.linalg.norm(normed[0])) - 1.0) < 1e-6


def test_cosine_similarity_and_ranking() -> None:
    q = l2_normalize(np.asarray([1.0, 0.0, 0.0], dtype=np.float32))
    matrix = l2_normalize(
        np.asarray(
            [
                [1.0, 0.0, 0.0],
                [0.0, 1.0, 0.0],
                [0.9, 0.1, 0.0],
            ],
            dtype=np.float32,
        )
    )
    scores = cosine_similarity_matrix(q, matrix)
    assert scores[0] > scores[2] > scores[1]

    metas = [
        DenseChunkMeta(
            chunk_id=f"c{i}",
            document_id="d",
            node_id="n",
            section_title="s",
            section_path="s",
            physical_page_indices=[0],
            page_labels=[None],
            start_physical_page_index=0,
            end_physical_page_index=0,
            text=f"t{i}",
            text_hash=f"h{i}",
            chunk_index=i,
        )
        for i in range(3)
    ]
    hits = _rank_dense(metas, scores, min_score=None, top_k=2)
    assert len(hits) == 2
    assert hits[0].chunk_id == "c0"
    assert hits[0].dense_score == hits[0].score
    assert hits[0].retrieval_method == "dense"
    assert hits[0].score_type == "dense"


def test_configurable_top_k_no_padding(client: TestClient) -> None:
    phrase = "uniquephotosynthesisphrase about green leaves"
    doc_id = _chunk_and_dense(
        client,
        [phrase, "totally unrelated quantum tunneling notes"],
        toc=[[1, "Alpha", 1], [1, "Beta", 2]],
    )
    # Exact phrase → mock cosine ~1.0 for matching chunk only
    body = client.post(
        "/api/search/dense",
        json={"query": phrase, "top_k": 5, "document_ids": [doc_id]},
    ).json()
    assert body["retrieval_method"] == "dense"
    assert body["total_results"] >= 1
    assert body["total_results"] <= 5
    assert all(r["dense_score"] is not None for r in body["results"])
    # Must not invent hits beyond positive similarity
    assert all(r["score"] > 0 for r in body["results"])


def test_document_filtering(client: TestClient) -> None:
    phrase = "hybridretrievalfusionphrase"
    d1 = _chunk_and_dense(client, [f"{phrase} content one"])
    d2 = _chunk_and_dense(client, ["gardening soil moisture tips"])
    body = client.post(
        "/api/search/dense",
        json={"query": phrase, "top_k": 5, "document_ids": [d1]},
    ).json()
    assert all(r["document_id"] == d1 for r in body["results"])
    assert d2 not in {r["document_id"] for r in body["results"]}


def test_empty_query(client: TestClient) -> None:
    resp = client.post("/api/search/dense", json={"query": "  ", "top_k": 3})
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "invalid_query"


def test_empty_chunk_indexing(settings) -> None:
    from app.models.structure import ChunkManifest, ChunkRecord

    (settings.documents_dir / "empty-dense").mkdir(parents=True, exist_ok=True)
    manifest = ChunkManifest(
        document_id="empty-dense",
        chunking_strategy="section_aware_v1",
        chunking_config_version="1",
        max_chars=100,
        overlap=10,
        chunk_count=1,
        chunks=[
            ChunkRecord(
                chunk_id="c1",
                document_id="empty-dense",
                node_id="n1",
                section_title="S",
                section_path="S",
                physical_page_indices=[0],
                page_labels=[None],
                start_physical_page_index=0,
                end_physical_page_index=0,
                text="   ",
                text_hash="x",
                chunk_index=0,
                source_start_offset=0,
                source_end_offset=0,
                chunking_strategy="section_aware_v1",
                chunking_config_version="1",
            )
        ],
    )
    svc = DenseIndexService(settings)
    art, _ = svc.build_from_manifest(manifest)
    assert art.chunk_count == 0


def test_index_persistence_and_recovery(client: TestClient, settings) -> None:
    phrase = "neutronstarpersistencephrase"
    doc_id = _chunk_and_dense(client, [phrase])
    meta_path = settings.documents_dir / doc_id / "dense_index.json"
    vec_path = settings.documents_dir / doc_id / "dense_vectors.npy"
    assert meta_path.exists() and vec_path.exists()

    reset_embedding_backend()
    svc = DenseIndexService(settings)
    assert svc.get_document_index(doc_id) is not None
    assert svc.get_vectors(doc_id) is not None
    assert svc.get_vectors(doc_id).shape[1] == settings.embedding_dimension


def test_reprocess_and_delete(client: TestClient) -> None:
    phrase = "uniquequarkdensephrase"
    doc_id = _chunk_and_dense(client, [phrase])
    assert client.get(f"/api/documents/{doc_id}/dense-index").json()["indexed"] is True

    assert client.post(f"/api/documents/{doc_id}/parse").status_code == 200
    assert client.get(f"/api/documents/{doc_id}/dense-index").json()["indexed"] is False

    assert client.post(f"/api/documents/{doc_id}/chunks").status_code == 200
    assert client.post(f"/api/documents/{doc_id}/dense-index").status_code == 200

    hit = client.post(
        "/api/search/dense",
        json={"query": phrase, "top_k": 3, "document_ids": [doc_id]},
    ).json()
    assert hit["total_results"] >= 1

    assert client.delete(f"/api/documents/{doc_id}").status_code == 204
    gone = client.post(
        "/api/search/dense",
        json={"query": phrase, "top_k": 5},
    ).json()
    assert all(r["document_id"] != doc_id for r in gone["results"])


def test_model_mismatch_and_stale(client: TestClient, settings) -> None:
    doc_id = _chunk_and_dense(client, ["galaxies and nebulae wording"])
    path = settings.documents_dir / doc_id / "dense_index.json"
    art = DenseDocumentIndexArtifact.model_validate_json(path.read_text(encoding="utf-8"))
    art.embedding_model_id = "other-model/not-current"
    art.indexed_chunk_ids = art.indexed_chunk_ids[:-1] if art.indexed_chunk_ids else []
    path.write_text(art.model_dump_json(indent=2), encoding="utf-8")

    st = client.get(f"/api/documents/{doc_id}/dense-index").json()
    assert st["indexed"] is True
    assert st["stale"] is True


def test_provenance_and_contract(client: TestClient) -> None:
    # Mock embeddings are hash-based: query must match indexed text for high cosine
    page = "Chapter One Introduction about sparsebm25lexicaldensephrase."
    doc_id = _chunk_and_dense(
        client,
        [page],
        toc=[[1, "Chapter One Introduction", 1]],
    )
    body = client.post(
        "/api/search/dense",
        json={"query": page, "top_k": 3, "document_ids": [doc_id]},
    ).json()
    assert body["results"]
    r = body["results"][0]
    for key in (
        "chunk_id",
        "document_id",
        "rank",
        "dense_score",
        "text",
        "section_title",
        "section_path",
        "physical_page_indices",
        "page_labels",
        "start_physical_page_index",
        "end_physical_page_index",
        "node_id",
        "chunk_index",
        "text_hash",
        "retrieval_method",
    ):
        assert key in r
    assert r["retrieval_method"] == "dense"
    assert body["similarity_metric"] == "cosine"


def test_cpu_device_fallback(settings) -> None:
    settings.embedding_device = "cpu"
    assert resolve_device(settings) == "cpu"
    settings.embedding_device = "auto"
    settings.hardware_profile = "low_vram"
    assert resolve_device(settings) == "cpu"


def test_bm25_still_works(client: TestClient) -> None:
    doc_id = _chunk_and_dense(client, ["bm25regression lexical uniquezebra term"])
    # BM25 path unchanged
    bm = client.post(
        "/api/search",
        json={"query": "uniquezebra", "top_k": 3, "document_ids": [doc_id]},
    )
    assert bm.status_code == 200
    assert bm.json()["retrieval_method"] == "bm25"
    # Dense separate endpoint
    dens = client.post(
        "/api/search/dense",
        json={"query": "uniquezebra", "top_k": 3, "document_ids": [doc_id]},
    )
    assert dens.status_code == 200
    assert dens.json()["retrieval_method"] == "dense"


def test_delete_dense_index_endpoint(client: TestClient) -> None:
    doc_id = _chunk_and_dense(client, ["removable dense payload neutrinos"])
    assert client.delete(f"/api/documents/{doc_id}/dense-index").status_code == 204
    assert client.get(f"/api/documents/{doc_id}/dense-index").json()["indexed"] is False
    assert client.get(f"/api/documents/{doc_id}").status_code == 200


def test_dense_stats(client: TestClient) -> None:
    _chunk_and_dense(client, ["stats phrase content"])
    stats = client.get("/api/dense-index/stats")
    assert stats.status_code == 200
    body = stats.json()
    assert body["indexed_documents"] >= 1
    assert body["embedding_backend"] == "mock"
    assert body["index_dir_bytes"] is not None


def test_incremental_update_on_rechunk(client: TestClient) -> None:
    doc_id = _chunk_and_dense(client, ["first version wording aaa"])
    before = client.get(f"/api/documents/{doc_id}/dense-index").json()["chunk_count"]
    # Rechunk with force regenerates chunks; since dense exists, storage refreshes it
    again = client.post(f"/api/documents/{doc_id}/chunks?force=true&max_chars=400&overlap=40")
    assert again.status_code == 200
    after = client.get(f"/api/documents/{doc_id}/dense-index").json()
    assert after["indexed"] is True
    assert after["chunk_count"] >= 1
    assert before >= 1


@pytest.mark.integration
def test_optional_sentence_transformers_integration() -> None:
    pytest.importorskip("sentence_transformers")
    # Skipped in default CI; run explicitly when ST is installed.
    from app.config import Settings
    from app.services.embeddings import SentenceTransformerBackend, reset_embedding_backend

    reset_embedding_backend()
    s = Settings(
        embedding_backend="sentence_transformers",
        embedding_model_id="sentence-transformers/all-MiniLM-L6-v2",
        embedding_dimension=384,
        embedding_device="cpu",
    )
    backend = SentenceTransformerBackend(s)
    vec = backend.embed_query("hello dense world")
    assert vec.shape == (384,)
    assert abs(float(np.linalg.norm(vec)) - 1.0) < 1e-3
