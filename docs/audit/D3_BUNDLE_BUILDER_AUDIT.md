# D3 bundle builder audit

Audited: 2026-12-21. Target commit: `1d5f8120869d9bcc5bf074ea63b956f5cbc38d00`. Read-only: nothing was built, no repository file was modified, and the original `notebooks/phase2_bundle*` was not touched. This report is the only file created.

Scope: `notebooks/build_phase2_bundle.py` (134 lines) and the logic it depends on (`phase2/verify_bundle.py`, `phase2/kaggle_adapter.py`, `phase2/integration_cells.py`, `requirements-kaggle.txt`, `.env.kaggle.template`, `PHASE2_KAGGLE_SETUP.md`, the bundle `README.md`, and the existing `MANIFEST.json`). The builder's file selection was emulated by importing its allowlist definitions without calling `main()`.

## 1. Verdict: NOT READY as-is

The selection design (an explicit allowlist, no secrets, no results, no `frontend/` or `docs/`) is sound, and the shipped corpus and split guard are good. But the builder cannot, as written, produce a reproducible bundle that represents committed `1d5f812`, and running it would destroy the original bundle. Four blockers (B1 to B4) must be fixed first. None needs an application-code change. After they are fixed the verdict becomes READY WITH GAPS, with the gaps in section 4.

| Blocker | One-line summary |
|---|---|
| B1 | Overwrites the original bundle and zip in place; there is no output-path option |
| B2 | Copies from the working tree, not from git, and its "dirty" signal is nearly useless |
| B3 | Line endings: `core.autocrlf=true` makes the bundle bytes differ from the committed blobs |
| B4 | 15 bundle-authored files (adapter, tests, README, requirements) exist in no commit |

## 2. Exact file-selection behaviour

**Source of files.** `shutil.copyfile(REPO / rel, BUNDLE / rel)`: the **working tree** on disk, never `git show` or `git archive`. The commit is looked up only to label the manifest.

**Allowlist (`COPY_TREES` and `COPY_FILES`).**
- Every `*.py` under `backend/app/` and `evaluation/metrics/`, found with `rglob`, excluding any path containing a part named `__pycache__`, `.venv`, `.pytest_cache` or `data`.
- 25 named files: `backend/requirements.txt`, `backend/pytest.ini`, 7 test files (`conftest.py`, `test_dense_retrieval`, `test_reranking`, `test_grounded_qa`, `test_honest_backends`, `test_qa_rerank_integration`, `test_agentic_rerank_integration`), 7 evaluation runner and package files, the corpus manifest, the pilot questions file, gold-label README and split index, 2 fixtures, the annotation protocol, plus every `evaluation/datasets/corpus/pdfs/*.pdf` found by glob at import time.
- Emulated result at HEAD: **102 project files**, all tracked, none untracked, none modified in content.

**Bundle-authored (15, not copied from the project):** `README.md`, `requirements-kaggle.txt`, `.env.kaggle.template`, `DATA_AND_LICENSE_NOTES.md`, and `phase2/` (`__init__`, `kaggle_adapter`, `verify_bundle`, `integration_cells`, `pipeline`, `compat_checks`, four test files), plus the generated `phase2/phase2_integration_section.ipynb`. They are read from inside the bundle directory itself.

**Output.** Hard-coded to `notebooks/phase2_bundle/`, `MANIFEST.json`, `MANIFEST.sha256` and `notebooks/phase2_bundle.zip`. A run now would produce 117 manifest entries (102 project, 15 authored) and 119 files in the zip.

**Excluded by design (recorded in the manifest):** `.env*`, `.venv`, `__pycache__`, `backend/data`, `evaluation/results/**`, `evaluation/track_a/**`, `track_a/**`, `frontend/**`, `docs/**`. The held-out test split is protected only by a code guard, not by exclusion (see G7).

## 3. Blockers

### B1. The original bundle is overwritten

`main()` runs `shutil.rmtree` on `phase2_bundle/backend` and `phase2_bundle/evaluation`, rewrites the generated notebook, `MANIFEST.json` and `MANIFEST.sha256`, and rewrites `notebooks/phase2_bundle.zip` at the same fixed path. There is no `--out` argument. The module docstring says it "never touches originals", which is true only of the project files. The existing bundle is byte-identical to the Kaggle dataset (116 of 116 files, verified 2026-12-21), so one run would silently destroy the only local copy of what actually ran on Kaggle.

### B2. Working tree, not committed HEAD; weak dirty signal

- Any modified or newly created `*.py` under `backend/app` or `evaluation/metrics` enters the bundle. A scratch file would be copied silently.
- The dirty check is `git status --porcelain backend/app evaluation` stored as one boolean. It does not cover the 9 selected files outside those paths (`backend/pytest.ini`, `backend/requirements.txt`, 7 tests). It does cover paths the bundle excludes, so today it would report `true` because of the untracked `evaluation/track_a/` and the modified protected document under `evaluation/protocols/`. A signal that is always true carries no information.
- If `git` fails, `except Exception: commit, dirty = None, None` produces a bundle with no provenance and no warning.
- Evidence: the existing manifest records `source_git_head` `2a644464…` (an ancestor of HEAD) and `source_tree_has_uncommitted_changes_in_backend_or_evaluation: true`. The old bundle was built from a dirty tree at an older commit and is 19 of 99 files different from HEAD.

### B3. Line endings

`core.autocrlf=true` and there is no `.gitattributes`. Of the 102 selected files, **35 have CRLF in the working tree while the committed blob has LF**. After normalising CRLF to LF all 102 equal HEAD, so the content is right and only the bytes differ. Consequences: the manifest SHA-256 values are of CRLF bytes, so they cannot equal `git hash-object` or a Linux checkout's hashes; the old bundle has 25 text files containing CRLF; and any independent check against the commit fails unless it normalises line endings. PDFs (binary) are unaffected.

### B4. Authored files are in no commit

`notebooks/` is entirely untracked. The 15 authored files, the builder itself and the setup notes therefore exist only on this machine. A bundle cannot "represent commit `1d5f812`" while 15 of its files are outside that commit, and their provenance in the manifest is `origin: bundle-authored, original_path: null`, which nothing can verify.

## 4. Gaps, risks and omissions

| ID | Finding |
|---|---|
| G1 | **Test coverage is partial.** 7 of 22 backend test files are bundled. Missing: `test_d1_hardening`, `test_agentic_verification`, `test_agentic_corrections`, `test_evidence`, `test_m11_evaluation`, `test_hybrid_retrieval`, `test_bm25_retrieval`, and others. The app code with D1 hardening and the agent fixes **is** included, but its tests are not, so the T4 run cannot exercise them. |
| G2 | **Manifest provenance is thin.** It has `source_git_head`, path, size and SHA-256, but no tree id, no per-file git blob id, no builder hash, no clean/dirty list and no zip hash. The zip hash is only printed to stdout. `MANIFEST.sha256` lists entries only, not `MANIFEST.json`. |
| G3 | **`verify_bundle.py` is integrity only.** It checks that listed files exist and hash correctly. It does not detect extra, unlisted files, does not check the commit, and does not verify the manifest itself. |
| G4 | **The zip is built from a directory scan, not from the manifest.** `BUNDLE.rglob("*")` includes any stray file (only `__pycache__` and `_dryrun_results_MOCK` are skipped; a local `.pytest_cache` or checkpoint would enter). Today zip membership equals the manifest plus the two manifest files, but nothing enforces it. ZIP timestamps are a hard-coded 2026-12-18. |
| G5 | **Dependency reproducibility.** The bundle ships `backend/requirements.txt` (exact pins, tested on Python 3.12) but installs `requirements-kaggle.txt` (`>=` ranges). `requirements-dev.txt` and `requirements-gpu.txt` are not bundled. The 2026-12-18 run resolved versions at run time on Python 3.13.16 and torch 2.11.0+cu130; only four package versions were recorded. |
| G6 | **Model revisions.** `pin_revisions()` supports pre-pinning through `PHASE2_PIN_EMBEDDING`, `PHASE2_PIN_RERANKER` and `PHASE2_PIN_LLM` and aborts if a pin does not resolve, but the default resolves `main` at run time. The three revisions observed in the 2026-12-18 run are available to use as pins. |
| G7 | **Held-out split is shipped.** `pilot_questions_v1.json` contains all 25 questions; the 12 test questions are protected by `assert_dev_only` and `PHASE2_CONFIG_FROZEN`, a code guard only. Acceptable if unused, but it is not excluded by construction. |
| G8 | **The notebook that ran is not the notebook in the bundle.** The bundle's generated notebook has 25 cells; the executed Kaggle notebook has 81 (56 code), hand-assembled and iteratively re-run. The generated notebook has no cell `id` fields although it declares `nbformat_minor` 5; strict validators may warn (not tested). |
| G9 | **Small items.** `SKIP_PARTS` excludes any directory named `data`; only `.py` files are copied from `backend/app` (no non-`.py` files exist there at HEAD, so nothing is lost today); `run_liteparse_comparison.py` is omitted deliberately; the old bundle lacks 3 files now at HEAD (`backend/app/redaction.py`, `services/atomic.py`, `services/pipeline_status.py`). |

**What was checked and is fine:**
- Corpus: HEAD's `corpus_manifest.json` records `corpus_hash` `1a823f14…`; recomputing it from the manifest gives the same value, and all PDF blobs at HEAD match their recorded SHA-256. The bundle's copy is identical.
- Secrets and identity: a scan of every text file in the existing bundle for token patterns (`hf_`, `sk-`, `KGAT_`, `AKIA`), local Windows paths, the username and an email domain found nothing. `.env.kaggle.template` states it holds no secrets and the models are public. The allowlist excludes `.env*`, caches, virtual environments and `data/`.
- Determinism: JSON keys and entries are sorted and zip timestamps are fixed, so identical inputs give an identical zip.

**Documentation defect found during this audit (committed in `1d5f812`).** The completion matrix, in the Kaggle evidence section, says the run used corpus hash `1a823f14…`, "not the repository manifest's `61568c…`". That is wrong for HEAD: the current manifest records `1a823f14…`. `61568c13…` appears only in `evaluation/reports/M11_FINAL_RESULTS.md` and `.claude/skills/rag-evaluation/SKILL.md`, i.e. the earlier pilot results were recorded against a different corpus build. The D4 point (earlier results do not match the current corpus) stands; the attribution does not. Recommended fix: reword that sentence and the D4 row.

## 5. Recommended changes

Do these in a new, separately reviewed step. Do not edit the old builder or the old bundle.

1. **Do not run `build_phase2_bundle.py`.** Write a new builder with a different name (for example `build_phase2_bundle_from_git.py`).
2. **Commit the authored sources first** (decision for the owner): move the 15 authored files and the builder to a tracked directory, so one commit contains everything the bundle is made from. The original untracked `notebooks/phase2_bundle*` stays as historical evidence.
3. **Read files from git, not the working tree:** `git archive` or `git cat-file blob <sha>:<path>`, so line endings are the committed ones (LF) regardless of `autocrlf`.
4. **Output only to a new path** keyed by commit (for example `notebooks/phase2_bundle_<sha7>/` and `phase2_bundle_<sha7>.zip`), and refuse if it already exists. Never delete anything.
5. **Fail closed:** abort if `git` fails, if HEAD is not the requested commit, or if `git status --porcelain` for the allowlist paths is non-empty. Record the list of problems, not a boolean.
6. **Richer manifest:** commit SHA, tree SHA, builder version and SHA-256, per file `{path, bytes, sha256, git_blob_sha}`, allowlist, excluded patterns, Python and git versions, file count, plus a separate `phase2_bundle_<sha7>.zip.sha256` sidecar. Include `MANIFEST.json` in the hash list or ship a sidecar hash for it.
7. **Build the zip from the manifest, not `rglob`,** with timestamps from the commit date.
8. **Broaden tests** to include `test_d1_hardening.py`, `test_agentic_verification.py`, `test_agentic_corrections.py`, `test_evidence.py`, `test_m11_evaluation.py` and the hybrid and BM25 tests, plus `requirements-dev.txt`, so the run exercises D1 and the agent fixes (decision: size versus coverage).
9. **Pin the run:** pre-set the three model revisions; install with `==` versions captured from a first run; record `pip freeze`, Python, torch and CUDA versions in the results JSON.
10. **Keep the guards:** dev split only, test split refused unless `PHASE2_CONFIG_FROZEN=yes`, corpus verify-only (no regeneration), no mock fallback. Consider excluding the 12 test-split questions from the shipped questions file.
11. **Make the notebook reproducible:** run the generated bundle notebook from top to bottom as a committed ("Save & Run All") session so an output version and `phase2_results.json` exist; add cell ids.
12. **Correct** the matrix sentence about the `61568c…` hash (section 4).

## 6. Reproducible bundle-generation procedure (proposed, not executed)

Let `S` be the full 40-hex commit being bundled. Steps marked (new) need the new builder.

1. **Pin the source.** `git rev-parse HEAD` must equal `S`; record `git rev-parse S^{tree}`. Optionally tag `S` locally.
2. **Check cleanliness of inputs.** `git status --porcelain -- <allowlist paths>` must print nothing, and `git diff --cached --quiet`. (new: the builder enforces this.)
3. **Extract from git.** `git archive --format=tar S -- <allowlist paths> | tar -x -C <staging>` into an empty staging directory (LF, as committed).
4. **Assemble.** Copy authored files from the same commit (after step 2 of the recommendations). Generate the notebook deterministically from `integration_cells.py`.
5. **Write the manifest** with commit SHA, tree SHA, builder hash and per-file blob SHAs, then the hash list, then the zip from the manifest with commit-date timestamps, then the zip sidecar hash. Output to a new `phase2_bundle_<sha7>` path only.
6. **Self-verify** (section 7), then **build twice** and require identical zip hashes.
7. **Upload** the zip to a private Kaggle dataset as a new dataset version or new dataset, never replacing the old one.
8. **Run on Kaggle** as a committed session: extract, run `verify_bundle.py` and the independent check, install pinned dependencies, set `PHASE2_PIN_*`, run the offline adapter tests, run the notebook top to bottom, run the real tests, and save `phase2_results.json`, environment details, revisions, `pip freeze` and artifact hashes. The results must carry `source_git_head = S`.

## 7. Verification checks that tie a bundle to commit `S`

Run these on any freshly extracted bundle (they use only git and standard tools):

| # | Check | How | Pass condition |
|---|---|---|---|
| V1 | Manifest names the commit | `jq -r .source_git_head MANIFEST.json` | equals `S`; tree SHA equals `git rev-parse S^{tree}` |
| V2 | Every project file equals the commit | for each manifest entry with `origin: project`: `git cat-file blob S:<path> \| sha256sum` | equals the entry's `sha256` (byte-exact, no line-ending normalisation) |
| V3 | Blob ids | `git hash-object <bundle file>` vs `git rev-parse S:<path>` | equal for every project file |
| V4 | Nothing extra | list bundle files and compare with the manifest plus the two manifest files | no unlisted file; no `.env*`, caches, `.venv`, `data/` |
| V5 | Zip equals manifest | list zip entries | exactly the manifest set; sidecar `.zip.sha256` matches |
| V6 | Authored files traceable | each authored entry has a blob SHA at `S` (after they are committed) | all present at `S` |
| V7 | Integrity inside the run | `python phase2/verify_bundle.py` | `problems: 0` and the file count equals the manifest's |
| V8 | Determinism | build twice from `S` | identical zip SHA-256 |
| V9 | Corpus | `verify_corpus()` and recomputed `corpus_hash` | `1a823f14…`, PDFs match |
| V10 | Run provenance | results JSON | `source_git_head` equals `S`, three pinned model revisions, `test split used: false` |

I demonstrated the method on the existing bundle against HEAD (EOL-normalised, since that bundle has CRLF): 80 of its 99 project files match HEAD, and **19 differ** (including `backend/requirements.txt`, `config.py`, `main.py`, `llm.py`, `reranker.py`, `embeddings.py`, `storage.py`, the bm25 and dense index services, `agent/orchestrator.py` and `agent/trace_store.py`). 3 HEAD files are absent from it. Nothing in the existing manifest identifies that older commit's content as `1d5f812`.

## 8. Safeguards observed

No builder or bundle modification, no bundle generation, no staging, commit, push, stash, reset or clean, and neither protected document touched. The only file created is this report; it is not staged.
