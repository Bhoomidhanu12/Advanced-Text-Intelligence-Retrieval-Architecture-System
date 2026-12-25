"""M8: Evidence extraction, validation, citations, persistence."""

from __future__ import annotations

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.models.evidence import EvidenceRecord, EvidenceValidationStatus
from app.services.citations import build_citation, format_citation_label
from app.services.evidence_extract import extract_from_hits
from app.services.evidence_store import EvidenceStore
from app.services.evidence_validate import validate_evidence
from app.services.ids import stable_citation_id, stable_evidence_id, text_hash
from app.models.retrieval import RetrievalHit
from app.models.documents import DocumentMetadata, ProcessingStatus
from datetime import datetime, timezone
from app.errors import AppError


def _hit(**kwargs) -> RetrievalHit:
    base = dict(
        chunk_id="c1",
        document_id="d1",
        rank=1,
        score=0.5,
        score_type="rrf",
        text="Exact source text for evidence.",
        section_title="Section One",
        section_path="Chapter 1 / Section One",
        physical_page_indices=[0, 1],
        page_labels=["14", "15"],
        start_physical_page_index=0,
        end_physical_page_index=1,
        node_id="n1",
        chunk_index=0,
        text_hash=text_hash("Exact source text for evidence."),
        retrieval_method="hybrid",
        hybrid_score=0.5,
        bm25_rank=1,
        dense_rank=2,
        bm25_score=1.2,
        dense_score=0.8,
        contributing_retrievers=["bm25", "dense"],
        source_start_offset=0,
        source_end_offset=30,
    )
    base.update(kwargs)
    return RetrievalHit(**base)


def test_stable_evidence_ids_and_dedupe() -> None:
    hits = [
        _hit(),
        _hit(),  # duplicate
        _hit(chunk_id="c2", text="Other", text_hash=text_hash("Other"), source_end_offset=5),
    ]
    recs = extract_from_hits(hits, query="q", evidence_top_k=10)
    assert len(recs) == 2
    a = stable_evidence_id(
        "d1",
        chunk_id="c1",
        source_start_offset=0,
        source_end_offset=30,
        text_hash_value=text_hash("Exact source text for evidence."),
    )
    assert recs[0].evidence_id == a
    assert recs[0].source_text == "Exact source text for evidence."


def test_empty_text_and_missing_metadata() -> None:
    hits = [
        _hit(
            text="",
            text_hash=text_hash(""),
            section_title="",
            section_path="",
            physical_page_indices=[],
            page_labels=[],
            source_start_offset=None,
            source_end_offset=None,
        )
    ]
    recs = extract_from_hits(hits, query="q")
    assert len(recs) == 1
    assert "Empty source text" in recs[0].warnings[0] or any(
        "Empty" in w for w in recs[0].warnings
    )
    assert any("section" in w.lower() for w in recs[0].warnings)


def test_multipage_and_missing_labels() -> None:
    hits = [_hit(page_labels=[None, None])]
    recs = extract_from_hits(hits, query="q")
    assert recs[0].physical_page_indices == [0, 1]
    assert any("page labels" in w.lower() for w in recs[0].warnings)


def test_validation_hash_mismatch_and_offsets(settings, client: TestClient) -> None:
    doc_id = _prepare(client, ["Exact chunk body for validation."])
    # Get real chunk
    chunks = client.get(f"/api/documents/{doc_id}/chunks").json()["chunks"]
    ch = chunks[0]
    store = __import__("app.services.storage", fromlist=["DocumentStore"]).DocumentStore(settings)

    good = EvidenceRecord(
        evidence_id="e-good",
        document_id=doc_id,
        chunk_id=ch["chunk_id"],
        node_id=ch["node_id"],
        section_title=ch["section_title"],
        section_path=ch["section_path"],
        source_text=ch["text"],
        physical_page_indices=ch["physical_page_indices"],
        page_labels=ch["page_labels"],
        start_physical_page_index=ch["start_physical_page_index"],
        end_physical_page_index=ch["end_physical_page_index"],
        source_start_offset=ch["source_start_offset"],
        source_end_offset=ch["source_end_offset"],
        text_hash=ch["text_hash"],
        validation_status=EvidenceValidationStatus.valid,
    )
    validated = validate_evidence(good, store)
    assert validated.validation_status in (
        EvidenceValidationStatus.valid,
        EvidenceValidationStatus.valid_with_warnings,
    )

    bad_hash = good.model_copy(deep=True)
    bad_hash.evidence_id = "e-bad-hash"
    bad_hash.text_hash = "deadbeefdeadbeef"
    assert validate_evidence(bad_hash, store).validation_status == EvidenceValidationStatus.invalid

    bad_off = good.model_copy(deep=True)
    bad_off.evidence_id = "e-bad-off"
    bad_off.source_start_offset = 10
    bad_off.source_end_offset = 5
    assert validate_evidence(bad_off, store).validation_status == EvidenceValidationStatus.invalid

    mismatch = good.model_copy(deep=True)
    mismatch.evidence_id = "e-mismatch"
    mismatch.source_text = "tampered"
    mismatch.text_hash = text_hash("tampered")
    assert validate_evidence(mismatch, store).validation_status == EvidenceValidationStatus.invalid


def test_missing_document_and_chunk(settings) -> None:
    store = __import__("app.services.storage", fromlist=["DocumentStore"]).DocumentStore(settings)
    rec = EvidenceRecord(
        evidence_id="e-missing",
        document_id="nope",
        chunk_id="c",
        source_text="x",
        text_hash=text_hash("x"),
        validation_status=EvidenceValidationStatus.valid,
    )
    assert validate_evidence(rec, store).validation_status == EvidenceValidationStatus.invalid


def test_citation_label_no_fabrication(settings) -> None:
    meta = DocumentMetadata(
        document_id="d",
        original_filename="Thesis.pdf",
        content_type="application/pdf",
        size_bytes=1,
        sha256="abc",
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
        status=ProcessingStatus.ready,
    )
    ev = EvidenceRecord(
        evidence_id="e1",
        document_id="d",
        chunk_id="c1",
        section_path="Chapter 2 / Section 2.1",
        source_text="body",
        text_hash=text_hash("body"),
        physical_page_indices=[0, 1],
        page_labels=["14", "15"],
        validation_status=EvidenceValidationStatus.valid,
    )
    label, _ = format_citation_label(ev, meta)
    assert "Thesis.pdf" in label
    assert "Chapter 2 / Section 2.1" in label
    assert "14" in label and "15" in label

    no_pages = ev.model_copy(deep=True)
    no_pages.physical_page_indices = []
    no_pages.page_labels = []
    no_pages.start_physical_page_index = None
    no_pages.end_physical_page_index = None
    label2, warns = format_citation_label(no_pages, meta)
    assert "pp." not in label2
    assert "physical p" not in label2
    assert any("page" in w.lower() for w in warns)


def test_invalid_evidence_no_verified_citation(settings, client: TestClient) -> None:
    doc_id = _prepare(client, ["citation gate text"])
    store = __import__("app.services.storage", fromlist=["DocumentStore"]).DocumentStore(settings)
    bad = EvidenceRecord(
        evidence_id="bad",
        document_id=doc_id,
        chunk_id="missing",
        source_text="x",
        text_hash=text_hash("x"),
        validation_status=EvidenceValidationStatus.invalid,
    )
    with pytest.raises(AppError) as exc:
        build_citation(bad, store)
    assert exc.value.code == "invalid_evidence_citation"


def _upload(client: TestClient, data: bytes) -> str:
    up = client.post("/api/documents", files={"file": ("e.pdf", data, "application/pdf")})
    assert up.status_code == 201
    return up.json()["document_id"]


def _pdf(pages: list[str]) -> bytes:
    doc = pymupdf.open()
    for i, text in enumerate(pages):
        page = doc.new_page()
        page.insert_text((72, 72), text)
    if len(pages) >= 1:
        doc.set_toc([[1, f"Sec {i+1}", i + 1] for i in range(len(pages))])
    data = doc.tobytes()
    doc.close()
    return data


def _prepare(client: TestClient, pages: list[str]) -> str:
    doc_id = _upload(client, _pdf(pages))
    assert client.post(f"/api/documents/{doc_id}/parse").status_code == 200
    assert client.post(f"/api/documents/{doc_id}/chunks").status_code == 200
    assert client.post(f"/api/documents/{doc_id}/dense-index").status_code == 200
    return doc_id


def test_extract_api_persistence_idempotency(client: TestClient, settings) -> None:
    page = "Central argument evidence extraction phrase for the author."
    doc_id = _prepare(client, [page, "Unrelated gardening"])
    body = {
        "query": page,
        "document_ids": [doc_id],
        "retrieval_mode": "hybrid",
        "candidate_top_k": 10,
        "evidence_top_k": 5,
        "extraction_mode": "chunk",
    }
    r1 = client.post("/api/evidence/extract", json=body)
    assert r1.status_code == 200, r1.text
    data1 = r1.json()
    assert data1["evidence_count"] >= 1
    assert data1["valid_count"] + data1["valid_with_warnings_count"] >= 1
    eid = data1["evidence"][0]["evidence_id"]
    assert data1["evidence"][0]["source_text"]  # exact non-empty

    got = client.get(f"/api/evidence/{eid}")
    assert got.status_code == 200
    assert got.json()["evidence_id"] == eid

    cit = client.get(f"/api/evidence/{eid}/citation")
    assert cit.status_code == 200
    assert cit.json()["evidence_id"] == eid
    assert cit.json()["citation_id"] == stable_citation_id(eid)

    listed = client.get(f"/api/documents/{doc_id}/evidence")
    assert listed.status_code == 200
    assert listed.json()["count"] >= 1

    # Idempotent re-extract → same evidence ids
    r2 = client.post("/api/evidence/extract", json=body)
    assert r2.status_code == 200
    ids1 = sorted(e["evidence_id"] for e in data1["evidence"])
    ids2 = sorted(e["evidence_id"] for e in r2.json()["evidence"])
    assert ids1 == ids2

    # Restart recovery via new store instance
    store = EvidenceStore(settings)
    assert store.get_evidence(eid) is not None


def test_reparse_invalidation_and_delete(client: TestClient) -> None:
    page = "Invalidation evidence uniquephrase."
    doc_id = _prepare(client, [page])
    ext = client.post(
        "/api/evidence/extract",
        json={"query": page, "document_ids": [doc_id], "retrieval_mode": "hybrid"},
    )
    assert ext.status_code == 200
    eid = ext.json()["evidence"][0]["evidence_id"]

    assert client.post(f"/api/documents/{doc_id}/parse").status_code == 200
    listed = client.get(f"/api/documents/{doc_id}/evidence")
    assert listed.json()["count"] == 0  # stale hidden
    stale_list = client.get(f"/api/documents/{doc_id}/evidence?include_stale=true")
    assert stale_list.json()["count"] >= 1
    assert client.get(f"/api/evidence/{eid}/citation").status_code == 404

    # Rebuild pipeline and extract again
    assert client.post(f"/api/documents/{doc_id}/chunks").status_code == 200
    assert client.post(f"/api/documents/{doc_id}/dense-index").status_code == 200

    assert client.delete(f"/api/documents/{doc_id}").status_code == 204
    assert client.get(f"/api/evidence/{eid}").status_code == 404


def test_retrieval_regressions(client: TestClient) -> None:
    doc_id = _prepare(client, ["regression uniquezebra evidence layer"])
    assert (
        client.post(
            "/api/search", json={"query": "uniquezebra", "document_ids": [doc_id]}
        ).json()["retrieval_method"]
        == "bm25"
    )
    assert (
        client.post(
            "/api/search/dense",
            json={"query": "regression uniquezebra evidence layer", "document_ids": [doc_id]},
        ).json()["retrieval_method"]
        == "dense"
    )
    assert (
        client.post(
            "/api/search/hybrid",
            json={"query": "regression uniquezebra evidence layer", "document_ids": [doc_id]},
        ).json()["retrieval_method"]
        == "hybrid"
    )
    assert (
        client.post(
            "/api/search/rerank",
            json={"query": "regression uniquezebra evidence layer", "document_ids": [doc_id]},
        ).json()["retrieval_method"]
        == "rerank"
    )


def test_validation_stats_on_extract(client: TestClient) -> None:
    doc_id = _prepare(client, ["stats phrase for evidence completeness"])
    body = client.post(
        "/api/evidence/extract",
        json={
            "query": "stats phrase for evidence completeness",
            "document_ids": [doc_id],
            "retrieval_mode": "hybrid",
        },
    ).json()
    total = body["valid_count"] + body["valid_with_warnings_count"] + body["invalid_count"]
    assert total == body["evidence_count"]
    assert body["citation_count"] == body["valid_count"] + body["valid_with_warnings_count"]
