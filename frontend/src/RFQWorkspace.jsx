
import { useEffect, useMemo, useState } from "react";
import DocumentActionBar from "./DocumentActionBar";
import { openDocumentWindow } from "./documentPrint";
import {
  FileText,
  Plus,
  RefreshCw,
  Send,
  Lock,
  AlertCircle,
  CheckCircle2,
  Users,
  Award,
} from "lucide-react";

import {
  getSuppliers,
  getPurchaseRequests,
  submitPurchaseRequest,
  approvePurchaseRequest,
  getRFQs,
  createRFQ,
  createSupplier,
  issueRFQ,
  closeRFQ,
} from "./services/api";

import QuotationsWorkspace from "./QuotationsWorkspace";
import AwardWorkspace from "./AwardWorkspace";
import PurchaseOrdersWorkspace from "./PurchaseOrdersWorkspace";

const translations = {
  ar: {
    title: "طلبات عروض الأسعار",
    subtitle: "إنشاء وإدارة طلبات عروض الأسعار للموردين",
    new: "إنشاء RFQ",
    requests: "طلب الشراء",
    suppliers: "الموردون المدعوون",
    rfqTitle: "عنوان طلب عرض السعر",
    description: "الوصف",
    location: "موقع التسليم",
    delivery: "شروط التسليم",
    payment: "شروط الدفع",
    deadline: "آخر موعد لاستلام العروض",
    create: "إنشاء طلب عروض الأسعار",
    issue: "إصدار RFQ",
    close: "إغلاق RFQ",
    cancel: "إلغاء",
    refresh: "تحديث",
    empty: "لا توجد طلبات عروض أسعار حتى الآن.",
    noRequests: "لا توجد طلبات شراء متاحة.",
    noApprovedRequests: "لا توجد طلبات شراء معتمدة. أرسل الطلب للموافقة ثم اعتمده مسؤول المشتريات.",
    requestWorkflow: "حالة طلبات الشراء",
    requestDraft: "مسودة",
    requestSubmitted: "بانتظار الموافقة",
    requestApproved: "معتمد",
    requestRejected: "مرفوض",
    submitForApproval: "إرسال للموافقة",
    approveRequest: "اعتماد طلب الشراء",
    requestSubmittedSuccess: "تم إرسال طلب الشراء للموافقة.",
    requestApprovedSuccess: "تم اعتماد طلب الشراء.",
    noSuppliers: "لا توجد موردون مسجلون لهذه الشركة. أضف المورد هنا أو من دليل الموردين.",
    addSupplier: "إضافة مورد جديد",
    supplierName: "اسم المورد",
    supplierEmail: "البريد الإلكتروني للمورد",
    supplierPhone: "رقم الهاتف",
    saveSupplier: "حفظ وإضافة المورد",
    supplierAdded: "تمت إضافة المورد إلى دليل هذه الشركة واختياره لطلب RFQ.",
    selectRequest: "اختر طلب شراء",
    selectSuppliers: "اختر الموردين",
    status: "الحالة",
    number: "رقم RFQ",
    date: "تاريخ الإنشاء",
    draft: "مسودة",
    issued: "صادر",
    closed: "مغلق",
    loading: "جارٍ تحميل البيانات...",
    saving: "جارٍ الحفظ...",
    success: "تم تنفيذ العملية بنجاح.",
    rfqCreatedAndSent: "تم إنشاء طلب عروض الأسعار وإرسال الدعوات تلقائياً إلى الموردين عبر البريد الإلكتروني.",
    error: "تعذر تنفيذ العملية.",
    required: "يرجى اختيار طلب شراء ومورد واحد على الأقل وإدخال عنوان صحيح.",
    currency: "العملة",
    items: "الأصناف",
    invited: "الموردون",
    confirmIssue: "هل تريد إصدار طلب عروض الأسعار؟",
    confirmClose: "هل تريد إغلاق طلب عروض الأسعار؟",
    emailNotice:
      "تم إصدار الطلب وإرسال الدعوات عبر البريد الإلكتروني. يمكنك متابعة حالة كل دعوة من سجل الاتصالات.",
    award: "الترسية",
  },

  fr: {
    title: "Demandes de prix",
    subtitle: "Créer et gérer les demandes de prix fournisseurs",
    new: "Nouvelle demande",
    requests: "Demande d'achat",
    suppliers: "Fournisseurs invités",
    rfqTitle: "Titre de la demande",
    description: "Description",
    location: "Lieu de livraison",
    delivery: "Conditions de livraison",
    payment: "Conditions de paiement",
    deadline: "Date limite des offres",
    create: "Créer la demande de prix",
    issue: "Émettre RFQ",
    close: "Clôturer RFQ",
    cancel: "Annuler",
    refresh: "Actualiser",
    empty: "Aucune demande de prix.",
    noRequests: "Aucune demande d'achat disponible.",
    noApprovedRequests: "Aucune demande approuvée. Soumettez la demande puis faites-la approuver par le responsable des achats.",
    requestWorkflow: "Statut des demandes d'achat",
    requestDraft: "Brouillon",
    requestSubmitted: "En attente d'approbation",
    requestApproved: "Approuvée",
    requestRejected: "Rejetée",
    submitForApproval: "Soumettre pour approbation",
    approveRequest: "Approuver la demande",
    requestSubmittedSuccess: "La demande a été soumise pour approbation.",
    requestApprovedSuccess: "La demande d'achat a été approuvée.",
    noSuppliers: "Aucun fournisseur pour cette entreprise. Ajoutez-en un ici ou depuis le répertoire fournisseurs.",
    addSupplier: "Ajouter un fournisseur",
    supplierName: "Nom du fournisseur",
    supplierEmail: "E-mail du fournisseur",
    supplierPhone: "Téléphone",
    saveSupplier: "Enregistrer et sélectionner",
    supplierAdded: "Fournisseur ajouté à l’annuaire de cette entreprise et sélectionné.",
    selectRequest: "Choisir une demande d'achat",
    selectSuppliers: "Choisir les fournisseurs",
    status: "Statut",
    number: "Numéro RFQ",
    date: "Date de création",
    draft: "Brouillon",
    issued: "Émise",
    closed: "Clôturée",
    loading: "Chargement...",
    saving: "Enregistrement...",
    success: "Opération effectuée avec succès.",
    rfqCreatedAndSent: "La demande a été créée et les invitations ont été envoyées automatiquement par e-mail aux fournisseurs.",
    error: "Impossible d'effectuer l'opération.",
    required:
      "Choisissez une demande, au moins un fournisseur et un titre valide.",
    currency: "Devise",
    items: "Articles",
    invited: "Fournisseurs",
    confirmIssue: "Émettre cette demande de prix ?",
    confirmClose: "Clôturer cette demande de prix ?",
    emailNotice:
      "La demande est émise et les invitations ont été envoyées par e-mail. Consultez le journal des communications pour suivre chaque invitation.",
    award: "Attribution",
  },

  en: {
    title: "Requests for Quotation",
    subtitle: "Create and manage supplier quotation requests",
    new: "New RFQ",
    requests: "Purchase request",
    suppliers: "Invited suppliers",
    rfqTitle: "RFQ title",
    description: "Description",
    location: "Delivery location",
    delivery: "Delivery terms",
    payment: "Payment terms",
    deadline: "Quotation deadline",
    create: "Create RFQ",
    issue: "Issue RFQ",
    close: "Close RFQ",
    cancel: "Cancel",
    refresh: "Refresh",
    empty: "No RFQs available yet.",
    noRequests: "No purchase requests available.",
    noApprovedRequests: "No approved purchase requests. Submit a request for approval, then have a procurement manager approve it.",
    requestWorkflow: "Purchase request status",
    requestDraft: "Draft",
    requestSubmitted: "Pending approval",
    requestApproved: "Approved",
    requestRejected: "Rejected",
    submitForApproval: "Submit for approval",
    approveRequest: "Approve purchase request",
    requestSubmittedSuccess: "Purchase request submitted for approval.",
    requestApprovedSuccess: "Purchase request approved.",
    noSuppliers: "No suppliers are registered for this company. Add one here or from the supplier directory.",
    addSupplier: "Add a supplier",
    supplierName: "Supplier name",
    supplierEmail: "Supplier email",
    supplierPhone: "Phone number",
    saveSupplier: "Save and select supplier",
    supplierAdded: "Supplier added to this company’s directory and selected for the RFQ.",
    selectRequest: "Select a purchase request",
    selectSuppliers: "Select suppliers",
    status: "Status",
    number: "RFQ number",
    date: "Created",
    draft: "Draft",
    issued: "Issued",
    closed: "Closed",
    loading: "Loading...",
    saving: "Saving...",
    success: "Operation completed successfully.",
    rfqCreatedAndSent: "The RFQ was created and invitations were automatically emailed to the selected suppliers.",
    error: "The operation could not be completed.",
    required:
      "Select a purchase request, at least one supplier and a valid title.",
    currency: "Currency",
    items: "Items",
    invited: "Suppliers",
    confirmIssue: "Issue this RFQ?",
    confirmClose: "Close this RFQ?",
    emailNotice:
      "The RFQ has been issued and invitations have been emailed. Check the communications log to track each invitation.",
    award: "Award",
  },
};

const statusLabel = (status, t) => {
  if (status === "issued") return t.issued;
  if (status === "closed") return t.closed;
  return t.draft;
};

const purchaseRequestStatusLabel = (status, t) => {
  if (status === "submitted") return t.requestSubmitted;
  if (status === "approved") return t.requestApproved;
  if (status === "rejected") return t.requestRejected;
  return t.requestDraft;
};

export default function RFQWorkspace({
  company,
  language = "ar",
}) {
  const t = translations[language] || translations.ar;
  const rtl = language === "ar";

  const [requests, setRequests] = useState([]);
  const [suppliers, setSuppliers] = useState([]);
  const [rfqs, setRfqs] = useState([]);
  const [selectedRfqId, setSelectedRfqId] = useState("");

  const [formOpen, setFormOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [loading, setLoading] = useState(false);

  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [supplierDraft, setSupplierDraft] = useState({ name: "", email: "", phone: "" });
  const [addingSupplier, setAddingSupplier] = useState(false);

  const [form, setForm] = useState({
    purchase_request_id: "",
    title: "",
    description: "",
    delivery_location: "",
    delivery_terms: "",
    payment_terms: "",
    closing_at: "",
    supplier_ids: [],
  });

  async function loadData() {
    if (!company?.id) return;

    setLoading(true);
    setError("");

    try {
      const [
        requestData,
        supplierData,
        rfqData,
      ] = await Promise.all([
        getPurchaseRequests(company.id),
        getSuppliers(company.id),
        getRFQs(company.id),
      ]);

      setRequests(
        Array.isArray(requestData) ? requestData : []
      );

      setSuppliers(
        Array.isArray(supplierData) ? supplierData : []
      );

      setRfqs(
        Array.isArray(rfqData) ? rfqData : []
      );
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadData();
  }, [company?.id]);

  const selectedRfq = useMemo(() => rfqs.find((item) => String(item.id) === String(selectedRfqId)), [rfqs, selectedRfqId]);

  function printSelectedRfq(autoPrint) {
    if (!selectedRfq) return;
    openDocumentWindow({
      title: selectedRfq.rfq_number || t.number,
      language,
      autoPrint,
      fields: [[t.number, selectedRfq.rfq_number || selectedRfq.id], [t.rfqTitle, selectedRfq.title], [t.status, statusLabel(selectedRfq.status, t)], [t.currency, selectedRfq.currency], [t.description, selectedRfq.description], [t.location, selectedRfq.delivery_location], [t.delivery, selectedRfq.delivery_terms], [t.payment, selectedRfq.payment_terms], [t.deadline, selectedRfq.closing_at ? new Date(selectedRfq.closing_at).toLocaleString() : "—"]],
      columns: [t.item, t.description, t.quantity, t.currency],
      rows: (selectedRfq.items || []).map((item) => [item.item_description, item.specification || "—", item.quantity, selectedRfq.currency]),
    });
  }

  function updateField(field, value) {
    setForm((current) => ({
      ...current,
      [field]: value,
    }));
  }

  function toggleSupplier(id) {
    setForm((current) => {
      const exists = current.supplier_ids.includes(id);

      return {
        ...current,
        supplier_ids: exists
          ? current.supplier_ids.filter(
              (item) => item !== id
            )
          : [...current.supplier_ids, id],
      };
    });
  }

  async function handleAddSupplier() {
    if (!company?.id || !supplierDraft.name.trim() || !supplierDraft.email.trim() || addingSupplier) return;
    setAddingSupplier(true);
    setError("");
    setNotice("");
    try {
      const created = await createSupplier(company.id, {
        name: supplierDraft.name,
        email: supplierDraft.email,
        phone: supplierDraft.phone,
      });
      setSuppliers((current) => [...current.filter((item) => item.id !== created.id), created]);
      setForm((current) => ({
        ...current,
        supplier_ids: [...new Set([...current.supplier_ids, created.id])],
      }));
      setSupplierDraft({ name: "", email: "", phone: "" });
      setNotice(t.supplierAdded);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setAddingSupplier(false);
    }
  }

  function resetForm() {
    setForm({
      purchase_request_id: "",
      title: "",
      description: "",
      delivery_location: "",
      delivery_terms: "",
      payment_terms: "",
      closing_at: "",
      supplier_ids: [],
    });

    setFormOpen(false);
  }

  async function submitRFQ(event) {
    event.preventDefault();

    setError("");
    setNotice("");

    if (
      !form.purchase_request_id ||
      form.title.trim().length < 2 ||
      form.supplier_ids.length === 0
    ) {
      setError(t.required);
      return;
    }

    setSaving(true);

    try {
      const createdRFQ = await createRFQ(company.id, {
        ...form,
        currency: company.currency || "AED",
        closing_at: form.closing_at
          ? new Date(form.closing_at).toISOString()
          : null,
      });

      // Creating an RFQ now immediately issues its supplier invitations.
      // The backend records each delivery and prevents duplicate retries.
      await issueRFQ(company.id, createdRFQ.id);

      resetForm();

      await loadData();

      setNotice(t.rfqCreatedAndSent);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setSaving(false);
    }
  }

  async function handleIssue(rfqId) {
    if (!window.confirm(t.confirmIssue)) return;

    setSaving(true);
    setError("");
    setNotice("");

    try {
      await issueRFQ(company.id, rfqId);

      await loadData();

      setNotice(t.success);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setSaving(false);
    }
  }

  async function handleClose(rfqId) {
    if (!window.confirm(t.confirmClose)) return;

    setSaving(true);
    setError("");
    setNotice("");

    try {
      await closeRFQ(company.id, rfqId);

      await loadData();

      setNotice(t.success);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setSaving(false);
    }
  }

  async function handleSubmitRequest(requestId) {
    setSaving(true);
    setError("");
    setNotice("");
    try {
      await submitPurchaseRequest(company.id, requestId);
      await loadData();
      setNotice(t.requestSubmittedSuccess);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setSaving(false);
    }
  }

  async function handleApproveRequest(requestId) {
    if (!window.confirm(t.approveRequest + "?")) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      await approvePurchaseRequest(company.id, requestId);
      await loadData();
      setNotice(t.requestApprovedSuccess);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setSaving(false);
    }
  }

  const styles = `
    .nova-rfq{
      margin:28px 0;
      padding:20px;
      border:1px solid var(--border-color,rgba(130,130,150,.22));
      border-radius:17px;
      background:var(--card-bg,rgba(120,120,140,.04))
    }

    .nova-rfq-head,
    .nova-rfq-actions,
    .nova-rfq-top{
      display:flex;
      justify-content:space-between;
      align-items:center;
      gap:12px;
      flex-wrap:wrap
    }

    .nova-rfq h2{
      font-size:20px;
      margin:0 0 6px
    }

    .nova-rfq h3{
      font-size:15px;
      margin:0 0 14px
    }

    .nova-rfq p{
      font-size:13px;
      line-height:1.7;
      opacity:.75
    }

    .nova-rfq-btn{
      border:1px solid var(--border-color,rgba(130,130,150,.3));
      border-radius:10px;
      padding:10px 14px;
      background:var(--input-bg,transparent);
      color:inherit;
      font:inherit;
      font-size:13px;
      font-weight:700;
      display:inline-flex;
      align-items:center;
      gap:7px;
      cursor:pointer
    }

    .nova-rfq-btn.primary{
      background:var(--accent,#6752d5);
      border-color:var(--accent,#6752d5);
      color:white
    }

    .nova-rfq-btn:disabled{
      opacity:.55;
      cursor:wait
    }

    .nova-rfq-form,
    .nova-rfq-grid{
      display:grid;
      grid-template-columns:repeat(2,minmax(0,1fr));
      gap:12px
    }

    .nova-rfq-field{
      display:flex;
      flex-direction:column;
      gap:6px;
      min-width:0
    }

    .nova-rfq-field.full{
      grid-column:1/-1
    }

    .nova-rfq-field label{
      font-size:12px;
      font-weight:700
    }

    .nova-rfq-field input,
    .nova-rfq-field select,
    .nova-rfq-field textarea{
      width:100%;
      box-sizing:border-box;
      padding:10px;
      border:1px solid var(--border-color,rgba(130,130,150,.3));
      border-radius:9px;
      background:var(--input-bg,transparent);
      color:inherit;
      font:inherit;
      font-size:13px
    }

    .nova-rfq-field textarea{
      min-height:65px
    }

    .nova-rfq-panel{
      border:1px solid var(--border-color,rgba(130,130,150,.25));
      border-radius:13px;
      padding:16px;
      margin:15px 0
    }

    .nova-rfq-suppliers{
      display:grid;
      grid-template-columns:repeat(auto-fit,minmax(190px,1fr));
      gap:8px
    }

    .nova-rfq-supplier{
      display:flex;
      align-items:center;
      gap:8px;
      border:1px solid var(--border-color,rgba(130,130,150,.25));
      border-radius:9px;
      padding:10px;
      font-size:13px
    }

    .nova-rfq-card{
      border:1px solid var(--border-color,rgba(130,130,150,.23));
      border-radius:13px;
      padding:15px;
      margin:12px 0
    }

    .nova-rfq-tag{
      font-size:11px;
      padding:5px 9px;
      border-radius:20px;
      background:var(--accent-soft);
      color:var(--accent-strong);
      font-weight:700
    }

    .nova-rfq-meta{
      display:flex;
      gap:13px;
      flex-wrap:wrap;
      font-size:12px;
      opacity:.75;
      margin:10px 0
    }

    .nova-rfq-alert{
      padding:11px 13px;
      border-radius:9px;
      margin:12px 0;
      font-size:13px;
      display:flex;
      gap:8px
    }

    .nova-rfq-alert.error{
      background:color-mix(in srgb,var(--danger,#d84b4b) 10%,var(--surface,white));
      color:var(--danger,#d84b4b)
    }

    .nova-rfq-alert.success{
      background:color-mix(in srgb,var(--success,#239c70) 10%,var(--surface,white));
      color:var(--success,#239c70)
    }

    .nova-rfq-email-note{
      padding:10px 12px;
      border-radius:9px;
      background:rgba(220,160,40,.1);
      font-size:12px;
      line-height:1.7;
      margin:12px 0
    }

    .nova-rfq-award-title{
      display:flex;
      align-items:center;
      gap:7px;
      font-size:13px;
      font-weight:700;
      margin:14px 0 4px
    }

    @media(max-width:650px){
      .nova-rfq-form,
      .nova-rfq-grid{
        grid-template-columns:1fr
      }

      .nova-rfq-field.full{
        grid-column:auto
      }
    }
  `;

  return (
    <>
      <style>{styles}</style>

      <section
        className="nova-rfq"
        dir={rtl ? "rtl" : "ltr"}
      >
        <div className="nova-rfq-head">
          <div>
            <h2>
              <FileText
                size={19}
                style={{ verticalAlign: "middle" }}
              />{" "}
              {t.title}
            </h2>

            <p>
              {t.subtitle} · {company?.name}
            </p>
          </div>

          <div className="nova-rfq-actions">
            <button
              className="nova-rfq-btn"
              onClick={loadData}
              disabled={loading || saving}
              type="button"
            >
              <RefreshCw size={15} />
              {t.refresh}
            </button>

            <button
              type="button"
              className="nova-rfq-btn primary"
              onClick={() =>
                setFormOpen((value) => !value)
              }
            >
              <Plus size={15} />
              {t.new}
            </button>
          </div>
        </div>

        <DocumentActionBar language={language} selectedLabel={selectedRfq ? (selectedRfq.rfq_number || t.number) : ""} onView={selectedRfq ? () => printSelectedRfq(false) : undefined} onDownload={selectedRfq ? () => printSelectedRfq(true) : undefined} onPrint={selectedRfq ? () => printSelectedRfq(true) : undefined} />

        {error && (
          <div className="nova-rfq-alert error">
            <AlertCircle size={16} />
            {error}
          </div>
        )}

        {notice && (
          <div className="nova-rfq-alert success">
            <CheckCircle2 size={16} />
            {notice}
          </div>
        )}

        <section className="nova-rfq-panel">
          <h3>{t.requestWorkflow}</h3>
          {requests.length === 0 && <p>{t.noRequests}</p>}
          {requests.map((requestItem) => (
            <div className="nova-rfq-card" key={requestItem.id}>
              <div className="nova-rfq-top">
                <div>
                  <strong>{requestItem.request_number || requestItem.id}</strong>
                  <p>{requestItem.description || requestItem.department || ""}</p>
                </div>
                <span className="nova-rfq-tag">{purchaseRequestStatusLabel(requestItem.status, t)}</span>
              </div>
              <div className="nova-rfq-meta">
                <span>{t.items}: {requestItem.items?.length || 0}</span>
                {requestItem.rejection_reason && <span>{requestItem.rejection_reason}</span>}
              </div>
              {requestItem.status === "draft" && (
                <div className="nova-rfq-actions">
                  <button type="button" className="nova-rfq-btn primary" disabled={saving} onClick={() => handleSubmitRequest(requestItem.id)}>{t.submitForApproval}</button>
                </div>
              )}
              {requestItem.status === "submitted" && (
                <div className="nova-rfq-actions">
                  <button type="button" className="nova-rfq-btn primary" disabled={saving} onClick={() => handleApproveRequest(requestItem.id)}><CheckCircle2 size={15} /> {t.approveRequest}</button>
                </div>
              )}
            </div>
          ))}
        </section>

        {formOpen && (
          <form
            className="nova-rfq-panel"
            onSubmit={submitRFQ}
          >
            <h3>{t.new}</h3>

            {requests.length === 0 && (
              <p>{t.noRequests}</p>
            )}

            {suppliers.length === 0 && (
              <p>{t.noSuppliers}</p>
            )}

            <div className="nova-rfq-form">
              <div className="nova-rfq-field full">
                <label>{t.requests} *</label>

                {requests.length > 0 && !requests.some((requestItem) => requestItem.status === "approved") && (
                  <p>{t.noApprovedRequests}</p>
                )}
                <select
                  value={form.purchase_request_id}
                  onChange={(event) =>
                    updateField(
                      "purchase_request_id",
                      event.target.value
                    )
                  }
                  required
                >
                  <option value="">
                    {t.selectRequest}
                  </option>

                  {requests.filter((requestItem) => requestItem.status === "approved").map((requestItem) => (
                    <option
                      key={requestItem.id}
                      value={requestItem.id}
                    >
                      {requestItem.request_number ||
                        requestItem.id}{" "}
                      —{" "}
                      {requestItem.description ||
                        requestItem.department ||
                        ""}
                    </option>
                  ))}
                </select>
              </div>

              <div className="nova-rfq-field full">
                <label>{t.rfqTitle} *</label>

                <input
                  value={form.title}
                  onChange={(event) =>
                    updateField("title", event.target.value)
                  }
                  minLength={2}
                  maxLength={250}
                  required
                />
              </div>

              <div className="nova-rfq-field full">
                <label>{t.description}</label>

                <textarea
                  value={form.description}
                  onChange={(event) =>
                    updateField("description", event.target.value)
                  }
                />
              </div>

              <div className="nova-rfq-field">
                <label>{t.location}</label>

                <input
                  value={form.delivery_location}
                  onChange={(event) =>
                    updateField(
                      "delivery_location",
                      event.target.value
                    )
                  }
                />
              </div>

              <div className="nova-rfq-field">
                <label>{t.deadline}</label>

                <input
                  type="datetime-local"
                  value={form.closing_at}
                  onChange={(event) =>
                    updateField("closing_at", event.target.value)
                  }
                />
              </div>

              <div className="nova-rfq-field">
                <label>{t.delivery}</label>

                <textarea
                  value={form.delivery_terms}
                  onChange={(event) =>
                    updateField(
                      "delivery_terms",
                      event.target.value
                    )
                  }
                />
              </div>

              <div className="nova-rfq-field">
                <label>{t.payment}</label>

                <textarea
                  value={form.payment_terms}
                  onChange={(event) =>
                    updateField(
                      "payment_terms",
                      event.target.value
                    )
                  }
                />
              </div>
            </div>

            <div className="nova-rfq-panel">
              <h3>
                <Users
                  size={16}
                  style={{ verticalAlign: "middle" }}
                />{" "}
                {t.selectSuppliers} *
              </h3>

              <div className="nova-rfq-grid" style={{ marginBottom: 14 }}>
                <div className="nova-rfq-field">
                  <label>{t.supplierName} *</label>
                  <input value={supplierDraft.name} onChange={(event) => setSupplierDraft((current) => ({ ...current, name: event.target.value }))} required maxLength={200} />
                </div>
                <div className="nova-rfq-field">
                  <label>{t.supplierEmail} *</label>
                  <input type="email" value={supplierDraft.email} onChange={(event) => setSupplierDraft((current) => ({ ...current, email: event.target.value }))} required maxLength={254} />
                </div>
                <div className="nova-rfq-field">
                  <label>{t.supplierPhone}</label>
                  <input value={supplierDraft.phone} onChange={(event) => setSupplierDraft((current) => ({ ...current, phone: event.target.value }))} maxLength={40} />
                </div>
                <div className="nova-rfq-field" style={{ justifyContent: "end" }}>
                  <button type="button" onClick={handleAddSupplier} className="nova-rfq-btn" disabled={addingSupplier || !supplierDraft.name.trim() || !supplierDraft.email.trim()}>
                    <Plus size={14} /> {addingSupplier ? t.saving : t.saveSupplier}
                  </button>
                </div>
              </div>

              <div className="nova-rfq-suppliers">
                {suppliers.map((supplier) => (
                  <label
                    className="nova-rfq-supplier"
                    key={supplier.id}
                  >
                    <input
                      type="checkbox"
                      checked={form.supplier_ids.includes(
                        supplier.id
                      )}
                      onChange={() =>
                        toggleSupplier(supplier.id)
                      }
                    />

                    <span>{supplier.name}</span>
                  </label>
                ))}
              </div>
            </div>

            <div className="nova-rfq-actions">
              <button
                type="button"
                className="nova-rfq-btn"
                onClick={resetForm}
              >
                {t.cancel}
              </button>

              <button
                type="submit"
                className="nova-rfq-btn primary"
                disabled={
                  saving ||
                  !requests.some((requestItem) => requestItem.status === "approved") ||
                  suppliers.length === 0
                }
              >
                <Plus size={15} />
                {saving ? t.saving : t.create}
              </button>
            </div>
          </form>
        )}

        <div className="nova-rfq-meta">
          <span>{rfqs.length} RFQ</span>
          <span>
            {suppliers.length} {t.suppliers}
          </span>
          <span>
            {requests.length} {t.requests}
          </span>
        </div>

        {loading && <p>{t.loading}</p>}

        {!loading && rfqs.length === 0 && (
          <div className="nova-rfq-card">
            <p>{t.empty}</p>
          </div>
        )}

        {rfqs.map((rfq) => (
          <article
            className="nova-rfq-card"
            key={rfq.id}
          >
            <div className="nova-rfq-top">
              <input type="checkbox" aria-label={rfq.rfq_number || t.number} checked={String(selectedRfqId) === String(rfq.id)} onChange={(event) => setSelectedRfqId(event.target.checked ? rfq.id : "")} />
              <div>
                <strong>{rfq.rfq_number}</strong>
                <p>{rfq.title}</p>
              </div>

              <span className="nova-rfq-tag">
                {statusLabel(rfq.status, t)}
              </span>
            </div>

            <div className="nova-rfq-meta">
              <span>
                {t.currency}: {rfq.currency}
              </span>

              <span>
                {t.items}: {rfq.items?.length || 0}
              </span>

              <span>
                {t.invited}: {rfq.suppliers?.length || 0}
              </span>

              <span>
                {t.date}:{" "}
                {rfq.created_at
                  ? new Date(
                      rfq.created_at
                    ).toLocaleDateString()
                  : "—"}
              </span>
            </div>

            {rfq.status === "draft" && (
              <div className="nova-rfq-actions">
                <button
                  type="button"
                  className="nova-rfq-btn primary"
                  onClick={() => handleIssue(rfq.id)}
                  disabled={saving}
                >
                  <Send size={14} />
                  {t.issue}
                </button>
              </div>
            )}

            {rfq.status === "issued" && (
              <>
                <div className="nova-rfq-email-note">
                  {t.emailNotice}
                </div>

                <div className="nova-rfq-actions">
                  <button
                    type="button"
                    className="nova-rfq-btn"
                    onClick={() => handleClose(rfq.id)}
                    disabled={saving}
                  >
                    <Lock size={14} />
                    {t.close}
                  </button>
                </div>
              </>
            )}

            {(rfq.status === "issued" ||
              rfq.status === "closed") && (
              <QuotationsWorkspace
                company={company}
                rfq={rfq}
                suppliers={suppliers}
                language={language}
              />
            )}

            {rfq.status === "closed" && (
              <>
                <div className="nova-rfq-award-title">
                  <Award size={16} />
                  {t.award}
                </div>

                <AwardWorkspace
                  company={company}
                  rfq={rfq}
                  suppliers={suppliers}
                  language={language}
                />

                <PurchaseOrdersWorkspace
                  company={company}
                  rfq={rfq}
                  language={language}
                />
              </>
            )}
          </article>
        ))}
      </section>
    </>
  );
}
