import React, { useCallback, useEffect, useState } from "react";
import { Check, X, RefreshCw, FileUp, Download } from "lucide-react";
import {
  getChequeEligibleInvoices, getChequeRequests, createChequeRequest,
  reviewChequeRequest, executeChequeRequest, uploadChequeRequestAttachment,
  downloadChequeRequestAttachment,
} from "./services/api";

const words = {
  ar: { title:"طلبات شيكات الموردين", refresh:"تحديث", create:"إنشاء طلب شيك", invoice:"فاتورة معتمدة", installment:"القسط", amount:"المبلغ", reason:"سبب طلب الشيك", submit:"إرسال للموافقة", request:"رقم الطلب", supplier:"المورد", po:"أمر الشراء", status:"الحالة", actions:"الإجراءات", pending:"بانتظار موافقة المشتريات", approved:"معتمد", rejected:"مرفوض", executed:"تم التنفيذ", approve:"موافقة", reject:"رفض", note:"ملاحظة المراجعة / سبب الرفض", chequeNo:"رقم الشيك", execute:"تسجيل التنفيذ", attachment:"إرفاق مستند", download:"تنزيل المرفق", empty:"لا توجد طلبات شيكات.", chooseInvoice:"اختر فاتورة", chooseInstallment:"اختر القسط", reasonRequired:"أدخل سبباً واضحاً للطلب.", success:"تم تحديث طلب الشيك.", error:"تعذر تنفيذ العملية", file:"ملف PDF أو صورة" },
  en: { title:"Supplier cheque requests", refresh:"Refresh", create:"Create cheque request", invoice:"Approved invoice", installment:"Installment", amount:"Amount", reason:"Cheque request reason", submit:"Submit for approval", request:"Request", supplier:"Supplier", po:"Purchase order", status:"Status", actions:"Actions", pending:"Pending procurement approval", approved:"Approved", rejected:"Rejected", executed:"Executed", approve:"Approve", reject:"Reject", note:"Review note / rejection reason", chequeNo:"Cheque number", execute:"Record execution", attachment:"Attach document", download:"Download attachment", empty:"No cheque requests.", chooseInvoice:"Choose invoice", chooseInstallment:"Choose installment", reasonRequired:"Enter a clear reason for the request.", success:"Cheque request updated.", error:"Unable to complete the operation", file:"PDF or image" },
  fr: { title:"Demandes de chèques fournisseurs", refresh:"Actualiser", create:"Créer une demande", invoice:"Facture approuvée", installment:"Échéance", amount:"Montant", reason:"Motif de la demande", submit:"Soumettre pour approbation", request:"Demande", supplier:"Fournisseur", po:"Bon de commande", status:"Statut", actions:"Actions", pending:"En attente d’approbation", approved:"Approuvée", rejected:"Rejetée", executed:"Exécutée", approve:"Approuver", reject:"Rejeter", note:"Note / motif du rejet", chequeNo:"Numéro du chèque", execute:"Enregistrer l’exécution", attachment:"Joindre un document", download:"Télécharger la pièce jointe", empty:"Aucune demande de chèque.", chooseInvoice:"Choisir une facture", chooseInstallment:"Choisir une échéance", reasonRequired:"Saisissez un motif clair.", success:"Demande mise à jour.", error:"Impossible d’effectuer l’opération", file:"PDF ou image" },
};

export default function ChequeRequestsPanel({ companyId, language = "ar", userRole = "viewer" }) {
  const t = words[language] || words.en;
  const canCreate = ["company_admin","procurement_manager","procurement_user"].includes(userRole);
  const canApprove = ["company_admin","procurement_manager"].includes(userRole);
  const canExecute = ["company_admin","accounts_manager","accounts_clerk"].includes(userRole);
  const [rows, setRows] = useState([]);
  const [eligible, setEligible] = useState([]);
  const [invoiceId, setInvoiceId] = useState("");
  const [installmentId, setInstallmentId] = useState("");
  const [reason, setReason] = useState("");
  const [notes, setNotes] = useState({});
  const [numbers, setNumbers] = useState({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    if (!companyId) return;
    setBusy(true); setError("");
    try {
      const [requests, invoices] = await Promise.all([
        getChequeRequests(companyId),
        canCreate ? getChequeEligibleInvoices(companyId) : Promise.resolve([]),
      ]);
      setRows(Array.isArray(requests) ? requests : []);
      setEligible(Array.isArray(invoices) ? invoices : []);
    } catch (e) { setError(e.message || t.error); }
    finally { setBusy(false); }
  }, [companyId, canCreate, t.error]);

  useEffect(() => { load(); }, [load]);

  const selectedInvoice = eligible.find(item => String(item.id) === String(invoiceId));
  const installments = selectedInvoice?.installments || [];
  const selectedInstallment = installments.find(item => String(item.id) === String(installmentId));

  async function perform(action) {
    setBusy(true); setError(""); setNotice("");
    try { await action(); await load(); setNotice(t.success); }
    catch (e) { setError(e.message || t.error); }
    finally { setBusy(false); }
  }

  async function submit(event) {
    event.preventDefault();
    if (!selectedInvoice || !selectedInstallment || reason.trim().length < 5) {
      setError(t.reasonRequired); return;
    }
    await perform(async () => {
      await createChequeRequest(companyId, {
        invoice_id: selectedInvoice.id,
        installment_id: selectedInstallment.id,
        amount: String(selectedInstallment.amount),
        reason: reason.trim(),
      });
      setInvoiceId(""); setInstallmentId(""); setReason("");
    });
  }

  async function attachment(requestId, file) {
    if (!file) return;
    await perform(() => uploadChequeRequestAttachment(companyId, requestId, file));
  }

  async function download(row) {
    await perform(async () => {
      const blob = await downloadChequeRequestAttachment(companyId, row.id);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url; anchor.download = row.attachment?.filename || `cheque-${row.request_number}-attachment`;
      document.body.appendChild(anchor); anchor.click(); anchor.remove(); URL.revokeObjectURL(url);
    });
  }

  return <section className="nova-accounts-section" style={{display:"grid",gap:12,marginBottom:18}}>
    <div style={{display:"flex",justifyContent:"space-between",alignItems:"center",gap:10,flexWrap:"wrap"}}>
      <h3 style={{margin:0}}>{t.title}</h3>
      <button type="button" disabled={busy} onClick={load}><RefreshCw size={14}/> {t.refresh}</button>
    </div>
    {error && <div role="alert" style={{color:"var(--danger,#c44)"}}>{error}</div>}
    {notice && <div role="status" style={{color:"var(--success,#287a45)"}}>{notice}</div>}
    {canCreate && <form onSubmit={submit} className="nova-invoice-lines" style={{display:"grid",gap:10}}>
      <strong>{t.create}</strong>
      <div className="nova-accounts-form">
        <label className="nova-accounts-field">{t.invoice}
          <select value={invoiceId} onChange={e=>{setInvoiceId(e.target.value);setInstallmentId("");}} required>
            <option value="">{t.chooseInvoice}</option>
            {eligible.map(item=><option key={item.id} value={item.id}>{item.invoice_number} · {item.supplier_name} · {item.currency}</option>)}
          </select>
        </label>
        <label className="nova-accounts-field">{t.installment}
          <select value={installmentId} onChange={e=>setInstallmentId(e.target.value)} required disabled={!selectedInvoice}>
            <option value="">{t.chooseInstallment}</option>
            {installments.map(item=><option key={item.id} value={item.id}>{item.due_date} · {Number(item.amount).toLocaleString()} {selectedInvoice.currency}</option>)}
          </select>
        </label>
        <label className="nova-accounts-field">{t.amount}
          <input value={selectedInstallment ? `${Number(selectedInstallment.amount).toLocaleString()} ${selectedInvoice.currency}` : ""} readOnly />
        </label>
        <label className="nova-accounts-field">{t.reason}
          <input value={reason} onChange={e=>setReason(e.target.value)} minLength={5} maxLength={2000} required />
        </label>
      </div>
      <div className="nova-accounts-actions"><button className="primary" type="submit" disabled={busy || !selectedInstallment || reason.trim().length<5}>{t.submit}</button></div>
    </form>}
    {rows.length === 0 ? <p style={{color:"var(--muted,#888)"}}>{t.empty}</p> :
      <div style={{overflowX:"auto"}}><table className="nova-accounts-table">
        <thead><tr><th>{t.request}</th><th>{t.supplier}</th><th>{t.invoice}</th><th>{t.po}</th><th>{t.amount}</th><th>{t.status}</th><th>{t.actions}</th></tr></thead>
        <tbody>{rows.map(row=><tr key={row.id}>
          <td><strong>{row.request_number}</strong><div style={{fontSize:12,color:"var(--muted,#888)"}}>{row.created_at ? new Date(row.created_at).toLocaleDateString() : ""}</div></td>
          <td>{row.supplier_name}</td><td>{row.invoice_number}</td><td>{row.purchase_order_number || "—"}</td>
          <td>{Number(row.amount).toLocaleString()} {row.currency}</td>
          <td><span className="nova-accounts-tag">{t[row.status === "pending_procurement_approval" ? "pending" : row.status] || row.status}</span>
            {row.review_note && <div style={{fontSize:12,color:"var(--muted,#888)"}}>{row.review_note}</div>}
            {row.cheque_number && <div style={{fontSize:12}}>{t.chequeNo}: {row.cheque_number}</div>}
          </td>
          <td><div className="nova-accounts-actions" style={{margin:0,alignItems:"center"}}>
            {canApprove && row.status === "pending_procurement_approval" && <>
              <input aria-label={t.note} placeholder={t.note} value={notes[row.id] || ""} onChange={e=>setNotes(v=>({...v,[row.id]:e.target.value}))} style={{minWidth:150}}/>
              <button type="button" disabled={busy} onClick={()=>perform(()=>reviewChequeRequest(companyId,row.id,"approve",notes[row.id] || ""))}><Check size={13}/>{t.approve}</button>
              <button type="button" disabled={busy || !(notes[row.id] || "").trim()} onClick={()=>perform(()=>reviewChequeRequest(companyId,row.id,"reject",notes[row.id] || ""))}><X size={13}/>{t.reject}</button>
            </>}
            {canExecute && row.status === "approved" && <>
              <input aria-label={t.chequeNo} placeholder={t.chequeNo} value={numbers[row.id] || ""} onChange={e=>setNumbers(v=>({...v,[row.id]:e.target.value}))} style={{minWidth:110}}/>
              <button type="button" disabled={busy || !(numbers[row.id] || "").trim()} onClick={()=>perform(()=>executeChequeRequest(companyId,row.id,numbers[row.id].trim()))}>{t.execute}</button>
            </>}
            {row.attachment && <button type="button" disabled={busy} onClick={()=>download(row)}><Download size={13}/>{t.download}</button>}
            {canCreate && row.status === "pending_procurement_approval" && !row.attachment && <label style={{display:"inline-flex",gap:5,alignItems:"center",cursor:"pointer"}}><FileUp size={13}/>{t.attachment}<input type="file" accept="application/pdf,image/jpeg,image/png,image/webp" style={{display:"none"}} onChange={e=>attachment(row.id,e.target.files?.[0])}/></label>}
          </div></td>
        </tr>)}</tbody>
      </table></div>}
  </section>;
}
