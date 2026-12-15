import { NOVA_COMMON_TRANSLATIONS, NOVA_MODULE_TITLES } from "./i18n/common.js";
import { useEffect, useMemo, useState } from "react";
import { BarChart3, Download, Printer, LoaderCircle } from "lucide-react";
import { getSuppliers, getAccountsInvoices, getAccountsPayableAging } from "./services/api";
import { getPurchaseOrders } from "./services/awards";
import { getManualPurchaseOrders } from "./services/manualPurchaseOrders";
import { loadSharedMaterialCatalog } from "./services/materialCatalog";
import { getInventoryReceipts } from "./services/inventory";

const copy = {
  ar: {
    title: "تقارير المشتريات", subtitle: "تحليل كميات وقيمة أوامر الشراء الصادرة حسب فئة المادة والبند",
    from: "من تاريخ", to: "إلى تاريخ", supplier: "المورد", allSuppliers: "كل الموردين",
    orders: "أوامر شراء صادرة", quantity: "الكمية المتعاقد عليها", value: "قيمة الالتزامات الشرائية",
    category: "الصنف / فئة المادة", total: "الإجمالي", loading: "جارٍ تحميل أوامر الشراء الصادرة...",
    empty: "لا توجد أوامر شراء صادرة ضمن عوامل التصفية المحددة.",
    noData: "لا توجد بيانات كافية لعرض الرسم البياني.", error: "تعذر تحميل تقرير المشتريات.",
    barTitle: "حجم المشتريات حسب الصنف (بالكمية)", pieTitle: "توزيع الكميات حسب الصنف",
    export: "تصدير CSV", print: "طباعة التقرير", currencyNote: "تُعرض القيم منفصلة حسب العملة ولا يتم جمع عملات مختلفة.",
    uncategorized: "غير مصنف",
    apOutstanding: "الرصيد المستحق للموردين", apPendingLedger: "دفعات بانتظار الترحيل", apAging: "أعمار الذمم الدائنة", apAsOf: "كما في تاريخ", apCurrency: "العملة", apBucket: "فترة الاستحقاق", apCount: "عدد الاستحقاقات", apAmount: "الرصيد المتبقي", apBasisNote: "الرصيد محسوب من قيود فواتير الموردين ودفعاتهم المرحلة حتى تاريخ التقرير؛ الدفعات غير المرحلة تظهر منفصلة.", bucketCurrent: "غير مستحق", bucket1_30: "1–30 يوماً", bucket31_60: "31–60 يوماً", bucket61_90: "61–90 يوماً", bucketOver90: "أكثر من 90 يوماً", bucketUnscheduled: "دون جدول سداد", supplierPerformance: "مؤشرات أداء الموردين", deliveryRate: "نسبة التسليم في الموعد", evaluatedOrders: "أوامر قابلة للتقييم", lateDeliveries: "تسليمات متأخرة", reviewedInvoices: "فواتير احتاجت مراجعة إدارية", supplierName: "المورد", noDeliveryData: "لا توجد بيانات موعد تسليم كافية للتقييم.", avgDays: "متوسط أيام التأخير", deliveryMethodNote: "يُحتسب الالتزام بالموعد للطلبات المكتملة فقط عند توفر مدة التوريد المسجلة وتاريخ الاستلام المرحّل.",
    receipts: "استلامات البضائع المرحلة", receivedQuantity: "الكمية المستلمة", approvedInvoices: "فواتير الموردين المعتمدة", invoiceValue: "قيمة الفواتير المعتمدة", reconciliationNote: "تُعرض التزامات أوامر الشراء واستلامات البضائع وفواتير الموردين المعتمدة كلٌ على حدة، ولا تُجمع معاً.",
  },
  en: {
    title: "Procurement Reports", subtitle: "Issued purchase order quantities and commitments by material category and item",
    from: "From date", to: "To date", supplier: "Supplier", allSuppliers: "All suppliers",
    orders: "Issued purchase orders", quantity: "Committed quantity", value: "Purchase commitments",
    category: "Category / Material", total: "Total", loading: "Loading issued purchase orders...",
    empty: "No issued purchase orders match the selected filters.",
    noData: "Not enough data to display this chart.", error: "Could not load procurement report.",
    barTitle: "Purchase volume by category (quantity)", pieTitle: "Quantity distribution by category",
    export: "Export CSV", print: "Print report", currencyNote: "Values remain separated by currency; different currencies are never added together.",
    uncategorized: "Uncategorized",
    apOutstanding: "Supplier AP outstanding", apPendingLedger: "Payments awaiting ledger posting", apAging: "Accounts payable aging", apAsOf: "As of", apCurrency: "Currency", apBucket: "Aging bucket", apCount: "Due items", apAmount: "Outstanding balance", apBasisNote: "Balances are derived from posted supplier invoice and payment journals as of the report date; unposted payments are shown separately.", bucketCurrent: "Current", bucket1_30: "1–30 days", bucket31_60: "31–60 days", bucket61_90: "61–90 days", bucketOver90: "Over 90 days", bucketUnscheduled: "Unscheduled", supplierPerformance: "Supplier performance indicators", deliveryRate: "On-time delivery rate", evaluatedOrders: "Evaluable orders", lateDeliveries: "Late deliveries", reviewedInvoices: "Invoices requiring manager review", supplierName: "Supplier", noDeliveryData: "No sufficient promised-delivery data is available for evaluation.", avgDays: "average days late", deliveryMethodNote: "On-time performance is calculated only for completed orders with a recorded delivery lead time and posted receipt date.",
    receipts: "Posted goods receipts", receivedQuantity: "Received quantity", approvedInvoices: "Approved supplier invoices", invoiceValue: "Approved invoice value", reconciliationNote: "Purchase order values, posted goods receipts, and approved supplier invoices are shown separately and are never added together.",
  },
  fr: {
    title: "Rapports des achats", subtitle: "Quantités et engagements des bons émis par catégorie et article",
    from: "Date de début", to: "Date de fin", supplier: "Fournisseur", allSuppliers: "Tous les fournisseurs",
    orders: "Bons de commande émis", quantity: "Quantité engagée", value: "Engagements d'achat",
    category: "Catégorie / Article", total: "Total", loading: "Chargement des bons émis...",
    empty: "Aucun bon émis ne correspond aux filtres.", noData: "Données insuffisantes pour ce graphique.",
    error: "Impossible de charger le rapport.", barTitle: "Volume par catégorie (quantité)",
    pieTitle: "Répartition des quantités", export: "Exporter CSV", print: "Imprimer",
    currencyNote: "Les valeurs restent séparées par devise.", uncategorized: "Non classé", apOutstanding: "Dettes fournisseurs restantes", apPendingLedger: "Paiements en attente de comptabilisation", apAging: "Ancienneté des dettes fournisseurs", apAsOf: "Au", apCurrency: "Devise", apBucket: "Échéance", apCount: "Échéances", apAmount: "Solde restant", apBasisNote: "Les soldes proviennent des écritures validées des factures et paiements fournisseurs à la date du rapport; les paiements non comptabilisés sont séparés.", bucketCurrent: "Non échue", bucket1_30: "1–30 jours", bucket31_60: "31–60 jours", bucket61_90: "61–90 jours", bucketOver90: "Plus de 90 jours", bucketUnscheduled: "Non planifiée", supplierPerformance: "Indicateurs de performance fournisseur", deliveryRate: "Taux de livraison à temps", evaluatedOrders: "Commandes évaluables", lateDeliveries: "Livraisons en retard", reviewedInvoices: "Factures ayant nécessité une revue", supplierName: "Fournisseur", noDeliveryData: "Données de délai promises insuffisantes pour evaluer.", avgDays: "retard moyen en jours", deliveryMethodNote: "Le respect du délai est calculé uniquement pour les commandes terminées avec un délai enregistré et une date de réception validée.", receipts: "Réceptions de marchandises validées", receivedQuantity: "Quantité reçue", approvedInvoices: "Factures fournisseurs approuvées", invoiceValue: "Valeur des factures approuvées", reconciliationNote: "Les commandes, les réceptions validées et les factures approuvées sont présentées séparément et ne sont jamais additionnées.",
  },
};

const PALETTE = ["#3B82F6", "#10B981", "#F59E0B", "#8B5CF6", "#EC4899", "#14B8A6", "#F97316", "#64748B"];
const asList = (value) => Array.isArray(value) ? value : Array.isArray(value?.items) ? value.items : Array.isArray(value?.data) ? value.data : Array.isArray(value?.results) ? value.results : [];
const getOrderDate = (order) => order.issued_at || order.created_at || order.order_date || order.date || order.createdAt || "";
const getLines = (order) => order.items || order.lines || order.line_items || order.order_items || [];
const getStatus = (order) => String(order.status || order.purchase_order_status || order.state || "").toLowerCase();

async function loadAll(fetchPage, companyId) {
  const all = [];
  for (let page = 0; page < 100; page += 1) {
    const rows = asList(await fetchPage(companyId, 200, page * 200));
    all.push(...rows);
    if (rows.length < 200) break;
  }
  return all;
}

function moneyByCurrency(amounts) {
  return Object.entries(amounts).sort(([a], [b]) => a.localeCompare(b))
    .map(([currency, amount]) => amount.toLocaleString(undefined, { maximumFractionDigits: 2 }) + " " + currency).join(" · ");
}

function escapeCsv(value) {
  const text = String(value ?? "");
  return '"' + text.replace(/"/g, '""') + '"';
}

export default function ProcurementReports({ company, language = "ar" }) {
  const t = { ...copy.en, ...(NOVA_COMMON_TRANSLATIONS[language] || {}), ...(copy[language] || {}) };
  const rtl = ["ar", "fa", "ur", "ps", "he"].includes(language);
  const [orders, setOrders] = useState([]);
  const [receipts, setReceipts] = useState([]);
  const [invoices, setInvoices] = useState([]);
  const [payableAging, setPayableAging] = useState({ as_of: null, invoices: [], totals: [] });
  const [suppliers, setSuppliers] = useState([]);
  const [catalogItems, setCatalogItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
  const [supplierId, setSupplierId] = useState("");

  useEffect(() => {
    let active = true;
    async function load() {
      if (!company?.id) { setOrders([]); setReceipts([]); setInvoices([]); setPayableAging({ as_of: null, invoices: [], totals: [] }); setSuppliers([]); setLoading(false); return; }
      setLoading(true);
      setError("");
      try {
        const results = await Promise.all([
          loadAll(getPurchaseOrders, company.id),
          loadAll(getManualPurchaseOrders, company.id),
          getSuppliers(company.id, true),
          getInventoryReceipts(company.id),
          getAccountsInvoices(company.id),
          loadSharedMaterialCatalog(company.id),
          getAccountsPayableAging(company.id, toDate || undefined),
        ]);
        if (!active) return;
        setOrders([
          ...results[0].map(order => ({ ...order, report_source: "rfq" })),
          ...results[1].map(order => ({ ...order, report_source: "manual" })),
        ]);
        setSuppliers(asList(results[2]));
        setReceipts(asList(results[3]));
        setInvoices(asList(results[4]));
        setCatalogItems(Array.isArray(results[5]?.items) ? results[5].items : []);
        setPayableAging(results[6] && typeof results[6] === "object" ? results[6] : { as_of: null, invoices: [], totals: [] });
      } catch (err) {
        if (active) setError(err?.message || t.error);
      } finally {
        if (active) setLoading(false);
      }
    }
    load();
    const refresh = () => load();
    window.addEventListener("nova:items-updated", refresh);
    return () => { active = false; window.removeEventListener("nova:items-updated", refresh); };
  }, [company?.id, toDate, t.error]);

  const orderByTypeAndId = useMemo(() => new Map(orders.map(order => [`${order.report_source || "rfq"}:${String(order.id)}`, order])), [orders]);
  const filteredReceipts = useMemo(() => receipts.filter(receipt => {
    if (String(receipt.status || "").toLowerCase() !== "posted") return false;
    const date = String(receipt.received_at || "").slice(0, 10);
    if (fromDate && (!date || date < fromDate)) return false;
    if (toDate && (!date || date > toDate)) return false;
    const type = receipt.purchase_order_type || "rfq";
    const order = orderByTypeAndId.get(`${type}:${String(receipt.purchase_order_id)}`);
    if (supplierId && String(order?.supplier_id || "") !== String(supplierId)) return false;
    return true;
  }), [receipts, orderByTypeAndId, fromDate, toDate, supplierId]);
  const filteredApprovedInvoices = useMemo(() => invoices.filter(invoice => {
    if (String(invoice.status || "").toLowerCase() !== "approved") return false;
    const date = String(invoice.invoice_date || invoice.created_at || "").slice(0, 10);
    if (fromDate && (!date || date < fromDate)) return false;
    if (toDate && (!date || date > toDate)) return false;
    if (supplierId && String(invoice.supplier_id || "") !== String(supplierId)) return false;
    return true;
  }), [invoices, fromDate, toDate, supplierId]);
  const receiptSummary = useMemo(() => ({
    count: filteredReceipts.length,
    quantitiesByUnit: filteredReceipts.reduce((totals, receipt) => {
      (receipt.lines || []).forEach((line) => {
        const unit = String(line.unit || "—").trim() || "—";
        totals[unit] = (totals[unit] || 0) + (Number(line.quantity) || 0);
      });
      return totals;
    }, {}),
  }), [filteredReceipts]);
  const invoiceSummary = useMemo(() => ({
    count: filteredApprovedInvoices.length,
    amounts: filteredApprovedInvoices.reduce((totals, invoice) => {
      const currency = String(invoice.currency || company?.currency || "AED").toUpperCase();
      totals[currency] = (totals[currency] || 0) + (Number(invoice.total_amount) || 0);
      return totals;
    }, {}),
  }), [filteredApprovedInvoices, company?.currency]);

  const payableAgingSummary = useMemo(() => {
    const rows = (Array.isArray(payableAging?.invoices) ? payableAging.invoices : [])
      .filter(row => !supplierId || String(row.supplier_id || "") === String(supplierId));
    const outstanding = {};
    const pendingLedger = {};
    const buckets = {};
    rows.forEach(row => {
      const currency = String(row.currency || company?.currency || "AED").toUpperCase();
      const amount = Number(row.outstanding) || 0;
      const pending = Number(row.pending_ledger_amount) || 0;
      outstanding[currency] = (outstanding[currency] || 0) + amount;
      pendingLedger[currency] = (pendingLedger[currency] || 0) + pending;
      const key = currency + ":" + String(row.bucket || "unscheduled");
      if (!buckets[key]) buckets[key] = { currency, bucket: row.bucket || "unscheduled", amount: 0, count: 0 };
      buckets[key].amount += amount;
      buckets[key].count += 1;
    });
    return { outstanding, pendingLedger, buckets: Object.values(buckets).sort((a,b) => a.currency.localeCompare(b.currency) || a.bucket.localeCompare(b.bucket)) };
  }, [payableAging, supplierId, company?.currency]);



  const catalogById = useMemo(() => new Map(catalogItems.map(item => [String(item.id), item])), [catalogItems]);
  const catalogByNo = useMemo(() => new Map(catalogItems.map(item => [String(item.item_no || "").toLowerCase(), item])), [catalogItems]);

  const filteredOrders = useMemo(() => orders.filter(order => {
    const status = getStatus(order);
    if (status.includes("cancel") || status.includes("void") || status.includes("draft") || status.includes("deleted")) return false;
    const date = getOrderDate(order).slice(0, 10);
    if (fromDate && (!date || date < fromDate)) return false;
    if (toDate && (!date || date > toDate)) return false;
    if (supplierId && String(order.supplier_id || order.vendor_id || "") !== String(supplierId)) return false;
    return true;
  }), [orders, fromDate, toDate, supplierId]);

  const supplierPerformance = useMemo(() => {
    const receiptGroups = new Map();
    filteredReceipts.filter(row => String(row.status || "").toLowerCase() === "posted").forEach(row => {
      const key = String(row.purchase_order_type || "rfq") + ":" + String(row.purchase_order_id);
      if (!receiptGroups.has(key)) receiptGroups.set(key, []);
      receiptGroups.get(key).push(row);
    });
    const metrics = new Map();
    const ensure = (supplierId, name) => {
      const key = String(supplierId || "unknown");
      if (!metrics.has(key)) metrics.set(key, {
        supplierId: key, name: name || suppliers.find(s => String(s.id) === key)?.name || key,
        issued: 0, received: 0, evaluated: 0, onTime: 0, late: 0, lateDays: 0, reviewedInvoices: 0,
      });
      return metrics.get(key);
    };
    filteredOrders.forEach(order => {
      const status = getStatus(order);
      if (!["issued", "received"].includes(status)) return;
      const row = ensure(order.supplier_id || order.vendor_id, order.supplier_name_snapshot || order.supplier_name);
      row.issued += 1;
      if (status !== "received") return;
      row.received += 1;
      const rawLeadDays = order.delivery_days_snapshot;
      const leadDays = Number(rawLeadDays);
      const issuedAt = order.issued_at;
      if (rawLeadDays === null || rawLeadDays === undefined || rawLeadDays === "" || !Number.isInteger(leadDays) || leadDays < 0 || !issuedAt) return;
      const receiptKey = String(order.report_source || "rfq") + ":" + String(order.id);
      const receiptRows = receiptGroups.get(receiptKey) || [];
      if (!receiptRows.length) return;
      const finalReceiptDate = receiptRows.reduce((latest, receipt) => {
        const value = String(receipt.received_at || "").slice(0,10);
        return value && value > latest ? value : latest;
      }, "");
      const issuedDate = new Date(issuedAt);
      if (Number.isNaN(issuedDate.getTime())) return;
      issuedDate.setUTCDate(issuedDate.getUTCDate() + leadDays);
      const dueDate = issuedDate.toISOString().slice(0,10);
      if (!finalReceiptDate) return;
      row.evaluated += 1;
      if (finalReceiptDate <= dueDate) row.onTime += 1;
      else {
        row.late += 1;
        row.lateDays += Math.max(0, Math.round((Date.parse(finalReceiptDate + "T00:00:00Z") - Date.parse(dueDate + "T00:00:00Z")) / 86400000));
      }
    });
    filteredApprovedInvoices.forEach(invoice => {
      if (!["po_only", "price_variance"].includes(String(invoice.match_status || ""))) return;
      const row = ensure(invoice.supplier_id, invoice.supplier_name);
      row.reviewedInvoices += 1;
    });
    return [...metrics.values()].sort((a,b) => b.evaluated - a.evaluated || b.issued - a.issued || a.name.localeCompare(b.name));
  }, [filteredReceipts, filteredOrders, filteredApprovedInvoices, suppliers]);

  const report = useMemo(() => {
    const groups = new Map();
    const orderKeys = new Set();
    let totalQuantity = 0;
    const totalAmounts = {};
    filteredOrders.forEach((order, orderIndex) => {
      const orderKey = String(order.report_source || "po") + ":" + String(order.id || order.po_number || orderIndex);
      orderKeys.add(orderKey);
      getLines(order).forEach((line) => {
        const catalogItem = catalogById.get(String(line.catalog_item_id || line.item_id || "")) ||
          catalogByNo.get(String(line.item_no || "").toLowerCase());
        const category = String(catalogItem?.material_category || catalogItem?.category || line.material_category || line.category || line.item_category || line.category_name || t.uncategorized).trim() || t.uncategorized;
        const quantity = Number(line.quantity ?? line.qty ?? 0) || 0;
        const unitPrice = Number(line.unit_price ?? line.unitPrice ?? line.price ?? 0) || 0;
        const rawLineValue = line.line_total ?? line.total_price ?? line.amount;
        const lineValue = rawLineValue === undefined || rawLineValue === null || rawLineValue === "" ? quantity * unitPrice : (Number(rawLineValue) || 0);
        const currency = String(line.currency || order.currency || company?.currency || "AED").toUpperCase();
        if (!groups.has(category)) groups.set(category, { category, orders: new Set(), quantity: 0, amounts: {} });
        const group = groups.get(category);
        group.orders.add(orderKey);
        group.quantity += quantity;
        group.amounts[currency] = (group.amounts[currency] || 0) + lineValue;
        totalQuantity += quantity;
        totalAmounts[currency] = (totalAmounts[currency] || 0) + lineValue;
      });
    });
    return {
      rows: [...groups.values()].map(group => ({ ...group, orderCount: group.orders.size }))
        .sort((a, b) => b.quantity - a.quantity),
      orderCount: orderKeys.size, totalQuantity, totalAmounts,
    };
  }, [filteredOrders, catalogById, catalogByNo, company?.currency, t.uncategorized]);

  const maxQuantity = Math.max(1, ...report.rows.map(row => row.quantity));
  const totalChartQuantity = report.rows.reduce((sum, row) => sum + row.quantity, 0);
  let angle = 0;
  const donutParts = report.rows.map((row, index) => {
    const start = angle;
    const share = totalChartQuantity > 0 ? row.quantity / totalChartQuantity * 100 : 0;
    angle += share;
    return PALETTE[index % PALETTE.length] + " " + start + "% " + angle + "%";
  });
  const donutStyle = donutParts.length ? { background: "conic-gradient(" + donutParts.join(",") + ")" } : {};

  function exportCsv() {
    const header = [t.category, t.orders, t.quantity, t.value];
    const rows = report.rows.map(row => [row.category, row.orderCount, row.quantity, moneyByCurrency(row.amounts)]);
    const csv = "\uFEFF" + [header, ...rows, [t.total, report.orderCount, report.totalQuantity, moneyByCurrency(report.totalAmounts)]]
      .map(row => row.map(escapeCsv).join(",")).join("\r\n");
    const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8;" }));
    const link = document.createElement("a");
    link.href = url; link.download = "nova-procurement-report.csv"; link.click();
    URL.revokeObjectURL(url);
  }

  const styles = [
    ".nova-proc-report{color:var(--text-primary,var(--text,inherit));margin:12px 0;font-size:13px;min-width:0}",
    ".nova-proc-report *{box-sizing:border-box}",
    ".nova-proc-report-head{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:wrap;margin-bottom:16px}",
    ".nova-proc-report h2{margin:0 0 5px;font-size:19px;font-weight:800}",
    ".nova-proc-report p{margin:0;color:var(--muted,#888);font-size:12px}",
    ".nova-proc-report-actions,.nova-proc-report-filters{display:flex;gap:8px;align-items:end;flex-wrap:wrap}",
    ".nova-proc-report-btn{height:36px;padding:0 11px;border:1px solid var(--border-color,rgba(130,130,150,.25));border-radius:7px;background:var(--card-bg,transparent);color:inherit;display:inline-flex;align-items:center;gap:7px;font:inherit;cursor:pointer}",
    ".nova-proc-report-filters{padding:12px;margin:14px 0;border:1px solid var(--border-color,rgba(130,130,150,.2));border-radius:9px;background:var(--card-bg,transparent)}",
    ".nova-proc-report-field{display:flex;flex-direction:column;gap:5px;min-width:155px;flex:1}",
    ".nova-proc-report-field label{font-size:11px;font-weight:700}",
    ".nova-proc-report-field input,.nova-proc-report-field select{height:36px;padding:0 9px;border:1px solid var(--border-color,rgba(130,130,150,.25));border-radius:6px;background:var(--input-bg,transparent);color:inherit;font:inherit}",
    ".nova-proc-report-summary{display:grid;grid-template-columns:repeat(auto-fit,minmax(175px,1fr));gap:10px;margin:12px 0}",
    ".nova-proc-report-card{padding:14px;border:1px solid var(--border-color,rgba(130,130,150,.18));border-radius:9px;background:var(--card-bg,transparent);min-width:0}",
    ".nova-proc-report-card span{display:block;color:var(--muted,#888);font-size:11px;margin-bottom:7px}",
    ".nova-proc-report-card strong{font-size:18px;font-weight:800;overflow-wrap:anywhere}",
    ".nova-proc-report-charts{display:grid;grid-template-columns:minmax(0,1.4fr) minmax(240px,.8fr);gap:12px;margin:14px 0}",
    ".nova-proc-report-panel{padding:14px;border:1px solid var(--border-color,rgba(130,130,150,.18));border-radius:9px;background:var(--card-bg,transparent);min-width:0}",
    ".nova-proc-report-panel h3{font-size:13px;margin:0 0 14px;font-weight:750}",
    ".nova-proc-bars{display:flex;flex-direction:column;gap:11px}",
    ".nova-proc-bar-row{display:grid;grid-template-columns:minmax(80px,1fr) minmax(70px,2fr) auto;gap:9px;align-items:center;font-size:11px}",
    ".nova-proc-bar-label{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}",
    ".nova-proc-bar-track{height:11px;border-radius:20px;background:var(--surface-2,rgba(130,130,150,.12));overflow:hidden}",
    ".nova-proc-bar-fill{height:100%;border-radius:20px;background:var(--accent,#3B82F6);min-width:2px}",
    ".nova-proc-donut-wrap{display:flex;align-items:center;justify-content:center;gap:16px;flex-wrap:wrap}",
    ".nova-proc-donut{width:148px;height:148px;border-radius:50%;position:relative;flex:0 0 auto}",
    ".nova-proc-donut:after{content:'';position:absolute;inset:28px;border-radius:50%;background:var(--card-bg,#fff)}",
    ".nova-proc-legend{display:flex;flex-direction:column;gap:7px;font-size:11px;max-width:100%}",
    ".nova-proc-legend-item{display:flex;align-items:center;gap:7px}",
    ".nova-proc-dot{width:9px;height:9px;border-radius:2px;flex:0 0 auto}",
    ".nova-proc-table-wrap{overflow:auto;border:1px solid var(--border-color,rgba(130,130,150,.2));border-radius:8px;margin-top:12px}",
    ".nova-proc-report table{width:100%;min-width:620px;border-collapse:collapse}",
    ".nova-proc-report th,.nova-proc-report td{padding:11px 12px;border-bottom:1px solid var(--border-color,rgba(130,130,150,.14));text-align:start}",
    ".nova-proc-report th{font-weight:750;background:var(--surface-2,rgba(130,130,150,.07));white-space:nowrap}",
    ".nova-proc-report tfoot td{font-weight:800}",
    ".nova-proc-report-empty,.nova-proc-report-loading{padding:26px;text-align:center;color:var(--muted,#888)}",
    ".nova-proc-report-loading svg{animation:nova-proc-spin 1s linear infinite}",
    ".nova-proc-report-error{padding:12px;border-radius:7px;color:#c44;background:rgba(210,60,60,.09);margin:10px 0}",
    ".nova-proc-report-note{font-size:11px;color:var(--muted,#888);margin-top:10px}",
    "@keyframes nova-proc-spin{to{transform:rotate(360deg)}}",
    "@media(max-width:760px){.nova-proc-report-summary{grid-template-columns:1fr}.nova-proc-report-charts{grid-template-columns:1fr}.nova-proc-report-head{align-items:stretch}.nova-proc-report-actions .nova-proc-report-btn{flex:1;justify-content:center}}",
    "@media print{.nova-proc-report-filters,.nova-proc-report-actions{display:none!important}.nova-proc-report-panel,.nova-proc-report-card{break-inside:avoid}}"
  ].join("\n");

  return (
    <>
      <style>{styles}</style>
      <section className="nova-proc-report" dir={rtl ? "rtl" : "ltr"}>
        <div className="nova-proc-report-head">
          <div><h2>{(NOVA_MODULE_TITLES[language]?.procurementReports || t.title)}</h2><p>{t.subtitle}</p></div>
          <div className="nova-proc-report-actions">
            <button type="button" className="nova-proc-report-btn" onClick={exportCsv}><Download size={15}/>{t.export}</button>
            <button type="button" className="nova-proc-report-btn" onClick={() => window.print()}><Printer size={15}/>{t.print}</button>
          </div>
        </div>
        <div className="nova-proc-report-filters">
          <div className="nova-proc-report-field"><label>{t.from}</label><input type="date" value={fromDate} onChange={e => setFromDate(e.target.value)} max={toDate || undefined}/></div>
          <div className="nova-proc-report-field"><label>{t.to}</label><input type="date" value={toDate} onChange={e => setToDate(e.target.value)} min={fromDate || undefined}/></div>
          <div className="nova-proc-report-field"><label>{t.supplier}</label><select value={supplierId} onChange={e => setSupplierId(e.target.value)}><option value="">{t.allSuppliers}</option>{suppliers.map(s => <option key={s.id} value={s.id}>{s.name || s.supplier_code || s.id}</option>)}</select></div>
        </div>
        {error && <div className="nova-proc-report-error" role="alert">{error}</div>}
        {loading ? <div className="nova-proc-report-loading"><LoaderCircle size={20}/> {t.loading}</div> : <>
          <div className="nova-proc-report-summary">
            <div className="nova-proc-report-card"><span>{t.orders}</span><strong>{report.orderCount.toLocaleString()}</strong></div>
            <div className="nova-proc-report-card"><span>{t.quantity}</span><strong>{report.totalQuantity.toLocaleString(undefined,{maximumFractionDigits:3})}</strong></div>
            <div className="nova-proc-report-card"><span>{t.value}</span><strong style={{fontSize:14}}>{moneyByCurrency(report.totalAmounts)}</strong></div>
          </div>
          <div className="nova-proc-report-charts">
            <section className="nova-proc-report-panel"><h3><BarChart3 size={15} style={{verticalAlign:"middle",marginInlineEnd:6}}/>{t.barTitle}</h3>
              {report.rows.length ? <div className="nova-proc-bars">{report.rows.map(row => <div className="nova-proc-bar-row" key={row.category}><span className="nova-proc-bar-label" title={row.category}>{row.category}</span><div className="nova-proc-bar-track"><div className="nova-proc-bar-fill" style={{width:(row.quantity/maxQuantity*100)+"%"}}/></div><strong>{row.quantity.toLocaleString(undefined,{maximumFractionDigits:3})}</strong></div>)}</div> : <div className="nova-proc-report-empty">{t.noData}</div>}
            </section>
            <section className="nova-proc-report-panel"><h3>{t.pieTitle}</h3>
              {totalChartQuantity > 0 ? <div className="nova-proc-donut-wrap"><div className="nova-proc-donut" style={donutStyle}/><div className="nova-proc-legend">{report.rows.map((row,index)=><div className="nova-proc-legend-item" key={row.category}><span className="nova-proc-dot" style={{background:PALETTE[index%PALETTE.length]}}/><span>{row.category} · {(row.quantity/totalChartQuantity*100).toFixed(1)}%</span></div>)}</div></div> : <div className="nova-proc-report-empty">{t.noData}</div>}
            </section>
          </div>
          <div className="nova-proc-table-wrap"><table><thead><tr><th>{t.category}</th><th>{t.orders}</th><th>{t.quantity}</th><th>{t.value}</th></tr></thead>
            <tbody>{report.rows.length ? report.rows.map(row=><tr key={row.category}><td>{row.category}</td><td>{row.orderCount.toLocaleString()}</td><td>{row.quantity.toLocaleString(undefined,{maximumFractionDigits:3})}</td><td>{moneyByCurrency(row.amounts) || "—"}</td></tr>) : <tr><td colSpan="4" className="nova-proc-report-empty">{t.empty}</td></tr>}</tbody>
            <tfoot><tr><td>{t.total}</td><td>{report.orderCount.toLocaleString()}</td><td>{report.totalQuantity.toLocaleString(undefined,{maximumFractionDigits:3})}</td><td>{moneyByCurrency(report.totalAmounts) || "—"}</td></tr></tfoot>
          </table></div>
          <p className="nova-proc-report-note">{t.currencyNote}</p>
          <div className="nova-proc-report-summary">
            <div className="nova-proc-report-card"><span>{t.receipts}</span><strong>{receiptSummary.count.toLocaleString()}</strong></div>
            <div className="nova-proc-report-card"><span>{t.receivedQuantity}</span><strong>{Object.entries(receiptSummary.quantitiesByUnit).sort(([a],[b]) => a.localeCompare(b)).map(([unit, quantity]) => `${quantity.toLocaleString(undefined,{maximumFractionDigits:3})} ${unit}`).join(" · ") || "—"}</strong></div>
            <div className="nova-proc-report-card"><span>{t.approvedInvoices}</span><strong>{invoiceSummary.count.toLocaleString()}</strong></div>
            <div className="nova-proc-report-card"><span>{t.invoiceValue}</span><strong style={{fontSize:14}}>{moneyByCurrency(invoiceSummary.amounts) || "—"}</strong></div>
          </div>
          <p className="nova-proc-report-note">{t.reconciliationNote}</p>
          <section className="nova-proc-report-panel" aria-label={t.apAging}>
            <h3>{t.apAging} · {t.apAsOf} {payableAging?.as_of ? String(payableAging.as_of).slice(0,10) : (toDate || "—")}</h3>
            <div className="nova-proc-report-summary">
              <div className="nova-proc-report-card"><span>{t.apOutstanding}</span><strong style={{fontSize:14}}>{moneyByCurrency(payableAgingSummary.outstanding) || "—"}</strong></div>
              <div className="nova-proc-report-card"><span>{t.apPendingLedger}</span><strong style={{fontSize:14}}>{moneyByCurrency(payableAgingSummary.pendingLedger) || "—"}</strong></div>
            </div>
            <div className="nova-proc-table-wrap"><table><thead><tr><th>{t.apCurrency}</th><th>{t.apBucket}</th><th>{t.apAmount}</th><th>{t.apCount}</th></tr></thead>
              <tbody>{payableAgingSummary.buckets.length ? payableAgingSummary.buckets.map(row=><tr key={row.currency+":"+row.bucket}><td>{row.currency}</td><td>{t["bucket" + (row.bucket === "1_30" ? "1_30" : row.bucket === "31_60" ? "31_60" : row.bucket === "61_90" ? "61_90" : row.bucket === "over_90" ? "Over90" : row.bucket === "unscheduled" ? "Unscheduled" : "Current")] || row.bucket}</td><td>{row.amount.toLocaleString(undefined,{maximumFractionDigits:2})} {row.currency}</td><td>{row.count.toLocaleString()}</td></tr>) : <tr><td colSpan="4" className="nova-proc-report-empty">{t.empty}</td></tr>}</tbody>
            </table></div>
            <p className="nova-proc-report-note">{t.apBasisNote}</p>
          </section>
          <section className="nova-proc-report-panel" aria-label={t.supplierPerformance}>
            <h3>{t.supplierPerformance}</h3>
            <div className="nova-proc-table-wrap"><table><thead><tr><th>{t.supplierName}</th><th>{t.orders}</th><th>{t.evaluatedOrders}</th><th>{t.deliveryRate}</th><th>{t.lateDeliveries}</th><th>{t.reviewedInvoices}</th></tr></thead>
              <tbody>{supplierPerformance.length ? supplierPerformance.map(row=><tr key={row.supplierId}><td>{row.name}</td><td>{row.issued.toLocaleString()}</td><td>{row.evaluated.toLocaleString()}</td><td>{row.evaluated ? ((row.onTime / row.evaluated) * 100).toFixed(1) + "%" : "—"}</td><td>{row.late.toLocaleString()}{row.late ? " · " + (row.lateDays / row.late).toFixed(1) + " " + t.avgDays : ""}</td><td>{row.reviewedInvoices.toLocaleString()}</td></tr>) : <tr><td colSpan="6" className="nova-proc-report-empty">{t.noDeliveryData}</td></tr>}</tbody>
            </table></div>
            <p className="nova-proc-report-note">{t.deliveryMethodNote}</p>
          </section>
        </>}
      </section>
    </>
  );
}
