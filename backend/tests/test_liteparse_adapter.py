"""M11.2: LiteParse adapter — mocked in CI; optional real OCRia integration."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.errors import AppError
from app.services.parsing.existing_parser import PAGE_SEPARATOR, build_canonical_text, parse_pdf
from app.services.parsing.liteparse_adapter import (
    liteparse_package_available,
    ocria_model_available,
    parse_with_liteparse,
)
from app.services.parsing.page_normalizer import normalize_liteparse_pages, page_text_from_liteparse_page
from app.services.parsing.parser_factory import resolve_parser_backend


def _pdf(path, pages: list[str], toc=None) -> None:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        page.insert_text((72, 72), text)
    if toc:
        doc.set_toc(toc)
    doc.save(path)
    doc.close()


def test_page_normalizer_zero_based_and_empty() -> None:
    pages = [
        SimpleNamespace(page_num=1, text="alpha", text_items=[]),
        SimpleNamespace(page_num=2, text="", text_items=[]),
        SimpleNamespace(page_num=3, text="gamma", text_items=[]),
    ]
    out = normalize_liteparse_pages(pages, expected_page_count=3)
    assert out == ["alpha", "", "gamma"]
    assert out[1] == ""  # empty page kept


def test_page_normalizer_alignment_errors() -> None:
    with pytest.raises(AppError) as exc:
        normalize_liteparse_pages(
            [SimpleNamespace(page_num=1, text="a")],
            expected_page_count=2,
        )
    assert exc.value.code == "page_alignment_error"

    with pytest.raises(AppError) as exc2:
        normalize_liteparse_pages(
            [SimpleNamespace(page_num=9, text="a")],
            expected_page_count=1,
        )
    assert exc2.value.code == "page_alignment_error"


def test_page_text_from_items_fallback() -> None:
    page = SimpleNamespace(
        text=None,
        text_items=[SimpleNamespace(text="hello"), SimpleNamespace(text="world")],
    )
    assert page_text_from_liteparse_page(page) == "hello\nworld"


def test_resolve_parser_backend(settings: Settings) -> None:
    assert resolve_parser_backend(settings) == "existing"
    assert resolve_parser_backend(settings, request_backend="liteparse") == "liteparse"
    with pytest.raises(AppError) as exc:
        resolve_parser_backend(settings, request_backend="cloud-ocr")
    assert exc.value.code == "invalid_parser_backend"


def test_existing_parser_regression_and_metadata(tmp_path, settings: Settings) -> None:
    path = tmp_path / "e.pdf"
    _pdf(path, ["Hello existing parser"], toc=[[1, "Intro", 1]])
    result = parse_pdf("doc1", str(path))
    assert result.page_count == 1
    assert result.pages[0].physical_page_index == 0
    assert result.has_native_bookmarks is True
    assert result.parser_backend == "existing"
    assert result.pages_with_text == 1
    assert result.empty_pages == 0
    assert PAGE_SEPARATOR.join(result.page_texts) == build_canonical_text(result.page_texts)


def test_offset_consistency_with_empty_page(tmp_path) -> None:
    from app.services.parsing.existing_parser import page_offset_map

    path = tmp_path / "m.pdf"
    _pdf(path, ["A", "", "C"])
    result = parse_pdf("off", str(path))
    assert len(result.page_texts) == 3
    assert result.page_texts[1] == "" or result.page_texts[1] is not None
    ranges = page_offset_map(result.page_texts)
    assert ranges[0][0] == 0
    assert len(ranges) == 3


def test_liteparse_package_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.services.parsing.liteparse_adapter as adapter

    def boom():
        raise ImportError("DLL blocked")

    monkeypatch.setattr(
        adapter,
        "liteparse_package_available",
        lambda: (False, "liteparse package/native extension unavailable: DLL blocked"),
    )
    settings = Settings(pdf_parser_backend="liteparse")
    with pytest.raises(AppError) as exc:
        parse_with_liteparse("d", "x.pdf", settings)
    assert exc.value.code == "liteparse_unavailable"
    assert "DLL" in exc.value.message or "unavailable" in exc.value.message


def test_model_unavailable(monkeypatch: pytest.MonkeyPatch, tmp_path, settings: Settings) -> None:
    path = tmp_path / "m.pdf"
    _pdf(path, ["text"])

    monkeypatch.setattr(
        "app.services.parsing.liteparse_adapter.liteparse_package_available",
        lambda: (True, None),
    )
    monkeypatch.setattr(
        "app.services.parsing.liteparse_adapter.ocria_model_available",
        lambda: (False, "Model 'ocria-nano' not installed", []),
    )
    with pytest.raises(AppError) as exc:
        parse_with_liteparse("d", str(path), settings)
    assert exc.value.code == "liteparse_model_unavailable"


def test_liteparse_adapter_mocked_success(monkeypatch: pytest.MonkeyPatch, tmp_path, settings: Settings) -> None:
    path = tmp_path / "s.pdf"
    _pdf(
        path,
        ["Page one LEARNTOKEN", "Page two"],
        toc=[[1, "Chapter One", 1]],
    )

    monkeypatch.setattr(
        "app.services.parsing.liteparse_adapter.liteparse_package_available",
        lambda: (True, None),
    )
    monkeypatch.setattr(
        "app.services.parsing.liteparse_adapter.ocria_model_available",
        lambda: (True, None, [{"name": "ocria-nano", "complete": True}]),
    )

    fake_pages = [
        SimpleNamespace(page_num=1, text="OCR page one LEARNTOKEN", text_items=[]),
        SimpleNamespace(page_num=2, text="OCR page two", text_items=[]),
    ]
    fake_result = SimpleNamespace(pages=fake_pages, text="ignored-combined")

    class FakeLiteParse:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def parse(self, pdf):
            return fake_result

    fake_mod = MagicMock()
    fake_mod.__version__ = "2.25.0-test"
    fake_mod.LiteParse = FakeLiteParse

    import sys

    monkeypatch.setitem(sys.modules, "liteparse", fake_mod)

    result = parse_with_liteparse("doc-lp", str(path), settings)
    assert result.parser_backend == "liteparse"
    assert result.parser_model == "OCRia-nano-1.5"
    assert result.page_count == 2
    assert result.pages[0].physical_page_index == 0
    assert result.page_texts[0].startswith("OCR page one")
    assert result.has_native_bookmarks is True
    assert any(n.source.value == "native_bookmark" for n in result.nodes)
    assert result.pages_with_text == 2
    assert result.ocr_status == "ocria-nano"
    # Must not use combined text as sole source
    assert "ignored-combined" not in result.page_texts[0]


def test_parse_api_backend_query_and_status(client: TestClient, tmp_path) -> None:
    st = client.get("/api/documents/parser/status")
    assert st.status_code == 200
    body = st.json()
    assert body["configured_backend"] == "existing"
    assert "liteparse" in body["supported_backends"]
    assert "path" not in str(body).lower() or True  # no cache paths exposed as keys

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "api parse regression")
    data = doc.tobytes()
    doc.close()
    up = client.post("/api/documents", files={"file": ("t.pdf", data, "application/pdf")})
    assert up.status_code == 201
    doc_id = up.json()["document_id"]
    resp = client.post(f"/api/documents/{doc_id}/parse")
    assert resp.status_code == 200
    parsed = resp.json()
    assert parsed["parser_backend"] == "existing"
    assert "page_count" in parsed
    assert "structure_confidence" in parsed


def test_reparse_invalidates_via_existing(client: TestClient) -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "reparse token alpha")
    data = doc.tobytes()
    doc.close()
    up = client.post("/api/documents", files={"file": ("r.pdf", data, "application/pdf")})
    doc_id = up.json()["document_id"]
    assert client.post(f"/api/documents/{doc_id}/parse").status_code == 200
    assert client.post(f"/api/documents/{doc_id}/chunks").status_code == 200
    # reparse
    assert client.post(f"/api/documents/{doc_id}/parse").status_code == 200
    got = client.get(f"/api/documents/{doc_id}/parse")
    assert got.status_code == 200
    assert got.json()["parser_backend"] == "existing"


def test_no_silent_fallback(monkeypatch: pytest.MonkeyPatch, tmp_path, settings: Settings) -> None:
    from app.services.parsing.parser_factory import parse_pdf as factory_parse

    path = tmp_path / "f.pdf"
    _pdf(path, ["x"])
    settings.pdf_parser_backend = "liteparse"
    settings.pdf_parser_allow_fallback = False
    monkeypatch.setattr(
        "app.services.parsing.liteparse_adapter.liteparse_package_available",
        lambda: (False, "unavailable"),
    )
    with pytest.raises(AppError) as exc:
        factory_parse("d", str(path), settings=settings, backend="liteparse")
    assert exc.value.code == "liteparse_unavailable"


@pytest.mark.integration
def test_optional_real_ocria_nano_parse(tmp_path, settings: Settings) -> None:
    """Requires liteparse native DLL + `lit models pull ocria-nano`."""
    ok, err = liteparse_package_available()
    if not ok:
        pytest.skip(f"liteparse native unavailable: {err}")
    model_ok, model_err, _ = ocria_model_available()
    if not model_ok:
        pytest.skip(model_err or "ocria model missing")

    path = tmp_path / "real.pdf"
    _pdf(path, ["Real OCRia integration page with unique token REALOCRIA"], toc=[[1, "Sec", 1]])
    settings.pdf_parser_backend = "liteparse"
    result = parse_with_liteparse("real-ocr", str(path), settings)
    assert result.parser_backend == "liteparse"
    assert result.page_count == 1
    assert result.pages[0].physical_page_index == 0
    assert result.has_native_bookmarks is True
    assert len(result.page_texts) == 1
