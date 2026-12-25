// Small visuals drawn as SVG or plain boxes: ranges, pipes, tanks, heat pictures and flows. They only show values that come from the API.
import { icon, toneOf } from "./icons.js";
import { h, num, pct, svg, tag, unit } from "./ui.js";

const within = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const share = (v) => `${(v * 100).toFixed(2)}%`;

// --- heat: how close a value is to a limit ---------------------------------------------------
const SCALE = ["#160b39", "#420a68", "#6a176e", "#932667", "#bc3754", "#dd513a", "#f37819", "#fca50a", "#f6d746", "#fcffa4"].map((c) => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16)));
/** A colour of the heat scale for a number from 0 (cold) to 1 (hot). */
export function heat(t) {
  const x = within(t, 0, 1) * (SCALE.length - 1), i = Math.min(SCALE.length - 2, Math.floor(x)), f = x - i;
  return `rgb(${SCALE[i].map((v, k) => Math.round(v + (SCALE[i + 1][k] - v) * f)).join(" ")})`;
}
/** 0 in the middle between the limits, 1 on a limit, more outside. null without limits. With a single limit only inside or outside is known. */
export function closeness(v, lsl, usl) {
  if (v == null || (lsl == null && usl == null)) return null;
  if (lsl == null || usl == null) return (usl != null ? v > usl : v < lsl) ? 1.2 : 0.4;
  return Math.abs(v - (lsl + usl) / 2) / ((usl - lsl) / 2 || 1);
}
/** The place of a closeness on the heat scale: calm values are dark, a limit is orange, and what lies outside is yellow. */
export const warmth = (c) => (c == null ? 0.12 : c <= 1 ? 0.14 + c * 0.56 : Math.min(0.98, 0.84 + (c - 1) * 0.2));
/** The warmest value of a list of predictions or lab results. */
export const hottest = (list) => list.reduce((a, p) => Math.max(a, closeness(p.value, p.lsl, p.usl) ?? 0), 0);

// --- a value between its limits -----------------------------------------------------------------
/** Where values lie on the scale of a prediction, from 0 to 1. The scale covers the limits and the likely range, with some room at both ends. */
function scale(p) {
  const all = [p.value, p.lower, p.upper, p.lsl, p.usl].filter((v) => v != null), lo = Math.min(...all), hi = Math.max(...all), pad = (hi - lo) * 0.14 || 1;
  return (v) => within((v - lo + pad) / (hi - lo + 2 * pad), 0, 1);
}
const limits = (p) => p.lsl != null || p.usl != null;
const between = (a, b) => ({ left: share(a), width: share(Math.max(0, b - a)) });
const saying = (p) => `${p.label} ${num(p.value, p.decimals)}${unit(p.unit)}${p.lower != null ? `, likely ${num(p.lower, p.decimals)} to ${num(p.upper, p.decimals)}` : ""}, limits ${p.lsl ?? "none"} to ${p.usl ?? "none"}`;
export const remarks = (p) => [p.extrapolation > 0.1 && "Unusual readings: this estimate is less reliable.", p.in_training && "This batch was used for training."].filter(Boolean).join(" ");

/** The likely range and the value on a scale around the limits. Outside the limits the scale is hatched. */
export function range(p) {
  const at = scale(p), lo = p.lsl == null ? 0 : at(p.lsl), hi = p.usl == null ? 1 : at(p.usl);
  return limits(p) && h("div", { class: "range", role: "img", "aria-label": saying(p) },
    p.lsl != null && h("i", { class: "out", style: between(0, lo) }), h("i", { class: "spec", style: between(lo, hi) }), p.usl != null && h("i", { class: "out", style: between(hi, 1) }), p.lower != null && h("i", { class: "ci", style: between(at(p.lower), at(p.upper)) }),
    h("i", { class: "mark", style: { left: share(at(p.value)) } }), [p.lsl, p.usl].map((v) => v != null && h("span", { class: "lim", style: { left: share(at(v)) } }, String(v))));
}

/** A predicted value within its limits, as a line of a list. */
export function qualityRow(p, measured) {
  return h("div", { class: "quality", style: toneOf(p.target) },
    h("div", { class: "top" }, h("span", { class: "name" }, p.label), h("b", {}, num(p.value, p.decimals) + unit(p.unit)), tag(p.status)),
    h("div", { class: "hint" }, `Likely ${num(p.lower, p.decimals)} to ${num(p.upper, p.decimals)}${measured != null ? `, lab result ${num(measured, p.decimals)}` : ""}${remarks(p) && `. ${remarks(p)}`}`), range(p));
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

/** Parts of a whole: [{n, tone, label}]. */
export const split = (parts) => (parts.some((p) => p.n) ? h("div", { class: "split", role: "img", "aria-label": parts.map((p) => `${p.n} ${p.label}`).join(", ") }, parts.filter((p) => p.n).map((p) => h("i", { class: `t-${p.tone}`, style: { flexGrow: String(p.n) }, title: `${p.n} ${p.label}` }))) : null);

/** One lamp per item: [{ok, title}]. */
export const strip = (items) => h("div", { class: "strip" }, items.map((x) => h("i", { class: x.ok ? "t-good" : "t-critical", title: x.title })));

export const bar = (v) => h("div", { class: "bar" }, h("i", { style: { width: share(within(v || 0, 0, 1)) } }));
export const progress = (v, phase) => h("div", { class: "progress" }, bar(v), h("b", {}, pct(v)), phase && h("span", { class: "hint" }, phase));

/** A figure that is filled up to its own share, like a glass: 0.93 is almost full. */
export const filled = (text, v) => h("span", { class: "filled", style: { "--full": share(within(v ?? 0, 0, 1)) } }, text);

// --- a batch as a pipe ----------------------------------------------------------------------------
/** The planned phases as pieces of one pipe, each as long as its share of the time. It is filled with melt up to the present moment. `slim` names only the current phase. */
export function phaseBar(planned, current, done, slim = false) {
  const total = planned.reduce((a, p) => a + p.planned_minutes, 0) || 1, idx = planned.findIndex((p) => p.name === current), full = done >= 1;
  let before = 0;
  const pieces = planned.map((p, i) => { const from = before / total; before += p.planned_minutes; return { ...p, i, from, to: before / total }; });
  const here = pieces[idx], at = full ? 1 : here ? within(done, here.from + 0.006, here.to) : within(done, 0, 1); // the front always lies inside the current phase
  return h("div", { class: `pipe ${slim ? "slim" : ""} ${full ? "full" : ""}`, style: { "--at": share(at) } },
    h("div", { class: "tube", role: "img", "aria-label": `${pct(done)} complete, ${full ? "all phases done" : current || "no phase yet"}` }, h("i", { class: "melt" }), pieces.slice(1).map((p) => h("i", { class: "seam", style: { left: share(p.from) } })), !full && h("i", { class: "front" })),
    slim ? h("div", { class: "hint" }, idx < 0 ? current || "No phase yet" : [h("strong", {}, current), `, phase ${idx + 1} of ${planned.length}`])
      : h("div", { class: "names" }, pieces.map((p) => h("div", { class: p.i === idx && !full ? "now" : full || p.i < idx ? "done" : null, style: { flex: `${p.planned_minutes} 1 0` }, title: `${p.name}: ${p.planned_minutes} minutes planned` }, h("span", {}, p.name), h("small", {}, `${p.planned_minutes} min`)))));
}

/** A small glass tank. The level is the progress of the batch, the colour shows how close the forecast is to a limit. */
export function tank(level, warm, label) {
  const hot = heat(warmth(warm)), top = heat(Math.min(1, warmth(warm) + 0.2));
  return h("div", { class: "tank", role: "img", "aria-label": label, style: { "--level": share(within(level, 0.04, 1)), "--hot": hot, "--top": top } }, h("i", { class: "neck" }),
    h("div", { class: "glass" }, h("div", { class: "fluid" }, svg("svg", { viewBox: "0 0 240 12", preserveAspectRatio: "none" }, svg("path", { d: "M0 6c20-7 40-7 60 0s40 7 60 0 40-7 60 0 40 7 60 0v7H0Z" }))), h("i", { class: "rod" }), h("i", { class: "shine" })));
}

/** How a value moved since the reading before: neutral, because up is not good or bad by itself. */
export const delta = (now, before, d) => { const v = now - before; return h("span", { class: "delta", title: "Change since the previous reading" }, icon(Math.abs(v) < 10 ** -d / 2 ? "minus" : v > 0 ? "arrow-up" : "arrow-down"), num(Math.abs(v), d)); };

// --- heat pictures ------------------------------------------------------------------------------------
/** One stripe per item, like the rings of a tree: [{ id, warm, title }]. A click calls `pick`. The same choice is possible with the keyboard in the field next to it. */
export function stripes(items, chosen, pick) {
  return h("div", { class: "stripes", role: "img", "aria-label": `${items.length} batches, coloured by how close their results are to a limit`, onclick: (e) => { const id = e.target.dataset?.id; if (id) pick(id); } },
    items.map((x) => h("i", { "data-id": x.id, class: x.id === chosen ? "on" : null, style: { background: x.warm == null ? "#3a3741" : heat(warmth(x.warm)) }, title: x.title })));
}

/** A thermogram: rows and columns of counts. rows: [{ key, label }], cols: [{ label }], at(row, col) gives { n, title, hot (0 to 1), on } */
export function thermogram(rows, cols, at, pick) {
  return h("div", { class: "thermo", style: { "--cols": cols.length } }, rows.map((r, i) => [h("button", { type: "button", class: "row-name", title: `Show only ${r.label}`, onclick: () => pick(r) }, r.label),
    h("div", { class: "cells", role: "img", "aria-label": r.saying }, cols.map((c, k) => { const v = at(i, k); return h("i", { style: { background: v.n ? heat(0.22 + v.hot * 0.74) : null }, class: v.n ? null : "none", title: v.title, onclick: v.n ? () => pick(r, c) : null }); }))]),
    h("span"), h("div", { class: "scale-x" }, cols.map((c) => h("span", {}, c.mark || ""))));
}

/** Pipes from sources (left) to outlets (right). from, to: [{ label }], flows: [{ a, b, v, color, title }] with v as the share of the outlet. */
export function rivers(from, to, flows, name) {
  const W = 1000, H = Math.max(380, from.length * 74), gap = 16, wide = 220, right = W - 230, sum = (k, i) => flows.filter((f) => f[k] === i).reduce((s, f) => s + f.v, 0);
  const all = flows.reduce((s, f) => s + f.v, 0) || 1, kl = (H - gap * (from.length - 1)) / all, kr = (H * 0.9 - gap * 3 * (to.length - 1)) / all, k = Math.min(kl, kr);
  const lay = (list, key, space) => { const size = list.map((_, i) => Math.max(3, sum(key, i) * k)), used = size.reduce((a, v) => a + v, 0), pad = space ?? (H - used) / Math.max(1, list.length - 1); let y = (H - used - pad * (list.length - 1)) / 2; return size.map((s) => { const at = y; y += s + pad; return { y: at, s, next: at }; }); };
  const L = lay(from, "a", Math.max(gap, (H - all * k) / Math.max(1, from.length - 1))), R = lay(to, "b", Math.max(gap * 3, (H * 0.86 - all * k) / Math.max(1, to.length - 1)));
  const curves = [...flows].sort((p, q) => p.a - q.a || p.b - q.b).filter((f) => f.v > 0.001).map((f) => {
    const s = Math.max(1.4, f.v * k), y1 = L[f.a].next + s / 2, y2 = R[f.b].next + s / 2, m = (wide + right) / 2;
    L[f.a].next += s; R[f.b].next += s;
    const d = `M${wide} ${y1.toFixed(1)}C${m} ${y1.toFixed(1)} ${m} ${y2.toFixed(1)} ${right} ${y2.toFixed(1)}`;
    return svg("g", { class: "river", "data-a": f.a, "data-b": f.b, "data-tip": f.title, style: `--tone:var(${f.color})` }, svg("path", { d, "stroke-width": s.toFixed(1) }), s > 5 && svg("path", { class: "drift", d, "stroke-width": Math.min(5, s * 0.22).toFixed(1) }));
  });
  const text = (x, y, anchor, big, small) => svg("text", { x, y, "text-anchor": anchor }, svg("tspan", { class: "big" }, big), small && svg("tspan", { class: "small", x, dy: 21 }, small));
  return svg("svg", { class: "rivers", viewBox: `0 -12 ${W} ${H + 24}`, role: "img", "aria-label": name }, curves,
    from.map((f, i) => svg("g", { class: "end" }, svg("rect", { x: wide - 9, y: L[i].y.toFixed(1), width: 9, height: L[i].s.toFixed(1) }), text(wide - 22, (L[i].y + L[i].s / 2 + (f.note ? -3 : 5)).toFixed(1), "end", f.label, f.note))),
    to.map((t, i) => svg("g", { class: "end", style: `--tone:var(${t.color})` }, svg("rect", { x: right, y: R[i].y.toFixed(1), width: 9, height: R[i].s.toFixed(1) }), text(right + 22, (R[i].y + R[i].s / 2 + (t.note ? -3 : 5)).toFixed(1), "start", t.label, t.note))));
}

/** The way from the average prediction to the prediction of one batch: every feature pushes the value up or down. parts: [{ label, note, v, text }] */
export function pushes(start, parts, end, { from, to, show, name }) {
  let at = start;
  const steps = parts.map((p) => { const a = at; at += p.v; return { ...p, a, b: at }; }), all = [start, end, ...steps.map((s) => s.b)], lo = Math.min(...all), hi = Math.max(...all), pad = (hi - lo) * 0.05 || 1, x = (v) => (v - lo + pad) / (hi - lo + 2 * pad);
  const mark = (label, v, cls) => h("li", { class: `mark ${cls}` }, h("span", { class: "what" }, label), h("span", { class: "rail" }, h("i", { class: "dot", style: { left: share(x(v)) } })), h("b", {}, show(v)));
  return h("ol", { class: "pushes", "aria-label": name }, mark(from, start, "from"), steps.map((s) => h("li", { class: s.v >= 0 ? "up" : "down", title: `${s.label}: ${s.text}, from ${show(s.a)} to ${show(s.b)}` }, h("span", { class: "what" }, s.label, s.note && h("small", {}, s.note)),
    h("span", { class: "rail" }, h("i", { class: "push", style: between(x(Math.min(s.a, s.b)), x(Math.max(s.a, s.b))) }), h("i", { class: "fall", style: { left: share(x(s.b)) } })), h("b", {}, s.text))), mark(to, end, "to"));
}
