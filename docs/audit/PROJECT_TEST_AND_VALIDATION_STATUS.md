# Project Test and Validation Status

**Audit date:** 2026-12-16

## Automated tests (this audit run)

### Backend (`backend/.venv`, mock backends forced in `conftest.py`)

```text
161 passed, 4 skipped, 2 warnings in 33.74s
```

- **Passed:** unit + API tests with `EMBEDDING_BACKEND=mock`, `RERANKER_BACKEND=mock`, `LLM_BACKEND=mock`.  
- **Skipped (4):** typically `@pytest.mark.integration` / optional real-model or LiteParse-native paths.  
- **Failed:** 0.  
- **Coverage:** not measured (no coverage report artifact).

### Track A

```text
11 passed (track_a/tests) — fixture/trie/metrics only; no 7B download
```

### Frontend

- **No** frontend unit/e2e suite found.  
- `npm run build` **not run** in this audit (would not modify deps; skipped to avoid incidental install/noise). Status: **UNKNOWN**.

## Distinction: mock vs real-model

| Area | Mock tests | Real-model / real-OCR evidence |
|------|------------|--------------------------------|
| BM25 | Yes | **Yes** — M11 Track B pilot (`backend_mode` includes `bm25=real`) |
| Dense embeddings | Yes (hash vectors) | **No** in recorded pilot (`dense=mock`); ST optional test skipped without package in venv |
| Reranker | Yes | **No** (`rerank=mock` in pilot) |
| LLM / agentic | Yes | **No** (`llm_backend=mock`; `hf_inference_status=not_run_mock_only`) |
| LiteParse/OCRia | Yes (MagicMock) | **No** — DLL blocked; comparison runner recorded errors |
| STAIR LoRA | Fixture dry-run only | **No** — blocked |

**Do not treat mock pass rates as MiniLM / CrossEncoder / Qwen / OCRia quality validation.**

## Existing evaluation evidence (not re-run)

| Artifact | What it proves |
|----------|----------------|
| `evaluation/reports/M11_FINAL_RESULTS.md` | Pilot corpus eval with honest mock labels |
| `evaluation/results/processed/track_b_latest.json` | Real BM25 metrics; mock dense/rerank |
| `evaluation/results/processed/track_c_latest.json` | Mock M9/M10 abstention/latency |
| `evaluation/results/processed/m8_latest.json` | Evidence/citation syntactic rates |
| `evaluation/results/processed/hardware_probe_latest.json` | Host package/GPU probe |
| `evaluation/results/processed/liteparse_comparison_latest.json` | LiteParse blocked on Windows policy |
| `evaluation/track_a/source_audit/*` | HF SearchTome authenticity (classification C) |

## Human / semantic validation

| Item | Status |
|------|--------|
| Citation semantic review | **pending** (M11 report) |
| QA answer correctness panel | **pending** |
| Real HF model latency/VRAM | **NOT MEASURED** |
