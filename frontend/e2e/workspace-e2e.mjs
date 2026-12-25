// Real-browser check of the conversational workspace against MOCK backends.
//
//   node e2e/workspace-e2e.mjs [outDir]     (from frontend/; needs Chrome/Edge and the backend venv)
//
// Builds the UI into a temp folder, serves it with the API on a free port, and drives it over CDP.
// Touches no running server and no real data. A pass says nothing about model quality.
import { spawn, execFileSync, execSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const frontend = resolve(here, "..");
const outDir = resolve(process.argv[2] ?? join(tmpdir(), "stair-workspace-e2e"));
mkdirSync(outDir, { recursive: true });
const work = mkdtempSync(join(tmpdir(), "stair-ws-"));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const python = [process.env.PYTHON, join(frontend, "..", "backend", ".venv", "Scripts", "python.exe"), join(frontend, "..", "backend", ".venv", "bin", "python")]
  .filter(Boolean)
  .find((p) => existsSync(p));
const chrome = [process.env.CHROME, "C:/Program Files/Google/Chrome/Application/chrome.exe", "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe", "/usr/bin/google-chrome", "/usr/bin/chromium"]
  .filter(Boolean)
  .find((p) => existsSync(p));
if (!python || !chrome) throw new Error("Need the backend venv and Chrome/Edge (PYTHON=, CHROME=)");

const procs = [];
const stopAll = () => {
  for (const p of procs.splice(0)) {
    try {
      if (process.platform === "win32") execSync(`taskkill /PID ${p.pid} /T /F`, { stdio: "ignore" });
      else p.kill("SIGTERM");
    } catch {}
  }
};
process.on("exit", stopAll);
const start = (cmd, args) => {
  const p = spawn(cmd, args, { stdio: "ignore", env: { ...process.env, PYTHONDONTWRITEBYTECODE: "1" } });
  procs.push(p);
};

const port = await new Promise((r) => {
  const s = createServer().listen(0, "127.0.0.1", () => {
    const { port } = s.address();
    s.close(() => r(port));
  });
});
const base = `http://127.0.0.1:${port}/`;
const dist = join(work, "dist");
execFileSync(process.execPath, [join(frontend, "node_modules", "vite", "bin", "vite.js"), "build", "--outDir", dist], { cwd: frontend, stdio: "ignore" });
start(python, [join(here, "workspace_server.py"), join(work, "data"), dist, String(port), work]);
for (let i = 0; ; i++) {
  try {
    if ((await fetch(base + "api/health")).ok) break;
  } catch {}
  if (i > 150) throw new Error("server did not start");
  await sleep(200);
}
const profile = join(work, "chrome");
start(chrome, ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--no-first-run", "about:blank"]);
let page;
for (let i = 0; i < 100 && !page; i++) {
  await sleep(200);
  try {
    const cdp = readFileSync(join(profile, "DevToolsActivePort"), "utf8").split("\n")[0];
    page = (await (await fetch(`http://127.0.0.1:${cdp}/json`)).json()).find((t) => t.type === "page");
  } catch {}
}
const ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise((r) => (ws.onopen = r));
let seq = 0;
const pending = new Map();
const consoleErrors = [];
ws.onmessage = (m) => {
  const d = JSON.parse(m.data);
  if (d.id) pending.get(d.id)?.(d);
  if (d.method === "Runtime.exceptionThrown") consoleErrors.push(d.params.exceptionDetails.exception?.description ?? "exception");
  if (d.method === "Runtime.consoleAPICalled" && d.params.type === "error") consoleErrors.push(String(d.params.args?.[0]?.value).slice(0, 200));
};
const send = (method, params = {}) => new Promise((r) => { pending.set(++seq, r); ws.send(JSON.stringify({ id: seq, method, params })); });
const ev = async (expression) => {
  const r = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
  if (r.result?.exceptionDetails) throw new Error(String(r.result.exceptionDetails.exception?.description).slice(0, 300));
  return r.result?.result?.value;
};
async function until(expr, what, ms = 20000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) {
    try {
      if (await ev(expr)) return;
    } catch {}
    await sleep(100);
  }
  throw new Error(`timeout waiting for: ${what}`);
}
const assert = (ok, what) => {
  if (!ok) throw new Error(what);
};
const q = (s) => JSON.stringify(s);
const click = (selector, re) =>
  ev(`(()=>{const el=[...document.querySelectorAll(${q(selector)})].find(e=>${re ?? "/(?:)/"}.test(e.getAttribute('aria-label')||e.textContent));if(!el)throw new Error('missing '+${q(selector)});if(el.disabled)throw new Error('disabled '+${q(selector)});el.click();return true})()`);
const setValue = (selector, value) =>
  ev(`(()=>{const el=document.querySelector(${q(selector)});el.focus();Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el),'value').set.call(el,${q(value)});el.dispatchEvent(new Event('input',{bubbles:true}))})()`);
const KEYS = { Enter: 13, Tab: 9, Escape: 27 };
async function key(name, shift = false) {
  const params = { key: name, code: name, windowsVirtualKeyCode: KEYS[name], modifiers: shift ? 8 : 0 };
  await send("Input.dispatchKeyEvent", { type: "keyDown", ...params, ...(name === "Enter" ? { text: "\r" } : {}) });
  await send("Input.dispatchKeyEvent", { type: "keyUp", ...params });
}
const viewport = (width, height = 900) => send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: width < 700 });
const shot = async (name) => writeFileSync(join(outDir, `${name}.png`), Buffer.from((await send("Page.captureScreenshot", {})).result.data, "base64"));
const stageLabel = (name) => `[...document.querySelectorAll('.tracker-stage button')].map(b=>b.getAttribute('aria-label')).find(l=>l.startsWith(${q(name)}))`;
const answers = `document.querySelectorAll('.answer-status').length`;
const promptValue = `document.getElementById('prompt').value`;
const sendDisabled = `document.querySelector('.composer button[type=submit]')?.disabled`;

let failed = 0;
async function step(name, fn) {
  try {
    await fn();
    console.log(`PASS  ${name}`);
  } catch (e) {
    failed++;
    console.log(`FAIL  ${name} — ${String(e.message).slice(0, 300)}`);
    try {
      await shot(`FAIL-${failed}`);
    } catch {}
  }
}
async function upload(selector, files) {
  const root = (await send("DOM.getDocument", { depth: 1 })).result.root.nodeId;
  const nodeId = (await send("DOM.querySelector", { nodeId: root, selector })).result.nodeId;
  await send("DOM.setFileInputFiles", { files, nodeId });
}
async function ask(text) {
  const before = await ev(answers);
  await setValue("#prompt", text);
  await key("Enter");
  await until(`${answers}>${before}`, `answer to "${text}"`);
  await until(`!!document.querySelector('.composer button[type=submit]')`, "composer idle again");
}

await send("Runtime.enable");
await send("Page.enable");
await send("DOM.enable");
await viewport(1440);
await send("Page.navigate", { url: base });

await step("empty workspace: no history, no forms, example questions", async () => {
  await until(`/No conversations yet/.test(document.body.innerText)`, "empty history");
  assert(await ev(`document.querySelectorAll('.examples button').length===3`), "examples");
  assert(await ev(`!document.querySelector('.search-form')`), "developer forms must not be in the primary workspace");
  await click(".examples button", /Summarize/);
  assert((await ev(promptValue)).startsWith("Summarize"), "example fills the composer");
  assert(await ev(sendDisabled), "send disabled without documents");
  await setValue("#prompt", "");
});

await step("upload from the sidebar prepares documents and shows real preparation steps", async () => {
  await upload(".library input[type=file]", [join(work, "volcanoes.pdf"), join(work, "tapestry.pdf")]);
  await until(`document.querySelectorAll('.library .doc-state.ready').length===2`, "both ready", 40000);
  await until(`/preparation finished/i.test(document.querySelector('.tracker').innerText)`, "preparation tracker");
  assert(/Done/.test(await ev(stageLabel("Chunking"))), "chunking done");
});

await step("nothing is selected by default and an empty selection cannot be sent", async () => {
  assert(/0 of 2 selected/.test(await ev(`document.querySelector('.picker-toggle').textContent`)), "none selected");
  await setValue("#prompt", "What is discussed?");
  assert(await ev(sendDisabled), "send disabled");
  await key("Enter");
  await sleep(300);
  assert(await ev(`document.querySelectorAll('.chat-turn').length===0`), "Enter must not send");
  assert(/Select at least one/.test(await ev(`document.querySelector('.composer-hint').textContent`)), "reason shown");
});

await step("picker: keyboard open, select one, Escape closes and returns focus", async () => {
  await ev(`document.querySelector('.picker-toggle').focus()`);
  await key("Enter");
  await until(`!!document.querySelector('.picker-list')`, "picker open");
  await ev(`[...document.querySelectorAll('.picker-list li')].find(l=>/volcanoes/.test(l.textContent)).querySelector('input').click()`);
  await key("Escape");
  await until(`!document.querySelector('.picker-list')`, "picker closed");
  assert(await ev(`document.activeElement.classList.contains('picker-toggle')`), "focus returned");
  assert(await ev(`[...document.querySelectorAll('.doc-chip span')].map(e=>e.textContent).join()==='volcanoes.pdf'`), "chip");
});

await step("Shift+Enter adds a line; the composer grows; Enter sends", async () => {
  await setValue("#prompt", "What is discussed?");
  const h = await ev(`document.getElementById('prompt').offsetHeight`);
  await ev(`(()=>{const t=document.getElementById('prompt');t.focus();t.setSelectionRange(t.value.length,t.value.length)})()`);
  for (let i = 0; i < 4; i++) await key("Enter", true);
  await sleep(200);
  assert((await ev(promptValue)).includes("\n"), "newline inserted");
  assert(await ev(`document.getElementById('prompt').offsetHeight>${h}`), "auto-grow");
  assert(await ev(`document.querySelectorAll('.chat-turn').length===0`), "not sent");
  await key("Enter");
  await until(`${answers}===1`, "answer");
});

await step("answer shows searched and cited documents, and citations open the source page", async () => {
  assert(/Searched: volcanoes\.pdf · Cited: volcanoes\.pdf/.test(await ev(`document.querySelector('.answer-documents').textContent`)), "documents used");
  assert(!(await ev(`/tapestry weaving/.test(document.querySelector('.chat-thread').textContent)`)), "unselected text must not appear");
  await click(".citation-chip");
  await until(`document.querySelector('.sources').open`, "sources expanded");
  assert(/#page=1$/.test(await ev(`document.querySelector('.source a').href`)), "page link");
  assert(/basalt/.test(await ev(`document.querySelector('.source blockquote').textContent`)), "evidence excerpt");
  assert(/Execution ID [0-9a-f]{32}/.test(await ev(`document.querySelector('.execution-id').textContent`)), "execution id");
});

await step("tracker: completed stages can be inspected", async () => {
  assert(/Done/.test(await ev(stageLabel("Answer generation"))), "generation done");
  await click(".tracker-stage button", /^BM25/);
  await until(`/Duration/.test(document.querySelector('.tracker-detail')?.innerText)`, "stage detail");
  await click(".tracker-detail button");
});

await step("tracker is live: a running stage is visible before the answer exists, with fresh statuses", async () => {
  await setValue("#prompt", "slow volcanoes basalt lava");
  await key("Enter");
  await until(`/Answer generation: Running/.test(${stageLabel("Answer generation")})`, "running generation", 8000);
  assert(/Pending/.test(await ev(stageLabel("Final answer"))), "final answer still pending");
  assert((await ev(answers)) === 1, "no answer yet");
  assert(await ev(`!!document.querySelector('.composer button.stop')`), "stop available");
  await until(`${answers}===2`, "answer", 10000);
});

await step("failed and skipped stages are shown as such", async () => {
  await ask("failme volcanoes basalt lava");
  assert(/Failed/.test(await ev(stageLabel("Answer generation"))), "failed");
  assert(/Skipped/.test(await ev(stageLabel("Citation check"))), "skipped");
});

await step("history: persisted title, rename, new chat, switch back with its selection", async () => {
  await until(`document.querySelectorAll('.history-item').length===1`, "one conversation");
  assert(await ev(`document.querySelector('.history-item').classList.contains('active')`), "highlighted");
  await click(".history-item button", /^Rename/);
  await setValue(".rename-form input", "Lava notes");
  await key("Enter");
  await until(`document.querySelector('.history-title')?.textContent==='Lava notes'&&document.querySelector('.topbar h1').textContent==='Lava notes'`, "renamed");
  await click("button.new-chat");
  assert(await ev(`document.querySelectorAll('.chat-turn').length===0&&document.querySelectorAll('.doc-chip').length===0`), "new chat is empty");
  await click(".picker-toggle");
  await click(".picker-actions button", /Select all/);
  assert(await ev(`document.querySelectorAll('.doc-chip').length===2`), "select all");
  await click(".picker-toggle");
  await ask("second conversation");
  await until(`document.querySelectorAll('.history-item').length===2`, "two conversations");
  await setValue(".side-search input", "lava");
  await until(`document.querySelectorAll('.history-item').length===1`, "search");
  await click(".history-open");
  await until(`document.querySelectorAll('.chat-turn').length===3`, "saved turns");
  await until(`[...document.querySelectorAll('.doc-chip span')].map(e=>e.textContent).join()==='volcanoes.pdf'`, "selection restored");
  await setValue(".side-search input", "");
});

await step("reload restores the open conversation", async () => {
  await send("Page.reload");
  await until(`document.querySelectorAll('.chat-turn').length===3&&document.querySelector('.topbar h1').textContent==='Lava notes'`, "restored");
  await until(`document.querySelectorAll('.doc-chip').length===1`, "selection");
  assert(/Recorded run/.test(await ev(`document.querySelector('.tracker-note').textContent`)), "labelled as recorded");
});

await step("retry reuses the original request's documents; earlier turns are unchanged", async () => {
  await click("button.new-chat");
  await click(".picker-toggle");
  await click(".picker-actions button", /Select all/);
  await click(".picker-toggle");
  await setValue("#prompt", "slow volcanoes tapestry");
  await key("Enter");
  await until(`/Running/.test(${stageLabel("Answer generation")})`, "running", 8000);
  await click(".composer button.stop");
  await until(`/Stopped waiting/.test(document.querySelector('.notice-danger')?.textContent)`, "stopped notice");
  assert(/Unknown/.test(await ev(stageLabel("Answer generation"))), "no longer shown as running");
  await click("button[aria-label^='Remove tapestry']");
  await sleep(3500);
  await click(".notice-danger button", /Retry/);
  await until(`document.querySelectorAll('.chat-turn').length===2&&${answers}===1`, "retried", 15000);
  const searched = await ev(`[...document.querySelectorAll('.chat-turn')].at(-1).querySelector('.answer-documents').textContent`);
  assert(/volcanoes/.test(searched) && /tapestry/.test(searched), "retry kept both: " + searched);
});

await step("delete conversation needs confirmation", async () => {
  const before = await ev(`document.querySelectorAll('.history-item').length`);
  await until(`!document.querySelector('.history-item.active button[aria-label^="Delete"]').disabled`, "delete enabled after the run");
  await click(".history-item.active button", /^Delete/);
  await until(`!!document.querySelector('[role=alertdialog]')`, "dialog");
  await click("[role=alertdialog] button", /Cancel/);
  assert((await ev(`document.querySelectorAll('.history-item').length`)) === before, "cancel keeps it");
  await click(".history-item.active button", /^Delete/);
  await click("[role=alertdialog] button", /Delete conversation/);
  await until(`document.querySelectorAll('.history-item').length===${before}-1&&document.querySelectorAll('.chat-turn').length===0`, "deleted");
});

await step("advanced area keeps search, QA, agent and diagnostics", async () => {
  await click(".advanced-link");
  await until(`!!document.querySelector('[aria-labelledby=agent-h]')&&!!document.querySelector('[aria-labelledby=search-h]')&&!!document.querySelector('[aria-labelledby=qa-h]')`, "forms");
  assert(await ev(`/API health/.test(document.body.innerText)&&/Backends/.test(document.body.innerText)`), "diagnostics");
  await click(".topbar button", /Back to chat/);
  await until(`!!document.getElementById('prompt')`, "back");
});

await step("every control has an accessible name and Tab reaches the composer", async () => {
  const unnamed = await ev(`[...document.querySelectorAll('button,input,textarea,a')].filter(e=>e.offsetParent&&!(e.getAttribute('aria-label')||e.textContent.trim()||e.labels?.length||e.title)).map(e=>e.outerHTML.slice(0,80))`);
  assert(!unnamed.length, "unnamed: " + unnamed.join());
  await ev(`document.activeElement.blur()`);
  const seen = [];
  for (let i = 0; i < 40; i++) {
    await key("Tab");
    seen.push(await ev(`document.activeElement.id||document.activeElement.className||document.activeElement.tagName`));
  }
  for (const need of ["new-chat", "prompt", "picker-toggle"]) assert(seen.some((s) => String(s).includes(need)), "Tab never reached " + need);
});

await shot("desktop");
await click(".history-open");
await until(`${answers}>0`, "conversation for screenshots");
await shot("desktop-conversation");

for (const width of [320, 390, 768, 1024]) {
  await step(`layout at ${width}px: no page overflow, pipeline and composer usable`, async () => {
    await viewport(width, 800);
    await send("Page.reload");
    await until(`!!document.getElementById('prompt')&&document.querySelectorAll('.tracker-stage').length===11`, "loaded");
    const m = await ev(`({vw:document.documentElement.clientWidth,sw:document.documentElement.scrollWidth,bottom:document.querySelector('.composer').getBoundingClientRect().bottom,h:innerHeight,row:getComputedStyle(document.querySelector('.tracker-row')).overflowX,side:!!document.querySelector('.ws-sidebar')})`);
    assert(m.sw <= m.vw + 1, `scrollWidth ${m.sw} > ${m.vw}`);
    assert(m.bottom <= m.h + 1, "composer off screen");
    assert(m.row === "auto", "pipeline scrolls");
    assert(await ev(`[...document.querySelectorAll('.tracker-status')].every(e=>e.textContent.length>0)`), "statuses kept");
    if (width <= 860) {
      assert(!m.side, "sidebar collapsed");
      await shot(`w${width}`);
      await click(".topbar button[aria-label='Open sidebar']");
      await until(`!!document.querySelector('.ws-sidebar')`, "drawer");
      await shot(`w${width}-drawer`);
      await click(".ws-scrim");
    } else {
      assert(m.side, "sidebar shown");
      await click("button[aria-label='Collapse sidebar']");
      await until(`!document.querySelector('.ws-sidebar')`, "collapsed");
      await shot(`w${width}`);
    }
  });
}

await step("no uncaught errors in the browser", async () => assert(!consoleErrors.length, consoleErrors.slice(0, 3).join(" | ")));

console.log(failed ? `\n${failed} step(s) failed. Screenshots: ${outDir}` : `\nAll steps passed. Screenshots: ${outDir}`);
ws.close();
stopAll();
process.exit(failed ? 1 : 0);
