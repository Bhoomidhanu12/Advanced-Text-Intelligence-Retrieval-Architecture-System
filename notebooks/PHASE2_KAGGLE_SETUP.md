# Phase 2B — Kaggle setup (exact steps)

Prepared and tested offline only. Nothing real-model has been run by this repo's tooling; no GPU workload, download or commit happened locally.

## 0. Upload
`notebooks/phase2_bundle.zip` -> a **private** Kaggle Dataset (the repo has no LICENSE; see `DATA_AND_LICENSE_NOTES.md`). Zip SHA-256 is printed by `python notebooks/build_phase2_bundle.py` and recorded in the Phase 2B change summary. Windows path: `C:\Users\dhara\OneDrive\Desktop\Bhoo\notebooks\phase2_bundle.zip` (if the picker hides it: refresh the folder, choose "All files", or make the OneDrive file "Always keep on this device").

## 1. Notebook settings
Add the dataset as input. Accelerator **GPU T4 x1**, Internet **On** (HF downloads + revision lookup). Free tier only.

## 2. Cells to run, in order
```python
# cell 1: extract + verify
!mkdir -p /kaggle/working && unzip -q -o /kaggle/input/<your-dataset>/phase2_bundle.zip -d /kaggle/working
%cd /kaggle/working/phase2_bundle
!python phase2/verify_bundle.py                 # must print: problems: 0   (114-file manifest)

# cell 2: dependencies (keep Kaggle torch); record versions
!pip install -q -r requirements-kaggle.txt
import os; os.environ["HF_HOME"] = "/kaggle/working/hf_cache"
import torch, transformers, sentence_transformers
print(torch.__version__, transformers.__version__, sentence_transformers.__version__, torch.cuda.get_device_name(0))

# cell 3: offline adapter tests (13) -- no models
!python -m pytest -c backend/pytest.ini --rootdir . phase2/tests/test_adapter_offline.py -q -p no:cacheprovider
```
Cell 4 onwards: open `phase2/phase2_integration_section.ipynb` and run all cells (§0 integrity+revisions -> §1 compatibility -> §2 ingest -> §3 MiniLM dense index -> §4 BM25/dense/hybrid proxy metrics -> §5 cross-encoder input proof -> §6 Qwen evidence/citation validation -> §7 abstention -> §8 agentic -> §9 human-review packets -> §10 results + PASS/FAIL/BLOCKED table).

Then the seven real tests:
```python
!PHASE2_MODE=real python -m pytest -c backend/pytest.ini --rootdir . phase2/tests/test_phase2_integration.py -q -p no:cacheprovider -rs
```
Download `/kaggle/working/phase2_results/<run_id>/phase2_results.json` and the pytest output.

## 3. What a good run looks like
- §0 prints three 40-hex revisions (`source: resolved_main_at_run_time`). To freeze for re-runs export `PHASE2_PIN_EMBEDDING`, `PHASE2_PIN_RERANKER`, `PHASE2_PIN_LLM`.
- §1 (D6/D7) reports PASS/FAIL for embedding shape (3,384) + normalization, cross-encoder ordering, Qwen load and JSON parse through the **project classes**, plus captured warnings (e.g. `torch_dtype` deprecation). A FAIL is a finding to report, not something to patch around silently.
- Final table: every check PASS/FAIL/BLOCKED; `real_backends_all: true`; `benchmark_eligible: false` (always, this phase).

## 4. Rules
Dev split only (13 questions: 12 answerable, 1 unanswerable). The 12 test questions are not loaded; the guard refuses `test` until `PHASE2_CONFIG_FROZEN=yes` after your approval. Human review of answer correctness stays **pending** (packets are written to the JSON). If any component is mock/unavailable the run aborts; there is no fallback. Optional project runners: `ka.run_project_runner("track_b_retrieval")` (dev, corpus regeneration disabled; D1 fixed).

## 5. Offline wiring check (any machine)
`PHASE2_MODE=mock_dryrun python phase2/integration_cells.py` and `PHASE2_MODE=mock_dryrun pytest ... test_phase2_integration.py`: explicit mocks, labelled MOCK, never quotable.
