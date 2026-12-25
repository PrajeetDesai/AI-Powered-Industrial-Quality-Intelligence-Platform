// Small DOM helpers. Text always goes in as text nodes, so uploaded names can never inject markup.
import { icon } from "./icons.js";

export const $ = (sel, root = document) => root.querySelector(sel);

const flat = (children) => children.flat(Infinity).filter((c) => c != null && c !== false).map((c) => (c instanceof Node ? c : document.createTextNode(String(c))));
const fire = (e) => e.currentTarget._on?.[e.type]?.(e);

export function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) { (el._on ||= {})[k.slice(2)] = v; el.addEventListener(k.slice(2), fire); }
    else if (k === "class") el.className = v;
    else if (k === "style") for (const [p, x] of Object.entries(v)) (p.startsWith("--") ? el.style.setProperty(p, x) : (el.style[p] = x));
    else if (k === "title") { el.dataset.tip = v; el.setAttribute("aria-description", v); } // shown by the tooltip in layout.js
    else if (k in el && typeof v !== "string") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...flat(children));
  return el;
}

export function svg(tag, attrs = {}, ...children) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null) el.setAttribute(k, v);
  el.append(...flat(children));
  return el;
}

export const fill = (el, ...children) => { el.replaceChildren(...flat(children)); return el; };

/** Like fill, but only touches what changed. Live values move instead of being rebuilt, and hover, focus and scroll positions survive a refresh. */
export const patch = (el, ...children) => { sync(el, flat(children)); return el; };
function sync(el, next) {
  const now = [...el.childNodes];
  next.forEach((n, i) => {
    const o = now[i];
    if (!o) el.append(n);
    else if (o.nodeName !== n.nodeName || o.classList?.contains("sk")) o.replaceWith(n);
    else if (o.nodeType === Node.TEXT_NODE) { if (o.data !== n.data) o.data = n.data; }
    else if (!o._busy) {
      for (const a of [...o.attributes]) if (!n.hasAttribute(a.name)) o.removeAttribute(a.name);
      for (const a of n.attributes) if (o.getAttribute(a.name) !== a.value) o.setAttribute(a.name, a.value);
      for (const type of Object.keys(n._on || {})) if (!o._on?.[type]) o.addEventListener(type, fire);
      o._on = n._on;
      sync(o, [...n.childNodes]);
    }
  });
  now.slice(next.length).forEach((o) => o.remove());
}

// --- formatting ---------------------------------------------------------------------------
// Written out here, because the first call of the browser's own functions for this takes longer than all the rest of the text on a page.
const two = (n) => String(n).padStart(2, "0"), MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sept", "Oct", "Nov", "Dec"];
const round = (v, d) => { const text = String(Math.abs(v)); return (Number(text.includes("e") ? v.toFixed(d) : Math.sign(v) * `${Math.round(`${text}e${d}`)}e-${d}`) || 0).toFixed(d); }; // 1.005 becomes 1.01, and there is no minus before a zero
/** 12345.6 becomes "12,345.6". */
export const group = (v) => String(v).replace(/^(-?)(\d+)/, (_, sign, n) => sign + n.replace(/\B(?=(\d{3})+$)/g, ","));
export const num = (v, d = 2) => (v == null || !Number.isFinite(v) ? "–" : group(round(v, d)));
export const sig = (v, n = 4) => (v == null || !Number.isFinite(v) ? "–" : group(Number(round(Number(v.toPrecision(n)), 6))));
export const pct = (v, d = 0) => (v == null ? "–" : `${(v * 100).toFixed(d)}%`);
/** "5 Dec" */
export const day = (v) => { const t = new Date(v); return `${t.getDate()} ${MONTHS[t.getMonth()]}`; };
/** "05 Dec 2026, 14:46", or only the time */
export const dt = (v, withDate = true) => {
  if (!v) return "–";
  const t = new Date(v), time = `${two(t.getHours())}:${two(t.getMinutes())}`;
  return withDate ? `${two(t.getDate())} ${MONTHS[t.getMonth()]} ${t.getFullYear()}, ${time}` : time;
};
export const unit = (u) => (u && u !== "pH" && u !== "SG" ? ` ${u}` : "");
/** A name inside a sentence: "Final pH" becomes "final pH", abbreviations stay as they are. */
export const low = (t) => (/^[A-Z][a-z]/.test(t) ? t[0].toLowerCase() + t.slice(1) : t);
export const count = (n, one, many = `${one}s`) => `${group(n)} ${n === 1 ? one : many}`;
/** Minutes as "3 h 45 min". */
export const span = (minutes) => { const m = Math.max(0, Math.round(minutes)); return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ""}`; };

// --- status labels ------------------------------------------------------------------------
const STATUS = {
  good: ["good", "Good"],
  in_spec: ["good", "In spec"], at_risk: ["warning", "At risk"], out_of_spec: ["critical", "Out of spec"], no_spec: ["", "No limits set"],
  running: ["info", "Running"], completed: ["good", "Completed"], warning: ["warning", "Warning"], high: ["high", "High"], critical: ["critical", "Critical"],
  uploaded: ["info", "Not processed"], processed: ["good", "Processed"], failed: ["critical", "Failed"], queued: ["info", "Queued"],
};
export const tag = (key, text) => { const [c, t] = STATUS[key] || ["", key]; return h("span", { class: `tag ${c}` }, h("i", { class: "lamp" }), text || t); };
export const plain = (text, title) => h("span", { class: "tag plain", title }, text);
const RANK = ["no_spec", "in_spec", "at_risk", "out_of_spec"];
export const worst = (list) => list.reduce((a, p) => (RANK.indexOf(p.status) > RANK.indexOf(a) ? p.status : a), list[0]?.status);
export const forecast = (list) => { const w = worst(list); return tag(w, { in_spec: "Forecast in spec", at_risk: "Forecast at risk", out_of_spec: "Forecast out of spec" }[w]); };

// --- building blocks ----------------------------------------------------------------------
/** A larger icon for messages. A status class like "t-critical" gives it a colour. */
export const tile = (name, cls = "") => h("span", { class: `tile ${cls}` }, icon(name));

/** columns: [{label, value: row => text|Node, num, cls}]. On phones each row becomes a small card, unless `stack` is off. */
export function table(columns, rows, { onRow, selected, empty: none = "Nothing to show.", stack = true, cls = "" } = {}) {
  if (!rows.length) return empty(none);
  const body = rows.map((r) => h("tr", {
    class: selected?.(r) ? "selected" : null, tabindex: onRow ? "0" : null, onclick: onRow && ((e) => { if (!e.target.closest("button,a,input,select")) onRow(r); }),
    onkeydown: onRow && ((e) => { if (e.key === "Enter" && e.target === e.currentTarget) onRow(r); }),
  }, columns.map((c) => h("td", { class: [c.num && "num", c.cls].filter(Boolean).join(" ") || null, "data-label": c.label }, c.value(r) ?? "–"))));
  return h("div", { class: `table-wrap ${stack ? "stack" : ""} ${cls}` }, h("table", {}, h("thead", {}, h("tr", {}, columns.map((c) => h("th", { class: c.num ? "num" : null, scope: "col" }, c.label)))), h("tbody", {}, body)));
}

export const empty = (text, ...actions) => h("div", { class: "empty" }, tile("inbox"), h("p", {}, text), ...actions);
export const notice = (kind, ...content) => h("div", { class: `notice ${kind}` }, icon({ warning: "triangle-alert", critical: "octagon-alert", good: "circle-check" }[kind] || "info"), h("div", {}, ...content));
/** A key figure. `extra` is a small visual under it, `tone` one of good, warning, high, critical, info. */
export const stat = (label, value, note, { small, tone: t = "", extra } = {}) => h("div", { class: `figure ${t && `t-${t}`}` },
  h("div", { class: "label" }, label), h("div", { class: "value" }, value, small && h("small", {}, ` ${small.trim()}`)), note && h("div", { class: "note" }, note), extra && h("div", { class: "extra" }, extra));

/** Grey placeholders while the first data is on its way. */
export function skeleton(kind) {
  const some = (n, cls) => Array.from({ length: n }, () => h("div", { class: `sk ${cls}` }));
  return { stats: () => some(4, "short"), rows: () => some(5, "line"), chart: () => some(1, "block") }[kind]();
}

export function toast(content, isError = false, seconds = isError ? 9 : 4.5, sign = isError ? "octagon-alert" : "circle-check") {
  let box = $("#toasts");
  if (!box) { box = h("div", { id: "toasts", role: "status", "aria-live": "polite" }); document.body.append(box); }
  const t = h("div", { class: `toast ${isError ? "error" : sign === "circle-check" ? "" : "alert"}`, title: "Click to close", onclick: () => t.remove() }, icon(sign), h("div", {}, content));
  if ([...box.children].some((x) => x.textContent === t.textContent)) return;
  box.append(t);
  setTimeout(() => t.remove(), seconds * 1000);
}

/** Asks before something is deleted or replaced. Resolves to true or false. */
export function ask(title, text, yes = "Delete", danger = true, no = "Cancel") {
  return new Promise((done) => {
    const box = h("dialog", { class: "ask", onclose: () => { box.remove(); done(box.returnValue === "yes"); }, onclick: (e) => e.target === box && box.close("no") },
      h("form", { method: "dialog" }, tile(danger ? "trash-2" : "circle-help", danger ? "t-critical" : ""), h("h2", {}, title), text && h("p", { class: "hint" }, text),
        h("div", { class: "row" }, h("button", { value: "no" }, no), h("button", { value: "yes", class: `primary ${danger ? "danger" : ""}` }, yes))));
    document.body.append(box);
    box.showModal();
  });
}

/** Run an action from a button: disables it while running and reports failures. The click may come from the icon inside it. */
export async function act(target, fn) {
  const btn = target.closest?.("button, .btn") || target, slow = setTimeout(() => btn.classList.add("working"), 180);
  btn.disabled = btn._busy = true;
  try { return await fn(); } catch (e) { toast(e.message, true); return undefined; } finally { clearTimeout(slow); btn.classList.remove("working"); btn.disabled = btn._busy = false; }
}

/** An action that asks first: question is [title, text, yes]. */
export const sure = async (target, question, fn) => (await ask(...question)) && act(target, fn);

/** Load into a container; keeps the old content dimmed while refreshing and shows errors in place. */
export async function load(el, fn) {
  el.classList.add("busy");
  try { const out = await fn(); if (out) fill(el, out); } catch (e) { fill(el, notice(e.status === 404 || e.status === 409 ? "" : "critical", e.message)); } finally { el.classList.remove("busy"); el.querySelectorAll(":scope > .sk").forEach((x) => x.remove()); }
}

/** Resolves as soon as the page is on screen. The browser may load a page before it is opened, for example while somebody types its address. */
export const onScreen = new Promise((go) => { if (document.prerendering) document.addEventListener("prerenderingchange", go, { once: true }); else go(); });

/** Repeat while the page is visible; a slow call never overlaps the next one. A page that was out of sight catches up as soon as it is seen again. */
export function poll(fn, ms) {
  let stop = false;
  (async () => {
    while (!stop) {
      await new Promise((r) => setTimeout(r, ms));
      if (document.hidden) await new Promise((r) => document.addEventListener("visibilitychange", r, { once: true }));
      if (!stop) try { await fn(); } catch { /* the next round retries */ }
    }
  })();
  return () => { stop = true; };
}

/** How often live pages refresh, from the settings. `times` slows down the parts that change less often. */
export const refreshMs = (settings, times = 1) => (settings?.live.refresh_seconds ?? 5) * 1000 * times;

/** Shows the choices of a select as a row of pills. The select stays in the page and keeps the value; `paint` gives a pill its colour. */
export function pills(select, name, paint) {
  const box = h("div", { class: "pills", role: "group", "aria-label": name });
  const draw = () => patch(box, [...select.options].map((o) => h("button", { type: "button", "aria-pressed": String(o.value === select.value), style: paint ? paint(o.value) : {}, onclick: () => { select.value = o.value; select.dispatchEvent(new Event("change", { bubbles: true })); } }, paint && h("i"), o.text)));
  select.addEventListener("change", draw);
  new MutationObserver(draw).observe(select, { childList: true });
  select.hidden = true;
  select.after(box);
  draw();
  return draw;
}

export const options = (list, chosen, all) => [all && h("option", { value: "" }, all), ...list.map(([v, t]) => h("option", { value: v, selected: String(v) === String(chosen ?? "") }, t))];

export function pager(d, go) {
  const last = Math.max(1, Math.ceil(d.total / d.page_size));
  return h("div", { class: "pager" }, h("span", {}, `${group(d.total)} in total, page ${d.page} of ${last}`),
    h("button", { type: "button", class: "small", disabled: d.page <= 1, onclick: () => go(d.page - 1) }, icon("chevron-left"), "Previous"), h("button", { type: "button", class: "small", disabled: d.page >= last, onclick: () => go(d.page + 1) }, "Next", icon("chevron-right")));
}

/** Shown next to predictions whose readings contain a critical anomaly; the interval does not cover such faults. */
export const doubt = (b) => b.suspect?.length > 0 && notice("warning", `Critical anomaly in ${b.suspect.join(", ")}: check these readings before relying on the prediction.`);

export const param = (k) => new URLSearchParams(location.search).get(k);
export const longId = (id) => (id.length > 16 ? "long" : null); // IDs given by the platform are long: they may wrap or get smaller
export const batchLink = (id) => h("a", { class: longId(id), href: `/pages/batch-analysis.html?batch=${encodeURIComponent(id)}` }, id);
/** The number of open anomalies of a batch, as a link to them. */
export const anomalyLink = (id, n) => h("a", { href: `/pages/anomalies.html?batch=${encodeURIComponent(id)}` }, `${n} open`);
