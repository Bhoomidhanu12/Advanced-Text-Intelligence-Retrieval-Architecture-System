# Operations runbook

## Checks

| Endpoint | Meaning |
|---|---|
| `GET /api/health` | The process is up. Use for restarts |
| `GET /api/ready` | 200 if the data directory is writable, storage is reachable and no model is unavailable; otherwise 503 with the failing check |
| `GET /api/system/backends` | Each model: real or mock, loaded or not, failures |

"Ready" means the model libraries are installed. It does **not** mean the weights are downloaded or fit in memory; `state: not_loaded` shows they are untested until the first question.

## Logs

One line per request with method, path, status, duration and request id (also in the `X-Request-ID` response header). `LOG_FORMAT=json` gives one JSON object per line. Search by the request id a user reports.

## Symptoms

| Symptom | Likely cause and action |
|---|---|
| 400 `host_not_allowed` | Add the host name to `ALLOWED_HOSTS` |
| 403 `origin_not_allowed` | The UI is served from another origin: add it to `CORS_ORIGINS` |
| 429 | nginx rate limit on questions; wait |
| Backend exits at start with `Application startup failed` | A selected database is unreachable after retries; check it, then start again |
| Backend restarts during a question | Out of memory; raise `BACKEND_MEM_LIMIT` or free memory |
| 503 `llm_load_failed` | Weights missing with `HF_HUB_OFFLINE=1`, or not enough memory or disk |
| 409 `..._index_unavailable` | Prepare the document again |

## Restart and shutdown

On shutdown the backend waits `SHUTDOWN_GRACE_SECONDS` for running questions. Longer ones are lost and must be asked again; CPU answers often take longer than 20 s. Restart when idle.

No metrics, alerting or log retention is configured.
