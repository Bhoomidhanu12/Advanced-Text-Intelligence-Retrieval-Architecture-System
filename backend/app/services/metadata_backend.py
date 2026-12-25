"""Document metadata / parse / chunk catalog backends.

The public application still talks to ``DocumentStore``. These backends are the
durable catalog behind that store. Filesystem remains the default and the
compatibility source for existing ``data/`` trees.
"""

from __future__ import annotations

import json
import logging
from typing import Protocol

from app.config import Settings
from app.errors import AppError
from app.models.documents import DocumentMetadata
from app.models.structure import ChunkManifest, ParseResult
from app.services.atomic import atomic_write_text

logger = logging.getLogger(__name__)


def _safe_id(document_id: str) -> str:
    safe = document_id.replace("..", "").replace("/", "").replace("\\", "")
    if safe != document_id or not document_id:
        raise AppError("invalid_document_id", "Invalid document id", status_code=400)
    return safe


class MetadataBackend(Protocol):
    name: str

    def write_metadata(self, meta: DocumentMetadata) -> None: ...

    def read_metadata(self, document_id: str) -> DocumentMetadata | None: ...

    def list_metadata(self) -> list[DocumentMetadata]: ...

    def delete_document(self, document_id: str) -> None: ...

    def write_parse(self, result: ParseResult) -> None: ...

    def read_parse(self, document_id: str) -> ParseResult | None: ...

    def write_chunks(self, manifest: ChunkManifest) -> None: ...

    def read_chunks(self, document_id: str) -> ChunkManifest | None: ...

    def delete_chunks(self, document_id: str) -> None: ...

    def ping(self) -> None: ...


class FilesystemMetadataBackend:
    name = "filesystem"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.settings.documents_dir.mkdir(parents=True, exist_ok=True)
        self.settings.metadata_dir.mkdir(parents=True, exist_ok=True)

    def _meta_path(self, document_id: str):
        return self.settings.metadata_dir / f"{_safe_id(document_id)}.json"

    def _parse_path(self, document_id: str):
        return self.settings.documents_dir / _safe_id(document_id) / "parse.json"

    def _chunks_path(self, document_id: str):
        return self.settings.documents_dir / _safe_id(document_id) / "chunks.json"

    def write_metadata(self, meta: DocumentMetadata) -> None:
        atomic_write_text(self._meta_path(meta.document_id), meta.model_dump_json(indent=2))

    def read_metadata(self, document_id: str) -> DocumentMetadata | None:
        path = self._meta_path(document_id)
        if not path.exists():
            return None
        return DocumentMetadata.model_validate_json(path.read_text(encoding="utf-8"))

    def list_metadata(self) -> list[DocumentMetadata]:
        items: list[DocumentMetadata] = []
        for path in sorted(self.settings.metadata_dir.glob("*.json")):
            try:
                items.append(
                    DocumentMetadata.model_validate_json(path.read_text(encoding="utf-8"))
                )
            except Exception:
                logger.exception("Failed reading metadata %s", path)
        return items

    def delete_document(self, document_id: str) -> None:
        path = self._meta_path(document_id)
        if path.exists():
            path.unlink()

    def write_parse(self, result: ParseResult) -> None:
        path = self._parse_path(result.document_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(path, result.model_dump_json(indent=2))

    def read_parse(self, document_id: str) -> ParseResult | None:
        path = self._parse_path(document_id)
        if not path.exists():
            return None
        return ParseResult.model_validate_json(path.read_text(encoding="utf-8"))

    def write_chunks(self, manifest: ChunkManifest) -> None:
        path = self._chunks_path(manifest.document_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(path, manifest.model_dump_json(indent=2))

    def read_chunks(self, document_id: str) -> ChunkManifest | None:
        path = self._chunks_path(document_id)
        if not path.exists():
            return None
        return ChunkManifest.model_validate_json(path.read_text(encoding="utf-8"))

    def delete_chunks(self, document_id: str) -> None:
        path = self._chunks_path(document_id)
        if path.exists():
            path.unlink()

    def ping(self) -> None:
        return None


_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS documents (
    document_id TEXT PRIMARY KEY,
    metadata_json JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS parse_artifacts (
    document_id TEXT PRIMARY KEY REFERENCES documents(document_id) ON DELETE CASCADE,
    payload_json JSONB NOT NULL
);
CREATE TABLE IF NOT EXISTS chunk_manifests (
    document_id TEXT PRIMARY KEY REFERENCES documents(document_id) ON DELETE CASCADE,
    payload_json JSONB NOT NULL
);
"""


class PostgresMetadataBackend:
    name = "postgres"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        if not settings.database_url:
            raise AppError(
                "storage_unavailable",
                "DOCUMENT_METADATA_BACKEND=postgres requires DATABASE_URL",
                status_code=503,
            )
        self._psycopg = _import_psycopg()
        self._ensure_schema()

    def _connect(self):
        try:
            return self._psycopg.connect(self.settings.database_url, connect_timeout=5)
        except Exception as exc:  # noqa: BLE001 - driver errors become a stable API code
            raise AppError(
                "storage_unavailable",
                "PostgreSQL is configured but unreachable",
                status_code=503,
                details={"backend": "postgres"},
            ) from exc

    def _ensure_schema(self) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(_SCHEMA_SQL)
            conn.commit()

    def ping(self) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")

    def write_metadata(self, meta: DocumentMetadata) -> None:
        payload = json.loads(meta.model_dump_json())
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO documents (document_id, metadata_json, updated_at)
                    VALUES (%s, %s::jsonb, NOW())
                    ON CONFLICT (document_id) DO UPDATE
                    SET metadata_json = EXCLUDED.metadata_json,
                        updated_at = NOW()
                    """,
                    (meta.document_id, json.dumps(payload)),
                )
            conn.commit()

    def read_metadata(self, document_id: str) -> DocumentMetadata | None:
        _safe_id(document_id)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT metadata_json FROM documents WHERE document_id = %s",
                    (document_id,),
                )
                row = cur.fetchone()
        if not row:
            return None
        return DocumentMetadata.model_validate(row[0])

    def list_metadata(self) -> list[DocumentMetadata]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT metadata_json FROM documents ORDER BY document_id")
                rows = cur.fetchall()
        items: list[DocumentMetadata] = []
        for row in rows:
            try:
                items.append(DocumentMetadata.model_validate(row[0]))
            except Exception:
                logger.exception("Failed reading PostgreSQL metadata row")
        return items

    def delete_document(self, document_id: str) -> None:
        _safe_id(document_id)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM documents WHERE document_id = %s", (document_id,))
            conn.commit()

    def write_parse(self, result: ParseResult) -> None:
        payload = json.loads(result.model_dump_json())
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO parse_artifacts (document_id, payload_json)
                    VALUES (%s, %s::jsonb)
                    ON CONFLICT (document_id) DO UPDATE
                    SET payload_json = EXCLUDED.payload_json
                    """,
                    (result.document_id, json.dumps(payload)),
                )
            conn.commit()

    def read_parse(self, document_id: str) -> ParseResult | None:
        _safe_id(document_id)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT payload_json FROM parse_artifacts WHERE document_id = %s",
                    (document_id,),
                )
                row = cur.fetchone()
        if not row:
            return None
        return ParseResult.model_validate(row[0])

    def write_chunks(self, manifest: ChunkManifest) -> None:
        payload = json.loads(manifest.model_dump_json())
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO chunk_manifests (document_id, payload_json)
                    VALUES (%s, %s::jsonb)
                    ON CONFLICT (document_id) DO UPDATE
                    SET payload_json = EXCLUDED.payload_json
                    """,
                    (manifest.document_id, json.dumps(payload)),
                )
            conn.commit()

    def read_chunks(self, document_id: str) -> ChunkManifest | None:
        _safe_id(document_id)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT payload_json FROM chunk_manifests WHERE document_id = %s",
                    (document_id,),
                )
                row = cur.fetchone()
        if not row:
            return None
        return ChunkManifest.model_validate(row[0])

    def delete_chunks(self, document_id: str) -> None:
        _safe_id(document_id)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM chunk_manifests WHERE document_id = %s",
                    (document_id,),
                )
            conn.commit()


def _import_psycopg():
    try:
        import psycopg
    except ImportError as exc:
        raise AppError(
            "storage_unavailable",
            "PostgreSQL backend requires the optional psycopg package",
            status_code=503,
            details={"package": "psycopg"},
        ) from exc
    return psycopg
