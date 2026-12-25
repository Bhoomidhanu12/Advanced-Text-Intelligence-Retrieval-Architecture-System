import { test } from "node:test";
import assert from "node:assert/strict";
import { fetchHealth, resolveApiUrl } from "../src/api.ts";
import { fixture } from "./helpers.ts";

test("no base: the path is used unchanged (dev proxy / same-origin reverse proxy)", () => {
  for (const b of [undefined, null, "", "   "]) assert.equal(resolveApiUrl("/api/health", b), "/api/health");
});

test("an http(s) base or an absolute-path base is prefixed, with trailing slashes trimmed", () => {
  assert.equal(resolveApiUrl("/api/health", "https://api.example.org"), "https://api.example.org/api/health");
  assert.equal(resolveApiUrl("/api/health", "http://127.0.0.1:8000/"), "http://127.0.0.1:8000/api/health");
  assert.equal(resolveApiUrl("/api/health", "https://example.org/app//"), "https://example.org/app/api/health");
  assert.equal(resolveApiUrl("/api/health", "/backend"), "/backend/api/health");
});

test("a malformed base is ignored, never turned into a half-working URL", () => {
  for (const b of ["example.org", "ftp://x", "api", "javascript:alert(1)"]) assert.equal(resolveApiUrl("/api/health", b), "/api/health", b);
});

test("under node (no bundler env) requests keep their relative /api path", async () => {
  const seen: string[] = [];
  globalThis.fetch = (async (input: RequestInfo | URL) => {
    seen.push(String(input));
    return new Response(JSON.stringify(fixture("health_mock.json")), { status: 200, headers: { "content-type": "application/json" } });
  }) as typeof fetch;
  await fetchHealth();
  assert.deepEqual(seen, ["/api/health"]);
});
