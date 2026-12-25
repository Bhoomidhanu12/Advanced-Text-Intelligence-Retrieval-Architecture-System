"""Filesystem persistence for evidence and citations (M8).

Layout under data/evidence/:
  records/{evidence_id}.json
  citations/{citation_id}.json
  by_document/{document_id}.json  → {evidence_ids, citation_ids}
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from app.config import Settings
from app.errors import AppError
from app.services.atomic import atomic_write_text
from app.models.evidence import CitationRecord, EvidenceRecord, EvidenceValidationStatus

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class EvidenceStore:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.root = settings.data_dir / "evidence"
        self.records_dir = self.root / "records"
        self.citations_dir = self.root / "citations"
        self.by_doc_dir = self.root / "by_document"
        for d in (self.records_dir, self.citations_dir, self.by_doc_dir):
            d.mkdir(parents=True, exist_ok=True)

    def _safe(self, value: str, *, label: str) -> str:
        safe = value.replace("..", "").replace("/", "").replace("\\", "")
        if safe != value or not value:
            raise AppError(f"invalid_{label}", f"Invalid {label}", status_code=400)
        return safe

    def save_evidence(self, record: EvidenceRecord) -> EvidenceRecord:
        now = _utc_now()
        existing = self.get_evidence(record.evidence_id, allow_missing=True)
        if existing is None:
            record.created_at = now
        else:
            record.created_at = existing.created_at or now
        record.updated_at = now
        path = self.records_dir / f"{self._safe(record.evidence_id, label='evidence_id')}.json"
        atomic_write_text(path, record.model_dump_json(indent=2))
        self._index_document(record.document_id, evidence_id=record.evidence_id)
        return record

    def get_evidence(
        self, evidence_id: str, *, allow_missing: bool = False
    ) -> EvidenceRecord | None:
        path = self.records_dir / f"{self._safe(evidence_id, label='evidence_id')}.json"
        if not path.exists():
            if allow_missing:
                return None
            raise AppError("evidence_not_found", "Evidence not found", status_code=404)
        return EvidenceRecord.model_validate_json(path.read_text(encoding="utf-8"))

    def save_citation(self, record: CitationRecord) -> CitationRecord:
        now = _utc_now()
        existing = self.get_citation(record.citation_id, allow_missing=True)
        if existing is None:
            record.created_at = now
        else:
            record.created_at = existing.created_at or now
        record.updated_at = now
        path = self.citations_dir / f"{self._safe(record.citation_id, label='citation_id')}.json"
        atomic_write_text(path, record.model_dump_json(indent=2))
        self._index_document(record.document_id, citation_id=record.citation_id)
        return record

    def get_citation(
        self, citation_id: str, *, allow_missing: bool = False
    ) -> CitationRecord | None:
        path = self.citations_dir / f"{self._safe(citation_id, label='citation_id')}.json"
        if not path.exists():
            if allow_missing:
                return None
            raise AppError("citation_not_found", "Citation not found", status_code=404)
        return CitationRecord.model_validate_json(path.read_text(encoding="utf-8"))

    def list_document_evidence(
        self, document_id: str, *, include_stale: bool = False
    ) -> list[EvidenceRecord]:
        idx = self._load_doc_index(document_id)
        out: list[EvidenceRecord] = []
        for eid in idx.get("evidence_ids", []):
            rec = self.get_evidence(eid, allow_missing=True)
            if rec is None:
                continue
            if rec.stale and not include_stale:
                continue
            out.append(rec)
        return out

    def get_citation_for_evidence(self, evidence_id: str) -> CitationRecord | None:
        # Deterministic citation id
        from app.services.ids import stable_citation_id

        return self.get_citation(stable_citation_id(evidence_id), allow_missing=True)

    def invalidate_document(self, document_id: str) -> int:
        """Mark all evidence/citations for a document as stale (reparse/rechunk)."""
        idx = self._load_doc_index(document_id)
        count = 0
        for eid in idx.get("evidence_ids", []):
            rec = self.get_evidence(eid, allow_missing=True)
            if rec is None:
                continue
            rec.stale = True
            rec.validation_status = EvidenceValidationStatus.stale
            rec.warnings = list(
                dict.fromkeys([*rec.warnings, "Invalidated: document reparsed or rechunked"])
            )
            self.save_evidence(rec)
            count += 1
        for cid in idx.get("citation_ids", []):
            cit = self.get_citation(cid, allow_missing=True)
            if cit is None:
                continue
            cit.stale = True
            cit.validation_status = EvidenceValidationStatus.stale
            cit.warnings = list(
                dict.fromkeys([*cit.warnings, "Invalidated: linked evidence source changed"])
            )
            self.save_citation(cit)
        logger.info("Invalidated %s evidence records for document %s", count, document_id)
        return count

    def delete_document(self, document_id: str) -> None:
        idx = self._load_doc_index(document_id)
        for eid in idx.get("evidence_ids", []):
            path = self.records_dir / f"{self._safe(eid, label='evidence_id')}.json"
            if path.exists():
                path.unlink()
        for cid in idx.get("citation_ids", []):
            path = self.citations_dir / f"{self._safe(cid, label='citation_id')}.json"
            if path.exists():
                path.unlink()
        idx_path = self.by_doc_dir / f"{self._safe(document_id, label='document_id')}.json"
        if idx_path.exists():
            idx_path.unlink()
        logger.info("Deleted evidence/citations for document %s", document_id)

    def _index_document(
        self,
        document_id: str,
        *,
        evidence_id: str | None = None,
        citation_id: str | None = None,
    ) -> None:
        idx = self._load_doc_index(document_id)
        if evidence_id and evidence_id not in idx["evidence_ids"]:
            idx["evidence_ids"].append(evidence_id)
        if citation_id and citation_id not in idx["citation_ids"]:
            idx["citation_ids"].append(citation_id)
        path = self.by_doc_dir / f"{self._safe(document_id, label='document_id')}.json"
        atomic_write_text(path, json.dumps(idx, indent=2))

    def _load_doc_index(self, document_id: str) -> dict:
        path = self.by_doc_dir / f"{self._safe(document_id, label='document_id')}.json"
        if not path.exists():
            return {"document_id": document_id, "evidence_ids": [], "citation_ids": []}
        return json.loads(path.read_text(encoding="utf-8"))
