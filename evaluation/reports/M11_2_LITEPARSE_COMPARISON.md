# M11.2 LiteParse comparison snapshot

Source: `evaluation/results/processed/liteparse_comparison_latest.json`  
Experiment: `liteparse_cmp_20261216T142554Z`

## Existing parser (born-digital pilot)

| Doc | Pages | Duration ms | Pages/s | Bookmarks |
|------|-------|-------------|---------|-----------|
| doc01 | 5 | 25.3 | 197.6 | yes |
| doc02 | 4 | 11.5 | 347.3 | yes |
| doc03 | 4 | ~11 | — | no native |
| doc04 | 4 | — | — | yes |
| doc05 | 5 | — | — | yes |

(Full char counts and remaining docs in JSON.)

## LiteParse + OCRia-nano-1.5

**Not executed on this host.**

Blocker: `DLL load failed while importing _liteparse: An Application Control policy has blocked this file.`

Therefore:
- No OCRia warm/cold timings.
- No claim of 26.4 pages/s.
- No scanned-PDF OCR quality numbers.
- No Sindhi / non-Latin recognition claims.

## Next step on an unblocked host

1. `pip install "liteparse>=2.23"`
2. Allow native `_liteparse` extension (or use Linux).
3. `lit models pull ocria-nano`
4. Re-run `python evaluation/runners/run_liteparse_comparison.py`
5. Optionally `pytest -m integration tests/test_liteparse_adapter.py`
