"""Orchestrate the full-stack validation: React (Vite) -> FastAPI -> real models, in one runtime, loopback only.

    python phase2/fullstack_run.py preflight --out DIR          # read-only checks; installs nothing
    python phase2/fullstack_run.py install   --out DIR [--with-browser]   # pip (torch-guarded) + npm ci
    python phase2/fullstack_run.py run       --out DIR [--mode real|mock_dryrun]

``real`` is the Kaggle T4 run. ``mock_dryrun`` exists only to check this orchestration on a machine without GPU
models; its output is labelled MOCK and must never be quoted as model inference.

What this file does NOT do: it adds no API route, no model adapter and no second app (the app is served by
``real_server.LocalServer``); it never touches the test split; it never opens a public tunnel; it never installs
anything except from ``install``; and it never decides that an answer is semantically right (the checks it
makes are about wiring, labels, provenance and stated invariants).
"""

from __future__ import annotations

import argparse
import gc
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # run as a script: put the bundle root on the path
from phase2 import kaggle_adapter as ka  # noqa: E402
from phase2 import real_server, torch_guard  # noqa: E402

ROOT = ka.BUNDLE_ROOT
FRONTEND = ROOT / "frontend"
API_PORT = 8000  # the Vite proxy in frontend/vite.config.ts targets this port
WEB_PORT = 5175
SMOKE_PROMPT = "What is the boiling point of liquid nitrogen in degrees Fahrenheit?"  # non-gold, outside the corpus
CHROME_CANDIDATES = [
    "/usr/bin/google-chrome", "/usr/bin/google-chrome-stable", "/usr/bin/chromium", "/usr/bin/chromium-browser",
    "C:/Program Files/Google/Chrome/Application/chrome.exe", "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
]
LIMITATIONS = [
    "Integration validation on a 5-PDF project-authored pilot corpus; not a benchmark, not human evaluation, not STAIR.",
    "The dev gold split has 13 questions: 12 answerable and exactly ONE unanswerable. Abstention behaviour is therefore "
    "covered by one gold question plus one separate NON-GOLD smoke prompt that has no gold label.",
    "Browser checks assert wiring, labels, states and stated invariants (e.g. citations resolve to stored records). "
    "They do not establish that any answer is semantically correct; the claim check is lexical overlap, not entailment.",
    "A held-out test split exists and was not used.",
    "The backend-outage/restart browser step is skipped here (one shared model process is not restarted); it remains covered by the mock e2e.",
]


# ---------------------------------------------------------------------------------------------- helpers
def _run(cmd: list[str], *, cwd: Path | None = None, timeout: int = 1800, env: dict | None = None) -> tuple[int, str]:
    cmd = [shutil.which(cmd[0]) or cmd[0], *cmd[1:]]  # resolves npm -> npm.cmd on Windows; no shell is used
    try:
        p = subprocess.run(cmd, cwd=str(cwd) if cwd else None, capture_output=True, text=True, timeout=timeout,
                           env=env, encoding="utf-8", errors="replace")
        return p.returncode, (p.stdout + p.stderr)
    except FileNotFoundError as exc:
        return 127, str(exc)
    except subprocess.TimeoutExpired:
        return 124, f"timeout after {timeout}s"


def _version(cmd: list[str]) -> str | None:
    code, out = _run(cmd, timeout=30)
    return out.strip().splitlines()[0] if code == 0 and out.strip() else None


def find_chrome() -> str | None:
    cands = [os.environ.get("CHROME"), *CHROME_CANDIDATES, shutil.which("google-chrome"), shutil.which("chromium"),
             shutil.which("chromium-browser")]
    return next((c for c in cands if c and Path(c).exists()), None)


def node_major() -> int | None:
    v = _version(["node", "--version"])
    m = re.match(r"v(\d+)\.", v or "")
    return int(m.group(1)) if m else None


def verify_bundle_files() -> list[tuple[str, str]]:
    """The in-bundle verifier, told to ignore the install artefacts that legitimately appear after setup."""
    from phase2 import verify_bundle as vb

    vb.IGNORED_PARTS = set(vb.IGNORED_PARTS) | {"node_modules"}
    problems, _info = vb.verify(ROOT)
    return problems


def gpu_query() -> dict[str, Any]:
    code, out = _run(["nvidia-smi", "--query-gpu=name,driver_version,memory.total,memory.used,utilization.gpu",
                      "--format=csv,noheader,nounits"], timeout=30)
    if code != 0:
        return {"available": False}
    name, driver, total, used, util = [x.strip() for x in out.strip().splitlines()[0].split(",")]
    return {"available": True, "name": name, "driver": driver, "memory_total_mib": float(total),
            "memory_used_mib": float(used), "utilization_pct": float(util)}


class GpuSampler(threading.Thread):
    """Samples nvidia-smi so the report has a process-external peak next to torch's own counter."""

    def __init__(self, every: float = 2.0):
        super().__init__(daemon=True)
        self.every, self._stop_evt, self.samples = every, threading.Event(), []

    def run(self) -> None:
        while not self._stop_evt.is_set():
            q = gpu_query()
            if q.get("available"):
                self.samples.append(q["memory_used_mib"])
            self._stop_evt.wait(self.every)

    def finish(self) -> dict[str, Any]:
        self._stop_evt.set()
        self.join(10)
        return {"samples": len(self.samples), "peak_used_mib": max(self.samples) if self.samples else None}


def pick_questions(root: Path = ROOT) -> dict[str, Any]:
    """Choose the document and dev-split prompts for the browser run. Dev only: test-split rows are never read
    beyond the split filter, and none of their text is used."""
    ka.assert_dev_only("dev")
    qs = json.loads((root / "evaluation/datasets/questions/pilot_questions_v1.json").read_text("utf-8"))["questions"]
    dev = [q for q in qs if q["split"] == "dev"]
    answerable = sorted((q for q in dev if q["answerability"] == "answerable"), key=lambda q: q["question_id"])
    unanswerable = sorted((q for q in dev if q["answerability"] == "unanswerable"), key=lambda q: q["question_id"])
    counts: dict[str, int] = {}
    for q in answerable:
        for k in q.get("relevant_document_keys", [])[:1]:
            counts[k] = counts.get(k, 0) + 1
    if not counts or not unanswerable:
        raise RuntimeError("dev split has no answerable/unanswerable questions to drive the browser run")
    doc_key = max(counts, key=lambda k: (counts[k], k))
    manifest = json.loads((root / "evaluation/datasets/corpus/corpus_manifest.json").read_text("utf-8"))
    doc = next(d for d in manifest["documents"] if d["doc_key"] == doc_key)
    pool = [q for q in answerable if doc_key in q.get("relevant_document_keys", [])]
    qa, agent = pool[0], pool[1] if len(pool) > 1 else pool[0]
    return {
        "pdf": str(root / "evaluation/datasets/corpus" / doc["relative_path"]), "doc_key": doc_key,
        "corpus_hash": manifest["corpus_hash"],
        "dev_counts": {"total": len(dev), "answerable": len(answerable), "unanswerable": len(unanswerable)},
        "queries": {
            "search": qa["question_text"], "qa": qa["question_text"], "agent": agent["question_text"],
            "extra_qa": [
                {"label": "dev-unanswerable-gold", "text": unanswerable[0]["question_text"]},
                {"label": "smoke-nongold", "text": SMOKE_PROMPT},
            ],
        },
        "question_ids": {"qa": qa["question_id"], "agent": agent["question_id"], "gold_unanswerable": unanswerable[0]["question_id"]},
    }


# ---------------------------------------------------------------------------------------------- environment
def environment_report() -> dict[str, Any]:
    code, freeze = _run([sys.executable, "-m", "pip", "freeze"], timeout=300)
    return {
        "python": sys.version.split()[0], "platform": sys.platform,
        "torch_guard_snapshot": torch_guard.snapshot(), "gpu": gpu_query(),
        "node": _version(["node", "--version"]), "npm": _version(["npm", "--version"]),
        "chrome_path": find_chrome(), "chrome_version": _version([find_chrome(), "--version"]) if find_chrome() else None,
        "pip_freeze": freeze.strip().splitlines() if code == 0 else [f"pip freeze failed: {freeze[:200]}"],
    }


# ---------------------------------------------------------------------------------------------- commands
def cmd_preflight(out: Path, mode: str = "real") -> int:
    out.mkdir(parents=True, exist_ok=True)
    blocking: list[str] = []
    info: dict[str, Any] = {"mode": mode}
    bp = verify_bundle_files()
    info["bundle_verify_problems"] = bp
    if bp:
        blocking.append("bundle files do not match MANIFEST.json")
    info["python"] = sys.version.split()[0]
    snap = torch_guard.snapshot()
    info["torch"] = snap
    if mode == "real" and not snap.get("cuda_available"):
        blocking.append("no CUDA-enabled torch is available in this runtime (enable the GPU accelerator)")
    nm = node_major()
    info["node"] = {"version": _version(["node", "--version"]), "npm": _version(["npm", "--version"])}
    if nm is None or nm < 18:
        blocking.append("Node >= 18 not found (Vite 5 needs it); decide how to provide it before installing anything")
    chrome = find_chrome()
    info["chrome"] = {"path": chrome, "version": _version([chrome, "--version"]) if chrome else None}
    if not chrome:
        blocking.append("no Chrome/Chromium/Edge found; `install --with-browser` tries apt, otherwise decide manually")
    info["gpu"] = gpu_query()
    # What would pip change? dry-run only; the constraint pins the installed CUDA torch.
    out.mkdir(parents=True, exist_ok=True)
    cons = out / "constraints-kaggle.txt"
    cons.write_text(torch_guard.constraint_text(snap), encoding="utf-8")
    rep_path = out / "pip_dry_run_report.json"
    code, log = _run([sys.executable, "-m", "pip", "install", "--dry-run", "--quiet", "--report", str(rep_path),
                      "-r", str(ROOT / "requirements-kaggle.txt"), "-c", str(cons)], cwd=ROOT, timeout=1200)
    if code != 0:
        blocking.append("pip dry-run failed (the pins do not resolve here); NOT loosening them: " + log.strip()[-300:])
        info["pip_dry_run"] = {"ok": False, "tail": log.strip()[-600:]}
    else:
        report = json.loads(rep_path.read_text("utf-8"))
        touched = torch_guard.report_touches_torch(report)
        would = sorted(f"{i['metadata']['name']}=={i['metadata']['version']}" for i in report.get("install", []))
        info["pip_dry_run"] = {"ok": True, "would_install_or_change": would, "guarded_touched": touched}
        if touched:
            blocking.append(f"pip would change the guarded torch/CUDA set: {touched}")
    info["blocking"] = blocking
    (out / "preflight.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    print(json.dumps({k: info[k] for k in ("python", "node", "chrome", "blocking")}, indent=1))
    return 1 if blocking else 0


def cmd_install(out: Path, with_browser: bool) -> int:
    out.mkdir(parents=True, exist_ok=True)
    before = torch_guard.snapshot()
    cons = out / "constraints-kaggle.txt"
    cons.write_text(torch_guard.constraint_text(before), encoding="utf-8")
    code, log = _run([sys.executable, "-m", "pip", "install", "-q", "-r", str(ROOT / "requirements-kaggle.txt"), "-c", str(cons)],
                     cwd=ROOT, timeout=3000)
    (out / "pip_install.log").write_text(log, encoding="utf-8")
    after = torch_guard.snapshot()
    try:
        torch_guard.assert_unchanged(before, after)
    except torch_guard.TorchChanged as exc:
        print(f"ABORT: {exc}", file=sys.stderr)
        return 3
    if code != 0:
        print("pip install failed (pins NOT loosened); see pip_install.log", file=sys.stderr)
        return 2
    code, log = _run(["npm", "ci", "--no-audit", "--no-fund", "--ignore-scripts"], cwd=FRONTEND, timeout=1800)
    (out / "npm_ci.log").write_text(log, encoding="utf-8")
    if code != 0:
        print("npm ci failed; see npm_ci.log", file=sys.stderr)
        return 2
    if with_browser and not find_chrome():
        for pkg in ("chromium", "chromium-browser"):
            code, log = _run(["apt-get", "install", "-y", "-q", pkg], timeout=1800)
            (out / f"apt_{pkg}.log").write_text(log, encoding="utf-8")
            if code == 0 and find_chrome():
                break
        if not find_chrome():
            print("no browser could be installed automatically; choose one deliberately (see FULLSTACK_README.md)", file=sys.stderr)
            return 2
    bp = verify_bundle_files()
    print(f"install ok; torch unchanged; bundle verify problems: {len(bp)}")
    return 1 if bp else 0


def run_e2e(out: Path, phase: str, backend: str, picks: dict[str, Any], slow_ms: int) -> dict[str, Any]:
    shots = out / "screenshots" / phase
    shots.mkdir(parents=True, exist_ok=True)
    qfile = out / f"queries_{phase}.json"
    qfile.write_text(json.dumps(picks["queries"], indent=1), encoding="utf-8")
    env = {**os.environ, "E2E_BACKEND": backend, "E2E_EXTERNAL": "1", "E2E_PDF": picks["pdf"], "E2E_QUERIES": str(qfile),
           "E2E_WEB_PORT": str(WEB_PORT), "E2E_SLOW_MS": str(slow_ms), "E2E_NO_SANDBOX": "1"}
    if find_chrome():
        env["CHROME"] = find_chrome()
    code, log = _run(["node", str(FRONTEND / "e2e" / "run-e2e.mjs"), str(shots)], cwd=FRONTEND, timeout=slow_ms // 1000 * 4 + 600, env=env)
    (out / "logs").mkdir(exist_ok=True)
    (out / "logs" / f"e2e_{phase}.log").write_text(log, encoding="utf-8")
    rep_path = shots / "e2e-report.json"
    report = json.loads(rep_path.read_text("utf-8")) if rep_path.exists() else {"error": "no e2e-report.json", "log_tail": log[-500:]}
    return {"exit_code": code, "report": report}


def independent_api_checks(srv: real_server.LocalServer, pins: dict[str, Any], mode: str) -> dict[str, Any]:
    """Read the effective state straight from the API (not from the UI): kinds, load state, inference, revisions."""
    rep = srv.get_json("/api/system/backends")
    qa_model = srv.get_json("/api/qa/model")
    dense_stats = srv.get_json("/api/dense-index/stats")
    failures: list[str] = []
    by = {b["component"]: b for b in rep["backends"]}
    if mode == "real":
        for comp, model_id in ka.MODEL_IDS.items():
            b = by.get(comp)
            if b is None:
                failures.append(f"{comp}: not reported")
                continue
            if b["kind"] != "real" or b["model_id"].startswith("mock/"):
                failures.append(f"{comp}: kind={b['kind']} model_id={b['model_id']}")
            if b["model_id"] != model_id:
                failures.append(f"{comp}: model_id {b['model_id']} != {model_id}")
            if not b.get("model_loaded"):
                failures.append(f"{comp}: not loaded after the run")
            if b.get("inference_succeeded") is not True:
                failures.append(f"{comp}: no successful inference recorded")
            want = (pins.get(comp) or {}).get("revision")
            if want and b.get("model_revision") != want:
                failures.append(f"{comp}: revision {b.get('model_revision')} != pinned {want}")
    return {"ok": not failures, "failures": failures, "backends": rep, "qa_model": qa_model, "dense_index_stats": dense_stats}


def _ran(results: list[dict[str, Any]], prefix: str) -> bool:
    """True only if a step with this name prefix executed and passed (skipped steps do not count)."""
    return any(r["name"].startswith(prefix) and r["ok"] and not r.get("skipped") for r in results)


def cmd_run(out: Path, mode: str) -> int:
    out.mkdir(parents=True, exist_ok=True)
    started = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    problems = verify_bundle_files()
    if problems:
        print(f"ABORT: bundle does not match its manifest: {problems[:5]}", file=sys.stderr)
        return 2
    ka.setup_paths()
    ka.patch_corpus_builder()
    picks = pick_questions()
    ka.verify_corpus()
    pins = ka.pin_revisions(mode=mode)
    env_before = environment_report()
    (out / "environment.json").write_text(json.dumps(env_before, indent=1), encoding="utf-8")
    slow_ms = int(os.environ.get("E2E_SLOW_MS", "900000"))
    backend = "real" if mode == "real" else "mock"

    # ---- phase D1: the real stack (one app, loopback only)
    real_server.configure(mode, out / "data_main", pins)
    srv = real_server.LocalServer(API_PORT, out / "logs" / "api_main.log")
    sampler = GpuSampler()
    srv.start()
    ka.reset_peak()
    sampler.start()
    main = run_e2e(out, "main", backend, picks, slow_ms)
    api = independent_api_checks(srv, pins, mode)
    (out / "api_backends_after_use.json").write_text(json.dumps(api, indent=1), encoding="utf-8")
    torch_gpu = ka.gpu_snapshot()
    smi = sampler.finish()
    srv.stop()
    ka.reset_singletons()
    gc.collect()
    if ka.torch_cuda():
        ka.torch_cuda().cuda.empty_cache()

    # ---- phase D2: the same app with models that cannot load; nothing may be substituted
    real_server.configure("unavailable", out / "data_unavailable")
    srv2 = real_server.LocalServer(API_PORT, out / "logs" / "api_unavailable.log")
    srv2.start()
    unavailable = run_e2e(out, "unavailable", "unavailable", picks, 120000)
    rep2 = srv2.get_json("/api/system/backends")
    srv2.stop()
    # the embedding model was asked to load and failed -> unavailable; nothing may be mock and nothing may report loaded
    by2 = {b["component"]: b for b in rep2["backends"]}
    unavailable_api_ok = (by2["embedding"]["kind"] == "unavailable"
                          and all(b["kind"] != "mock" and not b.get("model_loaded") for b in rep2["backends"]))

    env_after = environment_report()
    torch_guard.assert_unchanged(env_before["torch_guard_snapshot"], env_after["torch_guard_snapshot"])
    steps = lambda r: r.get("report", {}).get("results", [])  # noqa: E731
    parts = {
        "run_kind": "full_stack_browser" if mode == "real" else "orchestration_dry_run_with_mock_backends",
        "automated_checks": {
            "independent_api_checks": {k: api[k] for k in ("ok", "failures")},
            "browser_main": {"exit_code": main["exit_code"], "passed": main["report"].get("passed"), "failed": main["report"].get("failed"),
                             "skipped": main["report"].get("skipped"), "failed_steps": [r["name"] for r in steps(main) if not r["ok"]],
                             "skipped_steps": [{"name": r["name"], "why": r["detail"]} for r in steps(main) if r.get("skipped")],
                             "console_errors": main["report"].get("consoleErrors")},
            "browser_unavailable_config": {"exit_code": unavailable["exit_code"], "passed": unavailable["report"].get("passed"),
                                           "failed": unavailable["report"].get("failed"),
                                           "failed_steps": [r["name"] for r in steps(unavailable) if not r["ok"]],
                                           "api_embedding_unavailable_none_mock_none_loaded": unavailable_api_ok},
        },
        "browser_step_results": {"main": steps(main), "unavailable": steps(unavailable)},
        # A skipped step is NOT a pass. These flags say which end-to-end paths were actually exercised in the browser.
        "coverage": {
            "qa_citation_to_evidence_to_chunk_inspected": _ran(steps(main), "9 QA citation"),
            "agent_source_path_inspected": _ran(steps(main), "11 agent source path"),
            "backend_outage_restart_inspected": _ran(steps(main), "15c backend outage"),
            "extra_qa_prompts_run": [r["name"] for r in steps(main) if r["name"].startswith("8x.") and r["ok"]],
            "note": "false means the step was skipped or failed; the corresponding behaviour is NOT validated by this run",
        },
        "evaluation": {"split": "dev", "dev_gold_counts": picks["dev_counts"], "document": picks["doc_key"], "corpus_hash": picks["corpus_hash"],
                       "question_ids_used": picks["question_ids"], "nongold_smoke_prompt": SMOKE_PROMPT, "test_split_used": False},
        "environment_before": {k: v for k, v in env_before.items() if k != "pip_freeze"},
        "pip_freeze_lines": len(env_before["pip_freeze"]),
        "torch_unchanged_across_run": True,
        "gpu": {"torch_in_process": torch_gpu, "nvidia_smi_sampler": smi},
        "limitations": LIMITATIONS,
        "artifacts": {"screenshots": "screenshots/{main,unavailable}/", "logs": "logs/", "pip_freeze": "environment.json"},
    }
    results = ka.assemble_results(run_id=started, mode=mode, split="dev", revisions=pins,
                                  final_backends=api["backends"], parts=parts)
    (out / "fullstack_results.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    ok = (api["ok"] and main["exit_code"] == 0 and unavailable["exit_code"] == 0 and unavailable_api_ok)
    print(json.dumps({"api_ok": api["ok"], "browser_main_exit": main["exit_code"], "browser_unavailable_exit": unavailable["exit_code"],
                      "results": str(out / "fullstack_results.json")}, indent=1))
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=["preflight", "install", "run"])
    ap.add_argument("--out", required=True, help="output directory (outside the bundle)")
    ap.add_argument("--mode", choices=["real", "mock_dryrun"], default="real")
    ap.add_argument("--with-browser", action="store_true", help="install: try apt chromium if no browser exists")
    a = ap.parse_args(argv)
    out = Path(a.out).resolve()
    if ROOT in out.parents or out == ROOT:
        print("--out must be outside the bundle directory (the bundle must stay verifiable)", file=sys.stderr)
        return 2
    ka.setup_paths()
    if a.command == "preflight":
        return cmd_preflight(out, a.mode)
    if a.command == "install":
        return cmd_install(out, a.with_browser)
    return cmd_run(out, a.mode)


if __name__ == "__main__":
    sys.exit(main())
