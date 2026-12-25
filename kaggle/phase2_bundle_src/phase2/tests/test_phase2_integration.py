"""Real-pipeline integration tests (the seven required checks).

Runs only when PHASE2_MODE is set explicitly:
  PHASE2_MODE=real         -> Kaggle T4, real MiniLM / cross-encoder / Qwen (strict)
  PHASE2_MODE=mock_dryrun  -> offline wiring check with explicit mocks; kind assertions expect
                              'mock'. A mock_dryrun pass is NOT model validation.
Dev split only. Uses the project's own routes; spies only record.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest

MODE = os.environ.get("PHASE2_MODE")
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(MODE not in ("real", "mock_dryrun"), reason="set PHASE2_MODE=real|mock_dryrun explicitly"),
]
WANT = "real" if MODE == "real" else "mock"


@pytest.fixture(scope="module")
def env():
    from phase2 import kaggle_adapter as ka, pipeline as pl
    ka.setup_paths()
    revs = ka.pin_revisions(mode=MODE)
    out = Path(tempfile.mkdtemp(prefix="phase2_it_"))
    ka.configure_env(out, mode=MODE, revisions=revs)
    from fastapi.testclient import TestClient
    from app.main import create_app
    from app.config import get_settings
    from app.services.storage import DocumentStore
    from app.services.llm import get_llm_generator
    from app.services.reranker import get_reranker_backend
    settings = get_settings()
    client = TestClient(create_app())
    manifest = ka.verify_corpus(ka.BUNDLE_ROOT)
    key_to_id, _ = pl.ingest_corpus(client, ka.BUNDLE_ROOT, manifest)
    dense = pl.build_dense(client, key_to_id)
    store = DocumentStore(settings)
    return dict(ka=ka, pl=pl, client=client, settings=settings, store=store, key_to_id=key_to_id, dense=dense,
                revisions=revs, ce=get_reranker_backend(settings), llm=get_llm_generator(settings),
                qs=[q for q in pl.load_dev_questions(ka.BUNDLE_ROOT) if q["answerability"] == "answerable"])


def test_1_backends_are_the_requested_kind_with_pinned_revisions(env):
    rep = env["client"].get("/api/system/backends").json()
    by = {b["component"]: b for b in rep["backends"]}
    assert {b["kind"] for b in by.values()} == {WANT}
    assert not rep["any_unavailable"]
    if MODE == "real":
        assert all(not b["model_id"].startswith("mock/") for b in by.values())
        assert by["embedding"]["model_id"] == env["ka"].MODEL_IDS["embedding"]
        for comp, info in env["revisions"].items():
            assert len(info["revision"]) == 40, f"{comp} not pinned"
            assert by[comp]["model_revision"] == info["revision"]


def test_2_embedding_dimension_and_chunk_count(env):
    n = sum(len(env["store"].get_chunks(i).chunks) for i in env["key_to_id"].values())
    stats = env["client"].get("/api/dense-index/stats").json()
    assert stats["indexed_chunks"] == n == env["dense"]["chunks"] and n > 0
    assert stats["embedding_dimension"] == env["dense"]["dimension"] == (384 if MODE == "real" else 32)
    assert stats["backend_kind"] == WANT


def test_3_cross_encoder_scores_exactly_the_hybrid_candidates(env):
    pl = env["pl"]
    for q in env["qs"][:3]:
        cap = pl.rerank_with_spy(env["client"], env["ce"], {"query": q["question_text"], "document_ids": pl.doc_ids(q, env["key_to_id"]), "candidate_top_k": 20, "top_k": 5})
        same, detail = pl.ce_input_matches_hybrid(cap)
        assert same, detail
        assert detail["pairs"] == detail["candidate_count_reported"] > 0


def test_4_original_ranks_preserved_through_rerank(env):
    pl = env["pl"]
    q = env["qs"][0]
    cap = pl.rerank_with_spy(env["client"], env["ce"], {"query": q["question_text"], "document_ids": pl.doc_ids(q, env["key_to_id"]), "candidate_top_k": 20, "top_k": 5})
    ok, bad = pl.ranks_preserved(cap)
    assert ok, bad
    assert [h["rerank_rank"] for h in cap["rerank"]["results"]] == list(range(1, len(cap["rerank"]["results"]) + 1))


def test_5_evidence_ids_to_m8_store_to_citation_ids(env):
    pl = env["pl"]
    q = env["qs"][0]
    cap = pl.qa_with_spy(env["client"], env["llm"], {"query": q["question_text"], "document_ids": pl.doc_ids(q, env["key_to_id"]), "retrieval_mode": "rerank", "candidate_top_k": 20, "evidence_top_k": 5})
    assert cap["llm_calls"] == 1 and cap["supplied"]                     # Qwen got project EvidenceRecords
    v = pl.validate_qa(env["client"], cap)
    assert v["final_claims_subset_of_supplied"] and v["citations_in_m8_store"] and v["citation_ids_absent_from_prompt"]
    if MODE == "real":
        assert v["json_parse_ok"], v["llm_error"]                        # a malformed Qwen reply is a FAIL, not hidden


def test_6_missing_dense_index_is_409_never_a_fallback(env):
    client, pl = env["client"], env["pl"]
    q = env["qs"][0]
    ids = pl.doc_ids(q, env["key_to_id"])
    did = ids[0]
    assert client.delete(f"/api/documents/{did}/dense-index").status_code in (200, 204)
    try:
        r = client.post("/api/search/hybrid", json={"query": q["question_text"], "document_ids": [did]})
        assert r.status_code == 409 and r.json()["error"]["code"] in ("dense_index_unavailable", "hybrid_indexes_unavailable")
        r2 = client.post("/api/search/rerank", json={"query": q["question_text"], "document_ids": [did]})
        assert r2.status_code == 409
    finally:
        assert client.post(f"/api/documents/{did}/dense-index?force=true").status_code == 200


def test_7_empty_retrieval_abstains_without_calling_the_llm(env):
    ka, client = env["ka"], env["client"]
    did = next(iter(env["key_to_id"].values()))
    with ka.spy(env["llm"], "generate_json") as calls:
        r = client.post("/api/qa/answer", json={"query": "anything", "document_ids": [did], "retrieval_mode": "rerank", "section_path_contains": "no-such-section-zzz"})
    body = r.json()
    assert r.status_code == 200 and body["status"] == "insufficient_evidence"
    assert not calls and body["metadata"]["llm_invoked"] is False
    assert body["claims"] == [] and body["citations"] == []
