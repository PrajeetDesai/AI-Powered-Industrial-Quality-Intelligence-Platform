// Chart.js wrappers: one axis per chart, thin marks, theme-aware colours and a data table under every chart.
import { h, num, patch, sig, table } from "./ui.js";

const live = new Map(); // canvas -> {chart, make, what}
const switched = new WeakMap(); // canvas -> labels of the series that were switched off in its legend
let place = document.documentElement; // the canvas that is being drawn: on a dark screen the colours differ from the rest of the page
const css = (name) => getComputedStyle(place.isConnected ? place : document.documentElement).getPropertyValue(name).trim();
const calm = document.documentElement.dataset.motion !== "full";
export const COLORS = { temperature: "--s6", pressure: "--s4", agitator_speed: "--s2", flow_rate: "--s7", inline_ph: "--s1", viscosity: "--s3", humidity: "--s5" };

const veil = (hex, share) => hex + Math.round(share * 255).toString(16).padStart(2, "0"); // a series colour with transparency
/** A series colour that fades out: downwards under a line, towards the start of a horizontal bar. */
const fade = (hex, from, to, across = false) => ({ chart: c }) => {
  const a = c.chartArea;
  if (!a) return veil(hex, from);
  const g = across ? c.ctx.createLinearGradient(a.right, 0, a.left, 0) : c.ctx.createLinearGradient(0, a.top, 0, a.bottom);
  g.addColorStop(0, veil(hex, from));
  g.addColorStop(1, veil(hex, to));
  return g;
};

/** The area beyond a limit is hatched, like the forbidden zone on a factory floor. */
let hatch = {};
function hatched(ctx, color) {
  if (hatch.color !== color) {
    const tile = document.createElement("canvas"), t = tile.getContext("2d");
    tile.width = tile.height = 12;
    t.strokeStyle = color; t.globalAlpha = 0.42; t.lineWidth = 2.6;
    t.beginPath(); for (const d of [-12, 0, 12]) { t.moveTo(d, 12); t.lineTo(d + 12, 0); } t.stroke();
    hatch = { color, tile };
  }
  return ctx.createPattern(hatch.tile, "repeat");
}

const guides = {
  id: "guides",
  beforeDatasetsDraw(c, _, o) {
    const { ctx, chartArea: a, scales: { x, y } } = c, marks = o.phases || [];
    if (!a) return;
    place = c.canvas;
    ctx.save();
    for (const [limit, from, to] of [[o.zones?.usl, () => a.top, (v) => v], [o.zones?.lsl, (v) => v, () => a.bottom]]) {
      if (limit == null) continue;
      const at = Math.max(a.top, Math.min(a.bottom, y.getPixelForValue(limit))), top = from(at), tall = to(at) - top;
      if (tall > 1) { ctx.fillStyle = hatched(ctx, css("--critical")); ctx.fillRect(a.left, top, a.right - a.left, tall); }
    }
    ctx.font = `600 12px ${css("--font")}`;
    for (const [i, m] of marks.entries()) { // the phases as quiet bands, their names above the plot
      const from = Math.max(a.left, x.getPixelForValue(m.at)), to = marks[i + 1] ? x.getPixelForValue(marks[i + 1].at) : a.right;
      if (i % 2) { ctx.fillStyle = css("--hover"); ctx.fillRect(from, a.top, to - from, a.bottom - a.top); }
      if (i) { ctx.strokeStyle = css("--line"); ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(from, a.top - 16); ctx.lineTo(from, a.bottom); ctx.stroke(); }
      if (from + 9 + ctx.measureText(m.name).width < to) { ctx.fillStyle = css("--ink-2"); ctx.fillText(m.name, from + (i ? 7 : 1), a.top - 8); }
    }
    const act = c.tooltip?.getActiveElements?.() || [];
    if (act.length && o.crosshair) { ctx.strokeStyle = css("--axis"); ctx.setLineDash([4, 4]); ctx.beginPath(); ctx.moveTo(act[0].element.x, a.top); ctx.lineTo(act[0].element.x, a.bottom); ctx.stroke(); }
    ctx.restore();
  },
  afterDatasetsDraw(c, _, o) {
    place = c.canvas;
    if (o.goal) goal(c, o.goal);
    const pts = o.now && c.getDatasetMeta(0).data, i = pts ? c.data.datasets[0].data.findLastIndex((p) => (p?.y ?? p) != null) : -1;
    if (i < 0 || !pts[i]) return;
    knob(c.ctx, pts[i].x, pts[i].y, css(o.now), css("--page")); // the newest reading of a live curve
  },
};
function knob(ctx, x, y, edge, inside) {
  ctx.save();
  ctx.fillStyle = inside; ctx.strokeStyle = edge; ctx.lineWidth = 3;
  ctx.beginPath(); ctx.arc(x, y, 5, 0, 2 * Math.PI); ctx.fill(); ctx.stroke();
  ctx.restore();
}
/** What is expected at the end of the axis: a dotted line from the newest value, the likely range, and the names of the lines where there is room. */
function goal(c, { from, at, value, lower, upper, color, big, small, names = [] }) {
  const { ctx, chartArea: a, scales: { x, y } } = c, end = x.getPixelForValue(at), level = y.getPixelForValue(value), shade = css(color), stroke = (width, dash, alpha, ...to) => { ctx.lineWidth = width; ctx.setLineDash(dash); ctx.globalAlpha = alpha; ctx.beginPath(); ctx.moveTo(to[0], to[1]); ctx.lineTo(to[2], to[3]); ctx.stroke(); };
  ctx.save();
  ctx.strokeStyle = ctx.fillStyle = shade; ctx.lineCap = "round";
  stroke(2.2, [1, 7], 1, x.getPixelForValue(from), level, end, level);
  if (lower != null && upper != null) stroke(8, [], 0.3, end, y.getPixelForValue(lower), end, y.getPixelForValue(upper));
  ctx.restore();
  knob(ctx, x.getPixelForValue(from), level, shade, css("--page"));
  knob(ctx, end, level, shade, shade);
  if (c.width - a.right < 100) return;
  ctx.save();
  ctx.fillStyle = css("--ink"); ctx.font = `680 21px ${css("--show")}`; ctx.fillText(big, end + 17, level + 1);
  ctx.fillStyle = css("--ink-2"); ctx.font = `600 12px ${css("--font")}`; ctx.fillText(small, end + 17, level + 17);
  for (const n of names) { const p = y.getPixelForValue(n.at); ctx.fillText(n.text, end + 17, n.at > value ? Math.min(p + 4, level - 21) : Math.max(p + 4, level + 35)); } // never on top of each other
  ctx.restore();
}

/** The numbers at an axis have as many decimals as the distance between them needs. */
const tick = (v, i, all) => {
  const step = Math.abs(all.length > 3 ? all[2].value - all[1].value : all.length > 1 ? all[1].value - all[0].value : v), finest = step >= 1 && v % 1 ? Math.abs(v % 1) : step;
  return v === 0 ? "0" : num(v, Math.max(0, Math.min(9, -Math.floor(Math.log10(Number(finest.toPrecision(6)))))));
};

function base({ xTitle, yTitle, xType = "category", phases, zones, now, goal: aim, room = 0, bare = false, crosshair = false, xTicks = {}, yTicks = {}, x = {}, y = {}, tooltip = {}, horizontal = false, grace }) {
  const axis = (title, ticks, extra, grid) => ({
    title: { display: !!title, text: title, color: css("--ink-2"), font: { size: 12, weight: 600 }, padding: 6 }, display: !bare, border: { display: false }, grid: { color: css("--grid"), display: grid, drawTicks: false },
    ticks: { color: css("--ink-2"), font: { size: 12, weight: 500 }, padding: 9, maxRotation: 0, autoSkipPadding: 18, includeBounds: false, ...ticks }, ...extra });
  return {
    animation: calm || bare ? false : { duration: 600, easing: "easeOutQuart" }, transitions: { active: { animation: { duration: calm ? 0 : 130 } }, resize: { animation: { duration: 0 } } },
    responsive: true, maintainAspectRatio: false, indexAxis: horizontal ? "y" : "x", layout: { autoPadding: !bare, padding: bare ? { top: 9, right: 9 } : { top: phases ? 24 : 4, right: room || (now || aim ? 10 : 2) } },
    interaction: crosshair ? { mode: "index", intersect: false } : { mode: "nearest", intersect: false },
    scales: { x: axis(xTitle, horizontal || xType === "linear" ? { callback: tick, ...xTicks } : xTicks, { type: horizontal ? "linear" : xType, ...x }, horizontal), y: axis(yTitle, horizontal ? yTicks : { callback: tick, ...yTicks }, { type: horizontal ? "category" : "linear", ...(grace ? { grace } : {}), ...y }, !horizontal) },
    plugins: {
      legend: { display: false },
      tooltip: { backgroundColor: css("--tip"), titleColor: css("--tip-ink"), bodyColor: css("--tip-ink"), padding: 13, cornerRadius: { topLeft: 3, topRight: 3, bottomLeft: 3, bottomRight: 18 }, caretSize: 0, caretPadding: 12, boxPadding: 6, bodySpacing: 5, titleFont: { size: 14, weight: 650 }, bodyFont: { size: 13.5, weight: 500 }, usePointStyle: true, filter: (i) => !i.dataset.label.startsWith("_"), ...tooltip },
      guides: { phases, zones, crosshair, now, goal: aim },
    },
  };
}

/** Live pages ask for their charts every few seconds. One that would look the same is not drawn again: `what` is all that it shows. */
const same = (canvas, what) => live.get(canvas)?.what === what;
function render(canvas, make, what) {
  place = canvas;
  Chart.defaults.font.family = css("--font");
  for (const [cv, o] of live) if (!cv.isConnected && cv !== canvas) { o.chart.destroy(); live.delete(cv); }
  const cfg = make(), old = live.get(canvas);
  if (old) { old.make = make; old.what = what; old.chart.data = cfg.data; old.chart.options = cfg.options; old.chart.update("none"); return; }
  live.set(canvas, { make, what, chart: new Chart(canvas, { ...cfg, plugins: [guides] }) });
}
export function retheme() { for (const [cv, o] of live) if (cv.isConnected) render(cv, o.make, o.what); else { o.chart.destroy(); live.delete(cv); } }

/** The legend above a chart: every entry is drawn like its series and switches it on and off. entries: [{label, color, key}] */
function legend(canvas, entries) {
  const box = canvas.parentElement, off = switched.get(canvas) || new Set(), shown = entries.filter((e) => !e.label.startsWith("_"));
  switched.set(canvas, off);
  let el = box.previousElementSibling;
  if (shown.length < 2) { el?.remove(); return off; }
  if (!el) { el = h("div", { class: "legend", role: "group", "aria-label": "Series" }); box.before(el); }
  patch(el, shown.map((e) => h("button", { type: "button", "aria-pressed": String(!off.has(e.label)), onclick: (x) => {
    if (!off.delete(e.label)) off.add(e.label);
    x.currentTarget?.setAttribute("aria-pressed", String(!off.has(e.label)));
    const { make, what } = live.get(canvas);
    render(canvas, make, what);
  } }, h("i", { class: `key ${e.key}`, style: { "--c": `var(${e.band || e.color || "--s1"})` } }), e.label)));
  return off;
}
const keyOf = (s) => (s.fill ? "band" : s.only ? s.shape || "dot" : s.points ? `knot ${s.shape === "rectRot" ? "diamond" : ""}` : !s.dash ? "" : s.dash[0] > 3 ? "dash" : "dots");

/** Collapsible table twin of a chart; rows are only built when it is opened. */
function twin(canvas, head, rows) {
  const box = canvas.parentElement;
  let d = box.nextElementSibling;
  if (!d?.classList.contains("data")) { d = h("details", { class: "data" }, h("summary", {}, "Show data"), h("div")); box.after(d); d.addEventListener("toggle", () => d.open && d.build()); }
  d.build = () => d.lastChild.replaceChildren(table(head.map((label, i) => ({ label, num: i > 0, value: (r) => (typeof r[i] === "number" ? sig(r[i], 5) : r[i]) })), rows(), { stack: false }));
  if (d.open) d.build();
}

/** Points of a series on a number axis. A constant one (`across`, for limits) reaches from one end of the axis to the other. */
function xy(s, labels, [from, to]) {
  const pts = s.data.map((y, i) => ({ x: labels[i], y }));
  if (!s.across || !pts.length) return pts;
  if (pts.length === 1) pts.push({ ...pts[0] });
  pts[0].x = from; pts.at(-1).x = to;
  return pts;
}

/** series: [{label, data, color:"--s1", width, dash, points, fill, area, across, column}]; labels are categories or numbers, `range` widens a number axis.
 *  `tones` colours single points (names of colours, one per point), `sizes` are their radii, `zones` hatches the area beyond { lsl, usl }.
 *  A range is a pair: its upper end with a label that starts with "_", then its lower end with `fill`. `column` names a series in the data table.
 *  `area` shades the space under a line, `now` marks the newest reading, `goal` the value expected at the end, `bare` is for small curves without axes whose card already names the value.
 *  `quiet` leaves out the tooltip and the data table: the page has its own for several curves together. */
export function line(canvas, chart) {
  let { labels, series, xTitle, yTitle, phases, zones, numeric = false, range = [], decimals, xLabel, xTicks, y, now = false, goal: aim, bare = false, quiet = false } = chart;
  const ends = [range[0] ?? labels[0] ?? 0, range[1] ?? labels.at(-1) ?? 1], room = aim && canvas.parentElement.clientWidth > 620 ? 142 : 0, what = JSON.stringify([chart, room]); // room for names beside the plot
  if (same(canvas, what)) return;
  const known = series.flatMap((s) => s.data).filter((v) => v != null), lo = known.reduce((a, v) => Math.min(a, v), Infinity), hi = known.reduce((a, v) => Math.max(a, v), -Infinity);
  if (lo >= 0 && lo < (hi - lo) * 0.04) y = { min: 0, ...y }; // the room under the curve never reaches below zero
  const off = legend(canvas, series.map((s) => ({ ...s, key: keyOf(s) }))), show = (v) => (v == null ? "–" : decimals == null ? sig(v, 5) : v.toFixed(decimals));
  const make = () => ({
    type: "line",
    data: { labels, datasets: series.map((s, k) => {
      const color = css(s.color || "--s1");
      return { label: s.label, hidden: off.has(s.label) || (s.label.startsWith("_") && off.has(series[k + 1]?.label)), data: numeric ? xy(s, labels, ends) : s.data, borderColor: s.width === 0 ? "transparent" : color, backgroundColor: s.fill ? (s.band ? veil(css(s.band), 0.17) : css("--band")) : s.area ? fade(color, 0.3, 0.02) : color,
        borderWidth: s.width ?? 2.6, borderDash: s.dash || [], borderJoinStyle: "round", borderCapStyle: s.dash ? "butt" : "round", cubicInterpolationMode: numeric && !s.across ? "monotone" : "default", pointRadius: s.sizes || s.points || 0, pointBackgroundColor: s.tones ? s.tones.map((t) => css(t)) : color, pointBorderColor: s.points && !s.only ? css("--page") : color, pointBorderWidth: s.points > 2 && !s.only ? 1.5 : 0,
        pointHoverRadius: s.width === 0 ? 0 : 5.5, pointHoverBorderWidth: 2, pointHoverBorderColor: css("--page"), pointHoverBackgroundColor: color, pointStyle: s.points ? s.shape || "circle" : s.fill ? "rectRounded" : "circle",
        showLine: !s.only, clip: s.points || now || aim ? 9 : undefined, fill: s.fill || (s.area ? "start" : false), tension: 0, spanGaps: s.spanGaps ?? false, order: s.order ?? 0 };
    }) },
    options: { ...(quiet ? { events: [] } : {}), ...base({ xTitle: xTicks ? null : xTitle, yTitle, phases, zones, now: now && (series[0].color || "--s1"), goal: aim, room, bare, crosshair: true, grace: bare ? "12%" : "6%", xType: numeric ? "linear" : "category", y,
      x: numeric ? { min: ends[0], max: ends[1] } : {}, xTicks,
      tooltip: { callbacks: { title: (i) => (i[0] ? (xLabel ? xLabel(numeric ? i[0].parsed.x : i[0].label) : i[0].label) : ""), label: (i) => ` ${i.dataset.label}: ${show(i.parsed.y)}${series[i.datasetIndex].fill ? ` to ${show(series[i.datasetIndex - 1].data[i.dataIndex])}` : ""}` } } }) },
  });
  render(canvas, make, what);
  if (quiet) return;
  const shown = series.filter((s) => s.column || !s.label.startsWith("_"));
  twin(canvas, [xTitle || "Item", ...shown.map((s) => s.column || s.label)], () => labels.map((l, i) => [String(typeof l === "number" ? sig(l) : l), ...shown.map((s) => s.data[i] ?? null)]));
}

const pen = document.createElement("canvas").getContext("2d");
/** Shortens a name until it fits into so many pixels. */
function fitted(text, px) {
  pen.font = `500 12px ${css("--font")}`;
  let n = text.length, t = text;
  while (n > 1 && pen.measureText(t).width > px) t = `${text.slice(0, --n).trimEnd()}…`;
  return t;
}

/** Horizontal bars; `diverging` colours by sign (raises / lowers), `series` draws several groups: [{label, data, color}]. */
export function bars(canvas, chart) {
  const { labels, data, label, series = [{ label, data, color: "--s1" }], xTitle, diverging = false, names = ["Raises", "Lowers"], horizontal = true, yTitle, format = (v) => sig(v) } = chart, what = JSON.stringify(chart);
  if (same(canvas, what)) return;
  const off = legend(canvas, diverging ? [{ label: names[0], color: "--pos", key: "block" }, { label: names[1], color: "--neg", key: "block" }] : series.map((s) => ({ ...s, key: "block" })));
  const make = () => {
    const room = (c) => Math.max(110, Math.min(260, c.width * 0.42)); // for the names, whatever the size of the chart at the moment
    const name = (t, c) => { const px = room(c), one = fitted(t, px), at = t.indexOf(", "); return one === t || at < 0 || c.height / labels.length < 31 ? one : [t.slice(0, at + 1), fitted(t.slice(at + 2), px)]; };
    const single = !diverging && series.length === 1;
    const set = (l, d, c) => ({ label: l, hidden: off.has(l), data: d, backgroundColor: single ? fade(css(c), 1, 0.45, horizontal) : css(c), hoverBackgroundColor: css(c), borderRadius: horizontal ? 99 : 5, borderSkipped: "start", maxBarThickness: horizontal ? 18 : 36, categoryPercentage: 0.84, barPercentage: 0.88, grouped: false, pointStyle: "rectRounded" });
    const sets = diverging ? [set(names[0], data.map((v) => (v >= 0 ? v : null)), "--pos"), set(names[1], data.map((v) => (v < 0 ? v : null)), "--neg")]
      : series.map((s) => ({ ...set(s.label, s.data, s.color), ...(series.length > 1 ? { grouped: true, maxBarThickness: 12, barPercentage: 0.8 } : {}) }));
    return { type: "bar", data: { labels, datasets: sets }, options: base({ horizontal, xTitle, yTitle,
      yTicks: horizontal ? { callback(v) { return name(this.getLabelForValue(v), this.chart); }, autoSkip: false } : {}, y: horizontal ? { afterFit: (s) => { s.width = Math.min(s.width, room(s.chart) + 14); } } : {},
      tooltip: { filter: (i) => i.raw != null, callbacks: { label: (i) => ` ${i.dataset.label}: ${format(i.raw)}` } } }) };
  };
  if (horizontal) canvas.parentElement.style.setProperty("--rows", labels.length); // narrow charts grow with their rows
  render(canvas, make, what);
  twin(canvas, [horizontal ? "Item" : xTitle || "Item", ...(diverging ? ["Contribution"] : series.map((s) => s.label))], () => labels.map((l, i) => [l, ...(diverging ? [data[i]] : series.map((s) => s.data[i]))]));
}

/** Actual against predicted, with the line of perfect agreement. */
export function scatter(canvas, chart) {
  const { points, xTitle, yTitle, decimals, color = "--s1" } = chart, what = JSON.stringify(chart);
  if (same(canvas, what)) return;
  const all = points.flatMap((p) => [p.x, p.y]), lo = Math.min(...all), hi = Math.max(...all);
  const raw = (hi - lo) / 5 || 1, tens = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 5, 10].find((n) => n * tens >= raw) * tens; // round tick distance
  const min = Math.floor(lo / step) * step, max = Math.ceil(hi / step) * step;
  const off = legend(canvas, [{ label: "Batches", key: "dot", color }, { label: "Perfect prediction", color: "--ink-2", key: "dash" }]);
  const make = () => ({
    type: "scatter",
    data: { datasets: [{ label: "Batches", hidden: off.has("Batches"), data: points, backgroundColor: veil(css(color), 0.82), borderColor: css("--page"), borderWidth: 1.5, pointRadius: 6.5, pointHoverRadius: 10, pointHoverBackgroundColor: css(color), pointHitRadius: 12, clip: 8 },
      { label: "Perfect prediction", hidden: off.has("Perfect prediction"), type: "line", data: [{ x: min, y: min }, { x: max, y: max }], borderColor: css("--ink-2"), borderWidth: 1.2, borderDash: [6, 5], pointRadius: 0, pointHitRadius: 0 }] },
    options: base({ xTitle, yTitle, xType: "linear", x: { min, max, grid: { color: css("--grid"), drawTicks: false } }, y: { min, max }, yTicks: { stepSize: step, callback: (v) => sig(v, 5) }, xTicks: { stepSize: step, callback: (v) => sig(v, 5) },
      tooltip: { filter: (i) => i.datasetIndex === 0, callbacks: { label: (i) => ` ${i.raw.name}: actual ${i.raw.x.toFixed(decimals)}, predicted ${i.raw.y.toFixed(decimals)}` } } }),
  });
  render(canvas, make, what);
  twin(canvas, ["Batch", xTitle, yTitle], () => points.map((p) => [p.name, p.x, p.y]));
}

/** Vertical markers where the phase changes, for numeric x axes. */
export const phaseMarks = (xs, phase) => phase.flatMap((p, i) => (i === 0 || p !== phase[i - 1] ? [{ at: xs[i], name: p }] : []));

/** Get or create a canvas in a sized box, so live refreshes update the chart instead of rebuilding it. */
export function canvasIn(el, cls = "", name = "Chart") {
  let c = el.querySelector("canvas");
  if (!c) { c = h("canvas", { role: "img", "aria-label": name }); el.replaceChildren(h("div", { class: `chart ${cls}` }, c)); }
  c.setAttribute("aria-label", name);
  return c;
}
