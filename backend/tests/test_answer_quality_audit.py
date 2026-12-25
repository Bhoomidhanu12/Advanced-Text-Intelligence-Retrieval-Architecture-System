"""Answer quality: coverage, provenance and answer construction.

``xfail(strict=True)`` tests record what is still missing: nothing checks that a cited
passage supports its claim. They fail loudly once that changes.
"""

from __future__ import annotations

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.models.evidence import CitationRecord, EvidenceRecord, EvidenceValidationStatus
from app.models.qa import AnswerClaim, AnswerStatus, ClaimSupportStatus
from app.services.agent.claim_verifier import ClaimVerifier
from app.services.claim_support import assess_claim
from app.services.citations import format_citation_label
from app.services.llm import get_llm_generator, parse_json_response
from app.services.qa_prompt import build_grounded_messages, truncate_evidence_for_prompt
from app.services.qa_validate import enforce_grounding
from app.services.question_parts import current_question, identify_subquestions
from app.services.agent.query_decomposer import decompose_question
from app.services.conversation_service import build_retrieval_query
from app.services.evidence_service import EvidenceService

MULTI_PART = "Explain: 1. self-attention 2. positional encoding 3. how it differs from RNNs."
PASSAGE = "The Transformer can be trained significantly faster than recurrent architectures."


def _evidence(eid: str, text: str, page: int = 0) -> EvidenceRecord:
    return EvidenceRecord(
        evidence_id=eid,
        document_id="doc",
        chunk_id=f"chunk-{eid}",
        source_text=text,
        physical_page_indices=[page],
        text_hash="h",
        extraction_mode="chunk",
        validation_status=EvidenceValidationStatus.valid,
    )


def _citation(eid: str) -> CitationRecord:
    return CitationRecord(
        citation_id=f"cit-{eid}",
        evidence_id=eid,
        document_id="doc",
        chunk_id=f"chunk-{eid}",
        physical_page_indices=[0],
        display_label="x",
        validation_status=EvidenceValidationStatus.valid,
    )


def _enforce(claim_text: str, evidence: list[EvidenceRecord]):
    eid = evidence[0].evidence_id
    return enforce_grounding(
        status=AnswerStatus.answered,
        answer=claim_text,
        raw_claims=[{"claim_text": claim_text, "supporting_evidence_ids": [eid]}],
        evidence_ids_used=[eid],
        usable=evidence,
        citations_by_evidence={e.evidence_id: _citation(e.evidence_id) for e in evidence},
    )


# ------------------------------------------------------------------ truncation


def test_evidence_budget_is_a_total_shared_by_passages_in_rank_order() -> None:
    passages = [_evidence(f"e{i}", "x" * 1200, page=i) for i in range(3)]
    cut, warnings = truncate_evidence_for_prompt(passages, max_chars=3000)
    assert [len(e.source_text) for e in cut] == [1200, 1200, 600]
    assert any("e2" in w and "0:600" in w for w in warnings)
    # The stored records are untouched and the excerpt keeps its page provenance.
    assert [len(e.source_text) for e in passages] == [1200, 1200, 1200]
    assert cut[2].physical_page_indices == [2] and cut[2].evidence_id == "e2"

    whole, no_warnings = truncate_evidence_for_prompt(passages, max_chars=3600)
    assert [len(e.source_text) for e in whole] == [1200, 1200, 1200] and not no_warnings
    five = [_evidence(f"f{i}", "x" * 1200) for i in range(5)]
    assert truncate_evidence_for_prompt(five, max_chars=6000)[1] == []


def test_a_passage_past_the_budget_is_left_out_of_the_prompt() -> None:
    passages = [_evidence("a", "x" * 1200), _evidence("b", "y" * 1200)]
    cut, warnings = truncate_evidence_for_prompt(passages, max_chars=1200)
    assert [e.evidence_id for e in cut] == ["a"]
    assert any("Omitted evidence b" in w for w in warnings)


# ------------------------------------------------------------------ verification


def test_invented_evidence_ids_are_rejected() -> None:
    status, _answer, claims, citations, ids, warnings = enforce_grounding(
        status=AnswerStatus.answered,
        answer="a",
        raw_claims=[{"claim_text": "c", "supporting_evidence_ids": ["made-up"]}],
        evidence_ids_used=["made-up"],
        usable=[_evidence("real", PASSAGE)],
        citations_by_evidence={"real": _citation("real")},
    )
    assert status == AnswerStatus.insufficient_evidence and not (claims or citations or ids)
    assert any("made-up" in w for w in warnings)


def test_a_claim_its_passage_does_not_state_is_not_called_supported() -> None:
    result = assess_claim("The Transformer uses positional encoding to inject word order.", [_evidence("e", PASSAGE)])
    assert result.status == ClaimSupportStatus.unverified


def test_unsupported_free_text_never_reaches_the_answer() -> None:
    result = enforce_grounding(
        status=AnswerStatus.answered,
        answer=PASSAGE + " It also increases computational complexity.",
        raw_claims=[{"claim_text": PASSAGE, "supporting_evidence_ids": ["e"]}],
        evidence_ids_used=["e"],
        usable=[_evidence("e", PASSAGE)],
        citations_by_evidence={"e": _citation("e")},
    )
    assert result[1] == f"- {PASSAGE} [1]"


@pytest.mark.parametrize("status", list(AnswerStatus))
def test_free_text_is_discarded_for_every_status_without_claims(status: AnswerStatus) -> None:
    result = enforce_grounding(
        status=status,
        answer="Invented detail.",
        raw_claims=[],
        evidence_ids_used=[],
        usable=[_evidence("e", PASSAGE)],
        citations_by_evidence={"e": _citation("e")},
    )
    assert "Invented" not in result[1]


NEGATED = "The Transformer cannot be trained faster than recurrent architectures."


def test_an_accepted_claim_is_labelled_unverified_not_supported() -> None:
    # A negated claim passes the citation check, so it must not be called verified.
    _status, _answer, claims, *_ = _enforce(NEGATED, [_evidence("e", PASSAGE)])
    assert [c.support_status for c in claims] == [ClaimSupportStatus.unverified]


def test_a_negated_claim_is_recognised_as_contradicting_its_source() -> None:
    negated = PASSAGE.replace("can be", "cannot be")
    assert assess_claim(negated, [_evidence("e", PASSAGE)]).status == ClaimSupportStatus.contradicted


def test_a_reported_contradiction_is_disclosed_with_both_citations() -> None:
    evidence = [_evidence("a", "Training is faster."), _evidence("b", "Training is slower.")]
    status, answer, claims, *_ = enforce_grounding(
        status=AnswerStatus.conflicting_evidence,
        answer="ignored",
        raw_claims=[
            {"claim_text": "Training is faster.", "supporting_evidence_ids": ["a"]},
            {"claim_text": "Training is slower.", "supporting_evidence_ids": ["b"]},
        ],
        evidence_ids_used=[],
        usable=evidence,
        citations_by_evidence={e.evidence_id: _citation(e.evidence_id) for e in evidence},
    )
    assert status == AnswerStatus.conflicting_evidence and len(claims) == 2
    assert "conflict" in answer and "faster. [1]" in answer and "slower. [2]" in answer


@pytest.mark.xfail(strict=True, reason="GAP: the agentic verifier counts shared words, so negation passes")
def test_agentic_verifier_rejects_a_reversed_claim(settings) -> None:
    record = ClaimVerifier(settings).verify_claim(
        AnswerClaim(
            claim_id="c1",
            claim_text="The Transformer cannot be trained faster than recurrent architectures.",
            supporting_evidence_ids=["e"],
        ),
        {"e": _evidence("e", PASSAGE)},
        {},
    )
    assert record.outcome.value != "supported"


def test_backend_citation_label_numbers_pages_from_one() -> None:
    meta = type("Meta", (), {"original_filename": "a.pdf"})()
    label, _warnings = format_citation_label(_evidence("e", PASSAGE, page=0), meta)
    assert label.endswith("physical p. 1")
    printed = _evidence("e", PASSAGE, page=4).model_copy(update={"page_labels": ["iv"]})
    assert format_citation_label(printed, meta)[0].endswith("pp. iv")


# ------------------------------------------------------------------ question parts

PAPER_QUESTION = """Explain the Transformer architecture introduced in this paper.
Describe the roles of self-attention, multi-head attention,
positional encoding and feed-forward networks.
Also explain how it differs from recurrent neural networks.
Cite the relevant PDF pages for every major claim."""

NUMBERED = """Explain the paper "Attention Is All You Need" (Vaswani et al., 2017).

Give a detailed explanation covering:

1. Why the authors proposed the Transformer and what limitations of RNNs it addresses.
2. The complete encoder-decoder architecture and the role of each component.
3. Scaled dot-product attention, including the formula:
   Attention(Q,K,V) = softmax(QK/d)V
4. Multi-head attention and why multiple heads are useful.
5. Queries, keys and values.
6. Positional encoding and why it is necessary.
7. Masked self-attention in the decoder.
8. Add & Norm, residual connections and feed-forward networks.
9. The flow from input tokens to output probabilities.
10. Training objectives, parallelization and complexity.
11. Contributions and limitations.

Use equations. Cite the pages."""


def test_every_numbered_item_survives_whole() -> None:
    parts = identify_subquestions(NUMBERED)
    assert len(parts) == 11
    assert parts[0].endswith("limitations of RNNs it addresses.")
    assert "Attention(Q,K,V) = softmax(QK/d)V" in parts[2]
    assert parts[7] == "Add & Norm, residual connections and feed-forward networks."


def test_several_concepts_become_separate_parts() -> None:
    parts = identify_subquestions(PAPER_QUESTION)
    assert parts == [
        "Explain the Transformer architecture introduced in this paper.",
        "Describe the role of self-attention",
        "Describe the role of multi-head attention",
        "Describe the role of positional encoding",
        "Describe the role of feed-forward networks",
        "Also explain how it differs from recurrent neural networks.",
    ]


@pytest.mark.parametrize(
    "question, expected",
    [
        (MULTI_PART, 3),
        ("What is attention? Why does it help?", 2),
        ("What is attention and how is it computed?", 2),
    ],
)
def test_multi_part_questions(question: str, expected: int) -> None:
    assert len(identify_subquestions(question)) == expected


@pytest.mark.parametrize(
    "question",
    [
        "What is the thesis statement?",
        "Explain the difference between what the encoder does and what the decoder does.",
        "Describe the trade-off between speed and accuracy.",
        "Tell me about encoders and decoders",
        "How do RNNs vs. Transformers scale?",
    ],
)
def test_uncertain_questions_are_kept_whole(question: str) -> None:
    assert identify_subquestions(question) == [question]


@pytest.mark.parametrize("limit", [1, 3, 5])
def test_the_agentic_limit_groups_parts_instead_of_dropping_them(limit: int) -> None:
    _complexity, subquestions, warnings = decompose_question(
        NUMBERED, execution_id="x", max_subquestions=limit
    )
    assert len(subquestions) == limit
    joined = "\n".join(s.text for s in subquestions)
    assert all(part in joined for part in identify_subquestions(NUMBERED))
    assert any("none dropped" in w for w in warnings)


def test_prior_conversation_questions_are_not_treated_as_required_parts() -> None:
    combined = build_retrieval_query(["What is BLEU? Why use it?"], "What is attention?")
    assert current_question(combined) == "What is attention?"
    assert "REQUIRED PARTS" not in build_grounded_messages(combined, [])[1]["content"]


def test_prompt_asks_for_quotations_and_contains_no_identifiers() -> None:
    record = _evidence("ev-123", PASSAGE)
    system, user = build_grounded_messages("What is attention?", [record])
    assert "word for word" in system["content"] and "NOT_FOUND" in system["content"]
    assert PASSAGE in user["content"]
    for identifier in ("ev-123", "chunk-ev-123", "doc", "evidence_id", "JSON"):
        assert identifier not in user["content"] + system["content"].replace("documents", "")


# ------------------------------------------------------------------ through the service


def _prepare(client: TestClient, pages: list[str]) -> str:
    doc = pymupdf.open()
    for text in pages:
        doc.new_page().insert_textbox(pymupdf.Rect(50, 50, 550, 780), text, fontsize=9)
    doc.set_toc([[1, f"S{i + 1}", i + 1] for i in range(len(pages))])
    up = client.post("/api/documents", files={"file": ("a.pdf", doc.tobytes(), "application/pdf")})
    doc.close()
    doc_id = up.json()["document_id"]
    for step in ("parse", "chunks", "index", "dense-index"):
        assert client.post(f"/api/documents/{doc_id}/{step}").status_code == 200
    return doc_id


def _ask(client: TestClient, settings, monkeypatch, reply, pages=None):
    """Ask MULTI_PART with a scripted model; ``reply(sent)`` builds its output."""
    seen: list[EvidenceRecord] = []
    generator = get_llm_generator(settings)

    def scripted(_question, evidence):
        seen.extend(evidence)
        return reply(evidence)

    monkeypatch.setattr(generator, "generate_json", scripted)
    pages = pages or ["Self-attention relates positions of a sequence. " * 8]
    doc_id = _prepare(client, pages)
    response = client.post("/api/qa/answer", json={"query": MULTI_PART, "document_ids": [doc_id]})
    assert response.status_code == 200, response.text
    return response.json(), seen


def _claim(eid: str, part: int, text: str = "Self-attention relates positions of a sequence.") -> dict:
    return {"claim_text": text, "part": part, "supporting_evidence_ids": [eid]}


def test_missing_requested_parts_are_acknowledged(client, settings, monkeypatch) -> None:
    answers = iter([True, False, False])
    body, _seen = _ask(
        client, settings, monkeypatch,
        lambda ev: {"status": "answered", "claims": [{"claim_text": "Self-attention relates positions of a sequence."}]}
        if next(answers, False) else {"status": "insufficient_evidence", "claims": []},
    )
    assert body["answer"].count("No statement for this part could be verified against the source.") == 2
    assert "2. positional encoding\nNo statement for this part" in body["answer"]
    assert any("requested part(s): 2, 3" in w for w in body["warnings"])


def test_the_server_maps_statements_to_parts(client, settings, monkeypatch) -> None:
    body, _seen = _ask(
        client, settings, monkeypatch,
        lambda ev: {"status": "answered", "claims": [{"claim_text": "Self-attention relates positions of a sequence.", "part": 99}]},
    )
    assert [c["part"] for c in body["claims"]] == [1] and body["claims"][0]["also_parts"] == [2, 3]
    assert "See also: Self-attention relates positions of a sequence." in body["answer"]


def test_record_of_prompt_text_and_stored_evidence_with_pages(client, settings, monkeypatch) -> None:
    monkeypatch.setattr(settings, "llm_max_evidence_chars", 200)
    body, seen = _ask(
        client, settings, monkeypatch,
        lambda ev: {"status": "answered", "claims": [{"claim_text": "Self-attention relates positions of a sequence."}]},
    )
    (record,) = body["prompt_evidence"]
    assert record["text"] == seen[0].source_text and record["chars_sent"] == 200
    assert record["truncated"] and record["chars_total"] > 200
    assert len(body["evidence"][0]["source_text"]) == record["chars_total"]
    assert record["chunk_id"] == body["evidence"][0]["chunk_id"] == body["citations"][0]["chunk_id"]
    assert record["physical_page_indices"] == body["citations"][0]["physical_page_indices"] == [0]
    assert "physical p. 1" in body["citations"][0]["display_label"]
    assert body["metadata"]["claim_support_verification"] == "exact_quotation_only"


def test_evidence_left_out_of_the_prompt_cannot_validate_a_citation(client, settings, monkeypatch) -> None:
    monkeypatch.setattr(settings, "llm_max_generation_calls", 1)
    pages = [f"Self-attention note {i}. " + "Positional encoding differs from RNNs. " * 6 for i in range(3)]
    hidden: list[str] = []
    extract = EvidenceService.extract

    def spy(self, request):
        result = extract(self, request)
        hidden.extend(e.evidence_id for e in result.evidence[1:])
        return result

    monkeypatch.setattr(EvidenceService, "extract", spy)
    body, seen = _ask(
        client, settings, monkeypatch,
        lambda ev: {"status": "answered", "claims": [_claim(hidden[0], 1)]},
        pages=pages,
    )
    assert hidden and len(seen) == 1
    assert body["status"] == "insufficient_evidence" and not body["claims"] and not body["citations"]
    assert body["withheld_claims"][0]["reason"] == "Cites evidence that was not supplied"
    assert [e["evidence_id"] for e in body["evidence"]] == [seen[0].evidence_id]


def test_truncated_model_output_keeps_its_complete_claims(client, settings, monkeypatch) -> None:
    def cut_off(ev):
        eid = ev[0].evidence_id
        return parse_json_response(
            '{"status":"answered","claims":[{"claim_id":"c1","part":1,"claim_text":"Self-attention relates positions of a sequence.",'
            f'"supporting_evidence_ids":["{eid}"]}},{{"claim_id":"c2","claim_te'
        )

    body, _seen = _ask(client, settings, monkeypatch, cut_off)
    assert body["status"] == "answered" and [c["claim_text"] for c in body["claims"]] == ["Self-attention relates positions of a sequence."]
    assert "Self-attention relates positions of a sequence. [1]" in body["answer"]
    assert any("incomplete or malformed" in w for w in body["warnings"])
