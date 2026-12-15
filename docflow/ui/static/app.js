/* docflow interface — a guided walk through every documentation phase.
   Vanilla JS, no build step. All work goes through the /api endpoints in docflow/ui/app.py. */

const PHASES = [
  { id: "intake",   title: "Intake",            owner: "PM",           guide: "Describe what readers need: the problem, who the readers are, the tasks they must complete, and how you'll know the docs are done. This becomes the Jira epic." },
  { id: "stories",  title: "Jira stories",      owner: "PM · Writer",  guide: "docflow drafts one story per page the readers need, using the output type's recommended page set. Each story gets its acceptance criteria and docflow's definition of done. Edit them, then export CSV for Jira import, or JSON." },
  { id: "coverage", title: "Compare with RAG",  owner: "PM · Writer",  guide: "Each story and acceptance criterion is compared with what SmartTouch already documents (the RAG index, or a local index of the published site). Covered items point to the page to update; gaps become new pages." },
  { id: "brief",    title: "Brief & fact check", owner: "Writer · SME", guide: "The writer turns a story into a brief, and docflow gathers evidence from the API contract, repository files, and RAG. The SME approves or rejects each item, resolves conflicts, and confirms every acceptance criterion is backed by approved evidence." },
  { id: "ia",       title: "Strategy & IA",     owner: "Writer · SME", guide: "docflow proposes the content strategy and information architecture: page set, DITA topic types, short descriptions, outlines, navigation, and links. Correct it here. The writer, acting as content lead, and the SME sign it off before drafting." },
  { id: "draft",    title: "Draft",             owner: "Writer",       guide: "Start drafting from the approved structure: docflow syncs the brief, writes skeleton pages, and generates the DITA map. Then draft by hand from the skeletons, or let the AI drafter write to the approved structure inside the guardrails." },
  { id: "review",   title: "Review",            owner: "Writer · SME", guide: "Scored evals (structure, procedure, claims, coverage, DITA, reuse, style guide, outline) and the guardrails that docs-gate enforces. Fix what blocks, and weigh what advises." },
  { id: "channels", title: "Channels",          owner: "Writer",       guide: "One source, many outputs: the web site, the RAG index, and DITA-OT PDF and HTML5. Keys, snippets, and conditional text resolve differently for each channel." },
  { id: "verify",   title: "Verify",            owner: "Writer",       guide: "After publishing: is the page live, and does Ask SmartTouch answer the story's question by citing it?" },
];
const CAN = { edit_request: ["pm", "writer"], stories: ["pm", "writer"], create_brief: ["writer"], edit_brief: ["writer", "sme"],
  decide_evidence: ["sme"], edit_plan: ["writer"], sign_plan: ["writer", "sme"], draft: ["writer"], channels: ["writer"] };
const ROLE_NAMES = { pm: "PM", writer: "Writer", sme: "SME" };

const state = { gov: null, view: null, govTab: "overview", golden: null, meta: null, role: "writer", user: "", requests: [], current: null, phase: null, creating: false, briefKey: null, cache: {} };

/* ---------- helpers ---------- */
function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v == null) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "value") el.value = v;
    else if (k === "checked") el.checked = !!v;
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
  clearTimeout(toast.timer); toast.timer = setTimeout(() => (t.className = "toast"), error ? 7000 : 3000);
}
async function api(method, path, body) {
  const res = await fetch(path, {
    method, headers: { "Content-Type": "application/json", "X-Docflow-Role": state.role, "X-Docflow-User": state.user || state.role },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const type = res.headers.get("content-type") || "";
  const data = type.includes("json") ? await res.json() : await res.text();
  if (!res.ok) {
    const detail = data && data.detail !== undefined ? data.detail : data;
    const message = typeof detail === "string" ? detail : detail.message || JSON.stringify(detail);
    const err = new Error(message); err.detail = detail; throw err;
  }
  return data;
}
async function run(button, fn) {
  const label = button && button.textContent;
  if (button) { button.disabled = true; button.textContent = "Working…"; }
  try { return await fn(); }
  catch (e) { toast(e.message, true); }
  finally { if (button) { button.disabled = false; button.textContent = label; } }
}
function lockNote(action) {
  const roles = CAN[action].map((r) => ROLE_NAMES[r]).join(" or ");
  return h("div", { class: "locked" }, `Switch to the ${roles} role to do this.`);
}
function findingsList(findings, empty = "No findings.") {
  if (!findings || !findings.length) return h("p", { class: "muted small" }, "✓ " + empty);
  return h("ul", { class: "findings" }, findings.map((f) =>
    h("li", { class: f.level }, f.rule ? h("b", {}, f.rule + " ") : null, f.message, f.where ? h("div", { class: "where" }, f.where) : null)));
}
const lines = (text) => String(text || "").split("\n").map((s) => s.trim()).filter(Boolean);

/* ---------- shell ---------- */
async function init() {
  state.meta = await api("GET", "/api/meta");
  state.gov = await api("GET", "/api/governance").catch(() => null);
  state.role = pref("role") || "writer";
  state.user = pref("user") || "";
  $("#repo").textContent = "· " + state.meta.repo;
  const status = $("#status");
  status.append(
    h("span", { class: "chip " + (state.meta.rag ? "good" : "warn"), title: "Coverage and evidence search" }, state.meta.rag ? "RAG connected" : "RAG: local index"),
    h("span", { class: "chip " + (state.meta.ai ? "good" : "") }, state.meta.ai ? "AI drafting on" : "AI drafting off"),
    h("span", { class: "chip " + (state.meta.dita_ot ? "good" : "") }, state.meta.dita_ot ? "DITA-OT ready" : "DITA-OT in CI"));
  const user = $("#user"); user.value = state.user;
  user.addEventListener("change", () => { state.user = user.value.trim(); pref("user", state.user); });
  renderRoles();
  $("#new-request").addEventListener("click", () => { state.creating = true; state.view = null; state.current = null; state.phase = null; render(); });
  await refreshRequests();
  const last = pref("request");
  if (last && state.requests.some((r) => r.id === last)) await openRequest(last);
  else render();
  refreshGit();
}
function renderRoles() {
  const box = $("#roles"); box.replaceChildren();
  for (const [id, name] of Object.entries(ROLE_NAMES)) {
    box.append(h("button", { role: "radio", "aria-checked": String(state.role === id), title: state.meta.roles[id],
      onclick: () => { state.role = id; pref("role", id); renderRoles(); render(); } }, name));
  }
}
async function refreshRequests() {
  state.requests = await api("GET", "/api/requests");
  const list = $("#requests"); list.replaceChildren();
  if (!state.requests.length) list.append(h("li", { class: "muted small" }, "No requests yet."));
  for (const r of state.requests) {
    const phase = PHASES.find((p) => p.id === r.phase);
    list.append(h("li", {}, h("button", { "aria-current": String(state.current && state.current.id === r.id),
      onclick: () => { if (!state.current || state.current.id !== r.id) state.phase = null; state.view = null; openRequest(r.id); } },
      h("div", { class: "rid" }, r.id + " · " + (r.output_type || "")), h("div", {}, r.title),
      h("span", { class: "chip track-" + (r.track || "general"), style: "margin:4px 0" }, (state.meta.tracks[r.track || "general"] || {}).name || r.track),
      h("div", { class: "row small" }, h("span", { class: "chip accent" }, phase ? phase.title : r.phase), r.briefs.length ? h("span", { class: "muted" }, r.briefs.join(", ")) : null))));
  }
}
async function refreshGit() {
  const g = await api("GET", "/api/git").catch(() => ({ changes: [] }));
  const box = $("#git"); box.replaceChildren();
  box.append(h("p", { class: "small muted" }, g.branch ? `Branch ${g.branch}. ` : "", "docflow writes files in the repo. Commit them and open a pull request to review the work."));
  if (!g.changes.length) box.append(h("p", { class: "small" }, "Nothing to commit."));
  else box.append(h("ul", { class: "small mono" }, g.changes.map((c) => h("li", {}, `${c.status} ${c.path}`))));
}
async function openRequest(id) {
  state.creating = false;
  const switching = !state.current || state.current.id !== id;
  state.current = await api("GET", `/api/requests/${id}`);
  pref("request", id);
  if (switching && !state.phase) state.phase = state.current.phase;  // open a request at the phase it has reached
  const briefs = state.current.briefs || [];
  if (!briefs.includes(state.briefKey)) state.briefKey = briefs[0] || null;
  await refreshRequests();
  render();
}
async function reload(phase) {
  if (phase) state.phase = phase;
  await openRequest(state.current.id);
  refreshGit();
}

/* ---------- main ---------- */
function renderPhaseNav() {
  const nav = $("#phases"); nav.replaceChildren();
  const r = state.current;
  const reached = r ? PHASES.findIndex((p) => p.id === r.phase) : -1;
  const open = state.view ? null : state.creating ? "intake" : r ? (state.phase || r.phase) : null;
  $("#phases-title").textContent = r ? `Phases · ${r.id}` : "Phases";
  PHASES.forEach((p, i) => {
    const locked = !r && !(state.creating && i === 0);
    const status = !r ? "" : i < reached ? "done" : i === reached ? "current" : "";
    nav.append(h("button", { class: "phase-tab " + status, "aria-current": String(open === p.id) , disabled: locked,
      title: locked ? "Create or open a request first" : p.guide,
      onclick: () => { state.view = null; state.phase = p.id; render(); } },
      h("span", { class: "num" }, status === "done" ? "✓" : String(i + 1)),
      h("span", { class: "label" }, h("span", { class: "t" }, p.title), h("span", { class: "o" }, p.owner)),
      status === "current" ? h("span", { class: "now" }, "Now") : null));
  });
  if (!r && !state.creating) nav.append(h("p", { class: "small muted", style: "margin:6px 2px 0" }, "Start or open a request to work through the phases."));
  const fw = $("#framework"); fw.replaceChildren();
  fw.append(h("button", { class: "phase-tab", "aria-current": String(state.view === "governance"),
    title: "Human gates, guardrails, evals, and how they are kept honest", onclick: () => { state.view = "governance"; render(); } },
    h("span", { class: "num gov" }, "⛨"),
    h("span", { class: "label" }, h("span", { class: "t" }, "Governance"), h("span", { class: "o" }, "Gates · Guardrails · Evals · Style · CI"))));
}
function render() {
  renderPhaseNav();
  const main = $("#main"); main.replaceChildren();
  if (state.view === "governance") return main.append(governancePage());
  if (state.creating) return main.append(intakeForm(null));
  if (!state.current) return main.append(welcome());
  const r = state.current;
  const currentIndex = PHASES.findIndex((p) => p.id === r.phase);
  main.append(
    h("div", { class: "panel-head" },
      h("div", {}, h("div", { class: "muted mono small" }, `${r.id} · ${(state.meta.tracks[r.requirement.track || (state.meta.profiles[r.requirement.output_type] || {}).track] || {}).name || ""} · ${r.requirement.output_type} · requested by ${r.requester}`), h("h1", {}, r.title)),
      h("span", { class: "chip accent" }, "Now: " + PHASES[currentIndex].title)));
  const phase = PHASES.find((p) => p.id === state.phase) || PHASES[0];
  const body = h("div", {});
  const split = h("div", { class: "split" }, h("div", {}, h("div", { class: "guide" }, h("b", {}, phase.title + ": "), phase.guide), body), sideColumn(r));
  main.append(split);
  const renderer = { intake: () => intakeForm(r), stories: storiesPhase, coverage: coveragePhase, brief: briefPhase, ia: iaPhase,
    draft: draftPhase, review: reviewPhase, channels: channelsPhase, verify: verifyPhase }[phase.id];
  Promise.resolve(renderer()).then((node) => node && body.append(node)).catch((e) => body.append(h("div", { class: "panel" }, h("p", {}, e.message))));
}
function welcome() {
  return h("div", { class: "empty" }, h("div", {},
    h("h1", {}, "Document anything, phase by phase"),
    h("p", {}, "Start a documentation request. docflow takes it from requirements to Jira stories, compares it with what SmartTouch already documents, gathers and fact-checks evidence, proposes the content strategy and information architecture, and then drafts, reviews, publishes to every channel, and verifies."),
    h("div", { class: "row", style: "justify-content:center;margin:14px 0" }, PHASES.map((p, i) => h("span", { class: "chip" }, `${i + 1}. ${p.title}`))),
    h("button", { class: "primary", onclick: () => { state.creating = true; render(); } }, "+ New documentation request")));
}
function sideColumn(r) {
  const items = (r.activity || []).slice().reverse().slice(0, 14);
  return h("div", {}, phaseGovernance(state.phase || r.phase), h("aside", { class: "panel" },
    h("h2", {}, "Activity"),
    h("ul", { class: "activity" }, items.map((a) => h("li", {}, h("b", {}, a.who), ` (${ROLE_NAMES[a.role] || a.role}) ${a.action}`,
      a.detail ? h("div", { class: "muted small" }, a.detail) : null, h("div", { class: "when" }, new Date(a.at).toLocaleString()))))));
}

/* ---------- 1. intake ---------- */
function intakeForm(r) {
  const req = r ? r.requirement : { output_type: state.newTrack === "api" ? "api-how-to" : "user-guide", audience: ["developer"], priority: "Medium" };
  let track = req.track || (state.meta.profiles[req.output_type] || {}).track || "general";
  const editable = can("edit_request");
  const f = {};
  const field = (key, label, el, hint) => { f[key] = el; return h("label", {}, label, hint ? h("span", { class: "hint" }, hint) : null, el); };
  const typeSel = h("select", {});
  const fillTypes = () => fill(typeSel, Object.entries(state.meta.profiles).filter(([, v]) => v.track === track)
    .map(([k, v]) => h("option", { value: k, selected: k === req.output_type }, `${k} (DITA ${v.dita})`)));
  fillTypes();
  const trackPick = h("div", { class: "segmented", role: "radiogroup", "aria-label": "Framework track" });
  const drawTracks = () => fill(trackPick, Object.entries(state.meta.tracks).map(([k, t]) => h("button", { type: "button", role: "radio", "aria-checked": String(k === track),
    disabled: !editable || (r && (r.stories || []).length > 0), title: t.summary,
    onclick: () => { track = k; fillTypes(); drawTracks(); } }, h("b", {}, t.name), h("span", { class: "small muted" }, t.summary))));
  drawTracks();
  const sources = h("textarea", { placeholder: "file:services/platform-api-v2/README.md#Run locally\nnote:Supported on Windows 11\njira:DOCS-9|Port changed to 8090\nurl:https://…|What it says" },
    (req.sources || []).map((s) => s.kind === "file" ? `file:${s.path}${s.locator ? "#" + s.locator : ""}` : s.kind === "note" ? `note:${s.text}` : `${s.kind}:${s.key || s.url}|${s.summary || ""}`).join("\n"));
  const specSel = h("select", {}, h("option", { value: "" }, "— none —"), state.meta.specs.map((s) => h("option", { value: s, selected: req.contract && req.contract.spec === s }, s)));
  const opsBox = h("div", { class: "small" });
  async function loadOps() {
    fill(opsBox, );
    if (!specSel.value) return;
    const ops = await api("GET", `/api/contracts?spec=${encodeURIComponent(specSel.value)}`);
    const chosen = new Set((req.contract && req.contract.operations) || []);
    ops.forEach((op) => opsBox.append(h("label", { class: "row", style: "font-weight:400" }, h("input", { type: "checkbox", value: op.id, checked: chosen.has(op.id) }), op.label)));
  }
  specSel.addEventListener("change", loadOps); loadOps();
  const form = h("div", { class: "panel" },
    h("h2", {}, r ? "Requirement" : "New documentation request"),
    !r ? h("div", { class: "guide" }, h("b", {}, "Intake: "), PHASES[0].guide) : null,
    h("label", { style: "margin-bottom:12px" }, "Framework track", h("span", { class: "hint" }, "Decides the output types, style guide, checks, impact detection, and how examples are run"), trackPick),
    h("div", { class: "grid2" },
      field("title", "Title", h("input", { type: "text", value: req.title || "", placeholder: "Set up the Windows local development environment" })),
      field("output_type", "Output type", typeSel, "Decides the page structure, checks, and DITA topic type"),
      field("product_area", "Product area", h("input", { type: "text", value: req.product_area || "", placeholder: "local development tools" })),
      field("audience", "Audience", h("input", { type: "text", value: (req.audience || []).join(", "), placeholder: "developer, admin" }), "Comma-separated"),
    ),
    h("div", { class: "grid2", style: "margin-top:12px" },
      field("problem", "What do readers need, and why?", h("textarea", { placeholder: "New developers can't get the V2 API running on Windows, so they lose a day on setup." }, req.problem || "")),
      field("outcome", "Outcome for readers", h("textarea", { placeholder: "I can run the API and portal locally on my first day" }, req.outcome || ""), "Completes each story's \u201cso that \u2026\u201d")),
    h("div", { class: "grid2", style: "margin-top:12px" },
      field("reader_tasks", "Reader tasks", h("textarea", { placeholder: "Install Python and the API dependencies\nStart the V2 API and the docs portal" }, (req.reader_tasks || []).join("\n")), "One per line; each becomes a story or joins a recommended page"),
      field("acceptance_criteria", "Acceptance criteria", h("textarea", { placeholder: "Start the API with uvicorn on port 8090\nVerify the API with the health endpoint" }, (req.acceptance_criteria || []).join("\n")), "One per line; checked against RAG and evidence")),
    h("div", { class: "grid3", style: "margin-top:12px" },
      field("target_release", "Target release", h("input", { type: "text", value: req.target_release || "", placeholder: "2.1" })),
      field("due_date", "Due date", h("input", { type: "date", value: req.due_date || "" })),
      field("priority", "Priority", h("select", {}, ["Highest", "High", "Medium", "Low"].map((p) => h("option", { selected: p === req.priority }, p)))),
      field("sme", "SME", h("input", { type: "text", value: req.sme || "", placeholder: "Who approves the facts" }))),
    h("div", { class: "grid2", style: "margin-top:12px" },
      field("sources", "Sources of truth", sources, "file:path#heading · note:fact · jira:KEY|fact · url:link|fact"),
      h("label", {}, "API contract (API guides)", h("span", { class: "hint" }, "Pick the spec and the operations this request covers"), specSel, opsBox)),
    h("div", { class: "row", style: "margin-top:14px" },
      editable ? h("button", { class: "primary", onclick: (e) => run(e.target, save) }, r ? "Save requirement" : "Create request") : lockNote("edit_request"),
      !r ? h("button", { class: "secondary", onclick: () => { state.creating = false; render(); } }, "Cancel") : null));
  async function save() {
    const parseSource = (line) => {
      const [kind, ...rest] = line.split(":"); const value = rest.join(":");
      if (kind === "file") { const [path, locator] = value.split("#"); return { kind, path: path.trim(), ...(locator ? { locator: locator.trim() } : {}) }; }
      if (kind === "note") return { kind, text: value.trim() };
      if (kind === "jira" || kind === "url") { const [ref, summary] = value.split("|"); return { kind, [kind === "jira" ? "key" : "url"]: ref.trim(), summary: (summary || "").trim() }; }
      return null;
    };
    const ops = [...opsBox.querySelectorAll("input:checked")].map((i) => i.value);
    const body = { title: f.title.value, track, output_type: f.output_type.value, product_area: f.product_area.value,
      audience: f.audience.value.split(",").map((s) => s.trim()).filter(Boolean), problem: f.problem.value, outcome: f.outcome.value,
      reader_tasks: lines(f.reader_tasks.value), acceptance_criteria: lines(f.acceptance_criteria.value),
      target_release: f.target_release.value, due_date: f.due_date.value, priority: f.priority.value, sme: f.sme.value,
      sources: lines(sources.value).map(parseSource).filter(Boolean),
      contract: specSel.value && ops.length ? { spec: specSel.value, operations: ops } : null };
    if (r) { await api("PUT", `/api/requests/${r.id}/requirement`, body); toast("Requirement saved"); await reload(); }
    else { const created = await api("POST", "/api/requests", body); toast(`${created.id} created`); state.phase = "stories"; await openRequest(created.id); }
  }
  return form;
}

/* ---------- 2. stories ---------- */
function storiesPhase() {
  const r = state.current;
  const wrap = h("div", { class: "panel" });
  const head = h("div", { class: "panel-head" }, h("h2", {}, `Epic: ${r.epic.summary || "not drafted yet"}`),
    h("div", { class: "row" },
      can("stories") ? h("button", { class: r.stories.length ? "secondary" : "primary", onclick: (e) => run(e.target, async () => {
        if (r.stories.length && !confirm("Redraft the stories? Your edits to them will be replaced.")) return;
        await api("POST", `/api/requests/${r.id}/stories/generate`); toast("Stories drafted"); await reload("stories"); }) }, r.stories.length ? "Redraft stories" : "Draft Jira stories") : null,
      r.stories.length ? h("a", { class: "button", href: `/api/requests/${r.id}/stories.csv` }, "Export CSV for Jira") : null,
      r.stories.length ? h("a", { class: "button", href: `/api/requests/${r.id}/stories.json`, target: "_blank" }, "JSON") : null));
  wrap.append(head);
  if (!r.stories.length) { wrap.append(can("stories") ? h("p", { class: "muted" }, "Draft the stories from the requirement to start.") : lockNote("stories")); return wrap; }
  wrap.append(h("p", { class: "muted small" }, "The CSV uses Jira's import format: Issue Id / Parent Id link each story to the epic. After importing, paste each story's Jira key here so its brief uses it."));
  const edits = r.stories.map((s) => ({ ...s }));
  const cards = h("div", { class: "cards" }, edits.map((s) => {
    const summary = h("input", { type: "text", value: s.summary, oninput: (e) => (s.summary = e.target.value), disabled: !can("stories") });
    const key = h("input", { type: "text", value: s.jira_key || "", placeholder: "Jira key, e.g. DOCS-12", style: "max-width:170px", oninput: (e) => (s.jira_key = e.target.value.trim().toUpperCase()), disabled: !can("stories") });
    const ac = h("textarea", { oninput: (e) => (s.acceptance_criteria = lines(e.target.value)), disabled: !can("stories") }, s.acceptance_criteria.join("\n"));
    return h("div", { class: "card" },
      h("div", { class: "card-head" }, h("span", { class: "chip" }, s.id), summary, key, h("span", { class: "chip accent" }, "DITA " + s.dita_type)),
      h("p", { class: "small" }, `As a ${s.as_a}, I want to ${s.i_want.charAt(0).toLowerCase() + s.i_want.slice(1)} so that ${s.so_that.charAt(0).toLowerCase() + s.so_that.slice(1)}.`),
      h("label", {}, "Acceptance criteria", ac),
      h("details", { class: "small" }, h("summary", {}, "Definition of done"), h("ul", {}, s.definition_of_done.map((d) => h("li", {}, d)))),
      s.brief ? h("p", { class: "small" }, "Brief: ", h("b", {}, s.brief)) : null);
  }));
  wrap.append(cards);
  if (can("stories")) wrap.append(h("div", { class: "row", style: "margin-top:12px" },
    h("button", { class: "primary", onclick: (e) => run(e.target, async () => { await api("PUT", `/api/requests/${r.id}/stories`, { stories: edits }); toast("Stories saved"); await reload(); }) }, "Save stories"),
    h("button", { class: "secondary", onclick: () => { state.phase = "coverage"; render(); } }, "Next: compare with RAG →")));
  return wrap;
}

/* ---------- 3. coverage ---------- */
function coveragePhase() {
  const r = state.current;
  const wrap = h("div", { class: "panel" });
  const cov = r.coverage && r.coverage.stories;
  wrap.append(h("div", { class: "panel-head" }, h("h2", {}, "Coverage against existing documentation"),
    h("button", { class: cov ? "secondary" : "primary", disabled: !r.stories.length, onclick: (e) => run(e.target, async () => {
      await api("POST", `/api/requests/${r.id}/coverage`); toast("Coverage checked"); await reload("coverage"); }) }, cov ? "Run again" : "Compare with RAG")));
  if (!r.stories.length) { wrap.append(h("p", { class: "muted" }, "Draft the stories first.")); return wrap; }
  if (!cov) { wrap.append(h("p", { class: "muted" }, "Not compared yet.")); return wrap; }
  wrap.append(h("p", { class: "small muted" }, `Source: ${r.coverage.source}. Covered = the best matching section contains ≥70% of the criterion's key words; partial ≥40%.`));
  const table = h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Story"), h("th", {}, "Status"), h("th", {}, "Criteria"), h("th", {}, "Page to write"))),
    h("tbody", {}, r.stories.map((s) => {
      const c = cov[s.id] || { status: "gap", criteria: [], matches: [] };
      const pageInput = h("input", { type: "text", style: "min-width:300px", title: s.page || "", value: s.page || "", placeholder: "new page (path chosen when the brief is created)", disabled: !can("stories"),
        onchange: (e) => (s.page = e.target.value.trim()) });
      return h("tr", {},
        h("td", {}, h("b", {}, s.id), " ", s.summary.replace(/^Docs: /, ""),
          c.matches.length ? h("details", { class: "small" }, h("summary", {}, "Closest sections"), h("ul", {}, c.matches.map((m) => h("li", {}, h("span", { class: "mono" }, m.source_path), " — ", m.heading)))) : null),
        h("td", {}, h("span", { class: "chip " + c.status }, c.status)),
        h("td", { class: "small" }, c.criteria.length ? c.criteria.map((x) => h("div", {}, h("span", { class: "chip " + x.status }, x.status), " ", x.criterion,
          x.page ? h("div", { class: "muted mono" }, x.page) : null)) : h("span", { class: "muted" }, "none")),
        h("td", {}, pageInput, h("div", { class: "small muted" }, s.page ? (s.action === "update" ? "Update existing page" : "Create") : "")));
    })));
  wrap.append(table);
  if (can("stories")) wrap.append(h("div", { class: "row", style: "margin-top:12px" },
    h("button", { class: "secondary", onclick: (e) => run(e.target, async () => {
      r.stories.forEach((s) => { if (s.page && !/^docs\/.+\.md$/.test(s.page)) throw new Error(`${s.id}: page must be docs/….md`); });
      await api("PUT", `/api/requests/${r.id}/stories`, { stories: r.stories }); toast("Pages saved"); await reload(); }) }, "Save page choices"),
    h("button", { class: "secondary", onclick: () => { state.phase = "brief"; render(); } }, "Next: brief & fact check →")));
  return wrap;
}

/* ---------- brief selector ---------- */
function briefPicker(onCreate) {
  const r = state.current;
  const box = h("div", { class: "panel" });
  box.append(h("h2", {}, "Documentation items"));
  box.append(h("p", { class: "small muted" }, "Each story becomes a brief: the working record that carries evidence, the IA plan, and the draft through review."));
  box.append(h("table", {}, h("tbody", {}, r.stories.map((s) => h("tr", {},
    h("td", {}, h("b", {}, s.id), " ", s.summary.replace(/^Docs: /, "")),
    h("td", { class: "small mono" }, s.page || "new page"),
    h("td", {}, s.brief
      ? h("button", { class: state.briefKey === s.brief ? "primary small" : "secondary small", onclick: () => { state.briefKey = s.brief; render(); } }, state.briefKey === s.brief ? `Open: ${s.brief}` : `Open ${s.brief}`)
      : can("create_brief") ? h("button", { class: "secondary small", onclick: (e) => run(e.target, async () => {
          const res = await api("POST", `/api/requests/${r.id}/stories/${s.id}/brief`);
          state.briefKey = res.key; toast(`Brief ${res.key} created; evidence gathered`); await reload("brief"); onCreate && onCreate(); }) }, "Create brief")
        : h("span", { class: "muted small" }, "Writer creates the brief")))))));
  return box;
}
async function needBrief(container) {
  if (!state.briefKey) { container.append(h("div", { class: "panel" }, h("p", { class: "muted" }, "Create or open a brief in Brief & fact check first."))); return null; }
  return state.briefKey;
}

/* ---------- 4. brief & fact check ---------- */
async function briefPhase() {
  const r = state.current;
  const out = h("div", {});
  if (!r.stories.length) { out.append(h("div", { class: "panel" }, h("p", { class: "muted" }, "Draft the stories first."))); return out; }
  out.append(briefPicker());
  if (!state.briefKey) return out;
  const data = await api("GET", `/api/briefs/${state.briefKey}`);
  const b = data.brief, fc = data.factcheck;
  const fields = h("div", { class: "panel" },
    h("div", { class: "panel-head" }, h("h2", {}, `${b.id}: ${b.title}`), h("span", { class: "chip " + (b.status === "ready" ? "good" : "warn") }, b.status === "ready" ? "Ready (SME approved)" : "Draft")),
    h("div", { class: "grid2" },
      h("label", {}, "Reader task", h("textarea", { id: "bf-task", disabled: !can("edit_brief") || state.role !== "writer" }, b.user_task)),
      h("label", {}, "Must cover (acceptance criteria)", h("textarea", { id: "bf-cover", disabled: state.role !== "writer" }, (b.must_cover || []).join("\n")))),
    h("div", { class: "grid3", style: "margin-top:10px" },
      h("label", {}, "Owner (writer)", h("input", { type: "text", id: "bf-owner", value: b.owner, disabled: state.role !== "writer" })),
      h("label", {}, "SME", h("input", { type: "text", id: "bf-sme", value: b.sme, disabled: state.role !== "writer" })),
      h("label", {}, "Target release", h("input", { type: "text", id: "bf-rel", value: b.target_release, disabled: state.role !== "writer" }))),
    h("p", { class: "small muted" }, "Profile ", h("b", {}, b.profile), " · pages ", (b.pages || []).map((p) => `${p.path} (${p.action})`).join(", ")),
    state.role === "writer" ? h("button", { class: "secondary", onclick: (e) => run(e.target, async () => {
      await api("PUT", `/api/briefs/${b.id}`, { user_task: $("#bf-task").value, must_cover: lines($("#bf-cover").value), owner: $("#bf-owner").value,
        sme: $("#bf-sme").value, target_release: $("#bf-rel").value }); toast("Brief saved"); render(); }) }, "Save brief") : null,
    findingsList(data.findings, "The brief is valid."));
  out.append(fields);

  // Fact check
  out.append(h("div", { class: "panel" },
    h("div", { class: "panel-head" }, h("h2", {}, "Fact check"), h("div", { class: "row" },
      h("span", { class: "chip supported" }, `${fc.counts.supported} supported`), h("span", { class: "chip pending" }, `${fc.counts.pending} pending`),
      h("span", { class: "chip unsupported" }, `${fc.counts.unsupported} unsupported`), h("span", { class: "chip " + (fc.open_conflicts ? "open" : "good") }, `${fc.open_conflicts} open conflicts`))),
    h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Acceptance criterion"), h("th", {}, "Status"), h("th", {}, "Backed by"))),
      h("tbody", {}, fc.criteria.map((c) => h("tr", {}, h("td", {}, c.criterion), h("td", {}, h("span", { class: "chip " + c.status }, c.status)),
        h("td", { class: "small" }, c.evidence.length ? c.evidence.map((e) => h("div", {}, h("b", {}, e.id), ` (${e.status}) `, e.claim.slice(0, 110))) : h("span", { class: "muted" }, "No evidence yet. SME: add a note below."))))))));

  // Evidence decisions (SME)
  const decisions = {};
  const evidence = h("div", { class: "panel" }, h("h2", {}, `Evidence (${(b.evidence || []).length})`),
    !can("decide_evidence") ? lockNote("decide_evidence") : h("p", { class: "small muted" }, "Approve what is true and current; reject the rest. The drafter only sees approved evidence."),
    h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "ID"), h("th", {}, "Claim"), h("th", {}, "Source"), h("th", {}, "Decision"))),
      h("tbody", {}, (b.evidence || []).map((e) => h("tr", {},
        h("td", { class: "mono" }, e.id), h("td", { class: "small" }, e.claim.length > 260 ? e.claim.slice(0, 260) + "…" : e.claim),
        h("td", { class: "small" }, h("div", { class: "mono" }, e.source), h("div", { class: "muted" }, `${e.found_by || ""} ${e.locator || ""}`)),
        h("td", {}, can("decide_evidence")
          ? h("select", { style: "min-width:120px", onchange: (ev) => (decisions[e.id] = ev.target.value) }, ["candidate", "approved", "rejected"].map((s) => h("option", { selected: s === e.status }, s)))
          : h("span", { class: "chip " + e.status }, e.status)))))));
  if (can("decide_evidence")) {
    const note = h("input", { type: "text", placeholder: "Add a fact you vouch for, e.g. Supported on Windows 10 and 11" });
    evidence.append(h("div", { class: "row", style: "margin-top:10px" }, note,
      h("button", { class: "secondary", onclick: (e) => run(e.target, async () => {
        if (!note.value.trim()) return; await api("PUT", `/api/briefs/${b.id}`, { add_evidence: { claim: note.value.trim(), source: `SME note (${state.user || "sme"})` } }); toast("Evidence added"); render(); }) }, "Add SME evidence")));
  }
  out.append(evidence);

  // Conflicts (SME)
  const resolutions = {};
  out.append(h("div", { class: "panel" }, h("h2", {}, `Conflicts (${(b.conflicts || []).length})`),
    (b.conflicts || []).length ? h("table", {}, h("tbody", {}, b.conflicts.map((c, i) => h("tr", {},
      h("td", {}, h("span", { class: "chip " + (c.status === "open" ? "open" : "good") }, c.status)), h("td", { class: "small" }, c.description),
      h("td", { style: "min-width:260px" }, c.status === "resolved" ? h("span", { class: "small" }, c.resolution)
        : can("decide_evidence") ? h("input", { type: "text", placeholder: "Decision, e.g. Fix in the draft", oninput: (e) => (resolutions[i] = e.target.value) }) : h("span", { class: "muted small" }, "SME resolves")))))) : h("p", { class: "muted small" }, "No conflicts."),
    can("decide_evidence") ? h("div", { class: "row", style: "margin-top:12px" },
      h("button", { class: "secondary", onclick: (e) => run(e.target, async () => {
        await api("PUT", `/api/briefs/${b.id}`, { evidence: Object.entries(decisions).map(([id, status]) => ({ id, status })),
          conflicts: Object.entries(resolutions).filter(([, v]) => v.trim()).map(([i, v]) => ({ index: Number(i), resolution: v.trim() })) });
        toast("Decisions saved"); render(); }) }, "Save decisions"),
      h("button", { class: "secondary", onclick: (e) => run(e.target, async () => {
        const all = (b.evidence || []).filter((x) => x.status === "candidate").map((x) => ({ id: x.id, status: "approved" }));
        await api("PUT", `/api/briefs/${b.id}`, { evidence: all }); toast(`${all.length} approved`); render(); }) }, "Approve all candidates"),
      h("span", { class: "spacer" }),
      h("button", { class: "primary", onclick: (e) => run(e.target, async () => { await api("PUT", `/api/briefs/${b.id}`, { status: "ready" }); toast("Brief approved: ready for IA"); await reload("ia"); }) }, "Approve brief (ready)")) : null));
  return out;
}

/* ---------- 5. strategy & IA ---------- */
async function iaPhase() {
  const out = h("div", {});
  const key = await needBrief(out); if (!key) return out;
  let data;
  try {
    const info = await api("GET", `/api/briefs/${key}`);
    if (!info.has_plan) throw new Error("no plan");
    data = await api("GET", `/api/briefs/${key}/plan`);
  } catch (e) {
    out.append(h("div", { class: "panel" }, h("h2", {}, "Content strategy and IA"), h("p", { class: "muted" }, "No plan yet for " + key + "."),
      can("edit_plan") ? h("button", { class: "primary", onclick: (ev) => run(ev.target, async () => { await api("POST", `/api/briefs/${key}/plan`, {}); toast("Plan proposed"); await reload("ia"); }) }, "Propose content strategy & IA") : lockNote("edit_plan")));
    return out;
  }
  const p = data.plan, s = p.strategy, review = p.review;
  const stratEdits = {};
  const area = (k, label, value) => h("label", {}, label, h("textarea", { disabled: !can("edit_plan"), oninput: (e) => (stratEdits[k] = Array.isArray(value) ? lines(e.target.value) : e.target.value) }, Array.isArray(value) ? value.join("\n") : value));
  out.append(h("div", { class: "panel" },
    h("div", { class: "panel-head" }, h("h2", {}, `Content strategy · ${p.output_type}`), h("span", { class: "chip " + (data.approved ? "good" : "warn") }, data.approved ? "Approved" : review.decision)),
    h("div", { class: "grid2" }, area("purpose", "Purpose", s.purpose), area("content_model", "Content model", s.content_model),
      area("scope_in", "In scope", s.scope_in), area("scope_out", "Out of scope", s.scope_out),
      area("reader_questions", "Reader questions", s.reader_questions), area("success_measures", "Success measures", s.success_measures),
      area("voice_and_style", "Voice and style", s.voice_and_style), area("reuse", "Reuse", s.reuse)),
    h("p", { class: "small muted" }, `Maintenance: owner ${s.maintenance.owner}, ${s.maintenance.review_cadence} review; triggers: ${(s.maintenance.triggers || []).join(", ")}`)));

  const pageEdits = p.ia.pages.map((pg) => ({ original_path: pg.path, ...pg }));
  const types = ["task", "concept", "reference", "troubleshooting"];
  out.append(h("div", { class: "panel" },
    h("h2", {}, "Information architecture"),
    h("p", { class: "small muted" }, `Folder ${p.ia.folder}. Turn suggested pages on to add them. Outlines are H2 sections in DITA order.`),
    h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "On"), h("th", {}, "#"), h("th", {}, "Page"), h("th", {}, "DITA"), h("th", {}, "Short description & outline"))),
      h("tbody", {}, pageEdits.map((pg) => h("tr", {},
        h("td", {}, h("input", { type: "checkbox", checked: pg.include, disabled: !can("edit_plan"), onchange: (e) => (pg.include = e.target.checked) })),
        h("td", {}, h("input", { type: "text", value: pg.sequence ?? "", style: "width:48px", disabled: !can("edit_plan"), onchange: (e) => (pg.sequence = e.target.value === "" ? null : Number(e.target.value)) })),
        h("td", {}, h("input", { type: "text", value: pg.title, disabled: !can("edit_plan"), onchange: (e) => (pg.title = e.target.value) }),
          h("div", { class: "small mono muted" }, pg.path), h("div", { class: "small" }, h("span", { class: "chip" }, pg.nav.status), " ", pg.nav.location.join(" › "), pg.include ? null : h("span", { class: "muted" }, ` · ${pg.source}`)),
          pg.covers && pg.covers.length ? h("div", { class: "small" }, "Covers: " + pg.covers.join("; ")) : null),
        h("td", {}, h("select", { disabled: !can("edit_plan"), onchange: (e) => (pg.dita_type = e.target.value) }, types.map((t) => h("option", { selected: t === pg.dita_type }, t)))),
        h("td", { style: "min-width:320px" },
          h("textarea", { style: "min-height:52px", disabled: !can("edit_plan"), placeholder: "One or two sentences under the title", onchange: (e) => (pg.shortdesc = e.target.value) }, pg.shortdesc || ""),
          h("input", { type: "text", value: pg.outline.join(" | "), disabled: !can("edit_plan"), title: "H2 sections, separated by |", onchange: (e) => (pg.outline = e.target.value.split("|").map((x) => x.trim()).filter(Boolean)) })))))),
    findingsList(data.findings, "The plan passes every IA check."),
    can("edit_plan") ? h("div", { class: "row", style: "margin-top:12px" },
      h("input", { type: "text", id: "ia-change", placeholder: "What did you change and why? (goes to the review log)" }),
      h("button", { class: "primary", onclick: (e) => run(e.target, async () => {
        await api("PUT", `/api/briefs/${key}/plan`, { strategy: stratEdits, pages: pageEdits, changes: $("#ia-change").value.trim() || undefined });
        toast("Plan saved and re-checked"); render(); }) }, "Save plan"),
      h("button", { class: "secondary", onclick: (e) => run(e.target, async () => {
        if (!confirm("Regenerate the plan? Review edits are discarded.")) return;
        await api("POST", `/api/briefs/${key}/plan`, { regenerate: true }); toast("Plan regenerated"); render(); }) }, "Regenerate")) : null));

  const checks = review.checklist.map((c) => c.done);
  const reviewers = review.reviewers;
  const asLead = h("input", { type: "checkbox", checked: true });
  out.append(h("div", { class: "panel" },
    h("h2", {}, "Human review"),
    h("p", { class: "small muted" }, "Writer (as content lead) and SME each tick the checklist and sign. The plan is approved when everyone has signed and every item is done."),
    h("div", {}, review.checklist.map((c, i) => h("label", { class: "row", style: "font-weight:400" },
      h("input", { type: "checkbox", checked: c.done, disabled: !can("sign_plan"), onchange: (e) => (checks[i] = e.target.checked) }), h("span", { class: "chip" }, c.area), c.item))),
    h("p", { class: "small" }, "Signed: ", ["content_lead", "writer", "sme"].map((k) => h("span", { class: "chip " + (reviewers[k] && !String(reviewers[k]).startsWith("TODO") ? "good" : "") }, `${k.replace("_", " ")}: ${reviewers[k] || "—"}`)), " "),
    can("sign_plan") ? h("div", { class: "row" },
      state.role === "writer" ? h("label", { class: "row", style: "font-weight:400" }, asLead, "I'm also the content lead") : null,
      h("button", { class: "secondary", onclick: (e) => run(e.target, async () => { await api("PUT", `/api/briefs/${key}/plan`, { checklist: checks }); toast("Checklist saved"); render(); }) }, "Save checklist"),
      h("button", { class: "primary", onclick: (e) => run(e.target, async () => {
        const res = await api("PUT", `/api/briefs/${key}/plan`, { checklist: checks, sign: true, as_content_lead: asLead.checked });
        toast(res.approved ? "Plan approved: ready to draft" : `Signed as ${ROLE_NAMES[state.role]}`); await reload(res.approved ? "draft" : "ia"); }) }, `Sign as ${ROLE_NAMES[state.role]}`)) : lockNote("sign_plan"),
    h("details", { class: "small", style: "margin-top:10px" }, h("summary", {}, "DITA map and nav preview"), h("pre", {}, data.ditamap), h("pre", {}, data.nav))));
  return out;
}

/* ---------- 6. draft ---------- */
async function draftPhase() {
  const out = h("div", {});
  const key = await needBrief(out); if (!key) return out;
  const { brief } = await api("GET", `/api/briefs/${key}`);
  const result = h("div", {});
  out.append(h("div", { class: "panel" },
    h("h2", {}, `Draft ${key}`),
    h("p", {}, "Pages: ", brief.pages.map((p) => h("span", { class: "chip" }, p.path))),
    can("draft") ? h("div", { class: "row" },
      h("button", { class: "primary", onclick: (e) => run(e.target, async () => {
        const res = await api("POST", `/api/briefs/${key}/start`);
        fill(result, h("h3", {}, "Started from the approved structure"),
          h("p", { class: "small" }, res.created.length ? "Skeleton pages: " + res.created.join(", ") : "No new pages; existing pages will be updated."),
          h("p", { class: "small" }, "DITA map: ", h("span", { class: "mono" }, res.map)), h("p", { class: "small" }, "Add to mkdocs.yml nav:"), h("pre", {}, res.nav));
        toast("Drafting started"); await reload("draft"); }) }, "1. Start drafting (skeletons + map)"),
      h("button", { class: "secondary", onclick: (e) => run(e.target, async () => {
        const res = await api("POST", `/api/briefs/${key}/draft`, { dry_run: !state.meta.ai });
        if (res.mode === "prompt") fill(result, h("h3", {}, "Drafting prompt"), res.message ? h("p", { class: "small muted" }, res.message) : null, findingsList(res.guardrails, "Input guardrails passed."), h("pre", {}, res.prompt));
        else fill(result, h("h3", {}, "AI draft written"), h("p", {}, res.pages.join(", ")), h("h3", {}, "Open questions"), h("ul", {}, res.open_questions.map((q) => h("li", {}, q))), findingsList(res.guardrails, "Output guardrails passed."));
      }).catch(() => {}) }, state.meta.ai ? "2. Generate AI draft" : "2. Show drafting prompt")) : lockNote("draft"),
    h("p", { class: "small muted" }, "Prefer writing by hand? Start drafting, then edit the skeleton pages in your editor. Review re-reads them from the repo."),
    can("draft") ? h("button", { class: "secondary", onclick: (e) => run(e.target, async () => { await api("POST", `/api/requests/${state.current.id}/advance`, { phase: "review" }); toast("Sent for review"); await reload("review"); }) }, "Draft done: send for review") : null,
    result));
  const preview = h("div", { class: "panel" }, h("h2", {}, "Current page text"));
  for (const page of brief.pages) {
    const text = page.action === "create" && !page.exists ? null : await api("GET", `/api/pages?path=${encodeURIComponent(page.path)}`).catch(() => null);
    preview.append(h("details", {}, h("summary", { class: "mono small" }, page.path), text ? h("pre", {}, text.text) : h("p", { class: "muted small" }, "Not created yet.")));
  }
  out.append(preview);
  return out;
}

/* ---------- 7. review ---------- */
async function reviewPhase() {
  const out = h("div", {});
  const key = await needBrief(out); if (!key) return out;
  const res = await api("GET", `/api/briefs/${key}/review`);
  out.append(h("div", { class: "panel" },
    h("div", { class: "panel-head" }, h("h2", {}, `Review ${key}`), h("span", { class: "chip " + (res.blocking ? "bad" : "good") }, res.blocking ? "Blocking issues" : "No blocking issues")),
    h("div", { class: "scores" }, res.evals.map((e) => h("div", { class: "score" }, h("div", { class: "small muted" }, e.id), h("div", { class: "v" }, pct(e.score)),
      h("div", { class: "bar" }, h("i", { style: `width:${e.score == null ? 0 : Math.round(e.score * 100)}%` })), h("div", { class: "small muted" }, `${e.findings.length} findings`))))));
  out.append(h("div", { class: "panel" }, h("h2", {}, "Guardrails (docs-gate blocks on errors)"), findingsList(res.guardrails, "No guardrail findings on changed lines."),
    res.reuse.length ? findingsList(res.reuse.map((r) => ({ level: "error", rule: "REUSE", message: r.message, where: r.where }))) : null));
  const briefPages = new Set(((await api("GET", `/api/briefs/${key}`)).brief.pages || []).map((p) => p.path));
  const impactBox = h("div", {}, h("p", { class: "small muted" }, "Checking what your changes affect…"));
  const execBox = h("div", {});
  out.append(h("div", { class: "grid2" },
    h("div", { class: "panel" }, h("h2", {}, "Docs impact (E-IMPACT)"),
      h("p", { class: "small muted" }, "Pages that describe an API operation or a code or config file changed in this working copy since it branched from main. CI runs the same check on every pull request."),
      impactBox),
    h("div", { class: "panel" }, h("h2", {}, "Executable examples (E-EXEC)"),
      h("p", { class: "small muted" }, "Runs this brief's examples on this machine: API calls against a fresh local V2 service, and blocks marked ", h("code", {}, "<!-- exec -->"), ". CI runs them on fresh runners."),
      can("draft") ? h("button", { class: "secondary", onclick: (e) => run(e.target, async () => showExec(await api("POST", `/api/briefs/${key}/exec`))) }, "Run examples") : lockNote("draft"),
      execBox)));
  api("GET", "/api/impact").then((rep) => {
    const pages = rep.pages;
    fill(impactBox, rep.operations.length ? h("p", { class: "small" }, h("b", {}, "Changed operations: "), rep.operations.map((o) => `${o.label} ${o.change}`).join(", ")) : null,
      pages.length ? h("table", {}, h("tbody", {}, pages.map((p) => h("tr", {},
        h("td", { class: "mono small" }, p.page, briefPages.has(p.page) ? h("span", { class: "chip accent", style: "margin-left:6px" }, "this brief") : null),
        h("td", {}, h("span", { class: "chip " + (p.status === "updated" ? "good" : p.status === "acknowledged" ? "" : "warn") }, p.status)),
        h("td", { class: "small" }, p.reasons.join("; "))))))
        : h("p", { class: "small muted" }, `Nothing to review: no documented operation or mapped file changed since ${rep.base}.`));
  }).catch((e) => fill(impactBox, h("p", { class: "small muted" }, e.message)));
  function showExec(rep) {
    if (!rep.pages.length) return fill(execBox, h("p", { class: "small muted" }, "No runnable examples on this brief's pages. API calls to the local service run automatically on API pages; mark other blocks with ", h("code", {}, "<!-- exec -->"), "."));
    fill(execBox, h("p", {}, h("span", { class: "chip " + (rep.failed ? "bad" : "good") }, rep.failed ? `${rep.failed} failed` : "All passed"), ` ${rep.passed} block(s) passed`),
      rep.pages.map((p) => h("details", { open: p.blocks.some((b) => b.status !== "passed") }, h("summary", { class: "mono small" }, p.page),
        h("ul", { class: "findings" }, p.blocks.map((b) => h("li", { class: b.status === "passed" ? "info" : "error" },
          h("b", {}, `line ${b.line} · ${b.lang} · ${b.status}`), b.message ? " " + b.message : "",
          b.output ? h("pre", { style: "max-height:160px;overflow:auto" }, b.output.slice(0, 2000)) : null))))));
  }
  out.append(h("div", { class: "panel" }, h("h2", {}, "Eval findings (advisory)"),
    res.evals.filter((e) => e.findings.length).map((e) => h("details", {}, h("summary", {}, `${e.id} · ${e.findings.length}`), findingsList(e.findings.map((f) => ({ ...f, rule: f.rule && f.rule !== e.id ? f.rule : "" }))))),
    h("div", { class: "row", style: "margin-top:10px" },
      h("button", { class: "secondary", onclick: () => render() }, "Re-run after editing"),
      ["writer", "sme"].includes(state.role) ? h("button", { class: "primary", disabled: res.blocking, title: res.blocking ? "Fix the blocking guardrails first" : "",
        onclick: (e) => run(e.target, async () => { await api("POST", `/api/requests/${state.current.id}/advance`, { phase: "channels" }); toast("Review done: ready to publish"); await reload("channels"); }) },
        "Review done: ready to publish") : null)));
  return out;
}

/* ---------- 8. channels ---------- */
function channelsPhase() {
  const r = state.current;
  const out = h("div", { class: "panel" }, h("h2", {}, "Publish to channels"));
  const result = h("div", {});
  out.append(h("table", {}, h("tbody", {}, Object.entries(state.meta.channels).map(([name, c]) => h("tr", {},
    h("td", {}, h("b", {}, name), h("div", { class: "small muted" }, c.description)),
    h("td", {}, h("span", { class: "chip" }, c.format ? `${c.format.toUpperCase()} via DITA-OT` : name === "web" ? "MkDocs site" : "Markdown")),
    h("td", {}, name === "web" ? h("span", { class: "small muted" }, "Built by the Build and Deploy workflow on merge")
      : can("channels") ? h("div", { class: "row" },
        h("button", { class: "secondary small", onclick: (e) => run(e.target, () => exportChannel(name, false)) }, "Export"),
        c.format ? h("button", { class: "primary small", disabled: !state.meta.dita_ot, title: state.meta.dita_ot ? "" : "DITA-OT runs in the Docflow channels workflow", onclick: (e) => run(e.target, () => exportChannel(name, true)) }, "Build") : null)
        : lockNote("channels")))))));
  out.append(result);
  if (state.cache.channel) show(state.cache.channel.name, state.cache.channel.res);
  async function exportChannel(name, build) {
    const res = await api("POST", `/api/channels/${name}/export`, { build, request: r.id });
    state.cache.channel = { name, res };
    toast(`${name} done`); await reload("channels");
  }
  function show(name, res) {
    fill(result, h("h3", {}, `${name}: ${res.pages} pages exported`),
      res.maps.length ? h("p", { class: "small" }, "Maps: " + res.maps.join(", ")) : null,
      res.report.length ? h("details", {}, h("summary", {}, `${res.report.length} export notes`), h("ul", { class: "small" }, res.report.map((x) => h("li", {}, x)))) : null,
      res.build ? h("p", {}, h("span", { class: "chip " + (res.build.ok ? "good" : "bad") }, res.build.ok ? "DITA-OT build succeeded" : "DITA-OT build failed")) : null,
      res.outputs.length ? h("ul", { class: "small" }, res.outputs.filter((o) => o.endsWith(".pdf") || o === "index.html").map((o) => h("li", {}, h("a", { href: `/api/outputs/${name}/${o}`, target: "_blank" }, o)))) : null,
      res.build && !res.build.ok ? h("pre", {}, res.build.log) : null);
  }
  return out;
}

/* ---------- 9. verify ---------- */
async function verifyPhase() {
  const out = h("div", {});
  const key = await needBrief(out); if (!key) return out;
  const result = h("div", {});
  const url = h("input", { type: "text", placeholder: "Site URL (default: site_url in mkdocs.yml)" });
  out.append(h("div", { class: "panel" }, h("h2", {}, `Verify ${key} after publishing`),
    h("div", { class: "row" }, url, h("button", { class: "primary", onclick: (e) => run(e.target, async () => {
      const res = await api("POST", `/api/briefs/${key}/verify`, { site_url: url.value.trim() || undefined });
      fill(result, h("p", {}, h("span", { class: "chip " + (res.ok ? "good" : "bad") }, res.ok ? "Verified" : "Not verified")),
        h("ul", { class: "small" }, Object.entries(res.urls).map(([p, u]) => h("li", {}, h("a", { href: u, target: "_blank" }, u)))),
        res.rag && res.rag.question ? h("p", { class: "small" }, `Ask SmartTouch: “${res.rag.question}” cited ${res.rag.cited.join(", ") || "nothing"}`) : null,
        findingsList(res.findings, "Live page and citation checks passed."));
      await reload("verify"); }) }, "Run verification")), result));
  return out;
}

init().catch((e) => { document.body.prepend(h("p", { style: "padding:20px;color:#c92a2a" }, "docflow could not start: " + e.message)); });

/* ---------- governance ---------- */
const SEVERITY_CLASS = { block: "bad", warn: "warn", redact: "accent", drop: "accent", off: "" };
const ACTION_NAMES = { edit_request: "Edit the requirement", stories: "Draft and edit Jira stories", create_brief: "Create a brief",
  edit_brief: "Edit a brief", decide_evidence: "Approve or reject evidence", edit_plan: "Edit the IA plan", sign_plan: "Sign the IA plan",
  draft: "Start drafting and run the AI drafter", channels: "Build outputs" };
const sev = (value) => h("span", { class: "chip " + (SEVERITY_CLASS[value] ?? "") }, value || "off");
const gateById = (id) => state.gov.gates.find((g) => g.id === id);
const ruleById = (id) => state.gov.guardrails.find((g) => g.id === id) || state.gov.process_guardrails.find((g) => g.id === id);
const when = (rec) => rec ? h("div", { class: "muted small" }, `${rec.who} (${ROLE_NAMES[rec.role] || rec.role}) · ${new Date(rec.at).toLocaleString()}`) : null;

function phaseGovernance(phaseId) {
  if (!state.gov) return null;
  const c = state.gov.phase_controls[phaseId];
  if (!c) return null;
  const blocks = [];
  if (c.gates.length) blocks.push(h("div", { class: "gov-row" }, h("span", { class: "gov-k" }, "Human gate"),
    h("div", {}, c.gates.map((id) => { const g = gateById(id); return h("div", {}, h("b", {}, g.name), h("div", { class: "muted small" }, g.who)); }))));
  if (c.guardrails.length || c.stage) {
    const stageRules = c.stage ? state.gov.guardrails.filter((g) => g[c.stage] && g[c.stage] !== "off") : [];
    const named = c.guardrails.filter((id) => !stageRules.some((g) => g.id === id));
    blocks.push(h("div", { class: "gov-row" }, h("span", { class: "gov-k" }, "Guardrails"),
      h("div", { class: "row", style: "gap:4px" },
        stageRules.map((g) => h("span", { class: "chip " + (SEVERITY_CLASS[g[c.stage]] || ""), title: `${g.description} · ${c.stage}: ${g[c.stage]}` }, g.id)),
        named.map((id) => h("span", { class: "chip bad", title: (ruleById(id) || {}).rule || "" }, id)))));
  }
  const profile = state.current && state.current.requirement && state.current.requirement.output_type;
  const trackId = state.current && (state.current.requirement.track || (state.meta.profiles[profile] || {}).track);
  if (trackId) blocks.unshift(h("div", { class: "gov-row" }, h("span", { class: "gov-k" }, "Track"), h("div", {}, h("span", { class: "chip track-" + trackId }, state.gov.tracks[trackId].name))));
  if (profile && ["brief", "ia", "draft", "review"].includes(phaseId)) {
    const guide = Object.values(state.gov.style.guides).find((x) => x.profiles.includes(profile));
    if (guide) blocks.push(h("div", { class: "gov-row" }, h("span", { class: "gov-k" }, "Style guide"),
      h("div", {}, h("a", { href: guide.url, target: "_blank", rel: "noopener" }, guide.name), h("div", { class: "muted small" }, `for ${profile} · ${guide.rules.length} rules (E-STYLE) and Vale ${guide.vale_package}`))));
  }
  if (phaseId === "review" && state.gov.ci.checks.length) blocks.push(h("div", { class: "gov-row" }, h("span", { class: "gov-k" }, "CI"),
    h("div", {}, `${state.gov.ci.counts.required || 0} required checks in docs-gate`, h("div", { class: "muted small" }, `${state.gov.ci.checks.length} validations across ${state.gov.ci.workflows} workflows`))));
  const phaseEvals = c.evals.filter((id) => !trackId || state.gov.tracks[trackId].evals.includes(id) || !state.gov.evals.some((e) => e.id === id && e.tracks.length === 1));
  if (phaseEvals.length) blocks.push(h("div", { class: "gov-row" }, h("span", { class: "gov-k" }, "Evals"),
    h("div", { class: "row", style: "gap:4px" }, phaseEvals.map((id) => h("span", { class: "chip accent", title: (state.gov.evals.find((e) => e.id === id) || {}).measures }, id)))));
  return h("aside", { class: "panel gov-box" },
    h("div", { class: "row" }, h("h2", { style: "margin:0" }, "Governance in this phase"), h("span", { class: "spacer" }),
      h("button", { class: "ghost small", onclick: () => { state.view = "governance"; render(); } }, "Model →")),
    h("p", { class: "small muted", style: "margin:6px 0 10px" }, c.note),
    blocks.length ? blocks : h("p", { class: "small muted" }, "No gate or automated check in this phase."),
    c.stage ? h("p", { class: "small muted", style: "margin-top:8px" }, "Red blocks, amber warns, blue redacts or drops at the ", h("b", {}, c.stage), " stage.") : null);
}

const govTrack = () => state.govTrack || "all";
const inTrack = (item) => govTrack() === "all" || !item.tracks || item.tracks.includes(govTrack());
function governancePage() {
  const g = state.gov;
  if (!g) return h("div", { class: "panel" }, "The governance model could not be loaded.");
  const tabs = [["overview", "Overview"], ["gates", "Human gates"], ["guardrails", "Guardrails"], ["evals", "Evals"], ["style", "Style guides"], ["ci", "CI checks"], ["assurance", "Assurance"], ["roles", "Roles"]];
  const body = h("div", {});
  const page = h("div", {},
    h("div", { class: "panel-head" }, h("div", {},
      h("div", { class: "muted mono small" }, "docflow framework"),
      h("h1", {}, "Governance model")),
      state.current ? h("span", { class: "chip accent" }, "Showing status for " + state.current.id) : null),
    h("div", { class: "guide" }, h("b", {}, "Governance: "),
      "people decide at four gates, guardrails enforce hard limits that block, evals and the style guides measure quality and advise, CI runs every check on every pull request, and the golden suite and reviewer calibration decide when a check has earned the right to block. Everything here is read from the live configuration (states.yaml, guardrails.yaml, styleguides.yaml, .github/workflows, golden cases)."),
    h("div", { class: "row", style: "margin:0 0 12px" }, h("span", { class: "small muted" }, "Framework track:"),
      h("div", { class: "segmented compact", role: "radiogroup", "aria-label": "Show governance for" },
        [["all", "Both tracks"], ...Object.entries(g.tracks).map(([k, t]) => [k, t.name])].map(([k, label]) =>
          h("button", { type: "button", role: "radio", "aria-checked": String(govTrack() === k), onclick: () => { state.govTrack = k; render(); } }, label)))),
    h("nav", { class: "tabs", role: "tablist" }, tabs.map(([id, name]) =>
      h("button", { role: "tab", "aria-selected": String(state.govTab === id), onclick: () => { state.govTab = id; render(); } }, name))),
    body);
  const renderers = { overview: govOverview, gates: govGates, guardrails: govGuardrails, evals: govEvals, style: govStyle, ci: govCI, assurance: govAssurance, roles: govRoles };
  Promise.resolve(renderers[state.govTab]()).then((n) => n && body.append(n)).catch((e) => body.append(h("div", { class: "panel" }, e.message)));
  return page;
}

function govOverview() {
  const g = state.gov;
  const blocking = g.guardrails.filter((r) => r.pr === "block").length;
  const ciChecks = g.ci.checks.filter(inTrack);
  const ci = {}; ciChecks.forEach((c) => { ci[c.effect] = (ci[c.effect] || 0) + 1; });
  const guides = Object.entries(g.style.guides).filter(([name]) => govTrack() === "all" || g.tracks[govTrack()].style_guide === name);
  const evalsShown = g.evals.filter(inTrack);
  const layers = [
    { t: "Human gates", v: g.gates.length, d: "decisions only people make", s: "gates", c: "gate" },
    { t: "Guardrails", v: g.guardrails.length + g.process_guardrails.length, d: `hard limits · ${blocking} block a PR`, s: "guardrails", c: "guard" },
    { t: "Evals", v: evalsShown.length, d: "advisory quality scores", s: "evals", c: "eval" },
    { t: "Style guides", v: guides.length, d: guides.map(([, x]) => x.name.split(" ")[0]).join(" · ") + " style", s: "style", c: "style" },
    { t: "CI checks", v: ciChecks.length, d: `${ci.required || 0} required · ${g.ci.workflows} workflows`, s: "ci", c: "ci" },
    { t: "Assurance", v: g.assurance.golden_cases, d: "golden cases keep checks honest", s: "assurance", c: "assure" },
  ];
  const phases = PHASES.map((p) => [p, g.phase_controls[p.id]]);
  return h("div", {},
    h("h2", { style: "margin:0 0 8px" }, "Governance components"),
    h("div", { class: "layers" }, layers.map((l, i) => h("button", { class: "layer " + l.c, onclick: () => { state.govTab = l.s; render(); } },
      h("div", { class: "muted small" }, "Component " + (i + 1)), h("div", { class: "lt" }, l.t), h("div", { class: "lv" }, l.v), h("div", { class: "small muted" }, l.d)))),
    h("div", { class: "panel" }, h("h2", {}, "Two tracks, one shared core"),
      h("p", { class: "small muted" }, "Requests, stories, coverage, briefs and fact check, content strategy and IA, the human gates, guardrails, DITA and reuse, channels, and verify are shared. Each track brings its own:"),
      h("div", { class: "grid2" }, Object.entries(g.tracks).filter(([k]) => govTrack() === "all" || govTrack() === k).map(([k, t]) => h("div", { class: "card track-card track-" + k },
        h("div", { class: "row" }, h("b", { style: "font-size:15px" }, t.name), h("span", { class: "spacer" }), h("span", { class: "chip" }, g.style.guides[t.style_guide].name)),
        h("p", { class: "small muted", style: "margin:4px 0 8px" }, t.summary),
        h("table", { class: "kv" }, h("tbody", {},
          h("tr", {}, h("th", {}, "Output types"), h("td", {}, t.profiles.map((p) => h("span", { class: "chip", style: "margin:1px" }, p)))),
          h("tr", {}, h("th", {}, "Evals"), h("td", { class: "small" }, t.evals.join(", "))),
          h("tr", {}, h("th", {}, "Docs impact"), h("td", { class: "small" }, t.impact)),
          h("tr", {}, h("th", {}, "Examples"), h("td", { class: "small" }, t.execution)))))))),
    h("div", { class: "panel" }, h("h2", {}, "Principles"),
      h("ol", { class: "principles" }, g.principles.map((p) => h("li", {}, p)))),
    h("div", { class: "panel" }, h("h2", {}, "Where each control applies"),
      h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Phase"), h("th", {}, "Human gate"), h("th", {}, "Guardrails"), h("th", {}, "Evals"))),
        h("tbody", {}, phases.map(([p, c]) => h("tr", {},
          h("td", {}, h("b", {}, p.title), h("div", { class: "muted small" }, p.owner)),
          h("td", {}, c.gates.map((id) => h("div", {}, gateById(id).name))),
          h("td", {}, c.stage ? h("span", { class: "chip" }, c.stage + "-stage rules") : null, " ",
            c.guardrails.map((id) => h("span", { class: "chip", style: "margin:1px" }, id))),
          h("td", {}, c.evals.filter((id) => inTrack(g.evals.find((e) => e.id === id) || {})).map((id) => h("span", { class: "chip accent", style: "margin:1px" }, id)))))))),
    h("div", { class: "panel" }, h("h2", {}, "How an eval becomes a guardrail"),
      h("div", { class: "flow" },
        ["Eval finds an issue (advisory)", "Reviewer marks it useful or noise", "Calibration measures precision",
         `≥ ${g.assurance.promote.min_findings} findings at ≥ ${pct(g.assurance.promote.min_precision)}`, "Promoted to pr: block in guardrails.yaml"]
          .map((t, i, a) => [h("div", { class: "flow-step" }, t), i < a.length - 1 ? h("span", { class: "flow-arrow" }, "→") : null])),
      h("p", { class: "small muted" }, `Below ${pct(g.assurance.tune_below)} precision a rule is tuned or lowered to info. The golden suite runs in CI so a rule change can't silently get worse.`)));
}

async function govGates() {
  const g = state.gov;
  let status = null;
  if (state.current) status = await api("GET", `/api/requests/${state.current.id}/governance`).catch(() => null);
  const stateChip = (s) => h("span", { class: "chip " + (s === "passed" ? "good" : s === "open" ? "warn" : "") }, s);
  const gateStatus = (gate) => {
    if (!status) return null;
    if (gate.id === "G1") return [stateChip(status.gates[0].status), when(status.gates[0].record)];
    if (gate.id === "G4") return [stateChip(status.content.status), when(status.content.record)];
    if (!status.briefs.length) return [stateChip("not started"), h("div", { class: "muted small" }, "No brief yet")];
    return status.briefs.map((b) => {
      const part = gate.id === "G2" ? b.brief : b.plan;
      const detail = gate.id === "G2"
        ? `Evidence: ${b.brief.evidence.approved} approved, ${b.brief.evidence.rejected} rejected, ${b.brief.evidence.candidate} waiting · ${b.brief.open_conflicts} open conflict(s)`
        : `Checklist ${b.plan.checklist.done}/${b.plan.checklist.total}`;
      return h("div", { class: "gate-brief" }, h("div", { class: "row" }, h("span", { class: "mono small" }, b.key), stateChip(part.status)),
        h("div", { class: "small muted" }, detail),
        gate.id === "G3" ? h("div", { class: "row", style: "gap:4px;margin-top:4px" }, ["content_lead", "writer", "sme"].map((k) =>
          h("span", { class: "chip " + (b.plan.signatures[k] ? "good" : "") }, `${{ content_lead: "Content lead", writer: "Writer", sme: "SME" }[k]}: ${b.plan.signatures[k] || "not signed"}`))) : null,
        when(part.record));
    });
  };
  return h("div", {},
    !state.current ? h("p", { class: "small muted" }, "Open a request to see whether it has passed each gate, and who passed it.") : null,
    h("div", { class: "gates" }, g.gates.map((gate) => h("div", { class: "panel gate" },
      h("div", { class: "row" }, h("span", { class: "chip accent" }, gate.id), h("h2", { style: "margin:0" }, gate.name)),
      h("table", { class: "kv" }, h("tbody", {},
        h("tr", {}, h("th", {}, "Who decides"), h("td", {}, gate.who)),
        h("tr", {}, h("th", {}, "What they confirm"), h("td", {}, gate.decides)),
        h("tr", {}, h("th", {}, "Phase"), h("td", {}, PHASES.find((p) => p.id === gate.phase).title)),
        h("tr", {}, h("th", {}, "Jira transition"), h("td", {}, gate.jira)),
        status ? h("tr", {}, h("th", {}, "This request"), h("td", {}, gateStatus(gate))) : null))))),
    h("div", { class: "panel" }, h("h2", {}, "Workflow stages"),
      h("p", { class: "small muted" }, "docflow moves an item forward only when the stage's requirements are met, and never moves it out of a human-gate stage."),
      h("div", { class: "row", style: "gap:4px" }, g.workflow.stages.map((s) =>
        h("span", { class: "chip " + (g.workflow.human_gates.includes(s) ? "warn" : ""), title: g.workflow.human_gates.includes(s) ? "Human gate" : "" },
          (g.workflow.jira_status[s] || s) + (g.workflow.human_gates.includes(s) ? " · human" : ""))))));
}

function govGuardrails() {
  const g = state.gov;
  return h("div", {},
    h("div", { class: "panel" }, h("h2", {}, "Three enforcement points"),
      h("div", { class: "grid3" }, g.stages.map((s) => h("div", { class: "card" }, h("b", {}, s.name), h("div", { class: "small muted" }, s.when), h("p", { class: "small" }, s.effect))))),
    h("div", { class: "panel" }, h("h2", {}, "Content guardrails"),
      h("p", { class: "small muted" }, "From guardrails.yaml. Each rule has its own severity at each point."),
      h("table", {}, h("thead", {}, h("tr", {}, ["Rule", "What it catches", "Input", "Draft", "Pull request", "Applies to"].map((t) => h("th", {}, t)))),
        h("tbody", {}, g.guardrails.map((r) => h("tr", {},
          h("td", { class: "mono" }, r.id), h("td", {}, r.description), h("td", {}, sev(r.input)), h("td", {}, sev(r.draft)), h("td", {}, sev(r.pr)),
          h("td", { class: "small" }, r.profiles.length ? r.profiles.join(", ") : "all profiles")))))),
    h("div", { class: "panel" }, h("h2", {}, "Process guardrails"),
      h("p", { class: "small muted" }, "Enforced in code and workflows rather than by text patterns."),
      h("table", {}, h("thead", {}, h("tr", {}, ["Rule", "Guarantee", "Enforced by"].map((t) => h("th", {}, t)))),
        h("tbody", {}, g.process_guardrails.map((r) => h("tr", {}, h("td", { class: "mono" }, r.id), h("td", {}, r.rule), h("td", { class: "small muted" }, r.enforced_by)))))),
    h("div", { class: "panel" }, h("h2", {}, "Limits and allowlists"),
      h("div", { class: "row" }, Object.entries(g.limits).map(([k, v]) => h("span", { class: "chip" }, `${k}: ${v}`)),
        Object.entries(g.allowlists).map(([k, v]) => h("span", { class: "chip" }, `${k}: ${v} allowed`)))));
}

function govEvals() {
  const g = state.gov;
  const kind = (e) => e.after_publish ? h("span", { class: "chip" }, "after publishing") : e.optional ? h("span", { class: "chip" }, "optional") : e.ci ? h("span", { class: "chip accent" }, "CI, every PR") : h("span", { class: "chip accent" }, "every PR");
  return h("div", {},
    h("div", { class: "panel" }, h("h2", {}, "Evals measure, they don't block"),
      h("p", { class: "small" }, "Evals score each brief's pages and post the findings as one PR comment that updates in place. They never fail docs-gate. Every finding carries its eval id so reviewers can calibrate it."),
      h("table", {}, h("thead", {}, h("tr", {}, ["Eval", "What it measures", "How", "Runs"].map((t) => h("th", {}, t)))),
        h("tbody", {}, g.evals.filter(inTrack).map((e) => h("tr", {}, h("td", { class: "mono" }, e.id), h("td", {}, e.measures), h("td", { class: "small muted" }, e.how),
          h("td", {}, kind(e), " ", e.tracks.length === 1 ? h("span", { class: "chip track-" + e.tracks[0] }, g.tracks[e.tracks[0]].name) : null)))))),
    state.current && (state.current.briefs || []).length ? h("div", { class: "panel" }, h("h2", {}, "Scores for this request"),
      h("p", { class: "small muted" }, "The Review phase runs every eval and guardrail on the request's pages."),
      h("button", { class: "secondary", onclick: () => { state.view = null; state.phase = "review"; render(); } }, "Open Review →")) : null);
}

function govAssurance() {
  const a = state.gov.assurance;
  const out = h("div", {});
  const goldenBox = h("div", {});
  const showGolden = (res) => fill(goldenBox,
    h("div", { class: "row", style: "margin-top:10px" }, h("span", { class: "chip " + (res.ok ? "good" : "bad") }, res.ok ? "Every case behaved as labelled" : `${res.failures.length} failure(s)`),
      h("span", { class: "muted small" }, `${res.cases} cases · ${res.rules.length} rules`)),
    h("table", { style: "margin-top:8px" }, h("thead", {}, h("tr", {}, ["Rule", "Precision", "Recall", "TP", "FP", "FN"].map((t) => h("th", {}, t)))),
      h("tbody", {}, res.rules.map((r) => h("tr", {}, h("td", { class: "mono" }, r.rule), h("td", {}, pct(r.precision)), h("td", {}, pct(r.recall)), h("td", {}, r.tp), h("td", {}, r.fp), h("td", {}, r.fn))))),
    res.failures.length ? h("ul", { class: "findings" }, res.failures.map((f) => h("li", { class: "error" }, f))) : null);
  if (state.golden) showGolden(state.golden);
  const btn = h("button", { class: "primary", onclick: () => run(btn, async () => { state.golden = await api("POST", "/api/governance/golden"); showGolden(state.golden); }) }, "Run the golden suite");
  out.append(
    h("div", { class: "panel" }, h("h2", {}, "Golden suite"),
      h("p", { class: "small" }, `${a.golden_cases} labelled cases (good and bad pages, invented commands, secrets, injection, missing warnings, DITA and reuse problems) run through the guardrails and evals. CI fails if any case behaves differently from its label.`),
      btn, goldenBox),
    h("div", { class: "panel" }, h("h2", {}, "Reviewer calibration"),
      h("p", { class: "small" }, `Reviewers mark each PR finding useful or noise in docflow/calibration.csv. A rule with at least ${a.promote.min_findings} findings at ${pct(a.promote.min_precision)} precision or better is recommended for promotion to blocking; below ${pct(a.tune_below)} it is tuned or lowered.`),
      a.calibration.length
        ? h("table", {}, h("thead", {}, h("tr", {}, ["Rule", "Findings", "Precision", "Recommendation"].map((t) => h("th", {}, t)))),
            h("tbody", {}, a.calibration.map((c) => h("tr", {}, h("td", { class: "mono" }, c.rule), h("td", {}, c.findings), h("td", {}, pct(c.precision)),
              h("td", {}, h("span", { class: "chip " + ({ promote: "good", tune: "bad" }[c.advice] || "") }, c.advice))))))
        : h("p", { class: "muted small" }, "No reviewer verdicts recorded yet. Add a row per finding: date, pr, rule, verdict (useful or noise), note.")));
  return out;
}

function govRoles() {
  const g = state.gov;
  const roles = Object.keys(g.roles);
  return h("div", { class: "panel" }, h("h2", {}, "Who can do what"),
    h("p", { class: "small muted" }, "The interface enforces these on every action; the server refuses anything a role is not allowed to do. In GitHub, CODEOWNERS and branch rules enforce the same split."),
    h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Action"), roles.map((r) => h("th", { style: "text-align:center" }, g.roles[r])))),
      h("tbody", {}, Object.entries(g.permissions).map(([action, who]) => h("tr", {}, h("td", {}, ACTION_NAMES[action] || action),
        roles.map((r) => h("td", { style: "text-align:center" }, who.includes(r) ? h("span", { class: "chip good" }, "✓") : h("span", { class: "muted" }, "—"))))))));
}

function govStyle() {
  const st = state.gov.style;
  const profilesOf = (g) => g.profiles.map((p) => h("span", { class: "chip", style: "margin:1px" }, p));
  const sorted = Object.entries(st.guides).filter(([name]) => govTrack() === "all" || state.gov.tracks[govTrack()].style_guide === name);
  const ruleRows = (g) => g.rules.map((r) => h("tr", {},
    h("td", { class: "mono" }, r.id),
    h("td", {}, r.message),
    h("td", {}, h("span", { class: "chip " + (r.level === "warning" ? "warn" : "") }, r.level === "warning" ? "scored" : "suggestion")),
    h("td", {}, h("a", { href: r.link, target: "_blank", rel: "noopener" }, "Guide ↗"))));
  return h("div", {},
    h("div", { class: "panel" }, h("h2", {}, "Which guide applies"),
      h("p", { class: "small" }, "A page follows the style guide for its content type. The brief's profile decides; pages outside a brief use their folder, and front matter ",
        h("code", {}, "style-guide:"), " can override either. The drafting prompt carries the guide, E-STYLE scores changed lines on every PR, and Vale runs the full official package in CI."),
      h("div", { class: "grid2" }, sorted.map(([name, g]) => h("div", { class: "card" },
        h("div", { class: "row" }, h("b", {}, g.name), h("span", { class: "spacer" }), h("a", { href: g.url, target: "_blank", rel: "noopener", class: "small" }, "Open guide ↗")),
        h("p", { class: "small muted", style: "margin:6px 0" }, g.voice),
        h("div", { class: "small" }, h("b", {}, "Profiles: "), profilesOf(g)),
        h("div", { class: "small", style: "margin-top:4px" }, h("b", {}, "Folders: "), (st.paths[name] || []).length ? st.paths[name].join(", ") : name === st.default ? "everything else (default)" : "—"),
        h("div", { class: "small", style: "margin-top:4px" }, h("b", {}, "Vale package: "), g.vale_package))))),
    sorted.map(([name, g]) => h("div", { class: "panel" }, h("h2", {}, `${g.name}: ${g.rules.length} rules`),
      h("table", {}, h("thead", {}, h("tr", {}, ["Rule", "What it checks", "Effect", "Reference"].map((t) => h("th", {}, t)))), h("tbody", {}, ruleRows(g))))),
    h("p", { class: "small muted" }, "Scored rules lower the E-STYLE score; suggestions are listed but not scored. Like every eval, E-STYLE advises and never fails docs-gate until a rule is calibrated and promoted."));
}

function govCI() {
  const ci = state.gov.ci;
  const EFFECT = { required: ["bad", "Required: fails docs-gate"], "fails its workflow": ["warn", "Fails its workflow"],
    "stops automation": ["accent", "Stops the docflow automation"], advisory: ["", "Advisory"], report: ["", "Scheduled report"] };
  const filter = state.ciFilter || "all";
  const mine = ci.checks.filter(inTrack);
  const shown = mine.filter((c) => filter === "all" || c.effect === filter);
  const counts = {}; mine.forEach((c) => { counts[c.effect] = (counts[c.effect] || 0) + 1; });
  const cats = {};
  mine.forEach((c) => { cats[c.category] = (cats[c.category] || 0) + 1; });
  return h("div", {},
    h("div", { class: "panel" }, h("h2", {}, "Every validation CI runs"),
      h("p", { class: "small" }, `Read from .github/workflows: ${mine.length} validation steps${govTrack() === "all" ? "" : " for " + state.gov.tracks[govTrack()].name} across ${ci.workflows} workflows. docs-gate is the single required check: it fails when any of its jobs (${ci.required_jobs.join(", ")}) fails, including the reusable workflows ${ci.called_by_gate.join(", ")}. Make docs-gate required in the branch ruleset to enforce it.`),
      h("div", { class: "row", style: "gap:6px" },
        [["all", `All (${mine.length})`], ...Object.entries(EFFECT).map(([k, [, label]]) => [k, `${label} (${counts[k] || 0})`])].map(([k, label]) =>
          h("button", { class: "secondary small" + (filter === k ? " active" : ""), onclick: () => { state.ciFilter = k; render(); } }, label))),
      h("div", { class: "row", style: "gap:4px;margin-top:10px" }, Object.entries(cats).sort((a, b) => b[1] - a[1]).map(([k, v]) => h("span", { class: "chip" }, `${k} · ${v}`)))),
    h("div", { class: "panel" },
      h("table", {}, h("thead", {}, h("tr", {}, ["Check", "Category", "What it validates", "Workflow", "Runs on", "Effect"].map((t) => h("th", {}, t)))),
        h("tbody", {}, shown.map((c) => h("tr", {},
          h("td", {}, h("b", {}, c.step), h("div", { class: "muted small" }, c.job)),
          h("td", {}, c.category),
          h("td", { class: "small" }, c.what),
          h("td", { class: "small" }, c.workflow, h("div", { class: "mono muted" }, c.file)),
          h("td", { class: "small muted" }, c.triggers.join(", ")),
          h("td", {}, h("span", { class: "chip " + EFFECT[c.effect][0] }, EFFECT[c.effect][1]))))))));
}
