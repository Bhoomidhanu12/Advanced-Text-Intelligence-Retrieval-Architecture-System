// How trustworthy each part of an answer is, in words. Pure: no React, no I/O.

import type { QaAnswer } from "./api.ts";

export type Badge = { label: string; tone: "ok" | "warn" | "muted" };

const SUPPORT: Record<string, Badge> = {
  fully_supported: { label: "Quoted from source", tone: "ok" },
  partially_supported: { label: "Partly quoted", tone: "warn" },
  unsupported: { label: "Unsupported", tone: "warn" },
  contradicted: { label: "Contradicts source", tone: "warn" },
  unverified: { label: "Not verified", tone: "warn" },
};

/** Anything not recognised (including older "supported" records) is shown as not verified. */
export function supportBadge(status: string): Badge {
  return SUPPORT[status] ?? { label: "Not verified", tone: "warn" };
}

const COVERAGE: Record<string, Badge> = {
  answered: { label: "Quoted evidence found", tone: "ok" },
  partially_answered: { label: "Partially answered", tone: "warn" },
  support_not_established: { label: "Support not established", tone: "warn" },
  no_evidence: { label: "No evidence found", tone: "muted" },
  not_answered: { label: "Not answered", tone: "muted" },
};

export function coverageBadge(status: string): Badge {
  return COVERAGE[status] ?? { label: "Unknown", tone: "muted" };
}

/** Replaces "Answered" when something that was asked for, or generated, is missing from the answer. */
export function answerTitle(title: string, a: Pick<QaAnswer, "status" | "coverage" | "withheld_claims">): string {
  if (a.status !== "answered") return title;
  const partial = (a.coverage ?? []).some((c) => c.status !== "answered") || (a.withheld_claims?.length ?? 0) > 0;
  return partial ? "Partial answer" : title;
}

/** One warning line for the top of an answer, or null when every shown statement is quoted and no part is missing. */
export function reliabilityNotice(a: Pick<QaAnswer, "claims" | "coverage" | "withheld_claims">): string | null {
  // Current answers only show fully or partly supported statements; older saved ones may hold more.
  const partly = a.claims.filter((c) => c.support_status === "partially_supported").length;
  const unchecked = a.claims.filter((c) => !["fully_supported", "partially_supported"].includes(c.support_status)).length;
  const open = (a.coverage ?? []).filter((c) => c.status !== "answered").length;
  const withheld = a.withheld_claims?.length ?? 0;
  const lines: string[] = [];
  if (open) lines.push(`${open} of ${a.coverage!.length} requested parts are not fully answered.`);
  if (partly) lines.push(`${partly} of ${a.claims.length} statements are only partly supported by the source.`);
  if (unchecked) lines.push(`This saved answer predates the current checks: ${unchecked} of ${a.claims.length} statements are not verified against the source.`);
  if (withheld) lines.push(`${withheld} generated ${withheld === 1 ? "statement" : "statements"} could not be verified and ${withheld === 1 ? "is" : "are"} left out of the answer.`);
  return lines.length ? lines.join(" ") : null;
}
