"""E2E helper: FastAPI with MOCK backends on a throw-away data directory, plus a sample PDF.

    python mock_server.py <data_dir> <port> <sample_pdf_path>

Nothing here loads a model; every backend is the deterministic test double and the UI labels it so.
Run from any directory (the backend data root no longer depends on the CWD).
"""
import os
import sys
from pathlib import Path

data_dir, port, pdf_path = sys.argv[1], int(sys.argv[2]), sys.argv[3]
backend = Path(__file__).resolve().parents[2] / "backend"
sys.path.insert(0, str(backend))
os.environ.update(
    DATA_DIR=data_dir, EMBEDDING_BACKEND="mock", EMBEDDING_DIMENSION="32", EMBEDDING_DEVICE="cpu",
    RERANKER_BACKEND="mock", RERANKER_ENABLED="true", LLM_BACKEND="mock", LLM_ENABLED="true",
    AGENT_ENABLED="true", AGENT_VERIFIER_BACKEND="structural", PDF_PARSER_BACKEND="existing",
    PDF_PARSER_ALLOW_FALLBACK="false", APP_ENV="development",
)
import pymupdf  # noqa: E402
import uvicorn  # noqa: E402

doc = pymupdf.open()
pages = [
    "The author explains the central argument with clear reasoning.",
    "Retrieval uses lexical matching and dense vectors for ranking.",
    "Budget planning requires careful forecasting every quarter.",
]
for text in pages:
    doc.new_page().insert_text((72, 72), text)
doc.set_toc([[1, f"Section {i + 1}", i + 1] for i in range(len(pages))])
doc.save(pdf_path)
doc.close()

from app.main import app  # noqa: E402

uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
