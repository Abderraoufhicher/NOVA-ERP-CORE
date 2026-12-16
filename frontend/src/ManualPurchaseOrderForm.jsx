
import { useEffect, useMemo, useState } from "react";
import { Plus, Trash2, Save, X } from "lucide-react";
import { getSuppliers, getPurchaseOrderProjects, getMaterialCatalog, createMaterialCatalogItem } from "./services/api";
import { loadSharedMaterialCatalog } from "./services/materialCatalog";
import { loadSharedPaymentTerms } from "./services/sharedSettings";
import { createManualPurchaseOrder, updateManualPurchaseOrder } from "./services/manualPurchaseOrders";

const messages = {
  ar: {
    title: "إنشاء أمر شراء يدوي",
    editTitle: "تعديل أمر الشراء", reason: "سبب التعديل", reasonHint: "اذكر سبب تعديل المسودة",
    supplier: "المورد",
    selectSupplier: "اختر المورد",
    noSuppliers: "لا يوجد موردون نشطون. أضف مورداً أولاً من إدارة المشتريات.",
    currency: "العملة",
    project: "اسم المشروع",
    projectPlaceholder: "مثال: مشروع برج النخيل",
    costCenter: "مركز التكلفة",
    costCenterPlaceholder: "مثال: CC-001",
    paymentTerms: "شروط الدفع",
    paymentPlaceholder: "مثال: 50% دفعة مقدمة والباقي بعد التسليم",
    deliveryTerms: "شروط التسليم",
    deliveryPlaceholder: "مثال: التسليم إلى مستودع الشركة",
    deliveryDays: "مدة التوريد بالأيام",
    deliveryLocation: "موقع التسليم",
    items: "الأصناف والمواد",
    description: "وصف الصنف",
    specification: "المواصفات",
    category: "فئة الصنف",
    categoryPlaceholder: "مثال: Steel / Electrical / Civil",
    quantity: "الكمية",
    unit: "الوحدة",
    unitPrice: "سعر الوحدة",
    notes: "ملاحظات",
    addItem: "إضافة صنف",
    remove: "حذف",
    subtotal: "المجموع قبل الضريبة",
    tax: "الضريبة",
    discount: "الخصم",
    total: "الإجمالي النهائي",
    save: "حفظ كمسودة",
    cancel: "إلغاء",
    saving: "جارٍ الحفظ...",
    required: "يرجى اختيار المورد وإكمال وصف وكمية ووحدة كل صنف.",
    saved: "تم إنشاء أمر الشراء كمسودة بنجاح.",
    error: "تعذر إنشاء أمر الشراء.",
    currencyHint: "تُستخدم هذه العملة لجميع أصناف الأمر.",
    discountError: "لا يمكن أن يتجاوز الخصم مجموع الأصناف قبل الضريبة.", 
  },
  fr: {
    title: "Créer un bon de commande manuel",
    editTitle: "Modifier le bon de commande", reason: "Motif de modification", reasonHint: "Indiquez le motif de modification",
    supplier: "Fournisseur",
    selectSupplier: "Sélectionner un fournisseur",
    noSuppliers: "Aucun fournisseur actif. Ajoutez d'abord un fournisseur.",
    currency: "Devise",
    project: "Nom du projet",
    projectPlaceholder: "Exemple : Projet Tour Palm",
    costCenter: "Centre de coûts",
    costCenterPlaceholder: "Exemple : CC-001",
    paymentTerms: "Conditions de paiement",
    paymentPlaceholder: "Exemple : 50 % d'avance, solde à la livraison",
    deliveryTerms: "Conditions de livraison",
    deliveryPlaceholder: "Exemple : livraison à l'entrepôt",
    deliveryDays: "Délai de livraison en jours",
    deliveryLocation: "Lieu de livraison",
    items: "Articles et matériaux",
    description: "Description",
    specification: "Spécifications",
    category: "Catégorie du matériau",
    categoryPlaceholder: "Exemple : Steel / Electrical / Civil",
    quantity: "Quantité",
    unit: "Unité",
    unitPrice: "Prix unitaire",
    notes: "Notes",
    addItem: "Ajouter un article",
    remove: "Supprimer",
    subtotal: "Sous-total",
    tax: "Taxe",
    discount: "Remise",
    total: "Total final",
    save: "Enregistrer comme brouillon",
    cancel: "Annuler",
    saving: "Enregistrement...",
    required: "Sélectionnez un fournisseur et complétez chaque article.",
    saved: "Bon de commande créé comme brouillon.",
    error: "Impossible de créer le bon de commande.",
    currencyHint: "Cette devise sera utilisée pour tous les articles.",
    discountError: "La remise ne peut pas dépasser le sous-total des marchandises avant taxe.",
  },
  en: {
    title: "Create Manual Purchase Order",
    editTitle: "Edit Purchase Order", reason: "Change reason", reasonHint: "Explain why this draft is being changed",
    supplier: "Supplier",
    selectSupplier: "Select supplier",
    noSuppliers: "No active suppliers. Add a supplier first.",
    currency: "Currency",
    project: "Project name",
    projectPlaceholder: "Example: Palm Tower Project",
    costCenter: "Cost center",
    costCenterPlaceholder: "Example: CC-001",
    paymentTerms: "Payment terms",
    paymentPlaceholder: "Example: 50% advance and balance upon delivery",
    deliveryTerms: "Delivery terms",
    deliveryPlaceholder: "Example: Deliver to company warehouse",
    deliveryDays: "Delivery lead time in days",
    deliveryLocation: "Delivery location",
    items: "Items and materials",
    description: "Item description",
    specification: "Specification",
    category: "Material category",
    categoryPlaceholder: "Example: Steel / Electrical / Civil",
    quantity: "Quantity",
    unit: "Unit",
    unitPrice: "Unit price",
    notes: "Notes",
    addItem: "Add item",
    remove: "Remove",
    subtotal: "Subtotal",
    tax: "Tax",
    discount: "Discount",
    total: "Grand total",
    save: "Save as draft",
    cancel: "Cancel",
    saving: "Saving...",
    required: "Select a supplier and complete each item description, quantity and unit.",
    saved: "Purchase order created successfully as a draft.",
    error: "Could not create the purchase order.",
    currencyHint: "This currency will be used for all order items.",
    discountError: "Discount cannot exceed the merchandise subtotal before tax.",
  },
};

const blankItem = () => ({
  item_no: "",
  item_id: "",
  item_description: "",
  specification: "",
  category: "",
  quantity: "1",
  unit: "pcs",
  unit_price: "0",
  notes: "",
});

const currencies = [
  { code: "AED", symbol: "د.إ", name: "UAE dirham" },
  { code: "DZD", symbol: "دج", name: "Algerian dinar" },
  { code: "SAR", symbol: "﷼", name: "Saudi riyal" },
  { code: "QAR", symbol: "ر.ق", name: "Qatari riyal" },
  { code: "OMR", symbol: "ر.ع.", name: "Omani rial" },
  { code: "KWD", symbol: "د.ك", name: "Kuwaiti dinar" },
  { code: "BHD", symbol: "د.ب", name: "Bahraini dinar" },
  { code: "EGP", symbol: "ج.م", name: "Egyptian pound" },
  { code: "GBP", symbol: "£", name: "British pound sterling" },
  { code: "USD", symbol: "$", name: "US dollar" },
  { code: "EUR", symbol: "€", name: "Euro" },
  { code: "CNY", symbol: "¥", name: "Chinese yuan" },
  { code: "INR", symbol: "₹", name: "Indian rupee" },
  { code: "BRL", symbol: "R$", name: "Brazilian real" },
  { code: "RUB", symbol: "₽", name: "Russian ruble" },
  { code: "JPY", symbol: "¥", name: "Japanese yen" },
  { code: "KRW", symbol: "₩", name: "South Korean won" },
  { code: "TRY", symbol: "₺", name: "Turkish lira" },
  { code: "IDR", symbol: "Rp", name: "Indonesian rupiah" },
  { code: "PKR", symbol: "₨", name: "Pakistani rupee" },
  { code: "PHP", symbol: "₱", name: "Philippine peso" },
  { code: "IRR", symbol: "﷼", name: "Iranian rial" },
  { code: "PLN", symbol: "zł", name: "Polish złoty" },
  { code: "CZK", symbol: "Kč", name: "Czech koruna" },
  { code: "SEK", symbol: "kr", name: "Swedish krona" },
];

function formatMoney(value, currency) {
  return `${Number(value || 0).toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })} ${currency}`;
}

export default function ManualPurchaseOrderForm({
  company,
  language = "ar",
  onCreated,
  onCancel,
  initialOrder = null,
}) {
  const t = messages[language] || messages.ar;
  const rtl = language === "ar";

  const [suppliers, setSuppliers] = useState([]);
  const [supplierId, setSupplierId] = useState("");
  const [supplierSearch, setSupplierSearch] = useState("");
  const [supplierStatus, setSupplierStatus] = useState("active");
  const [supplierGroup, setSupplierGroup] = useState("");
  const [itemCatalog, setItemCatalog] = useState([]);
  const [paymentTermsList, setPaymentTermsList] = useState([]);
  const [currency, setCurrency] = useState(company?.currency || "AED");

  const [projectName, setProjectName] = useState("");
  const [projectId, setProjectId] = useState("");
  const [projects, setProjects] = useState([]);
  const [costCenter, setCostCenter] = useState("");

  const [paymentTerms, setPaymentTerms] = useState("");
  const [deliveryTerms, setDeliveryTerms] = useState("");
  const [deliveryDays, setDeliveryDays] = useState("");
  const [deliveryLocation, setDeliveryLocation] = useState("");

  const [items, setItems] = useState([blankItem()]);
  const [taxAmount, setTaxAmount] = useState("0");
  const [discountAmount, setDiscountAmount] = useState("0");
  const [changeReason, setChangeReason] = useState("");

  const [loadingSuppliers, setLoadingSuppliers] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    if (!initialOrder) return;
    setSupplierId(initialOrder.supplier_id || "");
    setSupplierSearch(initialOrder.supplier_name_snapshot || "");
    setCurrency(initialOrder.currency || company?.currency || "AED");
    setProjectName(initialOrder.project_name || "");
    setProjectId(initialOrder.project_id || "");
    setCostCenter(initialOrder.cost_center || "");
    setPaymentTerms(initialOrder.payment_terms_snapshot || "");
    setDeliveryTerms(initialOrder.delivery_terms_snapshot || "");
    setDeliveryDays(initialOrder.delivery_days_snapshot == null ? "" : String(initialOrder.delivery_days_snapshot));
    setDeliveryLocation(initialOrder.delivery_location_snapshot || "");
    setTaxAmount(String(initialOrder.tax_amount || 0));
    setDiscountAmount(String(initialOrder.discount_amount || 0));
    setItems((initialOrder.items || []).map((item) => ({
      item_no: item.item_no || "", item_id: item.item_id || "",
      item_description: item.item_description || "", specification: item.specification || "",
      category: item.category || "", quantity: String(item.quantity ?? 1),
      unit: item.unit || "pcs", unit_price: String(item.unit_price ?? 0), notes: item.notes || "",
    })).concat([]));
  }, [initialOrder?.id]);

  useEffect(() => {
    let active = true;
    if (!company?.id) { setProjects([]); return () => { active = false; }; }
    getPurchaseOrderProjects(company.id).then((rows) => {
      if (active) setProjects(Array.isArray(rows) ? rows.filter((project) => !["completed", "cancelled"].includes(project.status)) : []);
    }).catch(() => { if (active) setProjects([]); });
    return () => { active = false; };
  }, [company?.id]);

  useEffect(() => {
    let active = true;

    async function loadSuppliers() {
      setLoadingSuppliers(true);

      try {
        const result = await getSuppliers(company.id, true);

        if (active) {
          const list = Array.isArray(result) ? result : [];
          setSuppliers(list);
          const selected = list.find((supplier) => String(supplier.id) === String(supplierId));
          if (selected) setSupplierSearch([selected.supplier_code, selected.name, selected.email].filter(Boolean).join(" · "));
        }
      } catch (err) {
        if (active) setError(err.message || t.error);
      } finally {
        if (active) setLoadingSuppliers(false);
      }
    }

    if (company?.id) loadSuppliers();
    else setLoadingSuppliers(false);

    return () => {
      active = false;
    };
  }, [company?.id]);

  useEffect(() => {
    let active = true;
    const loadCatalog = async () => {
      if (!company?.id) { setItemCatalog([]); return; }
      try {
        const catalog = await loadSharedMaterialCatalog(company.id);
        if (active) setItemCatalog(catalog.items.filter((entry) => entry.is_active !== false));
      } catch (err) {
        if (active) setError(err?.message || t.error);
      }
    };
    loadCatalog();
    window.addEventListener("nova:items-updated", loadCatalog);
    window.addEventListener("focus", loadCatalog);
    return () => {
      active = false;
      window.removeEventListener("nova:items-updated", loadCatalog);
      window.removeEventListener("focus", loadCatalog);
    };
  }, [company?.id]);

  useEffect(() => {
    let active = true;
    const loadTerms = async () => {
      if (!company?.id) { setPaymentTermsList([]); return; }
      try {
        const terms = await loadSharedPaymentTerms(company.id);
        if (active) setPaymentTermsList(terms);
      } catch (err) {
        if (active) setError(err?.message || t.error);
      }
    };
    loadTerms();
    window.addEventListener("nova:payment-terms-updated", loadTerms);
    window.addEventListener("storage", loadTerms);
    window.addEventListener("focus", loadTerms);
    return () => {
      active = false;
      window.removeEventListener("nova:payment-terms-updated", loadTerms);
      window.removeEventListener("storage", loadTerms);
      window.removeEventListener("focus", loadTerms);
    };
  }, [company?.id]);

  const visibleSuppliers = useMemo(() => suppliers.filter((supplier) => {
    const active = supplier.is_active !== false;
    if (supplierStatus === "active" && !active) return false;
    if (supplierStatus === "blocked" && active) return false;
    const group = supplier.vendor_group || supplier.supplier_group || supplier.group_name || supplier.group || supplier.category || "";
    if (supplierGroup && String(group) !== supplierGroup) return false;
    const term = supplierSearch.trim().toLocaleLowerCase();
    return !term || [supplier.supplier_code,supplier.vendor_account,supplier.account_number,supplier.name,supplier.email].some(value => String(value || "").toLocaleLowerCase().includes(term));
  }), [suppliers, supplierStatus, supplierGroup, supplierSearch]);

  function selectSupplierFromSearch(value) {
    setSupplierSearch(value);
    const term = value.trim().toLocaleLowerCase();
    const match = suppliers.find(supplier => [supplier.supplier_code,supplier.vendor_account,supplier.account_number,supplier.name,supplier.email,[supplier.supplier_code,supplier.name,supplier.email].filter(Boolean).join(" · ")].some(field => String(field || "").toLocaleLowerCase() === term));
    if (match) { setSupplierId(String(match.id)); setCurrency(match.currency || match.default_currency || company?.currency || "AED"); } else setSupplierId("");
  }

  function chooseCatalogItem(index, value) {
    const term = value.trim().toLocaleLowerCase();
    const match = itemCatalog.find(entry => String(entry.item_no || "").toLocaleLowerCase() === term || String(entry.description || "").toLocaleLowerCase() === term);
    updateItem(index, "item_no", match?.item_no || value); updateItem(index, "item_id", match?.id || "");
    if (match) { updateItem(index, "item_description", match.description || ""); updateItem(index, "unit", match.unit || "pcs"); updateItem(index, "category", match.material_category || match.category || ""); } else updateItem(index, "item_description", value);
  }

  async function quickAddCatalogItem(index) {
    const number = items[index]?.item_no?.trim();
    if (!number || !company?.id) return;
    const description = window.prompt(rtl ? "أدخل وصف البند الجديد" : "Enter the new item description");
    if (!description?.trim()) return;
    const unit = window.prompt(rtl ? "أدخل الوحدة (مثال: pcs)" : "Enter the unit (e.g. pcs)", "pcs") || "pcs";
    try {
      await createMaterialCatalogItem(company.id, {
        item_no: number,
        description: description.trim(),
        unit: unit.trim(),
        material_category: null,
      });
      const catalog = await getMaterialCatalog(company.id);
      const record = (catalog.items || []).find((entry) => String(entry.item_no).toLowerCase() === number.toLowerCase());
      if (!record) throw new Error(rtl ? "لم يتم العثور على البند بعد حفظه." : "The saved catalog item could not be reloaded.");
      setItemCatalog((catalog.items || []).filter((entry) => entry.is_active !== false));
      updateItem(index, "item_id", record.id);
      updateItem(index, "item_no", record.item_no);
      updateItem(index, "item_description", record.description);
      updateItem(index, "unit", record.unit);
      updateItem(index, "category", record.material_category || "");
      window.dispatchEvent(new CustomEvent("nova:items-updated", { detail: { companyId: company.id } }));
    } catch (err) {
      setError(err?.message || (rtl ? "تعذر حفظ البند على الخادم." : "Could not save the item to the server."));
    }
  }

  const supplierGroups = [...new Set(suppliers.map(s => s.vendor_group || s.supplier_group || s.group_name || s.group || s.category).filter(Boolean))];
  const subtotal = useMemo(
    () =>
      items.reduce(
        (sum, item) =>
          sum +
          (Number(item.quantity) || 0) *
            (Number(item.unit_price) || 0),
        0
      ),
    [items]
  );

  const tax = Math.max(0, Number(taxAmount) || 0);
  const discount = Math.max(0, Number(discountAmount) || 0);
  const total = subtotal + tax - discount;

  function updateItem(index, field, value) {
    setItems((current) =>
      current.map((item, itemIndex) =>
        itemIndex === index
          ? { ...item, [field]: value }
          : item
      )
    );
  }

  function addItem() {
    setItems((current) => [...current, blankItem()]);
  }

  function removeItem(index) {
    setItems((current) =>
      current.length === 1
        ? current
        : current.filter((_, itemIndex) => itemIndex !== index)
    );
  }

  async function submit(event) {
    event.preventDefault();
    setError("");
    setNotice("");

    const validItems =
      items.length > 0 &&
      items.every(
        (item) =>
          item.item_description.trim().length >= 2 &&
          item.unit.trim().length >= 1 &&
          Number(item.quantity) > 0 &&
          Number(item.unit_price) >= 0
      );

    if (!company?.id || !supplierId || !validItems || (initialOrder && changeReason.trim().length < 3)) {
      setError(t.required);
      return;
    }

    if (discount > subtotal) {
      setError(t.discountError);
      return;
    }

    setSaving(true);

    try {
      const payload = {
        supplier_id: supplierId,
        currency,
        project_id: projectId || null,
        project_name: projectId ? null : projectName,
        cost_center: costCenter,
        tax_amount: tax,
        discount_amount: discount,
        payment_terms: paymentTerms,
        delivery_terms: deliveryTerms,
        delivery_days: deliveryDays,
        delivery_location: deliveryLocation,
        items: items.map((item) => ({
          ...item,
          quantity: Number(item.quantity),
          unit_price: Number(item.unit_price),
        })),
      };
      const created = initialOrder
        ? await updateManualPurchaseOrder(company.id, initialOrder.id, payload, changeReason)
        : await createManualPurchaseOrder(company.id, payload);

      setNotice(initialOrder ? (language === "ar" ? "تم تحديث المسودة." : language === "fr" ? "Brouillon mis à jour." : "Draft updated.") : t.saved);

      if (onCreated) {
        await onCreated(created);
      }
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setSaving(false);
    }
  }

  const styles = `
    .nova-manual-po {
      margin: 12px 0;
      padding: 14px;
      border: 1px solid var(--border-color, rgba(130,130,150,.22));
      border-radius: 12px;
      background: var(--card-bg, rgba(120,120,140,.05));
      color: var(--text-primary, inherit);
      font-size: 12px;
      line-height: 1.5;
    }

    .nova-manual-po * {
      box-sizing: border-box;
    }

    .nova-manual-po h2 {
      margin: 0 0 13px;
      font-size: 15px;
      font-weight: 700;
    }

    .nova-manual-po h3 {
      margin: 15px 0 9px;
      font-size: 13px;
      font-weight: 700;
    }

    .nova-manual-po-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
    .nova-manual-po-setup-row{display:flex;flex-wrap:wrap;align-items:flex-start;gap:10px}
    .nova-manual-po-setup-row>.nova-manual-po-field{flex:1 1 190px;min-width:170px}
    .nova-po-supplier-filters{display:flex;gap:5px;flex-wrap:wrap}.nova-po-supplier-filters select{min-width:0;flex:1 1 100px;padding:5px;font-size:10px}

    .nova-manual-po-field {
      display: flex;
      flex-direction: column;
      gap: 5px;
      min-width: 0;
    }

    .nova-manual-po-field.full {
      grid-column: 1 / -1;
    }

    .nova-manual-po label {
      font-size: 11px;
      font-weight: 650;
    }

    .nova-manual-po input,
    .nova-manual-po select,
    .nova-manual-po textarea {
      width: 100%;
      min-height: 34px;
      box-sizing: border-box;
      padding: 7px 9px;
      border: 1px solid var(--border-color, rgba(130,130,150,.3));
      border-radius: 7px;
      background: var(--input-bg, transparent);
      color: inherit;
      font: inherit;
      font-size: 11px;
    }

    .nova-manual-po textarea {
      min-height: 55px;
      resize: vertical;
    }

    .nova-manual-po-item {
      margin: 10px 0;
      padding: 11px;
      border: 1px dashed var(--border-color, rgba(130,130,150,.3));
      border-radius: 9px;
    }

    .nova-manual-po-item-head,
    .nova-manual-po-actions,
    .nova-manual-po-total-row {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
    }

    .nova-manual-po-item-head {
      margin-bottom: 9px;
      font-size: 11px;
      font-weight: 700;
    }

    .nova-manual-po-item-grid {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 9px;
    }

    .nova-manual-po-btn {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 6px;
      min-height: 30px;
      padding: 6px 10px;
      border: 1px solid var(--border-color, rgba(130,130,150,.3));
      border-radius: 7px;
      background: var(--card-bg, rgba(120,120,140,.08));
      color: inherit;
      font: inherit;
      font-size: 11px;
      font-weight: 650;
      cursor: pointer;
      white-space: nowrap;
    }

    .nova-manual-po-btn.primary {
      background: #6752d5;
      color: white;
      border-color: #6752d5;
    }

    .nova-manual-po-btn.danger {
      color: #df6b6b;
    }

    .nova-manual-po-btn:disabled {
      opacity: .55;
      cursor: wait;
    }

    .nova-manual-po-totals {
      max-width: 390px;
      margin: 14px 0 0 auto;
      padding: 10px 12px;
      border: 1px solid var(--border-color, rgba(130,130,150,.2));
      border-radius: 9px;
    }

    .nova-manual-po-total-row {
      padding: 5px 0;
      font-size: 11px;
    }

    .nova-manual-po-total-row input {
      width: 125px;
      min-height: 30px;
      padding: 5px 7px;
      font-size: 11px;
    }

    .nova-manual-po-total-row.final {
      margin-top: 6px;
      padding-top: 10px;
      border-top: 1px solid var(--border-color, rgba(130,130,150,.3));
      font-size: 14px;
      font-weight: 800;
    }

    .nova-manual-po-alert {
      margin: 9px 0;
      padding: 8px 10px;
      border-radius: 7px;
      font-size: 11px;
      line-height: 1.5;
    }

    .nova-manual-po-alert.error {
      color: #df6b6b;
      background: rgba(220,65,65,.1);
    }

    .nova-manual-po-alert.success {
      color: #31ae7b;
      background: rgba(35,165,110,.1);
    }

    .nova-manual-po-hint {
      font-size: 10px;
      opacity: .7;
      line-height: 1.45;
    }

    @media(max-width:720px) {
      .nova-manual-po-grid,
      .nova-manual-po-item-grid {
        grid-template-columns: repeat(2, minmax(0, 1fr));
      }

      .nova-manual-po-field.full {
        grid-column: 1 / -1;
      }
    }

    @media(max-width:460px) {
      .nova-manual-po {
        padding: 11px;
      }

      .nova-manual-po-grid,
      .nova-manual-po-item-grid { grid-template-columns: 1fr; }
      .nova-manual-po-setup-row>.nova-manual-po-field{flex-basis:100%;min-width:0}

      .nova-manual-po-field.full {
        grid-column: auto;
      }

      .nova-manual-po-totals {
        max-width: none;
      }
    }
  `;

  return (
    <>
      <style>{styles}</style>

      <form
        className="nova-manual-po"
        dir={rtl ? "rtl" : "ltr"}
        onSubmit={submit}
      >
        <h2>{initialOrder ? `${t.editTitle}: ${initialOrder.po_number}` : t.title}</h2>

        {initialOrder && <div className="nova-manual-po-field full"><label>{t.reason} *</label><input value={changeReason} onChange={(event) => setChangeReason(event.target.value)} placeholder={t.reasonHint} minLength={3} maxLength={2000} required /></div>}

        {error && (
          <div className="nova-manual-po-alert error">
            {error}
          </div>
        )}

        {notice && (
          <div className="nova-manual-po-alert success">
            {notice}
          </div>
        )}

        <div className="nova-manual-po-grid nova-manual-po-setup-row">
          <div className="nova-manual-po-field">
            <label>{t.supplier} *</label>
            <input list="nova-po-supplier-options" value={supplierSearch} onChange={(event) => selectSupplierFromSearch(event.target.value)} placeholder={loadingSuppliers ? "..." : t.selectSupplier} disabled={loadingSuppliers} required aria-label={t.supplier}/>
            <datalist id="nova-po-supplier-options">{visibleSuppliers.map((supplier) => <option key={supplier.id} value={[supplier.supplier_code,supplier.name,supplier.email].filter(Boolean).join(" · ")}/>)}</datalist>
            <div className="nova-po-supplier-filters"><select value={supplierStatus} onChange={e=>setSupplierStatus(e.target.value)}><option value="active">{rtl?"النشط فقط":"Active only"}</option><option value="all">{rtl?"كل الموردين":"All vendors"}</option><option value="blocked">{rtl?"الموقوفون":"Blocked"}</option></select>{supplierGroups.length>0&&<select value={supplierGroup} onChange={e=>setSupplierGroup(e.target.value)}><option value="">{rtl?"كل المجموعات":"All groups"}</option>{supplierGroups.map(group=><option key={group} value={group}>{group}</option>)}</select>}</div>
            {supplierId && <span className="nova-manual-po-hint">{rtl?"تم اختيار المورد":"Supplier selected"}: {suppliers.find(s=>String(s.id)===String(supplierId))?.name}</span>}

            {!loadingSuppliers && suppliers.length === 0 && (
              <span className="nova-manual-po-hint">
                {t.noSuppliers}
              </span>
            )}
          </div>

          <div className="nova-manual-po-field">
            <label>{t.currency}</label>
            <select
              value={currency}
              onChange={(event) => setCurrency(event.target.value)}
            >
              {currencies.map(({ code, symbol, name }) => (
                <option key={code} value={code}>
                  {code} — {symbol} — {name}
                </option>
              ))}
            </select>
            <span className="nova-manual-po-hint">
              {t.currencyHint}
            </span>
          </div>

          <div className="nova-manual-po-field">
            <label>{t.project}</label>
            <select value={projectId} onChange={(event) => {
              const id = event.target.value;
              setProjectId(id);
              if (id) setProjectName(projects.find((project) => project.id === id)?.name || "");
            }}>
              <option value="">{rtl ? "بدون ربط بمشروع (اسم نصي)" : "No linked project (legacy text)"}</option>
              {projects.map((project) => <option key={project.id} value={project.id}>{project.code ? project.code + " — " : ""}{project.name}</option>)}
            </select>
            {!projectId && <input
              value={projectName}
              onChange={(event) => setProjectName(event.target.value)}
              placeholder={t.projectPlaceholder}
              maxLength={250}
            />}
          </div>

          <div className="nova-manual-po-field">
            <label>{t.costCenter}</label>
            <input
              value={costCenter}
              onChange={(event) => setCostCenter(event.target.value)}
              placeholder={t.costCenterPlaceholder}
              maxLength={120}
            />
          </div>

          <div className="nova-manual-po-field">
            <label>{t.paymentTerms}</label>
            <select value={paymentTerms} onChange={(event) => setPaymentTerms(event.target.value)}><option value="">{t.paymentPlaceholder}</option>{paymentTermsList.map(term => <option key={term.id} value={term.name}>{term.code ? term.code + " — " : ""}{term.name}{term.description ? " · " + term.description : ""}</option>)}{paymentTerms && !paymentTermsList.some(term => term.name === paymentTerms) && <option value={paymentTerms}>{paymentTerms}</option>}</select>
          </div>

          <div className="nova-manual-po-field">
            <label>{t.deliveryTerms}</label>
            <textarea
              value={deliveryTerms}
              onChange={(event) => setDeliveryTerms(event.target.value)}
              placeholder={t.deliveryPlaceholder}
              maxLength={4000}
            />
          </div>

          <div className="nova-manual-po-field">
            <label>{t.deliveryDays}</label>
            <input
              type="number"
              min="0"
              max="36500"
              step="1"
              value={deliveryDays}
              onChange={(event) => setDeliveryDays(event.target.value)}
            />
          </div>

          <div className="nova-manual-po-field">
            <label>{t.deliveryLocation}</label>
            <input
              value={deliveryLocation}
              onChange={(event) => setDeliveryLocation(event.target.value)}
              maxLength={2000}
            />
          </div>
        </div>

        <h3>{t.items}</h3>

        {items.map((item, index) => (
          <section className="nova-manual-po-item" key={index}>
            <div className="nova-manual-po-item-head">
              <span>{t.items} #{index + 1}</span>

              <button
                type="button"
                className="nova-manual-po-btn danger"
                onClick={() => removeItem(index)}
                disabled={items.length === 1}
              >
                <Trash2 size={13} />
                {t.remove}
              </button>
            </div>

            <div className="nova-manual-po-item-grid">
              <div className="nova-manual-po-field">
                <label>{rtl ? "رقم البند / SKU" : "Item No. / SKU"}</label>
                <input list={"nova-item-options-" + index} value={item.item_no || ""} onChange={event => chooseCatalogItem(index,event.target.value)} placeholder={rtl?"اكتب رقم البند أو الوصف":"Search item number or description"}/>
                <datalist id={"nova-item-options-" + index}>{itemCatalog.map(entry=><option key={entry.id} value={entry.item_no}>{entry.description} · {entry.unit}</option>)}{itemCatalog.map(entry=><option key={entry.id + "-description"} value={entry.description}>{entry.item_no} · {entry.unit}</option>)}</datalist>
                {item.item_no && !item.item_id && <span className="nova-manual-po-hint">{rtl?"بند غير موجود في قائمة المنتوجات":"Item not found in product catalog"} <button type="button" className="nova-manual-po-btn" onClick={()=>quickAddCatalogItem(index)}>{rtl?"إضافة سريعاً":"Quick add"}</button></span>}
              </div>
              <div className="nova-manual-po-field">
                <label>{t.description} *</label>
                <input value={item.item_description} onChange={event => updateItem(index,"item_description",event.target.value)} minLength={2} maxLength={2000} required/>
              </div>

              <div className="nova-manual-po-field">
                <label>{t.category}</label>
                <input
                  value={item.category}
                  readOnly={Boolean(item.item_id)}
                  onChange={(event) =>
                    updateItem(index, "category", event.target.value)
                  }
                  placeholder={t.categoryPlaceholder}
                  maxLength={120}
                  list="nova-po-categories"
                />
              </div>

              <div className="nova-manual-po-field">
                <label>{t.specification}</label>
                <input
                  value={item.specification}
                  onChange={(event) =>
                    updateItem(index, "specification", event.target.value)
                  }
                  maxLength={2000}
                />
              </div>

              <div className="nova-manual-po-field">
                <label>{t.quantity} *</label>
                <input
                  type="number"
                  min="0.0001"
                  step="0.0001"
                  value={item.quantity}
                  onChange={(event) =>
                    updateItem(index, "quantity", event.target.value)
                  }
                  required
                />
              </div>

              <div className="nova-manual-po-field">
                <label>{t.unit} *</label>
                <input
                  value={item.unit}
                  onChange={(event) =>
                    updateItem(index, "unit", event.target.value)
                  }
                  maxLength={30}
                  required
                />
              </div>

              <div className="nova-manual-po-field">
                <label>{t.unitPrice} *</label>
                <input
                  type="number"
                  min="0"
                  step="0.0001"
                  value={item.unit_price}
                  onChange={(event) =>
                    updateItem(index, "unit_price", event.target.value)
                  }
                  required
                />
              </div>

              <div className="nova-manual-po-field full">
                <label>{t.notes}</label>
                <input
                  value={item.notes}
                  onChange={(event) =>
                    updateItem(index, "notes", event.target.value)
                  }
                  maxLength={2000}
                />
              </div>
            </div>

            <div className="nova-manual-po-total-row">
              <span>{t.unitPrice}</span>
              <strong>
                {formatMoney(
                  Number(item.quantity || 0) *
                    Number(item.unit_price || 0),
                  currency
                )}
              </strong>
            </div>
          </section>
        ))}

        <datalist id="nova-po-categories">
          <option value="Steel" />
          <option value="Civil" />
          <option value="Mechanical" />
          <option value="Electrical" />
          <option value="Consumables" />
          <option value="Equipment" />
          <option value="Services" />
          <option value="General" />
        </datalist>

        <button
          type="button"
          className="nova-manual-po-btn"
          onClick={addItem}
        >
          <Plus size={14} />
          {t.addItem}
        </button>

        <div className="nova-manual-po-totals">
          <div className="nova-manual-po-total-row">
            <span>{t.subtotal}</span>
            <strong>{formatMoney(subtotal, currency)}</strong>
          </div>

          <div className="nova-manual-po-total-row">
            <label htmlFor="manual-po-tax">{t.tax}</label>
            <input
              id="manual-po-tax"
              type="number"
              min="0"
              step="0.0001"
              value={taxAmount}
              onChange={(event) => setTaxAmount(event.target.value)}
            />
          </div>

          <div className="nova-manual-po-total-row">
            <label htmlFor="manual-po-discount">{t.discount}</label>
            <input
              id="manual-po-discount"
              type="number"
              min="0"
              step="0.0001"
              value={discountAmount}
              onChange={(event) => setDiscountAmount(event.target.value)}
            />
          </div>

          <div className="nova-manual-po-total-row final">
            <span>{t.total}</span>
            <strong>{formatMoney(total, currency)}</strong>
          </div>
        </div>

        <div className="nova-manual-po-actions" style={{ marginTop: 14 }}>
          {onCancel && (
            <button
              type="button"
              className="nova-manual-po-btn"
              onClick={onCancel}
              disabled={saving}
            >
              <X size={13} />
              {t.cancel}
            </button>
          )}

          <button
            type="submit"
            className="nova-manual-po-btn primary"
            disabled={
              saving ||
              loadingSuppliers ||
              suppliers.length === 0 ||
              total < 0
            }
          >
            <Save size={13} />
            {saving ? t.saving : t.save}
          </button>
        </div>
      </form>
    </>
  );
}
