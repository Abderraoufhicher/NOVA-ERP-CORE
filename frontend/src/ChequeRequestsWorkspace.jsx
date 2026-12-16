import { NOVA_COMMON_TRANSLATIONS, NOVA_MODULE_TITLES } from "./i18n/common.js";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Banknote, Check, Clock3, FileText, RefreshCw, Send, X, Paperclip, Download } from "lucide-react";
import {
  createChequeRequest,
  downloadChequeRequestAttachment,
  executeChequeRequest,
  getChequeEligibleInvoices,
  getChequeRequests,
  reviewChequeRequest,
  uploadChequeRequestAttachment,
} from "./services/api";

const words = {
  ar: {
    title: "طلبات الشيكات",
    subtitle: "طلبات دفع الموردين المرتبطة بفواتير وأوامر الشراء",
    create: "إنشاء طلب شيك",
    invoice: "فاتورة المورد المعتمدة",
    chooseInvoice: "اختر فاتورة معتمدة",
    supplier: "المورد",
    po: "أمر الشراء",
    amount: "مبلغ الشيك",
    currency: "العملة",
    installment: "الدفعة",
    noInstallment: "بدون ربط بدفعة محددة",
    reason: "سبب طلب الشيك",
    reasonHint: "اكتب سبب إصدار الشيك أو مرجع الاستحقاق",
    attachment: "إرفاق PDF أو صورة (اختياري)", attachmentHint: "PDF أو JPG أو PNG أو WEBP — حتى 10 MB", attachmentFailed: "تم إنشاء الطلب، لكن تعذر رفع المرفق.", attachmentUploaded: "تم رفع المرفق بنجاح.", attachAgain: "إضافة مرفق", openAttachment: "تحميل المرفق",
    submit: "إرسال لمدير المشتريات",
    refresh: "تحديث",
    loading: "جارٍ تحميل الطلبات...",
    saving: "جارٍ الحفظ...",
    empty: "لا توجد طلبات شيكات حتى الآن.",
    requestNo: "رقم الطلب",
    invoiceNo: "رقم الفاتورة",
    status: "الحالة",
    created: "تاريخ الطلب",
    pending: "بانتظار موافقة مدير المشتريات",
    approved: "بانتظار التنفيذ لدى الحسابات",
    rejected: "مرفوض",
    executed: "تم تنفيذ الشيك",
    approve: "موافقة مدير المشتريات",
    reject: "رفض",
    reviewNote: "ملاحظة المراجعة",
    reviewHint: "سبب الرفض أو ملاحظة الاعتماد",
    chequeNo: "رقم الشيك",
    chequeHint: "أدخل رقم الشيك بعد إصداره فعلياً",
    executionNote: "ملاحظة التنفيذ",
    execute: "تأكيد تنفيذ الشيك",
    noInvoices: "لا توجد فواتير معتمدة متاحة لطلب شيك.",
    required: "يرجى اختيار الفاتورة وإدخال مبلغ وسبب صحيحين.",
    success: "تم إرسال طلب الشيك للموافقة.",
    approvedSuccess: "تمت الموافقة. أصبح الطلب متاحاً لموظف الحسابات.",
    rejectedSuccess: "تم رفض طلب الشيك.",
    executedSuccess: "تم تسجيل تنفيذ الشيك.",
    error: "تعذر تنفيذ العملية.",
    history: "مسار الطلب",
    createdBy: "أنشأه",
    reviewedBy: "وافق عليه",
    executedBy: "نفّذه",
    date: "التاريخ",
    selectInstallment: "اختر الدفعة",
    accessNote: "الموافقة متاحة لمدير المشتريات فقط، والتنفيذ لموظفي الحسابات بعد الموافقة.",
    executionAccountingNote: "يجب اختيار قسط لكل طلب شيك. يسجل هذا الإجراء إصدار الشيك فقط ولا يرحّل سداد المورد. بعد الإصدار، سجّل سداد القسط نفسه في الحسابات ثم رحّل قيد السداد في الأستاذ العام.",
    amountExceeds: "المبلغ لا يجوز أن يتجاوز قيمة الفاتورة أو الدفعة المختارة.",
  },
  fr: {
    title: "Demandes de chèques",
    subtitle: "Demandes de paiement fournisseur liées aux factures et bons de commande",
    create: "Créer une demande",
    invoice: "Facture fournisseur approuvée",
    chooseInvoice: "Choisir une facture approuvée",
    supplier: "Fournisseur",
    po: "Bon de commande",
    amount: "Montant du chèque",
    currency: "Devise",
    installment: "Échéance",
    noInstallment: "Sans échéance spécifique",
    reason: "Motif",
    reasonHint: "Motif du chèque ou référence d'échéance",
    attachment: "Joindre un PDF ou une image (facultatif)", attachmentHint: "PDF, JPG, PNG ou WEBP — 10 Mo maximum", attachmentFailed: "La demande a été créée, mais le fichier n'a pas pu être téléversé.", attachmentUploaded: "Pièce jointe téléversée.", attachAgain: "Ajouter une pièce jointe", openAttachment: "Télécharger la pièce jointe",
    submit: "Soumettre au responsable des achats",
    refresh: "Actualiser",
    loading: "Chargement...",
    saving: "Enregistrement...",
    empty: "Aucune demande de chèque.",
    requestNo: "N° de demande",
    invoiceNo: "N° de facture",
    status: "Statut",
    created: "Date de demande",
    pending: "En attente du responsable des achats",
    approved: "En attente du service comptable",
    rejected: "Rejetée",
    executed: "Chèque exécuté",
    approve: "Approuver",
    reject: "Rejeter",
    reviewNote: "Note de révision",
    reviewHint: "Motif du refus ou note d'approbation",
    chequeNo: "Numéro du chèque",
    chequeHint: "Saisir le numéro après émission effective",
    executionNote: "Note d'exécution",
    execute: "Confirmer l'exécution",
    noInvoices: "Aucune facture approuvée disponible.",
    required: "Choisissez une facture et saisissez un montant et un motif valides.",
    success: "Demande soumise pour approbation.",
    approvedSuccess: "Demande approuvée et transmise à la comptabilité.",
    rejectedSuccess: "Demande rejetée.",
    executedSuccess: "Exécution du chèque enregistrée.",
    error: "Impossible d'effectuer l'opération.",
    history: "Historique",
    createdBy: "Créée par",
    reviewedBy: "Approuvée par",
    executedBy: "Exécutée par",
    date: "Date",
    selectInstallment: "Choisir une échéance",
    accessNote: "Approbation par le responsable des achats ; exécution par la comptabilité après approbation.",
    executionAccountingNote: "Chaque demande de chèque doit être liée à une échéance. Cette étape enregistre uniquement l’émission du chèque et ne comptabilise pas le paiement fournisseur. Après émission, enregistrez le règlement de cette même échéance dans Comptabilité et comptabilisez son écriture au grand livre.",
    amountExceeds: "Le montant ne peut pas dépasser la facture ou l'échéance sélectionnée.",
  },
  en: {
    title: "Cheque Requests",
    subtitle: "Supplier cheque requests linked to approved invoices and purchase orders",
    create: "Create cheque request",
    invoice: "Approved supplier invoice",
    chooseInvoice: "Select an approved invoice",
    supplier: "Supplier",
    po: "Purchase order",
    amount: "Cheque amount",
    currency: "Currency",
    installment: "Installment",
    noInstallment: "No specific installment",
    reason: "Request reason",
    reasonHint: "Explain the cheque request or payment due",
    attachment: "Attach PDF or image (optional)", attachmentHint: "PDF, JPG, PNG or WEBP — up to 10 MB", attachmentFailed: "The request was created, but its attachment could not be uploaded.", attachmentUploaded: "Attachment uploaded.", attachAgain: "Add attachment", openAttachment: "Download attachment",
    submit: "Submit to procurement manager",
    refresh: "Refresh",
    loading: "Loading requests...",
    saving: "Saving...",
    empty: "No cheque requests yet.",
    requestNo: "Request number",
    invoiceNo: "Invoice number",
    status: "Status",
    created: "Requested",
    pending: "Pending procurement manager approval",
    approved: "Waiting for accounts execution",
    rejected: "Rejected",
    executed: "Cheque executed",
    approve: "Approve",
    reject: "Reject",
    reviewNote: "Review note",
    reviewHint: "Reason for rejection or approval note",
    chequeNo: "Cheque number",
    chequeHint: "Enter the number after the cheque is actually issued",
    executionNote: "Execution note",
    execute: "Confirm cheque execution",
    noInvoices: "No approved invoices are available for cheque requests.",
    required: "Select an invoice and enter a valid amount and reason.",
    success: "Cheque request submitted for approval.",
    approvedSuccess: "Approved and routed to accounts.",
    rejectedSuccess: "Cheque request rejected.",
    executedSuccess: "Cheque execution recorded.",
    error: "Could not complete the operation.",
    history: "Request trail",
    createdBy: "Created by",
    reviewedBy: "Approved by",
    executedBy: "Executed by",
    date: "Date",
    selectInstallment: "Select installment",
    accessNote: "Procurement manager approval is required; accounts can execute only after approval.",
    executionAccountingNote: "Choose an installment for every cheque request. This records cheque issuance only; it does not post supplier payment. After issue, record the same installment payment in Accounts and post its GL journal.",
    amountExceeds: "The amount cannot exceed the selected invoice or installment.",
  },
};

const dateLabel = (value, language) => {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString(language === "ar" ? "ar" : language === "fr" ? "fr-FR" : "en");
};

const statusText = (status, t) => ({
  pending_procurement_approval: t.pending,
  approved: t.approved,
  rejected: t.rejected,
  executed: t.executed,
}[status] || status || "—");

export default function ChequeRequestsWorkspace({ company, language = "ar", userRole = "viewer", currentUserId }) {
  const canCreate = ["company_admin", "procurement_manager", "procurement_user"].includes(userRole);
  const canApprove = ["company_admin", "procurement_manager"].includes(userRole);
  const canExecute = ["company_admin", "accounts_manager", "accounts_clerk"].includes(userRole);
  const t = { ...words.en, ...(NOVA_COMMON_TRANSLATIONS[language] || {}), ...(words[language] || {}) };
  const rtl = ["ar", "fa", "ur", "ps", "he"].includes(language);
  const [requests, setRequests] = useState([]);
  const [invoices, setInvoices] = useState([]);
  const [invoiceId, setInvoiceId] = useState("");
  const [installmentId, setInstallmentId] = useState("");
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState("");
  const [attachmentFile, setAttachmentFile] = useState(null);
  const [reviewNotes, setReviewNotes] = useState({});
  const [execution, setExecution] = useState({});
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const selectedInvoice = useMemo(
    () => invoices.find((item) => String(item.id) === String(invoiceId)),
    [invoices, invoiceId]
  );
  const selectedInstallment = useMemo(
    () => selectedInvoice?.installments?.find((item) => String(item.id) === String(installmentId)),
    [selectedInvoice, installmentId]
  );

  const load = useCallback(async () => {
    if (!company?.id) return;
    setLoading(true);
    setError("");
    try {
      const [requestResult, invoiceResult] = await Promise.allSettled([
        getChequeRequests(company.id),
        canCreate ? getChequeEligibleInvoices(company.id) : Promise.resolve([]),
      ]);
      if (requestResult.status === "rejected") throw requestResult.reason;
      setRequests(Array.isArray(requestResult.value) ? requestResult.value : []);
      // Accounts users can read and execute approved requests but are not allowed
      // to query the procurement-only invoice picker.
      setInvoices(invoiceResult.status === "fulfilled" && Array.isArray(invoiceResult.value) ? invoiceResult.value : []);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setLoading(false);
    }
  }, [company?.id, canCreate, t.error]);

  useEffect(() => { load(); }, [load]);

  function chooseInvoice(value) {
    setInvoiceId(value);
    setInstallmentId("");
    const invoice = invoices.find((item) => String(item.id) === String(value));
    setAmount(invoice ? String(invoice.total_amount) : "");
  }

  function chooseInstallment(value) {
    setInstallmentId(value);
    const installment = selectedInvoice?.installments?.find((item) => String(item.id) === String(value));
    if (installment) setAmount(String(installment.amount));
    else if (selectedInvoice) setAmount(String(selectedInvoice.total_amount));
  }

  async function createRequest(event) {
    event.preventDefault();
    setError("");
    setNotice("");
    if (!selectedInvoice || !selectedInstallment || !amount || amount !== String(selectedInstallment.amount) || reason.trim().length < 5) {
      setError(t.required);
      return;
    }
    const limit = selectedInstallment ? Number(selectedInstallment.amount) : Number(selectedInvoice.total_amount);
    if (Number(amount) > limit) {
      setError(t.amountExceeds);
      return;
    }
    setBusy(true);
    try {
      await createChequeRequest(company.id, {
        invoice_id: invoiceId,
        installment_id: installmentId || null,
        amount,
        reason,
        file: attachmentFile,
      });
      setInvoiceId("");
      setInstallmentId("");
      setAmount("");
      setReason("");
      setAttachmentFile(null);
      setNotice(t.success);
      await load();
    } catch (err) {
      if (err.requestCreated) {
        setInvoiceId("");
        setInstallmentId("");
        setAmount("");
        setReason("");
        setAttachmentFile(null);
        setNotice(t.attachmentFailed);
        await load();
      } else {
        setError(err.message || t.error);
      }
    } finally {
      setBusy(false);
    }
  }

  async function uploadAttachment(request, file) {
    if (!file) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await uploadChequeRequestAttachment(company.id, request.id, file);
      setNotice(t.attachmentUploaded);
      await load();
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setBusy(false);
    }
  }

  async function downloadAttachment(request) {
    try {
      const blob = await downloadChequeRequestAttachment(company.id, request.id);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = request.attachment?.filename || "cheque-request-attachment";
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) { setError(err.message || t.error); }
  }

  async function review(request, decision) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await reviewChequeRequest(company.id, request.id, decision, reviewNotes[request.id] || "");
      setReviewNotes((current) => ({ ...current, [request.id]: "" }));
      setNotice(decision === "approve" ? t.approvedSuccess : t.rejectedSuccess);
      await load();
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setBusy(false);
    }
  }

  async function execute(request) {
    const data = execution[request.id] || {};
    if (!data.cheque_number?.trim()) {
      setError(t.chequeHint);
      return;
    }
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await executeChequeRequest(company.id, request.id, data.cheque_number, data.note || "");
      setExecution((current) => ({ ...current, [request.id]: { cheque_number: "", note: "" } }));
      setNotice(t.executedSuccess);
      await load();
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setBusy(false);
    }
  }

  const styles = `
    .nova-cheques{display:grid;gap:16px;min-width:0;color:var(--text-primary,var(--text,inherit))}
    .nova-cheques-head{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
    .nova-cheques h2{font-size:19px;margin:0 0 5px}.nova-cheques p{font-size:12px;color:var(--muted,#888);margin:0;line-height:1.7}
    .nova-cheques-panel{border:1px solid var(--border,rgba(130,130,150,.22));border-radius:12px;padding:15px;background:var(--surface,transparent)}
    .nova-cheques-form{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:11px;margin-top:14px}
    .nova-cheques-field{display:grid;gap:6px;font-size:12px}.nova-cheques-field input,.nova-cheques-field select,.nova-cheques-field textarea{width:100%;box-sizing:border-box;min-height:38px;padding:8px 10px;border:1px solid var(--border,rgba(130,130,150,.25));border-radius:7px;background:var(--surface-2,transparent);color:inherit;font:inherit}
    .nova-cheques-field textarea{min-height:72px;resize:vertical}.nova-cheques-field.full{grid-column:1/-1}
    .nova-cheques-field input[type=file]{min-height:42px;padding:7px;background:var(--surface-2,transparent)}
    .nova-cheques-attachment{display:inline-flex;align-items:center;gap:6px;margin-top:6px;color:var(--accent,#3B82F6);font-size:11px}
    .nova-cheques button{display:inline-flex;align-items:center;justify-content:center;gap:6px;border:1px solid var(--border,rgba(130,130,150,.25));border-radius:6px;padding:8px 11px;background:var(--surface-2,transparent);color:inherit;font:inherit;font-size:12px;cursor:pointer}
    .nova-cheques button.primary{background:var(--accent,#6752d5);color:#fff;border-color:transparent}.nova-cheques button:disabled{opacity:.55;cursor:wait}
    .nova-cheques-note{padding:10px 12px;border-radius:8px;background:rgba(110,130,170,.1);font-size:12px;line-height:1.7}
    .nova-cheques-alert{padding:10px 12px;border-radius:8px;background:rgba(210,60,60,.1);color:var(--danger,#c44);font-size:12px}.nova-cheques-alert.success{background:rgba(35,165,110,.1);color:var(--success,#239c70)}
    .nova-cheques-table-wrap{overflow:auto}.nova-cheques table{width:100%;min-width:820px;border-collapse:collapse;font-size:12px}.nova-cheques th,.nova-cheques td{padding:10px 8px;border-bottom:1px solid var(--border,rgba(130,130,150,.18));text-align:start;vertical-align:top}.nova-cheques th{color:var(--muted,#888);font-weight:700}
    .nova-cheques-status{display:inline-flex;padding:4px 8px;border-radius:5px;background:rgba(130,130,150,.15);font-size:11px;line-height:1.5}
    .nova-cheques-inline{display:grid;gap:7px;min-width:190px}.nova-cheques-inline input{min-height:34px;box-sizing:border-box;width:100%;padding:7px;border:1px solid var(--border,rgba(130,130,150,.25));border-radius:6px;background:transparent;color:inherit}
    @media(max-width:760px){.nova-cheques-form{grid-template-columns:1fr 1fr}}@media(max-width:480px){.nova-cheques-form{grid-template-columns:1fr}}
  `;

  return <>
    <style>{styles}</style>
    <section className="nova-cheques" dir={rtl ? "rtl" : "ltr"}>
      <div className="nova-cheques-head">
        <div><h2><Banknote size={19} style={{ verticalAlign: "middle" }} /> {(NOVA_MODULE_TITLES[language]?.chequeRequests || t.title)}</h2><p>{t.subtitle} · {company?.name}</p></div>
        <button type="button" onClick={load} disabled={loading}><RefreshCw size={14}/>{t.refresh}</button>
      </div>
      <div className="nova-cheques-note">{t.accessNote}</div>
      <div className="nova-cheques-note">{t.executionAccountingNote}</div>
      {error && <div className="nova-cheques-alert" role="alert">{error}</div>}
      {notice && <div className="nova-cheques-alert success" role="status">{notice}</div>}

      {canCreate && <form className="nova-cheques-panel" onSubmit={createRequest}>
        <strong>{t.create}</strong>
        <div className="nova-cheques-form">
          <label className="nova-cheques-field full">{t.invoice}
            <select value={invoiceId} onChange={(event) => chooseInvoice(event.target.value)} required>
              <option value="">{t.chooseInvoice}</option>
              {invoices.map((invoice) => <option key={invoice.id} value={invoice.id}>{invoice.invoice_number} · {invoice.supplier_name} · {Number(invoice.total_amount).toLocaleString()} {invoice.currency}</option>)}
            </select>
          </label>
          {selectedInvoice && <>
            <label className="nova-cheques-field">{t.supplier}<input readOnly value={selectedInvoice.supplier_name || ""}/></label>
            <label className="nova-cheques-field">{t.po}<input readOnly value={selectedInvoice.purchase_order_number || "—"}/></label>
            <label className="nova-cheques-field">{t.installment}
              <select value={installmentId} onChange={(event) => chooseInstallment(event.target.value)} required>
                <option value="">{t.selectInstallment}</option>
                {(selectedInvoice.installments || []).map((item) => <option key={item.id} value={item.id}>{dateLabel(item.due_date, language)} · {Number(item.amount).toLocaleString()} {selectedInvoice.currency}</option>)}
              </select>
            </label>
            <label className="nova-cheques-field">{t.amount}
              <input type="number" min="0.0001" step="0.0001" value={amount} readOnly required disabled={!selectedInstallment}/>
            </label>
            <label className="nova-cheques-field">{t.currency}<input readOnly value={selectedInvoice.currency}/></label>
            <label className="nova-cheques-field full">{t.reason}
              <textarea value={reason} onChange={(event) => setReason(event.target.value)} placeholder={t.reasonHint} minLength={5} maxLength={2000} required/>
            </label>
            <label className="nova-cheques-field full">{t.attachment}
              <input type="file" accept="application/pdf,image/jpeg,image/png,image/webp,.pdf,.jpg,.jpeg,.png,.webp" onChange={(event) => setAttachmentFile(event.target.files?.[0] || null)}/>
              <small>{attachmentFile ? attachmentFile.name : t.attachmentHint}</small>
            </label>
          </>}
        </div>
        <div style={{ display: "flex", justifyContent: "flex-end", marginTop: 12 }}>
          <button type="submit" className="primary" disabled={busy || !selectedInvoice || !selectedInstallment}><Send size={14}/>{busy ? t.saving : t.submit}</button>
        </div>
        {!invoices.length && !loading && <p style={{ marginTop: 10 }}>{t.noInvoices}</p>}
      </form>}

      <div className="nova-cheques-panel">
        <strong>{t.history}</strong>
        {loading ? <p style={{ padding: 14 }}>{t.loading}</p> : requests.length === 0 ? <p style={{ padding: 14 }}>{t.empty}</p> :
          <div className="nova-cheques-table-wrap"><table>
            <thead><tr><th>{t.requestNo}</th><th>{t.invoiceNo}</th><th>{t.supplier}</th><th>{t.po}</th><th>{t.amount}</th><th>{t.status}</th><th>{t.created}</th><th>{t.history}</th></tr></thead>
            <tbody>{requests.map((item) => <tr key={item.id}>
              <td><strong>{item.request_number}</strong></td>
              <td>{item.invoice_number}</td>
              <td>{item.supplier_name}</td>
              <td>{item.purchase_order_number || "—"}</td>
              <td>{Number(item.amount).toLocaleString()} {item.currency}</td>
              <td><span className="nova-cheques-status">{statusText(item.status, t)}</span>{item.cheque_number && <div style={{ marginTop: 5 }}>{t.chequeNo}: {item.cheque_number}</div>}</td>
              <td>{dateLabel(item.created_at, language)}
                {item.attachment && <div className="nova-cheques-attachment"><Paperclip size={12}/>{item.attachment.filename}</div>}
              </td>
              <td>
                {canApprove && item.created_by !== currentUserId && item.status === "pending_procurement_approval" && <div className="nova-cheques-inline">
                  <input value={reviewNotes[item.id] || ""} onChange={(event) => setReviewNotes((current) => ({ ...current, [item.id]: event.target.value }))} placeholder={t.reviewHint}/>
                  <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                    <button type="button" className="primary" disabled={busy} onClick={() => review(item, "approve")}><Check size={13}/>{t.approve}</button>
                    <button type="button" disabled={busy || !(reviewNotes[item.id] || "").trim()} onClick={() => review(item, "reject")}><X size={13}/>{t.reject}</button>
                  </div>
                </div>}
                {canExecute && item.status === "approved" && <div className="nova-cheques-inline">
                  <input value={execution[item.id]?.cheque_number || ""} onChange={(event) => setExecution((current) => ({ ...current, [item.id]: { ...current[item.id], cheque_number: event.target.value } }))} placeholder={t.chequeHint}/>
                  <input value={execution[item.id]?.note || ""} onChange={(event) => setExecution((current) => ({ ...current, [item.id]: { ...current[item.id], note: event.target.value } }))} placeholder={t.executionNote}/>
                  <button type="button" className="primary" disabled={busy} onClick={() => execute(item)}><Check size={13}/>{t.execute}</button>
                </div>}
                {item.attachment && <button type="button" onClick={() => downloadAttachment(item)}><Download size={13}/>{t.openAttachment}</button>}
                {currentUserId && item.created_by === currentUserId && item.status === "pending_procurement_approval" && !item.attachment && <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: busy ? "wait" : "pointer" }}><Paperclip size={13}/>{t.attachAgain}<input type="file" accept="application/pdf,image/jpeg,image/png,image/webp,.pdf,.jpg,.jpeg,.png,.webp" disabled={busy} style={{ display: "none" }} onChange={(event) => uploadAttachment(item, event.target.files?.[0])}/></label>}
                {item.status === "rejected" && <span>{item.review_note || "—"}</span>}
                {item.status === "executed" && <span>{item.execution_note || "—"}</span>}
              </td>
            </tr>)}</tbody>
          </table></div>}
      </div>
    </section>
  </>;
}
