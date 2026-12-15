import { NOVA_MODULE_TITLES } from "./i18n/common.js";
import { NOVA_COMMON_TRANSLATIONS } from "./i18n/common.js";
import { useEffect, useMemo, useState } from "react";
import { getSuppliers, updateSupplier, createSupplier, deactivateSupplier, reactivateSupplier, getSupplierContacts, createSupplierContact, updateSupplierContact, reviewSupplierBankDetails, getSupplierDocuments, uploadSupplierDocument, getSupplierDocumentFile, deactivateSupplierDocument } from "./services/api";
import { RefreshCw, Search, Plus, Trash2, ChevronDown } from "lucide-react";
import SupplierCategoriesPanel from "./SupplierCategoriesPanel";
import AISmartSearch, { matchesSmartFilters } from "./AISmartSearch";

const copy = {
  ar: {
    save:"حفظ", new:"جديد", del:"حذف", tabs:["المورد","المشتريات","الفاتورة","عام","خيارات"],
    groups:[["الإجراءات",["الموردون الموقوفون","جهات الاتصال","أوامر الشراء","الفواتير","بحث الموردين"]]],
    all:"كل الموردين",view:"عرضي",filter:"تصفية",account:"حساب المورد",name:"الاسم",org:"رقم المؤسسة",hold:"إيقاف المورد",phone:"الهاتف",email:"البريد الإلكتروني",country:"الدولة",address:"العنوان",contacts:"جهات الاتصال",loading:"جارٍ تحميل الموردين...",empty:"لا يوجد موردون.",noCode:"—",note:"بيانات الحساب البنكي لا تُعد موثقة إلا بعد مراجعتها واعتمادها.",notReady:"هذه العملية غير مفعّلة بعد.",bankUnverified:"غير موثق",bankVerified:"تم التحقق",bankRejected:"مرفوض",verifyBank:"اعتماد البيانات البنكية",rejectBank:"رفض البيانات البنكية",bankReviewReason:"سبب الرفض",bankReviewSaved:"تم تحديث حالة التحقق البنكي.",bankMakerChecker:"يجب أن يراجع البيانات شخص مختلف عن الشخص الذي أدخلها.",bankUpdatedAt:"آخر تعديل للبيانات البنكية", supplierDocuments:"مستندات المورد", uploadDocument:"رفع مستند", documentType:"نوع المستند", documentExpiry:"تاريخ الانتهاء", documentNotes:"ملاحظات", documentFile:"الملف", downloadDocument:"تنزيل", deactivateDocument:"تعطيل المستند", documentUploaded:"تم رفع المستند.", bankEvidence:"إثبات بنكي", certificate:"شهادة", taxDocument:"مستند ضريبي", tradeLicense:"رخصة تجارية", qualityCertificate:"شهادة جودة", otherDocument:"أخرى", noDocuments:"لا توجد مستندات مرفوعة.", documentMaxSize:"الحد الأقصى 10 ميغابايت. الملفات المقبولة PDF وJPG وPNG وWEBP.",,documents:"مستندات المورد",documentType:"نوع المستند",bankEvidence:"إثبات بنكي",certificate:"شهادة",taxDocument:"مستند ضريبي",tradeLicense:"رخصة تجارية",qualityCertificate:"شهادة جودة",otherDocument:"أخرى",expiresOn:"تاريخ الانتهاء",documentNotes:"ملاحظات المستند",chooseFile:"اختر ملفاً",uploadDocument:"رفع المستند",downloadDocument:"تنزيل",deactivateDocument:"أرشفة",documentEmpty:"لا توجد مستندات مرفقة.",documentUploaded:"تم رفع المستند.",documentArchived:"تمت أرشفة المستند.",documentsLoading:"جارٍ تحميل المستندات..."
  },
  en: {
    save:"Save",new:"New",del:"Delete",tabs:["Vendor","Procurement","Invoice","General","Options"],
    groups:[["Actions",["On-hold vendors","Contacts","Purchase orders","Invoices","Search vendors"]]],
    all:"All vendors",view:"My view",filter:"Filter",account:"Vendor account",name:"Name",org:"Organization number",hold:"Vendor hold",phone:"Phone",email:"Email",country:"Country",address:"Address",contacts:"Contacts",loading:"Loading vendors...",empty:"No vendors found.",noCode:"—",note:"Bank details are not verified until reviewed and approved.",notReady:"This operation is not enabled yet.",bankUnverified:"Unverified",bankVerified:"Verified",bankRejected:"Rejected",verifyBank:"Verify bank details",rejectBank:"Reject bank details",bankReviewReason:"Rejection reason",bankReviewSaved:"Bank verification status updated.",bankMakerChecker:"A different user must review bank details from the user who entered them.",bankUpdatedAt:"Bank details last updated", supplierDocuments:"Supplier documents", uploadDocument:"Upload document", documentType:"Document type", documentExpiry:"Expiry date", documentNotes:"Notes", documentFile:"File", downloadDocument:"Download", deactivateDocument:"Deactivate document", documentUploaded:"Document uploaded.", bankEvidence:"Bank evidence", certificate:"Certificate", taxDocument:"Tax document", tradeLicense:"Trade license", qualityCertificate:"Quality certificate", otherDocument:"Other", noDocuments:"No documents uploaded.", documentMaxSize:"Maximum 10 MB. Accepted files: PDF, JPG, PNG, WEBP.,documents:"Supplier documents",documentType:"Document type",bankEvidence:"Bank evidence",certificate:"Certificate",taxDocument:"Tax document",tradeLicense:"Trade license",qualityCertificate:"Quality certificate",otherDocument:"Other",expiresOn:"Expiry date",documentNotes:"Document notes",chooseFile:"Choose file",uploadDocument:"Upload document",downloadDocument:"Download",deactivateDocument:"Archive",documentEmpty:"No documents attached.",documentUploaded:"Document uploaded.",documentArchived:"Document archived.",documentsLoading:"Loading documents..."
  },
  fr: {
    save:"Enregistrer",new:"Nouveau",del:"Supprimer",tabs:["Fournisseur","Achats","Facture","Général","Options"],
    groups:[["Actions",["Fournisseurs bloqués","Contacts","Bons de commande","Factures","Rechercher fournisseurs"]]],
    all:"Tous les fournisseurs",view:"Ma vue",filter:"Filtrer",account:"Compte fournisseur",name:"Nom",org:"Numéro d’organisation",hold:"Blocage fournisseur",phone:"Téléphone",email:"E-mail",country:"Pays",address:"Adresse",contacts:"Contacts",loading:"Chargement des fournisseurs...",empty:"Aucun fournisseur.",noCode:"—",note:"Les coordonnées bancaires ne sont pas vérifiées avant examen et approbation.",notReady:"Cette opération n’est pas encore activée.",bankUnverified:"Non vérifié",bankVerified:"Vérifié",bankRejected:"Rejeté",verifyBank:"Vérifier les coordonnées bancaires",rejectBank:"Rejeter les coordonnées bancaires",bankReviewReason:"Motif du rejet",bankReviewSaved:"Statut de vérification bancaire mis à jour.",bankMakerChecker:"Une autre personne doit vérifier les coordonnées saisies.",bankUpdatedAt:"Dernière modification des coordonnées bancaires", supplierDocuments:"Documents fournisseur", uploadDocument:"Téléverser un document", documentType:"Type de document", documentExpiry:"Date d’expiration", documentNotes:"Notes", documentFile:"Fichier", downloadDocument:"Télécharger", deactivateDocument:"Désactiver", documentUploaded:"Document téléversé.", bankEvidence:"Justificatif bancaire", certificate:"Certificat", taxDocument:"Document fiscal", tradeLicense:"Registre de commerce", qualityCertificate:"Certificat qualité", otherDocument:"Autre", noDocuments:"Aucun document téléversé.", documentMaxSize:"Maximum 10 Mo. Fichiers acceptés : PDF, JPG, PNG, WEBP.,documents:"Documents fournisseur",documentType:"Type de document",bankEvidence:"Justificatif bancaire",certificate:"Certificat",taxDocument:"Document fiscal",tradeLicense:"Licence commerciale",qualityCertificate:"Certificat qualité",otherDocument:"Autre",expiresOn:"Date d’expiration",documentNotes:"Notes du document",chooseFile:"Choisir un fichier",uploadDocument:"Téléverser le document",downloadDocument:"Télécharger",deactivateDocument:"Archiver",documentEmpty:"Aucun document joint.",documentUploaded:"Document téléversé.",documentArchived:"Document archivé.",documentsLoading:"Chargement des documents..."
  }
};

export default function VendorsDirectory({ company, language = "en", currentUserId, onOpenAccounts, onOpenPurchaseOrders }) {
  const t = { ...copy.en, ...(NOVA_COMMON_TRANSLATIONS[language] || {}), ...(copy[language] || {}) };
  const rtl = ["ar", "fa", "ur", "ps", "he"].includes(language);
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(false);
  const [query, setQuery] = useState("");
  const [smartFilters, setSmartFilters] = useState({});
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [advancedFilters, setAdvancedFilters] = useState(() => {
    try { return JSON.parse(localStorage.getItem("nova-vendor-filters") || "{}"); }
    catch { return {}; }
  });
  const [selected, setSelected] = useState([]);
  const [active, setActive] = useState(0);
  const [view, setView] = useState("all");
  const [detail, setDetail] = useState(null);
  const [editingOrgId, setEditingOrgId] = useState("");
  const [organizationDraft, setOrganizationDraft] = useState("");
  const [savingOrg, setSavingOrg] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const emptySupplierDraft = { name: "", supplier_code: "", organization_number: "", phone: "", email: "", whatsapp: "", legal_name: "", tax_registration_number: "", default_currency: "", payment_terms_days: "", bank_name: "", bank_account_holder: "", bank_iban_last4: "", bank_swift_bic: "", certification_reference: "", certification_expiry_date: "" };
  const [newDraft, setNewDraft] = useState(emptySupplierDraft);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [supplierDocuments, setSupplierDocuments] = useState([]);
  const [documentsLoading, setDocumentsLoading] = useState(false);
  const [documentSaving, setDocumentSaving] = useState(false);
  const [documentDraft, setDocumentDraft] = useState({ document_type: "bank_evidence", expires_on: "", notes: "", file: null });
  const [contacts, setContacts] = useState([]);
  const [contactsLoading, setContactsLoading] = useState(false);
  const [contactDraft, setContactDraft] = useState({ name: "", job_title: "", email: "", phone: "", whatsapp: "", is_primary: false });
  const [editingContactId, setEditingContactId] = useState("");
  const [savingContact, setSavingContact] = useState(false);
  const [categoriesOpen, setCategoriesOpen] = useState(false);
  const [supplierEdit, setSupplierEdit] = useState(null);
  const [supplierDocuments, setSupplierDocuments] = useState([]);
  const [documentsLoading, setDocumentsLoading] = useState(false);
  const [savingDocument, setSavingDocument] = useState(false);
  const [documentDraft, setDocumentDraft] = useState({ document_type: "certificate", file: null, expires_on: "", notes: "" });

  async function load() {
    if (!company?.id) return;
    setLoading(true);
    setError("");
    try {
      const data = await getSuppliers(company.id, view !== "active");
      setRows(Array.isArray(data) ? data : Array.isArray(data?.items) ? data.items : []);
    } catch (err) {
      setError(err.message || t.notReady);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { load(); }, [company?.id, view]);
  useEffect(() => {
    let active = true;
    async function loadDocuments() {
      if (!company?.id || !detail?.id) { setSupplierDocuments([]); return; }
      setDocumentsLoading(true);
      try {
        const result = await getSupplierDocuments(company.id, detail.id);
        if (active) setSupplierDocuments(Array.isArray(result) ? result : []);
      } catch (err) {
        if (active) setError(err.message || t.notReady);
      } finally {
        if (active) setDocumentsLoading(false);
      }
    }
    loadDocuments();
    return () => { active = false; };
  }, [company?.id, detail?.id]);

  useEffect(() => {
    let cancelled = false;
    if (!company?.id || !detail?.id) {
      setSupplierDocuments([]);
      return () => { cancelled = true; };
    }
    setDocumentsLoading(true);
    getSupplierDocuments(company.id, detail.id)
      .then(data => { if (!cancelled) setSupplierDocuments(Array.isArray(data) ? data : []); })
      .catch(err => { if (!cancelled) setError(err.message || t.notReady); })
      .finally(() => { if (!cancelled) setDocumentsLoading(false); });
    return () => { cancelled = true; };
  }, [company?.id, detail?.id]);

  useEffect(() => {
    try { localStorage.setItem("nova-vendor-filters", JSON.stringify(advancedFilters)); } catch {}
  }, [advancedFilters]);

  async function openContacts(supplier) {
    if (!supplier?.id || !company?.id) return;
    setDetail(supplier);
    setContactsLoading(true);
    setError("");
    try {
      const data = await getSupplierContacts(company.id, supplier.id);
      setContacts(Array.isArray(data) ? data : []);
      setContactDraft({ name: "", job_title: "", email: "", phone: "", is_primary: false });
      setEditingContactId("");
    } catch (err) {
      setError(err.message || t.notReady);
      setContacts([]);
    } finally {
      setContactsLoading(false);
    }
  }

  async function saveSupplierDocument(event) {
    event.preventDefault();
    if (!company?.id || !detail?.id || !documentDraft.file) return;
    if (documentDraft.file.size > 10 * 1024 * 1024) {
      setError(t.documentMaxSize); return;
    }
    setSavingDocument(true); setError("");
    try {
      await uploadSupplierDocument(company.id, detail.id, documentDraft);
      const refreshed = await getSupplierDocuments(company.id, detail.id);
      setSupplierDocuments(Array.isArray(refreshed) ? refreshed : []);
      setDocumentDraft({ document_type: "certificate", file: null, expires_on: "", notes: "" });
      const fileInput = document.getElementById("nova-supplier-document-file");
      if (fileInput) fileInput.value = "";
      setError("");
    } catch (err) { setError(err.message || t.notReady); }
    finally { setSavingDocument(false); }
  }

  async function downloadSupplierDocument(documentRow) {
    try {
      const blob = await getSupplierDocumentFile(company.id, detail.id, documentRow.id);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = documentRow.original_filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (err) { setError(err.message || t.notReady); }
  }

  async function disableSupplierDocument(documentRow) {
    setSavingDocument(true); setError("");
    try {
      await deactivateSupplierDocument(company.id, detail.id, documentRow.id);
      const refreshed = await getSupplierDocuments(company.id, detail.id);
      setSupplierDocuments(Array.isArray(refreshed) ? refreshed : []);
    } catch (err) { setError(err.message || t.notReady); }
    finally { setSavingDocument(false); }
  }


  async function uploadDocument(event) {
    event.preventDefault();
    if (!company?.id || !detail?.id || !documentDraft.file || documentSaving) return;
    setDocumentSaving(true); setError(""); setNotice("");
    try {
      const saved = await uploadSupplierDocument(company.id, detail.id, documentDraft);
      setSupplierDocuments(current => [saved, ...current]);
      setDocumentDraft({ document_type: "bank_evidence", expires_on: "", notes: "", file: null });
      event.currentTarget.reset();
      setNotice(t.documentUploaded);
    } catch (err) { setError(err.message || t.notReady); }
    finally { setDocumentSaving(false); }
  }

  async function downloadDocument(documentRow) {
    try {
      const blob = await getSupplierDocumentFile(company.id, detail.id, documentRow.id);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = documentRow.original_filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) { setError(err.message || t.notReady); }
  }

  async function archiveDocument(documentRow) {
    const promptText = rtl ? "أرشفة هذا المستند؟" : language === "fr" ? "Archiver ce document ?" : "Archive this document?";
    if (!window.confirm(promptText)) return;
    setDocumentSaving(true); setError(""); setNotice("");
    try {
      await deactivateSupplierDocument(company.id, detail.id, documentRow.id);
      setSupplierDocuments(current => current.filter(item => item.id !== documentRow.id));
      setNotice(t.documentArchived);
    } catch (err) { setError(err.message || t.notReady); }
    finally { setDocumentSaving(false); }
  }

  async function saveContact() {
    if (!detail?.id || !contactDraft.name.trim() || savingContact) return;
    setSavingContact(true);
    setError("");
    try {
      if (editingContactId) {
        await updateSupplierContact(company.id, detail.id, editingContactId, contactDraft);
      } else {
        await createSupplierContact(company.id, detail.id, contactDraft);
      }
      const data = await getSupplierContacts(company.id, detail.id);
      setContacts(Array.isArray(data) ? data : []);
      setContactDraft({ name: "", job_title: "", email: "", phone: "", is_primary: false });
      setEditingContactId("");
    } catch (err) {
      setError(err.message || t.notReady);
    } finally {
      setSavingContact(false);
    }
  }

  function runVendorAction(item) {
    const value = String(item).toLowerCase();
    if (value.includes("hold") || value.includes("bloqués") || value.includes("موقوف")) {
      setView("hold");
      return;
    }
    if (value.includes("contact") || value.includes("جهات")) {
      const supplier = rows.find((row) => selected.includes(row.id)) || detail;
      if (supplier) openContacts(supplier);
      else setError(rtl ? "حدد مورداً أولاً لعرض جهات اتصاله." : language === "fr" ? "Sélectionnez d'abord un fournisseur." : "Select a vendor first to manage contacts.");
      return;
    }
    if (value.includes("purchase order") || value.includes("bon de commande") || value.includes("أوامر")) {
      onOpenPurchaseOrders?.();
      return;
    }
    if (value.includes("invoice") || value.includes("facture") || value.includes("فواتير")) {
      onOpenAccounts?.();
      return;
    }
    document.getElementById("nv-filter")?.focus();
  }

  async function saveOrganizationNumber(supplier) {
    if (!company?.id || !supplier?.id || savingOrg) return;
    setSavingOrg(true);
    setError("");
    try {
      const updated = await updateSupplier(company.id, supplier.id, {
        organization_number: organizationDraft,
      });
      setRows((current) => current.map((row) => row.id === supplier.id ? { ...row, ...updated } : row));
      setEditingOrgId("");
      setOrganizationDraft("");
    } catch (err) {
      setError(err.message || t.notReady);
    } finally {
      setSavingOrg(false);
    }
  }

  async function createNewSupplier() {
    if (!company?.id || !newDraft.name.trim() || savingOrg) return;
    setSavingOrg(true);
    setError("");
    try {
      await createSupplier(company.id, newDraft);
      setNewDraft(emptySupplierDraft);
      setShowNew(false);
      await load();
    } catch (err) {
      setError(err.message || t.notReady);
    } finally {
      setSavingOrg(false);
    }
  }

  async function reactivateVendor(supplier) {
    if (!company?.id || !supplier?.id || savingOrg) return;
    setSavingOrg(true);
    setError("");
    try {
      const updated = await reactivateSupplier(company.id, supplier.id);
      setRows((current) => current.map((row) => row.id === supplier.id ? { ...row, ...updated } : row));
      setDetail(updated);
    } catch (err) {
      setError(err.message || t.notReady);
    } finally {
      setSavingOrg(false);
    }
  }

  async function deactivateSelectedSuppliers() {
    if (!company?.id || !selected.length || savingOrg) return;
    const confirmed = window.confirm(rtl ? "سيتم إيقاف الموردين المحددين دون حذف سجلاتهم. هل تريد المتابعة؟" : language === "fr" ? "Les fournisseurs sélectionnés seront bloqués sans supprimer leurs dossiers. Continuer ?" : "Selected vendors will be put on hold without deleting their records. Continue?");
    if (!confirmed) return;
    setSavingOrg(true);
    setError("");
    try {
      for (const supplierId of selected) {
        await deactivateSupplier(company.id, supplierId);
      }
      setSelected([]);
      await load();
    } catch (err) {
      setError(err.message || t.notReady);
      await load();
    } finally {
      setSavingOrg(false);
    }
  }

  const vendorValue = (row, key) => {
    const aliases = {
      account: [row.supplier_code, row.vendor_account, row.account_number],
      name: [row.name, row.vendor_name],
      group: [row.vendor_group, row.supplier_group, row.group_name, row.group, row.category_name, row.category],
      phone: [row.phone],
      email: [row.email],
      currency: [row.currency, row.default_currency, row.currency_code],
      paymentTerms: [row.payment_terms, row.payment_term, row.payment_terms_name],
      deliveryMode: [row.delivery_mode, row.mode_of_delivery, row.delivery_method],
      registeredDate: [row.registered_at, row.created_at, row.registration_date],
      status: [row.is_active === false ? "blocked" : "active", row.status],
      type: [row.vendor_type, row.type],
    };
    return (aliases[key] || [row[key]]).find(value => value !== undefined && value !== null && value !== "");
  };
  const normalized = value => String(value ?? "").normalize("NFKC").toLocaleLowerCase().trim();
  const filtered = useMemo(() => rows.filter((x) => {
    if (!matchesSmartFilters(x, smartFilters)) return false;
    const searchable = [x.supplier_code,x.vendor_account,x.account_number,x.name,x.vendor_name,x.vendor_group,x.group_name,x.group,x.category_name,x.phone,x.email,x.country,x.address,x.project_name,x.project_subcontractor]
      .some((value) => normalized(value).includes(normalized(query)));
    if (query && !searchable) return false;
    const activeMatch = view === "active" ? x.is_active !== false : view === "hold" ? x.is_active === false : true;
    if (!activeMatch) return false;
    const textFields = [["accountText","account"],["nameText","name"],["projectText","project"]];
    for (const [key,field] of textFields) {
      const term = normalized(advancedFilters[key]);
      const value = field === "project" ? (x.project_name || x.project_subcontractor || x.project_group) : vendorValue(x,field);
      if (term && !normalized(value).includes(term)) return false;
    }
    for (const key of ["group","status","currency","paymentTerms","deliveryMode","type"]) {
      const selectedValue = advancedFilters[key];
      if (selectedValue && normalized(vendorValue(x,key)) !== normalized(selectedValue)) return false;
    }
    const registered = vendorValue(x,"registeredDate");
    if (advancedFilters.dateFrom || advancedFilters.dateTo) {
      if (!registered) return false;
      const date = new Date(registered);
      if (Number.isNaN(date.getTime())) return false;
      const day = date.toISOString().slice(0,10);
      if (advancedFilters.dateFrom && day < advancedFilters.dateFrom) return false;
      if (advancedFilters.dateTo && day > advancedFilters.dateTo) return false;
    }
    return true;
  }), [rows, query, view, advancedFilters, smartFilters]);

  const groups = t.groups;
  const styles = `.nova-vendors{font-size:12px;margin:14px 0;color:var(--text-primary,inherit)}.nova-vendors *{box-sizing:border-box}.nv-command,.nv-groups,.nv-title{display:flex;gap:8px;flex-wrap:wrap;align-items:center}.nv-command{padding:8px;border:1px solid var(--border-color,rgba(130,130,150,.25));border-radius:8px}.nv-command button,.nv-command select{padding:7px 9px;border:1px solid var(--border-color,rgba(130,130,150,.22));border-radius:6px;background:transparent;color:inherit;font:inherit;display:inline-flex;align-items:center;gap:5px}.nv-spacer{flex:1}.nv-groups{gap:18px;padding:12px 8px;border-bottom:1px solid var(--border-color,rgba(130,130,150,.2))}.nv-group strong{display:block;font-size:10px;opacity:.65;margin-bottom:6px}.nv-group button{display:block;border:0;background:transparent;color:inherit;padding:4px 0;text-align:start;cursor:pointer;font:inherit}.nv-title{margin:16px 0 8px}.nv-title h2{font-size:17px;margin:0}.nv-filter{width:100%;padding:9px;border:1px solid var(--border-color,rgba(130,130,150,.3));border-radius:7px;background:transparent;color:inherit}.nv-filter::placeholder{color:#9CA3AF}.nv-filter-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:8px 0}.nv-filter-row .nv-filter{height:40px;border:1px solid #D1D5DB;border-radius:4px;flex:1;min-width:220px}.nv-filter-panel{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:10px;padding:12px;border:1px solid #D1D5DB;border-radius:4px;margin:8px 0}.nv-filter-field{display:flex;flex-direction:column;gap:5px;min-width:0}.nv-filter-field span{font-size:11px}.nv-filter-field input,.nv-filter-field select{height:38px;width:100%;min-width:0;padding:0 9px;border:1px solid #D1D5DB;border-radius:4px;background:transparent;color:inherit;font:inherit}.nv-filter-actions{display:flex;align-items:end;gap:8px;flex-wrap:wrap}.nv-results{font-size:11px;opacity:.75;white-space:nowrap}.nv-status-tabs{display:flex;gap:4px;flex-wrap:wrap}.nv-status-tabs button{padding:6px 9px;border:1px solid #D1D5DB;border-radius:4px;background:transparent;color:inherit;font:inherit;cursor:pointer}.nv-status-tabs button.active{border-color:#6752d5;background:#6752d5;color:#fff}.nv-spinner{display:inline-block;width:14px;height:14px;border:2px solid currentColor;border-right-color:transparent;border-radius:50%;animation:nv-spin .7s linear infinite;vertical-align:middle}@keyframes nv-spin{to{transform:rotate(360deg)}}.nv-table-wrap{overflow:auto;max-height:65vh;margin-top:12px}.nv-table{width:100%;min-width:1100px;border-collapse:separate;border-spacing:0}.nv-table th{position:sticky;top:0;background:#292544;color:#fff;z-index:2;white-space:nowrap}.nv-table th,.nv-table td{padding:9px;border-bottom:1px solid var(--border-color,rgba(130,130,150,.2));text-align:start;white-space:nowrap}.nv-table tbody tr.selected{background:rgba(65,125,190,.18)}.nv-link{border:0;background:transparent;color:#8d7ce2;text-decoration:underline;cursor:pointer;font:inherit}.nv-detail{margin:12px 0;padding:12px;border:1px solid var(--border-color,rgba(130,130,150,.25));border-radius:8px}.nv-note{opacity:.7;font-size:11px;margin-top:10px}`;
  return <section className="nova-vendors" dir={rtl ? "rtl" : "ltr"}>
    <style>{styles}</style>
    <div className="nv-command" role="toolbar" aria-label="Vendor commands">
      <button type="button" disabled={savingOrg || (!editingOrgId && !showNew)} onClick={() => { if (showNew) createNewSupplier(); else { const row = rows.find((item) => item.id === editingOrgId); if (row) saveOrganizationNumber(row); } }}>{t.save}</button>
      <button type="button" disabled={savingOrg} onClick={() => { setShowNew((value) => !value); setEditingOrgId(""); }}>{<Plus size={13}/>}{t.new}</button>
      <button type="button" disabled={savingOrg || !selected.length} onClick={deactivateSelectedSuppliers}><Trash2 size={13}/>{t.del}</button>
      {t.tabs.map((name, i) => <button type="button" key={name} onClick={() => {
        setActive(i);
        if (i === 1) onOpenPurchaseOrders?.();
        else if (i === 2) onOpenAccounts?.();
        else if (i === 3) { setView("all"); setQuery(""); setSelected([]); }
        else if (i === 4) { setView("active"); setQuery(""); setSelected([]); }
      }} aria-pressed={active === i}>{name}<ChevronDown size={11}/></button>)}
      <span className="nv-spacer"/>
      <button type="button" onClick={() => document.getElementById("nv-filter")?.focus()} aria-label={t.filter}><Search size={14}/></button>
      <button type="button" onClick={() => setCategoriesOpen(v => !v)}>{rtl ? "تصنيفات الموردين" : language === "fr" ? "Catégories" : "Supplier categories"}</button>
      <button type="button" onClick={load} disabled={loading} aria-label={t.loading}><RefreshCw size={14}/></button>
    </div>
    {categoriesOpen && <SupplierCategoriesPanel company={company} language={language}/>}
    {showNew && <div className="nv-detail">
      <strong>{rtl ? "إضافة مورد جديد" : language === "fr" ? "Ajouter un fournisseur" : "New vendor"}</strong>
      <div className="nv-command" style={{marginTop:8}}>
        <input placeholder={t.name} value={newDraft.name} onChange={e=>setNewDraft(v=>({...v,name:e.target.value}))}/>
        <input placeholder={t.account} value={newDraft.supplier_code} onChange={e=>setNewDraft(v=>({...v,supplier_code:e.target.value}))}/>\n        <input placeholder={t.org} value={newDraft.organization_number} onChange={e=>setNewDraft(v=>({...v,organization_number:e.target.value}))}/>
        <input placeholder={t.phone} value={newDraft.phone} onChange={e=>setNewDraft(v=>({...v,phone:e.target.value}))}/>
        <input placeholder={t.email} value={newDraft.email} onChange={e=>setNewDraft(v=>({...v,email:e.target.value}))}/>
        <input placeholder="WhatsApp (+971...)" value={newDraft.whatsapp || ""} onChange={e=>setNewDraft(v=>({...v,whatsapp:e.target.value}))}/>
        <input placeholder={rtl ? "الاسم القانوني" : language === "fr" ? "Raison sociale" : "Legal name"} value={newDraft.legal_name} onChange={e=>setNewDraft(v=>({...v,legal_name:e.target.value}))}/>
        <input placeholder={rtl ? "الرقم الضريبي" : language === "fr" ? "N° fiscal" : "Tax registration number"} value={newDraft.tax_registration_number} onChange={e=>setNewDraft(v=>({...v,tax_registration_number:e.target.value}))}/>
        <input placeholder={rtl ? "العملة الافتراضية" : language === "fr" ? "Devise par défaut" : "Default currency"} maxLength={3} value={newDraft.default_currency} onChange={e=>setNewDraft(v=>({...v,default_currency:e.target.value.toUpperCase()}))}/>
        <input type="number" min="0" max="365" placeholder={rtl ? "أيام السداد" : language === "fr" ? "Délai de paiement (jours)" : "Payment terms (days)"} value={newDraft.payment_terms_days} onChange={e=>setNewDraft(v=>({...v,payment_terms_days:e.target.value}))}/>
        <input placeholder={rtl ? "اسم البنك" : language === "fr" ? "Banque" : "Bank name"} value={newDraft.bank_name} onChange={e=>setNewDraft(v=>({...v,bank_name:e.target.value}))}/>
        <input placeholder={rtl ? "صاحب الحساب" : language === "fr" ? "Titulaire du compte" : "Account holder"} value={newDraft.bank_account_holder} onChange={e=>setNewDraft(v=>({...v,bank_account_holder:e.target.value}))}/>
        <input inputMode="numeric" maxLength={4} placeholder={rtl ? "آخر 4 أرقام من IBAN" : language === "fr" ? "4 derniers chiffres IBAN" : "IBAN last 4 digits"} value={newDraft.bank_iban_last4} onChange={e=>setNewDraft(v=>({...v,bank_iban_last4:e.target.value.replace(/\D/g,"").slice(0,4)}))}/>
        <input placeholder="SWIFT/BIC" value={newDraft.bank_swift_bic} onChange={e=>setNewDraft(v=>({...v,bank_swift_bic:e.target.value.toUpperCase()}))}/>
        <input placeholder={rtl ? "مرجع الشهادة" : language === "fr" ? "Référence du certificat" : "Certification reference"} value={newDraft.certification_reference} onChange={e=>setNewDraft(v=>({...v,certification_reference:e.target.value}))}/>
        <input type="date" aria-label={rtl ? "انتهاء الشهادة" : language === "fr" ? "Expiration du certificat" : "Certification expiry"} value={newDraft.certification_expiry_date} onChange={e=>setNewDraft(v=>({...v,certification_expiry_date:e.target.value ? new Date(e.target.value+"T00:00:00Z").toISOString() : ""}))}/>
        <button type="button" onClick={createNewSupplier} disabled={savingOrg || !newDraft.name.trim()}>{t.save}</button>
        <button type="button" onClick={()=>setShowNew(false)} disabled={savingOrg}>{rtl ? "إلغاء" : language === "fr" ? "Annuler" : "Cancel"}</button>
      </div>
    </div>}
    {active === 0 && <div className="nv-groups">{groups.map(([group, items]) => <div className="nv-group" key={group}><strong>{group}</strong>{items.map(item => <button type="button" key={item} onClick={() => runVendorAction(item)}>{item}</button>)}</div>)}</div>}
    <div className="nv-title"><h2>{NOVA_MODULE_TITLES[language]?.vendors || t.all}</h2><select value={view} onChange={e => setView(e.target.value)}><option value="all">{t.view}</option><option value="active">{rtl ? "نشط" : language === "fr" ? "Actifs" : "Active vendors"}</option><option value="hold">{rtl ? "موقوف" : language === "fr" ? "Bloqués" : "On hold"}</option></select></div>
    <div className="nv-filter-row">
      <div style={{position:"relative",flex:"1 1 240px",minWidth:220}}>
        <Search size={14} style={{position:"absolute",top:"50%",insetInlineStart:11,transform:"translateY(-50%)",opacity:.55}}/>
        <input id="nv-filter" className="nv-filter" style={{paddingInlineStart:34}} placeholder={t.filter} value={query} onChange={e => setQuery(e.target.value)}/>
      </div>
      <button type="button" onClick={()=>setFiltersOpen(v=>!v)} aria-expanded={filtersOpen}>{rtl?"الفلاتر":language==="fr"?"Filtres":"Filters"} <ChevronDown size={13}/></button>
      <div className="nv-status-tabs" role="group" aria-label={rtl?"حالة المورد":language==="fr"?"Statut fournisseur":"Vendor status"}>
        {[["all",rtl?"الكل":language==="fr"?"Tous":"All"],["active",rtl?"نشط":language==="fr"?"Actifs":"Active"],["hold",rtl?"محظور":language==="fr"?"Bloqués":"Blocked"]].map(([value,label])=><button key={value} type="button" className={view===value?"active":""} aria-pressed={view===value} onClick={()=>setView(value)}>{label}</button>)}
      </div>
      <span className="nv-results">{rtl?"النتائج":language==="fr"?"Résultats":"Results"}: {filtered.length}</span>
    </div>
    <AISmartSearch rows={rows} kind="vendors" language={language} onFiltersChange={setSmartFilters}/>
    {filtersOpen && <div className="nv-filter-panel" dir={rtl?"rtl":"ltr"}>
      {[
        ["accountText",rtl?"رقم حساب المورد":language==="fr"?"Compte fournisseur":"Vendor account","text"],
        ["nameText",rtl?"اسم المورد":language==="fr"?"Nom du fournisseur":"Vendor name","text"],
        ["projectText",rtl?"المشروع / المجموعة":language==="fr"?"Projet / groupe":"Project / group","text"],
      ].map(([key,label])=><label className="nv-filter-field" key={key}><span>{label}</span><div style={{position:"relative"}}><Search size={13} style={{position:"absolute",top:"50%",insetInlineStart:9,transform:"translateY(-50%)",opacity:.55}}/><input type="search" style={{paddingInlineStart:29}} placeholder={label} value={advancedFilters[key]||""} onChange={e=>setAdvancedFilters(v=>({...v,[key]:e.target.value}))}/></div></label>)}
      {[
        ["group",rtl?"المجموعة":language==="fr"?"Groupe":"Vendor group"],
        ["status",rtl?"الحالة":language==="fr"?"Statut":"Status"],
        ["currency",rtl?"العملة":language==="fr"?"Devise":"Currency"],
        ["paymentTerms",rtl?"شروط الدفع":language==="fr"?"Conditions de paiement":"Payment terms"],
        ["deliveryMode",rtl?"طريقة التسليم":language==="fr"?"Mode de livraison":"Delivery mode"],
        ["type",rtl?"النوع":language==="fr"?"Type":"Type"],
      ].map(([key,label])=>{
        const options=[...new Set(rows.map(row=>vendorValue(row,key)).filter(v=>v!==undefined&&v!==null&&v!=="").map(String))].sort((a,b)=>a.localeCompare(b));
        return <label className="nv-filter-field" key={key}><span>{label}</span><select value={advancedFilters[key]||""} onChange={e=>setAdvancedFilters(v=>({...v,[key]:e.target.value}))}><option value="">{rtl?"الكل":"All"}</option>{options.map(option=><option key={option} value={option}>{option}</option>)}</select></label>;
      })}
      <label className="nv-filter-field"><span>{rtl?"تاريخ التسجيل":language==="fr"?"Date d'inscription":"Registration date"}</span><span style={{display:"flex",gap:5}}><input aria-label="From" type="date" value={advancedFilters.dateFrom||""} onChange={e=>setAdvancedFilters(v=>({...v,dateFrom:e.target.value}))}/><input aria-label="To" type="date" value={advancedFilters.dateTo||""} onChange={e=>setAdvancedFilters(v=>({...v,dateTo:e.target.value}))}/></span></label>
      <div className="nv-filter-actions"><button type="button" onClick={()=>{setQuery("");setAdvancedFilters({});setView("all");}}>{rtl?"مسح":"Clear"}</button></div>
    </div>}
    {error && <p role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {loading ? <p><span className="nv-spinner" aria-hidden="true"/> {t.loading}</p> : <div className="nv-table-wrap"><table className="nv-table"><thead><tr>
      <th><input type="checkbox" checked={filtered.length > 0 && selected.length === filtered.length} onChange={e => setSelected(e.target.checked ? filtered.map(x => x.id) : [])}/></th>
      {[t.account,t.name,t.org,t.hold,t.phone,t.email,t.country,t.address,t.contacts].map(x => <th key={x}>{x}</th>)}
    </tr></thead><tbody>{filtered.map(x => <tr key={x.id} className={selected.includes(x.id) ? "selected" : ""}>
      <td><input type="checkbox" checked={selected.includes(x.id)} onChange={e => setSelected(v => e.target.checked ? [...v,x.id] : v.filter(id => id !== x.id))}/></td>
      <td><button className="nv-link" type="button" onClick={() => setDetail(x)}>{x.supplier_code || t.noCode}</button></td>
      <td>{x.name || t.noCode}</td><td>{editingOrgId === x.id ? <span style={{display:"inline-flex",gap:4,alignItems:"center"}}><input aria-label={t.org} value={organizationDraft} onChange={e=>setOrganizationDraft(e.target.value)} maxLength={100} style={{width:130}} onKeyDown={e=>{if(e.key==="Enter")saveOrganizationNumber(x);if(e.key==="Escape")setEditingOrgId("");}}/><button type="button" disabled={savingOrg} onClick={()=>saveOrganizationNumber(x)}>{savingOrg?"…":t.save}</button><button type="button" disabled={savingOrg} onClick={()=>setEditingOrgId("")}>×</button></span> : <button type="button" className="nv-link" onClick={()=>{setEditingOrgId(x.id);setOrganizationDraft(x.organization_number||"");}} title={rtl?"انقر لتعديل رقم المؤسسة":language==="fr"?"Cliquer pour modifier":"Click to edit"}>{x.organization_number || t.noCode}</button>}</td><td>{x.is_active === false ? (rtl ? "موقوف" : language === "fr" ? "Bloqué" : "On hold") : (rtl ? "لا" : language === "fr" ? "Non" : "No")}</td>
      <td>{x.phone || t.noCode}</td><td>{x.email || t.noCode}</td><td>{x.country || t.noCode}</td><td>{x.address || t.noCode}</td><td><button type="button" className="nv-link" onClick={() => openContacts(x)}>{t.contacts}</button></td>
    </tr>)}</tbody></table></div>}
    {!loading && !filtered.length && <p>{t.empty}</p>}
    {detail && <div className="nv-detail">
      <button className="nv-link" type="button" onClick={() => {setDetail(null);setContacts([]);}}>{rtl ? "إغلاق" : language === "fr" ? "Fermer" : "Close"}</button>
      <h3>{detail.name || detail.action || (rtl ? "تفاصيل المورد" : language === "fr" ? "Détails fournisseur" : "Vendor details")}</h3>
      {detail.id && <p>{detail.supplier_code || t.noCode} · {detail.name} · {detail.email || t.noCode} · {detail.phone || t.noCode} · {detail.whatsapp || "—"}</p>}
      {detail.id && detail.is_active !== false && <div className="nv-command" style={{marginTop:8}}>
        <input aria-label={t.name} placeholder={t.name} value={supplierEdit?.name ?? detail.name ?? ""} onChange={e=>setSupplierEdit(v=>({...v,name:e.target.value}))}/>
        <input aria-label={t.email} placeholder={t.email} value={supplierEdit?.email ?? detail.email ?? ""} onChange={e=>setSupplierEdit(v=>({...v,email:e.target.value}))}/>
        <input aria-label={t.phone} placeholder={t.phone} value={supplierEdit?.phone ?? detail.phone ?? ""} onChange={e=>setSupplierEdit(v=>({...v,phone:e.target.value}))}/>
        <input aria-label="WhatsApp" placeholder="WhatsApp (+971...)" value={supplierEdit?.whatsapp ?? detail.whatsapp ?? ""} onChange={e=>setSupplierEdit(v=>({...v,whatsapp:e.target.value}))}/>
        <input placeholder={rtl ? "الاسم القانوني" : language === "fr" ? "Raison sociale" : "Legal name"} value={supplierEdit?.legal_name ?? detail.legal_name ?? ""} onChange={e=>setSupplierEdit(v=>({...v,legal_name:e.target.value}))}/>
        <input placeholder={rtl ? "الرقم الضريبي" : language === "fr" ? "N° fiscal" : "Tax registration number"} value={supplierEdit?.tax_registration_number ?? detail.tax_registration_number ?? ""} onChange={e=>setSupplierEdit(v=>({...v,tax_registration_number:e.target.value}))}/>
        <input placeholder={rtl ? "العملة الافتراضية" : language === "fr" ? "Devise par défaut" : "Default currency"} maxLength={3} value={supplierEdit?.default_currency ?? detail.default_currency ?? ""} onChange={e=>setSupplierEdit(v=>({...v,default_currency:e.target.value.toUpperCase()}))}/>
        <input type="number" min="0" max="365" placeholder={rtl ? "أيام السداد" : language === "fr" ? "Délai de paiement (jours)" : "Payment terms (days)"} value={supplierEdit?.payment_terms_days ?? detail.payment_terms_days ?? ""} onChange={e=>setSupplierEdit(v=>({...v,payment_terms_days:e.target.value}))}/>
        <input placeholder={rtl ? "اسم البنك" : language === "fr" ? "Banque" : "Bank name"} value={supplierEdit?.bank_name ?? detail.bank_name ?? ""} onChange={e=>setSupplierEdit(v=>({...v,bank_name:e.target.value}))}/>
        <input placeholder={rtl ? "صاحب الحساب" : language === "fr" ? "Titulaire du compte" : "Account holder"} value={supplierEdit?.bank_account_holder ?? detail.bank_account_holder ?? ""} onChange={e=>setSupplierEdit(v=>({...v,bank_account_holder:e.target.value}))}/>
        <input inputMode="numeric" maxLength={4} placeholder={rtl ? "آخر 4 أرقام من IBAN" : language === "fr" ? "4 derniers chiffres IBAN" : "IBAN last 4 digits"} value={supplierEdit?.bank_iban_last4 ?? detail.bank_iban_last4 ?? ""} onChange={e=>setSupplierEdit(v=>({...v,bank_iban_last4:e.target.value.replace(/\D/g,"").slice(0,4)}))}/>
        <input placeholder="SWIFT/BIC" value={supplierEdit?.bank_swift_bic ?? detail.bank_swift_bic ?? ""} onChange={e=>setSupplierEdit(v=>({...v,bank_swift_bic:e.target.value.toUpperCase()}))}/>
        <input placeholder={rtl ? "مرجع الشهادة" : language === "fr" ? "Référence du certificat" : "Certification reference"} value={supplierEdit?.certification_reference ?? detail.certification_reference ?? ""} onChange={e=>setSupplierEdit(v=>({...v,certification_reference:e.target.value}))}/>
        <input type="date" aria-label={rtl ? "انتهاء الشهادة" : language === "fr" ? "Expiration du certificat" : "Certification expiry"} value={(supplierEdit?.certification_expiry_date ?? detail.certification_expiry_date ?? "").slice(0,10)} onChange={e=>setSupplierEdit(v=>({...v,certification_expiry_date:e.target.value ? new Date(e.target.value+"T00:00:00Z").toISOString() : null}))}/>
        <span>{rtl ? "حالة التحقق البنكي: " : language === "fr" ? "Vérification bancaire : " : "Bank verification: "}{t[detail.bank_verification_status === "verified" ? "bankVerified" : detail.bank_verification_status === "rejected" ? "bankRejected" : "bankUnverified"]}{detail.bank_reviewed_at ? ` · ${new Date(detail.bank_reviewed_at).toLocaleString()}` : ""}{detail.bank_verification_note ? ` · ${detail.bank_verification_note}` : ""}{detail.bank_details_updated_at ? ` · ${t.bankUpdatedAt}: ${new Date(detail.bank_details_updated_at).toLocaleString()}` : ""}</span>{detail.bank_details_updated_by && String(detail.bank_details_updated_by) === String(currentUserId) && <small>{t.bankMakerChecker}</small>}
        <button type="button" disabled={savingOrg || !supplierEdit} onClick={async()=>{setSavingOrg(true);try{const saved=await updateSupplier(company.id,detail.id,{...detail,...supplierEdit});setDetail(saved);setRows(rows.map(row=>row.id===saved.id?saved:row));setSupplierEdit(null);}catch(err){setError(err.message||t.notReady);}finally{setSavingOrg(false);}}}>{rtl ? "حفظ بيانات المورد" : language === "fr" ? "Enregistrer" : "Save supplier details"}</button>
        <button type="button" disabled={savingOrg || Boolean(supplierEdit) || detail.bank_verification_status === "verified" || (detail.bank_details_updated_by && String(detail.bank_details_updated_by) === String(currentUserId))} onClick={async()=>{setSavingOrg(true);setError("");try{const saved=await reviewSupplierBankDetails(company.id,detail.id,{status:"verified"});setDetail(saved);setRows(rows.map(row=>row.id===saved.id?saved:row));}catch(err){setError(err.message||t.notReady);}finally{setSavingOrg(false);}}}>{t.verifyBank}</button>
        <button type="button" disabled={savingOrg || Boolean(supplierEdit) || (detail.bank_details_updated_by && String(detail.bank_details_updated_by) === String(currentUserId))} onClick={async()=>{const reason=window.prompt(t.bankReviewReason);if(!reason?.trim())return;setSavingOrg(true);setError("");try{const saved=await reviewSupplierBankDetails(company.id,detail.id,{status:"rejected",note:reason.trim()});setDetail(saved);setRows(rows.map(row=>row.id===saved.id?saved:row));}catch(err){setError(err.message||t.notReady);}finally{setSavingOrg(false);}}}>{t.rejectBank}</button>
      </div>}
      {detail.id && <>

        <section className="nv-command" style={{marginTop:12,display:"block"}}>
          <strong>{t.documents}</strong>
          <form onSubmit={uploadDocument} className="nv-command" style={{marginTop:8,flexWrap:"wrap"}}>
            <select aria-label={t.documentType} value={documentDraft.document_type} onChange={e=>setDocumentDraft(v=>({...v,document_type:e.target.value}))}>
              <option value="bank_evidence">{t.bankEvidence}</option>
              <option value="certificate">{t.certificate}</option>
              <option value="tax_document">{t.taxDocument}</option>
              <option value="trade_license">{t.tradeLicense}</option>
              <option value="quality_certificate">{t.qualityCertificate}</option>
              <option value="other">{t.otherDocument}</option>
            </select>
            <input type="date" aria-label={t.expiresOn} value={documentDraft.expires_on} onChange={e=>setDocumentDraft(v=>({...v,expires_on:e.target.value}))}/>
            <input type="text" maxLength={1000} aria-label={t.documentNotes} placeholder={t.documentNotes} value={documentDraft.notes} onChange={e=>setDocumentDraft(v=>({...v,notes:e.target.value}))}/>
            <input type="file" accept="application/pdf,image/jpeg,image/png,image/webp" aria-label={t.chooseFile} onChange={e=>setDocumentDraft(v=>({...v,file:e.target.files?.[0]||null}))} required/>
            <button type="submit" disabled={documentSaving || !documentDraft.file}>{documentSaving ? "…" : t.uploadDocument}</button>
          </form>
          {documentsLoading ? <p>{t.documentsLoading}</p> : supplierDocuments.length === 0 ? <p>{t.documentEmpty}</p> : supplierDocuments.map(doc => (
            <div key={doc.id} className="nv-command" style={{justifyContent:"space-between",marginTop:6}}>
              <span>
                {t[doc.document_type === "bank_evidence" ? "bankEvidence" : doc.document_type === "certificate" ? "certificate" : doc.document_type === "tax_document" ? "taxDocument" : doc.document_type === "trade_license" ? "tradeLicense" : doc.document_type === "quality_certificate" ? "qualityCertificate" : "otherDocument"]}
                {" · "}{doc.original_filename}{" · "}{(doc.file_size / 1024).toFixed(1)} KB
                {doc.expires_on && <span>{" · "}{t.expiresOn}: {doc.expires_on}</span>}
                {doc.notes && <span>{" · "}{doc.notes}</span>}
              </span>
              <div>
                <button type="button" disabled={documentSaving} onClick={()=>downloadDocument(doc)}>{t.downloadDocument}</button>
                <button type="button" disabled={documentSaving} onClick={()=>archiveDocument(doc)}>{t.deactivateDocument}</button>
              </div>
            </div>
          ))}
        </section>
        <div className="nv-command">
          <strong>{t.contacts}</strong>
          <button type="button" onClick={() => openContacts(detail)} disabled={contactsLoading}>{rtl ? "تحديث" : language === "fr" ? "Actualiser" : "Refresh"}</button>
        </div>
        {contactsLoading ? <p>{t.loading}</p> : contacts.map(contact => <div key={contact.id} className="nv-command" style={{justifyContent:"space-between",marginTop:6}}>
          <span>{contact.name} {contact.is_primary ? "★" : ""} · {contact.job_title || "—"} · {contact.email || "—"} · {contact.phone || "—"} · {contact.whatsapp || "—"}</span>
          <button type="button" onClick={() => {setEditingContactId(contact.id);setContactDraft({name:contact.name||"",job_title:contact.job_title||"",email:contact.email||"",phone:contact.phone||"",whatsapp:contact.whatsapp||"",is_primary:Boolean(contact.is_primary)});}}>{rtl ? "تعديل" : language === "fr" ? "Modifier" : "Edit"}</button>
        </div>)}
        {detail.is_active !== false && <div className="nv-command" style={{marginTop:8}}>
          <input placeholder={rtl ? "اسم جهة الاتصال *" : language === "fr" ? "Nom du contact *" : "Contact name *"} value={contactDraft.name} onChange={e=>setContactDraft(v=>({...v,name:e.target.value}))}/>
          <input placeholder={rtl ? "المسمى الوظيفي" : language === "fr" ? "Fonction" : "Job title"} value={contactDraft.job_title} onChange={e=>setContactDraft(v=>({...v,job_title:e.target.value}))}/>
          <input type="email" placeholder={t.email} value={contactDraft.email} onChange={e=>setContactDraft(v=>({...v,email:e.target.value}))}/>
          <input placeholder={t.phone} value={contactDraft.phone} onChange={e=>setContactDraft(v=>({...v,phone:e.target.value}))}/>
          <input placeholder="WhatsApp (+971...)" value={contactDraft.whatsapp || ""} onChange={e=>setContactDraft(v=>({...v,whatsapp:e.target.value}))}/>
          <label><input type="checkbox" checked={contactDraft.is_primary} onChange={e=>setContactDraft(v=>({...v,is_primary:e.target.checked}))}/> {rtl ? "جهة الاتصال الرئيسية" : language === "fr" ? "Contact principal" : "Primary contact"}</label>
          <button type="button" disabled={savingContact || !contactDraft.name.trim()} onClick={saveContact}>{savingContact ? "…" : editingContactId ? (rtl ? "حفظ التعديل" : language === "fr" ? "Enregistrer" : "Save changes") : (rtl ? "إضافة جهة الاتصال" : language === "fr" ? "Ajouter le contact" : "Add contact")}</button>
          {editingContactId && <button type="button" disabled={savingContact} onClick={()=>{setEditingContactId("");setContactDraft({name:"",job_title:"",email:"",phone:"",whatsapp:"",is_primary:false});}}>{rtl ? "إلغاء التعديل" : language === "fr" ? "Annuler" : "Cancel edit"}</button>}
        </div>}
      </>}
      {detail.id && detail.is_active === false && <button type="button" disabled={savingOrg} onClick={()=>reactivateVendor(detail)}>{rtl ? "إلغاء الإيقاف وإعادة التفعيل" : language === "fr" ? "Réactiver le fournisseur" : "Reactivate vendor"}</button>}
    </div>}
  </section>;
}
