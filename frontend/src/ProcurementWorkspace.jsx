import { useEffect, useMemo, useState } from "react";
import DocumentActionBar from "./DocumentActionBar";
import { openDocumentWindow } from "./documentPrint";
import {
  AlertCircle,
  CheckCircle2,
  ClipboardList,
  Plus,
  RefreshCw,
  Send,
  Truck,
  Trash2,
  Search,
  CalendarDays,
  Package,
  ChevronLeft,
  X,
  Eye,
} from "lucide-react";
import {
  getSuppliers,
  createSupplier,
  getPurchaseRequests,
  createPurchaseRequest,
  approvePurchaseRequest,
  rejectPurchaseRequest,
  getPurchaseApprovalPolicies,
  createPurchaseApprovalPolicy,
  deactivatePurchaseApprovalPolicy,
} from "./services/api";
import RFQComposer from "./RFQComposer";
import AISmartSearch, { matchesSmartFilters } from "./AISmartSearch";

const text = {
  ar: {
    title: "إدارة المشتريات", subtitle: "الموردون وطلبات الشراء",
    suppliers: "الموردون", requests: "طلبات الشراء",
    addSupplier: "إضافة مورد", newRequest: "طلب شراء جديد",
    name: "اسم المورد", code: "رمز المورد",
    country: "الدولة (رمز من حرفين)", email: "البريد الإلكتروني",
    phone: "الهاتف", whatsapp: "واتساب", address: "العنوان",
    notes: "ملاحظات", saveSupplier: "حفظ المورد",
    supplierEmpty: "لا يوجد موردون بعد.",
    supplierHint: "أضف موردي شركتك للبدء في تنظيم قاعدة الموردين.",
    requestEmpty: "لا توجد طلبات شراء بعد.",
    requestHint: "أنشئ طلب شراء لتوثيق احتياج قسمك.",
    department: "القسم / المشروع", description: "وصف الطلب",
    priority: "الأولوية", low: "منخفضة", normal: "عادية",
    high: "عالية", urgent: "عاجلة",
    requiredDate: "تاريخ الحاجة", items: "الأصناف المطلوبة",
    item: "وصف الصنف", specification: "المواصفات",
    quantity: "الكمية", unit: "الوحدة",
    unitPrice: "السعر التقديري للوحدة", addItem: "إضافة صنف",
    remove: "حذف", saveRequest: "إنشاء طلب الشراء",
    status: "الحالة", created: "تاريخ الإنشاء",
    draft: "مسودة", submitted: "مرسل", approved: "معتمد",
    rejected: "مرفوض", cancelled: "ملغى", pending_approval: "بانتظار الموافقات",
    refresh: "تحديث", loading: "جارٍ تحميل البيانات...",
    saving: "جارٍ الحفظ...", supplierSaved: "تمت إضافة المورد بنجاح.",
    requestSaved: "تم إنشاء طلب الشراء بنجاح.",
    loadError: "تعذر تحميل البيانات. حاول التحديث.",
    saveError: "تعذر حفظ البيانات. تحقق من الحقول وحاول مجدداً.",
    supplierRequired: "اسم المورد مطلوب (حرفان على الأقل).",
    itemsRequired: "أكمل وصف الصنف والكمية والوحدة لكل صنف.",
    itemCount: "عدد الأصناف", active: "نشط", company: "الشركة",
    search: "ابحث برقم الطلب أو المورد أو الجهة...", 
    allStatuses: "جميع الحالات", noResults: "لا توجد نتائج مطابقة.",
    clearSearch: "مسح البحث", showing: "الطلبات المعروضة",
    requestNumber: "رقم الطلب", details: "تفاصيل الطلب",
    noDepartment: "غير محدد", currency: "العملة",
    cancel: "إلغاء", close: "إغلاق",
    projectName: "اسم المشروع", approvalMatrix: "مصفوفة الموافقات", addPolicy: "إضافة قاعدة موافقات", policyName: "اسم القاعدة", minAmount: "من مبلغ", maxAmount: "إلى مبلغ (اختياري)", firstApprover: "المعتمد الأول", secondApprover: "المعتمد الثاني (اختياري)", managerRole: "مدير المشتريات", adminRole: "مدير الشركة", savePolicy: "حفظ القاعدة", policySaved: "تم حفظ قاعدة الموافقات.", deactivate: "تعطيل", approvalStep: "مرحلة الموافقة", stepOf: "من", policyHint: "تُطابق القواعد حسب القسم والمشروع والعملة والقيمة التقديرية. تُنفذ الموافقات بالتسلسل.",
    preview: "معاينة", supplierDetails: "تفاصيل المورد", requestDetails: "تفاصيل طلب الشراء", supplierInfo: "بيانات المورد", itemDetails: "تفاصيل الأصناف", requiredBy: "تاريخ الحاجة",
  },
  fr: {
    title: "Gestion des achats", subtitle: "Fournisseurs et demandes d'achat",
    suppliers: "Fournisseurs", requests: "Demandes d'achat",
    addSupplier: "Ajouter un fournisseur", newRequest: "Nouvelle demande",
    name: "Nom du fournisseur", code: "Code fournisseur",
    country: "Pays (code à deux lettres)", email: "E-mail",
    phone: "Téléphone", whatsapp: "WhatsApp", address: "Adresse",
    notes: "Notes", saveSupplier: "Enregistrer",
    supplierEmpty: "Aucun fournisseur.",
    supplierHint: "Ajoutez les fournisseurs de votre entreprise.",
    requestEmpty: "Aucune demande d'achat.",
    requestHint: "Créez une demande pour enregistrer un besoin.",
    department: "Département / Projet", description: "Description",
    priority: "Priorité", low: "Basse", normal: "Normale",
    high: "Haute", urgent: "Urgente",
    requiredDate: "Date souhaitée", items: "Articles demandés",
    item: "Description de l'article", specification: "Spécification",
    quantity: "Quantité", unit: "Unité",
    unitPrice: "Prix unitaire estimé", addItem: "Ajouter un article",
    remove: "Supprimer", saveRequest: "Créer la demande",
    status: "Statut", created: "Créée le",
    draft: "Brouillon", submitted: "Envoyée", approved: "Approuvée",
    rejected: "Rejetée", cancelled: "Annulée", pending_approval: "En attente d’approbations",
    refresh: "Actualiser", loading: "Chargement...",
    saving: "Enregistrement...", supplierSaved: "Fournisseur ajouté.",
    requestSaved: "Demande créée.",
    loadError: "Impossible de charger les données. Actualisez la page.",
    saveError: "Enregistrement impossible. Vérifiez les champs.",
    supplierRequired: "Le nom du fournisseur est obligatoire (2 caractères minimum).",
    itemsRequired: "Complétez la description, la quantité et l'unité de chaque article.",
    itemCount: "Articles", active: "Actif", company: "Entreprise",
    search: "Rechercher par numéro, fournisseur ou entité...", 
    allStatuses: "Tous les statuts", noResults: "Aucun résultat correspondant.",
    clearSearch: "Effacer", showing: "Demandes affichées",
    requestNumber: "Numéro", details: "Détails",
    noDepartment: "Non défini", currency: "Devise",
    cancel: "Annuler", close: "Fermer",
    projectName: "Nom du projet", approvalMatrix: "Matrice d’approbation", addPolicy: "Ajouter une règle", policyName: "Nom de la règle", minAmount: "Montant minimum", maxAmount: "Montant maximum (facultatif)", firstApprover: "Premier approbateur", secondApprover: "Deuxième approbateur (facultatif)", managerRole: "Responsable des achats", adminRole: "Administrateur de l’entreprise", savePolicy: "Enregistrer la règle", policySaved: "Règle enregistrée.", deactivate: "Désactiver", approvalStep: "Étape d’approbation", stepOf: "sur", policyHint: "Les règles correspondent au département, au projet, à la devise et au montant estimé. Les validations sont séquentielles.",
    preview: "Aperçu", supplierDetails: "Détails du fournisseur", requestDetails: "Détails de la demande", supplierInfo: "Informations fournisseur", itemDetails: "Détails des articles", requiredBy: "Date souhaitée",
  },
  en: {
    title: "Procurement management", subtitle: "Manage suppliers and purchase requests",
    suppliers: "Suppliers", requests: "Purchase requests",
    addSupplier: "Add supplier", newRequest: "New purchase request",
    name: "Supplier name", code: "Supplier code",
    country: "Country (2-letter code)", email: "Email",
    phone: "Phone", whatsapp: "WhatsApp", address: "Address",
    notes: "Notes", saveSupplier: "Save supplier",
    supplierEmpty: "No suppliers yet.",
    supplierHint: "Add your company suppliers to build the supplier directory.",
    requestEmpty: "No purchase requests yet.",
    requestHint: "Create a request to record a department requirement.",
    department: "Department / Project", description: "Request description",
    priority: "Priority", low: "Low", normal: "Normal",
    high: "High", urgent: "Urgent",
    requiredDate: "Required date", items: "Requested items",
    item: "Item description", specification: "Specification",
    quantity: "Quantity", unit: "Unit",
    unitPrice: "Estimated unit price", addItem: "Add item",
    remove: "Remove", saveRequest: "Create purchase request",
    status: "Status", created: "Created",
    draft: "Draft", submitted: "Submitted", approved: "Approved",
    rejected: "Rejected", cancelled: "Cancelled", pending_approval: "Pending approvals",
    refresh: "Refresh", loading: "Loading data...",
    saving: "Saving...", supplierSaved: "Supplier added successfully.",
    requestSaved: "Purchase request created successfully.",
    loadError: "Could not load data. Please refresh.",
    saveError: "Could not save the data. Check the fields and try again.",
    supplierRequired: "Supplier name is required (at least 2 characters).",
    itemsRequired: "Complete the description, quantity and unit for each item.",
    itemCount: "Items", active: "Active", company: "Company",
    search: "Search by request number, supplier or entity...", 
    allStatuses: "All statuses", noResults: "No matching results.",
    clearSearch: "Clear search", showing: "Requests shown",
    requestNumber: "Request number", details: "Request details",
    noDepartment: "Not specified", currency: "Currency",
    cancel: "Cancel", close: "Close",
    projectName: "Project name", approvalMatrix: "Approval matrix", addPolicy: "Add approval rule", policyName: "Rule name", minAmount: "Minimum amount", maxAmount: "Maximum amount (optional)", firstApprover: "First approver", secondApprover: "Second approver (optional)", managerRole: "Procurement manager", adminRole: "Company administrator", savePolicy: "Save rule", policySaved: "Approval rule saved.", deactivate: "Deactivate", approvalStep: "Approval step", stepOf: "of", policyHint: "Rules match department, project, currency and estimated amount. Approvals run sequentially.",
    preview: "Preview", supplierDetails: "Supplier details", requestDetails: "Purchase request details", supplierInfo: "Supplier information", itemDetails: "Item details", requiredBy: "Required by",
  },
};

const blankSupplier = () => ({
  supplier_code: "", name: "", country: "", email: "",
  phone: "", whatsapp: "", address: "", notes: "",
});

const blankItem = () => ({
  item_description: "", specification: "", quantity: "1",
  unit: "pcs", estimated_unit_price: "", notes: "",
});

const formatDate = (value, language) => {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  const locale = language === "ar" ? "ar" : language === "fr" ? "fr-FR" : "en";
  return new Intl.DateTimeFormat(locale, { dateStyle: "medium" }).format(date);
};

const statusClass = (status) => {
  const map = {
    draft: "draft",
    submitted: "submitted",
    pending_approval: "submitted",
    approved: "approved",
    rejected: "rejected",
    cancelled: "cancelled",
  };
  return map[String(status || "").toLowerCase()] || "draft";
};

const priorityClass = (priority) => {
  const map = {
    low: "low",
    normal: "normal",
    high: "high",
    urgent: "urgent",
  };
  return map[String(priority || "").toLowerCase()] || "normal";
};

export default function ProcurementWorkspace({ company, language = "ar", requestsOnly = false }) {
  const t = text[language] || text.ar;
  const rtl = language === "ar";

  const [tab, setTab] = useState("requests");
  const [suppliers, setSuppliers] = useState([]);
  const [requests, setRequests] = useState([]);
  const [approvalPolicies, setApprovalPolicies] = useState([]);
  const [policyFormOpen, setPolicyFormOpen] = useState(false);
  const [policyForm, setPolicyForm] = useState({ name: "", department: "", project_name: "", currency: company?.currency || "AED", min_amount: "0", max_amount: "", first_role: "procurement_manager", second_role: "company_admin", priority: "0" });
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [supplierFormOpen, setSupplierFormOpen] = useState(false);
  const [requestFormOpen, setRequestFormOpen] = useState(false);
  const [supplier, setSupplier] = useState(blankSupplier);
  const [searchTerm, setSearchTerm] = useState("");
  const [smartFilters, setSmartFilters] = useState({});
  const [requestFiltersOpen, setRequestFiltersOpen] = useState(false);
  const [requestFilters, setRequestFilters] = useState(() => {
    try { return JSON.parse(localStorage.getItem("nova-request-filters") || "{}"); }
    catch { return {}; }
  });
  const [statusFilter, setStatusFilter] = useState("all");
  const [previewRecord, setPreviewRecord] = useState(null);
  const [selectedRequestId, setSelectedRequestId] = useState("");

  const [request, setRequest] = useState({
    department: "",
    project_name: "",
    description: "",
    priority: "normal",
    required_date: "",
  });

  const [items, setItems] = useState([blankItem()]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  async function loadCurrentTab() {
    if (!company?.id) return;

    setLoading(true);
    setError("");

    try {
      if (!requestsOnly && tab === "suppliers") {
        const result = await getSuppliers(company.id);
        setSuppliers(Array.isArray(result) ? result : []);
      } else {
        const [requestResult, policyResult] = await Promise.all([getPurchaseRequests(company.id), getPurchaseApprovalPolicies(company.id)]);
        setRequests(Array.isArray(requestResult) ? requestResult : []);
        setApprovalPolicies(Array.isArray(policyResult) ? policyResult : []);
      }
    } catch (err) {
      setError(err.message || t.loadError);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (requestsOnly && tab !== "requests") setTab("requests");
    loadCurrentTab();
  }, [company?.id, tab, requestsOnly]);
  useEffect(() => {
    try { localStorage.setItem("nova-request-filters", JSON.stringify(requestFilters)); } catch {}
  }, [requestFilters]);

  const filteredRequests = useMemo(() => {
    const term = searchTerm.trim().toLowerCase();

    return requests.filter((item) => {
      if (!matchesSmartFilters(item, smartFilters)) return false;
      const matchesStatus =
        statusFilter === "all" ||
        String(item.status || "").toLowerCase() === statusFilter;

      const searchable = [
        item.request_number,
        item.purchase_order_number,
        item.po_number,
        item.department,
        item.description,
        item.priority,
        item.supplier_name,
        item.supplier_name_snapshot,
        item.organization_name,
        item.requested_for,
        item.requester_name,
        item.project_name,
        item.project_subcontractor,
        item.project?.name,
        item.supplier?.name,
        item.supplier?.company_name,
        ...(item.items || []).flatMap((line) => [line.item_description, line.specification]),
      ].filter(Boolean).join(" ").toLocaleLowerCase();
      const fieldMatches = [
        ["number", item.request_number || item.purchase_order_number || item.po_number],
        ["vendor", item.supplier_name || item.supplier_name_snapshot || item.supplier?.name || item.supplier?.company_name || item.organization_name],
        ["project", item.project_name || item.project_subcontractor || item.project?.name || item.requested_for],
      ].every(([key,value]) => !requestFilters[key] || String(value || "").normalize("NFKC").toLocaleLowerCase().includes(String(requestFilters[key]).normalize("NFKC").toLocaleLowerCase()));
      return matchesStatus && fieldMatches && (!term || searchable.includes(term));
    });
  }, [requests, searchTerm, statusFilter, requestFilters, smartFilters]);

  const selectedRequest = filteredRequests.find((item) => String(item.id) === String(selectedRequestId));

  function printSelectedRequest(autoPrint) {
    if (!selectedRequest) return;
    const item = selectedRequest;
    openDocumentWindow({
      title: (item.request_number || t.requestNumber) + " — " + t.requestDetails,
      language,
      autoPrint,
      fields: [[t.requestNumber, item.request_number || item.id], [t.status, t[item.status] || item.status], [t.department, item.department || t.noDepartment], [t.projectName, item.project_name], [t.priority, t[item.priority] || item.priority], [t.created, formatDate(item.created_at, language)], [t.requiredBy, formatDate(item.required_date, language)], [t.description, item.description || "—"]],
      columns: [t.item, t.specification, t.quantity, t.unit, t.unitPrice],
      rows: (item.items || []).map((line) => [line.item_description, line.specification, line.quantity, line.unit, line.estimated_unit_price ?? "—"]),
    });
  }

  function setSupplierField(field, value) {
    setSupplier((current) => ({ ...current, [field]: value }));
  }

  function setRequestField(field, value) {
    setRequest((current) => ({ ...current, [field]: value }));
  }

  function setItemField(index, field, value) {
    setItems((current) =>
      current.map((item, i) =>
        i === index ? { ...item, [field]: value } : item
      )
    );
  }

  function resetSupplierForm() {
    setSupplier(blankSupplier());
    setSupplierFormOpen(false);
  }

  function resetRequestForm() {
    setRequest({
      department: "",
      project_name: "",
      description: "",
      priority: "normal",
      required_date: "",
    });
    setItems([blankItem()]);
    setRequestFormOpen(false);
  }

  async function submitSupplier(event) {
    event.preventDefault();
    setError("");
    setNotice("");

    if (supplier.name.trim().length < 2) {
      setError(t.supplierRequired);
      return;
    }

    setSaving(true);

    try {
      await createSupplier(company.id, supplier);
      resetSupplierForm();
      await loadCurrentTab();
      setNotice(t.supplierSaved);
    } catch (err) {
      setError(err.message || t.saveError);
    } finally {
      setSaving(false);
    }
  }

  async function submitRequest(event) {
    event.preventDefault();
    setError("");
    setNotice("");

    const valid =
      items.length > 0 &&
      items.every(
        (item) =>
          item.item_description.trim().length >= 2 &&
          Number(item.quantity) > 0 &&
          item.unit.trim().length > 0 &&
          (item.estimated_unit_price === "" ||
            Number(item.estimated_unit_price) >= 0)
      );

    if (!valid) {
      setError(t.itemsRequired);
      return;
    }

    setSaving(true);

    try {
      await createPurchaseRequest(company.id, {
        ...request,
        items: items.map((item) => ({
          ...item,
          quantity: Number(item.quantity),
          currency: company.currency || "AED",
        })),
      });

      resetRequestForm();
      await loadCurrentTab();
      setNotice(t.requestSaved);
    } catch (err) {
      setError(err.message || t.saveError);
    } finally {
      setSaving(false);
    }
  }

  async function submitApprovalPolicy(event) {
    event.preventDefault();
    setError(""); setNotice("");
    const roles = [policyForm.first_role, policyForm.second_role].filter(Boolean);
    if (!policyForm.name.trim() || !roles.length || new Set(roles).size !== roles.length) {
      setError(t.saveError); return;
    }
    setSaving(true);
    try {
      await createPurchaseApprovalPolicy(company.id, {
        name: policyForm.name, department: policyForm.department, project_name: policyForm.project_name,
        currency: policyForm.currency, min_amount: policyForm.min_amount, max_amount: policyForm.max_amount,
        approval_roles: roles, priority: policyForm.priority,
      });
      setPolicyFormOpen(false);
      setPolicyForm({ name: "", department: "", project_name: "", currency: company?.currency || "AED", min_amount: "0", max_amount: "", first_role: "procurement_manager", second_role: "company_admin", priority: "0" });
      const refreshed = await getPurchaseApprovalPolicies(company.id);
      setApprovalPolicies(Array.isArray(refreshed) ? refreshed : []);
      setNotice(t.policySaved);
    } catch (err) { setError(err.message || t.saveError); }
    finally { setSaving(false); }
  }

  async function disableApprovalPolicy(policyId) {
    setSaving(true); setError(""); setNotice("");
    try {
      await deactivatePurchaseApprovalPolicy(company.id, policyId);
      const refreshed = await getPurchaseApprovalPolicies(company.id);
      setApprovalPolicies(Array.isArray(refreshed) ? refreshed : []);
    } catch (err) { setError(err.message || t.saveError); }
    finally { setSaving(false); }
  }

  const styles = `
    .nova-proc{margin:24px 0;padding-bottom:20px;color:var(--text-color,inherit)}
    .nova-proc *{box-sizing:border-box}
    .nova-proc-head{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:18px}
    .nova-proc-head h2{font-size:21px;margin:0 0 5px;font-weight:800}
    .nova-proc-head p{font-size:13px;opacity:.7;margin:0;line-height:1.6}
    .nova-proc-tabs,.nova-proc-actions{display:flex;gap:8px;flex-wrap:wrap}
    .nova-proc-tabs{margin:16px 0;border-bottom:1px solid var(--border-color,rgba(130,130,150,.2));padding-bottom:10px}
    .nova-proc-btn{border:1px solid var(--border-color,rgba(130,130,150,.25));border-radius:10px;padding:10px 14px;background:var(--card-bg,rgba(120,120,140,.06));color:inherit;font:inherit;font-size:13px;font-weight:700;display:inline-flex;align-items:center;justify-content:center;gap:7px;cursor:pointer;transition:.2s}
    .nova-proc-btn:hover{border-color:#7561dc;transform:translateY(-1px)}
    .nova-proc-btn.active,.nova-proc-btn.primary{background:#6752d5;color:white;border-color:#6752d5}
    .nova-proc-btn:disabled{opacity:.55;cursor:wait;transform:none}
    .nova-proc-panel,.nova-proc-card{border:1px solid var(--border-color,rgba(130,130,150,.22));background:var(--card-bg,rgba(120,120,140,.04));border-radius:15px;padding:17px;margin:12px 0}
    .nova-proc-panel h3{font-size:16px;margin:0 0 14px}
    .nova-proc-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
    .nova-proc-field{display:flex;flex-direction:column;gap:6px;min-width:0}
    .nova-proc-field.full{grid-column:1/-1}
    .nova-proc-field label{font-size:12px;font-weight:700}
    .nova-proc-field input,.nova-proc-field textarea,.nova-proc-field select,.nova-proc-search input{width:100%;padding:11px 12px;border:1px solid var(--border-color,rgba(130,130,150,.3));border-radius:9px;background:var(--input-bg,transparent);color:inherit;font:inherit;font-size:13px;outline:none}
    .nova-proc-field input:focus,.nova-proc-field textarea:focus,.nova-proc-field select:focus,.nova-proc-search input:focus{border-color:#7561dc;box-shadow:0 0 0 3px rgba(103,82,213,.12)}
    .nova-proc-field textarea{min-height:65px;resize:vertical}
    .nova-proc-bar{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin:12px 0}
    .nova-proc-muted{font-size:12px;opacity:.72;line-height:1.6}
    .nova-proc-card{padding:16px 18px;transition:border-color .2s,transform .2s}
    .nova-proc-card:hover{border-color:rgba(103,82,213,.5);transform:translateY(-1px)}
    .nova-proc-card-top{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:wrap}
    .nova-proc-card-title{font-size:15px;font-weight:800;display:block;margin-bottom:5px;overflow-wrap:anywhere}
    .nova-proc-reference{font-size:11px;opacity:.65;direction:ltr;display:inline-block}
    .nova-proc-meta{display:flex;gap:8px 16px;flex-wrap:wrap;margin-top:12px}
    .nova-proc-meta span{font-size:12px;opacity:.76}
    .nova-proc-tag{display:inline-flex;align-items:center;gap:5px;padding:5px 10px;border-radius:20px;font-size:11px;font-weight:800;white-space:nowrap}
    .nova-proc-tag.draft{background:rgba(130,130,145,.14);color:#92929f}
    .nova-proc-tag.submitted{background:rgba(49,130,246,.13);color:#4c94f0}
    .nova-proc-tag.approved{background:rgba(35,165,110,.13);color:#27a879}
    .nova-proc-tag.rejected{background:rgba(220,65,65,.13);color:#e36b6b}
    .nova-proc-tag.cancelled{background:rgba(130,130,145,.14);color:#92929f}
    .nova-proc-priority{font-weight:800}
    .nova-proc-priority.urgent{color:#e05252}
    .nova-proc-priority.high{color:#df9635}
    .nova-proc-priority.normal{color:#3995d6}
    .nova-proc-priority.low{color:#28a879}
    .nova-proc-searchbar{display:grid;grid-template-columns:minmax(0,1fr) 190px;gap:10px;margin:14px 0}
    .nova-proc-search{position:relative;min-width:0}
    .nova-proc-search input{padding-inline-start:38px}
    .nova-proc-search svg{position:absolute;top:50%;inset-inline-start:12px;transform:translateY(-50%);opacity:.55}
    .nova-proc-filter{width:100%;padding:10px;border:1px solid var(--border-color,rgba(130,130,150,.3));border-radius:9px;background:var(--card-bg,transparent);color:inherit;font:inherit;font-size:13px}
    .nova-proc-count{font-size:12px;opacity:.7}
    .nova-proc-request-filters{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:10px;align-items:end;padding:12px;border:1px solid #D1D5DB;border-radius:4px;margin:8px 0}
    .nova-proc-request-filters label{display:flex;flex-direction:column;gap:5px;font-size:11px;min-width:0}
    .nova-proc-request-filters label div{position:relative}
    .nova-proc-request-filters label svg{position:absolute;top:50%;inset-inline-start:10px;transform:translateY(-50%);opacity:.55}
     .nova-proc-request-filters input{height:40px;width:100%;min-width:0;padding:0 10px;padding-inline-start:32px;border:1px solid #D1D5DB;border-radius:4px;background:transparent;color:inherit;font:inherit}
    .nova-proc-request-filters input::placeholder{color:#9CA3AF}
    .nova-proc-search input{height:40px;border:1px solid #D1D5DB;border-radius:4px}
    .nova-proc-search input::placeholder{color:#9CA3AF}
    .nova-proc-spinner{display:inline-block;width:14px;height:14px;border:2px solid currentColor;border-right-color:transparent;border-radius:50%;animation:nova-proc-spin .7s linear infinite;vertical-align:middle}
    @keyframes nova-proc-spin{to{transform:rotate(360deg)}}
    .nova-proc-empty{text-align:center;padding:32px 12px}
    .nova-proc-empty h3{margin:8px 0}
    .nova-proc-alert{display:flex;gap:8px;padding:11px 13px;border-radius:10px;margin:12px 0;font-size:13px;line-height:1.6}
    .nova-proc-alert.error{color:#e36b6b;background:rgba(220,65,65,.1)}
    .nova-proc-alert.success{color:#31ae7b;background:rgba(35,165,110,.1)}
    .nova-proc-item{border:1px dashed var(--border-color,rgba(130,130,150,.3));border-radius:11px;padding:12px;margin:12px 0}
    .nova-proc-item-grid{display:grid;grid-template-columns:2fr 1fr 1fr 1fr;gap:9px}
    .nova-proc-item-head{display:flex;justify-content:space-between;align-items:center;gap:8px;font-size:13px;font-weight:700;margin-bottom:10px}
    .nova-proc-delete{border:0;background:transparent;color:#e36b6b;font:inherit;font-size:12px;cursor:pointer}
    .nova-proc-item-list{border-top:1px solid var(--border-color,rgba(130,130,150,.16));margin-top:12px;padding-top:9px;display:flex;gap:7px;flex-wrap:wrap}
    .nova-proc-item-chip{font-size:11px;padding:5px 9px;border-radius:7px;background:rgba(130,130,150,.09);opacity:.85}
    .nova-proc-clear{border:0;background:transparent;color:#8d7ce2;font:inherit;font-size:12px;cursor:pointer;padding:5px}
    .nova-proc-preview{position:fixed;inset:0;z-index:9999;background:rgba(10,12,20,.62);display:flex;align-items:center;justify-content:center;padding:18px}
    .nova-proc-preview-dialog{width:min(760px,100%);max-height:88vh;overflow:auto;background:var(--card-bg,#fff);color:var(--text-color,inherit);border:1px solid var(--border-color,rgba(130,130,150,.25));border-radius:15px;box-shadow:0 20px 70px rgba(0,0,0,.3)}
    .nova-proc-preview-head{position:sticky;top:0;z-index:1;display:flex;align-items:center;justify-content:space-between;gap:12px;padding:14px 17px;background:var(--card-bg,#fff);border-bottom:1px solid var(--border-color,rgba(130,130,150,.2))}
    .nova-proc-preview-head h3{font-size:15px;margin:0}
    .nova-proc-preview-close{border:0;background:transparent;color:inherit;cursor:pointer;padding:5px;display:flex}
    .nova-proc-preview-body{padding:16px}
    .nova-proc-preview-section{margin:0 0 16px}
    .nova-proc-preview-section h4{font-size:12px;margin:0 0 10px;opacity:.75}
    .nova-proc-preview-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
    .nova-proc-preview-field{min-width:0;padding:9px 10px;border:1px solid var(--border-color,rgba(130,130,150,.18));border-radius:9px}
    .nova-proc-preview-label{font-size:10px;opacity:.65;margin-bottom:4px}
    .nova-proc-preview-value{font-size:12px;overflow-wrap:anywhere;white-space:pre-wrap}
    .nova-proc-preview-table{width:100%;border-collapse:collapse;font-size:11px}
    .nova-proc-preview-table th,.nova-proc-preview-table td{padding:8px;text-align:start;border-bottom:1px solid var(--border-color,rgba(130,130,150,.18));vertical-align:top}
    .nova-proc-preview-actions{display:flex;justify-content:flex-end;padding:0 16px 15px}
    @media(max-width:520px){.nova-proc-preview-grid{grid-template-columns:1fr}.nova-proc-preview{padding:8px}.nova-proc-preview-dialog{max-height:94vh}}
    @media(max-width:700px){
      .nova-proc-grid{grid-template-columns:1fr}
      .nova-proc-field.full{grid-column:auto}
      .nova-proc-item-grid{grid-template-columns:1fr 1fr}
      .nova-proc-searchbar{grid-template-columns:1fr}
      .nova-proc-head h2{font-size:19px}
      .nova-proc-card{padding:14px}
    }
    @media(max-width:430px){.nova-proc-item-grid{grid-template-columns:1fr}.nova-proc-btn{padding:9px 11px}}
  `;

  return (
    <>
      <style>{styles}</style>

      <section className="nova-proc" dir={rtl ? "rtl" : "ltr"}>
        <DocumentActionBar language={language} selectedLabel={selectedRequest ? (selectedRequest.request_number || t.requestNumber + " #" + selectedRequest.id) : ""} onView={selectedRequest ? () => setPreviewRecord({ type: "request", data: selectedRequest }) : undefined} onDownload={selectedRequest ? () => printSelectedRequest(true) : undefined} onPrint={selectedRequest ? () => printSelectedRequest(true) : undefined} />
        {!requestsOnly && <div className="nova-proc-head">
          <div>
            <h2>{t.title}</h2>
            <p>{t.subtitle} · {company.name}</p>
          </div>

          <button
            type="button"
            className="nova-proc-btn"
            onClick={loadCurrentTab}
            disabled={loading}
          >
            <RefreshCw size={15} />
            {t.refresh}
          </button>
        </div>}

        {!requestsOnly && <div className="nova-proc-tabs">
          <button
            type="button"
            className={`nova-proc-btn ${tab === "requests" ? "active" : ""}`}
            onClick={() => {
              setTab("requests");
              setError("");
              setNotice("");
            }}
          >
            <ClipboardList size={15} />
            {t.requests}
          </button>

          <button
            type="button"
            className={`nova-proc-btn ${tab === "suppliers" ? "active" : ""}`}
            onClick={() => {
              setTab("suppliers");
              setError("");
              setNotice("");
            }}
          >
            <Truck size={15} />
            {t.suppliers}
          </button>
        </div>}

        {error && (
          <div className="nova-proc-alert error">
            <AlertCircle size={17} />
            <span>{error}</span>
          </div>
        )}

        {notice && (
          <div className="nova-proc-alert success">
            <CheckCircle2 size={17} />
            <span>{notice}</span>
          </div>
        )}

        {tab === "suppliers" ? (
          <>
            <div className="nova-proc-bar">
              <span className="nova-proc-muted">
                {suppliers.length} · {t.suppliers}
              </span>

              <button
                type="button"
                className="nova-proc-btn primary"
                onClick={() => setSupplierFormOpen((value) => !value)}
              >
                <Plus size={15} />
                {t.addSupplier}
              </button>
            </div>

            {supplierFormOpen && (
              <form className="nova-proc-panel" onSubmit={submitSupplier}>
                <h3>{t.addSupplier}</h3>

                <div className="nova-proc-grid">
                  <div className="nova-proc-field">
                    <label>{t.name} *</label>
                    <input value={supplier.name} onChange={(e) => setSupplierField("name", e.target.value)} minLength={2} maxLength={200} required />
                  </div>
                  <div className="nova-proc-field">
                    <label>{t.code}</label>
                    <input value={supplier.supplier_code} onChange={(e) => setSupplierField("supplier_code", e.target.value)} maxLength={60} />
                  </div>
                  <div className="nova-proc-field">
                    <label>{t.country}</label>
                    <input value={supplier.country} onChange={(e) => setSupplierField("country", e.target.value.toUpperCase())} maxLength={2} placeholder="AE" />
                  </div>
                  <div className="nova-proc-field">
                    <label>{t.email}</label>
                    <input type="email" value={supplier.email} onChange={(e) => setSupplierField("email", e.target.value)} maxLength={254} />
                  </div>
                  <div className="nova-proc-field">
                    <label>{t.phone}</label>
                    <input type="tel" value={supplier.phone} onChange={(e) => setSupplierField("phone", e.target.value)} maxLength={40} />
                  </div>
                  <div className="nova-proc-field">
                    <label>{t.whatsapp}</label>
                    <input type="tel" value={supplier.whatsapp} onChange={(e) => setSupplierField("whatsapp", e.target.value)} maxLength={40} />
                  </div>
                  <div className="nova-proc-field full">
                    <label>{t.address}</label>
                    <input value={supplier.address} onChange={(e) => setSupplierField("address", e.target.value)} />
                  </div>
                  <div className="nova-proc-field full">
                    <label>{t.notes}</label>
                    <textarea value={supplier.notes} onChange={(e) => setSupplierField("notes", e.target.value)} />
                  </div>
                </div> 
                                <div className="nova-proc-bar">
                  <button type="button" className="nova-proc-btn" onClick={resetSupplierForm}>{t.cancel}</button>
                  <button type="submit" className="nova-proc-btn primary" disabled={saving}>
                    <Plus size={15} /> {saving ? t.saving : t.saveSupplier}
                  </button>
                </div>
              </form>
            )}

            {loading ? (
              <div className="nova-proc-panel nova-proc-empty"><span className="nova-proc-spinner" aria-hidden="true"/> {t.loading}</div>
            ) : suppliers.length === 0 ? (
              <div className="nova-proc-panel nova-proc-empty">
                <Truck size={25} />
                <h3>{t.supplierEmpty}</h3>
                <p className="nova-proc-muted">{t.supplierHint}</p>
              </div>
            ) : (
              <div>
                {suppliers.map((item) => (
                  <article className="nova-proc-card" key={item.id}>
                    <div className="nova-proc-card-top">
                      <div>
                        <input type="checkbox" aria-label={item.request_number || t.requestNumber} checked={String(selectedRequestId) === String(item.id)} onChange={(event) => setSelectedRequestId(event.target.checked ? item.id : "")} style={{ marginInlineEnd: 8 }} />
                        <strong className="nova-proc-card-title">{item.name}</strong>
                        <span className="nova-proc-reference">{item.supplier_code || "—"} · {item.country || "—"}</span>
                      </div>
                      <span className={`nova-proc-tag ${item.is_active ? "approved" : "cancelled"}`}>
                        {item.is_active ? t.active : t.cancelled}
                      </span>
                    </div>
                    <div className="nova-proc-bar">
                      <span className="nova-proc-muted">{item.email || item.phone || "—"}</span>
                      <button type="button" className="nova-proc-btn" onClick={() => setPreviewRecord({ type: "supplier", data: item })}>
                        <Eye size={14} /> {t.preview}
                      </button>
                    </div>
                  </article>
                ))}
              </div>
            )}
          </>
        ) : (
          <>
            <div className="nova-proc-bar">
              <span className="nova-proc-count">
                {t.showing}: {filteredRequests.length} / {requests.length}
              </span>

              <button
                type="button"
                className="nova-proc-btn primary"
                onClick={() => setRequestFormOpen((value) => !value)}
              >
                <Plus size={15} />
                {t.newRequest}
              </button>
              <button type="button" className="nova-proc-btn" onClick={() => setPolicyFormOpen((value) => !value)}>{t.approvalMatrix}</button>
            </div>

            <div className="nova-proc-searchbar">
              <div className="nova-proc-search">
                <Search size={16} />
                <input type="search" value={searchTerm} onChange={(e) => setSearchTerm(e.target.value)} placeholder={t.search} aria-label={t.search}/>
              </div>
              <select className="nova-proc-filter" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} aria-label={t.status}>
                <option value="all">{t.allStatuses}</option>
                <option value="draft">{t.draft}</option>
                <option value="submitted">{t.submitted}</option>
                <option value="pending_approval">{t.pending_approval}</option>
                <option value="approved">{t.approved}</option>
                <option value="rejected">{t.rejected}</option>
                <option value="cancelled">{t.cancelled}</option>
              </select>
              <button type="button" className="nova-proc-btn" aria-expanded={requestFiltersOpen} onClick={() => setRequestFiltersOpen(v=>!v)}>{rtl?"الفلاتر":language==="fr"?"Filtres":"Filters"}</button>
              <span className="nova-proc-count">{rtl?"النتائج":language==="fr"?"Résultats":"Results"}: {filteredRequests.length}</span>
            </div>
            {policyFormOpen && (
              <section className="nova-proc-panel" dir={rtl ? "rtl" : "ltr"}>
                <div className="nova-proc-bar"><h3>{t.approvalMatrix}</h3><button type="button" className="nova-proc-btn" onClick={() => setPolicyFormOpen(false)}>{t.close}</button></div>
                <p className="nova-proc-muted">{t.policyHint}</p>
                <form onSubmit={submitApprovalPolicy}>
                  <div className="nova-proc-grid">
                    <label className="nova-proc-field"><span>{t.policyName} *</span><input required minLength={2} maxLength={120} value={policyForm.name} onChange={e=>setPolicyForm(v=>({...v,name:e.target.value}))}/></label>
                    <label className="nova-proc-field"><span>{t.department}</span><input maxLength={120} value={policyForm.department} onChange={e=>setPolicyForm(v=>({...v,department:e.target.value}))}/></label>
                    <label className="nova-proc-field"><span>{t.projectName}</span><input maxLength={250} value={policyForm.project_name} onChange={e=>setPolicyForm(v=>({...v,project_name:e.target.value}))}/></label>
                    <label className="nova-proc-field"><span>{t.currency} *</span><input required minLength={3} maxLength={3} value={policyForm.currency} onChange={e=>setPolicyForm(v=>({...v,currency:e.target.value.toUpperCase()}))}/></label>
                    <label className="nova-proc-field"><span>{t.minAmount} *</span><input type="number" min="0" step="0.0001" required value={policyForm.min_amount} onChange={e=>setPolicyForm(v=>({...v,min_amount:e.target.value}))}/></label>
                    <label className="nova-proc-field"><span>{t.maxAmount}</span><input type="number" min="0" step="0.0001" value={policyForm.max_amount} onChange={e=>setPolicyForm(v=>({...v,max_amount:e.target.value}))}/></label>
                    <label className="nova-proc-field"><span>{t.firstApprover} *</span><select value={policyForm.first_role} onChange={e=>setPolicyForm(v=>({...v,first_role:e.target.value,second_role:v.second_role===e.target.value?"":v.second_role}))}><option value="procurement_manager">{t.managerRole}</option><option value="company_admin">{t.adminRole}</option></select></label>
                    <label className="nova-proc-field"><span>{t.secondApprover}</span><select value={policyForm.second_role} onChange={e=>setPolicyForm(v=>({...v,second_role:e.target.value}))}><option value="">{rtl?"بدون مرحلة ثانية":language==="fr"?"Aucune deuxième étape":"No second step"}</option><option value="procurement_manager" disabled={policyForm.first_role==="procurement_manager"}>{t.managerRole}</option><option value="company_admin" disabled={policyForm.first_role==="company_admin"}>{t.adminRole}</option></select></label>
                    <label className="nova-proc-field"><span>{rtl?"أولوية القاعدة":language==="fr"?"Priorité de la règle":"Rule priority"}</span><input type="number" min="0" max="1000" value={policyForm.priority} onChange={e=>setPolicyForm(v=>({...v,priority:e.target.value}))}/></label>
                  </div>
                  <div className="nova-proc-bar"><button type="submit" className="nova-proc-btn primary" disabled={saving}>{saving?t.saving:t.savePolicy}</button></div>
                </form>
                <div className="nova-proc-list">
                  {approvalPolicies.map(policy=><article className="nova-proc-card" key={policy.id}>
                    <div className="nova-proc-card-top"><strong>{policy.name}</strong><span className={"nova-proc-tag "+(policy.is_active?"approved":"cancelled")}>{policy.is_active?t.active:t.cancelled}</span></div>
                    <div className="nova-proc-meta"><span>{policy.department || t.noDepartment}</span><span>{policy.project_name || "—"}</span><span>{policy.min_amount} – {policy.max_amount ?? "∞"} {policy.currency}</span><span>{(policy.approval_roles || []).map(role=>role==="company_admin"?t.adminRole:t.managerRole).join(" → ")}</span></div>
                    {policy.is_active && <div className="nova-proc-bar"><button type="button" className="nova-proc-btn" disabled={saving} onClick={()=>disableApprovalPolicy(policy.id)}>{t.deactivate}</button></div>}
                  </article>)}
                </div>
              </section>
            )}
            <AISmartSearch rows={requests} kind="requests" language={language} onFiltersChange={setSmartFilters}/>
            {requestFiltersOpen && <div className="nova-proc-request-filters" dir={rtl?"rtl":"ltr"}>
              {[
                ["number",rtl?"رقم طلب الشراء":language==="fr"?"N° demande d'achat":"Purchase request number"],
                ["vendor",rtl?"اسم المورد":language==="fr"?"Fournisseur":"Vendor name"],
                ["project",rtl?"اسم المشروع":language==="fr"?"Projet":"Project name"]
              ].map(([key,label])=><label key={key}><span>{label}</span><div><Search size={13}/><input type="search" value={requestFilters[key]||""} placeholder={label} onChange={e=>setRequestFilters(v=>({...v,[key]:e.target.value}))}/></div></label>)}
              <button type="button" className="nova-proc-clear" onClick={()=>{setSearchTerm("");setStatusFilter("all");setRequestFilters({});}}>{rtl?"مسح":"Clear"}</button>
            </div>}

            {requestFormOpen && (
              <form className="nova-proc-panel" onSubmit={submitRequest}>
                <h3>{t.newRequest}</h3>

                <div className="nova-proc-grid">
                  <div className="nova-proc-field">
                    <label>{t.department}</label>
                    <input value={request.department} onChange={(e) => setRequestField("department", e.target.value)} maxLength={120} />
                  </div>
                  <div className="nova-proc-field">
                    <label>{t.projectName}</label>
                    <input value={request.project_name} onChange={(e) => setRequestField("project_name", e.target.value)} maxLength={250} />
                  </div>
                  <div className="nova-proc-field">
                    <label>{t.priority}</label>
                    <select value={request.priority} onChange={(e) => setRequestField("priority", e.target.value)}>
                      <option value="low">{t.low}</option>
                      <option value="normal">{t.normal}</option>
                      <option value="high">{t.high}</option>
                      <option value="urgent">{t.urgent}</option>
                    </select>
                  </div>
                  <div className="nova-proc-field">
                    <label>{t.requiredDate}</label>
                    <input
                      type="date"
                      value={request.required_date.slice(0, 10)}
                      onChange={(e) => setRequestField("required_date", e.target.value ? `${e.target.value}T00:00:00` : "")}
                    />
                  </div>
                  <div className="nova-proc-field">
                    <label>{t.description}</label>
                    <input value={request.description} onChange={(e) => setRequestField("description", e.target.value)} />
                  </div>
                </div>

                <div className="nova-proc-bar">
                  <strong>{t.items}</strong>
                  <button type="button" className="nova-proc-btn" onClick={() => setItems((current) => [...current, blankItem()])}>
                    <Plus size={14} /> {t.addItem}
                  </button>
                </div>

                {items.map((item, index) => (
                  <div className="nova-proc-item" key={index}>
                    <div className="nova-proc-item-head">
                      <span>{t.items} #{index + 1}</span>
                      {items.length > 1 && (
                        <button
                          type="button"
                          className="nova-proc-delete"
                          onClick={() => setItems((current) => current.filter((_, i) => i !== index))}
                        >
                          <Trash2 size={13} /> {t.remove}
                        </button>
                      )}
                    </div>

                    <div className="nova-proc-item-grid">
                      <div className="nova-proc-field">
                        <label>{t.item} *</label>
                        <input value={item.item_description} onChange={(e) => setItemField(index, "item_description", e.target.value)} minLength={2} required />
                      </div>
                      <div className="nova-proc-field">
                        <label>{t.quantity} *</label>
                        <input type="number" min="0.0001" step="0.0001" value={item.quantity} onChange={(e) => setItemField(index, "quantity", e.target.value)} required />
                      </div>
                      <div className="nova-proc-field">
                        <label>{t.unit} *</label>
                        <input value={item.unit} onChange={(e) => setItemField(index, "unit", e.target.value)} maxLength={30} required />
                      </div>
                      <div className="nova-proc-field">
                        <label>{t.unitPrice}</label>
                        <input type="number" min="0" step="0.0001" value={item.estimated_unit_price} onChange={(e) => setItemField(index, "estimated_unit_price", e.target.value)} />
                      </div>
                    </div>

                    <div className="nova-proc-field" style={{ marginTop: 9 }}>
                      <label>{t.specification}</label>
                      <input value={item.specification} onChange={(e) => setItemField(index, "specification", e.target.value)} />
                    </div>
                  </div>
                ))}

                <div className="nova-proc-bar">
                  <button type="button" className="nova-proc-btn" onClick={resetRequestForm}>{t.cancel}</button>
                  <button type="submit" className="nova-proc-btn primary" disabled={saving}>
                    <Send size={14} /> {saving ? t.saving : t.saveRequest}
                  </button>
                </div>
              </form>
            )}

            {loading ? (
              <div className="nova-proc-panel nova-proc-empty">{t.loading}</div>
            ) : requests.length === 0 ? (
              <div className="nova-proc-panel nova-proc-empty">
                <ClipboardList size={25} />
                <h3>{t.requestEmpty}</h3>
                <p className="nova-proc-muted">{t.requestHint}</p>
              </div>
            ) : filteredRequests.length === 0 ? (
              <div className="nova-proc-panel nova-proc-empty">
                <Search size={25} />
                <h3>{t.noResults}</h3>
                <button
                  type="button"
                  className="nova-proc-clear"
                  onClick={() => {
                    setSearchTerm("");
                    setStatusFilter("all");
                  }}
                >
                  {t.clearSearch}
                </button>
              </div>
            ) : (
              <div>
                {filteredRequests.map((item) => (
                  <article className="nova-proc-card" key={item.id}>
                    <div className="nova-proc-card-top">
                      <div>
                        <strong className="nova-proc-card-title">
                          {item.request_number || `${t.requestNumber} #${item.id}`}
                        </strong>
                        <span className="nova-proc-reference">
                          {item.department || t.noDepartment} · {formatDate(item.created_at, language)}
                        </span>
                      </div>

                      <span className={`nova-proc-tag ${statusClass(item.status)}`}>
                        {t[item.status] || item.status || "—"}
                      </span>
                    </div>

                    <div className="nova-proc-meta">
                      <span>{t.department}: {item.department || t.noDepartment}</span>
                      {item.project_name && <span>{t.projectName}: {item.project_name}</span>}
                      <span>{t.priority}: <strong className={`nova-proc-priority ${priorityClass(item.priority)}`}>{t[item.priority] || item.priority || "—"}</strong></span>
                      <span><Package size={13} style={{ verticalAlign: "middle" }} /> {t.itemCount}: {item.items?.length || 0}</span>
                    </div>
                    {item.status === "pending_approval" && item.approval_steps?.length > 0 && <div className="nova-proc-meta"><span>{t.approvalStep}: {Math.min(item.approval_steps.filter(step=>step.status==="approved").length + 1, item.approval_steps.length)} {t.stepOf} {item.approval_steps.length}</span><span>{(() => { const step=item.approval_steps.find(value=>value.status==="pending"); return step?.approver_role==="company_admin"?t.adminRole:step?.approver_role==="procurement_manager"?t.managerRole:"—"; })()}</span></div>}
                    <div className="nova-proc-bar">
                      <span className="nova-proc-muted">{t.created}: {formatDate(item.created_at, language)}</span>
                      
                      {["submitted","pending_approval"].includes(item.status) && <button type="button" className="nova-proc-btn primary" disabled={saving} onClick={async () => { setSaving(true); setError(""); try { await approvePurchaseRequest(company.id, item.id); await loadCurrentTab(); setNotice(rtl ? "تمت الموافقة على الطلب." : language === "fr" ? "Demande approuvée." : "Purchase request approved."); } catch (err) { setError(err.message || t.saveError); } finally { setSaving(false); } }}>{rtl ? "اعتماد المرحلة الحالية" : language === "fr" ? "Approuver l’étape" : "Approve current step"}</button>}
                      {["submitted","pending_approval"].includes(item.status) && <button type="button" className="nova-proc-btn" disabled={saving} onClick={async () => { const reason = window.prompt(rtl ? "سبب الرفض (إلزامي)" : language === "fr" ? "Motif du rejet (obligatoire)" : "Rejection reason (required)"); if (!reason || reason.trim().length < 3) return; setSaving(true); setError(""); try { await rejectPurchaseRequest(company.id, item.id, reason); await loadCurrentTab(); } catch (err) { setError(err.message || t.saveError); } finally { setSaving(false); } }}>{rtl ? "رفض" : language === "fr" ? "Rejeter" : "Reject"}</button>}
                    </div>
                    {item.status === "approved" && <RFQComposer company={company} request={item} language={language} />}
                  </article>
                ))}
              </div>
            )}
          </>
        )}
      {previewRecord && (
        <div className="nova-proc-preview" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) setPreviewRecord(null); }}>
          <div className="nova-proc-preview-dialog" role="dialog" aria-modal="true" aria-label={previewRecord.type === "supplier" ? t.supplierDetails : t.requestDetails}>
            <div className="nova-proc-preview-head">
              <h3>{previewRecord.type === "supplier" ? t.supplierDetails : t.requestDetails}</h3>
              <button type="button" className="nova-proc-preview-close" onClick={() => setPreviewRecord(null)} aria-label={t.close}><X size={18} /></button>
            </div>
            <div className="nova-proc-preview-body">
              {previewRecord.type === "supplier" ? (
                <div className="nova-proc-preview-section">
                  <h4>{t.supplierInfo}</h4>
                  <div className="nova-proc-preview-grid">
                    {[[t.name,previewRecord.data.name],[t.code,previewRecord.data.supplier_code],[t.country,previewRecord.data.country],[t.email,previewRecord.data.email],[t.phone,previewRecord.data.phone],[t.whatsapp,previewRecord.data.whatsapp],[t.address,previewRecord.data.address],[t.status,previewRecord.data.is_active ? t.active : t.cancelled],[t.notes,previewRecord.data.notes]].map(([label,value]) => (
                      <div className="nova-proc-preview-field" key={label}><div className="nova-proc-preview-label">{label}</div><div className="nova-proc-preview-value">{value || "—"}</div></div>
                    ))}
                  </div>
                </div>
              ) : (
                <>
                  <div className="nova-proc-preview-section">
                    <h4>{t.requestDetails}</h4>
                    <div className="nova-proc-preview-grid">
                      {[[t.requestNumber,previewRecord.data.request_number || previewRecord.data.id],[t.projectName,previewRecord.data.project_name],[t.status,t[previewRecord.data.status] || previewRecord.data.status],[t.department,previewRecord.data.department],[t.description,previewRecord.data.description],[t.priority,t[previewRecord.data.priority] || previewRecord.data.priority],[t.created,formatDate(previewRecord.data.created_at,language)],[t.requiredBy,formatDate(previewRecord.data.required_date,language)]].map(([label,value]) => (
                        <div className="nova-proc-preview-field" key={label}><div className="nova-proc-preview-label">{label}</div><div className="nova-proc-preview-value">{value || "—"}</div></div>
                      ))}
                    </div>
                  </div>
                  <div className="nova-proc-preview-section">
                    <h4>{t.itemDetails}</h4>
                    <div style={{ overflowX: "auto" }}>
                      <table className="nova-proc-preview-table">
                        <thead><tr><th>{t.item}</th><th>{t.specification}</th><th>{t.quantity}</th><th>{t.unit}</th><th>{t.unitPrice}</th><th>{t.notes}</th></tr></thead>
                        <tbody>{(previewRecord.data.items || []).map((line,index) => (
                          <tr key={line.id || index}><td>{line.item_description || "—"}</td><td>{line.specification || "—"}</td><td>{line.quantity ?? "—"}</td><td>{line.unit || "—"}</td><td>{line.estimated_unit_price ?? "—"} {line.currency || company.currency || "AED"}</td><td>{line.notes || "—"}</td></tr>
                        ))}</tbody>
                      </table>
                    </div>
                  </div>
                </>
              )}
            </div>
            <div className="nova-proc-preview-actions"><button type="button" className="nova-proc-btn primary" onClick={() => setPreviewRecord(null)}>{t.close}</button></div>
          </div>
        </div>
      )}
      </section>
    </>
  );
}
