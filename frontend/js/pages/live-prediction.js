import { api, batchPath } from "../core/api.js";
import { canvasIn, COLORS, line } from "../core/charts.js";
import { colorOf, icon, iconFor, toneOf } from "../core/icons.js";
import { initPage } from "../core/layout.js";
import { $, act, anomalyLink, doubt, dt, empty, fill, forecast, h, load, longId, notice, num, options, patch, pct, poll, refreshMs, span, tag, tile, toast, unit } from "../core/ui.js";
import { backing, delta, forecastCard, phaseBar, qualityRow } from "../core/visuals.js";

const settings = await initPage(), cfg = settings?.config;
const pick = $("#batch"), target = $("#target");
let models = new Map(), shown = null; // shown: the batch on screen with its stored predictions and the way of its forecast
let minutes = 0;
const planned = (cfg?.phases || []).map((p, _, all) => { const at = (minutes / all.reduce((a, x) => a + x.planned_minutes, 0)) * 100; minutes += p.planned_minutes; return { at, name: p.name }; }); // where the phases lie on a scale of 0 to 100%
if (cfg) {
  fill(target, options(Object.entries(cfg.targets).map(([k, t]) => [k, t.label])));
  fill($("#cut"), options([["", "All so far"], ...cfg.phases.map((p) => [`phase:${p.name}`, `Up to the end of ${p.name}`]), ...[25, 50, 75].map((p) => [`progress:${p / 100}`, `Up to ${p}% of the planned time`])]));
}

async function simulator() {
  if (!settings?.demo_mode) return;
  const box = $("#sim"), d = await api("/api/demo/status"), s = d.simulator;
  box.hidden = false;
  patch(box, h("button", { onclick: (e) => act(e.target, async () => { await api(`/api/demo/simulator/${s.running ? "stop" : "start"}`, { method: "POST", body: s.running ? undefined : { interval_seconds: 3 } }); setTimeout(simulator); }) }, icon(s.running ? "pause" : "play"), s.running ? "Pause feed" : "Start feed"),
    h("p", { title: "Demo batches have no real sensors. The simulated feed stands in for them, so you can watch the predictions change." }, s.error ? `Problem: ${s.error}` : s.running ? "Each step adds 5 minutes of synthetic readings." : "Simulated live feed. Paused."));
}

// --- the batch ----------------------------------------------------------------------------
function overview(b) {
  const ran = (new Date(b.end_time) - new Date(b.start_time)) / 60000, left = minutes * (1 - b.progress);
  $("#product").textContent = [b.product || "No product given", b.line && `line ${b.line}`].filter(Boolean).join(", ");
  patch($("#progress"), h("div", { class: "total" }, h("b", {}, `${pct(b.progress)} complete`), h("span", {}, left > 0 ? `${span(left)} of the plan left` : "Over the planned time")), phaseBar(cfg.phases, b.current_phase, b.progress));
  patch($("#facts"), b.predictions.length ? forecast(b.predictions) : null, [["Last reading", h("span", { id: "updated", role: "status" }, `${dt(b.end_time)}, ${b.n_readings} in total`)], ["Started", dt(b.start_time)], ["Running for", span(ran)], ["Anomalies", anomalyLink(b.batch_id, b.open_anomalies)]].map(([k, v]) => h("div", {}, h("dt", {}, k), h("dd", {}, v))));
}

const STEP = 5, ways = new Map(); // batch and models -> the predictions at every 5% of the planned time
/** What the current models say for every earlier point of the batch. Each point is asked for once and nothing is stored. */
async function wayOf(b) {
  const key = [b.batch_id, ...b.predictions.map((p) => p.model_id)].join(" "), known = ways.get(key) || ways.set(key, new Map()).get(key), open = [];
  if (b.predictions.length) for (let at = STEP; at < b.progress * 100 - 1; at += STEP) if (!known.has(at)) open.push(at);
  const ask = async () => { while (open.length) { const at = open.shift(); known.set(at, await api("/api/predictions/run", { method: "POST", body: { batch_id: b.batch_id, progress: at / 100, store: false } }).then((d) => d.predictions, (e) => { if (!e.status) throw e; return []; })); } }; // too few readings at that point: no prediction
  await Promise.all([ask(), ask(), ask(), ask()]);
  return [...known].sort(([x], [y]) => x - y).filter(([at]) => at < b.progress * 100 - 1).flatMap(([, list]) => list);
}
/** One parameter from its first prediction to the newest. */
const course = (key) => [...new Map([...shown.way, ...shown.b.predictions].filter((p) => p.target === key).map((p) => [p.reading_ts, p])).values()];

function cards() {
  const { b, has } = shown;
  patch($("#quality"), !has ? empty("No trained model yet.", h("a", { class: "btn primary", href: "/pages/model-performance.html" }, "Train models")) : b.predictions.length ? [doubt(b), b.predictions.map((p) =>
    forecastCard(p, { way: course(p.target), picked: target.value === p.target, onpick: () => { target.value = p.target; draw(); } }))] : empty("The first prediction follows after two readings."));
}

function development() {
  const el = $("#history"), t = cfg.targets[target.value], pts = course(target.value), p = pts.at(-1), color = colorOf(target.value);
  patch($("#details"), p ? backing(p, models.get(p.model_id)).map(([k, v, why]) => h("div", { title: why }, h("dt", {}, k), h("dd", {}, v))) : null);
  if (!p) { fill(el, empty("No prediction for this batch yet.")); return; }
  const flat = (v) => pts.map(() => v), edge = { width: 0, points: pts.length < 2 ? 3 : 0 }, names = [["Upper limit", t.usl], ["Lower limit", t.lsl]].filter(([, v]) => v != null);
  line(canvasIn(el, "tall", `${t.label} forecast over the course of the batch`), { labels: pts.map((x) => x.progress * 100), numeric: true, range: [0, 100], xTitle: "Progress of the batch (%)", xTicks: { stepSize: 25, callback: (v) => `${v}%` }, decimals: t.decimals, phases: planned, xLabel: (v) => `${num(Number(v), 0)}% complete`,
    goal: { from: p.progress * 100, at: 100, value: p.value, lower: p.lower, upper: p.upper, color, big: num(p.value, t.decimals) + unit(t.unit), small: "expected at the end", names: names.map(([text, at]) => ({ at, text: `${text} ${at}` })) },
    series: [{ label: "_high", column: "Highest likely", data: pts.map((x) => x.upper), ...edge }, { label: "Likely range", column: "Lowest likely", data: pts.map((x) => x.lower), ...edge, fill: "-1", band: color }, { label: "Forecast", data: pts.map((x) => x.value), color, width: 3.2, order: -1 },
      ...names.map(([label, v], i) => ({ label, data: flat(v), across: true, color: "--critical", width: 1.6, dash: i ? [2, 3] : [6, 5] }))] });
}

function log() {
  const rows = shown.hist.filter((p) => p.target === target.value).reverse();
  patch($("#log"), rows.length ? h("ul", { class: "timeline", style: toneOf(target.value) }, rows.map((p) => h("li", {}, h("b", {}, num(p.value, p.decimals) + unit(p.unit)), h("time", {}, dt(p.reading_ts, false)),
    h("small", {}, `${p.phase}, likely ${num(p.lower, p.decimals)} to ${num(p.upper, p.decimals)}${p.trigger === "auto" ? "" : ", on request"}`), p.status === "in_spec" || p.status === "no_spec" ? null : tag(p.status)))) : empty("No prediction has been stored yet."));
}
const draw = () => { if (shown) { cards(); development(); log(); } };

// --- its sensors --------------------------------------------------------------------------
const sensorCard = (k) => h("article", { class: "card sensor", style: { "--tone": `var(${COLORS[k] || "--s1"})` } },
  h("div", { class: "head" }, tile(iconFor(k), "own"), h("div", {}, h("small", {}, cfg.sensors[k].label), h("b", { id: `now-${k}` })), h("span", { id: `move-${k}` })), h("div", { class: "minmax", id: `ends-${k}` }), h("div", { id: `s-${k}` }));

function trends(r) {
  const root = $("#sensors"), keys = Object.keys(r.sensors), c = r.cleaning;
  if (!r.ts.length) { delete root.dataset.keys; fill(root, empty("Waiting for the first reading.")); return; }
  if (root.dataset.keys !== keys.join()) { root.dataset.keys = keys.join(); fill(root, keys.map(sensorCard), h("article", { class: "card sensor t-good", id: "signal" })); }
  for (const k of keys) {
    const s = cfg.sensors[k], data = r.sensors[k], known = data.filter((v) => v != null), last = known.at(-1), d = Math.abs(last) >= 1000 ? 0 : Math.abs(last) >= 100 ? 1 : 2;
    $(`#now-${k}`).textContent = num(last, d) + unit(s.unit);
    patch($(`#move-${k}`), known.length > 1 ? delta(last, known.at(-2), d) : null);
    patch($(`#ends-${k}`), known.length ? [["Min", Math.min(...known)], ["Average", known.reduce((a, v) => a + v, 0) / known.length], ["Max", Math.max(...known)]].map(([t, v]) => h("span", {}, `${t} ${num(v, d)}`)) : null);
    line(canvasIn($(`#s-${k}`), "tiny", `${s.label} trend`), { labels: r.elapsed, numeric: true, xTitle: "Minutes since start", xLabel: (v) => `${num(v, 0)} min, ${r.phase[r.elapsed.findIndex((e) => e >= v - 0.01)] ?? ""}`, now: true, bare: true, decimals: d, series: [{ label: s.label, data, color: COLORS[k] || "--s1", area: true }] });
  }
  patch($("#signal"), h("div", { class: "head" }, tile("shield-check", "own"), h("div", {}, h("small", {}, "Signal quality"), h("b", {}, `${r.ts.length} readings`))),
    c && h("dl", {}, [["Gaps filled for the models", c.missing_filled], ["Values still missing", c.still_missing], ["Spikes ignored", c.spikes], ["Impossible values ignored", c.range_violations]].map(([t, v]) => [h("dt", {}, t), h("dd", {}, v)])),
    h("p", { class: "hint" }, "Stored readings stay as they were received."));
}

async function refresh() {
  const d = await api("/api/predictions/live");
  const ids = d.batches.map((b) => b.batch_id), keep = ids.includes(pick.value) ? pick.value : ids[0];
  if ([...pick.options].map((o) => o.value).join() !== ids.join()) fill(pick, options(ids.map((i) => [i, i]), keep));
  const b = d.batches.find((x) => x.batch_id === keep);
  for (const el of document.querySelectorAll("[data-running]")) el.hidden = !b;
  if (!b) {
    shown = null;
    fill($("#progress"), empty("No batch is running. A batch appears here as soon as its first sensor reading arrives.", h("a", { class: "btn", href: "/pages/data-management.html" }, "Connect a sensor feed")));
    fill($("#quality"));
    return;
  }
  pick.className = longId(keep) || "";
  overview(b);
  const missing = b.predictions.some((p) => !models.has(p.model_id));
  const [r, hist, way, list] = await Promise.all([api(batchPath(keep, "/readings")), api("/api/predictions/history", { query: { batch_id: keep, limit: 2000 } }), wayOf(b), missing ? api("/api/models").catch(() => []) : null]);
  if (pick.value !== keep) return; // another batch was chosen meanwhile
  if (list) models = new Map([...b.predictions.map((p) => [p.model_id, null]), ...list.map((m) => [m.id, m])]);
  shown = { b, hist, way, has: d.has_models };
  draw();
  trends(r);
}

pick.addEventListener("change", () => load($("#quality"), refresh));
target.addEventListener("change", draw);
$("#partial").addEventListener("submit", (e) => {
  e.preventDefault();
  act(e.submitter, async () => {
    if (!pick.value) throw new Error("No batch is running.");
    const [k, v] = $("#cut").value.split(":"), body = { batch_id: pick.value, ...(k === "phase" ? { phase: v } : k === "progress" ? { progress: Number(v) } : {}) };
    const d = await api("/api/predictions/run", { method: "POST", body });
    const c = d.cleaning;
    fill($("#partial-out"), h("p", { class: "hint" }, `Based on readings up to ${dt(d.reading_ts)} (${d.phase}). Cleaning filled ${c.missing_filled} missing values and ignored ${c.spikes + c.range_violations} faulty readings.`), h("div", { class: "cards after" }, d.predictions.map((p) => h("div", { class: "panel" }, qualityRow(p)))), d.demo && h("div", { class: "after" }, notice("warning", "Demo prediction from synthetic data.")));
    toast("Prediction added to the history.");
    refresh();
  });
});
if (cfg) { await Promise.all([simulator().catch(() => {}), load($("#quality"), refresh)]); poll(async () => { await refresh(); await simulator(); }, refreshMs(settings)); }
