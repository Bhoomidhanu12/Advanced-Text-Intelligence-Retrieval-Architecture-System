"""Dense vector backends.

NumPy remains the default exact-cosine reference. When ``VECTOR_STORE_BACKEND=qdrant``,
the same MiniLM vectors and provenance payloads are stored in Qdrant and dense search
queries Qdrant. Embedding dimension and chunk IDs are preserved.
"""

from __future__ import annotations

import logging
import uuid
from typing import Protocol

import numpy as np

from app.config import Settings
from app.errors import AppError
from app.models.retrieval import DenseChunkMeta, DenseDocumentIndexArtifact

logger = logging.getLogger(__name__)

_POINT_NAMESPACE = uuid.UUID("6ba7b811-9dad-11d1-80b4-00c04fd430c8")


def point_id_for(document_id: str, chunk_id: str) -> str:
    return str(uuid.uuid5(_POINT_NAMESPACE, f"{document_id}:{chunk_id}"))


class VectorBackend(Protocol):
    name: str

    def ping(self) -> None: ...

    def upsert_document(
        self, artifact: DenseDocumentIndexArtifact, vectors: np.ndarray
    ) -> None: ...

    def delete_document(self, document_id: str) -> None: ...

    def search(
        self,
        query_vector: np.ndarray,
        *,
        top_k: int,
        document_ids: list[str] | None = None,
        section_path_contains: str | None = None,
    ) -> list[tuple[DenseChunkMeta, float]]: ...

    def count_candidates(
        self,
        *,
        document_ids: list[str] | None = None,
        section_path_contains: str | None = None,
    ) -> int: ...


class NumpyVectorBackend:
    name = "numpy"

    def ping(self) -> None:
        return None

    def upsert_document(
        self, artifact: DenseDocumentIndexArtifact, vectors: np.ndarray
    ) -> None:
        return None

    def delete_document(self, document_id: str) -> None:
        return None

    def search(
        self,
        query_vector: np.ndarray,
        *,
        top_k: int,
        document_ids: list[str] | None = None,
        section_path_contains: str | None = None,
    ) -> list[tuple[DenseChunkMeta, float]]:
        raise AppError(
            "vector_store_unavailable",
            "NumPy search is served by DenseIndexService.collect, not the replica adapter",
            status_code=500,
        )

    def count_candidates(
        self,
        *,
        document_ids: list[str] | None = None,
        section_path_contains: str | None = None,
    ) -> int:
        raise AppError(
            "vector_store_unavailable",
            "NumPy candidate counts come from DenseIndexService.collect",
            status_code=500,
        )


class QdrantVectorBackend:
    name = "qdrant"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._client = _qdrant_client(settings)
        self.collection = settings.qdrant_collection

    def ping(self) -> None:
        try:
            self._client.get_collections()
        except Exception as exc:  # noqa: BLE001
            raise AppError(
                "vector_store_unavailable",
                "Qdrant is configured but unreachable",
                status_code=503,
                details={"backend": "qdrant"},
            ) from exc

    def upsert_document(
        self, artifact: DenseDocumentIndexArtifact, vectors: np.ndarray
    ) -> None:
        self.ping()
        self._ensure_collection(artifact.embedding_dimension)
        self.delete_document(artifact.document_id)
        if artifact.chunk_count == 0 or vectors.size == 0:
            return
        if vectors.shape != (len(artifact.records), artifact.embedding_dimension):
            raise AppError(
                "embedding_shape_error",
                "Qdrant upsert received a vector/record shape mismatch",
                status_code=500,
            )
        points = []
        models = _qdrant_models()
        for record, vector in zip(artifact.records, vectors, strict=True):
            payload = record.model_dump()
            payload.update(
                {
                    "document_id": artifact.document_id,
                    "chunk_id": record.chunk_id,
                    "text_hash": record.text_hash,
                    "embedding_model_id": artifact.embedding_model_id,
                    "embedding_model_revision": artifact.embedding_model_revision,
                    "embedding_dimension": artifact.embedding_dimension,
                    "embedding_config_version": artifact.embedding_config_version,
                    "index_schema_version": artifact.index_schema_version,
                    "source_sha256": artifact.source_sha256,
                    "normalize_embeddings": artifact.normalize_embeddings,
                    "similarity_metric": artifact.similarity_metric,
                }
            )
            points.append(
                models.PointStruct(
                    id=point_id_for(artifact.document_id, record.chunk_id),
                    vector=vector.astype(np.float32).tolist(),
                    payload=payload,
                )
            )
        self._client.upsert(collection_name=self.collection, points=points, wait=True)
        logger.info(
            "Upserted %s Qdrant points for document %s",
            len(points),
            artifact.document_id,
        )

    def delete_document(self, document_id: str) -> None:
        self.ping()
        models = _qdrant_models()
        try:
            self._client.delete(
                collection_name=self.collection,
                points_selector=models.FilterSelector(
                    filter=models.Filter(
                        must=[
                            models.FieldCondition(
                                key="document_id",
                                match=models.MatchValue(value=document_id),
                            )
                        ]
                    )
                ),
                wait=True,
            )
        except Exception as exc:  # noqa: BLE001
            # Missing collection is equivalent to nothing to delete.
            message = str(exc).lower()
            if "not found" in message or "doesn't exist" in message:
                return
            raise AppError(
                "vector_store_unavailable",
                "Qdrant delete failed",
                status_code=503,
                details={"backend": "qdrant"},
            ) from exc

    def close(self) -> None:
        closer = getattr(self._client, "close", None)
        if callable(closer):
            closer()

    def _ensure_collection(self, dimension: int) -> None:
        models = _qdrant_models()
        existing = {c.name for c in self._client.get_collections().collections}
        if self.collection in existing:
            info = self._client.get_collection(self.collection)
            size = info.config.params.vectors.size  # type: ignore[union-attr]
            if int(size) != int(dimension):
                raise AppError(
                    "vector_store_unavailable",
                    "Qdrant collection dimension does not match the active embedding backend",
                    status_code=503,
                    details={
                        "collection": self.collection,
                        "collection_dimension": int(size),
                        "embedding_dimension": int(dimension),
                    },
                )
            self._ensure_payload_indexes()
            return
        self._client.create_collection(
            collection_name=self.collection,
            vectors_config=models.VectorParams(
                size=dimension,
                distance=models.Distance.COSINE,
            ),
        )
        self._ensure_payload_indexes()

    def count_candidates(
        self,
        *,
        document_ids: list[str] | None = None,
        section_path_contains: str | None = None,
    ) -> int:
        self.ping()
        query_filter = self._document_filter(document_ids)
        try:
            if not self._collection_exists():
                return 0
            if section_path_contains:
                # Case-insensitive substring matching is applied after payload read.
                return len(
                    self._scroll_metas(
                        document_ids=document_ids,
                        section_path_contains=section_path_contains,
                    )
                )
            counted = self._client.count(
                collection_name=self.collection,
                count_filter=query_filter,
                exact=True,
            )
            return int(counted.count)
        except AppError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise AppError(
                "vector_store_unavailable",
                "Qdrant candidate count failed",
                status_code=503,
                details={"backend": "qdrant"},
            ) from exc

    def search(
        self,
        query_vector: np.ndarray,
        *,
        top_k: int,
        document_ids: list[str] | None = None,
        section_path_contains: str | None = None,
    ) -> list[tuple[DenseChunkMeta, float]]:
        self.ping()
        if query_vector.size == 0:
            return []
        if not self._collection_exists():
            return []
        models = _qdrant_models()
        query_filter = self._document_filter(document_ids)
        # Exact cosine keeps Qdrant comparable to the NumPy reference on this corpus.
        fetch_limit = max(top_k, 1)
        if section_path_contains:
            fetch_limit = max(fetch_limit, self.count_candidates(document_ids=document_ids))
        try:
            response = self._client.query_points(
                collection_name=self.collection,
                query=np.asarray(query_vector, dtype=np.float32).reshape(-1).tolist(),
                query_filter=query_filter,
                limit=max(fetch_limit, 1),
                with_payload=True,
                search_params=models.SearchParams(exact=True),
            )
            hits = list(response.points)
        except Exception as exc:  # noqa: BLE001
            message = str(exc).lower()
            if "not found" in message or "doesn't exist" in message:
                return []
            raise AppError(
                "vector_store_unavailable",
                "Qdrant search failed",
                status_code=503,
                details={"backend": "qdrant"},
            ) from exc
        needle = section_path_contains.casefold() if section_path_contains else None
        expected_dim = int(np.asarray(query_vector).reshape(-1).shape[0])
        out: list[tuple[DenseChunkMeta, float]] = []
        for hit in hits:
            payload = hit.payload or {}
            stored_dim = payload.get("embedding_dimension")
            if stored_dim is not None and int(stored_dim) != expected_dim:
                logger.warning("Skipping Qdrant hit with mismatched embedding dimension")
                continue
            try:
                meta = DenseChunkMeta.model_validate(payload)
            except Exception:
                logger.warning("Skipping Qdrant hit with incomplete provenance payload")
                continue
            if needle and needle not in meta.section_path.casefold():
                continue
            out.append((meta, float(hit.score)))
            if len(out) >= top_k:
                break
        return out

    def _collection_exists(self) -> bool:
        existing = {c.name for c in self._client.get_collections().collections}
        return self.collection in existing

    def _document_filter(self, document_ids: list[str] | None):
        if not document_ids:
            return None
        models = _qdrant_models()
        return models.Filter(
            must=[
                models.FieldCondition(
                    key="document_id",
                    match=models.MatchAny(any=list(document_ids)),
                )
            ]
        )

    def _ensure_payload_indexes(self) -> None:
        models = _qdrant_models()
        try:
            self._client.create_payload_index(
                collection_name=self.collection,
                field_name="document_id",
                field_schema=models.PayloadSchemaType.KEYWORD,
            )
        except Exception as exc:  # noqa: BLE001
            message = str(exc).lower()
            if "already exists" in message or "already created" in message:
                return
            logger.warning("Could not create Qdrant document_id payload index: %s", exc)

    def _scroll_metas(
        self,
        *,
        document_ids: list[str] | None,
        section_path_contains: str | None,
    ) -> list[DenseChunkMeta]:
        needle = section_path_contains.casefold() if section_path_contains else None
        query_filter = self._document_filter(document_ids)
        metas: list[DenseChunkMeta] = []
        offset = None
        while True:
            records, offset = self._client.scroll(
                collection_name=self.collection,
                scroll_filter=query_filter,
                limit=128,
                offset=offset,
                with_payload=True,
                with_vectors=False,
            )
            for record in records:
                payload = record.payload or {}
                try:
                    meta = DenseChunkMeta.model_validate(payload)
                except Exception:
                    continue
                if needle and needle not in meta.section_path.casefold():
                    continue
                metas.append(meta)
            if offset is None:
                break
        return metas


def _qdrant_client(settings: Settings):
    try:
        from qdrant_client import QdrantClient
    except Exception as exc:  # noqa: BLE001 — missing package or blocked native DLL
        raise AppError(
            "vector_store_unavailable",
            "Qdrant backend requires a loadable qdrant-client package",
            status_code=503,
            details={"package": "qdrant-client"},
        ) from exc
    kwargs: dict = {"timeout": 10}
    if settings.qdrant_url:
        kwargs["url"] = settings.qdrant_url
        if settings.qdrant_api_key:
            kwargs["api_key"] = settings.qdrant_api_key
    else:
        path = settings.qdrant_path or (settings.data_dir / "qdrant")
        path.mkdir(parents=True, exist_ok=True)
        kwargs["path"] = str(path)
    try:
        return QdrantClient(**kwargs)
    except Exception as exc:  # noqa: BLE001
        raise AppError(
            "vector_store_unavailable",
            "Qdrant client could not be created",
            status_code=503,
        ) from exc


def _qdrant_models():
    try:
        from qdrant_client.http import models
    except Exception as exc:  # noqa: BLE001
        raise AppError(
            "vector_store_unavailable",
            "Qdrant backend requires a loadable qdrant-client package",
            status_code=503,
            details={"package": "qdrant-client"},
        ) from exc
    return models
