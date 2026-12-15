import { NOVA_COMMON_TRANSLATIONS, NOVA_MODULE_TITLES } from "./i18n/common.js";
import { useCallback, useEffect, useMemo, useState } from "react";
import DocumentActionBar from "./DocumentActionBar";
import AISmartSearch, { matchesSmartFilters } from "./AISmartSearch";
import {
  Plus, RefreshCw, FileText, X, Printer, Download,
  Search, ArrowUpDown, Eye, FileClock, Bell, RefreshCw as RefreshIcon, ChevronDown, Save, Trash2,
} from "lucide-react";

import {
  getPurchaseOrders,
  getPurchaseOrder,
  issuePurchaseOrder,
  cancelPurchaseOrder,
} from "./services/awards";

import {
  getManualPurchaseOrders,
  issueManualPurchaseOrder,
  cancelManualPurchaseOrder,
} from "./services/manualPurchaseOrders";

import ManualPurchaseOrderForm from "./ManualPurchaseOrderForm";
import PurchaseOrderAuditPanel from "./PurchaseOrderAuditPanel";
import ProcurementWorkspace from "./ProcurementWorkspace";
import { getSuppliers, getStandardViews, getDefaultStandardView, createStandardView, downloadExport } from "./services/api";
import { loadSharedMaterialCatalog } from "./services/materialCatalog";

const translations = {
  ar: {
    title: "أوامر الشراء",
    subtitle: "إدارة ومتابعة أوامر الشراء اليدوية والأوامر الناتجة عن طلبات عروض الأسعار",
    workspaceOrders: "أوامر الشراء", workspaceRequests: "طلبات الشراء",
    create: "إنشاء أمر شراء جديد",
    refresh: "تحديث",
    loading: "جارٍ تحميل أوامر الشراء...",
    empty: "لا توجد أوامر شراء مطابقة.",
    draft: "مسودة",
    issued: "صادر",
    received: "تم الاستلام بالكامل",
    cancelled: "ملغاة",
    cancelledStatus: "ملغى",
    all: "الكل",
    drafts: "المسودات",
    issuedOrders: "الأوامر الصادرة",
    number: "رقم الأمر",
    supplier: "المورد",
    date: "تاريخ الإنشاء",
    issuedAt: "تاريخ الإصدار",
    amount: "الإجمالي",
    description: "الوصف",
    specification: "المواصفات",
    quantity: "الكمية",
    unit: "الوحدة",
    unitPrice: "سعر الوحدة",
    lineTotal: "إجمالي البند",
    payment: "شروط الدفع",
    delivery: "شروط التسليم",
    deliveryDays: "مدة التوريد",
    days: "يوم",
    location: "موقع التسليم",
    issue: "إصدار أمر الشراء",
    comment: "ملاحظة الإصدار",
    commentHint: "أدخل ملاحظة إصدار الأمر",
    cancel: "إلغاء",
    confirm: "هل تريد إصدار أمر الشراء؟ لن يبقى الأمر مسودة بعد الإصدار.",
    commentRequired: "يجب إدخال ملاحظة من 3 أحرف على الأقل.",
    success: "تم إصدار أمر الشراء بنجاح.",
    saving: "جارٍ إصدار الأمر...",
    error: "تعذر تنفيذ العملية.",
    noItems: "لا توجد أصناف.",
    noSupplier: "غير محدد",
    manual: "أمر شراء يدوي",
    rfq: "أمر شراء من RFQ",
    close: "إغلاق",
    print: "طباعة",
    downloadPdf: "تحميل PDF",
    view: "عرض",
    download: "تحميل",
    search: "ابحث برقم الأمر أو المورد أو المادة أو المواصفات...",
    sort: "ترتيب حسب",
    newest: "الأحدث أولاً",
    oldest: "الأقدم أولاً",
    highest: "الأعلى قيمة",
    lowest: "الأقل قيمة",
    results: "عدد النتائج",
    clear: "مسح البحث",
    currency: "العملة",
    subtotal: "المجموع قبل الضريبة",
    tax: "الضريبة",
    discount: "الخصم",
    grandTotal: "الإجمالي النهائي",
    source: "المصدر",
    preview: "معاينة",
    details: "تفاصيل أمر الشراء",
    status: "الحالة",
    noResults: "لم يتم العثور على نتائج. جرّب تغيير كلمات البحث أو الفلتر.",
    project: "المشروع",
    erp: {
      save:"تعديل المسودة", new:"جديد", del:"إلغاء المحدد", purchase:"شراء", purchaseRfq:"شراء (RFQ)", menu:["أمر الشراء","الشراء","استلام","فاتورة"],
      search:"بحث", attachments:"سجل النشاط", counter:"العداد", allOrders:"كل أوامر الشراء", myView:"عرضي", allView:"جميع الأوامر", draftView:"أوامر المسودة", issuedView:"الأوامر الصادرة", filter:"تصفية",
      columns:["","أمر الشراء","حساب المورد","حساب الفاتورة","اسم المورد","نوع الشراء","حالة الموافقة","حالة أمر الشراء","العملة","تاريخ الاستلام المطلوب","طريقة التسليم","شروط التسليم","حالة فحص الجودة","تسليم مباشر","مقاولة المشروع","مرجع العميل","أنشئ بواسطة","تاريخ ووقت الإنشاء","معرّف المشروع"],
      groups:[["إنشاء","أمر شراء جديد"],["الإجراءات","إصدار المحدد","إلغاء المحدد"],["المورد","إرسال للمورد بالبريد","الأوامر الصادرة"]]
    },
  },
  fr: {
    title: "Bons de commande",
    subtitle: "Gestion des bons manuels et des bons issus des demandes de prix",
    workspaceOrders: "Bons de commande", workspaceRequests: "Demandes d’achat",
    create: "Créer un bon de commande",
    refresh: "Actualiser",
    loading: "Chargement des bons de commande...",
    empty: "Aucun bon de commande correspondant.",
    draft: "Brouillon",
    issued: "Émis",
    received: "Entièrement reçu",
    cancelled: "Annulés",
    cancelledStatus: "Annulé",
    all: "Tous",
    drafts: "Brouillons",
    issuedOrders: "Émis",
    number: "Numéro",
    supplier: "Fournisseur",
    date: "Date de création",
    issuedAt: "Date d'émission",
    amount: "Total",
    description: "Description",
    specification: "Spécifications",
    quantity: "Quantité",
    unit: "Unité",
    unitPrice: "Prix unitaire",
    lineTotal: "Total ligne",
    payment: "Conditions de paiement",
    delivery: "Conditions de livraison",
    deliveryDays: "Délai de livraison",
    days: "jours",
    location: "Lieu de livraison",
    issue: "Émettre le bon",
    comment: "Note d'émission",
    commentHint: "Saisissez une note d'émission",
    cancel: "Annuler",
    confirm: "Émettre ce bon de commande ?",
    commentRequired: "La note doit contenir au moins 3 caractères.",
    success: "Bon de commande émis avec succès.",
    saving: "Émission en cours...",
    error: "Impossible d'effectuer l'opération.",
    noItems: "Aucun article.",
    noSupplier: "Non spécifié",
    manual: "Bon manuel",
    rfq: "Bon issu d'une RFQ",
    close: "Fermer",
    print: "Imprimer",
    downloadPdf: "Télécharger PDF",
    view: "Voir",
    download: "Télécharger",
    search: "Rechercher par numéro, fournisseur, article ou spécification...",
    sort: "Trier par",
    newest: "Plus récents",
    oldest: "Plus anciens",
    highest: "Valeur la plus élevée",
    lowest: "Valeur la plus basse",
    results: "Résultats",
    clear: "Effacer",
    currency: "Devise",
    subtotal: "Sous-total",
    tax: "Taxe",
    discount: "Remise",
    grandTotal: "Total général",
    source: "Source",
    preview: "Aperçu",
    details: "Détails du bon de commande",
    status: "Statut",
    noResults: "Aucun résultat. Modifiez votre recherche ou votre filtre.",
    project: "Projet",
    erp: {
      save:"Modifier le brouillon", new:"Nouveau", del:"Annuler la sélection", purchase:"Achat", purchaseRfq:"Achat (RFQ)", menu:["Bon de commande","Achat","Réceptionner","Facture"],
      search:"Rechercher", attachments:"Historique", counter:"Compteur", allOrders:"Tous les bons de commande", myView:"Ma vue", allView:"Tous les bons", draftView:"Bons brouillons", issuedView:"Bons émis", filter:"Filtrer",
      columns:["","Bon de commande","Compte fournisseur","Compte facture","Nom du fournisseur","Type d'achat","Statut d'approbation","Statut du bon","Devise","Date de réception demandée","Mode de livraison","Conditions de livraison","Statut qualité","Livraison directe","Sous-traitance projet","Référence client","Créé par","Date et heure de création","ID du projet"],
      groups:[["Créer","Nouveau bon de commande"],["Actions","Émettre la sélection","Annuler la sélection"],["Fournisseur","Envoyer un e-mail au fournisseur","Bons émis"]]
    },
  },
  en: {
    title: "Purchase Orders",
    subtitle: "Manage and track manual purchase orders and RFQ purchase orders",
    workspaceOrders: "Purchase orders", workspaceRequests: "Purchase requests",
    create: "Create purchase order",
    refresh: "Refresh",
    loading: "Loading purchase orders...",
    empty: "No matching purchase orders.",
    draft: "Draft",
    issued: "Issued",
    received: "Fully received",
    cancelled: "Cancelled",
    cancelledStatus: "Cancelled",
    all: "All",
    drafts: "Drafts",
    issuedOrders: "Issued orders",
    number: "PO Number",
    supplier: "Supplier",
    date: "Created",
    issuedAt: "Issued at",
    amount: "Total",
    description: "Description",
    specification: "Specification",
    quantity: "Quantity",
    unit: "Unit",
    unitPrice: "Unit price",
    lineTotal: "Line total",
    payment: "Payment terms",
    delivery: "Delivery terms",
    deliveryDays: "Delivery time",
    days: "days",
    location: "Delivery location",
    issue: "Issue purchase order",
    comment: "Issue note",
    commentHint: "Enter an issue note",
    cancel: "Cancel",
    confirm: "Issue this purchase order? It will no longer be a draft.",
    commentRequired: "Enter an issue note with at least 3 characters.",
    success: "Purchase order issued successfully.",
    saving: "Issuing...",
    error: "Could not complete the operation.",
    noItems: "No items.",
    noSupplier: "Not specified",
    manual: "Manual purchase order",
    rfq: "RFQ purchase order",
    close: "Close",
    print: "Print",
    downloadPdf: "Download PDF",
    view: "View",
    download: "Download",
    search: "Search by PO number, supplier, item or specification...",
    sort: "Sort by",
    newest: "Newest first",
    oldest: "Oldest first",
    highest: "Highest value",
    lowest: "Lowest value",
    results: "Results",
    clear: "Clear search",
    currency: "Currency",
    subtotal: "Subtotal",
    tax: "Tax",
    discount: "Discount",
    grandTotal: "Grand total",
    source: "Source",
    preview: "Preview",
    details: "Purchase order details",
    status: "Status",
    noResults: "No results found. Try changing your search or filter.",
    project: "Project",
    erp: {
      save:"Edit draft", new:"New", del:"Cancel selected", purchase:"Purchase", purchaseRfq:"Purchase (RFQ)", menu:["Purchase order","Purchase","Receive","Invoice"],
      search:"Search", attachments:"Activity history", counter:"Counter", allOrders:"All purchase orders", myView:"My view", allView:"All orders", draftView:"Draft orders", issuedView:"Issued orders", filter:"Filter",
      columns:["","Purchase order","Vendor account","Invoice account","Vendor name","Purchase type","Approval status","Purchase order status","Currency","Requested receipt date","Mode of delivery","Delivery terms","Quality order status","Direct delivery","Project subcontract","Customer reference","Created by","Created date and time","Project ID"],
      groups:[["Create","New purchase order"],["Actions","Issue selected","Cancel selected"],["Vendor","Email supplier","Issued purchase orders"]]
    },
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

function normalizeSearch(value) {
  return String(value ?? "")
    .normalize("NFKC")
    .replace(/[٠-٩]/g, (digit) =>
      String("٠١٢٣٤٥٦٧٨٩".indexOf(digit))
    )
    .replace(/[۰-۹]/g, (digit) =>
      String("۰۱۲۳۴۵۶۷۸۹".indexOf(digit))
    )
    .toLocaleLowerCase()
    .replace(/[^\p{L}\p{N}]/gu, "");
}

function dateText(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  const pad = (part) => String(part).padStart(2, "0");
  return `${pad(date.getDate())}.${pad(date.getMonth() + 1)}.${date.getFullYear()} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}

function safePrintText(value) {
  return String(value ?? "—").replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[character]);
}

function printPurchaseOrder(order, company, language, saveAsPdf = false) {
  const isArabic = language === "ar";
  const isFrench = language === "fr";

  const labels = isArabic
    ? {
        title: "أمر شراء",
        number: "رقم الأمر",
        supplier: "المورد",
        date: "التاريخ",
        status: "الحالة",
        issued: "صادر",
        received: "تم الاستلام بالكامل",
        draft: "مسودة",
        cancelled: "ملغى",
        description: "وصف الصنف",
        specification: "المواصفات",
        quantity: "الكمية",
        unit: "الوحدة",
        price: "سعر الوحدة",
        lineTotal: "إجمالي البند",
        total: "الإجمالي النهائي",
        payment: "شروط الدفع",
        delivery: "شروط التسليم",
        days: "مدة التوريد",
        location: "موقع التسليم",
        companySign: "اعتماد الشركة / التوقيع والختم",
        supplierSign: "توقيع المورد",
        manual: "أمر شراء يدوي",
        rfq: "أمر شراء من RFQ",
        print: "طباعة الأمر",
        savePdf: "حفظ كملف PDF",
        project: "المشروع",
      }
    : isFrench
      ? {
          title: "Bon de commande",
          number: "Numéro",
          supplier: "Fournisseur",
          date: "Date",
          status: "Statut",
          issued: "Émis",
          received: "Entièrement reçu",
          draft: "Brouillon",
          cancelled: "Annulé",
          description: "Description",
          specification: "Spécifications",
          quantity: "Quantité",
          unit: "Unité",
          price: "Prix unitaire",
          lineTotal: "Total ligne",
          total: "Total final",
          payment: "Conditions de paiement",
          delivery: "Conditions de livraison",
          days: "Délai de livraison",
          location: "Lieu de livraison",
          companySign: "Approbation / signature et cachet",
          supplierSign: "Signature du fournisseur",
          manual: "Bon manuel",
          rfq: "Bon issu d'une RFQ",
          print: "Imprimer le bon",
          savePdf: "Enregistrer en PDF",
          project: "Projet",
        }
      : {
          title: "Purchase Order",
          number: "PO Number",
          supplier: "Supplier",
          date: "Date",
          status: "Status",
          issued: "Issued",
          received: "Fully received",
          draft: "Draft",
          cancelled: "Cancelled",
          description: "Item description",
          specification: "Specification",
          quantity: "Quantity",
          unit: "Unit",
          price: "Unit price",
          lineTotal: "Line total",
          total: "Grand total",
          payment: "Payment terms",
          delivery: "Delivery terms",
          days: "Delivery lead time",
          location: "Delivery location",
          companySign: "Company approval / signature and stamp",
          supplierSign: "Supplier signature",
          manual: "Manual purchase order",
          rfq: "RFQ purchase order",
          print: "Print order",
          savePdf: "Save as PDF",
          project: "Project",
        };

  const popup = window.open("", "_blank", "width=1050,height=850");

  if (!popup) {
    window.alert(
      isArabic
        ? "يرجى السماح بالنوافذ المنبثقة لهذا الموقع ثم المحاولة مجدداً."
        : "Please allow pop-ups for this website and try again."
    );
    return;
  }

  const currency = order.currency || company?.currency || "";
  const rows = (order.items || [])
    .map((item) => `
      <tr>
        <td>${safePrintText(item.item_description)}</td>
        <td>${safePrintText(item.specification || "—")}</td>
        <td>${safePrintText(item.quantity)}</td>
        <td>${safePrintText(item.unit)}</td>
        <td>${safePrintText(money(item.unit_price))} ${safePrintText(item.currency || currency)}</td>
        <td>${safePrintText(money(item.line_total))} ${safePrintText(item.currency || currency)}</td>
      </tr>
    `)
    .join("");

  const companyName = company?.legal_name || company?.name || "NOVA";
  const statusLabel = order.status === "received"
    ? labels.received
    : order.status === "issued"
      ? labels.issued
      : order.status === "cancelled" || order.status === "canceled"
        ? labels.cancelled
        : labels.draft;

  const html = `<!doctype html>
<html lang="${language}" dir="${isArabic ? "rtl" : "ltr"}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${safePrintText(labels.title)} - ${safePrintText(order.po_number)}</title>
<style>
@page { size:A4; margin:16mm; }
* { box-sizing:border-box; }
body { margin:0; color:#172033; font-family:Arial,"Noto Sans Arabic",sans-serif; font-size:12px; line-height:1.65; }
header { display:flex; justify-content:space-between; gap:20px; border-bottom:3px solid #6752d5; padding-bottom:16px; margin-bottom:20px; }
h1 { margin:0 0 5px; font-size:25px; color:#292544; }
.brand { font-size:19px; font-weight:800; color:#6752d5; }
.meta { display:grid; grid-template-columns:1fr 1fr; gap:10px 18px; margin:18px 0; }
.meta div,.term { background:#f5f6fa; border-radius:6px; padding:9px; }
.meta strong { display:block; color:#687386; font-size:10px; }
table { width:100%; border-collapse:collapse; margin-top:12px; }
th,td { border:1px solid #d9dce5; padding:8px; text-align:start; vertical-align:top; }
th { background:#292544; color:white; }
tbody tr:nth-child(even) { background:#f7f8fb; }
.total { margin-top:15px; padding:13px; border:2px solid #6752d5; border-radius:7px; text-align:end; font-size:18px; font-weight:800; }
.terms { display:grid; grid-template-columns:1fr 1fr; gap:10px; margin-top:18px; }
.signs { display:grid; grid-template-columns:1fr 1fr; gap:35px; margin-top:55px; }
.sign { border-top:1px solid #8790a0; text-align:center; padding-top:8px; min-height:55px; }
.toolbar { display:none; }
@media print { body { -webkit-print-color-adjust:exact; print-color-adjust:exact; } }
</style>
</head>
<body>

<header>
  <div><div class="brand">${safePrintText(companyName)}</div><div>${safePrintText(company?.country || "")}</div></div>
  <div><h1>${safePrintText(labels.title)}</h1><div>${safePrintText(order.source === "manual" ? labels.manual : labels.rfq)}</div></div>
</header>
<section class="meta">
  <div><strong>${safePrintText(labels.number)}</strong>${safePrintText(order.po_number)}</div>
  <div><strong>${safePrintText(labels.status)}</strong>${safePrintText(statusLabel)}</div>
  <div><strong>${safePrintText(labels.supplier)}</strong>${safePrintText(order.supplier_name_snapshot)}</div>
  <div><strong>${safePrintText(labels.date)}</strong>${safePrintText(dateText(order.created_at))}</div>
  ${order.issued_at ? `<div><strong>${safePrintText(labels.issued)}</strong>${safePrintText(dateText(order.issued_at))}</div>` : ""}
  ${order.project_name ? `<div><strong>${safePrintText(labels.project)}</strong>${safePrintText(order.project_name)}</div>` : ""}
</section>
<table>
<thead><tr>
<th>${safePrintText(labels.description)}</th><th>${safePrintText(labels.specification)}</th>
<th>${safePrintText(labels.quantity)}</th><th>${safePrintText(labels.unit)}</th>
<th>${safePrintText(labels.price)}</th><th>${safePrintText(labels.lineTotal)}</th>
</tr></thead>
<tbody>${rows}</tbody>
</table>
<div class="total">${safePrintText(labels.total)}: ${safePrintText(money(order.total_amount))} ${safePrintText(currency)}</div>
<section class="terms">
${order.payment_terms_snapshot ? `<div class="term"><strong>${safePrintText(labels.payment)}</strong><br>${safePrintText(order.payment_terms_snapshot)}</div>` : ""}
${order.delivery_terms_snapshot ? `<div class="term"><strong>${safePrintText(labels.delivery)}</strong><br>${safePrintText(order.delivery_terms_snapshot)}</div>` : ""}
${order.delivery_days_snapshot != null ? `<div class="term"><strong>${safePrintText(labels.days)}</strong><br>${safePrintText(order.delivery_days_snapshot)}</div>` : ""}
${order.delivery_location_snapshot ? `<div class="term"><strong>${safePrintText(labels.location)}</strong><br>${safePrintText(order.delivery_location_snapshot)}</div>` : ""}
</section>
<section class="signs">
<div class="sign">${safePrintText(labels.companySign)}</div>
<div class="sign">${safePrintText(labels.supplierSign)}</div>
</section>
</body></html>`;

  popup.document.open();
  popup.document.write(html);
  popup.document.close();
  // The top-bar action opens the native print dialog directly; no second
  // in-document button is required. For Download, suggest a PDF filename.
  if (saveAsPdf) popup.document.title = (order.po_number || labels.title) + ".pdf";
  setTimeout(() => {
    if (popup.closed) return;
    popup.focus();
    popup.print();
  }, 500);
}

export default function PurchaseOrdersDirectory({
  company,
  language = "ar",
  onOpenAccounts,
  onOpenInventory,
}) {
  const t = { ...translations.en, ...(NOVA_COMMON_TRANSLATIONS[language] || {}), ...(translations[language] || {}) };
  const rtl = ["ar", "fa", "ur", "ps", "he"].includes(language);
  const filterLabels = language === "ar" ? {
    filters:"الفلاتر",clear:"مسح",po:"رقم أمر الشراء",vendor:"اسم المورد",project:"مقاولة المشروع",vendorAccount:"حساب المورد",
    invoice:"حساب الفاتورة",type:"نوع الشراء",approval:"حالة الموافقة",status:"حالة أمر الشراء",currency:"العملة",
    receipt:"تاريخ الاستلام المطلوب",mode:"طريقة التسليم",terms:"شروط التسليم",quality:"حالة فحص الجودة",direct:"تسليم مباشر",from:"من تاريخ",to:"إلى تاريخ"
  } : language === "fr" ? {
    filters:"Filtres",clear:"Effacer",po:"N° bon de commande",vendor:"Fournisseur",project:"Sous-traitant du projet",vendorAccount:"Compte fournisseur",
    invoice:"Compte facture",type:"Type d'achat",approval:"Statut d'approbation",status:"Statut du bon",currency:"Devise",
    receipt:"Date de réception demandée",mode:"Mode de livraison",terms:"Conditions de livraison",quality:"Statut qualité",direct:"Livraison directe",from:"Du",to:"Au"
  } : {
    filters:"Filters",clear:"Clear",po:"Purchase order",vendor:"Vendor name",project:"Project subcontractor",vendorAccount:"Vendor account",
    invoice:"Invoice account",type:"Purchase type",approval:"Approval status",status:"Purchase order status",currency:"Currency",
    receipt:"Requested receipt date",mode:"Mode of delivery",terms:"Delivery terms",quality:"Quality order status",direct:"Direct delivery",from:"From",to:"To"
  };

  const [legacyOrders, setLegacyOrders] = useState([]);
  const [manualOrders, setManualOrders] = useState([]);
  const [suppliers, setSuppliers] = useState([]);
  const [catalogItems, setCatalogItems] = useState([]);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const [filter, setFilter] = useState("all");
  const [searchText, setSearchText] = useState("");
  const [smartFilters, setSmartFilters] = useState({});
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [advancedFilters, setAdvancedFilters] = useState(() => {
    try { return JSON.parse(localStorage.getItem("nova-po-advanced-filters") || "{}"); }
    catch { return {}; }
  });
  const [sortOrder, setSortOrder] = useState("newest");
  const [showForm, setShowForm] = useState(false);
  const [editingOrder, setEditingOrder] = useState(null);
  const [previewOrder, setPreviewOrder] = useState(null);
  const [viewLoadingId, setViewLoadingId] = useState("");
  const [selectedRows, setSelectedRows] = useState([]);
  const [activeCommandTab, setActiveCommandTab] = useState("Purchase");
  const [sortColumn, setSortColumn] = useState("po_number");
  const [sortDirection, setSortDirection] = useState("asc");
  const [viewName, setViewName] = useState("My view");
  const [savedViews, setSavedViews] = useState([]);

  useEffect(() => {
    if (!company?.id) return;
    let cancelled = false;
    getStandardViews(company.id, "purchase_orders")
      .then((rows) => { if (!cancelled) setSavedViews(Array.isArray(rows) ? rows : []); })
      .catch(() => { if (!cancelled) setSavedViews([]); });
    return () => { cancelled = true; };
  }, [company?.id]);

  function applyStandardView(view) {
    const filters = view?.filters || {};
    setFilter(filters.filter || "all");
    setSearchText(filters.searchText || "");
    setAdvancedFilters(filters.advancedFilters || {});
    if (view?.sort?.column) setSortColumn(view.sort.column);
    if (view?.sort?.direction) setSortDirection(view.sort.direction);
    setViewName(view?.name || "My view");
  }

  async function saveCurrentStandardView() {
    if (!company?.id) return;
    const name = window.prompt(language === "ar" ? "اسم العرض" : language === "fr" ? "Nom de la vue" : "View name");
    if (!name?.trim()) return;
    try {
      const created = await createStandardView(company.id, {
        module: "purchase_orders", name: name.trim(), scope: "personal",
        columns: [], filters: { filter, searchText, advancedFilters },
        sort: { column: sortColumn, direction: sortDirection },
      });
      setSavedViews((rows) => [...rows, created]);
      setViewName(created.name);
    } catch (err) { setError(err.message || t.error); }
  }

  async function restoreDefaultStandardView() {
    if (!company?.id) return;
    try {
      applyStandardView(await getDefaultStandardView(company.id, "purchase_orders"));
    } catch (err) { setError(err.message || t.error); }
  }
  const [workspaceView, setWorkspaceView] = useState("orders");

  const [issueFormId, setIssueFormId] = useState("");
  const [issueFormSource, setIssueFormSource] = useState("");
  const [issueComment, setIssueComment] = useState("");

  function hydrateManualOrder(order, catalog = catalogItems) {
    if (!order) return order;
    return { ...order, items: (order.items || []).map((line) => {
      const itemId = line.catalog_item_id || line.item_id || null;
      const item = itemId ? catalog.find((entry) => String(entry.id) === String(itemId)) : null;
      return {
        ...line,
        item_id: itemId,
        item_no: line.item_no || item?.item_no || "",
        item_description: line.item_description || item?.description || "",
        unit: line.unit || item?.unit || "",
        category: line.category || line.material_category || item?.material_category || item?.category || "",
      };
    }) };
  }

  const loadOrders = useCallback(async () => {
    if (!company?.id) {
      setLegacyOrders([]);
      setManualOrders([]);
      return;
    }

    setLoading(true);
    setError("");

    try {
      const results = await Promise.allSettled([
        getPurchaseOrders(company.id),
        getManualPurchaseOrders(company.id),
        getSuppliers(company.id, true),
        loadSharedMaterialCatalog(company.id),
      ]);

      const legacyResult = results[0];
      const manualResult = results[1];
      const suppliersResult = results[2];
      const catalogResult = results[3];
      const catalog = catalogResult.status === "fulfilled" ? catalogResult.value.items || [] : [];
      setCatalogItems(catalog);
      setSuppliers(suppliersResult.status === "fulfilled" && Array.isArray(suppliersResult.value) ? suppliersResult.value : []);

      if (legacyResult.status === "fulfilled") {
        setLegacyOrders(
          Array.isArray(legacyResult.value)
            ? legacyResult.value.map((order) => ({
                ...order,
                source: order.source || "rfq",
              }))
            : []
        );
      } else {
        setLegacyOrders([]);
      }

      if (manualResult.status === "fulfilled") {
        setManualOrders(
          Array.isArray(manualResult.value)
            ? manualResult.value.map((order) => ({
                ...hydrateManualOrder(order, catalog),
                source: "manual",
              }))
            : []
        );
      } else {
        setManualOrders([]);
      }

      if (
        legacyResult.status === "rejected" &&
        manualResult.status === "rejected"
      ) {
        throw legacyResult.reason;
      }

      if (
        legacyResult.status === "rejected" ||
        manualResult.status === "rejected"
      ) {
        setError(
          language === "ar"
            ? "تعذر تحميل أحد مصادر أوامر الشراء. تحقق من اتصال الخادم."
            : language === "fr"
              ? "Impossible de charger une source de bons de commande."
              : "One purchase order source could not be loaded."
        );
      }
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setLoading(false);
    }
  }, [company?.id, language, t.error]);

  useEffect(() => {
    loadOrders();
  }, [loadOrders]);

  useEffect(() => {
    window.addEventListener("nova:items-updated", loadOrders);
    window.addEventListener("focus", loadOrders);
    return () => { window.removeEventListener("nova:items-updated", loadOrders); window.removeEventListener("focus", loadOrders); };
  }, [loadOrders]);

  useEffect(() => {
    try { localStorage.setItem("nova-po-advanced-filters", JSON.stringify(advancedFilters)); } catch {}
  }, [advancedFilters]);

  const allOrders = useMemo(() => {
    return [...manualOrders, ...legacyOrders].sort(
      (a, b) =>
        new Date(b.created_at || 0) - new Date(a.created_at || 0)
    );
  }, [manualOrders, legacyOrders]);

  const supplierById = useMemo(
    () => new Map(suppliers.map((supplier) => [supplier.id, supplier])),
    [suppliers]
  );

  const filterValue = (order, key) => {
    const supplier = supplierById.get(order.supplier_id) || {};
    const aliases = {
      vendorAccount: [supplier.supplier_code, supplier.supplier_code, order.supplier_account, order.vendor_account],
      vendorName: [order.supplier_name_snapshot, supplier.name, order.vendor_name],
      project: [order.project_subcontractor, order.project_name, order.project, order.subcontractor_name],
      invoiceAccount: [order.invoice_account, order.invoice_account_number],
      purchaseType: [order.purchase_type, order.source === "manual" ? "Manual" : order.source === "rfq" ? "RFQ" : ""],
      approvalStatus: [order.approval_status, order.approval_state],
      poStatus: [order.purchase_order_status, order.status],
      currency: [order.currency],
      receiptDate: [order.requested_receipt_date, order.requested_delivery_date, order.required_date, order.delivery_date],
      deliveryMode: [order.mode_of_delivery, order.delivery_mode],
      deliveryTerms: [order.delivery_terms_snapshot, order.delivery_terms],
      qualityStatus: [order.quality_order_status, order.quality_status],
      directDelivery: [order.direct_delivery, order.is_direct_delivery],
    };
    return (aliases[key] || [order[key]]).find((value) => value !== undefined && value !== null && value !== "");
  };

  const baseFilteredOrders = useMemo(() => {
    const query = normalizeSearch(searchText);
    return allOrders.filter((order) => {
      if (!matchesSmartFilters(order, smartFilters)) return false;
      const values = [
        order.po_number,
        filterValue(order, "vendorAccount"),
        filterValue(order, "vendorName"),
        filterValue(order, "project"),
        order.invoice_account,
        filterValue(order, "purchaseType"),
        filterValue(order, "approvalStatus"),
        filterValue(order, "poStatus"),
        filterValue(order, "currency"),
        filterValue(order, "receiptDate"),
        filterValue(order, "deliveryMode"),
        filterValue(order, "deliveryTerms"),
        filterValue(order, "qualityStatus"),
        filterValue(order, "directDelivery"),
        order.customer_reference,
        order.created_by,
      ];
      const textMatch = !query || values.some((value) => normalizeSearch(value).includes(query));
      if (!textMatch) return false;
      const textFields = [
        ["poNumberText", order.po_number],
        ["vendorText", filterValue(order, "vendorName")],
        ["projectText", filterValue(order, "project")],
        ["vendorAccountText", filterValue(order, "vendorAccount")],
      ];
      for (const [key, value] of textFields) {
        const term = normalizeSearch(advancedFilters[key]);
        if (term && !normalizeSearch(value).includes(term)) return false;
      }
      const exactFields = [
        ["purchaseType", "purchaseType"], ["approvalStatus", "approvalStatus"],
        ["currency", "currency"], ["deliveryMode", "deliveryMode"],
        ["deliveryTerms", "deliveryTerms"], ["qualityStatus", "qualityStatus"],
        ["directDelivery", "directDelivery"], ["vendorAccount", "vendorAccount"],
        ["vendorName", "vendorName"], ["project", "project"],
        ["invoiceAccount", "invoiceAccount"],
      ];
      for (const [filterKey, valueKey] of exactFields) {
        const selectedValue = advancedFilters[filterKey];
        if (selectedValue && normalizeSearch(filterValue(order, valueKey)) !== normalizeSearch(selectedValue)) return false;
      }
      const statusValue = advancedFilters.poStatus;
      if (statusValue && normalizeSearch(filterValue(order, "poStatus")) !== normalizeSearch(statusValue)) return false;
      const receiptDate = filterValue(order, "receiptDate");
      if (advancedFilters.receiptFrom || advancedFilters.receiptTo) {
        if (!receiptDate) return false;
        const date = new Date(receiptDate);
        if (Number.isNaN(date.getTime())) return false;
        const day = date.toISOString().slice(0, 10);
        if (advancedFilters.receiptFrom && day < advancedFilters.receiptFrom) return false;
        if (advancedFilters.receiptTo && day > advancedFilters.receiptTo) return false;
      }
      return true;
    });
  }, [allOrders, searchText, advancedFilters, supplierById, smartFilters]);

  const filteredOrders = useMemo(() => {
    return baseFilteredOrders
      .filter((order) => {
        const status = String(order.status || "").toLowerCase();
        if (filter === "draft" && status !== "draft") return false;
        if (filter === "issued" && status !== "issued") return false;
        if (filter === "cancelled" && status !== "cancelled" && status !== "canceled") return false;
        return true;
      })
      .sort((a, b) => {
        if (sortColumn) {
          const av = sortColumn === "supplier_account" ? (supplierById.get(a.supplier_id)?.supplier_code || "") : (a[sortColumn] ?? "");
          const bv = sortColumn === "supplier_account" ? (supplierById.get(b.supplier_id)?.supplier_code || "") : (b[sortColumn] ?? "");
          const cmp = String(av).localeCompare(String(bv), undefined, {numeric:true,sensitivity:"base"});
          if (cmp) return sortDirection === "asc" ? cmp : -cmp;
        }
        if (sortOrder === "oldest") return new Date(a.created_at || 0) - new Date(b.created_at || 0);
        if (sortOrder === "highest") return Number(b.total_amount || 0) - Number(a.total_amount || 0);
        if (sortOrder === "lowest") return Number(a.total_amount || 0) - Number(b.total_amount || 0);
        return new Date(b.created_at || 0) - new Date(a.created_at || 0);
      });
  }, [baseFilteredOrders, filter, sortOrder, sortColumn, sortDirection, supplierById]);

  async function handleIssue(order) {
    setError("");
    setNotice("");

    if (issueComment.trim().length < 3) {
      setError(t.commentRequired);
      return;
    }

    if (!window.confirm(t.confirm)) return;

    setSaving(true);

    try {
      if (order.source === "manual") {
        await issueManualPurchaseOrder(
          company.id,
          order.id,
          issueComment.trim()
        );
      } else {
        await issuePurchaseOrder(
          company.id,
          order.id,
          issueComment.trim()
        );
      }

      setIssueComment("");
      setIssueFormId("");
      setIssueFormSource("");

      await loadOrders();
      setNotice(t.success);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setSaving(false);
    }
  }

  function selectedOrders() { return allOrders.filter((order) => selectedRows.includes(order.id)); }

  async function handleViewOrder(order) {
    if (!order) return;
    setViewLoadingId(order.id);
    setError("");
    try {
      let details;
      if (order.source === "manual") {
        const freshOrders = await getManualPurchaseOrders(company.id);
        details = Array.isArray(freshOrders)
          ? hydrateManualOrder(freshOrders.find((item) => String(item.id) === String(order.id)))
          : null;
      } else {
        details = await getPurchaseOrder(company.id, order.id);
      }
      if (!details) throw new Error(language === "ar" ? "تعذر العثور على تفاصيل أمر الشراء." : "Purchase order details were not found.");
      setPreviewOrder({ ...details, source: order.source });
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setViewLoadingId("");
    }
  }

  function handleEditSelected() {
    const chosen = selectedOrders();
    if (chosen.length !== 1) { setNotice(language === "ar" ? "حدد أمراً واحداً فقط للتعديل." : "Select exactly one purchase order to edit."); return; }
    if (chosen[0].source !== "manual") { setNotice(language === "ar" ? "أوامر RFQ مرتبطة بالترسية المعتمدة؛ عدّل العرض من مسار طلب الأسعار." : "RFQ orders remain linked to the approved award. Edit the source quotation in the RFQ workflow."); return; }
    if (chosen[0].status !== "draft") { setNotice(language === "ar" ? "يمكن تعديل المسودات فقط." : "Only draft purchase orders can be edited."); return; }
    setEditingOrder(chosen[0]); setShowForm(true); setNotice("");
  }

  async function handleCancelSelected() {
    const chosen = selectedOrders().filter((order) => ["draft", "issued"].includes(order.status));
    if (!chosen.length) { setNotice(language === "ar" ? "حدد مسودة أو أمراً صادراً لإلغائه." : "Select a draft or issued purchase order to cancel."); return; }
    const reason = window.prompt(language === "ar" ? "اكتب سبب الإلغاء (3 أحرف على الأقل):" : "Cancellation reason (at least 3 characters):");
    if (!reason || reason.trim().length < 3) return;
    setSaving(true); setError(""); setNotice("");
    try {
      for (const order of chosen) {
        if (order.source === "manual") await cancelManualPurchaseOrder(company.id, order.id, reason.trim());
        else await cancelPurchaseOrder(company.id, order.id, reason.trim());
      }
      setSelectedRows([]); await loadOrders(); setNotice(language === "ar" ? "تم إلغاء الأوامر المحددة وتسجيل السبب." : "Selected orders cancelled and the reason was logged.");
    } catch (err) { setError(err.message || t.error); await loadOrders(); } finally { setSaving(false); }
  }

  function handleIssueSelected() {
    const chosen = selectedOrders();
    if (chosen.length !== 1 || chosen[0].status !== "draft") { setNotice(language === "ar" ? "حدد مسودة واحدة لإصدارها." : "Select exactly one draft to issue."); return; }
    setIssueFormId(chosen[0].id); setIssueFormSource(chosen[0].source); setIssueComment("");
  }

  function handleSendSupplierConfirmation() {
    const chosen = selectedOrders();
    if (chosen.length !== 1) { setNotice(language === "ar" ? "حدد أمراً واحداً لإرسال تفاصيله للمورد." : "Select exactly one order to email to its supplier."); return; }
    const order = chosen[0]; const supplier = supplierById.get(order.supplier_id); const email = order.supplier_email_snapshot || supplier?.email;
    if (!email) { setNotice(language === "ar" ? "لا يوجد بريد إلكتروني مسجل لهذا المورد." : "No email address is recorded for this supplier."); return; }
    const subject = encodeURIComponent("Purchase Order " + order.po_number + " - Confirmation");
    const body = encodeURIComponent("Dear " + (order.supplier_name_snapshot || supplier?.name || "Supplier") + ",\n\nPlease confirm receipt and acceptance of purchase order " + order.po_number + ".\nTotal: " + order.total_amount + " " + order.currency + ".\n\nRegards");
    window.location.href = "mailto:" + encodeURIComponent(email) + "?subject=" + subject + "&body=" + body;
  }
  async function handleCreated() {
    setShowForm(false);
    setEditingOrder(null);
    setSelectedRows([]);
    setFilter("all");
    setSearchText("");
    await loadOrders();
  }

  const styles = `
    .nova-po-directory{margin:14px 0;color:var(--text-primary,inherit);font-size:12px}
    .nova-po-directory *{box-sizing:border-box}
    .nova-po-directory-head,.nova-po-directory-actions,.nova-po-directory-meta{display:flex;align-items:center;justify-content:space-between;gap:9px;flex-wrap:wrap}
    .nova-po-directory-head{margin-bottom:12px}
    .nova-po-directory h2{margin:0 0 5px;font-size:16px}
    .nova-po-directory p{font-size:11px;line-height:1.65}
    .nova-po-directory button{font:inherit;cursor:pointer}
    .nova-po-directory-btn{display:inline-flex;align-items:center;justify-content:center;gap:6px;border:1px solid var(--border-color,rgba(130,130,150,.3));background:var(--card-bg,rgba(120,120,140,.06));color:inherit;border-radius:8px;padding:7px 10px;font-size:11px;font-weight:650}
    .nova-po-directory-btn.primary,.nova-po-directory-btn.active{background:#6752d5;color:#fff;border-color:#6752d5}
    .nova-po-directory-btn:disabled{opacity:.55;cursor:wait}
    .nova-po-search-toolbar{display:flex;align-items:center;gap:9px;flex-wrap:wrap;margin:12px 0}
    .nova-po-search-box{display:flex;align-items:center;gap:8px;flex:1;min-width:220px;padding:0 10px;border:1px solid var(--border-color,rgba(130,130,150,.3));border-radius:9px;background:var(--input-bg,transparent)}
    .nova-po-search-box input{width:100%;min-width:0;height:37px;border:0;outline:0;background:transparent;color:inherit;font:inherit;font-size:11px}
    .nova-po-search-box button{display:flex;border:0;background:transparent;color:inherit;padding:5px}
    .nova-po-sort{display:flex;align-items:center;gap:7px;font-size:11px;white-space:nowrap}
    .nova-po-sort select{max-width:175px;padding:8px;border:1px solid var(--border-color,rgba(130,130,150,.3));border-radius:8px;background:var(--card-bg,transparent);color:inherit;font:inherit;font-size:11px}
    .nova-po-results-count{font-size:10px;opacity:.75;white-space:nowrap}
    .nova-po-directory-filters{display:flex;flex-wrap:wrap;gap:7px;margin:12px 0}
    .nova-po-filter-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:10px 0}
    .nova-po-main-search{min-width:240px;flex:1;height:40px;border:1px solid #D1D5DB;border-radius:4px;background:transparent}
    .nova-po-main-search input{height:38px;font-size:12px}
    .nova-po-main-search input::placeholder{color:#9CA3AF}
    .nova-po-advanced-filters{display:grid;grid-template-columns:repeat(auto-fit,minmax(185px,1fr));gap:10px;padding:12px;margin:8px 0;border:1px solid #D1D5DB;border-radius:4px}
    .nova-po-filter-field{display:flex;flex-direction:column;gap:5px;min-width:0;font-size:11px}
    .nova-po-filter-field select,.nova-po-date-range input{width:100%;min-width:0;height:38px;padding:0 9px;border:1px solid #D1D5DB;border-radius:4px;background:transparent;color:inherit;font:inherit}
    .nova-po-date-range{display:flex;gap:6px}
    .nova-po-date-range input{min-width:0}
    .nova-po-filter-spinner{display:inline-block;width:14px;height:14px;border:2px solid currentColor;border-right-color:transparent;border-radius:50%;animation:nova-po-spin .7s linear infinite;vertical-align:middle;margin-inline-end:7px}
    @keyframes nova-po-spin{to{transform:rotate(360deg)}}
    .nova-po-directory-card{padding:11px;margin:8px 0;border:1px solid var(--border-color,rgba(130,130,150,.22));border-radius:10px;background:var(--card-bg,rgba(120,120,140,.04));font-size:11px}
    .nova-po-directory-card .nova-po-directory-meta{justify-content:flex-start;gap:7px 12px;margin:7px 0;font-size:10px;opacity:.82}
    .nova-po-directory-card .nova-po-directory-source{display:none}
    .nova-po-directory-tag{display:inline-block;padding:3px 7px;border-radius:20px;background:rgba(103,82,213,.13);font-size:10px;font-weight:700}
    .nova-po-directory-table-wrap{overflow:auto;max-width:100%;margin-top:12px;max-height:65vh}
    .nova-po-directory-table-wrap thead th{position:sticky;top:0;z-index:2;background:#292544;color:#fff;white-space:nowrap;cursor:pointer}
    .nova-po-directory table{min-width:2100px;border-collapse:separate;border-spacing:0}
    .nova-po-directory tbody tr.selected{background:rgba(65,125,190,.18)}
    .nova-po-directory tbody tr:hover{background:rgba(103,82,213,.09)}
    .nova-po-command{display:flex;align-items:center;gap:6px;flex-wrap:wrap;padding:8px;border:1px solid var(--border-color,rgba(130,130,150,.25));border-radius:9px;background:var(--card-bg,rgba(120,120,140,.04));margin-bottom:12px}
    .nova-po-command button,.nova-po-command select{border:1px solid var(--border-color,rgba(130,130,150,.2));background:transparent;color:inherit;border-radius:6px;padding:7px 9px;font-size:11px;display:inline-flex;gap:5px;align-items:center}
    .nova-po-command .spacer{flex:1}
    .nova-po-top-actions{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
    .nova-po-directory .nova-po-top-btn{height:32px;padding:0 10px;border:1px solid transparent;border-radius:4px;display:inline-flex;align-items:center;justify-content:center;gap:6px;font:inherit;font-size:11px;font-weight:700;cursor:pointer}
    .nova-po-top-btn.view{background:#3B82F6;color:#fff}
    .nova-po-top-btn.download{background:#10B981;color:#fff}
    .nova-po-top-btn:disabled{opacity:.55;cursor:wait}
    .nova-po-status{height:24px;padding:0 9px;display:inline-flex;align-items:center;border-radius:4px;background:#9CA3AF;color:#fff;font-size:10px;font-weight:750}
    .nova-po-download-menu{position:relative}
    .nova-po-download-menu summary{list-style:none;cursor:pointer}
    .nova-po-download-menu summary::-webkit-details-marker{display:none}
    .nova-po-download-options{position:absolute;top:calc(100% + 5px);inset-inline-end:0;z-index:20;min-width:150px;padding:5px;border:1px solid var(--border-color,rgba(130,130,150,.25));border-radius:5px;background:var(--card-bg,#fff);box-shadow:0 8px 24px rgba(0,0,0,.14)}
    .nova-po-download-options button{width:100%;padding:8px;border:0;border-radius:4px;background:transparent;color:inherit;text-align:start;font:inherit;font-size:11px;cursor:pointer}
    .nova-po-download-options button:hover{background:rgba(130,130,150,.1)}
    .nova-po-subcommand{display:flex;gap:14px;flex-wrap:wrap;padding:10px 12px;margin:8px 0;border:1px solid var(--border-color,rgba(130,130,150,.2));border-radius:8px}
    .nova-po-subcommand strong{display:block;font-size:10px;opacity:.65;margin-bottom:5px}
    .nova-po-subcommand button{border:0;background:transparent;color:inherit;padding:4px 6px;font-size:11px;cursor:pointer}
    .nova-po-list-title{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:14px 0 6px}
    .nova-po-list-title h2{font-size:17px;margin:0}
    .nova-po-filter-input{width:100%;height:36px;padding:7px 10px;border:1px solid var(--border-color,rgba(130,130,150,.3));border-radius:7px;background:transparent;color:inherit;margin:7px 0 12px}
    .nova-po-link{border:0;background:transparent;color:#8d7ce2;text-decoration:underline;cursor:pointer;font:inherit;padding:0}
    .nova-po-directory table{width:100%;border-collapse:collapse;min-width:620px;font-size:11px}
    .nova-po-directory th,.nova-po-directory td{padding:8px;border-bottom:1px solid var(--border-color,rgba(130,130,150,.2));text-align:start;vertical-align:top}
    .nova-po-directory-total{margin-top:10px;font-size:13px;font-weight:750}
    .nova-po-directory textarea{display:block;width:100%;min-height:65px;margin:8px 0;padding:9px;border:1px solid var(--border-color,rgba(130,130,150,.3));border-radius:8px;background:var(--input-bg,transparent);color:inherit;font:inherit;font-size:11px}
    .nova-po-directory-alert{padding:9px 11px;margin:9px 0;border-radius:8px;font-size:11px}
    .nova-po-directory-alert.error{background:rgba(220,65,65,.1);color:#dc6868}
    .nova-po-directory-alert.success{background:rgba(35,165,110,.1);color:#31ae7b}
    .nova-po-directory-empty{padding:22px;text-align:center;border:1px dashed var(--border-color,rgba(130,130,150,.3));border-radius:11px}
    .nova-po-directory-issue{margin-top:10px;padding:10px;border:1px dashed var(--border-color,rgba(130,130,150,.3));border-radius:9px}
    .nova-po-preview-backdrop{position:fixed;inset:0;z-index:9999;display:flex;align-items:center;justify-content:center;padding:12px;background:rgba(0,0,0,.58)}
    .nova-po-preview-dialog{width:min(850px,100%);max-height:90vh;overflow:auto;border:1px solid var(--border-color,rgba(130,130,150,.25));border-radius:12px;background:var(--card-bg,#fff);color:var(--text-primary,inherit);box-shadow:0 18px 60px rgba(0,0,0,.3)}
    .nova-po-preview-header{position:sticky;top:0;z-index:2;display:flex;align-items:center;justify-content:space-between;padding:11px 14px;background:var(--card-bg,#fff);border-bottom:1px solid var(--border-color,rgba(130,130,150,.2))}
    .nova-po-preview-header strong{font-size:13px}
    .nova-po-preview-body{padding:12px}
    .nova-po-preview-section{padding:10px;margin-bottom:9px;border:1px solid var(--border-color,rgba(130,130,150,.2));border-radius:9px}
    .nova-po-preview-section h4{margin:0 0 8px;font-size:11px}
    .nova-po-preview-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}
    .nova-po-preview-field{min-width:0}
    .nova-po-preview-label{font-size:10px;opacity:.65;margin-bottom:3px}
    .nova-po-preview-value{font-size:11px;overflow-wrap:anywhere;white-space:pre-wrap}
    .nova-po-preview-table-wrap{overflow-x:auto}
    .nova-po-preview-table{width:100%;min-width:600px;border-collapse:collapse;font-size:10px}
    .nova-po-preview-table th,.nova-po-preview-table td{padding:7px;border-bottom:1px solid var(--border-color,rgba(130,130,150,.2));text-align:start}
    @media(max-width:600px){.nova-po-directory-head{align-items:stretch}.nova-po-directory-head>.nova-po-directory-actions{width:100%}.nova-po-directory-head>.nova-po-directory-actions button{flex:1}.nova-po-search-toolbar{align-items:stretch;flex-direction:column}.nova-po-search-box{width:100%;min-width:0}.nova-po-sort{justify-content:space-between}.nova-po-sort select{flex:1}.nova-po-preview-backdrop{padding:6px}.nova-po-preview-dialog{max-height:95vh}.nova-po-preview-grid{grid-template-columns:1fr}}
  `;

  const statusLabel = (status) => {
    // Batch 2 computed lifecycle statuses (fallback: stored status).
    const computed = {
      open: t.issued,
      partially_received: rtl ? "مستلم جزئياً" : language === "fr" ? "Partiellement reçu" : "Partially received",
      partially_invoiced: rtl ? "مفوتر جزئياً" : language === "fr" ? "Partiellement facturé" : "Partially invoiced",
      invoiced: rtl ? "مفوتر" : language === "fr" ? "Facturé" : "Invoiced",
      closed: rtl ? "مغلق" : language === "fr" ? "Clôturé" : "Closed",
    };
    if (computed[status]) return computed[status];
    if (status === "received") return t.received;
    if (status === "issued") return t.issued;
    if (status === "cancelled" || status === "canceled") return t.cancelledStatus;
    return t.draft;
  };

  const previewFields = (order) => [
    [t.number, order.po_number],
    [t.status, statusLabel(order.computed_status || order.status)],
    [t.supplier, order.supplier_name_snapshot || t.noSupplier],
    [t.date, dateText(order.created_at)],
    [t.issuedAt, order.issued_at ? dateText(order.issued_at) : null],
    [t.source, order.source === "manual" ? t.manual : t.rfq],
    [t.project, order.project_name],
    [t.currency, order.currency],
    [t.payment, order.payment_terms_snapshot],
    [t.delivery, order.delivery_terms_snapshot],
    [t.deliveryDays, order.delivery_days_snapshot == null ? null : `${order.delivery_days_snapshot} ${t.days}`],
    [t.location, order.delivery_location_snapshot],
  ];

  return (
    <>
      <style>{styles}</style>

      <section className="nova-po-directory" dir={rtl ? "rtl" : "ltr"}>
        <div className="nova-po-directory-filters" role="tablist" aria-label={(NOVA_MODULE_TITLES[language]?.purchaseOrders || t.title)}>
          <button type="button" role="tab" aria-selected={workspaceView === "orders"} className={workspaceView === "orders" ? "nova-po-directory-btn active" : "nova-po-directory-btn"} onClick={() => setWorkspaceView("orders")}>{t.workspaceOrders}</button>
          <button type="button" role="tab" aria-selected={workspaceView === "requests"} className={workspaceView === "requests" ? "nova-po-directory-btn active" : "nova-po-directory-btn"} onClick={() => setWorkspaceView("requests")}>{t.workspaceRequests}</button>
        </div>
        {workspaceView === "orders" ? <>
        <div className="nova-po-command" role="toolbar" aria-label={t.erp.menu[0]}>
          <button type="button" onClick={handleEditSelected} title={t.erp.save}><Save size={13}/>{t.erp.save}</button>
          <button type="button" onClick={()=>{setEditingOrder(null);setShowForm(true);}}><Plus size={13}/>{t.erp.new}</button>
          <button type="button" onClick={handleCancelSelected} disabled={saving} title={t.erp.del}><Trash2 size={13}/>{t.erp.del}</button>
          {["Purchase order","Purchase","Receive","Invoice"].map((key,i)=><button type="button" key={key} onClick={()=>{if(key==="Invoice" && onOpenAccounts){onOpenAccounts();return;}if(key==="Receive"&&onOpenInventory){onOpenInventory();return;}setActiveCommandTab(key);}} aria-pressed={activeCommandTab===key}>{t.erp.menu[i]}<ChevronDown size={11}/></button>)}
          <span className="spacer"/>
          <button type="button" onClick={()=>document.getElementById("nova-po-filter")?.focus()} aria-label={t.erp.search}><Search size={15}/></button>
          
          <button type="button" onClick={loadOrders} disabled={loading} title={t.refresh}><RefreshIcon size={14}/></button>

        </div>
        <DocumentActionBar language={language} selectedLabel={selectedOrders().length === 1 ? (selectedOrders()[0].po_number || "") : ""} onView={selectedOrders().length === 1 ? () => handleViewOrder(selectedOrders()[0]) : undefined} onDownload={selectedOrders().length === 1 ? () => printPurchaseOrder(selectedOrders()[0], company, language, true) : undefined} onPrint={selectedOrders().length === 1 ? () => printPurchaseOrder(selectedOrders()[0], company, language, false) : undefined} disabled={selectedOrders().length !== 1 || Boolean(viewLoadingId)} />
        {activeCommandTab==="Purchase order" && <div className="nova-po-subcommand"><button type="button" onClick={handleIssueSelected}>{t.issue}</button></div>}
        {activeCommandTab==="Purchase" && <div className="nova-po-subcommand">
          {t.erp.groups.map(([heading,...items],groupIndex)=><div key={heading}><strong>{heading}</strong>{items.map((item,itemIndex)=><button type="button" key={item} onClick={()=>{if(groupIndex===0){setEditingOrder(null);setShowForm(true);}else if(groupIndex===1&&itemIndex===0){handleIssueSelected();}else if(groupIndex===1&&itemIndex===1){handleCancelSelected();}else if(groupIndex===2&&itemIndex===0){handleSendSupplierConfirmation();}else if(groupIndex===2&&itemIndex===1){setFilter("issued");setViewName("Issued orders");}}}>{item}</button>)}</div>)}
        </div>}
        <div className="nova-po-list-title"><h2>{t.erp.allOrders}</h2>
          <select value={viewName} aria-label="Standard view" onChange={e=>{const value=e.target.value;const saved=savedViews.find((view)=>view.name===value);if(saved){applyStandardView(saved);return;}setViewName(value);setFilter(value==="Draft orders"?"draft":value==="Issued orders"?"issued":"all");}}>
            <option value="My view">{t.erp.myView}</option><option value="All orders">{t.erp.allView}</option><option value="Draft orders">{t.erp.draftView}</option><option value="Issued orders">{t.erp.issuedView}</option>
            {savedViews.map((view)=><option key={view.id} value={view.name}>{view.name}{view.scope==="shared"?" *":""}</option>)}
          </select>
          <button type="button" className="nova-po-directory-btn" onClick={saveCurrentStandardView}>{language==="ar"?"حفظ العرض":language==="fr"?"Enregistrer la vue":"Save view"}</button>
          <button type="button" className="nova-po-directory-btn" onClick={restoreDefaultStandardView}>{language==="ar"?"الافتراضي":language==="fr"?"Par défaut":"Default"}</button>
          <button type="button" className="nova-po-directory-btn" onClick={()=>downloadExport(company.id,"purchase-orders","csv",filteredOrders).catch((err)=>setError(err.message||t.error))}>CSV</button>
        </div>
        <div className="nova-po-filter-row">
          <div className="nova-po-search-box nova-po-main-search">
            <Search size={15}/>
            <input id="nova-po-filter" type="search" value={searchText} onChange={e=>setSearchText(e.target.value)} placeholder={t.erp.filter} aria-label={t.erp.filter}/>
          </div>
          <button type="button" className="nova-po-directory-btn" aria-expanded={filtersOpen} onClick={() => setFiltersOpen(v => !v)}>{filterLabels.filters} <ChevronDown size={13}/></button>
          <span className="nova-po-results-count">{t.results}: {filteredOrders.length}</span>
        </div>
        <AISmartSearch rows={allOrders} kind="orders" language={language} onFiltersChange={setSmartFilters}/>
        {filtersOpen && <div className="nova-po-advanced-filters" dir={rtl ? "rtl" : "ltr"}>
          {[
            ["poNumberText",filterLabels.po],["vendorText",filterLabels.vendor],
            ["projectText",filterLabels.project],["vendorAccountText",filterLabels.vendorAccount]
          ].map(([key,label]) => <label className="nova-po-filter-field" key={key}><span>{label}</span>
            <div className="nova-po-search-box nova-po-main-search"><Search size={14}/><input type="search" value={advancedFilters[key] || ""} placeholder={label} onChange={e=>setAdvancedFilters(v=>({...v,[key]:e.target.value}))}/></div>
          </label>)}
          {[
            ["vendorAccount",filterLabels.vendorAccount],["vendorName",filterLabels.vendor],["project",filterLabels.project],
            ["invoiceAccount",filterLabels.invoice],["purchaseType",filterLabels.type],["approvalStatus",filterLabels.approval],
            ["poStatus",filterLabels.status],["currency",filterLabels.currency],["deliveryMode",filterLabels.mode],
            ["deliveryTerms",filterLabels.terms],["qualityStatus",filterLabels.quality],["directDelivery",filterLabels.direct]
          ].map(([key,label]) => {
            const optionRows = key === "vendorAccount" || key === "vendorName" || key === "project" || key === "invoiceAccount"
              ? allOrders.map(order => filterValue(order,key))
              : allOrders.map(order => filterValue(order,key));
            const options = [...new Set(optionRows.filter(value => value !== undefined && value !== null && value !== "").map(String))].sort((a,b)=>a.localeCompare(b));
            return <label className="nova-po-filter-field" key={key}><span>{label}</span>
              <select value={advancedFilters[key] || ""} onChange={e=>setAdvancedFilters(v=>({...v,[key]:e.target.value}))}>
                <option value="">{language==="ar"?"الكل":"All"}</option>
                {options.map(value=><option key={value} value={value}>{value}</option>)}
              </select>
            </label>;
          })}
          <label className="nova-po-filter-field"><span>{filterLabels.receipt}</span><span className="nova-po-date-range">
            <input type="date" aria-label={filterLabels.from} value={advancedFilters.receiptFrom || ""} onChange={e=>setAdvancedFilters(v=>({...v,receiptFrom:e.target.value}))}/>
            <input type="date" aria-label={filterLabels.to} value={advancedFilters.receiptTo || ""} onChange={e=>setAdvancedFilters(v=>({...v,receiptTo:e.target.value}))}/>
          </span></label>
          <button type="button" className="nova-po-directory-btn" onClick={()=>{setSearchText("");setAdvancedFilters({});setFilter("all");}}>{filterLabels.clear}</button>
        </div>}
        {error && (
          <div className="nova-po-directory-alert error" role="alert">
            {error}
          </div>
        )}

        {notice && (
          <div className="nova-po-directory-alert success" role="status">
            {notice}
          </div>
        )}

        {showForm && (
          <ManualPurchaseOrderForm
            company={company}
            language={language}
            onCreated={handleCreated}
            onCancel={() => {setShowForm(false);setEditingOrder(null);}}
            initialOrder={editingOrder}
          />
        )}

        {issueFormId && (() => {
          const issueOrder = allOrders.find((order) => order.id === issueFormId);
          if (!issueOrder) return null;
          return (
            <div className="nova-po-preview-backdrop" dir={rtl ? "rtl" : "ltr"}>
              <div className="nova-po-preview-dialog" role="dialog" aria-modal="true" aria-labelledby="nova-po-issue-title">
                <div className="nova-po-preview-header">
                  <strong id="nova-po-issue-title">{t.issue}: {issueOrder.po_number}</strong>
                  <button type="button" className="nova-po-directory-btn" disabled={saving} onClick={() => { setIssueFormId(""); setIssueFormSource(""); setIssueComment(""); }}>{t.close}</button>
                </div>
                <div className="nova-po-preview-body">
                  <p>{t.confirm}</p>
                  <label htmlFor="nova-po-issue-comment">{t.comment} *</label>
                  <textarea
                    id="nova-po-issue-comment"
                    value={issueComment}
                    onChange={(event) => setIssueComment(event.target.value)}
                    placeholder={t.commentHint}
                    minLength={3}
                    maxLength={2000}
                    required
                    autoFocus
                  />
                  <div className="nova-po-directory-actions">
                    <button type="button" className="nova-po-directory-btn" disabled={saving} onClick={() => { setIssueFormId(""); setIssueFormSource(""); setIssueComment(""); }}>{t.cancel}</button>
                    <button
                      type="button"
                      className="nova-po-directory-btn primary"
                      disabled={saving || issueComment.trim().length < 3}
                      onClick={() => handleIssue(issueOrder)}
                    >{saving ? t.saving : t.issue}</button>
                  </div>
                </div>
              </div>
            </div>
          );
        })()}

        <div className="nova-po-directory-filters">
          {[
            ["all", t.all, baseFilteredOrders.length],
            ["draft", t.drafts, baseFilteredOrders.filter(o=>o.status==="draft").length],
            ["issued", t.issuedOrders, baseFilteredOrders.filter(o=>o.status==="issued").length],
            ["cancelled", t.cancelled, baseFilteredOrders.filter(o=>["cancelled","canceled"].includes(o.status)).length],
          ].map(([value,label,count])=><button key={value} type="button" className={filter===value?"nova-po-directory-btn active":"nova-po-directory-btn"} onClick={()=>setFilter(value)}>{label} ({count})</button>)}
        </div>
        {loading && <p><span className="nova-po-filter-spinner" aria-hidden="true"/> {t.loading}</p>}

        {!loading && filteredOrders.length === 0 && (
          <div className="nova-po-directory-empty">
            <FileText size={25} />
            <p>{searchText || filter !== "all" ? t.noResults : t.empty}</p>
          </div>
        )}

        {!loading && filteredOrders.length>0 && <div className="nova-po-directory-table-wrap"><table>
          <thead><tr>{["","Purchase order","Vendor account","Invoice account","Vendor name","Purchase type","Approval status","Purchase order status","Currency","Requested receipt date","Mode of delivery","Delivery terms","Quality order status","Direct delivery","Project subcontract","Customer reference","Created by","Created date and time","Project ID"].map((h,i)=><th key={h||"select"} onClick={()=>{if(i>0){const k=["","po_number","supplier_account","supplier_account","supplier_name_snapshot","source","status","status","currency","created_at","delivery_terms_snapshot","delivery_terms_snapshot","","","","","created_by","created_at","project_name"][i];setSortDirection(sortColumn===k&&sortDirection==="asc"?"desc":"asc");setSortColumn(k);}}}>{i===0?<input type="checkbox" checked={selectedRows.length===filteredOrders.length&&filteredOrders.length>0} onChange={e=>setSelectedRows(e.target.checked?filteredOrders.map(o=>o.id):[])}/>:h}</th>)}</tr></thead>
          <tbody>{filteredOrders.map(order=><tr key={order.id} className={selectedRows.includes(order.id)?"selected":""}>
            <td><input type="checkbox" checked={selectedRows.includes(order.id)} onChange={e=>setSelectedRows(v=>e.target.checked?[...v,order.id]:v.filter(id=>id!==order.id))}/></td>
            <td><strong>{order.po_number||"—"}</strong></td>
            <td>{supplierById.get(order.supplier_id)?.supplier_code||"—"}</td><td>{supplierById.get(order.supplier_id)?.supplier_code||"—"}</td><td>{order.supplier_name_snapshot||supplierById.get(order.supplier_id)?.name||"—"}</td><td>{order.source==="manual"?t.erp.purchase:t.erp.purchaseRfq}</td><td>—</td><td>{statusLabel(order.computed_status || order.status)}</td><td>{order.currency||"—"}</td><td>—</td><td>—</td><td>{order.delivery_terms_snapshot||"—"}</td><td>—</td><td>—</td><td>—</td><td>—</td><td>{order.created_by||"—"}</td><td>{dateText(order.created_at)}</td><td>—</td>
          </tr>)}</tbody></table></div>}
        </> : <ProcurementWorkspace company={company} language={language} requestsOnly />}
      </section>

      {previewOrder && (
        <div
          className="nova-po-preview-backdrop"
          dir={rtl ? "rtl" : "ltr"}
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setPreviewOrder(null);
          }}
        >
          <div
            className="nova-po-preview-dialog"
            role="dialog"
            aria-modal="true"
            aria-label={t.details}
          >
            <div className="nova-po-preview-header">
              <strong>
                {t.details}: {previewOrder.po_number || "—"}
              </strong>
              <button
                type="button"
                className="nova-po-directory-btn"
                onClick={() => setPreviewOrder(null)}
              >
                <X size={14} />
                {t.close}
              </button>
            </div>

            <div className="nova-po-preview-body">
              <section className="nova-po-preview-section">
                <h4>{t.details}</h4>
                <div className="nova-po-preview-grid">
                  {previewFields(previewOrder).map(([label, value]) =>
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
                <h4>{t.description}</h4>
                {(previewOrder.items || []).length > 0 ? (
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
                        {(previewOrder.items || []).map((item, index) => (
                          <tr key={item.id || `${previewOrder.id}-${index}`}>
                            <td>{item.item_description || "—"}</td>
                            <td>{item.specification || "—"}</td>
                            <td>{item.quantity ?? "—"}</td>
                            <td>{item.unit || "—"}</td>
                            <td>
                              {money(item.unit_price)}{" "}
                              {item.currency || previewOrder.currency}
                            </td>
                            <td>
                              {money(item.line_total)}{" "}
                              {item.currency || previewOrder.currency}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <p>{t.noItems}</p>
                )}
              </section>

              <PurchaseOrderAuditPanel companyId={company.id} orderId={previewOrder.id} source={previewOrder.source} language={language} />

              <section className="nova-po-preview-section">
                <h4>{t.grandTotal}</h4>
                <div className="nova-po-preview-grid">
                  <div className="nova-po-preview-field">
                    <div className="nova-po-preview-label">{t.subtotal}</div>
                    <div className="nova-po-preview-value">
                      {money(
                        previewOrder.subtotal_amount ??
                        (Number(previewOrder.total_amount || 0) -
                          Number(previewOrder.tax_amount || 0) +
                          Number(previewOrder.discount_amount || 0))
                      )} {previewOrder.currency}
                    </div>
                  </div>
                  <div className="nova-po-preview-field">
                    <div className="nova-po-preview-label">{t.tax}</div>
                    <div className="nova-po-preview-value">
                      {money(previewOrder.tax_amount)} {previewOrder.currency}
                    </div>
                  </div>
                  <div className="nova-po-preview-field">
                    <div className="nova-po-preview-label">{t.discount}</div>
                    <div className="nova-po-preview-value">
                      {money(previewOrder.discount_amount)} {previewOrder.currency}
                    </div>
                  </div>
                  <div className="nova-po-preview-field">
                    <div className="nova-po-preview-label">{t.grandTotal}</div>
                    <div className="nova-po-preview-value">
                      <strong>
                        {money(previewOrder.total_amount)} {previewOrder.currency}
                      </strong>
                    </div>
                  </div>
                </div>
              </section>

            </div>
          </div>
        </div>
      )}
    </>
  );
}
