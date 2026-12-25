"""Tests for kaggle/build_phase2_bundle_from_git.py.

Every build runs in a throwaway git repository under pytest's tmp_path, using a copy of the real builder and
the real in-bundle verifier. Nothing touches this repository's working tree, index or ``notebooks/``.
No network, no models, no installs.   Run:  python -m pytest kaggle/tests -q
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

KAGGLE = Path(__file__).resolve().parents[1]
BUILDER_SRC = KAGGLE / "build_phase2_bundle_from_git.py"
OVERLAY_SRC = KAGGLE / "phase2_bundle_src"

GIT_ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
           "GIT_AUTHOR_DATE": "2026-12-20T10:00:00+00:00", "GIT_COMMITTER_DATE": "2026-12-20T10:00:00+00:00"}


def git(repo: Path, *args: str, check: bool = True) -> str:
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=GIT_ENV)
    if check and p.returncode != 0:
        raise AssertionError(f"git {args} failed: {p.stderr}")
    return p.stdout.strip()


def put(repo: Path, rel: str, data: bytes | str) -> None:
    f = repo / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))


def make_repo(tmp_path: Path, *, drop: tuple[str, ...] = (), extra: dict[str, bytes | str] | None = None,
              commit_builder: bool = True) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    git(repo, "init", "-q")
    git(repo, "config", "core.autocrlf", "false")
    files: dict[str, bytes | str] = {
        "backend/app/main.py": "print('app')\n", "backend/app/services/x.py": "X = 1\n",
        "backend/tests/conftest.py": "# conftest\n", "backend/tests/test_a.py": "def test_a():\n    assert True\n",
        "backend/pytest.ini": "[pytest]\n", "backend/requirements.txt": "a==1\n", "backend/requirements-dev.txt": "-r requirements.txt\n",
        "backend/requirements-gpu.txt": "b==2\n", "evaluation/__init__.py": "", "evaluation/metrics/__init__.py": "",
        "evaluation/metrics/qa.py": "Q = 1\n", "evaluation/runners/__init__.py": "", "evaluation/runners/r.py": "R = 1\n",
        "evaluation/datasets/corpus/corpus_manifest.json": "{}\n",
        "evaluation/datasets/questions/pilot_questions_v1.json": "{}\n",
        "evaluation/datasets/gold_labels/pilot_split_index.json": "{}\n",
        "evaluation/fixtures/agentic_qa_eval.json": "{}\n",
        "evaluation/protocols/annotation_protocol.md": "# protocol\n",
        "evaluation/protocols/track_a_stair_status.md": "# blocked\n",
        # must be excluded: not allowlisted
        "evaluation/results/raw/old.json": "{}\n", "frontend/src/a.ts": "x\n", "docs/readme.md": "x\n", "track_a/z.py": "z\n",
    }
    for i in range(5):
        files[f"evaluation/datasets/corpus/pdfs/doc{i}.pdf"] = b"%PDF-1.4\n" + bytes([i]) * 50
    cells = "# %% [markdown]\n# # Title\n\n# %%\nprint('hi')\n\n# %%\nx = 2\n"
    overlay = {
        "README.md": "# readme\n", "DATA_AND_LICENSE_NOTES.md": "notes\n", "requirements-kaggle.txt": "-r backend/requirements-dev.txt\n",
        ".env.kaggle.template": "PHASE2_MODE=real\n", "phase2/__init__.py": "", "phase2/kaggle_adapter.py": "A = 1\n",
        "phase2/integration_cells.py": cells, "phase2/pipeline.py": "P = 1\n", "phase2/compat_checks.py": "C = 1\n",
        "phase2/pinned_revisions.json": "{}\n", "phase2/tests/__init__.py": "", "phase2/tests/conftest.py": "",
        "phase2/tests/test_adapter_offline.py": "", "phase2/tests/test_phase2_integration.py": "",
    }
    for rel, data in overlay.items():
        files[f"kaggle/phase2_bundle_src/{rel}"] = data
    # frontend + full-stack overlay: present in the repo, selected ONLY by the fullstack profile
    for rel, data in {
        "frontend/package.json": "{}\n", "frontend/package-lock.json": "{}\n", "frontend/vite.config.ts": "export default {};\n",
        "frontend/index.html": "<html></html>\n", "frontend/tsconfig.json": "{}\n", "frontend/e2e/run-e2e.mjs": "// e2e\n",
        "frontend/e2e/mock_server.py": "# mock\n", "frontend/src/App.tsx": "export {};\n", "frontend/src/api.ts": "export {};\n",
        "frontend/tests/a.test.ts": "// t\n", "frontend/README.md": "# fe\n",
    }.items():
        files[rel] = data
    fs_cells = "# %% [markdown]\n# # Full stack\n\n# %%\nprint('fs')\n"
    for rel, data in {
        "FULLSTACK_README.md": "# fullstack\n", "phase2/real_server.py": "R = 1\n", "phase2/torch_guard.py": "T = 1\n",
        "phase2/fullstack_run.py": "F = 1\n", "phase2/fullstack_cells.py": fs_cells, "phase2/tests/test_fullstack_offline.py": "",
    }.items():
        files[f"kaggle/fullstack_src/{rel}"] = data
    files["kaggle/phase2_bundle_src/phase2/verify_bundle.py"] = (OVERLAY_SRC / "phase2" / "verify_bundle.py").read_bytes()
    for d in drop:
        files.pop(d, None)
    files.update(extra or {})
    for rel, data in files.items():
        put(repo, rel, data)
    if commit_builder:
        shutil.copyfile(BUILDER_SRC, repo / "kaggle" / "build_phase2_bundle_from_git.py")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "fixture")
    return repo


def run_builder(repo: Path, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    script = repo / "kaggle" / "build_phase2_bundle_from_git.py"
    return subprocess.run([sys.executable, "-I", str(script), *args], capture_output=True, text=True,
                          cwd=str(cwd or repo), env=GIT_ENV)


def build(repo: Path, out: Path, commit: str = "HEAD", profile: str | None = None) -> subprocess.CompletedProcess:
    extra = ["--profile", profile] if profile else []
    return run_builder(repo, "build", "--repo", str(repo), "--commit", commit, "--out-dir", str(out), *extra)


@pytest.fixture()
def built(tmp_path):
    repo = make_repo(tmp_path)
    out = tmp_path / "out" / "phase2_bundle_x"
    r = build(repo, out)
    assert r.returncode == 0, r.stderr
    return repo, out, json.loads(r.stdout)


def manifest(out: Path) -> dict:
    return json.loads((out / "MANIFEST.json").read_text("utf-8"))


# ------------------------------------------------------------------------------------------ success ----
def test_build_records_commit_tree_and_per_file_blob_and_sha256(built):
    repo, out, res = built
    commit = git(repo, "rev-parse", "HEAD")
    m = manifest(out)
    assert m["source_commit"] == commit == res["commit"] and m["source_tree"] == git(repo, "rev-parse", "HEAD^{tree}")
    assert m["format_version"] == 2 and m["builder"]["path"] == "kaggle/build_phase2_bundle_from_git.py"
    assert m["builder"]["git_blob"] == git(repo, "rev-parse", "HEAD:kaggle/build_phase2_bundle_from_git.py")
    for f in m["files"]:
        data = (out / f["bundle_path"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == f["sha256"] and len(data) == f["bytes"]
        if f["origin"] != "generated":
            assert f["git_blob"] == git(repo, "rev-parse", f"HEAD:{f['source_path']}")
    assert m["file_count"] == len(m["files"]) and {f["origin"] for f in m["files"]} == {"project", "authored", "generated"}


def test_allowlist_excludes_results_frontend_docs_and_track_a(built):
    _repo, out, _ = built
    paths = {f["bundle_path"] for f in manifest(out)["files"]}
    assert not any(p.startswith(("evaluation/results", "frontend", "docs", "track_a", "kaggle/")) for p in paths)
    assert "backend/tests/test_a.py" in paths and "backend/app/services/x.py" in paths
    assert "evaluation/protocols/track_a_stair_status.md" in paths and "phase2/phase2_integration_section.ipynb" in paths


def test_zip_matches_directory_and_sidecar_and_verifies(built):
    _repo, out, res = built
    z = Path(res["zip"])
    side = z.with_name(z.name + ".sha256").read_text().split()[0]
    assert side == hashlib.sha256(z.read_bytes()).hexdigest() == res["zip_sha256"]
    with zipfile.ZipFile(z) as zf:
        names = zf.namelist()
        assert names == sorted(names) and all(n.startswith("phase2_bundle/") for n in names)
        assert {n[len("phase2_bundle/"):] for n in names} == {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}
        assert all(i.compress_type == zipfile.ZIP_STORED and i.date_time[:3] == (2026, 12, 20) for i in zf.infolist())
    v = subprocess.run([sys.executable, "-I", str(BUILDER_SRC), "verify", "--bundle-dir", str(out), "--zip", str(z),
                        "--expect-commit", res["commit"]], capture_output=True, text=True)
    assert v.returncode == 0 and "problems: 0" in v.stdout, v.stdout


def test_second_build_is_byte_identical(tmp_path):
    repo = make_repo(tmp_path)
    a, b = tmp_path / "o1" / "phase2_bundle_a", tmp_path / "o2" / "phase2_bundle_b"
    ra, rb = build(repo, a), build(repo, b)
    assert ra.returncode == rb.returncode == 0
    za, zb = json.loads(ra.stdout), json.loads(rb.stdout)
    assert za["zip_sha256"] == zb["zip_sha256"] and za["manifest_sha256"] == zb["manifest_sha256"]
    assert Path(za["zip"]).read_bytes() == Path(zb["zip"]).read_bytes()


def test_generated_notebook_is_valid_and_deterministic(built):
    _repo, out, _ = built
    nb = json.loads((out / "phase2/phase2_integration_section.ipynb").read_text("utf-8"))
    assert nb["nbformat"] == 4 and [c["cell_type"] for c in nb["cells"]] == ["markdown", "code", "code"]
    assert len({c["id"] for c in nb["cells"]}) == 3 and all(not c.get("outputs") for c in nb["cells"])


# ------------------------------------------------------------- reads the commit, not the working tree ----
def test_working_tree_changes_and_untracked_files_never_leak(tmp_path):
    repo = make_repo(tmp_path)
    put(repo, "backend/app/main.py", "print('DIRTY')\n")                      # unstaged edit
    put(repo, "backend/app/untracked.py", "secret = 1\n")                     # untracked
    put(repo, "backend/tests/staged.py", "s = 1\n"); git(repo, "add", "backend/tests/staged.py")   # staged, uncommitted
    put(repo, "evaluation/datasets/corpus/pdfs/doc0.pdf", b"CHANGED")
    out = tmp_path / "o" / "phase2_bundle_c"
    r = build(repo, out)
    assert r.returncode == 0, r.stderr
    assert (out / "backend/app/main.py").read_text() == "print('app')\n"
    assert not (out / "backend/app/untracked.py").exists() and not (out / "backend/tests/staged.py").exists()
    assert (out / "evaluation/datasets/corpus/pdfs/doc0.pdf").read_bytes().startswith(b"%PDF")


def test_crlf_working_tree_does_not_change_blob_bytes(tmp_path):
    repo = make_repo(tmp_path)
    put(repo, "backend/app/main.py", b"print('app')\r\n")                     # CRLF on disk, LF in the blob
    out = tmp_path / "o" / "phase2_bundle_d"
    assert build(repo, out).returncode == 0
    assert (out / "backend/app/main.py").read_bytes() == b"print('app')\n"


def test_can_build_an_older_commit(tmp_path):
    repo = make_repo(tmp_path)
    first = git(repo, "rev-parse", "HEAD")
    put(repo, "backend/app/main.py", "print('v2')\n"); git(repo, "commit", "-aq", "-m", "v2")
    out = tmp_path / "o" / "phase2_bundle_e"
    assert build(repo, out, first).returncode == 0 and manifest(out)["source_commit"] == first
    assert (out / "backend/app/main.py").read_text() == "print('app')\n"


# ---------------------------------------------------------------------------------------- refusals ----
def _clean_failure(r, out: Path):
    assert r.returncode == 2 and "BUILD REFUSED" in r.stderr, (r.returncode, r.stderr)
    assert not out.exists() and not out.with_name(out.name + ".staging").exists()
    assert not out.with_name(out.name + ".zip").exists()


def test_refuses_existing_out_dir_and_does_not_touch_it(tmp_path):
    repo = make_repo(tmp_path)
    out = tmp_path / "o" / "phase2_bundle_f"
    out.mkdir(parents=True); (out / "keep.txt").write_text("mine")
    r = build(repo, out)
    assert r.returncode == 2 and "already exists" in r.stderr and (out / "keep.txt").read_text() == "mine"


def test_refuses_legacy_names_notebooks_dir_and_in_repo_output(tmp_path):
    repo = make_repo(tmp_path)
    for target in (tmp_path / "o" / "phase2_bundle", repo / "notebooks" / "phase2_bundle_z", repo / "somewhere"):
        r = build(repo, target)
        assert r.returncode == 2 and "BUILD REFUSED" in r.stderr, target
        assert not target.exists()


def test_missing_required_file_fails_closed(tmp_path):
    repo = make_repo(tmp_path, drop=("evaluation/fixtures/agentic_qa_eval.json",))
    out = tmp_path / "o" / "phase2_bundle_g"
    r = build(repo, out)
    _clean_failure(r, out); assert "agentic_qa_eval.json" in r.stderr


def test_missing_overlay_file_fails_closed(tmp_path):
    repo = make_repo(tmp_path, drop=("kaggle/phase2_bundle_src/phase2/pinned_revisions.json",))
    out = tmp_path / "o" / "phase2_bundle_h"
    r = build(repo, out); _clean_failure(r, out); assert "pinned_revisions.json" in r.stderr


def test_too_few_pdfs_fails_closed(tmp_path):
    repo = make_repo(tmp_path, drop=("evaluation/datasets/corpus/pdfs/doc4.pdf",))
    out = tmp_path / "o" / "phase2_bundle_i"
    _clean_failure(build(repo, out), out)


@pytest.mark.parametrize("bad", ["evaluation/datasets/.env", "evaluation/datasets/corpus/key.pem", "evaluation/fixtures/w.npy",
                                 "evaluation/datasets/__pycache__/a.pyc", "evaluation/fixtures/data/x.json",
                                 "backend/app/.venv/lib.py", "evaluation/datasets/kaggle.json"])
def test_deny_listed_paths_under_allowlisted_trees_fail_closed(tmp_path, bad):
    repo = make_repo(tmp_path, extra={bad: "x"})
    out = tmp_path / "o" / "phase2_bundle_j"
    r = build(repo, out); _clean_failure(r, out); assert "refused" in r.stderr


def test_symlink_in_allowlisted_tree_fails_closed(tmp_path):
    repo = make_repo(tmp_path)
    blob = subprocess.run(["git", "-C", str(repo), "hash-object", "-w", "--stdin"], input="target", capture_output=True,
                          text=True, env=GIT_ENV).stdout.strip()
    git(repo, "update-index", "--add", "--cacheinfo", f"120000,{blob},backend/app/link.py")
    git(repo, "commit", "-q", "-m", "symlink")
    out = tmp_path / "o" / "phase2_bundle_k"
    r = build(repo, out); _clean_failure(r, out); assert "symlink" in r.stderr.lower()


def test_oversize_file_fails_closed(tmp_path):
    repo = make_repo(tmp_path, extra={"evaluation/datasets/corpus/pdfs/big.pdf": b"0" * (5 * 1024 * 1024 + 1)})
    out = tmp_path / "o" / "phase2_bundle_l"
    r = build(repo, out); _clean_failure(r, out); assert "exceeds" in r.stderr


def test_overlay_cannot_shadow_project_or_manifest_paths(tmp_path):
    for bad in ("backend/app/main.py", "MANIFEST.json", "evaluation/x.py"):
        repo = make_repo(tmp_path / bad.replace("/", "_"), extra={f"kaggle/phase2_bundle_src/{bad}": "evil"})
        out = tmp_path / "o" / f"phase2_bundle_{bad.replace('/', '_')}"
        _clean_failure(build(repo, out), out)


def test_builder_not_in_commit_is_refused(tmp_path):
    repo = make_repo(tmp_path, commit_builder=False)
    shutil.copyfile(BUILDER_SRC, repo / "kaggle" / "build_phase2_bundle_from_git.py")   # on disk, untracked
    out = tmp_path / "o" / "phase2_bundle_m"
    r = build(repo, out); _clean_failure(r, out); assert "not in commit" in r.stderr


def test_builder_on_disk_differing_from_committed_blob_is_refused(tmp_path):
    repo = make_repo(tmp_path)
    script = repo / "kaggle" / "build_phase2_bundle_from_git.py"
    script.write_text(script.read_text("utf-8") + "\n# local edit\n", "utf-8")
    out = tmp_path / "o" / "phase2_bundle_n"
    r = build(repo, out); _clean_failure(r, out); assert "differs" in r.stderr


def test_unknown_commit_is_refused(tmp_path):
    repo = make_repo(tmp_path)
    out = tmp_path / "o" / "phase2_bundle_o"
    r = build(repo, out, "deadbeef" * 5)
    _clean_failure(r, out)


# ------------------------------------------------------------------------------------------ verify ----
def _verify(out: Path, *extra: str):
    return subprocess.run([sys.executable, "-I", str(BUILDER_SRC), "verify", "--bundle-dir", str(out), *extra],
                          capture_output=True, text=True)


def test_verify_detects_modified_missing_extra_and_manifest_tampering(built):
    _repo, out, res = built
    assert _verify(out, "--expect-commit", res["commit"]).returncode == 0
    assert _verify(out, "--expect-commit", "0" * 40).returncode == 1

    f = out / "backend/app/main.py"; orig = f.read_bytes()
    f.write_bytes(orig + b"#"); r = _verify(out); assert r.returncode == 1 and "sha256_mismatch" in r.stdout
    f.write_bytes(orig)
    f.unlink(); r = _verify(out); assert r.returncode == 1 and "missing" in r.stdout
    f.write_bytes(orig)
    (out / "extra.py").write_text("x"); r = _verify(out); assert r.returncode == 1 and "unlisted_file" in r.stdout
    (out / "extra.py").unlink()
    mp = out / "MANIFEST.json"; mraw = mp.read_bytes()
    mp.write_bytes(mraw.replace(res["commit"].encode(), b"f" * 40))
    r = _verify(out); assert r.returncode == 1 and "manifest_sha256_disagrees" in r.stdout
    mp.write_bytes(mraw)
    assert _verify(out).returncode == 0


def test_verify_ignores_runtime_pycache_but_not_other_files(built):
    _repo, out, _ = built
    (out / "phase2" / "__pycache__").mkdir()
    (out / "phase2" / "__pycache__" / "a.pyc").write_bytes(b"x")
    assert _verify(out).returncode == 0


def test_verify_detects_zip_tampering(built):
    _repo, out, res = built
    z = Path(res["zip"])
    assert _verify(out, "--zip", str(z)).returncode == 0
    z.write_bytes(z.read_bytes() + b"\0")
    r = _verify(out, "--zip", str(z)); assert r.returncode == 1 and "zip_sha256_mismatch" in r.stdout


def test_git_blob_ids_in_manifest_are_checked_offline(built):
    _repo, out, _ = built
    mp = out / "MANIFEST.json"
    m = json.loads(mp.read_text("utf-8"))
    for f in m["files"]:
        if f["origin"] == "project":
            f["git_blob"] = "1" * 40; break
    new = (json.dumps(m, indent=1, sort_keys=True) + "\n").encode()
    mp.write_bytes(new)
    # keep MANIFEST.sha256 consistent so only the blob id is wrong
    side = (out / "MANIFEST.sha256")
    lines = side.read_text().splitlines()[:-1] + [f"{hashlib.sha256(new).hexdigest()}  MANIFEST.json"]
    side.write_text("\n".join(lines) + "\n")
    r = _verify(out); assert r.returncode == 1 and "git_blob_mismatch" in r.stdout


# ----------------------------------------------------------------------------- real overlay sanity ----
def test_real_overlay_has_every_required_file_lf_endings_and_no_secrets():
    sys.path.insert(0, str(KAGGLE))
    try:
        import build_phase2_bundle_from_git as b
    finally:
        sys.path.pop(0)
    for rel in b.OVERLAY_REQUIRED:
        f = OVERLAY_SRC / rel
        assert f.is_file(), rel
        data = f.read_bytes()
        assert b"\r\n" not in data, f"{rel} has CRLF; overlay sources are stored LF"
        low = data.lower()
        assert b"c:\\users" not in low and b"/users/" not in low, f"{rel} contains a local path"
    assert not any(b.deny_reason(p.relative_to(OVERLAY_SRC).as_posix()) for p in OVERLAY_SRC.rglob("*") if p.is_file()
                   and "__pycache__" not in p.parts and p.name != ".env.kaggle.template")


def test_overlay_template_holds_placeholders_only():
    text = (OVERLAY_SRC / ".env.kaggle.template").read_text("utf-8")
    for line in text.splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            val = line.split("=", 1)[1].strip()
            assert "token" not in line.lower() or val == "", f"template line carries a value: {line!r}"


def test_manifest_embeds_no_machine_specific_data(built):
    _repo, out, _ = built
    raw = (out / "MANIFEST.json").read_text("utf-8")
    assert "build_environment" not in raw and "python" not in manifest(out).get("policy", {})
    for needle in ("C:\\\\", "/Users/", "/home/", "tmp_path", "pytest-of"):
        assert needle not in raw



# ======================================================================================= profiles
FRONTEND_FILES = {"frontend/package.json", "frontend/package-lock.json", "frontend/vite.config.ts", "frontend/index.html",
                  "frontend/tsconfig.json", "frontend/e2e/run-e2e.mjs", "frontend/e2e/mock_server.py", "frontend/src/App.tsx",
                  "frontend/src/api.ts", "frontend/src/a.ts", "frontend/tests/a.test.ts", "frontend/README.md"}
FULLSTACK_ONLY = {"FULLSTACK_README.md", "phase2/real_server.py", "phase2/torch_guard.py", "phase2/fullstack_run.py",
                  "phase2/fullstack_cells.py", "phase2/tests/test_fullstack_offline.py", "phase2/phase2_fullstack.ipynb"}


def _paths(out: Path) -> set[str]:
    return {f["bundle_path"] for f in manifest(out)["files"]}


def test_backend_profile_file_set_is_unchanged_by_the_presence_of_fullstack_sources(built):
    _repo, out, _ = built
    paths = _paths(out)
    assert not (paths & FRONTEND_FILES) and not (paths & FULLSTACK_ONLY)
    assert manifest(out)["profile"] == "backend" and manifest(out)["bundle_name"] == "phase2_bundle"
    assert "phase2/phase2_integration_section.ipynb" in paths


def test_default_and_explicit_backend_profile_are_byte_identical(tmp_path):
    repo = make_repo(tmp_path)
    a, b = tmp_path / "o1" / "phase2_bundle_a", tmp_path / "o2" / "phase2_bundle_b"
    ra, rb = build(repo, a), build(repo, b, profile="backend")
    assert ra.returncode == rb.returncode == 0
    assert json.loads(ra.stdout)["zip_sha256"] == json.loads(rb.stdout)["zip_sha256"]


def test_fullstack_profile_adds_frontend_and_launcher_on_top_of_the_unchanged_backend_set(tmp_path):
    repo = make_repo(tmp_path)
    bo, fo = tmp_path / "o" / "phase2_bundle_b", tmp_path / "o" / "phase2_fullstack_f"
    rb, rf = build(repo, bo), build(repo, fo, profile="fullstack")
    assert rb.returncode == 0 and rf.returncode == 0, rf.stderr
    backend, full = _paths(bo), _paths(fo)
    assert backend < full and full - backend == FRONTEND_FILES | FULLSTACK_ONLY
    for rel in backend:                      # every backend file is byte-identical in the fullstack bundle
        assert (bo / rel).read_bytes() == (fo / rel).read_bytes(), rel
    m = manifest(fo)
    assert m["profile"] == "fullstack" and m["bundle_name"] == "phase2_fullstack"
    assert {f["origin"] for f in m["files"] if f["bundle_path"] in FRONTEND_FILES} == {"project"}
    assert {f["origin"] for f in m["files"] if f["bundle_path"] in FULLSTACK_ONLY - {"phase2/phase2_fullstack.ipynb"}} == {"authored"}
    nb = json.loads((fo / "phase2/phase2_fullstack.ipynb").read_text("utf-8"))
    assert [c["cell_type"] for c in nb["cells"]] == ["markdown", "code"]
    with zipfile.ZipFile(json.loads(rf.stdout)["zip"]) as z:
        assert all(n.startswith("phase2_fullstack/") for n in z.namelist())


def test_fullstack_build_verifies_and_rebuilds_byte_identically(tmp_path):
    repo = make_repo(tmp_path)
    a, b = tmp_path / "o1" / "phase2_fullstack_a", tmp_path / "o2" / "phase2_fullstack_b"
    ra, rb = build(repo, a, profile="fullstack"), build(repo, b, profile="fullstack")
    za, zb = json.loads(ra.stdout), json.loads(rb.stdout)
    assert za["zip_sha256"] == zb["zip_sha256"] and Path(za["zip"]).read_bytes() == Path(zb["zip"]).read_bytes()
    v = subprocess.run([sys.executable, "-I", str(BUILDER_SRC), "verify", "--bundle-dir", str(a), "--zip", za["zip"],
                        "--expect-commit", za["commit"]], capture_output=True, text=True)
    assert v.returncode == 0 and "problems: 0" in v.stdout, v.stdout


def test_fullstack_excludes_node_modules_dist_and_other_unallowlisted_frontend_files(tmp_path):
    repo = make_repo(tmp_path, extra={"frontend/dist/index.js": "x", "frontend/tsconfig.tsbuildinfo": "{}", "frontend/.env": "SECRET=1",
                                      "frontend/notes.txt": "n"})
    out = tmp_path / "o" / "phase2_fullstack_x"
    assert build(repo, out, profile="fullstack").returncode == 0
    p = _paths(out)
    assert not any(x.startswith("frontend/dist") or x.endswith("tsbuildinfo") or x.endswith(".env") or x.endswith("notes.txt") for x in p)


@pytest.mark.parametrize("bad", ["frontend/src/node_modules/a.js", "frontend/src/.env", "frontend/e2e/key.pem", "frontend/tests/data/x.json"])
def test_fullstack_deny_listed_paths_fail_closed(tmp_path, bad):
    repo = make_repo(tmp_path, extra={bad: "x"})
    out = tmp_path / "o" / "phase2_fullstack_d"
    r = build(repo, out, profile="fullstack"); _clean_failure(r, out); assert "refused" in r.stderr
    # the same repo still builds the backend profile: the frontend is simply not selected there
    assert build(repo, tmp_path / "o" / "phase2_bundle_ok").returncode == 0


@pytest.mark.parametrize("missing", ["frontend/package-lock.json", "frontend/e2e/run-e2e.mjs", "frontend/src/App.tsx",
                                     "kaggle/fullstack_src/phase2/real_server.py", "kaggle/fullstack_src/phase2/torch_guard.py",
                                     "kaggle/fullstack_src/phase2/fullstack_cells.py"])
def test_fullstack_missing_required_file_fails_closed(tmp_path, missing):
    repo = make_repo(tmp_path, drop=(missing,))
    out = tmp_path / "o" / "phase2_fullstack_m"
    r = build(repo, out, profile="fullstack"); _clean_failure(r, out); assert Path(missing).name in r.stderr
    assert build(repo, tmp_path / "o" / "phase2_bundle_ok").returncode == 0          # backend profile unaffected


def test_fullstack_overlays_may_not_shadow_each_other_or_project_paths(tmp_path):
    for i, bad in enumerate(("kaggle/fullstack_src/phase2/kaggle_adapter.py", "kaggle/fullstack_src/frontend/x.ts",
                             "kaggle/fullstack_src/MANIFEST.json")):
        repo = make_repo(tmp_path / f"r{i}", extra={bad: "evil"})
        out = tmp_path / "o" / f"phase2_fullstack_s{i}"
        _clean_failure(build(repo, out, profile="fullstack"), out)


def test_unknown_profile_is_rejected(tmp_path):
    repo = make_repo(tmp_path)
    r = build(repo, tmp_path / "o" / "phase2_fullstack_u", profile="everything")
    assert r.returncode != 0 and not (tmp_path / "o" / "phase2_fullstack_u").exists()


def test_fullstack_legacy_output_names_are_refused(tmp_path):
    repo = make_repo(tmp_path)
    r = build(repo, tmp_path / "o" / "phase2_fullstack", profile="fullstack")
    assert r.returncode == 2 and "BUILD REFUSED" in r.stderr


def test_real_fullstack_overlay_files_exist_are_lf_compile_and_carry_no_local_paths():
    import py_compile
    sys.path.insert(0, str(KAGGLE))
    try:
        import build_phase2_bundle_from_git as b
    finally:
        sys.path.pop(0)
    root = KAGGLE / "fullstack_src"
    for rel in b.FULLSTACK_OVERLAY_REQUIRED:
        f = root / rel
        assert f.is_file(), rel
        data = f.read_bytes()
        assert b"\r\n" not in data, f"{rel} has CRLF"
        low = data.lower()
        assert b"c:\\users" not in low.replace(b"c:\\users\\testuser", b"") and b"/users/" not in low and b"kgat_" not in low, rel
        if rel.endswith(".py"):
            py_compile.compile(str(f), cfile=str(f) + ".chk", doraise=True)
            Path(str(f) + ".chk").unlink()
    assert not [p for p in root.rglob("*") if p.is_file() and b.deny_reason(p.relative_to(root).as_posix())
                and "__pycache__" not in p.parts]
