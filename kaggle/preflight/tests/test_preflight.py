"""Tests of the CPU-only preflight (pure logic; no network, no installs). Run: python -m pytest kaggle/preflight/tests -q"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
SCRIPT = HERE / "phase2_fullstack_preflight.py"
NOTEBOOK = HERE / "phase2_fullstack_preflight.ipynb"

spec = importlib.util.spec_from_file_location("p2pf", SCRIPT)
pf = importlib.util.module_from_spec(spec)
sys.modules["p2pf"] = pf
spec.loader.exec_module(pf)


def test_overall_status_and_exit_codes():
    assert pf.overall_status(["PASS", "PASS"]) == "PASS" and pf.exit_code("PASS") == 0
    assert pf.overall_status(["PASS", "BLOCKED"]) == "BLOCKED" and pf.exit_code("BLOCKED") == 1
    assert pf.overall_status(["BLOCKED", "FAIL", "PASS"]) == "FAIL" and pf.exit_code("FAIL") == 2


def test_pip_report_is_split_into_guarded_blocking_and_ordinary_changes():
    report = {"install": [{"metadata": {"name": "torch", "version": "2.16.0"}},
                          {"metadata": {"name": "nvidia_cudnn_cu12", "version": "9.1"}},
                          {"metadata": {"name": "Triton", "version": "3.1"}},
                          {"metadata": {"name": "numpy", "version": "2.5.5"}},
                          {"metadata": {"name": "pydantic", "version": "2.14.4"}},
                          {"metadata": {"name": "rank_bm25", "version": "0.2.2"}}]}
    got = pf.classify_pip_report(report, {"torch": "2.11.0+cu130", "numpy": "2.0.2", "pydantic": "2.14.4"})
    assert len(got["guarded_touched"]) == 3 and got["guarded_touched"][0].startswith("torch==2.16.0 (installed: 2.11.0+cu130)")
    assert got["would_change"] == ["numpy: 2.0.2 -> 2.5.5"] and got["would_add"] == ["rank-bm25==0.2.2"]
    assert pf.classify_pip_report({"install": []}, {})["guarded_touched"] == []


def test_constraint_pins_every_installed_guarded_distribution():
    text = pf.constraint_text({"torch": "2.11.0+cu130", "nvidia-cublas-cu12": "12.4.5.8"})
    assert "torch==2.11.0+cu130" in text and "nvidia-cublas-cu12==12.4.5.8" in text and text.startswith("#")
    assert pf.guarded_installed({"torch": "1", "numpy": "2", "nvidia-x": "3", "triton": "4"}) == {"nvidia-x": "3", "torch": "1", "triton": "4"}


@pytest.mark.parametrize("text,major", [("v24.16.0", 24), ("18.0.0", 18), ("v16.20.2", 16), ("", None), ("nope", None), (None, None)])
def test_node_major_parsing(text, major):
    assert pf.node_major(text) == major


def test_zip_member_names_must_stay_inside_the_bundle_folder():
    assert pf.safe_zip_names(["phase2_fullstack/a.py", "phase2_fullstack/x/y.json"]) == []
    bad = ["/abs", "../up", "phase2_fullstack/../up", "other/a", "phase2_fullstack\\evil"]
    assert pf.safe_zip_names(bad) == bad


def _args(tmp_path, **kw):
    base = dict(expected_sha256="0" * 64, expected_commit="1" * 40, zip=None, out=str(tmp_path), expect_gpu=False, local_test=True)
    return argparse.Namespace(**{**base, **kw})


def test_a_crashing_check_is_a_FAIL_never_a_pass(tmp_path, monkeypatch):
    def boom(_x):
        raise RuntimeError("kaboom")
    monkeypatch.setattr(pf, "CHECKS", [("ok", "fine", lambda x: ("PASS", "ok", {})), ("bad", "crashes", boom)])
    rep = pf.run_all(_args(tmp_path))
    assert rep["overall"] == "FAIL" and rep["counts"] == {"PASS": 1, "BLOCKED": 0, "FAIL": 1}
    assert "kaboom" in rep["checks"][1]["detail"] and rep["schema"] == pf.SCHEMA


def test_report_has_a_status_per_check_and_only_the_three_statuses(tmp_path, monkeypatch):
    monkeypatch.setattr(pf, "CHECKS", [("a", "A", lambda x: ("BLOCKED", "d", {"k": 1}))])
    rep = pf.run_all(_args(tmp_path))
    assert {c["status"] for c in rep["checks"]} <= {"PASS", "BLOCKED", "FAIL"} and rep["overall"] == "BLOCKED"
    assert set(rep["checks"][0]) == {"id", "title", "status", "detail", "evidence", "seconds"}
    json.dumps(rep)  # machine readable


def test_main_rejects_malformed_expected_values(tmp_path, capsys):
    assert pf.main(["--expected-sha256", "abc", "--expected-commit", "1" * 40, "--out", str(tmp_path)]) == 2
    assert pf.main(["--expected-sha256", "0" * 64, "--expected-commit", "nothex", "--out", str(tmp_path)]) == 2


def test_check_ids_are_unique_and_cover_every_requested_area():
    ids = [c[0] for c in pf.CHECKS]
    assert len(ids) == len(set(ids))
    for needed in ("python", "node", "npm", "browser", "torch_cuda", "runtime", "zip_sha256", "bundle_manifest", "pip_dry_run",
                   "npm_dry_run", "network", "no_side_effects"):
        assert needed in ids


def test_script_is_stdlib_only_and_can_only_dry_run_installers():
    tree = ast.parse(SCRIPT.read_text("utf-8"))
    mods = {n.names[0].name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import)} | \
           {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert mods <= set(sys.stdlib_module_names) | {"__future__"}, mods
    text = SCRIPT.read_text("utf-8")
    assert text.count('"pip", "install"') == 1 and '"pip", "install", "--dry-run"' in text
    assert text.count('"npm", "ci"') == 1 and '"npm", "ci", "--dry-run"' in text
    for forbidden in ("apt-get install", "conda install", "snapshot_download", "from_pretrained", "uvicorn", "--version\", \"install"):
        assert forbidden not in text.replace("apt_get", ""), forbidden


def test_notebook_embeds_exactly_this_script_and_carries_the_committed_artifact_values():
    nb = json.loads(NOTEBOOK.read_text("utf-8"))
    assert nb["nbformat"] == 4 and all(not c.get("outputs") for c in nb["cells"] if c["cell_type"] == "code")
    src = {c["id"]: "".join(c["source"]) for c in nb["cells"]}
    assert src["pf-02"].split("\n", 1)[1] == SCRIPT.read_text("utf-8"), "notebook cell 2 is out of sync with the script"
    assert re.search(r'EXPECTED_ZIP_SHA256 = "[0-9a-f]{64}"', src["pf-01"]) and re.search(r'EXPECTED_COMMIT = "[0-9a-f]{40}"', src["pf-01"])
    assert "--expect-gpu" in src["pf-03"] and "main([" in src["pf-03"]
    for k, v in src.items():  # each cell must compile on its own (a notebook cell is its own module-level unit)
        if k != "pf-00":
            compile(v, k, "exec")


def test_no_personal_paths_or_tokens_anywhere_in_the_preflight_files():
    for f in (SCRIPT, NOTEBOOK, HERE / "README.md"):
        low = f.read_text("utf-8").lower()
        for needle in ("kgat_", "c:\\users", "/users/", "dhara", "@gmail", "onedrive"):
            assert needle not in low, (f.name, needle)
