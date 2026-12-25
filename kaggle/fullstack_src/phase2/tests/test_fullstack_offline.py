"""Offline tests of the full-stack launcher pieces (no GPU, no models, no network, no browser, nothing installed).

The app is served only with MOCK backends here, labelled as such, to prove the launcher and the guards work.
"""

from __future__ import annotations

import inspect
import json
import os
import shutil
import socket
import subprocess
import urllib.error
import urllib.request

import pytest

from phase2 import fullstack_run as fr
from phase2 import kaggle_adapter as ka
from phase2 import real_server, torch_guard

ROOT = ka.BUNDLE_ROOT


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ---------------------------------------------------------------------------------------- torch guard
def test_constraint_pins_exactly_the_installed_guarded_distributions():
    snap = {"guarded_distributions": {"torch": "2.11.0+cu130", "nvidia-cublas-cu12": "12.4.5", "triton": "3.0.0"}}
    text = torch_guard.constraint_text(snap)
    assert "torch==2.11.0+cu130" in text and "nvidia-cublas-cu12==12.4.5" in text and "triton==3.0.0" in text
    assert text.splitlines()[0].startswith("#")


def test_pip_report_touching_torch_is_detected_and_other_packages_are_not():
    report = {"install": [{"metadata": {"name": "numpy", "version": "2.5.5"}},
                          {"metadata": {"name": "torch", "version": "2.16.0"}},
                          {"metadata": {"name": "nvidia_cudnn_cu12", "version": "9.1"}},
                          {"metadata": {"name": "Triton", "version": "3.1"}}]}
    assert torch_guard.report_touches_torch(report) == ["torch==2.16.0", "nvidia-cudnn-cu12==9.1", "triton==3.1"]
    assert torch_guard.report_touches_torch({"install": [{"metadata": {"name": "pydantic", "version": "2"}}]}) == []


def test_assert_unchanged_raises_on_any_change_and_passes_when_equal():
    a = {"guarded_distributions": {"torch": "2.11.0+cu130"}, "torch_runtime_version": "2.11.0+cu130", "cuda_runtime": "13.0",
         "cuda_available": True, "device": "Tesla T4"}
    torch_guard.assert_unchanged(a, dict(a))
    for key, val in (("torch_runtime_version", "2.16.0"), ("cuda_available", False), ("device", None)):
        with pytest.raises(torch_guard.TorchChanged):
            torch_guard.assert_unchanged(a, {**a, key: val})
    with pytest.raises(torch_guard.TorchChanged):
        torch_guard.assert_unchanged(a, {**a, "guarded_distributions": {"torch": "2.16.0"}})


def test_snapshot_has_the_documented_shape():
    snap = torch_guard.snapshot()
    assert "guarded_distributions" in snap and "torch" in snap


# ---------------------------------------------------------------------------------------- question selection
def test_pick_questions_uses_dev_split_only_and_reports_the_single_unanswerable():
    picks = fr.pick_questions(ROOT)
    qs = json.loads((ROOT / "evaluation/datasets/questions/pilot_questions_v1.json").read_text("utf-8"))["questions"]
    by_id = {q["question_id"]: q for q in qs}
    used = picks["question_ids"]
    assert all(by_id[i]["split"] == "dev" for i in used.values())
    test_texts = {q["question_text"] for q in qs if q["split"] == "test"}
    texts = {picks["queries"]["search"], picks["queries"]["qa"], picks["queries"]["agent"],
             *(e["text"] for e in picks["queries"]["extra_qa"])}
    assert not (texts & test_texts)
    assert picks["dev_counts"] == {"total": 13, "answerable": 12, "unanswerable": 1}
    labels = [e["label"] for e in picks["queries"]["extra_qa"]]
    assert labels == ["dev-unanswerable-gold", "smoke-nongold"]
    assert picks["queries"]["extra_qa"][1]["text"] == fr.SMOKE_PROMPT and fr.SMOKE_PROMPT not in {q["question_text"] for q in qs}
    assert os.path.exists(picks["pdf"]) and picks["corpus_hash"] == ka.verify_corpus(ROOT)["corpus_hash"]


def test_test_split_is_refused_without_the_frozen_flag(monkeypatch):
    monkeypatch.delenv("PHASE2_CONFIG_FROZEN", raising=False)
    with pytest.raises(PermissionError):
        ka.assert_dev_only("test")


# ---------------------------------------------------------------------------------------- the launcher
def test_launcher_is_loopback_only_with_no_host_parameter():
    assert real_server.LOCAL_HOST == "127.0.0.1"
    assert "host" not in inspect.signature(real_server.LocalServer.__init__).parameters
    assert real_server.LocalServer(1234).base_url == "http://127.0.0.1:1234"


def test_launcher_serves_the_one_app_on_loopback_with_labelled_mock_backends(tmp_path):
    real_server.configure("mock_dryrun", tmp_path / "data")
    port = free_port()
    srv = real_server.LocalServer(port, tmp_path / "logs" / "api.log")
    srv.start(timeout=60)
    try:
        assert srv.get_json("/api/health")
        rep = srv.get_json("/api/system/backends")
        assert {b["kind"] for b in rep["backends"]} == {"mock"} and rep["any_mock"] is True
        assert srv.get_json("/api/qa/model")  # same routes as the project app; nothing added
        spec = srv.get_json("/openapi.json")
        assert not [p for p in spec["paths"] if "phase2" in p or "fullstack" in p]
    finally:
        srv.stop()
    with pytest.raises((urllib.error.URLError, OSError)):
        urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2)
    assert (tmp_path / "logs" / "api.log").exists()


def test_unavailable_configuration_points_every_model_at_an_unloadable_id_and_never_a_mock(tmp_path, monkeypatch):
    for k in ("EMBEDDING_MODEL_REVISION", "RERANKER_MODEL_REVISION", "LLM_MODEL_REVISION"):
        monkeypatch.setenv(k, "a" * 40)
    env = real_server.configure("unavailable", tmp_path / "d")
    for k in ("EMBEDDING_MODEL_ID", "RERANKER_MODEL_ID", "LLM_MODEL_ID"):
        assert os.environ[k].startswith("phase2-unavailable/")
    assert "EMBEDDING_MODEL_REVISION" not in os.environ and env["EMBEDDING_BACKEND"] == "sentence_transformers"
    from fastapi.testclient import TestClient
    from app.main import create_app

    rep = TestClient(create_app()).get("/api/system/backends").json()
    assert all(b["kind"] != "mock" for b in rep["backends"]), "nothing may be substituted"
    assert all(b["model_id"].startswith("phase2-unavailable/") for b in rep["backends"])
    assert not any(b["model_loaded"] for b in rep["backends"])
    with pytest.raises(ValueError):
        real_server.configure("bogus", tmp_path)


# ---------------------------------------------------------------------------------------- environment probes
def test_environment_probes_return_values_or_none_without_raising():
    assert fr.node_major() is None or fr.node_major() >= 1
    chrome = fr.find_chrome()
    assert chrome is None or os.path.exists(chrome)
    assert isinstance(fr.gpu_query(), dict)


def test_orchestrator_refuses_an_output_directory_inside_the_bundle():
    assert fr.main(["preflight", "--out", str(ROOT / "oops")]) == 2


# ---------------------------------------------------------------------------------------- browser harness guards
@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed here")
@pytest.mark.parametrize("env,needle", [
    ({"E2E_BACKEND": "real"}, "requires E2E_EXTERNAL=1"),
    ({"E2E_BACKEND": "bogus"}, "must be mock|real|unavailable"),
    ({"E2E_BACKEND": "real", "E2E_EXTERNAL": "1"}, "requires E2E_PDF"),
])
def test_e2e_harness_refuses_unsafe_or_incomplete_configurations(env, needle, tmp_path):
    clean = {k: v for k, v in os.environ.items() if not k.startswith("E2E_")}
    p = subprocess.run(["node", str(ROOT / "frontend/e2e/run-e2e.mjs"), str(tmp_path)], capture_output=True, text=True,
                       env={**clean, **env}, cwd=str(ROOT / "frontend"), timeout=60)
    assert p.returncode != 0 and needle in (p.stderr + p.stdout)


def test_a_skipped_step_never_counts_as_exercised():
    steps = [{"name": "9 QA citation -> evidence", "ok": True, "skipped": True},
             {"name": "11 agent source path works too", "ok": True},
             {"name": "15c backend outage", "ok": False}]
    assert fr._ran(steps, "9 QA citation") is False
    assert fr._ran(steps, "11 agent source path") is True
    assert fr._ran(steps, "15c backend outage") is False
    assert fr._ran([], "9 QA citation") is False
