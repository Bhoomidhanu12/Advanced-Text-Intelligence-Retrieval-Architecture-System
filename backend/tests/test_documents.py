from __future__ import annotations

from fastapi.testclient import TestClient


def test_upload_list_get_delete(client: TestClient, sample_pdf_bytes: bytes) -> None:
    files = {"file": ("sample.pdf", sample_pdf_bytes, "application/pdf")}
    up = client.post("/api/documents", files=files)
    assert up.status_code == 201, up.text
    meta = up.json()
    assert meta["status"] == "ready"
    assert meta["page_count"] == 1
    assert meta["document_id"]
    doc_id = meta["document_id"]

    listed = client.get("/api/documents")
    assert listed.status_code == 200
    assert listed.json()["count"] >= 1
    assert any(d["document_id"] == doc_id for d in listed.json()["documents"])

    got = client.get(f"/api/documents/{doc_id}")
    assert got.status_code == 200
    assert got.json()["sha256"] == meta["sha256"]

    deleted = client.delete(f"/api/documents/{doc_id}")
    assert deleted.status_code == 204

    missing = client.get(f"/api/documents/{doc_id}")
    assert missing.status_code == 404


def test_reject_non_pdf(client: TestClient) -> None:
    files = {"file": ("evil.pdf", b"not a pdf at all", "application/pdf")}
    res = client.post("/api/documents", files=files)
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "invalid_pdf_magic"


def test_reject_path_traversal_filename(client: TestClient, sample_pdf_bytes: bytes) -> None:
    files = {"file": ("../../etc/passwd.pdf", sample_pdf_bytes, "application/pdf")}
    res = client.post("/api/documents", files=files)
    assert res.status_code == 201
    # Stored name must be sanitized basename, not traversal path
    assert ".." not in res.json()["original_filename"]
    assert "/" not in res.json()["original_filename"]
    assert "\\" not in res.json()["original_filename"]
