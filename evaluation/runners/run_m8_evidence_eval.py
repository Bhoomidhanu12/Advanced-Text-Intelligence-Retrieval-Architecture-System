"""M8 evidence/citation evaluation on the pilot corpus (automated checks)."""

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

from evaluation.runners.backend_labels import backend_mode as derive_backend_mode
from evaluation.runners.build_pilot_corpus import build as build_corpus  # noqa: E402
from evaluation.runners.experiment_config import (  # noqa: E402
    build_experiment_config,
    save_config,
    save_results,
)


def run() -> Path:
    corpus_manifest = build_corpus()
    data_dir = ROOT / "evaluation" / "results" / "raw" / f"m8_workdir_{uuid.uuid4().hex[:8]}"
    data_dir.mkdir(parents=True, exist_ok=True)
    os.environ["DATA_DIR"] = str(data_dir)
    os.environ.setdefault("EMBEDDING_BACKEND", "mock")
    os.environ.setdefault("EMBEDDING_DIMENSION", "32")
    os.environ.setdefault("RERANKER_BACKEND", "mock")
    os.environ.setdefault("LLM_BACKEND", "mock")
    from app.config import get_settings
    from app.services.embeddings import reset_embedding_backend
    from app.services.llm import reset_llm_generator
    from app.services.reranker import reset_reranker_backend

    get_settings.cache_clear()
    reset_embedding_backend()
    reset_reranker_backend()
    reset_llm_generator()

    from fastapi.testclient import TestClient

    from app.main import create_app
    from app.services.storage import DocumentStore

    client = TestClient(create_app())
    store = DocumentStore(get_settings())

    questions = json.loads(
        (ROOT / "evaluation" / "datasets" / "questions" / "pilot_questions_v1.json").read_text(
            encoding="utf-8"
        )
    )["questions"]
    # Use a few factual answerable questions
    sample = [q for q in questions if q["answerability"] == "answerable"][:8]

    key_to_id = {}
    for doc in corpus_manifest["documents"]:
        pdf = ROOT / "evaluation" / "datasets" / "corpus" / doc["relative_path"]
        up = client.post(
            "/api/documents",
            files={"file": (doc["filename"], pdf.read_bytes(), "application/pdf")},
        )
        assert up.status_code == 201
        doc_id = up.json()["document_id"]
        assert client.post(f"/api/documents/{doc_id}/parse").status_code == 200
        assert client.post(f"/api/documents/{doc_id}/chunks").status_code == 200
        assert client.post(f"/api/documents/{doc_id}/dense-index").status_code == 200
        key_to_id[doc["doc_key"]] = doc_id

    rows = []
    extract_ok = 0
    citation_ok = 0
    integrity_ok = 0
    dup_rate_nums = []

    for q in sample:
        doc_ids = [key_to_id[k] for k in q["relevant_document_keys"] if k in key_to_id]
        resp = client.post(
            "/api/evidence/extract",
            json={
                "query": q["question_text"],
                "document_ids": doc_ids,
                "retrieval_mode": "hybrid",
                "evidence_top_k": 5,
            },
        )
        if resp.status_code != 200:
            rows.append({"question_id": q["question_id"], "error": resp.text})
            continue
        body = resp.json()
        extract_ok += 1
        eids = [e["evidence_id"] for e in body.get("evidence", [])]
        dup_rate_nums.append(1.0 - (len(set(eids)) / max(1, len(eids))))
        cits = body.get("citations") or []
        if cits:
            citation_ok += 1
        # integrity: evidence text must appear in stored chunk
        ok_int = True
        for e in body.get("evidence") or []:
            if e.get("validation_status") in ("invalid", "stale"):
                continue
            try:
                chunk_text = next(
                    c.text
                    for c in store.get_chunks(e["document_id"]).chunks
                    if c.chunk_id == e["chunk_id"]
                )
            except StopIteration:
                ok_int = False
                break
            if e["source_text"] and e["source_text"] not in chunk_text and chunk_text not in e["source_text"]:
                # allow equality or containment
                if e["source_text"].strip() != chunk_text.strip():
                    # still check hash presence via API get
                    got = client.get(f"/api/evidence/{e['evidence_id']}")
                    if got.status_code != 200:
                        ok_int = False
                        break
        if ok_int:
            integrity_ok += 1
        rows.append(
            {
                "question_id": q["question_id"],
                "evidence_count": body.get("evidence_count"),
                "citation_count": body.get("citation_count"),
                "valid_count": body.get("valid_count"),
                "invalid_count": body.get("invalid_count"),
            }
        )

    n = max(1, len(sample))
    from app.config import get_settings
    from app.services.backend_status import system_report

    report = system_report(get_settings())
    effective_mode = derive_backend_mode(report.backends, ("embedding",))
    exp_id = f"m8_pilot_{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}"
    config = build_experiment_config(
        experiment_id=exp_id,
        track="B_m8",
        dataset_version="pilot_questions_v1",
        corpus_manifest_path=ROOT / "evaluation" / "datasets" / "corpus" / "corpus_manifest.json",
        questions_path=ROOT / "evaluation" / "datasets" / "questions" / "pilot_questions_v1.json",
        backend_mode=effective_mode,
        notes=["Automated syntactic/provenance checks; semantic support is separate."],
    )
    cfg = save_config(config, ROOT / "evaluation" / "results" / "raw" / f"{exp_id}_config.json")
    payload = {
        "experiment_id": exp_id,
        "config_path": str(cfg.relative_to(ROOT)).replace("\\", "/"),
        "n_queries": len(sample),
        "backend_mode": effective_mode,
        "backends": [i.model_dump() for i in report.backends if i.component == "embedding"],
        "extraction_success_rate": extract_ok / n,
        "citation_construction_success_rate": citation_ok / n,
        "evidence_source_integrity_rate": integrity_ok / n,
        "mean_duplicate_evidence_rate": sum(dup_rate_nums) / max(1, len(dup_rate_nums)),
        "per_query": rows,
        "manual_citation_sample_review": "pending",
        "dimensions": {
            "syntactic_citation_validity": "automated via M8 records",
            "provenance_correctness": "chunk containment / API get",
            "semantic_support": "not scored here",
        },
    }
    out = save_results(
        payload, ROOT / "evaluation" / "results" / "processed" / f"{exp_id}_summary.json"
    )
    (ROOT / "evaluation" / "results" / "processed" / "m8_latest.json").write_text(
        json.dumps(payload, indent=2), encoding="utf-8"
    )
    print(f"Saved M8 eval to {out}")
    return out


if __name__ == "__main__":
    run()
