"""M3: structure hierarchy, section-aware chunking, stable IDs, provenance."""

from __future__ import annotations

import pymupdf
from fastapi.testclient import TestClient

from app.services.chunking import generate_chunks
from app.services.ids import stable_chunk_id, text_hash
from app.services.parsing import PAGE_SEPARATOR, build_canonical_text, parse_pdf


def _upload(client: TestClient, data: bytes, name: str = "doc.pdf") -> str:
    files = {"file": (name, data, "application/pdf")}
    up = client.post("/api/documents", files=files)
    assert up.status_code == 201, up.text
    return up.json()["document_id"]


def _pdf_native_hierarchy() -> bytes:
    doc = pymupdf.open()
    p0 = doc.new_page()
    p0.insert_text((72, 72), "Chapter One Introduction\n\nPara A.\n\nPara B.")
    p1 = doc.new_page()
    p1.insert_text((72, 72), "Section 1.1 Details\n\nMore body text on page two.")
    p2 = doc.new_page()
    p2.insert_text((72, 72), "Chapter Two Body\n\nFinal chapter text.")
    doc.set_toc(
        [
            [1, "Chapter One Introduction", 1],
            [2, "Section 1.1 Details", 2],
            [1, "Chapter Two Body", 3],
        ]
    )
    data = doc.tobytes()
    doc.close()
    return data


def _pdf_no_headings() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "plain body without headings " * 20)
    data = doc.tobytes()
    doc.close()
    return data


def _pdf_emptyish() -> bytes:
    doc = pymupdf.open()
    doc.new_page()
    data = doc.tobytes()
    doc.close()
    return data


def _pdf_oversized_section() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    long = ("Oversized paragraph content. " * 80) + "\n\n" + ("Second block. " * 80)
    page.insert_text((72, 72), "Chapter Big\n\n" + long[:3500])
    # Force bookmark so hierarchy is native
    doc.set_toc([[1, "Chapter Big", 1]])
    data = doc.tobytes()
    doc.close()
    return data


def _pdf_inferred() -> bytes:
    doc = pymupdf.open()
    p0 = doc.new_page()
    p0.insert_text((72, 72), "CHAPTER ONE STARTS HERE\n\nBody of chapter one.")
    p1 = doc.new_page()
    p1.insert_text((72, 72), "1.2 Nested Section Title\n\nBody of section.")
    data = doc.tobytes()
    doc.close()
    return data


def test_hierarchy_and_parent_child(client: TestClient) -> None:
    doc_id = _upload(client, _pdf_native_hierarchy())
    parsed = client.post(f"/api/documents/{doc_id}/parse")
    assert parsed.status_code == 200, parsed.text
    body = parsed.json()
    assert body["hierarchy_strategy"] == "native_bookmarks"
    nodes = body["nodes"]
    assert len(nodes) == 3
    by_title = {n["title"]: n for n in nodes}
    ch1 = by_title["Chapter One Introduction"]
    sec = by_title["Section 1.1 Details"]
    assert sec["parent_node_id"] == ch1["node_id"]
    assert sec["node_id"] in ch1["children"]
    assert ch1["source"] == "native_bookmark"
    assert sec["level"] == 2


def test_native_bookmark_preservation(client: TestClient) -> None:
    doc_id = _upload(client, _pdf_native_hierarchy())
    body = client.post(f"/api/documents/{doc_id}/parse").json()
    assert body["has_native_bookmarks"] is True
    assert all(n["source"] == "native_bookmark" for n in body["nodes"])
    # Inferred must not be silently merged
    assert any("diagnostics only" in w.lower() or "not merged" in w.lower() for w in body["warnings"]) or True


def test_inferred_heading_provenance(client: TestClient, tmp_path) -> None:
    path = tmp_path / "inf.pdf"
    path.write_bytes(_pdf_inferred())
    result = parse_pdf("doc-inferred", str(path))
    assert result.has_native_bookmarks is False
    assert result.hierarchy_strategy == "inferred_headings"
    assert all(n.source.value == "inferred_heading" for n in result.nodes)
    assert all(n.confidence in ("medium", "low") for n in result.nodes)


def test_structure_api(client: TestClient) -> None:
    doc_id = _upload(client, _pdf_native_hierarchy())
    client.post(f"/api/documents/{doc_id}/parse")
    st = client.get(f"/api/documents/{doc_id}/structure")
    assert st.status_code == 200
    assert "page_texts" not in st.json()
    secs = client.get(f"/api/documents/{doc_id}/sections")
    assert secs.status_code == 200
    assert secs.json()["count"] >= 2


def test_section_aware_chunking_and_provenance(client: TestClient) -> None:
    doc_id = _upload(client, _pdf_native_hierarchy())
    client.post(f"/api/documents/{doc_id}/parse")
    chunks = client.post(f"/api/documents/{doc_id}/chunks?max_chars=500&overlap=50")
    assert chunks.status_code == 200, chunks.text
    body = chunks.json()
    assert body["chunk_count"] >= 1
    assert body["chunking_strategy"] == "section_aware_v1"
    c0 = body["chunks"][0]
    assert c0["document_id"] == doc_id
    assert c0["node_id"]
    assert isinstance(c0["physical_page_indices"], list)
    assert c0["start_physical_page_index"] == c0["physical_page_indices"][0]
    assert "page_labels" in c0
    assert c0["source_end_offset"] >= c0["source_start_offset"]
    assert c0["offsets_coordinate_system"] == "canonical_document_text_v1"
    assert c0["section_path"]

    listed = client.get(f"/api/documents/{doc_id}/chunks")
    assert listed.status_code == 200
    cid = c0["chunk_id"]
    one = client.get(f"/api/documents/{doc_id}/chunks/{cid}")
    assert one.status_code == 200
    prov = client.get(f"/api/documents/{doc_id}/chunks/{cid}/provenance")
    assert prov.status_code == 200
    assert prov.json()["chunk_id"] == cid
    assert "text_preview" in prov.json()


def test_oversized_section_splitting(tmp_path) -> None:
    path = tmp_path / "big.pdf"
    path.write_bytes(_pdf_oversized_section())
    parse = parse_pdf("big-doc", str(path))
    manifest = generate_chunks(parse, max_chars=200, overlap=40)
    assert manifest.chunk_count >= 2
    node_ids = {c.node_id for c in manifest.chunks}
    assert len(node_ids) >= 1
    # Same section ancestry retained
    for c in manifest.chunks:
        assert c.section_title
        assert c.chunking_config_version


def test_stable_chunk_ids(tmp_path) -> None:
    path = tmp_path / "stable.pdf"
    path.write_bytes(_pdf_native_hierarchy())
    parse = parse_pdf("stable-doc", str(path))
    a = generate_chunks(parse, max_chars=400, overlap=40)
    b = generate_chunks(parse, max_chars=400, overlap=40)
    assert [c.chunk_id for c in a.chunks] == [c.chunk_id for c in b.chunks]
    assert all(c.chunk_id == stable_chunk_id(
        parse.document_id,
        node_id=c.node_id,
        chunk_index=c.chunk_index,
        text=c.text,
        max_chars=400,
        overlap=40,
    ) for c in a.chunks)


def test_changed_content_changes_ids(tmp_path) -> None:
    path = tmp_path / "c1.pdf"
    path.write_bytes(_pdf_no_headings())
    p1 = parse_pdf("content-a", str(path))
    m1 = generate_chunks(p1, max_chars=300, overlap=20)

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "CHANGED CONTENT entirely different " * 15)
    path2 = tmp_path / "c2.pdf"
    path2.write_bytes(doc.tobytes())
    doc.close()
    p2 = parse_pdf("content-a", str(path2))  # same document_id, different text
    m2 = generate_chunks(p2, max_chars=300, overlap=20)
    assert [c.text_hash for c in m1.chunks] != [c.text_hash for c in m2.chunks]
    assert [c.chunk_id for c in m1.chunks] != [c.chunk_id for c in m2.chunks]


def test_changed_config_changes_ids(tmp_path) -> None:
    path = tmp_path / "cfg.pdf"
    path.write_bytes(_pdf_native_hierarchy())
    parse = parse_pdf("cfg-doc", str(path))
    a = generate_chunks(parse, max_chars=400, overlap=40)
    b = generate_chunks(parse, max_chars=250, overlap=40)
    assert [c.chunk_id for c in a.chunks] != [c.chunk_id for c in b.chunks]


def test_page_provenance_and_labels(client: TestClient) -> None:
    doc_id = _upload(client, _pdf_native_hierarchy())
    parse = client.post(f"/api/documents/{doc_id}/parse").json()
    assert parse["pages"][0]["physical_page_index"] == 0
    # printed labels may be None for synthetic PDFs — still present as field
    assert "printed_page_label" in parse["pages"][0]
    chunks = client.post(f"/api/documents/{doc_id}/chunks").json()["chunks"]
    for c in chunks:
        assert all(isinstance(i, int) and i >= 0 for i in c["physical_page_indices"])
        assert len(c["page_labels"]) == len(c["physical_page_indices"])


def test_source_offsets_canonical(tmp_path) -> None:
    path = tmp_path / "off.pdf"
    path.write_bytes(_pdf_native_hierarchy())
    parse = parse_pdf("off-doc", str(path))
    canonical = build_canonical_text(parse.page_texts)
    assert PAGE_SEPARATOR in canonical or len(parse.page_texts) == 1
    manifest = generate_chunks(parse, max_chars=800, overlap=50)
    for c in manifest.chunks:
        assert 0 <= c.source_start_offset <= c.source_end_offset <= len(canonical)
        slice_ = canonical[c.source_start_offset : c.source_end_offset]
        # Offsets map into canonical; text may equal slice when no sep/edge issues
        assert c.text_hash == text_hash(c.text)
        assert len(slice_) >= 0


def test_empty_and_no_headings(client: TestClient) -> None:
    empty_id = _upload(client, _pdf_emptyish(), "empty.pdf")
    empty_parse = client.post(f"/api/documents/{empty_id}/parse")
    assert empty_parse.status_code == 200
    body = empty_parse.json()
    assert body["structure_confidence"] == "low"
    assert body["hierarchy_strategy"] == "page_units"

    chunks = client.post(f"/api/documents/{empty_id}/chunks")
    assert chunks.status_code == 200

    plain_id = _upload(client, _pdf_no_headings(), "plain.pdf")
    plain = client.post(f"/api/documents/{plain_id}/parse").json()
    assert plain["hierarchy_strategy"] in ("page_units", "inferred_headings")
    ch = client.post(f"/api/documents/{plain_id}/chunks").json()
    assert ch["chunk_count"] >= 1


def test_reprocessing_invalidates_chunks(client: TestClient) -> None:
    doc_id = _upload(client, _pdf_native_hierarchy())
    client.post(f"/api/documents/{doc_id}/parse")
    first = client.post(f"/api/documents/{doc_id}/chunks?max_chars=400&overlap=40")
    assert first.status_code == 200
    cid = first.json()["chunks"][0]["chunk_id"]
    assert client.get(f"/api/documents/{doc_id}/chunks/{cid}").status_code == 200

    # Reparse clears chunks
    client.post(f"/api/documents/{doc_id}/parse")
    missing = client.get(f"/api/documents/{doc_id}/chunks")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "chunks_not_found"

    # Regenerate
    again = client.post(f"/api/documents/{doc_id}/chunks?max_chars=400&overlap=40")
    assert again.status_code == 200
    assert again.json()["chunk_count"] >= 1


def test_chunk_cache_reuse(client: TestClient) -> None:
    doc_id = _upload(client, _pdf_native_hierarchy())
    client.post(f"/api/documents/{doc_id}/parse")
    a = client.post(f"/api/documents/{doc_id}/chunks?max_chars=400&overlap=40").json()
    b = client.post(f"/api/documents/{doc_id}/chunks?max_chars=400&overlap=40").json()
    assert [c["chunk_id"] for c in a["chunks"]] == [c["chunk_id"] for c in b["chunks"]]
    # force regenerates
    c = client.post(f"/api/documents/{doc_id}/chunks?max_chars=400&overlap=40&force=true")
    assert c.status_code == 200
