const esc = (value) => String(value ?? "—").replace(/[&<>"']/g, (c) => ({ "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;" }[c]));

export function openDocumentWindow({ title, fields = [], rows = [], columns = [], language = "ar", autoPrint = false }) {
  const rtl = language === "ar";
  const popup = window.open("", "_blank", "width=1000,height=850");
  if (!popup) {
    window.alert(rtl ? "يرجى السماح بالنوافذ المنبثقة لهذا الموقع." : "Please allow pop-ups for this website.");
    return;
  }
  const fieldHtml = fields.map(([label, value]) => `<div class="field"><strong>${esc(label)}</strong><span>${esc(value)}</span></div>`).join("");
  const tableHtml = rows.length ? `<table><thead><tr>${columns.map((column) => `<th>${esc(column)}</th>`).join("")}</tr></thead><tbody>${rows.map((row) => `<tr>${row.map((value) => `<td>${esc(value)}</td>`).join("")}</tr>`).join("")}</tbody></table>` : "";
  popup.document.write(`<!doctype html><html lang="${language}" dir="${rtl ? "rtl" : "ltr"}"><head><meta charset="utf-8"><title>${esc(title)}</title><style>
    @page{size:A4;margin:16mm}*{box-sizing:border-box}body{font:13px Arial,"Noto Sans Arabic",sans-serif;color:#172033;margin:0;line-height:1.65}header{border-bottom:3px solid #6752d5;padding:0 0 12px;margin-bottom:18px}h1{font-size:22px;margin:0}.fields{display:grid;grid-template-columns:1fr 1fr;gap:9px;margin:16px 0}.field{background:#f4f5f8;padding:9px;border-radius:5px;display:grid;gap:3px}.field strong{font-size:10px;color:#687386}table{width:100%;border-collapse:collapse;margin-top:16px}th,td{border:1px solid #d8dce5;padding:8px;text-align:start}th{background:#292544;color:#fff}footer{margin-top:28px;color:#667085;font-size:10px}@media print{button{display:none}}
  </style></head><body><header><h1>${esc(title)}</h1></header><div class="fields">${fieldHtml}</div>${tableHtml}<footer>NOVA Procurement Platform</footer></body></html>`);
  popup.document.close();
  popup.focus();
  if (autoPrint) popup.setTimeout(() => popup.print(), 350);
}
