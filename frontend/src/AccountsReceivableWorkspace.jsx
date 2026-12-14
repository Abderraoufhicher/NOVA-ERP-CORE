import React, { useCallback, useEffect, useState } from "react";
import {
  getARCustomers, createARCustomer, getARInvoices, createARInvoice, getTaxConfiguration,
  issueARInvoice, getARPayments, createARPayment, getARCreditNotes, createARCreditNote, issueARCreditNote, voidARCreditNote, getARAging, getARReconciliation, getARCustomerStatement, getLedgerAccounts,
} from "./services/api";

const labels = {
  ar: {
    title:"العملاء والذمم المدينة", subtitle:"إدارة العملاء وفواتير المبيعات والتحصيل وأعمار الديون",
    customers:"العملاء", invoices:"فواتير المبيعات", creditNotes:"إشعارات دائنة المبيعات", creditNoteNo:"رقم الإشعار الدائن", creditNoteNote:"ملاحظات الإشعار", creditReason:"سبب الإشعار", creditQty:"كمية المرتجع/التخفيض", createCreditNote:"إنشاء إشعار دائن", issueCreditNote:"اعتماد وإصدار الإشعار", voidCreditNote:"إلغاء المسودة", voidReason:"سبب الإلغاء", chooseCreditInvoice:"اختر فاتورة مرحلة", salesReturn:"مرتجع مبيعات", priceAdjustment:"تعديل سعر", rebate:"خصم/حسم", billingCorrection:"تصحيح فاتورة", otherReason:"سبب آخر", aging:"أعمار الديون", statement:"كشف حساب العميل", viewStatement:"عرض كشف الحساب", opening:"الرصيد الافتتاحي", closing:"الرصيد الختامي", debit:"مدين", credit:"دائن", balance:"الرصيد", transactionDate:"تاريخ القيد", document:"المستند",
    code:"رمز العميل", name:"اسم العميل", email:"البريد الإلكتروني", phone:"الهاتف", addCustomer:"إضافة عميل",
    invoiceNo:"رقم الفاتورة", customer:"العميل", date:"تاريخ الفاتورة", due:"تاريخ الاستحقاق", currency:"العملة",
    description:"وصف البند", qty:"الكمية", unit:"الوحدة", price:"سعر الوحدة", tax:"الضريبة", taxCode:"رمز الضريبة", discount:"الخصم", priceInclusive:"السعر شامل الضريبة", chooseTax:"اختر رمز الضريبة", createInvoice:"إنشاء مسودة فاتورة",
    issue:"إصدار الفاتورة وإنشاء قيد مسودة", settlement:"حساب استلام النقدية أو البنك", amount:"المبلغ", reference:"مرجع التحصيل", record:"تسجيل التحصيل",
    status:"الحالة", total:"الإجمالي", outstanding:"المتبقي", paid:"المدفوع", refresh:"تحديث",
    noCustomers:"لا يوجد عملاء", noInvoices:"لا توجد فواتير", noPayments:"لا توجد تحصيلات",
    draft:"مسودة", pending_post:"بانتظار ترحيل القيد", posted:"مرحّلة", void:"ملغاة",
    current:"غير مستحقة", "1_30":"1–30 يوم", "31_60":"31–60 يوم", "61_90":"61–90 يوم", over_90:"أكثر من 90 يوم",
    glNote:"الإصدار والتحصيل ينشئان قيوداً مسودة. يجب مراجعتها وترحيلها من دفتر الأستاذ العام قبل تحديث رصيد العميل.",
    success:"تم الحفظ", error:"تعذر تنفيذ العملية", chooseCustomer:"اختر العميل", chooseInvoice:"اختر فاتورة مرحلة",
  },
  en: {
    title:"Customers & Receivables", subtitle:"Manage customers, sales invoices, receipts and receivables aging",
    customers:"Customers", invoices:"Sales invoices", creditNotes:"Sales credit notes", creditNoteNo:"Credit note number", creditNoteNote:"Credit note notes", creditReason:"Reason", creditQty:"Return / credit quantity", createCreditNote:"Create credit note", issueCreditNote:"Approve and issue", voidCreditNote:"Void draft", voidReason:"Void reason", chooseCreditInvoice:"Select posted invoice", salesReturn:"Sales return", priceAdjustment:"Price adjustment", rebate:"Rebate", billingCorrection:"Billing correction", otherReason:"Other", aging:"Receivables aging", statement:"Customer statement", viewStatement:"View statement", opening:"Opening balance", closing:"Closing balance", debit:"Debit", credit:"Credit", balance:"Balance", transactionDate:"Posting date", document:"Document",
    code:"Customer code", name:"Customer name", email:"Email", phone:"Phone", addCustomer:"Add customer",
    invoiceNo:"Invoice number", customer:"Customer", date:"Invoice date", due:"Due date", currency:"Currency",
    description:"Line description", qty:"Quantity", unit:"Unit", price:"Unit price", tax:"Tax", taxCode:"Tax code", discount:"Discount", priceInclusive:"Price includes tax", chooseTax:"Select tax code", createInvoice:"Create draft invoice",
    issue:"Issue invoice / create draft journal", settlement:"Cash or bank account", amount:"Amount", reference:"Receipt reference", record:"Record receipt",
    status:"Status", total:"Total", outstanding:"Outstanding", paid:"Paid", refresh:"Refresh",
    noCustomers:"No customers", noInvoices:"No invoices", noPayments:"No receipts",
    draft:"Draft", pending_post:"Awaiting journal posting", posted:"Posted", void:"Void",
    current:"Current", "1_30":"1–30 days", "31_60":"31–60 days", "61_90":"61–90 days", over_90:"Over 90 days",
    glNote:"Issuing invoices and recording receipts creates draft journals. Review and post them in General Ledger before customer balances update.",
    success:"Saved", error:"Could not complete the operation", chooseCustomer:"Select customer", chooseInvoice:"Select a posted invoice",
  },
  fr: {
    title:"Clients et comptes clients", subtitle:"Gérer les clients, factures de vente, encaissements et échéances",
    customers:"Clients", invoices:"Factures de vente", creditNotes:"Avoirs clients", creditNoteNo:"Numéro d’avoir", creditNoteNote:"Notes de l’avoir", creditReason:"Motif", creditQty:"Quantité retournée/créditée", createCreditNote:"Créer un avoir", issueCreditNote:"Approuver et émettre", voidCreditNote:"Annuler le brouillon", voidReason:"Motif d’annulation", chooseCreditInvoice:"Choisir une facture comptabilisée", salesReturn:"Retour de vente", priceAdjustment:"Ajustement de prix", rebate:"Rabais", billingCorrection:"Correction de facture", otherReason:"Autre", aging:"Balance âgée", statement:"Relevé client", viewStatement:"Voir le relevé", opening:"Solde d’ouverture", closing:"Solde de clôture", debit:"Débit", credit:"Crédit", balance:"Solde", transactionDate:"Date comptable", document:"Document",
    code:"Code client", name:"Nom du client", email:"E-mail", phone:"Téléphone", addCustomer:"Ajouter un client",
    invoiceNo:"Numéro de facture", customer:"Client", date:"Date de facture", due:"Échéance", currency:"Devise",
    description:"Désignation", qty:"Quantité", unit:"Unité", price:"Prix unitaire", tax:"Taxe", taxCode:"Code fiscal", discount:"Remise", priceInclusive:"Prix TTC", chooseTax:"Choisir un code fiscal", createInvoice:"Créer un brouillon",
    issue:"Émettre / créer l'écriture brouillon", settlement:"Compte de caisse ou banque", amount:"Montant", reference:"Référence", record:"Enregistrer",
    status:"Statut", total:"Total", outstanding:"Solde dû", paid:"Payé", refresh:"Actualiser",
    noCustomers:"Aucun client", noInvoices:"Aucune facture", noPayments:"Aucun encaissement",
    draft:"Brouillon", pending_post:"En attente de comptabilisation", posted:"Comptabilisée", void:"Annulée",
    current:"Non échue", "1_30":"1–30 jours", "31_60":"31–60 jours", "61_90":"61–90 jours", over_90:"Plus de 90 jours",
    glNote:"L'émission et l'encaissement créent des écritures brouillon. Elles doivent être vérifiées et comptabilisées dans le grand livre.",
    success:"Enregistré", error:"Opération impossible", chooseCustomer:"Choisir un client", chooseInvoice:"Choisir une facture comptabilisée",
  },
};

export default function AccountsReceivableWorkspace({ company, language = "en", salesMode = false, userRole = "viewer" }) {
  const canWrite = ["company_admin", "accounts_manager"].includes(userRole);
  const baseLabels = labels[language] || labels.en;
  const t = salesMode ? {
    ...baseLabels,
    title: language === "ar" ? "المبيعات" : language === "fr" ? "Ventes" : "Sales",
    subtitle: language === "ar" ? "إدارة العملاء وفواتير البيع والتحصيل والمرتجعات وأعمار الديون" : language === "fr" ? "Gestion des clients, factures, encaissements, retours et créances" : "Manage customers, sales invoices, receipts, returns and receivables",
  } : baseLabels;
  const [customers, setCustomers] = useState([]);
  const [invoices, setInvoices] = useState([]);
  const [payments, setPayments] = useState([]);
  const [creditNotes, setCreditNotes] = useState([]);
  const [aging, setAging] = useState({ totals: [], invoices: [] });
  const [arReconciliation, setArReconciliation] = useState(null);
  const [customerStatement, setCustomerStatement] = useState(null);
  const [taxConfig, setTaxConfig] = useState(null);
  const [ledgerAccounts, setLedgerAccounts] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [customer, setCustomer] = useState({ customer_code:"", name:"", email:"", phone:"" });
  const [invoice, setInvoice] = useState({
    customer_id:"", invoice_number:"", invoice_date:new Date().toISOString().slice(0,10),
    due_date:"", currency:company?.currency || "AED", exchange_rate:"1",
    notes:"", lines:[{ description:"", quantity:"1", unit:"pcs", unit_price:"0", tax_amount:"0", tax_code_id:"", discount_amount:"0", price_inclusive:"default" }],
  });
  const [payment, setPayment] = useState({ customer_id:"", invoice_id:"", payment_reference:"", payment_date:new Date().toISOString().slice(0,10), currency:company?.currency || "AED", exchange_rate:"1", amount:"", settlement_account_id:"" });
  const [creditNote, setCreditNote] = useState({ invoice_id:"", credit_note_number:"", credit_note_date:new Date().toISOString().slice(0,10), reason:"sales_return", reason_note:"", invoice_line_id:"", quantity:"1" });
  const [voidReason, setVoidReason] = useState("");

  const refresh = useCallback(async () => {
    if (!company?.id) return;
    setBusy(true); setError("");
    try {
      const [c, i, p, cn, a, reconciliation, tax, ledger] = await Promise.all([
        getARCustomers(company.id), getARInvoices(company.id), getARPayments(company.id), getARCreditNotes(company.id), getARAging(company.id), getARReconciliation(company.id).catch(() => null), getTaxConfiguration(company.id), getLedgerAccounts(company.id),
      ]);
      setCustomers(c || []); setInvoices(i || []); setPayments(p || []); setCreditNotes(cn || []); setAging(a || {totals:[],invoices:[]}); setArReconciliation(reconciliation || null); setTaxConfig(tax || null); setLedgerAccounts(ledger || []);
      setPayment(current => ({...current, settlement_account_id: current.settlement_account_id || (ledger || []).find(x => x.is_active && x.system_key === "bank")?.id || (ledger || []).find(x => x.is_active && x.system_key === "cash")?.id || ""}));
    } catch (e) { setError(e.message || t.error); }
    finally { setBusy(false); }
  }, [company?.id, t.error]);

  useEffect(() => { refresh(); }, [refresh]);

  const run = async (fn) => {
    setBusy(true); setError(""); setNotice("");
    try { const result = await fn(); setNotice(result?.message || t.success); await refresh(); return result; }
    catch (e) { setError(e.message || t.error); return null; }
    finally { setBusy(false); }
  };

  const updateLine = (key, value) => setInvoice(v => ({...v, lines:v.lines.map((line,i)=>i===0?{...line,[key]:value}:line)}));

  return (
    <section className="nova-module-card" style={{display:"grid",gap:18}}>
      <header style={{display:"flex",justifyContent:"space-between",gap:12,alignItems:"center",flexWrap:"wrap"}}>
        <div><h2>{t.title}</h2><p>{t.subtitle}</p></div>
        <button type="button" onClick={refresh} disabled={busy}>{t.refresh}</button>
      </header>
      <p className="nova-muted" style={{padding:12,borderRadius:10,background:"var(--surface-muted,rgba(120,120,120,.08))"}}>{t.glNote}</p>
      {error && <p role="alert" style={{color:"var(--danger,#b42318)"}}>{error}</p>}
      {notice && <p role="status" style={{color:"var(--success,#16803c)"}}>{notice}</p>}

      <div className="nova-card" style={{padding:16}}>
        <h3>{t.customers}</h3>
        <form onSubmit={e=>{e.preventDefault();run(()=>createARCustomer(company.id,customer)).then(r=>{if(r)setCustomer({customer_code:"",name:"",email:"",phone:""});});}} style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(150px,1fr))",gap:8}}>
          <fieldset disabled={!canWrite} style={{border:0,padding:0,margin:0,display:"contents"}}>
          <input required placeholder={t.code} value={customer.customer_code} onChange={e=>setCustomer(v=>({...v,customer_code:e.target.value}))}/>
          <input required placeholder={t.name} value={customer.name} onChange={e=>setCustomer(v=>({...v,name:e.target.value}))}/>
          <input type="email" placeholder={t.email} value={customer.email} onChange={e=>setCustomer(v=>({...v,email:e.target.value}))}/>
          <input placeholder={t.phone} value={customer.phone} onChange={e=>setCustomer(v=>({...v,phone:e.target.value}))}/>
          <button disabled={busy || !canWrite} type="submit">{t.addCustomer}</button>
          </fieldset>
        </form>
        <div style={{overflowX:"auto",marginTop:12}}><table style={{width:"100%"}}><thead><tr><th>{t.code}</th><th>{t.name}</th><th>{t.email}</th><th>{t.phone}</th><th>{t.statement}</th></tr></thead><tbody>
          {customers.map(x=><tr key={x.id}><td>{x.customer_code}</td><td>{x.name}</td><td>{x.email || "—"}</td><td>{x.phone || "—"}</td><td><button type="button" disabled={busy} onClick={()=>run(()=>getARCustomerStatement(company.id,x.id)).then(setCustomerStatement)}>{t.viewStatement}</button></td></tr>)}
          {!customers.length && <tr><td colSpan="5">{t.noCustomers}</td></tr>}
        </tbody></table></div>
      </div>

      {customerStatement && <div className="nova-card" style={{padding:16}}>
        <h3>{t.statement}: {customerStatement.customer?.name}</h3>
        <div style={{display:"flex",gap:12,flexWrap:"wrap"}}>
          {Object.entries(customerStatement.balances_by_currency || {}).map(([currency, totals])=><div key={currency} style={{padding:10,border:"1px solid var(--border, #ddd)",borderRadius:10}}>
            <strong>{currency}</strong>
            <div>{t.opening}: {totals.opening_balance}</div>
            <div>{t.debit}: {totals.period_debits}</div>
            <div>{t.credit}: {totals.period_credits}</div>
            <div>{t.closing}: {totals.closing_balance}</div>
          </div>)}
        </div>
        <div style={{overflowX:"auto",marginTop:12}}><table style={{width:"100%"}}>
          <thead><tr><th>{t.transactionDate}</th><th>{t.document}</th><th>{t.reference}</th><th>{t.debit}</th><th>{t.credit}</th><th>{t.balance}</th></tr></thead>
          <tbody>{(customerStatement.transactions || []).map(x=><tr key={x.entry_id}>
            <td>{x.entry_date}</td><td>{x.document_type}</td><td>{x.document_reference}</td>
            <td>{x.debit} {x.currency}</td><td>{x.credit} {x.currency}</td><td>{x.running_balance ?? "—"} {x.currency}</td>
          </tr>)}
          {!(customerStatement.transactions || []).length && <tr><td colSpan="6">—</td></tr>}</tbody>
        </table></div>
      </div>}

      <div className="nova-card" style={{padding:16}}>
        <h3>{t.invoices}</h3>
        <form onSubmit={e=>{e.preventDefault();const payload={...invoice,lines:invoice.lines.map(line=>({...line,tax_code_id:line.tax_code_id||null,discount_amount:Number(line.discount_amount||0),price_inclusive:line.price_inclusive==="default"?null:line.price_inclusive==="true"}))};run(()=>createARInvoice(company.id,payload)).then(r=>{if(r)setInvoice(v=>({...v,invoice_number:"",notes:"",lines:[{description:"",quantity:"1",unit:"pcs",unit_price:"0",tax_amount:"0",tax_code_id:"",discount_amount:"0",price_inclusive:"default"}]}));});}} style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(150px,1fr))",gap:8}}>
          <fieldset disabled={!canWrite} style={{border:0,padding:0,margin:0,display:"contents"}}>
          <select required value={invoice.customer_id} onChange={e=>setInvoice(v=>({...v,customer_id:e.target.value}))}><option value="">{t.chooseCustomer}</option>{customers.filter(x=>x.status==="active").map(x=><option key={x.id} value={x.id}>{x.customer_code} — {x.name}</option>)}</select>
          <input required placeholder={t.invoiceNo} value={invoice.invoice_number} onChange={e=>setInvoice(v=>({...v,invoice_number:e.target.value}))}/>
          <input required type="date" aria-label={t.date} value={invoice.invoice_date} onChange={e=>setInvoice(v=>({...v,invoice_date:e.target.value}))}/>
          <input type="date" aria-label={t.due} value={invoice.due_date} onChange={e=>setInvoice(v=>({...v,due_date:e.target.value}))}/>
          <input required maxLength="3" placeholder={t.currency} value={invoice.currency} onChange={e=>setInvoice(v=>({...v,currency:e.target.value.toUpperCase()}))}/>
          <input required placeholder={t.description} value={invoice.lines[0].description} onChange={e=>updateLine("description",e.target.value)}/>
          <input required type="number" min="0.0001" step="0.0001" aria-label={t.qty} value={invoice.lines[0].quantity} onChange={e=>updateLine("quantity",e.target.value)}/>
          <input required placeholder={t.unit} value={invoice.lines[0].unit} onChange={e=>updateLine("unit",e.target.value)}/>
          <input required type="number" min="0" step="0.0001" aria-label={t.price} value={invoice.lines[0].unit_price} onChange={e=>updateLine("unit_price",e.target.value)}/>
          {taxConfig?.profile?.status==="active" ? <><select required aria-label={t.taxCode} value={invoice.lines[0].tax_code_id} onChange={e=>updateLine("tax_code_id",e.target.value)}><option value="">{t.chooseTax}</option>{(taxConfig.tax_codes||[]).filter(x=>x.status==="active").map(x=><option key={x.id} value={x.id}>{x.code} — {x.name}</option>)}</select><input type="number" min="0" step="0.0001" aria-label={t.discount} placeholder={t.discount} value={invoice.lines[0].discount_amount} onChange={e=>updateLine("discount_amount",e.target.value)}/><select aria-label={t.priceInclusive} value={invoice.lines[0].price_inclusive} onChange={e=>updateLine("price_inclusive",e.target.value)}><option value="default">Default</option><option value="true">{t.priceInclusive}</option><option value="false">Exclusive</option></select></> : <input type="number" min="0" step="0.0001" aria-label={t.tax} value={invoice.lines[0].tax_amount} onChange={e=>updateLine("tax_amount",e.target.value)}/>}
          <button type="submit" disabled={busy || !customers.length || (taxConfig?.profile?.status==="active" && (!(taxConfig.tax_codes||[]).length || !invoice.lines[0].tax_code_id))}>{t.createInvoice}</button>
          </fieldset>
        </form>
        <div style={{overflowX:"auto",marginTop:12}}><table style={{width:"100%"}}><thead><tr><th>{t.invoiceNo}</th><th>{t.customer}</th><th>{t.date}</th><th>{t.total}</th><th>{t.outstanding}</th><th>{t.status}</th><th></th></tr></thead><tbody>
          {invoices.map(x=><tr key={x.id}><td>{x.invoice_number}</td><td>{customers.find(c=>c.id===x.customer_id)?.name || "—"}</td><td>{x.invoice_date}</td><td>{x.total_amount} {x.currency}</td><td>{x.outstanding_amount} {x.currency}</td><td>{t[x.status] || x.status}</td><td>{x.status==="draft" && canWrite && <button type="button" disabled={busy} onClick={()=>run(()=>issueARInvoice(company.id,x.id))}>{t.issue}</button>}</td></tr>)}
          {!invoices.length && <tr><td colSpan="7">{t.noInvoices}</td></tr>}
        </tbody></table></div>
      </div>

      <div className="nova-card" style={{padding:16}}>
        <h3>{t.creditNotes}</h3>
        <form onSubmit={e=>{e.preventDefault();run(()=>createARCreditNote(company.id,{
          invoice_id:creditNote.invoice_id, credit_note_number:creditNote.credit_note_number,
          credit_note_date:creditNote.credit_note_date, reason:creditNote.reason,
          reason_note:creditNote.reason_note || null,
          lines:[{invoice_line_id:creditNote.invoice_line_id,quantity:creditNote.quantity}],
        })).then(r=>{if(r)setCreditNote(v=>({...v,credit_note_number:"",reason_note:""}));});}}
          style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(150px,1fr))",gap:8}}>
          <fieldset disabled={!canWrite} style={{border:0,padding:0,margin:0,display:"contents"}}>
          <select required value={creditNote.invoice_id} onChange={e=>{
            const selected=invoices.find(x=>x.id===e.target.value);
            const line=selected?.lines?.[0];
            setCreditNote(v=>({...v,invoice_id:e.target.value,invoice_line_id:line?.id||"",quantity:line?.quantity||"1"}));
          }}><option value="">{t.chooseCreditInvoice}</option>{invoices.filter(x=>x.status==="posted" && Number(x.outstanding_amount)>0).map(x=><option key={x.id} value={x.id}>{x.invoice_number} — {x.outstanding_amount} {x.currency}</option>)}</select>
          <input required placeholder={t.creditNoteNo} value={creditNote.credit_note_number} onChange={e=>setCreditNote(v=>({...v,credit_note_number:e.target.value}))}/>
          <input required type="date" aria-label={t.date} value={creditNote.credit_note_date} onChange={e=>setCreditNote(v=>({...v,credit_note_date:e.target.value}))}/>
          <select required aria-label={t.creditReason} value={creditNote.reason} onChange={e=>setCreditNote(v=>({...v,reason:e.target.value}))}>
            <option value="sales_return">{t.salesReturn}</option>
          </select>
          <select required aria-label={t.description} value={creditNote.invoice_line_id} onChange={e=>setCreditNote(v=>({...v,invoice_line_id:e.target.value,quantity:invoices.find(x=>x.id===v.invoice_id)?.lines?.find(y=>y.id===e.target.value)?.quantity||"1"}))}>
            <option value="">{t.description}</option>{(invoices.find(x=>x.id===creditNote.invoice_id)?.lines||[]).map(line=><option key={line.id} value={line.id}>{line.description} · {line.quantity} {line.unit}</option>)}
          </select>
          <input required type="number" min="0.0001" step="0.0001" aria-label={t.creditQty} placeholder={t.creditQty} value={creditNote.quantity} onChange={e=>setCreditNote(v=>({...v,quantity:e.target.value}))}/>
          <input placeholder={t.creditNoteNote} value={creditNote.reason_note} onChange={e=>setCreditNote(v=>({...v,reason_note:e.target.value}))}/>
          <button type="submit" disabled={busy || !creditNote.invoice_id || !creditNote.invoice_line_id}>{t.createCreditNote}</button>
          </fieldset>
        </form>
        <input disabled={!canWrite} required minLength="5" maxLength="1000" aria-label={t.voidReason} placeholder={t.voidReason} value={voidReason} onChange={e=>setVoidReason(e.target.value)} />
        <div style={{overflowX:"auto",marginTop:12}}><table style={{width:"100%"}}><thead><tr><th>{t.creditNoteNo}</th><th>{t.invoiceNo}</th><th>{t.date}</th><th>{t.total}</th><th>{t.status}</th><th></th></tr></thead><tbody>
          {creditNotes.map(x=><tr key={x.id}><td>{x.credit_note_number}</td><td>{invoices.find(i=>i.id===x.invoice_id)?.invoice_number || "—"}</td><td>{x.credit_note_date}</td><td>{x.total_amount} {x.currency}</td><td>{t[x.status] || x.status}</td><td>{x.status==="draft" && canWrite && <><button type="button" disabled={busy} onClick={()=>run(()=>issueARCreditNote(company.id,x.id))}>{t.issueCreditNote}</button> <button type="button" disabled={busy || voidReason.trim().length<5} onClick={()=>run(()=>voidARCreditNote(company.id,x.id,voidReason))}>{t.voidCreditNote}</button></>}</td></tr>)}
          {!creditNotes.length && <tr><td colSpan="6">—</td></tr>}
        </tbody></table></div>
        <small className="nova-muted">{language==="ar" ? "يتطلب إصدار الإشعار اعتماد مستخدم مالي آخر. لا يمكن تجاوز رصيد الفاتورة أو الكميات التي سبق إرجاعها." : language==="fr" ? "L’émission exige l’approbation d’un autre utilisateur financier. Les quantités et soldes déjà crédités sont réservés." : "Issuance requires a different finance user. Previously credited quantities and invoice balances are reserved."}</small>
      </div>

      <div className="nova-card" style={{padding:16}}>
        <h3>{t.receipts}</h3>
        <form onSubmit={e=>{e.preventDefault();run(()=>createARPayment(company.id,{payment_reference:payment.payment_reference,customer_id:payment.customer_id,payment_date:payment.payment_date,currency:payment.currency,exchange_rate:payment.exchange_rate,amount:payment.amount,settlement_account_id:payment.settlement_account_id,allocations:[{invoice_id:payment.invoice_id,amount:payment.amount}]})).then(r=>{if(r)setPayment(v=>({...v,payment_reference:"",amount:""}));});}} style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(150px,1fr))",gap:8}}>
          <fieldset disabled={!canWrite} style={{border:0,padding:0,margin:0,display:"contents"}}>
          <select required value={payment.customer_id} onChange={e=>setPayment(v=>({...v,customer_id:e.target.value,invoice_id:""}))}><option value="">{t.chooseCustomer}</option>{customers.map(x=><option key={x.id} value={x.id}>{x.name}</option>)}</select>
          <select required value={payment.invoice_id} onChange={e=>{const x=invoices.find(i=>i.id===e.target.value);setPayment(v=>({...v,invoice_id:e.target.value,currency:x?.currency || v.currency,exchange_rate:x?.exchange_rate || "1",amount:x?.outstanding_amount || ""}));}}><option value="">{t.chooseInvoice}</option>{invoices.filter(x=>x.status==="posted" && x.customer_id===payment.customer_id && Number(x.outstanding_amount)>0).map(x=><option key={x.id} value={x.id}>{x.invoice_number} — {x.outstanding_amount} {x.currency}</option>)}</select>
          <input required placeholder={t.reference} value={payment.payment_reference} onChange={e=>setPayment(v=>({...v,payment_reference:e.target.value}))}/>
          <input required type="date" value={payment.payment_date} onChange={e=>setPayment(v=>({...v,payment_date:e.target.value}))}/>
          <input required type="number" min="0.0001" step="0.0001" placeholder={t.amount} value={payment.amount} onChange={e=>setPayment(v=>({...v,amount:e.target.value}))}/>
          <select required aria-label={t.settlement} value={payment.settlement_account_id} onChange={e=>setPayment(v=>({...v,settlement_account_id:e.target.value}))}>
            <option value="">—</option>{ledgerAccounts.filter(x=>x.is_active && ["cash","bank"].includes(x.system_key)).map(x=><option key={x.id} value={x.id}>{x.code} · {x.name} · {x.system_key}</option>)}
          </select>
          <button type="submit" disabled={busy || !payment.invoice_id || !payment.settlement_account_id}>{t.record}</button>
          </fieldset>
        </form>
        <div style={{overflowX:"auto",marginTop:12}}><table style={{width:"100%"}}><thead><tr><th>{t.reference}</th><th>{t.date}</th><th>{t.amount}</th><th>{t.status}</th></tr></thead><tbody>
          {payments.map(x=><tr key={x.id}><td>{x.payment_reference}</td><td>{x.payment_date}</td><td>{x.amount} {x.currency}</td><td>{t[x.status] || x.status}</td></tr>)}
          {!payments.length && <tr><td colSpan="4">{t.noPayments}</td></tr>}
        </tbody></table></div>
      </div>

      <div className="nova-card" style={{padding:16}}>
        <h3>{language === "ar" ? "مطابقة الذمم المدينة مع دفتر الأستاذ" : language === "fr" ? "Rapprochement clients / grand livre" : "AR control-account reconciliation"}</h3>
        {arReconciliation ? <>
          <div style={{display:"flex",gap:12,flexWrap:"wrap",marginBottom:10}}>
            <span>{language === "ar" ? "الحالة" : "Status"}: <strong>{arReconciliation.status === "matched" ? (language === "ar" ? "متطابق" : "Matched") : (language === "ar" ? "يوجد فرق" : "Mismatch")}</strong></span>
            <span>{language === "ar" ? "حتى" : "As of"}: {arReconciliation.as_of}</span>
            <span>{language === "ar" ? "العملة الأساسية" : "Base currency"}: {arReconciliation.base_currency}</span>
          </div>
          <div style={{overflowX:"auto",marginBottom:12}}><table style={{width:"100%"}}><thead><tr>
            <th>{language === "ar" ? "رصيد دفتر الأستاذ" : "GL balance"}</th>
            <th>{language === "ar" ? "رصيد العملاء" : "Customer subledger"}</th>
            <th>{language === "ar" ? "الفرق" : "Difference"}</th>
          </tr></thead><tbody><tr>
            <td>{Number(arReconciliation.gl_control_balance_base).toLocaleString()} {arReconciliation.base_currency}</td>
            <td>{Number(arReconciliation.customer_subledger_balance_base).toLocaleString()} {arReconciliation.base_currency}</td>
            <td><strong>{Number(arReconciliation.difference_base).toLocaleString()} {arReconciliation.base_currency}</strong></td>
          </tr></tbody></table></div>
          <small className="nova-muted">{language === "ar" ? `قيود المصدر: ${arReconciliation.source_journal_count} · العكوس: ${arReconciliation.source_reversal_count}. افحص أي فرق قبل إنشاء قيد تصحيح.` : `Source journals: ${arReconciliation.source_journal_count} · Reversals: ${arReconciliation.source_reversal_count}. Investigate any difference before posting a correction.`}</small>
        </> : <p className="nova-muted">{language === "ar" ? "تعذر تحميل تقرير المطابقة؛ تحقق من إعداد حساب العملاء وصلاحية الوصول." : "Reconciliation report unavailable; check the AR control-account setup and access."}</p>}
        <h3 style={{marginTop:16}}>{t.aging}</h3>
        <div style={{display:"flex",gap:12,flexWrap:"wrap"}}>{aging.totals?.map(x=><div key={x.currency+x.bucket} style={{padding:10,border:"1px solid var(--border, #ddd)",borderRadius:10}}><strong>{t[x.bucket] || x.bucket}</strong><div>{x.amount} {x.currency}</div></div>)}</div>
        <div style={{overflowX:"auto",marginTop:12}}><table style={{width:"100%"}}><thead><tr><th>{t.invoiceNo}</th><th>{t.customer}</th><th>{t.due}</th><th>{t.outstanding}</th><th>{t.status}</th></tr></thead><tbody>
          {(aging.invoices || []).map(x=><tr key={x.invoice_id}><td>{x.invoice_number}</td><td>{x.customer_name}</td><td>{x.due_date}</td><td>{x.outstanding} {x.currency}</td><td>{t[x.bucket] || x.bucket}</td></tr>)}
        </tbody></table></div>
      </div>
    </section>
  );
}
