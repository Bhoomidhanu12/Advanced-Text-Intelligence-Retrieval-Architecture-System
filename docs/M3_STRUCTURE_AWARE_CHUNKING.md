# M3 — Structure-Aware Chunking, Stable Identifiers & Provenance

Status: implemented (engineering). Design choices below are **provisional** unless stakeholder-approved. CONF-* and OPEN-UQ-* remain open.

## Data model

### Structure nodes (`StructureNode`)

| Field | Notes |
|-------|--------|
| `node_id` | Deterministic SHA256-based id scoped to `document_id` |
| `document_id` | Document identity (independent of chunk ids) |
| `parent_node_id` | Parent in hierarchy; `null` for roots |
| `title`, `level`, `node_type` | chapter / section / subsection / leaf_section |
| `start_physical_page_index` / `end_physical_page_index` | 0-based physical pages |
| `start_page_label` / `end_page_label` | Printed labels (metadata only; never replace indexes) |
| `source` | `native_bookmark` \| `inferred_heading` \| `page_unit` |
| `confidence` | high/medium/low when inferred or uncertain |
| `children` | Child `node_id` list |

### Chunks (`ChunkRecord`)

Every chunk carries: `chunk_id`, `document_id`, `node_id`, `parent_node_id`, `section_title`, `section_path`, `physical_page_indices`, `page_labels`, start/end physical indexes, `text`, `text_hash`, `chunk_index`, `source_start_offset`, `source_end_offset`, `chunking_strategy`, `chunking_config_version`, `offsets_coordinate_system`.

Storage artifacts (filesystem, provisional OPEN-UQ-01):

- `data/documents/{document_id}/parse.json`
- `data/documents/{document_id}/chunks.json`

No vector DB or relational DB introduced in M3.

## Hierarchy strategy

Reconciliation (provisional):

1. **Native PDF bookmarks present** → primary hierarchy; `hierarchy_strategy=native_bookmarks`; confidence `high`.
2. Inferred headings are computed for **diagnostics only** and **not merged** into the native tree (avoids silently discarding/overwriting conflicts).
3. **No native TOC** → inferred headings; `inferred_headings`; confidence `medium`.
4. **Neither** → explicit page-level units; `page_units`; confidence `low` (uncertainty explicit).

Sources remain distinguishable: inferred is never labeled as `native_bookmark`.

## Chunking strategy

- Strategy id: `section_aware_v1`
- Prefer **leaf** nodes so parent spans are not duplicated.
- Respect section boundaries; do not merge unrelated sections to hit a size target.
- Prefer paragraph splits (`\n\n`); hard-split oversized units with overlap.
- Orphan pages not covered by any leaf but containing text become synthetic `page_unit` sources (never silently discard text).
- Fallback document-level split only if leaf chunking yields nothing despite extractable text.
- Config: `CHUNK_MAX_CHARS` (default 1200), `CHUNK_OVERLAP` (default 150) — provisional.

## Identifier algorithm

### Node ids (`node_v1`)

```
sha256("node_v1|{document_id}|{source}|{level}|{normalized_title}|{start_physical_page_index}")[:16]
```

Page units:

```
sha256("node_v1|{document_id}|page_unit|{physical_page_index}")[:16]
```

### Chunk ids (`chunk_v1`)

```
sha256("chunk_v1|{document_id}|{node_id}|{chunk_index}|{text_hash}|{config_version}|{max_chars}|{overlap}")[:20]
```

where `text_hash = sha256(text)[:16]`.

### Stability contract

| Condition | Effect |
|-----------|--------|
| Unchanged PDF bytes + same `document_id` + same config | Same node/chunk ids |
| Source text changes | `text_hash` and `chunk_id` change |
| Chunking config (`max_chars` / `overlap` / `chunking_config_version`) changes | `chunk_id` changes |
| New upload | New `document_id`; chunk identity does not carry over |
| Reparse | Chunks invalidated; regenerate with same algorithm |

**Not claimed:** stability across document revisions under a reused `document_id` when content changes — content change intentionally changes chunk ids. Stability across algorithm version bumps is not guaranteed.

## Provenance contract

- Physical page indexes are **0-based** and authoritative for page identity.
- Printed page labels are separate metadata.
- Multi-page chunks list **all** relevant `physical_page_indices` and aligned `page_labels`.
- **Offset coordinate system:** `canonical_document_text_v1` — offsets into the canonical extracted document text formed by joining `page_texts` with form-feed (`\f`). Page ranges exclude the separator character from page spans; separators sit between page end and next page start.
- If a future parser cannot preserve exact offsets, that limitation must be reported rather than inventing values. Current path derives offsets from the same `page_texts` used for chunking.

## API contracts

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/api/documents/{id}/structure` | Hierarchy without `page_texts` |
| POST | `/api/documents/{id}/structure` | Ensure structure (parse if missing) |
| GET | `/api/documents/{id}/sections` | List structural nodes |
| POST | `/api/documents/{id}/chunks` | Generate (or return cached) chunks; query: `max_chars`, `overlap`, `force` |
| GET | `/api/documents/{id}/chunks` | List stored chunks |
| GET | `/api/documents/{id}/chunks/{chunk_id}` | Chunk by id |
| GET | `/api/documents/{id}/chunks/{chunk_id}/provenance` | Provenance view + text preview |

Reparse (`POST .../parse`) **invalidates** `chunks.json` and clears chunk status on metadata. Paths are never exposed in API responses.

Duplicate processing: identical cached chunks (same max/overlap/source sha256) are returned unless `force=true`.

## Configuration

| Setting | Env | Default | Status |
|---------|-----|---------|--------|
| `chunk_max_chars` | `CHUNK_MAX_CHARS` | 1200 | Provisional |
| `chunk_overlap` | `CHUNK_OVERLAP` | 150 | Provisional |

## Known limitations

- Heading inference is heuristic; may miss or mis-level headings.
- Parent/child page spans from TOC can overlap on shared start pages; chunking uses leaves to reduce duplicate body text.
- Overlap on paragraph-packed soft splits is conservative (primarily applied on hard splits).
- Synthetic PDFs often have `printed_page_label=null`.
- Canonical offsets assume PyMuPDF `get_text("text")` page extraction matches stored `page_texts`.
- No BM25 / embeddings / vector index in M3.

## Deferred decisions

- OPEN-UQ-01 (long-term store), OPEN-UQ-14 (limits), CONF-* documentation conflicts: unchanged / postponed.
- Optimal chunk size for hybrid retrieval: deferred to M4+.
- Merging native + inferred hierarchies: deferred; current policy keeps them separate.
