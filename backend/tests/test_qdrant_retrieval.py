"""Qdrant-backed dense search: adapter contract, filters, NumPy comparison."""

from __future__ import annotations

import os

import numpy as np
import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.errors import AppError
from app.services.dense_index import DenseIndexService
from app.services.embeddings import cosine_similarity_matrix, get_embedding_backend, reset_embedding_backend
from app.services.storage import DocumentStore
from app.services.storage_factory import get_vector_backend, reset_storage_backends
from app.services.vector_backend import NumpyVectorBackend, QdrantVectorBackend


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


def _index_doc(client: TestClient, pages: list[str], toc: list | None = None) -> str:
    up = client.post(
        "/api/documents",
        files={"file": ("doc.pdf", _pdf_bytes(pages, toc), "application/pdf")},
    )
    assert up.status_code == 201, up.text
    doc_id = up.json()["document_id"]
    assert client.post(f"/api/documents/{doc_id}/parse").status_code == 200
    assert client.post(f"/api/documents/{doc_id}/chunks").status_code == 200
    built = client.post(f"/api/documents/{doc_id}/dense-index")
    assert built.status_code == 200, built.text
    return doc_id


def _enable_local_qdrant(monkeypatch, settings, name: str) -> None:
    pytest.importorskip("qdrant_client", exc_type=ImportError)
    monkeypatch.setenv("VECTOR_STORE_BACKEND", "qdrant")
    monkeypatch.setenv("QDRANT_PATH", str(settings.data_dir / name))
    get_settings.cache_clear()
    reset_storage_backends()
    reset_embedding_backend()


def test_numpy_backend_search_is_not_the_qdrant_path() -> None:
    backend = NumpyVectorBackend()
    with pytest.raises(AppError) as exc:
        backend.search(np.ones(4, dtype=np.float32), top_k=1)
    assert exc.value.status_code == 500


def test_qdrant_search_preserves_ids_pages_and_hashes(settings, monkeypatch, client: TestClient) -> None:
    _enable_local_qdrant(monkeypatch, settings, "qdrant-ids")
    page = "Chapter One Introduction about qdrantdensephrasealpha."
    doc_id = _index_doc(client, [page], toc=[[1, "Chapter One Introduction", 1]])
    body = client.post(
        "/api/search/dense",
        json={"query": page, "top_k": 3, "document_ids": [doc_id]},
    )
    assert body.status_code == 200, body.text
    payload = body.json()
    assert payload["vector_store_backend"] == "qdrant"
    assert payload["total_results"] >= 1
    hit = payload["results"][0]
    assert hit["document_id"] == doc_id
    assert hit["chunk_id"]
    assert hit["text_hash"]
    assert hit["physical_page_indices"] == [0]
    store = DocumentStore(get_settings())
    chunk = store.get_chunk(doc_id, hit["chunk_id"])
    assert chunk.text_hash == hit["text_hash"]
    assert chunk.physical_page_indices == hit["physical_page_indices"]


def test_qdrant_document_and_section_filters(settings, monkeypatch, client: TestClient) -> None:
    _enable_local_qdrant(monkeypatch, settings, "qdrant-filters")
    alpha_page = "Alpha section uniqueqdrantalpha."
    beta_page = "Beta section uniqueqdrantbeta."
    first = _index_doc(
        client,
        [alpha_page],
        toc=[[1, "Alpha Section", 1]],
    )
    second = _index_doc(
        client,
        [beta_page],
        toc=[[1, "Beta Section", 1]],
    )
    filtered = client.post(
        "/api/search/dense",
        json={"query": alpha_page, "top_k": 5, "document_ids": [first]},
    ).json()
    assert filtered["results"]
    assert all(hit["document_id"] == first for hit in filtered["results"])
    sectioned = client.post(
        "/api/search/dense",
        json={
            "query": beta_page,
            "top_k": 5,
            "document_ids": [first, second],
            "section_path_contains": "Beta",
        },
    ).json()
    assert sectioned["results"]
    assert all("beta" in hit["section_path"].casefold() for hit in sectioned["results"])
    assert all(hit["document_id"] == second for hit in sectioned["results"])


def test_qdrant_delete_and_reindex_updates_search(settings, monkeypatch, client: TestClient) -> None:
    _enable_local_qdrant(monkeypatch, settings, "qdrant-reindex")
    phrase = "uniqueqdrantdeletephrase"
    doc_id = _index_doc(client, [phrase])
    found = client.post(
        "/api/search/dense",
        json={"query": phrase, "top_k": 3, "document_ids": [doc_id]},
    ).json()
    assert found["total_results"] >= 1
    old_chunk = found["results"][0]["chunk_id"]

    assert client.delete(f"/api/documents/{doc_id}/dense-index").status_code == 204
    gone = client.post(
        "/api/search/dense",
        json={"query": phrase, "top_k": 3, "document_ids": [doc_id]},
    ).json()
    assert all(hit["chunk_id"] != old_chunk for hit in gone["results"])

    assert client.post(f"/api/documents/{doc_id}/dense-index").status_code == 200
    rebuilt = client.post(
        "/api/search/dense",
        json={"query": phrase, "top_k": 3, "document_ids": [doc_id]},
    ).json()
    assert rebuilt["total_results"] >= 1
    assert rebuilt["results"][0]["document_id"] == doc_id


def test_qdrant_hybrid_keeps_bm25_ranks(settings, monkeypatch, client: TestClient) -> None:
    _enable_local_qdrant(monkeypatch, settings, "qdrant-hybrid")
    page = "hybrid qdrant bm25 uniquehybridqdrant token"
    doc_id = _index_doc(client, [page])
    assert client.post(f"/api/documents/{doc_id}/index").status_code == 200
    body = client.post(
        "/api/search/hybrid",
        json={"query": page, "top_k": 3, "document_ids": [doc_id]},
    )
    assert body.status_code == 200, body.text
    payload = body.json()
    assert payload["results"]
    hit = payload["results"][0]
    assert payload["vector_store_backend"] == "qdrant"
    assert hit["document_id"] == doc_id
    assert hit["retrieval_method"] == "hybrid"
    assert hit["bm25_rank"] is not None or hit["dense_rank"] is not None


def test_qdrant_unavailable_does_not_fall_back_to_numpy(settings, monkeypatch, client: TestClient) -> None:
    doc_id = _index_doc(client, ["numpy baseline uniqueunavailableqdrant"])
    monkeypatch.setenv("VECTOR_STORE_BACKEND", "qdrant")
    monkeypatch.setenv("QDRANT_URL", "http://127.0.0.1:1")
    get_settings.cache_clear()
    reset_storage_backends()
    failed = client.post(
        "/api/search/dense",
        json={"query": "uniqueunavailableqdrant", "top_k": 3, "document_ids": [doc_id]},
    )
    assert failed.status_code == 503, failed.text
    assert failed.json()["error"]["code"] == "vector_store_unavailable"


def _qdrant_live() -> bool:
    return bool(os.environ.get("STAIR_TEST_QDRANT_URL"))


@pytest.mark.skipif(not _qdrant_live(), reason="STAIR_TEST_QDRANT_URL is not set")
def test_live_qdrant_search_matches_numpy_on_same_vectors(
    settings, monkeypatch, client: TestClient
) -> None:
    pytest.importorskip("qdrant_client", exc_type=ImportError)
    monkeypatch.setenv("VECTOR_STORE_BACKEND", "qdrant")
    monkeypatch.setenv("QDRANT_URL", os.environ["STAIR_TEST_QDRANT_URL"])
    monkeypatch.setenv(
        "QDRANT_COLLECTION",
        os.environ.get("STAIR_TEST_QDRANT_COLLECTION", "stair_live_m3"),
    )
    get_settings.cache_clear()
    reset_storage_backends()
    reset_embedding_backend()

    page = "live qdrant numpy comparison unique liveqdrantcompare"
    doc_id = _index_doc(client, [page])
    configured = get_settings()
    store = DocumentStore(configured)
    index = DenseIndexService(configured, get_embedding_backend(configured))
    query = page
    qvec = get_embedding_backend(configured).embed_query(query)
    metas, matrix = index.collect(document_ids=[doc_id])
    numpy_scores = cosine_similarity_matrix(qvec, matrix)
    numpy_order = [
        metas[i].chunk_id
        for i in np.argsort(-numpy_scores, kind="stable")
        if float(numpy_scores[i]) > 0
    ]

    qdrant = get_vector_backend(configured)
    hits = qdrant.search(qvec, top_k=max(len(metas), 1), document_ids=[doc_id])
    qdrant_ids = [meta.chunk_id for meta, _score in hits]
    assert qdrant_ids
    assert set(qdrant_ids) <= set(numpy_order) or set(numpy_order) <= set(qdrant_ids)
    overlap = len(set(qdrant_ids[:3]) & set(numpy_order[:3]))
    assert overlap >= 1
    api = client.post(
        "/api/search/dense",
        json={"query": query, "top_k": 3, "document_ids": [doc_id]},
    )
    assert api.status_code == 200, api.text
    assert api.json()["vector_store_backend"] == "qdrant"
    assert client.post(f"/api/documents/{doc_id}/index").status_code == 200
    citation = client.post(
        "/api/evidence/extract",
        json={
            "query": query,
            "document_ids": [doc_id],
            "retrieval_mode": "hybrid",
            "evidence_top_k": 1,
        },
    )
    assert citation.status_code == 200, citation.text
    records = citation.json()["evidence"]
    assert records
    evidence_id = records[0]["evidence_id"]
    cited = client.get(f"/api/evidence/{evidence_id}/citation")
    assert cited.status_code == 200, cited.text
    assert cited.json()["document_id"] == doc_id
    assert cited.json()["chunk_id"] == records[0]["chunk_id"]
    assert cited.json()["physical_page_indices"]
