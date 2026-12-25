import { api } from "../core/api.js";
import { bars, canvasIn } from "../core/charts.js";
import { colorOf, iconFor, toneOf } from "../core/icons.js";
import { initPage } from "../core/layout.js";
import { $, act, empty, fill, h, load, notice, num, options, param, pct, sig, table, tile, unit } from "../core/ui.js";
import { bar } from "../core/visuals.js";

const settings = await initPage(), cfg = settings?.config, target = $("#target");

async function overall() {
  $("#model").textContent = "";
  const d = await api("/api/explain/global", { query: { target: target.value, limit: 14 } }), t = cfg.targets[target.value], x = `Average effect on ${t.label.toLowerCase().replace("ph", "pH")}${unit(t.unit) && ` (${t.unit})`}`;
  $("#model").textContent = `${d.model.algorithm_label}, version ${d.model.version}, holdout R² ${num(d.model.metrics.test.r2, 3)}. ${d.model.demo ? "Trained on synthetic demo data." : ""}`;
  const color = colorOf(target.value);
  bars(canvasIn($("#features"), "tall", "Feature importance"), { labels: d.features.map((f) => f.label), series: [{ label: "Average effect", data: d.features.map((f) => f.importance), color }], xTitle: x });
  bars(canvasIn($("#by-sensor"), "tall", "Importance by sensor"), { labels: d.sensors.map((s) => s.label), series: [{ label: "Average effect", data: d.sensors.map((s) => s.importance), color }], xTitle: x });
}

async function across() {
  const d = await api("/api/explain/across-targets");
  if (!d.targets.length) return empty("Train the models to see which sensors matter.");
  return table([{ label: "Sensor", value: (s) => h("div", { class: "row nowrap" }, tile(iconFor(s.sensor), "small"), h("strong", {}, s.label)) }, ...d.targets.map((t) => ({ label: t.label, value: (s) => { const v = t.shares[s.sensor] || 0; return h("div", { class: "progress own", style: toneOf(t.target) }, bar(v), h("b", {}, pct(v))); } }))], d.sensors);
}

async function explain() {
  const id = $("#batch").value.trim(), box = $("#explain");
  if (!id) return empty("Choose a batch to see what drove its prediction.");
  const d = await api("/api/explain/batch", { query: { batch_id: id, target: target.value, phase: $("#phase").value, limit: 12 } }), t = cfg.targets[target.value];
  const rows = [...d.contributions, ...(Math.abs(d.other) > 0 ? [{ label: "All other features", contribution: d.other }] : [])], u = unit(t.unit), k = t.decimals + 1;
  const up = d.contributions.find((c) => c.contribution > 0), down = d.contributions.find((c) => c.contribution < 0);
  if (!box.querySelector("canvas")) fill(box, h("div", { id: "ex-text", class: "after" }), h("div", { id: "ex-chart", class: "after" }), h("div", { id: "ex-table", class: "after" }));
  fill($("#ex-text"), h("p", { class: "lead" }, `The model starts from ${num(d.base_value, k)}${u}, its average prediction, and ends at `, h("strong", {}, `${num(d.prediction, k)}${u}`), ` for batch ${d.batch_id} with readings up to ${d.phase}. `,
    up && `The strongest push up came from ${up.label} (+${sig(up.contribution, 3)}). `, down && `The strongest push down came from ${down.label} (${sig(down.contribution, 3)}).`), d.in_training && notice("warning", "This batch was part of the training data."));
  bars(canvasIn($("#ex-chart"), "tall", `Contributions to ${t.label} for ${id}`), { labels: rows.map((r) => r.label), data: rows.map((r) => r.contribution), diverging: true, names: ["Raises the prediction", "Lowers the prediction"], xTitle: `Contribution to ${t.label}${u && ` (${t.unit})`}`, format: (v) => (v > 0 ? "+" : "") + sig(v, 3) });
  fill($("#ex-table"), h("h3", {}, "Values behind the contributions"), table([{ label: "Feature", value: (r) => r.label }, { label: "Value in this batch", num: true, value: (r) => sig(r.value) }, { label: "Contribution", num: true, value: (r) => (r.contribution > 0 ? "+" : "") + sig(r.contribution, 3) }], d.contributions));
  return undefined;
}

if (cfg) {
  fill(target, options(Object.entries(cfg.targets).map(([k, t]) => [k, t.label]), param("target")));
  fill($("#phase"), options(cfg.phases.map((p) => [p.name, `End of ${p.name}`]), "", "All available"));
  const d = await api("/api/batches", { query: { page_size: 500 } }).catch(() => ({ items: [] }));
  fill($("#batches"), d.items.map((b) => h("option", { value: b.batch_id })));
  $("#batch").value = param("batch") || d.items[0]?.batch_id || "";
  const main = async () => { await load($("#features"), overall); if (!$("#features canvas")) fill($("#by-sensor"), empty("No model for this parameter yet.")); };
  const all = () => Promise.all([main(), load($("#explain"), explain)]);
  target.addEventListener("change", all);
  $("#pick").addEventListener("submit", (e) => { e.preventDefault(); act(e.submitter, () => load($("#explain"), explain)); });
  await Promise.all([all(), load($("#across"), across)]);
}
