# M8 — Evidence Extraction and Citation Construction

Status: implemented (engineering). Decisions are **provisional**. OPEN-UQ / CONF remain open.

## Architecture

```
Query
  → hybrid | rerank (existing pipelines)
  → Evidence extraction (full-chunk)
  → Validation against stored chunks/docs
  → Citation construction (valid / valid_with_warnings only)
  → Persist under data/evidence/
```

M8 does **not** generate natural-language answers.

## Schemas

### EvidenceRecord
`evidence_id`, `document_id`, `chunk_id`, `node_id`, `section_title`, `section_path`, `source_text` (exact), pages/labels, offsets, `text_hash`, retrieval/rerank scores & ranks, `validation_status`, `warnings`, `stale`.

### CitationRecord
`citation_id`, `evidence_id`, document/chunk refs, section fields, pages, offsets, `display_label`, `validation_status`.

### Validation status
- `valid`
- `valid_with_warnings`
- `invalid`
- `stale` (after reparse/rechunk)

Invalid evidence is never given a verified citation.

## Stable IDs

```
evidence_id = sha256("evidence_v1|{document_id}|{chunk_id}|{start}|{end}|{text_hash}")[:20]
citation_id = sha256("citation_v1|{evidence_id}")[:20]
```

Re-extraction with identical boundaries reuses the same IDs (idempotent upsert).

## Extraction

- Mode: `chunk` (full hit text preserved exactly).
- Sentence mode not enabled: uncertain boundaries must not fabricate offsets.
- Deduplicate by document+chunk+offsets+hash.
- Multi-page `physical_page_indices` preserved; printed labels never invented.

## Validation rules

Hard failures → `invalid`: missing document/chunk, text≠stored chunk, hash mismatch, empty text, bad/unordered offsets, page index out of range.

Warnings → `valid_with_warnings`: missing section/offsets/labels, node not in parse, etc.

## Citation labels

Grounded only in stored metadata, e.g.:

`Thesis.pdf — Chapter 2 / Section 2.1 — pp. 14–15`

- Prefer printed `page_labels` when present.
- Else mark `physical p./pp.` from indices.
- Never invent page numbers or section titles.

## APIs

### `POST /api/evidence/extract`

```json
{
  "query": "How does the author explain the central argument?",
  "document_ids": ["…"],
  "retrieval_mode": "hybrid",
  "candidate_top_k": 20,
  "evidence_top_k": 10,
  "extraction_mode": "chunk"
}
```

Also: `GET /api/evidence/{id}`, `GET /api/documents/{id}/evidence`, `GET /api/evidence/{id}/citation`.

## Persistence / invalidation

| Event | Behavior |
|-------|----------|
| Extract | Upsert evidence (+ citations when allowed) under `data/evidence/` |
| Reparse / rechunk | Mark document evidence & citations `stale` |
| Document delete | Delete evidence/citation files + index |
| Restart | Reload from filesystem |

## Evaluation focus (M8)

Traceability & integrity — not semantic answer sufficiency:

- Extraction success / validation status distribution (from extract response counts)
- Citation construction rate = valid + valid_with_warnings
- Duplicate suppression via stable IDs
- Synthetic fixtures in tests; not labelled QA relevance

## Limitations

- Full-chunk only.
- No LLM citation selection or entailment.
- Stale evidence still readable by ID for audit; citations blocked.
- Printed labels often null on synthetic PDFs.
