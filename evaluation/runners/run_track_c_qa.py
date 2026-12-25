"""Track C: M9 vs M10 comparison on the same pilot questions.

Default CI/local without torch uses LLM_BACKEND=mock — results are labelled
mock_not_hf. Actual Qwen inference requires optional deps and is recorded as
incomplete when unavailable.
"""

from __future__ import annotations

import json
import os
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from evaluation.metrics.qa import abstention_precision_recall  # noqa: E402
from evaluation.runners.backend_labels import backend_mode as derive_backend_mode  # noqa: E402
from evaluation.runners.build_pilot_corpus import build as build_corpus  # noqa: E402
from evaluation.runners.experiment_config import (  # noqa: E402
    build_experiment_config,
    package_versions,
    save_config,
    save_results,
)


def _ensure_env(data_dir: Path) -> None:
    os.environ["DATA_DIR"] = str(data_dir)
    os.environ.setdefault("EMBEDDING_BACKEND", "mock")
    os.environ.setdefault("EMBEDDING_DIMENSION", "32")
    os.environ.setdefault("RERANKER_BACKEND", "mock")
    os.environ.setdefault("LLM_BACKEND", os.environ.get("LLM_BACKEND", "mock"))
    os.environ.setdefault("APP_ENV", "development")
    os.environ.setdefault("AGENT_ENABLED", "true")
    from app.config import get_settings
    from app.services.embeddings import reset_embedding_backend
    from app.services.llm import reset_llm_generator
    from app.services.reranker import reset_reranker_backend

    get_settings.cache_clear()
    reset_embedding_backend()
    reset_reranker_backend()
    reset_llm_generator()


def _is_abstain(status: str) -> bool:
    return status in {
        "insufficient_evidence",
        "conflicting_evidence",
        "execution_limit_reached",
        "verification_failed",
        "generation_error",
    }


def run(*, split: str | None = "test") -> Path:
    corpus_manifest = build_corpus()
    data_dir = ROOT / "evaluation" / "results" / "raw" / f"track_c_workdir_{uuid.uuid4().hex[:8]}"
    data_dir.mkdir(parents=True, exist_ok=True)
    _ensure_env(data_dir)

    versions = package_versions()
    hf_available = versions.get("torch") not in (None, "not_installed") and versions.get(
        "transformers"
    ) not in (None, "not_installed")
    backend = os.environ.get("LLM_BACKEND", "mock")
    if backend != "mock" and not hf_available:
        backend = "mock"
        os.environ["LLM_BACKEND"] = "mock"

    from fastapi.testclient import TestClient

    from app.main import create_app

    client = TestClient(create_app())
    key_to_id: dict[str, str] = {}
    for doc in corpus_manifest["documents"]:
        pdf = ROOT / "evaluation" / "datasets" / "corpus" / doc["relative_path"]
        up = client.post(
            "/api/documents",
            files={"file": (doc["filename"], pdf.read_bytes(), "application/pdf")},
        )
        assert up.status_code == 201, up.text
        doc_id = up.json()["document_id"]
        assert client.post(f"/api/documents/{doc_id}/parse").status_code == 200
        assert client.post(f"/api/documents/{doc_id}/chunks").status_code == 200
        assert client.post(f"/api/documents/{doc_id}/dense-index").status_code == 200
        key_to_id[doc["doc_key"]] = doc_id

    questions = json.loads(
        (ROOT / "evaluation" / "datasets" / "questions" / "pilot_questions_v1.json").read_text(
            encoding="utf-8"
        )
    )["questions"]
    if split:
        questions = [q for q in questions if q.get("split") == split]

    per_query = []
    gold_abstain = []
    m9_abstain = []
    m10_abstain = []
    m9_lat = []
    m10_lat = []
    m10_actions = []
    m10_iters = []

    for q in questions:
        doc_ids = [key_to_id[k] for k in q["relevant_document_keys"] if k in key_to_id]
        should_abstain = q["answerability"] in ("unanswerable", "conflicting")
        gold_abstain.append(should_abstain)

        body = {
            "query": q["question_text"],
            "document_ids": doc_ids,
            "retrieval_mode": "hybrid",
            "evidence_top_k": 5,
            "candidate_top_k": 20,
        }
        t0 = time.perf_counter()
        r9 = client.post("/api/qa/answer", json=body)
        m9_ms = (time.perf_counter() - t0) * 1000
        m9_lat.append(m9_ms)
        m9 = r9.json() if r9.status_code == 200 else {"status": "generation_error", "error": r9.text}
        m9_abstain.append(_is_abstain(str(m9.get("status", ""))))

        body10 = {**body, "max_iterations": 2, "max_subquestions": 4}
        t0 = time.perf_counter()
        r10 = client.post("/api/qa/agentic", json=body10)
        m10_ms = (time.perf_counter() - t0) * 1000
        m10_lat.append(m10_ms)
        m10 = r10.json() if r10.status_code == 200 else {"status": "generation_error", "error": r10.text}
        m10_abstain.append(_is_abstain(str(m10.get("status", ""))))
        m10_actions.append(int(m10.get("retrieval_action_count") or 0))
        m10_iters.append(int(m10.get("iteration_count") or 0))

        per_query.append(
            {
                "question_id": q["question_id"],
                "category": q["question_category"],
                "answerability": q["answerability"],
                "m9": {
                    "status": m9.get("status"),
                    "latency_ms": round(m9_ms, 3),
                    "citation_count": len(m9.get("citations") or []),
                    "claim_count": len(m9.get("claims") or []),
                },
                "m10": {
                    "status": m10.get("status"),
                    "latency_ms": round(m10_ms, 3),
                    "citation_count": len(m10.get("citations") or []),
                    "claim_count": len(m10.get("claims") or []),
                    "retrieval_action_count": m10.get("retrieval_action_count"),
                    "iteration_count": m10.get("iteration_count"),
                    "stopping_reason": m10.get("stopping_reason"),
                },
                "latency_delta_ms": round(m10_ms - m9_ms, 3),
            }
        )

    ab9 = abstention_precision_recall(
        gold_should_abstain=gold_abstain, predicted_abstain=m9_abstain
    )
    ab10 = abstention_precision_recall(
        gold_should_abstain=gold_abstain, predicted_abstain=m10_abstain
    )

    # Effective backends from live instances (not the requested env label).
    from app.config import get_settings
    from app.services.backend_status import system_report

    report = system_report(get_settings())
    llm_info = next(i for i in report.backends if i.component == "llm")
    effective_mode = derive_backend_mode(report.backends, ("embedding", "reranker", "llm"))
    hf_really_ran = llm_info.kind == "real" and llm_info.inference_succeeded is True
    exp_id = f"track_c_pilot_{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}"
    config = build_experiment_config(
        experiment_id=exp_id,
        track="C",
        dataset_version="pilot_questions_v1",
        corpus_manifest_path=ROOT / "evaluation" / "datasets" / "corpus" / "corpus_manifest.json",
        questions_path=ROOT / "evaluation" / "datasets" / "questions" / "pilot_questions_v1.json",
        model_id=llm_info.model_id,
        generation_params={"backend": llm_info.backend, "kind": llm_info.kind},
        agent_budgets={"max_iterations": 2},
        backend_mode=effective_mode,
        notes=[
            "Semantic answer correctness requires human review; this run records statuses/latency.",
            "structural_overlap_v1 is not NLI.",
            "HF inference incomplete if torch/transformers missing.",
        ],
    )
    cfg_path = save_config(
        config, ROOT / "evaluation" / "results" / "raw" / f"{exp_id}_config.json"
    )
    payload = {
        "experiment_id": exp_id,
        "config_path": str(cfg_path.relative_to(ROOT)).replace("\\", "/"),
        "llm_backend": llm_info.backend,
        "llm_backend_kind": llm_info.kind,
        "llm_model_id": llm_info.model_id,
        "backend_mode": effective_mode,
        "backends": [i.model_dump() for i in report.backends],
        "real_benchmark_eligible": all(i.kind == "real" for i in report.backends),
        "hf_available": hf_available,
        "hf_inference_status": "completed" if hf_really_ran else "not_run_mock_only"
        if llm_info.kind == "mock"
        else "not_confirmed",
        "n_questions": len(questions),
        "m9_abstention": ab9,
        "m10_abstention": ab10,
        "m9_latency_ms": {
            "mean": sum(m9_lat) / max(1, len(m9_lat)),
            "n": len(m9_lat),
        },
        "m10_latency_ms": {
            "mean": sum(m10_lat) / max(1, len(m10_lat)),
            "n": len(m10_lat),
        },
        "m10_retrieval_actions_mean": sum(m10_actions) / max(1, len(m10_actions)),
        "m10_iterations_mean": sum(m10_iters) / max(1, len(m10_iters)),
        "per_query": per_query,
        "human_correctness_review": "pending — not auto-judged",
        "statistical_limitations": "Pilot n small; no significance claims.",
    }
    out = save_results(
        payload, ROOT / "evaluation" / "results" / "processed" / f"{exp_id}_summary.json"
    )
    (ROOT / "evaluation" / "results" / "processed" / "track_c_latest.json").write_text(
        json.dumps(payload, indent=2), encoding="utf-8"
    )
    print(f"Saved Track C results to {out}")
    return out


if __name__ == "__main__":
    run(split="test")
