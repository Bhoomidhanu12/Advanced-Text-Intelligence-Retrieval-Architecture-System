"""Held-out SearchTome evaluation entrypoint (Track A).

Refuses to emit paper-protocol metrics without official assets.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from track_a.evaluation.baselines import PAPER_REFERENCE_RECALL_AT_1, all_baselines  # noqa: E402
from track_a.training.train_stair import official_assets_present  # noqa: E402


def main() -> int:
    manifest = ROOT / "evaluation" / "track_a" / "searchtome_manifest.json"
    out_dir = ROOT / "track_a" / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    if not official_assets_present(manifest):
        payload = {
            "status": "blocked",
            "reproduction_classification": "BLOCKED",
            "reason": "Official SearchTome 18-book assets absent",
            "test_metrics": None,
            "baselines": [b.__dict__ for b in all_baselines()],
            "paper_reference_recall_at_1_only": PAPER_REFERENCE_RECALL_AT_1,
            "note": "Paper numbers are reference-only; not claimed as this run",
            "timestamp": stamp,
        }
        path = out_dir / f"eval_blocked_{stamp}.json"
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print(json.dumps(payload, indent=2))
        return 2

    # Would run held-out eval here when assets exist
    raise NotImplementedError("Official eval path not reached without assets")


if __name__ == "__main__":
    raise SystemExit(main())
