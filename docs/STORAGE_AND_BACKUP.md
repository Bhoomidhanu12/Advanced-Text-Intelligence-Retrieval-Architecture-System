# Storage and backup

## What is authoritative

| Data | Default | With PostgreSQL / Qdrant |
|---|---|---|
| PDF files | `DATA_DIR/documents` | unchanged |
| Metadata, parse results, chunks | `DATA_DIR` JSON files | **PostgreSQL is read first**; files are a second copy (`STORAGE_DUAL_WRITE_FILESYSTEM`) |
| BM25 indexes | `DATA_DIR/bm25` | unchanged |
| Dense vectors | `DATA_DIR/dense` | **Qdrant serves search**; NumPy files are still written |
| Evidence, traces, conversations | `DATA_DIR` | unchanged |

`DATA_DIR` is therefore needed even with both databases.

## Behaviour

- Single files are written atomically. A group of files is not a transaction.
- Deleting a document removes indexes, evidence, traces, files and database rows in that order. If a database is down the request fails with 503; repeat the delete once it is back.
- Switching to a database copies existing records on start (`STORAGE_MIGRATE_ON_START`). This is a copy, not a schema migration framework; the PostgreSQL tables are created if missing and never altered.
- Registry files are last-writer-wins. Run one API process.

## Backup

Stop writes first, so files and databases agree.

```bash
docker compose -f docker-compose.prod.yml --env-file .env.production stop frontend backend
docker run --rm -v stair-prod_stair_data:/data:ro -v "$PWD/backups:/out" alpine tar czf /out/stair-data.tgz -C /data .
# durable profile only
docker compose -f docker-compose.prod.yml --env-file .env.production --profile durable exec -T postgres pg_dump -U stair stair > backups/stair.sql
docker compose -f docker-compose.prod.yml --env-file .env.production start
```

Qdrant can be rebuilt from `DATA_DIR/dense` by starting with an empty collection and `STORAGE_MIGRATE_ON_START=true`.

Restore into an **empty** volume with `tar xzf`, then `psql < backups/stair.sql`. Backups contain your documents; protect them accordingly.

**These commands have not been run or tested.** Rehearse a restore before relying on them.
