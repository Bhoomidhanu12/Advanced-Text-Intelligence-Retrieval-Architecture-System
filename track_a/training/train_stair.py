"""STAIR LoRA fine-tuning entrypoint (Track A).

Refuses paper-claim training without official SearchTome assets.
Fixture dry-run only prepares examples and writes a blocked status log —
it does NOT download Mistral-7B or claim reproduction.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from track_a.preprocessing.prompts import format_training_example  # noqa: E402
from track_a.preprocessing.toc import (  # noqa: E402
    build_book_toc_from_fixture,
    detect_split_leakage,
    validate_gold_leaf,
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_paper_config(path: Path) -> dict:
    # Minimal YAML-free loader for our simple config (avoid PyYAML dependency)
    # Prefer JSON twin if present; else parse key lines from yaml for known keys
    if path.suffix == ".json":
        return json.loads(path.read_text(encoding="utf-8"))
    # For paper_defaults.yaml we also ship a JSON snapshot
    json_twin = path.with_suffix(".json")
    if json_twin.exists():
        return json.loads(json_twin.read_text(encoding="utf-8"))
    return {
        "base_model_id": "mistralai/Mistral-7B-Instruct-v0.2",
        "lora": {"r": 16, "alpha": 32},
        "training": {
            "max_epochs": 200,
            "early_stopping_patience": 20,
            "max_input_tokens_stair": 14000,
            "max_output_tokens": 64,
            "seed": 42,
        },
        "data": {
            "require_official_searchtome": True,
            "allow_fixture_only_dry_run": True,
            "fixture_path": "track_a/data/fixtures/mini_book_v1.json",
        },
    }


def official_assets_present(manifest_path: Path) -> bool:
    if not manifest_path.exists():
        return False
    man = json.loads(manifest_path.read_text(encoding="utf-8"))
    return bool(man.get("local_assets", {}).get("official_18_book_searchtome", {}).get("present"))


def prepare_fixture_examples(fixture_path: Path) -> tuple[list[dict], list[str]]:
    data = json.loads(fixture_path.read_text(encoding="utf-8"))
    book = build_book_toc_from_fixture(data)
    warnings: list[str] = []
    examples: list[dict] = []
    by_split: dict[str, set[str]] = {"train": set(), "dev": set(), "test": set()}
    for q in data["queries"]:
        errs = validate_gold_leaf(book, q.get("gold_leaf_id"), q.get("gold_display"))
        if errs:
            warnings.extend(errs)
            continue
        leaf = book.nodes[q["gold_leaf_id"]]
        ex = format_training_example(book, q["query"], leaf.display)
        ex.update(
            {
                "book_id": book.book_id,
                "query_id": q["query_id"],
                "query": q["query"],
                "gold_leaf_id": q["gold_leaf_id"],
                "gold_leaf_title": leaf.title,
                "gold_display": leaf.display,
                "split": q["split"],
                "task_type": q.get("task_type", "toc_conditioned"),
                "source_section": leaf.text,
            }
        )
        examples.append(ex)
        by_split.setdefault(q["split"], set()).add(q["query_id"])
    warnings.extend(detect_split_leakage(by_split.get("train", set()), by_split.get("dev", set())))
    warnings.extend(detect_split_leakage(by_split.get("train", set()), by_split.get("test", set())))
    return examples, warnings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="STAIR Track A trainer")
    parser.add_argument(
        "--config",
        default=str(ROOT / "track_a" / "configs" / "paper_defaults.yaml"),
    )
    parser.add_argument(
        "--manifest",
        default=str(ROOT / "evaluation" / "track_a" / "searchtome_manifest.json"),
    )
    parser.add_argument(
        "--dry-run-fixture",
        action="store_true",
        help="Prepare fixture examples only; never claim SearchTome training",
    )
    args = parser.parse_args(argv)

    cfg = load_paper_config(Path(args.config))
    manifest_path = Path(args.manifest)
    out_dir = ROOT / "track_a" / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    if not official_assets_present(manifest_path) and not args.dry_run_fixture:
        status = {
            "status": "blocked",
            "reason": "Official SearchTome 18-book assets absent; refusing paper-claim training",
            "base_model_id": cfg.get("base_model_id"),
            "lora": cfg.get("lora"),
            "timestamp": stamp,
        }
        path = out_dir / f"train_blocked_{stamp}.json"
        if path.exists():
            path = out_dir / f"train_blocked_{stamp}_alt.json"
        path.write_text(json.dumps(status, indent=2), encoding="utf-8")
        print(json.dumps(status, indent=2))
        return 2

    # Fixture dry-run path
    fixture = ROOT / cfg.get("data", {}).get(
        "fixture_path", "track_a/data/fixtures/mini_book_v1.json"
    )
    examples, warnings = prepare_fixture_examples(fixture)
    payload = {
        "status": "fixture_dry_run_only",
        "reproduction_claim": "none",
        "note": "Examples prepared for scaffolding; Mistral-7B not loaded; not SearchTome",
        "fixture_path": str(fixture.relative_to(ROOT)).replace("\\", "/"),
        "fixture_sha256": _sha256(fixture),
        "n_examples": len(examples),
        "warnings": warnings,
        "paper_lora": cfg.get("lora"),
        "base_model_id": cfg.get("base_model_id"),
        "timestamp": stamp,
        "examples_preview": examples[:2],
    }
    out = out_dir / f"fixture_dry_run_{stamp}.json"
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
