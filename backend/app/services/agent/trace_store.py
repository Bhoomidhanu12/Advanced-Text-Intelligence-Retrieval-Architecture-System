"""Persist agent execution traces (M10).

Stores IDs and metadata only — full evidence text remains in M8 store.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path

from app.config import Settings
from app.errors import AppError
from app.services.atomic import atomic_write_text
from app.models.agent import AgentExecutionTrace

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class AgentTraceStore:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.root = settings.data_dir / "agent_traces"
        self.root.mkdir(parents=True, exist_ok=True)

    def _safe(self, execution_id: str) -> str:
        safe = execution_id.replace("..", "").replace("/", "").replace("\\", "")
        if safe != execution_id or not execution_id:
            raise AppError("invalid_execution_id", "Invalid execution_id", status_code=400)
        return safe

    def path_for(self, execution_id: str) -> Path:
        return self.root / f"{self._safe(execution_id)}.json"

    def save(self, trace: AgentExecutionTrace) -> AgentExecutionTrace:
        now = _utc_now()
        if trace.created_at is None:
            trace.created_at = now
        trace.updated_at = now
        path = self.path_for(trace.execution_id)
        atomic_write_text(path, trace.model_dump_json(indent=2))
        return trace

    def get(self, execution_id: str, *, allow_missing: bool = False) -> AgentExecutionTrace | None:
        path = self.path_for(execution_id)
        if not path.exists():
            if allow_missing:
                return None
            raise AppError("execution_not_found", "Agent execution not found", status_code=404)
        return AgentExecutionTrace.model_validate_json(path.read_text(encoding="utf-8"))

    def delete_for_document(self, document_id: str) -> int:
        """Mark traces referencing a deleted document with a warning (do not invent validity)."""
        count = 0
        for path in self.root.glob("*.json"):
            try:
                trace = AgentExecutionTrace.model_validate_json(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if document_id in (trace.document_ids_filter or []):
                warn = f"Referenced document deleted: {document_id}"
                if warn not in trace.warnings:
                    trace.warnings.append(warn)
                trace.warnings.append(
                    "Evidence IDs in this trace may be stale; re-validate against M8 store"
                )
                self.save(trace)
                count += 1
                continue
            # Also warn if evidence from that doc may linger via IDs only — soft note
            if any(document_id in w for w in trace.warnings):
                continue
        return count
