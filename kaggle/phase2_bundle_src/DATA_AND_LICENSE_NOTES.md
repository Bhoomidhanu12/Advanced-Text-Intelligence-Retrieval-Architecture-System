# Data and licence notes

| Item | Status |
|---|---|
| Pilot corpus (5 PDFs) | Project-authored, `license: CC0-1.0` per `corpus_manifest.json`. No third-party text. Redistribution OK. |
| `pilot_questions_v1.json` / gold labels | Project-authored, `annotation_status: human_reviewed`. Gold must never be derived from system outputs. |
| Project source code | The repository has **no LICENSE file**. Treat the bundle as private to the project owner until a licence is chosen; do not publish it as a public Kaggle dataset or notebook without that decision. |
| Track A / SearchTome (CC BY-SA), `track_a/`, `evaluation/track_a/` | **Excluded.** Not needed; adds share-alike obligations. |
| MiniLM `sentence-transformers/all-MiniLM-L6-v2` | Downloaded at run time on Kaggle (not bundled). Apache-2.0 per model card (verify at run time). |
| `cross-encoder/ms-marco-MiniLM-L-6-v2` | Run-time download. Apache-2.0 per model card (verify). Trained on MS MARCO, whose terms are non-commercial research oriented: check before any commercial use. |
| `Qwen/Qwen2.5-1.5B-Instruct` | Run-time download. Apache-2.0 per model card (verify). |
| Existing evaluation results (`evaluation/results/**`) | Not included, not modified. |
