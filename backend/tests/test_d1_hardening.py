"""D1 backend hardening: bounded uploads, deterministic data root, atomic writes, model-load races.

All mock backends; nothing here validates a real model.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.config import BACKEND_DIR, Settings
from app.services import atomic, embeddings, llm, reranker
from app.services.atomic import atomic_save_npy, atomic_write_bytes, atomic_write_text, sweep_stale_temp_files

BACKEND = Path(__file__).resolve().parent.parent


def _pdf(text: str = "Hello D1") -> bytes:
    d = pymupdf.open()
    d.new_page().insert_text((72, 72), text)
    data = d.tobytes()
    d.close()
    return data


def _residue(settings: Settings) -> list[str]:
    """Everything persisted for documents (dirs + metadata files); temp files count too."""
    out = [p.name for p in settings.documents_dir.rglob("*")] + [p.name for p in settings.metadata_dir.rglob("*")]
    return out


# ------------------------------------------------------------------ A. upload safety


def test_valid_upload_still_works(client: TestClient, settings: Settings) -> None:
    r = client.post("/api/documents", files={"file": ("a.pdf", _pdf(), "application/pdf")})
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "ready" and body["page_count"] == 1
    assert (settings.documents_dir / body["document_id"] / "original.pdf").exists()
    assert not [p for p in settings.data_dir.rglob("*") if p.name.startswith(atomic.TEMP_PREFIX)]


def test_empty_upload_rejected_without_residue(client: TestClient, settings: Settings) -> None:
    r = client.post("/api/documents", files={"file": ("a.pdf", b"", "application/pdf")})
    assert r.status_code == 400 and r.json()["error"]["code"] == "empty_upload"
    assert _residue(settings) == []


def test_invalid_pdf_rejected_without_residue(client: TestClient, settings: Settings) -> None:
    r = client.post("/api/documents", files={"file": ("a.pdf", b"not a pdf at all", "application/pdf")})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_pdf_magic"
    assert _residue(settings) == []
    r = client.post("/api/documents", files={"file": ("a.pdf", b"%PDF-1.4 garbage", "application/pdf")})
    assert r.status_code == 400 and r.json()["error"]["code"] == "corrupt_pdf"
    assert _residue(settings) == []


def test_oversized_upload_is_413_and_leaves_nothing(client: TestClient, settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAX_UPLOAD_BYTES", "2048")
    from app.config import get_settings

    get_settings.cache_clear()
    r = client.post("/api/documents", files={"file": ("a.pdf", b"%PDF-" + b"x" * 5000, "application/pdf")})
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "file_too_large"
    live = get_settings()
    assert _residue(live) == []


def test_read_is_bounded_and_stops_early() -> None:
    from app.api.documents import UPLOAD_READ_CHUNK, read_bounded
    from app.errors import AppError

    limit = 3 * UPLOAD_READ_CHUNK + 5
    total_chunks = 8  # finite body: if the production limit is removed this fails fast, it cannot run away

    class Fake:
        def __init__(self) -> None:
            self.reads = 0

        async def read(self, n: int) -> bytes:
            if self.reads >= total_chunks:
                return b""
            self.reads += 1
            return b"a" * n

    f = Fake()
    with pytest.raises(AppError) as exc:
        asyncio.run(read_bounded(f, limit))  # type: ignore[arg-type]
    assert exc.value.status_code == 413
    # stopped right after crossing the limit (4 chunks), well before the 8-chunk body was consumed
    assert f.reads == 4 < total_chunks


def test_failed_write_leaves_no_persistent_residue(client: TestClient, settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    import app.services.metadata_backend as metadata_backend
    import app.services.storage as storage

    real = metadata_backend.atomic_write_text
    calls = {"n": 0}

    def flaky(path, text, *a, **k):
        calls["n"] += 1
        raise OSError("disk full")

    monkeypatch.setattr(metadata_backend, "atomic_write_text", flaky)
    monkeypatch.setattr(storage, "atomic_write_text", flaky)
    c = TestClient(client.app, raise_server_exceptions=False)
    r = c.post("/api/documents", files={"file": ("a.pdf", _pdf(), "application/pdf")})
    assert r.status_code == 500
    assert calls["n"] >= 1
    assert _residue(settings) == []
    monkeypatch.setattr(metadata_backend, "atomic_write_text", real)
    monkeypatch.setattr(storage, "atomic_write_text", real)
    assert client.post("/api/documents", files={"file": ("a.pdf", _pdf(), "application/pdf")}).status_code == 201


def test_upload_contract_unchanged(client: TestClient) -> None:
    body = client.post("/api/documents", files={"file": ("../evil name.pdf", _pdf(), "application/pdf")}).json()
    assert {"document_id", "original_filename", "size_bytes", "status", "page_count", "sha256"} <= set(body)
    assert "/" not in body["original_filename"] and ".." not in body["original_filename"]


# ------------------------------------------------------------------ B. deterministic data root


def _data_dir_from(cwd: Path) -> str:
    env = {k: v for k, v in os.environ.items() if k not in {"DATA_DIR"}}
    code = f"import sys; sys.path.insert(0, r'{BACKEND}'); from app.config import Settings; print(Settings().data_dir)"
    out = subprocess.run([sys.executable, "-c", code], cwd=cwd, env=env, capture_output=True, text=True)
    assert out.returncode == 0, out.stderr[-500:]
    return out.stdout.strip().splitlines()[-1]


def test_data_root_is_independent_of_launch_directory(tmp_path: Path) -> None:
    expected = str((BACKEND_DIR / "data").resolve())
    assert _data_dir_from(BACKEND.parent) == expected  # repository root
    assert _data_dir_from(BACKEND) == expected  # backend directory
    assert _data_dir_from(tmp_path) == expected  # unrelated directory


def test_relative_data_dir_resolves_against_backend_not_cwd(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATA_DIR", "somewhere/else")
    assert Settings().data_dir == (BACKEND_DIR / "somewhere" / "else").resolve()
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "abs"))
    assert Settings().data_dir == (tmp_path / "abs").resolve()


def test_default_matches_where_existing_data_lives() -> None:
    assert BACKEND_DIR.name == "backend"
    assert Settings.model_fields["data_dir"].default == BACKEND_DIR / "data"


# ------------------------------------------------------------------ C. atomic persistence


def test_atomic_write_replaces_and_leaves_no_temp(tmp_path: Path) -> None:
    p = tmp_path / "m.json"
    atomic_write_text(p, "one")
    atomic_write_text(p, "two")
    assert p.read_text() == "two"
    assert [x.name for x in tmp_path.iterdir()] == ["m.json"]


def test_interrupted_write_keeps_the_previous_file(tmp_path: Path) -> None:
    p = tmp_path / "m.json"
    atomic_write_text(p, "good")

    def boom(fh) -> None:
        fh.write(b"partial")
        raise RuntimeError("interrupted")

    with pytest.raises(RuntimeError):
        atomic._atomic_write(p, boom)
    assert p.read_text() == "good"
    assert [x.name for x in tmp_path.iterdir()] == ["m.json"]


def test_failed_replace_cleans_temp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    p = tmp_path / "m.bin"
    monkeypatch.setattr(os, "replace", lambda *a, **k: (_ for _ in ()).throw(OSError("nope")))
    with pytest.raises(OSError):
        atomic_write_bytes(p, b"x")
    assert list(tmp_path.iterdir()) == []


def test_atomic_npy_roundtrip(tmp_path: Path) -> None:
    import numpy as np

    a = np.arange(6, dtype=np.float32).reshape(2, 3)
    atomic_save_npy(tmp_path / "v.npy", a)
    assert (np.load(tmp_path / "v.npy") == a).all()


def test_sweep_removes_only_stale_temp_files(tmp_path: Path) -> None:
    stale = tmp_path / f"{atomic.TEMP_PREFIX}old{atomic.TEMP_SUFFIX}"
    fresh = tmp_path / f"{atomic.TEMP_PREFIX}new{atomic.TEMP_SUFFIX}"
    keep = tmp_path / "doc.json"
    for f in (stale, fresh, keep):
        f.write_text("x")
    old = time.time() - 7200
    os.utime(stale, (old, old))
    os.utime(keep, (old, old))
    assert sweep_stale_temp_files(tmp_path) == 1
    assert not stale.exists() and fresh.exists() and keep.exists()


def test_startup_lifespan_sweeps_stale_temp_files(settings: Settings) -> None:
    from app.main import create_app

    docs = settings.documents_dir / "somedoc"
    docs.mkdir(parents=True)
    stale = docs / f"{atomic.TEMP_PREFIX}old{atomic.TEMP_SUFFIX}"
    fresh = docs / f"{atomic.TEMP_PREFIX}new{atomic.TEMP_SUFFIX}"
    keep = docs / "parse.json"
    for f in (stale, fresh, keep):
        f.write_text("x")
    old = time.time() - 7200
    os.utime(stale, (old, old))
    os.utime(keep, (old, old))
    assert stale.exists()

    with TestClient(create_app()):  # entering the context runs the lifespan startup
        assert not stale.exists()  # swept at startup
        assert fresh.exists()  # possibly an in-flight write: kept
        assert keep.exists()  # non-temp files are never touched


def test_existing_file_formats_still_load(client: TestClient, settings: Settings) -> None:
    doc = client.post("/api/documents", files={"file": ("a.pdf", _pdf("The author explains the argument."), "application/pdf")}).json()["document_id"]
    for step in ("parse", "chunks", "index", "dense-index"):
        assert client.post(f"/api/documents/{doc}/{step}").status_code == 200, step
    import json

    json.loads((settings.metadata_dir / f"{doc}.json").read_text(encoding="utf-8"))
    assert client.get(f"/api/documents/{doc}").json()["pipeline"]["dense"]["state"] == "recorded"
    r = client.post("/api/search/hybrid", json={"query": "author argument", "document_ids": [doc]})
    assert r.status_code == 200 and r.json()["results"]


# ------------------------------------------------------------------ D. model-load races


def _race(monkeypatch: pytest.MonkeyPatch, cls, getter, reset, settings: Settings) -> int:
    reset()
    built = {"n": 0}
    orig = cls.__init__

    def slow(self, *a, **k):
        built["n"] += 1
        time.sleep(0.15)  # a model load takes a while; a race would build several
        orig(self, *a, **k)

    monkeypatch.setattr(cls, "__init__", slow)
    out: list[object] = []
    errs: list[BaseException] = []
    gate = threading.Barrier(8)

    def worker() -> None:
        try:
            gate.wait()
            out.append(getter(settings))
        except BaseException as exc:  # noqa: BLE001
            errs.append(exc)

    ts = [threading.Thread(target=worker) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errs, errs
    assert len({id(o) for o in out}) == 1, "all callers must share one instance"
    return built["n"]


def test_llm_loaded_once_under_contention(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _race(monkeypatch, llm.MockLLMGenerator, llm.get_llm_generator, llm.reset_llm_generator, settings) == 1


def test_reranker_loaded_once_under_contention(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _race(monkeypatch, reranker.MockRerankerBackend, reranker.get_reranker_backend, reranker.reset_reranker_backend, settings) == 1


def test_embedding_loaded_once_under_contention(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _race(monkeypatch, embeddings.MockEmbeddingBackend, embeddings.get_embedding_backend, embeddings.reset_embedding_backend, settings) == 1


def test_concurrent_uploads_all_succeed_and_are_distinct(client: TestClient, settings: Settings) -> None:
    results: list[int] = []
    ids: list[str] = []

    def up(i: int) -> None:
        r = client.post("/api/documents", files={"file": (f"d{i}.pdf", _pdf(f"doc {i}"), "application/pdf")})
        results.append(r.status_code)
        if r.status_code == 201:
            ids.append(r.json()["document_id"])

    ts = [threading.Thread(target=up, args=(i,)) for i in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert results == [201] * 6 and len(set(ids)) == 6
    assert len(client.get("/api/documents").json()["documents"]) == 6
    assert not [p for p in settings.data_dir.rglob("*") if p.name.startswith(atomic.TEMP_PREFIX)]
