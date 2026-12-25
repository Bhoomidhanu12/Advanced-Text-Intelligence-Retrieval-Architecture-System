# Phase 2B bundle: real project pipeline on Kaggle (T4), dev split only

Contents: the project's own backend package **and its complete backend test suite**, evaluation metrics/runners, the
5-PDF pilot corpus, 25 human-reviewed questions (13 dev / 12 test) with split index, fixtures, and thin helpers in
`phase2/`. The frontend, local data, results, credentials, caches and virtual environments are excluded.

**Provenance.** The bundle is built from one Git commit (never the working tree). `MANIFEST.json` records the source
commit and tree, the builder's blob id, and for every file its origin, source path, size, SHA-256 and git blob id;
`MANIFEST.sha256` also covers `MANIFEST.json`. The adapter copies the source commit into `phase2_results.json`
(`bundle_provenance`). Model revisions default to the commits in `phase2/pinned_revisions.json` (those observed in the
2026-12-18 run); override with `PHASE2_PIN_*`. **Track B/C pilot material: not STAIR** (Track A is blocked and excluded).

## Kaggle steps (Accelerator = GPU T4 x1, Internet = On)
```python
!mkdir -p /kaggle/working && unzip -q -o /kaggle/input/<your-dataset>/phase2_bundle.zip -d /kaggle/working
%cd /kaggle/working/phase2_bundle
!python phase2/verify_bundle.py --expect-commit <source-commit-sha>   # expect: problems: 0
!pip install -q -r requirements-kaggle.txt            # exact project pins; keeps Kaggle's torch (see file header)
import os; os.environ["HF_HOME"] = "/kaggle/working/hf_cache"
```
0. **Backend suite** (mock backends, no models): `!cd backend && python -m pytest -q -p no:cacheprovider` (expect 324 passed, 4 skipped at the time of writing).
1. **Offline adapter tests** (no models): `!python -m pytest -c backend/pytest.ini --rootdir . phase2/tests/test_adapter_offline.py -q -p no:cacheprovider`
2. **Notebook**: run cells of `phase2/phase2_integration_section.ipynb` (source: `phase2/integration_cells.py`).
3. **Seven real integration tests**: `!PHASE2_MODE=real python -m pytest -c backend/pytest.ini --rootdir . phase2/tests/test_phase2_integration.py -q -p no:cacheprovider -rs`
4. Download `/kaggle/working/phase2_results/<run_id>/phase2_results.json`.

## Guarantees enforced in code
- Real mode force-sets `sentence_transformers` / `cross_encoder` / `huggingface`, resolves **exact HF commit shas** (metadata lookup; weights not downloaded for that) and passes them as `*_MODEL_REVISION`; it aborts on any mock/unavailable component. Revisions come from `PHASE2_PIN_EMBEDDING|RERANKER|LLM=<40-hex>` if set, else `phase2/pinned_revisions.json`; a pin the hub resolves to a different commit aborts the run; `PHASE2_ALLOW_UNPINNED=1` is the only way to run unpinned (recorded as null).
- Dev split only. `assert_dev_only` refuses `test` unless `PHASE2_CONFIG_FROZEN=yes` (do not set until approved). The M8 runner (ignores split) is also refused.
- Instrumentation is read-only (`ka.spy` records call args/returns and restores the object).
- JSON keeps `automated_checks`, `gold_token_proxy_metrics`, `human_review` (pending) separate. `benchmark_eligible` is always false for this phase.
- `PHASE2_MODE=mock_dryrun` = explicit mocks for wiring checks only; output labelled MOCK.

A passing run is integration evidence only: not a benchmark, not human evaluation, not a STAIR reproduction. Runbook: `kaggle/README.md` in the repository.
