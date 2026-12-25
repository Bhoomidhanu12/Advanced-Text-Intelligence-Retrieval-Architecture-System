"""Grounded question answering APIs (M9) + agentic QA (M10)."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends

from app.api.dependencies import build_evidence_service, get_store
from app.redaction import redact_model_id, redact_text
from app.config import Settings, get_settings
from app.models.agent import (
    AgentExecutionTrace,
    AgenticConfigStatusResponse,
    AgenticQARequest,
    AgenticQAResponse,
)
from app.services.backend_status import llm_status
from app.models.qa import QAAnswerRequest, QAAnswerResponse, QAModelStatusResponse
from app.services.agent.orchestrator import AgenticOrchestrator
from app.services.agent.trace_store import AgentTraceStore
from app.services.evidence_service import EvidenceService
from app.services.llm import is_llm_loaded, resolve_llm_device
from app.services.qa_service import GroundedQAService
from app.services.storage import DocumentStore

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/qa", tags=["qa"])


def get_evidence_and_qa(
    settings: Settings = Depends(get_settings),
    store: DocumentStore = Depends(get_store),
) -> tuple[EvidenceService, GroundedQAService]:
    evidence = build_evidence_service(settings, store)
    return evidence, GroundedQAService(settings, evidence)


def get_qa_service(
    settings: Settings = Depends(get_settings),
    store: DocumentStore = Depends(get_store),
) -> GroundedQAService:
    _, qa = get_evidence_and_qa(settings, store)
    return qa


def get_agent_orchestrator(
    settings: Settings = Depends(get_settings),
    store: DocumentStore = Depends(get_store),
) -> AgenticOrchestrator:
    evidence, qa = get_evidence_and_qa(settings, store)
    return AgenticOrchestrator(
        settings,
        evidence,
        qa,
        AgentTraceStore(settings),
    )


@router.post("/answer", response_model=QAAnswerResponse)
def answer_question(
    body: QAAnswerRequest,
    service: GroundedQAService = Depends(get_qa_service),
) -> QAAnswerResponse:
    logger.info(
        "QA answer query_len=%s mode=%s evidence_top_k=%s",
        len(body.query),
        body.retrieval_mode,
        body.evidence_top_k,
    )
    return service.answer(body)


@router.post("/agentic", response_model=AgenticQAResponse)
def agentic_answer(
    body: AgenticQARequest,
    orchestrator: AgenticOrchestrator = Depends(get_agent_orchestrator),
) -> AgenticQAResponse:
    logger.info(
        "Agentic QA query_len=%s mode=%s max_iter=%s",
        len(body.query),
        body.retrieval_mode,
        body.max_iterations,
    )
    return orchestrator.run(body)


@router.get("/agentic/config", response_model=AgenticConfigStatusResponse)
def agentic_config_status(settings: Settings = Depends(get_settings)) -> AgenticConfigStatusResponse:
    return AgenticConfigStatusResponse(
        enabled=settings.agent_enabled,
        max_iterations=settings.agent_max_iterations,
        max_subquestions=settings.agent_max_subquestions,
        max_retrieval_actions=settings.agent_max_retrieval_actions,
        max_candidates_per_retrieval=settings.agent_max_candidates_per_retrieval,
        max_evidence_records=settings.agent_max_evidence_records,
        max_generation_calls=settings.agent_max_generation_calls,
        max_verify_attempts=settings.agent_max_verify_attempts,
        timeout_seconds=settings.agent_timeout_seconds,
        verifier_backend=settings.agent_verifier_backend,
        min_claim_overlap=settings.agent_min_claim_overlap,
        default_retrieval_mode="hybrid",
        llm_backend=settings.llm_backend,
        llm_model_id=redact_model_id(settings.llm_model_id),
        capabilities={
            "decomposition": True,
            "iterative_retrieval": True,
            "claim_verification": True,
            "audit_traces": True,
            "web_search": False,
            "unbounded_agents": False,
            "paid_apis": False,
        },
    )


@router.get("/agentic/{execution_id}", response_model=AgentExecutionTrace)
def get_agentic_trace(
    execution_id: str,
    settings: Settings = Depends(get_settings),
) -> AgentExecutionTrace:
    return AgentTraceStore(settings).get(execution_id)


@router.get("/model", response_model=QAModelStatusResponse)
def qa_model_status(settings: Settings = Depends(get_settings)) -> QAModelStatusResponse:
    info = llm_status(settings)
    return QAModelStatusResponse(
        enabled=settings.llm_enabled,
        backend=settings.llm_backend,
        model_id=redact_model_id(settings.llm_model_id),
        model_revision=settings.llm_model_revision,
        device_resolved=resolve_llm_device(settings),
        loaded=is_llm_loaded(),
        max_new_tokens=settings.llm_max_new_tokens,
        temperature=settings.llm_temperature,
        max_evidence_count=settings.llm_max_evidence_count,
        max_evidence_chars=settings.llm_max_evidence_chars,
        max_question_chars=settings.llm_max_question_chars,
        app_env=settings.app_env,
        mock_allowed=settings.app_env.lower() != "production"
        or settings.llm_allow_mock_in_production,
        backend_kind=info.kind,
        effective_model_id=redact_model_id(info.model_id),
        model_state=info.state,
        backend_error=redact_text(info.error),
    )
