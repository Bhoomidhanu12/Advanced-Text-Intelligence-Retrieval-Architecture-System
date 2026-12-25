"""Hardware/resource probe (no model download).

Records environment metadata and optional psutil RAM. Separates mock timings
from HF inference (HF marked unavailable when torch missing).
"""

from __future__ import annotations

import json
import platform
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from evaluation.runners.experiment_config import package_versions, save_results  # noqa: E402


def run() -> Path:
    versions = package_versions()
    ram_mb = None
    try:
        import psutil  # type: ignore

        ram_mb = round(psutil.Process().memory_info().rss / (1024 * 1024), 2)
    except Exception:
        ram_mb = None

    # Microbenchmark: BM25 tokenize + score tiny corpus (real, not mock IR)
    t0 = time.perf_counter()
    from rank_bm25 import BM25Okapi

    from app.services.tokenize import tokenize

    corpus = [tokenize(f"document number {i} hybrid retrieval bm25 dense") for i in range(50)]
    bm25 = BM25Okapi(corpus)
    for _ in range(20):
        bm25.get_scores(tokenize("hybrid retrieval"))
    warm_ms = (time.perf_counter() - t0) * 1000

    payload = {
        "probe_id": f"hw_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "os": platform.platform(),
        "python": sys.version,
        "packages": versions,
        "gpu": {
            "torch_installed": versions.get("torch") != "not_installed",
            "cuda_available": False,
            "device_name": None,
            "vram_gb": None,
            "notes": "torch not installed in this environment; T4 measurements not collected",
        },
        "process_rss_mb": ram_mb,
        "bm25_microbench_warm_ms_for_20_queries_on_50_docs": round(warm_ms, 3),
        "model_load_time": "not_measured_no_hf",
        "qa_generation_latency": "not_measured_no_hf",
        "agentic_e2e_latency": "see track_c mock run",
        "cold_vs_warm": "BM25 microbench above is warm-only",
        "profiles": {
            "local_laptop": "CPU; MX570 2GB not used (no torch)",
            "free_t4": "not executed in this session",
        },
    }

    # Try cuda detection if torch present
    try:
        import torch

        payload["gpu"]["cuda_available"] = bool(torch.cuda.is_available())
        if torch.cuda.is_available():
            payload["gpu"]["device_name"] = torch.cuda.get_device_name(0)
            props = torch.cuda.get_device_properties(0)
            payload["gpu"]["vram_gb"] = round(props.total_memory / (1024**3), 2)
    except Exception:
        pass

    out = save_results(
        payload,
        ROOT / "evaluation" / "results" / "processed" / "hardware_probe_latest.json",
    )
    # Also keep stamped copy policy via save_results if exists
    print(f"Saved hardware probe to {out}")
    return out


if __name__ == "__main__":
    run()
