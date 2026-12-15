import { NOVA_COMMON_TRANSLATIONS, NOVA_MODULE_TITLES } from "./i18n/common.js";

import { useEffect, useMemo, useState } from "react";
import {
  Boxes,
  Warehouse,
  RefreshCw,
  Plus,
  AlertCircle,
  CheckCircle2,
  ArrowDownToLine,
  History,
  Package,
  ArrowLeftRight,
  ClipboardCheck,
  Eye,
  Pencil,
  X,
} from "lucide-react";

import {
  getInventoryBins,
  createInventoryBin,
  updateInventoryBin,
  getWarehouses,
  createWarehouse,
  getInventoryItems,
  createInventoryItem,
  updateInventoryItem,
  getInventoryBalances,
  getInventoryMovements,
  receivePurchaseOrder,
  getPurchaseOrderReceivedQuantities,
  getInventoryReceipts,
  getSupplierReturns,
  updateSupplierReturnStatus,
  getInventoryValuation,
  seedInventoryValuation,
  getInventoryCostTransactions,
  getInventoryReconciliation,
} from "./services/inventory";
import DocumentActionBar from "./DocumentActionBar";
import { loadSharedMaterialCatalog } from "./services/materialCatalog";
import { openDocumentWindow } from "./documentPrint";

import InventoryOperations from "./InventoryOperations";
import InventoryAdjustment from "./InventoryAdjustment";
import InventoryTracking from "./InventoryTracking";
import { getPurchaseOrders } from "./services/awards";
import { getManualPurchaseOrders } from "./services/manualPurchaseOrders";


const reconciliationWords = {
  ar: { tab: "مطابقة المخزون", title: "مطابقة المخزون مع الأستاذ العام", refresh: "تحديث التقرير", physical: "الكمية الفعلية", valued: "كمية التقييم", difference: "فرق الكمية", value: "قيمة التقييم", gl: "رصيد حساب المخزون", glDifference: "فرق التقييم والأستاذ", pending: "حركات دون تقييم", unposted: "قيود تكلفة غير مرحّلة", rows: "الأصناف والمستودعات", matched: "متطابق", reconcile: "يتطلب مراجعة", missing: "حساب المخزون غير مهيأ", note: "تقرير أرصدة حالية؛ لا يمثل تاريخاً محاسبياً سابقاً. لا تُنشئ قيد تسوية قبل مراجعة المستندات الأصلية." },
  fr: { tab: "Rapprochement du stock", title: "Rapprochement du stock et du grand livre", refresh: "Actualiser", physical: "Quantité physique", valued: "Quantité valorisée", difference: "Écart de quantité", value: "Valeur du stock", gl: "Solde du compte stock", glDifference: "Écart stock / grand livre", pending: "Mouvements non valorisés", unposted: "Écritures de coût non validées", rows: "Articles et entrepôts", matched: "Conforme", reconcile: "À vérifier", missing: "Compte de stock non configuré", note: "Rapport sur les soldes actuels, sans date historique. Ne passez aucune écriture d'ajustement avant vérification des pièces." },
  en: { tab: "Stock reconciliation", title: "Inventory to general ledger reconciliation", refresh: "Refresh report", physical: "Physical quantity", valued: "Valuation quantity", difference: "Quantity difference", value: "Valuation value", gl: "Inventory GL balance", glDifference: "Valuation / GL difference", pending: "Unvalued movements", unposted: "Unposted cost journals", rows: "Items and warehouses", matched: "Matched", reconcile: "Review required", missing: "Inventory GL account not configured", note: "Current-balance diagnostic, not a historical as-of report. Do not post an adjustment before reviewing source documents." },
};

const binWords = {"ar":{"tab":"المواقع الداخلية","title":"إدارة المواقع الداخلية","add":"إضافة موقع","warehouse":"المستودع","code":"رمز الموقع","name":"اسم الموقع","zone":"المنطقة","aisle":"الممر","rack":"الرف","shelf":"الطبقة","def":"الموقع الافتراضي","actions":"الإجراءات","setDefault":"تعيين كافتراضي","edit":"تعديل","deactivate":"تعطيل","update":"حفظ التعديلات","updated":"تم تحديث الموقع.","deactivated":"تم تعطيل الموقع.","save":"حفظ الموقع","success":"تم إنشاء الموقع بنجاح.","empty":"لا توجد مواقع داخلية."},"fr":{"tab":"Emplacements","title":"Gestion des emplacements","add":"Ajouter un emplacement","warehouse":"Entrepôt","code":"Code","name":"Nom","zone":"Zone","aisle":"Allée","rack":"Rack","shelf":"Étagère","def":"Emplacement par défaut","actions":"Actions","setDefault":"Définir par défaut","edit":"Modifier","deactivate":"Désactiver","update":"Enregistrer les modifications","updated":"Emplacement mis à jour.","deactivated":"Emplacement désactivé.","save":"Enregistrer","success":"Emplacement créé.","empty":"Aucun emplacement."},"en":{"tab":"Bins","title":"Bin / Location Management","add":"Add bin","warehouse":"Warehouse","code":"Bin code","name":"Bin name","zone":"Zone","aisle":"Aisle","rack":"Rack","shelf":"Shelf","def":"Default bin","actions":"Actions","setDefault":"Set as default","edit":"Edit","deactivate":"Deactivate","update":"Save changes","updated":"Bin updated.","deactivated":"Bin deactivated.","save":"Save bin","success":"Bin created successfully.","empty":"No active bins."}};

const movementTypeLabels = {
  ar: {
    opening_balance: "رصيد افتتاحي",
    receipt: "استلام",
    issue: "صرف",
    transfer_out: "تحويل صادر",
    transfer_in: "تحويل وارد",
    adjustment_in: "تسوية بالزيادة",
    adjustment_out: "تسوية بالنقص",
    stock_reservation: "حجز مخزون",
    stock_reservation_release: "تحرير حجز",
    stock_return: "مرتجع صرف",
  },
  fr: {
    opening_balance: "Stock initial",
    receipt: "Réception",
    issue: "Sortie",
    transfer_out: "Transfert sortant",
    transfer_in: "Transfert entrant",
    adjustment_in: "Ajustement positif",
    adjustment_out: "Ajustement négatif",
    stock_reservation: "Réservation",
    stock_reservation_release: "Libération de réservation",
    stock_return: "Retour de sortie",
  },
  en: {
    opening_balance: "Opening balance",
    receipt: "Receipt",
    issue: "Issue",
    transfer_out: "Transfer out",
    transfer_in: "Transfer in",
    adjustment_in: "Positive adjustment",
    adjustment_out: "Negative adjustment",
    stock_reservation: "Stock reservation",
    stock_reservation_release: "Reservation release",
    stock_return: "Stock return",
  },
};

function movementTypeName(type, language) {
  return movementTypeLabels[language]?.[type] || type;
}

const words = {
  ar: {
    title: "إدارة المخزون",
    subtitle: "المستودعات والأصناف والاستلام وحركة المخزون",
    overview: "الأرصدة",
    currency: "العملة", valuation: "تقييم المخزون", valuationTitle: "تقييم المخزون بالتكلفة المتوسطة المرجحة المتحركة",
    valuationMethod: "طريقة التقييم: المتوسط المرجح المتحرك", valuationSeed: "تحديد تكلفة المخزون الحالي",
    unitCost: "تكلفة الوحدة بالعملة الأساسية", totalCost: "القيمة الإجمالية", averageCost: "متوسط تكلفة الوحدة",
    valuationEmpty: "لا توجد أرصدة تقييم بعد. ابدأ بتسجيل استلام أو تهيئة تكلفة المخزون الموجود.",
    valuationSeedHelp: "استخدم هذا الإجراء مرة واحدة لكل صنف ومستودع لتهيئة تكلفة الكمية الموجودة قبل بدء الصرف.",
    valuationSeedSuccess: "تمت تهيئة تكلفة المخزون الحالي.",
    costHistory: "سجل تكاليف المخزون",
    viewCostHistory: "عرض سجل التكلفة",
    noCostHistory: "لا توجد حركات تكلفة لهذا الصنف والمستودع.",
    movementType: "نوع الحركة",
    accountingStatus: "حالة القيد",
    sourceCurrencyHistory: "عملة المصدر",
    exchangeRateHistory: "سعر الصرف المستخدم",
    unitCostHistory: "تكلفة الوحدة بالعملة الأساسية",
    totalCostHistory: "إجمالي التكلفة",
    quantityBefore: "الكمية قبل",
    quantityAfter: "الكمية بعد",
    previousPage: "السابق",
    nextPage: "التالي",
    warehouses: "المستودعات",
    items: "الأصناف",
    supplier: "المورد",
    movements: "حركة المخزون",
    receiving: "استلام المشتريات",
    receiptHistory: "سجل سندات الاستلام",
    noReceipts: "لا توجد سندات استلام مسجلة بعد.",
    operations: "الصرف والتحويل",
    adjustments: "الجرد والتسويات",
    addWarehouse: "إضافة مستودع",
    addItem: "إضافة صنف",
    importCatalog: "استيراد من دليل المواد",
    catalogImportDone: "تمت مزامنة أصناف دليل المواد مع المخزون.",
    editItem: "تعديل الصنف",
    updateItem: "حفظ التعديلات",
    successItemUpdated: "تم تحديث الصنف بنجاح.",
    actions: "الإجراءات",
    warehouseCode: "رمز المستودع",
    warehouseName: "اسم المستودع",
    location: "الموقع",
    description: "الوصف",
    sku: "رمز الصنف SKU",
    itemName: "اسم الصنف",
    specification: "المواصفات",
    category: "الفئة",
    unit: "الوحدة",
    trackingMode: "طريقة تتبع المخزون",
    trackingTitle: "تتبع الدُفعات والأرقام التسلسلية",
    trackingNone: "بدون تتبع",
    trackingLot: "تتبع الدُفعات",
    trackingSerial: "تتبع الرقم التسلسلي",
    minimum: "الحد الأدنى",
    warehouse: "المستودع",
    allWarehouses: "جميع المستودعات",
    allItems: "جميع الأصناف",
    quantity: "الكمية",
    available: "الرصيد الحالي",
    reserved: "الكمية المحجوزة",
    availableQuantity: "المتاح للصرف",
    suggestedReplenishment: "الكمية المقترحة لإعادة الطلب",
    below: "أقل من الحد الأدنى",
    normal: "طبيعي",
    noWarehouses: "لا توجد مستودعات. أضف مستودعاً أولاً.",
    noItems: "لا توجد أصناف مسجلة.",
    noBalances: "لا توجد أرصدة مخزون حالياً.",
    noMovements: "لا توجد حركات مسجلة.",
    refresh: "تحديث",
    save: "حفظ",
    cancel: "إلغاء",
    loading: "جارٍ تحميل البيانات...",
    saving: "جارٍ الحفظ...",
    successWarehouse: "تم إنشاء المستودع بنجاح.",
    successItem: "تم إنشاء الصنف بنجاح.",
    successReceipt: "تم تسجيل استلام المواد وتحديث المخزون.",
    error: "تعذر تنفيذ العملية.",
    required: "يرجى إكمال الحقول المطلوبة.",
    receipt: "تسجيل استلام",
    purchaseOrder: "أمر الشراء",
    selectOrder: "اختر أمر شراء صادر",
    receiptNumber: "رقم سند الاستلام",
    deliveryNote: "رقم إشعار تسليم المورد",
    notes: "ملاحظات",
    inventoryItem: "الصنف في المخزون",
    ordered: "الكمية المطلوبة",
    receivedPreviously: "المستلم سابقاً",
    remaining: "الكمية المتبقية",
    fullyReceived: "اكتمل الاستلام",
    receiveNow: "الكمية المسلّمة الآن",
    acceptedQuantity: "الكمية المقبولة للمخزون",
    rejectedQuantity: "الكمية المرفوضة",
    rejectionReason: "سبب رفض المواد",
    invalidAcceptedQuantity: "يجب أن تكون الكمية المقبولة بين صفر والكمية المسلّمة.",
    rejectionReasonRequired: "يرجى إدخال سبب واضح لرفض المواد (3 أحرف على الأقل).",
    supplierReturns: "مرتجعات الموردين الناتجة عن الفحص",
    noSupplierReturns: "لا توجد مواد مرفوضة بانتظار المورد.",
    deliveredQuantity: "المسلّم",
    accepted: "المقبول",
    rejected: "المرفوض",
    returnStatus: "حالة الإرجاع",
    awaitingSupplierCollection: "بانتظار استلام المورد",
    collected: "استلمها المورد",
    resolved: "تمت التسوية",
    markCollected: "تأكيد استلام المورد",
    resolveReturn: "تسوية المرتجع",
    resolutionPending: "لا يمكن إغلاق المرتجع قبل ربط مستند تسوية موثّق (إشعار دائن أو استلام بديل).",
    resolutionReference: "رقم إشعار الاستبدال أو الإشعار الدائن",
    resolutionNote: "تفاصيل التسوية",
    returnUpdated: "تم تحديث حالة مرتجع المورد.",
    submitReceipt: "تأكيد الاستلام",
    noOrders: "لا توجد أوامر شراء صادرة.",
    chooseWarehouse: "اختر المستودع",
    movementQuantity: "الكمية",
    movementDate: "التاريخ",
    stockStatus: "حالة المخزون",
    totalItems: "عدد الأصناف",
    totalWarehouses: "عدد المستودعات",
    receiptHelp: "أدخل الكمية المسلّمة والكمية المقبولة. المرفوض لا يدخل المخزون أو تكلفة الشراء، ويُسجل كمرتجع للمورد. لا يمكن تجاوز المتبقي المقبول في أمر الشراء.",
    invalidExchangeRate: "أدخل سعر صرف موجباً بحد أقصى 8 منازل عشرية.",
    lotAllocationFormat: "أدخل كل دفعة بهذا التنسيق: الرقم | الكمية | تاريخ التصنيع | تاريخ الانتهاء، واستخدم YYYY-MM-DD للتواريخ.",
    lotAllocationRequired: "يجب إدخال تخصيص دفعات لكل صنف يتطلب تتبع الدُفعات.",
    lotAllocationSum: "يجب أن يساوي مجموع كميات الدُفعات الكمية المستلمة تماماً، بدقة 4 منازل عشرية.",
    serialNumbersRequired: "يجب إدخال رقم تسلسلي لكل وحدة مستلمة.",
    serialCountMismatch: "عدد الأرقام التسلسلية يجب أن يساوي الكمية المستلمة الصحيحة.",
    serialDuplicate: "الأرقام التسلسلية يجب أن تكون فريدة وألا يتجاوز كل رقم 120 حرفاً.",
    exchangeRate: "سعر الصرف إلى عملة الشركة الأساسية", exchangeRateHelp: "أدخل عدد وحدات عملة الشركة مقابل وحدة واحدة من عملة أمر الشراء.",
    selectItem: "اختر الصنف",
    selectWarehouse: "اختر مستودعاً",
    preview: "معاينة",
    details: "التفاصيل",
    close: "إغلاق",
    record: "السجل",
    status: "الحالة",
    resultCount: "عدد السجلات",
    itemDetails: "تفاصيل الصنف",
    warehouseDetails: "تفاصيل المستودع",
    balanceDetails: "تفاصيل الرصيد",
    movementDetails: "تفاصيل الحركة",
    reference: "المرجع",
    date: "التاريخ",
    unknown: "غير محدد",
  },

  fr: {
    title: "Gestion des stocks",
    subtitle: "Entrepôts, articles, réceptions et mouvements",
    overview: "Stocks",
    currency: "Devise", valuation: "Valorisation", valuationTitle: "Valorisation au coût moyen pondéré mobile",
    valuationMethod: "Méthode : coût moyen pondéré mobile", valuationSeed: "Initialiser le coût du stock existant",
    unitCost: "Coût unitaire en devise de base", totalCost: "Valeur totale", averageCost: "Coût unitaire moyen",
    valuationEmpty: "Aucune valorisation. Enregistrez une réception ou initialisez le coût du stock existant.",
    valuationSeedHelp: "À utiliser une seule fois par article et entrepôt pour valoriser le stock existant avant toute sortie.",
    valuationSeedSuccess: "La valorisation du stock existant a été initialisée.",
    costHistory: "Historique des coûts de stock",
    viewCostHistory: "Afficher l’historique des coûts",
    noCostHistory: "Aucun mouvement de coût pour cet article et cet entrepôt.",
    movementType: "Type de mouvement",
    accountingStatus: "Statut comptable",
    sourceCurrencyHistory: "Devise source",
    exchangeRateHistory: "Taux de change appliqué",
    unitCostHistory: "Coût unitaire en devise de base",
    totalCostHistory: "Coût total",
    quantityBefore: "Quantité avant",
    quantityAfter: "Quantité après",
    previousPage: "Précédent",
    nextPage: "Suivant",
    warehouses: "Entrepôts",
    items: "Articles",
    supplier: "Fournisseur",
    movements: "Mouvements",
    receiving: "Réception",
    receiptHistory: "Historique des réceptions",
    noReceipts: "Aucun bon de réception enregistré.",
    operations: "Sorties et transferts",
    adjustments: "Inventaire et ajustements",
    addWarehouse: "Ajouter un entrepôt",
    addItem: "Ajouter un article",
    importCatalog: "Importer depuis le catalogue",
    catalogImportDone: "Les articles du catalogue ont été synchronisés avec le stock.",
    editItem: "Modifier l’article",
    updateItem: "Enregistrer les modifications",
    successItemUpdated: "Article mis à jour.",
    actions: "Actions",
    warehouseCode: "Code entrepôt",
    warehouseName: "Nom de l'entrepôt",
    location: "Emplacement",
    description: "Description",
    sku: "Code SKU",
    itemName: "Nom de l'article",
    specification: "Spécification",
    category: "Catégorie",
    unit: "Unité",
    trackingMode: "Mode de traçabilité",
    trackingTitle: "Traçabilité des lots et numéros de série",
    trackingNone: "Sans suivi",
    trackingLot: "Suivi par lot",
    trackingSerial: "Suivi par numéro de série",
    minimum: "Stock minimum",
    warehouse: "Entrepôt",
    allWarehouses: "Tous les entrepôts",
    allItems: "Tous les articles",
    quantity: "Quantité",
    available: "Stock actuel",
    reserved: "Quantité réservée",
    availableQuantity: "Disponible",
    suggestedReplenishment: "Quantité suggérée à réapprovisionner",
    below: "Sous le minimum",
    normal: "Normal",
    noWarehouses: "Aucun entrepôt. Ajoutez-en un d'abord.",
    noItems: "Aucun article enregistré.",
    noBalances: "Aucun stock disponible.",
    noMovements: "Aucun mouvement enregistré.",
    refresh: "Actualiser",
    save: "Enregistrer",
    cancel: "Annuler",
    loading: "Chargement...",
    saving: "Enregistrement...",
    successWarehouse: "Entrepôt créé.",
    successItem: "Article créé.",
    successReceipt: "Réception enregistrée et stock mis à jour.",
    error: "Impossible d'effectuer l'opération.",
    required: "Veuillez remplir les champs obligatoires.",
    receipt: "Enregistrer une réception",
    purchaseOrder: "Bon de commande",
    selectOrder: "Choisir un bon émis",
    receiptNumber: "Numéro de réception",
    deliveryNote: "Bon de livraison fournisseur",
    notes: "Notes",
    inventoryItem: "Article en stock",
    ordered: "Quantité commandée",
    receivedPreviously: "Déjà reçue",
    remaining: "Quantité restante",
    fullyReceived: "Réception complète",
    receiveNow: "Quantité livrée",
    acceptedQuantity: "Quantité acceptée en stock",
    rejectedQuantity: "Quantité rejetée",
    rejectionReason: "Motif du rejet",
    invalidAcceptedQuantity: "La quantité acceptée doit être comprise entre zéro et la quantité livrée.",
    rejectionReasonRequired: "Indiquez un motif de rejet d’au moins 3 caractères.",
    supplierReturns: "Retours fournisseur issus du contrôle",
    noSupplierReturns: "Aucun article rejeté en attente du fournisseur.",
    deliveredQuantity: "Livrée",
    accepted: "Acceptée",
    rejected: "Rejetée",
    returnStatus: "État du retour",
    awaitingSupplierCollection: "En attente de collecte fournisseur",
    collected: "Collecté par le fournisseur",
    resolved: "Résolu",
    markCollected: "Confirmer la collecte",
    resolveReturn: "Clôturer le retour",
    resolutionPending: "Le retour ne peut être clôturé avant le rattachement d’un document de règlement vérifié (avoir fournisseur ou réception de remplacement).",
    resolutionReference: "Référence du remplacement ou de l’avoir fournisseur",
    resolutionNote: "Détails du règlement",
    returnUpdated: "Statut du retour fournisseur mis à jour.",
    submitReceipt: "Confirmer la réception",
    noOrders: "Aucun bon de commande émis.",
    chooseWarehouse: "Choisir un entrepôt",
    movementQuantity: "Quantité",
    movementDate: "Date",
    stockStatus: "État du stock",
    totalItems: "Articles",
    totalWarehouses: "Entrepôts",
    receiptHelp: "Saisissez les quantités livrées et acceptées. Les quantités rejetées n’entrent ni en stock ni dans le coût d’achat et sont suivies comme retours fournisseur.",
    invalidExchangeRate: "Saisissez un taux positif avec 8 décimales au maximum.",
    lotAllocationFormat: "Saisissez chaque lot au format : numéro | quantité | fabrication | expiration, dates au format AAAA-MM-JJ.",
    lotAllocationRequired: "Chaque article suivi par lot nécessite des allocations de lots.",
    lotAllocationSum: "La somme des quantités des lots doit être exactement égale à la quantité reçue, avec 4 décimales au maximum.",
    serialNumbersRequired: "Saisissez un numéro de série pour chaque unité reçue.",
    serialCountMismatch: "Le nombre de numéros de série doit égaler la quantité entière reçue.",
    serialDuplicate: "Les numéros de série doivent être uniques et ne pas dépasser 120 caractères chacun.",
    exchangeRate: "Taux vers la devise de base", exchangeRateHelp: "Nombre d’unités de la devise de base pour une unité de la devise du bon de commande.",
    selectItem: "Choisir un article",
    selectWarehouse: "Choisir un entrepôt",
    preview: "Aperçu",
    details: "Détails",
    close: "Fermer",
    record: "Enregistrement",
    status: "Statut",
    resultCount: "Nombre d'enregistrements",
    itemDetails: "Détails de l'article",
    warehouseDetails: "Détails de l'entrepôt",
    balanceDetails: "Détails du stock",
    movementDetails: "Détails du mouvement",
    reference: "Référence",
    date: "Date",
    unknown: "Non défini",
  },

  en: {
    title: "Inventory management",
    subtitle: "Warehouses, items, receipts and stock movements",
    overview: "Balances",
    currency: "Currency", valuation: "Valuation", valuationTitle: "Moving weighted-average inventory valuation",
    valuationMethod: "Method: moving weighted average", valuationSeed: "Initialize existing stock cost",
    unitCost: "Unit cost in company base currency", totalCost: "Total value", averageCost: "Average unit cost",
    valuationEmpty: "No valuation balances yet. Record a receipt or initialize the cost of existing stock.",
    valuationSeedHelp: "Use once per item and warehouse to initialize the cost of existing on-hand stock before issuing it.",
    valuationSeedSuccess: "Existing inventory valuation initialized.",
    costHistory: "Inventory cost history",
    viewCostHistory: "View cost history",
    noCostHistory: "No cost movements for this item and warehouse.",
    movementType: "Movement type",
    accountingStatus: "Accounting status",
    sourceCurrencyHistory: "Source currency",
    exchangeRateHistory: "Applied exchange rate",
    unitCostHistory: "Unit cost in base currency",
    totalCostHistory: "Total cost",
    quantityBefore: "Quantity before",
    quantityAfter: "Quantity after",
    previousPage: "Previous",
    nextPage: "Next",
    warehouses: "Warehouses",
    items: "Items",
    supplier: "Supplier",
    movements: "Movements",
    receiving: "Receiving",
    receiptHistory: "Goods receipt history",
    noReceipts: "No goods receipts have been recorded yet.",
    operations: "Issues and transfers",
    adjustments: "Stock count and adjustments",
    addWarehouse: "Add warehouse",
    addItem: "Add item",
    importCatalog: "Import from material catalog",
    catalogImportDone: "Material catalog items have been synchronized with inventory.",
    editItem: "Edit item",
    updateItem: "Save changes",
    successItemUpdated: "Inventory item updated successfully.",
    actions: "Actions",
    warehouseCode: "Warehouse code",
    warehouseName: "Warehouse name",
    location: "Location",
    description: "Description",
    sku: "Item SKU",
    itemName: "Item name",
    specification: "Specification",
    category: "Category",
    unit: "Unit",
    trackingMode: "Inventory tracking",
    trackingTitle: "Lot and serial traceability",
    trackingNone: "No tracking",
    trackingLot: "Lot / batch tracking",
    trackingSerial: "Serial number tracking",
    minimum: "Minimum stock",
    warehouse: "Warehouse",
    allWarehouses: "All warehouses",
    allItems: "All items",
    quantity: "Quantity",
    available: "On-hand quantity",
    reserved: "Reserved quantity",
    availableQuantity: "Available quantity",
    below: "Below minimum",
    normal: "Normal",
    noWarehouses: "No warehouses. Create one first.",
    noItems: "No inventory items registered.",
    noBalances: "No stock balances available.",
    noMovements: "No movements recorded.",
    refresh: "Refresh",
    save: "Save",
    cancel: "Cancel",
    loading: "Loading data...",
    saving: "Saving...",
    successWarehouse: "Warehouse created successfully.",
    successItem: "Inventory item created successfully.",
    successReceipt: "Receipt posted and stock updated.",
    error: "The operation could not be completed.",
    required: "Please complete the required fields.",
    receipt: "Record receipt",
    purchaseOrder: "Purchase order",
    selectOrder: "Select an issued purchase order",
    receiptNumber: "Receipt number",
    deliveryNote: "Supplier delivery note",
    notes: "Notes",
    inventoryItem: "Inventory item",
    ordered: "Ordered quantity",
    receivedPreviously: "Previously received",
    remaining: "Remaining quantity",
    fullyReceived: "Fully received",
    receiveNow: "Quantity delivered now",
    acceptedQuantity: "Quantity accepted into stock",
    rejectedQuantity: "Rejected quantity",
    rejectionReason: "Rejection reason",
    invalidAcceptedQuantity: "Accepted quantity must be between zero and the delivered quantity.",
    rejectionReasonRequired: "Enter a clear rejection reason of at least 3 characters.",
    supplierReturns: "Supplier returns from receiving inspection",
    noSupplierReturns: "No rejected goods are awaiting supplier collection.",
    deliveredQuantity: "Delivered",
    accepted: "Accepted",
    rejected: "Rejected",
    returnStatus: "Return status",
    awaitingSupplierCollection: "Awaiting supplier collection",
    collected: "Collected by supplier",
    resolved: "Resolved",
    markCollected: "Mark collected",
    resolveReturn: "Resolve return",
    resolutionPending: "This return cannot be closed until a verified settlement document (supplier credit note or replacement receipt) is linked.",
    resolutionReference: "Replacement receipt or supplier credit reference",
    resolutionNote: "Resolution details",
    returnUpdated: "Supplier return status updated.",
    submitReceipt: "Confirm the receipt",
    noOrders: "No issued purchase orders.",
    chooseWarehouse: "Choose warehouse",
    movementQuantity: "Quantity",
    movementDate: "Date",
    stockStatus: "Stock status",
    totalItems: "Items",
    totalWarehouses: "Warehouses",
    receiptHelp: "Enter delivered and accepted quantities. Rejected goods never enter stock or purchase cost and are tracked as supplier returns. Accepted quantities cannot exceed the remaining PO quantity.",
    invalidExchangeRate: "Enter a positive exchange rate with no more than 8 decimal places.",
    lotAllocationFormat: "Enter each lot as: number | quantity | manufacture date | expiry date, using YYYY-MM-DD dates.",
    lotAllocationRequired: "Lot allocations are required for every lot-tracked item.",
    lotAllocationSum: "Lot allocation quantities must exactly equal the received quantity, to 4 decimal places.",
    serialNumbersRequired: "Enter one serial number for each received unit.",
    serialCountMismatch: "The serial-number count must equal the whole-number received quantity.",
    serialDuplicate: "Serial numbers must be unique and no longer than 120 characters each.",
    exchangeRate: "Rate to company base currency", exchangeRateHelp: "Enter base-currency units for one unit of the purchase-order currency.",
    selectItem: "Select item",
    selectWarehouse: "Choose warehouse",
    preview: "Preview",
    details: "Details",
    close: "Close",
    record: "Record",
    status: "Status",
    resultCount: "Records",
    itemDetails: "Item details",
    warehouseDetails: "Warehouse details",
    balanceDetails: "Balance details",
    movementDetails: "Movement details",
    reference: "Reference",
    date: "Date",
    unknown: "Not specified",
  },
};

const emptyWarehouse = {
  warehouse_code: "",
  name: "",
  location: "",
  description: "",
};

const emptyItem = {
  sku: "",
  name: "",
  description: "",
  specification: "",
  category: "",
  unit: "",
  minimum_stock: "0",
  tracking_mode: "none",
};

const css = `
.nova-inventory {
  color: var(--text-primary, inherit);
  font-size: 12px;
  line-height: 1.5;
}
.nova-inventory * { box-sizing: border-box; }
.nova-inventory .inv-panel {
  border: 1px solid var(--border-color, rgba(130,130,150,.2));
  background: var(--card-bg, rgba(120,120,140,.04));
  border-radius: 12px;
  padding: 14px;
  margin-bottom: 12px;
}
.nova-inventory .inv-head {
  display:flex;
  align-items:center;
  justify-content:space-between;
  gap:10px;
  flex-wrap:wrap;
  margin-bottom:12px;
}
.nova-inventory h2 {
  font-size:15px;
  font-weight:700;
  margin:0 0 4px;
}
.nova-inventory p {
  line-height:1.55;
  opacity:.75;
  margin:0;
  font-size:12px;
}
.nova-inventory .inv-tabs {
  display:flex;
  flex-wrap:wrap;
  gap:6px;
  padding:6px;
  border:1px solid var(--border-color, rgba(130,130,150,.2));
  border-radius:11px;
  margin:12px 0;
  background:var(--card-bg, rgba(120,120,140,.04));
}
.nova-inventory button,
.nova-inventory input,
.nova-inventory select,
.nova-inventory textarea { font:inherit; }
.nova-inventory .inv-tab,
.nova-inventory .inv-btn {
  display:inline-flex;
  align-items:center;
  justify-content:center;
  gap:6px;
  border:1px solid var(--border-color, rgba(130,130,150,.25));
  border-radius:8px;
  padding:7px 10px;
  cursor:pointer;
  background:var(--card-bg, rgba(120,120,140,.08));
  color:inherit;
  font-size:11px;
  font-weight:600;
  white-space:nowrap;
}
.nova-inventory .inv-tab.active,
.nova-inventory .inv-primary {
  background:#6752d5;
  color:white;
  border-color:#6752d5;
}
.nova-inventory button:disabled {
  opacity:.55;
  cursor:not-allowed;
}
.nova-inventory .inv-form {
  display:grid;
  grid-template-columns:repeat(2,minmax(0,1fr));
  gap:10px;
}
.nova-inventory .inv-field {
  display:flex;
  flex-direction:column;
  gap:5px;
  min-width:0;
}
.nova-inventory .inv-field.full { grid-column:1/-1; }
.nova-inventory label {
  font-size:11px;
  font-weight:700;
}
.nova-inventory input,
.nova-inventory select,
.nova-inventory textarea {
  width:100%;
  min-height:34px;
  padding:7px 9px;
  border:1px solid var(--border-color, rgba(130,130,150,.3));
  border-radius:7px;
  background:var(--input-bg, transparent);
  color:inherit;
  font-size:11px;
}
.nova-inventory textarea {
  min-height:65px;
  resize:vertical;
}
.nova-inventory .inv-actions {
  display:flex;
  gap:7px;
  flex-wrap:wrap;
  margin-top:12px;
}
.nova-inventory .inv-table-wrap { overflow-x:auto; }
.nova-inventory table {
  width:100%;
  border-collapse:collapse;
  min-width:540px;
}
.nova-inventory th,
.nova-inventory td {
  padding:8px 9px;
  text-align:start;
  border-bottom:1px solid var(--border-color, rgba(130,130,150,.15));
  font-size:11px;
  vertical-align:middle;
}
.nova-inventory th {
  opacity:.7;
  font-weight:700;
  white-space:nowrap;
}
.nova-inventory td { max-width:230px; }
.nova-inventory .inv-stats {
  display:grid;
  grid-template-columns:repeat(3,minmax(0,1fr));
  gap:9px;
  margin-bottom:12px;
}
.nova-inventory .inv-stat {
  padding:12px;
  border:1px solid var(--border-color, rgba(130,130,150,.2));
  border-radius:10px;
  background:var(--card-bg, rgba(120,120,140,.05));
  font-size:11px;
}
.nova-inventory .inv-stat strong {
  display:block;
  font-size:19px;
  margin-top:5px;
}
.nova-inventory .inv-muted {
  opacity:.65;
  font-size:10px;
}
.nova-inventory .inv-alert {
  display:flex;
  align-items:center;
  gap:7px;
  padding:9px 11px;
  border-radius:8px;
  margin:9px 0;
  background:rgba(220,65,65,.1);
  color:#df7373;
  font-size:11px;
}
.nova-inventory .inv-success {
  background:rgba(35,165,110,.1);
  color:#32ad7b;
}
.nova-inventory .inv-low {
  color:#e19a38;
  font-weight:700;
}
.nova-inventory .inv-ok {
  color:#2cad83;
  font-weight:700;
}
.nova-inventory .inv-empty {
  text-align:center;
  padding:22px 10px;
  opacity:.7;
  font-size:12px;
}
.nova-inventory .inv-line {
  border:1px solid var(--border-color, rgba(130,130,150,.2));
  border-radius:9px;
  padding:11px;
  margin:10px 0;
}
.nova-inventory .inv-line > strong {
  display:block;
  font-size:12px;
  margin-bottom:5px;
}
.nova-inventory .inv-preview-btn {
  padding:5px 8px;
  min-height:27px;
}
.nova-inventory .inv-modal-backdrop {
  position:fixed;
  inset:0;
  z-index:9999;
  background:rgba(10,12,20,.68);
  display:flex;
  align-items:center;
  justify-content:center;
  padding:16px;
}
.nova-inventory .inv-modal {
  width:min(680px,100%);
  max-height:88vh;
  overflow:auto;
  background:var(--card-bg, #171923);
  color:var(--text-primary, inherit);
  border:1px solid var(--border-color, rgba(140,140,160,.25));
  border-radius:13px;
  box-shadow:0 18px 60px rgba(0,0,0,.3);
}
.nova-inventory .inv-modal-head {
  position:sticky;
  top:0;
  z-index:1;
  display:flex;
  align-items:center;
  justify-content:space-between;
  gap:12px;
  padding:13px 15px;
  border-bottom:1px solid var(--border-color, rgba(140,140,160,.2));
  background:var(--card-bg, #171923);
}
.nova-inventory .inv-modal-head h3 {
  margin:0;
  font-size:14px;
}
.nova-inventory .inv-modal-close {
  width:29px;
  height:29px;
  display:inline-flex;
  align-items:center;
  justify-content:center;
  border:1px solid var(--border-color, rgba(140,140,160,.25));
  border-radius:7px;
  background:transparent;
  color:inherit;
  cursor:pointer;
}
.nova-inventory .inv-modal-body { padding:14px; }
.nova-inventory .inv-preview-grid {
  display:grid;
  grid-template-columns:repeat(2,minmax(0,1fr));
  gap:9px;
}
.nova-inventory .inv-preview-field {
  min-width:0;
  padding:10px;
  border:1px solid var(--border-color, rgba(140,140,160,.16));
  border-radius:8px;
  background:rgba(130,130,150,.035);
}
.nova-inventory .inv-preview-field.full { grid-column:1/-1; }
.nova-inventory .inv-preview-label {
  display:block;
  margin-bottom:4px;
  font-size:10px;
  opacity:.65;
}
.nova-inventory .inv-preview-value {
  display:block;
  font-size:12px;
  font-weight:600;
  overflow-wrap:anywhere;
  white-space:pre-wrap;
}
.nova-inventory .inv-modal-footer {
  display:flex;
  justify-content:flex-end;
  padding:0 14px 14px;
}
@media(max-width:700px) {
  .nova-inventory .inv-form,
  .nova-inventory .inv-stats,
  .nova-inventory .inv-preview-grid {
    grid-template-columns:1fr;
  }
  .nova-inventory .inv-panel { padding:11px; }
  .nova-inventory .inv-tab { flex:1 1 42%; }
  .nova-inventory .inv-preview-field.full { grid-column:auto; }
}
`;

function displayValue(value) {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (Array.isArray(value)) {
    return value.map((entry) => displayValue(entry)).join(", ");
  }
  if (typeof value === "object") {
    return Object.entries(value)
      .filter(([, entry]) => entry !== null && entry !== undefined && entry !== "")
      .map(([key, entry]) => {
        const readableKey = key
          .replace(/([A-Z])/g, " $1")
          .replace(/[_-]+/g, " ")
          .trim();
        return readableKey + ": " + displayValue(entry);
      })
      .join(" · ") || "—";
  }
  return String(value);
}

export default function InventoryWorkspace({ company, language = "ar", currentUserRole }) {
  const bt = binWords[language] || binWords.en;
  const t = { ...words.en, ...(NOVA_COMMON_TRANSLATIONS[language] || {}), ...(words[language] || {}) };
  const rtl = ["ar", "fa", "ur", "ps", "he"].includes(language);

  const [section, setSection] = useState("overview");
  const [warehouses, setWarehouses] = useState([]);
  const [bins, setBins] = useState([]);
  const [binForm, setBinForm] = useState({ warehouse_id: "", bin_code: "", name: "", zone: "", aisle: "", rack: "", shelf: "", is_default: false });
  const [showBinForm, setShowBinForm] = useState(false);
  const [editingBinId, setEditingBinId] = useState("");
  const [items, setItems] = useState([]);
  const [balances, setBalances] = useState([]);
  const [movements, setMovements] = useState([]);
  const [receipts, setReceipts] = useState([]);
  const [supplierReturns, setSupplierReturns] = useState([]);
  const [returnSavingId, setReturnSavingId] = useState("");
  const [valuationBalances, setValuationBalances] = useState([]);
  const [valuationLoading, setValuationLoading] = useState(false);
  const [inventoryReconciliation, setInventoryReconciliation] = useState(null);
  const [reconciliationLoading, setReconciliationLoading] = useState(false);
  const [costHistory, setCostHistory] = useState([]);
  const [costHistorySelection, setCostHistorySelection] = useState(null);
  const [costHistoryOffset, setCostHistoryOffset] = useState(0);
  const [costHistoryLoading, setCostHistoryLoading] = useState(false);
  const [valuationSeedForm, setValuationSeedForm] = useState({ warehouse_id: "", item_id: "", unit_cost: "", reference: "" });
  const [selectedReceiptId, setSelectedReceiptId] = useState("");
  const [orders, setOrders] = useState([]);
  const [warehouseFilter, setWarehouseFilter] = useState("");
  const [movementItemFilter, setMovementItemFilter] = useState("");
  const [selectedOrder, setSelectedOrder] = useState("");
  const [receiptWarehouse, setReceiptWarehouse] = useState("");
  const [receiptNumber, setReceiptNumber] = useState("");
  const [deliveryNote, setDeliveryNote] = useState("");
  const [receiptNotes, setReceiptNotes] = useState("");
  const [receiptExchangeRate, setReceiptExchangeRate] = useState("");
  const [receiptLines, setReceiptLines] = useState({});
  const [receiptProgress, setReceiptProgress] = useState({});
  const [receiptProgressLoading, setReceiptProgressLoading] = useState(false);
  const [warehouseForm, setWarehouseForm] = useState(emptyWarehouse);
  const [itemForm, setItemForm] = useState(emptyItem);
  const [editingItemId, setEditingItemId] = useState("");
  const [showWarehouseForm, setShowWarehouseForm] = useState(false);
  const [showItemForm, setShowItemForm] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [importingCatalog, setImportingCatalog] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [previewRecord, setPreviewRecord] = useState(null);

  const issuedOrders = useMemo(
    () => orders.filter((order) => order.status === "issued"),
    [orders]
  );

  const selectedReceipt = receipts.find((receipt) => String(receipt.id) === String(selectedReceiptId));

  async function loadInventoryReconciliation() {
    setReconciliationLoading(true);
    setError("");
    try {
      const result = await getInventoryReconciliation(company.id);
      setInventoryReconciliation(result);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setReconciliationLoading(false);
    }
  }

  async function loadCostHistory(row, offset = 0) {
    setCostHistoryLoading(true);
    setError("");
    try {
      const result = await getInventoryCostTransactions(company.id, row.item_id, row.warehouse_id, { limit: 100, offset });
      setCostHistory(Array.isArray(result) ? result : []);
      setCostHistorySelection({ item_id: row.item_id, warehouse_id: row.warehouse_id });
      setCostHistoryOffset(offset);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setCostHistoryLoading(false);
    }
  }

  const currentOrder = issuedOrders.find(
    (order) => String(order.id) === String(selectedOrder)
  );

  async function loadData() {
    setLoading(true);
    setError("");

    try {
      const [
        warehouseData,
        binData,
        itemData,
        balanceData,
        movementData,
        orderData,
        manualOrderData,
        receiptData,
        supplierReturnData,
      ] = await Promise.all([
        getWarehouses(company.id),
        getInventoryBins(company.id),
        getInventoryItems(company.id),
        getInventoryBalances(company.id, warehouseFilter),
        getInventoryMovements(company.id, warehouseFilter, movementItemFilter),
        getPurchaseOrders(company.id),
        getManualPurchaseOrders(company.id),
        getInventoryReceipts(company.id),
        getSupplierReturns(company.id),
      ]);

      setWarehouses(Array.isArray(warehouseData) ? warehouseData : []);
      setBins(Array.isArray(binData) ? binData : []);
      setItems(Array.isArray(itemData) ? itemData : []);
      setBalances(Array.isArray(balanceData) ? balanceData : []);
      setMovements(Array.isArray(movementData) ? movementData : []);
      setReceipts(Array.isArray(receiptData) ? receiptData : []);
      setSupplierReturns(Array.isArray(supplierReturnData) ? supplierReturnData : []);
      const rfqOrders = (Array.isArray(orderData) ? orderData : []).map(
        (order) => ({ ...order, source: "rfq" })
      );
      const manualOrders = (Array.isArray(manualOrderData) ? manualOrderData : []).map(
        (order) => ({ ...order, source: "manual" })
      );
      setOrders([...rfqOrders, ...manualOrders]);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadData();
  }, [company.id, warehouseFilter, movementItemFilter]);

  useEffect(() => {
    if (section !== "valuation") return;
    let active = true;
    setValuationLoading(true);
    getInventoryValuation(company.id)
      .then((result) => { if (active) setValuationBalances(Array.isArray(result?.balances) ? result.balances : []); })
      .catch((err) => { if (active) setError(err.message || t.error); })
      .finally(() => { if (active) setValuationLoading(false); });
    return () => { active = false; };
  }, [section, company.id]);

  useEffect(() => {
    if (!receiptWarehouse && warehouses.length) {
      setReceiptWarehouse(String(warehouses[0].id));
    }
  }, [warehouses, receiptWarehouse]);

  useEffect(() => {
    if (!selectedOrder && issuedOrders.length) {
      setSelectedOrder(String(issuedOrders[0].id));
    }
  }, [issuedOrders, selectedOrder]);

  useEffect(() => {
    if (!currentOrder) {
      setReceiptLines({});
      return;
    }

    const next = {};

    (currentOrder.items || []).forEach((line) => {
      // Only preselect by the stable material code. Similar descriptions
      // are not proof that two purchasing and stock records are identical.
      const materialCode = String(line.item_no || "").trim().toLocaleLowerCase();
      const match = materialCode
        ? items.find((item) =>
            String(item.sku || "").trim().toLocaleLowerCase() === materialCode
          )
        : null;

      next[line.id] = {
        purchase_order_item_id: line.id,
        item_id: match?.id || "",
        quantity: "",
        accepted_quantity: "",
        rejection_reason: "",
        bin_id: "",
        notes: "",
      };
    });

    setReceiptLines(next);
  }, [selectedOrder, items, orders]);

  async function loadReceiptProgress(orderId = selectedOrder) {
    if (!orderId) {
      setReceiptProgress({});
      return;
    }

    setReceiptProgressLoading(true);

    try {
      const result = await getPurchaseOrderReceivedQuantities(
        company.id,
        orderId,
        currentOrder?.source || "rfq"
      );

      const next = {};

      (result?.lines || []).forEach((line) => {
        next[String(line.purchase_order_item_id)] = {
          ordered_quantity: Number(line.ordered_quantity || 0),
          received_quantity: Number(line.received_quantity || 0),
          remaining_quantity: Number(line.remaining_quantity || 0),
        };
      });

      setReceiptProgress(next);
    } catch (err) {
      setError(err.message || t.error);
      setReceiptProgress({});
    } finally {
      setReceiptProgressLoading(false);
    }
  }

  useEffect(() => {
    setReceiptProgress({});
    if (selectedOrder) loadReceiptProgress(selectedOrder);
  }, [company.id, selectedOrder]);

  async function handleCreateWarehouse(event) {
    event.preventDefault();
    setError("");
    setNotice("");

    if (
      !warehouseForm.warehouse_code.trim() ||
      warehouseForm.name.trim().length < 2
    ) {
      setError(t.required);
      return;
    }

    setSaving(true);

    try {
      await createWarehouse(company.id, {
        ...warehouseForm,
        warehouse_code: warehouseForm.warehouse_code.trim(),
        name: warehouseForm.name.trim(),
      });

      setWarehouseForm(emptyWarehouse);
      setShowWarehouseForm(false);
      setNotice(t.successWarehouse);
      await loadData();
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setSaving(false);
    }
  }

  async function handleCreateBin(event) {
    event.preventDefault();
    setError("");
    setNotice("");
    if (!binForm.warehouse_id || !binForm.bin_code.trim() || !binForm.name.trim()) {
      setError(t.required);
      return;
    }
    setSaving(true);
    try {
      if (editingBinId) {
        await updateInventoryBin(company.id, editingBinId, {
          name: binForm.name.trim(),
          zone: binForm.zone || null,
          aisle: binForm.aisle || null,
          rack: binForm.rack || null,
          shelf: binForm.shelf || null,
          is_active: true,
          is_default: Boolean(binForm.is_default),
        });
        setNotice(bt.updated);
      } else {
        await createInventoryBin(company.id, {
          ...binForm,
          bin_code: binForm.bin_code.trim(),
          name: binForm.name.trim(),
        });
        setNotice(bt.success);
      }
      setEditingBinId("");
      setBinForm({ warehouse_id: binForm.warehouse_id, bin_code: "", name: "", zone: "", aisle: "", rack: "", shelf: "", is_default: false });
      setShowBinForm(false);
      await loadData();
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setSaving(false);
    }
  }

  function openBinEdit(bin) {
    setEditingBinId(bin.id);
    setBinForm({
      warehouse_id: bin.warehouse_id,
      bin_code: bin.bin_code,
      name: bin.name || "",
      zone: bin.zone || "",
      aisle: bin.aisle || "",
      rack: bin.rack || "",
      shelf: bin.shelf || "",
      is_default: Boolean(bin.is_default),
    });
    setShowBinForm(true);
    setError("");
    setNotice("");
  }

  async function handleDeactivateBin(bin) {
    setError("");
    setNotice("");
    setSaving(true);
    try {
      await updateInventoryBin(company.id, bin.id, {
        name: bin.name,
        zone: bin.zone || null,
        aisle: bin.aisle || null,
        rack: bin.rack || null,
        shelf: bin.shelf || null,
        is_active: false,
        is_default: false,
      });
      await loadData();
      setNotice(bt.deactivated);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setSaving(false);
    }
  }

  async function handleSetDefaultBin(bin) {
    setError("");
    setNotice("");
    setSaving(true);
    try {
      await updateInventoryBin(company.id, bin.id, {
        name: bin.name,
        zone: bin.zone || null,
        aisle: bin.aisle || null,
        rack: bin.rack || null,
        shelf: bin.shelf || null,
        is_active: true,
        is_default: true,
      });
      await loadData();
      setNotice(language === "ar" ? "تم تعيين الموقع الافتراضي." : language === "fr" ? "Emplacement par défaut défini." : "Default bin updated.");
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setSaving(false);
    }
  }

  async function handleCreateItem(event) {
    event.preventDefault();
    setError("");
    setNotice("");

    if (
      !itemForm.sku.trim() ||
      itemForm.name.trim().length < 2 ||
      !itemForm.unit.trim()
    ) {
      setError(t.required);
      return;
    }

    setSaving(true);

    try {
      const payload = {
        ...itemForm,
        sku: itemForm.sku.trim(),
        name: itemForm.name.trim(),
        unit: itemForm.unit.trim(),
        minimum_stock: Number(itemForm.minimum_stock || 0),
      };
      if (editingItemId) {
        await updateInventoryItem(company.id, editingItemId, { ...payload, is_active: true });
      } else {
        await createInventoryItem(company.id, payload);
      }

      setItemForm(emptyItem);
      setEditingItemId("");
      setShowItemForm(false);
      setNotice(editingItemId ? t.successItemUpdated : t.successItem);
      await loadData();
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setSaving(false);
    }
  }

  function openInventoryItemEdit(item) {
    setEditingItemId(String(item.id));
    setItemForm({
      sku: item.sku || "",
      name: item.name || "",
      description: item.description || "",
      specification: item.specification || "",
      category: item.category || "",
      unit: item.unit || "",
      minimum_stock: String(item.minimum_stock ?? "0"),
      tracking_mode: item.tracking_mode || "none",
    });
    setShowItemForm(true);
    setError("");
    setNotice("");
  }

  async function importCatalogItemsToInventory() {
    setError("");
    setNotice("");
    setImportingCatalog(true);
    try {
      const catalog = await loadSharedMaterialCatalog(company.id);
      let created = 0;
      let linked = 0;
      let skipped = 0;

      for (const catalogItem of (catalog.items || [])) {
        if (
          catalogItem.is_active === false ||
          !catalogItem.id ||
          !catalogItem.item_no ||
          !catalogItem.description ||
          !catalogItem.unit
        ) {
          skipped += 1;
          continue;
        }

        const itemNo = String(catalogItem.item_no).trim();
        const unit = String(catalogItem.unit).trim();
        const existingItem = items.find(
          (entry) =>
            String(entry.sku || "").trim().toLocaleLowerCase() ===
            itemNo.toLocaleLowerCase()
        );

        try {
          if (existingItem) {
            if (existingItem.material_catalog_item_id === catalogItem.id) {
              skipped += 1;
              continue;
            }
            if (
              existingItem.material_catalog_item_id ||
              String(existingItem.unit || "").trim().toLocaleLowerCase() !==
                unit.toLocaleLowerCase()
            ) {
              skipped += 1;
              continue;
            }

            await updateInventoryItem(company.id, existingItem.id, {
              sku: existingItem.sku,
              name: existingItem.name,
              description: existingItem.description || null,
              specification: existingItem.specification || null,
              category: existingItem.category || catalogItem.material_category || null,
              unit: existingItem.unit,
              minimum_stock: Number(existingItem.minimum_stock || 0),
              tracking_mode: existingItem.tracking_mode || "none",
              is_active: existingItem.is_active !== false,
              material_catalog_item_id: catalogItem.id,
            });
            linked += 1;
          } else {
            await createInventoryItem(company.id, {
              sku: itemNo,
              material_catalog_item_id: catalogItem.id,
              name: String(catalogItem.description).trim().slice(0, 250),
              description: String(catalogItem.description).trim(),
              category: catalogItem.material_category || catalogItem.category || null,
              unit,
              minimum_stock: "0",
              tracking_mode: "none",
            });
            created += 1;
          }
        } catch (err) {
          if (String(err?.message || "").includes("409")) skipped += 1;
          else throw err;
        }
      }

      await loadData();
      const summary = language === "ar"
        ? `أُنشئ ${created} · رُبط ${linked} · تم تجاوز ${skipped}`
        : language === "fr"
          ? `${created} créés · ${linked} liés · ${skipped} ignorés`
          : `${created} created · ${linked} linked · ${skipped} skipped`;
      setNotice(`${t.catalogImportDone} ${summary}`);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setImportingCatalog(false);
    }
  }

  function updateReceiptLine(lineId, field, value) {
    setReceiptLines((current) => ({
      ...current,
      [lineId]: {
        ...current[lineId],
        [field]: value,
      },
    }));
  }

  async function handleReceipt(event) {
    event.preventDefault();
    setError("");
    setNotice("");

    if (!receiptWarehouse || !selectedOrder || !receiptNumber.trim()) {
      setError(t.required);
      return;
    }

    const foreignCurrencyReceipt = String(currentOrder?.currency || "").toUpperCase() !== String(company?.currency || "").toUpperCase();
    const exchangeRateText = String(receiptExchangeRate || "").trim();
    const exchangeRateValue = Number(exchangeRateText);
    if (foreignCurrencyReceipt && (
      !Number.isFinite(exchangeRateValue) ||
      exchangeRateValue <= 0 ||
      !/^\d+(?:\.\d{1,8})?$/.test(exchangeRateText)
    )) {
      setError(t.invalidExchangeRate);
      return;
    }

    let trackingInputError = "";
    const lines = Object.values(receiptLines)
      .filter((line) => Number(line.quantity) > 0)
      .map((line) => {
        const selectedItem = items.find((item) => item.id === line.item_id);
        const deliveredQuantity = Number(line.quantity);
        const acceptedQuantity = line.accepted_quantity === "" || line.accepted_quantity == null
          ? deliveredQuantity
          : Number(line.accepted_quantity);
        const rejectedQuantity = deliveredQuantity - acceptedQuantity;
        if (!Number.isFinite(acceptedQuantity) || acceptedQuantity < 0 || acceptedQuantity > deliveredQuantity) {
          trackingInputError = t.invalidAcceptedQuantity;
        } else if (rejectedQuantity > 0 && String(line.rejection_reason || "").trim().length < 3) {
          trackingInputError = t.rejectionReasonRequired;
        }
        const payload = {
          purchase_order_item_id: line.purchase_order_item_id,
          item_id: line.item_id || null,
          bin_id: line.bin_id || null,
          quantity: String(line.quantity).trim(),
          accepted_quantity: String(acceptedQuantity),
          rejection_reason: rejectedQuantity > 0 ? String(line.rejection_reason || "").trim() : null,
          notes: line.notes || null,
        };
        if (selectedItem?.tracking_mode === "lot") {
          if (acceptedQuantity === 0) {
            payload.lot_allocations = [];
          } else {
          const allocations = String(line.lot_allocations_text || "").split(/\r?\n/).map((row) => row.trim()).filter(Boolean);
          const quantityUnits = (value) => {
            const numeric = Number(value);
            if (!Number.isFinite(numeric) || numeric <= 0) return null;
            const scaled = numeric * 10000;
            if (Math.abs(scaled - Math.round(scaled)) > 1e-7) return null;
            return Math.round(scaled);
          };
          const seenLots = new Set();
          let allocatedUnits = 0;
          payload.lot_allocations = allocations.map((row) => {
            const parts = row.split("|").map((part) => part.trim());
            const units = parts.length === 4 ? quantityUnits(parts[1]) : null;
            const validDate = (value) => {
              if (!value) return true;
              if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
              const parsed = new Date(value + "T00:00:00Z");
              return Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0, 10) === value;
            };
            const datesInOrder = !parts[2] || !parts[3] || parts[3] >= parts[2];
            const lotKey = (parts[0] || "").toLocaleUpperCase();
            if (
              parts.length !== 4 || !lotKey || lotKey.length > 100 || units === null ||
              seenLots.has(lotKey) || !validDate(parts[2]) || !validDate(parts[3]) || !datesInOrder
            ) {
              trackingInputError = t.lotAllocationFormat;
              return null;
            }
            seenLots.add(lotKey);
            allocatedUnits += units;
            return {
              lot_number: parts[0],
              quantity: parts[1],
              manufacture_date: parts[2] || null,
              expiry_date: parts[3] || null,
            };
          }).filter(Boolean);
          const receivedUnits = quantityUnits(acceptedQuantity);
          if (acceptedQuantity > 0 && !payload.lot_allocations.length && !trackingInputError) trackingInputError = t.lotAllocationRequired;
          if (acceptedQuantity > 0 && !trackingInputError && (receivedUnits === null || allocatedUnits !== receivedUnits)) trackingInputError = t.lotAllocationSum;
          }
        } else if (selectedItem?.tracking_mode === "serial") {
          payload.serial_numbers = String(line.serial_numbers_text || "").split(/[\r\n,;]+/).map((value) => value.trim()).filter(Boolean);
          const receivedQuantity = acceptedQuantity;
          if (receivedQuantity > 0 && !payload.serial_numbers.length) trackingInputError = t.serialNumbersRequired;
          else if (receivedQuantity > 0 && (!Number.isInteger(receivedQuantity) || payload.serial_numbers.length !== receivedQuantity)) trackingInputError = t.serialCountMismatch;
          else if (receivedQuantity === 0) payload.serial_numbers = [];
          else {
            const normalizedSerials = payload.serial_numbers.map((value) => value.toLocaleUpperCase());
            if (normalizedSerials.some((value) => value.length > 120) ||
                new Set(normalizedSerials).size !== normalizedSerials.length) {
              trackingInputError = t.serialDuplicate;
            }
          }
        }
        return payload;
      });

    if (trackingInputError) {
      setError(trackingInputError);
      return;
    }

    if (!lines.length) {
      setError(t.required);
      return;
    }

    setSaving(true);

    try {
      await receivePurchaseOrder(company.id, {
        warehouse_id: receiptWarehouse,
        purchase_order_id: selectedOrder,
        purchase_order_type: currentOrder?.source || "rfq",
        receipt_number: receiptNumber.trim(),
        supplier_delivery_note: deliveryNote.trim() || null,
        notes: receiptNotes.trim() || null,
        exchange_rate: foreignCurrencyReceipt ? exchangeRateText : "1",
        lines,
      });

      await loadReceiptProgress(selectedOrder);

      setReceiptNumber("");
      setDeliveryNote("");
      setReceiptNotes("");
      setReceiptExchangeRate("");
      setReceiptLines({});
      setNotice(t.successReceipt);
      await loadData();
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setSaving(false);
    }
  }


  async function updateSupplierReturn(inspection, status) {
    const payload = { status };
    if (status === "resolved") {
      const reference = window.prompt(t.resolutionReference);
      if (!reference?.trim()) return;
      const note = window.prompt(t.resolutionNote);
      if (!note?.trim()) return;
      payload.resolution_reference = reference.trim();
      payload.resolution_note = note.trim();
    }
    setReturnSavingId(inspection.id);
    setError("");
    setNotice("");
    try {
      const saved = await updateSupplierReturnStatus(company.id, inspection.id, payload);
      setSupplierReturns(current => current.map(row => row.id === saved.id ? saved : row));
      setNotice(t.returnUpdated);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setReturnSavingId("");
    }
  }

  function printSelectedReceipt(autoPrint) {
    if (!selectedReceipt) return;
    openDocumentWindow({
      title: selectedReceipt.receipt_number || t.receipt,
      language,
      autoPrint,
      fields: [[t.receiptNumber, selectedReceipt.receipt_number], [t.purchaseOrder, selectedReceipt.purchase_order_number], [t.supplier, selectedReceipt.supplier_name], [t.warehouse, selectedReceipt.warehouse_name], [t.deliveryNote, selectedReceipt.supplier_delivery_note], [t.date, selectedReceipt.received_at ? new Date(selectedReceipt.received_at).toLocaleString() : "—"], [t.status, selectedReceipt.status], [t.notes, selectedReceipt.notes]],
      columns: [t.itemName, t.sku, t.quantity, t.unit, t.notes],
      rows: (selectedReceipt.lines || []).map((line) => [line.item_name, line.sku, line.quantity, line.unit, line.notes]),
    });
  }

  function openPreview(title, fields) {
    setPreviewRecord({ title, fields });
  }

  function renderPreview() {
    if (!previewRecord) return null;

    return (
      <div
        className="inv-modal-backdrop"
        onMouseDown={(event) => {
          if (event.target === event.currentTarget) {
            setPreviewRecord(null);
          }
        }}
      >
        <div
          className="inv-modal"
          role="dialog"
          aria-modal="true"
          aria-label={previewRecord.title}
          dir={rtl ? "rtl" : "ltr"}
        >
          <div className="inv-modal-head">
            <h3>{previewRecord.title}</h3>
            <button
              type="button"
              className="inv-modal-close"
              onClick={() => setPreviewRecord(null)}
              aria-label={t.close}
            >
              <X size={16} />
            </button>
          </div>

          <div className="inv-modal-body">
            <div className="inv-preview-grid">
              {previewRecord.fields.map((field, index) => (
                <div
                  className={`inv-preview-field ${field.full ? "full" : ""}`}
                  key={`${field.label}-${index}`}
                >
                  <span className="inv-preview-label">{field.label}</span>
                  <span className="inv-preview-value">
                    {displayValue(field.value)}
                  </span>
                </div>
              ))}
            </div>
          </div>

          <div className="inv-modal-footer">
            <button
              type="button"
              className="inv-btn"
              onClick={() => setPreviewRecord(null)}
            >
              {t.close}
            </button>
          </div>
        </div>
      </div>
    );
  }

  const previewButton = (onClick) => (
    <button
      type="button"
      className="inv-btn inv-preview-btn"
      onClick={onClick}
    >
      <Eye size={13} />
      {t.preview}
    </button>
  );

  return (
    <>
      <style>{css}</style>

      <section className="nova-inventory" dir={rtl ? "rtl" : "ltr"}>
        <header className="inv-head">
          <div>
            <h2>{(NOVA_MODULE_TITLES[language]?.inventory || t.title)}</h2>
            <p>{t.subtitle}</p>
          </div>

          <button
            className="inv-btn"
            onClick={loadData}
            disabled={loading}
          >
            <RefreshCw size={14} />
            {t.refresh}
          </button>
        </header>

        {error && (
          <div className="inv-alert">
            <AlertCircle size={14} />
            {error}
          </div>
        )}

        {notice && (
          <div className="inv-alert inv-success">
            <CheckCircle2 size={14} />
            {notice}
          </div>
        )}

        <nav className="inv-tabs">
          <button
            className={`inv-tab ${section === "overview" ? "active" : ""}`}
            onClick={() => setSection("overview")}
          >
            <Boxes size={14} />
            {t.overview}
          </button>

          <button
            className={`inv-tab ${section === "warehouses" ? "active" : ""}`}
            onClick={() => setSection("warehouses")}
          >
            <Warehouse size={14} />
            {t.warehouses}
          </button>

          <button className={`inv-tab ${section === "bins" ? "active" : ""}`} onClick={() => setSection("bins")}>
            <Warehouse size={14} /> {bt.tab}
          </button>

          <button
            className={`inv-tab ${section === "items" ? "active" : ""}`}
            onClick={() => setSection("items")}
          >
            <Package size={14} />
            {t.items}
          </button>

          <button
            className={`inv-tab ${section === "tracking" ? "active" : ""}`}
            onClick={() => setSection("tracking")}
          >
            <History size={14} />
            {t.trackingTitle}
          </button>

          <button
            className={`inv-tab ${section === "receiving" ? "active" : ""}`}
            onClick={() => setSection("receiving")}
          >
            <ArrowDownToLine size={14} />
            {t.receiving}
          </button>

          <button
            className={`inv-tab ${section === "reconciliation" ? "active" : ""}`}
            onClick={() => { setSection("reconciliation"); loadInventoryReconciliation(); }}
          >
            <ClipboardCheck size={14} />
            {reconciliationWords[language] || reconciliationWords.en ? (reconciliationWords[language] || reconciliationWords.en).tab : reconciliationWords.en.tab}
          </button>

          <button
            className={`inv-tab ${section === "valuation" ? "active" : ""}`}
            onClick={() => setSection("valuation")}
          >
            <Package size={14} />
            {t.valuation}
          </button>

          <button
            className={`inv-tab ${section === "movements" ? "active" : ""}`}
            onClick={() => setSection("movements")}
          >
            <History size={14} />
            {t.movements}
          </button>

          <button
            className={`inv-tab ${section === "operations" ? "active" : ""}`}
            onClick={() => setSection("operations")}
          >
            <ArrowLeftRight size={14} />
            {t.operations}
          </button>

          <button
            className={`inv-tab ${section === "adjustments" ? "active" : ""}`}
            onClick={() => setSection("adjustments")}
          >
            <ClipboardCheck size={14} />
            {t.adjustments}
          </button>
        </nav>

        {section === "receiving" && <DocumentActionBar language={language} selectedLabel={selectedReceipt ? (t.receiptNumber + ": " + selectedReceipt.receipt_number) : ""} onView={selectedReceipt ? () => openPreview(t.receipt, [{ label: t.receiptNumber, value: selectedReceipt.receipt_number }, { label: t.purchaseOrder, value: selectedReceipt.purchase_order_number }, { label: t.supplier, value: selectedReceipt.supplier_name }, { label: t.warehouse, value: selectedReceipt.warehouse_name }, { label: t.deliveryNote, value: selectedReceipt.supplier_delivery_note }, { label: t.date, value: selectedReceipt.received_at ? new Date(selectedReceipt.received_at).toLocaleString() : "—" }, { label: t.status, value: selectedReceipt.status }, { label: t.notes, value: selectedReceipt.notes }]) : undefined} onDownload={selectedReceipt ? () => printSelectedReceipt(true) : undefined} onPrint={selectedReceipt ? () => printSelectedReceipt(true) : undefined} />}

        {loading ? (
          <div className="inv-panel inv-empty">{t.loading}</div>
        ) : (
          <>
            {section === "overview" && (
              <>
                <div className="inv-stats">
                  <div className="inv-stat">
                    <span>{t.totalItems}</span>
                    <strong>{items.length}</strong>
                  </div>

                  <div className="inv-stat">
                    <span>{t.totalWarehouses}</span>
                    <strong>{warehouses.length}</strong>
                  </div>

                  <div className="inv-stat">
                    <span>{t.stockStatus}</span>
                    <strong>
                      {balances.filter((row) => row.below_minimum).length}
                    </strong>
                    <span className="inv-muted">{t.below}</span>
                  </div>
                </div>

                <div className="inv-panel">
                  <div className="inv-head">
                    <h2>{t.overview}</h2>

                    <select
                      value={warehouseFilter}
                      onChange={(e) => setWarehouseFilter(e.target.value)}
                    >
                      <option value="">{t.allWarehouses}</option>
                      {warehouses.map((warehouse) => (
                        <option key={warehouse.id} value={warehouse.id}>
                          {warehouse.name}
                        </option>
                      ))}
                    </select>
                  </div>

                  {balances.length === 0 ? (
                    <div className="inv-empty">{t.noBalances}</div>
                  ) : (
                    <div className="inv-table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>{t.record}</th>
                            <th>{t.warehouseName}</th>
                            <th>{bt.bin}</th>
                            <th>{t.available}</th>
                            <th>{t.reserved}</th>
                            <th>{t.availableQuantity}</th>
                            <th>{t.suggestedReplenishment}</th>
                            <th>{t.stockStatus}</th>
                            <th>{t.preview}</th>
                          </tr>
                        </thead>
                        <tbody>
                          {balances.map((row) => (
                            <tr key={`${row.warehouse_id}-${row.item_id}-${row.bin_id}`}>
                              <td>
                                <strong>{row.sku}</strong>
                                <div className="inv-muted">{row.item_name}</div>
                              </td>
                              <td>{row.warehouse_name}</td>
                              <td>{row.bin_code} — {row.bin_name}</td>
                              <td>
                                {Number(row.quantity).toLocaleString()} {row.unit}
                              </td>
                              <td>
                                {Number(row.reserved_quantity || 0).toLocaleString()} {row.unit}
                              </td>
                              <td>
                                {Number(row.available_quantity ?? row.quantity).toLocaleString()} {row.unit}
                              </td>
                              <td className={row.suggested_replenishment > 0 ? "inv-low" : "inv-ok"}>
                                {Number(row.suggested_replenishment || 0).toLocaleString()} {row.unit}
                              </td>
                              <td className={row.below_minimum ? "inv-low" : "inv-ok"}>
                                {row.below_minimum ? t.below : t.normal}
                              </td>
                              <td>
                                {previewButton(() =>
                                  openPreview(t.balanceDetails, [
                                    { label: t.sku, value: row.sku },
                                    { label: t.itemName, value: row.item_name },
                                    { label: t.warehouse, value: row.warehouse_name },
                                    { label: bt.bin, value: `${row.bin_code} — ${row.bin_name}` },
                                    { label: t.available, value: `${Number(row.quantity).toLocaleString()} ${row.unit || ""}` },
                                    { label: t.reserved, value: `${Number(row.reserved_quantity || 0).toLocaleString()} ${row.unit || ""}` },
                                    { label: t.availableQuantity, value: `${Number(row.available_quantity ?? row.quantity).toLocaleString()} ${row.unit || ""}` },
                                    { label: t.minimum, value: `${Number(row.minimum_stock).toLocaleString()} ${row.unit || ""}` },
                                    { label: t.suggestedReplenishment, value: `${Number(row.suggested_replenishment || 0).toLocaleString()} ${row.unit || ""}` },
                                    { label: t.stockStatus, value: row.below_minimum ? t.below : t.normal },
                                    { label: t.reference, value: row.item_id },
                                    { label: t.reference + " — " + t.warehouse, value: row.warehouse_id },
                                  ])
                                )}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              </>
            )}

            {section === "warehouses" && (
              <div className="inv-panel">
                <div className="inv-head">
                  <div>
                    <h2>{t.warehouses}</h2>
                    <span className="inv-muted">
                      {warehouses.length} · {t.resultCount}
                    </span>
                  </div>

                  <button
                    className="inv-btn inv-primary"
                    onClick={() => setShowWarehouseForm((value) => !value)}
                  >
                    <Plus size={14} />
                    {t.addWarehouse}
                  </button>
                </div>

                {showWarehouseForm && (
                  <form onSubmit={handleCreateWarehouse}>
                    <div className="inv-form">
                      <div className="inv-field">
                        <label>{t.warehouseCode}</label>
                        <input
                          required
                          maxLength={60}
                          value={warehouseForm.warehouse_code}
                          onChange={(e) =>
                            setWarehouseForm({
                              ...warehouseForm,
                              warehouse_code: e.target.value,
                            })
                          }
                        />
                      </div>

                      <div className="inv-field">
                        <label>{t.warehouseName}</label>
                        <input
                          required
                          minLength={2}
                          maxLength={200}
                          value={warehouseForm.name}
                          onChange={(e) =>
                            setWarehouseForm({
                              ...warehouseForm,
                              name: e.target.value,
                            })
                          }
                        />
                      </div>

                      <div className="inv-field">
                        <label>{t.location}</label>
                        <input
                          value={warehouseForm.location}
                          onChange={(e) =>
                            setWarehouseForm({
                              ...warehouseForm,
                              location: e.target.value,
                            })
                          }
                        />
                      </div>

                      <div className="inv-field">
                        <label>{t.description}</label>
                        <input
                          value={warehouseForm.description}
                          onChange={(e) =>
                            setWarehouseForm({
                              ...warehouseForm,
                              description: e.target.value,
                            })
                          }
                        />
                      </div>
                    </div>

                    <div className="inv-actions">
                      <button className="inv-btn inv-primary" disabled={saving}>
                        {saving ? t.saving : (editingItemId ? t.updateItem : t.save)}
                      </button>
                      <button
                        type="button"
                        className="inv-btn"
                        onClick={() => setShowWarehouseForm(false)}
                      >
                        {t.cancel}
                      </button>
                    </div>
                  </form>
                )}


                <div className="inv-panel" style={{ marginBottom: 14 }}>
                  <div className="inv-head"><h3>{t.supplierReturns}</h3><span className="inv-muted">{supplierReturns.length} · {t.resultCount}</span></div>
                  {supplierReturns.length === 0 ? <div className="inv-empty">{t.noSupplierReturns}</div> : <div className="inv-table-wrap"><table>
                    <thead><tr><th>{t.receiptNumber}</th><th>{t.supplier}</th><th>{t.inventoryItem}</th><th>{t.deliveredQuantity}</th><th>{t.accepted}</th><th>{t.rejected}</th><th>{t.rejectionReason}</th><th>{t.returnStatus}</th><th>{t.status}</th></tr></thead>
                    <tbody>{supplierReturns.map(row => (
                      <tr key={row.id}>
                        <td>{row.receipt_number}</td>
                        <td>{row.supplier_name}</td>
                        <td>{row.item_name}</td>
                        <td>{Number(row.delivered_quantity).toLocaleString()}</td>
                        <td>{Number(row.accepted_quantity).toLocaleString()}</td>
                        <td>{Number(row.rejected_quantity).toLocaleString()}</td>
                        <td>{row.rejection_reason || "—"}</td>
                        <td>{row.return_status === "awaiting_supplier_collection" ? t.awaitingSupplierCollection : row.return_status === "collected" ? t.collected : row.return_status === "resolved" ? t.resolved : "—"}</td>
                        <td>
                          {canManageSupplierReturns && row.return_status === "awaiting_supplier_collection" && <button type="button" disabled={returnSavingId === row.id} onClick={() => updateSupplierReturn(row, "collected")}>{returnSavingId === row.id ? "…" : t.markCollected}</button>}
                          {row.return_status === "collected" && <small>{t.resolutionPending}</small>}
                          {row.return_status === "resolved" && <small>{row.resolution_reference || "—"}</small>}
                        </td>
                      </tr>
                    ))}</tbody>
                  </table></div>}
                </div>

                {warehouses.length === 0 ? (
                  <div className="inv-empty">{t.noWarehouses}</div>
                ) : (
                  <div className="inv-table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th>{t.record}</th>
                          <th>{t.location}</th>
                          <th>{t.preview}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {warehouses.map((warehouse) => (
                          <tr key={warehouse.id}>
                            <td>
                              <strong>{warehouse.name}</strong>
                              <div className="inv-muted">{warehouse.warehouse_code}</div>
                            </td>
                            <td>{warehouse.location || "—"}</td>
                            <td>
                              {previewButton(() =>
                                openPreview(t.warehouseDetails, [
                                  { label: t.warehouseCode, value: warehouse.warehouse_code },
                                  { label: t.warehouseName, value: warehouse.name },
                                  { label: t.location, value: warehouse.location },
                                  { label: t.description, value: warehouse.description, full: true },
                                  { label: t.reference, value: warehouse.id },
                                  { label: t.date, value: warehouse.created_at ? new Date(warehouse.created_at).toLocaleString() : "—" },
                                ])
                              )}
                            </td>
                            <td>
                              <button
                                type="button"
                                className="inv-btn"
                                onClick={() => openInventoryItemEdit(item)}
                                disabled={saving}
                                title={t.editItem}
                              >
                                <Pencil size={13} />
                                {t.editItem}
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}

            {section === "bins" && (
              <div className="inv-panel">
                <div className="inv-head">
                  <div><h2>{bt.title}</h2><span className="inv-muted">{bins.length} · {t.resultCount}</span></div>
                  <button className="inv-btn inv-primary" onClick={() => { setEditingBinId(""); setBinForm({ warehouse_id: warehouses[0]?.id || "", bin_code: "", name: "", zone: "", aisle: "", rack: "", shelf: "", is_default: false }); setShowBinForm(v => !v); }}><Plus size={14} /> {bt.add}</button>
                </div>
                {showBinForm && <form onSubmit={handleCreateBin}>
                  <div className="inv-form">
                    <div className="inv-field"><label>{bt.warehouse}</label><select required disabled={Boolean(editingBinId)} value={binForm.warehouse_id} onChange={e=>setBinForm({...binForm,warehouse_id:e.target.value})}><option value="">{t.selectWarehouse}</option>{warehouses.map(w=><option key={w.id} value={w.id}>{w.name}</option>)}</select></div>
                    <div className="inv-field"><label>{bt.code}</label><input required maxLength={60} disabled={Boolean(editingBinId)} value={binForm.bin_code} onChange={e=>setBinForm({...binForm,bin_code:e.target.value})}/></div>
                    <div className="inv-field"><label>{bt.name}</label><input required maxLength={160} value={binForm.name} onChange={e=>setBinForm({...binForm,name:e.target.value})}/></div>
                    <div className="inv-field"><label>{bt.zone}</label><input value={binForm.zone} onChange={e=>setBinForm({...binForm,zone:e.target.value})}/></div>
                    <div className="inv-field"><label>{bt.aisle}</label><input value={binForm.aisle} onChange={e=>setBinForm({...binForm,aisle:e.target.value})}/></div>
                    <div className="inv-field"><label>{bt.rack}</label><input value={binForm.rack} onChange={e=>setBinForm({...binForm,rack:e.target.value})}/></div>
                    <div className="inv-field"><label>{bt.shelf}</label><input value={binForm.shelf} onChange={e=>setBinForm({...binForm,shelf:e.target.value})}/></div>
                    <div className="inv-field"><label><input type="checkbox" disabled={Boolean(editingBinId && bins.find(bin => bin.id === editingBinId)?.is_default)} checked={binForm.is_default} onChange={e=>setBinForm({...binForm,is_default:e.target.checked})}/> {bt.def}</label></div>
                  </div>
                  <div className="inv-actions"><button className="inv-btn inv-primary" disabled={saving}>{saving ? t.saving : editingBinId ? bt.update : bt.save}</button><button type="button" className="inv-btn" onClick={()=>{setEditingBinId("");setShowBinForm(false);}}>{t.cancel}</button></div>
                </form>}
                {bins.length === 0 ? <div className="inv-empty">{bt.empty}</div> : <div className="inv-table-wrap"><table>
                  <thead><tr><th>{bt.warehouse}</th><th>{bt.code}</th><th>{bt.name}</th><th>{bt.zone}</th><th>{bt.aisle}</th><th>{bt.rack}</th><th>{bt.shelf}</th><th>{bt.def}</th><th>{bt.actions}</th></tr></thead>
                  <tbody>{bins.map(bin=><tr key={bin.id}><td>{warehouses.find(w=>w.id===bin.warehouse_id)?.name || bin.warehouse_id}</td><td>{bin.bin_code}</td><td>{bin.name}</td><td>{bin.zone || "—"}</td><td>{bin.aisle || "—"}</td><td>{bin.rack || "—"}</td><td>{bin.shelf || "—"}</td><td>{bin.is_default ? "✓" : "—"}</td><td><div className="inv-actions"><button type="button" className="inv-btn" disabled={saving} onClick={() => openBinEdit(bin)}>{bt.edit}</button>{!bin.is_default && <><button type="button" className="inv-btn" disabled={saving} onClick={() => handleSetDefaultBin(bin)}>{bt.setDefault}</button><button type="button" className="inv-btn" disabled={saving} onClick={() => handleDeactivateBin(bin)}>{bt.deactivate}</button></>}</div></td></tr>)}</tbody>
                </table></div>}
              </div>
            )}

            {section === "items" && (
              <div className="inv-panel">
                <div className="inv-head">
                  <div>
                    <h2>{t.items}</h2>
                    <span className="inv-muted">
                      {items.length} · {t.resultCount}
                    </span>
                  </div>

                  <div className="inv-actions" style={{ marginTop: 0 }}>
                    <button
                      type="button"
                      className="inv-btn"
                      onClick={importCatalogItemsToInventory}
                      disabled={importingCatalog || saving}
                    >
                      <RefreshCw size={14} />
                      {importingCatalog ? t.loading : t.importCatalog}
                    </button>
                    <button
                      type="button"
                      className="inv-btn inv-primary"
                      onClick={() => {
                        setEditingItemId("");
                        setItemForm(emptyItem);
                        setShowItemForm((value) => !value);
                      }}
                    >
                      <Plus size={14} />
                      {t.addItem}
                    </button>
                  </div>
                </div>

                {showItemForm && (
                  <form onSubmit={handleCreateItem}>
                    <div className="inv-form">
                      <div className="inv-field">
                        <label>{t.sku}</label>
                        <input
                          required
                          maxLength={80}
                          value={itemForm.sku}
                          onChange={(e) =>
                            setItemForm({ ...itemForm, sku: e.target.value })
                          }
                        />
                      </div>

                      <div className="inv-field">
                        <label>{t.itemName}</label>
                        <input
                          required
                          minLength={2}
                          maxLength={250}
                          value={itemForm.name}
                          onChange={(e) =>
                            setItemForm({ ...itemForm, name: e.target.value })
                          }
                        />
                      </div>

                      <div className="inv-field">
                        <label>{t.category}</label>
                        <input
                          value={itemForm.category}
                          onChange={(e) =>
                            setItemForm({ ...itemForm, category: e.target.value })
                          }
                        />
                      </div>

                      <div className="inv-field">
                        <label>{t.unit}</label>
                        <input
                          required
                          maxLength={30}
                          placeholder="pcs, kg, m, ton..."
                          value={itemForm.unit}
                          onChange={(e) =>
                            setItemForm({ ...itemForm, unit: e.target.value })
                          }
                        />
                      </div>

                      <div className="inv-field">
                        <label>{t.minimum}</label>
                        <input
                          type="number"
                          min="0"
                          step="0.0001"
                          value={itemForm.minimum_stock}
                          onChange={(e) =>
                            setItemForm({ ...itemForm, minimum_stock: e.target.value })
                          }
                        />
                      </div>

                      <div className="inv-field">
                        <label>{t.trackingMode}</label>
                        <select
                          value={itemForm.tracking_mode || "none"}
                          onChange={(e) => setItemForm({ ...itemForm, tracking_mode: e.target.value })}
                        >
                          <option value="none">{t.trackingNone}</option>
                          <option value="lot">{t.trackingLot}</option>
                          <option value="serial">{t.trackingSerial}</option>
                        </select>
                      </div>

                      <div className="inv-field">
                        <label>{t.specification}</label>
                        <input
                          value={itemForm.specification}
                          onChange={(e) =>
                            setItemForm({ ...itemForm, specification: e.target.value })
                          }
                        />
                      </div>

                      <div className="inv-field full">
                        <label>{t.description}</label>
                        <textarea
                          value={itemForm.description}
                          onChange={(e) =>
                            setItemForm({ ...itemForm, description: e.target.value })
                          }
                        />
                      </div>
                    </div>

                    <div className="inv-actions">
                      <button className="inv-btn inv-primary" disabled={saving}>
                        {saving ? t.saving : t.save}
                      </button>
                      <button
                        type="button"
                        className="inv-btn"
                        onClick={() => { setShowItemForm(false); setEditingItemId(""); setItemForm(emptyItem); }}
                      >
                        {t.cancel}
                      </button>
                    </div>
                  </form>
                )}

                {items.length === 0 ? (
                  <div className="inv-empty">{t.noItems}</div>
                ) : (
                  <div className="inv-table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th>{t.record}</th>
                          <th>{t.category}</th>
                          <th>{t.unit}</th>
                          <th>{t.preview}</th>
                          <th>{t.actions}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {items.map((item) => (
                          <tr key={item.id}>
                            <td>
                              <strong>{item.name}</strong>
                              <div className="inv-muted">{item.sku}</div>
                            </td>
                            <td>{item.category || "—"}</td>
                            <td>{item.unit}</td>
                            <td>
                              {previewButton(() =>
                                openPreview(t.itemDetails, [
                                  { label: t.sku, value: item.sku },
                                  { label: t.itemName, value: item.name },
                                  { label: t.category, value: item.category },
                                  { label: t.unit, value: item.unit },
                                  { label: t.minimum, value: item.minimum_stock },
                                  { label: t.specification, value: item.specification, full: true },
                                  { label: t.description, value: item.description, full: true },
                                  { label: t.reference, value: item.id },
                                  { label: t.date, value: item.created_at ? new Date(item.created_at).toLocaleString() : "—" },
                                ])
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}

            {section === "receiving" && (
              <div className="inv-panel">
                <div className="inv-head">
                  <h2>{t.receipt}</h2>
                </div>
                <div className="inv-panel" style={{ marginBottom: 14 }}>
                  <div className="inv-head"><h3>{t.receiptHistory}</h3><span className="inv-muted">{receipts.length} · {t.resultCount}</span></div>
                  {receipts.length === 0 ? <div className="inv-empty">{t.noReceipts}</div> : <div className="inv-table-wrap"><table>
                    <thead><tr><th></th><th>{t.receiptNumber}</th><th>{t.purchaseOrder}</th><th>{t.supplier}</th><th>{t.warehouseName}</th><th>{t.date}</th><th>{t.status}</th></tr></thead>
                    <tbody>{receipts.map((receipt) => <tr key={receipt.id}>
                      <td><input type="checkbox" aria-label={receipt.receipt_number} checked={String(selectedReceiptId) === String(receipt.id)} onChange={(event) => setSelectedReceiptId(event.target.checked ? receipt.id : "")}/></td>
                      <td><strong>{receipt.receipt_number}</strong></td><td>{receipt.purchase_order_number || "—"}</td><td>{receipt.supplier_name || "—"}</td><td>{receipt.warehouse_name || "—"}</td><td>{receipt.received_at ? new Date(receipt.received_at).toLocaleString() : "—"}</td><td>{receipt.status}</td>
                    </tr>)}</tbody>
                  </table></div>}
                </div>

                {warehouses.length === 0 ? (
                  <div className="inv-empty">{t.noWarehouses}</div>
                ) : issuedOrders.length === 0 ? (
                  <div className="inv-empty">{t.noOrders}</div>
                ) : (
                  <form onSubmit={handleReceipt}>
                    <p>{t.receiptHelp}</p>

                    <div className="inv-form" style={{ marginTop: 12 }}>
                      <div className="inv-field">
                        <label>{t.purchaseOrder}</label>
                        <select
                          value={selectedOrder}
                          onChange={(e) => setSelectedOrder(e.target.value)}
                        >
                          <option value="">{t.selectOrder}</option>
                          {issuedOrders.map((order) => (
                            <option key={order.id} value={order.id}>
                              {order.po_number} — {order.supplier_name_snapshot}
                            </option>
                          ))}
                        </select>
                      </div>

                      <div className="inv-field">
                        <label>{t.warehouseName}</label>
                        <select
                          value={receiptWarehouse}
                          onChange={(e) => setReceiptWarehouse(e.target.value)}
                        >
                          <option value="">{t.selectWarehouse}</option>
                          {warehouses.map((warehouse) => (
                            <option key={warehouse.id} value={warehouse.id}>
                              {warehouse.name}
                            </option>
                          ))}
                        </select>
                      </div>

                      <div className="inv-field">
                        <label>{t.receiptNumber}</label>
                        <input
                          required
                          maxLength={80}
                          value={receiptNumber}
                          onChange={(e) => setReceiptNumber(e.target.value)}
                        />
                      </div>

                      <div className="inv-field">
                        <label>{t.deliveryNote}</label>
                        <input
                          maxLength={120}
                          value={deliveryNote}
                          onChange={(e) => setDeliveryNote(e.target.value)}
                        />
                      </div>

                      {String(currentOrder?.currency || "").toUpperCase() !== String(company?.currency || "").toUpperCase() && (
                        <div className="inv-field full">
                          <label>{t.exchangeRate}</label>
                          <input
                            required
                            type="number"
                            min="0.00000001"
                            step="0.00000001"
                            value={receiptExchangeRate}
                            onChange={(e) => setReceiptExchangeRate(e.target.value)}
                          />
                          <small>{t.exchangeRateHelp} ({company?.currency} / {currentOrder?.currency})</small>
                        </div>
                      )}

                      <div className="inv-field full">
                        <label>{t.notes}</label>
                        <textarea
                          value={receiptNotes}
                          onChange={(e) => setReceiptNotes(e.target.value)}
                        />
                      </div>
                    </div>

                    {currentOrder?.items?.map((line) => {
                      const state = receiptLines[line.id] || {};
                      const progress = receiptProgress[String(line.id)];

                      const orderedQuantity = Number(
                        progress?.ordered_quantity ?? line.quantity ?? 0
                      );
                      const receivedQuantity = Number(
                        progress?.received_quantity ?? 0
                      );
                      const remainingQuantity = Math.max(
                        0,
                        Number(
                          progress?.remaining_quantity ??
                          orderedQuantity - receivedQuantity
                        )
                      );
                      const isFullyReceived = remainingQuantity <= 0;
                      const deliveredNow = Number(state.quantity || 0);
                      const acceptedNow = state.accepted_quantity === "" || state.accepted_quantity == null ? deliveredNow : Number(state.accepted_quantity);
                      const rejectedNow = Math.max(0, deliveredNow - acceptedNow);

                      return (
                        <div className="inv-line" key={line.id}>
                          <strong>{line.item_description}</strong>

                          <p>
                            {t.ordered}: {orderedQuantity.toLocaleString()} {line.unit}
                          </p>
                          <p>
                            {t.receivedPreviously}: {receivedQuantity.toLocaleString()} {line.unit}
                          </p>
                          <p>
                            {t.remaining}: {remainingQuantity.toLocaleString()} {line.unit}
                          </p>

                          {isFullyReceived && (
                            <p className="inv-ok">{t.fullyReceived}</p>
                          )}

                          <div className="inv-form" style={{ marginTop: 9 }}>
                            <div className="inv-field">
                              <label>{t.inventoryItem}</label>
                              <select
                                value={state.item_id || ""}
                                disabled={isFullyReceived}
                                onChange={(e) =>
                                  updateReceiptLine(line.id, "item_id", e.target.value)
                                }
                              >
                                <option value="">{t.selectItem}</option>
                                {items
                                  .filter(
                                    (item) =>
                                      item.unit.trim().toLowerCase() ===
                                      line.unit.trim().toLowerCase()
                                  )
                                  .map((item) => (
                                    <option key={item.id} value={item.id}>
                                      {item.sku} — {item.name}
                                    </option>
                                  ))}
                              </select>
                            </div>

                            <div className="inv-field">
                              <label>{bt.bin}</label>
                              <select
                                value={state.bin_id || ""}
                                disabled={isFullyReceived}
                                onChange={(e) => updateReceiptLine(line.id, "bin_id", e.target.value)}
                              >
                                <option value="">{t.selectWarehouse}</option>
                                {bins.filter((bin) => bin.warehouse_id === receiptWarehouse).map((bin) => (
                                  <option key={bin.id} value={bin.id}>{bin.bin_code} — {bin.name}{bin.is_default ? " ★" : ""}</option>
                                ))}
                              </select>
                            </div>
                            <div className="inv-field">
                              <label>{t.receiveNow}</label>
                              <input
                                type="number"
                                min="0"
                                max={remainingQuantity}
                                step="0.0001"
                                value={state.quantity || ""}
                                disabled={
                                  saving ||
                                  receiptProgressLoading ||
                                  isFullyReceived
                                }
                                onChange={(e) => {
                                  const entered = e.target.value;

                                  if (entered === "") {
                                    updateReceiptLine(line.id, "quantity", "");
                                    updateReceiptLine(line.id, "accepted_quantity", "");
                                    return;
                                  }

                                  const numericValue = Number(entered);

                                  if (
                                    Number.isFinite(numericValue) &&
                                    numericValue >= 0 &&
                                    numericValue <= remainingQuantity
                                  ) {
                                    updateReceiptLine(line.id, "quantity", entered);
                                    if (state.accepted_quantity !== "" && Number(state.accepted_quantity) > numericValue) {
                                      updateReceiptLine(line.id, "accepted_quantity", entered);
                                    }
                                  }
                                }}
                              />
                            </div>

                            <div className="inv-field">
                              <label>{t.acceptedQuantity}</label>
                              <input
                                type="number"
                                min="0"
                                max={state.quantity || 0}
                                step="0.0001"
                                value={state.accepted_quantity === "" ? (state.quantity || "") : state.accepted_quantity}
                                disabled={saving || receiptProgressLoading || isFullyReceived || !(Number(state.quantity) > 0)}
                                onChange={(e) => updateReceiptLine(line.id, "accepted_quantity", e.target.value)}
                              />
                              <small>{t.rejectedQuantity}: {rejectedNow.toLocaleString()}</small>
                            </div>
                            {rejectedNow > 0 && (
                              <div className="inv-field full">
                                <label>{t.rejectionReason}</label>
                                <input
                                  value={state.rejection_reason || ""}
                                  maxLength={500}
                                  onChange={(e) => updateReceiptLine(line.id, "rejection_reason", e.target.value)}
                                />
                              </div>
                            )}

                            {acceptedNow > 0 && items.find((item) => item.id === state.item_id)?.tracking_mode === "lot" && (
                              <div className="inv-field full">
                                <label>{language === "ar" ? "تخصيص الدُفعات (كل سطر: رقم الدفعة | الكمية | التصنيع | الانتهاء)" : language === "fr" ? "Lots (une ligne : numéro | quantité | fabrication | expiration)" : "Lot allocations (one line: lot number | quantity | manufacture date | expiry date)"}</label>
                                <textarea
                                  rows={3}
                                  placeholder={"LOT-001 | 5 | 2026-01-01 | 2027-01-01"}
                                  value={state.lot_allocations_text || ""}
                                  onChange={(e) => updateReceiptLine(line.id, "lot_allocations_text", e.target.value)}
                                />
                              </div>
                            )}
                            {acceptedNow > 0 && items.find((item) => item.id === state.item_id)?.tracking_mode === "serial" && (
                              <div className="inv-field full">
                                <label>{language === "ar" ? "الأرقام التسلسلية (افصل بفاصلة أو سطر جديد)" : language === "fr" ? "Numéros de série (séparés par virgule ou ligne)" : "Serial numbers (comma or newline separated)"}</label>
                                <textarea
                                  rows={3}
                                  placeholder={"SN-001, SN-002, SN-003"}
                                  value={state.serial_numbers_text || ""}
                                  onChange={(e) => updateReceiptLine(line.id, "serial_numbers_text", e.target.value)}
                                />
                              </div>
                            )}
                            <div className="inv-field full">
                              <label>{t.notes}</label>
                              <input
                                value={state.notes || ""}
                                onChange={(e) =>
                                  updateReceiptLine(line.id, "notes", e.target.value)
                                }
                              />
                            </div>
                          </div>
                        </div>
                      );
                    })}

                    <div className="inv-actions">
                      <button
                        className="inv-btn inv-primary"
                        disabled={
                          saving ||
                          receiptProgressLoading ||
                          !currentOrder ||
                          !Object.values(receiptLines).some(
                            (line) => Number(line.quantity) > 0
                          )
                        }
                      >
                        {saving ? t.saving : t.submitReceipt}
                      </button>
                    </div>
                  </form>
                )}
              </div>
            )}


            {section === "reconciliation" && (
              <div className="inv-panel">
                <div className="inv-head">
                  <div>
                    <h2>{(reconciliationWords[language] || reconciliationWords.en).title}</h2>
                    <span className="inv-muted">{inventoryReconciliation?.as_of ? new Date(inventoryReconciliation.as_of).toLocaleString() : ""}</span>
                  </div>
                  <button type="button" className="inv-btn" disabled={reconciliationLoading} onClick={loadInventoryReconciliation}>
                    {reconciliationLoading ? t.loading : (reconciliationWords[language] || reconciliationWords.en).refresh}
                  </button>
                </div>
                <div className="inv-alert" style={{ background: "rgba(103,82,213,.10)", color: "inherit" }}>
                  {(reconciliationWords[language] || reconciliationWords.en).note}
                </div>
                {reconciliationLoading ? <div className="inv-empty">{t.loading}</div> : inventoryReconciliation ? (
                  <>
                    <div className="inv-stats">
                      <div className="inv-stat"><span>{(reconciliationWords[language] || reconciliationWords.en).value}</span><strong>{Number(inventoryReconciliation.summary?.valuation_total || 0).toLocaleString()} {inventoryReconciliation.currency}</strong></div>
                      <div className="inv-stat"><span>{(reconciliationWords[language] || reconciliationWords.en).gl}</span><strong>{Number(inventoryReconciliation.summary?.posted_inventory_gl_balance || 0).toLocaleString()} {inventoryReconciliation.currency}</strong></div>
                      <div className="inv-stat"><span>{(reconciliationWords[language] || reconciliationWords.en).glDifference}</span><strong>{Number(inventoryReconciliation.summary?.valuation_gl_difference || 0).toLocaleString()} {inventoryReconciliation.currency}</strong></div>
                      <div className="inv-stat"><span>{(reconciliationWords[language] || reconciliationWords.en).pending}</span><strong>{Number(inventoryReconciliation.summary?.unvalued_movement_count || 0).toLocaleString()}</strong></div>
                      <div className="inv-stat"><span>{(reconciliationWords[language] || reconciliationWords.en).unposted}</span><strong>{Number(inventoryReconciliation.summary?.unresolved_cost_transaction_count || 0).toLocaleString()}</strong></div>
                    </div>
                    {inventoryReconciliation.status !== "matched" && (
                      <div className="inv-alert" style={{ background: "rgba(220,150,40,.12)", color: "inherit" }}>
                        {inventoryReconciliation.status === "missing_inventory_gl_account" ? (reconciliationWords[language] || reconciliationWords.en).missing : (reconciliationWords[language] || reconciliationWords.en).reconcile}
                      </div>
                    )}
                    <h3>{(reconciliationWords[language] || reconciliationWords.en).rows}</h3>
                    <div className="inv-table-wrap">
                      <table>
                        <thead><tr><th>{t.warehouseName}</th><th>{t.itemName}</th><th>{(reconciliationWords[language] || reconciliationWords.en).physical}</th><th>{(reconciliationWords[language] || reconciliationWords.en).valued}</th><th>{(reconciliationWords[language] || reconciliationWords.en).difference}</th><th>{(reconciliationWords[language] || reconciliationWords.en).value}</th><th>{t.currency}</th><th>{t.status}</th></tr></thead>
                        <tbody>{(inventoryReconciliation.items || []).map((row) => (
                          <tr key={row.warehouse_id + ":" + row.item_id}>
                            <td>{row.warehouse_name}</td><td>{row.sku} — {row.item_name}</td>
                            <td>{Number(row.physical_quantity).toLocaleString()}</td><td>{Number(row.valuation_quantity).toLocaleString()}</td>
                            <td>{Number(row.quantity_difference).toLocaleString()}</td><td>{Number(row.valuation_value).toLocaleString()}</td><td>{row.currency}</td>
                            <td>{row.status === "matched" ? (reconciliationWords[language] || reconciliationWords.en).matched : (reconciliationWords[language] || reconciliationWords.en).reconcile}</td>
                          </tr>
                        ))}</tbody>
                      </table>
                    </div>
                    <div className="inv-muted" style={{ marginTop: 10 }}>{(inventoryReconciliation.limitations || []).join(" ")}</div>
                  </>
                ) : <div className="inv-empty">{t.error}</div>}
              </div>
            )}

            {section === "valuation" && (
              <div className="inv-panel">
                <div className="inv-head">
                  <div>
                    <h2>{t.valuationTitle}</h2>
                    <span className="inv-muted">{t.valuationMethod}</span>
                  </div>
                </div>
                <div className="inv-alert" style={{ background: "rgba(103,82,213,.10)", color: "inherit" }}>{t.valuationSeedHelp}</div>
                <form onSubmit={async (event) => {
                  event.preventDefault(); setError(""); setNotice("");
                  if (!valuationSeedForm.warehouse_id || !valuationSeedForm.item_id || valuationSeedForm.unit_cost === "" || !valuationSeedForm.reference.trim()) { setError(t.required); return; }
                  setSaving(true);
                  try {
                    await seedInventoryValuation(company.id, {
                      warehouse_id: valuationSeedForm.warehouse_id,
                      item_id: valuationSeedForm.item_id,
                      unit_cost: Number(valuationSeedForm.unit_cost),
                      reference: valuationSeedForm.reference.trim(),
                    });
                    const result = await getInventoryValuation(company.id);
                    setValuationBalances(Array.isArray(result?.balances) ? result.balances : []);
                    setValuationSeedForm({ warehouse_id: "", item_id: "", unit_cost: "", reference: "" });
                    setNotice(t.valuationSeedSuccess);
                  } catch (err) { setError(err.message || t.error); }
                  finally { setSaving(false); }
                }}>
                  <div className="inv-form">
                    <div className="inv-field">
                      <label>{t.warehouseName}</label>
                      <select required value={valuationSeedForm.warehouse_id} onChange={(e) => setValuationSeedForm((v) => ({ ...v, warehouse_id: e.target.value }))}>
                        <option value="">{t.selectWarehouse}</option>
                        {warehouses.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
                      </select>
                    </div>
                    <div className="inv-field">
                      <label>{t.itemName}</label>
                      <select required value={valuationSeedForm.item_id} onChange={(e) => setValuationSeedForm((v) => ({ ...v, item_id: e.target.value }))}>
                        <option value="">{t.selectItem}</option>
                        {items.map((item) => <option key={item.id} value={item.id}>{item.sku} — {item.name}</option>)}
                      </select>
                    </div>
                    <div className="inv-field">
                      <label>{t.unitCost}</label>
                      <input required type="number" min="0" step="0.0001" value={valuationSeedForm.unit_cost} onChange={(e) => setValuationSeedForm((v) => ({ ...v, unit_cost: e.target.value }))} />
                    </div>
                    <div className="inv-field">
                      <label>{t.reference}</label>
                      <input required value={valuationSeedForm.reference} onChange={(e) => setValuationSeedForm((v) => ({ ...v, reference: e.target.value }))} />
                    </div>
                  </div>
                  <button className="inv-btn inv-primary" disabled={saving || valuationLoading || !warehouses.length || !items.length} type="submit">{saving ? t.saving : t.valuationSeed}</button>
                </form>
                <div className="inv-table-wrap" style={{ marginTop: 16 }}>
                  {valuationLoading ? <div className="inv-empty">{t.loading}</div> : valuationBalances.length === 0 ? <div className="inv-empty">{t.valuationEmpty}</div> : (
                    <table>
                      <thead><tr><th>{t.warehouseName}</th><th>{t.itemName}</th><th>{t.quantity}</th><th>{t.averageCost}</th><th>{t.totalCost}</th><th>{t.currency}</th><th>{t.actions}</th></tr></thead>
                      <tbody>{valuationBalances.map((row) => <tr key={row.warehouse_id + ":" + row.item_id}>
                        <td>{warehouses.find((w) => w.id === row.warehouse_id)?.name || row.warehouse_id}</td>
                        <td>{items.find((item) => item.id === row.item_id)?.name || row.item_id}</td>
                        <td>{Number(row.quantity).toLocaleString()}</td>
                        <td>{Number(row.average_unit_cost).toLocaleString(undefined, { maximumFractionDigits: 8 })}</td>
                        <td>{Number(row.total_cost).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 4 })}</td>
                        <td>{row.currency}</td>
                        <td><button type="button" className="inv-btn" disabled={costHistoryLoading} onClick={() => loadCostHistory(row, 0)}>{t.viewCostHistory}</button></td>
                      </tr>)}</tbody>
                    </table>
                  )}
                </div>
                {costHistorySelection && (
                  <div className="inv-panel" style={{ marginTop: 16 }}>
                    <div className="inv-head">
                      <h3>{t.costHistory}</h3>
                      <span className="inv-muted">
                        {items.find((item) => item.id === costHistorySelection.item_id)?.name || costHistorySelection.item_id}
                        {" · "}
                        {warehouses.find((warehouse) => warehouse.id === costHistorySelection.warehouse_id)?.name || costHistorySelection.warehouse_id}
                      </span>
                    </div>
                    {costHistoryLoading ? <div className="inv-empty">{t.loading}</div> : costHistory.length === 0 ? <div className="inv-empty">{t.noCostHistory}</div> : (
                      <div className="inv-table-wrap">
                        <table>
                          <thead><tr><th>{t.date}</th><th>{t.movementType}</th><th>{t.quantity}</th><th>{t.sourceCurrencyHistory}</th><th>{t.exchangeRateHistory}</th><th>{t.unitCostHistory}</th><th>{t.totalCostHistory}</th><th>{t.quantityBefore}</th><th>{t.quantityAfter}</th><th>{t.accountingStatus}</th></tr></thead>
                          <tbody>{costHistory.map((entry) => (
                            <tr key={entry.id}>
                              <td>{entry.created_at ? new Date(entry.created_at).toLocaleString() : "—"}</td>
                              <td>{entry.movement_type}</td>
                              <td>{Number(entry.quantity).toLocaleString()}</td>
                              <td>{entry.source_currency || "—"}</td>
                              <td>{entry.exchange_rate ? Number(entry.exchange_rate).toLocaleString(undefined, { maximumFractionDigits: 8 }) : "—"}</td>
                              <td>{Number(entry.unit_cost).toLocaleString(undefined, { maximumFractionDigits: 8 })}</td>
                              <td>{Number(entry.total_cost).toLocaleString(undefined, { maximumFractionDigits: 4 })} {entry.currency}</td>
                              <td>{Number(entry.quantity_before).toLocaleString()}</td>
                              <td>{Number(entry.quantity_after).toLocaleString()}</td>
                              <td>{entry.accounting_status}</td>
                            </tr>
                          ))}</tbody>
                        </table>
                      </div>
                    )}
                    <div className="inv-actions" style={{ display: "flex", gap: 8, justifyContent: "flex-end", marginTop: 12 }}>
                      <button type="button" className="inv-btn" disabled={costHistoryLoading || costHistoryOffset === 0} onClick={() => loadCostHistory(costHistorySelection, Math.max(0, costHistoryOffset - 100))}>{t.previousPage}</button>
                      <button type="button" className="inv-btn" disabled={costHistoryLoading || costHistory.length < 100} onClick={() => loadCostHistory(costHistorySelection, costHistoryOffset + 100)}>{t.nextPage}</button>
                    </div>
                  </div>
                )}
              </div>
            )}

            {section === "operations" && (
              <InventoryOperations
                company={company}
                warehouses={warehouses}
                bins={bins}
                items={items}
                language={language}
                onSuccess={loadData}
              />
            )}

            {section === "adjustments" && (
              <InventoryAdjustment
                company={company}
                warehouses={warehouses}
                bins={bins}
                items={items}
                balances={balances}
                language={language}
                onSuccess={loadData}
              />
            )}

            {section === "tracking" && (
              <InventoryTracking
                company={company}
                items={items}
                warehouses={warehouses}
                bins={bins}
                language={language}
              />
            )}

            {section === "movements" && (
              <div className="inv-panel">
                <div className="inv-head">
                  <div>
                    <h2>{t.movements}</h2>
                    <span className="inv-muted">
                      {movements.length} · {t.resultCount}
                    </span>
                  </div>

                  <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                    <select
                      value={warehouseFilter}
                      onChange={(e) => setWarehouseFilter(e.target.value)}
                    >
                      <option value="">{t.allWarehouses}</option>
                      {warehouses.map((warehouse) => (
                        <option key={warehouse.id} value={warehouse.id}>
                          {warehouse.name}
                        </option>
                      ))}
                    </select>
                    <select
                      value={movementItemFilter}
                      onChange={(e) => setMovementItemFilter(e.target.value)}
                    >
                      <option value="">{t.allItems}</option>
                      {items.map((item) => (
                        <option key={item.id} value={item.id}>
                          {item.sku} — {item.name}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                {movements.length === 0 ? (
                  <div className="inv-empty">{t.noMovements}</div>
                ) : (
                  <div className="inv-table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th>{t.record}</th>
                          <th>{t.warehouseName}</th>
                          <th>{bt.bin}</th>
                          <th>{t.movementType}</th>
                          <th>{t.movementQuantity}</th>
                          <th>{t.reference}</th>
                          <th>{t.movementDate}</th>
                          <th>{t.preview}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {movements.map((movement) => {
                          const item = items.find(
                            (entry) => entry.id === movement.item_id
                          );
                          const warehouse = warehouses.find(
                            (entry) => entry.id === movement.warehouse_id
                          );

                          return (
                            <tr key={movement.id}>
                              <td>
                                <strong>{item?.name || movement.item_id}</strong>
                                <div className="inv-muted">
                                  {movementTypeName(movement.movement_type, language)}
                                </div>
                              </td>
                              <td>{warehouse?.name || movement.warehouse_id}</td>
                              <td>{bins.find((bin) => bin.id === movement.bin_id)?.bin_code || "—"} — {bins.find((bin) => bin.id === movement.bin_id)?.name || ""}</td>
                              <td>{movementTypeName(movement.movement_type, language)}</td>
                              <td>{Number(movement.quantity).toLocaleString()}</td>
                              <td>
                                <div>{movement.reference_type || "—"}</div>
                                <div className="inv-muted">{movement.reference_id || "—"}</div>
                              </td>
                              <td>{movement.created_at ? new Date(movement.created_at).toLocaleString() : "—"}</td>
                              <td>
                                {previewButton(() =>
                                  openPreview(t.movementDetails, [
                                    { label: t.reference, value: movement.id },
                                    { label: t.itemName, value: item?.name || movement.item_id },
                                    { label: t.sku, value: item?.sku },
                                    { label: t.warehouse, value: warehouse?.name || movement.warehouse_id },
                                    { label: bt.bin, value: bins.find((bin) => bin.id === movement.bin_id)?.bin_code || movement.bin_id },
                                    { label: t.movementType, value: movementTypeName(movement.movement_type, language) },
                                    { label: t.movementQuantity, value: movement.quantity },
                                    { label: t.unit, value: item?.unit },
                                    { label: t.date, value: movement.created_at ? new Date(movement.created_at).toLocaleString() : "—" },
                                    { label: t.notes, value: movement.notes, full: true },
                                  ])
                                )}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}
          </>
        )}

        {renderPreview()}
      </section>
    </>
  );
}
