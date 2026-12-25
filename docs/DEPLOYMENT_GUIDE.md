# Deployment guide

**Status: not validated.** The Compose file parses and the backend was started locally with the production settings. The images have **not been built or run**. STAIR also has no authentication: deploy it only for a single trusted user ([SECURITY.md](SECURITY.md)).

## Host

CPU is enough; no GPU is assumed. The real profile needs about 6 GB of memory for the LLM alone (measured process peak with Qwen2.5-1.5B), so allow 10 GB or more. Disk: model cache of several GB, plus documents. On CPU an answer takes minutes.

## Start

```bash
cp .env.production.example .env.production
docker compose -f docker-compose.prod.yml --env-file .env.production up -d --build
```

Open `http://127.0.0.1:8080`. Only the frontend is published, on 127.0.0.1. For another host, keep that binding and use an SSH tunnel: `ssh -L 8080:127.0.0.1:8080 user@host`.

Images contain no model weights. The first question downloads the pinned models into the `stair_models` volume, so it needs network access and time. Afterwards set `HF_HUB_OFFLINE=1`.

`STAIR_BACKEND_PROFILE=base` builds a small image without model libraries. Upload and BM25 search work; anything needing a model reports it as unavailable, and `/api/ready` returns 503.

## PostgreSQL and Qdrant

Set the values shown in `.env.production.example`, then add `--profile durable` to the command. Neither database is published.

## Before first real use

1. Build both images and check `docker compose ... ps` shows them healthy.
2. Check `GET /api/ready` through the frontend.
3. Upload a PDF, ask a question, restart the stack, confirm the document and conversation remain.
4. Upload a file near the size limit and watch backend memory.
5. Take a backup and restore it ([STORAGE_AND_BACKUP.md](STORAGE_AND_BACKUP.md)).

## Limits

- Run one backend container with one worker.
- Python dependencies are pinned at the top level only; there is no lock for transitive packages, and image tags are not pinned by digest.
- No TLS is configured.
