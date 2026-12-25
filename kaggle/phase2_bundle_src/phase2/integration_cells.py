# %% [markdown]
# # Phase 2B — Real project pipeline on the 5 pilot PDFs (dev split only)
# Uses the project's own routes/services via `TestClient`; instrumentation is read-only (spies record,
# never alter). **Integration validation, not a benchmark.** Track B/C pilot corpus: NOT STAIR.
# Results keep three things apart: `automated_checks`, `gold_token_proxy_metrics`, `human_review` (pending).

# %%
import json, os, sys, time
from pathlib import Path

BUNDLE = Path(os.environ.get("PHASE2_BUNDLE", "/kaggle/working/phase2_bundle"))
if not BUNDLE.exists():
    BUNDLE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BUNDLE))
from phase2 import kaggle_adapter as ka, pipeline as pl, compat_checks
ka.setup_paths()
MODE = ka.MODE                                   # "real" (default) | "mock_dryrun" (labelled MOCK)
SPLIT = ka.assert_dev_only("dev")                # Phase 2B: dev only. Test split untouched.
RUN_ID = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
OUT = Path(os.environ.get("PHASE2_OUT", "/kaggle/working/phase2_results" if MODE == "real"
                          else str(BUNDLE / "_dryrun_results_MOCK"))) / RUN_ID
OUT.mkdir(parents=True, exist_ok=True)
CK = ka.Checks()
LAT: dict[str, list[float]] = {}
def rec(stage, ms): LAT.setdefault(stage, []).append(ms)

# %% [markdown]
# ## 0. Integrity, exact model revisions, real-backend configuration

# %%
import subprocess
assert subprocess.call([sys.executable, str(BUNDLE / "phase2" / "verify_bundle.py")]) == 0, "bundle checksum mismatch"
manifest = ka.verify_corpus(BUNDLE)                      # verify-only; never regenerates PDFs
REVISIONS = ka.pin_revisions()                           # resolves exact commit shas (metadata only), or raises
ka.configure_env(OUT / "data", revisions=REVISIONS)      # force-sets REAL backends + revisions
print(json.dumps(REVISIONS, indent=1)); print("corpus_hash", manifest["corpus_hash"])

from fastapi.testclient import TestClient
from app.main import create_app
from app.config import get_settings
from app.services.storage import DocumentStore
settings = get_settings()
client = TestClient(create_app())
ka.require_effective(client)                             # aborts if any component is mock/unavailable
DEV = pl.load_dev_questions(BUNDLE)
ANSWERABLE = [q for q in DEV if q["answerability"] == "answerable"]
UNANSWERABLE = [q for q in DEV if q["answerability"] == "unanswerable"]
print("dev questions:", len(DEV), "answerable", len(ANSWERABLE), "unanswerable", len(UNANSWERABLE))
CK.ok("dev_split_only", {q["split"] for q in DEV} == {"dev"} and len(DEV) == 13, len(DEV))

# %% [markdown]
# ## 1. Compatibility: Transformers 5.20.2 / Sentence-Transformers 5.7.0 through the PROJECT classes (D6, D7)

# %%
compat = compat_checks.run_compat(CK, settings)
print(json.dumps(compat, indent=1, default=str)[:2500])
ka.require_effective(client, loaded=("embedding", "reranker", "llm"), inferred=("embedding",))

# %% [markdown]
# ## 2. Ingest the 5 real PDFs (project parser + chunker + BM25 index)

# %%
store = DocumentStore(settings)
key_to_id, ingest_ms = pl.ingest_corpus(client, BUNDLE, manifest)
chunk_count = sum(len(store.get_chunks(i).chunks) for i in key_to_id.values())
print("documents", len(key_to_id), "chunks", chunk_count)
CK.ok("five_pilot_documents", len(key_to_id) == 5, len(key_to_id))

# %% [markdown]
# ## 3. Real MiniLM embeddings for the actual chunks

# %%
dense = pl.build_dense(client, key_to_id)
stats_ = client.get("/api/dense-index/stats").json()
emb = [b for b in dense["backends"] if b["component"] == "embedding"][0]
CK.ok("embedding_kind_real_and_not_mock_id", emb["kind"] == ("real" if MODE == "real" else "mock") and (MODE != "real" or not emb["model_id"].startswith("mock/")), emb["model_id"])
CK.ok("embedding_dim_384", dense["dimension"] == (384 if MODE == "real" else 32), dense["dimension"])
CK.ok("dense_chunk_count_equals_store", stats_["indexed_chunks"] == chunk_count == dense["chunks"], [stats_["indexed_chunks"], chunk_count, dense["chunks"]])
print({k: dense[k] for k in ("chunks", "total_ms", "chunks_per_s", "dimension", "model_id")}, dense["gpu"])

# %% [markdown]
# ## 4. Actual BM25 / dense / hybrid(RRF) — gold-token PROXY metrics (not human relevance judgments)

# %%
from evaluation.metrics.ir import recall_at_k, mrr_at_k
import statistics as st
EP = {"bm25": "/api/search", "dense": "/api/search/dense", "hybrid": "/api/search/hybrid"}
proxy = {m: {"recall@5": [], "mrr@10": []} for m in EP}; per_q_proxy = []
for q in ANSWERABLE:
    ids = pl.doc_ids(q, key_to_id); rel = pl.gold_relevant_chunks(store, key_to_id, q)
    row = {"qid": q["question_id"], "relevant_chunks": len(rel)}
    for m, ep in EP.items():
        r, ms = ka.timed(client.post, ep, json={"query": q["question_text"], "document_ids": ids, "top_k": 10})
        assert r.status_code == 200, (m, r.text); rec(f"retrieve_{m}", ms)
        ranked = [h["chunk_id"] for h in r.json()["results"]]
        proxy[m]["recall@5"].append(recall_at_k(rel, ranked, 5)); proxy[m]["mrr@10"].append(mrr_at_k(rel, ranked, 10))
        row[m] = {"top1": ranked[:1], "recall@5": proxy[m]["recall@5"][-1]}
        if m == "hybrid":
            CK.ok(f"hybrid_has_rrf_fields_{q['question_id']}", bool(ranked) and r.json()["results"][0]["hybrid_score"] is not None)
    per_q_proxy.append(row)
proxy_summary = {m: {k: round(st.fmean(v), 3) for k, v in d.items()} | {"n": len(d["mrr@10"])} for m, d in proxy.items()}
print(proxy_summary)

# %% [markdown]
# ## 5. Cross-Encoder must receive the ACTUAL hybrid candidates (spy records; behaviour unchanged)

# %%
ce_backend = __import__("app.services.reranker", fromlist=["x"]).get_reranker_backend(settings)
rerank_pairs, ce_ms, rr_caps = 0, [], []
ka.reset_peak()
for q in ANSWERABLE:
    cap = pl.rerank_with_spy(client, ce_backend, {"query": q["question_text"], "document_ids": pl.doc_ids(q, key_to_id), "candidate_top_k": 20, "top_k": 5})
    same, detail = pl.ce_input_matches_hybrid(cap); kept, bad = pl.ranks_preserved(cap)
    CK.ok(f"ce_input_equals_hybrid_candidates_{q['question_id']}", same, detail)
    CK.ok(f"original_ranks_preserved_{q['question_id']}", kept, bad)
    rerank_pairs += detail.get("pairs", 0); ce_ms.append(cap["rerank"]["rerank_duration_ms"]); rec("rerank_total", cap["rerank_ms"]); rec("rerank_ce_only", cap["rerank"]["rerank_duration_ms"])
rerank_perf = {"pairs": rerank_pairs, "pairs_per_s": round(rerank_pairs / (sum(ce_ms) / 1000), 1), "gpu": ka.gpu_snapshot()}
print(rerank_perf)

# %% [markdown]
# ## 6. Qwen gets project evidence; validate IDs; evidence-ID -> M8 store -> citation-ID

# %%
llm = __import__("app.services.llm", fromlist=["x"]).get_llm_generator(settings)
ka.reset_peak()
qa_rows, qa_caps = [], {}
for q in ANSWERABLE:
    body = {"query": q["question_text"], "document_ids": pl.doc_ids(q, key_to_id), "retrieval_mode": "rerank", "candidate_top_k": 20, "evidence_top_k": 5}
    cap = pl.qa_with_spy(client, llm, body); v = pl.validate_qa(client, cap); qa_caps[q["question_id"]] = cap
    rec("qa_total", cap["ms"]); rec("qa_generation", cap["answer"]["generation_duration_ms"])
    qid = q["question_id"]
    CK.ok(f"qa_llm_received_evidence_{qid}", v["llm_called"] and len(cap["supplied"]) > 0, len(cap["supplied"]))
    CK.ok(f"qa_claims_subset_of_supplied_evidence_{qid}", v["final_claims_subset_of_supplied"])
    CK.ok(f"qa_citations_from_m8_store_{qid}", v["citations_in_m8_store"])
    CK.ok(f"qa_citation_ids_never_in_prompt_{qid}", v["citation_ids_absent_from_prompt"])
    qa_rows.append({"qid": qid} | v)
parse_ok = [r["json_parse_ok"] for r in qa_rows]
qwen_raw = {"json_parse_rate": round(sum(parse_ok) / len(parse_ok), 3), "n": len(parse_ok),
            "raw_invented_evidence_ids_total": sum(len(r["raw_invented_evidence_ids"]) for r in qa_rows),
            "llm_errors": [r["llm_error"] for r in qa_rows if r["llm_error"]]}
qa_gpu = ka.gpu_snapshot(); print(qwen_raw, qa_gpu)
llm_inst = [b for b in ka.backends_report(client)["backends"] if b["component"] == "llm"][0]
CK.ok("llm_real_and_inference_succeeded", llm_inst["kind"] == ("real" if MODE == "real" else "mock") and llm_inst["inference_succeeded"] is not False, llm_inst["model_id"])

# %% [markdown]
# ## 7. Answerability / abstention (dev has exactly 1 unanswerable question; anecdotal, no rate claimed)

# %%
abst = []
for q in UNANSWERABLE:
    cap = pl.qa_with_spy(client, llm, {"query": q["question_text"], "document_ids": pl.doc_ids(q, key_to_id), "retrieval_mode": "rerank", "candidate_top_k": 20, "evidence_top_k": 5})
    qa_caps[q["question_id"]] = cap
    abst.append({"qid": q["question_id"], "gold": "unanswerable", "system_status": cap["answer"]["status"], "claims": len(cap["answer"]["claims"]), "llm_called": cap["llm_calls"] > 0, "abstained": cap["answer"]["status"] in ("insufficient_evidence", "conflicting_evidence", "generation_error")})
any_doc = list(key_to_id.values())[0]
with ka.spy(llm, "generate_json") as calls:
    empty = client.post("/api/qa/answer", json={"query": "anything", "document_ids": [any_doc], "retrieval_mode": "rerank", "section_path_contains": "no-such-section-zzz"}).json()
CK.ok("empty_retrieval_abstains_without_llm", empty["status"] == "insufficient_evidence" and not calls and empty["metadata"]["llm_invoked"] is False)
print(abst, "| empty-retrieval:", empty["status"])

# %% [markdown]
# ## 8. Agentic (M10) in rerank mode, real models

# %%
agent_rows = []
for q in ANSWERABLE[:4]:
    r, ms = ka.timed(client.post, "/api/qa/agentic", json={"query": q["question_text"], "document_ids": pl.doc_ids(q, key_to_id), "retrieval_mode": "rerank", "max_iterations": 2, "max_subquestions": 3})
    assert r.status_code == 200, r.text; rec("agentic_total", ms); b = r.json()
    tr = client.get(f"/api/qa/agentic/{b['execution_id']}").json()
    ev_ids = {e["evidence_id"] for e in b["evidence"]}
    CK.ok(f"agentic_rerank_mode_and_real_{q['question_id']}", all(a["retrieval_mode"] == "rerank" for a in tr["retrieval_actions"]) and b["metadata"]["model_metadata"]["backend_kinds"] == {"embedding": "real" if MODE == "real" else "mock", "reranker": "real" if MODE == "real" else "mock", "llm": "real" if MODE == "real" else "mock"}, b["metadata"]["model_metadata"]["backend_kinds"])
    CK.ok(f"agentic_claims_citations_grounded_{q['question_id']}", all(set(c["supporting_evidence_ids"]) <= ev_ids for c in b["claims"]) and all(c["evidence_id"] in ev_ids for c in b["citations"]))
    agent_rows.append({"qid": q["question_id"], "status": b["status"], "stopping_reason": b["stopping_reason"], "actions": b["retrieval_action_count"], "iterations": b["iteration_count"], "ms": round(ms)})
print(agent_rows)

# %% [markdown]
# ## 9. Human-review packets (NOT judged here; correctness stays pending)

# %%
human_review = {"status": "PENDING — no automated judgment of answer correctness or semantic support",
                "instructions": "Compare system_answer to gold_answer using the cited evidence; record by hand.",
                "items": []}
for q in DEV:
    cap = qa_caps.get(q["question_id"])
    if not cap: continue
    a = cap["answer"]
    human_review["items"].append({"qid": q["question_id"], "question": q["question_text"], "answerability": q["answerability"],
        "gold_answer": q.get("gold_answer"), "gold_evidence_excerpts": q.get("gold_evidence_excerpts"),
        "system_status": a["status"], "system_answer": a["answer"],
        "citations": [c["display_label"] for c in a["citations"]],
        "evidence_excerpts": [e["source_text"][:300] for e in a["evidence"]], "reviewer_verdict": None})

# %% [markdown]
# ## 10. Assemble results (separate sections) and print the PASS / FAIL / BLOCKED table

# %%
final = ka.backends_report(client)
results = ka.assemble_results(run_id=RUN_ID, mode=MODE, split=SPLIT, revisions=REVISIONS, final_backends=final, parts={
    "corpus_hash": manifest["corpus_hash"], "chunk_count": chunk_count, "documents": len(key_to_id),
    "compat": compat,
    "automated_checks": {"summary": CK.summary(), "checks": CK.items,
                         "qwen_raw": qwen_raw, "qa": qa_rows, "abstention": abst, "agentic": agent_rows},
    "gold_token_proxy_metrics": {"definition": "chunk contains a human-authored gold unique token; AUTOMATED PROXY, not human relevance judgments", "n_questions": len(ANSWERABLE), "summary": proxy_summary, "per_question": per_q_proxy},
    "human_review": human_review,
    "runtime": {"latency_ms": {k: ka.stats(v) for k, v in LAT.items()}, "ingest_ms": {k: ka.stats(v) for k, v in ingest_ms.items()},
                "throughput": {"embedding": {k: dense[k] for k in ("chunks", "chunks_per_s", "total_ms")}, "rerank": rerank_perf},
                "gpu_embedding_stage": dense["gpu"], "gpu_after_qa": qa_gpu, "gpu_final": ka.gpu_snapshot(),
                "qwen_tokens_per_s": "not measured (project exposes no token counts)"}})
(OUT / "phase2_results.json").write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
print("mode:", results["backend_mode"], "| real_backends_all:", results["real_backends_all"])
print("CHECKS:", CK.summary())
for c in CK.items:
    if c["status"] != "PASS": print(c["status"], c["check"], str(c["detail"])[:160])
print("->", OUT / "phase2_results.json")

# %% [markdown]
# ## 11. Optional: the project's own runners (dev only; corpus regeneration disabled)
# `ka.run_project_runner("track_b_retrieval")` / `("track_c_qa")`. Track C runner uses hybrid retrieval
# only. Test split is refused until `PHASE2_CONFIG_FROZEN=yes` is set deliberately after approval.
