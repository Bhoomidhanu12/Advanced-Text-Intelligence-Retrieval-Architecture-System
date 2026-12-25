"""Compare existing PyMuPDF parser vs LiteParse+OCRia-nano (M11.2).

Does not claim vendor 26.4 pages/s. Separates cold/warm and born-digital vs OCR.
When LiteParse native/model is unavailable, records blocker and still measures existing.
"""

from __future__ import annotations

import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from evaluation.runners.experiment_config import save_results  # noqa: E402


def _rss_mb() -> float | None:
    try:
        import psutil

        return round(psutil.Process().memory_info().rss / (1024 * 1024), 2)
    except Exception:
        return None


def _measure_existing(pdf: Path) -> dict:
    from app.services.parsing.existing_parser import parse_pdf

    t0 = time.perf_counter()
    result = parse_pdf(f"cmp-{pdf.stem}", str(pdf))
    ms = (time.perf_counter() - t0) * 1000
    return {
        "backend": "existing",
        "ok": True,
        "duration_ms": round(ms, 3),
        "page_count": result.page_count,
        "pages_with_text": sum(1 for t in result.page_texts if t.strip()),
        "empty_pages": sum(1 for t in result.page_texts if not t.strip()),
        "char_counts": [len(t) for t in result.page_texts],
        "has_native_bookmarks": result.has_native_bookmarks,
        "parser_backend": result.parser_backend,
        "mean_ms_per_page": round(ms / max(1, result.page_count), 3),
        "pages_per_second": round(result.page_count / (ms / 1000.0), 3) if ms > 0 else None,
    }


def _measure_liteparse(pdf: Path, settings) -> dict:
    from app.services.parsing.liteparse_adapter import (
        liteparse_package_available,
        ocria_model_available,
        parse_with_liteparse,
    )

    ok, err = liteparse_package_available()
    if not ok:
        return {"backend": "liteparse", "ok": False, "error": err, "blocker": "package_or_native"}
    mok, merr, _ = ocria_model_available()
    if not mok:
        return {"backend": "liteparse", "ok": False, "error": merr, "blocker": "model_missing"}

    # cold
    t0 = time.perf_counter()
    r1 = parse_with_liteparse(f"cmp-cold-{pdf.stem}", str(pdf), settings)
    cold_ms = (time.perf_counter() - t0) * 1000
    # warm
    t0 = time.perf_counter()
    r2 = parse_with_liteparse(f"cmp-warm-{pdf.stem}", str(pdf), settings)
    warm_ms = (time.perf_counter() - t0) * 1000
    return {
        "backend": "liteparse",
        "ok": True,
        "cold_duration_ms": round(cold_ms, 3),
        "warm_duration_ms": round(warm_ms, 3),
        "page_count": r2.page_count,
        "pages_with_text": r2.pages_with_text,
        "empty_pages": r2.empty_pages,
        "char_counts": [len(t) for t in r2.page_texts],
        "has_native_bookmarks": r2.has_native_bookmarks,
        "parser_model": r2.parser_model,
        "parser_version": r2.parser_version,
        "ocr_status": r2.ocr_status,
        "mean_warm_ms_per_page": round(warm_ms / max(1, r2.page_count), 3),
        "warm_pages_per_second": round(r2.page_count / (warm_ms / 1000.0), 3)
        if warm_ms > 0
        else None,
        "page_alignment_ok": r1.page_count == r2.page_count == len(r2.page_texts),
        "cold_first_page_preview": (r1.page_texts[0][:120] if r1.page_texts else ""),
    }


def run() -> Path:
    os.environ.setdefault("DATA_DIR", str(ROOT / "evaluation" / "results" / "raw" / f"lp_{uuid.uuid4().hex[:8]}"))
    from app.config import Settings, get_settings

    get_settings.cache_clear()
    settings = Settings(pdf_parser_backend="existing")

    # Ensure pilot corpus exists
    from evaluation.runners.build_pilot_corpus import build

    manifest = build()
    pdf_dir = ROOT / "evaluation" / "datasets" / "corpus" / "pdfs"
    docs = []
    for d in manifest["documents"]:
        pdf = pdf_dir / d["filename"]
        entry = {
            "doc_key": d["doc_key"],
            "filename": d["filename"],
            "domain": d.get("domain"),
            "class": "born_digital_pilot",
            "language_script": "Latin",
            "existing": _measure_existing(pdf),
            "liteparse": _measure_liteparse(pdf, settings),
            "rss_mb_after": _rss_mb(),
        }
        docs.append(entry)

    # Note scanned set: none bundled; placeholder for future
    scanned_available = list((ROOT / "evaluation" / "datasets" / "corpus" / "scanned").glob("*.pdf")) if (
        ROOT / "evaluation" / "datasets" / "corpus" / "scanned"
    ).exists() else []

    payload = {
        "experiment_id": f"liteparse_cmp_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "vendor_benchmark_note": (
            "Published 26.4 pages/s is vendor figure on 16-vCPU/32-GiB; "
            "not claimed for this hardware."
        ),
        "documents": docs,
        "scanned_pdfs_measured": len(scanned_available),
        "language_notes": [
            {
                "script": "Latin",
                "status": "pilot corpus only; OCRia not exercised if blocked",
            },
            {
                "script": "Sindhi / non-Latin",
                "status": "not tested — no claim of support from world-script description alone",
            },
        ],
        "reading_order": "qualitative review pending; automated char counts only",
        "table_quality": "not scored in this runner",
    }
    out = save_results(
        payload,
        ROOT / "evaluation" / "results" / "processed" / "liteparse_comparison_latest.json",
    )
    print(f"Wrote {out}")
    return out


if __name__ == "__main__":
    run()
