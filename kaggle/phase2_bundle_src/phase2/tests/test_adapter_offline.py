"""Offline tests of the Kaggle adapter (no models, no GPU, no network). Mock mode is explicit."""

from __future__ import annotations

import hashlib
import importlib
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

from phase2 import kaggle_adapter as ka

ROOT = ka.BUNDLE_ROOT


def _hashes(paths):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def test_d1_runner_imported_before_patch_is_still_patched():
    """Regression for D1: a runner imported BEFORE patching must not regenerate the corpus."""
    for m in [m for m in sys.modules if m.startswith("evaluation.runners.run_")]:
        del sys.modules[m]
    runner = importlib.import_module("evaluation.runners.run_track_b_retrieval")  # binds original build
    import evaluation.runners.build_pilot_corpus as bpc
    original_build = bpc.build
    assert runner.build_corpus is original_build
    pdfs = sorted((ROOT / "evaluation/datasets/corpus/pdfs").glob("*.pdf"))
    manifest_path = ROOT / "evaluation/datasets/corpus/corpus_manifest.json"
    before = _hashes(pdfs) | {"manifest": hashlib.sha256(manifest_path.read_bytes()).hexdigest()}
    try:
        ka.patch_corpus_builder()
        assert runner.build_corpus is not original_build
        got = runner.build_corpus()                       # verify-only
        assert got["corpus_hash"] == json.loads(manifest_path.read_text("utf-8"))["corpus_hash"]
    finally:
        bpc.build = original_build
    after = _hashes(pdfs) | {"manifest": hashlib.sha256(manifest_path.read_bytes()).hexdigest()}
    assert before == after                                # nothing regenerated or rewritten


def test_verify_corpus_detects_tampering(tmp_path):
    dst = tmp_path / "b"
    shutil.copytree(ROOT / "evaluation/datasets", dst / "evaluation/datasets")
    assert ka.verify_corpus(dst)["document_count"] == 5
    pdf = sorted((dst / "evaluation/datasets/corpus/pdfs").glob("*.pdf"))[0]
    pdf.write_bytes(pdf.read_bytes() + b"x")
    with pytest.raises(RuntimeError):
        ka.verify_corpus(dst)


def test_configure_env_real_overrides_preexisting_mock_env(tmp_path, monkeypatch):
    for k in ("EMBEDDING_BACKEND", "RERANKER_BACKEND", "LLM_BACKEND"):
        monkeypatch.setenv(k, "mock")
    monkeypatch.setenv("EMBEDDING_DIMENSION", "32")
    revs = {c: {"revision": "a" * 40} for c in ka.MODEL_IDS}
    env = ka.configure_env(tmp_path, mode="real", revisions=revs)
    assert os.environ["EMBEDDING_BACKEND"] == "sentence_transformers"
    assert os.environ["RERANKER_BACKEND"] == "cross_encoder"
    assert os.environ["LLM_BACKEND"] == "huggingface"
    assert os.environ["EMBEDDING_DIMENSION"] == "384"
    assert os.environ["HARDWARE_PROFILE"] == "t4_class"
    assert os.environ["LLM_MODEL_REVISION"] == "a" * 40 and env["EMBEDDING_MODEL_ID"] == ka.MODEL_IDS["embedding"]
    from app.config import get_settings
    s = get_settings()
    assert (s.embedding_backend, s.reranker_backend, s.llm_backend) == ("sentence_transformers", "cross_encoder", "huggingface")
    assert s.embedding_model_revision == "a" * 40


def test_configure_env_mock_dryrun_is_explicit(tmp_path):
    ka.configure_env(tmp_path, mode="mock_dryrun")
    assert os.environ["EMBEDDING_BACKEND"] == os.environ["LLM_BACKEND"] == "mock"
    with pytest.raises(ValueError):
        ka.configure_env(tmp_path, mode="whatever")


def test_require_effective_refuses_mock_in_real_mode(tmp_path):
    from fastapi.testclient import TestClient
    from app.main import create_app
    ka.configure_env(tmp_path, mode="mock_dryrun")
    client = TestClient(create_app())
    with pytest.raises(RuntimeError, match="NOT real"):
        ka.require_effective(client, mode="real")
    assert ka.require_effective(client, mode="mock_dryrun")["any_mock"] is True


def test_require_effective_refuses_unavailable_without_substitution(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import create_app
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    ka.configure_env(tmp_path, mode="real")
    client = TestClient(create_app())
    with pytest.raises(RuntimeError, match="NOT real"):
        ka.require_effective(client, mode="real")
    assert client.get("/api/system/backends").json()["any_mock"] is False   # never silently mock


def test_spy_records_without_changing_behaviour_and_restores():
    class Obj:
        def f(self, x):
            if x < 0:
                raise ValueError("neg")
            return x * 2
    o = Obj()
    with ka.spy(o, "f") as calls:
        assert o.f(3) == 6
        with pytest.raises(ValueError):
            o.f(-1)
    assert [c.get("result") for c in calls] == [6, None] and isinstance(calls[1]["exception"], ValueError)
    assert "f" not in o.__dict__ and o.f(2) == 4


def test_dev_only_guard(monkeypatch):
    monkeypatch.delenv("PHASE2_CONFIG_FROZEN", raising=False)
    assert ka.assert_dev_only("dev") == "dev"
    with pytest.raises(PermissionError):
        ka.assert_dev_only("test")
    with pytest.raises(PermissionError):
        ka.run_project_runner("track_b_retrieval", split="test")
    with pytest.raises(PermissionError):
        ka.run_project_runner("m8_evidence_eval")            # ignores split
    monkeypatch.setenv("PHASE2_CONFIG_FROZEN", "yes")
    assert ka.assert_dev_only("test") == "test"


def test_dev_questions_exclude_test_split():
    from phase2 import pipeline as pl
    qs = pl.load_dev_questions(ROOT)
    assert len(qs) == 13 and {q["split"] for q in qs} == {"dev"}
    idx = json.loads((ROOT / "evaluation/datasets/gold_labels/pilot_split_index.json").read_text("utf-8"))
    flat = json.dumps(idx)
    test_ids = {q["question_id"] for q in json.loads((ROOT / "evaluation/datasets/questions/pilot_questions_v1.json").read_text("utf-8"))["questions"] if q["split"] == "test"}
    assert len(test_ids) == 12 and not ({q["question_id"] for q in qs} & test_ids) and flat


def test_pin_revisions_with_fake_hub_and_failure_modes(monkeypatch, tmp_path):
    monkeypatch.setattr(ka, "PINNED_FILE", tmp_path / "absent.json")   # exercise the unpinned (resolve-main) path
    for c in ("EMBEDDING", "RERANKER", "LLM"):
        monkeypatch.delenv(f"PHASE2_PIN_{c}", raising=False)
    class Info:
        sha = "b" * 40
    class API:
        def model_info(self, model_id, revision=None):
            return Info()
    got = ka.pin_revisions(mode="real", api=API())
    assert {v["revision"] for v in got.values()} == {"b" * 40}
    assert all(v["source"] == "resolved_main_at_run_time" for v in got.values())
    class Bad:
        def model_info(self, *a, **k):
            raise OSError("offline")
    monkeypatch.delenv("PHASE2_ALLOW_UNPINNED", raising=False)
    with pytest.raises(RuntimeError, match="cannot pin"):
        ka.pin_revisions(mode="real", api=Bad())
    monkeypatch.setenv("PHASE2_PIN_LLM", "c" * 40)       # pre-pin must match what the hub resolves
    with pytest.raises(RuntimeError):
        ka.pin_revisions(mode="real", api=API())
    assert ka.pin_revisions(mode="mock_dryrun")["llm"]["revision"] is None


def test_results_assembly_keeps_sections_separate_and_labels_mock():
    final = {"mode": "bm25=real;dense=mock;rerank=mock;llm=mock",
             "backends": [{"component": c, "kind": "mock"} for c in ("embedding", "reranker", "llm")]}
    r = ka.assemble_results(run_id="x", mode="mock_dryrun", split="dev", revisions={}, final_backends=final,
                            parts={"automated_checks": {"a": 1}, "gold_token_proxy_metrics": {"b": 2}, "human_review": {"c": 3}})
    assert r["automated_checks"] != r["gold_token_proxy_metrics"] != r["human_review"]
    assert r["benchmark_eligible"] is False and r["real_backends_all"] is False and "MOCK" in r["WARNING"]
    real = ka.assemble_results(run_id="x", mode="real", split="dev", revisions={}, final_backends={"mode": "m", "backends": [{"component": c, "kind": "real"} for c in ("embedding", "reranker", "llm")]}, parts={})
    assert real["real_backends_all"] is True and real["benchmark_eligible"] is False   # smoke is never auto-promoted
    with pytest.raises(PermissionError):
        ka.assemble_results(run_id="x", mode="real", split="test", revisions={}, final_backends=final, parts={})


def test_compat_reports_blocked_not_pass_when_packages_missing(tmp_path, monkeypatch):
    from phase2 import compat_checks
    ka.configure_env(tmp_path, mode="mock_dryrun")
    from app.config import get_settings
    monkeypatch.setattr(compat_checks, "_ver", lambda pkg: None)
    ck = ka.Checks()
    compat_checks.run_compat(ck, get_settings())
    assert {i["status"] for i in ck.items} == {"BLOCKED"}


def test_notebook_cells_contain_no_synthetic_data_or_mock_substitution():
    src = (ROOT / "phase2/integration_cells.py").read_text("utf-8")
    assert "MockEmbeddingBackend" not in src and "os.environ.setdefault" not in src
    assert 'PHASE2_SPLIT' not in src and 'split="test"' not in src
    assert "assert_dev_only" in src and "require_effective" in src


def test_bundle_pins_file_is_valid_and_used_by_default(monkeypatch):
    pins = ka.load_bundle_pins()
    assert set(pins) == {"embedding", "reranker", "llm"} and all(len(v) == 40 for v in pins.values())
    for c in ("EMBEDDING", "RERANKER", "LLM"):
        monkeypatch.delenv(f"PHASE2_PIN_{c}", raising=False)
    seen = []
    class API:
        def model_info(self, model_id, revision=None):
            seen.append(revision)
            class I: sha = revision
            return I()
    got = ka.pin_revisions(mode="real", api=API())
    assert all(v["source"] == "pinned_in_bundle" for v in got.values())
    assert {v["revision"] for v in got.values()} == set(pins.values()) and None not in seen


def test_env_pin_overrides_bundle_pin_and_mismatch_raises(monkeypatch):
    monkeypatch.setenv("PHASE2_PIN_LLM", "d" * 40)
    class API:
        def model_info(self, model_id, revision=None):
            class I: sha = revision
            return I()
    assert ka.pin_revisions(mode="real", api=API())["llm"]["source"] == "pre_pinned_env"
    class Moved:
        def model_info(self, model_id, revision=None):
            class I: sha = "e" * 40
            return I()
    with pytest.raises(RuntimeError):
        ka.pin_revisions(mode="real", api=Moved())


def test_malformed_bundle_pin_file_raises(tmp_path):
    bad = tmp_path / "p.json"
    bad.write_text(json.dumps({"models": {"llm": {"model_id": "Qwen/Qwen2.5-1.5B-Instruct", "revision": "main"}}}), "utf-8")
    with pytest.raises(RuntimeError):
        ka.load_bundle_pins(bad)
    assert ka.load_bundle_pins(tmp_path / "nope.json") == {}


def test_results_carry_bundle_provenance_and_never_invent_a_commit(tmp_path):
    assert ka.load_bundle_provenance(tmp_path)["manifest"] == "absent"
    (tmp_path / "MANIFEST.json").write_text(json.dumps({"source_commit": "a" * 40, "source_tree": "b" * 40, "file_count": 1}), "utf-8")
    prov = ka.load_bundle_provenance(tmp_path)
    assert prov["source_commit"] == "a" * 40 and len(prov["manifest_sha256"]) == 64
