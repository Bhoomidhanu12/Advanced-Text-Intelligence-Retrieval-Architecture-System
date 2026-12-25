"""Derive per-document pipeline status from stored metadata + artifact existence.

Never loads a model, never builds an index, never computes staleness. Every stage here is
artifact-backed, so each recorded stage is verified by a file-existence check; stages whose
metadata is null are reported as ``not_run`` without inventing a state.
"""

from __future__ import annotations

from app.models.documents import DocumentMetadata, PipelineStatus, StageStatus
from app.services.storage import DocumentStore

# Artifact filenames (kept in sync with ParseResult/ChunkManifest/BM25/dense services; asserted in tests)
PARSE_FILE = "parse.json"
CHUNKS_FILE = "chunks.json"
BM25_FILES = ("bm25_index.json",)
DENSE_FILES = ("dense_index.json", "dense_vectors.npy")

_COMPLETE = {"parse": "parsed", "chunks": "chunked", "bm25": "indexed", "dense": "indexed"}


def _stage(
    store: DocumentStore,
    document_id: str,
    name: str,
    recorded: str | None,
    count: int | None,
    files: tuple[str, ...],
) -> StageStatus:
    present = all(store.artifact_path(document_id, f).exists() for f in files)
    if recorded is None:
        return StageStatus(
            state="not_run",
            source="metadata",
            recorded_status=None,
            count=None,
            artifact_checked=False,
            note=(
                "An artifact file exists but completion is not recorded in metadata; it is not "
                "treated as a current result."
                if any(store.artifact_path(document_id, f).exists() for f in files)
                else None
            ),
        )
    if recorded != _COMPLETE[name]:
        return StageStatus(
            state="unknown",
            source="metadata",
            recorded_status=recorded,
            count=count,
            artifact_checked=False,
            note="Metadata holds an unrecognised status value; no state is inferred.",
        )
    return StageStatus(
        state="recorded" if present else "missing_artifact",
        source="metadata+artifact_check",
        recorded_status=recorded,
        count=count,
        artifact_checked=True,
        note=None if present else "Completion is recorded but the artifact file is missing.",
    )


def build_pipeline(store: DocumentStore, meta: DocumentMetadata) -> PipelineStatus:
    d = meta.document_id
    return PipelineStatus(
        parse=_stage(store, d, "parse", meta.parse_status, None, (PARSE_FILE,)),
        chunks=_stage(store, d, "chunks", meta.chunk_status, meta.chunk_count, (CHUNKS_FILE,)),
        bm25=_stage(store, d, "bm25", meta.index_status, meta.indexed_chunk_count, BM25_FILES),
        dense=_stage(
            store, d, "dense", meta.dense_index_status, meta.dense_indexed_chunk_count, DENSE_FILES
        ),
    )
