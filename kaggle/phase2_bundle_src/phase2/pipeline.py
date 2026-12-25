"""Thin drivers around the project's own routes/services (shared by the notebook cells and tests).

Nothing here re-implements retrieval, reranking, QA or agent logic. Instrumentation is
read-only (see kaggle_adapter.spy)."""

from __future__ import annotations

import json
import re
import statistics
from pathlib import Path
from typing import Any

from phase2 import kaggle_adapter as ka


def load_dev_questions(bundle: Path) -> list[dict[str, Any]]:
    qs = json.loads((bundle / "evaluation/datasets/questions/pilot_questions_v1.json").read_text("utf-8"))["questions"]
    ka.assert_dev_only("dev")
    return [q for q in qs if q["split"] == "dev"]          # test-split questions are never returned


def ingest_corpus(client, bundle: Path, manifest: dict) -> tuple[dict[str, str], dict[str, list[float]]]:
    key_to_id: dict[str, str] = {}
    timings: dict[str, list[float]] = {}
    for d in manifest["documents"]:
        pdf = bundle / "evaluation/datasets/corpus" / d["relative_path"]
        up = client.post("/api/documents", files={"file": (d["filename"], pdf.read_bytes(), "application/pdf")})
        assert up.status_code == 201, up.text
        did = up.json()["document_id"]
        key_to_id[d["doc_key"]] = did
        for step in ("parse", "chunks", "index"):           # index = BM25
            r, ms = ka.timed(client.post, f"/api/documents/{did}/{step}")
            assert r.status_code == 200, (step, r.text)
            timings.setdefault(step, []).append(ms)
    return key_to_id, timings


def build_dense(client, key_to_id: dict[str, str]) -> dict[str, Any]:
    total_ms, chunks, last = 0.0, 0, None
    ka.reset_peak()
    for did in key_to_id.values():
        r, ms = ka.timed(client.post, f"/api/documents/{did}/dense-index?force=true")
        assert r.status_code == 200, r.text                  # 503 = real backend unavailable (no fallback)
        last = r.json()
        total_ms += ms
        chunks += last["chunk_count"]
    return {"chunks": chunks, "total_ms": round(total_ms, 1),
            "chunks_per_s": round(chunks / (total_ms / 1000), 2) if total_ms else None,
            "dimension": last["embedding_dimension"], "model_id": last["embedding_model_id"],
            "backends": last["backends"], "gpu": ka.gpu_snapshot()}


def gold_relevant_chunks(store, key_to_id: dict[str, str], q: dict[str, Any]) -> set[str]:
    """PROXY relevance: chunk text contains a human-authored gold token (same rule as the runner)."""
    toks = [t.casefold() for t in (q.get("relevant_unique_tokens") or []) if t]
    rel: set[str] = set()
    for k in q["relevant_document_keys"]:
        for ch in store.get_chunks(key_to_id[k]).chunks:
            if any(t in (ch.text or "").casefold() for t in toks):
                rel.add(ch.chunk_id)
    return rel


def doc_ids(q: dict[str, Any], key_to_id: dict[str, str]) -> list[str]:
    ids = [key_to_id[k] for k in q["relevant_document_keys"] if k in key_to_id]
    return ids or list(key_to_id.values())


def rerank_with_spy(client, reranker_backend, body: dict[str, Any]) -> dict[str, Any]:
    """Run /api/search/rerank and capture what the cross-encoder was actually given."""
    with ka.spy(reranker_backend, "score_pairs") as calls:
        r, ms = ka.timed(client.post, "/api/search/rerank", json=body)
    assert r.status_code == 200, r.text
    hyb_body = {k: body[k] for k in ("query", "document_ids") if k in body}
    hyb_body["top_k"] = r.json()["candidate_top_k"]
    h = client.post("/api/search/hybrid", json=hyb_body)
    assert h.status_code == 200, h.text
    return {"rerank": r.json(), "rerank_ms": ms, "hybrid": h.json(), "ce_calls": calls}


def ce_input_matches_hybrid(captured: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
    """True iff the cross-encoder scored exactly the hybrid candidates (same texts, same order)."""
    calls = captured["ce_calls"]
    if len(calls) != 1:
        return False, {"ce_calls": len(calls)}
    pairs = calls[0]["args"][0]
    hybrid_texts = [h["text"] for h in captured["hybrid"]["results"]]
    q = captured["rerank"]["query"]
    same = [p[1] for p in pairs] == hybrid_texts and all(p[0] == q for p in pairs)
    return same, {"pairs": len(pairs), "hybrid_candidates": len(hybrid_texts),
                  "candidate_count_reported": captured["rerank"]["candidate_count"]}


def ranks_preserved(captured: dict[str, Any]) -> tuple[bool, list[str]]:
    by = {h["chunk_id"]: h for h in captured["hybrid"]["results"]}
    bad = []
    for h in captured["rerank"]["results"]:
        src = by.get(h["chunk_id"])
        if src is None:
            bad.append(f"{h['chunk_id']}: not in hybrid candidates")
            continue
        for f in ("bm25_rank", "dense_rank", "hybrid_score", "contributing_retrievers"):
            if h.get(f) != src.get(f):
                bad.append(f"{h['chunk_id']}.{f}")
    return not bad, bad


def qa_with_spy(client, llm, body: dict[str, Any]) -> dict[str, Any]:
    """Run /api/qa/answer; capture the evidence Qwen was given and its raw output."""
    with ka.spy(llm, "generate_json") as calls:
        r, ms = ka.timed(client.post, "/api/qa/answer", json=body)
    assert r.status_code == 200, r.text
    supplied, raw, exc_code = [], None, None
    if calls:
        supplied = list(calls[0]["args"][1])
        raw = calls[0].get("result")
        e = calls[0].get("exception")
        exc_code = getattr(e, "code", type(e).__name__) if e else None
    return {"answer": r.json(), "ms": ms, "supplied": supplied, "raw": raw,
            "llm_calls": len(calls), "llm_error": exc_code, "question": body["query"]}


def raw_ids(raw: dict[str, Any] | None) -> set[str]:
    if not raw:
        return set()
    ids = set(raw.get("evidence_ids_used") or [])
    for c in raw.get("claims") or []:
        ids |= set(c.get("supporting_evidence_ids") or [])
    return {i for i in ids if isinstance(i, str)}


def validate_qa(client, cap: dict[str, Any]) -> dict[str, Any]:
    """Evidence-ID -> M8 citation-store -> citation-ID checks for one captured QA call."""
    from app.services.qa_prompt import build_grounded_messages

    a = cap["answer"]
    supplied_ids = {e.evidence_id for e in cap["supplied"]}
    cited_evidence = {i for c in a["claims"] for i in c["supporting_evidence_ids"]}
    citation_ids = {c["citation_id"] for c in a["citations"]}
    store_ok = True
    for c in a["citations"]:
        s = client.get(f"/api/evidence/{c['evidence_id']}/citation")
        store_ok &= s.status_code == 200 and s.json()["citation_id"] == c["citation_id"]
    prompt = json.dumps(build_grounded_messages(cap["question"], cap["supplied"])) if cap["supplied"] else ""
    return {
        "llm_called": cap["llm_calls"] > 0,
        "json_parse_ok": cap["llm_calls"] > 0 and cap["llm_error"] is None,
        "llm_error": cap["llm_error"],
        "raw_invented_evidence_ids": sorted(raw_ids(cap["raw"]) - supplied_ids),
        "final_claims_subset_of_supplied": cited_evidence <= supplied_ids,
        "citations_in_m8_store": store_ok,
        "citation_ids_absent_from_prompt": not any(cid in prompt for cid in citation_ids),
        "status": a["status"],
        "claims": len(a["claims"]),
        "citations": len(a["citations"]),
    }


def percentile_stats(values: list[float]) -> dict[str, Any]:
    return ka.stats(values)


def mean(values: list[float]) -> float | None:
    return round(statistics.fmean(values), 4) if values else None
