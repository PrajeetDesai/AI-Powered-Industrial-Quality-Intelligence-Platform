import { ahead, api, batchPath } from "../core/api.js";
import { canvasIn, COLORS, line, phaseMarks } from "../core/charts.js";
import { toneOf } from "../core/icons.js";
import { initPage } from "../core/layout.js";
import { photo, stagePhoto } from "../core/photos.js";
import { say } from "../core/scene.js";
import { $, anomalyLink, doubt, dt, empty, fill, group, h, load, longId, notice, num, options, param, patch, pct, pills, sig, span, table, tag, unit, worst } from "../core/ui.js";
import { hottest, phaseBar, range, stripes } from "../core/visuals.js";

ahead("/api/batches", { page_size: 500 });
if (param("batch")) ahead(batchPath(param("batch")));
const settings = await initPage(), cfg = settings?.config;
const batch = $("#batch"), other = $("#other"), sensor = $("#sensor"), rest = $("#rest"); // rest: all that follows the summary
let all = []; // all batches from the oldest to the newest

/** The batches as stripes of heat, like a core sample of the production. */
function core() {
  const warm = (b) => (b.quality.length ? hottest(b.quality) : b.predictions.length ? hottest(b.predictions) : null), state = (b) => (b.quality.length ? { in_spec: "in spec", at_risk: "close to a limit", out_of_spec: "out of spec" }[worst(b.quality)] || "no limits set" : b.predictions.length ? "forecast" : "no result yet");
  $("#core").hidden = all.length < 2;
  patch($("#stripes"), stripes(all.map((b) => ({ id: b.batch_id, warm: warm(b), title: `${b.batch_id}, ${dt(b.start_time)}: ${state(b)}` })), batch.value.trim(), (id) => { batch.value = id; show(); }));
}

function headline(b) {
  const bad = b.quality.filter((q) => q.status === "out_of_spec"), how = b.quality.length ? worst(b.quality) : null;
  say(`${b.batch_id} `, b.status === "running" ? { text: "is still running.", href: `/pages/live-prediction.html?batch=${encodeURIComponent(b.batch_id)}` } : !how ? "waits for its lab results." : how === "out_of_spec" ? { text: bad.length === 1 ? `missed the limits for ${bad[0].label}.` : "missed several limits.", href: "#summary", tone: "critical" } : { text: "came out in spec.", href: "#summary", tone: "good" });
}

const readings = (id) => [batchPath(id, "/readings"), { rolling: sensor.value, cleaned: $("#cleaned").checked }], forecasts = (id) => ["/api/predictions/course", { batch_id: id, by: "phase" }];

async function show() {
  const id = batch.value.trim(), cmp = other.value.trim();
  rest.hidden = !id;
  if (!id) { say("Every batch leaves a trace."); return fill($("#summary"), empty("Choose a batch to analyse.")); }
  history.replaceState(null, "", `?batch=${encodeURIComponent(id)}`);
  core();
  ahead(...readings(id));
  ahead(...forecasts(id));
  let b;
  await load($("#summary"), async () => { b = await api(batchPath(id)); headline(b); return summary(b); });
  rest.hidden = !b;
  if (!b) { say("This batch was not found."); return undefined; }
  return Promise.all([load($("#curve"), () => curves(id, cmp)), load($("#byphase"), () => byPhase(b))]);
}

/** A value on its limits: the lab result, or the forecast as long as there is none. */
const result = (q) => h("div", { class: "end", style: toneOf(q.target) }, h("span", {}, q.label), h("b", {}, num(q.value, q.decimals) + unit(q.unit)), tag(q.status), range(q), h("p", { class: "hint" }, q.lower != null ? `Likely ${num(q.lower, q.decimals)} to ${num(q.upper, q.decimals)}` : `Limits ${q.lsl ?? "–"} to ${q.usl ?? "–"}`));

function summary(b) {
  fill($("#phases"), table([
    { label: "Phase", value: (p) => h("div", { class: "stage" }, h("img", { src: photo(stagePhoto(p.name, b.phases.indexOf(p), b.phases.length), "-s"), alt: "", loading: "lazy" }), h("strong", {}, p.name)) }, { label: "Start", value: (p) => dt(p.start_time) }, { label: "Duration", num: true, value: (p) => `${num((new Date(p.end_time) - new Date(p.start_time)) / 60000, 0)} min` }, { label: "Readings", num: true, value: (p) => p.n_readings },
    ...Object.entries(cfg.sensors).map(([k, s]) => ({ label: s.label, num: true, value: (p) => (p.stats[k]?.mean == null ? "–" : h("span", { title: `min ${sig(p.stats[k].min)}, max ${sig(p.stats[k].max)}, std ${sig(p.stats[k].std)}` }, sig(p.stats[k].mean))) })),
  ], b.phases, { empty: "No readings stored for this batch.", cls: "fit-l" }));
  const facts = [["Started", dt(b.start_time)], ["Last reading", dt(b.end_time)], b.start_time && ["Duration", span((new Date(b.end_time) - new Date(b.start_time)) / 60000)], ["Readings", group(b.n_readings)], ["Anomalies", anomalyLink(b.batch_id, b.open_anomalies)]].filter(Boolean);
  const lab = b.quality.length > 0, shown = lab ? b.quality : b.predictions || [];
  return [h("header", { class: "lead" }, h("h2", { class: longId(b.batch_id) }, b.batch_id), h("p", {}, [b.product || "No product given", b.line && `line ${b.line}`].filter(Boolean).join(", ")), h("div", { class: "row more-tags" }, tag(b.status), lab ? tag(worst(b.quality)) : null), h("dl", { class: "facts" }, facts.map(([k, v]) => h("div", {}, h("dt", {}, k), h("dd", {}, v))))),
    h("div", {}, h("h3", {}, lab ? "Lab results" : shown.length ? "Forecast so far" : "No lab results yet"), h("div", { class: "ends large", id: "results" }, shown.map(result)), h("h3", { class: "gap-top" }, `${pct(b.progress)} complete`), h("div", { id: "progress" }, phaseBar(b.planned_phases, b.current_phase, b.progress)))];
}

async function curves(id, cmp) {
  const k = sensor.value, s = cfg.sensors[k], cleaned = $("#cleaned").checked, color = COLORS[k] || "--s1", [path, query] = readings(id);
  const [a, b] = await Promise.all([api(path, { query }), cmp ? api(batchPath(cmp, "/readings"), { query: { cleaned } }) : null]);
  if (!a.sensors[k]) { fill($("#std")); fill($("#rate")); return empty(`${s.label} has no readings in this batch.`); }
  const y = s.label + (unit(s.unit) && ` (${s.unit})`), opt = { labels: a.elapsed, numeric: true, xTitle: "Minutes since start", phases: phaseMarks(a.elapsed, a.phase), xLabel: (v) => `${num(v, 0)} min` };
  const at = b && new Map(b.elapsed.map((e, i) => [Math.round(e), b.sensors[k]?.[i]]));
  line(canvasIn($("#curve"), "tall", `${s.label} of ${id}`), { ...opt, yTitle: y, series: [{ label: id, data: a.sensors[k], color, width: 3.2, order: -2 }, ...(at ? [{ label: cmp, data: a.elapsed.map((e) => at.get(Math.round(e)) ?? null), color: "--ink", width: 2.2, spanGaps: true, order: -1 }] : [{ label: "Rolling average", data: a.rolling.mean, color: "--ink-2", width: 1.5, dash: [6, 4] }]),
    { label: "_high", column: "Rolling maximum", data: a.rolling.max, color: "--axis", width: 1 }, { label: "Rolling range", column: "Rolling minimum", data: a.rolling.min, color: "--axis", width: 1, fill: "-1", band: color }] });
  line(canvasIn($("#std"), "short", "Rolling standard deviation"), { ...opt, y: { min: 0 }, yTitle: `Std dev${unit(s.unit) && ` (${s.unit})`}`, series: [{ label: "Standard deviation", data: a.rolling.std, color, area: true }] });
  line(canvasIn($("#rate"), "short", "Rate of change"), { ...opt, yTitle: `${s.unit || "units"} per hour`, series: [{ label: "Rate of change", data: a.rolling.rate, color }] });
  return undefined;
}

async function byPhase(b) {
  const [path, query] = forecasts(b.batch_id), rows = (await api(path, { query })).points;
  if (!rows.length) return empty("No readings stored for this batch.");
  const good = rows.filter((r) => !r.error);
  if (!good.length) return notice("", rows[0].error);
  const lab = b.quality.map((q) => ({ ...q, lab: true })), first = good[0].predictions;
  const cell = (x) => h("div", { class: "guess", style: toneOf(x.target) }, h("b", {}, num(x.value, x.decimals) + unit(x.unit)), h("span", { class: "hint" }, x.lab ? "measured" : `${num(x.lower, x.decimals)} to ${num(x.upper, x.decimals)}`), range(x));
  return [doubt(b), first.some((p) => p.in_training) && notice("warning", "This batch was used to train the models, so these predictions look better than they would for a new batch. Use Actual vs Predicted to judge accuracy."),
    table([{ label: "Readings up to the end of", value: (r) => h("strong", {}, r.phase) }, ...first.map((p) => ({ label: p.label, value: (r) => { const x = r.predictions?.find((q) => q.target === p.target); return x ? cell(x) : "–"; } }))],
      [...good, ...(lab.length ? [{ phase: "Lab result", predictions: lab }] : [])], { cls: "fit-m closing" })];
}

if (cfg) {
  fill(sensor, options(Object.entries(cfg.sensors).map(([k, s]) => [k, s.label])));
  pills(sensor, "Sensor", (k) => ({ "--tone": `var(${COLORS[k] || "--s1"})` }));
  const d = await api("/api/batches", { query: { page_size: 500 } }).catch(() => ({ items: [] }));
  all = [...d.items].sort((a, b) => new Date(a.start_time || 0) - new Date(b.start_time || 0));
  fill($("#batches"), d.items.map((b) => h("option", { value: b.batch_id })));
  batch.value = param("batch") || d.items.find((b) => b.status === "completed")?.batch_id || "";
  $("#pick").addEventListener("submit", (e) => { e.preventDefault(); show(); });
  const again = () => batch.value.trim() && load($("#curve"), () => curves(batch.value.trim(), other.value.trim()));
  for (const el of [sensor, $("#cleaned")]) el.addEventListener("change", again);
  await show();
}
