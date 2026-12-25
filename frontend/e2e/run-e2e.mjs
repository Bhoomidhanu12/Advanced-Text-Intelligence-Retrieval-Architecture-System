// Real-browser end-to-end check: headless Chrome -> Vite dev server -> FastAPI.
//
//   node e2e/run-e2e.mjs [outDir]          (from frontend/; needs Chrome/Edge and a Python with the backend deps)
//
// Modes (E2E_BACKEND). The default, `mock`, is unchanged: this script starts e2e/mock_server.py itself.
//   mock         MOCK backends; asserts they are labelled MOCK. Proves wiring and UI behaviour only.
//   real         EXPECTS real backends and fails on any MOCK label. Needs E2E_EXTERNAL=1 (the caller starts the
//                one FastAPI app, on 127.0.0.1:8000) and E2E_PDF=<pdf to upload>. Model-touching waits are long.
//   unavailable  EXPECTS unavailable model backends (server started with unloadable model ids): checks that the UI
//                reports them and that nothing is substituted. Needs E2E_EXTERNAL=1 and E2E_PDF too.
// Other settings: E2E_WEB_PORT (5175), E2E_QUERIES=<json file: search, qa, agent, extra_qa:[{label,text}]>,
// E2E_SLOW_MS (real-mode wait for model loads/generation), E2E_NO_SANDBOX=1 (headless Chrome as root), CHROME.
// The script binds nothing publicly: Vite and the browser use 127.0.0.1/localhost only.
//
// It drives the actual React UI: upload, parse, chunk/BM25/dense, the four search modes, grounded QA,
// citation -> evidence -> chunk inspection, agentic QA, the saved trace, a document delete and the
// responsive layout. It uses mock backends, so a pass proves wiring and UI behaviour only. It says
// nothing about real-model quality. Servers it starts are stopped at the end.
import { spawn, execSync } from "node:child_process";
import { existsSync, mkdirSync, writeFileSync, mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve, dirname, basename } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const frontend = resolve(here, "..");
const outDir = resolve(process.argv[2] ?? join(tmpdir(), "stair-e2e-out"));
mkdirSync(outDir, { recursive: true });
const work = mkdtempSync(join(tmpdir(), "stair-e2e-"));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const API_PORT = 8000; // the Vite proxy in vite.config.ts targets this port
const WEB_PORT = Number(process.env.E2E_WEB_PORT ?? 5175);
const BACKEND = process.env.E2E_BACKEND ?? "mock"; // mock | real | unavailable
const EXTERNAL = process.env.E2E_EXTERNAL === "1"; // the caller runs the (single) FastAPI app
if (!["mock", "real", "unavailable"].includes(BACKEND)) throw new Error(`E2E_BACKEND must be mock|real|unavailable, got ${BACKEND}`);
if (BACKEND !== "mock" && !EXTERNAL) throw new Error(`E2E_BACKEND=${BACKEND} requires E2E_EXTERNAL=1 (this script never starts real backends)`);
if (EXTERNAL && !process.env.E2E_PDF) throw new Error("E2E_EXTERNAL=1 requires E2E_PDF=<path of a PDF to upload>");
// Waits that touch a model (load, embed, rerank, generate) are long on a real runtime and short for mocks.
const SLOW = BACKEND === "real" ? Number(process.env.E2E_SLOW_MS ?? 900000) : 20000;
const Q = {
  search: "retrieval lexical dense ranking",
  qa: "What does retrieval use for ranking?",
  agent: "Compare lexical matching and budget planning",
  extra_qa: [],
  ...(process.env.E2E_QUERIES ? JSON.parse(readFileSync(process.env.E2E_QUERIES, "utf8")) : {}),
};
const rootUser = typeof process.getuid === "function" && process.getuid() === 0;
const CDP_PORT = 9341;

const pyCandidates = [process.env.PYTHON, join(frontend, "..", "backend", ".venv", "Scripts", "python.exe"), join(frontend, "..", "backend", ".venv", "bin", "python"), "python"].filter(Boolean);
const python = pyCandidates.find((p) => p === "python" || existsSync(p));
const chromeCandidates = [process.env.CHROME, "/usr/bin/google-chrome-stable", "/usr/bin/chromium-browser", "C:/Program Files/Google/Chrome/Application/chrome.exe", "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe", "/usr/bin/google-chrome", "/usr/bin/chromium"].filter(Boolean);
const chromePath = chromeCandidates.find((p) => existsSync(p));
if (!chromePath) throw new Error("No Chrome/Edge found (set CHROME=...)");

const procs = [];
function start(cmd, args, opts = {}) {
  const p = spawn(cmd, args, { stdio: "ignore", ...opts });
  procs.push(p);
  return p;
}
function stopAll() {
  for (const p of procs) {
    try {
      if (process.platform === "win32") execSync(`taskkill /PID ${p.pid} /T /F`, { stdio: "ignore" });
      else p.kill("SIGTERM");
    } catch {}
  }
}
process.on("exit", stopAll);

const results = [];
let lastExecId = null; // execution id of the agentic run in step 10
const consoleErrors = [];
function record(name, ok, detail = "", skipped = false) {
  results.push({ name, ok, detail, ...(skipped ? { skipped: true } : {}) });
  console.log(`${skipped ? "SKIP" : ok ? "PASS" : "FAIL"}  ${name}${detail ? "  — " + detail : ""}`);
}
const skip = (name, why) => record(name, true, why, true); // recorded, never silently dropped

async function waitHttp(url, ms = 30000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) {
    try { if ((await fetch(url)).ok) return true; } catch {}
    await sleep(300);
  }
  return false;
}

const pdfPath = EXTERNAL ? resolve(process.env.E2E_PDF) : join(work, "sample.pdf");
if (EXTERNAL && !existsSync(pdfPath)) throw new Error(`E2E_PDF not found: ${pdfPath}`);
const pdfName = basename(pdfPath);
let backend = EXTERNAL ? null : start(python, [join(here, "mock_server.py"), join(work, "data"), String(API_PORT), pdfPath]);
// --host 127.0.0.1 keeps the dev server off every other interface (the proxy target is 127.0.0.1:8000 too).
start(process.execPath, [join(frontend, "node_modules", "vite", "bin", "vite.js"), "--host", "127.0.0.1", "--port", String(WEB_PORT), "--strictPort"], { cwd: frontend });
if (!(await waitHttp(`http://127.0.0.1:${API_PORT}/api/health`))) throw new Error("backend did not start");
if (!(await waitHttp(`http://127.0.0.1:${WEB_PORT}/`))) throw new Error("vite did not start");
start(chromePath, ["--headless=new", `--remote-debugging-port=${CDP_PORT}`, `--user-data-dir=${join(work, "chrome")}`, "--no-first-run", "--window-size=1280,1000",
  ...(rootUser || process.env.E2E_NO_SANDBOX === "1" ? ["--no-sandbox", "--disable-dev-shm-usage"] : []), "about:blank"]);

let targets;
for (let i = 0; i < 160; i++) {
  try { targets = await (await fetch(`http://127.0.0.1:${CDP_PORT}/json`)).json(); if (targets.find((t) => t.type === "page")) break; } catch {}
  await sleep(250);
}
const ws = new WebSocket(targets.find((t) => t.type === "page").webSocketDebuggerUrl);
await new Promise((r) => (ws.onopen = r));
let nextId = 0;
const pending = new Map();
ws.onmessage = (m) => {
  const d = JSON.parse(m.data);
  if (d.id && pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); }
  if (d.method === "Runtime.exceptionThrown") consoleErrors.push("exception: " + JSON.stringify(d.params.exceptionDetails?.text ?? ""));
  if (d.method === "Runtime.consoleAPICalled" && d.params.type === "error") consoleErrors.push("console.error: " + JSON.stringify(d.params.args?.map((a) => a.value ?? a.description)).slice(0, 200));
};
const send = (method, params = {}) => new Promise((r) => { const id = ++nextId; pending.set(id, r); ws.send(JSON.stringify({ id, method, params })); });
const ev = async (expression) => {
  const r = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
  if (r.result?.exceptionDetails) throw new Error("page eval failed: " + JSON.stringify(r.result.exceptionDetails.exception?.description ?? r.result.exceptionDetails.text).slice(0, 300));
  return r.result?.result?.value;
};
async function until(expr, what, ms = 20000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) {
    try { if (await ev(expr)) return true; } catch {}
    await sleep(250);
  }
  throw new Error(`timeout waiting for: ${what}`);
}
async function shot(name) {
  const r = await send("Page.captureScreenshot", { format: "png", captureBeyondViewport: true });
  writeFileSync(join(outDir, `${name}.png`), Buffer.from(r.result.data, "base64"));
}
async function step(name, fn) {
  try {
    const detail = await fn();
    if (detail && typeof detail === "object" && "skip" in detail) record(name, true, detail.skip, true);
    else record(name, true, typeof detail === "string" ? detail : "");
  } catch (e) {
    record(name, false, String(e.message ?? e).slice(0, 300));
    try { await shot(`FAIL-${name.replace(/\W+/g, "_")}`); } catch {}
  }
}

// The page has two tables (backend status first); the documents table is the one with a Pipeline column.
const DT = `[...document.querySelectorAll('table')].find(t=>/Pipeline/.test(t.innerText))`;
const P = (id) => `document.querySelector('[aria-labelledby=${id}]')`;
const setText = (sel, value) => ev(`(()=>{const el=${sel};const proto=el.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:HTMLInputElement.prototype;Object.getOwnPropertyDescriptor(proto,'value').set.call(el,${JSON.stringify(value)});el.dispatchEvent(new Event('input',{bubbles:true}));})()`);
const clickText = (scope, re, tag = "button") => ev(`(()=>{const b=[...(${scope}).querySelectorAll('${tag}')].find(b=>${re}.test(b.textContent)&&!b.disabled);if(!b)throw new Error('no enabled ${tag} matching '+${re});b.click();return true})()`);
const text = (scope) => ev(`(${scope}).innerText`);

await send("Runtime.enable"); await send("Page.enable"); await send("DOM.enable");
await send("Emulation.setDeviceMetricsOverride", { width: 1280, height: 1000, deviceScaleFactor: 1, mobile: false });
await send("Page.navigate", { url: `http://127.0.0.1:${WEB_PORT}/#advanced` });

await step(`1 app loads; API health ok; backend status labels match mode '${BACKEND}'`, async () => {
  await until(`document.body.innerText.includes('Documents')&&/ok/i.test(document.body.innerText)`, "health");
  if (BACKEND === "mock") await until(`/MOCK|mock/.test(document.body.innerText)`, "mock label");
  if (BACKEND === "real") {
    await until(`/Real \\(configured\\)|Real · model loaded/.test(document.body.innerText)`, "real backend label", 60000);
    if (await ev(`/MOCK|UNAVAILABLE/.test(document.body.innerText)`)) throw new Error("real mode shows a MOCK or UNAVAILABLE backend");
  }
  if (BACKEND === "unavailable") {
    // Missing dependencies report UNAVAILABLE at once; installed dependencies with an unloadable model id report
    // "Real (configured)" until the first load attempt fails (checked in 6u). Either way nothing may be MOCK.
    await until(`/UNAVAILABLE|Real \\(configured\\)/.test(document.body.innerText)`, "unavailable or configured-not-loaded label", 60000);
    if (await ev(`/MOCK/.test(document.body.innerText)`)) throw new Error("a MOCK label appeared: nothing may be substituted");
  }
  await shot("01-loaded");
});

await step("2 empty state is shown before any upload", async () => {
  if (!(await ev(`/No documents yet/.test(document.body.innerText)`))) throw new Error("no empty-state text");
});

await step("3 upload a PDF through the UI", async () => {
  const doc = await send("DOM.getDocument", { depth: 1 });
  const node = await send("DOM.querySelector", { nodeId: doc.result.root.nodeId, selector: "#advanced-upload" });
  await send("DOM.setFileInputFiles", { files: [pdfPath], nodeId: node.result.nodeId });
  await sleep(300);
  await clickText(`document.querySelector("#advanced-upload-form")`, /^Upload/);
  await until(`(${DT})?.querySelector('tbody tr td')?.innerText.includes(${JSON.stringify(pdfName)})`, "document row");
  await until(`/ready/.test((${DT})?.querySelector('td.status')?.innerText??'')`, "status ready");
  if ((await ev(`document.querySelector("#advanced-upload").value`)) !== "") throw new Error("file input still shows the uploaded file");
  await shot("03-uploaded");
});

await step("4 parse from the row; 'Last parse' appears", async () => {
  await clickText(`(${DT}).querySelector('tbody')`, /^Parse$/);
  await until(`/Last parse/.test(document.body.innerText)`, "last parse panel");
});

await step("5 chunk (BM25 built with it)", async () => {
  await clickText(`document.querySelector('.doc-actions')`, /^Chunk/);
  await until(`/Chunk[^\\n]*:/.test(document.querySelector('.action-result')?.innerText??'')`, "chunk result");
  await clickText(`document.querySelector('.action-result')`, /^Dismiss/);
});

if (BACKEND === "unavailable") {
  await step("6u dense indexing cannot succeed and says so (nothing substituted)", async () => {
    // Two legitimate unavailable states: (a) the backend is already known unavailable (dependencies missing) and the
    // UI disables the action with a reason; (b) it is configured but the model fails to load when first used.
    const enabled = await ev(`[...document.querySelector('.doc-actions').querySelectorAll('button')].some(b=>/dense index/i.test(b.textContent)&&!b.disabled)`);
    let path;
    if (enabled) {
      path = "load attempt failed";
      await clickText(`document.querySelector('.doc-actions')`, /dense index/i);
      await until(`document.querySelector('.action-result')&&/dense|embedding|unavailable|503/i.test(document.querySelector('.action-result').innerText)`, "dense failure result", SLOW);
    } else {
      path = "blocked up front by the UI gate";
      await until(`/Embedding backend is unavailable/.test(document.querySelector('.doc-actions').innerText)`, "reason for the disabled dense action");
    }
    const t = await text(`document.querySelector('.doc-actions')`);
    if (/MOCK/.test(t)) throw new Error("dense build mentions MOCK: a double must not be substituted");
    if (/Dense index (built|up to date)/i.test(t)) throw new Error("dense index reported as built with an unavailable backend");
    await shot("06u-dense-unavailable");
    // After the failed load attempt the Backends panel must say UNAVAILABLE (the failure is remembered, not retried silently)
    await send("Page.reload");
    await until(`/UNAVAILABLE/.test(document.body.innerText)`, "UNAVAILABLE after the failed load", 60000);
    if (await ev(`/MOCK/.test(document.body.innerText)`)) throw new Error("a MOCK label appeared after the failure");
    await shot("06u-backends-unavailable");
    return `${path}: ` + t.replace(/\s+/g, " ").slice(0, 180);
  });
} else {
await step(BACKEND === "real" ? "6 build dense index (real MiniLM)" : "6 build dense index (mock vectors labelled)", async () => {
  await clickText(`document.querySelector('.doc-actions')`, /dense index/i);
  await until(`document.querySelector('.action-result')&&/dense/i.test(document.querySelector('.action-result').innerText)`, "dense result", SLOW);
  const t = await text(`document.querySelector('.doc-actions')`);
  if (BACKEND === "mock" && !/MOCK|mock/.test(t)) throw new Error("dense result does not say mock");
  if (BACKEND === "real" && /MOCK/.test(t)) throw new Error("real mode: dense result says MOCK");
  await clickText(`document.querySelector('.action-result')`, /^Dismiss/);
  await until(`/recorded/i.test((${DT}).querySelector('tbody').innerText)`, "pipeline recorded");
  await shot("06-indexed");
});
}

const SEARCH_MODES = BACKEND === "unavailable" ? ["BM25", "Dense"] : ["BM25", "Dense", "Hybrid", "Rerank"];
for (const [i, mode] of SEARCH_MODES.entries()) {
  if (BACKEND === "unavailable" && mode === "Dense") {
    await step("7u Dense search reports the unavailable backend; BM25 still works", async () => {
      await setText(`${P("search-h")}.querySelector('input[type=search]')`, Q.search);
      await ev(`[...${P("search-h")}.querySelectorAll('input[type=radio]')].find(x=>/Dense/i.test(x.parentElement.textContent)).click()`);
      await sleep(150);
      await clickText(P("search-h"), /^Search$/);
      await until(`!!${P("search-h")}.querySelector('[role=alert]')`, "dense error alert", SLOW);
      if (await ev(`${P("search-h")}.querySelectorAll('ol.results > li').length`)) throw new Error("dense search returned results with an unavailable embedding backend");
      await shot("07u-dense-error");
      return (await text(`${P("search-h")}.querySelector('[role=alert]')`)).replace(/\s+/g, " ").slice(0, 200);
    });
    continue;
  }
  await step(`7.${i + 1} search mode ${mode} returns inspectable results`, async () => {
    await setText(`${P("search-h")}.querySelector('input[type=search]')`, Q.search);
    await ev(`(()=>{const r=[...${P("search-h")}.querySelectorAll('input[type=radio]')];const l=r.find(x=>new RegExp('${mode}','i').test(x.parentElement.textContent));if(!l)throw new Error('no ${mode} radio');l.click()})()`);
    await sleep(150);
    await clickText(P("search-h"), /^Search$/);
    await until(`/\\d+ results? ·/.test(${P("search-h")}.innerText)&&!/Searching/.test(${P("search-h")}.innerText)`, "search outcome", SLOW);
    const n = await ev(`${P("search-h")}.querySelectorAll('ol.results > li').length`);
    if (await ev(`!!${P("search-h")}.querySelector('[role=alert]')`)) throw new Error("search showed an error");
    if (n === 0 && !(await ev(`/No matching chunks/.test(${P("search-h")}.innerText)`))) throw new Error("0 results without an empty-state message");
    const labelled = await ev(`/MOCK/i.test(${P("search-h")}.innerText)`);
    if (BACKEND === "real" && labelled) throw new Error("real mode: search results carry a MOCK label");
    if (BACKEND === "mock" && !labelled && mode !== "BM25") throw new Error("mock backend not labelled in search results");
    // mock dense vectors are hash noise: the dense retriever drops non-positive cosine, so 0 hits is legitimate here
    if (n === 0 && (BACKEND === "real" || mode !== "Dense")) throw new Error(`${mode} returned no results for a query that BM25 matches`);
    await shot(`07-search-${mode.toLowerCase()}`);
    return `${n} result(s)`;
  });
}

if (BACKEND !== "unavailable") await step("7.5 expand a search result and open its source chunk", async () => {
  await clickText(`${P("search-h")}.querySelector('ol.results > li')`, /^Details$/);
  await until(`[...${P("search-h")}.querySelectorAll('button')].some(b=>/Inspect source chunk/.test(b.textContent))`, "details expanded");
  await clickText(`${P("search-h")}.querySelector('ol.results > li')`, /Inspect source chunk/);
  await until(`!!${P("search-h")}.querySelector('.source-evidence .chunk-text')`, "source chunk text");
  await shot("07-search");
});

const MAIN = BACKEND !== "unavailable";
let qaAnswered = BACKEND === "mock"; // real mode: an abstention is a legitimate outcome, so later QA steps depend on it
const QA_HEADLINE = /Answered|Insufficient evidence|Conflicting evidence|Answer generation failed/;
async function askQa(question, shotName) {
  await setText(`${P("qa-h")}.querySelector('textarea')`, question);
  await clickText(P("qa-h"), /^Ask$/);
  let loadingSeen = false;
  const t0 = Date.now();
  while (Date.now() - t0 < 4000 && !loadingSeen) { // the busy state is part of what is validated
    loadingSeen = await ev(`/Retrieving evidence and generating an answer/.test(${P("qa-h")}.innerText)`);
    if (!loadingSeen) await sleep(100);
  }
  if (loadingSeen) await shot(`${shotName}-loading`);
  await until(`${QA_HEADLINE}.test(${P("qa-h")}.innerText)&&!/Retrieving evidence and generating/.test(${P("qa-h")}.innerText)`, "qa result", SLOW);
  const t = await text(P("qa-h"));
  return { t, loadingSeen, headline: (t.match(QA_HEADLINE) ?? [""])[0] };
}
if (MAIN) await step("8 grounded QA answers with claims and citations", async () => {
  const { t, loadingSeen, headline } = await askQa(Q.qa, "08-qa");
  if (BACKEND === "mock" && !/Answered/.test(t)) throw new Error("QA headline is not Answered: " + t.slice(0, 200));
  if (/\bverified\b/i.test(t.replace(/not a verification/i, ""))) throw new Error("QA text uses 'verified'");
  if (BACKEND === "mock" && !/MOCK/i.test(t)) throw new Error("QA does not label the mock LLM");
  if (BACKEND === "real") {
    if (/MOCK/.test(t)) throw new Error("real mode: QA output carries a MOCK label");
    if (await ev(`!!${P("qa-h")}.querySelector('[role=alert]')`)) throw new Error("QA showed an error alert: " + t.slice(0, 200));
    if (!loadingSeen) throw new Error("the busy state ('Retrieving evidence and generating') was never shown");
    qaAnswered = /Answered/.test(headline) && /Claims \(/.test(t);
  }
  await shot("08-qa");
  return `status shown: ${headline}${BACKEND === "real" ? "; busy state seen" : ""}`;
});
if (BACKEND === "real") {
  for (const [k, ex] of (Q.extra_qa ?? []).entries()) {
    await step(`8x.${k + 1} extra QA prompt (${ex.label}): the UI shows a status, not a crash`, async () => {
      const { t, headline } = await askQa(ex.text, `08x${k + 1}-${ex.label}`);
      if (/MOCK/.test(t)) throw new Error("MOCK label in real mode");
      if (await ev(`!!${P("qa-h")}.querySelector('[role=alert]')`)) throw new Error("QA error alert: " + t.slice(0, 200));
      await shot(`08x${k + 1}-${ex.label}`);
      // Reporting only: this step does not judge whether the status is semantically right.
      return `${ex.label}: ${headline}`;
    });
  }
}
if (BACKEND === "unavailable") await step("8u grounded QA reports a backend failure; no answer is produced", async () => {
  await setText(`${P("qa-h")}.querySelector('textarea')`, Q.qa);
  await clickText(P("qa-h"), /^Ask$/);
  await until(`!!${P("qa-h")}.querySelector('[role=alert]')`, "qa failure alert", SLOW);
  const t = await text(P("qa-h"));
  if (/^Answered/m.test(t) || /MOCK/.test(t)) throw new Error("an answer or MOCK label was produced: " + t.slice(0, 200));
  await shot("08u-qa-unavailable");
  return t.replace(/\s+/g, " ").slice(0, 200);
});

if (MAIN) await step("9 QA citation -> evidence -> stored chunk inspector", async () => {
  if (!qaAnswered) return { skip: "QA did not answer in this run (see step 8), so there is no citation to inspect" };
  await clickText(`${P("qa-h")}.querySelector('ol.results > li')`, /Inspect source path/).catch(async () => { await clickText(P("qa-h"), /Inspect source path/); });
  await until(`/Stored source chunk/.test(${P("qa-h")}.innerText)&&/identical|differs/.test(${P("qa-h")}.innerText)`, "source path");
  const t = await text(`${P("qa-h")}.querySelector('.source-evidence')`);
  if (!/Stored citation: present/.test(t)) throw new Error("citation not present: " + t.slice(0, 200));
  if (!/identical/.test(t)) throw new Error("evidence and chunk text not identical");
});

let agentCited = BACKEND === "mock";
if (MAIN) await step("10 agentic QA: answer, claims, timeline from the saved trace", async () => {
  await setText(`${P("agent-h")}.querySelector('textarea')`, Q.agent);
  await clickText(P("agent-h"), /^Run agent$/);
  await until(`/Execution timeline/.test(${P("agent-h")}.innerText)&&!/Loading the persisted/.test(${P("agent-h")}.innerText)`, "agentic timeline", BACKEND === "real" ? SLOW : 40000);
  const t = await text(P("agent-h"));
  const musts = BACKEND === "real"
    // real mode: the final status is whatever the system decided (answer or abstention); the structure must be there
    ? [/Iteration 1/, /Retrieval actions \(executed\)/, /Generation and checking stages/, /lexical overlap/i]
    : [/Answered|Partially answered/, /Claims retained/, /Claims removed by the overlap check/, /Cited evidence/, /Iteration 1/, /Retrieval actions \(executed\)/, /Generation and checking stages/, /lexical overlap/i, /MOCK/];
  for (const must of musts) {
    if (!must.test(t)) throw new Error("agent panel missing " + must);
  }
  if (BACKEND === "real") {
    if (/MOCK/.test(t)) throw new Error("real mode: agent panel carries a MOCK label");
    agentCited = /Inspect source path/.test(t);
  }
  const stopping = (t.match(/Stopping reason:[^\n]*/) ?? [""])[0];
  const gloss = (stopping.match(/every returned claim passed/g) ?? []).length;
  if (gloss > 1) throw new Error("stopping-reason gloss duplicated: " + stopping);
  await shot("10-agentic");
  return BACKEND === "real" ? `status: ${(t.match(/Answered|Partially answered|Insufficient evidence|Conflicting evidence|Execution limit reached|Answer generation failed/) ?? ["(none matched)"])[0]}` : undefined;
});

if (MAIN) await step("11 agent source path works too", async () => {
  if (!agentCited) return { skip: "the agent run cited no evidence, so there is no source path to open" };
  await clickText(P("agent-h"), /Inspect source path/);
  await until(`/Stored source chunk/.test(${P("agent-h")}.innerText)`, "agent source path");
});

if (MAIN) await step("12 the saved trace is retrievable by id over HTTP and matches the UI", async () => {
  const id = (await text(P("agent-h"))).match(/execution ([0-9a-f]{32})/)?.[1];
  if (!id) throw new Error("no execution id shown");
  lastExecId = id;
  const t = await (await fetch(`http://127.0.0.1:${API_PORT}/api/qa/agentic/${id}`)).json();
  if (t.execution_id !== id || !t.iterations?.length) throw new Error("trace missing iterations");
  return `${t.iterations.length} iteration(s)`;
});

await step("13 error path: asking with a blank question shows validation, not a request", async () => {
  await setText(`${P("agent-h")}.querySelector('textarea')`, "   ");
  await clickText(P("agent-h"), /^Run agent$/);
  await until(`/Enter a question/.test(${P("agent-h")}.innerText)`, "validation message");
});

if (MAIN) await step("14 backend failure is reported (409 on a document without indexes)", async () => {
  // upload a second PDF through the API only, leave it unindexed, then ask the agent about it from the UI
  const fd = new FormData();
  fd.append("file", new Blob([await (await import("node:fs/promises")).readFile(pdfPath)], { type: "application/pdf" }), "noindex.pdf");
  const up = await (await fetch(`http://127.0.0.1:${API_PORT}/api/documents`, { method: "POST", body: fd })).json();
  await send("Page.reload");
  await until(`document.body.innerText.includes('noindex.pdf')`, "second doc listed");
  const r = await fetch(`http://127.0.0.1:${API_PORT}/api/qa/agentic`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ query: "x y", document_ids: [up.document_id] }) });
  if (r.status !== 409) throw new Error("expected 409, got " + r.status);
  // the UI only offers indexed documents in the scope list
  const offered = await ev(`[...${P("agent-h")}.querySelectorAll('fieldset label')].map(l=>l.innerText.trim()).join('|')`);
  if (/noindex/.test(offered)) throw new Error("unindexed document offered for agentic scope");
  return "409 from API; unindexed doc not offered in scope";
});

if (MAIN) await step("15 delete asks for confirmation; Cancel keeps the document; Confirm removes it", async () => {
  const before = await ev(`(${DT}).querySelectorAll('tbody tr td.status').length`);
  const row = `[...(${DT}).querySelectorAll('tbody tr')].find(r=>/noindex/.test(r.innerText))`;
  await clickText(row, /^Delete$/);
  await until(`!!document.querySelector('[role=alertdialog]')`, "confirmation dialog");
  const dlg = await ev(`document.querySelector('[role=alertdialog]').innerText`);
  if (!/permanently removed/.test(dlg) || !/cannot be undone/i.test(dlg)) throw new Error("dialog wording: " + dlg.slice(0, 200));
  await clickText(`document.querySelector('[role=alertdialog]')`, /^Cancel$/);
  await until(`!document.querySelector('[role=alertdialog]')`, "dialog closed");
  if (!(await ev(`document.body.innerText.includes('noindex.pdf')`))) throw new Error("Cancel still deleted the document");
  await clickText(row, /^Delete$/);
  await until(`!!document.querySelector('[role=alertdialog]')`, "dialog again");
  await clickText(`document.querySelector('[role=alertdialog]')`, /^Delete document$/);
  await until(`!document.body.innerText.includes('noindex.pdf')`, "document removed");
  const after = await ev(`(${DT}).querySelectorAll('tbody tr td.status').length`);
  return `${before} -> ${after} document(s)`;
});

if (MAIN) await step("15b open the saved trace by id in the agent panel", async () => {
  const id = lastExecId;
  if (!id) throw new Error("no execution id captured in step 12");
  await ev(`${P("agent-h")}.querySelector('details:last-of-type summary').click()`);
  await setText(`${P("agent-h")}.querySelector('details:last-of-type input')`, id);
  await sleep(200);
  await clickText(`${P("agent-h")}.querySelector('details:last-of-type')`, /^Open trace$/);
  await until(`/Saved trace [0-9a-f]{32}/.test(${P("agent-h")}.querySelector('details:last-of-type').innerText)&&/Iteration 1/.test(${P("agent-h")}.querySelector('details:last-of-type').innerText)`, "saved trace timeline");
  await setText(`${P("agent-h")}.querySelector('details:last-of-type input')`, "00000000000000000000000000000000");
  await clickText(`${P("agent-h")}.querySelector('details:last-of-type')`, /^Open trace$/);
  await until(`/No saved trace has that id/.test(${P("agent-h")}.querySelector('details:last-of-type').innerText)`, "404 message for an unknown id");
});

if (MAIN && EXTERNAL) skip("15c backend outage and restart", "the backend is owned by the caller (one shared model process); restarting it would reload every model. Recorded as not run.");
if (MAIN && !EXTERNAL) await step("15c backend outage: search says the backend may be down, with Retry; recovery after restart; data persisted", async () => {
  execSync(`taskkill /PID ${backend.pid} /T /F`, { stdio: "ignore" });
  await sleep(800);
  await setText(`${P("search-h")}.querySelector('input[type=search]')`, "retrieval ranking");
  await ev(`[...${P("search-h")}.querySelectorAll('input[type=radio]')].find(x=>/BM25/.test(x.parentElement.textContent)).click()`);
  await clickText(P("search-h"), /^Search$/);
  await until(`/may be down or restarting|Backend unavailable/.test(${P("search-h")}.innerText)`, "outage message");
  await shot("15c-outage");
  backend = start(python, [join(here, "mock_server.py"), join(work, "data"), String(API_PORT), pdfPath]);
  if (!(await waitHttp(`http://127.0.0.1:${API_PORT}/api/health`))) throw new Error("backend did not restart");
  await clickText(P("search-h"), /^Retry$/);
  await until(`/\\d+ results? ·/.test(${P("search-h")}.innerText)&&${P("search-h")}.querySelectorAll('ol.results > li').length>0`, "search recovered");
  await clickText(`document`, /^Refresh$/);
  await until(`(${DT})?.querySelector('tbody')?.innerText.includes(${JSON.stringify(pdfName)})`, "document persisted across restart");
  const r = await fetch(`http://127.0.0.1:${API_PORT}/api/qa/agentic/${lastExecId}`);
  if (r.status !== 200) throw new Error("saved trace not available after restart: " + r.status);
  return "document, indexes and trace survived a backend restart";
});

if (BACKEND === "real") await step("15d after use: Backends panel reports loaded real models with successful inference", async () => {
  await send("Page.reload");
  await until(`document.body.innerText.includes('Documents')`, "page reloaded");
  await until(`(document.body.innerText.match(/Real · model loaded in this process/g)??[]).length>=3`, "three loaded real backends", 60000);
  const t = await ev(`document.body.innerText`);
  if (/MOCK|UNAVAILABLE/.test(t)) throw new Error("MOCK or UNAVAILABLE backend shown after real use");
  const ok = (t.match(/Last inference succeeded/g) ?? []).length;
  if (ok < 3) throw new Error(`only ${ok} backend(s) report a successful inference`);
  const revs = [...new Set(t.match(/@ [0-9a-f]{40}/g) ?? [])];
  await shot("15d-backends-after-use");
  return `${ok} backends report success; ${revs.length} distinct model revision(s) shown in the panel (the API check is authoritative)`;
});
for (const w of [320, 375, 768, 1280]) {
  await step(`16 layout at ${w}px has no page-level horizontal overflow`, async () => {
    await send("Emulation.setDeviceMetricsOverride", { width: w, height: 900, deviceScaleFactor: 1, mobile: w < 800 });
    await sleep(500);
    const m = await ev(`({vw:document.documentElement.clientWidth,sw:document.documentElement.scrollWidth})`);
    await shot(`16-layout-${w}`);
    if (m.sw > m.vw + 1) throw new Error(`page scrollWidth ${m.sw} > viewport ${m.vw}`);
    return `scrollWidth ${m.sw} / viewport ${m.vw}`;
  });
}

await step("17 keyboard: Tab reaches the primary controls and focus is visible", async () => {
  await send("Emulation.setDeviceMetricsOverride", { width: 1280, height: 1000, deviceScaleFactor: 1, mobile: false });
  await ev(`document.body.focus()`);
  const seen = new Set();
  for (let i = 0; i < 160; i++) {
    await send("Input.dispatchKeyEvent", { type: "keyDown", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9 });
    await send("Input.dispatchKeyEvent", { type: "keyUp", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9 });
    seen.add(await ev(`(document.activeElement?.tagName||'')+':'+(document.activeElement?.innerText||document.activeElement?.getAttribute('aria-label')||document.activeElement?.type||'').slice(0,20)`));
  }
  const all = [...seen].join(" | ");
    for (const need of [/INPUT:/, /BUTTON:Search/, /BUTTON:Ask/, /BUTTON:Run agent/]) if (!need.test(all)) throw new Error("tab order never reached " + need);
  return `${seen.size} distinct focus targets`;
});

await step("18 no uncaught page errors or console errors during the session", async () => {
  if (consoleErrors.length) throw new Error(consoleErrors.slice(0, 3).join(" ; "));
});

const failed = results.filter((r) => !r.ok);
const mode = { mock: "MOCK backends (no model executed)", real: "REAL backends expected (any MOCK label is a failure)", unavailable: "UNAVAILABLE backends expected (nothing may be substituted)" }[BACKEND];
const skippedN = results.filter((r) => r.skipped).length;
const report = { when: new Date().toISOString(), mode, backend: BACKEND, external_backend: EXTERNAL, passed: results.length - failed.length - skippedN, failed: failed.length, skipped: skippedN, queries: Q, results, consoleErrors };
writeFileSync(join(outDir, "e2e-report.json"), JSON.stringify(report, null, 2));
console.log(`\n${report.passed}/${results.length} steps passed, ${report.skipped} skipped, ${report.failed} failed. Report + screenshots: ${outDir}`);
try { ws.close(); } catch {}
stopAll();
process.exit(failed.length ? 1 : 0);
