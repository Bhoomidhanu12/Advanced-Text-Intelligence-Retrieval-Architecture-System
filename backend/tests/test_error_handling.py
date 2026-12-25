"""P0 API reliability: consistent 422 / 404 / 405 / 500 error envelopes, no leakage."""

from __future__ import annotations

import json
import logging

import pytest
from fastapi.testclient import TestClient

from app.errors import AppError
from app.main import create_app

SECRET = "sk-SECRET-12345-do-not-leak"


def _assert_envelope(resp, status: int, code: str) -> dict:
    assert resp.status_code == status, resp.text
    assert resp.headers["content-type"].startswith("application/json")
    body = resp.json()
    assert set(body) == {"error"}, body                      # no FastAPI `detail`
    err = body["error"]
    assert set(err) == {"code", "message", "details"}
    assert err["code"] == code and isinstance(err["message"], str) and err["message"]
    return err


@pytest.fixture()
def safe_client(settings) -> TestClient:
    """Returns real 500 responses instead of re-raising server exceptions."""
    return TestClient(create_app(), raise_server_exceptions=False)


# ------------------------------------------------------------------ 422


def test_422_missing_field_keeps_useful_message(client: TestClient) -> None:
    err = _assert_envelope(client.post("/api/search", json={}), 422, "validation_error")
    assert "query" in err["message"] and "Field required" in err["message"]
    first = err["details"]["errors"][0]
    assert first["loc"] == ["body", "query"] and first["type"] == "missing"
    assert err["details"]["total_errors"] == 1


def test_422_wrong_type_and_range(client: TestClient) -> None:
    err = _assert_envelope(client.post("/api/search", json={"query": "x", "top_k": "abc"}), 422, "validation_error")
    assert "top_k" in err["message"]
    err = _assert_envelope(
        client.post("/api/qa/answer", json={"query": "x", "retrieval_mode": "bm25"}), 422, "validation_error"
    )
    assert "retrieval_mode" in err["message"]


def test_422_malformed_json_body(client: TestClient) -> None:
    resp = client.post("/api/search", content=b"{not json", headers={"content-type": "application/json"})
    _assert_envelope(resp, 422, "validation_error")


def test_422_missing_upload_file(client: TestClient) -> None:
    err = _assert_envelope(client.post("/api/documents"), 422, "validation_error")
    assert "file" in err["message"]


def test_422_does_not_echo_submitted_input(client: TestClient) -> None:
    resp = client.post("/api/search", json={"query": {"token": SECRET}, "top_k": SECRET})
    _assert_envelope(resp, 422, "validation_error")
    assert SECRET not in resp.text                            # FastAPI's default would reflect `input`
    for e in resp.json()["error"]["details"]["errors"]:
        assert set(e) == {"loc", "msg", "type"}               # no input / ctx / url


def test_422_message_is_bounded(client: TestClient) -> None:
    body = {"query": "x", **{f"unused{i}": i for i in range(5)}, "top_k": -1, "document_ids": "nope", "min_score": "z"}
    err = _assert_envelope(client.post("/api/search", json=body), 422, "validation_error")
    assert len(err["message"]) <= 300 and len(err["details"]["errors"]) <= 20


def test_frontend_reads_message_from_422(client: TestClient) -> None:
    """Mirrors frontend/src/api.ts readError(): body.error.message must be a useful string."""
    body = client.post("/api/search", json={}).json()
    assert body.get("error", {}).get("message", "").startswith("Request validation failed")


# ------------------------------------------------------------------ framework HTTP errors


def test_unknown_route_and_wrong_method_use_envelope(client: TestClient) -> None:
    _assert_envelope(client.get("/api/does-not-exist"), 404, "not_found")
    resp = client.put("/api/health")
    _assert_envelope(resp, 405, "method_not_allowed")
    assert "GET" in resp.headers.get("allow", "")             # framework headers preserved


# ------------------------------------------------------------------ 500


def _add_route(app, path: str, fn) -> None:
    app.add_api_route(path, fn, methods=["GET"])


def test_500_is_generic_and_leak_free(settings, caplog) -> None:
    app = create_app()

    def boom():
        raise RuntimeError(f"db password={SECRET} at C:/secret/path/file.py")

    _add_route(app, "/api/_boom", boom)
    c = TestClient(app, raise_server_exceptions=False)
    with caplog.at_level(logging.ERROR, logger="app.errors"):
        resp = c.get("/api/_boom")
    err = _assert_envelope(resp, 500, "internal_error")
    text = resp.text
    for leaked in (SECRET, "password", "C:/secret", "file.py", "Traceback", "RuntimeError", "boom"):
        assert leaked not in text, leaked
    rid = err["details"]["request_id"]
    assert len(rid) == 32 and set(err["details"]) == {"request_id"}
    # the operator CAN find it: full detail and traceback are in the server log, keyed by request_id
    rec = [r for r in caplog.records if rid in r.getMessage()]
    assert rec and rec[0].exc_info and SECRET in str(rec[0].exc_info[1])
    assert "/api/_boom" in rec[0].getMessage()


def test_500_request_ids_are_unique(settings) -> None:
    app = create_app()
    _add_route(app, "/api/_boom", lambda: 1 / 0)
    c = TestClient(app, raise_server_exceptions=False)
    ids = {c.get("/api/_boom").json()["error"]["details"]["request_id"] for _ in range(3)}
    assert len(ids) == 3


def test_500_from_real_route_when_dependency_fails(safe_client: TestClient, monkeypatch) -> None:
    from app.services.storage import DocumentStore

    def broken(self):
        raise ValueError(f"corrupt metadata {SECRET}")

    monkeypatch.setattr(DocumentStore, "list_metadata", broken)
    resp = safe_client.get("/api/documents")
    _assert_envelope(resp, 500, "internal_error")
    assert SECRET not in resp.text


def test_500_response_parsed_like_the_frontend_does(settings) -> None:
    app = create_app()
    _add_route(app, "/api/_boom", lambda: 1 / 0)
    body = TestClient(app, raise_server_exceptions=False).get("/api/_boom").json()
    assert isinstance(body["error"]["message"], str) and "ZeroDivision" not in body["error"]["message"]


# ------------------------------------------------------------------ unchanged behaviour


def test_app_error_envelope_and_status_unchanged(client: TestClient, monkeypatch) -> None:
    err = _assert_envelope(client.get("/api/documents/" + "0" * 32), 404, "document_not_found")
    assert err["details"] == {}
    from app.services.storage import DocumentStore

    def unavailable(self):
        raise AppError("embedding_backend_unavailable", "not installed", status_code=503, details={"k": 1})

    monkeypatch.setattr(DocumentStore, "list_metadata", unavailable)
    err = _assert_envelope(client.get("/api/documents"), 503, "embedding_backend_unavailable")
    assert err["details"] == {"k": 1} and err["message"] == "not installed"   # AppError is not masked


def test_success_contracts_unchanged(client: TestClient) -> None:
    h = client.get("/api/health")
    assert h.status_code == 200 and {"status", "version", "app", "env", "hardware_profile", "backend_kinds"} <= set(h.json())
    lst = client.get("/api/documents")
    assert lst.status_code == 200 and set(lst.json()) == {"documents", "count"}
    assert client.get("/api/system/backends").status_code == 200


def test_error_bodies_are_valid_json_for_every_class(client: TestClient) -> None:
    for resp in (client.post("/api/search", json={}), client.get("/api/nope"), client.put("/api/health")):
        json.loads(resp.text)
