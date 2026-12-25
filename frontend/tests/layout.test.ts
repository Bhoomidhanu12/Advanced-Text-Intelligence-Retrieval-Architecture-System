// Static guard for the narrow-viewport fix. The project has no browser-test runner, so the real
// 320/375/768 px measurements are taken manually in headless Chrome (see the Phase C2 notes);
// this only protects the two pieces that make the fix work.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const read = (rel: string) => readFileSync(new URL(rel, import.meta.url), "utf-8");

test("the documents table is wrapped in a horizontally scrolling, keyboard-focusable region", () => {
  const app = read("../src/components/AdvancedTools.tsx");
  const wrap = app.indexOf('className="table-scroll"');
  const table = app.indexOf("<table>", wrap);
  const close = app.indexOf("</table>", table);
  assert.ok(wrap > 0 && table > wrap && close > table, "table must sit inside .table-scroll");
  assert.match(app.slice(wrap - 10, table), /role="region"[^>]*aria-label=[^>]*tabIndex=\{0\}/);
  assert.match(app.slice(close, close + 60), /<\/div>/);
});

test("the backend status table is wrapped the same way", () => {
  const src = read("../src/components/BackendStatusPanel.tsx");
  const wrap = src.indexOf('className="table-scroll"');
  const table = src.indexOf("<table>", wrap);
  const close = src.indexOf("</table>", table);
  assert.ok(wrap > 0 && table > wrap && close > table);
  assert.match(src.slice(close, close + 60), /<\/div>/);
});

test("every table in the app sits inside .table-scroll", () => {
  for (const f of ["../src/components/AdvancedTools.tsx", "../src/components/BackendStatusPanel.tsx"]) {
    const src = read(f);
    assert.equal(src.split("<table>").length, src.split('className="table-scroll"').length, f);
  }
});

test("the wrapper scrolls on x and the page is not clipped to hide the overflow", () => {
  const css = read("../src/styles.css");
  assert.match(css, /\.table-scroll\s*\{[^}]*overflow-x:\s*auto/);
  assert.doesNotMatch(css, /(^|\n)\s*(html|body|main)\s*\{[^}]*overflow-x:\s*hidden/);
  assert.doesNotMatch(css, /(^|\n)\s*(html|body|main)\s*\{[^}]*overflow:\s*hidden/);
});

test("the file input cannot be wider than its panel", () => {
  assert.match(read("../src/styles.css"), /input\[type="file"\]\s*\{\s*max-width:\s*100%/);
});
