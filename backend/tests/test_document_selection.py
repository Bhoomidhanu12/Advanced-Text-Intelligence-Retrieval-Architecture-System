"""Per-query document selection: unselected PDFs must never contribute evidence."""

from __future__ import annotations

import json

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.services.embeddings import reset_embedding_backend
from app.services.llm import get_llm_generator
from app.services.reranker import get_reranker_backend
from app.services.retrieval import BM25Retriever
from app.services.storage_factory import get_vector_backend, reset_storage_backends

# Unrelated subjects. "shared" appears everywhere so every document is a lexical candidate.
TEXTS = {
    "a": "Shared report volcanoes erupt molten basalt lava zzalpha.",
    "b": "Shared report medieval tapestry weaving guilds zzbravo.",
    "c": "Shared report penguin colonies antarctic krill zzcharlie.",
}
# A question that deliberately targets all three subjects at once.
QUESTION = "shared report zzalpha zzbravo zzcharlie volcanoes tapestry penguin"


def _pdf(text: str) -> bytes:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), text)
    doc.set_toc([[1, "Section", 1]])
    data = doc.tobytes()
    doc.close()
    return data


def _upload(client: TestClient, key: str) -> str:
    up = client.post("/api/documents", files={"file": (f"{key}.pdf", _pdf(TEXTS[key]), "application/pdf")})
    assert up.status_code == 201, up.text
    return up.json()["document_id"]


def _prepare(client: TestClient, key: str) -> str:
    doc_id = _upload(client, key)
    for step in ("parse", "chunks", "index", "dense-index"):
        resp = client.post(f"/api/documents/{doc_id}/{step}")
        assert resp.status_code == 200, resp.text
    return doc_id


@pytest.fixture()
def corpus(client: TestClient) -> dict[str, str]:
    return {key: _prepare(client, key) for key in TEXTS}


@pytest.fixture()
def seen(settings, monkeypatch: pytest.MonkeyPatch) -> dict[str, list]:
    """Record the text handed to the reranker and the evidence handed to the LLM."""
    record: dict[str, list] = {"reranked": [], "prompt": []}
    reranker = get_reranker_backend(settings)
    llm = get_llm_generator(settings)
    score_pairs, generate_json = reranker.score_pairs, llm.generate_json

    def spy_score(pairs):
        record["reranked"].extend(text for _query, text in pairs)
        return score_pairs(pairs)

    def spy_generate(question, evidence):
        record["prompt"].extend(evidence)
        return generate_json(question, evidence)

    monkeypatch.setattr(reranker, "score_pairs", spy_score)
    monkeypatch.setattr(llm, "generate_json", spy_generate)
    return record


def _new_conversation(client: TestClient) -> str:
    return client.post("/api/conversation").json()["conversation_id"]


def _ask(client: TestClient, cid: str, query: str = QUESTION, **body) -> list[dict]:
    resp = client.post(f"/api/conversation/{cid}/ask", json={"query": query, **body})
    assert resp.status_code == 200, resp.text
    return [json.loads(block[5:]) for block in resp.text.split("\n\n") if block.startswith("data:")]


def _stage(events: list[dict], name: str, status: str = "completed") -> dict:
    return next(e for e in events if e.get("stage") == name and e.get("status") == status)


def _assert_scoped(events: list[dict], seen: dict[str, list], corpus: dict[str, str], keys: str) -> None:
    allowed = {corpus[k] for k in keys}
    excluded = [f"zz{name}" for key, name in (("a", "alpha"), ("b", "bravo"), ("c", "charlie")) if key not in keys]
    answer = next(e for e in events if e.get("event") == "answer")["answer"]

    assert answer["evidence"], "expected evidence from the selected documents"
    assert answer["citations"], "expected citations from the selected documents"
    assert {e["document_id"] for e in answer["evidence"]} <= allowed
    assert {c["document_id"] for c in answer["citations"]} <= allowed
    cited = {cid for claim in answer["claims"] for cid in claim["citation_ids"]}
    assert cited <= {c["citation_id"] for c in answer["citations"]}

    assert seen["reranked"] and seen["prompt"]
    assert {e.document_id for e in seen["prompt"]} <= allowed
    visible = json.dumps(answer) + " ".join(seen["reranked"]) + " ".join(e.source_text for e in seen["prompt"])
    for token in excluded:
        # The question itself names every token; strip it before looking for leaked content.
        assert token not in visible.replace(QUESTION, "")

    # One chunk per document: counts must equal the number of selected documents.
    for name in ("bm25_retrieval", "semantic_retrieval", "hybrid_fusion", "crossencoder_rerank"):
        meta = _stage(events, name)["metadata"]
        assert meta["candidate_count"] <= len(keys), name
        assert meta["result_count"] <= len(keys), name
    assert _stage(events, "bm25_retrieval")["metadata"]["candidate_count"] == len(keys)


@pytest.mark.parametrize("keys", ["a", "ac", "abc"])
def test_only_selected_documents_reach_every_stage(client, corpus, seen, keys) -> None:
    cid = _new_conversation(client)
    ids = [corpus[k] for k in keys]
    events = _ask(client, cid, document_ids=ids)
    _assert_scoped(events, seen, corpus, keys)

    meta = _stage(events, "document_selection")["metadata"]
    assert meta["document_count"] == len(keys)
    assert meta["document_labels"] == [f"{k}.pdf" for k in keys]
    assert meta["selection_source"] == "explicit"
    turn = client.get(f"/api/conversation/{cid}").json()["turns"][0]
    assert turn["document_ids"] == ids
    assert [d["filename"] for d in turn["documents"]] == [f"{k}.pdf" for k in keys]
    if keys == "abc":
        # Select all: every document is actually eligible, not merely allowed.
        assert {e.document_id for e in seen["prompt"]} == set(ids)


@pytest.mark.parametrize("path", ["/api/search", "/api/search/dense", "/api/search/hybrid", "/api/search/rerank"])
def test_retrieval_endpoints_filter_by_document(client, corpus, path) -> None:
    body = {"query": TEXTS["b"], "document_ids": [corpus["a"]], "top_k": 10}
    if path.endswith("dense"):
        body["min_score"] = -1.0  # mock cosine can be negative; keep every candidate visible
    resp = client.post(path, json=body)
    assert resp.status_code == 200, resp.text
    assert {hit["document_id"] for hit in resp.json()["results"]} == {corpus["a"]}


def test_qdrant_filter_excludes_unselected_documents(settings, monkeypatch, client: TestClient, seen) -> None:
    pytest.importorskip("qdrant_client", exc_type=ImportError)
    monkeypatch.setenv("VECTOR_STORE_BACKEND", "qdrant")
    monkeypatch.setenv("QDRANT_PATH", str(settings.data_dir / "qdrant-selection"))
    get_settings.cache_clear()
    reset_storage_backends()
    reset_embedding_backend()
    corpus = {key: _prepare(client, key) for key in TEXTS}

    active = get_settings()
    from app.services.embeddings import get_embedding_backend

    query_vector = get_embedding_backend(active).embed_query(TEXTS["b"])
    hits = get_vector_backend(active).search(query_vector, top_k=10, document_ids=[corpus["a"], corpus["c"]])
    assert {meta.document_id for meta, _score in hits} == {corpus["a"], corpus["c"]}

    dense = client.post(
        "/api/search/dense",
        json={"query": TEXTS["b"], "document_ids": [corpus["a"]], "min_score": -1.0},
    )
    assert dense.status_code == 200, dense.text
    assert dense.json()["vector_store_backend"] == "qdrant"
    assert {hit["document_id"] for hit in dense.json()["results"]} == {corpus["a"]}

    events = _ask(client, _new_conversation(client), document_ids=[corpus["a"]])
    assert _stage(events, "semantic_retrieval")["metadata"]["vector_store_backend"] == "qdrant"
    _assert_scoped(events, seen, corpus, "a")


def test_leaky_retriever_is_blocked_before_rerank_and_generation(client, corpus, seen, monkeypatch) -> None:
    """Even if a retriever ignores the filter, the foreign hit is dropped."""
    real_search = BM25Retriever.search

    def ignores_filter(self, request):
        return real_search(self, request.model_copy(update={"document_ids": []}))

    monkeypatch.setattr(BM25Retriever, "search", ignores_filter)
    events = _ask(client, _new_conversation(client), document_ids=[corpus["a"]])
    answer = next(e for e in events if e.get("event") == "answer")["answer"]
    assert any("Dropped 2 result(s)" in w for w in answer["warnings"])
    assert {e["document_id"] for e in answer["evidence"]} == {corpus["a"]}
    assert {e.document_id for e in seen["prompt"]} == {corpus["a"]}
    assert not any("zzbravo" in text or "zzcharlie" in text for text in seen["reranked"])


def test_follow_up_inherits_then_changes_without_rewriting_history(client, corpus, seen) -> None:
    cid = _new_conversation(client)
    _ask(client, cid, document_ids=[corpus["a"]])
    first = client.get(f"/api/conversation/{cid}").json()["turns"][0]

    seen["prompt"].clear()
    inherited = _ask(client, cid, "shared report follow up")
    assert _stage(inherited, "document_selection")["metadata"]["selection_source"] == "inherited"
    assert {e.document_id for e in seen["prompt"]} == {corpus["a"]}

    seen["prompt"].clear()
    _ask(client, cid, document_ids=[corpus["b"]])
    assert {e.document_id for e in seen["prompt"]} == {corpus["b"]}

    seen["prompt"].clear()
    _ask(client, cid, "shared report again")
    assert {e.document_id for e in seen["prompt"]} == {corpus["b"]}

    turns = client.get(f"/api/conversation/{cid}").json()["turns"]
    assert [t["document_ids"] for t in turns] == [[corpus["a"]], [corpus["a"]], [corpus["b"]], [corpus["b"]]]
    assert turns[0] == first


def test_inherited_selection_of_a_deleted_document_does_not_widen(client, corpus, seen) -> None:
    cid = _new_conversation(client)
    _ask(client, cid, document_ids=[corpus["a"]])
    assert client.delete(f"/api/documents/{corpus['a']}").status_code in (200, 204)
    seen["prompt"].clear()
    events = _ask(client, cid, "shared report")
    assert any(e.get("error_code") == "document_not_found" for e in events)
    assert seen["prompt"] == []


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"document_ids": []}, "document_selection_required"),
        ({}, "document_selection_required"),
        ({"document_ids": ["f" * 32]}, "document_not_found"),
        ({"document_ids": ["../../etc"]}, "document_not_found"),
        ({"document_ids": ["UNINDEXED"]}, "documents_not_ready"),
        ({"document_ids": ["READY", "UNINDEXED"]}, "documents_not_ready"),
    ],
)
def test_invalid_selection_fails_without_searching(client, seen, body, code) -> None:
    ids = {"READY": _prepare(client, "a"), "UNINDEXED": _upload(client, "b")}
    if "document_ids" in body:
        body = {"document_ids": [ids.get(i, i) for i in body["document_ids"]]}
    cid = _new_conversation(client)
    events = _ask(client, cid, **body)

    assert any(e.get("event") == "error" and e.get("error_code") == code for e in events)
    assert _stage(events, "document_selection", "failed")["error_code"] == code
    assert not any(e.get("stage") == "bm25_retrieval" and e.get("status") in ("running", "completed") for e in events)
    assert seen == {"reranked": [], "prompt": []}
    turn = client.get(f"/api/conversation/{cid}").json()["turns"][-1]
    assert turn["document_ids"] == body.get("document_ids", [])
