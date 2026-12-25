"""Protect the runtime's CUDA-enabled torch from dependency installation.

Kaggle ships a torch build matched to its driver. A resolver that "helpfully" replaces it can break CUDA, so:
  1. snapshot() records torch, its CUDA runtime and the visible device before anything is installed;
  2. constraint_text() pins exactly that torch for pip (``-c``), so pip cannot replace it;
  3. report_touches_torch() inspects a ``pip --dry-run --report`` and flags any torch/nvidia/triton change;
  4. assert_unchanged() compares a second snapshot afterwards and raises if anything moved.
No network, no installs here: this module only reads and compares.
"""

from __future__ import annotations

import importlib.metadata as md
from typing import Any

GUARDED_PREFIXES = ("torch", "nvidia-", "triton")


class TorchChanged(RuntimeError):
    pass


def snapshot() -> dict[str, Any]:
    """Distribution versions (metadata, no import side effects) plus, if importable, the CUDA state."""
    snap: dict[str, Any] = {"torch": None, "guarded_distributions": {}}
    for dist in md.distributions():
        name = (dist.metadata["Name"] or "").lower().replace("_", "-")
        if name.startswith(GUARDED_PREFIXES):
            snap["guarded_distributions"][name] = dist.version
    snap["torch"] = snap["guarded_distributions"].get("torch")
    try:
        import torch

        snap["torch_runtime_version"] = torch.__version__
        snap["cuda_runtime"] = torch.version.cuda
        snap["cuda_available"] = bool(torch.cuda.is_available())
        snap["device"] = torch.cuda.get_device_name(0) if torch.cuda.is_available() else None
    except Exception as exc:  # noqa: BLE001
        snap["torch_import_error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
    return snap


def constraint_text(snap: dict[str, Any]) -> str:
    lines = ["# generated at run time from the installed runtime; pins the CUDA torch so pip cannot replace it"]
    for name, version in sorted(snap.get("guarded_distributions", {}).items()):
        lines.append(f"{name}=={version}")
    return "\n".join(lines) + "\n"


def report_touches_torch(report: dict[str, Any]) -> list[str]:
    """Names in a pip ``--report`` install list that belong to the guarded set."""
    touched = []
    for item in report.get("install", []):
        meta = item.get("metadata", {})
        name = str(meta.get("name", "")).lower().replace("_", "-")
        if name.startswith(GUARDED_PREFIXES):
            touched.append(f"{name}=={meta.get('version')}")
    return touched


def assert_unchanged(before: dict[str, Any], after: dict[str, Any]) -> None:
    keys = ("guarded_distributions", "torch_runtime_version", "cuda_runtime", "cuda_available", "device")
    diff = {k: (before.get(k), after.get(k)) for k in keys if before.get(k) != after.get(k)}
    if diff:
        raise TorchChanged(f"torch/CUDA environment changed during installation: {diff}")
