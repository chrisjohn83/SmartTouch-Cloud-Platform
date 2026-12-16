/* docflow API docs framework — its own phases and governance, on the shared docflow engine.
   Vanilla JS, no build step. Everything goes through /api/apidocs in docflow/ui/api_docs.py. */

const ROLE_NAMES = { pm: "PM", writer: "Writer", sme: "SME" };
const CAN = { run_examples: ["writer"], review: ["writer", "sme"], approve_change: ["sme"], start_request: ["pm", "writer"] };
const PER_API = new Set(["contract", "reference", "grounding", "style", "playground", "review"]);
const state = { overview: null, api: null, phase: "contract", role: "writer", user: "", cache: {}, filter: null, reviewKey: null,
  base: "origin/main", govTab: "overview", runs: {} };

/* ---------- helpers ---------- */
function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v == null) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "value") el.value = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat(Infinity)) {
    if (c == null || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}
const $ = (sel) => document.querySelector(sel);
const fill = (el, ...nodes) => el.replaceChildren(...nodes.flat(Infinity).filter((n) => n != null && n !== false));
const can = (action) => CAN[action].includes(state.role);
const pct = (v) => (v == null ? "n/a" : Math.round(v * 100) + "%");
function pref(key, value) {
  try { if (value === undefined) return localStorage.getItem("docflow." + key); localStorage.setItem("docflow." + key, value); }
  catch (e) { return null; }
}
function toast(message, error = false) {
  const t = $("#toast"); t.textContent = message; t.className = "toast show" + (error ? " error" : "");
  clearTimeout(toast.timer); toast.timer = setTimeout(() => (t.className = "toast"), error ? 8000 : 3500);
}
async function call(method, path, body) {
  const res = await fetch(path, {
    method, headers: { "Content-Type": "application/json", "X-Docflow-Role": state.role, "X-Docflow-User": state.user || state.role },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const type = res.headers.get("content-type") || "";
  const data = type.includes("json") ? await res.json() : await res.text();
  if (!res.ok) {
    const detail = data && data.detail !== undefined ? data.detail : data;
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return data;
}
async function busy(button, fn, label = "Working…") {
  const text = button && button.textContent;
  if (button) { button.disabled = true; button.textContent = label; }
  try { return await fn(); } catch (e) { toast(e.message, true); } finally { if (button) { button.disabled = false; button.textContent = text; } }
}
async function cached(key, path) {
  if (!state.cache[key]) state.cache[key] = await call("GET", path);
  return state.cache[key];
}
function lockNote(action) {
  return h("div", { class: "locked" }, `Switch to the ${CAN[action].map((r) => ROLE_NAMES[r]).join(" or ")} role to do this.`);
}
function findingsList(findings, empty = "No findings.") {
  if (!findings || !findings.length) return h("p", { class: "muted small" }, "✓ " + empty);
  return h("ul", { class: "findings" }, findings.map((f) =>
    h("li", { class: f.level }, f.rule ? h("b", {}, f.rule + " ") : null, richText(f.message), f.where ? h("div", { class: "where" }, f.where) : null)));
}
/* `code` spans in descriptions and messages, as <code>, never as HTML. */
function richText(text) {
  const out = []; const parts = String(text || "").split(/(`[^`]+`)/);
  for (const p of parts) out.push(p.startsWith("`") && p.endsWith("`") && p.length > 1 ? h("code", {}, p.slice(1, -1)) : p);
  return out;
}
function method(key) { const m = key.split(" ")[0]; return h("span", { class: "method " + m.toLowerCase() }, m); }
function opLabel(key) { return [method(key), " ", h("span", { class: "op-path" }, key.split(" ").slice(1).join(" "))]; }
function score(label, value, note) {
  const v = value == null ? null : Math.max(0, Math.min(1, value));
  return h("div", { class: "score" }, h("div", { class: "muted small" }, label), h("div", { class: "v" }, pct(v)),
    h("div", { class: "bar" }, h("i", { style: `width:${v == null ? 0 : Math.round(v * 100)}%;background:${v == null ? "var(--line)" : v >= .9 ? "var(--good)" : v >= .6 ? "var(--warn)" : "var(--bad)"}` })),
    note ? h("div", { class: "muted small" }, note) : null);
}
function stat(label, value, note) {
  return h("div", { class: "score" }, h("div", { class: "muted small" }, label), h("div", { class: "v" }, value), note ? h("div", { class: "muted small" }, note) : null);
}
function guideBox(phase) { return h("div", { class: "guide" }, h("b", {}, phase.owner + ". "), phase.guide); }
const currentApi = () => state.overview.apis.find((a) => a.name === state.api);
function json(value) { return JSON.stringify(value, null, 2); }

/* ---------- shell ---------- */
async function init() {
  state.role = pref("role") || "writer";
  state.user = pref("user") || "";
  state.api = pref("api.selected") || "device";
  const user = $("#user"); user.value = state.user;
  user.addEventListener("change", () => { state.user = user.value.trim(); pref("user", state.user); });
  renderRoles();
  try { state.overview = await call("GET", "/api/apidocs/overview"); }
  catch (e) { fill($("#main"), h("div", { class: "empty" }, h("h1", {}, "Couldn't load the API docs framework"), h("p", {}, e.message))); return; }
  if (!state.overview.apis.some((a) => a.name === state.api)) state.api = state.overview.apis[0].name;
  $("#repo").textContent = state.overview.repo;
  const hash = location.hash.replace("#", "");
  if (hash) state.phase = hash;
  window.addEventListener("hashchange", () => { state.phase = location.hash.replace("#", "") || "contract"; render(); });
  render(); refreshGit();
}
function renderRoles() {
  fill($("#roles"), Object.entries(ROLE_NAMES).map(([id, name]) => h("button", { role: "radio", "aria-checked": String(state.role === id),
    onclick: () => { state.role = id; pref("role", id); renderRoles(); render(); } }, name)));
}
function go(phase) { if (location.hash !== "#" + phase) location.hash = phase; else render(); }
function phaseBadge(id) {
  const a = currentApi(); if (!a) return null;
  const t = a.totals;
  if (id === "contract") return a.errors ? h("span", { class: "badge bad" }, a.errors + " errors") : h("span", { class: "badge good" }, t.operations + " ops");
  if (id === "reference") return h("span", { class: "badge " + (a.reference >= .9 ? "good" : a.reference >= .6 ? "warn" : "bad") }, pct(a.reference));
  if (id === "playground") return h("span", { class: "badge " + (a.examples >= .9 ? "good" : "warn") }, pct(a.examples));
  if (id === "review") { const done = a.reviews.reviewed || 0; return h("span", { class: "badge " + (done === t.operations ? "good" : "") }, `${done}/${t.operations}`); }
  return null;
}
function render() {
  const o = state.overview;
  fill($("#status"), h("span", { class: "chip accent" }, "API v" + o.version), h("span", { class: "chip" }, o.oasdiff ? "oasdiff ✓" : "oasdiff not installed"),
    h("span", { class: "chip" }, "Docs: " + o.rag));
  fill($("#apis"), o.apis.map((a) => h("button", { role: "radio", "aria-checked": String(a.name === state.api),
    onclick: () => { state.api = a.name; pref("api.selected", a.name); state.reviewKey = null; render(); } },
    h("span", { class: "t" }, a.title), a.errors ? h("span", { class: "badge bad" }, a.errors) : h("span", { class: "badge good" }, "✓"))));
  fill($("#phases"), o.phases.map((p, i) => h("button", { class: "phase-tab", "aria-current": String(state.phase === p.id), onclick: () => go(p.id) },
    h("span", { class: "num" }, i + 1), h("span", { class: "label" }, h("span", { class: "t" }, p.title), h("span", { class: "o" }, p.owner + (PER_API.has(p.id) ? " · per API" : ""))),
    phaseBadge(p.id))));
  fill($("#framework"), h("button", { class: "phase-tab", "aria-current": String(state.phase === "governance"), onclick: () => go("governance") },
    h("span", { class: "num gov" }, "⚖"), h("span", { class: "label" }, h("span", { class: "t" }, "API governance"), h("span", { class: "o" }, "Gates, evals, CI, style, policy"))));
  const view = VIEWS[state.phase] || VIEWS.contract;
  const main = $("#main");
  fill(main, h("p", { class: "muted" }, "Loading…"));
  view().then((nodes) => fill(main, nodes)).catch((e) => fill(main, h("div", { class: "panel" }, h("h2", {}, "Something went wrong"), h("p", {}, e.message))));
}
async function refreshGit() {
  try {
    const g = await call("GET", "/api/git");
    const mine = g.changes.filter((c) => /^(docs\/openapi|docs\/api-reference|docs\/playground|requests\/)/.test(c.path));
    fill($("#git"), mine.length ? h("ul", { class: "small" }, mine.map((c) => h("li", {}, h("code", {}, c.status), " ", c.path)))
      : h("p", { class: "muted small" }, "Nothing to commit."), h("p", { class: "muted small" }, "Branch: ", h("code", {}, g.branch || "?")));
  } catch (e) { /* git isn't available: nothing to show */ }
}
function phaseHead(id, title, extra) {
  const p = state.overview.phases.find((x) => x.id === id);
  const a = currentApi();
  return [h("div", { class: "panel-head" }, h("div", {}, h("h1", {}, title || p.title),
    h("div", { class: "muted" }, PER_API.has(id) ? a.title + " · " : "", (p ? p.controls.evals.concat(p.controls.gates) : []).join(" · "))), extra || null),
    p ? guideBox(p) : null];
}
function invalidate(...prefixes) { for (const k of Object.keys(state.cache)) if (prefixes.some((p) => k.startsWith(p))) delete state.cache[k]; }

/* ---------- 1. Contract ---------- */
async function viewContract() {
  const r = await cached("contract:" + state.api, `/api/apidocs/${state.api}/contract`);
  const t = r.totals;
  return [
    phaseHead("contract"),
    h("div", { class: "panel" },
      h("table", { class: "kv" }, h("tbody", {},
        h("tr", {}, h("th", {}, "Document"), h("td", {}, h("code", {}, r.spec), ` · OpenAPI ${r.openapi} · version ${r.version}`)),
        h("tr", {}, h("th", {}, "Generated from"), h("td", {}, h("code", {}, r.code), " and the shared models (FastAPI)")),
        h("tr", {}, h("th", {}, "Docs layer"), h("td", {}, h("code", {}, r.overlay), " · ", h("code", {}, r.examples))))),
      h("div", { class: "scores", style: "margin-top:12px" },
        score("Reference complete", r.score, "E-REFERENCE"),
        stat("Operations", t.operations, `${t.described_operations} described`),
        stat("Errors in the code", t.errors_in_code, `${t.errors_declared} declared · ${t.errors_missing} missing`),
        stat("Fields", t.fields, `${t.described_fields} described`),
        stat("With examples", `${t.operations_with_examples}/${t.operations}`))),
    h("div", { class: "panel" }, h("h2", {}, "What the code returns, and what the contract declares"),
      h("p", { class: "muted small" }, "Error codes come from the routers: auth dependencies (401), validation (422), HTTPException and ValueError raised by each route and the functions it calls. Green: declared. Red: the code returns it but the contract doesn't say so. Amber: declared, but nothing returns it."),
      h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Operation"), h("th", {}, "Summary"), h("th", {}, "Code"), h("th", {}, "Errors"))),
        h("tbody", {}, r.operations.map((op) => {
          const code = Object.keys(op.code_errors).map(Number);
          const all = [...new Set(code.concat(op.declared_errors))].sort();
          return h("tr", {}, h("td", {}, opLabel(op.key), op.deprecated ? h("span", { class: "chip warn" }, " deprecated") : null), h("td", {}, op.summary),
            h("td", { class: "small mono" }, op.code ? `${op.code.function}() :${op.code.line}` : "—"),
            h("td", {}, h("div", { class: "codes" }, all.map((c) => h("span", {
              class: "code " + (code.includes(c) && op.declared_errors.includes(c) ? "ok" : code.includes(c) ? "missing" : "extra"),
              title: op.code_errors[c] || "declared in the docs layer only" }, c)))));
        })))),
    h("div", { class: "panel" }, h("h2", {}, "Findings"), findingsList(r.findings, "The contract declares everything the code returns, and every operation, parameter, and field is described.")),
  ];
}

/* ---------- 2. Reference ---------- */
async function viewReference() {
  const r = await cached("contract:" + state.api, `/api/apidocs/${state.api}/contract`);
  return [
    phaseHead("reference"),
    h("div", { class: "panel" }, h("h2", {}, "API description"), h("div", { class: "prose" }, richText(r.info_description)),
      h("p", { class: "muted small" }, "Edit in ", h("code", {}, r.overlay), ", then run ", h("code", {}, "python services/platform-api-v2/scripts/export_openapi.py"), ".")),
    h("div", { class: "panel" }, h("h2", {}, "Operations"), r.operations.map((op) => h("details", { class: "op" },
      h("summary", {}, opLabel(op.key), h("span", { class: "sum" }, op.summary), op.findings.length ? h("span", { class: "badge warn" }, op.findings.length) : h("span", { class: "badge good" }, "✓")),
      h("div", { class: "body" },
        op.description ? h("div", { class: "prose" }, richText(op.description)) : h("p", { class: "muted" }, "No description yet."),
        op.parameters.length ? [h("h3", {}, "Parameters"), h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Name"), h("th", {}, "In"), h("th", {}, "Description"), h("th", {}, "Examples"))),
          h("tbody", {}, op.parameters.map((p) => h("tr", {}, h("td", {}, h("code", {}, p.name), p.required ? h("span", { class: "who-tag" }, "required") : null), h("td", {}, p.in),
            h("td", {}, p.description ? richText(p.description) : h("span", { class: "chip bad" }, "missing")), h("td", { class: "small" }, p.examples.join(", ") || "—")))))] : null,
        h("h3", {}, "Responses"),
        h("table", {}, h("tbody", {}, Object.entries(op.responses).map(([code, res]) => h("tr", {}, h("td", {}, h("span", { class: "code " + (code < 400 ? "ok" : "") }, code)),
          h("td", {}, richText(res.description)), h("td", { class: "small mono" }, res.media.join(", ")), h("td", { class: "small" }, res.examples.join(", ")))))),
        findingsList(op.findings, "Complete.")))),
    ),
    h("div", { class: "panel" }, h("h2", {}, "Schemas"), h("p", { class: "muted small" }, "Field descriptions come from the docs layer; shared schemas such as ProblemDetail from overlays/_shared.yaml."),
      r.schemas.map((s) => h("details", { class: "op" }, h("summary", {}, h("b", {}, s.schema), h("span", { class: "sum" }, s.description || ""),
        h("span", { class: "badge " + (s.fields.every((f) => f.description) ? "good" : "warn") }, `${s.fields.filter((f) => f.description).length}/${s.fields.length}`)),
        h("div", { class: "body" }, h("table", {}, h("tbody", {}, s.fields.map((f) => h("tr", {}, h("td", {}, h("code", {}, f.name), f.required ? h("span", { class: "who-tag" }, "required") : null),
          h("td", {}, f.description ? richText(f.description) : h("span", { class: "chip bad" }, "missing")))))))))),
  ];
}

/* ---------- 3. Grounding ---------- */
const STATUS_ORDER = ["unsupported", "needs-sme", "sme-approved", "supported", "grounded", "label"];
const STATUS_TEXT = { grounded: "Every specific found", supported: "A docs passage says it", label: "Too short to claim anything",
  "sme-approved": "Confirmed in the SME review", "needs-sme": "Nothing to check: the SME confirms it", unsupported: "A specific appears nowhere" };
async function viewGrounding() {
  const g = await cached("ground:" + state.api, `/api/apidocs/${state.api}/grounding`);
  const shown = g.sentences.filter((s) => !state.filter || s.status === state.filter).sort((a, b) => STATUS_ORDER.indexOf(a.status) - STATUS_ORDER.indexOf(b.status));
  return [
    phaseHead("grounding"),
    h("div", { class: "panel" }, h("div", { class: "scores" }, score("Grounded or confirmed", g.score, "E-GROUND"),
      STATUS_ORDER.filter((s) => g.counts[s]).map((s) => stat(s, g.counts[s], STATUS_TEXT[s]))),
      h("p", { class: "muted small" }, "Evidence, in order: the route's code and the functions it calls; the contract without its prose (with limits derived from patterns); the recorded playground responses; the sources the docs layer cites; then the ", g.rag, "; then the reference facts in apidocs.yaml.")),
    h("div", { class: "panel" },
      h("div", { class: "filters" }, h("button", { "aria-pressed": String(!state.filter), onclick: () => { state.filter = null; render(); } }, `All (${g.sentences.length})`),
        STATUS_ORDER.filter((s) => g.counts[s]).map((s) => h("button", { "aria-pressed": String(state.filter === s), onclick: () => { state.filter = s; render(); } }, `${s} (${g.counts[s]})`))),
      h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Sentence"), h("th", {}, "Status"), h("th", {}, "Evidence"))),
        h("tbody", {}, shown.slice(0, 300).map((s) => h("tr", {},
          h("td", {}, h("div", { class: "sentence" }, richText(s.sentence)), h("div", { class: "where small muted mono" }, s.where)),
          h("td", {}, h("span", { class: "chip " + s.status }, s.status)),
          h("td", { class: "small" }, s.atoms.length ? h("div", { class: "atoms" }, s.atoms.map((a) => h("span", { class: "atom" + (a.found_in ? "" : " missing"), title: a.found_in || "not found" }, a.text))) : null,
            s.evidence.map((e) => h("div", { class: "muted" }, e)), s.detail ? h("div", { class: "muted" }, s.detail) : null)))))),
  ];
}

/* ---------- 4. Google style ---------- */
async function viewStyle() {
  const s = await cached("style:" + state.api, `/api/apidocs/${state.api}/style`);
  return [
    phaseHead("style"),
    h("div", { class: "panel" }, h("div", { class: "scores" }, score("Google style", s.score, "E-STYLE"), stat("Lines checked", s.lines), stat("Findings", s.findings.length)),
      h("p", { class: "muted small" }, "The same rules (GG-…) that check the API pages, here applied to every description and example label inside the contract. The full rule list is under API governance → Style guide.")),
    h("div", { class: "panel" }, h("h2", {}, "Findings"), findingsList(s.findings, "The descriptions follow the Google developer documentation style guide.")),
  ];
}

/* ---------- 5. Playground data ---------- */
function curlFor(step, base, token) {
  const [m, path] = step.operation.split(" ");
  let url = base + path.replace(/\{(\w+)\}/g, (_, k) => encodeURIComponent((step.path || {})[k] ?? `{${k}}`));
  const q = Object.entries(step.query || {}); if (q.length) url += "?" + q.map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join("&");
  const parts = [`curl -X ${m} "${url}"`];
  if (step.auth !== false) parts.push(`  -H "Authorization: Bearer ${token}"`);
  if (step.body != null) parts.push(`  -H "Content-Type: application/json"`, `  -d '${JSON.stringify(step.body)}'`);
  return parts.join(" \\\n");
}
async function viewPlayground() {
  const p = await cached("play:" + state.api, `/api/apidocs/${state.api}/playground`);
  const run = state.runs[state.api];
  const results = run ? Object.fromEntries(run.outcomes.filter((o) => !o.probe).map((o) => [o.name, o])) : {};
  const runButtons = can("run_examples") ? h("div", { class: "row" },
    h("button", { class: "primary", onclick: (e) => busy(e.target, async () => { state.runs[state.api] = await call("POST", `/api/apidocs/${state.api}/playground/run`, {}); toast(`${state.runs[state.api].passed} of ${state.runs[state.api].total} checks passed`); render(); }, "Running on a fresh sandbox…") }, "Run on a fresh sandbox"),
    h("button", { class: "secondary", onclick: (e) => { if (!confirm("Record what the service returns into every example file? Review the change in your pull request, then re-export the contract.")) return; busy(e.target, async () => { state.runs[state.api] = await call("POST", `/api/apidocs/${state.api}/playground/run`, { record: true }); invalidate("play:", "contract:", "ground:"); toast("Recorded. Re-export the contract to publish the new examples."); render(); refreshGit(); }, "Recording…"); } }, "Record responses"),
    h("span", { class: "muted small" }, "Starts the reference service on port 8090, runs every API's steps in order, and stops it.")) : lockNote("run_examples");
  return [
    phaseHead("playground"),
    h("div", { class: "panel" }, h("div", { class: "scores" }, score("Operations with examples", p.score, "E-EXAMPLES"), stat("Steps", p.steps.length),
      run ? stat("Last run", `${run.passed}/${run.total}`, "checks passed, including 401 probes") : stat("Last run", "—", "not run in this session")),
      h("p", { class: "muted small" }, "Readers get these values prefilled in the playground (", h("code", {}, p.files.playground_html), "), with the token ", h("code", {}, p.token), " filled in. Test data: ", h("code", {}, p.files.examples), "."),
      runButtons, findingsList(p.findings.concat(run ? run.findings : []), "The test data validates against the contract.")),
    h("div", { class: "panel" }, h("h2", {}, "Steps, in the order they run"), p.steps.map((s) => {
      const r = results[s.name];
      return h("details", { class: "op" }, h("summary", {}, opLabel(s.operation), h("span", { class: "sum" }, s.summary || s.name, s.document === false ? " (setup)" : ""),
        h("span", { class: "code " + (s.status < 400 ? "ok" : "extra") }, s.status), r ? h("span", { class: "chip " + r.result }, r.result) : null),
        h("div", { class: "body" }, h("div", { class: "grid2" },
          h("div", {}, h("h3", {}, "Request"), h("pre", {}, curlFor(s, p.base_url, p.token))),
          h("div", {}, h("h3", {}, "Documented response"), s.response != null ? h("pre", {}, json(s.response)) : h("p", { class: "muted small" }, s.status === 204 ? "No body (204)." : "Not recorded yet."))),
          r && r.problems && r.problems.length ? findingsList(r.problems.map((m) => ({ level: "error", message: m }))) : null));
    })),
  ];
}

/* ---------- 6. Guides ---------- */
async function viewGuides() {
  const g = await cached("guides", "/api/apidocs/guides");
  const chosen = new Set();
  const startButton = can("start_request") ? h("button", { class: "primary", onclick: (e) => {
    if (!chosen.size) { toast("Choose the operations that the guide should cover.", true); return; }
    busy(e.target, async () => { const r = await call("POST", "/api/apidocs/guides/request", { operations: [...chosen] }); toast(`Started ${r.id}: ${r.title}. Open it in General docs → Requests.`); refreshGit(); });
  } }, "Start a docflow request for a usage guide") : lockNote("start_request");
  return [
    phaseHead("guides"),
    h("div", { class: "panel" }, h("div", { class: "scores" }, score("Operations used in a guide", g.score, `${g.covered} of ${g.operations}`),
      Object.values(g.kinds).map((k) => stat(k.title, k.pages.filter((p) => p.exists).length + " pages")))),
    Object.entries(g.kinds).filter(([id]) => id !== "reference").map(([id, k]) => h("div", { class: "panel" }, h("h2", {}, k.title), h("p", { class: "muted" }, k.purpose),
      h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Page"), h("th", {}, "Words"), h("th", {}, "Runnable"), h("th", {}, "Operations it uses"))),
        h("tbody", {}, k.pages.map((p) => h("tr", {}, h("td", {}, h("div", {}, p.title || "—"), h("div", { class: "small mono muted" }, p.path),
          !p.exists ? h("span", { class: "chip bad" }, "missing") : !p.in_nav ? h("span", { class: "chip warn" }, "not in nav") : null),
          h("td", {}, p.words), h("td", {}, p.examples || "—"), h("td", {}, h("div", { class: "codes" }, p.operations.map((o) => h("span", { class: "code" }, o)))))))))),
    h("div", { class: "panel" }, h("h2", {}, "Operations no guide uses yet"),
      g.gaps.length ? [h("p", { class: "muted small" }, "Each is a candidate for a usage guide. Choose the ones that belong to one task, then start a request: it goes through the shared docflow workflow (stories, RAG coverage, brief, IA, draft, review) on the API track."),
        h("div", { class: "cards" }, g.gaps.map((x) => h("label", { class: "card row", style: "font-weight:400" },
          h("input", { type: "checkbox", onchange: (e) => (e.target.checked ? chosen.add(x.key) : chosen.delete(x.key)) }), opLabel(x.key), h("span", { class: "muted small" }, x.title)))),
        h("div", { style: "margin-top:10px" }, startButton)] : h("p", { class: "muted" }, "✓ Every operation appears in at least one guide.")),
    h("div", { class: "panel" }, h("h2", {}, "Findings"), findingsList(g.findings)),
  ];
}

/* ---------- 7. Versioning ---------- */
async function viewVersioning() {
  const key = "version:" + state.base;
  let v;
  try { v = await cached(key, `/api/apidocs/version?base=${encodeURIComponent(state.base)}`); }
  catch (e) { v = { error: e.message }; }
  const refBox = h("div", { class: "ref-input" }, h("label", {}, "Compare with", h("input", { type: "text", value: state.base, id: "base-ref" })),
    h("button", { class: "secondary", onclick: () => { state.base = $("#base-ref").value.trim() || "origin/main"; render(); } }, "Compare"),
    h("button", { class: "ghost", onclick: () => { invalidate("version:"); render(); } }, "Refresh"));
  if (v.error) return [phaseHead("versioning"), h("div", { class: "panel" }, refBox, findingsList([{ level: "error", message: v.error }]))];
  const approvals = (v.approvals || []);
  return [
    phaseHead("versioning"),
    h("div", { class: "panel" }, refBox,
      h("div", { class: "scores", style: "margin-top:12px" },
        stat("Version", h("span", { class: "version-line" }, `${v.base_version || "—"} → ${v.version}`), `this change is a ${v.bump} bump`),
        stat("The changes need", v.required, v.required === "none" ? "nothing changed" : `→ ${v.expected}`),
        stat("Changelog", v.has_changelog_section ? "✓" : "missing", v.changelog),
        stat("Compared with", h("code", {}, (v.since || "").slice(0, 10)), v.engine)),
      findingsList(v.findings, "The version, the changes, the deprecations, and the changelog agree.")),
    h("div", { class: "panel" }, h("h2", {}, "What changed"),
      Object.entries(v.apis).map(([name, d]) => h("details", { class: "op", open: d.changes && d.changes.some((c) => c.level === "breaking") },
        h("summary", {}, h("b", {}, state.overview.apis.find((a) => a.name === name).title), h("span", { class: "sum" }, d.changed ? `${d.changes.length} changes, needs ${d.required}` : "unchanged"),
          d.counts && d.counts.breaking ? h("span", { class: "chip breaking" }, d.counts.breaking + " breaking") : null),
        h("div", { class: "body" }, d.changes && d.changes.length ? h("table", {}, h("tbody", {}, d.changes.slice(0, 200).map((c) => h("tr", {},
          h("td", {}, h("span", { class: "chip " + (c.effective || c.level) }, c.level === "breaking" && c.effective !== "breaking" ? "approved correction" : c.level)),
          h("td", { class: "small" }, c.operation ? opLabel(c.operation) : null), h("td", { class: "small" }, c.text,
            c.approval ? h("div", { class: "muted" }, "approval ", h("code", {}, c.approval.id), c.approval.approved_by ? ` by ${c.approval.approved_by}` : " — waiting for the API owner") : null)))))
          : h("p", { class: "muted small" }, d.changed ? "Descriptions and examples only." : "No change."))))),
    h("div", { class: "panel" }, h("h2", {}, "Approvals (G-API1)"),
      h("p", { class: "muted small" }, "A breaking change passes only with the API owner's approval in ", h("code", {}, v.policy.approvals_file), ", and only for a correction: the contract now says what the service already did. Anything else ships as a new major API."),
      approvals.length ? approvals.map((a) => h("div", { class: "card" }, h("div", { class: "card-head" }, h("b", {}, a.id), h("span", { class: "chip" }, "version " + (a.version || "?")),
        a.approved_by ? h("span", { class: "chip good" }, `approved by ${a.approved_by} on ${a.date}`) : h("span", { class: "chip warn" }, "waiting for approval")),
        h("p", {}, richText(a.reason || "")), a.evidence ? h("p", { class: "muted small" }, "Evidence: ", h("code", {}, a.evidence)) : null,
        !a.approved_by ? (can("approve_change") ? h("button", { class: "primary", onclick: (e) => busy(e.target, async () => {
          await call("POST", `/api/apidocs/approvals/${encodeURIComponent(a.id)}/approve`); invalidate("version:"); toast("Approved. Commit approvals.yaml with the change."); render(); refreshGit(); }) }, "Approve this correction") : lockNote("approve_change")) : null))
        : h("p", { class: "muted" }, "No approvals recorded.")),
    h("div", { class: "panel" }, h("h2", {}, "Changelog draft for " + v.version),
      h("p", { class: "muted small" }, "Generated from the changes. Edit it into ", h("code", {}, v.changelog), " in reader terms, or run ", h("code", {}, "python -m docflow api changelog --write"), "."),
      h("pre", { class: "draft" }, v.draft), h("button", { class: "secondary", onclick: () => navigator.clipboard.writeText(v.draft).then(() => toast("Copied")) }, "Copy")),
    h("div", { class: "panel" }, h("h2", {}, "Policy"), h("table", { class: "kv" }, h("tbody", {},
      h("tr", {}, h("th", {}, "Version source"), h("td", {}, h("code", {}, v.policy.version_file))),
      h("tr", {}, h("th", {}, "Patch"), h("td", {}, "Descriptions, summaries, and examples only")),
      h("tr", {}, h("th", {}, "Minor"), h("td", {}, "Additions, deprecations, and approved corrections")),
      h("tr", {}, h("th", {}, "Major"), h("td", {}, "Breaking changes: a new major API, not a v2 release")),
      h("tr", {}, h("th", {}, "Deprecation"), h("td", {}, `since, sunset (at least ${v.policy.min_deprecation_days} days later), and a replacement operation; removal only after the sunset`)),
      h("tr", {}, h("th", {}, "Published policy"), h("td", {}, h("code", {}, v.policy.page)))))),
  ];
}

/* ---------- 8. Review ---------- */
async function viewReview() {
  const s = await cached("reviews:" + state.api, `/api/apidocs/${state.api}/reviews`);
  if (!state.reviewKey || !s.operations.some((o) => o.key === state.reviewKey)) state.reviewKey = s.operations[0] && s.operations[0].key;
  const op = s.operations.find((o) => o.key === state.reviewKey);
  const answers = Object.assign({}, (op.review && op.status !== "stale" && op.review.checklist) || {});
  let notes = (op.review && op.review.notes) || "";
  const mine = (item) => item.who === state.role;
  const checklist = s.checklist.map((item) => h("div", { class: "check-item" },
    h("div", {}, item.ask, h("span", { class: "who-tag" }, ROLE_NAMES[item.who])),
    h("div", { class: "yn" }, [["yes", true, "Yes"], ["no", false, "No"]].map(([cls, value, label]) => h("button", { class: cls, disabled: !mine(item) || !can("review"),
      "aria-pressed": String(answers[item.id] === value), onclick: (e) => { answers[item.id] = answers[item.id] === value ? null : value;
        e.target.parentNode.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", "false")); if (answers[item.id] === value) e.target.setAttribute("aria-pressed", "true"); } }, label)))));
  const save = can("review") ? h("button", { class: "primary", onclick: (e) => busy(e.target, async () => {
    const mineAnswers = Object.fromEntries(s.checklist.filter(mine).map((i) => [i.id, answers[i.id] ?? null]));
    await call("PUT", `/api/apidocs/${state.api}/reviews`, { key: op.key, answers: mineAnswers, notes });
    invalidate("reviews:", "ground:"); state.overview = await call("GET", "/api/apidocs/overview"); toast("Saved to docs/openapi/v2/reviews.yaml"); render(); refreshGit();
  }) }, `Save my answers as ${ROLE_NAMES[state.role]}`) : lockNote("review");
  return [
    phaseHead("review"),
    h("div", { class: "review-layout" },
      h("div", { class: "panel" }, h("h2", {}, "Operations"), h("div", { class: "filters" }, Object.entries(s.counts).map(([k, n]) => h("span", { class: "chip " + k }, `${n} ${k}`))),
        h("div", { class: "ops-list" }, s.operations.map((o) => h("button", { title: o.key, "aria-current": String(o.key === state.reviewKey), onclick: () => { state.reviewKey = o.key; render(); } },
          method(o.key), h("span", { class: "op-path" }, o.key.split(" ")[1]), h("span", { class: "chip " + o.status }, o.status))))),
      h("div", {},
        h("div", { class: "panel" }, h("div", { class: "panel-head" }, h("h2", {}, opLabel(op.key)), h("span", { class: "chip " + op.status }, op.status)),
          h("div", { class: "prose" }, richText(op.description)),
          h("p", { class: "muted small" }, "Errors: ", op.declared_errors.join(", ") || "none", " · Parameters: ", op.parameters.map((p) => p.name).join(", ") || "none",
            " · Fingerprint ", h("code", {}, op.fingerprint)),
          op.review ? h("p", { class: "muted small" }, "Last saved ", op.review.date, " by ", Object.entries(op.review.by || {}).map(([r, w]) => `${w} (${ROLE_NAMES[r] || r})`).join(", "),
            op.status === "stale" ? " — the operation changed since then, so the review starts again." : "") : null),
        h("div", { class: "panel" }, h("h2", {}, "For the SME to confirm"),
          op.to_confirm.length ? h("ul", { class: "findings" }, op.to_confirm.map((c) => h("li", { class: c.status === "unsupported" ? "error" : c.status === "needs-sme" ? "warning" : "" },
            h("span", { class: "chip " + c.status }, c.status), " ", richText(c.sentence), h("div", { class: "where" }, c.where))))
            : h("p", { class: "muted small" }, "✓ E-GROUND traced every sentence of this operation to evidence."),
          h("p", { class: "muted small" }, "Checking “", s.checklist.find((i) => i.id === "accuracy").ask, "” confirms these sentences in E-GROUND.")),
        h("div", { class: "panel" }, h("h2", {}, "Checklist"), checklist,
          h("label", { style: "margin-top:10px" }, "Notes", h("textarea", { oninput: (e) => (notes = e.target.value) }, notes)),
          h("div", { class: "row", style: "margin-top:10px" }, save)))),
  ];
}

/* ---------- 9. Publish ---------- */
async function viewPublish() {
  const p = await cached("publish", "/api/apidocs/publish");
  return [
    phaseHead("publish"),
    h("div", { class: "panel" }, h("h2", {}, "Contract export"),
      h("p", {}, p.export.ok ? h("span", { class: "chip good" }, "up to date") : h("span", { class: "chip bad" }, "out of date"), " ",
        h("code", {}, "python scripts/export_openapi.py --check"), " (CI fails the same way)"),
      p.export.ok ? null : h("pre", {}, p.export.output)),
    p.outputs.map((o) => h("div", { class: "panel" }, h("h2", {}, o.title), h("table", {}, h("tbody", {}, o.items.map((i) => h("tr", {},
      h("td", {}, i.ok ? "✓" : "✗"), h("td", {}, i.what), h("td", { class: "small mono" }, i.path), h("td", { class: "small muted" }, i.note))))))),
    h("div", { class: "panel" }, h("h2", {}, "Versioning pages"), h("table", {}, h("tbody", {},
      h("tr", {}, h("td", {}, p.changelog.exists ? "✓" : "✗"), h("td", {}, "Changelog"), h("td", { class: "small mono" }, p.changelog.path), h("td", { class: "small muted" }, p.changelog.in_nav ? "in the navigation" : "not in the navigation")),
      h("tr", {}, h("td", {}, p.policy.exists ? "✓" : "✗"), h("td", {}, "Versioning policy"), h("td", { class: "small mono" }, p.policy.path), h("td", {}))))),
  ];
}

/* ---------- API governance ---------- */
async function viewGovernance() {
  const g = await cached("gov", "/api/apidocs/governance");
  const tabs = [["overview", "Overview"], ["evals", `Evals (${g.evals.length})`], ["ci", `CI checks (${g.ci.checks.length})`], ["style", "Style guide"], ["review", "Review & policy"]];
  const tabBar = h("div", { class: "tabs", role: "tablist" }, tabs.map(([id, label]) => h("button", { role: "tab", "aria-selected": String(state.govTab === id), onclick: () => { state.govTab = id; render(); } }, label)));
  let body;
  if (state.govTab === "overview") {
    body = [h("div", { class: "panel" }, h("h2", {}, "Principles"), h("ol", { class: "principles" }, g.principles.map((p) => h("li", {}, p)))),
      h("div", { class: "panel" }, h("h2", {}, "Phases and their controls"), h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Phase"), h("th", {}, "Owner"), h("th", {}, "Evals"), h("th", {}, "Gates"))),
        h("tbody", {}, g.phases.map((p) => h("tr", {}, h("td", {}, h("a", { href: "#" + p.id }, p.title)), h("td", {}, p.owner), h("td", {}, p.controls.evals.join(", ") || "—"), h("td", {}, p.controls.gates.join(", ") || "—")))))),
      h("div", { class: "panel" }, h("h2", {}, "Human gates"), h("div", { class: "gates" }, g.gates.map((x) => h("div", { class: "gate-brief" }, h("b", {}, `${x.id} · ${x.name}`),
        h("div", { class: "small" }, x.decides), h("div", { class: "muted small" }, `${x.who} · ${x.jira}`))))),
      h("div", { class: "panel" }, h("h2", {}, "Shared with the General track"), h("p", { class: "muted" }, "Requests and Jira stories, RAG coverage, briefs and fact check, content strategy and IA, the guardrails (", g.guardrails.length, " rules), reuse, channels, and the gates G1–G4 come from the same engine. Guides you start from the Guides phase go through them on the API track."))];
  } else if (state.govTab === "evals") {
    body = h("div", { class: "panel" }, h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Eval"), h("th", {}, "Measures"), h("th", {}, "How"), h("th", {}, "CI"))),
      h("tbody", {}, g.evals.map((e) => h("tr", {}, h("td", {}, h("b", {}, e.id)), h("td", {}, e.measures), h("td", { class: "small" }, e.how), h("td", {}, e.ci ? "✓" : ""))))));
  } else if (state.govTab === "ci") {
    body = h("div", { class: "panel" }, h("div", { class: "filters" }, Object.entries(g.ci.counts).map(([k, n]) => h("span", { class: "chip" }, `${n} ${k}`))),
      h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Check"), h("th", {}, "Category"), h("th", {}, "Workflow · job"), h("th", {}, "Effect"))),
        h("tbody", {}, g.ci.checks.map((c) => h("tr", {}, h("td", {}, h("div", {}, c.step), h("div", { class: "muted small" }, c.what)), h("td", {}, c.category),
          h("td", { class: "small" }, `${c.workflow} · ${c.job}`), h("td", {}, h("span", { class: "chip " + (c.effect === "required" ? "bad" : c.effect === "advisory" ? "" : "warn") }, c.effect)))))));
  } else if (state.govTab === "style") {
    body = h("div", { class: "panel" }, h("h2", {}, g.style.name), h("p", { class: "muted small" }, "Applied to the API pages (Vale and E-STYLE) and to every description inside the contract (Google style phase)."),
      h("table", {}, h("tbody", {}, g.style.rules.map((r) => h("tr", {}, h("td", {}, h("b", {}, r.id)), h("td", {}, r.message), h("td", {}, r.level), h("td", {}, h("a", { href: r.link, target: "_blank", rel: "noopener" }, "guide")))))));
  } else {
    body = [h("div", { class: "panel" }, h("h2", {}, "Per-operation review checklist (G-API2)"), h("table", {}, h("tbody", {}, g.review_checklist.map((i) => h("tr", {}, h("td", {}, ROLE_NAMES[i.who]), h("td", {}, i.ask)))))),
      h("div", { class: "panel" }, h("h2", {}, "Who can do what here"), h("table", {}, h("tbody", {}, Object.entries(g.permissions).map(([k, roles]) => h("tr", {}, h("td", {}, k.replace(/_/g, " ")), h("td", {}, roles.map((r) => ROLE_NAMES[r]).join(", "))))))),
      h("div", { class: "panel" }, h("h2", {}, "Versioning policy"), h("p", {}, `Deprecations give clients at least ${g.versioning.min_deprecation_days} days. oasdiff fails on ${g.versioning.oasdiff_fail_on}.`))];
  }
  return [h("div", { class: "panel-head" }, h("div", {}, h("h1", {}, "API governance"), h("div", { class: "muted" }, g.track.name + " track · " + g.track.style_guide + " style"))), tabBar, body];
}

const VIEWS = { contract: viewContract, reference: viewReference, grounding: viewGrounding, style: viewStyle, playground: viewPlayground,
  guides: viewGuides, versioning: viewVersioning, review: viewReview, publish: viewPublish, governance: viewGovernance };

init();
