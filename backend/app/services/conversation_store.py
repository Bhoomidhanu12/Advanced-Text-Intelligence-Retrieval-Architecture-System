"""Filesystem conversation history for follow-up questions."""

from __future__ import annotations

import logging
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import Settings
from app.errors import AppError
from app.models.conversation import (
    ConversationActiveRun,
    ConversationSnapshot,
    ConversationSummary,
    ConversationTurn,
)
from app.services.atomic import atomic_write_text

logger = logging.getLogger(__name__)

_ACTIVE_LOCK = threading.Lock()
# Serialises read-modify-write of conversation files (ask worker vs. rename/delete).
_WRITE_LOCK = threading.RLock()
_ACTIVE_RUNS: dict[str, dict[str, Any]] = {}


def display_title(title: str | None, first_query: str) -> str:
    text = " ".join((title or first_query or "").split())
    if not text:
        return "New conversation"
    return text if len(text) <= 60 else text[:59].rstrip() + "…"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ConversationStore:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.root = Path(settings.data_dir) / "conversations"
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, conversation_id: str) -> Path:
        if not conversation_id.isalnum() or len(conversation_id) != 32:
            raise AppError("invalid_conversation_id", "Conversation id is invalid", status_code=400)
        return self.root / f"{conversation_id}.json"

    def create(self) -> ConversationSnapshot:
        snap = ConversationSnapshot(
            conversation_id=uuid.uuid4().hex,
            created_at=_now(),
            updated_at=_now(),
            turns=[],
        )
        self._write(snap)
        return snap

    def get(self, conversation_id: str) -> ConversationSnapshot:
        path = self._path(conversation_id)
        if not path.exists():
            raise AppError("conversation_not_found", "Conversation not found", status_code=404)
        snap = ConversationSnapshot.model_validate_json(path.read_text(encoding="utf-8"))
        # Run state lives in memory only; ignore any copy an older version wrote to disk.
        snap.active_run = None
        snap.active_run_id = None
        active = self.get_active_run(conversation_id)
        if active is not None:
            snap.active_run = active
            snap.active_run_id = active.turn_id
        return snap

    def set_active_run(self, conversation_id: str, payload: dict[str, Any]) -> None:
        with _ACTIVE_LOCK:
            _ACTIVE_RUNS[conversation_id] = dict(payload)

    def get_active_run(self, conversation_id: str) -> ConversationActiveRun | None:
        with _ACTIVE_LOCK:
            raw = _ACTIVE_RUNS.get(conversation_id)
        if not raw:
            return None
        return ConversationActiveRun.model_validate(raw)

    def clear_active_run(self, conversation_id: str) -> None:
        with _ACTIVE_LOCK:
            _ACTIVE_RUNS.pop(conversation_id, None)

    def save(self, snap: ConversationSnapshot) -> ConversationSnapshot:
        snap.updated_at = _now()
        self._write(snap)
        return snap

    def append_turn(self, conversation_id: str, turn: ConversationTurn) -> ConversationSnapshot:
        with _WRITE_LOCK:
            snap = self.get(conversation_id)
            snap.turns.append(turn)
            return self.save(snap)

    def _is_running(self, conversation_id: str) -> bool:
        active = self.get_active_run(conversation_id)
        return active is not None and active.status == "running"

    def summary(self, snap: ConversationSnapshot) -> ConversationSummary:
        running = self._is_running(snap.conversation_id)
        first = snap.turns[0].query if snap.turns else ""
        if not first and running and snap.active_run is not None:
            first = snap.active_run.query
        return ConversationSummary(
            conversation_id=snap.conversation_id,
            title=display_title(snap.title, first),
            created_at=snap.created_at,
            updated_at=snap.updated_at,
            turn_count=len(snap.turns),
            running=running,
        )

    def list_summaries(self) -> list[ConversationSummary]:
        """Saved conversations, latest activity first. Never-used empty ones are omitted."""
        items: list[ConversationSummary] = []
        for path in self.root.glob("*.json"):
            try:
                snap = self.get(path.stem)
            except (AppError, ValueError, OSError):
                logger.warning("Skipping unreadable conversation file %s", path.name)
                continue
            if snap.turns or snap.title or self._is_running(snap.conversation_id):
                items.append(self.summary(snap))
        return sorted(items, key=lambda c: (c.updated_at, c.conversation_id), reverse=True)

    def rename(self, conversation_id: str, title: str) -> ConversationSummary:
        clean = " ".join(title.split())
        if not clean:
            raise AppError("invalid_title", "Title must not be blank", status_code=400)
        with _WRITE_LOCK:
            snap = self.get(conversation_id)
            snap.title = clean
            # updated_at is left alone: renaming is not conversation activity.
            self._write(snap)
        return self.summary(snap)

    def delete(self, conversation_id: str) -> None:
        with _WRITE_LOCK:
            self.get(conversation_id)
            if self._is_running(conversation_id):
                raise AppError(
                    "conversation_busy",
                    "This conversation is still answering a question; delete it after the run ends.",
                    status_code=409,
                )
            self._path(conversation_id).unlink()
            self.clear_active_run(conversation_id)

    def _write(self, snap: ConversationSnapshot) -> None:
        atomic_write_text(
            self._path(snap.conversation_id),
            snap.model_dump_json(indent=2, exclude={"active_run", "active_run_id"}),
        )
