import { ahead, api, openLevels } from "../core/api.js";
import { bars, canvasIn, COLORS, line, phaseMarks } from "../core/charts.js";
import { icon } from "../core/icons.js";
import { initPage } from "../core/layout.js";
import { embers, rise, say, word } from "../core/scene.js";
import { $, act, batchLink, count, day, dt, empty, fill, group, h, load, notice, num, options, pager, param, patch, poll, refreshMs, sig, table, tag, toast, unit } from "../core/ui.js";
import { bar, thermogram } from "../core/visuals.js";

const MAP = { acknowledged: false, page_size: 500 }; // the anomalies on the map
ahead("/api/anomalies/summary");
ahead("/api/anomalies", MAP);
const settings = await initPage(), cfg = settings?.config, state = { page: 1, open: null };
const val = (i) => $(`#${i}`).value;
const LEVELS = [["critical", "Critical", "Far outside the usual range or impossible values"], ["high", "High", "Clear deviation"], ["warning", "Warning", "Worth a look"]];
let found;

/** Sets filters of the list from elsewhere on the page and shows it. */
function filter(changes) {
  for (const [id, v] of Object.entries(changes)) $(`#${id}`).value = v;
  state.page = 1;
  load($("#list"), list);
  $("#log").scrollIntoView({ behavior: "smooth", block: "start" });
}

async function overview() {
  const s = await api("/api/anomalies/summary"), by = await openLevels(s), first = !$("#stats .rung"), lead = s.by_variable[0];
  say(!s.open ? "Nothing unusual is open." : [`${word(s.open)} ${s.open === 1 ? "anomaly is" : "anomalies are"} open. `, by.critical ? { text: `${word(by.critical)} ${by.critical === 1 ? "is" : "are"} critical.`, href: "#log", tone: "critical" } : "None is critical."]);
  $("#spread").textContent = s.open ? `They touch ${count(s.batches_affected, "batch", "batches")}. ${lead ? `${lead.label} stands out most often.` : ""}` : "New ones appear here as soon as a reading leaves its usual range.";
  patch($("#stats"), LEVELS.map(([key, name, about]) => h("button", { type: "button", class: `rung t-${key}`, "aria-pressed": String(val("severity") === key), onclick: () => filter({ severity: val("severity") === key ? "" : key, ack: "false" }) }, h("i", { class: "lamp" }), h("span", { class: "name" }, name), h("b", { "data-n": key }, group(by[key])), h("small", {}, about), bar(s.open ? by[key] / s.open : 0))));
  if (first) for (const [key] of LEVELS) rise($(`[data-n=${key}]`), by[key], (v) => group(Math.round(v)));
  if ($("#variable").options.length === 0) { fill($("#variable"), options(s.by_variable.map((x) => [x.key, x.label]), "", "All")); fill($("#method"), options(s.by_method.map((x) => [x.key, x.label]), "", "All")); fill($("#phase"), options(cfg.phases.map((p) => [p.name, p.name]), "", "All")); }
  for (const [id, key] of [["by-variable", "by_variable"], ["by-method", "by_method"]]) {
    if (s[key].length) bars(canvasIn($(`#${id}`), "", id.replace("-", " ")), { labels: s[key].map((x) => x.label), series: [{ label: "Anomalies", data: s[key].map((x) => x.count), color: "--accent" }], xTitle: "Number of anomalies", format: (v) => String(v) });
    else fill($(`#${id}`), empty("No anomalies recorded."));
  }
  await heatmap(s);
}

// --- when and where ---------------------------------------------------------------------------
const HOUR = 3600e3, DAY = 24 * HOUR, STEPS = [1, 2, 3, 6, 12, 24, 48, 72, 168, 336, 720, 2160].map((n) => n * HOUR), GLOW = { warning: 0.24, high: 0.6, critical: 0.96 }, ORDER = ["warning", "high", "critical"];
let mapped = null; // what the map shows, so that it is not drawn again while nothing changes
/** Variables from top to bottom, time from left to right, and in every field the newest open anomalies as heat. */
async function heatmap(s) {
  const root = $("#heat"), { items, total } = await api("/api/anomalies", { query: MAP }), now = JSON.stringify([s, items, innerWidth < 760]);
  if (now === mapped) return;
  mapped = now;
  if (!items.length) { fill(root, empty("No open anomalies. The map stays dark.")); return; }
  const at = (a) => new Date(a.timestamp).getTime(), times = items.map(at), lo = Math.min(...times), hi = Math.max(...times), wish = innerWidth < 760 ? 14 : 36, step = STEPS.find((x) => (hi - lo) / x <= wish - 1) || STEPS.at(-1);
  const start = step >= DAY ? new Date(lo).setHours(0, 0, 0, 0) : Math.floor(lo / step) * step, n = Math.floor((hi - start) / step) + 1, every = Math.ceil(n / (innerWidth < 760 ? 4 : 9));
  const name = (t) => (step >= DAY ? day(t) : `${day(t)}, ${dt(t, false)}`);
  const cols = Array.from({ length: n }, (_, i) => ({ from: start + i * step, mark: i % every ? "" : name(start + i * step) }));
  const rows = s.by_variable.map((v) => ({ ...v, items: items.filter((a) => a.variable === v.key) })).filter((v) => v.items.length).map((v) => ({ ...v, saying: `${v.label}: ${count(v.items.length, "open anomaly", "open anomalies")}` }));
  const cells = rows.map((r) => { const c = cols.map(() => []); for (const a of r.items) c[Math.min(n - 1, Math.floor((at(a) - start) / step))].push(a); return c; });
  const worst = (list) => list.reduce((a, b) => (ORDER.indexOf(b.severity) > ORDER.indexOf(a.severity) ? b : a));
  patch(root, thermogram(rows, cols, (i, k) => {
    const list = cells[i][k], top = list.length && worst(list);
    return { n: list.length, hot: top ? GLOW[top.severity] : 0, title: top ? `${rows[i].label}, ${step > DAY ? "from " : ""}${name(cols[k].from)}: ${count(list.length, "anomaly", "anomalies")}, the worst is ${{ warning: "a warning", high: "high", critical: "critical" }[top.severity]}` : null };
  }, (r, c) => (c ? chart(worst(cells[rows.indexOf(r)][cols.indexOf(c)]), true) : filter({ variable: r.key, ack: "false" }))), total > items.length && h("p", { class: "hint after" }, `The map shows the newest ${items.length} of ${group(total)} open anomalies.`));
}

// --- the list --------------------------------------------------------------------------------------
async function list() {
  found = await api("/api/anomalies", { query: { search: val("search").trim(), severity: val("severity"), variable: val("variable"), method: val("method"), phase: val("phase"), acknowledged: val("ack"), page: state.page, page_size: 12 } });
  draw(found);
}
const settle = (a) => h("button", { type: "button", class: "small", onclick: (e) => act(e.target, async () => { const now = await api(`/api/anomalies/${a.id}`, { method: "PATCH", body: { acknowledged: !a.acknowledged } }); toast(now.acknowledged ?? !a.acknowledged ? "Anomaly acknowledged." : "Anomaly reopened."); setTimeout(() => { list(); overview(); if (state.open === a.id) facts({ ...a, acknowledged: !a.acknowledged }); }); }) }, icon(a.acknowledged ? "rotate-ccw" : "check"), a.acknowledged ? "Reopen" : "Acknowledge");

function draw(d) {
  patch($("#list"), table([
    { label: "Severity", value: (a) => tag(a.severity) }, { label: "Batch", value: (a) => batchLink(a.batch_id) }, { label: "Time", value: (a) => [dt(a.timestamp), h("div", { class: "hint" }, a.phase)], cls: "nowrap" }, { label: "Variable", value: (a) => [h("strong", {}, a.label), h("div", { class: "hint" }, a.method_label)] },
    { label: "Detected", num: true, value: (a) => sig(a.value) + unit(a.unit) }, { label: "Baseline", num: true, value: (a) => (a.baseline == null ? "–" : sig(a.baseline) + unit(a.unit)) }, { label: "Explanation", value: (a) => a.explanation, cls: "wide" }, { label: "", value: settle },
  ], d.items, { onRow: (a) => chart(a, true), selected: (a) => a.id === state.open, empty: "No anomaly matches these filters.", cls: "fit-l" }), pager(d, (p) => { state.page = p; load($("#list"), list); }));
}

// --- one anomaly in detail ----------------------------------------------------------------------------
const facts = (a, note) => patch($("#why"), h("p", { class: "row" }, tag(a.severity), h("span", { class: "hint" }, a.method_label)), h("p", { class: "after" }, a.explanation), note,
  h("dl", { class: "facts" }, [["Detected", sig(a.value) + unit(a.unit)], ["Usual at this moment", a.baseline == null ? "–" : `${sig(a.baseline)}${unit(a.unit)}${a.baseline_low != null ? ` (${sig(a.baseline_low)} to ${sig(a.baseline_high)})` : ""}`], ["Batch", batchLink(a.batch_id)], ["Time", `${dt(a.timestamp)}, ${a.phase}`]].map(([k, v]) => h("div", {}, h("dt", {}, k), h("dd", {}, v)))), h("p", { class: "gap-small" }, settle(a)));

async function chart(a, show = false) {
  state.open = a.id;
  const k = a.variable === "phase_duration" ? Object.keys(cfg.sensors)[0] : a.variable, s = cfg.sensors[k], card = $("#chart-card");
  card.hidden = false;
  $("#chart-title").textContent = `${a.label} of batch ${a.batch_id}`;
  if (show) card.scrollIntoView({ behavior: "smooth", block: "start" });
  if (found) draw(found); // marks the chosen row
  if (!s) { fill($("#chart"), notice("", "This sensor is no longer configured.")); facts(a); return; }
  await load($("#chart"), async () => {
    const d = await api("/api/anomalies/control-chart", { query: { batch_id: a.batch_id, sensor: k } });
    if (state.open !== a.id) return;
    const points = d.anomalies.filter((x) => x.method !== "phase_deviation"); // a phase average has no single reading to mark
    const marks = d.ts.map((t, i) => (points.some((x) => x.timestamp === t) ? d.value[i] : null)), color = COLORS[k] || "--s1";
    line(canvasIn($("#chart"), "tall", `${s.label} control chart`), { labels: d.elapsed, numeric: true, xTitle: "Minutes since start", yTitle: s.label + (unit(s.unit) && ` (${s.unit})`), phases: phaseMarks(d.elapsed, d.phase), xLabel: (v) => `${num(v, 0)} min`, series: [
      ...(d.center ? [{ label: "_high", column: "Usual range, high", data: d.high, width: 0 }, { label: "Usual range", column: "Usual range, low", data: d.low, width: 0, fill: "-1", band: color }, { label: "Expected", data: d.center, color: "--ink-2", width: 1.2, dash: [6, 4] }] : []),
      { label: "Measured", data: d.value, color, width: 3, order: -1 }, { label: "Anomaly", data: marks, color: "--critical", only: true, points: 9, shape: "triangle", order: -2 }] });
    facts(a, !d.center && h("div", { class: "after" }, notice("", `Control limits need at least ${cfg.anomaly.min_batches} completed batches. Until then only impossible values are reported.`)));
  });
}

let timer;
const search = () => { clearTimeout(timer); timer = setTimeout(() => { state.page = 1; load($("#list"), list); }, 250); };
$("#filters").addEventListener("input", search);
$("#filters").addEventListener("reset", search);
$("#filters").addEventListener("submit", (e) => e.preventDefault());
$("#detect").addEventListener("click", (e) => act(e.target, async () => { const r = await api("/api/anomalies/detect", { method: "POST", body: { refit: true } }); toast(`Checked ${r.batches} batches against ${r.baseline_batches} reference batches: ${r.anomalies} anomalies.`); await Promise.all([list(), overview()]); }));
if (cfg) {
  embers($(".scene"), { x: 34, y: 30, w: 26, h: 40, n: 18, dx: 220, dy: -260 });
  $("#search").value = param("batch") || "";
  const above = load($("#heat"), overview);
  await load($("#list"), list);
  const worst = found && [...found.items].sort((a, b) => ORDER.indexOf(b.severity) - ORDER.indexOf(a.severity))[0];
  await Promise.all([above, worst && chart(worst)]);
  poll(async () => { await list(); await overview(); }, refreshMs(settings));
}
