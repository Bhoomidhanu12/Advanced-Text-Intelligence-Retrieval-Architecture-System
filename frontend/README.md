# Frontend (React + TypeScript + Vite)

Single-page UI for the document pipeline: upload and parse, chunk and index, search (BM25, dense,
hybrid, rerank), grounded QA and agentic QA, with the effective backend status always shown.
It talks to the FastAPI backend under `/api`.

## Run

```bash
npm ci
npm run dev      # http://127.0.0.1:5173, proxies /api to http://127.0.0.1:8000 (vite.config.ts)
```

## Checks

```bash
node_modules/.bin/tsc --noEmit        # production sources
npm run typecheck:test                # sources + tests
npm test                              # node --test, no browser and no extra test dependencies
```

The unit tests cover the pure logic (API client, decision logic, view models, stores) and
server-render the components. They do not click through a browser. A static render cannot prove
effects, focus or layout; those were checked separately in a real browser.

## Where the API lives

By default every request is a relative `/api/...` URL, so the page and the API must share an origin.
In development Vite's proxy does that. In production put a reverse proxy in front of both:

```
location /        { root /srv/frontend/dist; try_files $uri /index.html; }
location /api/    { proxy_pass http://127.0.0.1:8000; }
```

To call an API on a different origin, set `VITE_API_BASE` when building:

```bash
VITE_API_BASE=https://api.example.org npm run build
```

- It must be an `http(s)://` URL or an absolute path such as `/backend`. A malformed value is
  ignored and the default relative `/api` is used.
- A cross-origin API must allow the page's origin. The backend's `CORS_ORIGINS` setting (default:
  `http://127.0.0.1:5173` and `http://localhost:5173`) has to list it.
- The backend has no authentication. Keep it on localhost or behind your own access control.

## Honesty rules the UI follows

- Mock backends are labelled MOCK and are never presented as model output. Mock dense vectors have no
  semantics.
- "Real" means configured, not loaded or validated.
- "Recorded" pipeline stages mean metadata plus an artifact file exist, not that they are fresh.
- Destructive actions (re-parse, forced re-chunk, delete) ask for confirmation and say what is reset.

## Known limits

- `vite build` and `npm run dev` fail on a Windows host whose Application Control policy blocks
  Rollup's native binary (`ERR_DLOPEN_FAILED`). The unit tests and an esbuild-bundled browser run
  still work there; a Vite production build has not been verified on such a host.
- Parse, chunk and dense requests are synchronous with no progress reporting; the UI only shows a
  busy state.
