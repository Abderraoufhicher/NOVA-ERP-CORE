const labels = {
  ar: { result:"النتيجة", supplier:"المورد", total:"الإجمالي", unitPrice:"سعر الوحدة", delivery:"مدة التوريد", days:"يوم", payment:"شروط الدفع", item:"الصنف", quantity:"الكمية", recommendation:"أفضل عرض", status:"الحالة", pending:"بانتظار المراجعة", notSpecified:"غير محدد", review:"النتيجة للمراجعة البشرية قبل الاعتماد.", rank:"الترتيب", reference:"مرجع العرض", completed:"مكتمل", summary:"الملخص" },
  en: { result:"Result", supplier:"Supplier", total:"Total", unitPrice:"Unit price", delivery:"Delivery", days:"days", payment:"Payment terms", item:"Item", quantity:"Quantity", recommendation:"Best offer", status:"Status", pending:"Pending review", notSpecified:"Not specified", review:"Result requires human review before approval.", rank:"Rank", reference:"Quotation ref.", completed:"Completed", summary:"Summary" },
  fr: { result:"Résultat", supplier:"Fournisseur", total:"Total", unitPrice:"Prix unitaire", delivery:"Délai", days:"jours", payment:"Conditions de paiement", item:"Article", quantity:"Quantité", recommendation:"Meilleure offre", status:"État", pending:"En attente de révision", notSpecified:"Non précisé", review:"Le résultat doit être vérifié par un humain avant validation.", rank:"Rang", reference:"Réf. devis", completed:"Terminé", summary:"Résumé" }
};
const pick = (...values) => values.find(v => v !== undefined && v !== null && v !== "");
const money = (value, currency) => {
  const n = Number(value);
  return Number.isFinite(n) ? n.toLocaleString(undefined,{maximumFractionDigits:2}) + (currency ? " "+currency : "") : null;
};
function parseObject(value) {
  if (typeof value !== "string") return value;
  const source = value.trim();
  if (!source || (!source.startsWith("{") && !source.startsWith("["))) return value;
  try { return JSON.parse(source); } catch { return null; }
}
export function formatAgentReport(event, language = "ar") {
  const t = labels[language] || labels.ar;
  const parsedEvent = parseObject(event) || {};
  const root = parseObject(parsedEvent.payload) || parseObject(parsedEvent.result) || parsedEvent;
  const input = parseObject(root.agent_input) || {};
  const data = parseObject(root.agent_result) || parseObject(root.output) || parseObject(root.report) || root;
  const status = pick(data.status, root.status, parsedEvent.status);
  const summary = pick(data.summary, data.message, data.explanation, data.alert, root.summary);
  const quantity = pick(input.quantity, data.quantity, root.quantity, 1);
  const sourceQuotes = Array.isArray(data.ranked_quotations) ? data.ranked_quotations
    : Array.isArray(data.quotations) ? data.quotations
    : Array.isArray(input.quotations) ? input.quotations : [];
  const quotations = sourceQuotes.filter(q => q && typeof q === "object").slice(0,10).map((q,index) => {
    const unit = Number(q.unit_price);
    const total = pick(q.total_price, Number.isFinite(unit) ? unit * Number(pick(q.quantity,quantity,1)) : null);
    return {
      rank:index+1,
      supplier:String(pick(q.supplier_name,q.supplier,q.vendor_name,t.notSpecified)),
      unitPrice:money(q.unit_price,q.currency),
      total:money(total,q.currency),
      delivery:q.delivery_days == null ? null : String(q.delivery_days)+" "+t.days,
      payment:String(pick(q.payment_terms,t.notSpecified)),
      reference:String(pick(q.quotation_reference,q.reference,""))
    };
  });
  const lines = [];
  if (typeof summary === "string" && summary.trim() && !summary.trim().startsWith("{")) lines.push(summary.trim());
  if (status) lines.push(t.status+": "+(String(status).toLowerCase()==="completed" ? t.completed : String(status).replaceAll("_"," ")));
  if (input.quantity != null) lines.push(t.quantity+": "+input.quantity);
  if (quotations.length) lines.push(t.recommendation+": "+quotations[0].supplier);
  const supplier = pick(data.supplier_name,data.recommended_supplier,data.selected_supplier);
  if (!quotations.length && supplier) lines.push(t.supplier+": "+supplier);
  const total = pick(data.total_price,data.total_amount,data.grand_total,data.estimated_total);
  const unitPrice = pick(data.unit_price,data.target_unit_price,data.current_unit_price);
  const delivery = pick(data.delivery_days,data.lead_time_days,data.estimated_delivery_days);
  const payment = pick(data.payment_terms,data.proposed_payment_terms);
  if (!quotations.length) {
    if (total != null) lines.push(t.total+": "+money(total,data.currency));
    if (unitPrice != null) lines.push(t.unitPrice+": "+money(unitPrice,data.currency));
    if (delivery != null) lines.push(t.delivery+": "+delivery+" "+t.days);
    if (payment) lines.push(t.payment+": "+payment);
  }
  const draft = pick(data.draft_message,data.draft_text);
  if (typeof draft === "string" && !draft.trim().startsWith("{")) lines.push(draft.trim());
  if (!lines.length) lines.push(t.status+": "+t.pending);
  return {status:status || null,summary:typeof summary==="string"?summary:"",lines:[...new Set(lines)].slice(0,4),quotations,disclaimer:t.review,labels:t};
}
