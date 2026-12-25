#!/usr/bin/env python3
"""CPU-only preflight for the Phase 2 full-stack Kaggle run. Standard library only. Installs nothing.

It answers one question before any GPU session is spent: *can the exact committed full-stack bundle run here,
without touching Kaggle's CUDA torch?* It does not load a model, does not download weights, does not install a
package, does not start a server or a browser, and does not execute GPU work.

Per check the status is one of:
  PASS     the requirement is met (with the evidence recorded)
  BLOCKED  the environment cannot proceed as is; a person must decide (install Node? enable Internet? ...)
  FAIL     an integrity or safety problem, or the check itself broke (hash mismatch, tampering, side effects)
Overall = FAIL if any FAIL, else BLOCKED if any BLOCKED, else PASS. Exit status: 0 PASS, 1 BLOCKED, 2 FAIL.

What it does touch: it reads the ZIP, extracts it into ``<out>/extracted`` (never under /kaggle/input), runs the
bundle's own offline verifier, and runs ``pip install --dry-run`` and ``npm ci --dry-run`` (resolver/planner only;
pip may fetch wheel metadata over the network). A final check proves that the set of installed packages, the torch
snapshot and the absence of ``node_modules`` are unchanged.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata as md
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Callable

SCHEMA = "phase2_fullstack_preflight_v1"
BUNDLE_DIRNAME = "phase2_fullstack"
GUARDED_PREFIXES = ("torch", "nvidia-", "triton")
ACCEPTED_PYTHON = ((3, 13), (3, 12))  # 3.13 is what Kaggle ran on 2026-12-18; 3.12 is where the pins were tested
MIN_NODE_MAJOR = 18
MIN_FREE_GIB = 10.0
MIN_RAM_GIB = 8.0
PORTS = (8000, 5175)
MODELS = {  # must equal phase2/pinned_revisions.json inside the bundle (cross-checked at run time)
    "embedding": "sentence-transformers/all-MiniLM-L6-v2",
    "reranker": "cross-encoder/ms-marco-MiniLM-L-6-v2",
    "llm": "Qwen/Qwen2.5-1.5B-Instruct",
}
BROWSERS = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge"]
BROWSER_PATHS = ["/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser",
                 "C:/Program Files/Google/Chrome/Application/chrome.exe",
                 "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"]


# ------------------------------------------------------------------------------------------ pure helpers
def overall_status(statuses: list[str]) -> str:
    return "FAIL" if "FAIL" in statuses else "BLOCKED" if "BLOCKED" in statuses else "PASS"


def exit_code(status: str) -> int:
    return {"PASS": 0, "BLOCKED": 1, "FAIL": 2}[status]


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def installed_distributions() -> dict[str, str]:
    out: dict[str, str] = {}
    for d in md.distributions():
        n = d.metadata["Name"]
        if n:
            out[norm(n)] = d.version
    return out


def guarded_installed(dists: dict[str, str]) -> dict[str, str]:
    return {n: v for n, v in sorted(dists.items()) if n.startswith(GUARDED_PREFIXES)}


def constraint_text(guarded: dict[str, str]) -> str:
    lines = ["# pins the runtime's own torch/CUDA distributions so the resolver cannot replace them"]
    lines += [f"{n}=={v}" for n, v in guarded.items()]
    return "\n".join(lines) + "\n"


def classify_pip_report(report: dict[str, Any], installed: dict[str, str]) -> dict[str, Any]:
    """What a pip dry run would do, split into guarded (blocking) and ordinary changes (informational)."""
    guarded, changed, added = [], [], []
    for item in report.get("install", []):
        meta = item.get("metadata", {})
        name, version = norm(str(meta.get("name", ""))), str(meta.get("version", ""))
        if name.startswith(GUARDED_PREFIXES):
            guarded.append(f"{name}=={version} (installed: {installed.get(name, 'none')})")
        elif name in installed and installed[name] != version:
            changed.append(f"{name}: {installed[name]} -> {version}")
        elif name not in installed:
            added.append(f"{name}=={version}")
    return {"guarded_touched": guarded, "would_change": sorted(changed), "would_add": sorted(added)}


def node_major(version_text: str | None) -> int | None:
    m = re.match(r"v?(\d+)\.", (version_text or "").strip())
    return int(m.group(1)) if m else None


def safe_zip_names(names: list[str]) -> list[str]:
    bad = []
    for n in names:
        p = PurePosixPath(n)
        if n.startswith("/") or ".." in p.parts or "\\" in n or not n.startswith(BUNDLE_DIRNAME + "/"):
            bad.append(n)
    return bad


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run(cmd: list[str], *, cwd: Path | None = None, timeout: int = 900, env: dict[str, str] | None = None) -> tuple[int, str]:
    exe = shutil.which(cmd[0]) or cmd[0]
    try:
        p = subprocess.run([exe, *cmd[1:]], cwd=str(cwd) if cwd else None, capture_output=True, text=True, timeout=timeout,
                           env=env, encoding="utf-8", errors="replace")
        return p.returncode, (p.stdout + p.stderr)
    except FileNotFoundError:
        return 127, f"{cmd[0]}: not found"
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {timeout}s"


def first_line(text: str) -> str:
    return text.strip().splitlines()[0] if text.strip() else ""


# ------------------------------------------------------------------------------------------ the checks
class Ctx:
    def __init__(self, a: argparse.Namespace):
        self.a = a
        self.out = Path(a.out).resolve()
        self.zip_path: Path | None = None
        self.bundle: Path | None = None
        self.installed_before = installed_distributions()
        self.guarded_before = guarded_installed(self.installed_before)
        self.facts: dict[str, Any] = {}


Result = tuple[str, str, dict[str, Any]]


def c_runtime(x: Ctx) -> Result:
    on_kaggle = Path("/kaggle/working").is_dir() and bool(os.environ.get("KAGGLE_KERNEL_RUN_TYPE") or os.environ.get("KAGGLE_URL_BASE"))
    ev = {"kaggle_working_exists": Path("/kaggle/working").is_dir(), "run_type": os.environ.get("KAGGLE_KERNEL_RUN_TYPE"),
          "platform": platform.platform(), "machine": platform.machine(), "cpu_count": os.cpu_count()}
    x.facts["runtime"] = ev
    if on_kaggle:
        return "PASS", "Kaggle runtime markers present", ev
    if x.a.local_test:
        return "PASS", "not Kaggle, accepted because --local-test was given (results do not describe Kaggle)", ev
    return "BLOCKED", "no Kaggle runtime markers; run this in a Kaggle notebook (or pass --local-test for a rehearsal)", ev


def c_python(x: Ctx) -> Result:
    v = sys.version_info[:2]
    ev = {"version": sys.version.split()[0], "executable": sys.executable}
    if v == (3, 13):
        return "PASS", "Python 3.13 (the version of the 2026-12-18 run)", ev
    if v in ACCEPTED_PYTHON:
        return "PASS", f"Python {v[0]}.{v[1]}: accepted because the pins were tested on 3.12 (3.13 only dry-run resolved)", ev
    return "BLOCKED", f"Python {v[0]}.{v[1]} is outside the tested/dry-run-resolved set {ACCEPTED_PYTHON}", ev


def c_pip(x: Ctx) -> Result:
    code, out = run([sys.executable, "-m", "pip", "--version"], timeout=60)
    ev = {"pip": first_line(out)}
    m = re.search(r"pip (\d+)\.(\d+)", out)
    if code != 0 or not m:
        return "BLOCKED", "pip is not usable", ev
    if (int(m.group(1)), int(m.group(2))) < (22, 2):
        return "BLOCKED", "pip < 22.2 has no --report; cannot analyse the dry run", ev
    return "PASS", ev["pip"], ev


def c_node(x: Ctx) -> Result:
    code, out = run(["node", "--version"], timeout=30)
    ev = {"node": first_line(out) if code == 0 else None}
    major = node_major(ev["node"])
    if major is None:
        return "BLOCKED", "Node.js not found (Vite 5 needs >= 18); decide how to provide it before installing anything", ev
    if major < MIN_NODE_MAJOR:
        return "BLOCKED", f"Node {ev['node']} is older than {MIN_NODE_MAJOR}", ev
    return "PASS", f"Node {ev['node']}", ev


def c_npm(x: Ctx) -> Result:
    code, out = run(["npm", "--version"], timeout=60)
    ev = {"npm": first_line(out) if code == 0 else None}
    if code != 0:
        return "BLOCKED", "npm not found", ev
    return "PASS", f"npm {ev['npm']}", ev


def c_browser(x: Ctx) -> Result:
    found = next((p for p in [os.environ.get("CHROME"), *[shutil.which(b) for b in BROWSERS], *BROWSER_PATHS] if p and Path(p).exists()), None)
    ev: dict[str, Any] = {"path": found, "apt_get": bool(shutil.which("apt-get"))}
    if not found:
        return "BLOCKED", "no Chrome/Chromium/Edge found; decide between apt chromium (may be a snap stub), a Chrome .deb, or another route", ev
    code, out = run([found, "--version"], timeout=30)
    ev["version"] = first_line(out) if code == 0 else None
    return "PASS", f"{ev['version'] or found}", ev


def c_torch(x: Ctx) -> Result:
    g = x.guarded_before
    ev: dict[str, Any] = {"guarded_distributions": g}
    code, out = run([sys.executable, "-c",
                     "import json,torch;print(json.dumps({'version':torch.__version__,'cuda_build':torch.version.cuda,"
                     "'cuda_available':bool(torch.cuda.is_available()),'device':(torch.cuda.get_device_name(0) if torch.cuda.is_available() else None)}))"],
                    timeout=300)
    if code == 0:
        ev["runtime"] = json.loads(out.strip().splitlines()[-1])
    else:
        ev["import_error"] = out.strip()[-300:]
    x.facts["torch"] = ev
    if "torch" not in g:
        return "BLOCKED", "torch is not installed here; the GPU run needs Kaggle's own CUDA torch (never install it from this flow)", ev
    rt = ev.get("runtime")
    if rt is None:
        return "BLOCKED", "torch is installed but cannot be imported", ev
    if not rt["cuda_build"]:
        return "BLOCKED", f"torch {rt['version']} is a CPU-only build; the GPU run needs a CUDA build", ev
    if x.a.expect_gpu and not rt["cuda_available"]:
        return "BLOCKED", "a GPU was expected but torch.cuda.is_available() is False (enable the T4 accelerator)", ev
    note = "" if rt["cuda_available"] else "; no GPU attached in this CPU session (expected): re-check in the GPU run"
    return "PASS", f"torch {rt['version']} (CUDA {rt['cuda_build']} build){note}", ev


def c_accelerator(x: Ctx) -> Result:
    code, out = run(["nvidia-smi", "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader"], timeout=30)
    ev = {"nvidia_smi": first_line(out) if code == 0 else None}
    if code == 0:
        return "PASS", f"GPU visible: {ev['nvidia_smi']}", ev
    if x.a.expect_gpu:
        return "BLOCKED", "no GPU visible (nvidia-smi failed) but --expect-gpu was given", ev
    return "PASS", "no GPU attached (expected for this CPU-only preflight)", ev


def c_resources(x: Ctx) -> Result:
    x.out.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(x.out).free / 2**30
    ram = None
    try:
        for ln in Path("/proc/meminfo").read_text().splitlines():
            if ln.startswith("MemTotal:"):
                ram = int(ln.split()[1]) / 2**20
    except OSError:
        pass
    ev = {"free_disk_gib": round(free, 1), "ram_gib": round(ram, 1) if ram else None}
    problems = []
    if free < MIN_FREE_GIB:
        problems.append(f"free disk {free:.1f} GiB < {MIN_FREE_GIB}")
    if ram is None and not x.a.local_test:
        problems.append("RAM not measurable")
    elif ram is not None and ram < MIN_RAM_GIB:
        problems.append(f"RAM {ram:.1f} GiB < {MIN_RAM_GIB}")
    return ("BLOCKED", "; ".join(problems), ev) if problems else ("PASS", f"disk {free:.0f} GiB free, RAM {ram or 'n/a'} GiB", ev)


def c_ports(x: Ctx) -> Result:
    busy = []
    for p in PORTS:
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", p))
            except OSError:
                busy.append(p)
    ev = {"loopback_ports_checked": list(PORTS), "busy": busy}
    return ("BLOCKED", f"loopback port(s) in use: {busy}", ev) if busy else ("PASS", f"127.0.0.1:{PORTS} are free", ev)


def find_zip(a: argparse.Namespace) -> Path | None:
    if a.zip:
        return Path(a.zip)
    for base in (Path("/kaggle/input"), Path.cwd()):
        if base.is_dir():
            hits = sorted(base.rglob("phase2_fullstack_*.zip"))
            if hits:
                return hits[-1]
    return None


def c_zip_sha(x: Ctx) -> Result:
    z = find_zip(x.a)
    ev: dict[str, Any] = {"expected_sha256": x.a.expected_sha256}
    if z is None or not z.is_file():
        return "BLOCKED", "phase2_fullstack_*.zip not found (attach the dataset or pass --zip)", ev
    got = sha256_file(z)
    ev.update(zip=str(z), bytes=z.stat().st_size, actual_sha256=got)
    x.zip_path = z
    if got != x.a.expected_sha256:
        x.zip_path = None
        return "FAIL", "ZIP SHA-256 does not match the committed artifact; do NOT use this file", ev
    return "PASS", f"{z.name} matches {got[:16]}...", ev


def c_zip_safe(x: Ctx) -> Result:
    if x.zip_path is None:
        return "BLOCKED", "not evaluated: ZIP not verified", {}
    with zipfile.ZipFile(x.zip_path) as zf:
        crc = zf.testzip()
        names = zf.namelist()
    bad = safe_zip_names(names)
    ev = {"members": len(names), "crc_first_bad": crc, "unsafe": bad[:5]}
    if crc is not None or bad:
        return "FAIL", "ZIP failed integrity or contains unsafe member names", ev
    return "PASS", f"{len(names)} members, CRC ok, all under {BUNDLE_DIRNAME}/", ev


def c_extract_verify(x: Ctx) -> Result:
    if x.zip_path is None:
        return "BLOCKED", "not evaluated: ZIP not verified", {}
    dest = x.out / "extracted"
    if dest.exists():
        shutil.rmtree(dest)  # only this tool's own scratch directory
    with zipfile.ZipFile(x.zip_path) as zf:
        zf.extractall(dest)
    x.bundle = dest / BUNDLE_DIRNAME
    code, out = run([sys.executable, "-I", str(x.bundle / "phase2" / "verify_bundle.py"), "--expect-commit", x.a.expected_commit], timeout=300)
    ev = {"bundle": str(x.bundle), "verifier_output": out.strip().splitlines()[-3:]}
    m = json.loads((x.bundle / "MANIFEST.json").read_text("utf-8"))
    ev.update(source_commit=m["source_commit"], source_tree=m["source_tree"], profile=m.get("profile"), files=m["file_count"])
    if code != 0 or m.get("profile") != "fullstack":
        return "FAIL", "bundle does not match its manifest, the expected commit, or is not the fullstack profile", ev
    return "PASS", f"{m['file_count']} files verified against commit {m['source_commit'][:12]}", ev


def c_pins_consistent(x: Ctx) -> Result:
    if x.bundle is None:
        return "BLOCKED", "not evaluated: bundle not extracted", {}
    pins = json.loads((x.bundle / "phase2" / "pinned_revisions.json").read_text("utf-8"))["models"]
    ev = {c: {"model_id": pins[c]["model_id"], "revision": pins[c]["revision"]} for c in MODELS}
    x.facts["pins"] = ev
    ok = all(pins[c]["model_id"] == MODELS[c] and re.fullmatch(r"[0-9a-f]{40}", pins[c]["revision"]) for c in MODELS)
    return ("PASS", "three models, 40-hex revisions", ev) if ok else ("FAIL", "pinned_revisions.json disagrees with the expected model ids", ev)


def http(url: str, method: str = "GET", timeout: int = 20) -> tuple[int, bytes]:
    req = urllib.request.Request(url, method=method, headers={"User-Agent": "phase2-preflight"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read(2_000_000) if method == "GET" else b""


def c_network(x: Ctx) -> Result:
    ev: dict[str, Any] = {}
    failures = []
    for label, url, method in (("pypi", "https://pypi.org/simple/pip/", "HEAD"), ("npm_registry", "https://registry.npmjs.org/vite", "HEAD")):
        try:
            ev[label] = http(url, method)[0]
        except (urllib.error.URLError, OSError) as exc:
            ev[label] = f"unreachable: {exc}"[:120]
            failures.append(label)
    pins = x.facts.get("pins")
    ev["model_revisions"] = {}
    for comp, p in (pins or {}).items():  # metadata JSON only: no weights are downloaded
        try:
            _, body = http(f"https://huggingface.co/api/models/{p['model_id']}/revision/{p['revision']}")
            sha = json.loads(body.decode("utf-8")).get("sha")
            ev["model_revisions"][comp] = "resolved" if sha == p["revision"] else f"MISMATCH {sha}"
            if sha != p["revision"]:
                failures.append(f"{comp} revision")
        except (urllib.error.URLError, OSError, ValueError) as exc:
            ev["model_revisions"][comp] = f"unreachable/invalid: {exc}"[:120]
            failures.append(f"{comp} revision")
    if not pins:
        failures.append("pins unavailable (bundle not extracted)")
    return ("BLOCKED", "cannot reach or confirm: " + ", ".join(failures) + " (is Internet enabled?)", ev) if failures else \
           ("PASS", "PyPI, npm registry and the three pinned model revisions are reachable (metadata only)", ev)


def c_pip_dry_run(x: Ctx) -> Result:
    if x.bundle is None:
        return "BLOCKED", "not evaluated: bundle not extracted", {}
    cons = x.out / "constraints-guard.txt"
    cons.write_text(constraint_text(x.guarded_before), encoding="utf-8")
    rep = x.out / "pip_dry_run_report.json"
    rep.unlink(missing_ok=True)
    env = {**os.environ, "PIP_DISABLE_PIP_VERSION_CHECK": "1", "PIP_NO_INPUT": "1"}
    code, log = run([sys.executable, "-m", "pip", "install", "--dry-run", "--no-cache-dir", "--report", str(rep),
                     "-r", str(x.bundle / "requirements-kaggle.txt"), "-c", str(cons)], cwd=x.bundle, timeout=1500, env=env)
    (x.out / "pip_dry_run.log").write_text(log, encoding="utf-8")
    ev: dict[str, Any] = {"constraint_file": str(cons), "constrained": x.guarded_before, "log_tail": log.strip()[-500:]}
    if code == 124:
        return "FAIL", "pip dry run timed out", ev
    if code != 0 or not rep.exists():
        return "BLOCKED", "the pinned requirements do not resolve here; pins are NOT to be loosened: see the log tail", ev
    cls = classify_pip_report(json.loads(rep.read_text("utf-8")), x.installed_before)
    ev.update(cls)
    x.facts["pip_would"] = cls
    if cls["guarded_touched"]:
        return "BLOCKED", "pip WOULD replace/add torch or NVIDIA/CUDA packages: " + "; ".join(cls["guarded_touched"]), ev
    return "PASS", (f"resolves; guarded set untouched; would add {len(cls['would_add'])} and change "
                    f"{len(cls['would_change'])} other package(s) (listed in evidence)"), ev


def c_npm_dry_run(x: Ctx) -> Result:
    if x.bundle is None:
        return "BLOCKED", "not evaluated: bundle not extracted", {}
    fe = x.bundle / "frontend"
    code, log = run(["npm", "ci", "--dry-run", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=fe, timeout=900)
    (x.out / "npm_ci_dry_run.log").write_text(log, encoding="utf-8")
    ev = {"log_tail": log.strip()[-400:], "node_modules_created": (fe / "node_modules").exists()}
    if ev["node_modules_created"]:
        return "FAIL", "npm ci --dry-run created node_modules (it must not)", ev
    if code != 0:
        return "BLOCKED", "npm cannot plan the locked install here", ev
    return "PASS", first_line(log.strip().splitlines()[-1] if log.strip() else ""), ev


def c_no_side_effects(x: Ctx) -> Result:
    after = installed_distributions()
    diff = {n: (x.installed_before.get(n), after.get(n)) for n in sorted(set(after) | set(x.installed_before))
            if x.installed_before.get(n) != after.get(n)}
    nm = (x.bundle / "frontend" / "node_modules").exists() if x.bundle else False
    ev = {"installed_before": len(x.installed_before), "installed_after": len(after), "changed": diff, "node_modules_exists": nm}
    if diff or nm or guarded_installed(after) != x.guarded_before:
        return "FAIL", "the preflight changed the environment (it must not)", ev
    return "PASS", f"{len(after)} installed distributions unchanged; torch/NVIDIA set unchanged; no node_modules", ev


CHECKS: list[tuple[str, str, Callable[[Ctx], Result]]] = [
    ("runtime", "Kaggle runtime", c_runtime),
    ("python", "Python version", c_python),
    ("pip", "pip with --report support", c_pip),
    ("node", "Node.js >= 18", c_node),
    ("npm", "npm", c_npm),
    ("browser", "Chrome / Chromium / Edge", c_browser),
    ("torch_cuda", "Existing torch + CUDA build", c_torch),
    ("accelerator", "Accelerator state", c_accelerator),
    ("resources", "Disk and RAM", c_resources),
    ("ports", "Loopback ports free", c_ports),
    ("zip_sha256", "Bundle ZIP SHA-256 equals the committed artifact", c_zip_sha),
    ("zip_integrity", "ZIP integrity and safe member names", c_zip_safe),
    ("bundle_manifest", "Extract + bundle manifest/commit verification (offline)", c_extract_verify),
    ("pinned_revisions", "Pinned model revisions present and consistent", c_pins_consistent),
    ("network", "Network: PyPI, npm registry, pinned model revisions (metadata)", c_network),
    ("pip_dry_run", "pip dry run: pins resolve and torch/NVIDIA untouched", c_pip_dry_run),
    ("npm_dry_run", "npm ci dry run from the lockfile", c_npm_dry_run),
    ("no_side_effects", "Nothing was installed or changed", c_no_side_effects),
]


def run_all(a: argparse.Namespace) -> dict[str, Any]:
    x = Ctx(a)
    x.out.mkdir(parents=True, exist_ok=True)
    results = []
    for cid, title, fn in CHECKS:
        t0 = time.time()
        try:
            status, detail, evidence = fn(x)
        except Exception as exc:  # noqa: BLE001 - a crashed check is a FAIL, never a silent pass
            status, detail, evidence = "FAIL", f"check crashed: {type(exc).__name__}: {str(exc)[:300]}", {}
        results.append({"id": cid, "title": title, "status": status, "detail": detail, "evidence": evidence,
                        "seconds": round(time.time() - t0, 2)})
    counts = {s: sum(r["status"] == s for r in results) for s in ("PASS", "BLOCKED", "FAIL")}
    return {
        "schema": SCHEMA,
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "scope": "CPU-only preflight: nothing installed, no model loaded or downloaded, no GPU work, no server or browser started.",
        "options": {"expect_gpu": a.expect_gpu, "local_test": a.local_test},
        "expected": {"zip_sha256": a.expected_sha256, "source_commit": a.expected_commit},
        "overall": overall_status([r["status"] for r in results]),
        "counts": counts,
        "checks": results,
        "facts": x.facts,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--expected-sha256", required=True, help="SHA-256 of the committed phase2_fullstack_<sha12>.zip")
    ap.add_argument("--expected-commit", required=True, help="40-hex source commit the bundle must name")
    ap.add_argument("--zip", default=None, help="ZIP path (default: search /kaggle/input then the current directory)")
    ap.add_argument("--out", default="/kaggle/working/preflight", help="where to write the report and extract the bundle")
    ap.add_argument("--expect-gpu", action="store_true", help="also require a visible, usable GPU (for a GPU session)")
    ap.add_argument("--local-test", action="store_true", help="rehearse outside Kaggle: the runtime check passes with a note")
    a = ap.parse_args(argv)
    if not re.fullmatch(r"[0-9a-f]{64}", a.expected_sha256) or not re.fullmatch(r"[0-9a-f]{40}", a.expected_commit):
        print("expected values must be a 64-hex SHA-256 and a 40-hex commit", file=sys.stderr)
        return 2
    report = run_all(a)
    out = Path(a.out).resolve()
    (out / "preflight_report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    width = max(len(c["id"]) for c in report["checks"])
    for c in report["checks"]:
        print(f"{c['status']:<8} {c['id']:<{width}}  {c['detail'][:150]}")
    print(f"\nOVERALL: {report['overall']}  {report['counts']}   report: {out / 'preflight_report.json'}")
    return exit_code(report["overall"])


if __name__ == "__main__" and "ipykernel" not in sys.modules:  # a notebook cell calls main([...]) itself
    sys.exit(main())
