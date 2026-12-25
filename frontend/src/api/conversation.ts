// Conversations and the live pipeline.
import { API_BASE, ApiError, NETWORK_ERROR_MESSAGE, buildApiError, request, resolveApiUrl } from "./http.ts";
import { isObject, num, str } from "./normalize.ts";
import { type QaAnswer, normalizeQaAnswer } from "./qa.ts";

// ---------------------------------------------------------------- conversation + live pipeline

export const CONVERSATION_URL = "/api/conversation";

export type PipelineStageStatus = "pending" | "running" | "completed" | "failed" | "skipped";

export type PipelineStageEvent = {
  event: "stage";
  stage: string;
  label: string | null;
  status: PipelineStageStatus | string;
  started_at: string | null;
  ended_at: string | null;
  duration_ms: number | null;
  metadata: Record<string, unknown>;
  error_code: string | null;
  error: string | null;
};

export type SelectedDocument = { document_id: string; filename: string };

export type ConversationTurn = {
  document_ids: string[];
  documents: SelectedDocument[];
  turn_id: string;
  query: string;
  retrieval_query: string;
  created_at: string;
  answer: QaAnswer | null;
  error_code: string | null;
  error: string | null;
  stages: PipelineStageEvent[];
};

export type ConversationActiveRun = {
  query: string;
  document_ids: string[];
  documents: SelectedDocument[];
  turn_id: string | null;
  status: string;
  stages: PipelineStageEvent[];
  error_code: string | null;
  error: string | null;
  answer: QaAnswer | null;
};

export type ConversationSummary = {
  conversation_id: string;
  title: string;
  created_at: string;
  updated_at: string;
  turn_count: number;
  running: boolean;
};

export type ConversationSnapshot = {
  conversation_id: string;
  title: string | null;
  created_at: string;
  updated_at: string;
  turns: ConversationTurn[];
  active_run_id: string | null;
  active_run: ConversationActiveRun | null;
};

export type ConversationEvent = {
  event: string;
  conversation_id?: string;
  turn_id?: string;
  stages?: PipelineStageEvent[];
  stage?: string;
  label?: string | null;
  status?: string;
  started_at?: string | null;
  ended_at?: string | null;
  duration_ms?: number | null;
  metadata?: Record<string, unknown>;
  error_code?: string | null;
  error?: string | null;
  status_code?: number;
  answer?: unknown;
  documents?: SelectedDocument[];
};

function normalizeSelectedDocuments(raw: unknown): SelectedDocument[] {
  if (!Array.isArray(raw)) return [];
  return raw.filter(isObject).flatMap((d) => {
    const id = str(d.document_id);
    return id ? [{ document_id: id, filename: str(d.filename) ?? id }] : [];
  });
}

function normalizeStageEvent(raw: unknown): PipelineStageEvent | null {
  if (!isObject(raw) || typeof raw.stage !== "string") return null;
  const meta = isObject(raw.metadata) ? raw.metadata : {};
  return {
    event: "stage",
    stage: raw.stage,
    label: str(raw.label),
    status: str(raw.status) ?? "pending",
    started_at: str(raw.started_at),
    ended_at: str(raw.ended_at),
    duration_ms: num(raw.duration_ms),
    metadata: meta,
    error_code: str(raw.error_code),
    error: str(raw.error),
  };
}

export function normalizeConversationEvent(raw: unknown): ConversationEvent | null {
  if (!isObject(raw) || typeof raw.event !== "string") return null;
  const stages = Array.isArray(raw.stages)
    ? raw.stages.map(normalizeStageEvent).filter((s): s is PipelineStageEvent => s !== null)
    : undefined;
  return {
    event: raw.event,
    conversation_id: str(raw.conversation_id) ?? undefined,
    turn_id: str(raw.turn_id) ?? undefined,
    stages,
    stage: str(raw.stage) ?? undefined,
    label: str(raw.label),
    status: str(raw.status) ?? undefined,
    started_at: str(raw.started_at),
    ended_at: str(raw.ended_at),
    duration_ms: num(raw.duration_ms),
    metadata: isObject(raw.metadata) ? raw.metadata : undefined,
    error_code: str(raw.error_code),
    error: str(raw.error),
    status_code: num(raw.status_code) ?? undefined,
    answer: raw.answer,
    documents: Array.isArray(raw.documents) ? normalizeSelectedDocuments(raw.documents) : undefined,
  };
}

export function normalizeConversationSnapshot(raw: unknown): ConversationSnapshot {
  if (!isObject(raw) || typeof raw.conversation_id !== "string") {
    throw new ApiError("Unexpected conversation snapshot.", 200, "invalid_response", null);
  }
  const turnsRaw = Array.isArray(raw.turns) ? raw.turns : [];
  const turns: ConversationTurn[] = turnsRaw.filter(isObject).map((t) => ({
    turn_id: str(t.turn_id) ?? "",
    query: str(t.query) ?? "",
    retrieval_query: str(t.retrieval_query) ?? "",
    created_at: str(t.created_at) ?? "",
    document_ids: Array.isArray(t.document_ids) ? t.document_ids.filter((x): x is string => typeof x === "string") : [],
    documents: normalizeSelectedDocuments(t.documents),
    answer: t.answer ? normalizeQaAnswer(t.answer) : null,
    error_code: str(t.error_code),
    error: str(t.error),
    stages: Array.isArray(t.stages)
      ? t.stages.map(normalizeStageEvent).filter((s): s is PipelineStageEvent => s !== null)
      : [],
  }));
  let active: ConversationActiveRun | null = null;
  if (isObject(raw.active_run)) {
    active = {
      query: str(raw.active_run.query) ?? "",
      document_ids: Array.isArray(raw.active_run.document_ids)
        ? raw.active_run.document_ids.filter((x): x is string => typeof x === "string")
        : [],
      documents: normalizeSelectedDocuments(raw.active_run.documents),
      turn_id: str(raw.active_run.turn_id),
      status: str(raw.active_run.status) ?? "idle",
      stages: Array.isArray(raw.active_run.stages)
        ? raw.active_run.stages.map(normalizeStageEvent).filter((s): s is PipelineStageEvent => s !== null)
        : [],
      error_code: str(raw.active_run.error_code),
      error: str(raw.active_run.error),
      answer: raw.active_run.answer ? normalizeQaAnswer(raw.active_run.answer) : null,
    };
  }
  return {
    conversation_id: raw.conversation_id,
    title: str(raw.title),
    created_at: str(raw.created_at) ?? "",
    updated_at: str(raw.updated_at) ?? "",
    turns,
    active_run_id: str(raw.active_run_id),
    active_run: active,
  };
}

export function documentFileUrl(documentId: string, physicalPageIndex?: number | null): string {
  const path = `/api/documents/${encodeURIComponent(documentId)}/file`;
  const url = resolveApiUrl(path, API_BASE);
  if (physicalPageIndex == null) return url;
  return `${url}#page=${physicalPageIndex + 1}`;
}

export async function createConversation(): Promise<{ conversation_id: string; created_at: string }> {
  const res = await request(CONVERSATION_URL, { method: "POST" });
  const body = await res.json();
  if (!isObject(body) || typeof body.conversation_id !== "string") {
    throw new ApiError("Unexpected conversation create response.", 200, "invalid_response", null);
  }
  return { conversation_id: body.conversation_id, created_at: str(body.created_at) ?? "" };
}

export function normalizeConversationSummary(raw: unknown): ConversationSummary | null {
  if (!isObject(raw) || typeof raw.conversation_id !== "string") return null;
  return {
    conversation_id: raw.conversation_id,
    title: str(raw.title) ?? "Untitled conversation",
    created_at: str(raw.created_at) ?? "",
    updated_at: str(raw.updated_at) ?? "",
    turn_count: num(raw.turn_count) ?? 0,
    running: raw.running === true,
  };
}

export async function listConversations(): Promise<ConversationSummary[]> {
  const res = await request(CONVERSATION_URL);
  const body = await res.json();
  if (!isObject(body) || !Array.isArray(body.conversations)) {
    throw new ApiError("Unexpected conversation list response.", 200, "invalid_response", null);
  }
  return body.conversations.map(normalizeConversationSummary).filter((c): c is ConversationSummary => c !== null);
}

export async function renameConversation(conversationId: string, title: string): Promise<void> {
  await request(`${CONVERSATION_URL}/${encodeURIComponent(conversationId)}`, {
    method: "PATCH",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ title }),
  });
}

export async function deleteConversation(conversationId: string): Promise<void> {
  await request(`${CONVERSATION_URL}/${encodeURIComponent(conversationId)}`, { method: "DELETE" });
}

export async function getConversation(conversationId: string, signal?: AbortSignal): Promise<ConversationSnapshot> {
  const res = await request(`${CONVERSATION_URL}/${encodeURIComponent(conversationId)}`, { signal });
  return normalizeConversationSnapshot(await res.json());
}

export async function startConversationPoll(
  conversationId: string,
  query: string,
  documentIds: string[],
  signal?: AbortSignal,
): Promise<void> {
  const res = await request(`${CONVERSATION_URL}/${encodeURIComponent(conversationId)}/ask?mode=poll`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ query, document_ids: documentIds }),
    signal,
  });
  if (res.status !== 202 && res.status !== 200) {
    throw new ApiError("Conversation poll start failed.", res.status, "conversation_poll_failed", null);
  }
}

export async function askConversationSse(
  conversationId: string,
  query: string,
  documentIds: string[],
  onEvent: (event: ConversationEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  let res: Response;
  try {
    res = await fetch(resolveApiUrl(`${CONVERSATION_URL}/${encodeURIComponent(conversationId)}/ask`, API_BASE), {
      method: "POST",
      headers: { "content-type": "application/json", accept: "text/event-stream" },
      body: JSON.stringify({ query, document_ids: documentIds }),
      signal,
    });
  } catch (err) {
    if (signal?.aborted) throw err;
    throw new ApiError(NETWORK_ERROR_MESSAGE, 0, "network_error", null);
  }
  if (!res.ok) {
    let body: unknown = null;
    try {
      body = await res.json();
    } catch {
      body = null;
    }
    throw buildApiError(res.status, res.statusText, body);
  }
  const ctype = res.headers.get("content-type") ?? "";
  if (!ctype.includes("text/event-stream") || !res.body) {
    throw new ApiError("The conversation endpoint did not return an event stream.", res.status, "sse_unavailable", null);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split("\n\n");
    buffer = parts.pop() ?? "";
    for (const part of parts) {
      const line = part.split("\n").find((l) => l.startsWith("data:"));
      if (!line) continue;
      const parsed = normalizeConversationEvent(JSON.parse(line.slice(5).trim()));
      if (parsed) onEvent(parsed);
    }
  }
}
