"""Build the M11 pilot corpus: 5 multi-page project-owned PDFs + manifest.

These documents are authored for evaluation (not scraped copyrighted books).
License: CC0-1.0 project evaluation materials.
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
PDF_DIR = ROOT / "datasets" / "corpus" / "pdfs"
MANIFEST_PATH = ROOT / "datasets" / "corpus" / "corpus_manifest.json"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def _write_pdf(path: Path, title: str, sections: list[tuple[str, list[str]]], *, bookmarks: bool) -> dict:
    doc = pymupdf.open()
    toc: list[list] = []
    page_count = 0
    for sec_i, (heading, paragraphs) in enumerate(sections, start=1):
        for para_i, para in enumerate(paragraphs):
            page = doc.new_page()
            page_count += 1
            y = 72
            page.insert_text((72, y), heading if para_i == 0 else f"{heading} (cont.)", fontsize=14)
            y += 28
            # Wrap-ish by inserting long lines
            for line in _wrap(para, 90):
                page.insert_text((72, y), line, fontsize=11)
                y += 14
                if y > 740:
                    break
            if bookmarks and para_i == 0:
                toc.append([1, heading, page_count])
    if bookmarks and toc:
        doc.set_toc(toc)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)
    doc.close()
    return {
        "title": title,
        "page_count": page_count,
        "has_native_bookmarks": bookmarks,
        "section_count": len(sections),
    }


def _wrap(text: str, width: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    cur: list[str] = []
    for w in words:
        trial = " ".join(cur + [w])
        if len(trial) <= width:
            cur.append(w)
        else:
            if cur:
                lines.append(" ".join(cur))
            cur = [w]
    if cur:
        lines.append(" ".join(cur))
    return lines or [text]


def build() -> dict:
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    docs_meta = []

    # Doc 1: ML survey with bookmarks
    meta = _write_pdf(
        PDF_DIR / "doc01_learning_systems.pdf",
        "Survey of Learning Systems",
        [
            (
                "1 Introduction to Learning Systems",
                [
                    "Learning systems combine sparse lexical matching with dense semantic embeddings. "
                    "The primary thesis of this survey is that structure-aware retrieval improves long-document question answering. "
                    "Unique token: LEARNTOKEN_INTRO."
                ],
            ),
            (
                "2 Sparse Retrieval Methods",
                [
                    "BM25 remains a strong baseline for keyword-heavy queries. "
                    "Term frequency and inverse document frequency drive ranking. Unique token: LEARNTOKEN_BM25."
                ],
            ),
            (
                "3 Dense Retrieval Methods",
                [
                    "Dense retrievers embed queries and passages into a shared vector space. "
                    "Cosine similarity approximates semantic relatedness. Unique token: LEARNTOKEN_DENSE."
                ],
            ),
            (
                "4 Hybrid Fusion",
                [
                    "Reciprocal Rank Fusion combines BM25 and dense lists without raw score calibration. "
                    "Hybrid often recovers complementary relevant passages. Unique token: LEARNTOKEN_HYBRID."
                ],
            ),
            (
                "5 Conclusion",
                [
                    "Structure and hybrid fusion are complementary. Unique token: LEARNTOKEN_CONCLUSION."
                ],
            ),
        ],
        bookmarks=True,
    )
    docs_meta.append({"doc_key": "doc01", "filename": "doc01_learning_systems.pdf", "domain": "IR/ML", **meta})

    # Doc 2: Climate policy, bookmarks
    meta = _write_pdf(
        PDF_DIR / "doc02_climate_policy.pdf",
        "Climate Policy Brief",
        [
            (
                "1 Emissions Inventory",
                [
                    "National emissions inventories track carbon dioxide and methane. "
                    "The 2020 baseline inventory recorded a twelve percent decline. Unique token: CLIMATETOKEN_INV."
                ],
            ),
            (
                "2 Adaptation Planning",
                [
                    "Adaptation planning focuses on flood defenses and drought resilience. "
                    "Coastal cities require elevated infrastructure. Unique token: CLIMATETOKEN_ADAPT."
                ],
            ),
            (
                "3 Mitigation Instruments",
                [
                    "Carbon pricing and renewable portfolio standards are primary mitigation instruments. "
                    "Unique token: CLIMATETOKEN_MITIGATE."
                ],
            ),
            (
                "4 International Coordination",
                [
                    "Multilateral agreements set reporting frameworks. Unique token: CLIMATETOKEN_INTL."
                ],
            ),
        ],
        bookmarks=True,
    )
    docs_meta.append({"doc_key": "doc02", "filename": "doc02_climate_policy.pdf", "domain": "policy", **meta})

    # Doc 3: History essay WITHOUT bookmarks (inferred headings path)
    meta = _write_pdf(
        PDF_DIR / "doc03_trade_routes.pdf",
        "Trade Routes of the Medieval Period",
        [
            (
                "Origins of Overland Trade",
                [
                    "Overland caravans connected oasis towns across arid plateaus. "
                    "Silk and spices dominated high-value cargo. Unique token: TRADETOKEN_OVERLAND."
                ],
            ),
            (
                "Maritime Expansion",
                [
                    "Maritime routes reduced travel time between ports. "
                    "Monsoon winds structured seasonal sailing calendars. Unique token: TRADETOKEN_SEA."
                ],
            ),
            (
                "Market Institutions",
                [
                    "Guilds regulated weights and dispute resolution. Unique token: TRADETOKEN_GUILD."
                ],
            ),
            (
                "Decline and Legacy",
                [
                    "New oceanic paths shifted volume away from caravan hubs. Unique token: TRADETOKEN_LEGACY."
                ],
            ),
        ],
        bookmarks=False,
    )
    docs_meta.append(
        {
            "doc_key": "doc03",
            "filename": "doc03_trade_routes.pdf",
            "domain": "history",
            "heading_mode": "inferred_or_flat",
            **meta,
        }
    )

    # Doc 4: Conflicting medical-style briefing (for conflict QA)
    meta = _write_pdf(
        PDF_DIR / "doc04_treatment_brief.pdf",
        "Treatment Briefing Notes",
        [
            (
                "Study Alpha Findings",
                [
                    "Study Alpha reports that treatment Z reduces symptoms in adults. "
                    "conflict_marker_a indicates positive efficacy in Alpha. Unique token: MEDTOKEN_ALPHA."
                ],
            ),
            (
                "Study Beta Findings",
                [
                    "Study Beta reports that treatment Z shows no benefit over placebo. "
                    "conflict_marker_b indicates null efficacy in Beta. Unique token: MEDTOKEN_BETA."
                ],
            ),
            (
                "Safety Profile",
                [
                    "Mild nausea was the most common adverse event. Unique token: MEDTOKEN_SAFETY."
                ],
            ),
            (
                "Open Questions",
                [
                    "Longer follow-up is required before guideline changes. Unique token: MEDTOKEN_OPEN."
                ],
            ),
        ],
        bookmarks=True,
    )
    docs_meta.append({"doc_key": "doc04", "filename": "doc04_treatment_brief.pdf", "domain": "biomed_brief", **meta})

    # Doc 5: Software architecture with table-like layout text
    meta = _write_pdf(
        PDF_DIR / "doc05_system_architecture.pdf",
        "System Architecture Overview",
        [
            (
                "1 Component Inventory",
                [
                    "Components: parser, chunker, bm25_index, dense_index, hybrid_fusion, reranker, evidence, qa. "
                    "Unique token: ARCHTOKEN_COMPONENTS."
                ],
            ),
            (
                "2 Data Flow",
                [
                    "Upload to parse to chunk to index to retrieve to evidence to answer. "
                    "Unique token: ARCHTOKEN_FLOW."
                ],
            ),
            (
                "3 Latency Budgets",
                [
                    "Interactive retrieval targets sub-second warm latency on CPU for small corpora. "
                    "Unique token: ARCHTOKEN_LATENCY."
                ],
            ),
            (
                "4 Failure Modes",
                [
                    "Missing indexes return explicit errors rather than silent fallback. "
                    "Unique token: ARCHTOKEN_FAILURE."
                ],
            ),
            (
                "5 Misleading Lexical Note",
                [
                    "The neural network bakery sells accuracy muffins downtown. "
                    "This sentence is intentionally misleading for lexical-overlap traps. "
                    "True note: neural network accuracy on the pilot benchmark is ninety one percent. "
                    "Unique token: ARCHTOKEN_MISLEAD."
                ],
            ),
        ],
        bookmarks=True,
    )
    docs_meta.append({"doc_key": "doc05", "filename": "doc05_system_architecture.pdf", "domain": "software", **meta})

    entries = []
    for d in docs_meta:
        path = PDF_DIR / d["filename"]
        entries.append(
            {
                **d,
                "relative_path": f"pdfs/{d['filename']}",
                "sha256": _sha256(path),
                "bytes": path.stat().st_size,
                "license": "CC0-1.0",
                "source": "project-authored pilot corpus for M11",
                "copyrighted_third_party": False,
            }
        )

    # Hash document content descriptors only (exclude volatile timestamps)
    hash_payload = [
        {
            "doc_key": e["doc_key"],
            "filename": e["filename"],
            "sha256": e["sha256"],
            "page_count": e["page_count"],
            "bytes": e["bytes"],
        }
        for e in entries
    ]
    blob = json.dumps(hash_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    manifest = {
        "manifest_version": "m11_pilot_v1",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "description": "Pilot long-document corpus for Track B/C evaluation (project-authored).",
        "document_count": len(entries),
        "corpus_hash": hashlib.sha256(blob).hexdigest(),
        "documents": entries,
        "notes": [
            "Not SearchTome. Not Track A assets.",
            "Gold labels must be human-authored for this corpus; do not derive gold from system outputs.",
        ],
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Wrote {len(entries)} PDFs and manifest {MANIFEST_PATH}")
    print(f"corpus_hash={manifest['corpus_hash']}")
    return manifest


if __name__ == "__main__":
    build()
    sys.exit(0)
