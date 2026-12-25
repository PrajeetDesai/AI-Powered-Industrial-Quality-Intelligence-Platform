import { ahead, api } from "../core/api.js";
import { icon, iconFor } from "../core/icons.js";
import { initPage, setTheme } from "../core/layout.js";
import { photo, PHOTOS } from "../core/photos.js";
import { say, setMotion } from "../core/scene.js";
import { $, act, dt, fill, h, load, options, sure, table, tag, toast } from "../core/ui.js";

ahead("/api/system");
const settings = await initPage(), root = $("#config"), state = h("p", { class: "hint", role: "status" }, "Changes take effect when you save.");
let cfg = settings?.config;

const changed = () => { state.textContent = "You have unsaved changes."; };
const input = (obj, key, { type = "number", ...rest } = {}) => h("input", { type, step: "any", value: String(obj[key] ?? ""), ...rest, oninput: (e) => { obj[key] = type === "number" ? (e.target.value === "" ? null : Number(e.target.value)) : e.target.value; } });
const aliases = (obj) => h("input", { type: "text", value: obj.aliases.join(", "), "aria-label": "Other names", class: "long", oninput: (e) => { obj.aliases = e.target.value.split(",").map((s) => s.trim()).filter(Boolean); } });
const drawer = (id, title, about, ...body) => h("section", { class: "drawer", id }, h("header", {}, h("h2", {}, title), h("p", {}, about)), ...body);
const W = { class: "slim" };

function keyed(group, columns, blank) {
  const add = h("input", { type: "text", placeholder: "new_key", pattern: "[a-z][a-z0-9_]*", "aria-label": "Key of the new entry", class: "new-key" });
  return [table([{ label: "Key", value: ([k]) => h("div", { class: "row tight nowrap" }, icon(iconFor(k, group === "targets" ? "target" : "activity")), h("code", {}, k)) }, ...columns, { label: "Other column names", value: ([, o]) => aliases(o), cls: "long" },
    { label: "", value: ([k, o]) => h("button", { type: "button", class: "small danger", "aria-label": `Remove ${o.label}`, title: `Remove ${o.label}`, onclick: (e) => { if (Object.keys(cfg[group]).length < 2) return toast("At least one entry is needed.", true); return sure(e.target, [`Remove ${o.label}?`, "Stored values stay in the database but are no longer shown.", "Remove"], () => { delete cfg[group][k]; draw(); changed(); }); } }, icon("trash-2")) }], Object.entries(cfg[group]), { cls: group === "targets" ? "fit-l" : "fit-m" }),
    h("div", { class: "row tight after" }, add, h("button", { type: "button", class: "small", onclick: () => { const k = add.value.trim(); if (!/^[a-z][a-z0-9_]{0,39}$/.test(k) || cfg.sensors[k] || cfg.targets[k]) return toast("Use a new key with lowercase letters, digits and underscores.", true); cfg[group][k] = { label: k.replaceAll("_", " "), unit: "", aliases: [], ...blank }; draw(); changed(); return undefined; } }, icon("plus"), "Add"))];
}

const numbers = (obj, labels) => h("div", { class: "form-grid" }, Object.entries(labels).map(([k, t]) => h("label", { class: "field" }, t, input(obj, k))));

function draw() {
  const again = () => { draw(); changed(); };
  fill(root,
    drawer("targets", "Quality parameters", "What the models predict. The limits decide what counts as in spec; the valid range rejects typing errors.", ...keyed("targets", [{ label: "Name", value: ([, o]) => input(o, "label", { type: "text", required: true }) }, { label: "Unit", value: ([, o]) => input(o, "unit", { type: "text", ...W }) }, { label: "Lower limit", value: ([, o]) => input(o, "lsl", W) }, { label: "Upper limit", value: ([, o]) => input(o, "usl", W) },
      { label: "Valid from", value: ([, o]) => input(o, "valid_min", { ...W, required: true }) }, { label: "Valid to", value: ([, o]) => input(o, "valid_max", { ...W, required: true }) }, { label: "Decimals", value: ([, o]) => input(o, "decimals", { ...W, min: 0, max: 6 }) }], { lsl: null, usl: null, valid_min: 0, valid_max: 100, decimals: 2 })),
    drawer("sensors", "Sensors", "Readings outside the possible range are reported as sensor faults and ignored by the models.", ...keyed("sensors", [{ label: "Name", value: ([, o]) => input(o, "label", { type: "text", required: true }) }, { label: "Unit", value: ([, o]) => input(o, "unit", { type: "text", ...W }) }, { label: "Possible from", value: ([, o]) => input(o, "min", { ...W, required: true }) }, { label: "Possible to", value: ([, o]) => input(o, "max", { ...W, required: true }) }], { min: 0, max: 100 })),
    drawer("phases", "Production phases", "In process order. Planned times drive progress and assign a phase when the data has none. Set the phases before importing: stored readings keep the phase they were imported with.", table([{ label: "Order", value: (p) => cfg.phases.indexOf(p) + 1 }, { label: "Name", value: (p) => input(p, "name", { type: "text", required: true }) }, { label: "Planned minutes", value: (p) => input(p, "planned_minutes", { ...W, required: true, min: 0 }) }, { label: "Other names", value: (p) => aliases(p), cls: "long" },
      { label: "", value: (p) => h("div", { class: "row tight end" }, h("button", { type: "button", class: "small", disabled: cfg.phases.indexOf(p) === 0, onclick: () => { const i = cfg.phases.indexOf(p); cfg.phases.splice(i, 1); cfg.phases.splice(i - 1, 0, p); again(); } }, icon("arrow-up"), "Move up"), h("button", { type: "button", class: "small danger", "aria-label": `Remove ${p.name}`, title: `Remove ${p.name}`, disabled: cfg.phases.length < 2, onclick: () => { cfg.phases.splice(cfg.phases.indexOf(p), 1); again(); } }, icon("trash-2"))) }], cfg.phases),
      h("div", { class: "after" }, h("button", { type: "button", class: "small", onclick: () => { cfg.phases.push({ name: `Phase ${cfg.phases.length + 1}`, planned_minutes: 30, aliases: [] }); again(); } }, icon("plus"), "Add phase"))),
    drawer("recognition", "Batch recognition", "Used when readings arrive without a batch ID. A new batch starts when the process returns to the first phase, when the product changes, or after a longer pause.", numbers(cfg.identification, { gap_minutes: "Longest pause inside a batch (minutes)" })),
    drawer("cleaning", "Data cleaning", "Applied to a copy when features are built. Stored readings never change.", numbers(cfg.preprocessing, { forward_fill_limit: "Fill gaps up to (readings)", spike_window: "Spike check window (readings)", spike_sigma: "Spike threshold (times normal step)", rolling_window: "Rolling window (readings)" })),
    drawer("anomaly", "Anomaly detection", "Distances are in sigma from the usual profile of completed batches.", numbers(cfg.anomaly, { z_warning: "Warning from (sigma)", z_high: "High from (sigma)", z_critical: "Critical from (sigma)", change_z: "Change within batch (sigma)", shift_z: "Shift level (sigma)", shift_points: "Shift length (readings)", trend_points: "Trend length (readings)", contamination: "Isolation Forest share of outliers", min_batches: "Batches needed for a baseline" })),
    drawer("training", "Model training", "Changes apply to the next training. Existing models keep the settings they were trained with.", numbers(cfg.training, { cv_folds: "Validation folds", test_fraction: "Share of newest batches held out", min_batches: "Batches needed", min_batches_lstm: "Batches needed for the LSTM", snapshots_per_phase: "Snapshots per phase", sequence_steps: "LSTM time steps", lstm_epochs: "LSTM epochs (maximum)", interval_coverage: "Prediction interval coverage" })),
    h("div", { class: "savebar" }, state, h("button", { type: "button", onclick: (e) => sure(e.target, ["Restore the default settings?", "All process settings are replaced with the defaults.", "Restore"], async () => { cfg = (await api("/api/settings/reset", { method: "POST" })).config; draw(); state.textContent = "The defaults are in use."; toast("Default settings restored."); }) }, icon("rotate-ccw"), "Restore defaults"), h("button", { class: "primary" }, icon("check"), "Save settings")));
}

root.addEventListener("input", changed);
root.addEventListener("submit", (e) => { e.preventDefault(); act(e.submitter, async () => { cfg = (await api("/api/settings/config", { method: "PUT", body: cfg })).config; draw(); state.textContent = "All changes are saved."; toast("Settings saved."); }); });

function view() {
  const page = document.documentElement.dataset, preview = (key, text) => h("button", { type: "button", class: `preview ${key}`, "data-look": key, onclick: () => setTheme(key) }, h("img", { src: photo("handwheel", "-s"), alt: "" }), h("span", { class: "lines", "aria-hidden": "true" }, h("i"), h("i"), h("i")), h("b", {}, text));
  const looks = h("div", { class: "previews", role: "group", "aria-label": "Appearance" }, preview("dark", "Dark"), preview("light", "Light"));
  const mark = () => { for (const b of looks.children) b.setAttribute("aria-pressed", String(b.dataset.look === page.theme)); };
  const motion = (key, text, about) => h("label", { class: "choice" }, h("input", { type: "radio", name: "motion", value: key, checked: page.motion === key, onchange: () => setMotion(key) }), h("i", { class: "dot" }), h("span", {}, h("b", {}, text), h("small", {}, about)));
  addEventListener("themechange", mark);
  mark();
  fill($("#view"), looks, h("h3", {}, "Motion"), h("div", { class: "choices", id: "motion", role: "radiogroup", "aria-label": "Motion" }, motion("full", "Full", "Everything moves: embers, heat scans and page changes"), motion("gentle", "Calm", "Nothing moves by itself. The fastest choice for computers without a graphics card"), motion("off", "None", "Not even buttons and menus move")));
}

function live() {
  const seconds = h("input", { type: "number", min: 1, max: 300, step: 1, required: true, value: String(settings.live.refresh_seconds) });
  const level = h("select", {}, options([["all", "All anomalies"], ["high", "High and critical"], ["critical", "Critical only"], ["off", "None"]], settings.live.notify_severity));
  fill($("#live"), h("form", { class: "filters", onsubmit: (e) => { e.preventDefault(); act(e.submitter, async () => { await api("/api/settings/live", { method: "PUT", body: { refresh_seconds: Number(seconds.value), notify_severity: level.value } }); toast("Saved. Every page uses this from the next time it is opened."); }); } },
    h("label", { class: "field" }, "Refresh live pages every (seconds)", seconds), h("label", { class: "field grow" }, "Notify about new anomalies in running batches", level), h("button", { class: "primary" }, "Save")));
}

async function system() {
  const s = await api("/api/system"), rows = [["Plant access", s.note], ["Access to the platform", s.protected ? "Access key required" : "This computer only, no access key"], ["Log file", s.log_file], ["Python", s.python], ["Platform", `${s.platform}, ${s.cpu_threads} CPU threads`], ["LSTM runtime", s.keras_backend ? `Keras on ${s.keras_backend}` : Object.keys(s.keras_attempts).length ? `Not available: ${Object.entries(s.keras_attempts).map(([k, v]) => `${k} ${v}`).join("; ")}` : "Checked at the first training"], ["Libraries", Object.entries(s.packages).filter(([, v]) => v).map(([k, v]) => `${k} ${v}`).join(", ")]];
  return [h("dl", { class: "kv" }, rows.map(([k, v]) => [h("dt", {}, k), h("dd", {}, v)])), h("h3", {}, "Latest problems since the start"),
    s.recent_problems.length ? table([{ label: "Time", value: (p) => dt(p.time), cls: "nowrap" }, { label: "Level", value: (p) => tag(p.level === "warning" ? "warning" : "critical", p.level === "warning" ? "Warning" : "Error") }, { label: "Message", value: (p) => p.message, cls: "wide" }], s.recent_problems) : h("p", { class: "hint" }, "None. Every warning and error is also written to the log file."),
    h("h3", {}, "Photographs"), h("p", { class: "hint" }, "Symbol pictures under free licences. None of them shows the plant whose data is on a page. All were cropped and colour graded."),
    h("details", { class: "data" }, h("summary", {}, "Show the authors"), h("ul", { class: "credits" }, Object.values(PHOTOS).map(([what, who, licence, url]) => h("li", {}, h("a", { href: url, target: "_blank", rel: "noopener" }, what), ` ${who}, ${licence}`))))];
}

if (cfg) {
  say("Set the limits. The platform does the rest.");
  view(); live(); draw(); load($("#system"), system);
  const parts = [["look", "Appearance"], ["updates", "Updates"], ["targets", "Quality parameters"], ["sensors", "Sensors"], ["phases", "Phases"], ["recognition", "Batch recognition"], ["cleaning", "Data cleaning"], ["anomaly", "Anomalies"], ["training", "Model training"], ["about", "System"]];
  fill($("#jump"), parts.map(([id, text]) => h("a", { href: `#${id}` }, text)));
  const mark = () => { const here = parts.findLast(([id]) => $(`#${id}`).getBoundingClientRect().top < innerHeight * 0.4) || parts[0]; for (const a of $("#jump").children) { const on = a.hash === `#${here[0]}`; a.toggleAttribute("aria-current", on); if (on && innerWidth <= 1180) $("#jump").scrollTo({ left: a.offsetLeft - 40 }); } }; // the section on screen
  addEventListener("scroll", mark, { passive: true });
  mark();
}
