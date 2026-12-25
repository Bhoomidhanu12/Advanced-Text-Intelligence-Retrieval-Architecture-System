"""POST /api/qa/agentic with retrieval_mode="rerank" — mock backends, deterministic.

Verifies wiring, evidence validation, stopping behaviour, missing-backend handling,
citation/provenance preservation and trace correctness. Not a quality evaluation.
"""

from __future__ import annotations

import json
import sys

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.services.ids import text_hash
from app.services.reranker import RerankerBackend

PAGES = [
    "Alpha section explains the central argument with clear reasoning.",
    "Beta section discusses the quokka habitat in considerable detail.",
]
SIMPLE_Q = "central argument clear reasoning"
MULTI_Q = "Compare the central argument in Alpha and the quokka habitat in Beta"
VALID = {"valid", "valid_with_warnings"}


def _prepare(client: TestClient, pages: list[str] = PAGES) -> str:
    doc = pymupdf.open()
    for text in pages:
        doc.new_page().insert_text((72, 72), text)
    doc.set_toc([[1, f"Sec{i + 1}", i + 1] for i in range(len(pages))])
    data = doc.tobytes()
    doc.close()
    up = client.post("/api/documents", files={"file": ("a.pdf", data, "application/pdf")})
    assert up.status_code == 201
    doc_id = up.json()["document_id"]
    for step in ("parse", "chunks", "index", "dense-index"):
        assert client.post(f"/api/documents/{doc_id}/{step}").status_code == 200, step
    return doc_id


def _agent(client: TestClient, doc_id: str, query: str = SIMPLE_Q, **over):
    body = {"query": query, "document_ids": [doc_id], "retrieval_mode": "rerank"}
    body.update(over)
    return client.post("/api/qa/agentic", json=body)


def _trace(client: TestClient, body: dict) -> dict:
    r = client.get(f"/api/qa/agentic/{body['execution_id']}")
    assert r.status_code == 200
    return r.json()


class _NaN(RerankerBackend):
    backend_name, kind, model_id = "mock", "mock", "mock/nan"

    def score_pairs(self, pairs):
        return [float("nan")] * len(pairs)


# ------------------------------------------------------------------ retrieval + rerank


def test_agent_retrieves_and_reranks(client: TestClient) -> None:
    doc_id = _prepare(client)
    r = _agent(client, doc_id)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "answered"
    assert body["retrieval_action_count"] >= 1
    actions = _trace(client, body)["retrieval_actions"]
    assert actions and all(a["retrieval_mode"] == "rerank" and a["outcome"] == "ok" for a in actions)
    assert body["evidence"] and all(e["rerank_rank"] is not None for e in body["evidence"])
    by = {b["component"]: b for b in body["backends"]}
    assert by["reranker"]["kind"] == "mock" and by["reranker"]["inference_succeeded"] is True
    assert by["llm"]["inference_succeeded"] is True
    assert body["metadata"]["model_metadata"]["backend_kinds"] == {
        "embedding": "mock",
        "reranker": "mock",
        "llm": "mock",
    }


# ------------------------------------------------------------------ evidence validation


def test_evidence_is_validated_and_claims_are_grounded(client: TestClient) -> None:
    doc_id = _prepare(client)
    body = _agent(client, doc_id).json()
    evidence = {e["evidence_id"]: e for e in body["evidence"]}
    assert evidence
    for e in evidence.values():
        assert e["validation_status"] in VALID and e["stale"] is False
    assert body["claims"]
    for claim in body["claims"]:
        assert set(claim["supporting_evidence_ids"]) <= set(evidence)
    cit_ids = {c["citation_id"] for c in body["citations"]}
    assert cit_ids
    for c in body["citations"]:
        assert c["evidence_id"] in evidence
        # citation is the stored M8 record, not LLM-authored text
        stored = client.get(f"/api/evidence/{c['evidence_id']}/citation")
        assert stored.status_code == 200
        assert stored.json()["citation_id"] == c["citation_id"]
    assert body["verification_summaries"]


# ------------------------------------------------------------------ stopping behaviour


def test_stops_early_when_sufficient(client: TestClient) -> None:
    doc_id = _prepare(client)
    body = _agent(client, doc_id, max_iterations=3).json()
    assert body["stopping_reason"] == "all_claims_verified"
    assert body["iteration_count"] == 1


def test_no_evidence_abstains_with_reason(client: TestClient) -> None:
    doc_id = _prepare(client)
    r = _agent(client, doc_id, section_path_contains="no-such-section-zzz", max_iterations=2)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "insufficient_evidence"
    assert body["claims"] == [] and body["citations"] == [] and body["evidence"] == []
    assert body["stopping_reason"]
    assert body["iteration_count"] <= 2
    assert "llm" not in {b["component"] for b in body["backends"]}  # no generation happened


def test_retrieval_action_budget_is_enforced(client: TestClient, monkeypatch) -> None:
    monkeypatch.setenv("AGENT_MAX_RETRIEVAL_ACTIONS", "1")
    get_settings.cache_clear()
    doc_id = _prepare(client)
    body = _agent(client, doc_id, MULTI_Q).json()
    assert body["retrieval_action_count"] <= 1
    assert body["stopping_reason"]


# ------------------------------------------------------------------ missing / broken models


def test_reranker_unavailable_surfaces_503_not_insufficient_evidence(client, monkeypatch) -> None:
    doc_id = _prepare(client)
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    monkeypatch.setenv("RERANKER_BACKEND", "cross_encoder")
    get_settings.cache_clear()
    r = _agent(client, doc_id)
    assert r.status_code == 503, r.text
    assert r.json()["error"]["code"] == "reranker_unavailable"


def test_invalid_rerank_scores_surface_500(client: TestClient, monkeypatch) -> None:
    doc_id = _prepare(client)
    monkeypatch.setattr("app.services.rerank_service.get_reranker_backend", lambda _s: _NaN())
    r = _agent(client, doc_id)
    assert r.status_code == 500, r.text
    assert r.json()["error"]["code"] == "reranker_inference_failed"


def test_missing_dense_index_surfaces_409(client: TestClient) -> None:
    doc_id = _prepare(client)
    client.delete(f"/api/documents/{doc_id}/dense-index")
    r = _agent(client, doc_id)
    assert r.status_code == 409, r.text


def test_reranker_disabled_surfaces_403(client: TestClient, monkeypatch) -> None:
    doc_id = _prepare(client)
    monkeypatch.setenv("RERANKER_ENABLED", "false")
    get_settings.cache_clear()
    assert _agent(client, doc_id).status_code == 403


def test_missing_llm_is_explicit_generation_error_with_unavailable_backend(
    client: TestClient, monkeypatch
) -> None:
    doc_id = _prepare(client)
    monkeypatch.setitem(sys.modules, "transformers", None)
    monkeypatch.setenv("LLM_BACKEND", "huggingface")
    get_settings.cache_clear()
    from app.services.llm import reset_llm_generator

    reset_llm_generator()
    r = _agent(client, doc_id)
    assert r.status_code == 200, r.text  # existing M10 contract: structured failure
    body = r.json()
    assert body["status"] == "generation_error"
    assert body["stopping_reason"] == "model_failure:llm_unavailable"
    assert body["claims"] == [] and body["citations"] == []
    llm = {b["component"]: b for b in body["backends"]}["llm"]
    assert llm["kind"] == "unavailable" and llm["error_code"]
    assert body["metadata"]["model_metadata"]["llm_invoked"] is False
    assert body["metadata"]["model_metadata"]["llm_effective_kind"] == "unavailable"


# ------------------------------------------------------------------ citation preservation


def test_multi_subquestion_citations_and_provenance_preserved(client: TestClient, settings) -> None:
    doc_id = _prepare(client)
    body = _agent(client, doc_id, MULTI_Q).json()
    assert len(body["subquestions"]) >= 2
    from app.services.storage import DocumentStore

    chunks = {c.chunk_id: c for c in DocumentStore(settings).get_chunks(doc_id).chunks}
    assert body["evidence"]
    ids = [e["evidence_id"] for e in body["evidence"]]
    assert len(ids) == len(set(ids))  # no duplicate evidence across sub-questions
    for e in body["evidence"]:
        ch = chunks[e["chunk_id"]]
        assert e["document_id"] == doc_id
        assert e["section_path"] == ch.section_path
        assert e["physical_page_indices"] == ch.physical_page_indices
        assert e["page_labels"] == ch.page_labels
        assert e["source_text"] == ch.text and e["text_hash"] == text_hash(ch.text)
        assert e["rerank_rank"] >= 1 and e["hybrid_score"] is not None
    for c in body["citations"]:
        assert c["evidence_id"] in set(ids) and c["display_label"]


# ------------------------------------------------------------------ trace correctness


def test_trace_matches_response_and_stores_ids_only(client: TestClient) -> None:
    doc_id = _prepare(client)
    body = _agent(client, doc_id, MULTI_Q).json()
    tr = _trace(client, body)
    assert tr["execution_id"] == body["execution_id"]
    assert tr["original_question"] == MULTI_Q
    assert tr["final_status"] == body["status"]
    assert tr["stopping_reason"] == body["stopping_reason"]
    assert tr["evidence_ids"] == body["evidence_ids"]
    assert tr["document_ids_filter"] == [doc_id]
    assert len(tr["retrieval_actions"]) == body["retrieval_action_count"]
    assert len(tr["subquestions"]) == len(body["subquestions"])
    assert set(tr["citation_ids"]) == {c["citation_id"] for c in body["citations"]}
    action_ev = {eid for a in tr["retrieval_actions"] for eid in a["evidence_ids"]}
    assert action_ev <= set(tr["evidence_ids"])
    assert all(a["retrieval_mode"] == "rerank" for a in tr["retrieval_actions"])
    # traces persist IDs and decisions, not source passages
    blob = json.dumps(tr)
    for e in body["evidence"]:
        assert e["source_text"] not in blob
    mm = tr["model_metadata"]
    assert mm["llm_invoked"] is True and mm["llm_effective_kind"] == "mock"
    assert mm["llm_effective_model_id"].startswith("mock/")


def test_unknown_trace_404(client: TestClient) -> None:
    assert client.get("/api/qa/agentic/deadbeefdead").status_code in (404, 400)


def test_agent_request_errors(client: TestClient) -> None:
    doc_id = _prepare(client)
    assert _agent(client, doc_id, "   ").status_code == 400
    assert _agent(client, "nope").status_code == 404
