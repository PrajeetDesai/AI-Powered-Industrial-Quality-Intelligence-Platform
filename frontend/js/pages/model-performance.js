import { api } from "../core/api.js";
import { bars, canvasIn } from "../core/charts.js";
import { icon, iconFor, toneOf } from "../core/icons.js";
import { initPage } from "../core/layout.js";
import { $, act, count, dt, empty, fill, h, load, notice, num, options, param, pct, sure, table, tag, tile, toast, unit } from "../core/ui.js";
import { bar } from "../core/visuals.js";

const settings = await initPage(), cfg = settings?.config, target = $("#target");
const name = (t) => cfg.targets[t]?.label || t;
const ABOUT = { ridge: ["trending-up", "Linear baseline to beat"], random_forest: ["git-branch", "Average of many decision trees"], xgboost: ["zap", "Boosted decision trees"], catboost: ["layers", "Boosted trees with symmetric splits"], lstm: ["brain-circuit", "Neural network that reads the sensor curves in order"] };
let watching = false, labels = {};

async function trainForm() {
  const r = await api("/api/models/readiness"), ready = r.targets.some((t) => t.ready);
  labels = Object.fromEntries(r.algorithms.map((a) => [a.key, a.label]));
  const choice = (group, value, on, sign, text, note, off = false) => h("label", { class: "choice", style: group === "t" ? toneOf(value) : {} }, h("input", { type: "checkbox", name: group, value, checked: on && !off, disabled: off }), h("span", {}, h("b", {}, text), h("small", {}, note)), tile(sign, group === "t" ? "small own" : "small")), answer = h("div");
  const start = async (force) => {
    const got = (n) => [...f.querySelectorAll(`input[name=${n}]:checked`)].map((i) => i.value);
    if (!got("t").length || !got("a").length) throw new Error("Choose at least one parameter and one algorithm.");
    const d = await api("/api/models/train", { method: "POST", body: { targets: got("t"), algorithms: got("a"), force } });
    if (d.up_to_date) { fill(answer, h("div", { class: "after" }, notice("good", h("div", {}, d.message), h("p", { class: "row" }, h("button", { type: "button", class: "small", onclick: (e) => act(e.target, () => start(true)) }, "Train again anyway"))))); return; }
    fill(answer);
    toast("Training started. You can leave this page; it continues in the background.");
    await watch();
  };
  const f = h("form", { onsubmit: (e) => { e.preventDefault(); act(e.submitter, () => start(false)); } },
    h("h3", {}, "Parameters"), h("div", { class: "choices" }, r.targets.map((t) => choice("t", t.target, true, iconFor(t.target, "target"), t.label, `${count(t.batches, "labelled batch", "labelled batches")}${t.up_to_date ? ", up to date" : ""}`, !t.ready))),
    h("h3", {}, "Algorithms"), h("div", { class: "choices" }, r.algorithms.map((a) => choice("a", a.key, r.default_algorithms.includes(a.key), ...(ABOUT[a.key] ? [ABOUT[a.key][0], a.label, ABOUT[a.key][1]] : ["cpu", a.label, ""])))),
    h("div", { class: "row after" }, h("button", { class: "primary", disabled: !ready }, icon("play"), "Start training"), !ready && h("a", { href: "/pages/data-management.html" }, "Add more data"),
      h("p", { class: "hint grow" }, `Training needs ${r.min_batches} completed batches with lab results, the LSTM ${r.min_batches_lstm}. Older batches train the models and the newest ones test them, so no future information leaks in. Models that already used the same data and settings are kept.`)), answer);
  return f;
}

function jobView(j) {
  if (!j) return null;
  if (j.status === "running" || j.status === "queued") return h("div", { class: "after panel" }, h("div", { class: "row" }, tag(j.status), h("span", { class: "grow" }, j.message), h("strong", {}, `${Math.round(j.progress)}%`)), h("div", { class: "after" }, bar(j.progress / 100)));
  if (j.status === "failed") return h("div", { class: "after" }, notice("critical", `Training failed: ${j.error || "unknown reason"}`));
  const notes = [...Object.entries(j.result.skipped).map(([t, m]) => `${name(t)}: ${m}`), ...Object.entries(j.result.targets).flatMap(([t, r]) => Object.entries(r.notes).map(([a, m]) => `${name(t)}, ${labels[a] || a}: ${m}`))];
  return notes.length ? h("div", { class: "after" }, notice("warning", h("div", {}, "Last training finished with notes:"), notes.map((n) => h("div", {}, n)))) : null;
}

async function jobs() {
  const list = await api("/api/models/jobs");
  const took = (j) => { const s = (new Date(j.finished_at) - new Date(j.created_at)) / 1000; return s < 90 ? `${num(s, 0)} s` : `${num(s / 60, 0)} min`; };
  const done = (j) => [...Object.entries(j.result.targets).map(([t, r]) => `${name(t)}: ${labels[r.best] || r.best}`), ...Object.entries(j.result.current || {}).map(([t, v]) => `${name(t)}: version ${v} kept`)].join(", ");
  fill($("#jobs"), table([{ label: "Started", value: (j) => dt(j.created_at), cls: "nowrap" }, { label: "Status", value: (j) => tag(j.status) }, { label: "Duration", num: true, value: (j) => (j.finished_at ? took(j) : "–") },
    { label: "Data version", num: true, value: (j) => j.result?.data_version ?? "–" }, { label: "Selected models", value: (j) => (j.result ? done(j) : j.error || j.message), cls: "wide" }], list, { empty: "No training has run yet.", cls: "fit-m" }));
  fill($("#job"), jobView(list[0]) || []);
  return list[0];
}

const fitTag = (m) => { const o = m.info.overfitting; return o ? h("span", { title: o.text }, tag({ low: "good", moderate: "warning", high: "high" }[o.level] || "", { low: "Low", moderate: "Moderate", high: "High" }[o.level] || "Unknown")) : "Not checked"; };
const use = (m) => h("button", { class: "small", onclick: (e) => act(e.target, async () => { await api(`/api/models/${m.id}/activate`, { method: "POST" }); toast(`${m.algorithm_label} version ${m.version} is now used for ${m.target_label}.`); await load($("#compare"), compare); }) }, "Use this model");
const remove = (m) => h("button", { class: "small danger", onclick: (e) => sure(e.target, [`Delete ${m.algorithm_label} version ${m.version}?`, `This model for ${m.target_label} and its evaluation are removed.`], async () => { await api(`/api/models/${m.id}`, { method: "DELETE" }); toast("Model deleted."); await load($("#compare"), compare); }) }, icon("trash-2"), "Delete");

async function compare() {
  const wanted = target.value, all = await api("/api/models", { query: { target: wanted } }), t = cfg.targets[wanted], k = t.decimals + 2, u = unit(t.unit) && ` (${t.unit})`;
  if (wanted !== target.value) return undefined; // another parameter was chosen meanwhile
  if (!all.length) { for (const el of ["#rmse", "#phase", "#versions"]) fill($(el), empty("No models yet.")); return empty("No model has been trained for this parameter."); }
  const active = all.find((m) => m.active), top = Math.max(...all.map((m) => m.version)), run = all.filter((m) => m.version === top), part = (f) => run.map((m) => f(m.metrics)?.rmse ?? null);
  bars(canvasIn($("#rmse"), "tall", "RMSE by algorithm on training, validation and holdout batches"), { labels: run.map((m) => m.algorithm_label), xTitle: `RMSE${u}`, series: [...(run.some((m) => m.metrics.train) ? [{ label: "Training batches", data: part((x) => x.train), color: "--s1" }] : []),
    { label: "Validation batches", data: part((x) => x.cv), color: "--s2" }, { label: "Holdout batches", data: part((x) => x.test_partial), color: "--s3" }] });
  if (active) bars(canvasIn($("#phase"), "tall", "Holdout RMSE by phase"), { horizontal: false, labels: Object.keys(active.metrics.by_phase), data: Object.values(active.metrics.by_phase).map((x) => x.rmse), label: "Holdout RMSE", xTitle: "Phase of the prediction", yTitle: `RMSE${u}` });
  else fill($("#phase"), empty("No model of this parameter is in use."));
  const errors = [{ label: "Validation RMSE", num: true, value: (m) => num(m.metrics.cv.rmse, k) }, { label: "Holdout RMSE", num: true, value: (m) => num(m.metrics.test_partial.rmse, k) }, { label: "Complete batch MAE", num: true, value: (m) => num(m.metrics.test.mae, k) },
    { label: "Complete batch RMSE", num: true, value: (m) => num(m.metrics.test.rmse, k) }, { label: "Complete batch R²", num: true, value: (m) => num(m.metrics.test.r2, 3) }];
  fill($("#versions"), table([{ label: "Version", num: true, value: (m) => m.version }, { label: "Algorithm", value: (m) => m.algorithm_label, cls: "nowrap" }, { label: "Trained", value: (m) => dt(m.created_at), cls: "nowrap" }, { label: "Data version", num: true, value: (m) => m.info.data_version ?? "–" },
    { label: "Batches (training + holdout)", num: true, value: (m) => `${m.info.train_batches} + ${m.info.test_batches}` }, errors[0], errors[3], { label: "Training time", num: true, value: (m) => `${m.info.seconds} s` },
    { label: "", value: (m) => (m.active ? tag("good", "In use") : h("div", { class: "row tight nowrap" }, use(m), remove(m))) }], all, { selected: (m) => m.active, cls: "fit-l" }));
  const o = active?.info;
  return [o?.warning && notice("critical", o.warning), o?.note && notice("warning", o.note),
    table([{ label: "Algorithm", value: (m) => h("strong", {}, m.algorithm_label), cls: "nowrap" }, { label: "Overfitting", value: fitTag, cls: "nowrap" }, { label: "Training RMSE", num: true, value: (m) => num(m.metrics.train?.rmse, k) }, ...errors, { label: "Interval coverage", num: true, value: (m) => pct(m.metrics.coverage) },
      { label: "", value: (m) => (m.active ? tag("good", m.selected ? "In use, best validated" : "In use, chosen manually") : use(m)) }], active && active.version !== top ? [...run, active] : run, { selected: (m) => m.active, cls: "fit-l" }),
    h("p", { class: "hint" }, o?.overfitting && `${active.algorithm_label} (in use): ${o.overfitting.text} `, "Training, validation and holdout errors cover predictions at any time during a batch. The complete batch columns use all readings of the held-out batches.")];
}

async function watch() {
  if (watching) return;
  watching = true;
  try {
    for (let trained = false; ; trained = true) {
      const j = await jobs();
      if (!["running", "queued"].includes(j?.status)) {
        if (trained) await Promise.all([load($("#train"), trainForm), load($("#compare"), compare)]); // new models, and nothing left to train
        break;
      }
      await new Promise((r) => setTimeout(r, 1500));
    }
  } finally { watching = false; }
}

if (cfg) {
  fill(target, options(Object.entries(cfg.targets).map(([k, t]) => [k, t.label]), param("target")));
  target.addEventListener("change", () => load($("#compare"), compare));
  await Promise.all([load($("#train"), trainForm), load($("#compare"), compare)]);
  await watch().catch((e) => { fill($("#jobs"), notice("critical", e.message)); });
}
document.querySelectorAll("main .sk").forEach((x) => x.remove()); // nothing arrived for these
