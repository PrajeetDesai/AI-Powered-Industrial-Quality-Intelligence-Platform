import { api, onSignIn } from "./api.js";
import { hueOf, icon, knowParameters } from "./icons.js";
import { $, act, dt, empty, fill, h, poll, refreshMs, skeleton, svg, tag, tile, toast, tone } from "./ui.js";
import { retheme } from "./charts.js";

const NAV = [ // page, full name, name in the menu, icon, what it is for
  ["Overview", [["index", "Executive Dashboard", "Dashboard", "layout-dashboard", "Quality, risk and model health at a glance"], ["batch-monitoring", "Batch Monitoring", "Batch monitoring", "layers", "Every batch from its first reading to the lab result"],
    ["live-prediction", "Live Quality Prediction", "Live prediction", "gauge", "The expected final quality while a batch is still running"]]],
  ["Analysis", [["batch-analysis", "Historical Batch Analysis", "Batch history", "history", "Sensor curves, phases and predictions of one batch"], ["actual-vs-predicted", "Actual vs Predicted", "Actual vs predicted", "target", "How close the predictions came to the lab results"],
    ["anomalies", "Anomaly Detection", "Anomalies", "triangle-alert", "Unusual readings, trends and process deviations"], ["feature-importance", "Feature Importance", "Feature importance", "chart-bar-big", "What drives the predictions, explained with SHAP values"],
    ["model-performance", "Model Performance", "Models", "brain-circuit", "Train, compare and choose the prediction models"]]],
  ["Manage", [["reports", "Reports", "Reports", "file-text", "PDF, Excel, CSV and web reports to download"], ["data-management", "Data Upload and Management", "Data upload", "database", "Import history, connect sensors and follow data versions"],
    ["settings", "Settings", "Settings", "settings", "Quality parameters, sensors, phases and limits"]]],
];
const href = (k) => (k === "index" ? "/" : `/pages/${k}.html`);
const badge = () => h("b", { class: "badge", hidden: true });
const root = document.documentElement;
const store = (key, value) => { try { localStorage.setItem(key, value); } catch { /* not remembered when storage is blocked */ } };

const logo = () => svg("svg", { width: 42, height: 42, viewBox: "0 0 38 38", "aria-hidden": "true" },
  svg("defs", {}, svg("linearGradient", { id: "brand", x1: 0, y1: 0, x2: 1, y2: 1 }, svg("stop", { offset: 0, "stop-color": "#6a4df5" }), svg("stop", { offset: 1, "stop-color": "#b06cf2" }))), // also used by the rings
  svg("rect", { width: 38, height: 38, rx: 12, fill: "url(#brand)" }), svg("path", { d: "M6 22.5h5.8l3.4-9.5 5.6 14.5 3.8-9.8 1.8 4.8h5.6", fill: "none", stroke: "#fff", "stroke-width": 2.6, "stroke-linecap": "round", "stroke-linejoin": "round" }));

function showTheme() {
  const b = $("#theme"), dark = root.dataset.theme === "dark", other = dark ? "Light theme" : "Dark theme";
  if (b) { fill(b, icon(dark ? "sun" : "moon")); b.dataset.tip = other; b.setAttribute("aria-label", other); }
  retheme();
  dispatchEvent(new Event("themechange"));
}
export function setTheme(theme) { root.dataset.theme = theme; store("qs-look", theme); showTheme(); }

// --- signing in ---------------------------------------------------------------------------
let asking = null;
/** Asks for the access key. Requests that need it at the same time share one dialog. */
function askForKey() {
  return (asking ||= new Promise((done) => {
    let signedIn = false;
    const key = h("input", { type: "password", autocomplete: "current-password", required: true }), problem = h("p", { class: "hint", role: "alert" });
    const box = h("dialog", { oncancel: (e) => e.preventDefault(), onclose: () => { if (!signedIn) box.showModal(); } },
      h("form", { onsubmit: async (e) => {
        e.preventDefault();
        const button = e.submitter;
        button.disabled = true;
        problem.textContent = "";
        try {
          await api("/api/session", { method: "POST", body: { key: key.value } });
          signedIn = true; asking = null; box.close(); box.remove(); done();
        } catch (x) { problem.textContent = x.message; button.disabled = false; key.select(); }
      } }, tile("key-round"), h("h2", {}, "Sign in"), h("p", { class: "hint" }, "This installation is protected. Enter its access key."), h("label", { class: "field" }, "Access key", key), problem, h("button", { class: "primary" }, "Sign in")));
    document.body.append(box);
    box.showModal();
  }));
}
onSignIn(askForKey);

// --- notifications ------------------------------------------------------------------------
const SEEN = "qs-seen-anomalies", shown = new Set();
const stored = () => { try { return JSON.parse(localStorage.getItem(SEEN)) || []; } catch { return []; } };
const alertsOf = (batch) => `/pages/anomalies.html${batch ? `?batch=${encodeURIComponent(batch)}` : ""}`;

/** Pops up new anomalies of running batches, each of them once, and counts the open serious ones in the menu. */
async function notifications() {
  const d = await api("/api/anomalies/notifications"), n = d.serious_open, known = stored(), id = (a) => `${a.id} ${a.created_at}`;
  for (const b of document.querySelectorAll(".badge")) { b.hidden = !n; b.textContent = n > 99 ? "99+" : n; b.setAttribute("aria-label", `${n} open high and critical anomalies of running batches`); }
  const fresh = d.items.filter((a) => !shown.has(id(a)) && !known.includes(id(a)));
  if (!fresh.length) return;
  fresh.forEach((a) => shown.add(id(a)));
  store(SEEN, JSON.stringify([...fresh.map(id), ...known].slice(0, 200)));
  const link = (text, batch) => h("a", { href: alertsOf(batch) }, text);
  for (const a of fresh.slice(0, 3)) toast([h("div", { class: "row" }, link(`${a.label}, batch ${a.batch_id}`, a.batch_id), tag(a.severity)), h("div", { class: "hint" }, a.explanation)], false, 12, "triangle-alert");
  if (fresh.length > 3) toast([`${fresh.length - 3} more new anomalies. `, link("Show all")], false, 12, "triangle-alert");
}

/** One anomaly as a line of a list. */
export const alertItem = (a) => h("a", { class: "item", href: alertsOf(a.batch_id) }, tile({ critical: "octagon-alert", high: "triangle-alert", warning: "triangle-alert" }[a.severity], `small ${tone(a.severity)}`),
  h("div", {}, h("b", {}, a.label), ", ", h("span", { class: "nowrap" }, a.batch_id), h("div", { class: "hint" }, `${dt(a.timestamp)}, ${a.method_label}`)), tag(a.severity));

/** A button that opens a small panel. It closes with Escape, with a click elsewhere, or when the focus leaves it. */
function popover(button, panel, onopen) {
  const set = (on) => { panel.hidden = !on; button.setAttribute("aria-expanded", on); if (on) onopen(); };
  const box = h("div", { class: "has-pop", onfocusout: (e) => e.relatedTarget && !box.contains(e.relatedTarget) && set(false) }, button, panel);
  button.addEventListener("click", () => set(panel.hidden));
  document.addEventListener("click", (e) => !box.contains(e.target) && set(false));
  document.addEventListener("keydown", (e) => e.key === "Escape" && set(false));
  set(false);
  return box;
}
function bell() {
  const list = h("div", { class: "list" }), panel = h("div", { class: "pop", hidden: true }, h("header", {}, "Latest open anomalies", h("a", { class: "more", href: alertsOf() }, "Show all", icon("arrow-right"))), list);
  return popover(h("button", { id: "bell", class: "round", "aria-label": "Latest anomalies", "data-tip": "Latest anomalies" }, icon("bell"), badge()), panel, async () => {
    if (!list.childElementCount) fill(list, skeleton("rows"));
    try { const d = await api("/api/anomalies", { query: { acknowledged: false, page_size: 6 } }); fill(list, d.items.length ? d.items.map(alertItem) : empty("No open anomalies.")); } catch (e) { fill(list, empty(e.message)); }
  });
}

/** Finds a batch from any page. */
function finder() {
  let timer, at = -1;
  const input = h("input", { id: "finder", type: "search", placeholder: "Find a batch", autocomplete: "off", role: "combobox", "aria-label": "Find a batch", "aria-expanded": "false", "aria-controls": "found" }), list = h("div", { id: "found", class: "pop", role: "listbox", hidden: true });
  const open = (on) => { list.hidden = !on; input.setAttribute("aria-expanded", on); }, items = () => [...list.querySelectorAll("a")];
  const mark = (i) => { const all = items(); at = all.length ? (i + all.length) % all.length : -1; all.forEach((a, k) => a.setAttribute("aria-selected", String(k === at))); all[at]?.scrollIntoView({ block: "nearest" }); };
  const search = async () => {
    const text = input.value.trim();
    if (!text) return open(false);
    try {
      const d = await api("/api/batches", { query: { search: text, page_size: 7 } });
      if (text !== input.value.trim()) return undefined;
      fill(list, d.items.length ? d.items.map((b) => h("a", { class: "item", role: "option", href: `/pages/batch-analysis.html?batch=${encodeURIComponent(b.batch_id)}` }, h("div", {}, h("b", {}, b.batch_id), h("div", { class: "hint" }, `${b.product || "No product"}, ${dt(b.start_time)}`)), tag(b.status))) : empty("No batch matches."));
      mark(0);
    } catch (e) { fill(list, empty(e.message)); }
    return open(true);
  };
  input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(search, 200); });
  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); mark(at + (e.key === "ArrowDown" ? 1 : -1)); }
    else if (e.key === "Enter") items()[at]?.click();
    else if (e.key === "Escape") { input.value = ""; open(false); input.blur(); }
  });
  document.addEventListener("keydown", (e) => { if (e.key === "/" && !e.ctrlKey && !e.metaKey && !e.target.closest("input,select,textarea,dialog")) { e.preventDefault(); input.focus(); } });
  const box = h("div", { class: "finder", onfocusout: (e) => !box.contains(e.relatedTarget) && setTimeout(() => open(false), 120) }, icon("search"), input, h("kbd", { "aria-hidden": "true" }, "/"), list);
  return box;
}

// --- tooltips -----------------------------------------------------------------------------
/** One tooltip for everything with data-tip. It works with the keyboard and is never cut off by a scrolling box. */
function tooltips() {
  const tip = h("div", { id: "tip", role: "tooltip" });
  let on = null, timer;
  const folded = () => root.dataset.rail === "mini" && innerWidth > 820;
  const hide = () => { clearTimeout(timer); on = null; tip.classList.remove("on"); };
  const show = (el) => {
    const side = el.closest(".rail"), text = el.dataset.tip || (folded() && el.dataset.name);
    if (!text) return;
    on = el;
    clearTimeout(timer);
    timer = setTimeout(() => {
      if (!el.isConnected) return;
      tip.textContent = text;
      const a = el.getBoundingClientRect(), b = tip.getBoundingClientRect(), fit = (v, size, max) => Math.max(8, Math.min(v, max - size - 8));
      const x = side ? a.right + 12 : a.left + a.width / 2 - b.width / 2, y = side ? a.top + a.height / 2 - b.height / 2 : a.top > b.height + 14 ? a.top - b.height - 9 : a.bottom + 9;
      tip.style.transform = `translate(${fit(x, b.width, innerWidth)}px, ${fit(y, b.height, innerHeight)}px)`;
      tip.classList.add("on");
    }, 260);
  };
  document.body.append(tip);
  document.addEventListener("pointerover", (e) => { const el = e.target.closest?.("[data-tip], [data-name]"); if (el !== on) { hide(); if (el && e.pointerType !== "touch") show(el); } });
  document.addEventListener("focusin", (e) => { const el = e.target.closest?.("[data-tip], [data-name]"); if (el && el.matches(":focus-visible")) show(el); });
  for (const type of ["focusout", "pointerdown", "scroll"]) addEventListener(type, hide, true);
}

// --- page frame ---------------------------------------------------------------------------
let lastProblem;
function report(problem) {
  const text = problem?.message;
  if (!text || text === lastProblem) return;
  lastProblem = text;
  toast(`This page ran into a problem: ${text}`, true);
}

/** Icons and placeholders that the pages only name in their markup. */
function decorate(main) {
  for (const i of main.querySelectorAll("i[data-icon]")) { if (i.parentElement.matches(".tile") && hueOf(i.dataset.icon)) i.parentElement.style.setProperty("--tone", hueOf(i.dataset.icon)); i.replaceWith(icon(i.dataset.icon)); }
  for (const c of main.querySelectorAll(".card[data-icon] > header")) c.prepend(tile(c.parentElement.dataset.icon));
  for (const s of main.querySelectorAll("[data-skeleton]")) if (!s.childElementCount) fill(s, skeleton(s.dataset.skeleton));
}

/** Wraps the page's <main> with navigation and title bar. Returns the settings (null if the API is down). */
export async function initPage() {
  const main = $("main"), key = document.body.dataset.page, title = document.title.split(" | ")[0], [, , brief = title, , about] = NAV.flatMap(([, items]) => items).find(([k]) => k === key) || [];
  const open = (v) => { document.body.classList.toggle("nav-open", v); $("#menu").setAttribute("aria-expanded", v); };
  const narrow = matchMedia("(max-width: 1280px)"); // the same as in theme.js; the choice is kept for each of the two
  const fold = h("button", { id: "fold", onclick: () => { root.dataset.rail = root.dataset.rail === "mini" ? "full" : "mini"; store(narrow.matches ? "qs-rail-narrow" : "qs-rail", root.dataset.rail); named(); } }, icon("chevron-left"));
  const named = () => { fold.dataset.tip = root.dataset.rail === "mini" ? "Expand the menu" : "Collapse the menu"; fold.setAttribute("aria-label", fold.dataset.tip); };
  named();
  narrow.addEventListener("change", named);
  const safe = "Read-only: no command is ever sent to plant equipment.", foot = h("footer", {}, h("div", { class: "safe", "data-name": safe }, icon("shield-check"), h("span", {}, safe)));
  const rail = h("aside", { class: "rail", id: "rail" }, fold,
    h("a", { class: "brand", href: "/", "aria-label": "Industrial AI, to the dashboard" }, logo(), h("span", {}, h("b", {}, "Industrial AI"))),
    h("nav", { "aria-label": "Main" }, NAV.map(([g, items]) => [h("span", {}, g), items.map(([k, t, short, i]) => h("a", { href: href(k), "aria-current": k === key ? "page" : null, "aria-label": t, "data-name": t }, icon(i), h("span", { class: "text" }, short), k === "anomalies" && badge()))])), foot);
  const bar = h("header", { class: "topbar" }, h("button", { id: "menu", class: "round", "aria-label": "Open the menu", "aria-expanded": "false", "aria-controls": "rail", onclick: () => open(true) }, icon("menu"), badge()),
    h("div", { class: "where" }, h("div", { class: "title" }, h("h1", {}, h("span", { class: "full" }, title), h("span", { class: "brief" }, brief)), h("span", { class: "demo-tag", tabindex: "0", "data-tip": "All batches, readings and predictions shown here are synthetic. They are not real manufacturing data." }, "Demo data")), h("p", {}, about)), finder(),
    h("span", { class: "pulse", "data-tip": "Connection to the backend" }, h("i", { class: "dot" }), h("span", { class: "on" }, "Connected"), h("span", { class: "off" }, "Offline")), bell(),
    h("button", { id: "theme", class: "round", onclick: () => setTheme(root.dataset.theme === "dark" ? "light" : "dark") }));
  const col = h("div", { class: "main" }, bar, h("div", { class: "offline-bar", role: "alert" }, "Connection to the backend lost. The values below may be out of date."));
  main.id = "content";
  document.body.prepend(h("a", { class: "skip", href: "#content" }, "Skip to the content"), h("div", { class: "app" }, rail, col), h("div", { class: "scrim", onclick: () => open(false) }));
  document.addEventListener("keydown", (e) => e.key === "Escape" && open(false));
  addEventListener("unhandledrejection", (e) => report(e.reason));
  addEventListener("error", (e) => report(e.error));
  decorate(main);
  col.append(main);
  tooltips();
  showTheme();
  const settle = () => bar.classList.toggle("stuck", scrollY > 12); // a slim bar once the page has moved
  addEventListener("scroll", settle, { passive: true });
  settle();
  const font = Promise.race([document.fonts.load("500 12px 'Plus Jakarta Sans'"), new Promise((r) => setTimeout(r, 1000))]); // charts are painted once, so the font has to be there first
  let s;
  try { [s] = await Promise.all([api("/api/settings"), font]); }
  catch (e) {
    main.querySelectorAll(".sk").forEach((x) => x.remove());
    document.body.dataset.blank = ""; // there is nothing to show yet, so one card stands in for the page
    main.prepend(h("section", { class: "card out", role: "alert" }, tile("plug-zap", "t-critical"), h("h2", {}, e.status === 0 ? "No connection to the backend" : "This page could not be loaded"), h("p", {}, e.message),
      e.status === 0 && h("p", { class: "hint" }, "The page opens by itself as soon as the backend answers."), h("button", { class: "primary", onclick: () => location.reload() }, icon("refresh-cw"), "Try again")));
    if (e.status === 0) poll(async () => { await api("/api/health"); location.reload(); }, 5000);
    return null;
  }
  knowParameters(Object.keys(s.config.targets));
  document.body.dataset.scope = s.demo_mode ? "demo" : "production"; // synthetic data is always labelled, next to the title
  if (s.protected) foot.append(h("button", { class: "small", "data-name": "Sign out", "aria-label": "Sign out", onclick: (e) => act(e.target, async () => { await api("/api/session", { method: "DELETE" }); location.reload(); }) }, icon("log-out"), h("span", {}, "Sign out")));
  notifications().catch(() => { /* the next round retries */ });
  poll(notifications, refreshMs(s));
  return s;
}
