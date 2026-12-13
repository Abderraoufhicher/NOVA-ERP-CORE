import { NOVA_COMMON_TRANSLATIONS, NOVA_MODULE_TITLES } from "./i18n/common.js";
import React, { useCallback, useEffect, useState } from "react";
import { FileUp, RefreshCw, Check, X, Download, AlertTriangle } from "lucide-react";
import { getToken, getSuppliers, getAccountsInvoices, uploadAccountsInvoice, reviewAccountsInvoice, getAccountsInvoiceFile, getInvoiceInstallments, scheduleInvoiceInstallments, recordInvoicePartialInstallmentPayment, prepareAccountsPartialInstallmentLedgerPayment, getLedgerAccounts, getLedgerPeriods, getAccountsInvoiceLines, prepareAccountsInvoiceLedgerPosting, previewAccountsInvoiceInventoryTaxReplay, prepareAccountsInstallmentLedgerPayment, getTaxConfiguration, previewTax, getAccountsPayableAging, getAccountsPayableReconciliation, getSupplierAccountStatement, getBankAccounts } from "./services/api";
import { getPurchaseOrders } from "./services/awards";
import { getManualPurchaseOrders } from "./services/manualPurchaseOrders";
import DocumentActionBar from "./DocumentActionBar";
import AccountingAIAuditPanel from "./AccountingAIAuditPanel";

const copy = {
  ar: { title:"الحسابات والفواتير", subtitle:"رفع فواتير الموردين وربطها بأوامر الشراء ومراجعتها", upload:"رفع فاتورة", invoiceNo:"رقم الفاتورة", supplier:"المورد", supplierSearch:"ابحث عن المورد بالاسم...", noSuppliers:"لا توجد نتائج مطابقة", po:"أمر الشراء", poSearch:"ابحث برقم أمر الشراء...", noPOs:"لا توجد أوامر شراء مطابقة", poType:"نوع الأمر", manual:"يدوي", award:"ناتج عن RFQ", currency:"العملة", subtotal:"قبل الضريبة", tax:"الضريبة", total:"الإجمالي", file:"ملف PDF أو صورة", submit:"حفظ وإرسال للمراجعة", refresh:"تحديث", loading:"جارٍ التحميل...", empty:"لا توجد فواتير بعد", status:"الحالة", pending:"بانتظار المراجعة", approved:"معتمدة", reversed:"معكوسة محاسبياً", rejected:"مرفوضة", match:"المطابقة", matched:"مطابقة", exception:"تحتاج مراجعة", approve:"اعتماد", reject:"رفض", download:"فتح الملف", note:"ملاحظة المراجعة", error:"تعذر تنفيذ العملية", success:"تم رفع الفاتورة", required:"يرجى استكمال جميع البيانات واختيار الملف", clerk:"يمكن لموظف الحسابات رفع الفواتير، ويقتصر الاعتماد على مدير الحسابات.", awaiting_receipt:"بانتظار سند الاستلام", price_variance:"فرق سعر - يتطلب ملاحظة واعتماد المدير", po_only:"مطابقة أمر شراء فقط - تتطلب ملاحظة المدير", invoiceLines:"بنود الفاتورة ومطابقتها مع أمر الشراء", description:"وصف البند", qty:"الكمية المفوترة", unitPrice:"سعر الوحدة الصافي", lineTax:"ضريبة البند", taxCode:"الرمز الضريبي", netPayable:"صافي المستحق للمورد بعد الاستقطاع", reverseCharge:"ضريبة الاحتساب العكسي", discount:"الخصم", priceInclusive:"السعر شامل الضريبة", priceDefault:"حسب إعداد الرمز", priceExclusive:"السعر غير شامل", taxSetupMissing:"لا توجد رموز ضريبية نشطة للمشتريات. أكمل إعداد الضرائب أولاً.", removeLine:"حذف البند", schedule:"جدولة الدفعات", dueDate:"تاريخ الاستحقاق", amount:"المبلغ", addInstallment:"إضافة دفعة", saveSchedule:"حفظ الجدول", installments:"الدفعات", planned:"مجدولة", payment_pending_ledger:"بانتظار الترحيل المحاسبي", paid:"مدفوعة ومرحّلة", paymentReference:"مرجع التحويل الخارجي", recordPayment:"تسجيل السداد", scheduleSaved:"تم حفظ جدول الدفعات", ledgerPost:"إنشاء قيد في دفتر الأستاذ", ledgerPeriod:"الفترة المالية", payableAccount:"حساب الدائنين", taxAccount:"حساب ضريبة المدخلات", costAccount:"حساب التكلفة أو المخزون", exchangeRate:"سعر الصرف (عملة الشركة لكل وحدة)", preparePosting:"إنشاء مسودة القيد", postingPrepared:"تم إنشاء مسودة القيد. راجعها ورحّلها من دفتر الأستاذ.", paymentLedgerPost:"إعداد قيد سداد", paymentCashAccount:"حساب النقدية أو البنك", paymentJournalPrepared:"تم إنشاء مسودة قيد السداد. راجعها ورحّلها من دفتر الأستاذ.", grniInfo:"إذا كان بند الفاتورة قد استُلم إلى المخزون، فسيقوم NOVA بتسوية GRNI تلقائياً وتسجيل فرق السعر في حساب فروقات أسعار الشراء. الحساب المختار أدناه يُستخدم للبنود غير المخزنية.", partialAmount:"مبلغ الدفعة الحالية", paidAmount:"المدفوع مرحّلاً", remainingAmount:"المتبقي", pendingAmount:"بانتظار الترحيل", partialPayments:"سجل الدفعات", recordPartialPayment:"تسجيل دفعة جزئية", paymentDate:"تاريخ الدفع", partially_paid:"مدفوعة جزئياً", recorded_external:"مسجلة خارجياً", draft_journal:"مسودة قيد", pendingLedger:"مدفوعات بانتظار الترحيل", posted:"مرحّلة محاسبياً", awaiting_ledger:"بانتظار الترحيل", reversal_pending:"عكس بانتظار الترحيل", reversal_after_cutoff:"عكس بعد تاريخ التقرير", posted_after_cutoff:"رُحّل بعد تاريخ التقرير", inconsistent:"عدم اتساق", ambiguous:"سجلات ملتبسة" },
  fr: { title:"Comptabilité et factures", subtitle:"Téléverser les factures fournisseurs, les lier aux bons et les contrôler", upload:"Téléverser une facture", invoiceNo:"N° de facture", supplier:"Fournisseur", supplierSearch:"Rechercher un fournisseur par nom...", noSuppliers:"Aucun fournisseur correspondant", po:"Bon de commande", poSearch:"Rechercher par numéro de bon...", noPOs:"Aucun bon de commande correspondant", poType:"Type de bon", manual:"Manuel", award:"Issu d'une RFQ", currency:"Devise", subtotal:"Sous-total", tax:"Taxe", total:"Total", file:"PDF ou image", submit:"Envoyer pour vérification", refresh:"Actualiser", loading:"Chargement...", empty:"Aucune facture", status:"Statut", pending:"À vérifier", approved:"Approuvée", reversed:"Contrepassée", rejected:"Rejetée", match:"Rapprochement", matched:"Conforme", exception:"À contrôler", approve:"Approuver", reject:"Rejeter", download:"Ouvrir le fichier", note:"Note de vérification", error:"Opération impossible", success:"Facture téléversée", required:"Veuillez remplir les champs et choisir un fichier", clerk:"Le comptable peut déposer les factures ; seul le responsable comptable peut les approuver.", awaiting_receipt:"En attente du bon de réception", price_variance:"Écart de prix - note et approbation du responsable requises", po_only:"Bon uniquement - note du responsable requise", invoiceLines:"Lignes de facture à rapprocher du bon", description:"Désignation", qty:"Quantité facturée", unitPrice:"Prix unitaire net", lineTax:"Taxe de ligne", taxCode:"Code fiscal", netPayable:"Net à payer après retenue", reverseCharge:"Taxe autoliquidée", discount:"Remise", priceInclusive:"Prix TTC", priceDefault:"Selon le code", priceExclusive:"Prix HT", taxSetupMissing:"Aucun code d’achat actif. Configurez d’abord les taxes.", removeLine:"Supprimer", schedule:"Planifier les échéances", dueDate:"Date d’échéance", amount:"Montant", addInstallment:"Ajouter une échéance", saveSchedule:"Enregistrer l’échéancier", installments:"Échéances", planned:"Planifiée", payment_pending_ledger:"En attente de comptabilisation", paid:"Payée et comptabilisée", paymentReference:"Référence de paiement externe", recordPayment:"Enregistrer le paiement", scheduleSaved:"Échéancier enregistré", ledgerPost:"Créer une écriture au grand livre", ledgerPeriod:"Période fiscale", payableAccount:"Compte fournisseurs", taxAccount:"Compte de taxe déductible", costAccount:"Compte de coût ou stock", exchangeRate:"Taux (devise société par unité de devise de transaction)", preparePosting:"Créer le brouillon", postingPrepared:"Brouillon créé. Vérifiez-le et comptabilisez-le depuis le grand livre.", paymentLedgerPost:"Préparer l’écriture de paiement", paymentCashAccount:"Compte de caisse ou banque", paymentJournalPrepared:"Brouillon de paiement créé. Vérifiez-le et comptabilisez-le depuis le grand livre.", grniInfo:"Pour les lignes déjà reçues en stock, NOVA solde automatiquement le GRNI et comptabilise l’écart de prix. Le compte choisi ci-dessous ne s’applique qu’aux lignes hors stock.", partialAmount:"Montant du paiement", paidAmount:"Payé comptabilisé", remainingAmount:"Restant", pendingAmount:"En attente de comptabilisation", partialPayments:"Historique des paiements", recordPartialPayment:"Enregistrer un paiement partiel", paymentDate:"Date du paiement", partially_paid:"Partiellement payé", recorded_external:"Enregistré en externe", draft_journal:"Brouillon d’écriture", pendingLedger:"Paiements en attente de comptabilisation", posted:"Comptabilisé", awaiting_ledger:"En attente de comptabilisation", reversal_pending:"Extourne en attente", reversal_after_cutoff:"Extourne après la date du rapport", posted_after_cutoff:"Comptabilisé après la date du rapport", inconsistent:"Incohérent", ambiguous:"Ambigu" },
  en: { title:"Accounts & Invoices", subtitle:"Upload supplier invoices, link them to purchase orders and review them", upload:"Upload invoice", invoiceNo:"Invoice number", supplier:"Supplier", supplierSearch:"Search suppliers by name...", noSuppliers:"No matching suppliers", po:"Purchase order", poSearch:"Search by purchase order number...", noPOs:"No matching purchase orders", poType:"PO type", manual:"Manual", award:"From RFQ", currency:"Currency", subtotal:"Subtotal", tax:"Tax", total:"Total", file:"PDF or image", submit:"Save for review", refresh:"Refresh", loading:"Loading...", empty:"No invoices yet", status:"Status", pending:"Pending review", approved:"Approved", rejected:"Rejected", match:"Matching", matched:"Matched", exception:"Needs review", approve:"Approve", reject:"Reject", download:"Open file", note:"Review note", error:"Could not complete the operation", success:"Invoice uploaded", required:"Complete all fields and select a file", clerk:"Accounts clerks can upload invoices; only accounts managers can approve them.", awaiting_receipt:"Awaiting goods receipt", price_variance:"Price variance - manager note and approval required", po_only:"PO-only match - manager note required", invoiceLines:"Invoice lines matched to purchase order", description:"PO line", qty:"Invoiced quantity", unitPrice:"Net unit price", lineTax:"Line tax", taxCode:"Tax code", netPayable:"Net payable after withholding", reverseCharge:"Reverse-charge tax", discount:"Discount", priceInclusive:"Price includes tax", priceDefault:"Use tax-code default", priceExclusive:"Tax-exclusive price", taxSetupMissing:"No active purchase tax codes. Complete tax setup first.", removeLine:"Remove line", schedule:"Schedule installments", dueDate:"Due date", amount:"Amount", addInstallment:"Add installment", saveSchedule:"Save schedule", installments:"Installments", planned:"Planned", payment_pending_ledger:"Awaiting ledger posting", paid:"Paid and posted", paymentReference:"External payment reference", recordPayment:"Record payment", scheduleSaved:"Payment schedule saved", ledgerPost:"Create ledger journal", ledgerPeriod:"Fiscal period", payableAccount:"Accounts payable account", taxAccount:"Input tax account", costAccount:"Cost or inventory account", exchangeRate:"Exchange rate (base currency per 1 transaction-currency unit)", preparePosting:"Create journal draft", postingPrepared:"Journal draft created. Review and post it from General Ledger.", paymentLedgerPost:"Prepare payment journal", paymentCashAccount:"Cash or bank account", paymentJournalPrepared:"Payment journal draft created. Review and post it from General Ledger.", grniInfo:"For invoice lines already received into inventory, NOVA automatically clears GRNI and records any purchase-price variance. The selected cost account below is used only for non-inventory lines.", partialAmount:"Payment amount", paidAmount:"Posted paid", remainingAmount:"Remaining", pendingAmount:"Awaiting posting", partialPayments:"Payment history", recordPartialPayment:"Record partial payment", paymentDate:"Payment date", partially_paid:"Partially paid", recorded_external:"Recorded externally", draft_journal:"Journal draft", reversed:"Reversed", pendingLedger:"Payments awaiting posting", posted:"Posted", awaiting_ledger:"Awaiting posting", reversal_pending:"Reversal pending", reversal_after_cutoff:"Reversed after report date", posted_after_cutoff:"Posted after report date", inconsistent:"Inconsistent", ambiguous:"Ambiguous" },
};


const inventoryReplayCopy = {
  ar: {
    replayPreview: "معاينة أثر ضريبة المخزون",
    replayNoLines: "لا توجد بنود بضريبة غير قابلة للاسترداد لمعاينتها.",
    replayOnly: "معاينة فقط — لن يتم تعديل المخزون أو إنشاء قيد.",
    replayNotApproval: "هذه المعاينة ليست موافقة على الترحيل؛ ستظل ضوابط ترحيل فاتورة المورد مطبقة.",
    replayInventory: "فرق المخزون المتبقي",
    replayCOGS: "فرق تكلفة البضاعة المباعة",
    replayExpense: "فرق مصروف تسوية المخزون",
    replayIncome: "فرق إيراد تسوية المخزون",
    replayWarehouse: "تفصيل المستودعات",
    replayRun: "احسب الأثر",
    replayFailed: "تعذر حساب أثر الضريبة على المخزون.",
  },
  fr: {
    replayPreview: "Aperçu de l’impact fiscal sur le stock",
    replayNoLines: "Aucune ligne avec taxe non récupérable à prévisualiser.",
    replayOnly: "Aperçu uniquement — aucun stock ni journal ne sera modifié.",
    replayNotApproval: "Cet aperçu n’autorise pas la comptabilisation ; les contrôles de la facture fournisseur restent applicables.",
    replayInventory: "Écart du stock restant",
    replayCOGS: "Écart du coût des ventes",
    replayExpense: "Écart des charges d’ajustement",
    replayIncome: "Écart des produits d’ajustement",
    replayWarehouse: "Détail par entrepôt",
    replayRun: "Calculer l’impact",
    replayFailed: "Impossible de calculer l’impact fiscal sur le stock.",
  },
  en: {
    replayPreview: "Preview inventory tax impact",
    replayNoLines: "No invoice lines with nonrecoverable tax are available to preview.",
    replayOnly: "Preview only — no inventory or journal entries will be changed.",
    replayNotApproval: "This preview is not posting approval; supplier-invoice posting safeguards still apply.",
    replayInventory: "Remaining inventory delta",
    replayCOGS: "Cost of goods sold delta",
    replayExpense: "Inventory adjustment expense delta",
    replayIncome: "Inventory adjustment income delta",
    replayWarehouse: "Warehouse breakdown",
    replayRun: "Calculate impact",
    replayFailed: "Could not calculate the inventory tax impact.",
  },
};

export default function AccountsWorkspace({ company, language = "ar", userRole = "viewer" }) {
  const t = { ...copy.en, ...(NOVA_COMMON_TRANSLATIONS[language] || {}), ...(copy[language] || {}), ...(inventoryReplayCopy[language] || inventoryReplayCopy.en) };
  const canPostLedger = ["company_admin", "accounts_manager"].includes(userRole);
  const [invoices, setInvoices] = useState([]);
  const [apAging, setApAging] = useState(null);
  const [apReconciliation, setApReconciliation] = useState(null);
  const [suppliers, setSuppliers] = useState([]);
  const [bankAccounts, setBankAccounts] = useState([]);
  const [statementSupplierId, setStatementSupplierId] = useState("");
  const [statementFromDate, setStatementFromDate] = useState("");
  const [statementToDate, setStatementToDate] = useState("");
  const [supplierStatement, setSupplierStatement] = useState(null);
  const [statementLoading, setStatementLoading] = useState(false);
  const [supplierSearch, setSupplierSearch] = useState("");
  const [poSearch, setPoSearch] = useState("");
  const [showSupplierOptions, setShowSupplierOptions] = useState(false);
  const [showPOOptions, setShowPOOptions] = useState(false);
  const [orders, setOrders] = useState([]);
  const [manualOrders, setManualOrders] = useState([]);
  const [form, setForm] = useState({ invoice_number:"", supplier_id:"", purchase_order_id:"", currency:company?.currency || "AED", subtotal:"", tax_amount:"0", total_amount:"", invoice_date:"" });
  const [file, setFile] = useState(null);
  const [invoiceLines, setInvoiceLines] = useState([]);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [activeInvoiceId, setActiveInvoiceId] = useState("");
  const [selectedInvoiceId, setSelectedInvoiceId] = useState("");
  const [installments, setInstallments] = useState([]);
  const [draftInstallments, setDraftInstallments] = useState([{ amount:"", due_date:"" }]);
  const [paymentReferences, setPaymentReferences] = useState({});
  const [ledgerAccounts, setLedgerAccounts] = useState([]);
  const [taxConfig, setTaxConfig] = useState(null);
  const [ledgerPeriods, setLedgerPeriods] = useState([]);
  const [ledgerInvoiceId, setLedgerInvoiceId] = useState("");
  const [ledgerTaxCoded, setLedgerTaxCoded] = useState(false);
  const [ledgerInvoiceLines, setLedgerInvoiceLines] = useState([]);
  const [inventoryTaxPreviews, setInventoryTaxPreviews] = useState({});
  const [previewingTaxLineId, setPreviewingTaxLineId] = useState("");
  const [ledgerPosting, setLedgerPosting] = useState({ period_id:"", payable_account_id:"", tax_account_id:"", exchange_rate:"1", allocations:[] });
  const [paymentLedgerContext, setPaymentLedgerContext] = useState(null);
  const [paymentLedgerForm, setPaymentLedgerForm] = useState({ period_id:"", payable_account_id:"", cash_account_id:"", exchange_rate:"1" });

  const load = useCallback(async () => {
    if (!company?.id) return;
    setLoading(true); setError("");
    try {
      const [inv, agingResult, reconciliationResult, sup, awardPO, manualPO, ledgerAccountsResult, ledgerPeriodsResult, taxConfigResult, bankAccountsResult] = await Promise.all([
        getAccountsInvoices(company.id), getAccountsPayableAging(company.id).catch(() => null), getAccountsPayableReconciliation(company.id).catch(() => null), getSuppliers(company.id),
        getPurchaseOrders(company.id), getManualPurchaseOrders(company.id),
        getLedgerAccounts(company.id), getLedgerPeriods(company.id), getTaxConfiguration(company.id), getBankAccounts(company.id).catch(() => []),
      ]);
      setInvoices(Array.isArray(inv) ? inv : []);
      setApAging(agingResult || null);
      setApReconciliation(reconciliationResult || null);
      setSuppliers(Array.isArray(sup) ? sup : []);
      setBankAccounts(Array.isArray(bankAccountsResult) ? bankAccountsResult : []);
      setOrders(Array.isArray(awardPO) ? awardPO.map(order => ({ ...order, source: "award" })) : []);
      setManualOrders(Array.isArray(manualPO) ? manualPO.map(order => ({ ...order, source: "manual" })) : []);
      setLedgerAccounts(Array.isArray(ledgerAccountsResult) ? ledgerAccountsResult : []);
      setLedgerPeriods(Array.isArray(ledgerPeriodsResult) ? ledgerPeriodsResult : []);
      setTaxConfig(taxConfigResult || null);
    } catch (e) { setError(e.message || t.error); }
    finally { setLoading(false); }
  }, [company?.id, t.error]);

  useEffect(() => { load(); }, [load]);

  async function loadSupplierStatement() {
    if (!company?.id || !statementSupplierId) return;
    setStatementLoading(true);
    setError("");
    try {
      const result = await getSupplierAccountStatement(
        company.id, statementSupplierId, statementFromDate, statementToDate
      );
      setSupplierStatement(result || null);
    } catch (e) {
      setError(e.message || t.error);
      setSupplierStatement(null);
    } finally {
      setStatementLoading(false);
    }
  }
  useEffect(() => { setForm(v => ({...v, currency: company?.currency || "AED"})); }, [company?.id, company?.currency]);

  const normalizeSearch = value => String(value ?? "").normalize("NFD").replace(/[\\u0300-\\u036f]/g, "").toLocaleLowerCase().trim();
  const normalizedSupplierSearch = normalizeSearch(supplierSearch);
  const filteredSuppliers = suppliers.filter(s => {
    const haystack = normalizeSearch([s.name, s.supplier_code, s.email, s.phone].filter(Boolean).join(" "));
    return !normalizedSupplierSearch || haystack.includes(normalizedSupplierSearch);
  });
  const normalizedPOSearch = normalizeSearch(poSearch);
  const allOrdersForType = [...manualOrders, ...orders];
  const issuedOrders = allOrdersForType.filter(o => ["issued", "received"].includes(normalizeSearch(o.status)));
  const availableOrders = issuedOrders.filter(o =>
    (!form.supplier_id || String(o.supplier_id) === String(form.supplier_id)) &&
    (!normalizedPOSearch || normalizeSearch([o.po_number, o.supplier_name_snapshot, o.supplier_name, o.project_name].filter(Boolean).join(" ")).includes(normalizedPOSearch))
  );
  const selectedPO = allOrdersForType.find(o => String(o.id) === String(form.purchase_order_id));
  const update = (key, value) => setForm(v => ({...v, [key]:value}));

  function calculateInvoiceLines(lines) {
    const subtotal = lines.reduce((sum, line) => sum + Number(line.line_subtotal ?? (Number(line.quantity || 0) * Number(line.unit_price || 0))), 0);
    const tax = lines.reduce((sum, line) => sum + Number(line.tax_amount || 0), 0);
    const total = lines.reduce((sum, line) => sum + Number(line.line_total ?? (Number(line.line_subtotal ?? (Number(line.quantity || 0) * Number(line.unit_price || 0))) + Number(line.tax_amount || 0))), 0);
    setForm(v => ({
      ...v,
      subtotal: subtotal.toFixed(4),
      tax_amount: tax.toFixed(4),
      total_amount: total.toFixed(4),
    }));
  }

  function selectPurchaseOrder(order) {
    const source = order.source;
    const poSubtotal = Number(order.subtotal || 0);
    const poDiscount = Number(order.discount_amount || 0);
    const netPoSubtotal = poSubtotal - poDiscount;
    const discountFactor = poSubtotal > 0 && netPoSubtotal > 0 ? netPoSubtotal / poSubtotal : 1;
    const taxRate = netPoSubtotal > 0 ? Number(order.tax_amount || 0) / netPoSubtotal : 0;
    const mapped = (Array.isArray(order.items) ? order.items : []).map(item => {
      const quantity = Number(item.quantity ?? 0);
      const netUnitPrice = Number(item.unit_price ?? 0) * discountFactor;
      return {
        purchase_order_item_id: source === "award" ? item.id : null,
        manual_purchase_order_item_id: source === "manual" ? item.id : null,
        description: item.item_description || item.description || item.name || "",
        quantity: String(item.quantity ?? ""),
        unit: item.unit || "",
        unit_price: netUnitPrice.toFixed(4),
        tax_amount: (quantity * netUnitPrice * taxRate).toFixed(4),
        tax_code_id: "", discount_amount: "0", price_inclusive: "default", line_subtotal: (quantity * netUnitPrice).toFixed(4), line_total: (quantity * netUnitPrice * (1 + taxRate)).toFixed(4),
      };
    });
    setInvoiceLines(mapped);
    calculateInvoiceLines(mapped);
    setForm(v => ({...v, purchase_order_id:String(order.id), currency:order.currency || v.currency}));
    setPoSearch(order.po_number || "");
    setShowPOOptions(false);
  }

  const activeTaxProfile = taxConfig?.profile?.status === "active";
  const purchaseTaxCodes = activeTaxProfile ? (taxConfig?.tax_codes || []).filter(code => code.status === "active" && ["purchase", "both"].includes(code.supply_direction) ) : [];

  async function applyConfiguredTax(index, line, taxCodeId, transactionDate = form.invoice_date) {
    const nextLine = { ...line, tax_code_id: taxCodeId, tax_amount: "0", line_subtotal: undefined, line_total: undefined };
    if (!taxCodeId) {
      setInvoiceLines(current => current.map((item, i) => i === index ? nextLine : item));
      calculateInvoiceLines(invoiceLines.map((item, i) => i === index ? nextLine : item));
      return;
    }
    if (!transactionDate) {
      setError(language === "ar" ? "أدخل تاريخ الفاتورة قبل اختيار الرمز الضريبي." : "Enter the invoice date before selecting a tax code.");
      return;
    }
    setBusy(true); setError("");
    try {
      const result = await previewTax(company.id, {
        tax_code_id: taxCodeId, transaction_date: transactionDate,
        amount: (Number(line.quantity || 0) * Number(line.unit_price || 0)).toFixed(4),
        discount_amount: String(line.discount_amount || "0"), quantity: String(line.quantity), direction: "purchase",
        currency: form.currency, exchange_rate: "1", price_inclusive: line.price_inclusive === "default" || !line.price_inclusive ? null : line.price_inclusive === "true",
      });
      const calculated = { ...nextLine, tax_amount: String(result.tax_amount), line_subtotal: String(result.taxable_base), line_total: String(result.gross_amount) };
      setInvoiceLines(current => current.map((item, i) => i === index ? calculated : item));
      calculateInvoiceLines(invoiceLines.map((item, i) => i === index ? calculated : item));
    } catch (e) { setError(e.message || t.error); }
    finally { setBusy(false); }
  }

function updateInvoiceDate(value) {
    setForm(current => ({ ...current, invoice_date: value }));
    invoiceLines.forEach((line, index) => {
      if (line.tax_code_id) applyConfiguredTax(index, line, line.tax_code_id, value);
    });
  }

  function updateInvoiceLine(index, key, value) {
    const poSubtotal = Number(selectedPO?.subtotal || 0);
    const netPoSubtotal = poSubtotal - Number(selectedPO?.discount_amount || 0);
    const taxRate = netPoSubtotal > 0 ? Number(selectedPO?.tax_amount || 0) / netPoSubtotal : 0;
    const next = invoiceLines.map((line, i) => {
      if (i !== index) return line;
      const updated = {...line, [key]:value, line_subtotal: undefined, line_total: undefined};
      if (key === "quantity" || key === "unit_price" || key === "discount_amount" || key === "price_inclusive") {
        updated.tax_amount = updated.tax_code_id ? "0" : (
          Number(updated.quantity || 0) * Number(updated.unit_price || 0) * taxRate
        ).toFixed(4);
      }
      return updated;
    });
    setInvoiceLines(next);
    calculateInvoiceLines(next);
    const changed = next[index];
    if (changed?.tax_code_id) applyConfiguredTax(index, changed, changed.tax_code_id);
  }

  function removeInvoiceLine(index) {
    const next = invoiceLines.filter((_, i) => i !== index);
    setInvoiceLines(next);
    calculateInvoiceLines(next);
  }

  async function submit(event) {
    event.preventDefault(); setError(""); setNotice("");
    if (!form.invoice_number || !form.supplier_id || !form.purchase_order_id || !form.subtotal || !form.total_amount || !file || !invoiceLines.length || (activeTaxProfile && (!form.invoice_date || invoiceLines.some(line => !line.tax_code_id)))) {
      setError(t.required); return;
    }
    setBusy(true);
    try {
      if (!selectedPO) { setError(t.required); return; }
      await uploadAccountsInvoice(company.id, {
        ...form,
        purchase_order_type:selectedPO.source,
        file,
        lines_json: JSON.stringify(invoiceLines.map(({description, ...line}) => ({...line, tax_amount: line.tax_code_id ? "0" : line.tax_amount, price_inclusive: line.price_inclusive === "default" || !line.price_inclusive ? null : line.price_inclusive === "true"}))),
      });
      setForm(v => ({...v, invoice_number:"", purchase_order_id:"", subtotal:"", tax_amount:"0", total_amount:""}));
      setInvoiceLines([]);
      setFile(null); event.target.reset(); setNotice(t.success); await load();
    } catch(e) { setError(e.message || t.error); }
    finally { setBusy(false); }
  }

  async function review(invoice, decision) {
    setBusy(true); setError("");
    try { await reviewAccountsInvoice(company.id, invoice.id, decision, note); setNote(""); await load(); }
    catch(e) { setError(e.message || t.error); }
    finally { setBusy(false); }
  }

  async function toggleInstallments(invoice) {
    setError(""); setActiveInvoiceId(invoice.id);
    try {
      const rows = await getInvoiceInstallments(company.id, invoice.id);
      setInstallments(rows || []);
      setDraftInstallments([{ amount:String(invoice.net_payable_amount ?? invoice.total_amount), due_date:"" }]);
    } catch(e) { setError(e.message || t.error); }
  }

  async function saveSchedule(invoice) {
    setBusy(true); setError(""); setNotice("");
    try {
      const rows = await scheduleInvoiceInstallments(company.id, invoice.id, draftInstallments.map(x=>({amount:x.amount,due_date:x.due_date})));
      setInstallments(rows || []); setNotice(t.scheduleSaved); await load();
    } catch(e) { setError(e.message || t.error); }
    finally { setBusy(false); }
  }

  async function recordPayment(invoice, installment) {
    const entry = paymentReferences[installment.id] || {};
    const reference = String(entry.reference || "").trim();
    const amount = String(entry.amount ?? installment.available_amount ?? installment.remaining_amount ?? installment.amount ?? "").trim();
    if (!reference || !amount || !(Number(amount) > 0)) { setError(t.paymentReference); return; }
    setBusy(true); setError("");
    try {
      await recordInvoicePartialInstallmentPayment(company.id, invoice.id, installment.id, {
        amount, external_payment_reference: reference,
        payment_date: entry.payment_date || new Date().toISOString().slice(0, 10),
      });
      setPaymentReferences(v=>({...v,[installment.id]:{amount:"",reference:""}}));
      const rows = await getInvoiceInstallments(company.id, invoice.id);
      setInstallments(rows || []);
    } catch(e) { setError(e.message || t.error); }
    finally { setBusy(false); }
  }

  async function startLedgerPosting(invoice) {
    setError(""); setNotice(""); setBusy(true);
    try {
      const invoiceLines = await getAccountsInvoiceLines(company.id, invoice.id);
      setLedgerInvoiceLines(invoiceLines || []);
      setInventoryTaxPreviews({});
      const invoiceDate = String(invoice.invoice_date || new Date().toISOString()).slice(0, 10);
      const period = ledgerPeriods.find(p => p.status === "open" && p.start_date <= invoiceDate && p.end_date >= invoiceDate);
      const payable = ledgerAccounts.find(a => a.system_key === "accounts_payable");
      const tax = ledgerAccounts.find(a => a.system_key === "vat_input");
      const taxCoded = (invoiceLines || []).some(line => Boolean(line.tax_code_id));
      setLedgerTaxCoded(taxCoded);
      const positiveLines = (invoiceLines || []).filter(line => Number(line.line_subtotal || 0) > 0);
      const inventoryAccount = ledgerAccounts.find(a => a.system_key === "inventory" && a.is_active);
      const allocations = positiveLines.length
        ? positiveLines.map(line => ({ invoice_line_id: line.id, account_id: inventoryAccount?.id || "", amount: String(line.line_subtotal), description: line.description }))
        : [{ invoice_line_id: null, account_id: "", amount: String(invoice.subtotal), description: invoice.invoice_number }];
      setLedgerPosting({
        period_id: period?.id || "",
        payable_account_id: payable?.id || "",
        tax_account_id: Number(invoice.tax_amount || 0) > 0 && !taxCoded ? (tax?.id || "") : "",
        exchange_rate: "1",
        allocations,
      });
      setLedgerInvoiceId(invoice.id);
    } catch(e) { setError(e.message || t.error); }
    finally { setBusy(false); }
  }

  function updateLedgerPosting(key, value) {
    setLedgerPosting(current => ({ ...current, [key]: value }));
    if (key === "exchange_rate") setInventoryTaxPreviews({});
  }

  async function previewInventoryTaxLine(line) {
    if (!ledgerInvoiceId || !line?.id || previewingTaxLineId) return;
    setPreviewingTaxLineId(line.id);
    setError("");
    try {
      const result = await previewAccountsInvoiceInventoryTaxReplay(
        company.id, ledgerInvoiceId, line.id,
        { exchange_rate: ledgerPosting.exchange_rate },
      );
      setInventoryTaxPreviews(current => ({ ...current, [line.id]: result }));
    } catch (e) {
      setError(e.message || t.replayFailed);
    } finally {
      setPreviewingTaxLineId("");
    }
  }

  function formatReplayAmount(value, currency = company?.currency || "AED") {
    return `${Number(value || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 4 })} ${currency}`;
  }

  function updateLedgerAllocation(index, key, value) {
    setLedgerPosting(current => ({
      ...current,
      allocations: current.allocations.map((item, i) => i === index ? { ...item, [key]: value } : item),
    }));
  }

  async function startPaymentLedger(invoice, installment, payment = null) {
    setError(""); setNotice("");
    const paidDate = String(payment?.payment_date || installment.paid_at || new Date().toISOString()).slice(0, 10);
    const period = ledgerPeriods.find(p => p.status === "open" && p.start_date <= paidDate && p.end_date >= paidDate);
    const payable = ledgerAccounts.find(a => a.system_key === "accounts_payable");
    const cash = ledgerAccounts.find(a => a.system_key === "bank") || ledgerAccounts.find(a => a.system_key === "cash");
    const eligibleBanks = cash?.system_key === "bank"
      ? bankAccounts.filter(account => account.status === "active" && account.ledger_account_id === cash.id && account.currency === invoice.currency)
      : [];
    setPaymentLedgerContext({ invoice, installment, payment });
    setPaymentLedgerForm({
      period_id: period?.id || "",
      payable_account_id: payable?.id || "",
      cash_account_id: cash?.id || "",
      bank_account_id: eligibleBanks.length === 1 ? eligibleBanks[0].id : "",
      exchange_rate: invoice.currency === company.currency ? "1" : "",
    });
  }

  async function submitPaymentLedger(event) {
    event.preventDefault();
    if (!paymentLedgerContext || busy) return;
    const { invoice, installment } = paymentLedgerContext;
    setBusy(true); setError(""); setNotice("");
    try {
      const result = paymentLedgerContext.payment
        ? await prepareAccountsPartialInstallmentLedgerPayment(company.id, invoice.id, installment.id, paymentLedgerContext.payment.id, paymentLedgerForm)
        : await prepareAccountsInstallmentLedgerPayment(company.id, invoice.id, installment.id, paymentLedgerForm);
      setPaymentLedgerContext(null);
      setNotice(result.message || t.paymentJournalPrepared);
      await load();
      const rows = await getInvoiceInstallments(company.id, invoice.id);
      setInstallments(rows || []);
    } catch(e) { setError(e.message || t.error); }
    finally { setBusy(false); }
  }

  async function submitLedgerPosting(event) {
    event.preventDefault();
    const invoice = invoices.find(item => String(item.id) === String(ledgerInvoiceId));
    if (!invoice) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await prepareAccountsInvoiceLedgerPosting(company.id, invoice.id, {
        period_id: ledgerPosting.period_id,
        payable_account_id: ledgerPosting.payable_account_id,
        tax_account_id: Number(invoice.tax_amount || 0) > 0 && !ledgerTaxCoded ? ledgerPosting.tax_account_id : null,
        exchange_rate: ledgerPosting.exchange_rate,
        allocations: ledgerPosting.allocations.map(({ invoice_line_id, account_id, amount }) => ({
          invoice_line_id, account_id, amount,
        })),
      });
      setLedgerInvoiceId("");
      setNotice(result.message || t.postingPrepared);
      await load();
    } catch(e) { setError(e.message || t.error); }
    finally { setBusy(false); }
  }

  async function openFile(invoice, mode = "view") {
    const popup = mode === "download" ? null : window.open("about:blank", "_blank");
    if (mode !== "download" && !popup) {
      setError(language === "ar" ? "يرجى السماح بالنوافذ المنبثقة لعرض الفاتورة." : "Please allow pop-ups to view the invoice.");
      return;
    }
    try {
      const blob = await getAccountsInvoiceFile(company.id, invoice.id);
      const url = URL.createObjectURL(blob);
      if (mode === "download") {
        const link = document.createElement("a");
        link.href = url;
        link.download = invoice.original_filename || (invoice.invoice_number + ".pdf");
        document.body.appendChild(link);
        link.click();
        link.remove();
      } else if (popup) {
        popup.location.href = url;
        if (mode === "print") popup.onload = () => popup.print();
      }
      window.setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch(e) {
      if (popup && !popup.closed) popup.close();
      setError(e.message || t.error);
    }
  }

  const selectedInvoice = invoices.find((invoice) => String(invoice.id) === String(selectedInvoiceId));

  return <section className="nova-accounts" dir={["ar", "fa", "ur", "ps", "he"].includes(language) ? "rtl" : "ltr"}>
    <style>{`
      .nova-accounts{display:grid;gap:18px;color:var(--text-primary,var(--text,inherit));min-width:0}
      .nova-accounts-head{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}
      .nova-accounts h2{font-size:18px;margin:0 0 5px}.nova-accounts p{font-size:12px;color:var(--muted,#888);margin:0;line-height:1.7}
      .nova-accounts-panel{border:1px solid var(--border,rgba(130,130,150,.22));border-radius:13px;padding:16px;background:var(--surface,transparent)}
      .nova-accounts-form{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin-top:14px}
      .nova-accounts-field{display:grid;gap:6px;font-size:12px}.nova-accounts-field input,.nova-accounts-field select{width:100%;min-height:39px;padding:8px 10px;border:1px solid var(--border,rgba(130,130,150,.25));border-radius:8px;background:var(--surface-2,transparent);color:inherit;font:inherit;box-sizing:border-box}
      .nova-accounts-actions{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:14px}
      .nova-invoice-lines{display:grid;gap:9px;margin-top:14px;padding:12px;border:1px solid var(--border,rgba(130,130,150,.2));border-radius:10px}
      .nova-invoice-line{display:grid;grid-template-columns:minmax(150px,1.5fr) repeat(6,minmax(90px,1fr)) auto;gap:8px;align-items:end}
      .nova-invoice-line label{display:grid;gap:4px;font-size:11px}
      .nova-invoice-line input{width:100%;min-width:0;min-height:35px;padding:6px 8px;border:1px solid var(--border,rgba(130,130,150,.25));border-radius:7px;background:var(--surface-2,transparent);color:inherit;box-sizing:border-box}
      .nova-invoice-line-name{font-size:12px;align-self:center}
      .nova-search-picker{position:relative;display:grid;gap:6px}
      .nova-search-results{position:relative;z-index:5;display:grid;gap:2px;max-height:220px;overflow:auto;border:1px solid var(--border,rgba(130,130,150,.25));border-radius:8px;background:var(--surface,var(--surface-2,#fff));padding:4px}
      .nova-search-results button{display:block;width:100%;text-align:start;border:0;border-radius:6px;padding:9px;background:transparent}
      .nova-search-results button:hover,.nova-search-results button:focus{background:var(--surface-2,rgba(120,120,140,.12));outline:none}
      .nova-search-empty{padding:9px;color:var(--muted,#888);font-size:12px}
      .nova-accounts button{border:1px solid var(--border,rgba(130,130,150,.25));border-radius:8px;padding:9px 12px;background:var(--surface-2,transparent);color:inherit;font:inherit;font-size:12px;cursor:pointer}
      .nova-accounts button:disabled{opacity:.55;cursor:wait}.nova-accounts .primary{background:var(--accent,#7865dc);color:white;border-color:transparent}
      .nova-accounts-table{width:100%;border-collapse:collapse;font-size:12px}.nova-accounts-table th,.nova-accounts-table td{padding:11px 8px;border-bottom:1px solid var(--border,rgba(130,130,150,.18));text-align:start;vertical-align:top}
      .nova-accounts-table th{color:var(--muted,#888);font-weight:700}.nova-accounts-tag{display:inline-block;border-radius:20px;padding:4px 8px;background:var(--surface-2,rgba(120,120,140,.1));font-size:11px}
      .nova-accounts-alert{padding:10px 12px;border-radius:8px;background:rgba(210,60,60,.09);color:var(--danger,#c44);font-size:12px}
      @media(max-width:760px){.nova-accounts-form{grid-template-columns:1fr 1fr}.nova-accounts-table{min-width:720px}.nova-accounts-list{overflow-x:auto}.nova-invoice-line{grid-template-columns:1fr 1fr}.nova-invoice-line-name{grid-column:1/-1}}
      @media(max-width:480px){.nova-accounts-form{grid-template-columns:1fr}}
    `}</style>
    <div className="nova-accounts-head"><div><h2>{(NOVA_MODULE_TITLES[language]?.accounts || t.title)}</h2><p>{t.subtitle}</p></div><button onClick={load} disabled={loading}><RefreshCw size={14}/> {t.refresh}</button></div>
    <DocumentActionBar language={language} selectedLabel={selectedInvoice ? (t.invoiceNo + ": " + selectedInvoice.invoice_number) : ""} onView={selectedInvoice ? () => openFile(selectedInvoice, "view") : undefined} onDownload={selectedInvoice ? () => openFile(selectedInvoice, "download") : undefined} onPrint={selectedInvoice ? () => openFile(selectedInvoice, "print") : undefined} />
    <AccountingAIAuditPanel key={company?.id || "no-company"} company={company} language={language} userRole={userRole} />
    {error && <div className="nova-accounts-alert">{error}</div>}
    {notice && <div className="nova-accounts-alert" style={{color:"var(--success,#239c70)",background:"rgba(35,165,110,.09)"}}>{notice}</div>}
    <div className="nova-accounts-panel">
      <strong style={{fontSize:14}}><FileUp size={15} style={{verticalAlign:"middle"}}/> {t.upload}</strong>
      <p style={{marginTop:5}}>{t.clerk}</p>
      <form onSubmit={submit}>
        <div className="nova-accounts-form">
          <label className="nova-accounts-field">{t.invoiceNo}<input value={form.invoice_number} onChange={e=>update("invoice_number",e.target.value)} maxLength={100} required/></label>
          <label className="nova-accounts-field">{t.supplier}
            <div className="nova-search-picker">
              <input type="search" value={supplierSearch} onFocus={()=>setShowSupplierOptions(true)} onChange={e=>{setSupplierSearch(e.target.value);setForm(v=>({...v,supplier_id:"",purchase_order_id:""}));setPoSearch("");setShowSupplierOptions(true);}} placeholder={t.supplierSearch} aria-label={t.supplierSearch} autoComplete="off"/>
              {showSupplierOptions && <div className="nova-search-results" role="listbox">
                {filteredSuppliers.length ? filteredSuppliers.map(s=><button type="button" role="option" aria-selected={String(form.supplier_id)===String(s.id)} key={s.id} onClick={()=>{setForm(v=>({...v,supplier_id:String(s.id),purchase_order_id:""}));setInvoiceLines([]);setSupplierSearch(s.name || "");setPoSearch("");setShowSupplierOptions(false);}}>{s.name}{s.supplier_code ? " · "+s.supplier_code : ""}</button>) : <div className="nova-search-empty">{t.noSuppliers}</div>}
              </div>}
            </div>
          </label>
          <label className="nova-accounts-field">{t.po}
            <div className="nova-search-picker">
              <input type="search" value={poSearch} onFocus={()=>setShowPOOptions(true)} onChange={e=>{setPoSearch(e.target.value);setForm(v=>({...v,purchase_order_id:""}));setInvoiceLines([]);setShowPOOptions(true);}} placeholder={t.poSearch} aria-label={t.poSearch} autoComplete="off"/>
              {showPOOptions && <div className="nova-search-results" role="listbox">
                {availableOrders.length ? availableOrders.map(o=><button type="button" role="option" aria-selected={String(form.purchase_order_id)===String(o.id)} key={o.id} onClick={()=>selectPurchaseOrder(o)}>{o.po_number} · {o.supplier_name_snapshot || o.supplier_name || ""} · {o.total_amount} {o.currency}</button>) : <div className="nova-search-empty">{t.noPOs}</div>}
              </div>}
            </div>
          </label>
          <label className="nova-accounts-field">{language === "ar" ? "تاريخ الفاتورة" : language === "fr" ? "Date de facture" : "Invoice date"}<input type="date" value={form.invoice_date || ""} onChange={e=>updateInvoiceDate(e.target.value)} required={activeTaxProfile}/></label>
          <label className="nova-accounts-field">{t.currency}<input value={form.currency} onChange={e=>update("currency",e.target.value.toUpperCase())} maxLength={3} required/></label>
          <label className="nova-accounts-field">{t.subtotal}<input type="number" min="0.0001" step="0.0001" value={form.subtotal} onChange={e=>update("subtotal",e.target.value)} required/></label>
          <label className="nova-accounts-field">{t.tax}<input type="number" min="0" step="0.0001" value={form.tax_amount} onChange={e=>update("tax_amount",e.target.value)} required/></label>
          <label className="nova-accounts-field">{t.total}<input type="number" min="0.0001" step="0.0001" value={form.total_amount} onChange={e=>update("total_amount",e.target.value)} required/></label>
          <label className="nova-accounts-field">{t.file}<input type="file" capture="environment" accept=".pdf,.jpg,.jpeg,.png,.webp,application/pdf,image/jpeg,image/png,image/webp" onChange={e=>setFile(e.target.files?.[0] || null)} required/></label>
        </div>
        {selectedPO && <p style={{marginTop:10}}>{t.po}: {selectedPO.po_number} · {selectedPO.total_amount} {selectedPO.currency}</p>}
        {selectedPO && <div className="nova-invoice-lines">
          <strong>{t.invoiceLines}</strong>
          {invoiceLines.length === 0 ? <p>{t.noPOs}</p> : invoiceLines.map((line,index)=><div className="nova-invoice-line" key={line.purchase_order_item_id || line.manual_purchase_order_item_id}>
            <span className="nova-invoice-line-name">{line.description} · {line.unit}</span>
            <label>{t.qty}<input type="number" min="0.0001" step="0.0001" value={line.quantity} onChange={e=>updateInvoiceLine(index,"quantity",e.target.value)}/></label>
            <label>{t.unitPrice}<input type="number" min="0" step="0.0001" value={line.unit_price} onChange={e=>updateInvoiceLine(index,"unit_price",e.target.value)}/></label>
            {activeTaxProfile ? (purchaseTaxCodes.length > 0 ? <label>{t.taxCode}<select value={line.tax_code_id || ""} required onChange={e=>applyConfiguredTax(index,line,e.target.value)}><option value="">—</option>{purchaseTaxCodes.map(code=><option key={code.id} value={code.id}>{code.code} · {code.name}</option>)}</select></label> : <span className="nova-invoice-line-name">{t.taxSetupMissing}</span>) : <label>{t.lineTax}<input type="number" min="0" step="0.0001" value={line.tax_amount} onChange={e=>updateInvoiceLine(index,"tax_amount",e.target.value)}/></label>}
            {activeTaxProfile && <><label>{t.discount}<input type="number" min="0" step="0.0001" value={line.discount_amount || "0"} onChange={e=>updateInvoiceLine(index,"discount_amount",e.target.value)}/></label><label>{t.priceInclusive}<select value={line.price_inclusive || "default"} onChange={e=>updateInvoiceLine(index,"price_inclusive",e.target.value)}><option value="default">{t.priceDefault}</option><option value="true">{t.priceInclusive}</option><option value="false">{t.priceExclusive}</option></select></label><label>{t.lineTax}<input type="number" min="0" step="0.0001" value={line.tax_amount} readOnly/></label></>}
            <button type="button" onClick={()=>removeInvoiceLine(index)}>{t.removeLine}</button>
          </div>)}
        </div>}
        <div className="nova-accounts-actions"><button className="primary" type="submit" disabled={busy || (activeTaxProfile && (!form.invoice_date || invoiceLines.some(line => !line.tax_code_id)))}><FileUp size={14}/> {busy ? t.loading : t.submit}</button></div>
      </form>
    </div>
    <div className="nova-accounts-panel">
      <strong style={{fontSize:14}}>{(NOVA_MODULE_TITLES[language]?.accounts || t.title)}</strong>
      <label className="nova-accounts-field" style={{maxWidth:420,marginTop:10}}>{t.note}<input value={note} onChange={e=>setNote(e.target.value)} maxLength={2000} placeholder={t.note}/></label>
      <section className="nova-invoice-lines" style={{marginTop:14}}>
        <strong>{language === "ar" ? "مطابقة حساب الموردين مع دفتر الأستاذ" : language === "fr" ? "Rapprochement fournisseurs / grand livre" : "AP control-account reconciliation"}</strong>
        <small style={{display:"block",color:"var(--muted,#888)"}}>
          {language === "ar" ? "مقارنة رصيد حساب الموردين في دفتر الأستاذ مع قيود فواتير ودفعات الموردين المعتمدة والعكوس المرحلة حتى تاريخ التقرير." : language === "fr" ? "Comparaison du compte collectif fournisseurs avec les écritures fournisseurs comptabilisées et leurs extournes." : "Compares the AP control account with posted supplier invoice/payment journals and their posted reversals."}
        </small>
        {apReconciliation ? <>
          <div style={{display:"flex",gap:8,flexWrap:"wrap",marginTop:10}}>
            <div className="nova-accounts-tag">{language === "ar" ? "الحالة" : "Status"}: {apReconciliation.status === "matched" ? (language === "ar" ? "متطابق" : "Matched") : apReconciliation.status === "not_configured" ? (language === "ar" ? "غير مُهيأ" : language === "fr" ? "Non configuré" : "Not configured") : apReconciliation.status === "review_required" ? (language === "ar" ? "يتطلب مراجعة" : language === "fr" ? "À vérifier" : "Review required") : (language === "ar" ? "يوجد فرق" : "Mismatch")}</div>
            <div className="nova-accounts-tag">{language === "ar" ? "التاريخ" : "As of"}: {apReconciliation.as_of}</div>
            <div className="nova-accounts-tag">{language === "ar" ? "العملة الأساسية" : "Base currency"}: {apReconciliation.base_currency}</div>
            {apReconciliation.partial_payment_unresolved_count > 0 && <div className="nova-accounts-tag">{language === "ar" ? "دفعات تحتاج مراجعة" : "Payments requiring review"}: {apReconciliation.partial_payment_unresolved_count}</div>}
          </div>
          <div style={{overflowX:"auto",marginTop:10}}>
            <table className="nova-accounts-table"><thead><tr>
              <th>{language === "ar" ? "رصيد دفتر الأستاذ" : "GL balance"}</th>
              <th>{language === "ar" ? "رصيد دفتر الموردين" : "Supplier subledger"}</th>
              <th>{language === "ar" ? "الفرق" : "Difference"}</th>
            </tr></thead><tbody><tr>
              <td>{apReconciliation.gl_control_balance_base == null ? "—" : `${Number(apReconciliation.gl_control_balance_base).toLocaleString()} ${apReconciliation.base_currency}`}</td>
              <td>{apReconciliation.supplier_subledger_balance_base == null ? "—" : `${Number(apReconciliation.supplier_subledger_balance_base).toLocaleString()} ${apReconciliation.base_currency}`}</td>
              <td style={{fontWeight:700}}>{apReconciliation.difference_base == null ? "—" : `${Number(apReconciliation.difference_base).toLocaleString()} ${apReconciliation.base_currency}`}</td>
            </tr></tbody></table>
          </div>
          <small style={{display:"block",color:"var(--muted,#888)",marginTop:8}}>
            {apReconciliation.status === "not_configured" ? (apReconciliation.note || "") : language === "ar" ? `قيود المصدر: ${apReconciliation.source_journal_count} · العكوس: ${apReconciliation.source_reversal_count}. الفرق يشير إلى حركة على حساب الموردين لا ترتبط بقيود فواتير/دفعات الموردين المشمولة بالتقرير؛ لا تُنشئ قيد تصحيح قبل التحقيق.` : `Source journals: ${apReconciliation.source_journal_count} · Reversals: ${apReconciliation.source_reversal_count}. Investigate any unattributed control-account activity before posting an adjustment.`}
          </small>
          {apReconciliation.partial_payment_details?.length > 0 && <>
            <div style={{display:"flex",gap:8,flexWrap:"wrap",marginTop:10}}>
              <div className="nova-accounts-tag">{language === "ar" ? "الدفعات الجزئية" : "Partial payments"}: {apReconciliation.partial_payment_count}</div>
              <div className="nova-accounts-tag">{language === "ar" ? "بانتظار الترحيل" : "Awaiting posting"}: {apReconciliation.partial_payment_counts?.awaiting_ledger || 0}</div>
              <div className="nova-accounts-tag">{language === "ar" ? "غير متسقة" : "Inconsistent"}: {apReconciliation.partial_payment_counts?.inconsistent || 0}</div>
              <div className="nova-accounts-tag">{language === "ar" ? "ملتبسة" : "Ambiguous"}: {apReconciliation.partial_payment_counts?.ambiguous || 0}</div>
            </div>
            <div style={{overflowX:"auto",marginTop:10}}>
              <table className="nova-accounts-table"><thead><tr>
                <th>{language === "ar" ? "الفاتورة" : "Invoice"}</th>
                <th>{language === "ar" ? "مرجع الدفعة" : "Payment reference"}</th>
                <th>{language === "ar" ? "التاريخ" : "Date"}</th>
                <th>{language === "ar" ? "المبلغ" : "Amount"}</th>
                <th>{language === "ar" ? "الحالة" : "Status"}</th>
                <th>{language === "ar" ? "صافي مدين الموردين بالأساسية" : "Net AP debit (base)"}</th>
              </tr></thead><tbody>
                {apReconciliation.partial_payment_details.slice(0,50).map(payment=><tr key={payment.payment_id}>
                  <td>{payment.invoice_number || payment.invoice_id}</td>
                  <td>{payment.external_payment_reference}</td>
                  <td>{payment.payment_date}</td>
                  <td>{Number(payment.amount).toLocaleString()} {payment.currency}</td>
                  <td>{t[payment.classification] || payment.classification}</td>
                  <td>{Number(payment.net_ap_debit_base || 0).toLocaleString()} {apReconciliation.base_currency}</td>
                </tr>)}
              </tbody></table>
            </div>
            {(apReconciliation.partial_payment_count || 0) > 50 && <small>{language === "ar" ? `يتم عرض أول 50 من أصل ${apReconciliation.partial_payment_count} دفعة.` : `Showing the first 50 of ${apReconciliation.partial_payment_count} payment records.`}</small>}
          </>}
        </> : <p style={{marginTop:8,color:"var(--muted,#888)"}}>{language === "ar" ? "تعذر تحميل تقرير المطابقة؛ تحقق من إعداد حساب الموردين وصلاحية الوصول." : "Reconciliation report unavailable; check the AP control-account setup and access."}</p>}
      </section>
      <section className="nova-invoice-lines" style={{marginTop:14}}>
        <strong>{language === "ar" ? "أعمار ديون الموردين" : language === "fr" ? "Balance âgée fournisseurs" : "Accounts payable aging"}</strong>
        <small style={{display:"block",color:"var(--muted,#888)"}}>{language === "ar" ? "حسب القيود المرحلة حتى تاريخ التقرير؛ الدفعات المسجلة خارجياً دون ترحيل تبقى ضمن الرصيد." : language === "fr" ? "Selon les écritures comptabilisées à la date du rapport ; les paiements externes non comptabilisés restent dus." : "Based on posted journals as of the report date; externally recorded but unposted payments remain outstanding."}</small>
        {apAging?.totals?.length ? <div style={{display:"flex",gap:8,flexWrap:"wrap",marginTop:10}}>
          {apAging.totals.map((item,index)=><div key={item.currency+item.bucket+index} className="nova-accounts-tag">{item.bucket}: {Number(item.amount).toLocaleString()} {item.currency}</div>)}
        </div> : <p style={{marginTop:8,color:"var(--muted,#888)"}}>{apAging ? (language === "ar" ? "لا توجد أرصدة موردين مرحلة مستحقة ضمن تاريخ التقرير." : language === "fr" ? "Aucun solde fournisseur comptabilisé à échéance." : "No posted supplier balances are due as of the report date.") : (language === "ar" ? "تعذر تحميل تقرير أعمار ديون الموردين." : language === "fr" ? "Impossible de charger la balance âgée fournisseurs." : "Unable to load the accounts payable aging report.")}</p>}
        {apAging?.invoices?.length > 0 && <div style={{overflowX:"auto",marginTop:10}}><table className="nova-accounts-table"><thead><tr><th>{language === "ar" ? "الفاتورة" : "Invoice"}</th><th>{language === "ar" ? "المورد" : "Supplier"}</th><th>{language === "ar" ? "الاستحقاق" : "Due date"}</th><th>{language === "ar" ? "التصنيف" : "Bucket"}</th><th>{language === "ar" ? "المتبقي" : "Outstanding"}</th><th>{t.pendingLedger}</th></tr></thead><tbody>
          {apAging.invoices.map((item,index)=><tr key={item.installment_id || item.invoice_id+index}><td>{item.invoice_number}</td><td>{item.supplier_name || "—"}</td><td>{item.due_date || "—"}</td><td>{item.bucket}</td><td>{Number(item.outstanding).toLocaleString()} {item.currency}</td><td>{Number(item.pending_ledger_amount || 0).toLocaleString()} {item.currency}</td></tr>)}
        </tbody></table></div>}
      </section>
      <section className="nova-invoice-lines" style={{marginTop:14}}>
        <strong>{language === "ar" ? "كشف حساب المورد" : language === "fr" ? "Relevé fournisseur" : "Supplier account statement"}</strong>
        <div className="nova-accounts-form" style={{marginTop:10}}>
          <label className="nova-accounts-field">{language === "ar" ? "المورد" : language === "fr" ? "Fournisseur" : "Supplier"}
            <select value={statementSupplierId} onChange={e=>{setStatementSupplierId(e.target.value);setSupplierStatement(null);}}>
              <option value="">—</option>
              {suppliers.map(s=><option key={s.id} value={s.id}>{s.name}{s.supplier_code ? " · "+s.supplier_code : ""}</option>)}
            </select>
          </label>
          <label className="nova-accounts-field">{language === "ar" ? "من تاريخ" : language === "fr" ? "Du" : "From"}<input type="date" value={statementFromDate} onChange={e=>setStatementFromDate(e.target.value)}/></label>
          <label className="nova-accounts-field">{language === "ar" ? "إلى تاريخ" : language === "fr" ? "Au" : "To"}<input type="date" value={statementToDate} onChange={e=>setStatementToDate(e.target.value)}/></label>
          <div className="nova-accounts-actions"><button type="button" className="primary" disabled={!statementSupplierId || statementLoading} onClick={loadSupplierStatement}>{statementLoading ? t.loading : (language === "ar" ? "عرض الكشف" : language === "fr" ? "Afficher" : "View statement")}</button></div>
        </div>
        {supplierStatement && <>
          <small style={{display:"block",color:"var(--muted,#888)",marginTop:8}}>
            {language === "ar" ? "يعرض القيود المرحلة فقط، بما فيها عكوس فواتير ودفعات المورد؛ الرصيد مفصول حسب عملة الحركة." : "Posted AP control-account activity only, including posted invoice/payment reversals; balances are separated by transaction currency."}
          </small>
          {Object.entries(supplierStatement.balances_by_currency || {}).map(([currency,b])=><div key={currency} style={{overflowX:"auto",marginTop:10}}>
            <strong>{currency}</strong>
            <table className="nova-accounts-table"><thead><tr>
              <th>{language === "ar" ? "الرصيد الافتتاحي" : "Opening"}</th>
              <th>{language === "ar" ? "مدين" : "Debits"}</th>
              <th>{language === "ar" ? "دائن" : "Credits"}</th>
              <th>{language === "ar" ? "الرصيد الختامي" : "Closing"}</th>
            </tr></thead><tbody><tr><td>{Number(b.opening_balance).toLocaleString()}</td><td>{Number(b.period_debits).toLocaleString()}</td><td>{Number(b.period_credits).toLocaleString()}</td><td><strong>{Number(b.closing_balance).toLocaleString()}</strong></td></tr></tbody></table>
          </div>)}
          {supplierStatement.transactions?.length ? <div style={{overflowX:"auto",marginTop:10}}>
            <table className="nova-accounts-table"><thead><tr>
              <th>{language === "ar" ? "التاريخ" : "Date"}</th><th>{language === "ar" ? "القيد" : "Journal"}</th>
              <th>{language === "ar" ? "نوع الحركة" : "Type"}</th><th>{language === "ar" ? "المرجع" : "Reference"}</th>
              <th>{language === "ar" ? "العملة" : "Currency"}</th><th>{language === "ar" ? "مدين" : "Debit"}</th>
              <th>{language === "ar" ? "دائن" : "Credit"}</th><th>{language === "ar" ? "الرصيد" : "Balance"}</th>
            </tr></thead><tbody>{supplierStatement.transactions.map(row=><tr key={row.entry_id}>
              <td>{row.entry_date}</td><td>{row.entry_number}</td><td>{row.document_type}</td><td>{row.document_reference}</td>
              <td>{row.currency}</td><td>{Number(row.debit).toLocaleString()}</td><td>{Number(row.credit).toLocaleString()}</td><td>{Number(row.running_balance || 0).toLocaleString()}</td>
            </tr>)}</tbody></table>
          </div> : <p style={{marginTop:8,color:"var(--muted,#888)"}}>{language === "ar" ? "لا توجد حركات مرحلة لهذا المورد ضمن الفترة." : "No posted transactions for this supplier in the selected period."}</p>}
        </>}
      </section>
      {loading ? <p style={{padding:14}}>{t.loading}</p> : invoices.length === 0 ? <p style={{padding:14}}>{t.empty}</p> :
        <div className="nova-accounts-list"><table className="nova-accounts-table"><thead><tr><th></th><th>{t.invoiceNo}</th><th>{t.total}</th><th>{t.status}</th><th>{t.match}</th><th></th></tr></thead><tbody>
          {invoices.map(inv=><React.Fragment key={inv.id}><tr><td><input type="checkbox" aria-label={inv.invoice_number} checked={String(selectedInvoiceId) === String(inv.id)} onChange={(event) => setSelectedInvoiceId(event.target.checked ? inv.id : "")}/></td><td><strong>{inv.invoice_number}</strong><div style={{color:"var(--muted,#888)",marginTop:4}}>{inv.original_filename}</div></td><td>{Number(inv.total_amount).toLocaleString()} {inv.currency}{Number(inv.withholding_total||0)>0 && <div style={{color:"var(--muted,#888)",marginTop:4}}>{t.netPayable}: {Number(inv.net_payable_amount).toLocaleString()} {inv.currency}</div>}{Number(inv.reverse_charge_total||0)>0 && <div style={{color:"var(--muted,#888)",marginTop:4}}>{t.reverseCharge}: {Number(inv.reverse_charge_total).toLocaleString()} {inv.currency}</div>}</td><td><span className="nova-accounts-tag">{t[inv.status === "pending_review" ? "pending" : inv.status] || inv.status}</span></td><td><span className="nova-accounts-tag">{t[inv.match_status] || inv.match_status}</span><div style={{color:"var(--muted,#888)",marginTop:4}}>{inv.match_notes}</div></td><td><div className="nova-accounts-actions" style={{margin:0}}>{inv.status==="pending_review" && <><button disabled={busy || !["matched","po_only","price_variance"].includes(inv.match_status)} onClick={()=>review(inv,"approve")}><Check size={13}/> {t.approve}</button><button disabled={busy} onClick={()=>review(inv,"reject")}><X size={13}/> {t.reject}</button></>}{inv.status==="approved" && <button onClick={()=>toggleInstallments(inv)}>{t.schedule}</button>}{inv.status==="approved" && canPostLedger && <button disabled={busy || Boolean(ledgerInvoiceId)} onClick={()=>startLedgerPosting(inv)}>{t.ledgerPost}</button>}</div></td></tr>{activeInvoiceId===inv.id && <tr><td colSpan="6"><div style={{display:"grid",gap:10,padding:8}}><strong>{t.installments}</strong>{installments.length>0 ? installments.map(item=><div key={item.id} className="nova-invoice-lines" style={{margin:0,padding:10}}>
          <div><strong>{item.due_date} · {Number(item.amount).toLocaleString()} {inv.currency}</strong><div style={{fontSize:12,color:"var(--muted,#888)",marginTop:4}}>{t[item.status] || item.status} · {t.paidAmount}: {Number(item.paid_amount || 0).toLocaleString()} · {t.pendingAmount}: {Number(item.pending_ledger_amount || 0).toLocaleString()} · {t.remainingAmount}: {Number(item.available_amount ?? item.remaining_amount ?? item.amount).toLocaleString()} {inv.currency}</div></div>
          {Number(item.available_amount ?? item.remaining_amount ?? item.amount)>0 && <div className="nova-accounts-actions" style={{margin:0}}>
            <input type="number" min="0.0001" max={item.available_amount ?? item.remaining_amount ?? item.amount} step="0.0001" style={{width:140,padding:8,borderRadius:8,border:"1px solid var(--border, #888)",background:"transparent",color:"inherit"}} placeholder={t.partialAmount} value={paymentReferences[item.id]?.amount ?? String(item.available_amount ?? item.remaining_amount ?? item.amount)} onChange={e=>setPaymentReferences(v=>({...v,[item.id]:{...(v[item.id]||{}),amount:e.target.value}}))}/>
            <input type="date" aria-label={t.paymentDate} value={paymentReferences[item.id]?.payment_date || new Date().toISOString().slice(0, 10)} onChange={e=>setPaymentReferences(v=>({...v,[item.id]:{...(v[item.id]||{}),payment_date:e.target.value}}))}/>
            <input style={{minWidth:180,padding:8,borderRadius:8,border:"1px solid var(--border, #888)",background:"transparent",color:"inherit"}} placeholder={t.paymentReference} value={paymentReferences[item.id]?.reference || ""} onChange={e=>setPaymentReferences(v=>({...v,[item.id]:{...(v[item.id]||{}),reference:e.target.value}}))}/>
            <button disabled={busy || !paymentReferences[item.id]?.reference?.trim() || !(Number(paymentReferences[item.id]?.amount ?? item.available_amount ?? item.remaining_amount ?? item.amount)>0) || Number(paymentReferences[item.id]?.amount ?? item.available_amount ?? item.remaining_amount ?? item.amount)>Number(item.available_amount ?? item.remaining_amount ?? item.amount)} onClick={()=>recordPayment(inv,item)}>{t.recordPartialPayment}</button>
          </div>}
          {item.payments?.length>0 && <div style={{display:"grid",gap:6}}><strong>{t.partialPayments}</strong>{item.payments.map(payment=><div key={payment.id} className="nova-accounts-actions" style={{margin:0}}><span>{payment.payment_date} · {Number(payment.amount).toLocaleString()} {payment.currency} · {payment.external_payment_reference} · {payment.exchange_rate ? `${t.exchangeRate}: ${payment.exchange_rate}` : ""} · {t[payment.status] || payment.status}</span>{payment.status==="recorded_external" && canPostLedger && <button disabled={busy} onClick={()=>startPaymentLedger(inv,item,payment)}>{t.paymentLedgerPost}</button>}{payment.status==="draft_journal" && <small>{t.payment_pending_ledger}</small>}{payment.status==="posted" && <small>{t.paid}</small>}</div>)}</div>}
          {item.external_payment_reference && (!item.payments || item.payments.length===0) && <small>{item.external_payment_reference}</small>}
          {(!item.payments || item.payments.length===0) && item.status==="payment_pending_ledger" && canPostLedger && <button disabled={busy} onClick={()=>startPaymentLedger(inv,item)}>{t.paymentLedgerPost}</button>}
        </div>) : <><div style={{display:"grid",gap:8}}>{draftInstallments.map((item,i)=><div key={i} className="nova-accounts-actions" style={{margin:0}}><input type="number" min="0.0001" step="0.0001" placeholder={t.amount} value={item.amount} onChange={e=>setDraftInstallments(v=>v.map((x,j)=>j===i?{...x,amount:e.target.value}:x))}/><input type="date" value={item.due_date} onChange={e=>setDraftInstallments(v=>v.map((x,j)=>j===i?{...x,due_date:e.target.value}:x))}/>{draftInstallments.length>1 && <button onClick={()=>setDraftInstallments(v=>v.filter((_,j)=>j!==i))}><X size={13}/></button>}</div>)}</div><div className="nova-accounts-actions"><button onClick={()=>setDraftInstallments(v=>[...v,{amount:"",due_date:""}])}>{t.addInstallment}</button><button className="primary" disabled={busy || draftInstallments.some(x=>!x.amount || !x.due_date)} onClick={()=>saveSchedule(inv)}>{t.saveSchedule}</button></div></>}</div></td></tr>}</React.Fragment>)}
        </tbody></table></div>}
      {ledgerInvoiceId && (() => {
        const invoice = invoices.find(item => String(item.id) === String(ledgerInvoiceId));
        if (!invoice) return null;
        const debitAccounts = ledgerAccounts.filter(a => a.is_active && ["asset", "expense"].includes(a.account_type));
        return <div className="nova-invoice-lines">
          <strong>{t.ledgerPost} · {invoice.invoice_number}</strong>
          <form onSubmit={submitLedgerPosting} style={{display:"grid",gap:10}}>
            <p className="nova-muted">{t.grniInfo}</p>
            <section className="nova-invoice-lines" style={{display:"grid",gap:8}}>
              <strong>{t.replayPreview}</strong>
              <p className="nova-muted">{t.replayOnly}</p>
              <small>{t.replayNotApproval}</small>
              {ledgerInvoiceLines.filter(line => Number(line.nonrecoverable_tax_amount || 0) > 0).length === 0
                ? <small>{t.replayNoLines}</small>
                : ledgerInvoiceLines.filter(line => Number(line.nonrecoverable_tax_amount || 0) > 0).map(line => {
                    const preview = inventoryTaxPreviews[line.id];
                    return <div key={line.id} className="nova-invoice-line" style={{display:"grid",gap:8}}>
                      <span className="nova-invoice-line-name">{line.description} · {formatReplayAmount(line.nonrecoverable_tax_amount, invoice.currency)}</span>
                      <div className="nova-accounts-actions" style={{margin:0}}>
                        <button type="button" disabled={busy || Boolean(previewingTaxLineId)} onClick={() => previewInventoryTaxLine(line)}>
                          {previewingTaxLineId === line.id ? t.loading : t.replayRun}
                        </button>
                      </div>
                      {preview && <div style={{display:"grid",gap:5}}>
                        <small>{t.replayOnly}</small>
                        <span>{t.replayInventory}: <strong>{formatReplayAmount(preview.inventory_delta, preview.currency)}</strong></span>
                        <span>{t.replayCOGS}: <strong>{formatReplayAmount(preview.cogs_delta, preview.currency)}</strong></span>
                        {Number(preview.inventory_adjustment_expense_delta || 0) !== 0 && <span>{t.replayExpense}: {formatReplayAmount(preview.inventory_adjustment_expense_delta, preview.currency)}</span>}
                        {Number(preview.inventory_adjustment_income_delta || 0) !== 0 && <span>{t.replayIncome}: {formatReplayAmount(preview.inventory_adjustment_income_delta, preview.currency)}</span>}
                        <strong>{t.replayWarehouse}</strong>
                        {preview.warehouse_deltas?.map(row => <small key={row.warehouse_id}>{row.warehouse_id}: {formatReplayAmount(row.inventory_delta, preview.currency)} · {row.replayed_quantity} {line.unit}</small>)}
                      </div>}
                    </div>;
                  })}
            </section>
            <div className="nova-accounts-form">
              <label className="nova-accounts-field">{t.ledgerPeriod}<select value={ledgerPosting.period_id} onChange={e=>updateLedgerPosting("period_id",e.target.value)} required>
                <option value="">—</option>{ledgerPeriods.filter(p=>p.status==="open").map(p=><option key={p.id} value={p.id}>{p.name} ({p.start_date} — {p.end_date})</option>)}
              </select></label>
              <label className="nova-accounts-field">{t.payableAccount}<select value={ledgerPosting.payable_account_id} onChange={e=>updateLedgerPosting("payable_account_id",e.target.value)} required>
                <option value="">—</option>{ledgerAccounts.filter(a=>a.system_key==="accounts_payable" && a.is_active).map(a=><option key={a.id} value={a.id}>{a.code} · {a.name}</option>)}
              </select></label>
              {Number(invoice.tax_amount || 0) > 0 && !ledgerTaxCoded && <label className="nova-accounts-field">{t.taxAccount}<select value={ledgerPosting.tax_account_id} onChange={e=>updateLedgerPosting("tax_account_id",e.target.value)} required>
                <option value="">—</option>{ledgerAccounts.filter(a=>a.system_key==="vat_input" && a.is_active).map(a=><option key={a.id} value={a.id}>{a.code} · {a.name}</option>)}
              </select></label>}
              <label className="nova-accounts-field">{t.exchangeRate}<input type="number" min="0.00000001" step="0.00000001" value={ledgerPosting.exchange_rate} onChange={e=>updateLedgerPosting("exchange_rate",e.target.value)} required/></label>
            </div>
            {ledgerPosting.allocations.map((allocation,index)=><div className="nova-invoice-line" key={allocation.invoice_line_id || index}>
              <span className="nova-invoice-line-name">{allocation.description}</span>
              <label>{t.costAccount}<select value={allocation.account_id} onChange={e=>updateLedgerAllocation(index,"account_id",e.target.value)} required>
                <option value="">—</option>{debitAccounts.map(a=><option key={a.id} value={a.id}>{a.code} · {a.name}</option>)}
              </select></label>
              <label>{t.amount}<input type="number" min="0.0001" step="0.0001" value={allocation.amount} onChange={e=>updateLedgerAllocation(index,"amount",e.target.value)} required/></label>
            </div>)}
            <div className="nova-accounts-actions">
              <button type="button" onClick={()=>{setLedgerInvoiceId("");setLedgerTaxCoded(false);}}>{t.close || "Close"}</button>
              <button className="primary" type="submit" disabled={busy || !ledgerPosting.period_id || !ledgerPosting.payable_account_id || ledgerPosting.allocations.some(a=>!a.account_id) || (Number(invoice.tax_amount || 0)>0 && !ledgerTaxCoded && !ledgerPosting.tax_account_id)}>{t.preparePosting}</button>
            </div>
          </form>
        </div>;
      })()}
      {paymentLedgerContext && <div className="nova-invoice-lines">
        <strong>{t.paymentLedgerPost} · {paymentLedgerContext.invoice.invoice_number}</strong>
        <form onSubmit={submitPaymentLedger} style={{display:"grid",gap:10}}>
          <div className="nova-accounts-form">
            <label className="nova-accounts-field">{t.ledgerPeriod}<select value={paymentLedgerForm.period_id} onChange={e=>setPaymentLedgerForm(v=>({...v,period_id:e.target.value}))} required>
              <option value="">—</option>{ledgerPeriods.filter(p=>p.status==="open").map(p=><option key={p.id} value={p.id}>{p.name} ({p.start_date} — {p.end_date})</option>)}
            </select></label>
            <label className="nova-accounts-field">{t.payableAccount}<select value={paymentLedgerForm.payable_account_id} onChange={e=>setPaymentLedgerForm(v=>({...v,payable_account_id:e.target.value}))} required>
              <option value="">—</option>{ledgerAccounts.filter(a=>a.system_key==="accounts_payable" && a.is_active).map(a=><option key={a.id} value={a.id}>{a.code} · {a.name}</option>)}
            </select></label>
            <label className="nova-accounts-field">{t.paymentCashAccount}<select value={paymentLedgerForm.cash_account_id} onChange={e=>setPaymentLedgerForm(v=>({...v,cash_account_id:e.target.value,bank_account_id:""}))} required>
              <option value="">—</option>{ledgerAccounts.filter(a=>["cash","bank"].includes(a.system_key) && a.is_active).map(a=><option key={a.id} value={a.id}>{a.code} · {a.name}</option>)}
            </select></label>
            {ledgerAccounts.find(a=>a.id===paymentLedgerForm.cash_account_id)?.system_key === "bank" && <label className="nova-accounts-field">{language === "ar" ? "الحساب البنكي الفرعي" : language === "fr" ? "Compte bancaire" : "Bank subledger account"}
              <select value={paymentLedgerForm.bank_account_id || ""} onChange={e=>setPaymentLedgerForm(v=>({...v,bank_account_id:e.target.value}))}>
                <option value="">—</option>{bankAccounts.filter(account=>account.status==="active" && account.ledger_account_id===paymentLedgerForm.cash_account_id && account.currency===paymentLedgerContext.invoice.currency).map(account=><option key={account.id} value={account.id}>{account.display_name} · {account.account_code} · {account.currency}</option>)}
              </select>
            </label>}
            <label className="nova-accounts-field">{t.exchangeRate}<input type="number" min="0.00000001" step="0.00000001" value={paymentLedgerForm.exchange_rate} onChange={e=>setPaymentLedgerForm(v=>({...v,exchange_rate:e.target.value}))} required/></label>
          </div>
          <div className="nova-accounts-actions">
            <button type="button" onClick={()=>setPaymentLedgerContext(null)}>{t.close || "Close"}</button>
            <button className="primary" type="submit" disabled={busy || !paymentLedgerForm.period_id || !paymentLedgerForm.payable_account_id || !paymentLedgerForm.cash_account_id || (ledgerAccounts.find(a=>a.id===paymentLedgerForm.cash_account_id)?.system_key === "bank" && bankAccounts.filter(account=>account.status==="active" && account.ledger_account_id===paymentLedgerForm.cash_account_id && account.currency===paymentLedgerContext.invoice.currency).length !== 1 && !paymentLedgerForm.bank_account_id)}>{t.paymentLedgerPost}</button>
          </div>
        </form>
      </div>}
    </div>
  </section>;
}
