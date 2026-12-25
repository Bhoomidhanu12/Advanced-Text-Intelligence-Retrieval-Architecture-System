"""Track A unit tests — no 7B download, no GPU."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

from track_a.decoding.trie import (
    LeafTitleTrie,
    build_leaf_trie,
    constrained_beam_search_fixture,
    fixture_token_ids,
)
from track_a.evaluation.metrics import (
    invalid_title_rate,
    ndcg_at_k,
    recall_at_k,
    structural_validity_rate,
)
from track_a.preprocessing.prompts import format_stair_prompt, format_training_example
from track_a.preprocessing.toc import (
    build_book_toc_from_fixture,
    detect_split_leakage,
    validate_gold_leaf,
)
from track_a.retrieval.resolve import resolve_prediction


@pytest.fixture()
def fixture_book():
    data = json.loads(
        (ROOT / "track_a" / "data" / "fixtures" / "mini_book_v1.json").read_text(encoding="utf-8")
    )
    return data, build_book_toc_from_fixture(data)


def test_toc_hierarchy_and_leaves(fixture_book) -> None:
    data, book = fixture_book
    leaves = book.leaves()
    assert all(n.is_leaf for n in leaves)
    assert not book.nodes["ch1"].is_leaf
    assert len(leaves) == 4
    block = book.serialize_toc_block()
    assert "leaf 12.9" in block
    assert "1 Chapter 1" in block


def test_gold_leaf_validation(fixture_book) -> None:
    _, book = fixture_book
    assert validate_gold_leaf(book, "sec1_2", "12.9 Step seven: design course structure and learning") == []
    errs = validate_gold_leaf(book, "ch1", None)
    assert errs
    errs2 = validate_gold_leaf(book, "missing", "nope")
    assert errs2


def test_prompt_format_table2(fixture_book) -> None:
    _, book = fixture_book
    prompt = format_stair_prompt(book, "What is the suggested time allocation?")
    assert "### Book:" in prompt
    assert "Only generate" in prompt
    assert "### Table of Contents" in prompt
    assert "### Query:" in prompt
    assert prompt.strip().endswith("### Section: leaf")
    ex = format_training_example(book, "q", "12.9 Step seven: design course structure and learning")
    assert ex["completion"].startswith("12.9")


def test_trie_construction_and_invalid_prefix(fixture_book) -> None:
    _, book = fixture_book
    vocab: dict[str, int] = {}
    mapping = {
        n.node_id: fixture_token_ids(n.display, vocab) for n in book.leaves()
    }
    trie = build_leaf_trie(mapping)
    # Valid first token of a leaf
    first = mapping["sec1_2"][0]
    assert first in trie.allowed_next([])
    # Invalid continuation
    assert trie.reject_invalid_prefix([999999]) is True
    # Complete path
    seq = mapping["sec1_2"]
    assert trie.is_complete(seq)
    assert "sec1_2" in trie.resolve_leaf_ids(seq)


def test_constrained_paths_and_duplicates(fixture_book) -> None:
    _, book = fixture_book
    vocab: dict[str, int] = {}
    mapping = {n.node_id: fixture_token_ids(n.display, vocab) for n in book.leaves()}
    trie = build_leaf_trie(mapping)
    paths = constrained_beam_search_fixture(trie, top_k=4)
    assert paths
    # Duplicate titles have distinct displays → distinct sequences
    d1 = mapping["sec2_1"]
    d2 = mapping["sec2_1_dup"]
    assert d1 != d2


def test_leaf_resolution_and_isolation(fixture_book) -> None:
    data, book = fixture_book
    r = resolve_prediction(book, "12.9 Step seven: design course structure and learning")
    assert r.valid and r.leaf_id == "sec1_2" and r.text
    bad = resolve_prediction(book, "not a real leaf")
    assert not bad.valid
    # Second book isolation
    data2 = json.loads(json.dumps(data))
    data2["book_id"] = "other"
    data2["book_name"] = "Other"
    book2 = build_book_toc_from_fixture(data2)
    # Same structure — isolation of foreign display from empty book
    empty = build_book_toc_from_fixture(
        {
            "book_id": "empty",
            "book_name": "Empty",
            "nodes": [
                {
                    "node_id": "only",
                    "title": "Only",
                    "display": "1 Only",
                    "parent_id": None,
                    "children": [],
                    "is_leaf": True,
                    "text": "x",
                }
            ],
        }
    )
    assert resolve_prediction(empty, "12.9 Step seven: design course structure and learning").valid is False


def test_metrics_and_validity() -> None:
    assert recall_at_k("a", ["x", "a", "y"], 3) == 1.0
    assert recall_at_k("a", ["x", "y"], 1) == 0.0
    assert ndcg_at_k("a", ["a"], 3) == 1.0
    assert structural_validity_rate([True, False, True]) == pytest.approx(2 / 3)
    assert invalid_title_rate([True, False]) == pytest.approx(0.5)


def test_split_leakage_detection() -> None:
    leaks = detect_split_leakage({"q1", "q2"}, {"q2", "q3"})
    assert any("q2" in x for x in leaks)


def test_train_script_blocks_without_assets() -> None:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "track_a" / "training" / "train_stair.py")],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 2
    assert "blocked" in proc.stdout.lower() or "Official SearchTome" in proc.stdout


def test_train_fixture_dry_run() -> None:
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "track_a" / "training" / "train_stair.py"),
            "--dry-run-fixture",
        ],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0
    assert "fixture_dry_run" in proc.stdout or "Wrote" in proc.stdout


def test_manifest_documents_blocker() -> None:
    man = json.loads(
        (ROOT / "evaluation" / "track_a" / "searchtome_manifest.json").read_text(encoding="utf-8")
    )
    assert man["local_assets"]["official_18_book_searchtome"]["books_obtained"] == 0
    assert man["official_sources"][0]["status"] == "unavailable"
    assert man["candidate_releases_inspected"][0]["equivalence_to_paper_searchtome"] is False
