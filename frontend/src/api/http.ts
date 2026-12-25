// Transport: errors, base URL and the single fetch wrapper.
import { type ApiErrorBody } from "./types.ts";

export class ApiError extends Error {
  status: number;
  code: string | null;
  requestId: string | null;
  constructor(message: string, status: number, code: string | null, requestId: string | null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
  }
}

/** The real HTTP status of an API failure (0 = network failure); null for errors that are not ApiErrors. */
export function httpStatusOf(err: unknown): number | null {
  return err instanceof ApiError ? err.status : null;
}

/** Pure: build an ApiError from an HTTP status and an (already parsed, possibly absent) body. */
export function buildApiError(status: number, statusText: string, body: unknown): ApiError {
  const b = (body && typeof body === "object" ? body : {}) as ApiErrorBody;
  const env = b.error;
  let message = typeof env?.message === "string" && env.message ? env.message : "";
  if (!message && typeof b.detail === "string") message = b.detail;
  if (!message && Array.isArray(b.detail)) message = "Request validation failed";
  if (!message && [500, 502, 503, 504].includes(status) && !env) {
    // A dev proxy or reverse proxy answers with an empty 5xx when the backend is down or restarting.
    message = `The API did not return a valid response (HTTP ${status}). The backend may be down or restarting.`;
  }
  if (!message) message = statusText || `HTTP ${status}`;
  const requestId = typeof env?.details?.request_id === "string" ? env.details.request_id : null;
  if (requestId) message = `${message} (ref ${requestId})`;
  return new ApiError(message, status, typeof env?.code === "string" ? env.code : null, requestId);
}

export const NETWORK_ERROR_MESSAGE = "Cannot reach the API (is the backend running?)";

/**
 * Prefixes an API path with an optional base (the VITE_API_BASE build setting). Unset or empty means
 * same-origin "/api" (the dev proxy or a reverse proxy). A base must be an http(s) URL or an absolute
 * path; anything else is ignored rather than producing a half-working URL.
 */
export function resolveApiUrl(path: string, base: string | undefined | null): string {
  const b = (base ?? "").trim();
  if (!b || !/^(https?:\/\/|\/)/.test(b)) return path;
  return b.replace(/\/+$/, "") + path;
}

// import.meta.env is injected by the bundler; it is undefined under plain node (the unit tests).
export const API_BASE: string | undefined = import.meta.env?.VITE_API_BASE;

export async function request(input: string, init?: RequestInit): Promise<Response> {
  let res: Response;
  try {
    res = await fetch(resolveApiUrl(input, API_BASE), init);
  } catch {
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
  return res;
}

// ---------------------------------------------------------------- normalizers (pure, tolerant)
