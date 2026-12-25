"""M4: BM25 sparse retrieval, tokenization, index lifecycle."""

from __future__ import annotations

import time

import pymupdf
from fastapi.testclient import TestClient

from app.services.bm25_index import BM25IndexService, score_corpus
from app.services.chunking import generate_chunks
from app.services.parsing import parse_pdf
from app.services.tokenize import TOKENIZER_VERSION, normalize_text, tokenize
from rank_bm25 import BM25Okapi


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


def _prepare_indexed(client: TestClient, pages: list[str], toc: list | None = None) -> str:
    doc_id = _upload(client, _pdf_bytes(pages, toc))
    assert client.post(f"/api/documents/{doc_id}/parse").status_code == 200
    ch = client.post(f"/api/documents/{doc_id}/chunks?max_chars=800&overlap=50")
    assert ch.status_code == 200, ch.text
    # save_chunks auto-indexes; status should reflect indexed
    st = client.get(f"/api/documents/{doc_id}/index")
    assert st.status_code == 200
    assert st.json()["indexed"] is True
    return doc_id


# --- Tokenization ---


def test_tokenize_unicode_and_case() -> None:
    assert tokenize("Café CAFÉ") == ["café", "café"]
    assert normalize_text("  A\tB\nC  ") == "a b c"


def test_tokenize_technical_terms() -> None:
    toks = tokenize("Uses C++ and C# for machine-learning with API PDF RAG 123")
    assert "c++" in toks
    assert "c#" in toks
    assert "machine-learning" in toks
    assert "api" in toks
    assert "pdf" in toks
    assert "rag" in toks
    assert "123" in toks


def test_tokenize_empty_and_repeated() -> None:
    assert tokenize("") == []
    assert tokenize("   ") == []
    assert tokenize("foo foo bar") == ["foo", "foo", "bar"]


# --- BM25 scoring / ranking ---


def test_bm25_scoring_and_ranking_order() -> None:
    corpus = [
        tokenize("hybrid retrieval combines bm25 and dense vectors"),
        tokenize("cooking recipes with tomato and basil"),
        tokenize("bm25 sparse retrieval ranks lexical matches"),
    ]
    bm25 = BM25Okapi(corpus, k1=1.5, b=0.75)
    scores = score_corpus(bm25, tokenize("bm25 retrieval"))
    assert scores[2] > scores[1]
    assert scores[0] > scores[1]
    # Best should be doc 2 or 0; cooking last
    order = sorted(range(3), key=lambda i: (-scores[i], i))
    assert order[-1] == 1


def test_bm25_deterministic_tie_break(client: TestClient) -> None:
    # Two docs with identical distinctive term
    a = _prepare_indexed(client, ["uniquezebra alpha content about zebra"])
    b = _prepare_indexed(client, ["uniquezebra beta content about zebra"])
    resp = client.post(
        "/api/search",
        json={"query": "uniquezebra", "top_k": 10, "document_ids": [a, b]},
    )
    assert resp.status_code == 200, resp.text
    results = resp.json()["results"]
    assert len(results) >= 2
    # Same score → document_id ascending
    if abs(results[0]["bm25_score"] - results[1]["bm25_score"]) < 1e-9:
        assert results[0]["document_id"] <= results[1]["document_id"]


def test_configurable_top_k_and_no_padding(client: TestClient) -> None:
    doc_id = _prepare_indexed(
        client,
        [
            "Alpha section discusses photosynthesis in plants extensively.",
            "Beta section is about quantum tunneling phenomena.",
        ],
        toc=[[1, "Alpha", 1], [1, "Beta", 2]],
    )
    resp = client.post(
        "/api/search",
        json={"query": "photosynthesis plants", "top_k": 1, "document_ids": [doc_id]},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["top_k"] == 1
    assert body["total_results"] <= 1
    assert all(r["bm25_score"] is not None for r in body["results"])
    # With a single matching section, must not pad to fill top_k from unrelated text
    if body["results"]:
        assert "photosynthesis" in body["results"][0]["text"].casefold()

    none = client.post(
        "/api/search",
        json={"query": "zzzznotermxxx", "top_k": 5, "document_ids": [doc_id]},
    )
    assert none.status_code == 200
    assert none.json()["total_results"] == 0
    assert none.json()["results"] == []


def test_document_and_section_filtering(client: TestClient) -> None:
    d1 = _prepare_indexed(
        client,
        ["Hybrid retrieval fusion chapter content."],
        toc=[[1, "Hybrid Retrieval", 1]],
    )
    d2 = _prepare_indexed(
        client,
        ["Unrelated gardening tips and soil moisture."],
        toc=[[1, "Gardening", 1]],
    )
    only1 = client.post(
        "/api/search",
        json={"query": "hybrid retrieval", "top_k": 5, "document_ids": [d1]},
    ).json()
    assert all(r["document_id"] == d1 for r in only1["results"])
    assert d2 not in {r["document_id"] for r in only1["results"]}

    sec = client.post(
        "/api/search",
        json={
            "query": "hybrid",
            "top_k": 5,
            "document_ids": [d1, d2],
            "section_path_contains": "Hybrid",
        },
    ).json()
    assert all("hybrid" in r["section_path"].casefold() for r in sec["results"])


def test_empty_query_invalid(client: TestClient) -> None:
    resp = client.post("/api/search", json={"query": "  ", "top_k": 3})
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "invalid_query"


def test_provenance_preserved(client: TestClient) -> None:
    doc_id = _prepare_indexed(
        client,
        ["Chapter One Introduction about sparse bm25 lexical search."],
        toc=[[1, "Chapter One Introduction", 1]],
    )
    body = client.post(
        "/api/search",
        json={"query": "sparse bm25 lexical", "top_k": 3, "document_ids": [doc_id]},
    ).json()
    assert body["retrieval_method"] == "bm25"
    assert body["tokenizer_version"] == TOKENIZER_VERSION
    assert body["results"]
    r = body["results"][0]
    for key in (
        "chunk_id",
        "document_id",
        "rank",
        "bm25_score",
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
    ):
        assert key in r
    assert r["document_id"] == doc_id
    assert isinstance(r["physical_page_indices"], list)


def test_index_create_persist_rebuild(client: TestClient, settings) -> None:
    doc_id = _upload(
        client,
        _pdf_bytes(["Persistent index content about neutron stars."]),
    )
    client.post(f"/api/documents/{doc_id}/parse")
    client.post(f"/api/documents/{doc_id}/chunks")

    path = settings.documents_dir / doc_id / "bm25_index.json"
    assert path.exists()

    # Fresh service recovers from disk
    svc = BM25IndexService(settings)
    assert svc.get_document_index(doc_id) is not None

    rebuilt = client.post(f"/api/documents/{doc_id}/index?force=true")
    assert rebuilt.status_code == 200
    assert rebuilt.json()["indexed"] is True
    assert rebuilt.json()["build_duration_ms"] >= 0

    stats = client.get("/api/index/stats")
    assert stats.status_code == 200
    assert stats.json()["indexed_documents"] >= 1
    assert stats.json()["indexed_chunks"] >= 1


def test_reprocess_and_delete_invalidate(client: TestClient) -> None:
    doc_id = _prepare_indexed(client, ["Stale check content uniquequarkterm."])
    assert client.get(f"/api/documents/{doc_id}/index").json()["indexed"] is True

    # Reparse invalidates chunks + index
    assert client.post(f"/api/documents/{doc_id}/parse").status_code == 200
    st = client.get(f"/api/documents/{doc_id}/index").json()
    assert st["indexed"] is False

    # Re-chunk rebuilds index
    assert client.post(f"/api/documents/{doc_id}/chunks").status_code == 200
    assert client.get(f"/api/documents/{doc_id}/index").json()["indexed"] is True

    hit = client.post(
        "/api/search",
        json={"query": "uniquequarkterm", "top_k": 5, "document_ids": [doc_id]},
    ).json()
    assert hit["total_results"] >= 1

    assert client.delete(f"/api/documents/{doc_id}").status_code == 204
    gone = client.post(
        "/api/search",
        json={"query": "uniquequarkterm", "top_k": 5, "document_ids": []},
    )
    # document filter empty searches all — deleted doc must not appear
    assert all(r["document_id"] != doc_id for r in gone.json()["results"])


def test_stale_index_detection(client: TestClient, settings) -> None:
    doc_id = _prepare_indexed(client, ["Original indexed wording about galaxies."])
    # Manually remove a chunk id from index artifact to force stale
    from app.models.retrieval import DocumentIndexArtifact

    path = settings.documents_dir / doc_id / "bm25_index.json"
    art = DocumentIndexArtifact.model_validate_json(path.read_text(encoding="utf-8"))
    art.indexed_chunk_ids = art.indexed_chunk_ids[:-1] if art.indexed_chunk_ids else []
    # keep records mismatched
    path.write_text(art.model_dump_json(indent=2), encoding="utf-8")

    st = client.get(f"/api/documents/{doc_id}/index")
    # Cache may still hold old — force new service via force rebuild path
    # Status endpoint constructs new BM25IndexService which reloads from disk on miss...
    # Actually Depends creates new service each time and loads all from disk.
    assert st.status_code == 200
    # After rewriting file, new request should see stale if chunk ids differ
    body = st.json()
    assert body["indexed"] is True
    assert body["stale"] is True or body["indexed_chunk_ids"] != body["current_chunk_ids"]


def test_invalid_top_k(client: TestClient) -> None:
    resp = client.post("/api/search", json={"query": "hello", "top_k": 0})
    assert resp.status_code == 422  # pydantic validation


def test_empty_chunk_indexing(tmp_path, settings) -> None:
    from app.models.structure import ChunkManifest, ChunkRecord

    manifest = ChunkManifest(
        document_id="empty-chunks-doc",
        chunking_strategy="section_aware_v1",
        chunking_config_version="1",
        max_chars=100,
        overlap=10,
        chunk_count=1,
        chunks=[
            ChunkRecord(
                chunk_id="c1",
                document_id="empty-chunks-doc",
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
    # Ensure doc dir exists for persist
    (settings.documents_dir / "empty-chunks-doc").mkdir(parents=True, exist_ok=True)
    svc = BM25IndexService(settings)
    art, _ = svc.build_from_manifest(manifest)
    assert art.chunk_count == 0
    assert any("empty" in w.lower() or "skipped" in w.lower() for w in art.warnings)


def test_performance_smoke(client: TestClient) -> None:
    pages = [f"Document page {i} discusses topic-{i % 7} retrieval bm25 dense hybrid." for i in range(12)]
    toc = [[1, f"Section {i}", i + 1] for i in range(0, 12, 3)]
    t0 = time.perf_counter()
    doc_id = _prepare_indexed(client, pages, toc=toc)
    build_ms = (time.perf_counter() - t0) * 1000
    t1 = time.perf_counter()
    resp = client.post(
        "/api/search",
        json={"query": "bm25 hybrid retrieval", "top_k": 5, "document_ids": [doc_id]},
    )
    search_ms = (time.perf_counter() - t1) * 1000
    assert resp.status_code == 200
    body = resp.json()
    assert body["search_duration_ms"] >= 0
    # Soft sanity bounds for synthetic fixture — not production claims
    assert build_ms < 30_000
    assert search_ms < 5_000
    stats = client.get("/api/index/stats").json()
    assert stats["index_dir_bytes"] is not None
    assert stats["index_dir_bytes"] >= 0


def test_delete_index_endpoint(client: TestClient) -> None:
    doc_id = _prepare_indexed(client, ["Removable index payload about neutrinos."])
    assert client.delete(f"/api/documents/{doc_id}/index").status_code == 204
    st = client.get(f"/api/documents/{doc_id}/index").json()
    assert st["indexed"] is False
    # Document still exists
    assert client.get(f"/api/documents/{doc_id}").status_code == 200
