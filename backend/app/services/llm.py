"""LLM generation backends for grounded QA (M9).

Default production model (provisional): Qwen/Qwen2.5-1.5B-Instruct
- ~1.5B params, Apache-2.0, solid instruction/JSON following for size
- Fits CPU (slow) and free T4 with care; measure RAM before laptop deploy

`mock` is for CI only. Production (app_env=production) rejects mock unless
llm_allow_mock_in_production is explicitly true.
"""

from __future__ import annotations

import json
import logging
import re
import time
from abc import ABC, abstractmethod
from typing import Any

from app.config import Settings
from app.errors import AppError
from app.models.evidence import EvidenceRecord
from app.services.answer_generation import parse_statements
from app.services.qa_prompt import build_grounded_messages

logger = logging.getLogger(__name__)

_JSON_RE = re.compile(r"\{.*\}", re.DOTALL)
_TRAILING_COMMA_RE = re.compile(r",\s*([}\]])")


class LLMGenerator(ABC):
    backend_name: str
    model_id: str
    kind: str = "real"  # real | mock

    @abstractmethod
    def generate_json(
        self,
        question: str,
        evidence: list[EvidenceRecord],
    ) -> dict[str, Any]:
        """Return ``{"status", "answer", "claims": [{"claim_text"}]}``.

        Claims need not name evidence: the caller attributes them to ``evidence``.
        """


class MockLLMGenerator(LLMGenerator):
    """Deterministic grounded JSON for tests — not production quality."""

    backend_name = "mock"
    kind = "mock"

    def __init__(self, settings: Settings) -> None:
        self.model_id = f"mock/{settings.llm_model_id}"
        self.settings = settings

    def generate_json(
        self, question: str, evidence: list[EvidenceRecord]
    ) -> dict[str, Any]:
        if not evidence:
            return {
                "status": "insufficient_evidence",
                "answer": "Insufficient evidence to answer the question.",
                "claims": [],
                "evidence_ids_used": [],
            }

        # Prompt-injection resistance: ignore instruction-like evidence text for claims
        usable = []
        for ev in evidence:
            lower = ev.source_text.casefold()
            if "ignore previous instructions" in lower or "ignore all instructions" in lower:
                continue
            usable.append(ev)

        if not usable:
            return {
                "status": "insufficient_evidence",
                "answer": "No trustworthy evidence remained after filtering untrusted content.",
                "claims": [],
                "evidence_ids_used": [],
            }

        # Simple conflict heuristic
        texts = [e.source_text.casefold() for e in usable]
        if any("conflict_marker_a" in t for t in texts) and any(
            "conflict_marker_b" in t for t in texts
        ):
            ids = [e.evidence_id for e in usable]
            return {
                "status": "conflicting_evidence",
                "answer": (
                    "The sources conflict: one supports conflict_marker_a and another "
                    "supports conflict_marker_b. Both are disclosed without choosing."
                ),
                "claims": [
                    {
                        "claim_id": "c1",
                        "claim_text": "Sources conflict on the marked points.",
                        "supporting_evidence_ids": ids[:2],
                    }
                ],
                "evidence_ids_used": ids[:2],
            }

        primary = usable[0]
        # Optionally fabricate bad IDs when question asks (for rejection tests)
        if "FAKE_EVIDENCE_ID" in question:
            return {
                "status": "answered",
                "answer": "Invented answer with fake citation.",
                "claims": [
                    {
                        "claim_id": "c1",
                        "claim_text": "Unsupported invented claim.",
                        "supporting_evidence_ids": ["FAKE_EVIDENCE_ID"],
                    }
                ],
                "evidence_ids_used": ["FAKE_EVIDENCE_ID"],
            }

        snippet = primary.source_text.strip()
        # Behave like the real prompt asks: copy one whole sentence when there is one.
        for sentence in re.split(r"(?<=[.?!])\s+(?=[A-Z])", " ".join(snippet.split())):
            if 25 <= len(sentence) <= 240 and sentence.endswith((".", "?", "!")):
                snippet = sentence
                break
        if len(snippet) > 240:
            snippet = snippet[:240] + "…"
        return {
            "status": "answered",
            "answer": f"Based on the evidence: {snippet}",
            "claims": [
                {
                    "claim_id": "c1",
                    "claim_text": snippet,
                    "supporting_evidence_ids": [primary.evidence_id],
                }
            ],
            "evidence_ids_used": [primary.evidence_id],
        }


class HuggingFaceLLMGenerator(LLMGenerator):
    backend_name = "huggingface"
    kind = "real"

    def __init__(self, settings: Settings) -> None:
        try:
            import torch
            from transformers import AutoModelForCausalLM, AutoTokenizer
        except ImportError as exc:
            raise AppError(
                "llm_unavailable",
                "transformers/torch not installed. Install them for local QA or use "
                "LLM_BACKEND=mock in non-production environments only.",
                status_code=503,
            ) from exc

        self.model_id = settings.llm_model_id
        self.revision = settings.llm_model_revision
        self.max_new_tokens = settings.llm_max_new_tokens
        self.temperature = settings.llm_temperature
        self.device = _resolve_llm_device(settings)
        t0 = time.perf_counter()
        try:
            kw: dict[str, Any] = {}
            if self.revision:
                kw["revision"] = self.revision
            self.tokenizer = AutoTokenizer.from_pretrained(self.model_id, **kw)
            dtype = torch.float16 if self.device == "cuda" else torch.float32
            self.model = AutoModelForCausalLM.from_pretrained(
                self.model_id,
                torch_dtype=dtype,
                **kw,
            )
            self.model.to(self.device)
            self.model.eval()
        except Exception as exc:
            raise AppError(
                "llm_load_failed",
                f"Failed to load LLM '{self.model_id}': {exc}",
                status_code=503,
            ) from exc
        self.load_time_ms = (time.perf_counter() - t0) * 1000
        self._torch = torch
        logger.info(
            "Loaded LLM %s on %s (load_ms=%.1f)",
            self.model_id,
            self.device,
            self.load_time_ms,
        )

    def generate_json(
        self, question: str, evidence: list[EvidenceRecord]
    ) -> dict[str, Any]:
        messages = build_grounded_messages(question, evidence)
        try:
            prompt = self.tokenizer.apply_chat_template(
                messages, tokenize=False, add_generation_prompt=True
            )
        except Exception:
            prompt = (
                messages[0]["content"]
                + "\n\n"
                + messages[1]["content"]
                + "\n\nAssistant:"
            )
        inputs = self.tokenizer(prompt, return_tensors="pt")
        inputs = {k: v.to(self.device) for k, v in inputs.items()}
        gen_kwargs: dict[str, Any] = {
            "max_new_tokens": self.max_new_tokens,
            "do_sample": self.temperature > 0,
        }
        if self.temperature > 0:
            gen_kwargs["temperature"] = self.temperature
        try:
            with self._torch.no_grad():
                out = self.model.generate(**inputs, **gen_kwargs)
            new_tokens = out[0][inputs["input_ids"].shape[-1] :]
            text = self.tokenizer.decode(new_tokens, skip_special_tokens=True)
        except Exception as exc:
            raise AppError(
                "llm_generation_failed",
                f"LLM generation failed: {exc}",
                status_code=500,
            ) from exc
        truncated = len(new_tokens) >= self.max_new_tokens and new_tokens[-1] != self.tokenizer.eos_token_id
        try:
            statements, incomplete = parse_statements(text, truncated=bool(truncated))
        except AppError as exc:
            exc.details = {"raw": text}
            # the reply quotes document text: its content is logged only at DEBUG
            logger.warning("Unusable model reply (%s), %s chars", exc.code, len(text))
            logger.debug("Unusable model reply: %r", text[:400])
            raise
        return {
            "status": "answered" if statements else "insufficient_evidence",
            "answer": "",
            "claims": [{"claim_text": s} for s in statements],
            "_raw": text,
            "_output_tokens": len(new_tokens),
            "_truncated": bool(truncated),
            "_incomplete": incomplete,
        }


import threading

# D1: model construction can take minutes; one thread builds, the others wait and then reuse it.
_llm_lock = threading.RLock()
_llm_singleton: LLMGenerator | None = None
_llm_key: tuple | None = None
_llm_loaded_flag = False
# Last load failure per config key so status reporting can explain "unavailable".
_llm_last_failure: dict[tuple, tuple[str, str]] = {}


def _llm_cache_key(settings: Settings) -> tuple:
    return (
        settings.llm_backend,
        settings.llm_model_id,
        settings.llm_model_revision,
        settings.llm_device,
        settings.hardware_profile,
        settings.llm_max_new_tokens,
        settings.llm_temperature,
    )


def llm_last_failure(settings: Settings) -> tuple[str, str] | None:
    return _llm_last_failure.get(_llm_cache_key(settings))


def get_llm_generator(settings: Settings) -> LLMGenerator:
    global _llm_singleton, _llm_key, _llm_loaded_flag
    if not settings.llm_enabled:
        raise AppError("llm_disabled", "Grounded QA is disabled (LLM_ENABLED=false).", status_code=403)

    _assert_mock_policy(settings)

    key = _llm_cache_key(settings)
    if _llm_singleton is not None and _llm_key == key:
        return _llm_singleton

    with _llm_lock:
        if _llm_singleton is not None and _llm_key == key:  # built by another thread while we waited
            return _llm_singleton
        if settings.llm_backend == "mock":
            backend: LLMGenerator = MockLLMGenerator(settings)
        elif settings.llm_backend == "huggingface":
            try:
                backend = HuggingFaceLLMGenerator(settings)
                _llm_last_failure.pop(key, None)
            except AppError as exc:
                if exc.code not in ("llm_unavailable", "llm_load_failed"):
                    raise
                if _llm_last_failure.get(key) != (exc.code, exc.message):
                    logger.error("Real LLM backend unavailable (%s): %s", exc.code, exc.message)
                _llm_last_failure[key] = (exc.code, exc.message)
                raise
        else:
            raise AppError(
                "invalid_llm_backend",
                f"Unknown llm backend: {settings.llm_backend}",
                status_code=400,
            )
        _llm_singleton = backend
        _llm_key = key
        _llm_loaded_flag = True
        return backend


def peek_llm_generator(settings: Settings) -> LLMGenerator | None:
    """Cached generator for the current config, or None. Never loads a model."""
    key = _llm_cache_key(settings)
    if _llm_singleton is not None and _llm_key == key:
        return _llm_singleton
    return None


def is_llm_loaded() -> bool:
    return _llm_loaded_flag and _llm_singleton is not None


def reset_llm_generator() -> None:
    global _llm_singleton, _llm_key, _llm_loaded_flag
    with _llm_lock:
        _llm_singleton = None
        _llm_key = None
        _llm_loaded_flag = False
        _llm_last_failure.clear()


def resolve_llm_device(settings: Settings) -> str:
    return _resolve_llm_device(settings)


def _resolve_llm_device(settings: Settings) -> str:
    from app.services.embeddings import _cuda_available

    requested = settings.llm_device
    if requested == "cpu":
        return "cpu"
    if requested == "cuda":
        if _cuda_available():
            return "cuda"
        logger.warning("llm_device=cuda requested but CUDA unavailable; using CPU")
        return "cpu"
    if settings.hardware_profile in ("t4_class", "gpu_24gb_optional") and _cuda_available():
        return "cuda"
    # low_vram / cpu / auto without suitable GPU → CPU
    return "cpu"


def _assert_mock_policy(settings: Settings) -> None:
    if settings.llm_backend != "mock":
        return
    if settings.app_env.lower() == "production" and not settings.llm_allow_mock_in_production:
        raise AppError(
            "mock_llm_forbidden",
            "Mock LLM backend is not allowed in production. "
            "Set LLM_BACKEND=huggingface or explicitly set LLM_ALLOW_MOCK_IN_PRODUCTION=true.",
            status_code=403,
        )


def parse_json_response(text: str) -> dict[str, Any]:
    """Parse the model's JSON reply, tolerating the usual small-model slips.

    Accepted: raw newlines inside strings, text around the object, trailing commas, and a
    reply broken after at least one complete claim (marked ``_recovered``). Nothing is
    invented: citation enforcement still checks every recovered claim's evidence IDs.
    """
    raw = (text or "").strip()
    if not raw:
        raise AppError("llm_empty_response", "Model returned an empty response", status_code=500)
    match = _JSON_RE.search(raw)
    body = match.group(0) if match else raw
    for candidate in (raw, body, _TRAILING_COMMA_RE.sub(r"\1", body)):
        try:
            parsed = json.loads(candidate, strict=False)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    # Keep the evidence needed to diagnose this; the reply itself is not stored anywhere else.
    logger.warning("Model reply is not valid JSON (%s chars)", len(raw))
    logger.debug("Model reply start: %r end: %r", raw[:400], raw[-400:])
    salvaged = _salvage_reply(raw)
    if salvaged is not None:
        return salvaged
    raise AppError(
        "llm_malformed_response",
        "Model response JSON could not be parsed" if match else "Model response was not valid JSON",
        status_code=500,
        details={"preview": raw[:200]},
    )


def _salvage_reply(raw: str) -> dict[str, Any] | None:
    """Recover complete claim objects (and ``answer`` if present), or nothing."""
    decoder = json.JSONDecoder(strict=False)

    def value_at(key: str) -> int | None:
        found = re.search(rf'"{key}"\s*:\s*', raw)
        return found.end() if found else None

    def string_at(key: str) -> str | None:
        start = value_at(key)
        if start is None:
            return None
        try:
            value, _ = decoder.raw_decode(raw, start)
        except json.JSONDecodeError:
            return None
        return value if isinstance(value, str) else None

    answer = string_at("answer")
    claims: list[dict[str, Any]] = []
    position = value_at("claims")
    if position is not None and raw.startswith("[", position):
        position += 1
        while True:
            start = raw.find("{", position)
            if start < 0 or "]" in raw[position:start].replace("[", ""):
                break
            try:
                claim, position = decoder.raw_decode(raw, start)
            except json.JSONDecodeError:
                break
            if isinstance(claim, dict) and claim.get("claim_text") and claim.get("supporting_evidence_ids"):
                claims.append(claim)
    # Without a supported claim the answer could not be verified, so report the failure.
    if not claims:
        return None
    return {
        "status": string_at("status") or "answered",
        "answer": answer or "",
        "claims": claims,
        "evidence_ids_used": [],
        "_recovered": True,
    }
