"""Conversational QA request/response models."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.models.qa import QAAnswerResponse


class ConversationCreateResponse(BaseModel):
    conversation_id: str
    created_at: str


class ConversationAskRequest(BaseModel):
    query: str
    # None (omitted) inherits the previous turn's selection; [] is rejected.
    document_ids: list[str] | None = None


class SelectedDocument(BaseModel):
    document_id: str
    filename: str


class ConversationTurn(BaseModel):
    turn_id: str
    query: str
    retrieval_query: str
    created_at: str
    # Selection snapshot for this request; labels survive later deletion of a document.
    document_ids: list[str] = Field(default_factory=list)
    documents: list[SelectedDocument] = Field(default_factory=list)
    answer: QAAnswerResponse | None = None
    error_code: str | None = None
    error: str | None = None
    stages: list[dict[str, Any]] = Field(default_factory=list)


class ConversationRenameRequest(BaseModel):
    title: str = Field(min_length=1, max_length=120)


class ConversationSummary(BaseModel):
    conversation_id: str
    title: str
    created_at: str
    updated_at: str
    turn_count: int = 0
    running: bool = False


class ConversationListResponse(BaseModel):
    conversations: list[ConversationSummary] = Field(default_factory=list)


class ConversationActiveRun(BaseModel):
    turn_id: str | None = None
    query: str = ""
    status: str = "idle"
    document_ids: list[str] = Field(default_factory=list)
    documents: list[SelectedDocument] = Field(default_factory=list)
    stages: list[dict[str, Any]] = Field(default_factory=list)
    error_code: str | None = None
    error: str | None = None
    answer: QAAnswerResponse | None = None


class ConversationSnapshot(BaseModel):
    conversation_id: str
    # Set only when renamed; otherwise the list derives a title from the first question.
    title: str | None = None
    created_at: str
    updated_at: str
    turns: list[ConversationTurn] = Field(default_factory=list)
    active_run_id: str | None = None
    active_run: ConversationActiveRun | None = None
