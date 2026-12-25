#!/usr/bin/env python3
"""Build the Phase 2B Kaggle bundle from a Git COMMIT (never from the working tree).

    python kaggle/build_phase2_bundle_from_git.py build  --commit <rev> --out-dir <new-dir> [--profile backend|fullstack]
    python kaggle/build_phase2_bundle_from_git.py verify --bundle-dir <dir> [--zip <zip>] [--expect-commit <sha>]

Design rules (see docs/audit/D3_BUNDLE_BUILDER_AUDIT.md):
  * Every byte comes from a git blob of the named commit (``git ls-tree`` / ``git cat-file --batch``).
    Uncommitted, untracked, ignored and CRLF-smudged working-tree files cannot leak in.
  * The commit must itself contain this builder and the authored overlay; the builder file on disk must be
    byte-equal (modulo line endings) to the blob in that commit, so the manifest can name it truthfully.
  * Output goes ONLY to a new, explicit ``--out-dir``. An existing path is refused, and the legacy
    ``notebooks/phase2_bundle*`` locations are refused outright. Nothing is ever overwritten or removed
    except this run's own staging directory.
  * Fails closed: missing required file, unexpected file under an allowlisted tree, deny-listed name,
    symlink/submodule, oversize file, unknown overlay file, or any manifest/output disagreement.
  * Deterministic: same commit -> byte-identical zip (sorted entries, STORED, fixed attrs, commit-date mtime).
  * No network, no installs, no model downloads. Standard library only. Reads no secrets.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path, PurePosixPath

BUILDER_PATH = "kaggle/build_phase2_bundle_from_git.py"
OVERLAY_ROOT = "kaggle/phase2_bundle_src"
MANIFEST_FORMAT = 2
BUNDLE_DIRNAME = "phase2_bundle"            # backend profile (the default; its output is unchanged by profiles)
FULLSTACK_OVERLAY_ROOT = "kaggle/fullstack_src"
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_TOTAL_BYTES = 64 * 1024 * 1024
NOTEBOOK_PATH = "phase2/phase2_integration_section.ipynb"
CELLS_PATH = "phase2/integration_cells.py"
FULLSTACK_NOTEBOOK_PATH = "phase2/phase2_fullstack.ipynb"
FULLSTACK_CELLS_PATH = "phase2/fullstack_cells.py"

# --- profiles. `backend` is the verified backend bundle and MUST keep its exact file set; `fullstack` adds the
# frontend, the browser harness and the full-stack launcher on top of it (backend files are never altered).
FRONTEND_TREES = [("frontend/src/", "*"), ("frontend/tests/", "*"), ("frontend/e2e/", "*")]
FRONTEND_FILES = ["frontend/package.json", "frontend/package-lock.json", "frontend/index.html", "frontend/tsconfig.json",
                  "frontend/tsconfig.node.json", "frontend/tsconfig.test.json", "frontend/vite.config.ts", "frontend/README.md"]
FRONTEND_REQUIRED = ["frontend/package.json", "frontend/package-lock.json", "frontend/vite.config.ts", "frontend/e2e/run-e2e.mjs",
                     "frontend/src/App.tsx", "frontend/src/api.ts"]
FULLSTACK_OVERLAY_REQUIRED = ["FULLSTACK_README.md", "phase2/real_server.py", "phase2/torch_guard.py", "phase2/fullstack_run.py",
                              FULLSTACK_CELLS_PATH, "phase2/tests/test_fullstack_offline.py"]
PROFILES = {
    "backend": {"dirname": "phase2_bundle", "overlays": [OVERLAY_ROOT], "frontend": False,
                "notebooks": [(CELLS_PATH, NOTEBOOK_PATH)]},
    "fullstack": {"dirname": "phase2_fullstack", "overlays": [OVERLAY_ROOT, FULLSTACK_OVERLAY_ROOT], "frontend": True,
                  "notebooks": [(CELLS_PATH, NOTEBOOK_PATH), (FULLSTACK_CELLS_PATH, FULLSTACK_NOTEBOOK_PATH)]},
}

# --- project allowlist: (directory prefix, fnmatch pattern for the path below it, recursive) -------------
PROJECT_TREES = [
    ("backend/app/", "*.py", True),
    ("backend/tests/", "*.py", True),
    ("evaluation/metrics/", "*.py", True),
    ("evaluation/runners/", "*.py", True),
    ("evaluation/datasets/", "*", True),
    ("evaluation/fixtures/", "*", True),
]
PROJECT_FILES = [
    "backend/pytest.ini", "backend/requirements.txt", "backend/requirements-dev.txt", "backend/requirements-gpu.txt",
    "evaluation/__init__.py", "evaluation/protocols/annotation_protocol.md",
    # needed by backend/tests/test_m11_evaluation.py::test_track_a_blocker_documented (reads this exact path)
    "evaluation/protocols/track_a_stair_status.md",
]
# Files that MUST exist in the commit; a missing one aborts the build.
REQUIRED = [
    "backend/app/main.py", "backend/pytest.ini", "backend/requirements-dev.txt", "backend/requirements-gpu.txt",
    "backend/tests/conftest.py", "evaluation/__init__.py", "evaluation/metrics/qa.py",
    "evaluation/datasets/corpus/corpus_manifest.json", "evaluation/datasets/questions/pilot_questions_v1.json",
    "evaluation/datasets/gold_labels/pilot_split_index.json", "evaluation/fixtures/agentic_qa_eval.json",
]
OVERLAY_REQUIRED = [
    "README.md", "DATA_AND_LICENSE_NOTES.md", "requirements-kaggle.txt", ".env.kaggle.template",
    "phase2/__init__.py", "phase2/kaggle_adapter.py", "phase2/verify_bundle.py", CELLS_PATH, "phase2/pipeline.py",
    "phase2/compat_checks.py", "phase2/pinned_revisions.json",
    "phase2/tests/__init__.py", "phase2/tests/conftest.py", "phase2/tests/test_adapter_offline.py",
    "phase2/tests/test_phase2_integration.py",
]
PDF_COUNT_MIN = 5

# Names/segments that must never be shipped, even if somebody adds them under an allowlisted tree.
DENY_SEGMENTS = {"__pycache__", ".venv", "venv", "node_modules", ".git", ".pytest_cache", ".mypy_cache", ".ruff_cache",
                 "data", "logs", ".idea", ".vscode", ".continue", ".claude", "results"}
DENY_GLOBS = ["*.pyc", "*.pyo", ".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "id_rsa*", "id_ed25519*",
              "kaggle.json", "*.log", "*.sqlite", "*.db", "*.npy", "*.pt", "*.bin", "*.safetensors", "*.zip",
              ".DS_Store", "Thumbs.db"]
DENY_ALLOWED = {".env.kaggle.template"}          # the one deliberate template; it holds placeholders only
LEGACY_OUTPUT_NAMES = ("phase2_bundle", "phase2_bundle.zip", "phase2_fullstack", "phase2_fullstack.zip")


class BuildError(RuntimeError):
    pass


# ----------------------------------------------------------------------------------------------- git ----
class Git:
    def __init__(self, repo: Path):
        self.repo = repo

    def run(self, *args: str, inp: bytes | None = None) -> bytes:
        p = subprocess.run(["git", "-C", str(self.repo), *args], input=inp, capture_output=True)
        if p.returncode != 0:
            raise BuildError(f"git {' '.join(args)} failed: {p.stderr.decode('utf-8', 'replace').strip()}")
        return p.stdout

    def text(self, *args: str) -> str:
        return self.run(*args).decode("utf-8").strip()

    def tree_entries(self, commit: str) -> dict[str, tuple[str, str, str]]:
        """{path: (mode, type, blob_sha)} for the whole commit tree (recursive, NUL-delimited)."""
        out = self.run("ls-tree", "-r", "-z", "--full-tree", commit)
        entries: dict[str, tuple[str, str, str]] = {}
        for rec in out.split(b"\0"):
            if not rec:
                continue
            meta, _, path = rec.partition(b"\t")
            mode, typ, sha = meta.decode().split(" ")
            entries[path.decode("utf-8")] = (mode, typ, sha)
        return entries

    def blobs(self, shas: list[str]) -> dict[str, bytes]:
        """Read blobs (raw, no smudge/autocrlf) through one ``cat-file --batch`` process."""
        want = sorted(set(shas))
        inp = ("\n".join(want) + "\n").encode()
        p = subprocess.run(["git", "-C", str(self.repo), "cat-file", "--batch"], input=inp, capture_output=True)
        if p.returncode != 0:
            raise BuildError(f"git cat-file failed: {p.stderr.decode('utf-8', 'replace').strip()}")
        buf, pos, out = p.stdout, 0, {}
        for sha in want:
            nl = buf.index(b"\n", pos)
            header = buf[pos:nl].decode().split(" ")
            if len(header) != 3 or header[1] != "blob":
                raise BuildError(f"object {sha} is not a readable blob: {' '.join(header)}")
            size = int(header[2])
            out[sha] = buf[nl + 1: nl + 1 + size]
            pos = nl + 1 + size + 1
        return out


def git_blob_id(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()  # noqa: S324 - git object id


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def lf(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


# ------------------------------------------------------------------------------------------ selection ----
def deny_reason(path: str) -> str | None:
    p = PurePosixPath(path)
    if p.name in DENY_ALLOWED:
        return None
    for seg in p.parts[:-1]:
        if seg in DENY_SEGMENTS:
            return f"deny-listed directory '{seg}'"
    for g in DENY_GLOBS:
        if fnmatch.fnmatch(p.name, g):
            return f"deny-listed name pattern '{g}'"
    return None


def select_project(entries: dict[str, tuple[str, str, str]], frontend: bool = False) -> dict[str, str]:
    """bundle_path -> tree path, for allowlisted project files. Raises on a deny-listed or special file."""
    chosen: dict[str, str] = {}
    for path, (mode, typ, _sha) in sorted(entries.items()):
        hit = path in PROJECT_FILES or (frontend and path in FRONTEND_FILES)
        for prefix, pat, _rec in PROJECT_TREES:
            if path.startswith(prefix) and fnmatch.fnmatch(PurePosixPath(path).name, pat):
                hit = True
        if frontend:
            for prefix, pat in FRONTEND_TREES:
                if path.startswith(prefix) and fnmatch.fnmatch(PurePosixPath(path).name, pat):
                    hit = True
        if not hit:
            continue
        if typ != "blob" or mode not in ("100644", "100755"):
            raise BuildError(f"{path}: unsupported git object (mode {mode}, type {typ}); symlinks/submodules are refused")
        why = deny_reason(path)
        if why:
            raise BuildError(f"{path}: refused ({why}) - remove it from the commit or from the allowlist deliberately")
        chosen[path] = path
    return chosen


def select_overlay(entries: dict[str, tuple[str, str, str]], root: str = OVERLAY_ROOT) -> dict[str, str]:
    """bundle_path -> tree path for an authored overlay (default kaggle/phase2_bundle_src/**)."""
    chosen: dict[str, str] = {}
    prefix = root + "/"
    for path, (mode, typ, _sha) in sorted(entries.items()):
        if not path.startswith(prefix):
            continue
        if typ != "blob" or mode not in ("100644", "100755"):
            raise BuildError(f"{path}: unsupported git object (mode {mode}, type {typ})")
        why = deny_reason(path)
        if why:
            raise BuildError(f"{path}: refused ({why})")
        rel = path[len(prefix):]
        if rel.startswith(("MANIFEST", "backend/", "evaluation/", "frontend/")):
            raise BuildError(f"{path}: overlay may not shadow generated or project paths")
        chosen[rel] = path
    return chosen


def notebook_from_cells(cells_source: bytes) -> bytes:
    """Percent-format ``integration_cells.py`` -> deterministic .ipynb (same rules as the legacy builder, plus ids)."""
    cells: list[dict] = []
    cur: list[str] = []
    kind = "code"

    def flush() -> None:
        if cur and "".join(cur).strip():
            body = "".join(cur).rstrip("\n")
            cid = f"cell-{len(cells):03d}"
            if kind == "markdown":
                body = "\n".join(ln[2:] if ln.startswith("# ") else ln.lstrip("#") for ln in body.splitlines())
                cells.append({"cell_type": "markdown", "id": cid, "metadata": {}, "source": body.splitlines(True)})
            else:
                cells.append({"cell_type": "code", "id": cid, "metadata": {}, "execution_count": None, "outputs": [],
                              "source": body.splitlines(True)})

    for line in lf(cells_source).decode("utf-8").splitlines(True):
        if line.startswith("# %%"):
            flush()
            cur = []
            kind = "markdown" if "[markdown]" in line else "code"
        else:
            cur.append(line)
    flush()
    nb = {"cells": cells, "metadata": {"kernelspec": {"name": "python3", "display_name": "Python 3"}},
          "nbformat": 4, "nbformat_minor": 5}
    return (json.dumps(nb, indent=1, sort_keys=True) + "\n").encode("utf-8")


# --------------------------------------------------------------------------------------------- build ----
def _refuse_output(out_dir: Path, repo: Path) -> None:
    out = out_dir.resolve()
    if out.exists():
        raise BuildError(f"output path already exists: {out} (the builder never overwrites; choose a new --out-dir)")
    zpath = out.parent / (out.name + ".zip")
    if zpath.exists():
        raise BuildError(f"output zip already exists: {zpath}")
    if out.name in LEGACY_OUTPUT_NAMES or "phase2_bundle" == out.name:
        raise BuildError("refusing the legacy bundle name; use a commit-keyed name such as phase2_bundle_<sha12>")
    legacy = (repo / "notebooks").resolve()
    if out == legacy or legacy in out.parents:
        raise BuildError("refusing to write inside notebooks/ (the original bundle is byte-identical to the Kaggle dataset)")
    if repo.resolve() in out.parents or out == repo.resolve():
        # Writing inside the repo is allowed only outside tracked content; keep it simple and explicit.
        raise BuildError("--out-dir must be outside the repository working tree")


def _check_builder_matches_commit(git: Git, commit: str, entries) -> dict:
    if BUILDER_PATH not in entries:
        raise BuildError(f"{BUILDER_PATH} is not in commit {commit}; commit the builder before building")
    blob_sha = entries[BUILDER_PATH][2]
    committed = git.blobs([blob_sha])[blob_sha]
    disk = Path(__file__).resolve().read_bytes()
    if lf(disk) != lf(committed):
        raise BuildError("the builder running now differs from the builder committed at that commit; "
                         "run the committed builder (e.g. from a clean checkout of the commit)")
    return {"path": BUILDER_PATH, "git_blob": blob_sha, "sha256_lf_normalised": sha256(lf(committed))}


def build(repo: Path, rev: str, out_dir: Path, profile: str = "backend") -> dict:
    if profile not in PROFILES:
        raise BuildError(f"unknown profile {profile!r}; choose one of {sorted(PROFILES)}")
    prof = PROFILES[profile]
    git = Git(repo)
    commit = git.text("rev-parse", "--verify", f"{rev}^{{commit}}")
    tree = git.text("rev-parse", f"{commit}^{{tree}}")
    commit_epoch = int(git.text("show", "-s", "--format=%ct", commit))
    commit_iso = git.text("show", "-s", "--format=%cI", commit)
    entries = git.tree_entries(commit)
    builder = _check_builder_matches_commit(git, commit, entries)

    _refuse_output(out_dir, repo)

    project = select_project(entries, frontend=prof["frontend"])
    overlay: dict[str, str] = {}
    for root in prof["overlays"]:
        part = select_overlay(entries, root)
        dup = set(overlay) & set(part)
        if dup:
            raise BuildError(f"overlay file(s) {sorted(dup)} exist in more than one overlay root; overlays may not shadow each other")
        overlay.update(part)
    missing = [p for p in REQUIRED if p not in project]
    missing += [p for p in FRONTEND_REQUIRED if prof["frontend"] and p not in project]
    missing += [f"{OVERLAY_ROOT}/{p}" for p in OVERLAY_REQUIRED if p not in overlay]
    if profile == "fullstack":
        missing += [f"{FULLSTACK_OVERLAY_ROOT}/{p}" for p in FULLSTACK_OVERLAY_REQUIRED if p not in overlay]
    if missing:
        raise BuildError("required files missing from the commit: " + ", ".join(missing))
    pdfs = [p for p in project if p.startswith("evaluation/datasets/corpus/pdfs/") and p.endswith(".pdf")]
    if len(pdfs) < PDF_COUNT_MIN:
        raise BuildError(f"expected >= {PDF_COUNT_MIN} corpus PDFs, found {len(pdfs)}")
    clash = set(project) & set(overlay)
    if clash:
        raise BuildError(f"bundle path claimed by both project and overlay: {sorted(clash)}")

    blobs = git.blobs([entries[p][2] for p in project.values()] + [entries[p][2] for p in overlay.values()])
    files: list[dict] = []
    payload: dict[str, bytes] = {}
    for origin, mapping in (("project", project), ("authored", overlay)):
        for bundle_path, tree_path in mapping.items():
            data = blobs[entries[tree_path][2]]
            if len(data) > MAX_FILE_BYTES:
                raise BuildError(f"{tree_path}: {len(data)} bytes exceeds the {MAX_FILE_BYTES} byte limit")
            if git_blob_id(data) != entries[tree_path][2]:
                raise BuildError(f"{tree_path}: blob content does not hash to its object id")
            payload[bundle_path] = data
            files.append({"bundle_path": bundle_path, "origin": origin, "source_path": tree_path, "bytes": len(data),
                          "sha256": sha256(data), "git_blob": entries[tree_path][2]})

    for cells_rel, nb_rel in prof["notebooks"]:
        nb = notebook_from_cells(payload[cells_rel])
        payload[nb_rel] = nb
        src_root = FULLSTACK_OVERLAY_ROOT if cells_rel == FULLSTACK_CELLS_PATH else OVERLAY_ROOT
        files.append({"bundle_path": nb_rel, "origin": "generated", "source_path": f"{src_root}/{cells_rel}",
                      "bytes": len(nb), "sha256": sha256(nb), "git_blob": None})
    files.sort(key=lambda f: f["bundle_path"])
    total = sum(f["bytes"] for f in files)
    if total > MAX_TOTAL_BYTES:
        raise BuildError(f"bundle is {total} bytes, above the {MAX_TOTAL_BYTES} byte limit")

    manifest = {
        "format_version": MANIFEST_FORMAT,
        "bundle_name": prof["dirname"],
        "profile": profile,
        "source_commit": commit,
        "source_tree": tree,
        "source_commit_date": commit_iso,
        "builder": builder,
        "policy": {
            "reads": "git blobs of source_commit only (no working tree)",
            "dev_split_only": True, "benchmark_eligible": False,
            "note": "Integration bundle, not a benchmark. Never a STAIR reproduction.",
        },
        "allowlist": {"project_trees": [t[0] + t[1] for t in PROJECT_TREES], "project_files": PROJECT_FILES,
                      **({"frontend_trees": [t[0] + t[1] for t in FRONTEND_TREES], "frontend_files": FRONTEND_FILES}
                         if prof["frontend"] else {}),
                      "overlay_root": OVERLAY_ROOT, "overlay_roots": prof["overlays"],
                      "deny_segments": sorted(DENY_SEGMENTS), "deny_globs": DENY_GLOBS},
        "file_count": len(files),
        "total_bytes": total,
        "files": files,
    }
    manifest_bytes = (json.dumps(manifest, indent=1, sort_keys=True) + "\n").encode("utf-8")
    sidecar = "".join(f"{f['sha256']}  {f['bundle_path']}\n" for f in files) + f"{sha256(manifest_bytes)}  MANIFEST.json\n"
    # MANIFEST.sha256 lists files in the same order verify_bundle expects (a mapping), MANIFEST.json last.
    payload["MANIFEST.json"] = manifest_bytes
    payload["MANIFEST.sha256"] = sidecar.encode("utf-8")

    # ---- write to staging beside the target, verify, then rename into place -------------------------
    out = out_dir.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    stage = out.parent / (out.name + ".staging")
    if stage.exists():
        raise BuildError(f"stale staging directory exists: {stage} (delete it yourself; the builder will not)")
    zip_path = out.parent / (out.name + ".zip")
    sha_path = out.parent / (out.name + ".zip.sha256")
    try:
        for rel, data in payload.items():
            dest = stage / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        problems = verify_dir(stage, expect_commit=commit)
        if problems:
            raise BuildError("staged bundle failed verification: " + "; ".join(f"{k}:{v}" for k, v in problems))
        stage.rename(out)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    try:
        write_zip(out, zip_path, commit_epoch, prof["dirname"])
        digest = sha256(zip_path.read_bytes())
        sha_path.write_text(f"{digest}  {zip_path.name}\n", encoding="utf-8", newline="\n")
    except BaseException:
        zip_path.unlink(missing_ok=True)
        sha_path.unlink(missing_ok=True)
        shutil.rmtree(out, ignore_errors=True)
        raise
    # environment is reported, never embedded: embedding it would make the zip hash machine-dependent
    return {"build_environment": {"python": platform.python_version(), "git": git.text("--version")},
            "commit": commit, "tree": tree, "out_dir": str(out), "zip": str(zip_path), "zip_sha256": digest,
            "files": len(files), "total_bytes": total, "manifest_sha256": sha256(manifest_bytes)}


def write_zip(bundle_dir: Path, zip_path: Path, commit_epoch: int, dirname: str = BUNDLE_DIRNAME) -> None:
    """Deterministic zip: sorted names, STORED, fixed attrs and timestamp (commit date, clamped to >= 1980)."""
    import time

    ts = time.gmtime(max(commit_epoch, 315532800))[:6]
    names = sorted(p.relative_to(bundle_dir).as_posix() for p in bundle_dir.rglob("*") if p.is_file())
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_STORED) as z:
        for name in names:
            zi = zipfile.ZipInfo(f"{dirname}/{name}", date_time=ts)
            zi.compress_type = zipfile.ZIP_STORED
            zi.create_system = 3
            zi.external_attr = (0o100644 & 0xFFFF) << 16
            z.writestr(zi, (bundle_dir / name).read_bytes())


# ------------------------------------------------------------------------------------------- verify ----
def _verify_module(root: Path):
    """Load phase2/verify_bundle.py from the bundle itself, so builder and in-bundle verifier cannot drift."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("_p2_verify_bundle", root / "phase2" / "verify_bundle.py")
    if spec is None or spec.loader is None:
        raise BuildError("bundle has no phase2/verify_bundle.py")
    mod = importlib.util.module_from_spec(spec)
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True        # never drop __pycache__ into the bundle being checked
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.dont_write_bytecode = previous
    return mod


def verify_dir(root: Path, expect_commit: str | None = None) -> list[tuple[str, str]]:
    mod = _verify_module(root)
    problems, _info = mod.verify(root, expect_commit)
    return problems


def verify_zip(zip_path: Path, bundle_dir: Path | None, sidecar: Path | None) -> list[tuple[str, str]]:
    problems: list[tuple[str, str]] = []
    if not zip_path.is_file():
        return [("missing_zip", str(zip_path))]
    digest = sha256(zip_path.read_bytes())
    side = sidecar or zip_path.with_name(zip_path.name + ".sha256")
    if side.is_file():
        want = side.read_text(encoding="utf-8").split()[0]
        if want != digest:
            problems.append(("zip_sha256_mismatch", f"{digest} != {want}"))
    else:
        problems.append(("missing_zip_sha256_sidecar", str(side)))
    with zipfile.ZipFile(zip_path) as z:
        names = z.namelist()
        top = names[0].split("/")[0] if names else ""
        inner = top  # the zip's top folder; compared with the manifest just below
        if bundle_dir is not None:
            want = json.loads((bundle_dir / "MANIFEST.json").read_text("utf-8")).get("bundle_name")
            if want != top:
                problems.append(("zip_inner_folder_differs_from_manifest", f"{top} != {want}"))
        if any(n.startswith("/") or ".." in PurePosixPath(n).parts for n in names):
            problems.append(("unsafe_zip_member", ""))
        if names != sorted(names):
            problems.append(("zip_not_sorted", ""))
        if any(not n.startswith(inner + "/") for n in names):
            problems.append(("zip_member_outside_bundle_dir", ""))
        if bundle_dir is not None:
            for n in names:
                rel = n[len(inner) + 1:]
                f = bundle_dir / rel
                if not f.is_file() or f.read_bytes() != z.read(n):
                    problems.append(("zip_differs_from_directory", rel))
            dir_files = {p.relative_to(bundle_dir).as_posix() for p in bundle_dir.rglob("*") if p.is_file()
                         and not ({"__pycache__", ".pytest_cache"} & set(p.relative_to(bundle_dir).parts))}
            zip_files = {n[len(inner) + 1:] for n in names}
            for extra in sorted(dir_files ^ zip_files):
                problems.append(("zip_directory_file_set_differs", extra))
    return problems


def cmd_verify(args: argparse.Namespace) -> int:
    root = Path(args.bundle_dir).resolve()
    problems = verify_dir(root, args.expect_commit)
    if args.zip:
        problems += verify_zip(Path(args.zip).resolve(), root, None)
    print(f"verify {root}: problems: {len(problems)}")
    for k, v in problems:
        print("  ", k, v)
    return 1 if problems else 0


def cmd_build(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    try:
        git = Git(repo)
        top = Path(git.text("rev-parse", "--show-toplevel")).resolve()
        res = build(top, args.commit, Path(args.out_dir), args.profile)
    except BuildError as exc:
        print(f"BUILD REFUSED: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(res, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="build a bundle directory + zip from a commit")
    b.add_argument("--commit", required=True, help="commit-ish to build from (resolved to a full SHA and recorded)")
    b.add_argument("--out-dir", required=True, help="NEW directory to create; must not exist; outside the repo")
    b.add_argument("--repo", default=".", help="repository path (default: current directory)")
    b.add_argument("--profile", default="backend", choices=sorted(PROFILES),
                   help="backend (verified backend bundle) or fullstack (adds frontend, browser harness, launcher)")
    v = sub.add_parser("verify", help="verify a built bundle directory (and optionally its zip)")
    v.add_argument("--bundle-dir", required=True)
    v.add_argument("--zip", default=None)
    v.add_argument("--expect-commit", default=None)
    args = ap.parse_args(argv)
    return cmd_build(args) if args.cmd == "build" else cmd_verify(args)


if __name__ == "__main__":
    sys.exit(main())
