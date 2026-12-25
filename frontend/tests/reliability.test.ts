import { test } from "node:test";
import assert from "node:assert/strict";
import { normalizeQaAnswer } from "../src/api.ts";
import { answerTitle, coverageBadge, reliabilityNotice, supportBadge } from "../src/reliabilityView.ts";

const claim = (status: string) => ({ claim_id: status, claim_text: status, support_status: status, citation_ids: [] });
const answer = (extra: Record<string, unknown>) => normalizeQaAnswer({ status: "answered", answer: "a", ...extra });

test("only a quotation is shown as coming from the source; nothing is called verified", () => {
  assert.equal(supportBadge("fully_supported").label, "Quoted from source");
  for (const status of ["unverified", "supported", "partial", "unknown", "something_new"]) {
    assert.equal(supportBadge(status).tone, "warn", status);
  }
  assert.equal(supportBadge("contradicted").label, "Contradicts source");
  assert.equal(supportBadge("unsupported").label, "Unsupported");
});

test("partial answers, unverified and withheld statements are all announced", () => {
  const a = answer({
    claims: [claim("fully_supported"), claim("unverified")],
    coverage: [
      { part: 1, text: "x", status: "answered" },
      { part: 2, text: "y", status: "no_evidence", reason: "No evidence was found for this part." },
    ],
    withheld_claims: [{ claim_text: "w", reason: "number not in source", support_status: "unsupported" }],
  });
  const notice = reliabilityNotice(a)!;
  assert.match(notice, /1 of 2 requested parts/);
  assert.match(notice, /1 of 2 statements are not verified/);
  assert.match(notice, /predates the current checks/);
  assert.match(notice, /1 generated statement could not be verified and is left out/);
  assert.equal(answerTitle("Answered", a), "Partial answer");
  assert.equal(coverageBadge("no_evidence").label, "No evidence found");
  assert.equal(a.withheld_claims![0].reason, "number not in source");
});

test("a fully quoted answer and an answer saved before these fields existed need no extra notice", () => {
  assert.equal(reliabilityNotice(answer({ claims: [claim("fully_supported")] })), null);
  const old = answer({});
  assert.deepEqual([old.coverage, old.withheld_claims], [[], []]);
  assert.equal(reliabilityNotice(old), null);
});

test("partly supported statements are announced and a complete answer keeps its title", () => {
  const partial = answer({ claims: [claim("partially_supported")] });
  assert.match(reliabilityNotice(partial)!, /1 of 1 statements are only partly supported/);
  assert.doesNotMatch(reliabilityNotice(partial)!, /predates/);
  assert.equal(answerTitle("Answered", answer({ claims: [claim("fully_supported")] })), "Answered");
  const withheld = answer({ withheld_claims: [{ claim_text: "w", reason: "r", physical_page_indices: [3], document_ids: ["d"] }] });
  assert.deepEqual(withheld.withheld_claims![0].physical_page_indices, [3]);
});
