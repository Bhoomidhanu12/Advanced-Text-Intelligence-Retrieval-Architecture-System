from __future__ import annotations

import pymupdf
from fastapi.testclient import TestClient


def _pdf_with_bookmark() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Chapter One Introduction")
    page2 = doc.new_page()
    page2.insert_text((72, 72), "Body text page two")
    # toc: [level, title, page 1-based]
    doc.set_toc([[1, "Chapter One Introduction", 1], [1, "Chapter Two Body", 2]])
    data = doc.tobytes()
    doc.close()
    return data


def test_parse_native_bookmarks(client: TestClient) -> None:
    files = {"file": ("book.pdf", _pdf_with_bookmark(), "application/pdf")}
    up = client.post("/api/documents", files=files)
    assert up.status_code == 201
    doc_id = up.json()["document_id"]

    parsed = client.post(f"/api/documents/{doc_id}/parse")
    assert parsed.status_code == 200, parsed.text
    body = parsed.json()
    assert body["has_native_bookmarks"] is True
    assert body["structure_confidence"] == "high"
    assert body["page_count"] == 2
    assert len(body["nodes"]) >= 2
    assert all(n["source"] == "native_bookmark" for n in body["nodes"])
    assert body["pages"][0]["physical_page_index"] == 0

    got = client.get(f"/api/documents/{doc_id}/parse")
    assert got.status_code == 200

    text = client.get(f"/api/documents/{doc_id}/pages/0/text")
    assert text.status_code == 200
    assert "Chapter One" in text.json()["text"]
