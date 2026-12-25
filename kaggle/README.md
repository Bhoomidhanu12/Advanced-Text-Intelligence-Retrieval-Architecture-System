# Phase 2B Kaggle bundle: Git-based builder and runbook

Status: **builder implemented and tested; no bundle has been generated from a project commit yet; no GPU run on this
version.** D3 (real-model validation of the current commit) is not complete. Nothing here is a benchmark, human
evaluation or STAIR reproduction.

## What is in this folder

| Path | Role |
|---|---|
| `build_phase2_bundle_from_git.py` | Builds the bundle from a **Git commit** (blobs only; never the working tree). `build` and `verify` subcommands. Standard library only. |
| `phase2_bundle_src/` | Authored bundle files (adapter, in-bundle verifier, notebook source, bundle tests, requirements, notes, `phase2/pinned_revisions.json`). Stored with LF endings. Copied into the bundle root as-is. |
| `tests/test_build_phase2_bundle.py` | Builder tests; each runs in a throwaway git repository. |

The legacy builder and the first bundle under `notebooks/` are **not used and not modified**. The legacy bundle is
byte-identical to the Kaggle dataset used for the historical 2026-12-18 run.

## Building (after the commit that contains this folder exists)

Run from a clean checkout, or at least from the committed builder: the builder refuses to run if the file on disk
differs from the blob at the target commit.

```text
python kaggle/build_phase2_bundle_from_git.py build --commit <sha> --out-dir <NEW-dir-outside-the-repo>/phase2_bundle_<sha12>
python kaggle/build_phase2_bundle_from_git.py verify --bundle-dir <that dir> --zip <that dir>.zip --expect-commit <full-sha>
```

Outputs next to the directory: `phase2_bundle_<sha12>.zip` and `phase2_bundle_<sha12>.zip.sha256`. The build report
(stdout) lists the commit, tree, file count, zip SHA-256 and the Python/git versions used (the versions are reported,
not embedded, so the zip hash does not depend on the machine).

Refusals (exit status 2, nothing left behind): output path exists; output inside the repository or `notebooks/`;
legacy name `phase2_bundle`; builder not in the commit or differing from it; a required file missing; fewer than five
corpus PDFs; a deny-listed name or directory (`.env`, keys, `__pycache__`, `.venv`, `data/`, `results/`, logs, weights
and similar) under an allowlisted tree; a symlink or submodule; a file over 5 MiB; an overlay file that shadows a
project path or a manifest file.

### Independent verification (do all of these before uploading)

1. `verify` passes on the directory and on the zip, with `--expect-commit`.
2. A **second build** of the same commit into a different directory name gives a byte-identical zip (same SHA-256).
3. `git rev-parse <commit>:<path>` equals the manifest's `git_blob` for a sample of files.
4. Extract the zip into a fresh folder; `python phase2/verify_bundle.py` reports `problems: 0`.
5. In the extracted bundle: `cd backend && python -m pytest -q` (324 passed, 4 skipped at the time of writing) and
   `python -m pytest phase2/tests -q` from the bundle root (offline adapter tests; real-model tests skip without models).

## Using the bundle on Kaggle (free T4)

See `phase2_bundle_src/README.md` (it ships inside the bundle). Short form: upload the zip as a dataset, enable GPU T4
and Internet, unzip, run `phase2/verify_bundle.py --expect-commit <sha>`, install `requirements-kaggle.txt`, run the
offline tests, then the notebook, and download `phase2_results.json`.

To keep the result retrievable, use **Save & Run All (commit a version)**; an interactive session leaves no downloadable
output, which is why the 2026-12-18 run could only be audited from the embedded notebook output.

## Known limits

- `requirements-kaggle.txt` installs the project's exact pins; they have not been installed on Kaggle's Python 3.13 yet.
- Model revisions are pinned to the commits observed on 2026-12-18; they are pinned, not re-validated.
- The Kaggle API token that was pasted into chat earlier must be revoked in Kaggle Settings. Never put a token in this
  repository or in a bundle; the deny-list refuses `kaggle.json` and `.env*` files.
