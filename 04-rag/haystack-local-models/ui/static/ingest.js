"use strict";

// Ingestion tab. Two ways to run the same three components:
//
//   Run all at once — POST the PDF, watch converter → embedder → writer run back to back.
//   Step by step    — one click per component, disclosed progressively: only the step to
//                     run next is on screen. When it finishes, its card shows a sample of
//                     what went in and what came out, and the next step appears. The same
//                     few chunks are followed all the way. The backend side is ui/steps.py.

let chosenFile = null;   // a File the user picked, or null
let useSample = false;   // true: the bundled data/M-Lean_Article.pdf instead of an upload
let mode = "all";        // "all" | "step"
let session = null;      // step mode: { id }

const MODE_HINT = {
  all: "The three components run back to back, as <code>python -m haystack_db2_rag.ingest</code> does.",
  step: "One step at a time: run it, see what went in and what came out, then the next " +
        "step appears. Db2 is only touched at step 3.",
};
const RUN_LABEL = { all: "Ingest" };

// The pipeline at a glance, above the mode switch: what goes in, the three steps by
// name, what comes out. Intermediate inputs and outputs are left to the step cards.
function renderOverview() {
  const ends = (icon, title, sub, cls) => `<li class="ov-end ${cls}">
      <span class="ov-icon">${ICONS[icon]}</span>
      <span class="ov-text"><b>${title}</b><span>${sub}</span></span></li>`;
  const arrow = `<li class="ov-arrow" aria-hidden="true"></li>`;
  const steps = STEPS.ingest.map((step, i) => `<li class="ov-step stage-${step.stage}">
      <span class="ov-num">${i + 1}</span><span>${esc(step.title)}</span></li>`);
  $("#ingest-overview").innerHTML = [
    ends("pdf", "Your PDF", "a paper, report, manual…", "ov-in"),
    ...steps,
    ends("db", "Rows in Db2", "text · metadata · vector", "ov-out"),
  ].join(arrow);
}

function wireIngest() {
  renderOverview();
  const input = $("#pdf");
  const drop = $("#drop");

  const choose = (file) => {
    if (!file) return;
    if (!file.name.toLowerCase().endsWith(".pdf")) {
      showError("ingest", new Error("Only .pdf files can be ingested."));
      return;
    }
    clearError("ingest");
    chosenFile = file;
    useSample = false;
    showPdf(URL.createObjectURL(file), file.name, true);
    $("#drop-main").textContent = file.name;
    drop.classList.add("has-file");
    $("#ingest-run").disabled = false;
    if (mode === "step") startSteps();
  };

  input.addEventListener("change", () => choose(input.files[0]));

  ["dragenter", "dragover"].forEach((type) =>
    drop.addEventListener(type, (event) => {
      event.preventDefault();
      drop.classList.add("dragging");
    }));
  ["dragleave", "drop"].forEach((type) =>
    drop.addEventListener(type, (event) => {
      event.preventDefault();
      drop.classList.remove("dragging");
    }));
  drop.addEventListener("drop", (event) => choose(event.dataTransfer.files[0]));

  $("#use-sample").addEventListener("click", () => {
    clearError("ingest");
    chosenFile = null;
    useSample = true;
    input.value = "";
    showPdf("/api/sample-pdf", "M-Lean_Article.pdf", false);
    $("#drop-main").textContent = "M-Lean_Article.pdf (bundled sample)";
    drop.classList.add("has-file");
    $("#ingest-run").disabled = false;
    if (mode === "step") startSteps();
  });

  document.querySelectorAll(".modes .mode").forEach((button) =>
    button.addEventListener("click", () => setMode(button.dataset.mode)));

  // Only run-all mode has a main button; step mode starts as soon as a PDF is chosen.
  $("#ingest-run").addEventListener("click", ingest);
}

function setMode(next) {
  mode = next;
  session = null;
  document.querySelectorAll(".modes .mode").forEach((button) =>
    button.setAttribute("aria-checked", String(button.dataset.mode === next)));
  $("#mode-hint").innerHTML = MODE_HINT[next];
  $("#page-ingest").dataset.mode = next;
  clearError("ingest");
  resetTimeline("ingest");
  $("#ingest-result").hidden = true;
  $("#sample-card").hidden = true;
  if (next === "step") {
    if (chosenFile || useSample) startSteps();
    else waitForPdf();
  }
}

// Step mode with no PDF yet: say so on step 1, instead of a button that cannot work.
function waitForPdf() {
  stepCard("converter").querySelector(".step-run-slot").innerHTML =
    `<span class="step-wait">Choose a PDF above to begin</span>`;
}

function pdfForm() {
  const form = new FormData();
  if (useSample) form.append("sample", "true");
  else form.append("file", chosenFile);
  return form;
}
const chosenName = () => (useSample ? "M-Lean_Article.pdf" : chosenFile.name);

/* ----------------------------------------------------------------- PDF viewer ---- */

// Collapsible (a <details>): click its header to fold it away while stepping through.
// The browser's own PDF viewer in an iframe — no viewer library, so it works offline like
// the rest of the recipe. An upload is shown from the browser's copy (a blob: URL); the
// bundled sample comes from /api/sample-pdf.
let pdfUrl = null;
let pdfIsBlob = false;

function showPdf(url, name, isBlob) {
  if (pdfIsBlob && pdfUrl) URL.revokeObjectURL(pdfUrl);
  pdfUrl = url;
  pdfIsBlob = isBlob;
  $("#pdf-name").textContent = name;
  $("#pdf-open").href = url;
  pdfPage(1, false);
  $("#pdf-card").open = true;   // a newly chosen PDF is always shown, even if collapsed before
  $("#pdf-card").hidden = false;
}

// A fresh iframe per page: viewers ignore a #page= change on a frame already showing the
// same document, so swapping the element is the reliable way to jump.
function pdfPage(page, scroll = true) {
  if (!pdfUrl) return;
  $("#pdf-frame-host").innerHTML =
    `<iframe class="pdf-frame" title="PDF viewer" src="${esc(pdfUrl)}#page=${Number(page) || 1}"></iframe>`;
  $("#pdf-card").open = true;   // jumping to a page re-opens a collapsed viewer
  if (scroll) $("#pdf-card").scrollIntoView({ behavior: "smooth", block: "start" });
}

// Page buttons on the sample chunks: delegated, since the cards are rendered later.
document.addEventListener("click", (event) => {
  const button = event.target.closest(".page-jump, .page-jump-plain");
  if (button) pdfPage(button.dataset.page);
});

/* ------------------------------------------------------------ run all at once ---- */

async function ingest() {
  if (!chosenFile && !useSample) return;
  const button = $("#ingest-run");
  button.disabled = true;
  button.textContent = "Ingesting…";
  clearError("ingest");
  resetTimeline("ingest");
  $("#ingest-result").hidden = true;
  $("#sample-card").hidden = true;

  try {
    const { job_id } = await startJob("/api/ingest", { method: "POST", body: pdfForm() });
    const result = await runJob(job_id, (event) => applyStep("ingest", event));
    showDone(result.documents_written, result.table);
    await showSample();
  } catch (error) {
    showError("ingest", error);
  } finally {
    button.disabled = false;
    button.textContent = RUN_LABEL[mode];
    await refreshStatus();
    loadFacets();
  }
}

function showDone(written, table) {
  $("#ingest-result-head").textContent = `Stored ${written} chunks in ${table}`;
  $("#ingest-result-sub").textContent =
    `${written} rows from ${chosenName()} are now in ${table}. Switch to the Search tab to ask it something.`;
  $("#ingest-result").hidden = false;
}

/* --------------------------------------------------------------- step by step ---- */

// Called when a PDF is chosen in step mode (or step mode is picked with one chosen).
// Registers the PDF with the server — nothing runs and Db2 is not touched — then offers
// step 1. Choosing another PDF later simply starts again.
async function startSteps() {
  if (!chosenFile && !useSample) return;
  session = null;
  clearError("ingest");
  resetTimeline("ingest");
  $("#ingest-result").hidden = true;
  $("#sample-card").hidden = true;
  const pending = Symbol("starting");
  startSteps.latest = pending;
  try {
    const started = await startJob("/api/ingest/steps", { method: "POST", body: pdfForm() });
    if (startSteps.latest !== pending) return;  // another PDF was chosen meanwhile
    session = { id: started.session_id };
    offerStep(started.next, undefined, false);  // stay on the PDF; step 1 sits right below it
  } catch (error) {
    if (startSteps.latest === pending) showError("ingest", error);
  }
}

const stepCard = (name) => document.querySelector(`#ingest-timeline .step[data-step="${name}"]`);
const stepNumber = (name) => STEPS.ingest.findIndex((s) => s.name === name) + 1;

// Put a "Run step N" button on the card that runs next. Only one is ever offered, so the
// steps can only go in order — the backend enforces the same.
function offerStep(name, label, scroll = true) {
  const card = stepCard(name);
  card.dataset.state = "ready";
  const replaces = name === "writer" ? " — drops and re-creates the table" : "";
  card.querySelector(".step-run-slot").innerHTML =
    `<button class="run run-step" type="button">${esc(label || `Run step ${stepNumber(name)}`)}${replaces}</button>`;
  const button = card.querySelector(".run-step");
  button.addEventListener("click", () => runStep(name, button));
  if (scroll) card.scrollIntoView({ behavior: "smooth", block: "nearest" });
  card.classList.add("revealed");
}

async function runStep(name, button) {
  if (!session) return;
  const mine = session;
  button.disabled = true;
  button.textContent = "Running…";
  clearError("ingest");
  try {
    const { job_id } = await startJob(`/api/ingest/steps/${mine.id}/${name}`, { method: "POST" });
    const result = await runJob(job_id, (event) => applyStep("ingest", event));
    if (session !== mine) return;  // the user started over meanwhile
    // Progressive disclosure: only now, with the step done, show what went in and what
    // came out — then reveal the next step.
    stepCard(name).querySelector(".step-run-slot").innerHTML = "";
    showStepResult(name, result);
    if (result.next) {
      offerStep(result.next);
    } else {
      showDone(result.documents_written, result.table);
      session = null;
      await showSample();   // the end of the pipeline: the first rows of the table itself
      await refreshStatus();
      loadFacets();
    }
  } catch (error) {
    showError("ingest", error);
    if (session === mine) offerStep(name, `Retry step ${stepNumber(name)}`);
  }
}

/* ------------------------------------------------- what a finished step shows ---- */
// Two parts: a block diagram of what flows in and out (types and counts), then one real
// example — the same chunk at every step, so it can be followed from the PDF to its row.

function showStepResult(name, result) {
  const io = stepCard(name).querySelector(".step-io");
  io.innerHTML = flowHtml(name, result.diagram) + exampleHtml(name, result.example);
  io.hidden = false;
  stepCard(name).querySelector(".step-toggle").hidden = false;
}

// Small inline icons: no image files and no icon font, so nothing to fetch.
const ICONS = {
  pdf: `<svg viewBox="0 0 40 48" width="34" height="40" aria-hidden="true">
    <path d="M4 2h22l10 10v32a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2z" fill="#fff" stroke="#E8552B" stroke-width="2.5"/>
    <path d="M26 2v10h10" fill="none" stroke="#E8552B" stroke-width="2.5"/>
    <rect x="0" y="24" width="30" height="13" rx="2" fill="#E8552B"/>
    <text x="15" y="34" text-anchor="middle" font-family="sans-serif" font-size="9" font-weight="700" fill="#fff">PDF</text></svg>`,
  docs: `<svg viewBox="0 0 44 44" width="36" height="36" aria-hidden="true">
    <rect x="12" y="2" width="28" height="30" rx="3" fill="#FCEDE7" stroke="#E8552B" stroke-width="2"/>
    <rect x="7" y="7" width="28" height="30" rx="3" fill="#FCEDE7" stroke="#E8552B" stroke-width="2"/>
    <rect x="2" y="12" width="28" height="30" rx="3" fill="#fff" stroke="#E8552B" stroke-width="2"/>
    <path d="M7 21h18M7 27h18M7 33h11" stroke="#E8552B" stroke-width="2" stroke-linecap="round"/></svg>`,
  vectors: `<svg viewBox="0 0 44 44" width="36" height="36" aria-hidden="true">
    <rect x="12" y="2" width="28" height="30" rx="3" fill="#E1F4F4" stroke="#0E8F8F" stroke-width="2"/>
    <rect x="7" y="7" width="28" height="30" rx="3" fill="#E1F4F4" stroke="#0E8F8F" stroke-width="2"/>
    <rect x="2" y="12" width="28" height="30" rx="3" fill="#fff" stroke="#0E8F8F" stroke-width="2"/>
    <path d="M8 36V30M13 36V22M18 36V27M23 36V19" stroke="#0E8F8F" stroke-width="3" stroke-linecap="round"/></svg>`,
  db: `<svg viewBox="0 0 40 44" width="34" height="38" aria-hidden="true">
    <ellipse cx="20" cy="8" rx="16" ry="6" fill="#EDEAFB" stroke="#6D54D6" stroke-width="2.2"/>
    <path d="M4 8v28c0 3.3 7.2 6 16 6s16-2.7 16-6V8" fill="#EDEAFB" stroke="#6D54D6" stroke-width="2.2"/>
    <path d="M4 22c0 3.3 7.2 6 16 6s16-2.7 16-6" fill="none" stroke="#6D54D6" stroke-width="2.2"/></svg>`,
};

function flowBox(box, cls) {
  return `<div class="flow-box ${cls}">
    ${box.icon ? `<span class="flow-icon">${ICONS[box.icon]}</span>` : ""}
    <span class="flow-text"><b>${esc(box.title)}</b>
      ${box.lines.map((l) => `<span>${esc(l)}</span>`).join("")}</span>
  </div>`;
}

function flowHtml(name, d) {
  const stage = STEPS.ingest.find((s) => s.name === name).stage;
  return `<p class="io-label">What flows through this step</p>
    <div class="flow stage-${stage}">
      ${flowBox(d.in, "flow-in")}
      <span class="flow-arrow" aria-hidden="true"></span>
      ${flowBox(d.op, "flow-op")}
      <span class="flow-arrow" aria-hidden="true"></span>
      ${flowBox(d.out, "flow-out")}
    </div>`;
}

// How each side of each step's example is drawn. The chunk is shown in full once, where
// it first appears (step 1's output). After that the sides are compact, so the one thing
// the step changes stands out instead of hiding at the bottom of two near-identical cards.
const EXAMPLE_VIEW = {
  converter: { input: {}, output: {} },
  embedder: { input: { compact: true }, output: { compact: true, highlight: "embedding" } },
  writer: { input: { compact: true }, output: {} },
};

function exampleHtml(name, ex) {
  const doc = [ex.output, ex.input].find((x) => x.kind === "document");
  const which = doc ? `chunk ${doc.index + 1} of ${doc.of}, the same one at every step` : "";
  const view = EXAMPLE_VIEW[name];
  return `<p class="io-label ex-head">One example <span class="muted">${esc(which)}</span></p>
    <div class="example">
      <section class="ex ex-in"><p class="ex-side">Input</p>${exampleBody(ex.input, view.input)}</section>
      <span class="flow-arrow" aria-hidden="true"></span>
      <section class="ex ex-out"><p class="ex-side">Output</p>${exampleBody(ex.output, view.output)}</section>
    </div>`;
}

function exampleBody(x, view = {}) {
  if (x.kind === "file") return fileExample(x);
  if (x.kind === "document") return documentExample(x, view);
  if (x.kind === "row") return rowExample(x);
  return "";
}

// The whole PDF is too big to show as an input, so it is an icon — the viewer above has it.
function fileExample(x) {
  return `<div class="file-ex">
    <span class="file-ex-icon">${ICONS.pdf}</span>
    <b>${esc(x.name)}</b>
    <span class="muted">${x.pages} pages · ${esc(x.size)}</span>
    <span class="muted">The whole document: bytes on disk, no text or structure yet.</span>
    <button type="button" class="linkish page-jump-plain" data-page="1">View it in the PDF viewer ↑</button>
  </div>`;
}

// The metadata fields worth reading. Docling adds more (page_start, page_end, headings,
// split_id…); they are stored too, and counted rather than listed.
const META_SHOWN = ["page_number", "section", "has_table"];

function documentExample(doc, { compact = false, highlight = null } = {}) {
  const meta = doc.meta || {};
  const head = `<div class="doc-head">
      <span class="doc-kind">Chunk ${doc.index + 1}</span>
      ${meta.page_number ? `<button type="button" class="page-jump" data-page="${esc(meta.page_number)}"
          title="Show page ${esc(meta.page_number)} in the PDF viewer above">p.${esc(meta.page_number)} ↑</button>` : ""}
      <span class="doc-where">${esc(meta.section || "")}</span>
    </div>`;
  const vector = doc.embedding
    ? `${vectorStrip(doc.embedding)}
       <span class="emb-on">[${doc.embedding.slice(0, 6).join(", ")}, …]</span>
       <span class="muted">${doc.embedding.length} numbers</span>`
    : `<span class="emb-off">None</span> <span class="muted">— no vector yet</span>`;
  const vectorField = `<div class="doc-field${highlight === "embedding" ? " doc-field-new" : ""}">
      <span class="doc-field-name">vector${highlight === "embedding" ? ` <span class="new-tag">new</span>` : ""}</span>
      <div class="emb">${vector}</div></div>`;

  if (compact) {
    return `<article class="doc doc-compact">${head}
      <div class="doc-field"><span class="doc-field-name">text</span>
        <p class="doc-text doc-text-clamp">${esc(doc.content)}</p></div>
      <div class="doc-field"><span class="doc-field-name">metadata</span>
        <span class="muted">${Object.keys(meta).length} fields — as in step 1</span></div>
      ${vectorField}
    </article>`;
  }

  const shown = META_SHOWN.filter((k) => k in meta);
  const others = Object.keys(meta).filter((k) => !META_SHOWN.includes(k));
  const chips = shown
    .map((k) => `<span class="kv"><span class="kv-k">${esc(k)}</span>${esc(JSON.stringify(meta[k]))}</span>`)
    .join("") +
    (others.length ? `<span class="muted kv-more" title="${esc(others.join(", "))}">+ ${others.length} more</span>` : "");
  return `<article class="doc">${head}
    <div class="doc-field"><span class="doc-field-name">text</span>
      <p class="doc-text">${esc(doc.content)}${doc.truncated ? `<span class="muted"> … (${doc.chars} characters)</span>` : ""}</p></div>
    <div class="doc-field"><span class="doc-field-name">metadata</span><div class="kvs">${chips}</div></div>
    ${vectorField}
    <div class="doc-field"><span class="doc-field-name">id</span>
      <span><code class="doc-id">${esc(doc.id)}</code> <span class="muted">a hash of the text</span></span></div>
  </article>`;
}

// All 384 numbers at once, one cell each: teal for positive, orange for negative, stronger
// for larger. The pattern is the "meaning" — two similar chunks get similar strips.
function vectorStrip(v) {
  const max = Math.max(...v.map(Math.abs)) || 1;
  const cells = v.map((x) => {
    const a = (Math.abs(x) / max).toFixed(2);
    const rgb = x >= 0 ? "14,143,143" : "232,85,43";
    return `<i style="background:rgba(${rgb},${a})"></i>`;
  }).join("");
  return `<div class="vstrip" title="all ${v.length} values: teal positive, orange negative">${cells}</div>`;
}

// The table's four real columns first; then the values read out of META with JSON_VALUE,
// set apart so nobody takes them for columns of their own.
function rowExample(x) {
  if (x.error) return `<p class="err">${esc(x.error)}</p>`;
  if (!x.values.length) return `<p class="muted">The row was not found.</p>`;
  const pairs = (from, to) => x.columns.slice(from, to).map((c, i) =>
    `<dt>${esc(c)}</dt><dd class="col-${esc(c.toLowerCase())}">${esc(x.values[from + i])}</dd>`).join("");
  return `<div class="row-ex">
    <p class="row-ex-head">${ICONS.db}<span>One row in <b>${esc(x.table)}</b> — all ${x.real_columns} columns</span></p>
    <dl class="row-kv">${pairs(0, x.real_columns)}</dl>
    <p class="row-ex-sub">Read out of <code>META</code> with <code>JSON_VALUE</code> — not columns:</p>
    <dl class="row-kv row-kv-derived">${pairs(x.real_columns)}</dl>
    <details class="step-code"><summary>Show the SELECT</summary>${sqlBlock(x.sql)}</details>
  </div>`;
}

/* ------------------------------------------------------------- Db2 sample rows ---- */

function rowsTable(data) {
  return `<div class="table-scroll"><table>` +
    `<thead><tr>${data.columns.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>` +
    `<tbody>${data.rows.map((row) => `<tr>${row.map((cell, i) =>
      `<td class="col-${esc(data.columns[i].toLowerCase())}">${esc(cell)}</td>`).join("")}</tr>`).join("")}</tbody>` +
    `</table></div>`;
}

// The one place this UI leaves the Python API: a plain SELECT against the table the
// ingest just wrote, so you can see the chunks really are ordinary Db2 rows.
async function showSample() {
  let data;
  try {
    const response = await fetch("/api/sample?limit=5", { cache: "no-store" });
    if (!response.ok) return;
    data = await response.json();
  } catch (_) { return; }

  $("#sample-total").textContent =
    `Showing ${data.rows.length} of ${data.total} rows in ${data.table}.`;
  $("#sample-sql").innerHTML = sqlBlock(data.sql);
  $("#sample-note").innerHTML = noteHtml({
    args: [
      ["JSON_VALUE", "reads fields out of META (a BLOB holding BSON); aliased `META.*` because they are not columns"],
      ["VECTOR_SERIALIZE", "renders EMBEDDING, a native `VECTOR(384, FLOAT32)`, not a blob"],
      ["ID", "the chunk's content hash — same PDF in, same rows out"],
    ],
  });
  $("#sample-rows").innerHTML = rowsTable(data);
  $("#sample-card").hidden = false;
}
