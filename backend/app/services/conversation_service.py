"""Conversational grounded QA that reuses the existing M9 rerank pipeline."""

from __future__ import annotations

import uuid
from typing import Any, Callable

from app.config import Settings
from app.errors import AppError
from app.models.conversation import ConversationAskRequest, ConversationTurn, SelectedDocument
from app.models.qa import QAAnswerRequest, QAAnswerResponse
from app.redaction import redact_text
from app.services.conversation_store import ConversationStore
from app.services.pipeline_events import (
    PIPELINE_STAGES,
    bind_sink,
    emit_event,
    pending_snapshot,
    reset_sink,
    skip_stage,
    stage_span,
    utc_now,
)
from app.services.pipeline_status import build_pipeline
from app.services.qa_service import GroundedQAService
from app.services.storage import DocumentStore

EventSink = Callable[[dict[str, Any]], None]


def safe_document_label(filename: str) -> str:
    """Filename only (no directories), redacted and length-bounded."""
    base = (filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    return redact_text(base, max_chars=80) or "document"


def build_retrieval_query(prior_queries: list[str], current: str) -> str:
    cleaned = [q.strip() for q in prior_queries if q and q.strip()]
    if not cleaned:
        return current
    prior = " | ".join(cleaned[-3:])
    return f"Prior questions: {prior}\nCurrent question: {current}"


class ConversationService:
    def __init__(
        self,
        settings: Settings,
        store: DocumentStore,
        conversations: ConversationStore,
        qa: GroundedQAService,
    ) -> None:
        self.settings = settings
        self.store = store
        self.conversations = conversations
        self.qa = qa

    def ask(
        self,
        conversation_id: str,
        request: ConversationAskRequest,
        sink: EventSink | None = None,
    ) -> ConversationTurn:
        turn_id = uuid.uuid4().hex
        stages = {item["stage"]: item for item in pending_snapshot()}
        collected: list[dict[str, Any]] = []
        requested: list[str] = []
        documents: list[SelectedDocument] = []

        def snapshot_stages() -> list[dict[str, Any]]:
            return [stages[name] for name, _label in PIPELINE_STAGES]

        def publish_active(status: str, answer: QAAnswerResponse | None = None, error_code: str | None = None, error: str | None = None) -> None:
            self.conversations.set_active_run(
                conversation_id,
                {
                    "turn_id": turn_id,
                    "query": (request.query or "").strip(),
                    "status": status,
                    "document_ids": list(requested),
                    "documents": [d.model_dump() for d in documents],
                    "stages": snapshot_stages(),
                    "error_code": error_code,
                    "error": error,
                    "answer": None if answer is None else answer.model_dump(mode="json"),
                },
            )

        def collect(event: dict[str, Any]) -> None:
            collected.append(event)
            if event.get("event") == "stage" and event.get("stage") in stages:
                stages[event["stage"]] = {**stages[event["stage"]], **event}
                publish_active("running")
            if sink is not None:
                sink(event)

        token = bind_sink(collect)
        publish_active("running")
        try:
            emit_event(
                {
                    "event": "run_started",
                    "conversation_id": conversation_id,
                    "turn_id": turn_id,
                    "stages": pending_snapshot(),
                }
            )
            query = (request.query or "").strip()
            with stage_span("request_understanding", {"query_chars": len(query), "retrieval_mode": "rerank"}):
                if not query:
                    raise AppError("invalid_query", "Query must be a non-empty string", status_code=400)
                if len(query) > self.settings.llm_max_question_chars:
                    raise AppError(
                        "query_too_long",
                        f"Query exceeds llm_max_question_chars={self.settings.llm_max_question_chars}",
                        status_code=400,
                    )

            snap = self.conversations.get(conversation_id)
            # Resolve before any validation so a rejected request still records what it asked for.
            if request.document_ids is None:
                source = "inherited"
                previous = next((t.document_ids for t in reversed(snap.turns) if t.document_ids), [])
                requested.extend(previous)
            else:
                source = "explicit"
                requested.extend(dict.fromkeys(request.document_ids))
            prior = [t.query for t in snap.turns if t.query]
            retrieval_query = build_retrieval_query(prior, query)
            if len(retrieval_query) > self.settings.llm_max_question_chars:
                retrieval_query = retrieval_query[-self.settings.llm_max_question_chars :]

            selected: list[str] = []
            with stage_span("document_selection") as meta:
                selected, documents = self._select_documents(requested)
                meta["document_ids"] = selected
                meta["document_labels"] = [d.filename for d in documents]
                meta["selection_source"] = source
                meta["document_count"] = len(selected)
                meta["ready_document_count"] = len(selected)

            answer: QAAnswerResponse | None = None
            error_code = None
            error = None
            try:
                answer = self.qa.answer(
                    QAAnswerRequest(
                        query=retrieval_query,
                        document_ids=selected,
                        retrieval_mode="rerank",
                    )
                )
                # Keep the user-facing question as the original prompt, not the retrieval rewrite.
                answer.question = query
                with stage_span(
                    "final_response",
                    {
                        "answer_status": answer.status.value,
                        "citation_count": len(answer.citations),
                        "evidence_count": len(answer.evidence_ids),
                    },
                ):
                    pass
            except AppError as exc:
                error_code = exc.code
                error = redact_text(exc.message)
                skip_remaining(stages, failed_already=True)
                raise
            turn = ConversationTurn(
                turn_id=turn_id,
                query=query,
                retrieval_query=retrieval_query,
                created_at=utc_now(),
                document_ids=selected,
                documents=documents,
                answer=answer,
                error_code=error_code,
                error=error,
                stages=snapshot_stages(),
            )
            self.conversations.append_turn(conversation_id, turn)
            publish_active("completed", answer=answer)
            emit_event(
                {
                    "event": "answer",
                    "turn_id": turn_id,
                    "answer": answer.model_dump(mode="json"),
                    "documents": [d.model_dump() for d in documents],
                }
            )
            emit_event({"event": "run_finished", "turn_id": turn_id, "status": "completed"})
            return turn
        except AppError as exc:
            skip_remaining(stages, failed_already=True)
            turn = ConversationTurn(
                turn_id=turn_id,
                query=(request.query or "").strip(),
                retrieval_query=(request.query or "").strip(),
                created_at=utc_now(),
                document_ids=requested,
                documents=documents,
                error_code=exc.code,
                error=redact_text(exc.message),
                stages=snapshot_stages(),
            )
            try:
                self.conversations.append_turn(conversation_id, turn)
            except AppError:
                pass
            publish_active("failed", error_code=exc.code, error=redact_text(exc.message))
            emit_event({"event": "run_finished", "turn_id": turn_id, "status": "failed"})
            raise
        finally:
            reset_sink(token)

    def _select_documents(self, requested: list[str]) -> tuple[list[str], list[SelectedDocument]]:
        """Validate an explicit selection. Never widens to "all documents".

        The application has no authentication or per-user ownership (localhost, single
        user), so "belongs to the caller" means "exists in this document store".
        """
        known = {meta.document_id: meta for meta in self.store.list_metadata()}

        def is_ready(document_id: str) -> bool:
            pipeline = build_pipeline(self.store, known[document_id])
            return pipeline.bm25.state == "recorded" and pipeline.dense.state == "recorded"

        if not requested:
            if not any(is_ready(doc_id) for doc_id in known):
                raise AppError(
                    "documents_not_ready",
                    "Upload and prepare at least one PDF before asking a question.",
                    status_code=409,
                )
            raise AppError(
                "document_selection_required",
                "Select at least one indexed document for this question.",
                status_code=400,
            )
        unknown = [doc_id for doc_id in requested if doc_id not in known]
        if unknown:
            raise AppError(
                "document_not_found",
                "Selected documents do not exist: " + ", ".join(unknown),
                status_code=404,
                details={"document_ids": unknown},
            )
        missing = [doc_id for doc_id in requested if not is_ready(doc_id)]
        if missing:
            names = ", ".join(safe_document_label(known[d].original_filename) for d in missing)
            raise AppError(
                "documents_not_ready",
                "Selected documents are not prepared for question answering: " + names,
                status_code=409,
                details={"document_ids": missing},
            )
        documents = [
            SelectedDocument(
                document_id=doc_id,
                filename=safe_document_label(known[doc_id].original_filename),
            )
            for doc_id in requested
        ]
        return list(requested), documents


def skip_remaining(stages: dict[str, dict[str, Any]], *, failed_already: bool) -> None:
    for stage, item in stages.items():
        if item.get("status") == "pending":
            skip_stage(stage, "earlier stage failed" if failed_already else "not reached")
            stages[stage] = {**item, "status": "skipped", "metadata": {**(item.get("metadata") or {}), "reason": "earlier stage failed" if failed_already else "not reached"}}
