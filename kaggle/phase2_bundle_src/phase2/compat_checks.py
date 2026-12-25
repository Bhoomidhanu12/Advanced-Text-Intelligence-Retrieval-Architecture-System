"""Transformers / Sentence-Transformers compatibility checks through the PROJECT classes (D6/D7).

Uses get_embedding_backend / get_reranker_backend / get_llm_generator (the pipeline's own
singletons). Every outcome is PASS/FAIL with captured warnings; nothing is assumed.
Runs only where the packages exist (Kaggle). Locally it reports BLOCKED, not PASS."""

from __future__ import annotations

import importlib.metadata as md
import math
import warnings
from typing import Any

import numpy as np

from phase2 import kaggle_adapter as ka


def _ver(pkg: str) -> str | None:
    try:
        return md.version(pkg)
    except md.PackageNotFoundError:
        return None


def run_compat(checks: "ka.Checks", settings) -> dict[str, Any]:
    from app.services.embeddings import get_embedding_backend
    from app.services.llm import get_llm_generator
    from app.services.reranker import get_reranker_backend

    report: dict[str, Any] = {
        "versions": {p: _ver(p) for p in ("torch", "transformers", "sentence-transformers", "huggingface-hub")},
        "expected": {"transformers": "5.20.2", "sentence-transformers": "5.7.0"},
        "warnings": {},
    }
    v = report["versions"]
    if v["transformers"] is None or v["sentence-transformers"] is None:
        for n in ("compat_embedding", "compat_reranker", "compat_llm_load", "compat_llm_json"):
            checks.blocked(n, "transformers / sentence-transformers not installed here")
        return report
    checks.ok("versions_match_expected", v["transformers"] == "5.20.2" and v["sentence-transformers"] == "5.7.0", v)

    # --- embeddings through SentenceTransformerBackend
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        emb = get_embedding_backend(settings)
        ok = emb.kind == "real"
        checks.ok("compat_embedding_kind_real", ok, {"kind": emb.kind, "model_id": emb.model_id})
        if ok:
            ka.reset_peak()
            vecs = emb.embed_documents(["alpha beta", "gamma delta", "epsilon zeta"])
            norms = np.linalg.norm(vecs, axis=1)
            checks.ok("compat_embedding_shape_384", vecs.shape == (3, 384), list(vecs.shape))
            checks.ok("compat_embedding_normalized_finite", bool(np.isfinite(vecs).all()) and bool(np.allclose(norms, 1, atol=1e-3)), norms.tolist())
    report["warnings"]["embedding"] = sorted({f"{x.category.__name__}: {str(x.message)[:160]}" for x in w})

    # --- cross-encoder through CrossEncoderBackend
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        ce = get_reranker_backend(settings)
        ok = ce.kind == "real"
        checks.ok("compat_reranker_kind_real", ok, {"kind": ce.kind, "model_id": ce.model_id})
        if ok:
            sc = ce.score_pairs([("what is bm25", "BM25 is a ranking function"), ("what is bm25", "bananas are yellow")] * 2)
            checks.ok("compat_reranker_scores_finite", len(sc) == 4 and all(math.isfinite(x) for x in sc), sc)
            checks.ok("compat_reranker_orders_relevant_first", sc[0] > sc[1], sc[:2])
    report["warnings"]["reranker"] = sorted({f"{x.category.__name__}: {str(x.message)[:160]}" for x in w})

    # --- Qwen through HuggingFaceLLMGenerator (D6: torch_dtype under transformers 5.x)
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        try:
            llm = get_llm_generator(settings)
            checks.ok("compat_llm_load_real", llm.kind == "real", {"kind": llm.kind, "model_id": llm.model_id, "device": getattr(llm, "device", None)})
        except Exception as exc:  # noqa: BLE001
            checks.ok("compat_llm_load_real", False, f"{type(exc).__name__}: {exc}")
            llm = None
    report["warnings"]["llm_load"] = sorted({f"{x.category.__name__}: {str(x.message)[:160]}" for x in w})
    report["torch_dtype_deprecation_seen"] = any("torch_dtype" in str(x.message) for x in w)
    if llm is not None and llm.kind == "real":
        from app.models.evidence import EvidenceRecord, EvidenceValidationStatus
        from app.services.ids import text_hash

        text = "The BM25 function ranks documents by term frequency and inverse document frequency."
        ev = EvidenceRecord(evidence_id="compat_ev_1", document_id="compat_doc", chunk_id="compat_chunk",
                            source_text=text, text_hash=text_hash(text),
                            validation_status=EvidenceValidationStatus.valid,
                            physical_page_indices=[0], page_labels=["1"], section_path="Compat")
        try:
            raw, ms = ka.timed(llm.generate_json, "What does BM25 do?", [ev])
            checks.ok("compat_llm_json_parsed", isinstance(raw, dict) and "status" in raw, {"keys": sorted(raw)[:6], "ms": round(ms)})
        except Exception as exc:  # noqa: BLE001  (llm_malformed_response etc. is a FINDING, not hidden)
            checks.ok("compat_llm_json_parsed", False, f"{getattr(exc, 'code', type(exc).__name__)}: {exc}")
        report["llm_gpu"] = ka.gpu_snapshot()
    return report
