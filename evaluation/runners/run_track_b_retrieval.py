"""Track B retrieval benchmark runner (M11).

BM25 rankings are real sparse IR on the pilot corpus.
Dense/hybrid/rerank depend on the *effective* backends. Labels (`backend_mode`,
per-arm `backend_label`/`placement`) are derived from live backend instances after
the run (``app.services.backend_status``), never from environment-variable names.
Mock-backed arms go to `diagnostic_summary` (non-production); arms whose backend is
unavailable are `blocked`. Only real-backend arms enter `summary`.

Env defaults below only choose *which backend to request* (mock for offline dev). Set
EMBEDDING_BACKEND / RERANKER_BACKEND explicitly to request real models.
"""

from __future__ import annotations

import json
import os
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(BACKEND))

from evaluation.metrics.ir import (  # noqa: E402
    bootstrap_ci_mean,
    mrr_at_k,
    ndcg_at_k,
    precision_at_k,
    recall_at_k,
)
from evaluation.runners.backend_labels import (  # noqa: E402
    backend_mode as derive_backend_mode,
    classify_arm,
    split_summary,
)
from evaluation.runners.build_pilot_corpus import build as build_corpus  # noqa: E402
from evaluation.runners.experiment_config import (  # noqa: E402
    build_experiment_config,
    save_config,
    save_results,
)

K_LIST = (1, 3, 5, 10)


def _ensure_env(data_dir: Path) -> None:
    os.environ["DATA_DIR"] = str(data_dir)
    os.environ.setdefault("EMBEDDING_BACKEND", "mock")
    os.environ.setdefault("EMBEDDING_DIMENSION", "32")
    os.environ.setdefault("RERANKER_BACKEND", "mock")
    os.environ.setdefault("LLM_BACKEND", "mock")
    os.environ.setdefault("APP_ENV", "development")
    from app.config import get_settings
    from app.services.embeddings import reset_embedding_backend
    from app.services.llm import reset_llm_generator
    from app.services.reranker import reset_reranker_backend

    get_settings.cache_clear()
    reset_embedding_backend()
    reset_reranker_backend()
    reset_llm_generator()


def run(*, split: str | None = "test") -> Path:
    corpus_manifest = build_corpus()
    data_dir = ROOT / "evaluation" / "results" / "raw" / f"track_b_workdir_{uuid.uuid4().hex[:8]}"
    data_dir.mkdir(parents=True, exist_ok=True)
    _ensure_env(data_dir)

    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.main import create_app
    from app.services.storage import DocumentStore

    client = TestClient(create_app())
    store = DocumentStore(get_settings())

    key_to_id: dict[str, str] = {}
    dense_build_errors: list[dict] = []
    for doc in corpus_manifest["documents"]:
        pdf = ROOT / "evaluation" / "datasets" / "corpus" / doc["relative_path"]
        up = client.post(
            "/api/documents",
            files={"file": (doc["filename"], pdf.read_bytes(), "application/pdf")},
        )
        if up.status_code != 201:
            raise RuntimeError(f"upload failed: {up.text}")
        doc_id = up.json()["document_id"]
        assert client.post(f"/api/documents/{doc_id}/parse").status_code == 200
        assert client.post(f"/api/documents/{doc_id}/chunks").status_code == 200
        dense_build = client.post(f"/api/documents/{doc_id}/dense-index")
        if dense_build.status_code != 200:
            # Real embedding backend unavailable: record, do not mock, do not crash.
            dense_build_errors.append(dense_build.json().get("error", {"raw": dense_build.text}))
        key_to_id[doc["doc_key"]] = doc_id

    questions = json.loads(
        (ROOT / "evaluation" / "datasets" / "questions" / "pilot_questions_v1.json").read_text(
            encoding="utf-8"
        )
    )["questions"]
    if split:
        questions = [q for q in questions if q.get("split") == split]
    answerable = [q for q in questions if q.get("answerability") != "unanswerable"]

    methods = ("bm25", "dense", "hybrid", "hybrid_rerank")
    endpoints = {
        "bm25": "/api/search",
        "dense": "/api/search/dense",
        "hybrid": "/api/search/hybrid",
        "hybrid_rerank": "/api/search/rerank",
    }
    method_scores: dict[str, dict[str, list[float]]] = {
        m: {f"recall@{k}": [] for k in K_LIST}
        | {f"precision@{k}": [] for k in K_LIST}
        | {f"mrr@{k}": [] for k in K_LIST}
        | {f"ndcg@{k}": [] for k in K_LIST}
        | {"latency_ms": []}
        for m in methods
    }
    per_query = []
    arm_errors: dict[str, dict] = {}

    for q in answerable:
        doc_ids = [key_to_id[k] for k in q["relevant_document_keys"] if k in key_to_id]
        relevant: set[str] = set()
        tokens = q.get("relevant_unique_tokens") or []
        for did in doc_ids:
            manifest = store.get_chunks(did)
            for ch in manifest.chunks:
                text = (ch.text or "").casefold()
                if any(tok.casefold() in text for tok in tokens if tok):
                    relevant.add(ch.chunk_id)

        row: dict = {
            "question_id": q["question_id"],
            "relevant_chunk_ids": sorted(relevant),
            "missing_relevant": len(relevant) == 0,
            "rankings": {},
            "metrics": {},
        }
        body = {
            "query": q["question_text"],
            "document_ids": doc_ids,
            "top_k": 10,
        }
        for m in methods:
            if m in arm_errors and m != "bm25" and arm_errors[m]["status"] in (503, 409):
                # Backend unavailable / index not built: do not keep hammering or score zeros.
                row["rankings"][m] = []
                row["metrics"][m] = {"blocked": arm_errors[m]["code"]}
                continue
            t0 = time.perf_counter()
            resp = client.post(endpoints[m], json=body)
            elapsed = (time.perf_counter() - t0) * 1000
            if resp.status_code != 200:
                err = resp.json().get("error", {}) if resp.headers.get(
                    "content-type", ""
                ).startswith("application/json") else {}
                arm_errors.setdefault(
                    m,
                    {
                        "status": resp.status_code,
                        "code": err.get("code", "http_error"),
                        "message": err.get("message", resp.text[:300]),
                    },
                )
                row["rankings"][m] = []
                row["metrics"][m] = {"error": resp.text}
                continue
            method_scores[m]["latency_ms"].append(elapsed)
            ranked = [h["chunk_id"] for h in resp.json().get("results", [])]
            row["rankings"][m] = ranked
            mets = {}
            for k in K_LIST:
                vals = {
                    f"recall@{k}": recall_at_k(relevant, ranked, k),
                    f"precision@{k}": precision_at_k(relevant, ranked, k),
                    f"mrr@{k}": mrr_at_k(relevant, ranked, k),
                    f"ndcg@{k}": ndcg_at_k(relevant, ranked, k),
                }
                mets.update(vals)
                for name, val in vals.items():
                    method_scores[m][name].append(val)
            row["metrics"][m] = mets
        per_query.append(row)

    summary = {}
    for m in methods:
        summary[m] = {}
        for metric, vals in method_scores[m].items():
            if not vals:  # arm blocked/errored for every query: report no numbers
                summary[m][metric] = {"mean": None, "ci95_low": None, "ci95_high": None, "n": 0}
                continue
            mean, lo, hi = bootstrap_ci_mean(vals, n_boot=500)
            summary[m][metric] = {
                "mean": round(mean, 4),
                "ci95_low": round(lo, 4),
                "ci95_high": round(hi, 4),
                "n": len(vals),
            }

    # Effective backends from live instances / runtime status (not env labels).
    from app.services.backend_status import system_report

    report = system_report(get_settings())
    infos = [i for i in report.backends if i.component in ("embedding", "reranker")]
    backend_mode = derive_backend_mode(infos)
    arm_info: dict[str, dict] = {}
    for m in methods:
        err = arm_errors.get(m)
        info = classify_arm(m, infos, ran_ok=err is None)
        if err is not None:
            info["blocked_reason"] = f"{err['code']}: {err['message']}"
        arm_info[m] = info
    full_summary = summary
    summary, diagnostic_summary, blocked_arms = split_summary(full_summary, arm_info)
    real_benchmark_eligible = all(a["placement"] == "benchmark" for a in arm_info.values())
    exp_id = f"track_b_pilot_{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}"
    config = build_experiment_config(
        experiment_id=exp_id,
        track="B",
        dataset_version="pilot_questions_v1",
        corpus_manifest_path=ROOT / "evaluation" / "datasets" / "corpus" / "corpus_manifest.json",
        questions_path=ROOT / "evaluation" / "datasets" / "questions" / "pilot_questions_v1.json",
        retrieval_config={"top_k": 10, "split": split},
        reranking_config={"enabled": True},
        backend_mode=backend_mode,
        notes=[
            "backend_mode is derived from live backend instances, not env labels.",
            "Mock-backed arms are in diagnostic_summary only (non-production).",
            "BM25 arm uses real rank-bm25 over the pilot corpus.",
            "Sample size small; CIs descriptive only.",
        ],
    )
    cfg_path = save_config(
        config, ROOT / "evaluation" / "results" / "raw" / f"{exp_id}_config.json"
    )
    payload = {
        "experiment_id": exp_id,
        "config_path": str(cfg_path.relative_to(ROOT)).replace("\\", "/"),
        "split": split,
        "n_questions_scored": len(answerable),
        "doc_key_to_id": key_to_id,
        "backend_mode": backend_mode,
        "backends": [i.model_dump() for i in report.backends],
        "arm_backends": arm_info,
        "real_benchmark_eligible": real_benchmark_eligible,
        "dense_index_build_errors": dense_build_errors,
        # Only arms whose required backends are all real (BM25 is lexical, no model).
        "summary": summary,
        # Mock-backed arms: non-production diagnostics, NOT quality evidence.
        "diagnostic_summary": diagnostic_summary,
        "blocked_arms": blocked_arms,
        "per_query": per_query,
        "statistical_limitations": (
            "n is small (pilot). Bootstrap CIs are descriptive; do not claim significance."
        ),
    }
    out = save_results(
        payload, ROOT / "evaluation" / "results" / "processed" / f"{exp_id}_summary.json"
    )
    # Stable pointer for reports (copy content, do not silently overwrite prior stamped files)
    pointer = ROOT / "evaluation" / "results" / "processed" / "track_b_latest.json"
    pointer.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved Track B results to {out}")
    return out


if __name__ == "__main__":
    run(split="test")
