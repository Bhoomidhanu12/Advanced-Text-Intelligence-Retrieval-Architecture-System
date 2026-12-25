"""M11: metrics, fixtures, experiment config, dataset hashes — no model download."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from app.services.eval_metrics import (
    aggregate_mean,
    bootstrap_ci_mean,
    mrr_at_k,
    ndcg_at_k,
    precision_at_k,
    recall_at_k,
)

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_recall_precision_mrr_ndcg_multiple_relevant() -> None:
    relevant = {"a", "b"}
    ranked = ["x", "a", "y", "b"]
    assert recall_at_k(relevant, ranked, 2) == pytest.approx(0.5)
    assert recall_at_k(relevant, ranked, 4) == pytest.approx(1.0)
    assert precision_at_k(relevant, ranked, 4) == pytest.approx(0.5)
    assert mrr_at_k(relevant, ranked, 10) == pytest.approx(0.5)
    assert ndcg_at_k(relevant, ranked, 4) > 0


def test_missing_gold_and_unanswerable() -> None:
    assert recall_at_k(set(), ["a", "b"], 5) == 0.0
    assert mrr_at_k(set(), ["a"], 5) == 0.0
    assert ndcg_at_k(set(), ["a"], 5) == 0.0
    assert precision_at_k(set(), ["a", "b"], 2) == 0.0


def test_aggregation_and_bootstrap() -> None:
    vals = [0.0, 1.0, 0.5]
    assert aggregate_mean(vals) == pytest.approx(0.5)
    mean, lo, hi = bootstrap_ci_mean(vals, n_boot=200, seed=1)
    assert lo <= mean <= hi


def test_ranking_ci_fixture_metrics() -> None:
    fixture = json.loads(
        (ROOT / "evaluation" / "fixtures" / "ranking_ci_fixture.json").read_text(encoding="utf-8")
    )
    q1 = fixture["queries"][0]
    rel = set(q1["relevant_ids"])
    assert mrr_at_k(rel, q1["rankings"]["hybrid_rerank"], 3) == 1.0
    assert mrr_at_k(rel, q1["rankings"]["bm25"], 3) == pytest.approx(1 / 3)


def test_citation_and_abstention_metrics() -> None:
    from evaluation.metrics.qa import (
        abstention_precision_recall,
        citation_coverage,
        citation_validity_rate,
        claim_verification_precision_recall,
    )

    assert citation_validity_rate(
        predicted_citation_ids=["c1", "fake"], valid_citation_ids={"c1"}
    ) == pytest.approx(0.5)
    assert citation_coverage(claims_with_citations=2, total_claims=4) == 0.5
    ab = abstention_precision_recall(
        gold_should_abstain=[True, False, True, False],
        predicted_abstain=[True, True, False, False],
    )
    assert ab["precision"] == pytest.approx(0.5)
    assert ab["recall"] == pytest.approx(0.5)
    cv = claim_verification_precision_recall(
        gold_supported_claim_ids={"a", "b"},
        predicted_supported_claim_ids=["a", "c"],
    )
    assert cv["precision"] == pytest.approx(0.5)
    assert cv["recall"] == pytest.approx(0.5)


def test_experiment_config_serialization(tmp_path: Path) -> None:
    from evaluation.runners.experiment_config import (
        build_experiment_config,
        file_sha256,
        save_config,
        save_results,
    )

    qpath = ROOT / "evaluation" / "datasets" / "questions" / "pilot_questions_v1.json"
    # corpus may be built later; hash None ok
    cpath = ROOT / "evaluation" / "datasets" / "corpus" / "corpus_manifest.json"
    cfg = build_experiment_config(
        experiment_id="exp_test",
        track="B",
        dataset_version="pilot_questions_v1",
        corpus_manifest_path=cpath,
        questions_path=qpath,
        random_seed=7,
        backend_mode="mock",
    )
    assert cfg["experiment_id"] == "exp_test"
    assert cfg["questions_hash"] == file_sha256(qpath)
    assert "packages" in cfg["environment"]
    out = save_config(cfg, tmp_path / "cfg.json")
    assert out.exists()
    # no silent overwrite
    out2 = save_config(cfg, tmp_path / "cfg.json")
    assert out2 != out
    r1 = save_results({"ok": True}, tmp_path / "res.json")
    r2 = save_results({"ok": False}, tmp_path / "res.json")
    assert r1.exists() and r2.exists() and r1 != r2


def test_dataset_hash_and_question_schema() -> None:
    qpath = ROOT / "evaluation" / "datasets" / "questions" / "pilot_questions_v1.json"
    data = json.loads(qpath.read_text(encoding="utf-8"))
    assert len(data["questions"]) >= 20
    ids = [q["question_id"] for q in data["questions"]]
    assert len(ids) == len(set(ids))
    required = {
        "question_id",
        "question_text",
        "document_scope",
        "question_category",
        "gold_answer",
        "relevant_document_keys",
        "gold_evidence_excerpts",
        "answerability",
        "split",
        "annotation_status",
    }
    for q in data["questions"]:
        assert required <= set(q.keys())
        assert q["annotation_status"] == "human_reviewed"
    splits = {q["split"] for q in data["questions"]}
    assert splits == {"dev", "test"}


def test_track_a_blocker_documented() -> None:
    path = ROOT / "evaluation" / "protocols" / "track_a_stair_status.md"
    text = path.read_text(encoding="utf-8")
    assert "BLOCKED" in text
    assert "SearchTome" in text
    assert "not" in text.casefold()


def test_m0_m10_regression_still_green(client) -> None:
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/qa/agentic/config").status_code == 200
