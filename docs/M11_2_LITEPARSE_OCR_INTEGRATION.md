# M11.2 — LiteParse + OCRia-nano-1.5 Integration

Optional local PDF extraction backend. **Existing PyMuPDF parser remains the default.**

Official references:
- https://developers.llamaindex.ai/liteparse/guides/ocria-nano/
- https://developers.llamaindex.ai/liteparse/guides/library-usage/
- https://github.com/run-llama/liteparse

Verified against installed package metadata target **liteparse 2.25.x** API:
`LiteParse(ocr_backend="ocria-nano")`, `models.pull("ocria-nano")`, per-page `page_num` (1-based) + `text` / `text_items`.

## Architecture

```
PDF bytes (stored)
  ├─ PyMuPDF shell → page_count, printed labels, native TOC/bookmarks
  └─ Text backend (PDF_PARSER_BACKEND)
        ├─ existing → PyMuPDF get_text (default)
        └─ liteparse → LiteParse(ocr_backend=ocria-nano) per-page text
              → page_normalizer (1-based → 0-based physical_page_index)
              → assemble_structure (same hierarchy rules; native TOC only)
```

Modules:
- `backend/app/services/parsing/existing_parser.py`
- `backend/app/services/parsing/liteparse_adapter.py`
- `backend/app/services/parsing/parser_factory.py`
- `backend/app/services/parsing/page_normalizer.py`

## Installation

```bash
pip install "liteparse>=2.23"
lit models pull ocria-nano
lit models list
```

Model pull is an **explicit setup step**. The application does **not** download weights on startup or upload.

Offline (when supported by LiteParse):

```bash
lit models pull ocria-nano --from <directory-with-package-files>
```

## Configuration

| Env / setting | Default | Notes |
|---------------|---------|-------|
| `PDF_PARSER_BACKEND` | `existing` | `existing` \| `liteparse` |
| `PDF_PARSER_ALLOW_FALLBACK` | `false` | Explicit only; no silent fallback |
| `LITEPARSE_OCR_BACKEND` | `ocria-nano` | Maps to OCRia-nano-1.5 weights |
| `LITEPARSE_MODEL_DIR` | `~/.cache/liteparse/models` | LiteParse-managed cache |

Unknown backends → clear `invalid_parser_backend` error.  
Missing package/model with `liteparse` selected → `liteparse_unavailable` / `liteparse_model_unavailable` (503). No mock OCR.

## Model setup

1. Install package.
2. `lit models pull ocria-nano` (prints model licence notice).
3. `lit models list` — confirm `ocria-nano` complete.
4. Upgrade: upgrade `liteparse`, then re-pull (OCRia-nano-1.5 requires LiteParse ≥ 2.23).
5. Do not commit weights or caches (see `.gitignore`).

## API behavior

- `POST /api/documents/{id}/parse` unchanged in shape; optional query `?parser_backend=existing|liteparse`.
- Response adds optional fields: `parser_backend`, `parser_model`, `parser_version`, `extraction_duration_ms`, `pages_with_text`, `empty_pages`, `ocr_status`.
- `GET /api/documents/parser/status` — availability without filesystem paths.
- Page text endpoint still uses PyMuPDF `extract_page_text` (unchanged).

## Page normalization

- `physical_page_index` remains **0-based**.
- LiteParse `page_num` is **1-based** → `index = page_num - 1`.
- Empty OCR pages kept as `""`.
- Misaligned counts / missing `page_num` → `page_alignment_error`.
- Canonical offsets still use `\f`-joined `page_texts`.
- Native bookmarks always from PyMuPDF TOC — **never** from LiteParse Markdown headings.

## Benchmark procedure

```bash
python evaluation/runners/run_liteparse_comparison.py
```

Output: `evaluation/results/processed/liteparse_comparison_latest.json`

## Actual measured performance (this environment)

| Item | Result |
|------|--------|
| Existing parser on 5 pilot PDFs | Ran successfully (born-digital) |
| LiteParse + OCRia-nano-1.5 | **Blocked**: Windows Application Control policy blocks `_liteparse` native DLL |
| Model pull | Not completed (native import required) |
| Vendor 26.4 pages/s | **Not claimed** (16-vCPU/32-GiB vendor figure) |
| Scanned PDF set | Not bundled |
| Sindhi / non-Latin | **Not tested** — no support claim |

See comparison JSON for per-document existing-parser timings.

## Language limitations

OCRia-nano-1.5 documents Latin / CJK / RTL / world-script recognizers. This project has only validated the **integration path** and Latin pilot corpus with the **existing** parser. Multilingual OCR quality is **unverified** here.

## Known issues

1. On some Windows hosts, Application Control blocks `liteparse._liteparse` (`DLL load failed`). Resolve OS policy or run on Linux/CI with the native extension allowed.
2. LiteParse is optional; default production path remains PyMuPDF.
3. Combined `result.text` is never used as a substitute for per-page extraction.

## Rollback

1. Set `PDF_PARSER_BACKEND=existing` (default).
2. Restart API.
3. Reparse documents if needed.
4. Optional: uninstall `liteparse` / `lit models rm ocria-nano`.

## License notes

- **LiteParse**: package licence on PyPI / project.
- **OCRia-nano-1.5 weights**: modified OpenRAIL (separate from LiteParse). Review model `LICENSE` before redistribution.

## Tests

- CI: mocked LiteParse (`tests/test_liteparse_adapter.py`) — no weight download.
- Optional: `@pytest.mark.integration` real OCRia parse (skipped when native/model missing).
- Full M0–M11 suite green with default `existing` backend.
