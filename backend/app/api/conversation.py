"""Conversational QA with Server-Sent pipeline events."""

from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import queue
import threading
import time
from typing import Any

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import JSONResponse, StreamingResponse

from app.api.dependencies import get_store
from app.api.qa import get_qa_service
from app.config import Settings, get_settings
from app.errors import AppError
from app.models.conversation import (
    ConversationAskRequest,
    ConversationCreateResponse,
    ConversationListResponse,
    ConversationRenameRequest,
    ConversationSnapshot,
    ConversationSummary,
)
from app.services.conversation_service import ConversationService
from app.services.conversation_store import ConversationStore
from app.services.qa_service import GroundedQAService
from app.services.storage import DocumentStore

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/conversation", tags=["conversation"])


def get_conversation_store(settings: Settings = Depends(get_settings)) -> ConversationStore:
    return ConversationStore(settings)


def get_conversation_service(
    settings: Settings = Depends(get_settings),
    store: DocumentStore = Depends(get_store),
    conversations: ConversationStore = Depends(get_conversation_store),
    qa: GroundedQAService = Depends(get_qa_service),
) -> ConversationService:
    return ConversationService(settings, store, conversations, qa)


@router.post("", response_model=ConversationCreateResponse)
def create_conversation(
    conversations: ConversationStore = Depends(get_conversation_store),
) -> ConversationCreateResponse:
    snap = conversations.create()
    return ConversationCreateResponse(conversation_id=snap.conversation_id, created_at=snap.created_at)


@router.get("", response_model=ConversationListResponse)
def list_conversations(
    conversations: ConversationStore = Depends(get_conversation_store),
) -> ConversationListResponse:
    return ConversationListResponse(conversations=conversations.list_summaries())


@router.patch("/{conversation_id}", response_model=ConversationSummary)
def rename_conversation(
    conversation_id: str,
    body: ConversationRenameRequest,
    conversations: ConversationStore = Depends(get_conversation_store),
) -> ConversationSummary:
    return conversations.rename(conversation_id, body.title)


@router.delete("/{conversation_id}", status_code=204)
def delete_conversation(
    conversation_id: str,
    conversations: ConversationStore = Depends(get_conversation_store),
) -> Response:
    conversations.delete(conversation_id)
    return Response(status_code=204)


@router.get("/{conversation_id}", response_model=ConversationSnapshot)
def get_conversation(
    conversation_id: str,
    conversations: ConversationStore = Depends(get_conversation_store),
) -> ConversationSnapshot:
    return conversations.get(conversation_id)


_workers: set[threading.Thread] = set()


def wait_for_workers(timeout_seconds: float) -> int:
    """Wait for running questions at shutdown. Returns how many are still running."""
    deadline = time.monotonic() + timeout_seconds
    for thread in list(_workers):
        thread.join(max(0.0, deadline - time.monotonic()))
    return sum(t.is_alive() for t in list(_workers))


def _start_ask_worker(
    conversation_id: str,
    body: ConversationAskRequest,
    service: ConversationService,
    events: queue.Queue[dict[str, Any] | None],
    conversations: ConversationStore,
) -> None:
    def sink(event: dict[str, Any]) -> None:
        events.put(event)

    def worker() -> None:
        try:
            service.ask(conversation_id, body, sink=sink)
        except AppError as exc:
            events.put(
                {
                    "event": "error",
                    "error_code": exc.code,
                    "error": exc.message,
                    "status_code": exc.status_code,
                }
            )
        except Exception:  # noqa: BLE001
            logger.exception("Conversation ask failed")
            # Otherwise the run would look "running" forever and block deletion.
            conversations.clear_active_run(conversation_id)
            events.put(
                {
                    "event": "error",
                    "error_code": "conversation_failed",
                    "error": "Conversation failed",
                    "status_code": 500,
                }
            )
        finally:
            events.put(None)
            _workers.discard(threading.current_thread())

    # copy_context keeps the request id on log lines written by the worker
    thread = threading.Thread(target=contextvars.copy_context().run, args=(worker,), daemon=True)
    _workers.add(thread)
    thread.start()


@router.post("/{conversation_id}/ask", response_model=None)
async def ask_conversation(
    conversation_id: str,
    body: ConversationAskRequest,
    mode: str = Query(default="sse"),
    service: ConversationService = Depends(get_conversation_service),
    conversations: ConversationStore = Depends(get_conversation_store),
):
    conversations.get(conversation_id)
    events: queue.Queue[dict[str, Any] | None] = queue.Queue()
    _start_ask_worker(conversation_id, body, service, events, conversations)

    if mode == "poll":
        return JSONResponse({"status": "started", "conversation_id": conversation_id}, status_code=202)

    async def generate():
        while True:
            item = await asyncio.to_thread(events.get)
            if item is None:
                break
            yield f"data: {json.dumps(item, default=str)}\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
