"""Smallest safe adapter for running the project's own code on Kaggle.

It does NOT reimplement retrieval/QA. It only (1) sets environment variables,
(2) stops the runners from regenerating the corpus PDFs, (3) asserts which backends
are effective, and (4) provides timing / GPU-memory helpers.

PHASE2_MODE=real        -> sentence_transformers + cross_encoder + huggingface (default)
PHASE2_MODE=mock_dryrun -> explicit mock backends, for offline wiring checks only.
                           Results are labelled MOCK and must never enter benchmark tables.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import statistics
import sys
import time
from pathlib import Path
from typing import Any, Callable, Iterator

BUNDLE_ROOT = Path(__file__).resolve().parents[1]
MODE = os.environ.get("PHASE2_MODE", "real")


def setup_paths() -> Path:
    for p in (str(BUNDLE_ROOT), str(BUNDLE_ROOT / "backend")):
        if p not in sys.path:
            sys.path.insert(0, p)
    return BUNDLE_ROOT


def reset_singletons() -> None:
    from app.config import get_settings
    from app.services.embeddings import reset_embedding_backend
    from app.services.llm import reset_llm_generator
    from app.services.reranker import reset_reranker_backend

    get_settings.cache_clear()
    reset_embedding_backend()
    reset_reranker_backend()
    reset_llm_generator()


MODEL_IDS = {
    "embedding": "sentence-transformers/all-MiniLM-L6-v2",
    "reranker": "cross-encoder/ms-marco-MiniLM-L-6-v2",
    "llm": "Qwen/Qwen2.5-1.5B-Instruct",
}
_REV_ENV = {"embedding": "EMBEDDING_MODEL_REVISION", "reranker": "RERANKER_MODEL_REVISION", "llm": "LLM_MODEL_REVISION"}
_ID_ENV = {"embedding": "EMBEDDING_MODEL_ID", "reranker": "RERANKER_MODEL_ID", "llm": "LLM_MODEL_ID"}


PINNED_FILE = Path(__file__).resolve().parent / "pinned_revisions.json"
_HEX40 = re.compile(r"^[0-9a-f]{40}$")


def load_bundle_pins(path: Path | None = None) -> dict[str, str]:
    """Read the model revisions fixed in the bundle (``phase2/pinned_revisions.json``), if present.

    A malformed file raises: a half-trusted pin is worse than none.
    """
    path = path or PINNED_FILE
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    pins: dict[str, str] = {}
    for comp, model_id in MODEL_IDS.items():
        entry = (data.get("models") or {}).get(comp)
        if entry is None:
            continue
        rev = entry.get("revision", "")
        if entry.get("model_id") != model_id or not _HEX40.match(rev):
            raise RuntimeError(f"invalid bundle pin for {comp}: {entry!r}")
        pins[comp] = rev
    return pins


def load_bundle_provenance(root: Path | None = None) -> dict[str, Any]:
    """Source-commit provenance recorded in this bundle's MANIFEST.json, for the results JSON."""
    mpath = (root or BUNDLE_ROOT) / "MANIFEST.json"
    if not mpath.is_file():
        return {"manifest": "absent", "note": "not run from a built bundle; no source commit is claimed"}
    raw = mpath.read_bytes()
    m = json.loads(raw.decode("utf-8"))
    return {
        "source_commit": m.get("source_commit"),
        "source_tree": m.get("source_tree"),
        "source_commit_date": m.get("source_commit_date"),
        "builder": m.get("builder"),
        "file_count": m.get("file_count"),
        "manifest_sha256": hashlib.sha256(raw).hexdigest(),
    }


def pin_revisions(*, mode: str | None = None, api: Any = None) -> dict[str, Any]:
    """Resolve an exact Hugging Face commit hash per model (metadata only: no weights are downloaded).

    Precedence per model: PHASE2_PIN_EMBEDDING / PHASE2_PIN_RERANKER / PHASE2_PIN_LLM (40-hex commit),
    then the revision fixed in ``phase2/pinned_revisions.json`` inside the bundle, then (only if neither
    exists) the current `main` commit resolved at run time and recorded. A pin that the hub resolves to a
    different commit raises. Failure raises; nothing silently runs unpinned unless
    PHASE2_ALLOW_UNPINNED=1 (then recorded as null).
    """
    mode = mode or MODE
    if mode != "real":
        return {c: {"model_id": m, "revision": None, "source": "not_applicable_mock_dryrun"} for c, m in MODEL_IDS.items()}
    if api is None:
        from huggingface_hub import HfApi

        api = HfApi()
    bundle_pins = load_bundle_pins()
    out: dict[str, Any] = {}
    for comp, model_id in MODEL_IDS.items():
        env_pin = os.environ.get(f"PHASE2_PIN_{comp.upper()}")
        pre = env_pin or bundle_pins.get(comp)
        try:
            info = api.model_info(model_id, revision=pre) if pre else api.model_info(model_id)
            sha = info.sha
            if pre and sha != pre:
                raise RuntimeError(f"pinned revision {pre} resolved to {sha}")
            source = "pre_pinned_env" if env_pin else ("pinned_in_bundle" if pre else "resolved_main_at_run_time")
            out[comp] = {"model_id": model_id, "revision": sha, "source": source}
        except Exception as exc:  # noqa: BLE001
            if os.environ.get("PHASE2_ALLOW_UNPINNED") == "1":
                out[comp] = {"model_id": model_id, "revision": None, "source": f"UNPINNED ({exc})"}
            else:
                raise RuntimeError(f"cannot pin {model_id}: {exc}") from exc
    return out


def configure_env(data_dir: str | Path, *, mode: str | None = None, revisions: dict[str, Any] | None = None) -> dict[str, str]:
    """FORCE-set the environment (runners only use setdefault, so unset vars would fall to mock)."""
    mode = mode or MODE
    env = {
        "APP_ENV": "development",
        "HARDWARE_PROFILE": "t4_class" if mode == "real" else "cpu",
        "DATA_DIR": str(data_dir),
        "AGENT_ENABLED": "true",
        "AGENT_VERIFIER_BACKEND": "structural",
        "LLM_ENABLED": "true",
        "RERANKER_ENABLED": "true",
        "PDF_PARSER_BACKEND": "existing",
        "PDF_PARSER_ALLOW_FALLBACK": "false",
        "EMBEDDING_DEVICE": "auto",
        "RERANKER_DEVICE": "auto",
        "LLM_DEVICE": "auto",
    }
    if mode == "real":
        env.update(
            EMBEDDING_BACKEND="sentence_transformers",
            EMBEDDING_DIMENSION="384",
            RERANKER_BACKEND="cross_encoder",
            LLM_BACKEND="huggingface",
        )
    elif mode == "mock_dryrun":
        env.update(
            EMBEDDING_BACKEND="mock",
            EMBEDDING_DIMENSION="32",
            RERANKER_BACKEND="mock",
            LLM_BACKEND="mock",
            EMBEDDING_DEVICE="cpu",
            RERANKER_DEVICE="cpu",
            LLM_DEVICE="cpu",
        )
    else:
        raise ValueError(f"unknown PHASE2_MODE {mode!r}")
    if mode == "real":
        for comp, model_id in MODEL_IDS.items():
            env[_ID_ENV[comp]] = model_id
            rev = (revisions or {}).get(comp, {}).get("revision")
            if rev:
                env[_REV_ENV[comp]] = rev
            else:
                os.environ.pop(_REV_ENV[comp], None)
    os.environ.update(env)
    reset_singletons()
    return env


# ------------------------------------------------------------------ corpus integrity


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_corpus(root: Path = BUNDLE_ROOT) -> dict[str, Any]:
    """Verify the shipped PDFs against corpus_manifest.json (no regeneration, no writes)."""
    base = root / "evaluation" / "datasets" / "corpus"
    manifest = json.loads((base / "corpus_manifest.json").read_text(encoding="utf-8"))
    for d in manifest["documents"]:
        p = base / d["relative_path"]
        if _sha(p) != d["sha256"] or p.stat().st_size != d["bytes"]:
            raise RuntimeError(f"corpus file changed: {d['filename']}")
    payload = [
        {k: d[k] for k in ("doc_key", "filename", "sha256", "page_count", "bytes")}
        for d in manifest["documents"]
    ]
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if hashlib.sha256(blob).hexdigest() != manifest["corpus_hash"]:
        raise RuntimeError("corpus_hash mismatch")
    return manifest


def patch_corpus_builder() -> None:
    """Make every runner's build_corpus() verify-only (fixes import-order bug D1).

    The original builder REGENERATES the PDFs with the local PyMuPDF (bytes/sha256 can change)
    and rewrites the manifest. Runners bind `build_corpus` at import time, so patching only
    build_pilot_corpus.build is not enough if a runner was already imported: patch both.
    """
    import evaluation.runners.build_pilot_corpus as bpc

    bpc.build = lambda: verify_corpus()  # type: ignore[assignment]
    for name, mod in list(sys.modules.items()):
        if name.startswith("evaluation.runners.run_") and hasattr(mod, "build_corpus"):
            mod.build_corpus = bpc.build  # type: ignore[attr-defined]


def assert_dev_only(split: str) -> str:
    """Phase 2B uses the dev split only; the test split stays untouched until config is frozen."""
    if split != "dev" and os.environ.get("PHASE2_CONFIG_FROZEN") != "yes":
        raise PermissionError(
            f"split={split!r} refused: Phase 2B is dev-only. (Set PHASE2_CONFIG_FROZEN=yes only "
            "after configuration is frozen and approved.)"
        )
    return split


def run_project_runner(name: str, *, split: str = "dev", **kwargs: Any) -> Path:
    """Run an unmodified project runner ('track_b_retrieval' | 'track_c_qa' | 'm8_evidence_eval').

    m8_evidence_eval has no split argument (it samples the first answerable questions of the
    whole file), so it is refused in Phase 2B.
    """
    import importlib

    assert_dev_only(split)
    if name == "m8_evidence_eval" and os.environ.get("PHASE2_CONFIG_FROZEN") != "yes":
        raise PermissionError("m8_evidence_eval ignores the split; not allowed in the dev-only phase")
    setup_paths()
    patch_corpus_builder()
    mod = importlib.import_module(f"evaluation.runners.run_{name}")
    patch_corpus_builder()  # also covers a freshly imported module
    return mod.run(**({"split": split} if name != "m8_evidence_eval" else {}) | kwargs)


# ------------------------------------------------------------------ instrumentation (read-only)


@contextlib.contextmanager
def spy(obj: Any, method: str) -> Iterator[list[dict[str, Any]]]:
    """Record calls/returns/exceptions of obj.method WITHOUT changing behaviour; restores on exit."""
    original = getattr(obj, method)
    calls: list[dict[str, Any]] = []
    had_own = method in getattr(obj, "__dict__", {})

    def wrapper(*args: Any, **kwargs: Any) -> Any:
        entry: dict[str, Any] = {"args": args, "kwargs": kwargs}
        calls.append(entry)
        try:
            result = original(*args, **kwargs)
        except Exception as exc:
            entry["exception"] = exc
            raise
        entry["result"] = result
        return result

    setattr(obj, method, wrapper)
    try:
        yield calls
    finally:
        if had_own:
            setattr(obj, method, original)
        else:
            try:
                delattr(obj, method)
            except AttributeError:
                pass


class Checks:
    """Collects named PASS/FAIL/BLOCKED outcomes; failures are recorded, not hidden."""

    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def ok(self, name: str, cond: bool, detail: Any = None) -> bool:
        self.items.append({"check": name, "status": "PASS" if cond else "FAIL", "detail": detail})
        return bool(cond)

    def blocked(self, name: str, reason: str) -> None:
        self.items.append({"check": name, "status": "BLOCKED", "detail": reason})

    def summary(self) -> dict[str, int]:
        out = {"PASS": 0, "FAIL": 0, "BLOCKED": 0}
        for i in self.items:
            out[i["status"]] += 1
        return out


RESULT_SECTIONS = ("automated_checks", "gold_token_proxy_metrics", "human_review")


def assemble_results(
    *, run_id: str, mode: str, split: str, revisions: dict, final_backends: dict, parts: dict[str, Any]
) -> dict[str, Any]:
    """Build the final JSON. Automated checks, gold-token proxy metrics and human review stay separate."""
    assert_dev_only(split)
    by_kind: dict[str, list[str]] = {"real": [], "mock": [], "unavailable": []}
    for b in final_backends["backends"]:
        by_kind[b["kind"]].append(b["component"])
    eligible = mode == "real" and not by_kind["mock"] and not by_kind["unavailable"]
    res: dict[str, Any] = {
        "run_id": run_id,
        "phase2_mode": mode,
        "split": split,
        "scope": "Phase 2B integration validation on the Track B pilot corpus (project-authored). "
                 "NOT STAIR, NOT a benchmark; dev split only; n is tiny.",
        "backend_mode": final_backends["mode"],
        "backends": final_backends["backends"],
        "components_by_kind": by_kind,
        "model_revisions": revisions,
        "bundle_provenance": load_bundle_provenance(),
        "benchmark_eligible": False,  # never auto-promoted from smoke-scale runs
        "real_backends_all": eligible,
        **{k: parts[k] for k in parts},
    }
    for sec in RESULT_SECTIONS:
        res.setdefault(sec, None)
    if mode != "real":
        res["WARNING"] = "MOCK DRY RUN: wiring check only. Not model inference. Never quote these numbers."
    return res


# ------------------------------------------------------------------ backend assertions


def backends_report(client) -> dict[str, Any]:
    r = client.get("/api/system/backends")
    r.raise_for_status()
    return r.json()


def require_effective(client, *, loaded: tuple[str, ...] = (), inferred: tuple[str, ...] = (), mode: str | None = None) -> dict[str, Any]:
    """In real mode every component must be kind=real, never a mock/ model id (no substitution)."""
    mode = mode or MODE
    rep = backends_report(client)
    by = {b["component"]: b for b in rep["backends"]}
    if mode == "real":
        bad = {c: (b["kind"], b.get("error")) for c, b in by.items() if b["kind"] != "real"}
        bad.update({c: ("mock_model_id", b["model_id"]) for c, b in by.items() if b["model_id"].startswith("mock/")})
        if bad:
            raise RuntimeError(f"NOT real (refusing to continue, no mock substitution): {bad}")
        for c in loaded:
            if not by[c]["model_loaded"]:
                raise RuntimeError(f"{c} not loaded yet: {by[c]}")
        for c in inferred:
            if by[c]["inference_succeeded"] is not True:
                raise RuntimeError(f"{c} has no successful inference yet: {by[c]}")
    return rep


# ------------------------------------------------------------------ measurement helpers


def torch_cuda():
    try:
        import torch

        return torch if torch.cuda.is_available() else None
    except Exception:
        return None


def sync() -> None:
    t = torch_cuda()
    if t:
        t.cuda.synchronize()


def reset_peak() -> None:
    t = torch_cuda()
    if t:
        t.cuda.reset_peak_memory_stats()


def gpu_snapshot() -> dict[str, Any]:
    t = torch_cuda()
    if not t:
        return {"cuda": False}
    return {
        "cuda": True,
        "device": t.cuda.get_device_name(0),
        "allocated_mb": round(t.cuda.memory_allocated() / 2**20, 1),
        "peak_allocated_mb": round(t.cuda.max_memory_allocated() / 2**20, 1),
        "reserved_mb": round(t.cuda.memory_reserved() / 2**20, 1),
        "total_mb": round(t.cuda.get_device_properties(0).total_memory / 2**20, 1),
    }


def timed(fn, *a, **kw):
    sync()
    t0 = time.perf_counter()
    out = fn(*a, **kw)
    sync()
    return out, (time.perf_counter() - t0) * 1000


def stats(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"n": 0}
    s = sorted(values)
    p95 = s[min(len(s) - 1, int(round(0.95 * (len(s) - 1))))]
    return {
        "n": len(s),
        "mean_ms": round(statistics.fmean(s), 2),
        "p50_ms": round(statistics.median(s), 2),
        "p95_ms": round(p95, 2),
        "min_ms": round(s[0], 2),
        "max_ms": round(s[-1], 2),
    }
