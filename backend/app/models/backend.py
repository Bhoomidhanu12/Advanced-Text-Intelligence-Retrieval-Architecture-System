"""Effective backend reporting models (Honest Backends hardening).

`kind` describes what actually ran (or would run), never just what was configured:
- real:        a real model implementation (sentence-transformers / cross-encoder / HF LLM)
- mock:        deterministic test double; output is NOT model inference
- unavailable: configured real backend that cannot load (missing package / model)
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.redaction import redact_model_id, redact_text

BackendKind = Literal["real", "mock", "unavailable"]
BackendComponent = Literal["embedding", "reranker", "llm"]
BackendState = Literal["loaded", "not_loaded", "unavailable", "disabled"]


class BackendInfo(BaseModel):
    component: BackendComponent
    kind: BackendKind
    state: BackendState
    # Effective implementation name: sentence_transformers | cross_encoder | huggingface | mock | unavailable
    backend: str
    configured_backend: str
    # Effective model id when an instance exists; otherwise the configured id (see identity_source)
    model_id: str
    configured_model_id: str
    model_revision: str | None = None
    device: str | None = None
    model_loaded: bool = False
    identity_source: Literal["instance", "configuration"] = "instance"
    error_code: str | None = None
    error: str | None = None
    # Runtime inference outcome since process start (None until the first call)
    inference_calls: int = 0
    inference_failures: int = 0
    inference_succeeded: bool | None = None
    last_error: str | None = None

    @field_validator("error", "last_error", mode="after")
    @classmethod
    def _redact_error_text(cls, v: str | None) -> str | None:
        return redact_text(v)

    @field_validator("model_id", "configured_model_id", mode="after")
    @classmethod
    def _redact_local_model_path(cls, v: str) -> str:
        return redact_model_id(v) or v


class BackendReport(BaseModel):
    backends: list[BackendInfo] = Field(default_factory=list)
    all_real: bool = False
    any_mock: bool = False
    any_unavailable: bool = False
    mode: str = ""
    note: str = (
        "kind reflects the effective backend. 'mock' output is deterministic test data, "
        "not model inference. model_loaded=false means the model has not been loaded in "
        "this process yet (status probes never load or download models)."
    )
