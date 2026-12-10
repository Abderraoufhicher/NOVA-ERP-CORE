const labels = {
  ar: { result: "النتيجة", supplier: "المورد", total: "الإجمالي", unitPrice: "سعر الوحدة", delivery: "مدة التوريد", days: "يوم", payment: "شروط الدفع", item: "الصنف", quantity: "الكمية", recommendation: "التوصية", status: "الحالة", pending: "بانتظار المراجعة", notSpecified: "غير محدد", review: "للمراجعة البشرية فقط؛ لا يوجد اعتماد تلقائي." },
  en: { result: "Result", supplier: "Supplier", total: "Total", unitPrice: "Unit price", delivery: "Delivery", days: "days", payment: "Payment terms", item: "Item", quantity: "Quantity", recommendation: "Recommendation", status: "Status", pending: "Pending review", notSpecified: "Not specified", review: "For human review only; no automatic approval." },
  fr: { result: "Résultat", supplier: "Fournisseur", total: "Total", unitPrice: "Prix unitaire", delivery: "Délai", days: "jours", payment: "Paiement", item: "Article", quantity: "Quantité", recommendation: "Recommandation", status: "État", pending: "En attente de révision", notSpecified: "Non précisé", review: "Pour examen humain uniquement ; aucune approbation automatique." }
};

const pick = (...values) => values.find(v => v !== undefined && v !== null && v !== "");
const money = (value, currency) => {
  const n = Number(value);
  return Number.isFinite(n) ? n.toLocaleString(undefined, { maximumFractionDigits: 2 }) + (currency ? " " + currency : "") : null;
};

export function formatAgentReport(event, language = "ar") {
  const t = labels[language] || labels.ar;
  const root = event?.payload || event?.result || event || {};
  const data = root.agent_result || root.result || root.output || root.report || root;
  const rows = [];
  const status = pick(data.status, root.status, event?.status);
  const summary = pick(data.summary, data.message, data.explanation, data.alert, data.next_action, root.summary);
  if (summary && typeof summary === "string" && !summary.trim().startsWith("{")) rows.push(summary.trim());

  const draft = pick(data.draft_message, data.draft_text);
  if (draft && typeof draft === "string") {
    draft.split("\n").map(line => line.trim()).filter(Boolean).slice(0, 5).forEach(line => rows.push(line));
  }
  const nextAction = pick(data.next_action, data.recommended_action);
  if (nextAction && typeof nextAction === "string" && !rows.includes(nextAction)) rows.push(nextAction);
  const ranked = Array.isArray(data.ranked_quotations) ? data.ranked_quotations : [];
  if (ranked.length) {
    const best = ranked[0];
    rows.push(t.recommendation + ": " + (best.supplier_name || t.notSpecified));
    ranked.slice(0, 3).forEach((q, i) => {
      const parts = [
        (i + 1) + ". " + (q.supplier_name || t.notSpecified),
        money(q.total_price, q.currency) ? t.total + ": " + money(q.total_price, q.currency) : null,
        q.unit_price != null ? t.unitPrice + ": " + money(q.unit_price, q.currency) : null,
        q.delivery_days != null ? t.delivery + ": " + q.delivery_days + " " + t.days : null,
        t.payment + ": " + (q.payment_terms || t.notSpecified)
      ].filter(Boolean);
      rows.push(parts.join(" · "));
    });
  } else {
    const supplier = pick(data.supplier_name, data.recommended_supplier, data.selected_supplier);
    const total = pick(data.total_price, data.total_amount, data.grand_total, data.estimated_total);
    const unitPrice = pick(data.unit_price, data.target_unit_price, data.current_unit_price);
    const delivery = pick(data.delivery_days, data.lead_time_days, data.estimated_delivery_days);
    const payment = pick(data.payment_terms, data.proposed_payment_terms);
    const item = pick(data.material, data.item_description, data.item_name);
    const quantity = pick(data.quantity, data.recommended_quantity, data.reorder_quantity);
    if (supplier) rows.push(t.supplier + ": " + supplier);
    if (item) rows.push(t.item + ": " + item);
    if (quantity != null) rows.push(t.quantity + ": " + quantity + (data.unit ? " " + data.unit : ""));
    if (total != null) rows.push(t.total + ": " + money(total, data.currency));
    if (unitPrice != null) rows.push(t.unitPrice + ": " + money(unitPrice, data.currency));
    if (delivery != null) rows.push(t.delivery + ": " + delivery + " " + t.days);
    if (payment) rows.push(t.payment + ": " + payment);
    const recommendation = pick(data.recommendation, data.recommended_action, data.next_action, data.action);
    if (recommendation && typeof recommendation === "string") rows.push(t.recommendation + ": " + recommendation);
  }

  if (!rows.length) {
    const safeStatus = status && !String(status).includes("{") ? String(status).replaceAll("_", " ") : t.pending;
    rows.push(t.status + ": " + safeStatus);
  }
  return { status: status || null, lines: [...new Set(rows)].slice(0, 6), disclaimer: t.review };
}
