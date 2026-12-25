import { ahead, api } from "../core/api.js";
import { bars, canvasIn } from "../core/charts.js";
import { colorOf, toneOf } from "../core/icons.js";
import { initPage } from "../core/layout.js";
import { say } from "../core/scene.js";
import { $, act, empty, fill, h, load, longId, low, notice, num, options, param, pct, pills, sig, table, unit } from "../core/ui.js";
import { bar, pushes, rivers } from "../core/visuals.js";

const ALL = { page_size: 500, brief: true };
ahead("/api/explain/across-targets");
ahead("/api/batches", ALL);
const settings = await initPage(), cfg = settings?.config, target = $("#target");
let shares = null; // how much every sensor counts for every parameter

const headline = () => {
  const t = shares?.targets.find((x) => x.target === target.value), first = t && [...shares.sensors].sort((a, b) => (t.shares[b.sensor] || 0) - (t.shares[a.sensor] || 0))[0];
  say(first ? [{ text: first.label, href: "#features", tone: colorOf(target.value).slice(2) }, ` shapes the ${low(t.label)} forecast most.`] : "What drives a forecast?");
};

async function overall() {
  $("#model").textContent = "";
  headline();
  const d = await api("/api/explain/global", { query: { target: target.value, limit: 14 } }), t = cfg.targets[target.value], x = `Average effect on ${low(t.label)}${unit(t.unit) && ` (${t.unit})`}`;
  $("#model").textContent = `${d.model.algorithm_label}, version ${d.model.version}, holdout R² ${num(d.model.metrics.test.r2, 3)}. ${d.model.demo ? "Trained on synthetic demo data." : ""}`;
  const color = colorOf(target.value);
  bars(canvasIn($("#features"), "tall", "Feature importance"), { labels: d.features.map((f) => f.label), series: [{ label: "Average effect", data: d.features.map((f) => f.importance), color }], xTitle: x });
  bars(canvasIn($("#by-sensor"), "", "Importance by sensor"), { labels: d.sensors.map((s) => s.label), series: [{ label: "Average effect", data: d.sensors.map((s) => s.importance), color }], xTitle: x });
}

/** Streams from the sensors to the parameters. Phones get the same numbers as a table. */
async function across() {
  const d = shares = await api("/api/explain/across-targets");
  headline();
  if (!d.targets.length) return empty("Train the models to see which sensors matter.");
  const top = (t) => d.sensors.reduce((a, s) => ((t.shares[s.sensor] || 0) > (t.shares[a.sensor] || 0) ? s : a));
  const flows = d.sensors.flatMap((s, a) => d.targets.map((t, b) => ({ a, b, v: t.shares[s.sensor] || 0, color: colorOf(t.target), title: `${s.label}: ${pct(t.shares[s.sensor] || 0)} of the ${low(t.label)} forecast` })));
  return [rivers(d.sensors.map((s) => ({ label: s.label })), d.targets.map((t) => ({ label: t.label, color: colorOf(t.target), note: `most from ${low(top(t).label)}` })), flows, "Share of every sensor in the forecasts"),
    h("details", { class: "data", open: innerWidth < 760 }, h("summary", {}, "Show data"), table([{ label: "Sensor", value: (s) => h("strong", {}, s.label) }, ...d.targets.map((t) => ({ label: t.label, value: (s) => { const v = t.shares[s.sensor] || 0; return h("div", { class: "progress", style: toneOf(t.target) }, bar(v), h("b", {}, pct(v))); } }))], d.sensors))];
}

async function explain() {
  const id = $("#batch").value.trim(), box = $("#explain");
  $("#batch").className = longId(id) || "";
  if (!id) return empty("Choose a batch to see what drove its prediction.");
  const d = await api("/api/explain/batch", { query: { batch_id: id, target: target.value, phase: $("#phase").value, limit: 12 } }), t = cfg.targets[target.value];
  const rows = [...d.contributions, ...(Math.abs(d.other) > 0 ? [{ label: "All other features", contribution: d.other }] : [])], u = unit(t.unit), k = t.decimals + 1, signed = (v) => (v > 0 ? "+" : "") + sig(v, 3);
  const up = d.contributions.find((c) => c.contribution > 0), down = d.contributions.find((c) => c.contribution < 0);
  if (!$("#ex-text")) fill(box, h("div", { id: "ex-text" }), h("div", { id: "ex-chart", class: "gap-top" }), h("div", { id: "ex-table" }));
  fill($("#ex-text"), h("p", { class: "story" }, `The model starts from ${num(d.base_value, k)}${u}, its average prediction, and ends at `, h("strong", {}, `${num(d.prediction, k)}${u}`), ` for batch ${d.batch_id} with readings up to ${d.phase}. `,
    up && `The strongest push up came from ${up.label} (+${sig(up.contribution, 3)}). `, down && `The strongest push down came from ${down.label} (${sig(down.contribution, 3)}).`), d.in_training && h("div", { class: "after" }, notice("warning", "This batch was part of the training data.")));
  fill($("#ex-chart"), pushes(d.base_value, rows.map((r) => ({ label: r.label, note: r.value == null ? "" : sig(r.value), v: r.contribution, text: signed(r.contribution) })), d.prediction, { from: "Average prediction", to: `Prediction for ${d.batch_id}`, show: (v) => num(v, k) + u, name: `Contributions to ${t.label} for ${id}` }));
  fill($("#ex-table"), h("details", { class: "data" }, h("summary", {}, "Show data"), table([{ label: "Feature", value: (r) => r.label }, { label: "Value in this batch", num: true, value: (r) => sig(r.value) }, { label: "Contribution", num: true, value: (r) => signed(r.contribution) }], d.contributions, { stack: false })));
  return undefined;
}

if (cfg) {
  fill(target, options(Object.entries(cfg.targets).map(([k, t]) => [k, t.label]), param("target")));
  fill($("#phase"), options(cfg.phases.map((p) => [p.name, `the end of ${p.name}`]), "", "its last reading"));
  pills(target, "Quality parameter", toneOf);
  const main = async () => { await load($("#features"), overall); if (!$("#features canvas")) fill($("#by-sensor"), empty("No model for this parameter yet.")); };
  const all = () => Promise.all([main(), load($("#explain"), explain)]);
  target.addEventListener("change", all);
  $("#pick").addEventListener("submit", (e) => { e.preventDefault(); act(e.submitter, () => load($("#explain"), explain)); });
  const above = Promise.all([main(), load($("#across"), across)]), d = await api("/api/batches", { query: ALL }).catch(() => ({ items: [] }));
  fill($("#batches"), d.items.map((b) => h("option", { value: b.batch_id })));
  $("#batch").value ||= param("batch") || d.items[0]?.batch_id || "";
  await Promise.all([above, load($("#explain"), explain)]);
}
