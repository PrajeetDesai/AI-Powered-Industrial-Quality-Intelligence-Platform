import { api, batchPath } from "../core/api.js";
import { canvasIn, COLORS, line, phaseMarks } from "../core/charts.js";
import { icon } from "../core/icons.js";
import { initPage } from "../core/layout.js";
import { $, act, count, doubt, dt, empty, fill, forecast, h, load, notice, num, options, pager, param, patch, pct, poll, refreshMs, sure, table, tag, toast, unit, worst } from "../core/ui.js";
import { phaseBar, progress, qualityRow, ring } from "../core/visuals.js";

const settings = await initPage();
const cfg = settings?.config, state = { page: 1, selected: param("batch"), sensor: Object.keys(cfg?.sensors || {})[0] };
const val = (id) => $(`#${id}`).value;
let found;

/** The running batches as cards above the list. */
async function running() {
  const { batches } = await api("/api/predictions/live"), more = batches.length - 8;
  $("#now").hidden = !batches.length;
  patch($("#now"), batches.slice(0, 8).map((b) => h("button", { type: "button", class: "panel", "aria-pressed": String(b.batch_id === state.selected), onclick: () => choose(b.batch_id) },
    h("div", { class: "row nowrap" }, ring(b.progress, pct(b.progress), null, 62), h("div", { class: "grow" }, h("strong", {}, b.batch_id), h("div", { class: "hint" }, `${b.product || "No product"}${b.line ? `, line ${b.line}` : ""}`),
      h("div", { class: "row tight" }, b.predictions.length ? forecast(b.predictions) : tag("running"), b.open_anomalies > 0 && h("span", { class: "hint" }, count(b.open_anomalies, "anomaly", "anomalies"))))), h("div", { class: "after" }, phaseBar(cfg.phases, b.current_phase, b.progress, true)))),
  more > 0 && h("p", { class: "hint" }, `${more} more in the list below.`));
}

async function list() {
  const d = found = await api("/api/batches", { query: { search: val("search").trim(), status: val("status"), product: val("product"), result: val("result"), sort: val("sort"), page: state.page, page_size: 12 } });
  if ($("#product").options.length !== d.products.length + 1) fill($("#product"), options(d.products.map((p) => [p, p]), val("product"), "All"));
  state.selected ||= d.items[0]?.batch_id;
  draw(d);
}

function choose(id) { state.selected = id; draw(found); running().catch(() => {}); detail(true); if (box.offsetTop > $("#list").offsetTop) box.scrollIntoView({ behavior: "smooth", block: "start" }); }

function draw(d) {
  patch($("#list"), table([
    { label: "Batch", value: (b) => [h("strong", {}, b.batch_id), h("div", { class: "hint" }, b.product || "No product")], cls: "nowrap" }, { label: "Status", value: (b) => tag(b.status) },
    { label: "Progress", value: (b) => progress(b.progress, b.status === "running" && b.current_phase) }, { label: "Started", value: (b) => dt(b.start_time), cls: "nowrap" },
    { label: "Quality", value: (b) => (b.quality.length ? tag(worst(b.quality)) : b.predictions.length ? forecast(b.predictions) : "–") },
    { label: "Anomalies", num: true, value: (b) => b.open_anomalies },
  ], d.items, { onRow: (b) => choose(b.batch_id), selected: (b) => b.batch_id === state.selected, empty: "No batch matches these filters.", cls: "fit-m" }), pager(d, (p) => { state.page = p; load($("#list"), list); }));
}

const box = $("#detail");
async function detail(rebuild = false) {
  if (!state.selected) { fill(box, empty("Select a batch to see its details.")); return; }
  const id = state.selected;
  let b, r;
  try { [b, r] = await Promise.all([api(batchPath(id)), api(batchPath(id, "/readings"))]); } catch (e) { fill(box, notice("", e.message)); delete box.dataset.id; return; }
  if (id !== state.selected) return;
  if (rebuild || box.dataset.id !== id || box.dataset.status !== b.status) {
    Object.assign(box.dataset, { id, status: b.status });
    fill(box, h("header", {}, h("div", {}, h("h2", {}, b.batch_id)), tag(b.status)), h("div", { id: "d-info" }), h("label", { class: "pick after" }, "Sensor ", h("select", { id: "d-sensor", onchange: (e) => { state.sensor = e.target.value; detail(); } }, options(Object.entries(cfg.sensors).map(([k, s]) => [k, s.label]), state.sensor))),
      h("div", { id: "d-chart", class: "after" }), h("div", { id: "d-quality", class: "after" }), actions(b));
  }
  patch($("#d-info"), h("p", { class: "hint" }, `${b.product || "No product"}${b.line ? `, line ${b.line}` : ""}, started ${dt(b.start_time)}, ${count(b.n_readings, "reading")}`), h("div", { class: "after" }, phaseBar(b.planned_phases, b.current_phase, b.progress, true)));
  const s = cfg.sensors[state.sensor], data = r.sensors[state.sensor];
  if (data) line(canvasIn($("#d-chart"), "short", `${s.label} of ${id}`), { labels: r.elapsed, numeric: true, xTitle: "Minutes since start", yTitle: s.label + (unit(s.unit) && ` (${s.unit})`), phases: phaseMarks(r.elapsed, r.phase), xLabel: (v) => `${num(v, 0)} min`, now: b.status === "running", series: [{ label: s.label, data, color: COLORS[state.sensor] || "--s1", area: true }] });
  else fill($("#d-chart"), empty("No readings for this sensor."));
  const lab = Object.fromEntries(b.quality.map((q) => [q.target, q.value]));
  patch($("#d-quality"), h("h3", {}, b.quality.length ? "Predicted and measured quality" : "Predicted quality"), b.predictions.length ? [doubt(b), b.predictions.map((p) => qualityRow(p, lab[p.target]))] :
    b.quality.length ? table([{ label: "Parameter", value: (q) => q.label }, { label: "Lab result", num: true, value: (q) => num(q.value, q.decimals) + unit(q.unit) }, { label: "Status", value: (q) => tag(q.status) }], b.quality) : h("p", { class: "hint" }, "No prediction yet."));
}

function actions(b) {
  const inputs = Object.entries(cfg.targets).map(([k, t]) => [k, h("input", { type: "number", step: "any", min: t.valid_min, max: t.valid_max })]);
  const done = (msg) => { toast(msg); list(); detail(true); };
  return h("div", { class: "after" }, h("h3", {}, "Actions"),
    h("div", { class: "row tight" }, h("a", { class: "btn small", href: `/pages/batch-analysis.html?batch=${encodeURIComponent(b.batch_id)}` }, icon("history"), "Analyse"),
      h("button", { class: "small", onclick: (e) => act(e.target, async () => { await api("/api/predictions/run", { method: "POST", body: { batch_id: b.batch_id } }); done("Prediction updated."); }) }, icon("zap"), "Predict now"),
      !b.demo && b.status === "running" && h("button", { class: "small", onclick: (e) => act(e.target, async () => { await api(batchPath(b.batch_id), { method: "PATCH", body: { status: "completed" } }); done("Batch marked as completed."); }) }, icon("check"), "Mark completed"),
      h("button", { class: "small danger", onclick: (e) => sure(e.target, [`Delete batch ${b.batch_id}?`, "Its readings, predictions and anomalies are deleted too. This cannot be undone."], async () => {
        await api(batchPath(b.batch_id), { method: "DELETE" }); state.selected = null; toast("Batch deleted."); await list(); detail(true); running();
      }) }, icon("trash-2"), "Delete")),
    b.demo ? null : h("form", { onsubmit: (e) => { e.preventDefault(); act(e.submitter, async () => { const body = Object.fromEntries(inputs.filter(([, i]) => i.value !== "").map(([k, i]) => [k, Number(i.value)])); await api(batchPath(b.batch_id, "/quality"), { method: "POST", body }); done("Lab results saved."); }); } },
      h("h3", {}, "Enter lab results"), h("div", { class: "form-grid three" }, inputs.map(([k, i]) => h("label", { class: "field" }, cfg.targets[k].label, i))), h("p", { class: "row after" }, h("button", { class: "small primary" }, "Save lab results"))));
}

let timer;
const search = () => { clearTimeout(timer); timer = setTimeout(() => { state.page = 1; load($("#list"), list); }, 250); };
$("#filters").addEventListener("input", search);
$("#filters").addEventListener("reset", search);
$("#filters").addEventListener("submit", (e) => e.preventDefault());
$("#create").addEventListener("submit", (e) => { e.preventDefault(); act(e.submitter, async () => { const b = await api("/api/batches", { method: "POST", body: { batch_id: $("#new-id").value, product: $("#new-product").value || null } }); e.target.reset(); toast(settings.demo_mode ? `Batch ${b.batch_id} registered in production data. To see it, choose Show production data under Data Upload and Management.` : `Batch ${b.batch_id} registered.`); list(); }); });
if (cfg) { await load($("#list"), list); await Promise.all([detail(true), running().catch(() => {})]); poll(async () => { await list(); await Promise.all([detail(), running()]); }, refreshMs(settings)); }
