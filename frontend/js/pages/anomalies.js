import { api } from "../core/api.js";
import { bars, canvasIn, COLORS, line, phaseMarks } from "../core/charts.js";
import { icon } from "../core/icons.js";
import { initPage } from "../core/layout.js";
import { $, act, batchLink, count, dt, empty, fill, h, load, notice, num, options, pager, param, patch, poll, refreshMs, sig, stat, table, tag, toast, unit } from "../core/ui.js";
import { split } from "../core/visuals.js";

const settings = await initPage(), cfg = settings?.config, state = { page: 1, open: null };
const val = (i) => $(`#${i}`).value;
let found;

async function overview() {
  const s = await api("/api/anomalies/summary"), by = s.by_severity, part = (n, tone, label) => split([{ n, tone, label }, { n: s.open - n, tone: "none", label: "others" }]);
  patch($("#stats"), stat("Open", s.open.toLocaleString("en-US"), `In ${count(s.batches_affected, "batch", "batches")}`, { icon: "list-checks", extra: split([{ n: by.critical, tone: "critical", label: "critical" }, { n: by.high, tone: "high", label: "high" }, { n: by.warning, tone: "warning", label: "warnings" }]) }),
    stat("Critical", by.critical, "Far outside the usual range or impossible values", { icon: "octagon-alert", tone: "critical", extra: part(by.critical, "critical", "critical") }), stat("High", by.high, "Clear deviation", { icon: "arrow-up", tone: "high", extra: part(by.high, "high", "high") }),
    stat("Warning", by.warning, "Worth a look", { icon: "triangle-alert", tone: "warning", extra: part(by.warning, "warning", "warnings") }));
  if ($("#variable").options.length === 0) { fill($("#variable"), options(s.by_variable.map((x) => [x.key, x.label]), "", "All")); fill($("#method"), options(s.by_method.map((x) => [x.key, x.label]), "", "All")); fill($("#phase"), options(cfg.phases.map((p) => [p.name, p.name]), "", "All")); }
  for (const [id, key] of [["by-variable", "by_variable"], ["by-method", "by_method"]]) {
    if (s[key].length) bars(canvasIn($(`#${id}`), "", id.replace("-", " ")), { labels: s[key].map((x) => x.label), data: s[key].map((x) => x.count), label: "Anomalies", xTitle: "Number of anomalies", format: (v) => String(v) });
    else fill($(`#${id}`), empty("No anomalies recorded."));
  }
}

async function list() {
  found = await api("/api/anomalies", { query: { search: val("search").trim(), severity: val("severity"), variable: val("variable"), method: val("method"), phase: val("phase"), acknowledged: val("ack"), page: state.page, page_size: 12 } });
  draw(found);
}

function draw(d) {
  patch($("#list"), table([
    { label: "Severity", value: (a) => tag(a.severity) }, { label: "Batch", value: (a) => batchLink(a.batch_id), cls: "nowrap" }, { label: "Time", value: (a) => [dt(a.timestamp), h("div", { class: "hint" }, a.phase)], cls: "nowrap" }, { label: "Variable", value: (a) => [h("strong", {}, a.label), h("div", { class: "hint" }, a.method_label)] },
    { label: "Detected", num: true, value: (a) => sig(a.value) + unit(a.unit) }, { label: "Baseline", num: true, value: (a) => (a.baseline == null ? "–" : sig(a.baseline) + unit(a.unit)) }, { label: "Explanation", value: (a) => a.explanation, cls: "wide" },
    { label: "", value: (a) => h("button", { class: "small", onclick: (e) => act(e.target, async () => { await api(`/api/anomalies/${a.id}`, { method: "PATCH", body: { acknowledged: !a.acknowledged } }); toast(a.acknowledged ? "Anomaly reopened." : "Anomaly acknowledged."); setTimeout(() => { list(); overview(); }); }) }, icon(a.acknowledged ? "rotate-ccw" : "check"), a.acknowledged ? "Reopen" : "Acknowledge") },
  ], d.items, { onRow: chart, selected: (a) => a.id === state.open, empty: "No anomaly matches these filters.", cls: "fit-l" }), pager(d, (p) => { state.page = p; load($("#list"), list); }));
}

async function chart(a) {
  state.open = a.id;
  const k = a.variable === "phase_duration" ? Object.keys(cfg.sensors)[0] : a.variable, s = cfg.sensors[k], card = $("#chart-card");
  card.hidden = false;
  if (!s) { fill($("#why"), notice("", "This sensor is no longer configured.")); return; }
  $("#chart-title").textContent = `${s.label} of batch ${a.batch_id}`;
  await load($("#why"), async () => {
    const d = await api("/api/anomalies/control-chart", { query: { batch_id: a.batch_id, sensor: k } });
    const points = d.anomalies.filter((x) => x.method !== "phase_deviation"); // a phase average has no single reading to mark
    const marks = d.ts.map((t, i) => (points.some((x) => x.timestamp === t) ? d.value[i] : null));
    line(canvasIn($("#chart"), "tall", `${s.label} control chart`), { labels: d.elapsed, numeric: true, xTitle: "Minutes since start", yTitle: s.label + (unit(s.unit) && ` (${s.unit})`), phases: phaseMarks(d.elapsed, d.phase), xLabel: (v) => `${num(v, 0)} min`, series: [
      ...(d.center ? [{ label: "_high", column: "Usual range, high", data: d.high, width: 0 }, { label: "Usual range", column: "Usual range, low", data: d.low, width: 0, fill: "-1", band: COLORS[k] || "--s1" }, { label: "Expected", data: d.center, color: "--ink-2", width: 1 }] : []),
      { label: "Measured", data: d.value, color: COLORS[k] || "--s1", width: 2.5, order: -1 }, { label: "Anomaly", data: marks, color: "--critical", only: true, points: 7, shape: "triangle", order: -2 }] });
    return [h("div", { class: "row after" }, tag(a.severity), h("span", {}, a.explanation)), !d.center && notice("", `Control limits need at least ${cfg.anomaly.min_batches} completed batches. Until then only impossible values are reported.`)].filter(Boolean);
  });
  card.scrollIntoView({ behavior: "smooth", block: "nearest" });
  draw(found); // marks the chosen row
}

let timer;
const search = () => { clearTimeout(timer); timer = setTimeout(() => { state.page = 1; load($("#list"), list); }, 250); };
$("#filters").addEventListener("input", search);
$("#filters").addEventListener("reset", search);
$("#filters").addEventListener("submit", (e) => e.preventDefault());
$("#detect").addEventListener("click", (e) => act(e.target, async () => { const r = await api("/api/anomalies/detect", { method: "POST", body: { refit: true } }); toast(`Checked ${r.batches} batches against ${r.baseline_batches} reference batches: ${r.anomalies} anomalies.`); await Promise.all([list(), overview()]); }));
if (cfg) { $("#search").value = param("batch") || ""; await load($("#stats"), overview); await load($("#list"), list); poll(async () => { await list(); await overview(); }, refreshMs(settings)); }
