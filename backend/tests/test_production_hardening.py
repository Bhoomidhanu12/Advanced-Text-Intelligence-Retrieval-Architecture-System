"""Request guards, request ids, readiness, startup retry, shutdown and log redaction. Mock models."""

from __future__ import annotations

import io
import json
import logging
import threading

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.api import conversation
from app.config import get_settings
from app.errors import AppError
from app.logging_config import JsonFormatter
from app.main import _connect_with_retry, create_app
from app.services.llm import parse_json_response


def _pdf() -> bytes:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Alpha beta gamma.")
    data = doc.tobytes()
    doc.close()
    return data


def _upload(client: TestClient, **headers):
    return client.post("/api/documents", files={"file": ("a.pdf", io.BytesIO(_pdf()), "application/pdf")}, headers=headers)


@pytest.fixture()
def client(settings):
    with TestClient(create_app()) as test_client:
        yield test_client


def test_cross_site_write_is_refused_and_nothing_is_stored(client) -> None:
    response = _upload(client, Origin="http://evil.example")
    assert response.status_code == 403 and response.json()["error"]["code"] == "origin_not_allowed"
    assert client.get("/api/documents").json()["count"] == 0


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "http://localhost:5173"},  # dev server
        {"Origin": "http://127.0.0.1:4999"},  # any local port (preview, e2e)
        {"Origin": "http://testserver"},  # same origin, as behind the reverse proxy
        {},  # curl and other non-browser clients
    ],
)
def test_own_origins_may_write(client, headers) -> None:
    assert _upload(client, **headers).status_code == 201


def test_null_origin_is_refused(client) -> None:
    assert _upload(client, Origin="null").status_code == 403


def test_unexpected_host_header_is_refused(client) -> None:
    response = client.get("/api/documents", headers={"Host": "attacker.example"})
    assert response.status_code == 400 and response.json()["error"]["code"] == "host_not_allowed"
    assert client.get("/api/documents", headers={"Host": "127.0.0.1:8000"}).status_code == 200
    assert client.get("/api/documents", headers={"Host": "[::1]:8000"}).status_code == 200


def test_oversized_body_is_refused_before_it_is_read(settings, monkeypatch) -> None:
    monkeypatch.setenv("MAX_UPLOAD_BYTES", "1000")
    get_settings.cache_clear()
    with TestClient(create_app()) as client:
        response = client.post("/api/documents", content=b"x" * (1024 * 1024 + 2000),
                               headers={"Content-Type": "multipart/form-data; boundary=b"})
    assert response.status_code == 413 and response.json()["error"]["code"] == "file_too_large"


def test_request_id_is_returned_and_a_hostile_one_replaced(client) -> None:
    assert client.get("/api/health", headers={"X-Request-ID": "trace-42"}).headers["x-request-id"] == "trace-42"
    replaced = client.get("/api/health", headers={"X-Request-ID": "a b<script>"}).headers["x-request-id"]
    assert len(replaced) == 32 and replaced.isalnum()
    assert client.get("/api/health").headers["x-content-type-options"] == "nosniff"


def test_json_log_lines_parse() -> None:
    record = logging.LogRecord("x", logging.INFO, __file__, 1, 'say "%s"', ("hi",), None)
    assert json.loads(JsonFormatter().format(record))["message"] == 'say "hi"'


def test_ready_when_storage_and_models_are_usable(client) -> None:
    response = client.get("/api/ready")
    assert response.status_code == 200 and response.json()["ready"] is True


def test_not_ready_when_the_vector_store_is_down(client, monkeypatch) -> None:
    from app.services import readiness

    real = readiness.storage_status
    monkeypatch.setattr(readiness, "storage_status", lambda s: {**real(s), "vector_store_reachable": False})
    response = client.get("/api/ready")
    assert response.status_code == 503 and response.json()["checks"]["vector_store_reachable"] is False
    assert client.get("/api/health").status_code == 200  # liveness is unaffected


def test_api_docs_can_be_switched_off(settings, monkeypatch) -> None:
    monkeypatch.setenv("API_DOCS_ENABLED", "false")
    get_settings.cache_clear()
    with TestClient(create_app()) as client:
        assert client.get("/openapi.json").status_code == 404 and client.get("/docs").status_code == 404


def test_storage_connection_is_retried_then_reported(monkeypatch) -> None:
    attempts = []

    def flaky():
        attempts.append(1)
        if len(attempts) < 3:
            raise AppError("storage_unavailable", "down", status_code=503)

    _connect_with_retry(flaky, retries=3, delay_seconds=0)
    assert len(attempts) == 3

    def down():
        raise AppError("storage_unavailable", "down", status_code=503)

    with pytest.raises(AppError):
        _connect_with_retry(down, retries=1, delay_seconds=0)


def test_shutdown_waits_for_running_questions() -> None:
    release = threading.Event()
    thread = threading.Thread(target=release.wait, daemon=True)
    thread.start()
    conversation._workers.add(thread)
    try:
        assert conversation.wait_for_workers(0.05) == 1
        release.set()
        assert conversation.wait_for_workers(5) == 0
    finally:
        release.set()
        conversation._workers.discard(thread)


def test_model_reply_text_is_not_logged_above_debug(caplog) -> None:
    with caplog.at_level(logging.INFO), pytest.raises(AppError):
        parse_json_response("SECRET-DOCUMENT-SENTENCE not json")
    assert "SECRET-DOCUMENT-SENTENCE" not in caplog.text


@pytest.mark.parametrize("path", ["/api/search", "/api/search/hybrid", "/api/search/dense", "/api/search/rerank"])
def test_unknown_or_blank_selection_never_widens_to_all_documents(client, path) -> None:
    document_id = _upload(client).json()["document_id"]
    for step in ("parse", "chunks", "dense-index"):
        assert client.post(f"/api/documents/{document_id}/{step}").status_code == 200
    for selection in (["0" * 32], [""]):
        response = client.post(path, json={"query": "alpha", "document_ids": selection})
        assert response.status_code in (400, 404), (selection, response.text)
