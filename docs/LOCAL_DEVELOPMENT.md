# Local development

Needs Python 3.12 and Node 24.

```bash
cd backend
python -m venv .venv
.venv/Scripts/activate            # Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

```bash
cd frontend
npm ci
npm run dev                       # http://127.0.0.1:5173, proxies /api to port 8000
```

`requirements-dev.txt` has no model libraries. For real models install `requirements-gpu.txt` (see `ENVIRONMENT.md`), or set `EMBEDDING_BACKEND=mock`, `RERANKER_BACKEND=mock`, `LLM_BACKEND=mock` to work on the application itself. Mock output is not model output.

## Tests

| Command | Folder | Models |
|---|---|---|
| `python -m pytest -q` | `backend` | Mock. Integration tests that need real models skip when unavailable |
| `npm test` | `frontend` | None |
| `npm run typecheck:test`, `npm run build` | `frontend` | None |
| `node e2e/workspace-e2e.mjs` | `frontend` | Mock, real browser, free port |
| `node e2e/run-e2e.mjs` | `frontend` | Mock, real browser, needs port 8000 free. Steps 4 and 5 currently fail: they expect a manual Parse button, but uploads are now prepared automatically |

Optional PostgreSQL and Qdrant: `docker compose up -d` (ports bound to 127.0.0.1) and `pip install -r backend/requirements-storage.txt`.
