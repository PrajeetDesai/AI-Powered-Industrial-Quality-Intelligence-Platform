import { ahead, api, batchPath } from "../core/api.js";
import { canvasIn, COLORS, line } from "../core/charts.js";
import { colorOf, icon, iconFor, toneOf } from "../core/icons.js";
import { initPage } from "../core/layout.js";
import { photo, stagePhoto } from "../core/photos.js";
import { changePhoto, embers, gentle, say, word } from "../core/scene.js";
import { $, act, anomalyLink, doubt, dt, empty, fill, forecast, h, load, longId, notice, num, options, param, patch, pct, pills, poll, refreshMs, span, table, tag, toast, unit } from "../core/ui.js";
import { Vessel } from "../core/vessel.js";
import { backing, delta, hottest, qualityRow, range, remarks, spark, warmth } from "../core/visuals.js";

ahead("/api/predictions/live");
ahead("/api/models");
const settings = await initPage(), cfg = settings?.config, scene = $(".scene");
const pick = $("#batch"), target = $("#target"), vessel = new Vessel($("#vessel"));
let models = new Map(), shown = null; // shown: the batch on screen with its stored predictions and the way of its forecast
const minutes = (cfg?.phases || []).reduce((a, p) => a + p.planned_minutes, 0);
let gone = 0;
const planned = (cfg?.phases || []).map((p) => { const from = gone; gone += p.planned_minutes; return { ...p, from: from / minutes, to: gone / minutes, at: (from / minutes) * 100 }; }); // where the phases lie on the time scale of the plan
const stirrer = Object.keys(cfg?.sensors || {}).find((k) => /agitat|stir|mix|rpm/.test(k));
if (cfg) {
  fill(target, options(Object.entries(cfg.targets).map(([k, t]) => [k, t.label])));
  fill($("#cut"), options([["", "all so far"], ...cfg.phases.map((p) => [`phase:${p.name}`, `up to the end of ${p.name}`]), ...[25, 50, 75].map((p) => [`progress:${p / 100}`, `up to ${p}% of the planned time`])]));
  pills(target, "Quality parameter", toneOf);
  embers(scene, { x: 40, y: 74, w: 26, h: 16, n: 12, dx: 70, dy: -300 });
}

async function simulator() {
  if (!settings?.demo_mode) return;
  const box = $("#sim"), d = await api("/api/demo/status"), s = d.simulator;
  box.hidden = false;
  patch(box, h("button", { class: "small", onclick: (e) => act(e.target, async () => { await api(`/api/demo/simulator/${s.running ? "stop" : "start"}`, { method: "POST", body: s.running ? undefined : { interval_seconds: 3 } }); setTimeout(simulator); }) }, icon(s.running ? "pause" : "play"), s.running ? "Pause feed" : "Start feed"),
    h("p", { class: "hint", title: "Demo batches have no real sensors. The simulated feed stands in for them, so you can watch the predictions change." }, s.error ? `Problem: ${s.error}` : s.running ? "Each step adds 5 minutes of synthetic readings." : "Simulated live feed. Paused."));
}

// --- the batch ----------------------------------------------------------------------------
/** One sentence that says where the batch is heading. */
function headline(b) {
  const bad = b.predictions.filter((p) => p.status === "out_of_spec"), near = b.predictions.filter((p) => p.status === "at_risk"), some = (list, one, many) => (list.length === 1 ? `${list[0].label} ${one}` : `${word(list.length)} values ${many}`);
  say(b.current_phase ? `${b.current_phase} is under way. ` : "A batch is under way. ", !b.predictions.length ? "The first prediction follows shortly." : bad.length ? { text: some(bad, "is heading out of spec.", "are heading out of spec."), href: "#history", tone: "critical" }
    : near.length ? { text: some(near, "is close to its limit.", "are close to their limits."), href: "#history", tone: "warning" } : { text: "All values are on course.", href: "#history", tone: "good" });
}

/** The phases as a strip of film. What is done turns into its heat picture, from left to right. */
function film(b) {
  const at = planned.findIndex((p) => p.name === b.current_phase), done = b.progress, left = minutes * (1 - done);
  const frame = (p, i) => {
    const pic = stagePhoto(p.name, i, planned.length), now = i === at && done < 1, part = i < at || done >= 1 ? 1 : now ? Math.max(0.03, Math.min(1, (done - p.from) / (p.to - p.from))) : 0;
    return h("li", { class: now ? "now" : part ? "done" : "next", style: { flexGrow: String(p.planned_minutes), "--part": `${(part * 100).toFixed(1)}%` } }, h("img", { src: photo(pic, "-s"), alt: "" }), h("img", { class: "hot", src: photo(pic, "-heat"), alt: "" }), h("i"),
      h("div", {}, h("strong", {}, p.name), h("small", {}, now ? `${pct(part)} of ${span(p.planned_minutes)}` : part ? "Done" : span(p.planned_minutes))));
  };
  patch($("#progress"), h("p", { class: "total" }, h("b", {}, `${pct(done)} complete`), h("span", {}, left > 0 ? `${span(left)} of the plan left` : "Over the planned time")), h("ol", {}, planned.map(frame)));
}

function overview(b) {
  const ran = (new Date(b.end_time) - new Date(b.start_time)) / 60000, at = planned.findIndex((p) => p.name === b.current_phase);
  headline(b);
  film(b);
  changePhoto(scene, stagePhoto(b.current_phase, Math.max(0, at), planned.length));
  $("#product").textContent = [b.product || "No product given", b.line && `line ${b.line}`].filter(Boolean).join(", ");
  patch($("#facts"), h("div", {}, h("dt", {}, "Forecast"), h("dd", {}, b.predictions.length ? forecast(b.predictions) : "–")), [["Last reading", h("span", { id: "updated", role: "status" }, `${dt(b.end_time)}, ${b.n_readings} in total`)], ["Started", dt(b.start_time)], ["Running for", span(ran)], ["Anomalies", anomalyLink(b.batch_id, b.open_anomalies)]].map(([k, v]) => h("div", {}, h("dt", {}, k), h("dd", {}, v))));
}

/** The drawn vessel: level, colour and agitator all follow the values of the batch. */
function melt(b, r) {
  const speed = stirrer && r.sensors[stirrer]?.findLast((v) => v != null), near = b.predictions.length ? hottest(b.predictions) : null;
  vessel.set({ level: Math.min(1, b.progress), warm: warmth(near), rpm: speed || 0, marks: planned.map((p) => ({ at: p.from, name: p.name, now: p.name === b.current_phase })) });
  $("#vessel").setAttribute("aria-label", `Vessel of ${b.batch_id}, ${pct(b.progress)} of the planned time`);
  patch($("#reading"), h("b", {}, pct(b.progress)), h("span", { title: "The level is the progress of the batch. The colour shows how close the forecast is to a limit: dark is calm, yellow is outside. The agitator turns with the measured speed." }, speed != null ? `Agitator ${num(speed, 0)}${unit(cfg.sensors[stirrer].unit)}` : "Level: progress of the batch"));
}

const STEP = 5, ways = new Map(); // batch and models -> the predictions at every 5% of the planned time
/** What the current models say for every earlier point of the batch. They are asked again when the batch has passed the next point. Nothing is stored. */
async function wayOf(b) {
  const key = [b.batch_id, ...b.predictions.map((p) => p.model_id)].join(" "), steps = Math.ceil((b.progress * 100 - 1) / STEP) - 1;
  if (!b.predictions.length || steps < 1) return [];
  if (ways.get(key)?.steps !== steps) {
    const { points } = await api("/api/predictions/course", { query: { batch_id: b.batch_id, step: STEP } }).catch((e) => { if (!e.status) throw e; return { points: [] }; });
    ways.set(key, { steps, list: points.flatMap((p) => p.predictions) });
  }
  return ways.get(key).list;
}
/** One parameter from its first prediction to the newest. */
const course = (key) => [...new Map([...shown.way, ...shown.b.predictions].filter((p) => p.target === key).map((p) => [p.reading_ts, p])).values()];

// --- the predicted values, as probes in the vessel --------------------------------------------
const choose = (key) => { target.value = key; target.dispatchEvent(new Event("change", { bubbles: true })); };
const probe = (p) => {
  const way = course(p.target);
  return h("button", { type: "button", class: "probe solid", "data-target": p.target, "aria-pressed": String(target.value === p.target), style: toneOf(p.target), onclick: () => choose(p.target) }, h("span", { class: "name" }, p.label), tag(p.status),
    h("b", {}, num(p.value, p.decimals), h("small", {}, unit(p.unit))), h("span", { class: "way" }, way.length > 1 && spark(way, { lsl: p.lsl, usl: p.usl, name: `${p.label} so far` })), h("span", { class: "scale" }, range(p)),
    h("span", { class: "hint" }, `Likely ${num(p.lower, p.decimals)} to ${num(p.upper, p.decimals)}${unit(p.unit)}${remarks(p) && `. ${remarks(p)}`}`));
};
const last = new Map(); // the values on screen, to light up those that change
function cards() {
  const { b, has } = shown, root = $("#quality");
  patch(root, !has ? empty("No trained model yet.", h("a", { class: "btn primary", href: "/pages/model-performance.html" }, "Train models")) : b.predictions.length ? [b.predictions.map(probe), doubt(b)] : empty("The first prediction follows after two readings."));
  for (const p of b.predictions) {
    const key = `${b.batch_id} ${p.target}`, now = num(p.value, p.decimals), el = root.querySelector(`[data-target="${CSS.escape(p.target)}"] > b`);
    if (last.has(key) && last.get(key) !== now && !gentle) el?.animate([{ color: "#ffd98a", textShadow: "0 0 34px #ff8a1f" }, { color: "#f7f4f0", textShadow: "0 0 0 transparent" }], { duration: 1500, easing: "ease-out" });
    last.set(key, now);
  }
}

function development() {
  const el = $("#history"), t = cfg.targets[target.value], pts = course(target.value), p = pts.at(-1), color = colorOf(target.value);
  patch($("#details"), p ? backing(p, models.get(p.model_id)).map(([k, v, why]) => h("div", { title: why }, h("dt", {}, k), h("dd", {}, v))) : null);
  if (!p) { fill(el, empty("No prediction for this batch yet.")); return; }
  const flat = (v) => pts.map(() => v), edge = { width: 0, points: pts.length < 2 ? 3 : 0 }, names = [["Upper limit", t.usl], ["Lower limit", t.lsl]].filter(([, v]) => v != null);
  line(canvasIn(el, "tall", `${t.label} forecast over the course of the batch`), { labels: pts.map((x) => x.progress * 100), numeric: true, range: [0, 100], xTitle: "Progress of the batch (%)", xTicks: { stepSize: 25, callback: (v) => `${v}%` }, decimals: t.decimals, phases: planned, zones: { lsl: t.lsl, usl: t.usl }, xLabel: (v) => `${num(Number(v), 0)}% complete`,
    goal: { from: p.progress * 100, at: 100, value: p.value, lower: p.lower, upper: p.upper, color, big: num(p.value, t.decimals) + unit(t.unit), small: "expected at the end", names: names.map(([text, at]) => ({ at, text: `${text} ${at}` })) },
    series: [{ label: "_high", column: "Highest likely", data: pts.map((x) => x.upper), ...edge }, { label: "Likely range", column: "Lowest likely", data: pts.map((x) => x.lower), ...edge, fill: "-1", band: color }, { label: "Forecast", data: pts.map((x) => x.value), color, width: 3.6, order: -1 },
      ...names.map(([label, v], i) => ({ label, data: flat(v), across: true, color: "--critical", width: 1.6, dash: i ? [2, 3] : [6, 5] }))] });
}

function log() {
  const rows = shown.hist.filter((p) => p.target === target.value).reverse();
  patch($("#log"), rows.length ? h("ol", { class: "logbook", style: toneOf(target.value), tabindex: "0", "aria-label": `Stored predictions of ${cfg.targets[target.value].label}` }, rows.map((p) => h("li", {}, h("time", {}, dt(p.reading_ts, false)), h("b", {}, num(p.value, p.decimals) + unit(p.unit)),
    h("small", {}, `${p.phase}, likely ${num(p.lower, p.decimals)} to ${num(p.upper, p.decimals)}${p.trigger === "auto" ? "" : ", on request"}`), p.status === "in_spec" || p.status === "no_spec" ? null : tag(p.status)))) : empty("No prediction has been stored yet."));
}
const draw = () => { if (shown) { cards(); development(); log(); } };

// --- its sensors: one recorder with a strip for each, all on the same time scale -----------------
let rec = null, cursor = null; // rec: the readings on screen, cursor: the row under the pointer
const digits = (v) => (Math.abs(v) >= 1000 ? 0 : Math.abs(v) >= 100 ? 1 : 2);
const strip = (k) => h("div", { class: "track", style: { "--tone": `var(${COLORS[k] || "--s1"})` } },
  h("div", { class: "who" }, icon(iconFor(k)), h("span", { class: "name" }, cfg.sensors[k].label), h("span", { class: "val" }, h("b", { id: `now-${k}` }), h("span", { id: `move-${k}` })), h("span", { class: "ends hint", id: `ends-${k}` })), h("div", { id: `s-${k}`, class: "paper" }));

/** Writes the values next to the strips: the newest ones, or those under the pointer. */
function readout() {
  if (!rec) return;
  const { r, keys } = rec, end = r.elapsed.at(-1) || 1, i = cursor;
  for (const k of keys) {
    const s = cfg.sensors[k], data = r.sensors[k], known = data.filter((v) => v != null), newest = known.at(-1), v = i == null ? newest : data[i], d = digits(newest);
    fill($(`#now-${k}`), v == null ? "No value" : num(v, d), v != null && h("small", {}, unit(s.unit)));
    patch($(`#move-${k}`), i == null && known.length > 1 ? delta(newest, known.at(-2), d) : null);
  }
  const line_ = $("#cursor"), when = $("#moment");
  line_.classList.toggle("on", i != null);
  if (i != null) { line_.style.left = `${(r.elapsed[i] / end) * 100}%`; when.textContent = `${num(r.elapsed[i], 0)} min, ${r.phase[i] ?? ""}`; when.classList.toggle("flip", r.elapsed[i] / end > 0.75); }
}

function trends(r) {
  const root = $("#sensors"), keys = Object.keys(r.sensors), c = r.cleaning, end = r.elapsed.at(-1) || 1;
  if (!r.ts.length) { delete root.dataset.keys; rec = null; fill(root, empty("Waiting for the first reading.")); return; }
  if (root.dataset.keys !== keys.join()) {
    root.dataset.keys = keys.join();
    fill(root, h("div", { class: "strips" }, keys.map(strip), h("div", { class: "plots", id: "plots" }, h("div", { id: "seams" }), h("div", { id: "cursor", class: "cursor" }, h("span", { id: "moment" })))), h("div", { class: "minutes", id: "minutes" }),
      h("details", { class: "data", ontoggle: (e) => e.currentTarget.open && listing() }, h("summary", {}, "Show data"), h("div", { id: "listing" })));
  }
  const fresh = rec && rec.r.ts.length !== r.ts.length;
  rec = { r, keys };
  if (cursor != null && cursor >= r.ts.length) cursor = null;
  for (const k of keys) {
    const s = cfg.sensors[k], data = r.sensors[k], known = data.filter((v) => v != null), d = digits(known.at(-1));
    patch($(`#ends-${k}`), known.length ? [["Min", Math.min(...known)], ["Average", known.reduce((a, v) => a + v, 0) / known.length], ["Max", Math.max(...known)]].map(([t, v]) => h("span", {}, `${t} ${num(v, d)}`)) : null);
    line(canvasIn($(`#s-${k}`), "tiny", `${s.label} trend`), { labels: r.elapsed, numeric: true, now: true, bare: true, quiet: true, series: [{ label: s.label, data, color: COLORS[k] || "--s1", area: true, width: 2.4 }] });
  }
  if (fresh && !gentle) root.querySelectorAll(".who .icon").forEach((x) => x.animate([{ transform: "scale(1.5)", opacity: 1 }, { transform: "none" }], { duration: 900, easing: "ease-out" }));
  const changes = r.phase.flatMap((p, i) => (i === 0 || p !== r.phase[i - 1] ? [{ name: p, at: r.elapsed[i] / end }] : [])), step = [5, 15, 30, 60, 120, 240, 480, 1440].find((x) => end / x <= 8) || end;
  patch($("#seams"), changes.map((x, i) => h("i", { style: { left: `${(x.at * 100).toFixed(2)}%`, width: `${(((changes[i + 1]?.at ?? 1) - x.at) * 100).toFixed(2)}%` } }, h("span", {}, x.name))));
  patch($("#minutes"), Array.from({ length: Math.floor(end / step) + 1 }, (_, i) => h("span", { style: { left: `${((i * step) / end) * 100}%` } }, i ? String(i * step) : "0 min")));
  patch($("#signal"), `${r.ts.length} readings. `, c && `For the models, ${c.missing_filled} gaps were filled and ${c.spikes} spikes and ${c.range_violations} impossible values were ignored; ${c.still_missing} values are still missing. `, "Stored readings stay as they were received.");
  readout();
  if ($("#sensors details").open) listing();
}
/** All readings as a table, for reading and copying. */
function listing() {
  const { r, keys } = rec;
  fill($("#listing"), table([{ label: "Minutes", value: (i) => num(r.elapsed[i], 0) }, { label: "Phase", value: (i) => r.phase[i] }, ...keys.map((k) => ({ label: cfg.sensors[k].label, num: true, value: (i) => (r.sensors[k][i] == null ? "–" : num(r.sensors[k][i], digits(r.sensors[k][i]))) }))], r.ts.map((_, i) => i).reverse(), { stack: false }));
}
$("#sensors").addEventListener("pointermove", (e) => {
  const box = $("#plots")?.getBoundingClientRect();
  if (!rec || !box) return;
  const share = (e.clientX - box.left) / box.width, end = rec.r.elapsed.at(-1) || 1;
  const next = share < -0.01 || share > 1.02 || e.clientY > box.bottom ? null : rec.r.elapsed.reduce((best, m, i, all) => (Math.abs(m / end - share) < Math.abs(all[best] / end - share) ? i : best), 0);
  if (next !== cursor) { cursor = next; readout(); }
});
$("#sensors").addEventListener("pointerleave", () => { if (cursor != null) { cursor = null; readout(); } });

// --- keeping up with the plant --------------------------------------------------------------------
let drawn = null; // what is on screen, so that nothing is drawn again while nothing changes
async function refresh(all = true) {
  if (all) drawn = null;
  const { server_time: _, ...d } = await api("/api/predictions/live"), now = JSON.stringify([d, pick.value]);
  if (now === drawn) return;
  const ids = d.batches.map((b) => b.batch_id), wish = pick.value || param("batch"), keep = ids.includes(wish) ? wish : ids[0];
  if ([...pick.options].map((o) => o.value).join() !== ids.join()) fill(pick, options(ids.map((i) => [i, i]), keep));
  const b = d.batches.find((x) => x.batch_id === keep);
  for (const el of document.querySelectorAll("[data-running]")) el.hidden = !b;
  $("#none").hidden = !!b;
  if (!b) { shown = null; say("No batch is running."); fill($("#quality")); return; }
  pick.className = longId(keep) || "";
  overview(b);
  const missing = b.predictions.some((p) => !models.has(p.model_id));
  const [r, hist, way, list] = await Promise.all([api(batchPath(keep, "/readings")), api("/api/predictions/history", { query: { batch_id: keep, limit: 2000 } }), wayOf(b), missing ? api("/api/models").catch(() => []) : null]);
  if (pick.value !== keep) return; // another batch was chosen meanwhile
  if (list) models = new Map([...b.predictions.map((p) => [p.model_id, null]), ...list.map((m) => [m.id, m])]);
  shown = { b, hist, way, has: d.has_models };
  melt(b, r);
  draw();
  trends(r);
  drawn = JSON.stringify([d, keep]);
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
    fill($("#partial-out"), d.predictions.map((p) => qualityRow(p)), h("p", { class: "hint after" }, `Based on readings up to ${dt(d.reading_ts)} (${d.phase}). Cleaning filled ${c.missing_filled} missing values and ignored ${c.spikes + c.range_violations} faulty readings.`), d.demo && h("div", { class: "after" }, notice("warning", "Demo prediction from synthetic data.")));
    toast("Prediction added to the history.");
    refresh();
  });
});
if (cfg) { await Promise.all([simulator().catch(() => {}), load($("#quality"), refresh)]); poll(async () => { await refresh(false); await simulator(); }, refreshMs(settings)); }
