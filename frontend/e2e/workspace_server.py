"""E2E helper for workspace-e2e.mjs: built UI + API on one port, MOCK backends, throw-away data.

    python workspace_server.py <data_dir> <dist_dir> <port> <pdf_dir>

The mock generator is slowed for questions containing "slow" (so live stage events can be observed)
and fails for questions containing "failme". No model is loaded.
"""
import os
import sys
import time
from pathlib import Path

data_dir, dist_dir, port, pdf_dir = sys.argv[1], sys.argv[2], int(sys.argv[3]), Path(sys.argv[4])
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
os.environ.update(
    DATA_DIR=data_dir, EMBEDDING_BACKEND="mock", EMBEDDING_DIMENSION="32", EMBEDDING_DEVICE="cpu",
    RERANKER_BACKEND="mock", RERANKER_ENABLED="true", LLM_BACKEND="mock", LLM_ENABLED="true",
    AGENT_ENABLED="true", AGENT_VERIFIER_BACKEND="structural", PDF_PARSER_BACKEND="existing",
    PDF_PARSER_ALLOW_FALLBACK="false", APP_ENV="development",
    DOCUMENT_METADATA_BACKEND="filesystem", VECTOR_STORE_BACKEND="numpy",
)
import pymupdf  # noqa: E402
import uvicorn  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.errors import AppError  # noqa: E402
from app.main import create_app  # noqa: E402
from app.services.llm import get_llm_generator  # noqa: E402

for name, text in (("volcanoes", "Volcanoes erupt molten basalt lava."), ("tapestry", "Medieval tapestry weaving guilds.")):
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), text)
    doc.set_toc([[1, "Section", 1]])
    doc.save(pdf_dir / f"{name}.pdf")
    doc.close()

generator = type(get_llm_generator(get_settings()))
original = generator.generate_json


def generate_json(self, question, evidence):
    current = question.rsplit("Current question:", 1)[-1]
    if "slow" in current:
        time.sleep(3)
    if "failme" in current:
        raise AppError("llm_generation_failed", "Injected generation failure", status_code=500)
    return original(self, question, evidence)


generator.generate_json = generate_json
app = create_app()
app.mount("/", StaticFiles(directory=dist_dir, html=True))
uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
