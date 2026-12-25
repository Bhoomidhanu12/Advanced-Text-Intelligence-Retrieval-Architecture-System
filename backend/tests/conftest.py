"""Pytest fixtures."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import create_app


@pytest.fixture()
def tmp_data_dir(tmp_path: Path) -> Path:
    return tmp_path / "data"


@pytest.fixture()
def settings(tmp_data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("DATA_DIR", str(tmp_data_dir))
    monkeypatch.setenv("MAX_UPLOAD_BYTES", str(5 * 1024 * 1024))
    monkeypatch.setenv("MAX_PDF_PAGES", "50")
    # M5: keep unit tests free of model downloads / GPU
    monkeypatch.setenv("EMBEDDING_BACKEND", "mock")
    monkeypatch.setenv("EMBEDDING_DIMENSION", "32")
    monkeypatch.setenv("EMBEDDING_DEVICE", "cpu")
    # M7: mock cross-encoder — no model download in CI
    monkeypatch.setenv("RERANKER_BACKEND", "mock")
    monkeypatch.setenv("RERANKER_ENABLED", "true")
    monkeypatch.setenv("RERANKER_DEVICE", "cpu")
    # M9: mock LLM — no model download in CI
    monkeypatch.setenv("LLM_BACKEND", "mock")
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("LLM_DEVICE", "cpu")
    # M10: structural verifier (deterministic); agent enabled
    monkeypatch.setenv("AGENT_ENABLED", "true")
    monkeypatch.setenv("AGENT_VERIFIER_BACKEND", "structural")
    # M11.2: keep default parser; never auto-download OCR weights in CI
    monkeypatch.setenv("PDF_PARSER_BACKEND", "existing")
    monkeypatch.setenv("PDF_PARSER_ALLOW_FALLBACK", "false")
    monkeypatch.setenv("APP_ENV", "development")
    # Durable adapters stay off unless a test opts in. Defaults must keep the filesystem path.
    monkeypatch.setenv("DOCUMENT_METADATA_BACKEND", "filesystem")
    monkeypatch.setenv("VECTOR_STORE_BACKEND", "numpy")
    get_settings.cache_clear()
    from app.services.embeddings import reset_embedding_backend
    from app.services.llm import reset_llm_generator
    from app.services.reranker import reset_reranker_backend
    from app.services.storage_factory import reset_storage_backends

    reset_embedding_backend()
    reset_reranker_backend()
    reset_llm_generator()
    reset_storage_backends()
    s = get_settings()
    yield s
    reset_llm_generator()
    reset_reranker_backend()
    reset_embedding_backend()
    reset_storage_backends()
    get_settings.cache_clear()


@pytest.fixture()
def client(settings: Settings) -> TestClient:
    app = create_app()
    return TestClient(app)


@pytest.fixture()
def sample_pdf_bytes() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Hello Bhoo test PDF")
    data = doc.tobytes()
    doc.close()
    return data
