"""Honest backends: real mode never silently becomes mock; effective status is reported.

All tests run offline: no model download, no GPU. A fake ``sentence_transformers``
module is used ONLY to exercise the real-backend code path (class selection, load-error
wrapping, kind reporting); its vectors are not claimed to be model inference.
"""

from __future__ import annotations

import importlib.machinery
import sys
import types
from pathlib import Path

import numpy as np
import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.errors import AppError
from app.models.backend import BackendInfo

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


# --------------------------------------------------------------------------- helpers


def _prepare(client: TestClient, text: str = "The author explains the central argument.") -> str:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    doc.set_toc([[1, "Sec1", 1]])
    data = doc.tobytes()
    doc.close()
    up = client.post("/api/documents", files={"file": ("a.pdf", data, "application/pdf")})
    assert up.status_code == 201
    doc_id = up.json()["document_id"]
    assert client.post(f"/api/documents/{doc_id}/parse").status_code == 200
    assert client.post(f"/api/documents/{doc_id}/chunks").status_code == 200
    assert client.post(f"/api/documents/{doc_id}/index").status_code == 200
    return doc_id


def _reset_backends() -> None:
    from app.services.embeddings import reset_embedding_backend
    from app.services.llm import reset_llm_generator
    from app.services.reranker import reset_reranker_backend

    get_settings.cache_clear()
    reset_embedding_backend()
    reset_reranker_backend()
    reset_llm_generator()


def _go_real_but_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Request the real embedding backend while sentence-transformers is not importable."""
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    monkeypatch.setenv("EMBEDDING_BACKEND", "sentence_transformers")
    monkeypatch.setenv("EMBEDDING_DIMENSION", "384")
    _reset_backends()


def _fake_st_module(*, fail_with: Exception | None = None, dim: int = 384) -> types.ModuleType:
    mod = types.ModuleType("sentence_transformers")
    mod.__spec__ = importlib.machinery.ModuleSpec("sentence_transformers", None)  # findable

    class SentenceTransformer:  # noqa: D401 - test double for the real class
        def __init__(self, model_id: str, **kwargs: object) -> None:
            if fail_with is not None:
                raise fail_with
            self.model_id = model_id

        def get_sentence_embedding_dimension(self) -> int:
            return dim

        def encode(self, texts: list[str], **_: object) -> np.ndarray:
            out = np.zeros((len(texts), dim), dtype=np.float32)
            out[:, 0] = 1.0
            return out

    mod.SentenceTransformer = SentenceTransformer  # type: ignore[attr-defined]
    return mod


# --------------------------------------------------------------------------- Task 1


def test_real_mode_never_falls_back_to_mock(settings: Settings, monkeypatch) -> None:
    from app.services.embeddings import (
        MockEmbeddingBackend,
        UnavailableEmbeddingBackend,
        get_embedding_backend,
    )

    _go_real_but_missing(monkeypatch)
    backend = get_embedding_backend(get_settings())
    assert not isinstance(backend, MockEmbeddingBackend)
    assert isinstance(backend, UnavailableEmbeddingBackend)
    assert backend.kind == "unavailable"
    assert not backend.model_id.startswith("mock/")
    with pytest.raises(AppError) as exc:
        backend.embed_query("anything")
    assert exc.value.code == "embedding_backend_unavailable"
    assert exc.value.status_code == 503
    with pytest.raises(AppError):
        backend.embed_documents(["a", "b"])


def test_mock_mode_is_explicit_and_identified(settings: Settings) -> None:
    from app.services.embeddings import get_embedding_backend

    backend = get_embedding_backend(settings)
    assert backend.kind == "mock"
    assert backend.backend_name == "mock"
    assert backend.model_id.startswith("mock/")


def test_default_config_is_real_not_mock(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """With no EMBEDDING_BACKEND override the default requests the real backend."""
    monkeypatch.delenv("EMBEDDING_BACKEND", raising=False)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "d"))
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    _reset_backends()
    from app.services.embeddings import get_embedding_backend

    backend = get_embedding_backend(get_settings())
    assert backend.kind == "unavailable"  # never a silent mock
    _reset_backends()


def test_model_load_failure_is_wrapped_and_not_mocked(settings, monkeypatch) -> None:
    from app.services.embeddings import get_embedding_backend

    monkeypatch.setitem(
        sys.modules, "sentence_transformers", _fake_st_module(fail_with=OSError("no such model"))
    )
    monkeypatch.setenv("EMBEDDING_BACKEND", "sentence_transformers")
    _reset_backends()
    backend = get_embedding_backend(get_settings())
    assert backend.kind == "unavailable"
    assert backend.load_error_code == "embedding_model_load_failed"
    assert "no such model" in backend.load_error
    with pytest.raises(AppError) as exc:
        backend.ensure_available()
    assert exc.value.code == "embedding_model_load_failed"
    assert exc.value.status_code == 503


def test_unavailable_is_not_cached_so_recovery_works(settings, monkeypatch) -> None:
    from app.services.embeddings import get_embedding_backend, peek_embedding_backend

    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    monkeypatch.setenv("EMBEDDING_BACKEND", "sentence_transformers")
    _reset_backends()
    s = get_settings()
    assert get_embedding_backend(s).kind == "unavailable"
    assert peek_embedding_backend(s) is None  # not cached
    # "install" the package: next call succeeds without a process restart
    monkeypatch.setitem(sys.modules, "sentence_transformers", _fake_st_module())
    assert get_embedding_backend(s).kind == "real"


def test_real_path_reports_real_kind_with_configured_model(settings, monkeypatch) -> None:
    from app.services.embeddings import get_embedding_backend

    monkeypatch.setitem(sys.modules, "sentence_transformers", _fake_st_module())
    monkeypatch.setenv("EMBEDDING_BACKEND", "sentence_transformers")
    _reset_backends()
    s = get_settings()
    backend = get_embedding_backend(s)
    assert backend.kind == "real"
    assert backend.backend_name == "sentence_transformers"
    assert backend.model_id == s.embedding_model_id
    assert not backend.model_id.startswith("mock/")


def test_dense_build_and_search_fail_loudly_when_real_unavailable(
    client: TestClient, monkeypatch
) -> None:
    doc_id = _prepare(client)
    _go_real_but_missing(monkeypatch)
    build = client.post(f"/api/documents/{doc_id}/dense-index?force=true")
    assert build.status_code == 503, build.text
    assert build.json()["error"]["code"] == "embedding_backend_unavailable"
    search = client.post("/api/search/dense", json={"query": "central argument"})
    assert search.status_code == 503, search.text
    assert search.json()["error"]["code"] == "embedding_backend_unavailable"


def test_hybrid_never_serves_mock_vectors_under_real_config(client, monkeypatch) -> None:
    doc_id = _prepare(client)
    assert client.post(f"/api/documents/{doc_id}/dense-index").status_code == 200  # mock index
    _go_real_but_missing(monkeypatch)
    resp = client.post(
        "/api/search/hybrid", json={"query": "central argument", "document_ids": [doc_id]}
    )
    assert resp.status_code in (409, 503), resp.text  # stale mock index or unavailable
    assert resp.status_code != 200


def test_registry_operations_survive_unavailable_backend(client, monkeypatch) -> None:
    """Delete/invalidation must not need a working embedding model."""
    doc_id = _prepare(client)
    assert client.post(f"/api/documents/{doc_id}/dense-index").status_code == 200
    _go_real_but_missing(monkeypatch)
    status = client.get(f"/api/documents/{doc_id}/dense-index")
    assert status.status_code == 200
    assert status.json()["stale"] is True  # mock-built index is not valid for the real model
    deleted = client.delete(f"/api/documents/{doc_id}/dense-index")
    assert deleted.status_code in (200, 204)


def test_rechunk_with_unavailable_backend_does_not_rebuild_with_mock(client, monkeypatch) -> None:
    doc_id = _prepare(client)
    assert client.post(f"/api/documents/{doc_id}/dense-index").status_code == 200
    _go_real_but_missing(monkeypatch)
    # Re-chunking refreshes a dense index "if present"; it must not crash or fake vectors.
    assert client.post(f"/api/documents/{doc_id}/chunks").status_code == 200
    from app.services.dense_index import DenseIndexService

    art = DenseIndexService(get_settings()).get_document_index(doc_id)
    assert art is None or art.embedding_model_id.startswith("mock/")  # never relabelled as real


# --------------------------------------------------------------------------- production guards


def test_mock_embedding_forbidden_in_production(settings, monkeypatch) -> None:
    from app.services.embeddings import get_embedding_backend

    monkeypatch.setenv("APP_ENV", "production")
    _reset_backends()
    with pytest.raises(AppError) as exc:
        get_embedding_backend(get_settings())
    assert exc.value.code == "mock_embedding_forbidden"
    assert exc.value.status_code == 403
    monkeypatch.setenv("EMBEDDING_ALLOW_MOCK_IN_PRODUCTION", "true")
    _reset_backends()
    assert get_embedding_backend(get_settings()).kind == "mock"


def test_mock_reranker_forbidden_in_production(settings, monkeypatch) -> None:
    from app.services.reranker import get_reranker_backend

    monkeypatch.setenv("APP_ENV", "production")
    _reset_backends()
    with pytest.raises(AppError) as exc:
        get_reranker_backend(get_settings())
    assert exc.value.code == "mock_reranker_forbidden"
    monkeypatch.setenv("RERANKER_ALLOW_MOCK_IN_PRODUCTION", "true")
    _reset_backends()
    assert get_reranker_backend(get_settings()).kind == "mock"


# --------------------------------------------------------------------------- Task 2


def test_system_backends_reports_mock_kinds(client: TestClient) -> None:
    body = client.get("/api/system/backends").json()
    by = {b["component"]: b for b in body["backends"]}
    assert set(by) == {"embedding", "reranker", "llm"}
    assert all(b["kind"] == "mock" for b in by.values())
    assert body["any_mock"] is True and body["all_real"] is False
    assert by["embedding"]["model_id"].startswith("mock/")
    assert by["embedding"]["configured_backend"] == "mock"
    assert body["mode"] == "bm25=real;dense=mock;rerank=mock;llm=mock"


def test_system_backends_reports_unavailable_without_loading(client, monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    monkeypatch.setitem(sys.modules, "transformers", None)
    monkeypatch.setenv("EMBEDDING_BACKEND", "sentence_transformers")
    monkeypatch.setenv("RERANKER_BACKEND", "cross_encoder")
    monkeypatch.setenv("LLM_BACKEND", "huggingface")
    _reset_backends()
    body = client.get("/api/system/backends").json()
    by = {b["component"]: b for b in body["backends"]}
    for comp in ("embedding", "reranker", "llm"):
        assert by[comp]["kind"] == "unavailable", by[comp]
        assert by[comp]["model_loaded"] is False
        assert by[comp]["error_code"]
        assert by[comp]["error"]
        assert by[comp]["identity_source"] == "configuration"
    assert body["any_unavailable"] is True
    assert "mock" not in body["mode"]
    assert body["mode"].count("unavailable") == 3


def test_llm_and_reranker_load_failures_are_visible_on_status(client, monkeypatch) -> None:
    from app.services.llm import HuggingFaceLLMGenerator, get_llm_generator
    from app.services.reranker import CrossEncoderBackend, get_reranker_backend

    def _llm_boom(self, _settings):  # noqa: ANN001
        raise AppError("llm_load_failed", "missing qwen weights", status_code=503)

    def _rerank_boom(self, _settings):  # noqa: ANN001
        raise AppError("reranker_load_failed", "missing cross encoder", status_code=503)

    monkeypatch.setenv("LLM_BACKEND", "huggingface")
    monkeypatch.setenv("RERANKER_BACKEND", "cross_encoder")
    monkeypatch.setattr(HuggingFaceLLMGenerator, "__init__", _llm_boom)
    monkeypatch.setattr(CrossEncoderBackend, "__init__", _rerank_boom)
    _reset_backends()
    s = get_settings()
    with pytest.raises(AppError) as llm_exc:
        get_llm_generator(s)
    assert llm_exc.value.code == "llm_load_failed"
    with pytest.raises(AppError) as rr_exc:
        get_reranker_backend(s)
    assert rr_exc.value.code == "reranker_load_failed"

    body = client.get("/api/system/backends").json()
    by = {b["component"]: b for b in body["backends"]}
    assert by["llm"]["kind"] == "unavailable"
    assert by["llm"]["error_code"] == "llm_load_failed"
    assert "missing qwen weights" in by["llm"]["error"]
    assert by["reranker"]["kind"] == "unavailable"
    assert by["reranker"]["error_code"] == "reranker_load_failed"
    qa = client.get("/api/qa/model").json()
    assert qa["backend_kind"] == "unavailable"
    assert qa["model_state"] == "unavailable"
    assert "missing qwen weights" in (qa["backend_error"] or "")
    assert by["llm"]["backend"] != "mock"
    assert by["reranker"]["backend"] != "mock"


def test_system_backends_not_loaded_real_is_not_claimed_loaded(client, monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "sentence_transformers", _fake_st_module())
    monkeypatch.setenv("EMBEDDING_BACKEND", "sentence_transformers")
    _reset_backends()
    emb = {b["component"]: b for b in client.get("/api/system/backends").json()["backends"]}[
        "embedding"
    ]
    assert emb["kind"] == "real"
    assert emb["state"] == "not_loaded"
    assert emb["model_loaded"] is False
    assert emb["inference_succeeded"] is None


def test_inference_success_is_tracked_from_runtime(client: TestClient) -> None:
    doc_id = _prepare(client)
    assert client.post(f"/api/documents/{doc_id}/dense-index").status_code == 200
    before = {b["component"]: b for b in client.get("/api/system/backends").json()["backends"]}
    assert before["embedding"]["inference_succeeded"] is True  # document embedding ran
    assert before["embedding"]["model_loaded"] is True
    assert before["embedding"]["identity_source"] == "instance"
    assert before["reranker"]["inference_succeeded"] is None  # never invoked
    r = client.post("/api/search/dense", json={"query": "central", "document_ids": [doc_id]})
    assert r.status_code == 200
    emb = r.json()["backends"][0]
    assert emb["component"] == "embedding" and emb["kind"] == "mock"
    assert emb["inference_calls"] >= 2 and emb["inference_succeeded"] is True


def test_dense_stats_reports_effective_not_configured(client, monkeypatch) -> None:
    mock_stats = client.get("/api/dense-index/stats").json()
    assert mock_stats["embedding_backend"] == "mock"
    assert mock_stats["backend_kind"] == "mock"
    assert mock_stats["embedding_model_id"].startswith("mock/")

    _go_real_but_missing(monkeypatch)
    stats = client.get("/api/dense-index/stats").json()
    assert stats["configured_embedding_backend"] == "sentence_transformers"
    assert stats["embedding_backend"] == "unavailable"  # NOT the configured label
    assert stats["backend_kind"] == "unavailable"
    assert stats["backend_error"]
    assert not stats["embedding_model_id"].startswith("mock/")


def test_health_lists_backend_kinds(client: TestClient) -> None:
    body = client.get("/api/health").json()
    assert body["backend_kinds"] == {"embedding": "mock", "reranker": "mock", "llm": "mock"}


def test_hybrid_and_rerank_responses_carry_effective_backends(client: TestClient) -> None:
    doc_id = _prepare(client)
    assert client.post(f"/api/documents/{doc_id}/dense-index").status_code == 200
    h = client.post("/api/search/hybrid", json={"query": "central argument", "document_ids": [doc_id]})
    assert h.status_code == 200, h.text
    assert [b["component"] for b in h.json()["backends"]] == ["embedding"]
    r = client.post("/api/search/rerank", json={"query": "central argument", "document_ids": [doc_id]})
    assert r.status_code == 200, r.text
    by = {b["component"]: b for b in r.json()["backends"]}
    assert by["embedding"]["kind"] == "mock" and by["reranker"]["kind"] == "mock"
    assert by["reranker"]["inference_succeeded"] is True
    assert by["reranker"]["model_id"].startswith("mock/")


def test_qa_model_status_reports_effective_identity(client: TestClient) -> None:
    body = client.get("/api/qa/model").json()
    assert body["backend"] == "mock"  # existing field unchanged
    assert body["backend_kind"] == "mock"
    assert body["effective_model_id"].startswith("mock/")
    assert body["model_state"] in ("not_loaded", "loaded")


def test_qa_no_evidence_path_does_not_claim_an_llm_ran(client: TestClient) -> None:
    doc_id = _prepare(client, "zebra quokka narwhal")
    assert client.post(f"/api/documents/{doc_id}/dense-index").status_code == 200
    r = client.post(
        "/api/qa/answer",
        json={
            "query": "central argument",
            "document_ids": [doc_id],
            "retrieval_mode": "hybrid",
            "section_path_contains": "no-such-section-xyz",
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["metadata"]["reason"] == "no_usable_evidence"
    assert body["metadata"]["llm_invoked"] is False
    assert "llm" not in [b["component"] for b in body["backends"]]


# --------------------------------------------------------------------------- Task 3 (runner labels)


def _info(component: str, kind: str, model: str = "m", rev: str | None = None) -> BackendInfo:
    return BackendInfo(
        component=component,  # type: ignore[arg-type]
        kind=kind,  # type: ignore[arg-type]
        state="unavailable" if kind == "unavailable" else "loaded",
        backend="x",
        configured_backend="x",
        model_id=model,
        configured_model_id=model,
        model_revision=rev,
    )


def test_runner_labels_derive_from_instances_not_env(monkeypatch) -> None:
    from evaluation.runners.backend_labels import backend_mode

    # Env says mock, but the live instances are real: the label must follow the instances.
    monkeypatch.setenv("EMBEDDING_BACKEND", "mock")
    monkeypatch.setenv("RERANKER_BACKEND", "mock")
    infos = [
        _info("embedding", "real", "sentence-transformers/all-MiniLM-L6-v2", "abc"),
        _info("reranker", "real", "cross-encoder/ms-marco-MiniLM-L-6-v2"),
    ]
    label = backend_mode(infos)
    assert label == (
        "bm25=real;dense=st:sentence-transformers/all-MiniLM-L6-v2@abc;"
        "rerank=ce:cross-encoder/ms-marco-MiniLM-L-6-v2@unpinned"
    )
    # ...and the reverse: env says real, instance is unavailable
    monkeypatch.setenv("EMBEDDING_BACKEND", "sentence_transformers")
    assert "dense=unavailable" in backend_mode([_info("embedding", "unavailable"), infos[1]])


def test_mock_arms_cannot_enter_real_benchmark_summary() -> None:
    from evaluation.runners.backend_labels import classify_arm, split_summary

    infos = [_info("embedding", "mock"), _info("reranker", "mock")]
    arm_info = {a: classify_arm(a, infos) for a in ("bm25", "dense", "hybrid", "hybrid_rerank")}
    summary = {a: {"mrr@10": {"mean": 0.9}} for a in arm_info}
    bench, diag, blocked = split_summary(summary, arm_info)
    assert set(bench) == {"bm25"}  # lexical, no model
    assert set(diag) == {"dense", "hybrid", "hybrid_rerank"}
    assert not blocked
    assert arm_info["hybrid"]["note"].startswith("mock, non-production")
    assert arm_info["hybrid"]["component_kinds"] == {"embedding": "mock"}


def test_unavailable_arms_are_blocked_and_real_arms_are_benchmark() -> None:
    from evaluation.runners.backend_labels import classify_arm, split_summary

    infos = [_info("embedding", "real", "e", "r"), _info("reranker", "unavailable")]
    arm_info = {a: classify_arm(a, infos) for a in ("bm25", "dense", "hybrid", "hybrid_rerank")}
    bench, diag, blocked = split_summary({a: {} for a in arm_info}, arm_info)
    assert set(bench) == {"bm25", "dense", "hybrid"}
    assert set(blocked) == {"hybrid_rerank"}
    assert not diag
    # an arm that errored at run time is blocked even if its backend looked fine
    assert classify_arm("dense", infos, ran_ok=False)["placement"] == "blocked"


def test_track_b_runner_no_longer_labels_from_env() -> None:
    src = (ROOT / "evaluation" / "runners" / "run_track_b_retrieval.py").read_text(encoding="utf-8")
    assert "os.environ.get('EMBEDDING_BACKEND')" not in src
    assert "os.environ.get('RERANKER_BACKEND')" not in src
    assert "derive_backend_mode(" in src and "system_report(" in src
    assert "diagnostic_summary" in src and "blocked_arms" in src
