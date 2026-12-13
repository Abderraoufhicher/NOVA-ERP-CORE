import React,{useCallback,useEffect,useState} from "react";
import {getLedgerAccounts,getLedgerPeriods,getOpeningBalanceBatches,createOpeningBalanceBatch,updateOpeningBalanceBatch,voidOpeningBalanceBatch,approveOpeningBalanceBatch,prepareOpeningBalanceBatchJournal} from "./services/api";

const words={
 ar:{title:"الأرصدة الافتتاحية",sub:"إدخال أرصدة الحسابات الافتتاحية في قيد واحد متوازن مع حساب حقوق الملكية الافتتاحية",note:"أرصدة المخزون لا تُدخل هنا؛ استخدم إجراء الرصيد الافتتاحي في وحدة المخزون لإدخال الكميات وتكلفة الوحدة وربطها بالتقييم. كما تُدار أرصدة العملاء والموردين والرواتب عبر دفاترها الفرعية لتجنب ازدواج الأرصدة.",limit:"تُقبل الحسابات العامة فقط. تُستبعد حسابات المخزون والعملاء والموردين والالتزامات التي تديرها دفاتر فرعية. يجب أن يراجع شخص آخر الدفعة ويعتمدها قبل تحضير قيد الأستاذ.",batch:"دفعة الأرصدة",number:"رقم الدفعة",date:"تاريخ الأرصدة",account:"الحساب",description:"الوصف",debit:"مدين",credit:"دائن",addLine:"إضافة سطر",remove:"حذف",create:"إنشاء الدفعة",update:"حفظ التعديلات",edit:"تعديل",voidAction:"إلغاء الدفعة",voidReason:"سبب الإلغاء",approve:"اعتماد الدفعة",period:"الفترة المالية",prepare:"تحضير قيد مسودة",status:"الحالة",totalDebit:"إجمالي المدين",totalCredit:"إجمالي الدائن",currency:"العملة",refresh:"تحديث",draft:"مسودة",approved:"معتمدة",pending_post:"بانتظار ترحيل القيد",posted:"مرحّلة",void:"ملغاة",none:"لا توجد دفعات",success:"تم الحفظ",error:"تعذر تنفيذ العملية",choose:"اختر",openPeriod:"لا توجد فترة مفتوحة تغطي تاريخ الأرصدة."},
 en:{title:"Opening Balances",sub:"Enter general-ledger opening balances in one controlled, balanced journal with an opening equity offset",note:"Do not enter inventory here. Use the Inventory Opening Balance workflow to enter quantities and unit costs so stock valuation stays synchronized. Customer, supplier and payroll control balances belong in their respective subledgers to prevent duplicate balances.",limit:"Only general-ledger accounts are accepted. Inventory, customer, supplier and payroll subledger control accounts are excluded. A different authorized user must approve the batch before the journal can be prepared.",batch:"Opening batch",number:"Batch number",date:"Opening date",account:"Account",description:"Description",debit:"Debit",credit:"Credit",addLine:"Add line",remove:"Remove",create:"Create batch",update:"Save changes",edit:"Edit",voidAction:"Void batch",voidReason:"Reason for voiding",approve:"Approve batch",period:"Fiscal period",prepare:"Prepare draft journal",status:"Status",totalDebit:"Total debit",totalCredit:"Total credit",currency:"Currency",refresh:"Refresh",draft:"Draft",approved:"Approved",pending_post:"Awaiting journal posting",posted:"Posted",void:"Void",none:"No batches",success:"Saved",error:"Could not complete operation",choose:"Select",openPeriod:"No open fiscal period covers the opening date."},
 fr:{title:"Soldes d'ouverture",sub:"Saisir les soldes du grand livre dans une écriture contrôlée et équilibrée avec contrepartie en capitaux propres",note:"Ne saisissez pas le stock ici. Utilisez le processus de solde initial des stocks pour enregistrer quantités et coûts unitaires. Les soldes clients, fournisseurs et paie doivent être gérés dans leurs sous-grands livres respectifs.",limit:"Seuls les comptes généraux sont acceptés. Les comptes de contrôle des stocks, clients, fournisseurs et paie sont exclus. Une autre personne autorisée doit approuver le lot avant la préparation de l'écriture.",batch:"Lot d'ouverture",number:"Numéro du lot",date:"Date d'ouverture",account:"Compte",description:"Description",debit:"Débit",credit:"Crédit",addLine:"Ajouter une ligne",remove:"Supprimer",create:"Créer le lot",update:"Enregistrer les modifications",edit:"Modifier",voidAction:"Annuler le lot",voidReason:"Motif de l’annulation",approve:"Approuver",period:"Période comptable",prepare:"Préparer l'écriture brouillon",status:"Statut",totalDebit:"Total débit",totalCredit:"Total crédit",currency:"Devise",refresh:"Actualiser",draft:"Brouillon",approved:"Approuvé",pending_post:"En attente de comptabilisation",posted:"Comptabilisé",void:"Annulé",none:"Aucun lot",success:"Enregistré",error:"Opération impossible",choose:"Choisir",openPeriod:"Aucune période ouverte ne couvre la date d'ouverture."}
};

export default function OpeningBalancesWorkspace({company,language="en",userRole="viewer"}){
 const t=words[language]||words.en;
 const canWrite=["company_admin","accounts_manager"].includes(userRole);
 const [accounts,setAccounts]=useState([]),[periods,setPeriods]=useState([]),[batches,setBatches]=useState([]);
 const [form,setForm]=useState({batch_number:"",opening_date:new Date().toISOString().slice(0,10),currency:company?.currency||"AED",exchange_rate:"1",lines:[{account_id:"",description:"",debit:"",credit:""}]});
 const [periodChoice,setPeriodChoice]=useState({}),[editingBatchId,setEditingBatchId]=useState(null),[voidReason,setVoidReason]=useState("");
 const [busy,setBusy]=useState(false),[error,setError]=useState(""),[notice,setNotice]=useState("");
 const refresh=useCallback(async()=>{
  if(!company?.id)return;setBusy(true);setError("");
  try{const [a,p,b]=await Promise.all([getLedgerAccounts(company.id),getLedgerPeriods(company.id),getOpeningBalanceBatches(company.id)]);
   const blocked=["inventory","accounts_receivable","accounts_payable","accruals","payroll_payable","employee_reimbursements_payable","payroll_deductions_payable"];
   setAccounts((a||[]).filter(x=>x.is_active&&!blocked.includes(x.system_key)&&!["1100","1200","2000","2200","2300","2310","2320"].includes(x.code)));
   setPeriods((p||[]).filter(x=>x.status==="open"));setBatches(b||[]);
  }catch(e){setError(e.message||t.error)}finally{setBusy(false)}
 },[company?.id,t.error]);
 useEffect(()=>{refresh()},[refresh]);
 const run=async fn=>{setBusy(true);setError("");setNotice("");try{const r=await fn();setNotice(r?.message||t.success);await refresh();return r}catch(e){setError(e.message||t.error);return null}finally{setBusy(false)}};
 const periodFor=id=>periodChoice[id]||periods.find(p=>p.status==="open")?.id||"";
 return <section className="nova-module-card" style={{display:"grid",gap:16}}>
  <header style={{display:"flex",justifyContent:"space-between",alignItems:"center",gap:12,flexWrap:"wrap"}}><div><h2>{t.title}</h2><p>{t.sub}</p></div><button type="button" disabled={busy} onClick={refresh}>{t.refresh}</button></header>
  <p className="nova-muted" style={{padding:12,borderRadius:10,background:"var(--surface-muted,rgba(120,120,120,.08))"}}>{t.note}<br/>{t.limit}</p>
  {error&&<p role="alert" style={{color:"var(--danger,#b42318)"}}>{error}</p>}{notice&&<p role="status" style={{color:"var(--success,#16803c)",background:"color-mix(in srgb,var(--success,#16803c) 9%,var(--surface,white))",borderRadius:8,padding:"8px 10px"}}>{notice}</p>}
  {canWrite&&<div className="nova-card" style={{padding:16,display:"grid",gap:12}}>
   <h3>{t.batch}</h3>
   <form onSubmit={e=>{e.preventDefault();run(()=>{const payload={batch_number:form.batch_number,opening_date:form.opening_date,currency:form.currency,exchange_rate:form.exchange_rate,lines:form.lines.map(x=>({...x,debit:x.debit||"0",credit:x.credit||"0"}))};return editingBatchId?updateOpeningBalanceBatch(company.id,editingBatchId,payload):createOpeningBalanceBatch(company.id,payload)}).then(r=>{if(r){setEditingBatchId(null);setForm(v=>({...v,batch_number:"",lines:[{account_id:"",description:"",debit:"",credit:""}]}))}})}} style={{display:"grid",gap:10}}>
    <div style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(170px,1fr))",gap:8}}>
     <input required placeholder={t.number} value={form.batch_number} onChange={e=>setForm(v=>({...v,batch_number:e.target.value}))}/>
     <label>{t.date}<input required type="date" value={form.opening_date} onChange={e=>setForm(v=>({...v,opening_date:e.target.value}))}/></label>
     <label>{t.currency}<input required minLength={3} maxLength={3} pattern="[A-Za-z]{3}" value={form.currency} onChange={e=>setForm(v=>({...v,currency:e.target.value.toUpperCase(),exchange_rate:e.target.value.toUpperCase()===(company?.currency||"").toUpperCase()?"1":v.exchange_rate}))}/></label>
     <label>{language==="ar"?"سعر الصرف إلى العملة الأساسية":language==="fr"?"Taux vers la devise de base":"Rate to company base currency"}<input required type="number" min="0.00000001" step="0.00000001" value={form.exchange_rate} onChange={e=>setForm(v=>({...v,exchange_rate:e.target.value}))} disabled={form.currency.toUpperCase()===(company?.currency||"").toUpperCase()}/></label>
    </div>
    {form.lines.map((line,index)=><div key={index} style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(145px,1fr))",gap:8,alignItems:"center"}}>
     <select required value={line.account_id} onChange={e=>setForm(v=>({...v,lines:v.lines.map((x,i)=>i===index?{...x,account_id:e.target.value}:x)}))}><option value="">{t.account}</option>{accounts.map(a=><option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}</select>
     <input placeholder={t.description} value={line.description} onChange={e=>setForm(v=>({...v,lines:v.lines.map((x,i)=>i===index?{...x,description:e.target.value}:x)}))}/>
     <input type="number" min="0" step="0.0001" placeholder={t.debit} value={line.debit} onChange={e=>setForm(v=>({...v,lines:v.lines.map((x,i)=>i===index?{...x,debit:e.target.value,credit:e.target.value?"0":x.credit}:x)}))}/>
     <input type="number" min="0" step="0.0001" placeholder={t.credit} value={line.credit} onChange={e=>setForm(v=>({...v,lines:v.lines.map((x,i)=>i===index?{...x,credit:e.target.value,debit:e.target.value?"0":x.debit}:x)}))}/>
     <button type="button" disabled={form.lines.length===1} onClick={()=>setForm(v=>({...v,lines:v.lines.filter((_,i)=>i!==index)}))}>{t.remove}</button>
    </div>)}
    <div style={{display:"flex",gap:8,flexWrap:"wrap"}}><button type="button" onClick={()=>setForm(v=>({...v,lines:[...v.lines,{account_id:"",description:"",debit:"",credit:""}]}))}>{t.addLine}</button><button type="submit" disabled={busy||!accounts.length}>{editingBatchId?t.update:t.create}</button>{editingBatchId&&<button type="button" disabled={busy} onClick={()=>setEditingBatchId(null)}>{language==="ar"?"إلغاء التعديل":language==="fr"?"Annuler la modification":"Cancel edit"}</button>}</div>
   </form>
  </div>}
  <div className="nova-card" style={{padding:16,display:"grid",gap:12}}>
   <h3>{t.batch}</h3>
   {batches.map(b=><div key={b.id} style={{border:"1px solid var(--border,#ddd)",borderRadius:10,padding:12,display:"grid",gap:8}}>
    <div style={{display:"flex",justifyContent:"space-between",gap:8,flexWrap:"wrap"}}><strong>{b.batch_number}</strong><span>{t[b.status]||b.status}</span></div>
    <div>{b.opening_date} · {b.total_debit} {b.currency} / {b.total_credit} {b.currency} · {language==="ar"?"سعر الصرف":"Rate"} {b.exchange_rate||"1"}</div>
    <div style={{overflowX:"auto"}}><table style={{width:"100%"}}><thead><tr><th>{t.account}</th><th>{t.debit}</th><th>{t.credit}</th></tr></thead><tbody>{b.lines.map((l,i)=><tr key={i}><td>{l.account_code} — {l.account_name}</td><td>{l.debit}</td><td>{l.credit}</td></tr>)}</tbody></table></div>
    <div style={{display:"flex",gap:8,flexWrap:"wrap"}}>
     {canWrite&&b.status==="draft"&&<button type="button" disabled={busy} onClick={()=>{setEditingBatchId(b.id);setForm({batch_number:b.batch_number,opening_date:b.opening_date,currency:b.currency,exchange_rate:b.exchange_rate||"1",lines:b.lines.map(x=>({account_id:x.account_id,description:x.description||"",debit:x.debit,credit:x.credit}))})}}>{t.edit}</button>}{canWrite&&b.status==="draft"&&<button type="button" disabled={busy} onClick={()=>run(()=>approveOpeningBalanceBatch(company.id,b.id))}>{t.approve}</button>}{canWrite&&["draft","approved"].includes(b.status)&&<div style={{display:"flex",gap:6,flexWrap:"wrap"}}><input minLength={5} maxLength={500} placeholder={t.voidReason} value={voidReason} onChange={e=>setVoidReason(e.target.value)}/><button type="button" disabled={busy||voidReason.trim().length<5} onClick={()=>run(()=>voidOpeningBalanceBatch(company.id,b.id,voidReason)).then(r=>r&&setVoidReason(""))}>{t.voidAction}</button></div>}
     {canWrite&&b.status==="approved"&&<><select value={periodFor(b.id)} onChange={e=>setPeriodChoice(v=>({...v,[b.id]:e.target.value}))}><option value="">{t.period}</option>{periods.map(p=><option key={p.id} value={p.id}>{p.name} ({p.start_date}—{p.end_date})</option>)}</select><button type="button" disabled={busy||!periodFor(b.id)} onClick={()=>run(()=>prepareOpeningBalanceJournal(company.id,b.id,periodFor(b.id)))}>{t.prepare}</button></>}
    </div>
   </div>)}
   {!batches.length&&<p>{t.none}</p>}
  </div>
 </section>
}
