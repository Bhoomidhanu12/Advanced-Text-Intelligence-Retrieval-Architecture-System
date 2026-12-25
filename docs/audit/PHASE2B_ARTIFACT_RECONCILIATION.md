# Phase 2B artifact reconciliation (pre-D3)

Date: 2026-12-20. Read-only reconciliation; the only files written are this report and a short note in the completion matrix. No application code, tests, datasets or protocols were changed, nothing was run on a GPU, nothing was staged.

## 1. What was and was not inspected

- **Not inspected directly: the Kaggle dataset `dharanilmp/stairphase-2b-real-pipeline-integration-validation`.** There is no Kaggle CLI, credential or downloaded copy on this machine, and I did not try to authenticate. Everything below about the dataset is **inferred** from the numbers you gave (version 1, 116 files, ~672 KB) compared with the local bundle.
- **Inspected:** `notebooks/phase2_bundle/` (114 files plus two manifest files), `notebooks/phase2_bundle.zip`, `notebooks/PHASE2_INTEGRATION_AUDIT.md`, `notebooks/PHASE2_KAGGLE_SETUP.md`, the generated notebook, and the D0/D1/D2 documents. No file in the repository names the Kaggle dataset (searched for `dharanilmp` and `stairphase`).

## 2. Does the dataset match the local bundle?

| Check | Result |
|---|---|
| `MANIFEST.json`: 114 listed files exist and match their recorded SHA-256 and byte size | **all 114 verified, 0 missing, 0 mismatched** |
| Files on disk not listed in the manifest | only `MANIFEST.json` and `MANIFEST.sha256` themselves (expected) |
| `MANIFEST.sha256` | lists per-file hashes (it is the file-hash list, not a hash of the manifest); consistent with the above |
| `phase2_bundle.zip` SHA-256 | `c46ffcdae9d1f7770d9257fb68be6c94dccb8052ec38a6d361058ab3cbac8732`, 218,583 bytes — **equals the value recorded in `PHASE2_INTEGRATION_AUDIT.md`** |
| Zip entries | **116** (the 114 files + `MANIFEST.json` + `MANIFEST.sha256`); every zip entry matches its manifest hash |
| Zip uncompressed size | **671,963 bytes ≈ 672 KB** |

**Inference:** the dataset's 116 files and ~672 KB equal the zip's 116 entries and 671,963 bytes. So version 1 is very probably the extracted contents of this exact bundle. This is a numeric coincidence check, **not** a content check. It is confirmed only if you run `python phase2/verify_bundle.py` (expect `problems: 0`) or hash the dataset's files against `MANIFEST.json`. If the dataset holds the zip itself, the file count would be 1, so it is the extracted form, and the README's `unzip /kaggle/input/<dataset>/phase2_bundle.zip` step would not match its paths.

## 3. What the bundle contains — and what it cannot contain

The bundle is an **input and code package**, by design (`PHASE2_INTEGRATION_AUDIT.md` §2 excludes `evaluation/results/**`, `backend/data`, caches, `.env*`).

- 99 project files (75 backend, 24 evaluation including the 5 pilot PDFs, 25 questions with split index, fixtures) and 15 bundle-authored files (adapter, cells, tests, templates).
- The generated notebook `phase2/phase2_integration_section.ipynb`: **25 cells, 12 code cells, 0 with stored outputs, 0 execution counts.** It has never been run in the saved form.
- No `phase2_results.json` or any result file exists in the bundle or anywhere in this repository (searched). The notebook writes its report to `/kaggle/working/phase2_results/<run_id>/phase2_results.json` on Kaggle only.

Therefore **the dataset (as inferred) contains no results**. Any real GPU results from a run would live in the Kaggle notebook's output or a separately downloaded `phase2_results.json`, neither of which I have seen. The dataset's name ("real-pipeline-integration-validation") describes its purpose, not evidence that a validation happened.

## 4. Reconciliation table

| Capability | Existing artifact | Integrity verified | Actual execution evidence | Remaining gap |
|---|---|---|---|---|
| GPU validation notebook | `phase2/phase2_integration_section.ipynb` (source `integration_cells.py`) | yes (manifest hash) | **none**: 0 outputs, never executed in saved form; only a mock dry run offline (per audit doc) | run on a T4 |
| Real embeddings (MiniLM) | cells + `compat_checks.py` | yes | **none** | run; results unseen |
| CrossEncoder reranking | cells + `rerank_with_spy` (checks CE input equals hybrid candidates) | yes | **none** | run |
| Qwen2.5-1.5B inference | cells + raw-JSON and invented-ID checks | yes | **none** | run; `torch_dtype` deprecation under transformers 5 untested |
| Agentic QA (real LLM) | agentic cells, rerank mode | yes | **none** (and the bundle's orchestrator is older than the current one, see §5) | run on current code |
| Abstention | gold-labelled unanswerable dev question + empty-retrieval case | yes | **none**; only 1 unanswerable dev question | run; evidence will be anecdotal |
| Final Phase 2B JSON report | produced at runtime as `phase2_results.json` (schema in `assemble_results`) | n/a | **absent from the repo and the bundle** | a returned file is needed |
| Revision pins | `.env.kaggle.template` has `EMBEDDING/RERANKER/LLM_MODEL_REVISION` **commented placeholders**; `pin_revisions()` resolves commit SHAs at run time | yes | **no pinned commit SHA exists anywhere in the repo** (searched for 40-hex values) | revisions are only known after a run records them |
| Environment versions | `requirements-kaggle.txt`: minimums only; comment cites "validated-against targets" transformers 5.20.2, sentence-transformers 5.7.0, torch 2.11.0+cu130 | yes | those are stated targets from the Kaggle image; **no recorded output proves they were executed**. The 5.20.2 / 5.7.0 values are what D2 pinned in `requirements-gpu.txt` | confirm from a run's `compat.versions` |
| Offline adapter tests | `phase2/tests/` (13 offline, 7 integration) | yes | per the audit doc: passed offline / mock dry run only; not re-run here | none required before D3 |
| Dev-only guard | `assert_dev_only`, refuses `test` unless `PHASE2_CONFIG_FROZEN=yes` | yes | by code inspection only | keep unset |

## 5. Important finding: the bundle code is stale relative to the application

Each project file in the manifest records its original path and hash. Compared with the current repository:

- **80 of 99 project files are identical; 19 differ.** The differing files are `api/{dense,documents,qa}.py`, `config.py`, `errors.py`, `main.py`, `models/{backend,documents}.py`, `services/{agent/orchestrator,agent/trace_store,backend_status,bm25_index,dense_index,embeddings,evidence_store,llm,reranker,storage}.py` and `requirements.txt`.
- The bundle was built from `HEAD 2a64446` plus uncommitted work; the repository is now at `339304a` plus D1/D2 changes. The differences include the standardized error envelope, the agentic generation-failure and iteration-limit corrections (commit `339304a`), and D1 (bounded upload, deterministic data root, atomic writes, model-load locks).

A Kaggle run of the existing dataset would therefore validate **older code than the application you would deploy**. Even a perfect result would not satisfy D3's requirement of real-model validation of the current application, and it would not exercise D1's model-load locks or the corrected agentic behaviour. It could still be useful as a first compatibility signal for the three models.

## 6. Reproducible now vs needs a new run

| | Status |
|---|---|
| Bundle integrity, zip hash, manifest | reproducible now (done above) |
| Offline adapter tests | reproducible locally |
| Any real-model result | **requires a run**; none exists to reproduce. Local reproduction is impossible: torch is blocked by Application Control on this machine (D2) |
| Model revisions | cannot be reproduced from the repo; the next run must record them |

## 7. Reconciliation with the audit documents

- **`PHASE_D0_...`**: its statements "Phase 2B did not demonstrate real inference" and "no Kaggle output exists in the repository" **remain accurate**. This reconciliation adds that the Kaggle dataset appears to be the same input bundle, so it does not change that conclusion unless you can supply a results file.
- **`STAIR_FINAL_COMPLETION_MATRIX.md`**: D3 stays NOT_STARTED / BLOCKED_EXTERNAL. A note was added recording this reconciliation; no status was upgraded.
- **`ENVIRONMENT.md`**: the Windows Application Control limitation and the "installs ≠ works" statements are unchanged. Its pins (`transformers 5.20.2`, `sentence-transformers 5.7.0`) match the bundle's documented targets, which are themselves unverified by any recorded run.

## 8. Recommendation: what D3 still needs

1. **Tell me whether any Phase 2B run produced output.** If a Kaggle notebook was run against this dataset, please provide its `phase2_results.json` (and the notebook output). I will then evaluate it against the schema above (real-backend flags, `compat.versions`, `revisions`, `automated_checks`, `qwen_raw`, `agentic`, `abstention`, GPU memory) without inventing anything. If none was run, the real-model evidence is still entirely absent.
2. **Do not run the existing dataset as the D3 validation.** Rebuild the bundle from the current code (using the existing `build_phase2_bundle.py`, not a new notebook) so the run exercises D1 and the corrected agentic orchestrator, and so the manifest records the current source commit. Commit state matters: the working tree is uncommitted, so the manifest's `source_tree_has_uncommitted_changes` flag will be true unless you commit first (your decision).
3. **Pin model revisions from the first run's `pin_revisions()` output** and store them in `.env.kaggle.template` and the settings, then rerun to confirm reproducibility.
4. **Add the missing end-to-end piece in a separate step:** the existing harness drives FastAPI through `TestClient`, not through the React UI. D3's "React → FastAPI → real model" criterion needs a real server on a GPU host (Kaggle with a tunnel, or another host) and a browser pass. That cannot be produced from the notebook alone.
5. **Keep dev-only.** Leave `PHASE2_CONFIG_FROZEN` unset; expect abstention evidence from one unanswerable dev question only.
6. **Confirm the dataset contents.** Run `python phase2/verify_bundle.py` inside Kaggle and report `problems: 0`, so the 116-file inference becomes a verified fact.

Not validated by this reconciliation: anything inside the Kaggle dataset itself, any real-model behaviour, GPU memory or latency, the 5.20.2 / 5.7.0 / torch 2.11 combination, and the end-to-end UI path.
