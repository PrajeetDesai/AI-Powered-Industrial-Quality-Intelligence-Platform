import { ahead, api, fileUrl } from "../core/api.js";
import { icon } from "../core/icons.js";
import { initPage } from "../core/layout.js";
import { say, word } from "../core/scene.js";
import { $, act, dt, empty, fill, h, load, sure, tag, toast } from "../core/ui.js";

const ALL = { page_size: 500, brief: true };
ahead("/api/reports");
ahead("/api/batches", ALL);
const settings = await initPage(), chosen = (group) => $(`#${group} :checked`).value;
const FORMAT = { pdf: ["PDF", "PDF"], html: ["Web page", "WEB"], xlsx: ["Excel", "XLS"], csv: ["CSV", "CSV"] }; // name, and the letters on the sheet
let every = false; // show all sheets, not only the newest

/** Every report is a sheet of paper. */
const sheet = (r) => h("li", { class: "sheet" }, h("span", { class: "letters", "aria-hidden": "true" }, FORMAT[r.format][1]), h("div", {}, h("h3", {}, r.title), h("p", { class: "hint" }, `${FORMAT[r.format][0]}, ${dt(r.created_at)}`), r.scope === "demo" ? tag("warning", "Demo") : tag("good", "Production")),
  h("div", { class: "row tight" }, h("a", { class: "btn small primary", href: fileUrl(`/api/reports/${r.id}/file`) }, icon("download"), "Download"), ["pdf", "html"].includes(r.format) && h("a", { class: "btn small", title: "Open", target: "_blank", rel: "noopener", href: fileUrl(`/api/reports/${r.id}/file`, { inline: true }) }, icon("external-link"), "Open"),
    h("button", { class: "small danger", "aria-label": `Delete ${r.title}`, title: "Delete", onclick: (e) => sure(e.target, ["Delete this report?", `"${r.title}" (${FORMAT[r.format][0]}) is removed from this server.`], async () => { await api(`/api/reports/${r.id}`, { method: "DELETE" }); toast("Report deleted."); load($("#list"), list); }) }, icon("trash-2"))));

async function list() {
  const rows = await api("/api/reports"), some = every ? rows : rows.slice(0, 12);
  say(rows.length ? `${word(rows.length)} ${rows.length === 1 ? "report is" : "reports are"} printed.` : "Nothing is printed yet.");
  return rows.length ? [h("ol", { class: "sheets" }, some.map(sheet)), rows.length > some.length && h("p", { class: "gap-small" }, h("button", { onclick: () => { every = true; load($("#list"), list); } }, `Show all ${rows.length} reports`))] : empty("No reports yet. Create the first one above.");
}

const toggle = () => { const on = chosen("kind") === "batch"; $("#batch-field").hidden = !on; $("#batch").required = on; };
$("#kind").addEventListener("change", toggle);
$("#create").addEventListener("submit", (e) => { e.preventDefault(); act(e.submitter, async () => { const kind = chosen("kind"), r = await api("/api/reports", { method: "POST", body: { kind, format: chosen("format"), batch_id: kind === "batch" ? $("#batch").value.trim() : null } }); toast(`${r.title} created.`); await load($("#list"), list); }); });
if (settings) {
  toggle();
  await load($("#list"), list);
  const d = await api("/api/batches", { query: ALL }).catch(() => ({ items: [] }));
  fill($("#batches"), d.items.map((b) => h("option", { value: b.batch_id })));
}
