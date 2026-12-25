# Security

## The blocker: no authentication

There are no accounts, sessions, tokens or document ownership. Anyone who can reach the API can read, delete and query every document and conversation. **Do not expose STAIR to a network you do not fully trust.** The settings named `*_allow_*` or `QDRANT_API_KEY` are not application authentication.

## What is in place

| Threat | Protection |
|---|---|
| Another website writing to your local instance | Unsafe methods with a foreign `Origin` get 403 |
| DNS rebinding | Unknown `Host` headers get 400 (`ALLOWED_HOSTS`) |
| Oversized uploads | Refused from `Content-Length`; nginx caps the body; the app counts while reading |
| Malicious file names, path traversal | Stored under generated ids; ids validated |
| Fake or broken PDFs | Magic bytes, parser open, encryption and page-count checks |
| Model abuse | nginx limits the three generation endpoints to 12 per minute per address, burst 4 |
| Leaking internals | Paths and token patterns redacted; unexpected errors return only a request id |
| Document text in logs | Model replies logged only at `DEBUG` |
| Database exposure | Development ports bound to 127.0.0.1; production databases not published |
| Container privileges | Both images run as non-root users |

The host and origin checks protect a browser user. They do not stop a direct client.

## Open risks

- PDF parsing (PyMuPDF) runs inside the API process without a sandbox.
- The rate limit exists only behind the provided nginx. The application has no concurrency limit.
- A request without `Content-Length` sent straight to uvicorn is bounded only after it has been spooled.
- API responses include `raw_output`, the unverified model reply, in generation diagnostics. It is there for traceability; do not show it as an answer.
- Uploaded documents can contain instructions aimed at the model. The quotation-based check limits what reaches the screen but is not a guarantee.
- Data is not encrypted at rest.
- `npm audit` reports 2 issues in development tools (Vite/esbuild dev server). The production bundle is static files and has 0. The fix is a major Vite upgrade, not done here.
- No Python dependency vulnerability scan has been run.

## Proposed authentication (not implemented)

Needs your decision, because it changes the API contract.

1. **Smallest step, single user:** HTTP basic auth or an OIDC proxy (for example oauth2-proxy) in front of nginx, with TLS. No application change. Everyone who signs in sees everything.
2. **Multi-user:** validate an OIDC token in a FastAPI dependency on every router; add `owner_id` to documents and conversations; filter every store and retrieval path by it; migrate existing records to a first owner; add cross-user tests for each route. PostgreSQL should be the metadata store for this.

Do option 2 before giving more than one person access.
