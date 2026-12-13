
import { useCallback, useEffect, useState } from "react";
import {
  getAwardDecisions,
  getPurchaseOrders,
  createPurchaseOrder,
  issuePurchaseOrder,
} from "./services/awards";
import { Eye, X, RefreshCw, Plus, Printer } from "lucide-react";

const translations = {
  ar: {
    title: "أوامر الشراء",
    subtitle: "إنشاء وإصدار أمر الشراء بناءً على قرار الترسية المعتمد",
    noApproval: "لا يوجد قرار ترسية معتمد لهذا الطلب حتى الآن.",
    create: "إنشاء أمر شراء",
    refresh: "تحديث",
    loading: "جارٍ تحميل أوامر الشراء...",
    saving: "جارٍ تنفيذ العملية...",
    draft: "مسودة",
    issued: "صادر",
    number: "رقم أمر الشراء",
    supplier: "المورد",
    amount: "الإجمالي",
    currency: "العملة",
    created: "تاريخ الإنشاء",
    issuedAt: "تاريخ الإصدار",
    payment: "شروط الدفع",
    delivery: "شروط التسليم",
    deliveryDays: "مدة التوريد",
    days: "يوم",
    location: "موقع التسليم",
    items: "الأصناف",
    description: "الوصف",
    specification: "المواصفات",
    quantity: "الكمية",
    unit: "الوحدة",
    unitPrice: "سعر الوحدة",
    lineTotal: "الإجمالي",
    issue: "إصدار أمر الشراء",
    issueComment: "تعليق الإصدار",
    issueHint: "أدخل سبب أو ملاحظة إصدار أمر الشراء.",
    cancel: "إلغاء",
    successCreate: "تم إنشاء أمر الشراء كمسودة.",
    successIssue: "تم إصدار أمر الشراء بنجاح.",
    error: "تعذر تنفيذ العملية.",
    commentRequired: "يرجى إدخال تعليق لا يقل عن 3 أحرف.",
    noItems: "لا توجد أصناف في أمر الشراء.",
    confirmCreate: "هل تريد إنشاء أمر الشراء من قرار الترسية المعتمد؟",
    confirmIssue: "هل تريد إصدار أمر الشراء؟ بعد الإصدار لن يكون مسودة.",
    noOrders: "لم يتم إنشاء أمر شراء لهذا القرار بعد.",
    preview: "معاينة",
    details: "تفاصيل أمر الشراء",
    close: "إغلاق",
    subtotal: "المجموع قبل الضريبة",
    tax: "الضريبة",
    discount: "الخصم",
    project: "المشروع",
  },
  fr: {
    title: "Bons de commande",
    subtitle: "Créer et émettre un bon de commande à partir d'une attribution approuvée",
    noApproval: "Aucune décision d'attribution approuvée pour cette RFQ.",
    create: "Créer un bon de commande",
    refresh: "Actualiser",
    loading: "Chargement des bons de commande...",
    saving: "Traitement en cours...",
    draft: "Brouillon",
    issued: "Émis",
    number: "Numéro du bon",
    supplier: "Fournisseur",
    amount: "Total",
    currency: "Devise",
    created: "Date de création",
    issuedAt: "Date d'émission",
    payment: "Conditions de paiement",
    delivery: "Conditions de livraison",
    deliveryDays: "Délai de livraison",
    days: "jours",
    location: "Lieu de livraison",
    items: "Articles",
    description: "Description",
    specification: "Spécifications",
    quantity: "Quantité",
    unit: "Unité",
    unitPrice: "Prix unitaire",
    lineTotal: "Total",
    issue: "Émettre le bon",
    issueComment: "Commentaire d'émission",
    issueHint: "Saisissez une note justifiant l'émission.",
    cancel: "Annuler",
    successCreate: "Le bon de commande a été créé en brouillon.",
    successIssue: "Le bon de commande a été émis.",
    error: "Impossible d'effectuer l'opération.",
    commentRequired: "Le commentaire doit contenir au moins 3 caractères.",
    noItems: "Aucun article dans ce bon de commande.",
    confirmCreate: "Créer un bon de commande à partir de cette attribution approuvée ?",
    confirmIssue: "Émettre ce bon de commande ? Il ne sera plus en brouillon.",
    noOrders: "Aucun bon de commande n'a encore été créé pour cette décision.",
    preview: "Aperçu",
    details: "Détails du bon de commande",
    close: "Fermer",
    subtotal: "Sous-total",
    tax: "Taxe",
    discount: "Remise",
    project: "Projet",
  },
  en: {
    title: "Purchase Orders",
    subtitle: "Create and issue a purchase order from an approved award",
    noApproval: "There is no approved award decision for this RFQ yet.",
    create: "Create purchase order",
    refresh: "Refresh",
    loading: "Loading purchase orders...",
    saving: "Processing...",
    draft: "Draft",
    issued: "Issued",
    number: "Purchase order number",
    supplier: "Supplier",
    amount: "Total",
    currency: "Currency",
    created: "Created",
    issuedAt: "Issued at",
    payment: "Payment terms",
    delivery: "Delivery terms",
    deliveryDays: "Delivery time",
    days: "days",
    location: "Delivery location",
    items: "Items",
    description: "Description",
    specification: "Specification",
    quantity: "Quantity",
    unit: "Unit",
    unitPrice: "Unit price",
    lineTotal: "Line total",
    issue: "Issue purchase order",
    issueComment: "Issue comment",
    issueHint: "Enter a reason or note for issuing this purchase order.",
    cancel: "Cancel",
    successCreate: "Purchase order created as a draft.",
    successIssue: "Purchase order issued successfully.",
    error: "The operation could not be completed.",
    commentRequired: "Enter a comment of at least 3 characters.",
    noItems: "There are no items in this purchase order.",
    confirmCreate: "Create a purchase order from the approved award decision?",
    confirmIssue: "Issue this purchase order? It will no longer be a draft.",
    noOrders: "No purchase order has been created for this award yet.",
    preview: "Preview",
    details: "Purchase order details",
    close: "Close",
    subtotal: "Subtotal",
    tax: "Tax",
    discount: "Discount",
    project: "Project",
  },
};

function money(value) {
  const amount = Number(value);
  return Number.isFinite(amount)
    ? amount.toLocaleString(undefined, {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      })
    : "—";
}

function dateText(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString();
}

export default function PurchaseOrdersWorkspace({
  company,
  rfq,
  language = "ar",
}) {
  const t = translations[language] || translations.ar;
  const rtl = language === "ar";

  const [decisions, setDecisions] = useState([]);
  const [orders, setOrders] = useState([]);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [issueFormId, setIssueFormId] = useState("");
  const [issueComment, setIssueComment] = useState("");
  const [previewOpen, setPreviewOpen] = useState(false);

  const approvedDecision = decisions.find(
    (decision) => decision.status === "approved"
  );

  const currentOrder = approvedDecision
    ? orders.find(
        (order) => order.award_decision_id === approvedDecision.id
      )
    : null;

  const loadData = useCallback(async () => {
    if (!company?.id || !rfq?.id) return;

    setLoading(true);
    setError("");

    try {
      const [decisionData, orderData] = await Promise.all([
        getAwardDecisions(company.id, rfq.id),
        getPurchaseOrders(company.id),
      ]);

      setDecisions(
        Array.isArray(decisionData) ? decisionData : []
      );

      setOrders(
        Array.isArray(orderData)
          ? orderData.filter((order) => order.rfq_id === rfq.id)
          : []
      );
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setLoading(false);
    }
  }, [company?.id, rfq?.id, t.error]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  async function handleCreate() {
    if (!approvedDecision) {
      setError(t.noApproval);
      return;
    }

    if (!window.confirm(t.confirmCreate)) return;

    setSaving(true);
    setError("");
    setNotice("");

    try {
      await createPurchaseOrder(
        company.id,
        rfq.id,
        approvedDecision.id
      );

      await loadData();
      setNotice(t.successCreate);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setSaving(false);
    }
  }

  async function handleIssue(orderId) {
    setError("");
    setNotice("");

    if (issueComment.trim().length < 3) {
      setError(t.commentRequired);
      return;
    }

    if (!window.confirm(t.confirmIssue)) return;

    setSaving(true);

    try {
      await issuePurchaseOrder(
        company.id,
        orderId,
        issueComment.trim()
      );

      setIssueComment("");
      setIssueFormId("");
      await loadData();

      setNotice(t.successIssue);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setSaving(false);
    }
  }

  function printOrder(order) {
    const popup = window.open("", "_blank", "width=1000,height=800");

    if (!popup) {
      setError(
        language === "ar"
          ? "يرجى السماح بالنوافذ المنبثقة للطباعة."
          : "Please allow pop-ups to print."
      );
      return;
    }

    const companyName = company?.legal_name || company?.name || "NOVA";
    const escape = (value) =>
      String(value ?? "—").replace(/[&<>"']/g, (character) => ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;",
      })[character]);

    const rows = (order.items || []).map((item) => `
      <tr>
        <td>${escape(item.item_description)}</td>
        <td>${escape(item.specification)}</td>
        <td>${escape(item.quantity)}</td>
        <td>${escape(item.unit)}</td>
        <td>${escape(money(item.unit_price))} ${escape(item.currency || order.currency)}</td>
        <td>${escape(money(item.line_total))} ${escape(item.currency || order.currency)}</td>
      </tr>
    `).join("");

    const html = `<!doctype html>
<html lang="${language}" dir="${rtl ? "rtl" : "ltr"}">
<head>
<meta charset="utf-8">
<title>${escape(t.title)} - ${escape(order.po_number)}</title>
<style>
@page{size:A4;margin:16mm}
body{font-family:Arial,sans-serif;color:#222;font-size:12px;line-height:1.6}
header{display:flex;justify-content:space-between;border-bottom:3px solid #6752d5;padding-bottom:14px}
h1{font-size:23px;margin:0}
.brand{font-size:18px;font-weight:bold;color:#6752d5}
.meta{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:18px 0}
.meta div{padding:9px;background:#f4f4f7;border-radius:5px}
.meta strong{display:block;font-size:10px;color:#666}
table{width:100%;border-collapse:collapse;margin-top:15px}
th,td{border:1px solid #ddd;padding:8px;text-align:start}
th{background:#292544;color:white}
.total{margin-top:15px;text-align:end;font-size:18px;font-weight:bold}
.terms{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:15px}
.term{padding:10px;background:#f4f4f7}
.signs{display:grid;grid-template-columns:1fr 1fr;gap:40px;margin-top:60px}
.sign{text-align:center;border-top:1px solid #888;padding-top:8px}
button{padding:9px 16px;background:#6752d5;color:white;border:0;border-radius:5px;cursor:pointer}
@media print{button{display:none}}
</style>
</head>
<body>
<button onclick="window.print()">${escape(t.preview)}</button>
<header>
<div><div class="brand">${escape(companyName)}</div></div>
<div><h1>${escape(t.title)}</h1><div>${escape(order.po_number)}</div></div>
</header>
<section class="meta">
<div><strong>${escape(t.number)}</strong>${escape(order.po_number)}</div>
<div><strong>${escape(t.supplier)}</strong>${escape(order.supplier_name_snapshot)}</div>
<div><strong>${escape(t.created)}</strong>${escape(dateText(order.created_at))}</div>
<div><strong>${escape(t.issuedAt)}</strong>${escape(dateText(order.issued_at))}</div>
</section>
<table>
<thead><tr>
<th>${escape(t.description)}</th><th>${escape(t.specification)}</th>
<th>${escape(t.quantity)}</th><th>${escape(t.unit)}</th>
<th>${escape(t.unitPrice)}</th><th>${escape(t.lineTotal)}</th>
</tr></thead>
<tbody>${rows}</tbody>
</table>
<div class="total">${escape(t.amount)}: ${escape(money(order.total_amount))} ${escape(order.currency)}</div>
<section class="terms">
${order.payment_terms_snapshot ? `<div class="term"><strong>${escape(t.payment)}</strong><br>${escape(order.payment_terms_snapshot)}</div>` : ""}
${order.delivery_terms_snapshot ? `<div class="term"><strong>${escape(t.delivery)}</strong><br>${escape(order.delivery_terms_snapshot)}</div>` : ""}
${order.delivery_days_snapshot != null ? `<div class="term"><strong>${escape(t.deliveryDays)}</strong><br>${escape(order.delivery_days_snapshot)} ${escape(t.days)}</div>` : ""}
${order.delivery_location_snapshot ? `<div class="term"><strong>${escape(t.location)}</strong><br>${escape(order.delivery_location_snapshot)}</div>` : ""}
</section>
<div class="signs"><div class="sign">Company approval / signature</div><div class="sign">Supplier signature</div></div>
</body></html>`;

    popup.document.open();
    popup.document.write(html);
    popup.document.close();
  }

  const styles = `
    .nova-po{margin:12px 0;padding:12px;border:1px solid var(--border-color,rgba(130,130,150,.22));border-radius:11px;background:var(--card-bg,rgba(120,120,140,.035));font-size:11px}
    .nova-po *{box-sizing:border-box}
    .nova-po-head,.nova-po-row,.nova-po-actions{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap}
    .nova-po h3{margin:0 0 4px;font-size:15px}
    .nova-po p{font-size:11px;line-height:1.6;opacity:.8}
    .nova-po-card{margin:10px 0;padding:11px;border:1px solid var(--border-color,rgba(130,130,150,.22));border-radius:9px}
    .nova-po-meta{display:flex;gap:8px 13px;flex-wrap:wrap;margin:8px 0;font-size:10px;opacity:.8}
    .nova-po-tag{padding:4px 8px;border-radius:20px;background:var(--accent-soft);color:var(--accent-strong);font-size:10px;font-weight:700}
    .nova-po-btn{display:inline-flex;align-items:center;justify-content:center;gap:6px;padding:7px 10px;border:1px solid var(--border-color,rgba(130,130,150,.3));border-radius:8px;background:var(--input-bg,transparent);color:inherit;font:inherit;font-size:11px;font-weight:650;cursor:pointer}
    .nova-po-btn.primary{background:var(--accent,#6752d5);color:#fff;border-color:var(--accent,#6752d5)}
    .nova-po-btn:disabled{opacity:.5;cursor:wait}
    .nova-po-field{display:flex;flex-direction:column;gap:5px;margin:10px 0}
    .nova-po-field label{font-size:11px;font-weight:700}
    .nova-po-field textarea{box-sizing:border-box;width:100%;min-height:65px;padding:9px;border:1px solid var(--border-color,rgba(130,130,150,.3));border-radius:8px;background:var(--input-bg,transparent);color:inherit;font:inherit;font-size:11px}
    .nova-po-alert{padding:9px 11px;border-radius:8px;margin:9px 0;font-size:11px}
    .nova-po-alert.error{background:color-mix(in srgb,var(--danger,#d84b4b) 10%,var(--surface,white));color:var(--danger,#d84b4b)}
    .nova-po-alert.success{background:color-mix(in srgb,var(--success,#239c70) 10%,var(--surface,white));color:var(--success,#239c70)}
    .nova-po-total{font-size:14px;font-weight:800}
    .nova-po-preview-backdrop{position:fixed;inset:0;z-index:9999;display:flex;align-items:center;justify-content:center;padding:10px;background:rgba(0,0,0,.58)}
    .nova-po-preview-dialog{width:min(820px,100%);max-height:92vh;overflow:auto;border:1px solid var(--border-color,rgba(130,130,150,.25));border-radius:12px;background:var(--card-bg,#fff);color:var(--text-primary,inherit);box-shadow:0 18px 60px rgba(0,0,0,.3)}
    .nova-po-preview-header{position:sticky;top:0;z-index:2;display:flex;justify-content:space-between;align-items:center;gap:8px;padding:11px 13px;background:var(--card-bg,#fff);border-bottom:1px solid var(--border-color,rgba(130,130,150,.2))}
    .nova-po-preview-header strong{font-size:13px}
    .nova-po-preview-body{padding:12px}
    .nova-po-preview-section{padding:10px;margin-bottom:9px;border:1px solid var(--border-color,rgba(130,130,150,.2));border-radius:9px}
    .nova-po-preview-section h4{margin:0 0 8px;font-size:11px}
    .nova-po-preview-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}
    .nova-po-preview-field{min-width:0}
    .nova-po-preview-label{font-size:10px;opacity:.65;margin-bottom:3px}
    .nova-po-preview-value{font-size:11px;overflow-wrap:anywhere;white-space:pre-wrap}
    .nova-po-preview-table-wrap{overflow-x:auto}
    .nova-po-preview-table{width:100%;min-width:570px;border-collapse:collapse;font-size:10px}
    .nova-po-preview-table th,.nova-po-preview-table td{padding:7px;border-bottom:1px solid var(--border-color,rgba(130,130,150,.2));text-align:start}
    @media(max-width:560px){.nova-po-preview-grid{grid-template-columns:1fr}.nova-po{padding:9px}}
  `;

  const previewFields = currentOrder ? [
    [t.number, currentOrder.po_number],
    [t.supplier, currentOrder.supplier_name_snapshot],
    [t.created, dateText(currentOrder.created_at)],
    [t.issuedAt, currentOrder.issued_at ? dateText(currentOrder.issued_at) : null],
    [t.currency, currentOrder.currency],
    [t.payment, currentOrder.payment_terms_snapshot],
    [t.delivery, currentOrder.delivery_terms_snapshot],
    [t.deliveryDays, currentOrder.delivery_days_snapshot == null ? null : `${currentOrder.delivery_days_snapshot} ${t.days}`],
    [t.location, currentOrder.delivery_location_snapshot],
  ] : [];

  return (
    <>
      <style>{styles}</style>

      <section className="nova-po" dir={rtl ? "rtl" : "ltr"}>
        <div className="nova-po-head">
          <div>
            <h3>{t.title}</h3>
            <p>{t.subtitle}</p>
          </div>

          <button
            type="button"
            className="nova-po-btn"
            onClick={loadData}
            disabled={loading || saving}
          >
            <RefreshCw size={13} />
            {t.refresh}
          </button>
        </div>

        {error && <div className="nova-po-alert error">{error}</div>}
        {notice && <div className="nova-po-alert success">{notice}</div>}
        {loading && <p>{t.loading}</p>}

        {!loading && !approvedDecision && <p>{t.noApproval}</p>}

        {!loading && approvedDecision && !currentOrder && (
          <div className="nova-po-card">
            <p>{t.noOrders}</p>
            <button
              type="button"
              className="nova-po-btn primary"
              onClick={handleCreate}
              disabled={saving}
            >
              <Plus size={13} />
              {saving ? t.saving : t.create}
            </button>
          </div>
        )}

        {!loading && currentOrder && (
          <article className="nova-po-card">
            <div className="nova-po-head">
              <strong>{currentOrder.po_number}</strong>
              <span className="nova-po-tag">
                {currentOrder.status === "received" ? t.received : currentOrder.status === "issued" ? t.issued : t.draft}
              </span>
            </div>

            <div className="nova-po-meta">
              <span>{t.supplier}: {currentOrder.supplier_name_snapshot || "—"}</span>
              <span>{t.created}: {dateText(currentOrder.created_at)}</span>
            </div>

            <div className="nova-po-row">
              <strong className="nova-po-total">
                {money(currentOrder.total_amount)} {currentOrder.currency}
              </strong>

              <div className="nova-po-actions">
                <button
                  type="button"
                  className="nova-po-btn"
                  onClick={() => setPreviewOpen(true)}
                >
                  <Eye size={13} />
                  {t.preview}
                </button>

                <button
                  type="button"
                  className="nova-po-btn"
                  onClick={() => printOrder(currentOrder)}
                >
                  <Printer size={13} />
                  {language === "ar" ? "طباعة" : language === "fr" ? "Imprimer" : "Print"}
                </button>
              </div>
            </div>

            {currentOrder.status === "draft" && (
              <div className="nova-po-card">
                {issueFormId !== currentOrder.id ? (
                  <button
                    type="button"
                    className="nova-po-btn primary"
                    onClick={() => setIssueFormId(currentOrder.id)}
                  >
                    {t.issue}
                  </button>
                ) : (
                  <>
                    <div className="nova-po-field">
                      <label>{t.issueComment} *</label>
                      <textarea
                        value={issueComment}
                        onChange={(event) => setIssueComment(event.target.value)}
                        placeholder={t.issueHint}
                        minLength={3}
                        maxLength={2000}
                      />
                    </div>

                    <div className="nova-po-actions">
                      <button
                        type="button"
                        className="nova-po-btn"
                        onClick={() => {
                          setIssueFormId("");
                          setIssueComment("");
                        }}
                        disabled={saving}
                      >
                        {t.cancel}
                      </button>

                      <button
                        type="button"
                        className="nova-po-btn primary"
                        onClick={() => handleIssue(currentOrder.id)}
                        disabled={saving}
                      >
                        {saving ? t.saving : t.issue}
                      </button>
                    </div>
                  </>
                )}
              </div>
            )}
          </article>
        )}
      </section>

      {previewOpen && currentOrder && (
        <div
          className="nova-po-preview-backdrop"
          dir={rtl ? "rtl" : "ltr"}
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setPreviewOpen(false);
          }}
        >
          <div
            className="nova-po-preview-dialog"
            role="dialog"
            aria-modal="true"
            aria-label={t.details}
          >
            <div className="nova-po-preview-header">
              <strong>{t.details}: {currentOrder.po_number}</strong>
              <button
                type="button"
                className="nova-po-btn"
                onClick={() => setPreviewOpen(false)}
              >
                <X size={14} />
                {t.close}
              </button>
            </div>

            <div className="nova-po-preview-body">
              <section className="nova-po-preview-section">
                <h4>{t.details}</h4>
                <div className="nova-po-preview-grid">
                  {previewFields.map(([label, value]) =>
                    value !== null && value !== undefined && value !== "" ? (
                      <div className="nova-po-preview-field" key={label}>
                        <div className="nova-po-preview-label">{label}</div>
                        <div className="nova-po-preview-value">{value}</div>
                      </div>
                    ) : null
                  )}
                </div>
              </section>

              <section className="nova-po-preview-section">
                <h4>{t.items}</h4>

                {(currentOrder.items || []).length > 0 ? (
                  <div className="nova-po-preview-table-wrap">
                    <table className="nova-po-preview-table">
                      <thead>
                        <tr>
                          <th>{t.description}</th>
                          <th>{t.specification}</th>
                          <th>{t.quantity}</th>
                          <th>{t.unit}</th>
                          <th>{t.unitPrice}</th>
                          <th>{t.lineTotal}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(currentOrder.items || []).map((item, index) => (
                          <tr key={item.id || index}>
                            <td>{item.item_description || "—"}</td>
                            <td>{item.specification || "—"}</td>
                            <td>{item.quantity ?? "—"}</td>
                            <td>{item.unit || "—"}</td>
                            <td>{money(item.unit_price)} {item.currency || currentOrder.currency}</td>
                            <td>{money(item.line_total)} {item.currency || currentOrder.currency}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <p>{t.noItems}</p>
                )}
              </section>

              <section className="nova-po-preview-section">
                <h4>{t.amount}</h4>
                <div className="nova-po-preview-grid">
                  <div className="nova-po-preview-field">
                    <div className="nova-po-preview-label">{t.subtotal}</div>
                    <div className="nova-po-preview-value">
                      {money(currentOrder.subtotal_amount)} {currentOrder.currency}
                    </div>
                  </div>
                  <div className="nova-po-preview-field">
                    <div className="nova-po-preview-label">{t.tax}</div>
                    <div className="nova-po-preview-value">
                      {money(currentOrder.tax_amount)} {currentOrder.currency}
                    </div>
                  </div>
                  <div className="nova-po-preview-field">
                    <div className="nova-po-preview-label">{t.discount}</div>
                    <div className="nova-po-preview-value">
                      {money(currentOrder.discount_amount)} {currentOrder.currency}
                    </div>
                  </div>
                  <div className="nova-po-preview-field">
                    <div className="nova-po-preview-label">{t.amount}</div>
                    <div className="nova-po-preview-value">
                      <strong>{money(currentOrder.total_amount)} {currentOrder.currency}</strong>
                    </div>
                  </div>
                </div>
              </section>

              <div className="nova-po-actions">
                <button
                  type="button"
                  className="nova-po-btn"
                  onClick={() => printOrder(currentOrder)}
                >
                  <Printer size={13} />
                  {language === "ar" ? "طباعة" : language === "fr" ? "Imprimer" : "Print"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
