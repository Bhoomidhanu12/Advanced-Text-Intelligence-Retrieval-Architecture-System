# Phase 2 full-stack bundle: real models, the project's own FastAPI app, the real React UI

Status: **prepared, not yet run on a GPU.** Nothing in this bundle shows real-model or browser validation until a
committed Kaggle run has been retrieved and verified. Not a benchmark, not human evaluation, not STAIR.

## What it adds to the backend bundle
`frontend/` (source, unit tests, lockfile, Vite config, the browser harness `frontend/e2e/run-e2e.mjs`) and
`phase2/{real_server,torch_guard,fullstack_run,fullstack_cells}.py`. The launcher serves the project's one app
(`app.main.create_app`) with uvicorn on **127.0.0.1 only** and adds no routes. Vite is started with `--host 127.0.0.1`
and proxies `/api` to the same loopback port. No tunnel, no public exposure, no authentication layer is added.

## Order of work on Kaggle (GPU T4, Internet on; use Save & Run All)
1. `python phase2/verify_bundle.py --expect-commit <sha>` (offline).
2. `python phase2/fullstack_run.py preflight --out <dir>`: read-only. Reports Node, a browser, CUDA torch and a pip
   dry run with the installed torch pinned. **Nothing is installed by this step.** If it blocks, decide deliberately.
3. `python phase2/fullstack_run.py install --out <dir>`: pip with `-c constraints` that pins the runtime's CUDA torch,
   then `npm ci --ignore-scripts`. Exit status 3 means torch/CUDA changed and the run must stop.
   `--with-browser` tries `apt-get install chromium` only if no browser exists.
4. Phase C (backend): the existing `phase2/integration_cells.py` through the project's app with real models.
5. Phase D: `python phase2/fullstack_run.py run --out <dir>`: real stack and real browser, then the same app with
   unloadable model ids to check the unavailable states.

## What the run records
Source commit and tree (from `MANIFEST.json`), bundle hashes, Python/Node/browser versions, `pip freeze`, torch/CUDA
snapshots before and after, model revisions (pinned in `phase2/pinned_revisions.json`; checked against the API),
GPU name and peak memory (torch counter in the serving process plus an `nvidia-smi` sampler), the independent API
checks, every browser step (passed, failed, skipped with the reason), screenshots, API logs, the dev split counts
and the corpus hash. The test split is not used.

## Limits stated up front
The dev split has one unanswerable question; a separate non-gold smoke prompt adds UI coverage only. Checks are about
wiring, labels, states and stated invariants, not semantic correctness. The backend outage/restart step is not run
against the shared model process. `requirements-kaggle.txt` pins are unproven on Kaggle's Python 3.13 beyond a
resolver dry run.
