import { api, batchPath } from "../core/api.js";
import { canvasIn, line, phaseMarks } from "../core/charts.js";
import { iconFor, toneOf } from "../core/icons.js";
import { initPage } from "../core/layout.js";
import { $, anomalyLink, doubt, dt, empty, fill, h, load, longId, notice, num, options, param, pct, sig, span, table, tag, tile, unit, worst } from "../core/ui.js";
import { phaseBar } from "../core/visuals.js";

const settings = await initPage(), cfg = settings?.config;
const batch = $("#batch"), other = $("#other"), sensor = $("#sensor"), rest = $("main > .grid"); // rest: all that follows the summary

async function show() {
  const id = batch.value.trim(), cmp = other.value.trim();
  rest.hidden = !id;
  fill($("#results"));
  if (!id) return fill($("#summary"), empty("Choose a batch to analyse."));
  history.replaceState(null, "", `?batch=${encodeURIComponent(id)}`);
  let b;
  await load($("#summary"), async () => { b = await api(batchPath(id)); return summary(b); });
  rest.hidden = !b;
  if (!b) return undefined;
  return Promise.all([load($("#curve"), () => curves(id, cmp)), load($("#byphase"), () => byPhase(b))]);
}

/** A lab result on its limits, drawn like a prediction without a range. */
const result = (q) => h("div", { class: "panel", style: toneOf(q.target) }, h("div", { class: "row nowrap" }, tile(iconFor(q.target, "target"), "own"), h("div", { class: "grow" }, h("div", { class: "hint" }, q.label), h("div", { class: "big" }, num(q.value, q.decimals) + unit(q.unit))), tag(q.status)),
  h("p", { class: "hint after" }, `Lab result, limits ${q.lsl ?? "–"} to ${q.usl ?? "–"}`));

function summary(b) {
  fill($("#phases"), table([
    { label: "Phase", value: (p) => h("strong", {}, p.name) }, { label: "Start", value: (p) => dt(p.start_time), cls: "nowrap" }, { label: "Duration", num: true, value: (p) => `${num((new Date(p.end_time) - new Date(p.start_time)) / 60000, 0)} min` }, { label: "Readings", num: true, value: (p) => p.n_readings },
    ...Object.entries(cfg.sensors).map(([k, s]) => ({ label: s.label, num: true, value: (p) => (p.stats[k]?.mean == null ? "–" : h("span", { title: `min ${sig(p.stats[k].min)}, max ${sig(p.stats[k].max)}, std ${sig(p.stats[k].std)}` }, sig(p.stats[k].mean))) })),
  ], b.phases, { empty: "No readings stored for this batch.", cls: "fit-l" }));
  fill($("#results"), b.quality.length ? b.quality.map(result) : null);
  const facts = [["Started", dt(b.start_time)], ["Last reading", dt(b.end_time)], b.start_time && ["Duration", span((new Date(b.end_time) - new Date(b.start_time)) / 60000)], ["Readings", b.n_readings.toLocaleString("en-US")], ["Anomalies", anomalyLink(b.batch_id, b.open_anomalies)], !b.quality.length && ["Lab results", "None yet"]].filter(Boolean);
  return [h("div", {}, h("h2", { class: longId(b.batch_id) }, b.batch_id), h("p", {}, [b.product || "No product given", b.line && `line ${b.line}`].filter(Boolean).join(", "))), h("div", { id: "progress" }, h("div", { class: "total" }, h("b", {}, `${pct(b.progress)} complete`)), phaseBar(b.planned_phases, b.current_phase, b.progress)),
    h("div", { class: "row tight" }, tag(b.status), b.quality.length ? tag(worst(b.quality)) : null), h("dl", { class: "facts" }, facts.map(([k, v]) => h("div", {}, h("dt", {}, k), h("dd", {}, v))))];
}

async function curves(id, cmp) {
  const k = sensor.value, s = cfg.sensors[k], cleaned = $("#cleaned").checked;
  const [a, b] = await Promise.all([api(batchPath(id, "/readings"), { query: { rolling: k, cleaned } }), cmp ? api(batchPath(cmp, "/readings"), { query: { cleaned } }) : null]);
  if (!a.sensors[k]) { fill($("#std")); fill($("#rate")); return empty(`${s.label} has no readings in this batch.`); }
  const y = s.label + (unit(s.unit) && ` (${s.unit})`), opt = { labels: a.elapsed, numeric: true, xTitle: "Minutes since start", phases: phaseMarks(a.elapsed, a.phase), xLabel: (v) => `${num(v, 0)} min` };
  const at = b && new Map(b.elapsed.map((e, i) => [Math.round(e), b.sensors[k]?.[i]]));
  line(canvasIn($("#curve"), "tall", `${s.label} of ${id}`), { ...opt, yTitle: y, series: [{ label: id, data: a.sensors[k], width: 2.5, order: -2 }, ...(at ? [{ label: cmp, data: a.elapsed.map((e) => at.get(Math.round(e)) ?? null), color: "--s2", spanGaps: true, order: -1 }] : [{ label: "Rolling average", data: a.rolling.mean, color: "--s2", width: 1.5 }]),
    { label: "_high", column: "Rolling maximum", data: a.rolling.max, color: "--axis", width: 1 }, { label: "Rolling range", column: "Rolling minimum", data: a.rolling.min, color: "--axis", width: 1, fill: "-1", band: "--s1" }] });
  line(canvasIn($("#std"), "short", "Rolling standard deviation"), { ...opt, y: { min: 0 }, yTitle: `Std dev${unit(s.unit) && ` (${s.unit})`}`, series: [{ label: "Standard deviation", data: a.rolling.std, color: "--s7", area: true }] });
  line(canvasIn($("#rate"), "short", "Rate of change"), { ...opt, yTitle: `${s.unit || "units"} per hour`, series: [{ label: "Rate of change", data: a.rolling.rate, color: "--s3" }] });
}

async function byPhase(b) {
  const rows = await Promise.all(b.phases.map((p) => api("/api/predictions/run", { method: "POST", body: { batch_id: b.batch_id, phase: p.name, store: false } }).catch((e) => ({ error: e.message, phase: p.name }))));
  if (!rows.length) return empty("No readings stored for this batch.");
  const good = rows.filter((r) => !r.error);
  if (!good.length) return notice("", rows[0].error);
  const lab = Object.fromEntries(b.quality.map((q) => [q.target, q])), first = good[0].predictions;
  return [doubt(b), first.some((p) => p.in_training) && notice("warning", "This batch was used to train the models, so these predictions look better than they would for a new batch. Use Actual vs Predicted to judge accuracy."),
    table([{ label: "Readings up to the end of", value: (r) => (r.phase === "Lab result" ? h("strong", {}, r.phase) : r.phase) }, ...first.map((p) => ({ label: p.label, num: true, value: (r) => { const x = r.predictions?.find((q) => q.target === p.target); return !x ? "–" : x.lab ? h("strong", {}, num(x.value, x.decimals)) : [h("span", {}, num(x.value, x.decimals)), h("span", { class: "hint" }, ` (${num(x.lower, x.decimals)} to ${num(x.upper, x.decimals)})`)]; } }))],
      [...good, ...(b.quality.length ? [{ phase: "Lab result", predictions: Object.values(lab).map((q) => ({ target: q.target, value: q.value, decimals: q.decimals, lab: true })) }] : [])], { cls: "fit-m" })];
}

if (cfg) {
  fill(sensor, options(Object.entries(cfg.sensors).map(([k, s]) => [k, s.label])));
  const d = await api("/api/batches", { query: { page_size: 500 } }).catch(() => ({ items: [] }));
  fill($("#batches"), d.items.map((b) => h("option", { value: b.batch_id })));
  batch.value = param("batch") || d.items.find((b) => b.status === "completed")?.batch_id || "";
  $("#pick").addEventListener("submit", (e) => { e.preventDefault(); show(); });
  for (const el of [sensor, $("#cleaned")]) el.addEventListener("change", show);
  await show();
}
