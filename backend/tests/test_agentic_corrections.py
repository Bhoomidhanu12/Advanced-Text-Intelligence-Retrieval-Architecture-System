"""Pre-C2 backend corrections (mock backends only; no model download).

D1  generation failures must be reported as ``generation_error`` — never as ``insufficient_evidence``.
D2  the configured ``agent_max_iterations`` is a hard ceiling for requests and for what the config
    endpoint advertises; the absolute ceiling (10) stays enforced by request validation.
"""

from __future__ import annotations

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.errors import AppError
from app.services.llm import MockLLMGenerator

PAGE = "The author explains the central argument with clear reasoning."


def _prepare(client: TestClient, pages: list[str] | None = None) -> str:
    pages = pages or [PAGE]
    doc = pymupdf.open()
    for text in pages:
        doc.new_page().insert_text((72, 72), text)
    doc.set_toc([[1, f"Sec{i + 1}", i + 1] for i in range(len(pages))])
    data = doc.tobytes()
    doc.close()
    up = client.post("/api/documents", files={"file": ("a.pdf", data, "application/pdf")})
    assert up.status_code == 201
    doc_id = up.json()["document_id"]
    assert client.post(f"/api/documents/{doc_id}/parse").status_code == 200
    assert client.post(f"/api/documents/{doc_id}/chunks").status_code == 200
    assert client.post(f"/api/documents/{doc_id}/index").status_code == 200
    assert client.post(f"/api/documents/{doc_id}/dense-index").status_code == 200
    return doc_id


def _agent(client: TestClient, doc_id: str, **extra):
    return client.post("/api/qa/agentic", json={"query": PAGE, "document_ids": [doc_id], **extra})


# --------------------------------------------------------------------------- D1


@pytest.mark.parametrize(
    ("code", "status_code"),
    [
        ("llm_generation_failed", 500),
        ("llm_malformed_response", 500),
        ("llm_empty_response", 500),
    ],
)
def test_generation_failure_is_generation_error_not_insufficient(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, code: str, status_code: int
) -> None:
    doc_id = _prepare(client)

    def boom(self, question, evidence):  # noqa: ANN001
        raise AppError(code, "model said no", status_code=status_code)

    monkeypatch.setattr(MockLLMGenerator, "generate_json", boom)
    r = _agent(client, doc_id, max_iterations=3)
    assert r.status_code == 200, r.text
    body = r.json()

    assert body["status"] == "generation_error"
    assert body["stopping_reason"] == f"model_failure:{code}"
    assert body["claims"] == [] and body["citations"] == [] and body["verification_summaries"] == []
    assert body["answer"] == "Generation failed; no answer produced."
    # diagnostics preserved
    assert "model said no" in body["warnings"]
    assert body["evidence"], "retrieved evidence is still returned for inspection"
    assert body["retrieval_action_count"] >= 1
    assert body["metadata"]["model_metadata"]["generation_calls"] == 0
    assert body["metadata"]["model_metadata"]["llm_invoked"] is True  # the LLM was attempted
    llm = {b["component"]: b for b in body["backends"]}["llm"]
    assert llm["inference_succeeded"] is False and llm["inference_failures"] >= 1
    # the persisted trace agrees
    trace = client.get(f"/api/qa/agentic/{body['execution_id']}").json()
    assert trace["final_status"] == "generation_error"
    assert trace["stopping_reason"] == f"model_failure:{code}"


def test_empty_answer_text_is_generation_error(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    doc_id = _prepare(client)
    monkeypatch.setattr(
        MockLLMGenerator,
        "generate_json",
        lambda self, q, e: {"status": "answered", "answer": "   ", "claims": [], "evidence_ids_used": []},
    )
    body = _agent(client, doc_id).json()
    assert body["status"] == "generation_error"
    assert body["stopping_reason"] == "model_failure:llm_empty_response"
    assert "Model returned empty answer text" in body["warnings"]


def test_model_abstention_stays_insufficient_evidence(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """A model that *successfully* abstains is a genuine insufficiency, not a generation failure."""
    doc_id = _prepare(client)
    monkeypatch.setattr(
        MockLLMGenerator,
        "generate_json",
        lambda self, q, e: {
            "status": "insufficient_evidence",
            "answer": "The evidence does not say.",
            "claims": [],
            "evidence_ids_used": [],
        },
    )
    body = _agent(client, doc_id).json()
    assert body["status"] == "insufficient_evidence"
    assert not body["stopping_reason"].startswith("model_failure")
    assert body["metadata"]["model_metadata"]["generation_calls"] >= 1


def test_no_retrieved_evidence_stays_insufficient_and_model_not_invoked(client: TestClient) -> None:
    doc_id = _prepare(client)
    body = _agent(client, doc_id, section_path_contains="no-such-section-zzz", max_iterations=2).json()
    assert body["status"] == "insufficient_evidence"
    assert body["stopping_reason"] == "no_useful_retrieval_action"
    assert body["metadata"]["model_metadata"]["llm_invoked"] is False
    assert "llm" not in {b["component"] for b in body["backends"]}


def test_all_claims_unsupported_stays_insufficient_evidence(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Fabricated citations → claims removed by grounding → insufficient evidence (not a model failure)."""
    doc_id = _prepare(client)
    monkeypatch.setattr(
        MockLLMGenerator,
        "generate_json",
        lambda self, q, e: {
            "status": "answered",
            "answer": "Invented.",
            "claims": [{"claim_id": "c1", "claim_text": "Invented claim.", "supporting_evidence_ids": ["NOPE"]}],
            "evidence_ids_used": ["NOPE"],
        },
    )
    body = _agent(client, doc_id, max_iterations=1).json()
    assert body["status"] != "generation_error"
    assert body["claims"] == []
    assert body["metadata"]["model_metadata"]["generation_calls"] == 1


def test_model_unavailable_http_and_status_behaviour_is_unchanged(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    import sys

    doc_id = _prepare(client)
    monkeypatch.setitem(sys.modules, "transformers", None)
    monkeypatch.setenv("LLM_BACKEND", "huggingface")
    get_settings.cache_clear()
    from app.services.llm import reset_llm_generator

    reset_llm_generator()
    r = _agent(client, doc_id)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "generation_error"
    assert body["stopping_reason"] == "model_failure:llm_unavailable"
    assert {b["component"]: b for b in body["backends"]}["llm"]["kind"] == "unavailable"


def test_successful_run_is_unaffected(client: TestClient) -> None:
    doc_id = _prepare(client)
    body = _agent(client, doc_id).json()
    assert body["status"] == "answered"
    assert body["stopping_reason"] == "all_claims_verified"
    assert body["claims"] and body["metadata"]["model_metadata"]["generation_calls"] == 1


# --------------------------------------------------------------------------- D2


def _config_max(client: TestClient) -> int:
    return client.get("/api/qa/agentic/config").json()["max_iterations"]


def test_default_config_and_default_run_agree(client: TestClient) -> None:
    doc_id = _prepare(client)
    cfg = _config_max(client)
    assert cfg == get_settings().agent_max_iterations
    body = _agent(client, doc_id).json()
    assert body["metadata"]["max_iterations"] == cfg


def test_request_above_configured_maximum_is_422_with_standard_envelope(client: TestClient) -> None:
    doc_id = _prepare(client)
    cfg = _config_max(client)
    r = _agent(client, doc_id, max_iterations=cfg + 1)
    assert r.status_code == 422, r.text
    err = r.json()["error"]
    assert err["code"] == "validation_error"
    assert "max_iterations" in err["message"] and str(cfg) in err["message"]
    assert err["details"]["errors"][0]["loc"] == ["body", "max_iterations"]
    assert err["details"]["maximum"] == cfg
    # rejected before any execution: no trace, nothing recorded
    assert not list((get_settings().data_dir / "agent_traces").glob("*.json"))


def test_request_at_and_below_configured_maximum_still_work(client: TestClient) -> None:
    doc_id = _prepare(client)
    cfg = _config_max(client)
    for n in (1, cfg):
        r = _agent(client, doc_id, max_iterations=n)
        assert r.status_code == 200, r.text
        assert r.json()["metadata"]["max_iterations"] == n


def test_raising_the_configured_maximum_is_honoured_and_advertised(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_MAX_ITERATIONS", "5")
    get_settings.cache_clear()
    doc_id = _prepare(client)
    assert _config_max(client) == 5
    ok = _agent(client, doc_id, max_iterations=5)
    assert ok.status_code == 200 and ok.json()["metadata"]["max_iterations"] == 5
    assert _agent(client, doc_id, max_iterations=6).status_code == 422


def test_lowering_the_configured_maximum_is_enforced(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_MAX_ITERATIONS", "1")
    get_settings.cache_clear()
    doc_id = _prepare(client)
    assert _config_max(client) == 1
    assert _agent(client, doc_id, max_iterations=2).status_code == 422
    assert _agent(client, doc_id, max_iterations=1).status_code == 200


def test_absolute_ceiling_is_kept_at_validation_level(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_MAX_ITERATIONS", "10")  # the maximum the settings model accepts
    get_settings.cache_clear()
    doc_id = _prepare(client)
    assert _config_max(client) == 10
    r = _agent(client, doc_id, max_iterations=11)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"
    assert _agent(client, doc_id, max_iterations=0).status_code == 422
    assert _agent(client, doc_id, max_iterations=10).status_code == 200


def test_ceiling_errors_share_one_shape(client: TestClient) -> None:
    """Framework-level (11) and configured-ceiling (cfg+1) rejections have the same envelope keys."""
    doc_id = _prepare(client)
    a = _agent(client, doc_id, max_iterations=11).json()["error"]
    b = _agent(client, doc_id, max_iterations=_config_max(client) + 1).json()["error"]
    assert a["code"] == b["code"] == "validation_error"
    assert a["details"]["errors"][0]["loc"][-1] == b["details"]["errors"][0]["loc"][-1] == "max_iterations"
