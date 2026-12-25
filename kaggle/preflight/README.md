# CPU-only Kaggle preflight for the Phase 2 full-stack run

Status: **prepared and rehearsed locally; not yet run on Kaggle.** It validates nothing about models, answers or the UI.
It answers: *can the exact committed full-stack bundle run in this Kaggle runtime without touching its CUDA torch?*

It installs nothing, loads and downloads no model, starts no server or browser, and runs no GPU work. The only
network use is reachability and metadata: PyPI and npm HEAD requests, one small JSON per pinned model revision
(no weights), and the wheel metadata pip fetches during its **dry run** (`--no-cache-dir`).

## The artifact it must see (committed, independently verified)
| | |
|---|---|
| ZIP | `phase2_fullstack_eb77152ca7c5.zip` |
| ZIP SHA-256 | `1aa54c55a2f65b387ad04b604de48e5c0d0e200692069f7aae45d0a70e1579bc` |
| Source commit | `eb77152ca7c5eb9dcc62afcbaeba1df3997bb4af` (tree `71dfd6a379eb3a94a860aa3968c91dd6a7ffbdbf`) |
| Files | 262 listed + `MANIFEST.json` + `MANIFEST.sha256` |

## Manual steps on Kaggle (you perform these; nothing here uploads anything)
1. Upload the ZIP (only that file; check its SHA-256 first with `sha256sum`/`Get-FileHash`) as a **private** dataset.
2. New notebook, **Accelerator = None (CPU)**, **Internet = On**, add the dataset.
3. Import `phase2_fullstack_preflight.ipynb` (or paste cell 2's source). Use **Save & Run All** so the output is kept.

## Notebook cells
| Cell | Content | Expected output |
|---|---|---|
| 0 (markdown) | scope and rules | none |
| 1 | `EXPECTED_ZIP_SHA256`, `EXPECTED_COMMIT`, `OUT=/kaggle/working/preflight` (do not edit) | none |
| 2 | the whole preflight script (standard library only); defines functions, runs nothing | none |
| 3 | `rc = main([... "--out", OUT])` (add `"--expect-gpu"` only in a GPU session) | one line per check, `OVERALL: ...`, `exit status: 0/1/2` |
| 4 | prints every non-PASS check with its detail | empty if everything passed |

Command-line equivalent (any Python 3.10+): `python phase2_fullstack_preflight.py --expected-sha256 <sha> --expected-commit <sha> [--zip PATH] [--out DIR] [--expect-gpu] [--local-test]`.
Exit status: 0 PASS, 1 BLOCKED, 2 FAIL.

## Checks, expected result on a Kaggle CPU session, and what a non-PASS means
| id | Expected | If not PASS |
|---|---|---|
| runtime | PASS | BLOCKED: not a Kaggle notebook |
| python | PASS on 3.13 (or 3.12; the pins were tested on 3.12 and dry-run resolved for 3.13) | BLOCKED: other versions are untested |
| pip | PASS (pip >= 22.2 for `--report`) | BLOCKED |
| node | unknown until run; needs >= 18 | BLOCKED: **your decision** how to provide Node (do not install blindly) |
| npm | follows node | BLOCKED |
| browser | unknown until run | BLOCKED: **your decision**: apt chromium (may be a snap stub on Ubuntu), a Chrome `.deb`, or another route |
| torch_cuda | PASS: CUDA-build torch present, "no GPU attached" noted | BLOCKED: torch missing, CPU-only build, or not importable |
| accelerator | PASS: "no GPU attached (expected)" | with `--expect-gpu`, BLOCKED if no GPU |
| resources | PASS (>= 10 GiB free, >= 8 GiB RAM) | BLOCKED |
| ports | PASS: 127.0.0.1:8000 and :5175 free | BLOCKED |
| zip_sha256 | PASS | **FAIL**: wrong or modified file; do not use it |
| zip_integrity | PASS | **FAIL**: corrupt or unsafe member names |
| bundle_manifest | PASS: 262 files, commit `eb77152ca7c5` | **FAIL**: manifest, commit or profile mismatch |
| pinned_revisions | PASS | **FAIL**: pins differ from the expected models |
| network | PASS: PyPI, npm, three model revisions resolved | BLOCKED: Internet off or blocked |
| pip_dry_run | PASS: resolves and torch/NVIDIA/triton untouched | **BLOCKED** if pip would add or replace any torch/NVIDIA/CUDA/triton package, or the pins do not resolve (pins are never loosened) |
| npm_dry_run | PASS (68 packages planned, `node_modules` not created) | BLOCKED; FAIL if `node_modules` appears |
| no_side_effects | PASS: installed packages, torch set and `node_modules` unchanged | **FAIL**: the preflight changed the environment |

Read the `pip_dry_run` evidence even on PASS: `would_change` lists non-guarded packages (for example numpy or pydantic)
that the real install would replace. That is not a blocker by your rule, but it is a decision to make before installing.
A BLOCKED result is "decide something", a FAIL is "do not proceed".

## Output files in `/kaggle/working/preflight/`
`preflight_report.json` (schema `phase2_fullstack_preflight_v1`: per-check `status`, `detail`, `evidence`, `seconds`, plus
`overall`, `counts`, `facts`), `constraints-guard.txt`, `pip_dry_run_report.json`, `pip_dry_run.log`, `npm_ci_dry_run.log`,
and `extracted/phase2_fullstack/` (scratch; a GPU run extracts its own copy).

## Local rehearsal against the committed ZIP (what was observed)
On a Windows machine with Python 3.12, Node 24, Chrome and **no torch**: 16 PASS, 2 BLOCKED (`torch_cuda`: no torch;
`pip_dry_run`: pip would add torch 2.16.0), 0 FAIL, exit 1. With a wrong SHA-256: FAIL, later checks "not evaluated", exit 2.
With a wrong expected commit: FAIL at `bundle_manifest`. With a simulated installed `torch 2.11.0+cu130` pinned by the
constraint: `pip_dry_run` PASS with the guarded set untouched. These rehearsals describe this tool, not Kaggle.

## What it does not prove
No model, GPU, server, browser or answer was exercised. Resolver success is not compatibility with Kaggle's preinstalled
packages beyond what the dry run reports. A PASS lets the manual run start; it validates nothing else.
