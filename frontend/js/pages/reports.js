import { api, fileUrl } from "../core/api.js";
import { icon } from "../core/icons.js";
import { initPage } from "../core/layout.js";
import { $, act, dt, fill, h, load, sure, table, tag, tile, toast } from "../core/ui.js";

const settings = await initPage(), chosen = (group) => $(`#${group} :checked`).value;
const FORMAT = { pdf: ["PDF", "file-text"], html: ["Web page", "globe"], xlsx: ["Excel", "file-spreadsheet"], csv: ["CSV", "table-properties"] };

async function list() {
  const rows = await api("/api/reports");
  return table([{ label: "Report", value: (r) => h("div", { class: "row nowrap" }, tile(FORMAT[r.format][1], "small"), h("strong", {}, r.title)) }, { label: "Format", value: (r) => FORMAT[r.format][0] }, { label: "Data", value: (r) => (r.scope === "demo" ? tag("warning", "Demo") : tag("good", "Production")) }, { label: "Created", value: (r) => dt(r.created_at), cls: "nowrap" },
    { label: "", value: (r) => h("div", { class: "row tight end" }, ["pdf", "html"].includes(r.format) && h("a", { class: "btn small", target: "_blank", rel: "noopener", href: fileUrl(`/api/reports/${r.id}/file`, { inline: true }) }, icon("external-link"), "Open"), h("a", { class: "btn small", href: fileUrl(`/api/reports/${r.id}/file`) }, icon("download"), "Download"),
      h("button", { class: "small danger", onclick: (e) => sure(e.target, ["Delete this report?", `"${r.title}" (${FORMAT[r.format][0]}) is removed from this server.`], async () => { await api(`/api/reports/${r.id}`, { method: "DELETE" }); toast("Report deleted."); load($("#list"), list); }) }, icon("trash-2"), "Delete")) }], rows, { cls: "scroll", empty: "No reports yet. Create the first one above." });
}

const toggle = () => { const on = chosen("kind") === "batch"; $("#batch-field").hidden = !on; $("#batch").required = on; };
$("#kind").addEventListener("change", toggle);
$("#create").addEventListener("submit", (e) => { e.preventDefault(); act(e.submitter, async () => { const kind = chosen("kind"), r = await api("/api/reports", { method: "POST", body: { kind, format: chosen("format"), batch_id: kind === "batch" ? $("#batch").value.trim() : null } }); toast(`${r.title} created.`); await load($("#list"), list); }); });
if (settings) {
  toggle();
  await load($("#list"), list);
  const d = await api("/api/batches", { query: { page_size: 500 } }).catch(() => ({ items: [] }));
  fill($("#batches"), d.items.map((b) => h("option", { value: b.batch_id })));
}
