import { useEffect, useMemo, useRef, useState } from "react";
import {
  askConversationSse,
  createConversation,
  deleteConversation,
  deleteDocument,
  fetchBackends,
  fetchHealth,
  getConversation,
  listConversations,
  listDocuments,
  renameConversation,
  startConversationPoll,
  type ConversationSummary,
  type DocumentSummary,
  uploadDocument,
} from "./api";
import { ActionStore } from "./actionRunner";
import AdvancedTools from "./components/AdvancedTools";
import Composer from "./components/Composer";
import ConfirmDialog from "./components/ConfirmDialog";
import ConversationMessages from "./components/ConversationMessages";
import Icon from "./components/Icon";
import PipelineTracker from "./components/PipelineTracker";
import Sidebar from "./components/Sidebar";
import { PREP_STAGES, prepareDocument, type PrepEvent } from "./conversationPrep";
import { canSendPrompt, documentIsReady, selectionBlock } from "./conversationView";
import { deleteConfirmation } from "./pipelineActions";
import { useResource } from "./useResource";
import {
  applyConversationEvent,
  inheritedSelection,
  newTurn,
  prepTracker,
  queryTracker,
  readRoute,
  routeHash,
  turnsFromSnapshot,
  type ChatTurn,
  type Route,
} from "./workspaceView";

const POLL_LIMIT_MS = 30 * 60 * 1000;

function message(err: unknown, fallback: string): string {
  return err instanceof Error ? err.message : fallback;
}

function isNarrow(): boolean {
  return window.matchMedia("(max-width: 860px)").matches;
}

function pause(ms: number): Promise<void> {
  return new Promise((r) => setTimeout(r, ms));
}

export default function App() {
  const [health, reloadHealth] = useResource(fetchHealth);
  const [backends, reloadBackends] = useResource(fetchBackends);
  const [docsRes, reloadDocs] = useResource(listDocuments);
  const [history, reloadHistory] = useResource(listConversations);
  const docs = docsRes.data ?? [];
  const conversations = history.data ?? [];

  const [route, setRoute] = useState<Route>(() => readRoute(window.location.hash));
  const [advancedSeen, setAdvancedSeen] = useState(route.view === "advanced");
  const [activeId, setActiveId] = useState<string | null>(route.view === "chat" ? route.conversationId : null);
  const [turnsById, setTurnsById] = useState<Record<string, ChatTurn[]>>({});
  const [loadingId, setLoadingId] = useState<string | null>(null);
  const [trackedId, setTrackedId] = useState<string | null>(null);
  const [runningId, setRunningId] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [draft, setDraft] = useState("");
  const [selected, setSelected] = useState<Set<string>>(new Set());

  const [actionStore] = useState(() => new ActionStore());
  const [busy, setBusy] = useState(false);
  const [uploadNote, setUploadNote] = useState<string | null>(null);
  const [preparing, setPreparing] = useState(false);
  const [prep, setPrep] = useState<{ documentId: string; events: PrepEvent[] } | null>(null);
  const [prepNotes, setPrepNotes] = useState<Record<string, string>>({});
  const [docToDelete, setDocToDelete] = useState<DocumentSummary | null>(null);
  const [conversationToDelete, setConversationToDelete] = useState<ConversationSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(() => !isNarrow());

  const abortRef = useRef<AbortController | null>(null);
  const activeRef = useRef(activeId);
  activeRef.current = activeId;
  // Read through refs: the history (Back/Forward) listener is installed once.
  const runningRef = useRef(runningId);
  runningRef.current = runningId;
  const turnsRef = useRef(turnsById);
  turnsRef.current = turnsById;
  const scrollRef = useRef<HTMLDivElement | null>(null);

  const turns = activeId ? (turnsById[activeId] ?? []) : [];
  const readyCount = useMemo(() => docs.filter(documentIsReady).length, [docs]);
  const names = useMemo(() => new Map(docs.map((d) => [d.document_id, d.original_filename])), [docs]);
  const libraryIds = useMemo(() => new Set(docs.map((d) => d.document_id)), [docs]);
  const selectedIds = [...selected];

  function blockFor(query: string, ids: string[]): string | null {
    if (sending) return runningId === activeId ? "A question is already running." : "A question is running in another conversation.";
    if (turns.some((t) => t.running)) return "This conversation is still answering a question.";
    return canSendPrompt({ query, readyCount, preparing, sending: false, selectionError: selectionBlock(docs, ids) });
  }
  const sendBlock = blockFor(draft, selectedIds);

  // ---------------------------------------------------------------- navigation

  function navigate(next: Route) {
    setRoute(next);
    const hash = routeHash(next);
    if (window.location.hash !== hash) window.history.pushState(null, "", hash || window.location.pathname);
    if (next.view === "advanced") setAdvancedSeen(true);
    if (isNarrow()) setSidebarOpen(false);
  }

  function setTurns(cid: string, update: (prev: ChatTurn[]) => ChatTurn[]) {
    setTurnsById((all) => ({ ...all, [cid]: update(all[cid] ?? []) }));
  }

  /** Follow a run this browser is not streaming, by reading its saved/in-memory snapshot. */
  async function followRun(cid: string, knownIds: Set<string>, signal: AbortSignal) {
    const started = Date.now();
    let idle = 0;
    while (!signal.aborted && Date.now() - started < POLL_LIMIT_MS) {
      const snap = await getConversation(cid, signal);
      const running = snap.active_run?.status === "running";
      const fresh = turnsFromSnapshot(snap);
      setTurns(cid, (prev) => {
        // keep optimistic turns until the server knows about them
        const pending = fresh.some((t) => !knownIds.has(t.id)) ? [] : prev.filter((t) => !knownIds.has(t.id));
        return [...fresh.map((t) => (knownIds.has(t.id) ? t : { ...t, live: true })), ...pending];
      });
      if (!running && snap.turns.some((t) => !knownIds.has(t.turn_id))) return;
      // Neither running nor saved for a few seconds: the run ended without a record.
      idle = running ? 0 : idle + 1;
      if (idle >= 10) break;
      await pause(500);
    }
    if (!signal.aborted) markDetached(cid, "No result was recorded for this question.");
  }

  function markDetached(cid: string, note: string) {
    setTurns(cid, (prev) => prev.map((t) => (t.running ? { ...t, running: false, detached: true, error: note } : t)));
  }

  async function loadConversation(cid: string) {
    setLoadingId(cid);
    setError(null);
    try {
      const snap = await getConversation(cid);
      const loaded = turnsFromSnapshot(snap);
      setTurns(cid, () => loaded);
      if (activeRef.current === cid) setSelected(new Set(inheritedSelection(loaded)));
    } catch (err) {
      if (activeRef.current === cid) setError(message(err, "Could not load the conversation"));
    } finally {
      setLoadingId((id) => (id === cid ? null : id));
    }
  }

  function showConversation(cid: string | null) {
    activeRef.current = cid;
    setActiveId(cid);
    setTrackedId(null);
    setError(null);
    if (!cid) {
      setSelected(new Set());
      return;
    }
    // The run being streamed here is already current; anything else is re-read from the server.
    const streaming = cid === runningRef.current ? turnsRef.current[cid] : undefined;
    if (streaming) setSelected(new Set(inheritedSelection(streaming)));
    else void loadConversation(cid);
  }

  function openConversation(cid: string) {
    navigate({ view: "chat", conversationId: cid });
    showConversation(cid);
  }

  function newChat() {
    navigate({ view: "chat", conversationId: null });
    showConversation(null);
    setDraft("");
    document.getElementById("prompt")?.focus();
  }

  useEffect(() => {
    if (activeRef.current) void loadConversation(activeRef.current);
    const onPop = () => {
      const next = readRoute(window.location.hash);
      setRoute(next);
      if (next.view === "advanced") setAdvancedSeen(true);
      else if (next.conversationId !== activeRef.current) showConversation(next.conversationId);
    };
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // A reopened conversation may still be running on the server: follow it.
  const watching = activeId && activeId !== runningId && turns.some((t) => t.running) ? activeId : null;
  useEffect(() => {
    if (!watching) return;
    const ac = new AbortController();
    const known = new Set((turnsById[watching] ?? []).filter((t) => !t.running).map((t) => t.id));
    followRun(watching, known, ac.signal)
      .then(() => reloadHistory())
      .catch((err) => {
        if (!ac.signal.aborted) setError(message(err, "Lost track of the running question"));
      });
    return () => ac.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [watching]);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight });
  }, [turns.length, turns[turns.length - 1]?.running, activeId]);

  // ---------------------------------------------------------------- asking

  async function sendPrompt(query: string, documentIds: string[], fromDraft: boolean) {
    const text = query.trim();
    const block = blockFor(text, documentIds);
    if (block) {
      setError(block);
      return;
    }
    setError(null);
    setSending(true);
    if (fromDraft) setDraft("");
    const ac = new AbortController();
    abortRef.current = ac;
    let cid = activeId;
    const localId = `local-${Date.now()}`;
    let turnId = localId;
    try {
      if (!cid) {
        cid = (await createConversation()).conversation_id;
        activeRef.current = cid;
        setActiveId(cid);
        navigate({ view: "chat", conversationId: cid });
      }
      const conversation = cid;
      setRunningId(conversation);
      setTrackedId(null);
      const documents = documentIds.map((id) => ({ document_id: id, filename: names.get(id) ?? id }));
      const knownIds = new Set(turns.map((t) => t.id));
      setTurns(conversation, (prev) => [...prev, newTurn(localId, text, documentIds, documents)]);

      let sawEvent = false;
      try {
        await askConversationSse(
          conversation,
          text,
          documentIds,
          (event) => {
            sawEvent = true;
            const current = turnId;
            if (event.event === "run_started" && event.turn_id) {
              turnId = event.turn_id;
              reloadHistory();
            }
            setTurns(conversation, (prev) => prev.map((t) => (t.id === current ? applyConversationEvent(t, event) : t)));
          },
          ac.signal,
        );
      } catch (err) {
        if (ac.signal.aborted || sawEvent) throw err;
        // Streaming is unavailable: start the run without it and poll real stage snapshots.
        await startConversationPoll(conversation, text, documentIds, ac.signal);
        await followRun(conversation, knownIds, ac.signal);
      }
      // A stream that closed without a result must not look like it is still running.
      markDetached(conversation, "The connection ended before a result arrived.");
    } catch (err) {
      const stopped = ac.signal.aborted;
      const note = stopped
        ? "Stopped waiting for this answer. The server may still finish the run."
        : message(err, "Question failed");
      if (!cid) {
        setError(note);
        if (fromDraft) setDraft(text);
      } else {
        markDetached(cid, note);
      }
    } finally {
      abortRef.current = null;
      setRunningId(null);
      setSending(false);
      reloadHistory();
      reloadDocs();
    }
  }

  // ---------------------------------------------------------------- documents

  async function prepareIds(ids: string[]) {
    setPreparing(true);
    try {
      for (const id of ids) {
        const doc = (await listDocuments()).find((d) => d.document_id === id);
        reloadDocs();
        if (!doc) continue;
        setPrep({ documentId: id, events: [] });
        try {
          await prepareDocument(doc, (event) => {
            setPrep((p) => (p && p.documentId === id ? { ...p, events: [...p.events, event] } : p));
            if (event.status === "running") {
              const busyText = PREP_STAGES.find((s) => s.stage === event.stage)?.busy ?? "Preparing…";
              setPrepNotes((notes) => ({ ...notes, [id]: busyText }));
            }
          });
          setPrepNotes((notes) => {
            const next = { ...notes };
            delete next[id];
            return next;
          });
        } catch (err) {
          const text = message(err, "Preparation failed");
          setPrepNotes((notes) => ({ ...notes, [id]: text }));
          setError(`${doc.original_filename}: ${text}`);
        }
      }
    } finally {
      setPreparing(false);
      reloadDocs();
    }
  }

  async function upload(files: File[]) {
    if (!files.length || busy || preparing) return;
    setBusy(true);
    setError(null);
    try {
      const uploaded: string[] = [];
      for (const [index, file] of files.entries()) {
        setUploadNote(`Uploading ${file.name} (${index + 1} of ${files.length})…`);
        uploaded.push((await uploadDocument(file)).document_id);
      }
      setUploadNote(null);
      reloadDocs();
      // Uploading never selects: the user chooses what a question may search.
      await prepareIds(uploaded);
    } catch (err) {
      setError(message(err, "Upload failed"));
    } finally {
      setUploadNote(null);
      setBusy(false);
    }
  }

  async function removeDocument(id: string) {
    setBusy(true);
    setError(null);
    try {
      await deleteDocument(id);
      actionStore.forget(id);
      setSelected((prev) => new Set([...prev].filter((x) => x !== id)));
      reloadDocs();
    } catch (err) {
      setError(message(err, "Delete failed"));
    } finally {
      setBusy(false);
    }
  }

  async function rename(id: string, title: string) {
    try {
      await renameConversation(id, title);
    } catch (err) {
      setError(message(err, "Rename failed"));
    }
    reloadHistory();
  }

  async function removeConversation(id: string) {
    try {
      await deleteConversation(id);
      if (activeRef.current === id) newChat();
    } catch (err) {
      setError(message(err, "Delete failed"));
    }
    reloadHistory();
  }

  function refresh() {
    setError(null);
    reloadHealth();
    reloadBackends();
    reloadDocs();
    reloadHistory();
  }

  // ---------------------------------------------------------------- view

  const advanced = route.view === "advanced";
  const tracked = turns.find((t) => t.id === trackedId) ?? turns[turns.length - 1] ?? null;
  const showPrep = prep !== null && (preparing || !tracked) && !tracked?.running;
  const summary = conversations.find((c) => c.conversation_id === activeId);
  const title = advanced ? "Advanced and developer tools" : (summary?.title ?? turns[0]?.query ?? "New chat");
  const contextNames = selectedIds.map((id) => names.get(id) ?? "Deleted document");

  return (
    <div className={sidebarOpen ? "ws" : "ws ws-collapsed"}>
      {sidebarOpen ? (
        <>
          <Sidebar
            conversations={conversations}
            historyLoading={history.status === "loading"}
            historyError={history.status === "error" ? history.error : null}
            onRetryHistory={reloadHistory}
            activeId={advanced ? null : activeId}
            runningId={runningId}
            onNewChat={newChat}
            onOpen={openConversation}
            onRename={rename}
            onDelete={setConversationToDelete}
            onCollapse={() => setSidebarOpen(false)}
            docs={docs}
            docsError={docsRes.status === "error" ? docsRes.error : null}
            prepNotes={prepNotes}
            preparing={preparing}
            busy={busy}
            onUpload={(files) => void upload(files)}
            onPrepare={(id) => void prepareIds([id])}
            onDeleteDocument={setDocToDelete}
            advancedOpen={advanced}
            onAdvanced={() => navigate({ view: "advanced" })}
          />
          <button type="button" className="ws-scrim" aria-label="Close sidebar" onClick={() => setSidebarOpen(false)} />
        </>
      ) : null}

      <main
        className="ws-main"
        onKeyDown={(e) => {
          if (e.key === "Escape" && isNarrow()) setSidebarOpen(false);
        }}
      >
        <header className="topbar">
          {!sidebarOpen ? (
            <button
              type="button"
              className="icon-button"
              aria-label="Open sidebar"
              aria-expanded="false"
              title="Open sidebar"
              onClick={() => setSidebarOpen(true)}
            >
              <Icon name="menu" />
            </button>
          ) : null}
          <div className="topbar-title">
            <h1>{title}</h1>
            {!advanced ? (
              <p className="topbar-context" title={contextNames.join(", ")}>
                {contextNames.length ? `Searching: ${contextNames.join(", ")}` : "No documents selected"}
              </p>
            ) : null}
          </div>
          {advanced ? (
            <button type="button" className="secondary" onClick={() => navigate({ view: "chat", conversationId: activeId })}>
              Back to chat
            </button>
          ) : null}
        </header>

        {uploadNote ? (
          <p className="banner tone-info" role="status">
            {uploadNote}
          </p>
        ) : null}
        {error ? (
          <div className="notice notice-danger page-notice" role="alert">
            <span>{error}</span>
            <span className="notice-actions">
              <button type="button" className="secondary" onClick={refresh}>
                Refresh
              </button>
              <button type="button" className="secondary" onClick={() => setError(null)}>
                Dismiss
              </button>
            </span>
          </div>
        ) : null}

        {advancedSeen ? (
          <div className="advanced-scroll" hidden={!advanced}>
            <AdvancedTools
              health={health}
              reloadHealth={reloadHealth}
              backends={backends}
              reloadBackends={reloadBackends}
              docs={docs}
              docsStatus={docsRes.status}
              reloadDocs={reloadDocs}
              actionStore={actionStore}
              busy={busy}
              preparing={preparing}
              onUpload={(files) => void upload(files)}
              onDeleteDocument={setDocToDelete}
              onRefresh={refresh}
            />
          </div>
        ) : null}

        {!advanced ? (
          <>
            {showPrep ? (
              <PipelineTracker
                title={`Document ${preparing ? "preparation" : "preparation finished"}: ${names.get(prep.documentId) ?? "document"}`}
                note={preparing ? "Live · one request per step" : "Last preparation"}
                items={prepTracker(prep.events)}
              />
            ) : tracked ? (
              <PipelineTracker
                key={tracked.id.startsWith("local-") ? "pending" : tracked.id}
                title={`Question ${turns.indexOf(tracked) + 1}`}
                note={tracked.detached ? "Last reported state" : tracked.live ? "Live events" : "Recorded run"}
                items={queryTracker(tracked.stages, { detached: tracked.detached })}
              />
            ) : (
              <section className="tracker tracker-idle" aria-label="STAIR pipeline">
                <span className="tracker-title">Pipeline</span>
                <span className="tracker-note">Stages appear here when you ask a question.</span>
              </section>
            )}

            <div className="chat-scroll" ref={scrollRef}>
              <div className="chat-column">
                {loadingId === activeId && activeId && !turns.length ? (
                  <p className="muted">Loading conversation…</p>
                ) : (
                  <ConversationMessages
                    turns={turns}
                    names={names}
                    libraryIds={libraryIds}
                    trackedId={tracked?.id ?? null}
                    onTrack={setTrackedId}
                    onRetry={(turn) => void sendPrompt(turn.query, turn.documentIds, false)}
                    onRefresh={() => activeId && void loadConversation(activeId)}
                    onExample={(q) => {
                      setDraft(q);
                      document.getElementById("prompt")?.focus();
                    }}
                  />
                )}
              </div>
            </div>

            <div className="composer-dock">
              <Composer
                draft={draft}
                onDraft={setDraft}
                onSend={() => void sendPrompt(draft, selectedIds, true)}
                onStop={() => abortRef.current?.abort()}
                sending={sending && runningId === activeId}
                block={sendBlock}
                placeholder={
                  !readyCount
                    ? "Upload and prepare a PDF to start"
                    : selectedIds.length
                      ? "Ask about the selected documents…"
                      : "Select the documents to search, then ask"
                }
                docs={docs}
                selected={selected}
                prepNotes={prepNotes}
                onSelect={setSelected}
                onUpload={(files) => void upload(files)}
                uploadDisabled={busy || preparing}
              />
            </div>
          </>
        ) : null}
      </main>

      {docToDelete ? (
        <ConfirmDialog
          subject={docToDelete.original_filename}
          confirmation={deleteConfirmation(docToDelete)}
          onCancel={() => setDocToDelete(null)}
          onConfirm={() => {
            const id = docToDelete.document_id;
            setDocToDelete(null);
            void removeDocument(id);
          }}
        />
      ) : null}

      {conversationToDelete ? (
        <ConfirmDialog
          subject={conversationToDelete.title}
          subjectLabel="Conversation"
          confirmation={{
            title: "Delete this conversation?",
            lines: ["Its questions and answers are permanently removed. Your documents are not affected.", "This cannot be undone."],
            confirmLabel: "Delete conversation",
          }}
          onCancel={() => setConversationToDelete(null)}
          onConfirm={() => {
            const id = conversationToDelete.conversation_id;
            setConversationToDelete(null);
            void removeConversation(id);
          }}
        />
      ) : null}
    </div>
  );
}
