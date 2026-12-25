// Small visuals drawn as SVG or plain boxes: forecasts, rings, ranges and progress. They only show values that come from the API.
import { icon, iconFor, toneOf } from "./icons.js";
import { h, num, pct, svg, tag, tile, unit } from "./ui.js";

const within = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

/** Where values lie on the scale of a prediction, from 0 to 1. The scale covers the limits and the likely range, with some room at both ends. */
function scale(p) {
  const all = [p.value, p.lower, p.upper, p.lsl, p.usl].filter((v) => v != null), lo = Math.min(...all), hi = Math.max(...all), pad = (hi - lo) * 0.12 || 1;
  return (v) => within((v - lo + pad) / (hi - lo + 2 * pad), 0, 1);
}

const limits = (p) => p.lsl != null || p.usl != null;
const share = (v) => `${(v * 100).toFixed(2)}%`;
const between = (a, b) => ({ left: share(a), width: share(Math.max(0, b - a)) });
const saying = (p) => `${p.label} ${num(p.value, p.decimals)}${unit(p.unit)}, likely ${num(p.lower, p.decimals)} to ${num(p.upper, p.decimals)}, limits ${p.lsl ?? "none"} to ${p.usl ?? "none"}`;
const remarks = (p) => [p.extrapolation > 0.1 && "Unusual readings: this estimate is less reliable.", p.in_training && "This batch was used for training."].filter(Boolean).join(" ");

/** The likely range and the predicted value on a scale around the limits. */
function range(p) {
  const at = scale(p);
  return limits(p) && h("div", { class: "range", role: "img", "aria-label": saying(p) },
    h("i", { class: "track" }), h("i", { class: "spec", style: between(p.lsl == null ? 0 : at(p.lsl), p.usl == null ? 1 : at(p.usl)) }), h("i", { class: "ci", style: between(at(p.lower ?? p.value), at(p.upper ?? p.value)) }),
    h("i", { class: "mark", style: { left: share(at(p.value)) } }), [p.lsl, p.usl].map((v) => v != null && h("span", { class: "lim", style: { left: share(at(v)) } }, String(v))));
}

/** A predicted value within its limits, as a line of a list. */
export function qualityRow(p, measured) {
  return h("div", { class: "quality line", style: toneOf(p.target) },
    h("div", { class: "top" }, h("span", { class: "name" }, p.label), h("b", {}, num(p.value, p.decimals) + unit(p.unit)), tag(p.status)),
    h("div", { class: "hint" }, `Likely ${num(p.lower, p.decimals)} to ${num(p.upper, p.decimals)}${measured != null ? `, lab result ${num(measured, p.decimals)}` : ""}${remarks(p) && `. ${remarks(p)}`}`), range(p));
}

/** The same in one line, for table cells. */
export function miniRange(p) {
  const at = scale(p);
  return h("span", {}, num(p.value, p.decimals) + unit(p.unit), limits(p) && h("span", { class: "mini", style: toneOf(p.target), title: `Likely ${num(p.lower, p.decimals)} to ${num(p.upper, p.decimals)}, limits ${p.lsl ?? "–"} to ${p.usl ?? "–"}` },
    h("i", { style: between(p.lsl == null ? 0 : at(p.lsl), p.usl == null ? 1 : at(p.usl)) }), h("u", { style: { left: share(at(p.value)) } })));
}

/** A smooth path through all points [x, y]. It never rises above or falls below its neighbours. */
function smooth(pts) {
  const n = pts.length, at = (v) => v.toFixed(2);
  if (n < 3) return pts.map((p, i) => `${i ? "L" : "M"}${at(p[0])} ${at(p[1])}`).join("");
  const steep = pts.slice(1).map((p, i) => (p[1] - pts[i][1]) / (p[0] - pts[i][0] || 1e-6));
  const slope = pts.map((_, i) => (i === 0 ? steep[0] : i === n - 1 ? steep[n - 2] : steep[i - 1] * steep[i] <= 0 ? 0 : (2 * steep[i - 1] * steep[i]) / (steep[i - 1] + steep[i])));
  return pts.map((p, i) => { if (!i) return `M${at(p[0])} ${at(p[1])}`; const q = pts[i - 1], d = (p[0] - q[0]) / 3; return `C${at(q[0] + d)} ${at(q[1] + slope[i - 1] * d)} ${at(p[0] - d)} ${at(p[1] - slope[i] * d)} ${at(p[0])} ${at(p[1])}`; }).join("");
}

/** A forecast from edge to edge of its card: the start of the batch is at the left, its planned end at the right. points: [{progress, value, lower, upper}] */
function wave(points) {
  const all = points.flatMap((p) => [p.lower, p.upper, p.value]).filter((v) => v != null), lo = Math.min(...all), hi = Math.max(...all), last = points.at(-1);
  const x = (p) => within(p.progress, 0, 1) * 100, y = (v) => 12 + ((hi - v) / (hi - lo || 1)) * 74, along = (key) => points.map((p) => [x(p), y(p[key] ?? p.value)]);
  return h("div", { class: "wave", "aria-hidden": "true" }, svg("svg", { viewBox: "0 0 100 100", preserveAspectRatio: "none" },
    svg("path", { class: "area", d: `${smooth(along("upper"))}${smooth(along("lower").reverse()).replace("M", "L")}Z` }), svg("path", { class: "rest", d: `M${x(last)} ${y(last.value)}H100` }), svg("path", { d: smooth(along("value")) })),
    h("i", { style: { left: `clamp(14px, ${x(last)}%, 100% - 14px)`, top: `${y(last.value)}%` } }));
}

/** A large card for one predicted parameter. `way` is how its forecast went so far. */
export function forecastCard(p, { way = [], picked, onpick }) {
  return h("div", { class: `card forecast quality ${p.status}`, style: toneOf(p.target), role: "button", tabindex: "0", "aria-pressed": String(!!picked), "aria-label": `${saying(p)}. Show how it developed`, onclick: onpick, onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onpick(); } } },
    h("div", { class: "top" }, tile(iconFor(p.target, "target"), "own"), h("span", { class: "name" }, p.label), tag(p.status)),
    h("div", { class: "figure" }, num(p.value, p.decimals), unit(p.unit) && h("small", {}, p.unit)),
    h("p", {}, "Likely ", h("b", {}, `${num(p.lower, p.decimals)} to ${num(p.upper, p.decimals)}`)), range(p), remarks(p) && h("p", { class: "note" }, remarks(p)), way.length > 1 ? wave(way) : h("div", { class: "wave" }));
}

/** What stands behind a prediction, as [name, value, explanation]. `model` adds how often its range was right on batches it had not seen. */
export function backing(p, model) {
  const room = Math.min(p.usl == null ? Infinity : p.usl - p.value, p.lsl == null ? Infinity : p.value - p.lsl), level = model?.info.interval_coverage, seen = model?.metrics.coverage;
  return [[level ? `Likely range (${pct(level)})` : "Likely range", `${num(p.lower, p.decimals)} to ${num(p.upper, p.decimals)}${unit(p.unit)}`], Number.isFinite(room) && [room < 0 ? "Outside by" : "Room to the limit", num(Math.abs(room), p.decimals) + unit(p.unit)],
    seen != null && ["Range right on unseen batches", pct(seen), `How often the lab result was inside the predicted range, measured on batches that were kept out of training.${level ? ` The range is built for ${pct(level)}.` : ""}`],
    model && ["Model", `${model.algorithm_label}, version ${model.version}`]].filter(Boolean);
}

/** A tiny curve without axes: points [{value, lower, upper}] with an optional likely range and limits. */
export function spark(points, { lsl, usl, name } = {}) {
  const all = points.flatMap((p) => [p.value, p.lower, p.upper]).concat(lsl, usl).filter((v) => v != null), lo = Math.min(...all), hi = Math.max(...all), n = points.length - 1 || 1;
  const x = (i) => ((i / n) * 100).toFixed(2), y = (v) => (38 - ((v - lo) / (hi - lo || 1)) * 36).toFixed(2), path = (list) => list.map((v, i) => `${i ? "L" : "M"}${x(i)} ${y(v)}`).join("");
  const band = points.every((p) => p.lower != null && p.upper != null) && `${path(points.map((p) => p.upper))}${points.map((p, i) => `L${x(n - i)} ${y(points[n - i].lower)}`).join("")}Z`;
  return svg("svg", { class: "spark", viewBox: "0 0 100 40", preserveAspectRatio: "none", role: "img", "aria-label": name }, band && svg("path", { class: "area", d: band }),
    [lsl, usl].map((v) => v != null && svg("path", { class: "lim", d: `M0 ${y(v)}H100` })), svg("path", { d: path(points.map((p) => p.value)) }));
}

/** A share as a ring with a figure inside. */
export function ring(value, big, small, size = 92) {
  const v = within(value || 0, 0, 1) * 100;
  return h("div", { class: "ring", role: "img", "aria-label": `${big} ${small || ""}`, style: { "--size": `${size}px` } },
    svg("svg", { viewBox: "0 0 100 100" }, svg("circle", { cx: 50, cy: 50, r: 44 }), v > 0 && svg("circle", { class: "on", cx: 50, cy: 50, r: 44, stroke: "url(#brand)", pathLength: 100, "stroke-dashoffset": (100 - v).toFixed(2) })), h("div", {}, h("b", {}, big), small && h("small", {}, small)));
}

/** Parts of a whole: [{n, tone, label}]. */
export const split = (parts) => (parts.some((p) => p.n) ? h("div", { class: "split", role: "img", "aria-label": parts.map((p) => `${p.n} ${p.label}`).join(", ") }, parts.filter((p) => p.n).map((p) => h("i", { class: `t-${p.tone}`, style: { flexGrow: String(p.n) }, title: `${p.n} ${p.label}` }))) : null);

/** One mark per item: [{ok, title}]. */
export const strip = (items) => h("div", { class: "strip" }, items.map((x) => h("i", { class: x.ok ? "t-good" : "t-critical", title: x.title })));

export const bar = (v) => h("div", { class: "bar" }, h("i", { style: { width: share(within(v || 0, 0, 1)) } }));
export const progress = (v, phase) => h("div", { class: "progress" }, bar(v), h("b", {}, pct(v)), phase && h("span", { class: "hint" }, phase));

/** The planned phases, each as wide as its share of the time. `slim` names only the current one. */
export function phaseBar(planned, current, done, slim = false) {
  const total = planned.reduce((a, p) => a + p.planned_minutes, 0), idx = planned.findIndex((p) => p.name === current);
  let before = 0;
  const row = h("div", { class: "phases" }, planned.map((p, i) => {
    const part = p.planned_minutes / total, full = done >= 1 || i < idx, now = i === idx && done < 1, v = full ? 1 : i > idx ? 0 : within((done - before) / part, 0.05, 1);
    before += part;
    return h("div", { class: now ? "now" : null, style: { flex: `${p.planned_minutes} 1 0` }, title: `${p.name}: ${p.planned_minutes} minutes planned` },
      bar(v), !slim && h("div", { class: "name" }, now ? h("i", { class: "dot" }) : full && icon("check"), h("span", {}, p.name)), !slim && h("small", {}, now ? `Phase ${i + 1} of ${planned.length}` : `${p.planned_minutes} min`));
  }));
  return slim ? h("div", { class: "slim" }, row, h("div", { class: "hint" }, done >= 1 ? icon("check") : h("i", { class: "dot" }), idx < 0 ? current || "No phase yet" : [h("strong", {}, current), `Phase ${idx + 1} of ${planned.length}`])) : row;
}

/** How a value moved since the reading before: neutral, because up is not good or bad by itself. */
export const delta = (now, before, d) => { const v = now - before; return h("span", { class: "delta", title: "Change since the previous reading" }, icon(Math.abs(v) < 10 ** -d / 2 ? "minus" : v > 0 ? "arrow-up" : "arrow-down"), num(Math.abs(v), d)); };
