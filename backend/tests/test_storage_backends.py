"""Storage adapter milestone: default filesystem+NumPy, fail-loud durable backends."""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.errors import AppError
from app.services.dense_index import DenseIndexService
from app.services.storage import DocumentStore
from app.services.storage_factory import (
    get_metadata_backend,
    get_vector_backend,
    reset_storage_backends,
    storage_status,
)
from app.services.vector_backend import point_id_for


def test_default_backends_remain_filesystem_and_numpy(settings) -> None:
    assert settings.document_metadata_backend == "filesystem"
    assert settings.vector_store_backend == "numpy"
    assert get_metadata_backend(settings).name == "filesystem"
    assert get_vector_backend(settings).name == "numpy"
    assert storage_status(settings)["search_vector_backend"] == "numpy"


def test_health_reports_storage_backends(client: TestClient) -> None:
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["storage"]["document_metadata_backend"] == "filesystem"
    assert body["storage"]["vector_store_backend"] == "numpy"
    assert body["storage"]["search_vector_backend"] == "numpy"
    assert body["storage"]["document_metadata_reachable"] is True
    assert body["storage"]["vector_store_reachable"] is True


def test_document_ids_survive_store_restart(client: TestClient, settings, sample_pdf_bytes) -> None:
    files = {"file": ("sample.pdf", sample_pdf_bytes, "application/pdf")}
    up = client.post("/api/documents", files=files)
    assert up.status_code == 201, up.text
    doc_id = up.json()["document_id"]
    sha = up.json()["sha256"]

    restarted = DocumentStore(settings)
    meta = restarted.get_metadata(doc_id)
    assert meta.document_id == doc_id
    assert meta.sha256 == sha
    assert any(m.document_id == doc_id for m in restarted.list_metadata())


def test_chunk_ids_and_dense_restart(client: TestClient, settings, sample_pdf_bytes) -> None:
    files = {"file": ("sample.pdf", sample_pdf_bytes, "application/pdf")}
    doc_id = client.post("/api/documents", files=files).json()["document_id"]
    assert client.post(f"/api/documents/{doc_id}/parse").status_code == 200
    chunks = client.post(f"/api/documents/{doc_id}/chunks")
    assert chunks.status_code == 200, chunks.text
    chunk_ids = [c["chunk_id"] for c in client.get(f"/api/documents/{doc_id}/chunks").json()["chunks"]]
    assert chunk_ids

    built = client.post(f"/api/documents/{doc_id}/dense-index")
    assert built.status_code == 200, built.text

    store = DocumentStore(settings)
    restarted_ids = [c.chunk_id for c in store.get_chunks(doc_id).chunks]
    assert restarted_ids == chunk_ids

    index = DenseIndexService(settings)
    artifact = index.get_document_index(doc_id)
    vectors = index.get_vectors(doc_id)
    assert artifact is not None and vectors is not None
    assert artifact.indexed_chunk_ids == chunk_ids
    assert [r.chunk_id for r in artifact.records] == chunk_ids
    assert [r.text_hash for r in artifact.records] == [
        c.text_hash for c in store.get_chunks(doc_id).chunks if c.text.strip()
    ]
    assert vectors.shape[0] == len(artifact.records)


def test_delete_removes_metadata_chunks_and_dense(client: TestClient, settings, sample_pdf_bytes) -> None:
    files = {"file": ("sample.pdf", sample_pdf_bytes, "application/pdf")}
    doc_id = client.post("/api/documents", files=files).json()["document_id"]
    client.post(f"/api/documents/{doc_id}/parse")
    client.post(f"/api/documents/{doc_id}/chunks")
    client.post(f"/api/documents/{doc_id}/dense-index")
    assert client.delete(f"/api/documents/{doc_id}").status_code == 204

    store = DocumentStore(settings)
    with pytest.raises(AppError) as missing:
        store.get_metadata(doc_id)
    assert missing.value.code == "document_not_found"
    assert DenseIndexService(settings).get_document_index(doc_id) is None
    assert client.get(f"/api/documents/{doc_id}").status_code == 404


def test_reparse_marks_dense_index_stale_or_absent(client: TestClient, sample_pdf_bytes) -> None:
    files = {"file": ("sample.pdf", sample_pdf_bytes, "application/pdf")}
    doc_id = client.post("/api/documents", files=files).json()["document_id"]
    client.post(f"/api/documents/{doc_id}/parse")
    client.post(f"/api/documents/{doc_id}/chunks")
    client.post(f"/api/documents/{doc_id}/dense-index")
    assert client.post(f"/api/documents/{doc_id}/parse").status_code == 200
    status = client.get(f"/api/documents/{doc_id}/dense-index").json()
    assert status["indexed"] is False


def test_postgres_backend_fails_loudly_without_dsn(settings, monkeypatch) -> None:
    monkeypatch.setenv("DOCUMENT_METADATA_BACKEND", "postgres")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    get_settings.cache_clear()
    reset_storage_backends()
    configured = get_settings()
    with pytest.raises(AppError) as exc:
        get_metadata_backend(configured)
    assert exc.value.code == "storage_unavailable"
    assert exc.value.status_code == 503


def test_qdrant_backend_fails_loudly_on_unreachable_url(settings, monkeypatch) -> None:
    monkeypatch.setenv("VECTOR_STORE_BACKEND", "qdrant")
    monkeypatch.setenv("QDRANT_URL", "http://127.0.0.1:1")
    get_settings.cache_clear()
    reset_storage_backends()
    configured = get_settings()
    with pytest.raises(AppError) as exc:
        get_vector_backend(configured)
    assert exc.value.code == "vector_store_unavailable"
    assert exc.value.status_code == 503


def test_qdrant_local_path_persists_mock_vectors_and_survives_restart(
    settings, monkeypatch, client: TestClient, sample_pdf_bytes
) -> None:
    qdrant_client = pytest.importorskip("qdrant_client", exc_type=ImportError)
    monkeypatch.setenv("VECTOR_STORE_BACKEND", "qdrant")
    monkeypatch.setenv("QDRANT_PATH", str(settings.data_dir / "qdrant-test"))
    get_settings.cache_clear()
    reset_storage_backends()
    configured = get_settings()

    files = {"file": ("sample.pdf", sample_pdf_bytes, "application/pdf")}
    doc_id = client.post("/api/documents", files=files).json()["document_id"]
    assert client.post(f"/api/documents/{doc_id}/parse").status_code == 200
    assert client.post(f"/api/documents/{doc_id}/chunks").status_code == 200

    from app.services.embeddings import get_embedding_backend, reset_embedding_backend

    reset_embedding_backend()
    store = DocumentStore(configured)
    manifest = store.get_chunks(doc_id)
    index = DenseIndexService(configured, get_embedding_backend(configured))
    artifact, _ = index.build_from_manifest(manifest, source_sha256=store.get_metadata(doc_id).sha256)
    assert artifact.embedding_dimension == configured.embedding_dimension
    chunk_ids = list(artifact.indexed_chunk_ids)
    assert chunk_ids

    reset_storage_backends()
    backend = get_vector_backend(configured)
    query = get_embedding_backend(configured).embed_query(manifest.chunks[0].text)
    hits = backend.search(query, top_k=3, document_ids=[doc_id])
    assert hits
    assert hits[0][0].chunk_id in chunk_ids
    assert hits[0][0].text_hash
    assert hits[0][0].document_id == doc_id

    # Restart: drop process caches and reopen the on-disk Qdrant path.
    reset_storage_backends()
    restarted = get_vector_backend(configured)
    hits_again = restarted.search(query, top_k=3, document_ids=[doc_id])
    assert [h[0].chunk_id for h in hits_again] == [h[0].chunk_id for h in hits]
    restarted.delete_document(doc_id)
    # silence unused import if the skip path already imported the package
    assert qdrant_client is not None


def test_qdrant_dense_search_uses_persisted_vectors(
    settings, monkeypatch, client: TestClient, sample_pdf_bytes
) -> None:
    pytest.importorskip("qdrant_client", exc_type=ImportError)
    monkeypatch.setenv("VECTOR_STORE_BACKEND", "qdrant")
    monkeypatch.setenv("QDRANT_PATH", str(settings.data_dir / "qdrant-search"))
    get_settings.cache_clear()
    reset_storage_backends()
    from app.services.embeddings import reset_embedding_backend

    reset_embedding_backend()

    files = {"file": ("sample.pdf", sample_pdf_bytes, "application/pdf")}
    doc_id = client.post("/api/documents", files=files).json()["document_id"]
    assert client.post(f"/api/documents/{doc_id}/parse").status_code == 200
    assert client.post(f"/api/documents/{doc_id}/chunks").status_code == 200
    built = client.post(f"/api/documents/{doc_id}/dense-index")
    assert built.status_code == 200, built.text

    health = client.get("/api/health").json()
    assert health["storage"]["vector_store_backend"] == "qdrant"
    assert health["storage"]["search_vector_backend"] == "qdrant"

    searched = client.post(
        "/api/search/dense",
        json={"query": "Hello Bhoo", "top_k": 3, "document_ids": [doc_id]},
    )
    assert searched.status_code == 200, searched.text
    body = searched.json()
    assert body["embedding_dimension"] == 32
    assert body["embedding_model_id"].startswith("mock/")
    assert body["total_results"] >= 1
    assert body["results"][0]["document_id"] == doc_id
    assert body["results"][0]["chunk_id"]
    assert body["results"][0]["text_hash"]

    reset_storage_backends()
    restarted = client.post(
        "/api/search/dense",
        json={"query": "Hello Bhoo", "top_k": 3, "document_ids": [doc_id]},
    )
    assert restarted.status_code == 200, restarted.text
    assert restarted.json()["results"][0]["chunk_id"] == body["results"][0]["chunk_id"]


def test_qdrant_point_ids_are_stable() -> None:
    a = point_id_for("doc1", "chunkA")
    b = point_id_for("doc1", "chunkA")
    c = point_id_for("doc1", "chunkB")
    assert a == b
    assert a != c


def _postgres_ready() -> bool:
    return bool(os.environ.get("STAIR_TEST_DATABASE_URL"))


def _qdrant_ready() -> bool:
    return bool(os.environ.get("STAIR_TEST_QDRANT_URL"))


def _live_postgres_settings(monkeypatch):
    monkeypatch.setenv("DOCUMENT_METADATA_BACKEND", "postgres")
    monkeypatch.setenv("DATABASE_URL", os.environ["STAIR_TEST_DATABASE_URL"])
    monkeypatch.setenv("STORAGE_DUAL_WRITE_FILESYSTEM", "false")
    get_settings.cache_clear()
    reset_storage_backends()
    return get_settings()


def _live_qdrant_settings(monkeypatch):
    monkeypatch.setenv("VECTOR_STORE_BACKEND", "qdrant")
    monkeypatch.setenv("QDRANT_URL", os.environ["STAIR_TEST_QDRANT_URL"])
    monkeypatch.setenv(
        "QDRANT_COLLECTION",
        os.environ.get("STAIR_TEST_QDRANT_COLLECTION", "stair_live_m2"),
    )
    get_settings.cache_clear()
    reset_storage_backends()
    return get_settings()


def _sample_parse_and_chunks(document_id: str):
    from app.models.structure import ChunkManifest, ChunkRecord, PageInfo, ParseResult

    parse = ParseResult(
        document_id=document_id,
        page_count=1,
        pages=[PageInfo(physical_page_index=0, char_count=12)],
        nodes=[],
        structure_confidence="low",
        has_native_bookmarks=False,
        text_extractable=True,
        page_texts=["Hello Bhoo"],
    )
    chunk = ChunkRecord(
        chunk_id="chunklive00000001",
        document_id=document_id,
        node_id="nodelive00000001",
        section_title="Intro",
        section_path="Intro",
        physical_page_indices=[0],
        page_labels=[None],
        start_physical_page_index=0,
        end_physical_page_index=0,
        text="Hello Bhoo",
        text_hash="abc123live000001",
        chunk_index=0,
        source_start_offset=0,
        source_end_offset=10,
        chunking_strategy="section_aware_v1",
        chunking_config_version="1",
    )
    manifest = ChunkManifest(
        document_id=document_id,
        chunking_strategy="section_aware_v1",
        chunking_config_version="1",
        max_chars=1200,
        overlap=150,
        chunk_count=1,
        chunks=[chunk],
    )
    return parse, manifest


def _sample_dense_artifact(document_id: str, dimension: int = 32):
    import numpy as np

    from app.models.retrieval import DenseChunkMeta, DenseDocumentIndexArtifact

    record = DenseChunkMeta(
        chunk_id="chunklive00000001",
        document_id=document_id,
        node_id="nodelive00000001",
        section_title="Intro",
        section_path="Intro",
        physical_page_indices=[0],
        page_labels=[None],
        start_physical_page_index=0,
        end_physical_page_index=0,
        text="Hello Bhoo",
        text_hash="abc123live000001",
        chunk_index=0,
    )
    artifact = DenseDocumentIndexArtifact(
        document_id=document_id,
        embedding_model_id="mock/live-m2",
        embedding_dimension=dimension,
        chunk_count=1,
        indexed_chunk_ids=[record.chunk_id],
        records=[record],
    )
    vector = np.zeros((1, dimension), dtype=np.float32)
    vector[0, 0] = 1.0
    return artifact, vector


@pytest.mark.skipif(not _postgres_ready(), reason="STAIR_TEST_DATABASE_URL is not set")
def test_postgres_roundtrip_preserves_document_and_chunk_ids(
    settings, monkeypatch, sample_pdf_bytes
) -> None:
    psycopg = pytest.importorskip("psycopg")
    configured = _live_postgres_settings(monkeypatch)

    import hashlib
    import uuid
    from datetime import datetime, timezone

    from app.models.documents import DocumentMetadata, ProcessingStatus
    from app.services.metadata_backend import PostgresMetadataBackend

    document_id = uuid.uuid4().hex
    sha = hashlib.sha256(sample_pdf_bytes).hexdigest()
    now = datetime.now(timezone.utc)
    meta = DocumentMetadata(
        document_id=document_id,
        original_filename="sample.pdf",
        content_type="application/pdf",
        size_bytes=len(sample_pdf_bytes),
        sha256=sha,
        status=ProcessingStatus.uploaded,
        created_at=now,
        updated_at=now,
        profile="cpu",
    )
    parse, manifest = _sample_parse_and_chunks(document_id)

    backend = PostgresMetadataBackend(configured)
    backend.write_metadata(meta)
    backend.write_parse(parse)
    backend.write_chunks(manifest)

    loaded = backend.read_metadata(document_id)
    assert loaded is not None
    assert loaded.document_id == document_id
    assert loaded.sha256 == sha
    assert backend.read_parse(document_id) is not None
    stored_chunks = backend.read_chunks(document_id)
    assert stored_chunks is not None
    assert stored_chunks.chunks[0].chunk_id == "chunklive00000001"

    meta.status = ProcessingStatus.ready
    meta.page_count = 1
    backend.write_metadata(meta)
    updated = backend.read_metadata(document_id)
    assert updated is not None
    assert updated.status == ProcessingStatus.ready
    assert updated.page_count == 1
    assert updated.document_id == document_id

    with psycopg.connect(configured.database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT document_id FROM documents WHERE document_id = %s",
                (document_id,),
            )
            assert cur.fetchone()[0] == document_id

    reset_storage_backends()
    restarted = PostgresMetadataBackend(get_settings())
    again = restarted.read_metadata(document_id)
    assert again is not None
    assert again.document_id == document_id
    assert again.status == ProcessingStatus.ready

    restarted.delete_chunks(document_id)
    restarted.delete_document(document_id)
    assert restarted.read_metadata(document_id) is None
    assert restarted.read_chunks(document_id) is None


@pytest.mark.skipif(not _postgres_ready(), reason="STAIR_TEST_DATABASE_URL is not set")
def test_postgres_unreachable_url_fails_loudly_without_filesystem_fallback(
    settings, monkeypatch
) -> None:
    pytest.importorskip("psycopg")
    monkeypatch.setenv("DOCUMENT_METADATA_BACKEND", "postgres")
    monkeypatch.setenv("DATABASE_URL", "postgresql://stair:stair@127.0.0.1:1/stair")
    get_settings.cache_clear()
    reset_storage_backends()
    configured = get_settings()
    with pytest.raises(AppError) as exc:
        get_metadata_backend(configured)
    assert exc.value.code == "storage_unavailable"
    assert exc.value.status_code == 503
    from app.services.storage_factory import _metadata_backend

    assert _metadata_backend is None


@pytest.mark.skipif(not _qdrant_ready(), reason="STAIR_TEST_QDRANT_URL is not set")
def test_qdrant_upsert_and_delete_roundtrip(settings, monkeypatch) -> None:
    pytest.importorskip("qdrant_client", exc_type=ImportError)
    configured = _live_qdrant_settings(monkeypatch)

    import uuid

    document_id = uuid.uuid4().hex
    artifact, vectors = _sample_dense_artifact(document_id, configured.embedding_dimension)
    replica = get_vector_backend(configured)
    replica.delete_document(document_id)
    replica.upsert_document(artifact, vectors)

    hits = replica.search(vectors[0], top_k=3, document_ids=[document_id])
    assert hits
    assert hits[0][0].chunk_id == "chunklive00000001"
    assert hits[0][0].document_id == document_id
    assert hits[0][0].text_hash == "abc123live000001"

    reset_storage_backends()
    restarted = get_vector_backend(configured)
    hits_again = restarted.search(vectors[0], top_k=3, document_ids=[document_id])
    assert hits_again
    assert hits_again[0][0].chunk_id == hits[0][0].chunk_id

    restarted.delete_document(document_id)
    assert restarted.search(vectors[0], top_k=3, document_ids=[document_id]) == []


@pytest.mark.skipif(not _qdrant_ready(), reason="STAIR_TEST_QDRANT_URL is not set")
def test_qdrant_unreachable_url_fails_loudly_without_numpy_fallback(
    settings, monkeypatch
) -> None:
    monkeypatch.setenv("VECTOR_STORE_BACKEND", "qdrant")
    monkeypatch.setenv("QDRANT_URL", "http://127.0.0.1:1")
    get_settings.cache_clear()
    reset_storage_backends()
    configured = get_settings()
    with pytest.raises(AppError) as exc:
        get_vector_backend(configured)
    assert exc.value.code == "vector_store_unavailable"
    assert exc.value.status_code == 503
    from app.services.storage_factory import _vector_backend

    assert _vector_backend is None
