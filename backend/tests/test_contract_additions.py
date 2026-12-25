"""P0 additive API contract: document pipeline status + backend metadata hygiene."""

from __future__ import annotations

import json
import sys

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.redaction import redact_model_id, redact_text

LEGACY_SUMMARY_KEYS = {
    "document_id", "original_filename", "size_bytes", "status", "created_at", "page_count", "error_message",
}
NEW_SUMMARY_KEYS = {
    "parse_status", "structure_confidence", "chunk_status", "chunk_count", "index_status",
    "indexed_chunk_count", "dense_index_status", "dense_indexed_chunk_count", "pipeline",
}
SECRETS = ["hf_AbCdEfGhIjKlMnOpQrSt", "sk-live-1234567890abcdef", "C:\\Users\\testuser\\secret", "/home/testuser/.cache"]


def _upload(client: TestClient) -> str:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "The author explains the central argument.")
    doc.set_toc([[1, "Sec1", 1]])
    data = doc.tobytes()
    doc.close()
    r = client.post("/api/documents", files={"file": ("a.pdf", data, "application/pdf")})
    assert r.status_code == 201
    return r.json()["document_id"]


def _summary(client: TestClient, doc_id: str) -> dict:
    return next(d for d in client.get("/api/documents").json()["documents"] if d["document_id"] == doc_id)


def _states(s: dict) -> dict[str, str]:
    return {k: s["pipeline"][k]["state"] for k in ("parse", "chunks", "bm25", "dense")}


# ------------------------------------------------------------------ pipeline stages


def test_fresh_upload_has_all_stages_not_run(client: TestClient) -> None:
    s = _summary(client, _upload(client))
    assert _states(s) == {"parse": "not_run", "chunks": "not_run", "bm25": "not_run", "dense": "not_run"}
    for k in NEW_SUMMARY_KEYS - {"pipeline"}:
        assert s[k] is None
    for stage in ("parse", "chunks", "bm25", "dense"):
        st = s["pipeline"][stage]
        assert st["source"] == "metadata" and st["artifact_checked"] is False and st["count"] is None


def test_stages_advance_only_when_genuinely_done(client: TestClient) -> None:
    d = _upload(client)
    assert client.post(f"/api/documents/{d}/parse").status_code == 200
    s = _summary(client, d)
    assert _states(s) == {"parse": "recorded", "chunks": "not_run", "bm25": "not_run", "dense": "not_run"}
    assert s["parse_status"] == "parsed" and s["structure_confidence"] in {"high", "medium", "low"}
    assert s["pipeline"]["parse"]["artifact_checked"] is True

    assert client.post(f"/api/documents/{d}/chunks").status_code == 200
    s = _summary(client, d)
    # chunking also builds the BM25 index automatically; dense is never implied
    assert _states(s) == {"parse": "recorded", "chunks": "recorded", "bm25": "recorded", "dense": "not_run"}
    assert s["chunk_count"] and s["pipeline"]["chunks"]["count"] == s["chunk_count"]
    assert s["pipeline"]["bm25"]["count"] == s["indexed_chunk_count"]

    assert client.post(f"/api/documents/{d}/dense-index").status_code == 200
    s = _summary(client, d)
    assert _states(s)["dense"] == "recorded"
    assert s["pipeline"]["dense"]["count"] == s["dense_indexed_chunk_count"]


def test_reparse_resets_downstream_stages(client: TestClient) -> None:
    d = _upload(client)
    for step in ("parse", "chunks", "dense-index"):
        assert client.post(f"/api/documents/{d}/{step}").status_code == 200
    assert client.post(f"/api/documents/{d}/parse").status_code == 200
    assert _states(_summary(client, d)) == {
        "parse": "recorded", "chunks": "not_run", "bm25": "not_run", "dense": "not_run",
    }


def test_missing_artifact_is_reported_not_assumed(client: TestClient, settings) -> None:
    d = _upload(client)
    for step in ("parse", "chunks", "dense-index"):
        assert client.post(f"/api/documents/{d}/{step}").status_code == 200
    base = settings.documents_dir / d
    (base / "chunks.json").unlink()
    (base / "dense_vectors.npy").unlink()
    s = _summary(client, d)
    assert s["pipeline"]["chunks"]["state"] == "missing_artifact"
    assert s["pipeline"]["dense"]["state"] == "missing_artifact"  # one of two files is enough
    assert s["pipeline"]["parse"]["state"] == "recorded"
    assert s["pipeline"]["chunks"]["note"]
    assert s["chunk_status"] == "chunked"  # raw recorded value is still shown, not rewritten


def test_unrecognised_metadata_value_is_unknown(client: TestClient, settings) -> None:
    d = _upload(client)
    meta_path = settings.metadata_dir / f"{d}.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["chunk_status"] = "weird"
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    st = _summary(client, d)["pipeline"]["chunks"]
    assert st["state"] == "unknown" and st["recorded_status"] == "weird" and st["artifact_checked"] is False


def test_artifact_without_metadata_is_not_run_with_note(client: TestClient, settings) -> None:
    d = _upload(client)
    (settings.documents_dir / d / "chunks.json").write_text("{}", encoding="utf-8")
    st = _summary(client, d)["pipeline"]["chunks"]
    assert st["state"] == "not_run" and st["note"]


def test_legacy_metadata_without_pipeline_fields_loads(client: TestClient, settings) -> None:
    d = _upload(client)
    meta_path = settings.metadata_dir / f"{d}.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    for k in ("parse_status", "chunk_status", "index_status", "dense_index_status",
              "chunk_count", "indexed_chunk_count", "dense_indexed_chunk_count", "structure_confidence"):
        meta.pop(k, None)
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    assert _states(_summary(client, d))["parse"] == "not_run"
    assert client.get(f"/api/documents/{d}").status_code == 200


def test_artifact_filenames_match_the_real_services(settings) -> None:
    from app.services import pipeline_status as ps
    from app.services.bm25_index import BM25IndexService
    from app.services.dense_index import DenseIndexService
    from app.services.storage import DocumentStore

    store = DocumentStore(settings)
    assert store.parse_path("x").name == ps.PARSE_FILE
    assert store.chunks_path("x").name == ps.CHUNKS_FILE
    assert (BM25IndexService(settings).index_path("x").name,) == ps.BM25_FILES
    d = DenseIndexService(settings)
    assert (d.meta_path("x").name, d.vectors_path("x").name) == ps.DENSE_FILES


# ------------------------------------------------------------------ compatibility


def test_existing_summary_fields_and_values_preserved(client: TestClient) -> None:
    d = _upload(client)
    up = client.get(f"/api/documents/{d}").json()
    s = _summary(client, d)
    assert set(s) == LEGACY_SUMMARY_KEYS | NEW_SUMMARY_KEYS
    for k in LEGACY_SUMMARY_KEYS:
        assert s[k] == up[k]
    assert s["status"] == "ready"  # upload-level status keeps its original meaning


def test_detail_is_superset_of_metadata_and_adds_pipeline(client: TestClient) -> None:
    d = _upload(client)
    detail = client.get(f"/api/documents/{d}").json()
    from app.models.documents import DocumentMetadata

    assert set(DocumentMetadata.model_fields) <= set(detail)
    assert set(detail) - set(DocumentMetadata.model_fields) == {"pipeline"}
    assert _states(detail) == {"parse": "not_run", "chunks": "not_run", "bm25": "not_run", "dense": "not_run"}


def test_upload_response_and_list_envelope_unchanged(client: TestClient) -> None:
    doc = pymupdf.open(); doc.new_page(); data = doc.tobytes(); doc.close()
    r = client.post("/api/documents", files={"file": ("a.pdf", data, "application/pdf")})
    assert "pipeline" not in r.json()
    assert set(client.get("/api/documents").json()) == {"documents", "count"}


# ------------------------------------------------------------------ dense invalidation after rechunk


def _go_real_but_missing(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    monkeypatch.setenv("EMBEDDING_BACKEND", "sentence_transformers")
    monkeypatch.setenv("EMBEDDING_DIMENSION", "384")
    from app.services.embeddings import reset_embedding_backend

    get_settings.cache_clear()
    reset_embedding_backend()


def test_rechunk_with_unavailable_backend_clears_dense_completion(client: TestClient, monkeypatch, settings) -> None:
    d = _upload(client)
    for step in ("parse", "chunks", "dense-index"):
        assert client.post(f"/api/documents/{d}/{step}").status_code == 200
    assert _states(_summary(client, d))["dense"] == "recorded"
    _go_real_but_missing(monkeypatch)
    # force=true: an unforced rechunk with identical config returns cached chunks (no save_chunks)
    assert client.post(f"/api/documents/{d}/chunks?force=true").status_code == 200
    s = _summary(client, d)
    assert s["dense_index_status"] is None and s["dense_indexed_chunk_count"] is None
    assert s["pipeline"]["dense"]["state"] != "recorded"
    assert s["pipeline"]["dense"]["state"] == "not_run" and s["pipeline"]["dense"]["note"]  # old file retained, flagged
    assert s["pipeline"]["chunks"]["state"] == "recorded" and s["pipeline"]["bm25"]["state"] == "recorded"
    assert any("Dense index not refreshed" in w for w in client.get(f"/api/documents/{d}").json()["warnings"])
    assert (settings.documents_dir / d / "dense_index.json").exists()  # artifact preserved, not relabelled


def test_rechunk_with_available_backend_keeps_dense_recorded(client: TestClient) -> None:
    d = _upload(client)
    for step in ("parse", "chunks", "dense-index", "chunks?force=true"):
        assert client.post(f"/api/documents/{d}/{step}").status_code == 200
    assert _states(_summary(client, d))["dense"] == "recorded"


# ------------------------------------------------------------------ backend metadata


def _by(client: TestClient) -> dict:
    return {b["component"]: b for b in client.get("/api/system/backends").json()["backends"]}


def test_backend_metadata_mock(client: TestClient) -> None:
    for comp, b in _by(client).items():
        assert b["kind"] == "mock" and b["state"] == "not_loaded" and b["model_loaded"] is False
        assert b["model_id"].startswith("mock/") and b["identity_source"] == "configuration"
        assert b["error"] is None and b["error_code"] is None, comp


def test_backend_metadata_real_not_loaded(client: TestClient, monkeypatch) -> None:
    import types

    fake = types.ModuleType("sentence_transformers")
    fake.__spec__ = importlib_spec("sentence_transformers")
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake)
    monkeypatch.setenv("EMBEDDING_BACKEND", "sentence_transformers")
    get_settings.cache_clear()
    e = _by(client)["embedding"]
    assert e["kind"] == "real" and e["state"] == "not_loaded" and e["model_loaded"] is False
    assert e["model_id"] == e["configured_model_id"] and not e["model_id"].startswith("mock/")


def importlib_spec(name: str):
    import importlib.machinery

    return importlib.machinery.ModuleSpec(name, None)


def test_backend_metadata_unavailable_is_explicit(client: TestClient, monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    monkeypatch.setenv("EMBEDDING_BACKEND", "sentence_transformers")
    get_settings.cache_clear()
    e = _by(client)["embedding"]
    assert e["kind"] == "unavailable" and e["state"] == "unavailable" and e["backend"] == "unavailable"
    assert e["model_id"] == e["configured_model_id"] and not e["model_id"].startswith("mock/")
    assert e["error_code"] and e["error"] and e["model_loaded"] is False
    assert _by(client)["reranker"]["kind"] == "mock"  # others unaffected, not coerced


def test_status_endpoints_never_load_or_construct_backends(client: TestClient, monkeypatch) -> None:
    import app.services.embeddings as emb
    import app.services.llm as llm
    import app.services.reranker as rr

    def boom(*a, **k):
        raise AssertionError("backend constructed/loaded by a status call")

    for mod, names in ((emb, ("get_embedding_backend",)), (llm, ("get_llm_generator",)), (rr, ("get_reranker_backend",))):
        for n in names:
            monkeypatch.setattr(mod, n, boom)
    assert client.get("/api/system/backends").status_code == 200
    assert client.get("/api/health").status_code == 200


def test_listing_documents_never_constructs_embedding_backend(client: TestClient, monkeypatch) -> None:
    d = _upload(client)
    import app.services.embeddings as emb

    monkeypatch.setattr(emb, "get_embedding_backend", lambda *a, **k: (_ for _ in ()).throw(AssertionError("loaded")))
    assert client.get("/api/documents").status_code == 200
    assert client.get(f"/api/documents/{d}").status_code == 200


# ------------------------------------------------------------------ redaction / no leakage


@pytest.mark.parametrize("raw", [
    r"load failed at C:\Users\testuser\models\x.bin",
    "cannot open /home/testuser/.cache/huggingface/hub/m",
    "file:///C:/secret/model",
    r"\\server\share\weights",
    "401 token=hf_AbCdEfGhIjKlMnOpQrSt",
    "HF_TOKEN=hf_AbCdEfGhIjKlMnOpQrSt failed",
    "Authorization: Bearer abcdefghijklmnop12345",
    "api_key: sk-live-1234567890abcdef",
    "key sk-live-1234567890abcdef leaked",
])
def test_redact_text_removes_paths_and_secrets(raw: str) -> None:
    out = redact_text(raw)
    for bad in ("testuser", "hf_AbCd", "sk-live", "secret", "abcdefghijklmnop12345", "server\\share"):
        assert bad not in out, (raw, out)


def test_redaction_preserves_useful_text() -> None:
    msg = "Run POST /api/documents/{id}/parse first; see https://huggingface.co/org/model (code embedding_backend_unavailable)"
    assert redact_text(msg) == msg
    assert len(redact_text("x" * 5000)) <= 500


def test_redact_model_id() -> None:
    assert redact_model_id("sentence-transformers/all-MiniLM-L6-v2") == "sentence-transformers/all-MiniLM-L6-v2"
    assert redact_model_id(r"C:\Users\testuser\models\minilm") == "<path>/minilm"
    assert redact_model_id("/home/testuser/models/minilm") == "<path>/minilm"
    assert "testuser" not in redact_model_id("~/models/x")


def test_backend_status_never_leaks_exception_paths_or_tokens(client: TestClient, monkeypatch) -> None:
    import types

    leak = r"OSError: C:\Users\testuser\secret\model.bin token=hf_AbCdEfGhIjKlMnOpQrSt /home/testuser/.cache/x"

    class Boom:
        def encode(self, *a, **k):
            raise OSError(leak)

    fake = types.ModuleType("sentence_transformers")
    fake.__spec__ = importlib_spec("sentence_transformers")

    def _raise(*a, **k):
        raise OSError(leak)

    fake.SentenceTransformer = _raise
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake)
    monkeypatch.setenv("EMBEDDING_BACKEND", "sentence_transformers")
    monkeypatch.setenv("EMBEDDING_MODEL_ID", r"C:\Users\testuser\secret\model")
    get_settings.cache_clear()
    from app.services.embeddings import reset_embedding_backend

    reset_embedding_backend()
    d = _upload(client)
    client.post(f"/api/documents/{d}/parse"); client.post(f"/api/documents/{d}/chunks")
    responses = [
        client.get("/api/system/backends"),
        client.get("/api/health"),
        client.get("/api/dense-index/stats"),
        client.post(f"/api/documents/{d}/dense-index"),
        client.post("/api/search/dense", json={"query": "argument"}),
        client.get(f"/api/documents/{d}"),
        client.get("/api/documents"),
    ]
    assert any(r.status_code == 503 for r in responses)  # the failure path really ran
    for r in responses:
        for bad in ("testuser", "hf_AbCd", "secret", "C:\\Users", "/home/testuser"):
            assert bad not in r.text, (r.request.url, bad)


def test_app_error_envelope_redacts_exception_text() -> None:
    from fastapi.testclient import TestClient as TC
    from app.errors import AppError
    from app.main import create_app

    app = create_app()

    def f():
        raise AppError("x_failed", r"Failed: C:\Users\testuser\a.bin token=hf_AbCdEfGhIjKlMnOpQrSt", 503,
                       details={"reason": "/home/testuser/.cache/z", "n": 3})

    app.add_api_route("/api/_leak", f, methods=["GET"])
    r = TC(app).get("/api/_leak")
    body = r.json()["error"]
    assert r.status_code == 503 and body["code"] == "x_failed" and body["details"]["n"] == 3
    assert "testuser" not in r.text and "hf_AbCd" not in r.text


def test_inference_stats_store_redacted_text() -> None:
    from app.services.backend_status import InferenceStats

    s = InferenceStats()
    s.record_failure(r"OSError: C:\Users\testuser\x token=hf_AbCdEfGhIjKlMnOpQrSt")
    assert "testuser" not in s.last_error and "hf_AbCd" not in s.last_error
