// The frame of every page: bar, process line, plant map, scene, sign-in, notifications and tooltips.
import { ahead, api, onSignIn } from "./api.js";
import { retheme } from "./charts.js";
import { icon, knowParameters } from "./icons.js";
import { photo } from "./photos.js";
import { gentle, openScene, say } from "./scene.js";
import { $, act, dt, empty, fill, h, onScreen, poll, refreshMs, skeleton, svg, tag, toast } from "./ui.js";

const NAV = [ // page, full name, short name, icon, what it is for, photo
  ["Overview", [["index", "Executive Dashboard", "Dashboard", "layout-dashboard", "Quality, risk and model health at a glance", "refinery"], ["batch-monitoring", "Batch Monitoring", "Batch monitoring", "layers", "Every batch from its first reading to the lab result", "vessels"],
    ["live-prediction", "Live Quality Prediction", "Live prediction", "gauge", "The expected final quality while a batch is still running", "reaction"]]],
  ["Analysis", [["batch-analysis", "Historical Batch Analysis", "Batch history", "history", "Sensor curves, phases and predictions of one batch", "archive"], ["actual-vs-predicted", "Actual vs Predicted", "Actual vs predicted", "target", "How close the predictions came to the lab results", "laboratory"],
    ["anomalies", "Anomaly Detection", "Anomalies", "triangle-alert", "Unusual readings, trends and process deviations", "flame"], ["feature-importance", "Feature Importance", "Feature importance", "chart-bar-big", "What drives the predictions, explained with SHAP values", "pipes"],
    ["model-performance", "Model Performance", "Models", "brain-circuit", "Train, compare and choose the prediction models", "fan"]]],
  ["Manage", [["reports", "Reports", "Reports", "file-text", "PDF, Excel, CSV and web reports to download", "press"], ["data-management", "Data Upload and Management", "Data upload", "database", "Import history, connect sensors and follow data versions", "hatch"],
    ["settings", "Settings", "Settings", "settings", "Quality parameters, sensors, phases and limits", "handwheel"]]],
];
const STATIONS = NAV.flatMap(([, items]) => items);
const href = (k) => (k === "index" ? "/" : `/pages/${k}.html`);
const badge = () => h("b", { class: "badge", hidden: true });
const root = document.documentElement;
const store = (key, value) => { try { localStorage.setItem(key, value); } catch { /* not remembered when storage is blocked */ } };

/** The sign of an instrument in a flow diagram: a circle, here half full. */
const logo = () => svg("svg", { width: 40, height: 40, viewBox: "0 0 40 40", "aria-hidden": "true" },
  svg("defs", {}, svg("linearGradient", { id: "molten", x1: 0, y1: 0, x2: 1, y2: 0 }, svg("stop", { offset: 0, "stop-color": "#bc3754" }), svg("stop", { offset: 0.55, "stop-color": "#f37819" }), svg("stop", { offset: 1, "stop-color": "#f6d746" })), svg("clipPath", { id: "round" }, svg("circle", { cx: 20, cy: 20, r: 16 }))),
  svg("g", { "clip-path": "url(#round)" }, svg("path", { class: "wave", d: "M-6 21.500c6-4 10-4 17 0s11 4 18 0 11-4 17 0V52H-6Z", fill: "url(#molten)" })), svg("circle", { cx: 20, cy: 20, r: 17, fill: "none", stroke: "currentColor", "stroke-width": 3 }));

function showTheme() {
  const dark = root.dataset.theme === "dark", other = dark ? "Light theme" : "Dark theme";
  for (const b of document.querySelectorAll(".theme")) { fill(b, icon(dark ? "sun" : "moon")); b.dataset.tip = other; b.setAttribute("aria-label", other); }
  retheme();
  dispatchEvent(new Event("themechange"));
}
export function setTheme(theme) {
  const change = () => { root.dataset.theme = theme; store("qs-look", theme); showTheme(); };
  if (gentle || !document.startViewTransition || document.hidden) change(); else document.startViewTransition({ update: change, types: ["theme"] });
}
const themeButton = (id) => h("button", { id, class: "round theme", onclick: () => setTheme(root.dataset.theme === "dark" ? "light" : "dark") });

// --- signing in ---------------------------------------------------------------------------
let asking = null;
/** Asks for the access key. Requests that need it at the same time share one dialog. */
function askForKey() {
  return (asking ||= new Promise((done) => {
    let signedIn = false;
    const key = h("input", { type: "password", autocomplete: "current-password", required: true }), problem = h("p", { class: "hint", role: "alert" });
    const box = h("dialog", { class: "gate", oncancel: (e) => e.preventDefault(), onclose: () => { if (!signedIn) box.showModal(); } }, h("img", { src: photo("gauge", "-s"), alt: "" }),
      h("form", { onsubmit: async (e) => {
        e.preventDefault();
        const button = e.submitter;
        button.disabled = true;
        problem.textContent = "";
        try {
          await api("/api/session", { method: "POST", body: { key: key.value } });
          signedIn = true; asking = null; box.close(); box.remove(); done();
        } catch (x) { problem.textContent = x.message; button.disabled = false; key.select(); }
      } }, h("h2", {}, "Sign in"), h("p", { class: "hint" }, "This installation is protected. Enter its access key."), h("label", { class: "field" }, "Access key", key), problem, h("button", { class: "primary" }, icon("key-round"), "Sign in")));
    document.body.append(box);
    box.showModal();
  }));
}
onSignIn(askForKey);

// --- notifications ------------------------------------------------------------------------
const SEEN = "qs-seen-anomalies", shown = new Set();
const stored = () => { try { return JSON.parse(localStorage.getItem(SEEN)) || []; } catch { return []; } };
const alertsOf = (batch) => `/pages/anomalies.html${batch ? `?batch=${encodeURIComponent(batch)}` : ""}`;

/** Pops up new anomalies of running batches, each of them once, counts the open serious ones and sets the light tower. */
async function notifications() {
  const d = await api("/api/anomalies/notifications"), n = d.serious_open, known = stored(), id = (a) => `${a.id} ${a.created_at}`;
  document.body.dataset.tower = n ? "red" : "green";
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
export const alertItem = (a) => h("a", { class: "item", href: alertsOf(a.batch_id) }, h("i", { class: `lamp t-${a.severity}` }), h("div", {}, h("b", {}, a.label), ", ", h("span", { class: "nowrap" }, a.batch_id), h("div", { class: "hint" }, `${dt(a.timestamp)}, ${a.method_label}`)), tag(a.severity));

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
  return popover(h("button", { id: "bell", class: "round", "aria-label": "Latest anomalies", "data-tip": "Latest anomalies. The lamp is red while a running batch has a serious open one." }, h("span", { class: "tower", "aria-hidden": "true" }, h("i"), h("i"), h("i")), badge()), panel, async () => {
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
    else if (e.key === "Escape" && input.value) { e.preventDefault(); input.value = ""; open(false); }
    else if (e.key === "Escape") input.blur();
  });
  document.addEventListener("keydown", (e) => { if (e.key === "/" && !e.ctrlKey && !e.metaKey && !e.target.closest("input,select,textarea,dialog")) { e.preventDefault(); if (input.closest("dialog:not([open])")) $("#menu").click(); input.focus(); } });
  const box = h("div", { class: "finder", onfocusout: (e) => !box.contains(e.relatedTarget) && setTimeout(() => open(false), 120) }, icon("search"), input, h("kbd", { "aria-hidden": "true" }, "/"), list);
  return box;
}

// --- tooltips -----------------------------------------------------------------------------
/** One tooltip for everything with data-tip. It works with the keyboard and is never cut off by a scrolling box. */
function tooltips() {
  const tip = h("div", { id: "tip", role: "tooltip" });
  let on = null, timer;
  const hide = () => { clearTimeout(timer); on = null; tip.classList.remove("on"); };
  const show = (el) => {
    const text = el.dataset.tip;
    if (!text) return;
    on = el;
    clearTimeout(timer);
    timer = setTimeout(() => {
      if (!el.isConnected) return;
      const home = el.closest("dialog") || document.body; // a dialog covers everything outside it
      if (tip.parentElement !== home) home.append(tip);
      tip.textContent = text;
      const a = el.getBoundingClientRect(), b = tip.getBoundingClientRect(), fit = (v, size, max) => Math.max(8, Math.min(v, max - size - 8));
      tip.style.transform = `translate(${fit(a.left + a.width / 2 - b.width / 2, b.width, innerWidth)}px, ${fit(a.top > b.height + 14 ? a.top - b.height - 9 : a.bottom + 9, b.height, innerHeight)}px)`;
      tip.classList.add("on");
    }, 220);
  };
  document.body.append(tip);
  document.addEventListener("pointerover", (e) => { const el = e.target.closest?.("[data-tip]"); if (el !== on) { hide(); if (el && e.pointerType !== "touch") show(el); } });
  document.addEventListener("focusin", (e) => { const el = e.target.closest?.("[data-tip]"); if (el && el.matches(":focus-visible")) show(el); });
  for (const type of ["focusout", "pointerdown", "scroll"]) addEventListener(type, hide, true);
}

// --- the ways through the plant --------------------------------------------------------------
const HEAT = ["#5b2a8c", "#7d2480", "#932667", "#ad3059", "#c4404b", "#dd513a", "#e8652a", "#f37819", "#f98f12", "#fca50a", "#f6d746"];
/** All pages as stations of one pipe. What lies behind the current station is hot. A mouse gets a preview of every station. */
function processLine(at) {
  const peek = h("div", { class: "peek", "aria-hidden": "true" }), hop = (to, text, sign) => { const s = STATIONS[(to + STATIONS.length) % STATIONS.length]; return h("a", { class: "hop", href: href(s[0]), "aria-label": `${text}: ${s[1]}` }, icon(sign)); };
  const line = h("ol", {}, STATIONS.map(([k, name, short, sign], i) => h("li", { class: i < at ? "past" : i === at ? "here" : null, style: { "--c": HEAT[i] } },
    h("a", { href: href(k), "aria-label": name, "aria-current": i === at ? "page" : null, "data-at": i, onclick: (e) => { if (i === at && innerWidth <= 760) { e.preventDefault(); $("#menu").click(); } } }, icon(sign), h("span", {}, short), k === "anomalies" && badge()))));
  const dock = h("nav", { class: "dock", "aria-label": "Pages" }, hop(at - 1, "Previous page", "chevron-left"), line, hop(at + 1, "Next page", "chevron-right"), peek);
  line.addEventListener("pointerover", (e) => {
    const a = e.target.closest("a");
    if (!a || e.pointerType === "touch") return;
    const [, name, , , about, pic] = STATIONS[a.dataset.at], box = dock.getBoundingClientRect(), b = a.getBoundingClientRect(), x = Math.max(12, Math.min(b.left + b.width / 2 - 134, innerWidth - 280)) - box.left;
    fill(peek, h("img", { src: photo(pic, "-s"), alt: "" }), h("b", {}, name), h("small", {}, about));
    peek.style.left = `${x}px`;
    peek.classList.add("on");
    new Image().src = photo(pic); // the big one is there when the page opens
  });
  dock.addEventListener("pointerleave", () => peek.classList.remove("on"));
  let last = 0;
  addEventListener("scroll", () => {
    const y = scrollY, end = innerHeight + y > document.body.scrollHeight - 260;
    if (Math.abs(y - last) < 10 && !end) return;
    dock.classList.toggle("away", y > last && y > 240 && !end); // makes room while reading on
    last = y;
  }, { passive: true });
  return dock;
}

/** The full menu: all pages in large type, with a picture of the one under the pointer. */
function plantMap(key, foot) {
  const img = h("img", { alt: "" }), name = h("b"), about = h("p"), look = (s) => { img.src = photo(s[5], "-s"); name.textContent = s[1]; about.textContent = s[4]; };
  const top = h("div", { class: "top" }, h("a", { class: "brand", href: "/", "aria-label": "Industrial AI, to the dashboard" }, logo(), h("span", {}, "Industrial AI")), h("button", { class: "round", "aria-label": "Close the menu", onclick: () => box.close() }, icon("x")));
  const box = h("dialog", { id: "map", class: "map", "aria-label": "Menu", onclose: () => $("#menu").setAttribute("aria-expanded", "false") }, h("div", { class: "inside" }, top,
    h("nav", { "aria-label": "Main" }, NAV.map(([group, items]) => h("div", {}, h("h2", {}, group), h("ul", {}, items.map((s) => h("li", {}, h("a", { href: href(s[0]), "aria-current": s[0] === key ? "page" : null, onpointerenter: () => look(s), onfocus: () => look(s), onclick: (e) => { if (s[0] === key) { e.preventDefault(); box.close(); scrollTo({ top: 0 }); } } }, s[1], s[0] === "anomalies" && badge()))))))),
    h("div", { class: "view", "aria-hidden": "true" }, img, h("div", {}, name, about)), foot));
  look(STATIONS.find((s) => s[0] === key) || STATIONS[0]);
  return box;
}

const onward = ([k, name, , , , pic]) => h("a", { class: "onward", href: href(k) }, h("img", { src: photo(pic), alt: "", loading: "lazy" }), h("img", { src: photo(pic, "-heat"), alt: "", loading: "lazy" }), h("span", {}, "Next station"), h("strong", {}, name, icon("arrow-right")));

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
  for (const i of main.querySelectorAll("i[data-icon]")) i.replaceWith(icon(i.dataset.icon));
  for (const s of main.querySelectorAll("[data-skeleton]")) if (!s.childElementCount) fill(s, skeleton(s.dataset.skeleton));
}

/** Sections glide into place when they come into sight. They are complete before that, so nothing depends on it. */
function glide(main) {
  if (gentle) return;
  const see = new IntersectionObserver((seen) => seen.forEach((e) => {
    if (!e.isIntersecting) return;
    see.unobserve(e.target);
    if (e.boundingClientRect.top > innerHeight * 0.4) e.target.animate([{ transform: "translateY(46px)" }, { transform: "none" }], { duration: 900, easing: "cubic-bezier(.16, 1, .3, 1)" });
  }), { rootMargin: "0px 0px 60px 0px" });
  for (const part of main.querySelectorAll(".bay > *, .onward strong")) see.observe(part);
}

/** Puts the frame around the page's <main>. Returns the settings (null if the API is down). */
export async function initPage() {
  ahead("/api/settings"); // the answer comes while the frame is built
  const main = $("main"), key = document.body.dataset.page, title = document.title.split(" | ")[0], at = STATIONS.findIndex(([k]) => k === key), scene = $(".scene", main);
  const foot = h("footer", {}, h("div", { class: "safe" }, icon("shield-check"), h("span", {}, "Read-only: no command is ever sent to plant equipment.")), themeButton(null)), map = plantMap(key, foot), search = finder();
  const bar = h("header", { class: "topbar" }, h("a", { class: "brand", href: "/", "aria-label": "Industrial AI, to the dashboard" }, logo(), h("span", {}, "Industrial AI")), h("span", { class: "where", "aria-hidden": "true" }, title), h("span", { class: "gap" }),
    h("span", { class: "demo-tag", tabindex: "0", "data-tip": "All batches, readings and predictions shown here are synthetic. They are not real manufacturing data." }, "Demo data"),
    h("span", { class: "pulse", "data-tip": "Connection to the backend" }, h("i", { class: "lamp" }), h("span", { class: "on" }, "Connected"), h("span", { class: "off" }, "Offline")), bell(), themeButton("theme"),
    h("button", { id: "menu", class: "open-map", "aria-label": "Menu", "aria-haspopup": "dialog", "aria-expanded": "false", onclick: (e) => { map.showModal(); e.currentTarget?.setAttribute("aria-expanded", "true"); } }, h("i"), "Menu"));
  const narrow = matchMedia("(max-width: 1000px)"), house = () => (narrow.matches ? $(".top button", map).before(search) : $(".gap", bar).after(search)); // small windows find batches in the menu
  narrow.addEventListener("change", house);
  house();
  main.id = "content";
  main.append(onward(STATIONS[(at + 1) % STATIONS.length]));
  document.body.prepend(h("a", { class: "skip", href: "#content" }, "Skip to the content"), bar, h("div", { class: "offline-bar", role: "alert" }, "Connection to the backend lost. The values below may be out of date."));
  document.body.append(processLine(at), map);
  addEventListener("unhandledrejection", (e) => report(e.reason));
  addEventListener("error", (e) => report(e.error));
  decorate(main);
  openScene(scene);
  glide(main);
  tooltips();
  showTheme();
  const voice = $(".voice", scene), settle = () => bar.classList.toggle("stuck", scrollY > voice.offsetTop - 84); // the bar gets a background before the headline slides under it
  addEventListener("scroll", settle, { passive: true });
  requestAnimationFrame(settle);
  const fonts = Promise.race([Promise.all([document.fonts.load("500 12px Archivo"), document.fonts.load("650 20px Anybody")]), new Promise((r) => setTimeout(r, 1000))]); // charts are painted once, so the fonts have to be there first
  let s;
  try { [s] = await Promise.all([api("/api/settings"), fonts]); }
  catch (e) {
    main.querySelectorAll(".sk").forEach((x) => x.remove());
    document.body.dataset.blank = ""; // there is nothing to show yet
    say(e.status === 0 ? "No connection to the backend." : "This page could not be loaded.");
    $(".voice", main).append(h("div", { class: "aside", role: "alert" }, h("p", {}, e.message), e.status === 0 && h("p", {}, "The page opens by itself as soon as the backend answers."), h("button", { class: "primary", onclick: () => location.reload() }, icon("refresh-cw"), "Try again")));
    if (e.status === 0) poll(async () => { await api("/api/health"); location.reload(); }, 5000);
    return null;
  }
  knowParameters(Object.keys(s.config.targets));
  document.body.dataset.scope = s.demo_mode ? "demo" : "production"; // synthetic data is always labelled, in the bar of every page
  if (s.protected) foot.append(h("button", { class: "small", onclick: (e) => act(e.target, async () => { await api("/api/session", { method: "DELETE" }); location.reload(); }) }, icon("log-out"), "Sign out"));
  onScreen.then(() => { notifications().catch(() => { /* the next round retries */ }); poll(notifications, refreshMs(s)); }); // a message counts as seen, so it has to wait for somebody who can see it
  return s;
}
