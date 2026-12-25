# Production readiness report: refactoring phase 1

## Verdict

**Not production ready.** The application is better guarded and easier to deploy, but it has no authentication and the container images have never been built. Suitable use today: one trusted user on their own machine.

Baseline findings are in [PRODUCTION_READINESS_AUDIT.md](PRODUCTION_READINESS_AUDIT.md).

## 1. Baseline Git state

Branch `main`, HEAD `d6c7292`, 80 changed or untracked files from earlier work (answer-reliability remediation and the semantic verification benchmark). All of it was preserved; no earlier change was reverted.

## 2. Files changed by this phase

| Area | Changed | Added |
|---|---|---|
| Backend | `main.py`, `config.py`, `errors.py`, `logging_config.py`, route files in `api/`, `services/validation.py`, `services/llm.py` (log lines only) | `middleware.py`, `api/dependencies.py`, `services/readiness.py`, `tests/test_production_hardening.py` |
| Frontend | `api.ts`, `App.tsx` | `src/api/` (8 files) |
| Deployment | `docker-compose.yml`, `.env.example`, `.gitignore` | 2 Dockerfiles, 2 `.dockerignore`, `nginx.conf`, `docker-compose.prod.yml`, `.env.production.example` |
| Documentation | `README.md` | 9 files in `docs/` |

Nothing was deleted. The only code moved is the frontend API client: `api.ts` now re-exports the same 125 names from `src/api/`, and its code lines were compared as identical before and after.

## 3. Architecture

- API client split by domain (1534 lines into 8 files of at most about 300).
- Service wiring centralised in `api/dependencies.py`.
- Ordered shutdown: wait for running questions, close storage clients.

Not done: index logic still in two route files; `orchestrator.py` still large; function-local import cycles remain; no repository interface was added beyond the existing storage adapters. The backend directory layout was already sound and was not rearranged.

## 4. Security

- Cross-site writes refused (was reproduced: 201, now 403).
- Unknown `Host` refused (was 200, now 400).
- Oversized bodies refused from `Content-Length`.
- Model replies no longer logged above `DEBUG`.
- API docs can be disabled; off in the production Compose file.
- Database ports bound to 127.0.0.1 in development, unpublished in production.
- Rate limit on generation endpoints in nginx (**not tested**).

## 5. Storage

No storage logic or default changed. Selection isolation was checked and now has tests on four search routes. Added a startup retry for PostgreSQL and Qdrant, and documented which store is authoritative. Not added: a migration framework, transactions across stores, ownership.

## 6. Deployment and operations

Non-root images, one worker, health checks, persistent volumes, configurable model cache, no weights in images, pinned model revisions, request ids, JSON logs, `/api/ready`, per-file upload status in the UI. There is no byte-level upload progress.

## 7 to 10. Test and build results

| Check | Before | After |
|---|---|---|
| Backend tests, mock models | 483 passed, 7 skipped, 1 expected failure | 503 passed (483 + 20 new), 7 skipped, 1 expected failure |
| Semantic benchmark tests | 22 passed | 22 passed |
| Frontend unit tests | 278 passed | 278 passed |
| Type checks, production build | Clean | Clean |
| Browser: `workspace-e2e` | | All steps passed |
| Browser: `run-e2e` | 25 of 27 | 25 of 27 |
| Backend boot with production settings | | Ready 200, docs 404, guards active, JSON logs |
| Boot with unreachable PostgreSQL | | Retried, then exited; password not in the log |
| `docker compose config` | | Both files valid |
| Docker image build and run | | **Not run**: the Docker daemon was not running |
| Real-model inference | | **Not run** in this phase |
| PostgreSQL and Qdrant servers | | **Not run** |
| nginx configuration | | **Not validated** |
| Backup and restore commands | | **Not run** |

## 11. Regressions

None found by the checks above. The two `run-e2e` failures (steps 4 and 5) happen identically on a copy of the pre-task code: the test expects a manual Parse button, and uploads are now prepared automatically. The test was not changed.

Behaviour that is intentionally different:

- Requests with a foreign `Origin` or unknown `Host` are refused. A deployment under its own host name must set `ALLOWED_HOSTS`.
- Text log lines now include a request id.
- Development database ports no longer listen on other network interfaces (applies when the containers are recreated).

## 12. Remaining security blockers

1. No authentication, authorization or document ownership. A proposal is in [SECURITY.md](SECURITY.md).
2. PDF parsing is not sandboxed.
3. No application-level rate or concurrency limit.
4. Python dependencies not scanned; 2 issues in frontend development tools.

## 13. Remaining deployment blockers

1. Images never built or run; real models never run in a container.
2. Memory need under load not measured in a container.
3. No transitive dependency lock; image tags not pinned by digest.
4. No TLS, metrics, alerting or tested backup.
5. Single process only; indexes reloaded per request.
6. Answer quality: the strict policy still withholds many correct statements, and no semantic verifier has passed the benchmark.

## 14 to 16. Protections

- `experiments/`, `evaluation/` and `track_a/` hash the same as at the start of this phase (476 files, including the three validation folders).
- Answer verification is unchanged: `claim_support.py`, `formula_check.py`, `qa_validate.py`, `answer_compose.py`, `answer_generation.py` and `qa_service.py` hash the same.
- Model ids, retrieval algorithms, evidence limits and storage defaults are unchanged. The production Compose file pins the model revisions already recorded in `.env.example`.
- No commit, push, stash or history change. Nothing is staged.

## Suggested next steps

1. Build and run the images, then work through "Before first real use" in the deployment guide.
2. Decide on authentication.
3. Update `run-e2e` steps 4 and 5 to the automatic preparation flow.
