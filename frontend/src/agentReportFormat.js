const labels = {
  ar: { result:"النتيجة", supplier:"المورد", total:"الإجمالي", unitPrice:"سعر الوحدة", delivery:"مدة التوريد", days:"يوم", payment:"شروط الدفع", item:"الصنف", quantity:"الكمية", recommendation:"التوصية", status:"الحالة", pending:"بانتظار المراجعة", notSpecified:"غير محدد", review:"للمراجعة البشرية فقط؛ لا يوجد اعتماد تلقائي.", rank:"الترتيب", reference:"مرجع العرض", summary:"الملخص" },
  en: { result:"Result", supplier:"Supplier", total:"Total", unitPrice:"Unit price", delivery:"Delivery", days:"days", payment:"Payment terms", item:"Item", quantity:"Quantity", recommendation:"Recommendation", status:"Status", pending:"Pending review", notSpecified:"Not specified", review:"For human review only; no automatic approval.", rank:"Rank", reference:"Quotation ref.", summary:"Summary" },
  fr: { result:"Résultat", supplier:"Fournisseur", total:"Total", unitPrice:"Prix unitaire", delivery:"Délai", days:"jours", payment:"Conditions de paiement", item:"Article", quantity:"Quantité", recommendation:"Recommandation", status:"État", pending:"En attente de révision", notSpecified:"Non précisé", review:"Pour examen humain uniquement ; aucune approbation automatique.", rank:"Rang", reference:"Réf. devis", summary:"Résumé" }
};
const pick = (...values) => values.find(v => v !== undefined && v !== null && v !== "");
const money = (value, currency) => {
  const n = Number(value);
  return Number.isFinite(n) ? n.toLocaleString(undefined,{maximumFractionDigits:2}) + (currency ? " " + currency : "") : null;
};
function parseObject(value) {
  if (typeof value !== "string") return value;
  const text = value.trim();
  if (!text || (!text.startsWith("{") && !text.startsWith("["))) return value;
  try { return JSON.parse(text); } catch { return value; }
}
export function formatAgentReport(event, language = "ar") {
  const t = labels[language] || labels.ar;
  const parsedEvent = parseObject(event) || {};
  const root = parseObject(parsedEvent?.payload) || parseObject(parsedEvent?.result) || parsedEvent || {};
  const data = parseObject(root.agent_result) || parseObject(root.result) || parseObject(root.output) || parseObject(root.report) || root;
  const status = pick(data?.status, root?.status, parsedEvent?.status);
  const summary = pick(data?.summary, data?.message, data?.explanation, data?.alert, root?.summary);
  const lines = [];
  if (typeof summary === "string" && !summary.trim().startsWith("{")) lines.push(summary.trim());
  const quotations = (Array.isArray(data?.ranked_quotations) ? data.ranked_quotations : Array.isArray(data?.quotations) ? data.quotations : [])
    .filter(q => q && typeof q === "object").slice(0, 10).map((q, index) => ({
      rank:index+1, supplier:String(pick(q.supplier_name,q.supplier,q.vendor_name,t.notSpecified)),
      currency:pick(q.currency,""), unitPrice:money(q.unit_price,q.currency),
      total:money(pick(q.total_price, Number(q.unit_price)*Number(pick(q.quantity,root.quantity,1))),q.currency),
      delivery:q.delivery_days == null ? null : String(q.delivery_days)+" "+t.days,
      payment:String(pick(q.payment_terms,t.notSpecified)),
      reference:String(pick(q.quotation_reference,q.reference,""))
    }));
  if (quotations.length) lines.push(t.recommendation+": "+quotations[0].supplier);
  const draft = pick(data?.draft_message,data?.draft_text);
  if (typeof draft === "string") draft.split("\n").map(x=>x.trim()).filter(Boolean).slice(0,4).forEach(x=>lines.push(x));
  const supplier = pick(data?.supplier_name,data?.recommended_supplier,data?.selected_supplier);
  const total = pick(data?.total_price,data?.total_amount,data?.grand_total,data?.estimated_total);
  const unitPrice = pick(data?.unit_price,data?.target_unit_price,data?.current_unit_price);
  const delivery = pick(data?.delivery_days,data?.lead_time_days,data?.estimated_delivery_days);
  const payment = pick(data?.payment_terms,data?.proposed_payment_terms);
  const item = pick(data?.material,data?.item_description,data?.item_name);
  const quantity = pick(data?.quantity,data?.recommended_quantity,data?.reorder_quantity,root?.quantity);
  if (!quotations.length) {
    if (supplier) lines.push(t.supplier+": "+supplier);
    if (item) lines.push(t.item+": "+item);
    if (quantity != null) lines.push(t.quantity+": "+quantity+(data?.unit ? " "+data.unit : ""));
    if (total != null) lines.push(t.total+": "+money(total,data?.currency));
    if (unitPrice != null) lines.push(t.unitPrice+": "+money(unitPrice,data?.currency));
    if (delivery != null) lines.push(t.delivery+": "+delivery+" "+t.days);
    if (payment) lines.push(t.payment+": "+payment);
    const recommendation = pick(data?.recommendation,data?.recommended_action,data?.next_action,data?.action);
    if (typeof recommendation === "string") lines.push(t.recommendation+": "+recommendation);
  }
  if (!lines.length) {
    const safeStatus = status && !String(status).includes("{") ? String(status).replaceAll("_"," ") : t.pending;
    lines.push(t.status+": "+safeStatus);
  }
  return { status:status || null, summary:typeof summary === "string" ? summary : "", lines:[...new Set(lines)].slice(0,5), quotations, disclaimer:t.review, labels:t };
}
