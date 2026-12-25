"""Regressions from the real-model validation of 2026-12-24 (see experiments/answer_reliability_validation)."""

from __future__ import annotations

import pymupdf
import pytest

from app.models.evidence import CitationRecord, EvidenceRecord, EvidenceValidationStatus
from app.models.qa import AnswerClaim, AnswerStatus, ClaimSupportStatus as S
from app.services.answer_compose import assess_claims, compose_answer, part_coverage
from app.services.answer_generation import parse_statements
from app.services.claim_support import assess_claim, quotes
from app.services.formula_check import formula_problem, looks_like_formula, page_layout
from app.services.question_parts import identify_subquestions

# Passages as PyMuPDF extracts them from arXiv 1706.03762.
FFN = (
    "In addition to attention sub-layers, each of the layers in our encoder and decoder contains a fully\n"
    "connected feed-forward network, which is applied to each position separately and identically. This\n"
    "consists of two linear transformations with a ReLU activation in between."
)
SCALING = "To counteract this effect, we scale the dot products by\n1\n√dk ."
ATTENTION = "We compute\nthe matrix of outputs as:\nAttention(Q, K, V ) = softmax(QKT\n√dk\n)V"
PE_FLAT = "PE(pos,2i) = sin(pos/100002i/dmodel)"


def _ev(eid: str, text: str, page: int = 0) -> EvidenceRecord:
    return EvidenceRecord(evidence_id=eid, document_id="doc", chunk_id=f"chunk-{eid}", source_text=text,
                          physical_page_indices=[page], text_hash=f"hash-{eid}", extraction_mode="chunk",
                          validation_status=EvidenceValidationStatus.valid)


def _shown(claim: str, passage: str, layouts=None):
    record = _ev("e", passage)
    citation = CitationRecord(citation_id="c", evidence_id="e", document_id="doc", chunk_id="chunk-e",
                              physical_page_indices=[0], display_label="x",
                              validation_status=EvidenceValidationStatus.valid)
    item = AnswerClaim(claim_id="c1", claim_text=claim, supporting_evidence_ids=["e"], citation_ids=["c"])
    shown, withheld, _ = assess_claims([item], {"e": record}, [citation], layouts)
    answer = compose_answer("q?", shown, [citation], AnswerStatus.answered, mark=True, withheld=withheld)
    return shown, withheld, answer


# -------------------------------------------------- the four false statements


@pytest.mark.parametrize(
    "claim, passage",
    [
        ("It consists of two linear transformations followed by a ReLU activation.", FFN),
        ("The output is calculated as softmax(QK/√dk)V.", ATTENTION),
        ("The position-wise feed-forward network in the Transformer consists of a series of linear "
         "transformations applied along different dimensions (positions).", FFN),
        ("When the key dimension is large, it matters because the dot products can become very large "
         "due to the scaling factor applied during the computation.", SCALING),
    ],
    ids=["q1.c22", "q2.c5", "q3.c4", "q5.c2"],
)
def test_false_statements_are_never_displayed(claim: str, passage: str) -> None:
    shown, withheld, answer = _shown(claim, passage)
    assert not shown and claim not in answer and "could not be verified" in answer
    assert withheld[0].claim_text == claim and withheld[0].reason and withheld[0].support_status != S.fully_supported


# -------------------------------------------------- opposite meanings


SOURCES = [
    "Scaling the dot products counteracts the growth of large values.",
    "The residual connection increases the gradient flow in deep stacks.",
    "Masking prevents positions from attending to later positions in the decoder.",
    "The model applies dropout before the sum is normalized in training.",
    "The big model uses more attention heads than the base model does.",
    "A large key dimension is necessary for the softmax to saturate here.",
    "The two embedding layers share the same weight matrix in this model.",
    "The encoder attends to all positions of the previous layer output.",
]


@pytest.mark.parametrize(
    "source, old, new",
    [
        (0, "counteracts", "causes"), (1, "increases", "decreases"), (2, "prevents", "enables"),
        (3, "before", "after"), (4, "more", "fewer"), (5, "necessary", "sufficient"),
        (6, "same", "different"), (7, "encoder", "decoder"),
    ],
)
def test_one_word_reversals_are_contradicted(source: int, old: str, new: str) -> None:
    passage = SOURCES[source]
    assert assess_claim(passage, [_ev("e", passage)]).status == S.fully_supported
    reversed_claim = passage.replace(old, new, 1)
    assert assess_claim(reversed_claim, [_ev("e", passage)]).status == S.contradicted
    assert not _shown(reversed_claim, passage)[0]


@pytest.mark.parametrize(
    "claim",
    [
        "Large values grow because of the scaling applied to the dot products.",  # reworded reversal
        "The residual connection does little for gradient flow.",
        "Each attention layer in the model uses its own separate projection parameters.",
    ],
)
def test_reworded_meanings_stay_unverified(claim: str) -> None:
    assert assess_claim(claim, [_ev("e", " ".join(SOURCES))]).status == S.unverified


# -------------------------------------------------- formulas


@pytest.mark.parametrize(
    "claim",
    [
        PE_FLAT,  # superscript lost
        "lrate = d−0.5\nmodel · min(step_num−0.5, step_num · warmup_steps−1.5)",  # exponents and subscripts
        "We used the Adam optimizer with β1 = 0.9, β2 = 0.98 and ϵ = 10−9.",
        "The output is computed as softmax(QKT / √dk)V for every query.",  # fraction, root, parentheses
        "The attention weights are given by softmax(QK for every query here.",  # missing symbol
        "The training cost of the big model is 2.3 · 1019 floating operations.",
        "The encoder output dimension is dk = dv = dmodel/h for each head.",  # ambiguous
        "The variance of the dot product is dk² for independent components.",
    ],
)
def test_formulas_are_not_verified_by_matching_extracted_text(claim: str) -> None:
    assert looks_like_formula(claim)
    passage = "Introduction.\n" + claim + "."
    assert assess_claim(claim, [_ev("e", passage)]).status == S.unverified
    shown, withheld, answer = _shown(claim, passage)
    assert not shown and claim not in answer and withheld[0].physical_page_indices == []


@pytest.mark.parametrize("text", ["In this work we employ h = 8 parallel attention layers, or heads.",
                                  "The encoder is composed of a stack of N = 6 identical layers."])
def test_a_plain_count_is_ordinary_prose(text: str) -> None:
    assert not looks_like_formula(text) and assess_claim(text, [_ev("e", text)]).status == S.fully_supported


def _page(draw) -> pymupdf.Page:
    doc = pymupdf.open()
    page = doc.new_page()
    draw(page)
    return page


def test_a_raised_exponent_in_the_page_layout_is_detected() -> None:
    def draw(page):
        page.insert_text((72, 72), "The cost of the model is 10", fontsize=10)
        end = 72 + pymupdf.get_text_length("The cost of the model is 10", fontsize=10)
        page.insert_text((end, 68), "19", fontsize=7)
        page.insert_text((end + 12, 72), " operations in total.", fontsize=10)

    layout = page_layout(_page(draw))
    claim = "The cost of the model is 1019 operations in total."
    assert "1019" in layout.raised
    assert "Superscript" in formula_problem(claim, layout)
    assert assess_claim(claim, [_ev("e", claim)], {"e": layout}).status == S.unverified


def test_a_correctly_extracted_formula_needs_a_clean_layout() -> None:
    formula = "total = first_term + second_term"
    layout = page_layout(_page(lambda p: p.insert_text((72, 72), formula, fontsize=10)))
    passage = "The sum is defined as:\n" + formula
    assert assess_claim(formula, [_ev("e", passage)], {"e": layout}).status == S.fully_supported
    assert assess_claim(formula, [_ev("e", passage)]).status == S.unverified  # layout not inspected


# -------------------------------------------------- partial support and parsing


def test_partial_support_says_what_is_and_is_not_confirmed() -> None:
    sentence = "Self-attention relates all positions of one sequence."
    claim = sentence + " It also halves the training time."
    shown, _withheld, answer = _shown(claim, sentence)
    assert shown[0].support_status == S.partially_supported
    assert shown[0].supported_text == sentence and shown[0].unsupported_text == "It also halves the training time."
    assert f"- {sentence} [1]\n  Not confirmed by the source: It also halves the training time." == answer


def test_compound_words_split_over_lines_can_still_be_quoted() -> None:
    passage = "The second is a simple, position-\nwise fully connected feed-forward network."
    assert quotes("The second is a simple, position-wise fully connected feed-forward network.", passage)


def test_bullets_without_a_space_are_removed_but_signs_are_kept() -> None:
    assert parse_statements("-The encoder has six layers.")[0] == ["The encoder has six layers."]
    assert parse_statements("-0.5 is the exponent used here.")[0] == ["-0.5 is the exponent used here."]


# -------------------------------------------------- requested parts


def test_the_decoder_stack_is_tracked_on_its_own() -> None:
    parts = identify_subquestions(
        "Answer from the paper:\n1. How the encoder and decoder stacks are built.\n2. How multi-head attention works."
    )
    assert parts[:2] == ["How the encoder stacks are built.", "How the decoder stacks are built."]
    assert len(identify_subquestions("How do the encoder and decoder layers differ?")) == 1


def test_recurrent_comparison_is_a_part_and_is_reported_when_missing() -> None:
    parts = identify_subquestions(
        "Explain the Transformer architecture. Also explain how it differs from recurrent neural networks."
    )
    assert len(parts) == 2 and "recurrent" in parts[1]
    given = {2: [_ev("e", FFN, page=1)]}
    coverage = part_coverage(parts, [], [], {2: "Passages were retrieved but the model produced no usable statement."}, given)
    assert coverage[1].status == "not_answered"
    assert coverage[1].evidence_ids == ["e"] and coverage[1].physical_page_indices == [1]
    assert "Passages to check: PDF page 2." in compose_answer(" ".join(parts), [], [], AnswerStatus.insufficient_evidence, coverage=coverage)


def test_a_comparison_part_is_searched_by_itself_and_retried_first(client, settings, monkeypatch) -> None:
    from app.services.evidence_service import EvidenceService
    from app.services.llm import get_llm_generator
    from tests.test_answer_quality_audit import _prepare

    searched, asked = [], []
    extract = EvidenceService.extract

    def spy(self, request):
        searched.append(request.query)
        # Mock embeddings are not semantic: use one query so every part gets two passages.
        return extract(self, request.model_copy(update={"query": "network layers position"}))

    def reply(question, evidence):
        asked.append(question.split(" (Context")[0])
        if "recurrent" in question:
            return {"status": "insufficient_evidence", "claims": []}
        return {"status": "answered", "claims": [{"claim_text": "A paraphrase that cannot be verified."}]}

    monkeypatch.setattr(EvidenceService, "extract", spy)
    monkeypatch.setattr(get_llm_generator(settings), "generate_json", reply)
    monkeypatch.setattr(settings, "llm_max_generation_calls", 3)
    comparison = "Also explain how it differs from recurrent neural networks."
    doc_id = _prepare(client, [FFN.replace("\n", " "), "Recurrent neural networks differ: they process one position at a time."])
    client.post("/api/qa/answer", json={"query": "Explain the Transformer. " + comparison, "document_ids": [doc_id]})
    assert comparison in searched
    assert asked[2] == comparison  # the only retry left goes to the part that got nothing
