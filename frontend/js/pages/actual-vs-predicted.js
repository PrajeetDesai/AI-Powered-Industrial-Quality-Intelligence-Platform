import { api } from "../core/api.js";
import { bars, canvasIn, line, scatter } from "../core/charts.js";
import { initPage } from "../core/layout.js";
import { $, batchLink, count, dt, empty, fill, load, notice, num, options, param, pct, stat, table, tag, unit } from "../core/ui.js";
import { bar } from "../core/visuals.js";

const settings = await initPage(), cfg = settings?.config;
const target = $("#target"), source = $("#source"), stage = $("#stage"), model = $("#model");

async function models() {
  const list = await api("/api/models", { query: { target: target.value, latest: true } });
  fill(model, options(list.map((m) => [m.id, `${m.algorithm_label} v${m.version}${m.active ? " (in use)" : ""}`]), list.find((m) => m.active)?.id));
}

async function show() {
  const boxes = ["scatter", "series", "errors", "table"].map((i) => $(`#${i}`));
  let d;
  try { d = await api("/api/analysis/actual-vs-predicted", { query: { target: target.value, source: source.value, stage: stage.value, model_id: source.value === "holdout" ? model.value : "" } }); }
  catch (e) { fill($("#metrics")); fill($("#note"), notice("", e.message, " Train the models first on the Model Performance page.")); boxes.forEach((b) => fill(b, empty("No data yet."))); return; }
  const m = d.metrics, k = d.decimals + 1, u = unit(d.unit), pts = d.points;
  model.disabled = source.value === "live";
  fill($("#metrics"), stat("Mean absolute error (MAE)", num(m.mae, k), "Typical size of the error", { small: u, icon: "ruler" }), stat("RMSE", num(m.rmse, k), "Weights large errors more", { small: u, icon: "activity", tone: "info" }),
    stat("R²", num(m.r2, 3), "1 is perfect, 0 is no better than the average", { icon: "target", tone: "violet", extra: m.r2 != null && bar(m.r2) }),
    stat("Inside the interval", pct(m.coverage), `${count(m.n, "comparison")}${d.model && source.value === "holdout" ? `, ${pct(d.model.info.interval_coverage)} intended` : ""}`, { icon: "shield-check", tone: "good", extra: m.coverage != null && bar(m.coverage) }));
  fill($("#note"), d.demo ? notice("warning", "Demo data: these errors describe synthetic batches, not your process.") : null, d.model?.info.warning && source.value === "holdout" ? notice("critical", d.model.info.warning) : null);
  if (!pts.length) { boxes.forEach((b) => fill(b, empty(source.value === "live" ? "No finished batch has a stored live prediction yet. This fills up as running batches get their lab results." : "No points for this selection."))); return; }
  const y = d.label + (u && ` (${d.unit})`), names = pts.map((p) => (stage.value === "all" ? `${p.batch_id}, ${pct(p.progress)}` : p.batch_id));
  scatter(canvasIn($("#scatter"), "tall", "Actual against predicted values"), { points: pts.map((p, i) => ({ x: p.actual, y: p.predicted, name: names[i] })), xTitle: `Actual ${y}`, yTitle: `Predicted ${y}`, decimals: d.decimals });
  line(canvasIn($("#series"), "tall", "Actual and predicted values per batch"), { labels: names, xTitle: "Batch", yTitle: y, decimals: d.decimals, series: [
    { label: "_high", column: "Interval high", data: pts.map((p) => p.upper), width: 0 }, { label: "Prediction interval", column: "Interval low", data: pts.map((p) => p.lower), width: 0, fill: "-1" },
    { label: "Actual", data: pts.map((p) => p.actual), points: 3, order: -1 }, { label: "Predicted", data: pts.map((p) => p.predicted), color: "--s2", points: 3, shape: "rectRot", order: -2 }] });
  bars(canvasIn($("#errors"), "", "Prediction error per batch"), { horizontal: false, diverging: true, names: ["Predicted too high", "Predicted too low"], labels: names, data: pts.map((p) => p.error), xTitle: "Batch", yTitle: `Error${u && ` (${d.unit})`}` });
  fill($("#table"), table([{ label: "Batch", value: (p) => batchLink(p.batch_id), cls: "nowrap" }, { label: "Started", value: (p) => dt(p.start_time), cls: "nowrap" }, { label: "Predicted in phase", value: (p) => p.phase }, { label: "Actual", num: true, value: (p) => num(p.actual, d.decimals) },
    { label: "Predicted", num: true, value: (p) => num(p.predicted, d.decimals) }, { label: "Error", num: true, value: (p) => (p.error > 0 ? "+" : "") + num(p.error, k) }, { label: "Interval", num: true, value: (p) => `${num(p.lower, d.decimals)} to ${num(p.upper, d.decimals)}` },
    { label: "Inside interval", value: (p) => tag(p.inside ? "good" : "critical", p.inside ? "Yes" : "No") }], [...pts].sort((a, b) => Math.abs(b.error) - Math.abs(a.error)).slice(0, 60), { cls: "scroll fit-m" }));
}

if (cfg) {
  fill(target, options(Object.entries(cfg.targets).map(([k, t]) => [k, t.label]), param("target")));
  fill(stage, options([["complete", "At the end of the batch"], ["all", "At any time"], ...cfg.phases.map((p) => [p.name, `During ${p.name}`])]));
  target.addEventListener("change", async () => { await models(); load($("#table"), show); });
  for (const el of [source, stage, model]) el.addEventListener("change", () => load($("#table"), show));
  await models().catch(() => {});
  await load($("#table"), show);
}
