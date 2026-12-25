"""Server-owned provenance, conservative support checks, parsing and coverage."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.errors import AppError
from app.models.evidence import EvidenceRecord, EvidenceValidationStatus
from app.models.qa import ClaimSupportStatus as S
from app.services.answer_compose import assess_claims
from app.services.answer_generation import Outcome, Unit, parse_statements, run_unit, run_units
from app.services.claim_support import assess_claim, quotes
from app.services.evidence_service import EvidenceService
from app.services.llm import HuggingFaceLLMGenerator, get_llm_generator
from app.services.pipeline_events import accumulate_stages, bind_sink, reset_sink, stage_span
from app.api.qa import get_evidence_and_qa
from app.services.storage import DocumentStore
from app.models.qa import QAAnswerRequest
from tests.test_answer_quality_audit import MULTI_PART, _prepare

PASSAGE = (
    "3.1\nEncoder Stacks\nThe encoder is composed of a stack of N = 6 identical layers. "
    "The Transformer can be trained significantly faster than recurrent architec-\ntures. "
    "We do not use any recurrence in the model."
)
SENTENCE = "The Transformer can be trained significantly faster than recurrent architectures."
OTHER = "Positional encodings are added to the input embeddings of the encoder."


def _ev(eid: str, text: str = PASSAGE, **kw) -> EvidenceRecord:
    fields = dict(evidence_id=eid, document_id="doc", chunk_id=f"chunk-{eid}", source_text=text,
                  physical_page_indices=[2], text_hash=f"hash-{eid}", extraction_mode="chunk",
                  validation_status=EvidenceValidationStatus.valid)
    return EvidenceRecord(**{**fields, **kw})


class Scripted:
    backend_name, model_id, kind = "mock", "scripted", "mock"

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def generate_json(self, question, evidence):
        self.calls.append((question, [e.evidence_id for e in evidence]))
        reply = self.replies.pop(0) if self.replies else []
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, dict):
            return reply
        return {"status": "answered" if reply else "insufficient_evidence", "claims": [{"claim_text": x} for x in reply]}


# ------------------------------------------------------------------ provenance


def test_server_attaches_exactly_the_supplied_passages() -> None:
    outcome = Outcome()
    llm = Scripted(["One."], ["Two."])
    run_units(llm, [Unit(1, "q1", [_ev("a")]), Unit(2, "q2", [_ev("b"), _ev("c")])], budget_seconds=60)
    run_unit(Scripted(["Three."]), Unit(1, "q", [_ev("a")]), outcome)
    assert outcome.claims == [{"claim_id": "c1", "claim_text": "Three.", "supporting_evidence_ids": ["a"], "part": 1}]
    assert outcome.records[0].evidence_ids == ["a"]


@pytest.mark.parametrize("named", [["nope"], ["other-document-evidence"]])
def test_references_outside_the_call_are_rejected_and_kept_for_diagnostics(named) -> None:
    outcome = Outcome()
    reply = {"status": "answered", "claims": [{"claim_text": "Claim.", "supporting_evidence_ids": named}]}
    run_unit(Scripted(reply), Unit(1, "q", [_ev("a")]), outcome)
    assert not outcome.claims
    assert outcome.withheld[0].claim_text == "Claim." and outcome.withheld[0].evidence_ids == named


def test_references_carry_the_exact_supplied_text_and_never_invent_metadata() -> None:
    sent = {"a": _ev("a", physical_page_indices=[], chunk_id="")}
    outcome = Outcome()
    run_unit(Scripted([SENTENCE]), Unit(None, "q", list(sent.values())), outcome)
    from app.models.qa import AnswerClaim

    claims, _withheld, _conflict = assess_claims([AnswerClaim(**outcome.claims[0])], sent, [])
    (ref,) = claims[0].evidence_refs
    assert (ref.text, ref.text_hash, ref.document_id) == (PASSAGE, "hash-a", "doc")
    assert ref.chunk_id == "" and ref.physical_page_indices == [] and claims[0].citation_ids == []


def test_one_statement_from_two_passages_keeps_both() -> None:
    from app.models.qa import AnswerClaim

    sent = {"a": _ev("a"), "b": _ev("b")}
    claims = [AnswerClaim(claim_id=f"c{i}", claim_text=SENTENCE, supporting_evidence_ids=[e], part=i)
              for i, e in enumerate(sent, start=1)]
    shown, _withheld, _conflict = assess_claims(claims, sent, [])
    assert len(shown) == 1 and [r.evidence_id for r in shown[0].evidence_refs] == ["a", "b"]
    assert shown[0].also_parts == [2]


# ------------------------------------------------------------------ support


@pytest.mark.parametrize(
    "claim, status",
    [
        (SENTENCE, S.fully_supported),
        ("The encoder is composed of a stack of N = 6 identical layers.", S.fully_supported),  # after a heading
        (SENTENCE[:-1] + ", and it uses far less memory.", S.partially_supported),
        ("Training the model is quicker.", S.unverified),  # paraphrase
        ("The Transformer uses less memory than recurrent architectures.", S.unverified),  # plausible, absent
        ("The Transformer can be trained faster because it has fewer parameters.", S.unverified),  # added explanation
        ("The Transformer cannot be trained significantly faster than recurrent architectures.", S.contradicted),
        ("We do use any recurrence in the model.", S.contradicted),
        ("The Transformer is slower to train than recurrent architectures.", S.unverified),  # opposite meaning
        ("The encoder is composed of a stack of N = 8 identical layers.", S.unsupported),  # wrong number
        ("This is explained on page 99 of the paper.", S.unsupported),  # invented page reference
    ],
)
def test_support_statuses(claim: str, status: S) -> None:
    assert assess_claim(claim, [_ev("a")]).status == status


def test_facts_combined_from_two_passages_are_not_verified() -> None:
    combined = "Positional encodings make the Transformer train faster than recurrent architectures."
    assert assess_claim(combined, [_ev("a"), _ev("b", OTHER)]).status == S.unverified


@pytest.mark.parametrize(
    "fragment",
    [
        "use any recurrence in the model.",  # drops "We do not"
        "The Transformer can be trained significantly faster",  # stops mid-sentence
        "Recurrent layers are used in the decoder stack.",
    ],
)
def test_fragments_do_not_count_as_quotations(fragment: str) -> None:
    assert not quotes(fragment, PASSAGE)


def test_an_opening_fragment_of_a_cut_passage_is_not_a_quotation() -> None:
    assert not quotes("Significantly faster than recurrent architectures.", "significantly faster than recurrent architectures. Next.")


def test_formula_lines_can_be_quoted() -> None:
    passage = "We use sine functions:\nPE(pos,2i) = sin(pos/10000^(2i/d))\nwhere pos is the position."
    assert quotes("PE(pos,2i) = sin(pos/10000^(2i/d))", passage)


# ------------------------------------------------------------------ parsing


def test_latex_and_multiline_replies_are_plain_text() -> None:
    reply = "- We scale by \\(\\frac{1}{\\sqrt{d_k}}\\) to keep gradients useful.\n- A second point that\nwraps over two lines."
    statements, incomplete = parse_statements(reply)
    assert statements == ["We scale by \\(\\frac{1}{\\sqrt{d_k}}\\) to keep gradients useful.", "A second point that wraps over two lines."]
    assert not incomplete
    assert parse_statements("First sentence here. Second sentence here.")[0] == ["First sentence here.", "Second sentence here."]


@pytest.mark.parametrize("reply", ["NOT_FOUND", " NOT_FOUND. ", "```\nNOT_FOUND\n```"])
def test_not_found_is_an_abstention(reply: str) -> None:
    assert parse_statements(reply) == ([], [])


@pytest.mark.parametrize("reply, code", [("", "llm_empty_response"), ("   ", "llm_empty_response"),
                                         ('{"status": "answ', "llm_malformed_response"), ("- \n- ?", "llm_malformed_response")])
def test_unusable_replies_are_errors_not_answers(reply: str, code: str) -> None:
    with pytest.raises(AppError) as exc:
        parse_statements(reply)
    assert exc.value.code == code


def test_a_cut_off_statement_is_set_aside() -> None:
    statements, incomplete = parse_statements("- A complete one.\n- This one stops mid", truncated=True)
    assert statements == ["A complete one."] and incomplete == ["This one stops mid"]


def _real_adapter(reply: str, tokens: int, limit: int = 8):
    """The Hugging Face adapter's own code around a stand-in tokenizer and model."""
    torch = pytest.importorskip("torch")

    class Tokenizer:
        eos_token_id = 0

        def apply_chat_template(self, messages, **_):
            return "prompt"

        def __call__(self, prompt, return_tensors):
            return {"input_ids": torch.tensor([[1, 2]])}

        def decode(self, ids, **_):
            return reply

    llm = HuggingFaceLLMGenerator.__new__(HuggingFaceLLMGenerator)
    llm.tokenizer, llm._torch, llm.device, llm.temperature, llm.max_new_tokens = Tokenizer(), torch, "cpu", 0.0, limit
    llm.model = SimpleNamespace(generate=lambda **_: torch.tensor([[1, 2] + [5] * tokens]))
    return llm


def test_the_real_adapter_detects_the_token_limit_and_keeps_raw_output() -> None:
    result = _real_adapter("- Done here.\n- Cut off he", tokens=8).generate_json("q", [_ev("a")])
    assert result["_truncated"] and [c["claim_text"] for c in result["claims"]] == ["Done here."]
    assert result["_incomplete"] == ["Cut off he"] and result["_raw"].startswith("- Done")
    assert not _real_adapter("- Done here.", tokens=3).generate_json("q", [_ev("a")])["_truncated"]
    with pytest.raises(AppError) as exc:
        _real_adapter("{broken", tokens=3).generate_json("q", [_ev("a")])
    assert exc.value.details == {"raw": "{broken"}


def test_one_failed_call_does_not_discard_the_others() -> None:
    error = AppError("llm_malformed_response", "bad reply", details={"raw": "{x"})
    outcome = run_units(Scripted(error, ["Fine."]), [Unit(1, "a", [_ev("a")]), Unit(2, "b", [_ev("b")])], budget_seconds=60)
    assert [c["claim_text"] for c in outcome.claims] == ["Fine."] and not outcome.all_failed
    assert (outcome.records[0].outcome, outcome.records[0].error_code, outcome.records[0].raw_output) == ("failed", "llm_malformed_response", "{x")


# ------------------------------------------------------------------ coverage through the API


def _ask(client: TestClient, settings, monkeypatch, llm: Scripted, question: str, pages=None):
    monkeypatch.setattr(get_llm_generator(settings), "generate_json", llm.generate_json)
    doc_id = _prepare(client, pages or [PASSAGE, OTHER])
    response = client.post("/api/qa/answer", json={"query": question, "document_ids": [doc_id]})
    assert response.status_code == 200, response.text
    return response.json()


def test_single_part_question_makes_one_call_per_passage(client, settings, monkeypatch) -> None:
    llm = Scripted([SENTENCE], [])
    body = _ask(client, settings, monkeypatch, llm, "Is the Transformer faster to train?")
    assert len(llm.calls) == len(body["prompt_evidence"]) == 2 and all(len(ids) == 1 for _q, ids in llm.calls)
    assert body["claims"][0]["support_status"] == "fully_supported" and body["coverage"] == []
    assert body["claims"][0]["supporting_evidence_ids"] == llm.calls[0][1]
    assert "(not verified)" not in body["answer"]


def test_multi_part_coverage_distinguishes_every_outcome(client, settings, monkeypatch) -> None:
    llm = Scripted([SENTENCE], ["A paraphrase of the second part."], [], [])
    extract = EvidenceService.extract

    def with_context(self, request):  # mock embeddings find too little for the bare comparison
        if request.query.startswith("how it differs"):
            request = request.model_copy(update={"query": "self-attention " + request.query})
        return extract(self, request)

    monkeypatch.setattr(EvidenceService, "extract", with_context)
    body = _ask(client, settings, monkeypatch, llm, MULTI_PART)
    assert [c["status"] for c in body["coverage"]] == ["answered", "support_not_established", "not_answered"]
    assert "A paraphrase" not in body["answer"]  # unverified statements are not displayed
    assert [(w["part"], w["support_status"]) for w in body["withheld_claims"]] == [(2, "unverified")]
    assert body["status"] == "answered" and body["metadata"]["generation_calls"] == len(llm.calls) == 5
    # Parts two and three got a second passage: neither had anything that could be shown.
    assert llm.calls[2][1] != llm.calls[4][1]


def test_missing_evidence_for_one_part(client, settings, monkeypatch) -> None:
    extract = EvidenceService.extract

    def nothing_for_part_two(self, request):
        result = extract(self, request)
        if "positional encoding" == request.query:
            return result.model_copy(update={"evidence": [], "citations": []})
        return result

    monkeypatch.setattr(EvidenceService, "extract", nothing_for_part_two)
    body = _ask(client, settings, monkeypatch, Scripted([SENTENCE], [OTHER]), MULTI_PART)
    assert body["coverage"][1]["status"] == "no_evidence"
    assert "No evidence was found for this part." in body["answer"]


def test_fully_unsupported_question_abstains(client, settings, monkeypatch) -> None:
    wrong = "The encoder is composed of a stack of N = 9 identical layers."
    body = _ask(client, settings, monkeypatch, Scripted([wrong], [wrong]), "How many encoder layers are there?")
    assert body["status"] == "insufficient_evidence" and not body["claims"] and not body["citations"]
    assert "9 identical" not in body["answer"]
    assert body["withheld_claims"][0]["support_status"] == "unsupported"


def test_no_evidence_means_no_model_call(client, settings, monkeypatch) -> None:
    llm = Scripted()
    monkeypatch.setattr(get_llm_generator(settings), "generate_json", llm.generate_json)
    doc_id = _prepare(client, [PASSAGE])
    body = client.post("/api/qa/answer", json={"query": "anything", "document_ids": [doc_id], "section_path_contains": "zzz"}).json()
    assert body["status"] == "insufficient_evidence" and not llm.calls


def test_call_limit_is_reported_per_part(client, settings, monkeypatch) -> None:
    monkeypatch.setattr(settings, "llm_max_generation_calls", 2)
    llm = Scripted([SENTENCE], [OTHER])
    body = _ask(client, settings, monkeypatch, llm, MULTI_PART)
    assert len(llm.calls) == 2 and "limit of 2 model calls" in body["coverage"][2]["reason"]


def test_agentic_claims_are_not_called_supported_on_word_overlap(client, settings, monkeypatch) -> None:
    monkeypatch.setattr(get_llm_generator(settings), "generate_json",
                        lambda q, e: {"status": "answered", "claims": [{"claim_text": "Transformer trained faster architectures."}]})
    doc_id = _prepare(client, [PASSAGE])
    body = client.post("/api/qa/agentic", json={"query": "Is the Transformer trained faster?", "document_ids": [doc_id]}).json()
    assert body["claims"] == [] and "trained faster architectures" not in body["answer"]
    assert [w["support_status"] for w in body["metadata"]["withheld_claims"]] == ["unverified"]


def test_repeated_searches_report_total_time_and_count() -> None:
    events: list[dict] = []
    token = bind_sink(events.append)
    try:
        with accumulate_stages():
            for _ in range(3):
                with stage_span("bm25_retrieval"):
                    pass
    finally:
        reset_sink(token)
    done = [e for e in events if e["status"] == "completed"]
    assert [e["metadata"]["search_count"] for e in done] == [1, 2, 3]
    assert done[-1]["duration_ms"] >= done[0]["duration_ms"]


def test_generation_stage_is_reported_failed_only_when_every_call_fails(client, settings, monkeypatch) -> None:
    def run(llm: Scripted) -> tuple[str, dict]:
        monkeypatch.setattr(get_llm_generator(settings), "generate_json", llm.generate_json)
        events: list[dict] = []
        token = bind_sink(events.append)
        try:
            _evidence_service, qa = get_evidence_and_qa(settings, DocumentStore(settings))
            body = qa.answer(QAAnswerRequest(query="Is the Transformer faster to train?", document_ids=[doc_id]))
        finally:
            reset_sink(token)
        stage = [e["status"] for e in events if e["stage"] == "answer_generation"][-1]
        return stage, body.model_dump(mode="json")

    doc_id = _prepare(client, [PASSAGE, OTHER])
    error = AppError("llm_generation_failed", "boom")
    stage, body = run(Scripted(error, error))
    assert (stage, body["status"], body["metadata"]["error_code"]) == ("failed", "generation_error", "llm_generation_failed")
    assert [r["outcome"] for r in body["generation_records"]] == ["failed", "failed"]
    stage, body = run(Scripted(error, [SENTENCE, OTHER]))
    assert (stage, body["status"]) == ("completed", "answered")
