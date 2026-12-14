
import { useCallback, useEffect, useMemo, useState } from "react";
import { Eye, X, RefreshCw, CheckCircle2, AlertCircle } from "lucide-react";

import {
  getAwardQuotations,
  getAwardDecisions,
  getAwardAudit,
  createAwardDecision,
  resubmitAwardDecision,
  approveAwardDecision,
  rejectAwardDecision,
} from "./services/awards";

const translations = {
  ar: {
    title: "قرار الترسية",
    subtitle: "اختيار المورد وإرسال القرار للاعتماد",
    quotations: "العروض المستلمة",
    noQuotations: "لا توجد عروض أسعار مستلمة حتى الآن.",
    supplier: "المورد",
    quotation: "رقم العرض",
    amount: "القيمة الإجمالية",
    delivery: "مدة التوريد",
    days: "يوم",
    received: "تاريخ الاستلام",
    select: "اختيار هذا العرض",
    selected: "العرض المختار",
    reason: "سبب اختيار المورد",
    reasonHint: "اشرح أسباب اختيار هذا المورد (10 أحرف على الأقل).",
    notes: "ملاحظات إضافية",
    create: "إرسال قرار الترسية للاعتماد",
    resubmit: "إعادة إرسال القرار للاعتماد",
    decision: "قرار الترسية الحالي",
    status: "الحالة",
    pending: "بانتظار الاعتماد",
    approved: "تمت الموافقة",
    rejected: "مرفوض",
    amountAwarded: "قيمة الترسية",
    reasonLabel: "سبب الاختيار",
    reviewerComment: "تعليق المراجع",
    reviewComment: "تعليق الاعتماد أو الرفض",
    approve: "اعتماد القرار",
    reject: "رفض القرار",
    audit: "سجل الإجراءات",
    hideAudit: "إخفاء السجل",
    noAudit: "لا توجد إجراءات مسجلة.",
    refresh: "تحديث",
    loading: "جارٍ تحميل البيانات...",
    saving: "جارٍ تنفيذ العملية...",
    success: "تم تنفيذ العملية بنجاح.",
    error: "تعذر تنفيذ العملية.",
    closedOnly: "يجب إغلاق طلب عروض الأسعار قبل إنشاء قرار الترسية.",
    noSelection: "اختر عرض سعر أولاً.",
    reasonRequired: "يرجى إدخال سبب اختيار واضح (10 أحرف على الأقل).",
    commentRequired: "يرجى إدخال تعليق لا يقل عن 3 أحرف.",
    noDecision: "لم يتم إنشاء قرار ترسية لهذا الطلب بعد.",
    auditCreated: "إنشاء القرار",
    auditApproved: "اعتماد القرار",
    auditRejected: "رفض القرار",
    auditResubmitted: "إعادة تقديم القرار",
    currency: "العملة",
    validity: "صلاحية العرض",
    payment: "شروط الدفع",
    deliveryTerms: "شروط التسليم",
    notAvailable: "غير محدد",
    preview: "معاينة",
    details: "التفاصيل",
    close: "إغلاق",
    quotationDetails: "تفاصيل عرض السعر",
    decisionDetails: "تفاصيل قرار الترسية",
    description: "الوصف",
    reference: "المرجع",
    total: "الإجمالي",
    selection: "العرض المختار",
    reviewDetails: "تفاصيل المراجعة",
    date: "التاريخ",
    resultCount: "عدد العروض",
    decisionNotes: "ملاحظات القرار",
    deliveryDays: "مدة التوريد",
    noComment: "لا يوجد تعليق",
  },

  fr: {
    title: "Décision d'attribution",
    subtitle: "Sélectionner le fournisseur et soumettre la décision",
    quotations: "Offres reçues",
    noQuotations: "Aucune offre reçue pour le moment.",
    supplier: "Fournisseur",
    quotation: "N° de l'offre",
    amount: "Montant total",
    delivery: "Délai de livraison",
    days: "jours",
    received: "Date de réception",
    select: "Sélectionner cette offre",
    selected: "Offre sélectionnée",
    reason: "Motif du choix du fournisseur",
    reasonHint: "Expliquez le choix du fournisseur (10 caractères minimum).",
    notes: "Notes complémentaires",
    create: "Soumettre pour approbation",
    resubmit: "Soumettre à nouveau",
    decision: "Décision actuelle",
    status: "Statut",
    pending: "En attente d'approbation",
    approved: "Approuvée",
    rejected: "Rejetée",
    amountAwarded: "Montant attribué",
    reasonLabel: "Motif de sélection",
    reviewerComment: "Commentaire du réviseur",
    reviewComment: "Commentaire d'approbation ou de rejet",
    approve: "Approuver",
    reject: "Rejeter",
    audit: "Historique des actions",
    hideAudit: "Masquer l'historique",
    noAudit: "Aucune action enregistrée.",
    refresh: "Actualiser",
    loading: "Chargement...",
    saving: "Traitement en cours...",
    success: "Opération effectuée avec succès.",
    error: "Impossible d'effectuer l'opération.",
    closedOnly: "La RFQ doit être clôturée avant de créer une décision.",
    noSelection: "Sélectionnez d'abord une offre.",
    reasonRequired: "Veuillez saisir un motif d'au moins 10 caractères.",
    commentRequired: "Le commentaire doit contenir au moins 3 caractères.",
    noDecision: "Aucune décision n'a encore été créée.",
    auditCreated: "Décision créée",
    auditApproved: "Décision approuvée",
    auditRejected: "Décision rejetée",
    auditResubmitted: "Décision soumise à nouveau",
    currency: "Devise",
    validity: "Validité de l'offre",
    payment: "Conditions de paiement",
    deliveryTerms: "Conditions de livraison",
    notAvailable: "Non spécifié",
    preview: "Aperçu",
    details: "Détails",
    close: "Fermer",
    quotationDetails: "Détails de l'offre",
    decisionDetails: "Détails de la décision",
    description: "Description",
    reference: "Référence",
    total: "Total",
    selection: "Offre sélectionnée",
    reviewDetails: "Détails de révision",
    date: "Date",
    resultCount: "Nombre d'offres",
    decisionNotes: "Notes de décision",
    deliveryDays: "Délai de livraison",
    noComment: "Aucun commentaire",
  },

  en: {
    title: "Award Decision",
    subtitle: "Select a supplier and submit the award for approval",
    quotations: "Received quotations",
    noQuotations: "No quotations have been received yet.",
    supplier: "Supplier",
    quotation: "Quotation number",
    amount: "Total amount",
    delivery: "Delivery time",
    days: "days",
    received: "Received",
    select: "Select this quotation",
    selected: "Selected quotation",
    reason: "Supplier selection reason",
    reasonHint: "Explain why this supplier was selected (minimum 10 characters).",
    notes: "Additional notes",
    create: "Submit award for approval",
    resubmit: "Resubmit award for approval",
    decision: "Current award decision",
    status: "Status",
    pending: "Pending approval",
    approved: "Approved",
    rejected: "Rejected",
    amountAwarded: "Awarded amount",
    reasonLabel: "Selection reason",
    reviewerComment: "Reviewer comment",
    reviewComment: "Approval or rejection comment",
    approve: "Approve decision",
    reject: "Reject decision",
    audit: "Action history",
    hideAudit: "Hide history",
    noAudit: "No actions recorded.",
    refresh: "Refresh",
    loading: "Loading...",
    saving: "Processing...",
    success: "Operation completed successfully.",
    error: "The operation could not be completed.",
    closedOnly: "The RFQ must be closed before creating an award decision.",
    noSelection: "Select a quotation first.",
    reasonRequired: "Enter a selection reason of at least 10 characters.",
    commentRequired: "Enter a comment of at least 3 characters.",
    noDecision: "No award decision has been created yet.",
    auditCreated: "Decision created",
    auditApproved: "Decision approved",
    auditRejected: "Decision rejected",
    auditResubmitted: "Decision resubmitted",
    currency: "Currency",
    validity: "Quotation validity",
    payment: "Payment terms",
    deliveryTerms: "Delivery terms",
    notAvailable: "Not specified",
    preview: "Preview",
    details: "Details",
    close: "Close",
    quotationDetails: "Quotation details",
    decisionDetails: "Award decision details",
    description: "Description",
    reference: "Reference",
    total: "Total",
    selection: "Selected quotation",
    reviewDetails: "Review details",
    date: "Date",
    resultCount: "Quotation count",
    decisionNotes: "Decision notes",
    deliveryDays: "Delivery time",
    noComment: "No comment",
  },
};

const statusText = (status, t) => {
  if (status === "pending_approval") return t.pending;
  if (status === "approved") return t.approved;
  if (status === "rejected") return t.rejected;
  return status || "—";
};

const auditText = (action, t) => {
  if (action === "decision_created") return t.auditCreated;
  if (action === "decision_approved") return t.auditApproved;
  if (action === "decision_rejected") return t.auditRejected;
  if (action === "decision_resubmitted") return t.auditResubmitted;
  return action;
};

const money = (value) => {
  if (value === null || value === undefined) return "—";

  const number = Number(value);

  return Number.isFinite(number)
    ? number.toLocaleString(undefined, {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      })
    : String(value);
};

const dateText = (value, language, includeTime = false) => {
  if (!value) return "—";

  const date = new Date(value);

  if (Number.isNaN(date.getTime())) return String(value);

  return date.toLocaleString(
    language === "ar" ? "ar" : language === "fr" ? "fr-FR" : "en-GB",
    includeTime
      ? {}
      : { year: "numeric", month: "short", day: "numeric" }
  );
};

export default function AwardWorkspace({
  company,
  rfq,
  suppliers = [],
  language = "ar",
  readOnly = false,
}) {
  const t = translations[language] || translations.ar;
  const rtl = language === "ar";

  const [quotations, setQuotations] = useState([]);
  const [decisions, setDecisions] = useState([]);
  const [audit, setAudit] = useState([]);
  const [selectedQuotation, setSelectedQuotation] = useState("");
  const [reason, setReason] = useState("");
  const [notes, setNotes] = useState("");
  const [reviewComment, setReviewComment] = useState("");
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [showAudit, setShowAudit] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [preview, setPreview] = useState(null);

  const supplierById = useMemo(
    () => new Map(suppliers.map((supplier) => [supplier.id, supplier])),
    [suppliers]
  );

  const invitationById = useMemo(
    () => new Map((rfq?.suppliers || []).map((item) => [item.id, item])),
    [rfq?.suppliers]
  );

  const currentDecision = decisions[0] || null;

  const getSupplierName = useCallback(
    (quotation) => {
      const invitation = invitationById.get(
        quotation.rfq_supplier_id
      );

      const supplier = invitation
        ? supplierById.get(invitation.supplier_id)
        : null;

      return supplier?.name || t.notAvailable;
    },
    [invitationById, supplierById, t.notAvailable]
  );

  const loadData = useCallback(async () => {
    if (!company?.id || !rfq?.id) return;

    setLoading(true);
    setError("");

    try {
      const [quotationData, decisionData] = await Promise.all([
        getAwardQuotations(company.id, rfq.id),
        getAwardDecisions(company.id, rfq.id),
      ]);

      const quotationList = Array.isArray(quotationData)
        ? quotationData
        : [];

      const decisionList = Array.isArray(decisionData)
        ? decisionData
        : [];

      setQuotations(quotationList);
      setDecisions(decisionList);

      if (decisionList[0]) {
        setSelectedQuotation(
          decisionList[0].quotation_id || ""
        );
      } else {
        setSelectedQuotation((current) =>
          quotationList.some((item) => item.id === current)
            ? current
            : ""
        );
      }
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setLoading(false);
    }
  }, [company?.id, rfq?.id, t.error]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  async function loadAudit(decisionId) {
    if (!decisionId) return;

    try {
      const result = await getAwardAudit(
        company.id,
        rfq.id,
        decisionId
      );

      setAudit(Array.isArray(result) ? result : []);
      setShowAudit(true);
    } catch (err) {
      setError(err.message || t.error);
    }
  }

  async function submitDecision(event) {
    event.preventDefault();
    if (readOnly) return;

    setError("");
    setNotice("");

    if (!selectedQuotation) {
      setError(t.noSelection);
      return;
    }

    if (reason.trim().length < 10) {
      setError(t.reasonRequired);
      return;
    }

    setSaving(true);

    try {
      const payload = {
        quotation_id: selectedQuotation,
        selection_reason: reason.trim(),
        decision_notes: notes.trim() || null,
        comparison_snapshot: null,
      };

      if (currentDecision?.status === "rejected") {
        await resubmitAwardDecision(
          company.id,
          rfq.id,
          currentDecision.id,
          payload
        );
      } else {
        await createAwardDecision(
          company.id,
          rfq.id,
          payload
        );
      }

      setReason("");
      setNotes("");

      await loadData();
      setNotice(t.success);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setSaving(false);
    }
  }

  async function reviewDecision(action) {
    if (readOnly) return;
    setError("");
    setNotice("");

    if (reviewComment.trim().length < 3) {
      setError(t.commentRequired);
      return;
    }

    if (!currentDecision) return;

    setSaving(true);

    try {
      if (action === "approve") {
        await approveAwardDecision(
          company.id,
          rfq.id,
          currentDecision.id,
          reviewComment.trim()
        );
      } else {
        await rejectAwardDecision(
          company.id,
          rfq.id,
          currentDecision.id,
          reviewComment.trim()
        );
      }

      setReviewComment("");

      await loadData();
      setNotice(t.success);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setSaving(false);
    }
  }

  const submittedQuotations = quotations.filter(
    (quotation) => quotation.status === "submitted"
  );

  const canCreate =
    !readOnly && rfq?.status === "closed" &&
    (!currentDecision || currentDecision.status === "rejected");

  const canReview =
    !readOnly && currentDecision?.status === "pending_approval";

  const styles = `
    .nova-award {
      margin: 12px 0;
      padding: 13px;
      border: 1px solid var(--border-color,rgba(130,130,150,.22));
      border-radius: 12px;
      background: var(--card-bg,rgba(120,120,140,.035));
      color: var(--text-primary,inherit);
      font-size: 12px;
      line-height: 1.5;
    }
    .nova-award * { box-sizing: border-box; }
    .nova-award-head,
    .nova-award-actions,
    .nova-award-row {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      flex-wrap: wrap;
    }
    .nova-award h3 {
      font-size: 14px;
      margin: 0 0 5px;
      font-weight: 700;
    }
    .nova-award p {
      font-size: 11px;
      line-height: 1.6;
      opacity: .78;
      margin: 5px 0;
      overflow-wrap: anywhere;
    }
    .nova-award-muted {
      font-size: 10px;
      opacity: .65;
    }
    .nova-award-count {
      font-size: 10px;
      opacity: .65;
      margin-top: 4px;
    }
    .nova-award-section {
      margin-top: 13px;
      padding-top: 12px;
      border-top: 1px solid var(--border-color,rgba(130,130,150,.16));
    }
    .nova-award-list {
      margin-top: 9px;
      border-top: 1px solid var(--border-color,rgba(130,130,150,.15));
    }
    .nova-award-card {
      padding: 10px 0;
      border-bottom: 1px solid var(--border-color,rgba(130,130,150,.14));
    }
    .nova-award-card.selected {
      padding-inline: 9px;
      border-inline-start: 3px solid #6752d5;
      background: rgba(103,82,213,.045);
      border-radius: 6px;
    }
    .nova-award-card strong {
      font-size: 11px;
      overflow-wrap: anywhere;
    }
    .nova-award-meta {
      display: flex;
      gap: 7px 14px;
      flex-wrap: wrap;
      font-size: 10px;
      opacity: .75;
      margin: 5px 0;
    }
    .nova-award-field {
      display: flex;
      flex-direction: column;
      gap: 5px;
      min-width: 0;
    }
    .nova-award-field label {
      font-size: 11px;
      font-weight: 650;
    }
    .nova-award-field input,
    .nova-award-field textarea {
      box-sizing: border-box;
      width: 100%;
      padding: 8px 9px;
      border: 1px solid var(--border-color,rgba(130,130,150,.3));
      border-radius: 7px;
      background: var(--input-bg,transparent);
      color: inherit;
      font: inherit;
      font-size: 11px;
    }
    .nova-award-field textarea {
      min-height: 65px;
      resize: vertical;
    }
    .nova-award-btn {
      min-height: 29px;
      border: 1px solid var(--border-color,rgba(130,130,150,.3));
      border-radius: 7px;
      padding: 5px 9px;
      background: var(--input-bg,transparent);
      color: inherit;
      font: inherit;
      font-size: 10px;
      font-weight: 650;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 5px;
      white-space: nowrap;
    }
    .nova-award-btn.primary {
      background: #6752d5;
      border-color: #6752d5;
      color: white;
    }
    .nova-award-btn.approve {
      background: #16845b;
      border-color: #16845b;
      color: white;
    }
    .nova-award-btn.reject {
      background: #b64242;
      border-color: #b64242;
      color: white;
    }
    .nova-award-btn:disabled {
      opacity: .5;
      cursor: not-allowed;
    }
    .nova-award-status {
      font-size: 10px;
      font-weight: 700;
      padding: 3px 8px;
      border-radius: 20px;
      background: rgba(103,82,213,.13);
      display: inline-block;
    }
    .nova-award-status.approved {
      color: #16845b;
      background: rgba(22,132,91,.12);
    }
    .nova-award-status.rejected {
      color: #c34b4b;
      background: rgba(195,75,75,.12);
    }
    .nova-award-alert {
      padding: 8px 10px;
      border-radius: 8px;
      margin: 9px 0;
      font-size: 11px;
      display: flex;
      align-items: flex-start;
      gap: 6px;
    }
    .nova-award-alert.error {
      background: rgba(220,65,65,.1);
      color: #dc6868;
    }
    .nova-award-alert.success {
      background: rgba(35,165,110,.1);
      color: #31ae7b;
    }
    .nova-award-audit {
      border-inline-start: 2px solid rgba(103,82,213,.4);
      padding: 5px 10px;
      margin: 8px 0;
    }
    .nova-award-modal-backdrop {
      position: fixed;
      inset: 0;
      z-index: 9999;
      background: rgba(10,12,20,.68);
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 14px;
    }
    .nova-award-modal {
      width: min(650px,100%);
      max-height: 88vh;
      overflow: auto;
      border: 1px solid var(--border-color,rgba(140,140,160,.25));
      border-radius: 12px;
      background: var(--card-bg,#171923);
      color: var(--text-primary,inherit);
      box-shadow: 0 18px 60px rgba(0,0,0,.3);
    }
    .nova-award-modal-head {
      position: sticky;
      top: 0;
      z-index: 1;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      padding: 11px 13px;
      border-bottom: 1px solid var(--border-color,rgba(140,140,160,.2));
      background: var(--card-bg,#171923);
    }
    .nova-award-modal-head h3 {
      margin: 0;
      font-size: 13px;
    }
    .nova-award-close {
      width: 27px;
      height: 27px;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      border: 1px solid var(--border-color,rgba(140,140,160,.25));
      border-radius: 7px;
      background: transparent;
      color: inherit;
      cursor: pointer;
    }
    .nova-award-modal-body {
      padding: 12px;
    }
    .nova-award-preview-grid {
      display: grid;
      grid-template-columns: repeat(2,minmax(0,1fr));
      gap: 7px;
    }
    .nova-award-preview-field {
      min-width: 0;
      padding: 8px;
      border: 1px solid var(--border-color,rgba(140,140,160,.16));
      border-radius: 7px;
      background: rgba(130,130,150,.035);
    }
    .nova-award-preview-field.full {
      grid-column: 1 / -1;
    }
    .nova-award-preview-label {
      display: block;
      margin-bottom: 3px;
      font-size: 10px;
      opacity: .65;
    }
    .nova-award-preview-value {
      display: block;
      font-size: 11px;
      font-weight: 600;
      white-space: pre-wrap;
      overflow-wrap: anywhere;
    }
    .nova-award-modal-footer {
      display: flex;
      justify-content: flex-end;
      padding: 0 12px 12px;
    }
    @media(max-width:600px) {
      .nova-award-preview-grid { grid-template-columns: 1fr; }
      .nova-award-preview-field.full { grid-column: auto; }
    }
  `;

  function openQuotationPreview(quotation) {
    setPreview({
      type: "quotation",
      data: quotation,
    });
  }

  function openDecisionPreview() {
    if (!currentDecision) return;

    setPreview({
      type: "decision",
      data: currentDecision,
    });
  }

  function closePreview() {
    setPreview(null);
  }

  function renderPreview() {
    if (!preview) return null;

    const data = preview.data;
    const isQuotation = preview.type === "quotation";

    const fields = isQuotation
      ? [
          {
            label: t.supplier,
            value: getSupplierName(data),
            full: true,
          },
          {
            label: t.quotation,
            value: data.quotation_number,
          },
          {
            label: t.status,
            value: data.status,
          },
          {
            label: t.amount,
            value: `${money(data.total_amount)} ${data.currency || ""}`.trim(),
          },
          {
            label: t.currency,
            value: data.currency,
          },
          {
            label: t.deliveryDays,
            value:
              data.delivery_days != null
                ? `${data.delivery_days} ${t.days}`
                : "—",
          },
          {
            label: t.payment,
            value: data.payment_terms,
            full: true,
          },
          {
            label: t.deliveryTerms,
            value: data.delivery_terms,
            full: true,
          },
          {
            label: t.validity,
            value: dateText(data.validity_until, language),
          },
          {
            label: t.received,
            value: dateText(data.received_at, language, true),
          },
          {
            label: t.description,
            value: data.description || data.notes,
            full: true,
          },
        ]
      : [
          {
            label: t.status,
            value: statusText(data.status, t),
          },
          {
            label: t.amountAwarded,
            value: `${money(data.awarded_amount)} ${data.currency || ""}`.trim(),
          },
          {
            label: t.supplier,
            value:
              data.decision_snapshot?.supplier_name ||
              t.notAvailable,
            full: true,
          },
          {
            label: t.quotation,
            value:
              data.decision_snapshot?.quotation_number ||
              data.quotation_id ||
              "—",
          },
          {
            label: t.reasonLabel,
            value: data.selection_reason,
            full: true,
          },
          {
            label: t.decisionNotes,
            value: data.decision_notes,
            full: true,
          },
          {
            label: t.reviewerComment,
            value: data.review_comment || t.noComment,
            full: true,
          },
          {
            label: t.date,
            value: dateText(
              data.created_at || data.updated_at,
              language,
              true
            ),
          },
        ];

    return (
      <div
        className="nova-award-modal-backdrop"
        onMouseDown={(event) => {
          if (event.target === event.currentTarget) {
            closePreview();
          }
        }}
      >
        <div
          className="nova-award-modal"
          role="dialog"
          aria-modal="true"
          aria-label={isQuotation ? t.quotationDetails : t.decisionDetails}
          dir={rtl ? "rtl" : "ltr"}
        >
          <div className="nova-award-modal-head">
            <h3>
              {isQuotation
                ? t.quotationDetails
                : t.decisionDetails}
            </h3>

            <button
              type="button"
              className="nova-award-close"
              onClick={closePreview}
              aria-label={t.close}
            >
              <X size={14} />
            </button>
          </div>

          <div className="nova-award-modal-body">
            <div className="nova-award-preview-grid">
              {fields.map((field, index) => (
                <div
                  className={`nova-award-preview-field ${
                    field.full ? "full" : ""
                  }`}
                  key={`${field.label}-${index}`}
                >
                  <span className="nova-award-preview-label">
                    {field.label}
                  </span>

                  <span className="nova-award-preview-value">
                    {field.value === null ||
                    field.value === undefined ||
                    field.value === ""
                      ? "—"
                      : String(field.value)}
                  </span>
                </div>
              ))}
            </div>
          </div>

          <div className="nova-award-modal-footer">
            <button
              type="button"
              className="nova-award-btn"
              onClick={closePreview}
            >
              {t.close}
            </button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <>
      <style>{styles}</style>

      <section
        className="nova-award"
        dir={rtl ? "rtl" : "ltr"}
      >
        <div className="nova-award-head">
          <div>
            <h3>{t.title}</h3>
            <p>{t.subtitle}</p>
          </div>

          <button
            type="button"
            className="nova-award-btn"
            onClick={loadData}
            disabled={loading || saving}
          >
            <RefreshCw size={12} />
            {t.refresh}
          </button>
        </div>

        {error && (
          <div className="nova-award-alert error">
            <AlertCircle size={13} />
            {error}
          </div>
        )}

        {notice && (
          <div className="nova-award-alert success">
            <CheckCircle2 size={13} />
            {notice}
          </div>
        )}

        {loading && <p>{t.loading}</p>}

        {!loading && (
          <>
            <div className="nova-award-section">
              <div className="nova-award-head">
                <h3>{t.quotations}</h3>
                <span className="nova-award-count">
                  {submittedQuotations.length} · {t.resultCount}
                </span>
              </div>

              {submittedQuotations.length === 0 && (
                <p>{t.noQuotations}</p>
              )}

              <div className="nova-award-list">
                {submittedQuotations.map((quotation) => {
                  const isSelected =
                    selectedQuotation === quotation.id;

                  return (
                    <article
                      className={`nova-award-card ${
                        isSelected ? "selected" : ""
                      }`}
                      key={quotation.id}
                    >
                      <div className="nova-award-row">
                        <strong>
                          {getSupplierName(quotation)}
                        </strong>

                        <div className="nova-award-actions">
                          {isSelected && (
                            <span className="nova-award-status">
                              {t.selected}
                            </span>
                          )}

                          <button
                            type="button"
                            className="nova-award-btn"
                            onClick={() =>
                              openQuotationPreview(quotation)
                            }
                          >
                            <Eye size={12} />
                            {t.preview}
                          </button>
                        </div>
                      </div>

                      <div className="nova-award-meta">
                        <span>
                          {t.quotation}:{" "}
                          {quotation.quotation_number || "—"}
                        </span>

                        <span>
                          {t.amount}: {money(quotation.total_amount)}{" "}
                          {quotation.currency || ""}
                        </span>

                        <span>
                          {t.delivery}:{" "}
                          {quotation.delivery_days ?? "—"} {t.days}
                        </span>
                      </div>

                      {canCreate && (
                        <div style={{ marginTop: 7 }}>
                          <button
                            type="button"
                            className={`nova-award-btn ${
                              isSelected ? "primary" : ""
                            }`}
                            onClick={() =>
                              setSelectedQuotation(quotation.id)
                            }
                          >
                            {isSelected ? t.selected : t.select}
                          </button>
                        </div>
                      )}
                    </article>
                  );
                })}
              </div>
            </div>

            {currentDecision && (
              <div className="nova-award-section">
                <div className="nova-award-head">
                  <h3>{t.decision}</h3>

                  <div className="nova-award-actions">
                    <span
                      className={`nova-award-status ${
                        currentDecision.status || ""
                      }`}
                    >
                      {statusText(currentDecision.status, t)}
                    </span>

                    <button
                      type="button"
                      className="nova-award-btn"
                      onClick={openDecisionPreview}
                    >
                      <Eye size={12} />
                      {t.preview}
                    </button>
                  </div>
                </div>

                <div className="nova-award-meta">
                  <span>
                    {t.amountAwarded}:{" "}
                    {money(currentDecision.awarded_amount)}{" "}
                    {currentDecision.currency || ""}
                  </span>

                  <span>
                    {t.supplier}:{" "}
                    {currentDecision.decision_snapshot?.supplier_name ||
                      "—"}
                  </span>
                </div>

                <p>
                  <strong>{t.reasonLabel}: </strong>
                  {currentDecision.selection_reason || "—"}
                </p>

                {currentDecision.review_comment && (
                  <p>
                    <strong>{t.reviewerComment}: </strong>
                    {currentDecision.review_comment}
                  </p>
                )}

                <button
                  type="button"
                  className="nova-award-btn"
                  onClick={() =>
                    loadAudit(currentDecision.id)
                  }
                >
                  {t.audit}
                </button>

                {showAudit && (
                  <div className="nova-award-section">
                    <div className="nova-award-head">
                      <strong>{t.audit}</strong>

                      <button
                        type="button"
                        className="nova-award-btn"
                        onClick={() => setShowAudit(false)}
                      >
                        {t.hideAudit}
                      </button>
                    </div>

                    {audit.length === 0 && (
                      <p>{t.noAudit}</p>
                    )}

                    {audit.map((event) => (
                      <div
                        className="nova-award-audit"
                        key={event.id}
                      >
                        <strong>
                          {auditText(event.action, t)}
                        </strong>

                        <p>{event.reason || "—"}</p>

                        <small className="nova-award-muted">
                          {dateText(
                            event.created_at,
                            language,
                            true
                          )}
                        </small>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {canCreate && (
              <form
                className="nova-award-section"
                onSubmit={submitDecision}
              >
                <h3>
                  {currentDecision ? t.resubmit : t.create}
                </h3>

                <div className="nova-award-field">
                  <label>{t.reason} *</label>

                  <textarea
                    value={reason}
                    onChange={(event) =>
                      setReason(event.target.value)
                    }
                    placeholder={t.reasonHint}
                    minLength={10}
                    maxLength={5000}
                    required
                  />
                </div>

                <div
                  className="nova-award-field"
                  style={{ marginTop: 9 }}
                >
                  <label>{t.notes}</label>

                  <textarea
                    value={notes}
                    onChange={(event) =>
                      setNotes(event.target.value)
                    }
                    maxLength={5000}
                  />
                </div>

                <div
                  className="nova-award-actions"
                  style={{ marginTop: 10 }}
                >
                  <button
                    type="submit"
                    className="nova-award-btn primary"
                    disabled={
                      saving ||
                      !selectedQuotation ||
                      submittedQuotations.length === 0
                    }
                  >
                    {saving
                      ? t.saving
                      : currentDecision
                        ? t.resubmit
                        : t.create}
                  </button>
                </div>
              </form>
            )}

            {canReview && (
              <div className="nova-award-section">
                <h3>{t.reviewComment} *</h3>

                <div className="nova-award-field">
                  <textarea
                    value={reviewComment}
                    onChange={(event) =>
                      setReviewComment(event.target.value)
                    }
                    minLength={3}
                    maxLength={5000}
                    required
                  />
                </div>

                <div
                  className="nova-award-actions"
                  style={{ marginTop: 10 }}
                >
                  <button
                    type="button"
                    className="nova-award-btn approve"
                    onClick={() =>
                      reviewDecision("approve")
                    }
                    disabled={saving}
                  >
                    {saving ? t.saving : t.approve}
                  </button>

                  <button
                    type="button"
                    className="nova-award-btn reject"
                    onClick={() =>
                      reviewDecision("reject")
                    }
                    disabled={saving}
                  >
                    {saving ? t.saving : t.reject}
                  </button>
                </div>
              </div>
            )}

            {rfq?.status !== "closed" && !currentDecision && (
              <div className="nova-award-alert">
                {t.closedOnly}
              </div>
            )}
          </>
        )}
      </section>

      {renderPreview()}
    </>
  );
}
