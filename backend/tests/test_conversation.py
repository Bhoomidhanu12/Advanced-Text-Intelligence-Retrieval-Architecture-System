"""Conversational QA + live pipeline events."""

from __future__ import annotations

import json
import time

import pymupdf
from fastapi.testclient import TestClient

from app.services.conversation_service import build_retrieval_query
from app.services.pipeline_events import PIPELINE_STAGES, bind_sink, reset_sink, stage_span


def _pdf(pages: list[str]) -> bytes:
    doc = pymupdf.open()
    for i, text in enumerate(pages):
        page = doc.new_page()
        page.insert_text((72, 72), text)
    doc.set_toc([[1, f"Sec{i+1}", i + 1] for i in range(len(pages))])
    data = doc.tobytes()
    doc.close()
    return data


def _prepare(client: TestClient, pages: list[str], name: str = "q.pdf") -> str:
    up = client.post("/api/documents", files={"file": (name, _pdf(pages), "application/pdf")})
    assert up.status_code == 201, up.text
    doc_id = up.json()["document_id"]
    assert client.post(f"/api/documents/{doc_id}/parse").status_code == 200
    assert client.post(f"/api/documents/{doc_id}/chunks").status_code == 200
    assert client.post(f"/api/documents/{doc_id}/index").status_code == 200
    assert client.post(f"/api/documents/{doc_id}/dense-index").status_code == 200
    return doc_id


def _parse_sse(text: str) -> list[dict]:
    events = []
    for block in text.split("\n\n"):
        line = block.strip()
        if line.startswith("data:"):
            events.append(json.loads(line[5:].strip()))
    return events


def test_follow_up_retrieval_query_keeps_prior_questions() -> None:
    assert build_retrieval_query([], "What is the argument?") == "What is the argument?"
    rewritten = build_retrieval_query(["What is the argument?"], "And the evidence?")
    assert "What is the argument?" in rewritten
    assert "And the evidence?" in rewritten


def test_pipeline_events_are_silent_without_a_sink() -> None:
    events: list[dict] = []
    token = bind_sink(None)
    try:
        with stage_span("bm25_retrieval", {"candidate_count": 3}):
            pass
    finally:
        reset_sink(token)
    token = bind_sink(events.append)
    try:
        with stage_span("bm25_retrieval", {"candidate_count": 3}):
            pass
    finally:
        reset_sink(token)
    assert any(e.get("stage") == "bm25_retrieval" and e.get("status") == "completed" for e in events)


def test_create_conversation_and_missing_snapshot(client: TestClient) -> None:
    created = client.post("/api/conversation")
    assert created.status_code == 200, created.text
    cid = created.json()["conversation_id"]
    assert len(cid) == 32
    snap = client.get(f"/api/conversation/{cid}")
    assert snap.status_code == 200
    assert snap.json()["turns"] == []
    missing = client.get("/api/conversation/" + "a" * 32)
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "conversation_not_found"
    bad = client.get("/api/conversation/not-an-id")
    assert bad.status_code == 400
    assert bad.json()["error"]["code"] == "invalid_conversation_id"


def test_ask_before_documents_ready_is_visible(client: TestClient) -> None:
    cid = client.post("/api/conversation").json()["conversation_id"]
    resp = client.post(f"/api/conversation/{cid}/ask", json={"query": "What is this about?"})
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    assert any(e.get("event") == "run_started" for e in events)
    failed = [e for e in events if e.get("event") == "stage" and e.get("status") == "failed"]
    assert any(e.get("stage") == "document_selection" for e in failed)
    assert any(e.get("error_code") == "documents_not_ready" for e in events)
    snap = client.get(f"/api/conversation/{cid}").json()
    assert snap["turns"]
    assert snap["turns"][-1]["error_code"] == "documents_not_ready"


def test_conversation_ask_emits_real_pipeline_stages(client: TestClient) -> None:
    page = "The author explains the central argument with clear reasoning."
    doc_id = _prepare(client, [page])
    cid = client.post("/api/conversation").json()["conversation_id"]
    resp = client.post(
        f"/api/conversation/{cid}/ask",
        json={"query": page, "document_ids": [doc_id]},
    )
    assert resp.status_code == 200, resp.text
    assert "text/event-stream" in resp.headers.get("content-type", "")
    events = _parse_sse(resp.text)
    stages = [e for e in events if e.get("event") == "stage"]
    names = {e["stage"] for e in stages}
    expected = {name for name, _ in PIPELINE_STAGES}
    assert expected <= names
    completed = {e["stage"] for e in stages if e.get("status") == "completed"}
    assert "query_embedding" in completed
    assert "bm25_retrieval" in completed
    assert "semantic_retrieval" in completed
    assert "hybrid_fusion" in completed
    assert "crossencoder_rerank" in completed
    assert "evidence_selection" in completed
    semantic = next(e for e in stages if e.get("stage") == "semantic_retrieval" and e.get("status") == "completed")
    assert semantic["metadata"]["vector_store_backend"] == "numpy"
    assert "candidate_count" in semantic["metadata"]
    for event in stages:
        if event.get("status") == "completed":
            assert event.get("started_at")
            assert event.get("ended_at")
            assert event.get("duration_ms") is not None
    answer_events = [e for e in events if e.get("event") == "answer"]
    assert answer_events
    answer = answer_events[0]["answer"]
    assert answer["question"] == page
    assert answer["generation_backend"] == "mock"
    snap = client.get(f"/api/conversation/{cid}").json()
    assert len(snap["turns"]) == 1
    assert snap["turns"][0]["answer"]["answer"]
    # Existing grounded QA endpoint remains available.
    qa = client.post("/api/qa/answer", json={"query": page, "document_ids": [doc_id]})
    assert qa.status_code == 200


def test_follow_up_keeps_history_and_rewrites_retrieval_query(client: TestClient) -> None:
    page = "The author explains the central argument with clear reasoning."
    doc_id = _prepare(client, [page])
    cid = client.post("/api/conversation").json()["conversation_id"]
    first = client.post(f"/api/conversation/{cid}/ask", json={"query": page, "document_ids": [doc_id]})
    assert first.status_code == 200
    second = client.post(
        f"/api/conversation/{cid}/ask",
        json={"query": "What reasoning is given?", "document_ids": [doc_id]},
    )
    assert second.status_code == 200
    snap = client.get(f"/api/conversation/{cid}").json()
    assert len(snap["turns"]) == 2
    assert snap["turns"][1]["query"] == "What reasoning is given?"
    assert page in snap["turns"][1]["retrieval_query"]
    assert snap["turns"][1]["answer"]["question"] == "What reasoning is given?"


def test_multiple_documents_are_selected(client: TestClient) -> None:
    a = _prepare(client, ["Alpha document discusses rivers and deltas."], "a.pdf")
    b = _prepare(client, ["Beta document discusses mountains and snow."], "b.pdf")
    cid = client.post("/api/conversation").json()["conversation_id"]
    resp = client.post(
        f"/api/conversation/{cid}/ask",
        json={"query": "What do the documents discuss?", "document_ids": [a, b]},
    )
    assert resp.status_code == 200, resp.text
    events = _parse_sse(resp.text)
    selected = next(
        e
        for e in events
        if e.get("event") == "stage" and e.get("stage") == "document_selection" and e.get("status") == "completed"
    )
    assert set(selected["metadata"]["document_ids"]) == {a, b}


def test_poll_mode_starts_run_and_snapshot_exposes_stages(client: TestClient) -> None:
    page = "The author explains the central argument with clear reasoning."
    doc_id = _prepare(client, [page])
    cid = client.post("/api/conversation").json()["conversation_id"]
    started = client.post(
        f"/api/conversation/{cid}/ask?mode=poll",
        json={"query": page, "document_ids": [doc_id]},
    )
    assert started.status_code == 202
    # The worker is asynchronous; poll the snapshot until the turn is persisted.
    snap = None
    for _ in range(80):
        snap = client.get(f"/api/conversation/{cid}").json()
        if snap["turns"]:
            break
        time.sleep(0.05)
    assert snap is not None and snap["turns"]
    assert snap["turns"][0]["stages"]
    assert any(s.get("stage") == "final_response" for s in snap["turns"][0]["stages"])


def test_original_pdf_is_served_inline(client: TestClient, sample_pdf_bytes: bytes) -> None:
    up = client.post("/api/documents", files={"file": ("sample.pdf", sample_pdf_bytes, "application/pdf")})
    doc_id = up.json()["document_id"]
    resp = client.get(f"/api/documents/{doc_id}/file")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/pdf")
    assert resp.content.startswith(b"%PDF")
    missing = client.get("/api/documents/" + "b" * 32 + "/file")
    assert missing.status_code == 404


def test_history_list_rename_and_delete(client: TestClient) -> None:
    page = "The author explains the central argument with clear reasoning."
    doc_id = _prepare(client, [page])
    assert client.get("/api/conversation").json() == {"conversations": []}
    client.post("/api/conversation")  # never used: not history
    older, newer = (client.post("/api/conversation").json()["conversation_id"] for _ in range(2))
    for cid, question in ((older, "First   question"), (newer, "Second question " + "x" * 80)):
        client.post(f"/api/conversation/{cid}/ask", json={"query": question, "document_ids": [doc_id]})

    listed = client.get("/api/conversation").json()["conversations"]
    assert [c["conversation_id"] for c in listed] == [newer, older]
    assert listed[1]["title"] == "First question"
    assert len(listed[0]["title"]) <= 60 and listed[0]["title"].endswith("…")
    assert [c["turn_count"] for c in listed] == [1, 1]
    assert not any(c["running"] for c in listed)

    renamed = client.patch(f"/api/conversation/{older}", json={"title": "  Rivers  "})
    assert renamed.status_code == 200 and renamed.json()["title"] == "Rivers"
    # Renaming is not activity, so the order is unchanged and the title persists.
    listed = client.get("/api/conversation").json()["conversations"]
    assert [c["conversation_id"] for c in listed] == [newer, older]
    assert client.get(f"/api/conversation/{older}").json()["title"] == "Rivers"
    assert client.patch(f"/api/conversation/{older}", json={"title": "   "}).status_code == 400
    assert client.patch(f"/api/conversation/{older}", json={"title": ""}).status_code == 422

    assert client.delete(f"/api/conversation/{older}").status_code == 204
    assert client.get(f"/api/conversation/{older}").status_code == 404
    assert client.delete(f"/api/conversation/{older}").status_code == 404
    assert [c["conversation_id"] for c in client.get("/api/conversation").json()["conversations"]] == [newer]


def test_run_state_is_never_persisted_and_blocks_delete_while_running(client: TestClient, settings) -> None:
    from app.services.conversation_store import ConversationStore

    page = "The author explains the central argument with clear reasoning."
    doc_id = _prepare(client, [page])
    cid = client.post("/api/conversation").json()["conversation_id"]
    client.post(f"/api/conversation/{cid}/ask", json={"query": page, "document_ids": [doc_id]})
    store = ConversationStore(settings)
    assert "active_run" not in json.loads(store._path(cid).read_text(encoding="utf-8"))

    store.set_active_run(cid, {"turn_id": "t", "status": "running", "query": "q"})
    try:
        blocked = client.delete(f"/api/conversation/{cid}")
        assert blocked.status_code == 409
        assert blocked.json()["error"]["code"] == "conversation_busy"
        assert client.get("/api/conversation").json()["conversations"][0]["running"] is True
    finally:
        store.clear_active_run(cid)
    assert client.delete(f"/api/conversation/{cid}").status_code == 204
