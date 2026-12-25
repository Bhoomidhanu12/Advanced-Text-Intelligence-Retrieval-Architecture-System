import { useState } from "react";
import { documentFileUrl, type ConversationSummary, type DocumentSummary } from "../api";
import { documentIsReady, documentPrepLabel } from "../conversationView";
import { filterConversations, formatWhen } from "../workspaceView";
import Icon from "./Icon";

export type SidebarProps = {
  conversations: ConversationSummary[];
  historyLoading: boolean;
  historyError: string | null;
  onRetryHistory: () => void;
  activeId: string | null;
  runningId: string | null;
  onNewChat: () => void;
  onOpen: (id: string) => void;
  onRename: (id: string, title: string) => Promise<void>;
  onDelete: (conversation: ConversationSummary) => void;
  onCollapse: () => void;
  docs: DocumentSummary[];
  docsError: string | null;
  prepNotes: Record<string, string>;
  preparing: boolean;
  busy: boolean;
  onUpload: (files: File[]) => void;
  onPrepare: (id: string) => void;
  onDeleteDocument: (doc: DocumentSummary) => void;
  advancedOpen: boolean;
  onAdvanced: () => void;
};

export default function Sidebar(p: SidebarProps) {
  const [search, setSearch] = useState("");
  const [renaming, setRenaming] = useState<{ id: string; title: string } | null>(null);
  const items = filterConversations(p.conversations, search);

  async function saveRename() {
    if (!renaming) return;
    const { id, title } = renaming;
    setRenaming(null);
    if (title.trim()) await p.onRename(id, title);
  }

  return (
    <aside className="ws-sidebar" id="sidebar" aria-label="Conversations and documents">
      <div className="side-head">
        <p className="brand">STAIR</p>
        <button type="button" className="icon-button" aria-label="Collapse sidebar" title="Collapse sidebar" onClick={p.onCollapse}>
          <Icon name="panel" />
        </button>
      </div>
      <button type="button" className="new-chat" onClick={p.onNewChat}>
        <Icon name="plus" /> New chat
      </button>

      <label className="side-search">
        <Icon name="search" size={16} />
        <span className="sr-only">Search conversations</span>
        <input type="search" placeholder="Search conversations" value={search} onChange={(e) => setSearch(e.target.value)} />
      </label>

      <nav className="history" aria-label="Recent conversations">
        {p.historyError ? (
          <p className="error">
            History unavailable: {p.historyError}{" "}
            <button type="button" className="link-button" onClick={p.onRetryHistory}>
              Retry
            </button>
          </p>
        ) : null}
        {!p.historyError && !items.length ? (
          <p className="muted side-note">
            {p.historyLoading ? "Loading history…" : search ? "No conversation matches." : "No conversations yet."}
          </p>
        ) : null}
        <ul>
          {items.map((c) => (
            <li key={c.conversation_id} className={c.conversation_id === p.activeId ? "history-item active" : "history-item"}>
              {renaming?.id === c.conversation_id ? (
                <form
                  className="rename-form"
                  onSubmit={(e) => {
                    e.preventDefault();
                    void saveRename();
                  }}
                >
                  <input
                    autoFocus
                    aria-label="Conversation title"
                    maxLength={120}
                    value={renaming.title}
                    onChange={(e) => setRenaming({ id: c.conversation_id, title: e.target.value })}
                    onKeyDown={(e) => {
                      if (e.key === "Escape") setRenaming(null);
                    }}
                    onBlur={() => void saveRename()}
                  />
                </form>
              ) : (
                <>
                  <button
                    type="button"
                    className="history-open"
                    aria-current={c.conversation_id === p.activeId ? "page" : undefined}
                    onClick={() => p.onOpen(c.conversation_id)}
                  >
                    <span className="history-title">{c.title}</span>
                    <span className="history-when">
                      {c.running || c.conversation_id === p.runningId ? "Answering…" : formatWhen(c.updated_at)}
                    </span>
                  </button>
                  <span className="history-actions">
                    <button
                      type="button"
                      className="icon-button"
                      aria-label={`Rename ${c.title}`}
                      title="Rename"
                      onClick={() => setRenaming({ id: c.conversation_id, title: c.title })}
                    >
                      <Icon name="edit" size={15} />
                    </button>
                    <button
                      type="button"
                      className="icon-button"
                      aria-label={`Delete ${c.title}`}
                      title="Delete"
                      disabled={c.running || c.conversation_id === p.runningId}
                      onClick={() => p.onDelete(c)}
                    >
                      <Icon name="trash" size={15} />
                    </button>
                  </span>
                </>
              )}
            </li>
          ))}
        </ul>
      </nav>

      <section className="library" aria-label="Document library">
        <div className="library-head">
          <h2>
            Documents <span className="count">{p.docs.length}</span>
          </h2>
          <label className={`upload-button${p.busy || p.preparing ? " disabled" : ""}`}>
            <Icon name="upload" size={15} /> Upload PDF
            <input
              type="file"
              className="sr-only"
              accept="application/pdf,.pdf"
              multiple
              disabled={p.busy || p.preparing}
              onChange={(e) => {
                const files = Array.from(e.target.files ?? []);
                e.target.value = "";
                if (files.length) p.onUpload(files);
              }}
            />
          </label>
        </div>
        {p.docsError ? <p className="error">Could not load documents: {p.docsError}</p> : null}
        {!p.docsError && !p.docs.length ? <p className="muted side-note">No documents yet. Upload a PDF to begin.</p> : null}
        <ul>
          {p.docs.map((d) => (
            <li key={d.document_id} className="library-item">
              <a href={documentFileUrl(d.document_id)} target="_blank" rel="noreferrer" title={d.original_filename}>
                <Icon name="doc" size={15} />
                <span>{d.original_filename}</span>
              </a>
              <span className={documentIsReady(d) ? "doc-state ready" : "doc-state"}>{documentPrepLabel(d, p.prepNotes[d.document_id])}</span>
              <span className="library-actions">
                {!documentIsReady(d) && !p.preparing ? (
                  <button type="button" className="link-button" onClick={() => p.onPrepare(d.document_id)}>
                    Prepare
                  </button>
                ) : null}
                <button
                  type="button"
                  className="icon-button"
                  aria-label={`Delete document ${d.original_filename}`}
                  title="Delete document"
                  disabled={p.busy}
                  onClick={() => p.onDeleteDocument(d)}
                >
                  <Icon name="trash" size={15} />
                </button>
              </span>
            </li>
          ))}
        </ul>
      </section>

      <button type="button" className="advanced-link" aria-current={p.advancedOpen ? "page" : undefined} onClick={p.onAdvanced}>
        <Icon name="sliders" /> Advanced and developer tools
      </button>
    </aside>
  );
}
