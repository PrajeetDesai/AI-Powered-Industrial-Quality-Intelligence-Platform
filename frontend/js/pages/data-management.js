import { ahead, api, API_BASE, fileUrl } from "../core/api.js";
import { icon } from "../core/icons.js";
import { initPage } from "../core/layout.js";
import { say } from "../core/scene.js";
import { $, act, ask, count, dt, fill, group, h, load, notice, options, plain, sure, table, tag, toast } from "../core/ui.js";

ahead("/api/datasets", { scope: "production" });
ahead("/api/datasets/versions");
ahead("/api/demo/status");
const settings = await initPage(), cfg = settings?.config;
const map = $("#mapping"), outcome = $("#outcome"), drop = $("#drop"), file = $("#file");
const size = (b) => (b < 1024 * 1024 ? `${group(Math.max(1, Math.round(b / 1024)))} KB` : `${(b / 1024 / 1024).toFixed(1)} MB`);
const step = (now) => [...$("#steps").children].forEach((li, i) => { li.className = i < now ? "done" : ""; if (i === now) li.setAttribute("aria-current", "step"); else li.removeAttribute("aria-current"); });

function mapping(d) {
  const m = d.mapping, cols = d.columns.map((c) => [c, c]), fields = {};
  const field = (key, label, chosen) => { fields[key] = h("select", {}, options(cols, chosen, "Not in this file")); return h("label", { class: "field" }, label, fields[key]); };
  const phases = h("div"), known = new Map(cfg.phases.flatMap((p) => [p.name, ...p.aliases].map((a) => [a.toLowerCase(), p.name])));
  const phaseMap = () => {
    const values = (d.preview.distinct[fields.phase.value] || []).filter((v) => !known.has(v.toLowerCase()));
    fill(phases, values.length ? [h("h3", {}, "Phase names not recognised"), h("p", { class: "hint" }, "Match them to your phases, or leave them to be derived from the elapsed time."), h("div", { class: "form-grid after" }, values.map((v) => h("label", { class: "field" }, v, h("select", { "data-phase": v }, options(cfg.phases.map((p) => [p.name, p.name]), "", "Derive from time")))))] : []);
  };
  const auto = h("p", { class: "hint after" }, "No batch ID column: the platform recognises the batches from the phases and pauses of each production line. The file then needs a timestamp and sensor readings.");
  const day = h("input", { type: "checkbox", checked: m.dayfirst }), done = h("input", { type: "checkbox", checked: true });
  const form = h("form", { class: "after", onsubmit: (e) => { e.preventDefault(); act(e.submitter, async () => {
    const pick = (g, defs) => Object.fromEntries(Object.keys(defs).map((k) => [k, fields[`${g}.${k}`].value]).filter(([, v]) => v));
    const body = { completed: done.checked, mapping: { batch_id: fields.batch_id.value, timestamp: fields.timestamp.value, phase: fields.phase.value, product: fields.product.value, line: fields.line.value, dayfirst: day.checked, sensors: pick("s", cfg.sensors), targets: pick("t", cfg.targets),
      phase_map: Object.fromEntries([...phases.querySelectorAll("select")].filter((s) => s.value).map((s) => [s.dataset.phase, s.value])) } };
    const r = await api(`/api/datasets/${d.id}/process`, { method: "POST", body });
    map.hidden = true; result(r); load($("#history"), history); load($("#versions"), versions); }); } },
    h("h3", {}, "Batch information"), h("div", { class: "form-grid" }, field("batch_id", "Batch ID", m.batch_id), field("timestamp", "Timestamp", m.timestamp), field("phase", "Production phase", m.phase), field("product", "Product", m.product), field("line", "Production line", m.line)), auto, phases,
    h("h3", {}, "Sensors"), h("div", { class: "form-grid" }, Object.entries(cfg.sensors).map(([k, s]) => field(`s.${k}`, s.label + (s.unit ? ` (${s.unit})` : ""), m.sensors[k]))),
    h("h3", {}, "Lab results"), h("div", { class: "form-grid" }, Object.entries(cfg.targets).map(([k, t]) => field(`t.${k}`, t.label + (t.unit ? ` (${t.unit})` : ""), m.targets[k]))),
    h("div", { class: "row after" }, h("label", { class: "check" }, day, "Dates are written day first (31/12/2025)"), h("label", { class: "check" }, done, "These batches are finished")),
    h("div", { class: "row after" }, h("button", { class: "primary" }, icon("check"), "Validate and import"), h("button", { type: "button", onclick: () => { map.hidden = true; step(0); } }, "Cancel")));
  const hint = () => { auto.hidden = !!fields.batch_id.value; };
  fields.phase.addEventListener("change", phaseMap);
  fields.batch_id.addEventListener("change", hint);
  phaseMap();
  hint();
  step(1);
  map.hidden = false; outcome.hidden = true;
  fill(map, h("header", { class: "lead" }, h("h2", { class: "long" }, `Match the columns of ${d.filename}`), h("p", {}, `${count(d.preview.rows, "row")}. Recognised columns are filled in; check them before importing.`)), d.duplicate_of && notice("warning", `The same file was already imported on ${dt(d.duplicate_of.processed_at)}. Readings that exist are skipped.`),
    d.preview.sheets.length > 1 && notice("warning", `This workbook has ${d.preview.sheets.length} sheets. Only the first one, "${d.preview.sheets[0]}", is read. Upload the others as files of their own.`), form,
    h("details", { class: "data", open: true }, h("summary", {}, "First rows of the file"), table(d.columns.map((c) => ({ label: c, value: (r) => r[c] })), d.preview.sample, { stack: false })));
  map.scrollIntoView({ behavior: "smooth", block: "start" });
}

function result(r) {
  const s = r.summary, issues = Object.entries(s.issue_counts).filter(([, n]) => n), failed = r.status === "failed";
  step(2);
  outcome.hidden = false;
  fill(outcome, h("header", { class: "lead" }, h("h2", { class: "long" }, `Import of ${r.filename}`), h("div", {}, tag(r.status))),
    notice(failed ? "critical" : s.rows_rejected ? "warning" : "good", failed ? "No row could be imported. See the reasons below and check the column mapping." : s.batches_changed === 0 ? "Nothing new: everything in this file was already stored. To replace stored readings, delete the upload together with its batches first." : `${count(s.rows_accepted, "row")} of ${group(s.rows_total)} imported: ${count(s.batches_created, "new batch", "new batches")}, ${count(s.readings_added, "reading")}, ${count(s.measurements, "lab result")}.${s.batches_recognised ? ` ${count(s.batches_recognised, "batch was", "batches were")} recognised without a batch ID.` : ""}`),
    settings.demo_mode && !failed && h("div", { class: "row after" }, "Your data is stored as production data, but the pages currently show demo data.", h("button", { class: "small primary", onclick: (e) => act(e.target, async () => { await api("/api/settings/view", { method: "PUT", body: { demo_mode: false } }); location.href = "/"; }) }, "Show production data")),
    issues.length ? [h("h3", {}, "What the validation found"), h("div", { class: "row tight" }, issues.map(([k, n]) => plain(`${k}: ${n}`)))] : null,
    Object.keys(s.missing_values).length ? h("p", { class: "hint after" }, `Missing sensor values: ${Object.entries(s.missing_values).map(([k, n]) => `${cfg.sensors[k]?.label || k} ${n}`).join(", ")}. They stay empty in storage; short gaps are filled only for the models.`) : null,
    r.issues.length ? h("details", { class: "data" }, h("summary", {}, `Show affected rows (${r.issues.length}${r.issues.length >= 300 ? ", first 300" : ""})`), table([{ label: "Row", num: true, value: (i) => i.row }, { label: "Column", value: (i) => i.column || "–" }, { label: "Value", value: (i) => i.value ?? "–" }, { label: "Problem", value: (i) => i.reason }], r.issues, { stack: false })) : null);
  outcome.scrollIntoView({ behavior: "smooth", block: "start" });
}

async function history() { // uploads are production data; they stay in sight while the pages show demo data
  const rows = (await Promise.all(["production", ...(settings.demo_mode ? ["demo"] : [])].map((scope) => api("/api/datasets", { query: { scope } })))).flat();
  return table([{ label: "File", value: (d) => h("strong", {}, d.filename) }, { label: "Data", value: (d) => (d.scope === "demo" ? tag("warning", "Demo") : tag("good", "Production")) }, { label: "Status", value: (d) => tag(d.status) }, { label: "Uploaded", value: (d) => dt(d.created_at), cls: "nowrap" }, { label: "Size", num: true, value: (d) => size(d.size_bytes) },
    { label: "Rows imported", num: true, value: (d) => (d.summary ? `${group(d.summary.rows_accepted)} of ${group(d.summary.rows_total)}` : "–") }, { label: "Batches", num: true, value: (d) => d.summary?.batches_touched ?? "–" },
    { label: "", value: (d) => h("div", { class: "row tight end" }, d.scope === "production" && h("button", { class: "small", onclick: (e) => act(e.target, async () => mapping(await api(`/api/datasets/${d.id}`, { query: { preview: true } }))) }, d.status === "processed" ? "Import again" : "Map columns"),
      d.summary && h("button", { class: "small", onclick: (e) => act(e.target, async () => result(await api(`/api/datasets/${d.id}`))) }, "Details"), h("a", { class: "btn small", href: fileUrl(`/api/datasets/${d.id}/original`) }, icon("download"), "Original"),
      d.scope === "production" && h("button", { class: "small danger", onclick: (e) => remove(e.target, d) }, icon("trash-2"), "Delete")) }], rows, { empty: "Nothing has been uploaded yet.", cls: "fit-l" });
}

async function versions() {
  const rows = await api("/api/datasets/versions"), names = (o, f) => Object.entries(o).map(([t, v]) => `${cfg.targets[t]?.label || t} ${f(v)}`).join(", ");
  return table([{ label: "Version", num: true, value: (v) => v.number }, { label: "Recorded", value: (v) => dt(v.created_at), cls: "nowrap" }, { label: "Reason", value: (v) => v.source }, { label: "Batches", num: true, value: (v) => group(v.batches) }, { label: "Readings", num: true, value: (v) => group(v.readings) },
    { label: "Lab results", value: (v) => names(v.measurements, (n) => n) }, { label: "Models trained on it", value: (v) => names(v.models, (n) => `v${n.join(", v")}`) || "–" }, { label: "Fingerprint", value: (v) => h("code", { title: v.fingerprint }, v.fingerprint.slice(0, 12)) }], rows, { empty: "The first version is recorded with the first finished batch that has a lab result.", cls: "fit-l" });
}

async function remove(button, d) {
  if (!(await ask(`Delete the upload "${d.filename}"?`, "The original file is removed from this server."))) return;
  const also = d.batches_kept && (await ask(`Also delete the ${count(d.batches_kept, "batch", "batches")} it created?`, "Their readings and predictions are deleted with them.", "Delete the batches too", true, "Keep the batches"));
  await act(button, async () => {
    await api(`/api/datasets/${d.id}`, { method: "DELETE", query: { remove_batches: !!also } });
    toast("Upload deleted.");
    load($("#history"), history);
    load($("#versions"), versions);
  });
}

function feed() {
  const values = Object.fromEntries(Object.entries(cfg.sensors).slice(0, 3).map(([k, s]) => [k, Number(((s.min + s.max) / 3).toFixed(1))]));
  const body = JSON.stringify({ readings: [{ batch_id: "B-1001", line: "Reactor 1", timestamp: "2026-01-15T08:30:00", phase: cfg.phases[0].name, values }] }, null, 2);
  return h("div", { class: "beside" }, h("div", {}, h("p", { class: "address" }, h("b", {}, "POST"), h("code", {}, `${API_BASE}/api/sensors/readings`)),
    h("p", { class: "hint after" }, `Sensor names: ${Object.keys(cfg.sensors).join(", ")}. Without a batch_id, the platform recognises the batches of each line. ${settings.protected ? "Send the access key in the X-API-Key header. " : ""}`, h("a", { href: `${API_BASE}/docs`, target: "_blank", rel: "noopener" }, "Full API documentation")),
    h("p", { class: "hint after" }, "No plant connection at hand? ", h("code", {}, "python simulate.py"), " sends synthetic readings to this address. They are stored as demo data.")), h("pre", { class: "code" }, body));
}

async function demo() {
  const show = (text, on) => h("button", { onclick: (e) => act(e.target, async () => { await api("/api/settings/view", { method: "PUT", body: { demo_mode: on } }); location.href = "/"; }) }, icon("arrow-right"), text); // only offered while the other kind of data exists
  const d = await api("/api/demo/status"), wait = h("p", { class: "hint after", role: "status" });
  const make = async () => { wait.textContent = "Generating, about 20 seconds."; try { await api("/api/demo/load", { method: "POST", body: {} }); location.href = "/pages/model-performance.html"; } finally { wait.textContent = ""; } };
  return [h("p", { class: "story" }, d.loaded ? `${d.batches} synthetic batches are loaded.` : "Explore every page without your own data. No account or API key is needed."), h("p", { class: "hint" }, "Demo batches are generated by a formula and kept apart from production data. A model trained on demo data never scores a production batch."),
    h("div", { class: "row after" }, h("button", { class: "primary", onclick: (e) => (d.loaded ? sure(e.target, ["Load new demo data?", "The current demo data and demo models are replaced with new ones.", "Replace"], make) : act(e.target, make)) }, icon("wand-sparkles"), d.loaded ? "Reload demo data" : "Load demo data"),
      d.loaded && h("button", { class: "danger", onclick: (e) => sure(e.target, ["Remove the demo data?", "All demo batches, demo models and demo reports are deleted. Production data is not touched.", "Remove"], async () => { await api("/api/demo", { method: "DELETE" }); location.reload(); }) }, icon("trash-2"), "Remove demo data"),
      settings.demo_mode ? settings.batches.production > 0 && show("Show production data", false) : d.loaded && show("Show demo data", true)), wait];
}

file.addEventListener("change", () => { const f = file.files[0]; $("#file-name").textContent = f ? f.name : "Drop a CSV or Excel file here"; $("#file-note").textContent = f ? `${size(f.size)}, ready to upload` : "or click to choose one (.csv, .xlsx, .xlsm, .xls)"; drop.classList.toggle("ready", !!f); });
for (const [type, on] of [["dragenter", true], ["dragover", true], ["dragleave", false], ["drop", false]]) drop.addEventListener(type, () => drop.classList.toggle("over", on));
$("#upload").addEventListener("submit", (e) => { e.preventDefault(); act(e.submitter, async () => { const f = new FormData(), chosen = file.files[0]; if (chosen.size > settings.max_upload_mb * 1024 * 1024) throw new Error(`The file is larger than the limit of ${settings.max_upload_mb} MB.`); f.append("file", chosen); mapping(await api("/api/datasets/upload", { method: "POST", body: f })); load($("#history"), history); }); });
$("#template").href = fileUrl("/api/datasets/template");
if (cfg) { say("Open the hatch. Drop your data in."); fill($("#feed"), feed()); await Promise.all([load($("#history"), history), load($("#versions"), versions), load($("#demo"), demo)]); }
