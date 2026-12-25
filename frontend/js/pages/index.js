import { ahead, api, openLevels } from "../core/api.js";
import { canvasIn, line } from "../core/charts.js";
import { colorOf, toneOf } from "../core/icons.js";
import { alertItem, initPage } from "../core/layout.js";
import { embers, gentle, rise, say, spot, word } from "../core/scene.js";
import { $, anomalyLink, batchLink, count, dt, empty, fill, group, h, load, notice, num, options, patch, pct, pills, poll, refreshMs, svg, tag, unit, worst } from "../core/ui.js";
import { bar, closeness, filled, phaseBar, range, split, strip } from "../core/visuals.js";

ahead("/api/dashboard/summary");
const settings = await initPage(), cfg = settings?.config, scene = $(".scene"), pins = $("#stats"), target = $("#target");

async function trend() {
  if (!target.value) return;
  await load($("#trend"), async () => {
    const d = await api("/api/analysis/quality-history", { query: { target: target.value, limit: 60 } });
    if (!d.points.length) return empty("No lab results yet.");
    const flat = (v) => d.points.map(() => v), near = d.points.map((p) => closeness(p.value, d.lsl, d.usl) ?? 0), color = colorOf(target.value);
    line(canvasIn($("#trend"), "tall", `${d.label} of recent batches`), {
      labels: d.points.map((p) => p.batch_id), xTitle: "Batch", yTitle: d.label + (unit(d.unit) && ` (${d.unit})`), decimals: d.decimals, zones: { lsl: d.lsl, usl: d.usl },
      series: [{ label: d.label, data: d.points.map((p) => p.value), color, points: 4, tones: near.map((c) => (c > 1 ? "--critical" : color)), sizes: near.map((c) => (c > 1 ? 8 : 4)) },
        ...(d.usl != null ? [{ label: "Upper limit", data: flat(d.usl), color: "--critical", width: 1.6, dash: [6, 4] }] : []), ...(d.lsl != null ? [{ label: "Lower limit", data: flat(d.lsl), color: "--critical", width: 1.6, dash: [2, 3] }] : [])],
    });
  });
}

/** One lamp per recent batch. Only shown when it says the same as the rate above it, which counts batches with any lab result. */
function recentBatches(d) {
  const good = new Map();
  for (const q of d.quality) for (const r of q.recent) good.set(r.batch_id, (good.get(r.batch_id) ?? true) && !(q.lsl != null && r.value < q.lsl) && !(q.usl != null && r.value > q.usl));
  const ok = [...good.values()].filter(Boolean).length;
  return good.size && Math.abs(ok / good.size - d.right_first_time) < 1e-9 ? strip([...good].map(([id, v]) => ({ ok: v, title: `${id}: ${v ? "in spec" : "out of spec"}` }))) : null;
}

// --- the figures on the photo -----------------------------------------------------------------
const PLACES = { run: { at: [0.835, 0.64], plate: [0.765, 0.53] }, first: { at: [0.325, 0.46], plate: [0.045, 0.545] }, risk: { at: [0.5, 0.47], plate: [0.545, 0.47] }, open: { at: [0.264, 0.634], plate: [0.3, 0.66] } }; // a spot of the photo, and where its plate starts in the scene
const leads = svg("svg", { class: "leads", "aria-hidden": "true" });

/** Puts every plate at its place and draws the line from it to its spot of the photo. Small windows show the plates in a row instead. */
function place() {
  const wide = scene.clientWidth > 1100 && scene.clientHeight > 600, W = scene.clientWidth, H = scene.clientHeight;
  pins.classList.toggle("free", wide);
  leads.replaceChildren();
  for (const [key, p] of Object.entries(PLACES)) {
    const el = pins.querySelector(`[data-pin="${key}"]`);
    if (!el) continue;
    if (!wide) { el.style.left = el.style.top = ""; continue; }
    const [x, y] = spot(scene, ...p.at), left = p.plate[0] * W, right = left + el.offsetWidth, tall = el.offsetHeight;
    let top = Math.min(p.plate[1] * H, H - tall - 92);
    if (x > left - 20 && x < right + 20 && y > top - 20 && y < top + tall + 20) top = y - tall - 32; // the plate must not cover its own spot
    el.style.left = `${left}px`; el.style.top = `${top}px`;
    const side = x < left ? left : x > right ? right : null, edge = side ?? x, level = side == null ? (y < top ? top : top + tall) : top + 34;
    const d = side == null ? `M${x} ${y}V${level}` : `M${x} ${y}V${level}H${edge}`;
    leads.append(svg("path", { d, pathLength: 1 }), svg("circle", { class: "halo", cx: x, cy: y, r: 9 }), svg("circle", { cx: x, cy: y, r: 6, style: `fill:var(--${el.dataset.lamp})` }));
  }
}

const pin = (key, lampOf, href, label, value, note, extra) => h("a", { class: "pin solid", "data-pin": key, "data-lamp": lampOf, href }, h("span", { class: "label" }, label), h("b", { "data-value": key }, value), h("span", { class: "note" }, note), extra);

function figures(d, s) { // s: open anomalies by severity
  const a = d.anomalies, risky = d.at_risk + d.out_of_spec, states = d.running.filter((b) => b.predictions.length).map((b) => worst(b.predictions)), first = !pins.childElementCount || pins.querySelector(".sk");
  patch(pins,
    pin("run", "info", "/pages/batch-monitoring.html?status=running", "Batches running", d.batches.running, count(d.batches.completed, "completed batch", "completed batches")),
    pin("first", d.right_first_time == null ? "info" : "good", "/pages/batch-analysis.html", "Right first time", pct(d.right_first_time), `of the last ${d.window} batches, every parameter in spec`, recentBatches(d)),
    pin("risk", d.out_of_spec ? "critical" : d.at_risk ? "warning" : "good", "/pages/live-prediction.html", "Batches at risk", d.models.length ? risky : "–", d.models.length ? `${d.out_of_spec} predicted out of spec, ${d.at_risk} close to a limit` : "Train the models to see predictions",
      split([{ n: states.length - risky, tone: "good", label: "on course" }, { n: d.at_risk, tone: "warning", label: "close to a limit" }, { n: d.out_of_spec, tone: "critical", label: "predicted out of spec" }])),
    pin("open", s.critical ? "critical" : a.open ? "warning" : "good", "/pages/anomalies.html", "Open anomalies", group(a.open), `${s.critical} critical, ${s.high} high, ${s.warning} warnings`,
      split([{ n: s.critical, tone: "critical", label: "critical" }, { n: s.high, tone: "high", label: "high" }, { n: s.warning, tone: "warning", label: "warnings" }])));
  if (first) {
    pins.before(leads);
    place();
    new ResizeObserver(place).observe(scene);
    $(".photo", scene).addEventListener("load", place);
    if (!gentle) pins.querySelectorAll(".pin").forEach((el, i) => el.animate([{ transform: "translateY(30px)", opacity: 0 }, { transform: "none", opacity: 1 }], { duration: 700, delay: 150 + i * 90, easing: "cubic-bezier(.16, 1, .3, 1)", fill: "backwards" }));
    rise($("[data-value=open]", pins), a.open, (v) => group(Math.round(v)));
    if (d.right_first_time != null) rise($("[data-value=first]", pins), d.right_first_time, (v) => pct(v));
  } else if (pins.classList.contains("free")) place();
  const n = d.batches.running, live = "/pages/live-prediction.html";
  if (!d.batches.total) return say("The plant is quiet. ", { text: "Add data", href: "/pages/data-management.html" }, " to start.");
  say(n ? [`${word(n)} ${n === 1 ? "batch is" : "batches are"} running. `, !d.models.length ? { text: "Train the models to see where they lead.", href: "/pages/model-performance.html" } : d.out_of_spec ? { text: `${word(d.out_of_spec)} ${d.out_of_spec === 1 ? "is" : "are"} heading out of spec.`, href: live, tone: "critical" }
    : d.at_risk ? { text: `${word(d.at_risk)} ${d.at_risk === 1 ? "is" : "are"} close to a limit.`, href: live, tone: "warning" } : { text: n === 1 ? "It is on course." : "All are on course.", href: live, tone: "good" }] : "No batch is running at the moment.");
  return undefined;
}

// --- the running batches -------------------------------------------------------------------------
const end = (p) => h("div", { class: "end", style: toneOf(p.target) }, h("span", {}, p.label), h("b", {}, num(p.value, p.decimals) + unit(p.unit)), tag(p.status), range(p));
const lane = (b) => h("article", { class: "lane" }, h("div", { class: "who" }, h("h3", {}, batchLink(b.batch_id)), h("p", { class: "hint" }, b.product || "No product"), b.open_anomalies ? h("p", { class: "hint" }, anomalyLink(b.batch_id, count(b.open_anomalies, "anomaly", "anomalies")).textContent) : null),
  h("div", { class: "flow" }, h("b", { class: "share" }, pct(b.progress)), phaseBar(cfg.phases, b.current_phase, b.progress)), h("div", { class: "ends" }, b.predictions.length ? b.predictions.map(end) : h("p", { class: "hint" }, "No prediction yet.")));

const rate = (q) => h("div", { style: toneOf(q.target) }, h("span", {}, q.label), h("b", {}, pct(q.in_spec)), bar(q.in_spec), h("small", { title: "Share within limits in the 30 batches before these" }, q.in_spec_previous != null ? `before ${pct(q.in_spec_previous)}` : `mean ${num(q.mean, q.decimals)}${unit(q.unit)}`));

const model = (m) => h("a", { style: toneOf(m.target), href: `/pages/model-performance.html?target=${encodeURIComponent(m.target)}` }, h("h3", {}, m.target_label), filled(num(m.metrics.test.r2, 2), m.metrics.test.r2), h("p", {}, h("strong", {}, `${m.algorithm_label}, version ${m.version}`)),
  h("dl", {}, [["Typical error", num(m.metrics.test.mae, 4), "Mean absolute error"], ["RMSE", num(m.metrics.test.rmse, 4), "Weights large errors more"], ["Range right", pct(m.metrics.coverage), "How often the lab result was inside the predicted range, on batches the model had not seen"]].map(([k, v, tip]) => h("div", { title: tip }, h("dt", {}, k), h("dd", {}, v)))),
  h("p", { class: "hint" }, `Trained ${dt(m.created_at)}${m.demo ? " on demo data" : ""}`), m.info.warning && notice("critical", m.info.warning));

let drawn = null; // what is on screen, so that nothing is drawn again while nothing changes
async function refresh(all = true) {
  if (all) drawn = null;
  const d = await api("/api/dashboard/summary"), levels = await openLevels(d.anomalies), now = JSON.stringify([d, levels]);
  if (now === drawn) return;
  figures(d, levels);
  patch($("#running"), !d.batches.total ? empty("There are no batches yet. Upload historical data, or load the demo data to explore the platform.", h("a", { class: "btn primary", href: "/pages/data-management.html" }, "Add data")) : d.running.length ? d.running.map(lane) : empty("No batch is running."));
  const rated = d.quality.filter((x) => x.in_spec != null);
  patch($("#inspec"), rated.length ? [h("p", {}, `In spec, last ${d.window} batches`), rated.map(rate)] : null);
  patch($("#alerts"), d.anomalies.recent.length ? d.anomalies.recent.slice(0, 6).map(alertItem) : empty("No open anomalies."));
  patch($("#models"), d.models.length ? d.models.map(model) : empty("No models trained yet.", h("a", { class: "btn primary", href: "/pages/model-performance.html" }, "Train models")));
  drawn = now;
}

if (settings) {
  embers(scene, { x: 2, y: 52, w: 10, h: 8, n: 7, dx: 50, dy: -170 });
  embers(scene, { x: 46, y: 46, w: 6, h: 6, n: 7, dx: 60, dy: -190 });
  fill(target, options(Object.entries(cfg.targets).map(([k, t]) => [k, t.label])));
  pills(target, "Quality parameter", toneOf);
  target.addEventListener("change", trend);
  trend();
  await load($("#running"), refresh);
  document.querySelectorAll("main .sk").forEach((x) => x.remove()); // nothing arrived for these
  poll(() => refresh(false), refreshMs(settings));
  poll(trend, refreshMs(settings, 6));
}
