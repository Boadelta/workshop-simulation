/* Completion Workshop Simulation – frontend v0.6 (vanilla JS) */
const state = { config: null, tools: [], assemblies: [], jobs: [], runs: [], assumptions: [],
  latest: null, lines: [], editingJob: null, asmEdit: null, draft: null };
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const clone = (o) => JSON.parse(JSON.stringify(o));
const fmt = (n) => (n === null || n === undefined ? "—" : Math.round(n * 10) / 10);
const fmtDT = (iso) => {
  if (!iso) return "—";
  const d = new Date(iso);
  return isNaN(d) ? iso : d.toLocaleString("en-GB", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
};
const toLocalInput = (v) => (!v ? "" : v.length === 10 ? v + "T00:00" : v.slice(0, 16));
const ACT_ORDER = () => state.config.activity_order || Object.keys(state.config.activities);
const actName = (k) => (state.config.activities[k] || {}).name || k;
const isItemAct = (k) => (state.config.activities[k] || {}).level === "item";
const toolName = (id) => (state.tools.find((t) => t.id === id) || {}).name || id;
const tplName = (id) => (state.assemblies.find((a) => a.id === id) || {}).name || id;

async function api(path, options = {}) {
  const response = await fetch(path, { headers: { "Content-Type": "application/json" }, ...options });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Request failed.");
  return data;
}
function say(el, message, isError = false) {
  if (!el) return;
  el.textContent = message;
  el.style.color = isError ? "#b54747" : "#23865b";
}

/* ---------- navigation ---------- */
const LABELS = { dashboard: "Dashboard", jobs: "Job Management", library: "Assembly Library",
  configuration: "Activity Configuration", run: "Run Simulation", reports: "Simulation Reports" };
function go(page) {
  document.querySelectorAll(".page").forEach((p) => p.classList.remove("active"));
  document.querySelectorAll(".nav-link").forEach((n) => n.classList.toggle("active", n.dataset.page === page));
  $("page-" + page).classList.add("active");
  $("page-title").textContent = LABELS[page];
  if (page === "dashboard") renderDashboard();
  if (page === "jobs") { renderLines(); renderJobs(); }
  if (page === "library") renderLibrary();
  if (page === "configuration") { state.draft = clone(state.config); renderConfig(); }
  if (page === "run") renderRun();
  if (page === "reports") loadRuns();
}
document.addEventListener("click", (e) => {
  const nav = e.target.closest("[data-page],[data-go]");
  if (nav) go(nav.dataset.page || nav.dataset.go);
});

async function reloadAll() {
  const [config, tools, assemblies, jobs, runs, assumptions] = await Promise.all([
    api("/api/config"), api("/api/tools"), api("/api/assemblies"), api("/api/jobs"),
    api("/api/simulations"), api("/api/assumptions")]);
  Object.assign(state, { config, tools, assemblies, jobs, runs, assumptions });
}
async function init() {
  try {
    await reloadAll();
    $("api-status").textContent = "API connected";
    try { $("storage-label").textContent = (await api("/api/storage")).backend === "postgres" ? "Storage: PostgreSQL" : "Storage: JSON files"; } catch (_) { /* older API */ }
    $("api-status").style.color = "#23865b";
    if (state.runs.length) state.latest = await api("/api/simulations/" + state.runs[0].run_id);
    state.lines = [newLine()];
    renderDashboard(); renderLines(); renderJobs();
  } catch (err) {
    $("api-status").textContent = "API unavailable";
    $("api-status").style.color = "#b54747";
    alert("Could not connect to the API. Start the application with: uvicorn api:app --reload");
  }
}

/* ---------- helpers shared by pages ---------- */
function routeText(tpl) {
  const steps = tpl.route.map((s) => {
    if (typeof s === "object") return `${esc(s.name)} (${Math.round(s.turnaround_minutes / 60 * 10) / 10} h outsourced)`;
    return isItemAct(s) ? `${esc(actName(s))} (per item)` : `${esc(actName(s))} G${esc(tpl.groups[s])}`;
  });
  return steps.join(" → ");
}
const componentsText = (tpl) => tpl.components.map((c) => `${c.quantity}× ${esc(toolName(c.tool_id))}`).join(", ");
const instanceCount = (jobs) => jobs.reduce((n, j) => n + j.assemblies.reduce((m, a) => m + Number(a.quantity || 1), 0), 0);
const jobSummary = (j) => j.assemblies.map((a) => `${a.quantity || 1}× ${esc(tplName(a.template_id))}`).join(", ");

/* ---------- dashboard ---------- */
function renderDashboard() {
  $("stat-jobs").textContent = state.jobs.length;
  $("stat-assemblies").textContent = instanceCount(state.jobs);
  $("stat-runs").textContent = state.runs.length;
  $("stat-finish").textContent = !state.latest ? "—" : state.latest.all_jobs_ready ? fmtDT(state.latest.overall_workshop_completion) : "Not ready";
  $("dashboard-jobs").innerHTML = state.jobs.length
    ? state.jobs.map((j) => `<div class="job-row"><div><strong>${esc(j.well_name)}</strong><small>${esc(j.job_id)} · ${jobSummary(j)}</small></div><span class="count-pill">${esc(j.load_out_date || "No load-out date")}</span></div>`).join("")
    : '<div class="empty-state">No jobs have been added yet.</div>';
  const b = (state.latest && state.latest.bottleneck_summary) || [];
  $("dashboard-bottlenecks").innerHTML = b.length
    ? b.slice(0, 5).map((x) => `<div class="job-row"><div><strong>${esc(x.activity_name)}</strong><small>${x.activities_that_waited} activities waited</small></div><span class="count-pill">${Math.round(x.total_queue_wait_minutes)} min wait</span></div>`).join("")
    : '<div class="empty-state">Run a simulation to see bottleneck information.</div>';
}

/* ---------- jobs ---------- */
function newLine() { return { template_id: (state.assemblies[0] || {}).id || "", quantity: 1, material_arrival: "", force_pressure_failures: 0, component_arrivals: {} }; }
function unitList(tpl) {
  return tpl.components.flatMap((c) => Array.from({ length: c.quantity }, (_, i) => ({
    key: `${c.tool_id}#${i + 1}`, label: c.quantity > 1 ? `${toolName(c.tool_id)} ${i + 1}/${c.quantity}` : toolName(c.tool_id) })));
}
function renderLines() {
  const opts = (sel) => state.assemblies.map((a) => `<option value="${esc(a.id)}" ${a.id === sel ? "selected" : ""}>${esc(a.name)}${a.standard ? "" : " (custom)"}</option>`).join("");
  $("line-editor").innerHTML = state.lines.map((l, i) => {
    const tpl = state.assemblies.find((a) => a.id === l.template_id);
    return `<div class="assembly-card" data-line="${i}">
      <div class="line-grid">
        <label>Assembly<select data-f="template_id">${opts(l.template_id)}</select></label>
        <label>Quantity<input type="number" min="1" data-f="quantity" value="${esc(l.quantity)}"></label>
        <label>Materials arrive (optional)<input type="datetime-local" data-f="material_arrival" value="${esc(toLocalInput(l.material_arrival))}"></label>
        <label>What-if: forced test failures<input type="number" min="0" data-f="force_pressure_failures" value="${esc(l.force_pressure_failures)}"></label>
        <button type="button" class="remove-btn" data-remove-line="${i}">Remove</button>
      </div>
      ${tpl ? `<details class="arrivals"><summary>Item arrival times (optional)</summary><div class="note-box">Leave blank if items are already in the workshop. These times apply to every copy of this assembly; add a separate line to give one copy different arrivals.</div><div class="arrival-grid">${unitList(tpl).map((u) => `<label>${esc(u.label)}<input type="datetime-local" data-arr="${esc(u.key)}" value="${esc(toLocalInput((l.component_arrivals || {})[u.key] || ""))}"></label>`).join("")}</div></details>` : ""}
      ${tpl ? `<div class="line-note"><strong>Route:</strong> ${routeText(tpl)}<br><strong>Forced test failures</strong> is an optional what-if: make this assembly fail its pressure test that many times to see the delay from replacement and retesting. Leave at 0 for a normal run.</div>` : ""}
    </div>`;
  }).join("");
}
$("line-editor").addEventListener("input", (e) => {
  const card = e.target.closest("[data-line]");
  if (!card) return;
  const line = state.lines[+card.dataset.line];
  if (e.target.dataset.arr) {
    line.component_arrivals = line.component_arrivals || {};
    if (e.target.value) line.component_arrivals[e.target.dataset.arr] = e.target.value; else delete line.component_arrivals[e.target.dataset.arr];
  } else if (e.target.dataset.f) line[e.target.dataset.f] = e.target.value;
});
$("line-editor").addEventListener("change", (e) => {
  if (e.target.tagName !== "SELECT") return;
  const card = e.target.closest("[data-line]");
  if (card && e.target.dataset.f === "template_id") state.lines[+card.dataset.line].component_arrivals = {}; // items differ per assembly
  renderLines();
});
$("line-editor").addEventListener("click", (e) => {
  const rm = e.target.closest("[data-remove-line]");
  if (rm) { state.lines.splice(+rm.dataset.removeLine, 1); if (!state.lines.length) state.lines.push(newLine()); renderLines(); }
});
$("add-line").addEventListener("click", () => { state.lines.push(newLine()); renderLines(); });

function resetJobForm() {
  state.editingJob = null; state.lines = [newLine()];
  $("job-form").reset(); $("job-id").disabled = false; $("cancel-edit").hidden = true;
  $("job-form-title").textContent = "Job details"; renderLines();
}
$("cancel-edit").addEventListener("click", resetJobForm);
$("job-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const payload = {
    job_id: $("job-id").value.trim() || undefined, well_name: $("well-name").value.trim(),
    load_out_date: $("load-out").value || null, handover_date: $("handover").value || null,
    assemblies: state.lines.map((l) => {
      const line = { template_id: l.template_id, quantity: Number(l.quantity) || 1 };
      if (l.material_arrival) line.material_arrival = l.material_arrival;
      if (Number(l.force_pressure_failures) > 0) line.force_pressure_failures = Number(l.force_pressure_failures);
      if (Object.keys(l.component_arrivals || {}).length) line.component_arrivals = l.component_arrivals;
      return line;
    }),
  };
  try {
    if (state.editingJob) await api("/api/jobs/" + encodeURIComponent(state.editingJob), { method: "PUT", body: JSON.stringify(payload) });
    else await api("/api/jobs", { method: "POST", body: JSON.stringify(payload) });
    state.jobs = await api("/api/jobs");
    resetJobForm(); renderJobs(); renderDashboard(); say($("job-message"), "Job saved.");
  } catch (err) { say($("job-message"), err.message, true); }
});
$("load-sample").addEventListener("click", async () => {
  try {
    await api("/api/jobs", { method: "POST", body: JSON.stringify(await api("/api/sample-job")) });
    state.jobs = await api("/api/jobs"); renderJobs(); renderDashboard(); say($("job-message"), "Sample job added.");
  } catch (err) { say($("job-message"), err.message, true); }
});
function renderJobs() {
  $("jobs-list").className = "stack-list" + (state.jobs.length ? "" : " empty-state");
  $("jobs-list").innerHTML = state.jobs.length ? state.jobs.map((j) => `
    <div class="saved-job"><div><strong>${esc(j.well_name)}</strong><small>${esc(j.job_id)} · ${jobSummary(j)}</small><small>Load-out ${esc(j.load_out_date || "—")} · Handover ${esc(j.handover_date || "—")}</small></div>
    <div class="row-actions"><button class="text-btn" data-edit-job="${esc(j.job_id)}">Edit</button><button class="remove-btn" data-delete-job="${esc(j.job_id)}">Delete</button></div></div>`).join("") : "No jobs added yet.";
}
$("jobs-list").addEventListener("click", async (e) => {
  const del = e.target.closest("[data-delete-job]"), edit = e.target.closest("[data-edit-job]");
  try {
    if (del) {
      await api("/api/jobs/" + encodeURIComponent(del.dataset.deleteJob), { method: "DELETE" });
      state.jobs = await api("/api/jobs"); renderJobs(); renderDashboard();
    }
    if (edit) {
      const j = state.jobs.find((x) => x.job_id === edit.dataset.editJob);
      state.editingJob = j.job_id; $("job-id").value = j.job_id; $("job-id").disabled = true;
      $("well-name").value = j.well_name; $("load-out").value = j.load_out_date || ""; $("handover").value = j.handover_date || "";
      state.lines = j.assemblies.map((a) => ({ template_id: a.template_id, quantity: a.quantity || 1, material_arrival: a.material_arrival || "", force_pressure_failures: a.force_pressure_failures || 0, component_arrivals: clone(a.component_arrivals || {}) }));
      $("cancel-edit").hidden = false; $("job-form-title").textContent = "Edit job " + j.job_id; renderLines();
    }
  } catch (err) { say($("job-message"), err.message, true); }
});

/* ---------- assembly library ---------- */
function renderLibrary() { renderAssemblyList(); renderAssemblyEditor(); renderToolRegister(); }
function renderAssemblyList() {
  $("assembly-list").innerHTML = state.assemblies.map((a) => `
    <div class="asm-card">
      <div class="asm-head"><strong>${esc(a.name)}</strong><span class="tag ${a.standard ? "" : "custom"}">${a.standard ? "Standard" : "Custom"}</span>${a.route.includes("torquing") ? "" : '<span class="tag warn">Not torqued</span>'}</div>
      <small>${componentsText(a)}</small>
      <small class="route-line">${routeText(a)}</small>
      ${(a.assumptions || []).map((t) => `<small class="assume">⚠ ${esc(t)}</small>`).join("")}
      <div class="row-actions"><button class="text-btn" data-asm="edit" data-id="${esc(a.id)}">Edit</button><button class="text-btn" data-asm="clone" data-id="${esc(a.id)}">Clone</button>
      ${a.standard ? `<button class="text-btn" data-asm="reset" data-id="${esc(a.id)}">Reset to default</button>` : `<button class="text-btn danger" data-asm="delete" data-id="${esc(a.id)}">Delete</button>`}</div>
    </div>`).join("");
}
$("assembly-list").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-asm]"); if (!b) return;
  const id = b.dataset.id, action = b.dataset.asm, enc = encodeURIComponent(id);
  try {
    if (action === "edit") return startAssemblyEdit(id);
    if (action === "clone") {
      const name = prompt("Name for the custom copy:", (tplName(id)) + " (custom)"); if (!name) return;
      const created = await api(`/api/assemblies/${enc}/clone`, { method: "POST", body: JSON.stringify({ name }) });
      await reloadAll(); renderLibrary(); return startAssemblyEdit(created.id);
    }
    if (action === "reset") { if (!confirm("Restore the standard definition for this assembly?")) return; await api(`/api/assemblies/${enc}/reset`, { method: "POST" }); }
    if (action === "delete") { if (!confirm("Delete this custom assembly?")) return; await api(`/api/assemblies/${enc}`, { method: "DELETE" }); state.asmEdit = null; }
    await reloadAll(); renderLibrary();
  } catch (err) { alert(err.message); }
});
$("new-assembly").addEventListener("click", () => {
  const order = ACT_ORDER();
  state.asmEdit = { id: null, name: "", components: [{ tool_id: (state.tools[0] || {}).id, quantity: 1 }],
    steps: Object.fromEntries(order.map((k) => [k, true])),
    groups: Object.fromEntries(order.filter((k) => !isItemAct(k)).map((k) => [k, Object.keys(state.config.activities[k].groups)[0]])),
    externals: [], message: "" };
  renderAssemblyEditor();
});
function startAssemblyEdit(id) {
  const a = state.assemblies.find((x) => x.id === id), order = ACT_ORDER();
  const externals = []; let last = null;
  a.route.forEach((s) => { if (typeof s === "object") externals.push({ name: s.name, hours: s.turnaround_minutes / 60, after: last || order.find((k) => !isItemAct(k)) }); else last = s; });
  state.asmEdit = { id: a.id, name: a.name, standard: a.standard, components: clone(a.components),
    steps: Object.fromEntries(order.map((k) => [k, a.route.includes(k)])),
    groups: Object.fromEntries(order.filter((k) => !isItemAct(k)).map((k) => [k, a.groups[k] || Object.keys(state.config.activities[k].groups)[0]])),
    externals, message: "" };
  renderAssemblyEditor();
}
function renderAssemblyEditor() {
  const e = state.asmEdit, panel = $("assembly-editor-panel");
  if (!e) { panel.innerHTML = '<div class="empty-state">Select an assembly to edit, or create a custom one.</div>'; return; }
  const order = ACT_ORDER();
  const toolOpts = (sel) => state.tools.map((t) => `<option value="${esc(t.id)}" ${t.id === sel ? "selected" : ""}>${esc(t.name)}</option>`).join("");
  const enabled = order.filter((k) => e.steps[k]);
  panel.innerHTML = `
    <div class="panel-heading"><div><h3>${e.id ? "Edit assembly" : "New custom assembly"}</h3><p>${e.standard ? "Standard template: changes can be undone with Reset to default." : "Custom assembly"}</p></div></div>
    <label>Assembly name <input data-a="name" value="${esc(e.name)}" placeholder="e.g. Solid gauge mandrel assembly"></label>
    <h4>Components (items inspected individually)</h4>
    ${e.components.map((c, i) => `<div class="comp-row"><select data-comp="${i}" data-f="tool_id">${toolOpts(c.tool_id)}</select><input type="number" min="1" data-comp="${i}" data-f="quantity" value="${esc(c.quantity)}"><button type="button" class="remove-btn" data-act="rm-comp" data-i="${i}">✕</button></div>`).join("")}
    <button type="button" class="secondary-btn small" data-act="add-comp">＋ Add component</button>
    <h4>Route and duration groups</h4>
    <small class="muted">Technical inspection runs per item (groups come from the tool register). Untick Torquing if this assembly cannot be torqued.</small>
    ${order.map((k) => `<div class="route-row"><label class="check-label"><input type="checkbox" data-step="${k}" ${e.steps[k] ? "checked" : ""}> ${esc(actName(k))}${(state.config.mandatory_activities || []).includes(k) ? ' <span class="tag">required</span>' : ""}</label>
      ${isItemAct(k) ? '<span class="muted">per item</span>' : e.steps[k] ? `<select data-group="${k}">${Object.keys(state.config.activities[k].groups).map((g) => `<option value="${esc(g)}" ${String(e.groups[k]) === g ? "selected" : ""}>Group ${esc(g)} · ${state.config.activities[k].groups[g]} min</option>`).join("")}</select>` : '<span class="muted">skipped</span>'}</div>`).join("")}
    <h4>Outsourced services</h4>
    ${e.externals.map((x, i) => `<div class="ext-row"><input data-ext="${i}" data-f="name" value="${esc(x.name)}" placeholder="e.g. Nipple plug testing"><input type="number" min="0.1" step="0.1" data-ext="${i}" data-f="hours" value="${esc(x.hours)}" title="Turnaround (hours)"><select data-ext="${i}" data-f="after">${enabled.filter((k) => !isItemAct(k)).map((k) => `<option value="${k}" ${x.after === k ? "selected" : ""}>after ${esc(actName(k))}</option>`).join("")}</select><button type="button" class="remove-btn" data-act="rm-ext" data-i="${i}">✕</button></div>`).join("")}
    <button type="button" class="secondary-btn small" data-act="add-ext">＋ Add outsourced step</button>
    <div class="form-actions"><button type="button" class="secondary-btn" data-act="cancel">Close</button><button type="button" class="primary-btn" data-act="save">Save assembly</button></div>
    <div class="run-message" id="asm-message">${esc(e.message)}</div>`;
}
const asmPanel = $("assembly-editor-panel");
asmPanel.addEventListener("input", (ev) => {
  const e = state.asmEdit, t = ev.target; if (!e) return;
  if (t.dataset.a) e[t.dataset.a] = t.value;
  else if (t.dataset.comp !== undefined && t.tagName !== "SELECT") e.components[+t.dataset.comp][t.dataset.f] = Number(t.value);
  else if (t.dataset.ext !== undefined && t.tagName !== "SELECT") e.externals[+t.dataset.ext][t.dataset.f] = t.dataset.f === "hours" ? Number(t.value) : t.value;
});
asmPanel.addEventListener("change", (ev) => {
  const e = state.asmEdit, t = ev.target; if (!e) return;
  if (t.dataset.step) e.steps[t.dataset.step] = t.checked;
  else if (t.dataset.group) e.groups[t.dataset.group] = t.value;
  else if (t.dataset.comp !== undefined && t.tagName === "SELECT") e.components[+t.dataset.comp][t.dataset.f] = t.value;
  else if (t.dataset.ext !== undefined && t.tagName === "SELECT") e.externals[+t.dataset.ext][t.dataset.f] = t.value;
  else return;
  if (t.tagName === "SELECT" || t.type === "checkbox") renderAssemblyEditor();
});
asmPanel.addEventListener("click", async (ev) => {
  const b = ev.target.closest("[data-act]"), e = state.asmEdit; if (!b || !e) return;
  const i = +b.dataset.i;
  if (b.dataset.act === "add-comp") e.components.push({ tool_id: (state.tools[0] || {}).id, quantity: 1 });
  if (b.dataset.act === "rm-comp") e.components.splice(i, 1);
  if (b.dataset.act === "add-ext") e.externals.push({ name: "", hours: 24, after: ACT_ORDER().filter((k) => e.steps[k] && !isItemAct(k)).pop() || "make_up" });
  if (b.dataset.act === "rm-ext") e.externals.splice(i, 1);
  if (b.dataset.act === "cancel") { state.asmEdit = null; return renderAssemblyEditor(); }
  if (b.dataset.act === "save") return saveAssembly();
  renderAssemblyEditor();
});
async function saveAssembly() {
  const e = state.asmEdit, route = [], groups = {};
  ACT_ORDER().forEach((k) => {
    if (!e.steps[k]) return;
    route.push(k);
    if (!isItemAct(k)) groups[k] = String(e.groups[k]);
    e.externals.filter((x) => x.after === k).forEach((x) => route.push({ type: "external", name: x.name.trim(), turnaround_minutes: Math.round(Number(x.hours) * 60) }));
  });
  e.externals.filter((x) => !e.steps[x.after]).forEach((x) => route.push({ type: "external", name: x.name.trim(), turnaround_minutes: Math.round(Number(x.hours) * 60) }));
  const payload = { name: e.name.trim(), components: e.components, route, groups };
  try {
    const saved = e.id
      ? await api("/api/assemblies/" + encodeURIComponent(e.id), { method: "PUT", body: JSON.stringify(payload) })
      : await api("/api/assemblies", { method: "POST", body: JSON.stringify(payload) });
    await reloadAll(); renderLibrary(); startAssemblyEdit(saved.id);
    state.asmEdit.message = "Assembly saved."; renderAssemblyEditor();
  } catch (err) { e.message = err.message; renderAssemblyEditor(); $("asm-message").style.color = "#b54747"; }
}

function renderToolRegister() {
  const groups = Object.keys(state.config.activities.technical_inspection.groups);
  const gsel = (sel) => groups.map((g) => `<option value="${g}" ${String(sel) === g ? "selected" : ""}>Group ${g} · ${state.config.activities.technical_inspection.groups[g]} min</option>`).join("");
  const row = (t) => `<tr data-tool="${esc(t ? t.id : "")}">
    <td>${t ? esc(t.name) : '<input data-f="name" placeholder="New tool name">'}</td>
    <td><select data-f="group">${gsel(t ? t.inspection_group : groups[0])}</select></td>
    <td><input data-f="check_name" value="${esc(t && t.additional_check ? t.additional_check.name : "")}" placeholder="e.g. Function test"></td>
    <td><input type="number" min="1" data-f="check_minutes" value="${esc(t && t.additional_check ? t.additional_check.minutes : "")}">${t && t.additional_check && t.additional_check.placeholder ? '<small class="assume">placeholder</small>' : ""}</td>
    <td class="row-actions"><button class="text-btn" data-tool-act="save">${t ? "Save" : "Add tool"}</button>${t ? '<button class="text-btn danger" data-tool-act="delete">Delete</button>' : ""}</td></tr>`;
  $("tool-register").innerHTML = `<table class="data-table tool-table"><thead><tr><th>Tool</th><th>Inspection group</th><th>Additional check</th><th>Check (min)</th><th></th></tr></thead><tbody>${state.tools.map(row).join("")}${row(null)}</tbody></table><div class="run-message" id="tool-message"></div>`;
}
$("tool-register").addEventListener("click", async (ev) => {
  const b = ev.target.closest("[data-tool-act]"); if (!b) return;
  const tr = b.closest("tr"), id = tr.dataset.tool, val = (f) => tr.querySelector(`[data-f="${f}"]`).value.trim();
  try {
    if (b.dataset.toolAct === "delete") {
      if (!confirm("Delete this tool?")) return;
      await api("/api/tools/" + encodeURIComponent(id), { method: "DELETE" });
    } else {
      const old = state.tools.find((t) => t.id === id);
      const check = val("check_name") && Number(val("check_minutes")) > 0 ? { name: val("check_name"), minutes: Number(val("check_minutes")) } : null;
      if (check && old && old.additional_check && old.additional_check.placeholder && old.additional_check.minutes === check.minutes) check.placeholder = true;
      const payload = { name: id ? old.name : val("name"), inspection_group: val("group"), additional_check: check };
      if (!payload.name) throw new Error("Enter a tool name.");
      await api(id ? "/api/tools/" + encodeURIComponent(id) : "/api/tools", { method: id ? "PUT" : "POST", body: JSON.stringify(payload) });
    }
    await reloadAll(); renderLibrary(); say($("tool-message"), "Saved.");
  } catch (err) { say($("tool-message"), err.message, true); }
});

/* ---------- configuration ---------- */
function setPath(obj, path, value) {
  const keys = path.split("."); let o = obj;
  keys.slice(0, -1).forEach((k) => { o = o[k]; });
  const last = keys[keys.length - 1];
  if (value === null) delete o[last]; else o[last] = value;
}
const num = (path, value, attrs = "") => `<input type="number" data-path="${path}" data-type="number" value="${esc(value)}" ${attrs}>`;
function groupUsage(k, g) {
  if (k === "technical_inspection") return state.tools.filter((t) => String(t.inspection_group) === g).map((t) => t.name);
  return state.assemblies.filter((a) => a.route.includes(k) && String(a.groups[k]) === g).map((a) => a.name);
}
function renderConfig() {
  const d = state.draft, cal = d.calendar, days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  const toolsIn = (g) => state.tools.filter((t) => String(t.inspection_group) === g).map((t) => esc(t.name)).join(", ") || "—";
  const actCards = Object.keys(d.activities).sort((a, b) => ACT_ORDER().indexOf(a) - ACT_ORDER().indexOf(b)).map((k) => {
    const a = d.activities[k], g = a.groups;
    return `<article class="config-card"><div class="config-card-head"><h3>${esc(a.name)}</h3><span class="capacity-tag">${a.level === "item" ? "per item" : "per assembly"}</span></div>
      ${k === "additional_quality_checks" ? '<p class="note-box">An optional extra check on individual items after technical inspection, for example a function test on a safety valve. Which tools need one, what it is called and how long it takes are set per tool in the Assembly Library → Tool register. Here you only choose the resources a check uses. Tools with no check skip this step.</p>' : `
      <table class="duration-table"><thead><tr><th>Group</th><th>Minutes</th>${k === "technical_inspection" ? "<th>Tools</th>" : ""}<th class="group-actions"></th></tr></thead><tbody>
      ${Object.keys(g).map((n) => `<tr><td>Group ${esc(n)}</td><td>${num(`activities.${k}.groups.${n}`, g[n], 'min="0.5" step="0.5"')}</td>${k === "technical_inspection" ? `<td class="muted">${toolsIn(n)}</td>` : ""}<td><button class="remove-btn" data-cfg="rm-group" data-k="${k}" data-g="${esc(n)}" title="Remove this group">✕</button></td></tr>`).join("")}</tbody></table>
      <button class="secondary-btn small" data-cfg="add-group" data-k="${k}">＋ Add group</button>`}
      <h4>Resources needed per task (0 = not used)</h4>
      <div class="resource-fields">${Object.keys(d.resources).map((r) => `<label>${esc(d.resources[r].name)}${num(`activities.${k}.resources.${r}`, a.resources[r] || 0, 'min="0"')}</label>`).join("")}</div></article>`;
  }).join("");
  $("configuration-editor").innerHTML = `
    <div class="config-grid">
      <article class="config-card"><div class="config-card-head"><h3>Run defaults</h3></div><div class="form-grid">
        <label>Simulation start<input type="datetime-local" data-path="start_datetime" value="${esc(toLocalInput(d.start_datetime))}"></label>
        <label>Random seed${num("random_seed", d.random_seed)}</label></div></article>
      <article class="config-card"><div class="config-card-head"><h3>Pressure-test failure</h3></div><div class="resource-fields">
        <label>Failure probability (0–1)${num("pressure_test_failure.probability", d.pressure_test_failure.probability, 'min="0" max="1" step="0.01"')}</label>
        <label>Replacement time (min)${num("pressure_test_failure.replacement_minutes", d.pressure_test_failure.replacement_minutes, 'min="0"')}</label>
        <label>Max retests${num("pressure_test_failure.max_retests", d.pressure_test_failure.max_retests, 'min="0"')}</label></div>
        <label class="check-label spaced-top"><input type="checkbox" data-path="pressure_test_failure.replacement_uses_working_time" ${d.pressure_test_failure.replacement_uses_working_time ? "checked" : ""}> Replacement time counts working hours only</label>
        <p class="note-box">Off: replacement runs on the clock (parts on order, overnight included). On: it only advances during shifts, as if workshop staff do it. After the last allowed retest fails, the assembly stays <strong>unresolved</strong> and its job is not ready.</p></article>
      <article class="config-card"><div class="config-card-head"><h3>Required in every route</h3></div>
        <p class="note-box">An assembly cannot be saved without these activities, so it cannot be reported ready after skipping them. Anything not ticked (e.g. Torquing) can be left out per assembly.</p>
        ${ACT_ORDER().map((k) => `<label class="check-label"><input type="checkbox" data-mand="${k}" ${(d.mandatory_activities || []).includes(k) ? "checked" : ""}> ${esc(actName(k))}</label>`).join("")}</article>
      <article class="config-card"><div class="config-card-head"><h3>Resources</h3></div><table class="duration-table"><thead><tr><th>Resource</th><th>Capacity</th></tr></thead><tbody>
        ${Object.keys(d.resources).map((r) => `<tr><td>${esc(d.resources[r].name)}</td><td>${num(`resources.${r}.capacity`, d.resources[r].capacity, 'min="1"')}</td></tr>`).join("")}</tbody></table></article>
      <article class="config-card"><div class="config-card-head"><h3>Working calendar</h3></div>
        <div class="day-row">${days.map((n, i) => `<label class="check-label"><input type="checkbox" data-day="${i}" ${cal.working_days.includes(i) ? "checked" : ""}> ${n}</label>`).join("")}</div>
        <h4>Shifts</h4>${cal.shifts.map((s, i) => `<div class="time-row"><input data-path="calendar.shifts.${i}.name" value="${esc(s.name || "")}" placeholder="Name"><input type="time" data-path="calendar.shifts.${i}.start" value="${esc(s.start)}"><input type="time" data-path="calendar.shifts.${i}.end" value="${esc(s.end)}"><button class="remove-btn" data-cfg="rm-shift" data-i="${i}">✕</button></div>`).join("")}
        <button class="secondary-btn small" data-cfg="add-shift">＋ Add shift / overtime</button>
        <h4>Breaks</h4>${cal.breaks.map((s, i) => `<div class="time-row"><input data-path="calendar.breaks.${i}.name" value="${esc(s.name || "")}" placeholder="Name"><input type="time" data-path="calendar.breaks.${i}.start" value="${esc(s.start)}"><input type="time" data-path="calendar.breaks.${i}.end" value="${esc(s.end)}"><button class="remove-btn" data-cfg="rm-break" data-i="${i}">✕</button></div>`).join("")}
        <button class="secondary-btn small" data-cfg="add-break">＋ Add break</button>
        <h4>Non-working dates (YYYY-MM-DD, comma separated)</h4><input data-path="calendar.non_working_dates" data-type="dates" value="${esc((cal.non_working_dates || []).join(", "))}"></article>
    </div><h3 class="section-title">Activities</h3><div class="config-grid">${actCards}</div>`;
}
const cfgEl = $("configuration-editor");
cfgEl.addEventListener("input", (e) => {
  const t = e.target, path = t.dataset.path; if (!path || !state.draft) return;
  if (t.dataset.type === "number") {
    const v = t.value === "" ? 0 : Number(t.value);
    setPath(state.draft, path, path.includes(".resources.") && v <= 0 ? null : v);
  } else if (t.type === "checkbox") setPath(state.draft, path, t.checked);
  else if (t.dataset.type === "dates") setPath(state.draft, path, t.value.split(/[,\s]+/).filter(Boolean));
  else setPath(state.draft, path, t.value);
});
cfgEl.addEventListener("change", (e) => {
  if (e.target.dataset.mand !== undefined) {
    const set = new Set(state.draft.mandatory_activities || []);
    e.target.checked ? set.add(e.target.dataset.mand) : set.delete(e.target.dataset.mand);
    state.draft.mandatory_activities = ACT_ORDER().filter((k) => set.has(k));
    return;
  }
  if (e.target.dataset.day === undefined) return;
  const days = new Set(state.draft.calendar.working_days), n = +e.target.dataset.day;
  e.target.checked ? days.add(n) : days.delete(n);
  state.draft.calendar.working_days = [...days].sort();
});
cfgEl.addEventListener("click", (e) => {
  const b = e.target.closest("[data-cfg]"); if (!b) return;
  const d = state.draft, i = +b.dataset.i;
  if (b.dataset.cfg === "rm-group") {
    const k = b.dataset.k, g = b.dataset.g, users = groupUsage(k, g);
    if (users.length) return say($("config-message"), `Group ${g} of ${actName(k)} is still used by: ${users.join(", ")}. Move them to another group first.`, true);
    if (Object.keys(d.activities[k].groups).length <= 1) return say($("config-message"), `${actName(k)} needs at least one group.`, true);
    delete d.activities[k].groups[g];
    say($("config-message"), `Group ${g} removed from ${actName(k)}. Select Save configuration to keep the change.`);
  }
  if (b.dataset.cfg === "add-group") { const g = d.activities[b.dataset.k].groups; g[String(Math.max(0, ...Object.keys(g).map(Number)) + 1)] = 10; }
  if (b.dataset.cfg === "add-shift") d.calendar.shifts.push({ name: "Overtime", start: "17:00", end: "19:00" });
  if (b.dataset.cfg === "rm-shift") d.calendar.shifts.splice(i, 1);
  if (b.dataset.cfg === "add-break") d.calendar.breaks.push({ name: "Break", start: "15:00", end: "15:10" });
  if (b.dataset.cfg === "rm-break") d.calendar.breaks.splice(i, 1);
  renderConfig();
});
$("save-config").addEventListener("click", async () => {
  try {
    const saved = await api("/api/config", { method: "PUT", body: JSON.stringify(state.draft) });
    state.config = saved.config; state.draft = clone(saved.config);
    state.assumptions = await api("/api/assumptions");
    say($("config-message"), "Configuration saved.");
  } catch (err) { say($("config-message"), err.message, true); }
});

/* ---------- run ---------- */
function renderRun() {
  $("run-job-count").textContent = state.jobs.length ? `${state.jobs.length} job(s), ${instanceCount(state.jobs)} assemblies` : "No jobs added";
  if (!$("run-start").value) $("run-start").value = toLocalInput(state.config.start_datetime);
  $("assumption-list").innerHTML = state.assumptions.length
    ? "<ul>" + state.assumptions.map((a) => `<li><strong>${esc(a.scope)}:</strong> ${esc(a.text)}</li>`).join("") + "</ul>" : "<p class=\"muted\">None.</p>";
}
$("run-simulation").addEventListener("click", async () => {
  const msg = $("run-result-message"); say(msg, "Running…");
  try {
    const result = await api("/api/simulations", { method: "POST", body: JSON.stringify({ start_datetime: $("run-start").value || null, seed: $("run-seed").value || null }) });
    state.latest = result; state.runs = await api("/api/simulations");
    say(msg, result.all_jobs_ready ? `Done: all ${result.assembly_count} assemblies ready by ${fmtDT(result.overall_workshop_completion)}.` : `Done: ${result.unresolved_assemblies.length} assembly(ies) unresolved after failed pressure tests, so not every job is ready. See the report.`, !result.all_jobs_ready);
    go("reports"); await loadRuns(); $("report-select").value = result.run_id; renderReport(result);
  } catch (err) { say(msg, err.message, true); }
});

/* ---------- reports ---------- */
async function loadRuns() {
  state.runs = await api("/api/simulations");
  const sel = $("report-select"), keep = sel.value;
  sel.innerHTML = '<option value="">Select a simulation run</option>' + state.runs.map((r) => `<option value="${esc(r.run_id)}">${esc(fmtDT(r.created_at))} · ${r.assembly_count} assemblies · ${r.all_jobs_ready === false ? "NOT ALL READY" : "ready " + esc(fmtDT(r.overall_workshop_completion))}</option>`).join("");
  if (keep) sel.value = keep;
}
$("report-select").addEventListener("change", async (e) => { if (e.target.value) renderReport(await api("/api/simulations/" + e.target.value)); });
function ganttHtml(r) {
  const total = Math.max(r.horizon_minute || r.overall_workshop_completion_minute || 1, 1), rows = new Map();
  r.activity_history.forEach((h) => { const k = h.job_id + "|" + h.assembly; if (!rows.has(k)) rows.set(k, { job: h.job_id, name: h.assembly, h: [] }); rows.get(k).h.push(h); });
  const bars = (row) => {
    const segs = [], items = {};
    row.h.forEach((h) => {
      const seg = { key: h.activity_key, s: h.start_minute, e: h.finish_minute, si: h.start, ei: h.finish,
        label: h.activity_name + (h.attempt > 1 ? ` (retest ${h.attempt})` : "") };
      if (h.entity !== "item") return segs.push(seg);
      const cur = items[h.activity_key] || (items[h.activity_key] = { ...seg, label: h.activity_name + " (items)" });
      if (h.start_minute < cur.s) { cur.s = h.start_minute; cur.si = h.start; }
      if (h.finish_minute > cur.e) { cur.e = h.finish_minute; cur.ei = h.finish; }
    });
    return [...Object.values(items), ...segs].map((x) => `<i class="gbar a-${x.key}" style="left:${(x.s / total) * 100}%;width:${Math.max(((x.e - x.s) / total) * 100, 0.5)}%" title="${esc(x.label)}: ${esc(fmtDT(x.si))} → ${esc(fmtDT(x.ei))}"></i>`).join("");
  };
  const legend = Object.keys(state.config.activities).concat(["external_service"]).map((k) => `<span class="legend"><i class="gbar a-${k}"></i>${esc(k === "external_service" ? "Outsourced" : actName(k))}</span>`).join("");
  return `<div class="gantt-legend">${legend}</div><div class="gantt">${[...rows.values()].map((row) => `<div class="gantt-row"><div class="gantt-label"><strong>${esc(row.name)}</strong><small>${esc(row.job)}</small></div><div class="gantt-track">${bars(row)}</div></div>`).join("")}</div><div class="gantt-axis"><span>${fmtDT(r.start_datetime)}</span><span>${fmtDT(r.horizon || r.overall_workshop_completion)}</span></div>`;
}
function renderReport(r) {
  const status = (j) => j.status === "not_ready" ? '<span class="pill late">Not ready: unresolved assembly</span>' : j.meets_handover === null ? '<span class="count-pill">No handover date</span>' : j.meets_handover ? '<span class="pill ok">On time</span>' : `<span class="pill late">${j.days_late} day(s) after handover</span>`;
  const loadOut = (j) => j.days_before_load_out === null || j.days_before_load_out === undefined ? "—" : j.days_before_load_out >= 0 ? `${j.days_before_load_out} day(s) before` : `${-j.days_before_load_out} day(s) after`;
  $("report-content").className = "";
  $("report-content").innerHTML = `
    <div class="report-stats"><div class="report-stat"><span>${r.all_jobs_ready ? "Everything ready by" : "Last ready job"}</span><strong>${esc(r.all_jobs_ready ? fmtDT(r.overall_workshop_completion) : (r.last_ready_job_completion ? fmtDT(r.last_ready_job_completion) : "None ready"))}</strong></div>
      <div class="report-stat"><span>Unresolved assemblies</span><strong>${(r.unresolved_assemblies || []).length}</strong></div>
      <div class="report-stat"><span>Jobs / assemblies</span><strong>${r.job_count} / ${r.assembly_count}</strong></div>
      <div class="report-stat"><span>Pressure-test retests</span><strong>${(r.events || []).length}</strong></div></div>
    ${(r.unresolved_assemblies || []).length ? `<div class="alert-box"><strong>Not every job is ready.</strong> These assemblies used up their pressure-test retests and stay unresolved until the failure is dealt with: ${r.unresolved_assemblies.map((a) => `${esc(a.assembly)} (job ${esc(a.job_id)}, ${a.pressure_test_attempts} tests)`).join("; ")}.</div>` : ""}
    <article class="report-panel"><h3>Job readiness</h3><table class="data-table"><thead><tr><th>Job</th><th>Well</th><th>Predicted ready</th><th>Handover date</th><th>Status vs handover</th><th>Load-out date</th><th>Ready vs load-out</th><th>Last assembly</th></tr></thead><tbody>
      ${r.jobs.map((j) => `<tr><td>${esc(j.job_id)}</td><td>${esc(j.well_name)}</td><td>${esc(fmtDT(j.completion))}</td><td>${esc(j.handover_date || "—")}</td><td>${status(j)}</td><td>${esc(j.load_out_date || "—")}</td><td>${esc(loadOut(j))}</td><td>${esc(j.last_finishing_assembly)}</td></tr>`).join("")}</tbody></table><p class="muted">Days are counted from the date the last assembly is predicted ready, compared with the handover date (status) and the load-out date.</p></article>
    <article class="report-panel"><h3>Schedule</h3>${ganttHtml(r)}</article>
    <article class="report-panel"><h3>Resource utilisation <small class="muted">(share of working time)</small></h3><table class="data-table"><thead><tr><th>Resource</th><th>Capacity</th><th>Busy (unit-min)</th><th>Utilisation</th></tr></thead><tbody>
      ${r.resource_utilisation.map((u) => `<tr><td>${esc(u.resource_name)}</td><td>${u.capacity}</td><td>${fmt(u.busy_unit_minutes)}</td><td><div class="wait-bar"><i class="${u.utilisation_pct > 85 ? "hot" : ""}" style="width:${Math.min(u.utilisation_pct, 100)}%"></i></div>${fmt(u.utilisation_pct)}%</td></tr>`).join("")}</tbody></table></article>
    <article class="report-panel"><h3>Bottlenecks</h3>${r.bottleneck_summary.length ? `<table class="data-table"><thead><tr><th>Activity</th><th>Tasks that waited</th><th>Total wait (min)</th><th>Average wait (min)</th></tr></thead><tbody>${r.bottleneck_summary.map((b) => `<tr><td>${esc(b.activity_name)}</td><td>${b.activities_that_waited}</td><td>${fmt(b.total_queue_wait_minutes)}</td><td>${fmt(b.average_queue_wait_minutes)}</td></tr>`).join("")}</tbody></table>` : '<p class="muted">No task waited for a resource.</p>'}</article>
    ${(r.events || []).length ? `<article class="report-panel"><h3>Events</h3><table class="data-table"><thead><tr><th>Time</th><th>Job</th><th>Assembly</th><th>Event</th></tr></thead><tbody>${r.events.map((x) => `<tr><td>${esc(fmtDT(x.time))}</td><td>${esc(x.job_id)}</td><td>${esc(x.assembly)}</td><td>${esc(x.event)}</td></tr>`).join("")}</tbody></table></article>` : ""}
    <article class="report-panel"><h3>Assembly readiness</h3><table class="data-table"><thead><tr><th>Job</th><th>Assembly</th><th>Items done</th><th>Ready</th><th>Pressure tests</th></tr></thead><tbody>
      ${r.assemblies.map((a) => `<tr><td>${esc(a.job_id)}</td><td>${esc(a.assembly)}</td><td>${fmt(a.items_inspected_minute)} min</td><td>${a.status === "ready" ? esc(fmtDT(a.ready)) : '<span class="pill late">Unresolved</span>'}</td><td>${a.pressure_test_attempts || "—"}</td></tr>`).join("")}</tbody></table></article>
    <article class="report-panel"><h3>Activity history <a class="text-btn" href="/api/simulations/${encodeURIComponent(r.run_id)}/history.csv">Download CSV</a></h3><table class="data-table"><thead><tr><th>Assembly</th><th>Item</th><th>Activity</th><th>Group</th><th>Start</th><th>Finish</th><th>Resource wait</th></tr></thead><tbody>
      ${r.activity_history.slice(0, 400).map((a) => `<tr><td>${esc(a.assembly)}</td><td>${esc(a.item || "—")}</td><td>${esc(a.activity_name)}${a.attempt > 1 ? " (retest)" : ""}</td><td>${esc(a.group)}</td><td>${esc(fmtDT(a.start))}</td><td>${esc(fmtDT(a.finish))}</td><td>${fmt(a.queue_wait_minutes)} min</td></tr>`).join("")}</tbody></table>${r.activity_history.length > 400 ? '<p class="muted">Showing the first 400 rows; download the CSV for everything.</p>' : ""}</article>`;
}

init();
