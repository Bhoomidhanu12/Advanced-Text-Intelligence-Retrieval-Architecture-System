"""Experiment configuration + reproducibility metadata (M11)."""

from __future__ import annotations

import hashlib
import json
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]


def file_sha256(path: Path) -> str | None:
    if not path.exists():
        return None
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def git_commit() -> str | None:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=ROOT,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        return out.strip()
    except Exception:
        return None


def package_versions() -> dict[str, str]:
    versions: dict[str, str] = {"python": sys.version.split()[0]}
    for name in (
        "fastapi",
        "pymupdf",
        "numpy",
        "rank_bm25",
        "pydantic",
        "torch",
        "transformers",
        "sentence_transformers",
    ):
        try:
            mod = __import__(name if name != "pymupdf" else "fitz")
            if name == "pymupdf":
                import fitz  # noqa: F401

                versions["pymupdf"] = getattr(fitz, "VersionBind", "unknown")
            else:
                versions[name] = getattr(mod, "__version__", "unknown")
        except Exception:
            versions[name] = "not_installed"
    return versions


def build_experiment_config(
    *,
    experiment_id: str,
    track: str,
    dataset_version: str,
    corpus_manifest_path: Path,
    questions_path: Path,
    retrieval_config: dict[str, Any] | None = None,
    reranking_config: dict[str, Any] | None = None,
    agent_budgets: dict[str, Any] | None = None,
    generation_params: dict[str, Any] | None = None,
    model_id: str | None = None,
    model_revision: str | None = None,
    prompt_version: str | None = None,
    random_seed: int = 42,
    backend_mode: str = "mock",
    notes: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "experiment_id": experiment_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "track": track,
        "git_commit": git_commit(),
        "dataset_version": dataset_version,
        "corpus_manifest_hash": file_sha256(corpus_manifest_path),
        "questions_hash": file_sha256(questions_path),
        "model_id": model_id,
        "model_revision": model_revision,
        "prompt_version": prompt_version,
        "retrieval_configuration": retrieval_config or {},
        "reranking_configuration": reranking_config or {},
        "agent_budgets": agent_budgets or {},
        "generation_parameters": generation_params or {},
        "random_seed": random_seed,
        "backend_mode": backend_mode,
        "environment": {
            "os": platform.platform(),
            "machine": platform.machine(),
            "processor": platform.processor(),
            "python": sys.version,
            "packages": package_versions(),
        },
        "hardware": {
            "profile": "local_laptop_or_ci",
            "notes": "Record GPU/VRAM at runtime when available",
        },
        "notes": notes or [],
    }


def save_config(config: dict[str, Any], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        # Never overwrite silently — write sibling with timestamp
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        path = path.with_name(f"{path.stem}_{stamp}{path.suffix}")
    path.write_text(json.dumps(config, indent=2), encoding="utf-8")
    return path


def save_results(payload: dict[str, Any], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        path = path.with_name(f"{path.stem}_{stamp}{path.suffix}")
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path
