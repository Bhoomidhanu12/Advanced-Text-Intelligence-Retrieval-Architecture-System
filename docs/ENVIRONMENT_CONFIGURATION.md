# Environment configuration

The backend reads environment variables and `backend/.env`. Every setting, with its default, is in [`.env.example`](../.env.example); the definitions are in `backend/app/config.py`. Dependency profiles and platform notes are in [ENVIRONMENT.md](ENVIRONMENT.md).

## Settings that matter for deployment

| Variable | Default | Notes |
|---|---|---|
| `APP_ENV` | `development` | `production` forbids mock models |
| `ALLOWED_HOSTS` | localhost, 127.0.0.1, ::1, testserver | JSON list. Add your host name or requests get 400. `*` disables the check |
| `CORS_ORIGINS` | local ports 5173 and 5174 | Only needed when the UI is served from another origin |
| `API_DOCS_ENABLED` | `true` | Set `false` in production |
| `LOG_FORMAT`, `LOG_LEVEL` | `text`, `INFO` | `DEBUG` logs model replies, which quote documents |
| `DATA_DIR` | `backend/data` | All documents, indexes and conversations |
| `HF_HOME` | user cache | Model cache directory (`/models` in the container) |
| `HF_HUB_OFFLINE` | unset | `1` forbids model downloads |
| `*_MODEL_REVISION` | unset | Pin for reproducibility. The production Compose file pins all three |
| `MAX_UPLOAD_BYTES`, `MAX_PDF_PAGES` | 50 MiB, 500 | Keep `client_max_body_size` in `frontend/nginx.conf` in step |
| `STORAGE_STARTUP_RETRIES` | 5 | 2 s apart |
| `SHUTDOWN_GRACE_SECONDS` | 20 | Wait for running questions |
| `DOCUMENT_METADATA_BACKEND`, `VECTOR_STORE_BACKEND` | `filesystem`, `numpy` | See [STORAGE_AND_BACKUP.md](STORAGE_AND_BACKUP.md) |

`APP_HOST` and `APP_PORT` do not change where uvicorn listens; use its `--host` and `--port`.

Secrets (`DATABASE_URL`, `QDRANT_API_KEY`) belong in `.env` or `.env.production`, both ignored by Git.

Production Compose variables are listed in [`.env.production.example`](../.env.production.example).
