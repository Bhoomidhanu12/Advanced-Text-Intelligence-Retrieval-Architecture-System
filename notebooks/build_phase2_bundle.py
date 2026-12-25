"""Assemble notebooks/phase2_bundle/ from the project (read-only on the project).

Copies an explicit allowlist, preserving package paths; writes MANIFEST.json /
MANIFEST.sha256 and a deterministic zip. Re-run to refresh. Never touches originals.
Usage (repo root):  python notebooks/build_phase2_bundle.py
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
NB = REPO / "notebooks"
BUNDLE = NB / "phase2_bundle"

# bundle-authored (already in BUNDLE; not copied from the project)
AUTHORED = [
    "README.md", "requirements-kaggle.txt", ".env.kaggle.template", "DATA_AND_LICENSE_NOTES.md",
    "phase2/__init__.py", "phase2/kaggle_adapter.py", "phase2/verify_bundle.py",
    "phase2/integration_cells.py", "phase2/pipeline.py", "phase2/compat_checks.py",
    "phase2/tests/__init__.py", "phase2/tests/conftest.py",
    "phase2/tests/test_adapter_offline.py", "phase2/tests/test_phase2_integration.py",
]
GENERATED = ["phase2/phase2_integration_section.ipynb"]

COPY_TREES = [  # (project dir, suffixes allowed)
    ("backend/app", {".py"}),
    ("evaluation/metrics", {".py"}),
]
COPY_FILES = [
    "backend/requirements.txt", "backend/pytest.ini",
    "backend/tests/conftest.py", "backend/tests/test_dense_retrieval.py",
    "backend/tests/test_reranking.py", "backend/tests/test_grounded_qa.py",
    "backend/tests/test_honest_backends.py", "backend/tests/test_qa_rerank_integration.py",
    "backend/tests/test_agentic_rerank_integration.py",
    "evaluation/__init__.py",
    "evaluation/runners/__init__.py", "evaluation/runners/backend_labels.py",
    "evaluation/runners/build_pilot_corpus.py", "evaluation/runners/experiment_config.py",
    "evaluation/runners/run_track_b_retrieval.py", "evaluation/runners/run_track_c_qa.py",
    "evaluation/runners/run_m8_evidence_eval.py", "evaluation/runners/run_hardware_probe.py",
    "evaluation/datasets/corpus/corpus_manifest.json",
    "evaluation/datasets/questions/pilot_questions_v1.json",
    "evaluation/datasets/gold_labels/README.md",
    "evaluation/datasets/gold_labels/pilot_split_index.json",
    "evaluation/fixtures/agentic_qa_eval.json", "evaluation/fixtures/ranking_ci_fixture.json",
    "evaluation/protocols/annotation_protocol.md",
]
COPY_FILES += [f"evaluation/datasets/corpus/pdfs/{p.name}" for p in sorted((REPO / "evaluation/datasets/corpus/pdfs").glob("*.pdf"))]
SKIP_PARTS = {"__pycache__", ".venv", ".pytest_cache", "data"}


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main() -> int:
    # clean ONLY project-copied content (keep bundle-authored files)
    for sub in ("backend", "evaluation"):
        shutil.rmtree(BUNDLE / sub, ignore_errors=True)
    copied: list[str] = list(COPY_FILES)
    for d, suf in COPY_TREES:
        for p in sorted((REPO / d).rglob("*")):
            if p.is_file() and p.suffix in suf and not (set(p.relative_to(REPO).parts) & SKIP_PARTS):
                copied.append(p.relative_to(REPO).as_posix())
    entries = []
    for rel in sorted(set(copied)):
        src = REPO / rel
        if not src.exists():
            print("MISSING", rel); return 1
        dst = BUNDLE / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        entries.append({"bundle_path": rel, "origin": "project", "original_path": rel, "sha256": sha(dst), "bytes": dst.stat().st_size})

    # notebook from the percent-format cells
    cells, cur, kind = [], [], "code"
    def flush():
        if cur and "".join(cur).strip():
            body = "".join(cur).rstrip("\n")
            if kind == "markdown":
                body = "\n".join(l[2:] if l.startswith("# ") else l.lstrip("#") for l in body.splitlines())
                cells.append({"cell_type": "markdown", "metadata": {}, "source": body.splitlines(True)})
            else:
                cells.append({"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [], "source": body.splitlines(True)})
    for line in (BUNDLE / "phase2/integration_cells.py").read_text(encoding="utf-8").splitlines(True):
        if line.startswith("# %%"):
            flush(); cur = []; kind = "markdown" if "[markdown]" in line else "code"
        else:
            cur.append(line)
    flush()
    nb = {"cells": cells, "metadata": {"kernelspec": {"name": "python3", "display_name": "Python 3"}}, "nbformat": 4, "nbformat_minor": 5}
    (BUNDLE / GENERATED[0]).write_text(json.dumps(nb, indent=1), encoding="utf-8")

    for rel in AUTHORED + GENERATED:
        p = BUNDLE / rel
        if not p.exists():
            print("MISSING authored", rel); return 1
        entries.append({"bundle_path": rel, "origin": "bundle-authored", "original_path": None, "sha256": sha(p), "bytes": p.stat().st_size})
    entries.sort(key=lambda e: e["bundle_path"])

    try:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()
        dirty = bool(subprocess.check_output(["git", "status", "--porcelain", "backend/app", "evaluation"], cwd=REPO, text=True).strip())
    except Exception:
        commit, dirty = None, None
    manifest = {
        "bundle": "phase2_bundle", "format_version": 1,
        "source_git_head": commit, "source_tree_has_uncommitted_changes_in_backend_or_evaluation": dirty,
        "file_count": len(entries), "files": entries,
        "excluded_by_design": [".env*", ".venv", "__pycache__", "backend/data", "evaluation/results/**",
                               "evaluation/track_a/**", "track_a/**", "frontend/**", "docs/**"],
    }
    (BUNDLE / "MANIFEST.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (BUNDLE / "MANIFEST.sha256").write_text("".join(f"{e['sha256']}  {e['bundle_path']}\n" for e in entries), encoding="utf-8")

    zpath = NB / "phase2_bundle.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(BUNDLE.rglob("*")):
            if p.is_file() and not (set(p.relative_to(BUNDLE).parts) & {"__pycache__", "_dryrun_results_MOCK"}):
                zi = zipfile.ZipInfo(f"phase2_bundle/{p.relative_to(BUNDLE).as_posix()}", (2026, 12, 18, 0, 0, 0))
                zi.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(zi, p.read_bytes())
    print(f"bundle files: {len(entries)} | zip sha256: {sha(zpath)} | {zpath.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
