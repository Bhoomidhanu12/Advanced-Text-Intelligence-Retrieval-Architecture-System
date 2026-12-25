# %% [markdown]
# # Phase 2 full stack: real models behind the project's own FastAPI app, driven through the real React UI
# One runtime, loopback only (127.0.0.1), no tunnel, no second app, no replacement adapters. Dev split only.
# Run the cells in order. **Integration validation, not a benchmark, not human evaluation, not STAIR.**
# Cells 3 and 5 must be run with the GPU accelerator on (T4) and Internet on. Use *Save & Run All* so that
# `/kaggle/working` is retrievable afterwards.

# %%
# Cell 1: locate the bundle and verify it against its manifest (offline; nothing is installed).
import os, subprocess, sys, zipfile
from pathlib import Path

BUNDLE = Path(os.environ.get("PHASE2_BUNDLE", "/kaggle/working/phase2_fullstack"))
OUT = Path(os.environ.get("PHASE2_FULLSTACK_OUT", "/kaggle/working/phase2_fullstack_results"))
if not BUNDLE.exists():
    zips = sorted(Path("/kaggle/input").rglob("phase2_fullstack_*.zip"))
    assert zips, "attach the phase2_fullstack_<sha12>.zip dataset"
    zipfile.ZipFile(zips[-1]).extractall(BUNDLE.parent)   # the zip's top folder is phase2_fullstack/
assert BUNDLE.is_dir(), f"{BUNDLE} missing after extraction"
EXPECT = os.environ.get("PHASE2_EXPECT_COMMIT", "")
args = ["--expect-commit", EXPECT] if EXPECT else []
assert subprocess.call([sys.executable, str(BUNDLE / "phase2" / "verify_bundle.py"), *args]) == 0, "bundle checksum mismatch"

# %%
# Cell 2: PREFLIGHT. Read-only: Node, a browser, CUDA torch, and what pip WOULD change (dry run, torch pinned).
# If this blocks, stop and decide deliberately; do not loosen pins and do not reinstall torch.
rc = subprocess.call([sys.executable, str(BUNDLE / "phase2" / "fullstack_run.py"), "preflight", "--out", str(OUT)])
print("preflight exit status:", rc, "(0 = nothing blocking)")

# %%
# Cell 3: INSTALL (only after a clean preflight). pip runs with a constraint that pins the installed CUDA torch;
# the run aborts with status 3 if torch/CUDA changed. `npm ci` uses the committed lockfile. Add "--with-browser"
# only if the preflight found no browser and you accept an apt install.
rc = subprocess.call([sys.executable, str(BUNDLE / "phase2" / "fullstack_run.py"), "install", "--out", str(OUT)])
assert rc == 0, f"install stopped with status {rc}; read {OUT}"

# %%
# Cell 4 (Phase C, backend only): the existing Phase 2B integration run through the project's app with real models.
# It writes its own phase2_results.json. Released afterwards so the next phase starts from a clean GPU.
import gc, runpy
os.environ["PHASE2_BUNDLE"] = str(BUNDLE)
runpy.run_path(str(BUNDLE / "phase2" / "integration_cells.py"), run_name="__main__")
from phase2 import kaggle_adapter as ka
ka.reset_singletons(); gc.collect()
try:
    import torch; torch.cuda.empty_cache()
except Exception:
    pass

# %%
# Cell 5 (Phase D): the real stack + real browser, then the unavailable-model configuration.
rc = subprocess.call([sys.executable, str(BUNDLE / "phase2" / "fullstack_run.py"), "run", "--out", str(OUT), "--mode", "real"])
print("full-stack run exit status:", rc, "(0 = every API check and browser step passed; see fullstack_results.json)")

# %%
# Cell 6: summary. Download /kaggle/working/phase2_fullstack_results and the Phase C output folder.
import json
r = json.loads((OUT / "fullstack_results.json").read_text())
print(json.dumps({k: r[k] for k in ("run_id", "phase2_mode", "real_backends_all", "bundle_provenance", "model_revisions")}, indent=1))
print(json.dumps(r["automated_checks"], indent=1)[:3000])
