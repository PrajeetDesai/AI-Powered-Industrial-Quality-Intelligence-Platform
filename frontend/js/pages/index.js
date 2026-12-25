import { api } from "../core/api.js";
import { canvasIn, line } from "../core/charts.js";
import { colorOf, iconFor, toneOf } from "../core/icons.js";
import { alertItem, initPage } from "../core/layout.js";
import { $, batchLink, count, dt, empty, forecast, fill, h, load, notice, num, options, patch, pct, poll, refreshMs, stat, table, tile, unit, worst } from "../core/ui.js";
import { bar, miniRange, progress, spark, split, strip } from "../core/visuals.js";

const settings = await initPage();
const target = $("#target");

async function trend() {
  if (!target.value) return;
  await load($("#trend"), async () => {
    const d = await api("/api/analysis/quality-history", { query: { target: target.value, limit: 60 } });
    if (!d.points.length) return empty("No lab results yet.");
    const flat = (v) => d.points.map(() => v);
    line(canvasIn($("#trend"), "", `${d.label} of recent batches`), {
      labels: d.points.map((p) => p.batch_id), xTitle: "Batch", yTitle: d.label + (unit(d.unit) && ` (${d.unit})`), decimals: d.decimals,
      series: [{ label: d.label, data: d.points.map((p) => p.value), color: colorOf(target.value), points: 3.5, area: true }, ...(d.usl != null ? [{ label: "Upper limit", data: flat(d.usl), color: "--critical", width: 1.5, dash: [6, 4] }] : []),
        ...(d.lsl != null ? [{ label: "Lower limit", data: flat(d.lsl), color: "--critical", width: 1.5, dash: [2, 3] }] : [])],
    });
  });
}

/** One mark per recent batch. Only shown when it says the same as the rate above it, which counts batches with any lab result. */
function recentBatches(d) {
  const good = new Map();
  for (const q of d.quality) for (const r of q.recent) good.set(r.batch_id, (good.get(r.batch_id) ?? true) && !(q.lsl != null && r.value < q.lsl) && !(q.usl != null && r.value > q.usl));
  const ok = [...good.values()].filter(Boolean).length;
  return good.size && Math.abs(ok / good.size - d.right_first_time) < 1e-9 ? strip([...good].map(([id, v]) => ({ ok: v, title: `${id}: ${v ? "in spec" : "out of spec"}` }))) : null;
}

function figures(d) {
  const a = d.anomalies, s = a.by_severity, risky = d.at_risk + d.out_of_spec, states = d.running.filter((b) => b.predictions.length).map((b) => worst(b.predictions));
  patch($("#stats"),
    stat("Batches running", d.batches.running, count(d.batches.completed, "completed batch", "completed batches"), { icon: "layers", extra: d.running.length ? h("div", { class: "minis" }, d.running.slice(0, 6).map((b) => h("div", { title: `${b.batch_id}: ${pct(b.progress)}, ${b.current_phase || "no phase yet"}` }, bar(b.progress)))) : null }),
    stat("Right first time", pct(d.right_first_time), `Last ${d.window} batches with every parameter in spec`, { icon: "circle-check", tone: "good", extra: recentBatches(d) }),
    stat("Batches at risk", d.models.length ? risky : "–", d.models.length ? `${d.out_of_spec} predicted out of spec, ${d.at_risk} close to a limit` : "Train the models to see predictions", { icon: "shield-check", tone: d.out_of_spec ? "critical" : d.at_risk ? "warning" : "info",
      extra: split([{ n: states.length - risky, tone: "good", label: "on course" }, { n: d.at_risk, tone: "warning", label: "close to a limit" }, { n: d.out_of_spec, tone: "critical", label: "predicted out of spec" }]) }),
    stat("Open anomalies", a.open.toLocaleString("en-US"), `${s.critical} critical, ${s.high} high, ${s.warning} warnings`, { icon: "triangle-alert", tone: s.critical ? "critical" : a.open ? "warning" : "good",
      extra: split([{ n: s.critical, tone: "critical", label: "critical" }, { n: s.high, tone: "high", label: "high" }, { n: s.warning, tone: "warning", label: "warnings" }]) }));
}

const modelCard = (m) => h("a", { class: "panel", style: toneOf(m.target), href: `/pages/model-performance.html?target=${encodeURIComponent(m.target)}` },
  h("div", { class: "row" }, tile(iconFor(m.target, "target"), "own"), h("div", { class: "grow" }, h("strong", {}, m.target_label), h("div", { class: "hint" }, `${m.algorithm_label} v${m.version}`)), h("div", { class: "right" }, h("div", { class: "big" }, num(m.metrics.test.r2, 3)), h("div", { class: "hint" }, "R²"))),
  h("dl", { class: "pairs" }, [["MAE", num(m.metrics.test.mae, 4)], ["RMSE", num(m.metrics.test.rmse, 4)], ["Coverage", pct(m.metrics.coverage), "How often the lab result was inside the predicted range, on batches the model had not seen"]].map(([k, v, tip]) => h("div", { title: tip }, h("dt", {}, k), h("dd", {}, v)))),
  h("p", { class: "hint after" }, `Trained ${dt(m.created_at)}${m.demo ? " on demo data" : ""}`), m.info.warning && notice("critical", m.info.warning));

async function refresh() {
  const d = await api("/api/dashboard/summary");
  if (!target.options.length) { fill(target, options(d.quality.map((q) => [q.target, q.label]))); trend(); }
  figures(d);
  patch($("#running"), d.batches.total ? table([
    { label: "Batch", value: (b) => [batchLink(b.batch_id), h("div", { class: "hint" }, b.product || "No product")], cls: "nowrap" }, { label: "Progress", value: (b) => progress(b.progress, b.current_phase) },
    ...d.quality.map((q) => ({ label: q.label, num: true, value: (b) => { const p = b.predictions.find((x) => x.target === q.target); return p ? miniRange(p) : "–"; } })),
    { label: "Forecast", value: (b) => (b.predictions.length ? forecast(b.predictions) : "No model") }, { label: "Anomalies", num: true, value: (b) => b.open_anomalies },
  ], d.running, { empty: "No batch is running.", cls: "fit-m" }) : empty("There are no batches yet. Upload historical data, or load the demo data to explore the platform.", h("a", { class: "btn primary", href: "/pages/data-management.html" }, "Add data")));
  const rated = d.quality.filter((x) => x.in_spec != null), recent = d.anomalies.recent.slice(0, Math.max(4, d.running.length + 1)); // about as high as the table next to it
  patch($("#inspec"), rated.length ? rated.map((q) => h("div", { class: "meter own", style: toneOf(q.target) },
    h("div", {}, h("strong", {}, q.label), h("span", { class: "hint" }, `Mean ${num(q.mean, q.decimals)}${unit(q.unit)}`)),
    spark(q.recent, { lsl: q.lsl, usl: q.usl, name: `${q.label} of the last ${q.recent.length} batches` }), h("div", { class: "right" }, h("b", {}, pct(q.in_spec)), q.in_spec_previous != null && h("div", { class: "hint", title: "Share within limits in the 30 batches before these" }, `before ${pct(q.in_spec_previous)}`)), bar(q.in_spec))) : empty("No lab results yet."));
  patch($("#alerts"), recent.length ? recent.map(alertItem) : empty("No open anomalies."));
  patch($("#models"), d.models.length ? d.models.map(modelCard) : empty("No models trained yet.", h("a", { class: "btn primary", href: "/pages/model-performance.html" }, "Train models")));
}

target.addEventListener("change", trend);
await load($("#stats"), refresh);
document.querySelectorAll("main .sk").forEach((x) => x.remove()); // nothing arrived for these
poll(refresh, refreshMs(settings));
poll(trend, refreshMs(settings, 6));
