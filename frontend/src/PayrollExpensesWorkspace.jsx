import React,{useCallback,useEffect,useState} from "react";
import {
 getHRProfiles,getPayrollCompensations,savePayrollCompensation,getPayrollRuns,
 createPayrollRun,approvePayrollRun,preparePayrollJournal,getExpenseClaims,
 createExpenseClaim,decideExpenseClaim,prepareExpenseClaimJournal,
 getLedgerAccounts,getLedgerPeriods,
} from "./services/api";

const labels={
 ar:{title:"الرواتب ومصروفات الموظفين",sub:"إعداد التعويضات، تشغيل الرواتب، ومراجعة مطالبات المصروفات وربطها بالأستاذ العام",comp:"تعويضات الموظفين",employee:"الموظف",salary:"الراتب الأساسي",allowances:"البدلات",deductions:"الاستقطاعات",effective:"ساري من",saveComp:"حفظ التعويض",runs:"مسيرات الرواتب",runNo:"رقم المسير",from:"من",to:"إلى",payDate:"تاريخ قيد الاستحقاق",createRun:"إنشاء مسير",approve:"اعتماد",prepare:"تحضير قيد مسودة",period:"الفترة المالية",gross:"الإجمالي قبل الاستقطاع",net:"صافي الرواتب",status:"الحالة",claims:"مطالبات المصروفات",claimNo:"رقم المطالبة",date:"التاريخ",category:"الفئة",description:"الوصف",vendor:"المورد",receipt:"مرجع الإيصال",amount:"المبلغ قبل الضريبة",tax:"الضريبة",currency:"العملة",submit:"إرسال المطالبة",expenseAccount:"حساب المصروف",reject:"رفض",approved:"معتمد",draft:"مسودة",pending_post:"بانتظار ترحيل القيد",posted:"مرحّل",submitted:"مقدم",rejected:"مرفوض",void:"ملغى",refresh:"تحديث",success:"تم الحفظ",error:"تعذر تنفيذ العملية",none:"لا توجد بيانات",accountingNote:"الرواتب تُسجل كاستحقاق (مصروف رواتب مقابل التزام رواتب واستقطاعات)، ولا تنفذ تحويلات بنكية. مطالبات المصروفات المعتمدة تُسجل كالتزام مستحق للموظف. الدفع الفعلي وتسوية الاستقطاعات يأتيان في مرحلة لاحقة.",limitNote:"تُحفظ لقطة التعويضات داخل كل مسير. يجب أن يعتمد شخص آخر المسير أو المطالبة. لا يتم حفظ أرقام الحسابات البنكية أو ملفات الإيصالات في هذه المرحلة.",choose:"اختر",save:"حفظ",total:"الإجمالي",periodMissing:"لا توجد فترة مالية مفتوحة تغطي تاريخ المعاملة."},
 en:{title:"Payroll & Employee Expenses",sub:"Configure compensation, prepare payroll runs, review expense claims and link them to the general ledger",comp:"Employee compensation",employee:"Employee",salary:"Base salary",allowances:"Allowances",deductions:"Deductions",effective:"Effective from",saveComp:"Save compensation",runs:"Payroll runs",runNo:"Run number",from:"From",to:"To",payDate:"Accrual posting date",createRun:"Create payroll run",approve:"Approve",prepare:"Prepare draft journal",period:"Fiscal period",gross:"Gross payroll",net:"Net payroll",status:"Status",claims:"Expense claims",claimNo:"Claim number",date:"Date",category:"Category",description:"Description",vendor:"Vendor",receipt:"Receipt reference",amount:"Amount before tax",tax:"Tax",currency:"Currency",submit:"Submit claim",expenseAccount:"Expense account",reject:"Reject",approved:"Approved",draft:"Draft",pending_post:"Awaiting journal posting",posted:"Posted",submitted:"Submitted",rejected:"Rejected",void:"Void",refresh:"Refresh",success:"Saved",error:"Could not complete operation",none:"No records",accountingNote:"Payroll is accrued (salary expense against payroll and deduction liabilities); it does not initiate bank transfers. Approved expense claims are recorded as employee reimbursement liabilities. Actual payment and deduction remittance are later-stage workflows.",limitNote:"Compensation is snapshotted into each payroll run. A different person must approve a run or claim. Bank account numbers and receipt files are not stored in this release.",choose:"Select",save:"Save",total:"Total",periodMissing:"No open fiscal period covers this transaction date."},
 fr:{title:"Paie et frais des employés",sub:"Configurer les rémunérations, préparer les paies, examiner les notes de frais et les lier au grand livre",comp:"Rémunérations",employee:"Employé",salary:"Salaire de base",allowances:"Indemnités",deductions:"Retenues",effective:"Date d'effet",saveComp:"Enregistrer",runs:"Cycles de paie",runNo:"Numéro du cycle",from:"Du",to:"Au",payDate:"Date de comptabilisation",createRun:"Créer le cycle",approve:"Approuver",prepare:"Préparer l'écriture brouillon",period:"Période comptable",gross:"Brut",net:"Net",status:"Statut",claims:"Notes de frais",claimNo:"Numéro de demande",date:"Date",category:"Catégorie",description:"Description",vendor:"Fournisseur",receipt:"Référence du reçu",amount:"Montant hors taxe",tax:"Taxe",currency:"Devise",submit:"Soumettre",expenseAccount:"Compte de charge",reject:"Refuser",approved:"Approuvé",draft:"Brouillon",pending_post:"En attente de comptabilisation",posted:"Comptabilisé",submitted:"Soumis",rejected:"Refusé",void:"Annulé",refresh:"Actualiser",success:"Enregistré",error:"Opération impossible",none:"Aucune donnée",accountingNote:"La paie est comptabilisée en charges à payer, sans virement bancaire. Les notes de frais approuvées créent une dette envers l'employé. Les paiements effectifs seront traités ultérieurement.",limitNote:"La rémunération est figée dans chaque cycle. Une autre personne doit approuver. Aucun numéro bancaire complet ni fichier de reçu n'est stocké.",choose:"Choisir",save:"Enregistrer",total:"Total",periodMissing:"Aucune période ouverte ne couvre cette date."}
};

export default function PayrollExpensesWorkspace({company,language="en",userRole="viewer"}){
 const t=labels[language]||labels.en;
 const canPayroll=["company_admin","hr_manager","accounts_manager"].includes(userRole);
 const canManage=["company_admin","hr_manager"].includes(userRole);
 const canPost=["company_admin","accounts_manager"].includes(userRole);
 const canApproveExpense=["company_admin","accounts_manager"].includes(userRole);
 const [profiles,setProfiles]=useState([]),[compensations,setCompensations]=useState([]),[runs,setRuns]=useState([]),[claims,setClaims]=useState([]),[accounts,setAccounts]=useState([]),[periods,setPeriods]=useState([]);
 const [busy,setBusy]=useState(false),[error,setError]=useState(""),[notice,setNotice]=useState("");
 const [comp,setComp]=useState({membership_id:"",currency:company?.currency||"AED",base_salary:"",allowances:"0",fixed_deductions:"0",effective_from:new Date().toISOString().slice(0,10)});
 const [run,setRun]=useState({run_number:"",period_start:new Date().toISOString().slice(0,10).slice(0,8)+"01",period_end:new Date().toISOString().slice(0,10),pay_date:new Date().toISOString().slice(0,10)});
 const [claim,setClaim]=useState({claim_number:"",expense_date:new Date().toISOString().slice(0,10),category:"Travel",description:"",vendor_name:"",receipt_reference:"",currency:company?.currency||"AED",amount:"",tax_amount:"0"});
 const [codes,setCodes]=useState({});
 const [periodChoice,setPeriodChoice]=useState({});
 const refresh=useCallback(async()=>{
  if(!company?.id)return;setBusy(true);setError("");
  const safe=async(fn)=>{try{return await fn()}catch(e){return null}};
  const [p,c,r,x,a,f,hr]=await Promise.all([
   canManage?safe(()=>getHRProfiles(company.id)):Promise.resolve(null),
   canPayroll?safe(()=>getPayrollCompensations(company.id)):Promise.resolve(null),
   canPayroll?safe(()=>getPayrollRuns(company.id)):Promise.resolve(null),
   safe(()=>getExpenseClaims(company.id)),
   canPost?safe(()=>getLedgerAccounts(company.id)):Promise.resolve(null),
   canPost?safe(()=>getLedgerPeriods(company.id)):Promise.resolve(null),
   Promise.resolve(null)
  ]);
  setProfiles(p||[]);setCompensations(c||[]);setRuns(r||[]);setClaims(x||[]);
  setAccounts((a||[]).filter(v=>v.account_type==="expense"&&v.is_active));
  setPeriods((f||[]).filter(v=>v.status==="open"));
  setBusy(false);
 },[company?.id,canManage,canPayroll,canPost]);
 useEffect(()=>{refresh()},[refresh]);
 const runAction=async fn=>{setBusy(true);setError("");setNotice("");try{const r=await fn();setNotice(r?.message||t.success);await refresh();return r}catch(e){setError(e.message||t.error);return null}finally{setBusy(false)}};
 const choosePeriod=(id)=>periodChoice[id]||periods.find(p=>p.status==="open")?.id||"";
 const employeeOptions=profiles.length?profiles:compensations.map(x=>({membership_id:x.membership_id,full_name:x.employee_name}));
 return <section className="nova-module-card" style={{display:"grid",gap:16}}>
  <header style={{display:"flex",justifyContent:"space-between",gap:12,alignItems:"center",flexWrap:"wrap"}}><div><h2>{t.title}</h2><p>{t.sub}</p></div><button type="button" onClick={refresh} disabled={busy}>{t.refresh}</button></header>
  <p className="nova-muted" style={{padding:12,borderRadius:10,background:"var(--surface-muted,rgba(120,120,120,.08))"}}>{t.accountingNote}<br/>{t.limitNote}</p>
  {error&&<p role="alert" style={{color:"var(--danger,#b42318)",background:"color-mix(in srgb,var(--danger,#b42318) 9%,var(--surface,white))",borderRadius:8,padding:"8px 10px"}}>{error}</p>}{notice&&<p role="status" style={{color:"var(--success,#16803c)",background:"color-mix(in srgb,var(--success,#16803c) 9%,var(--surface,white))",borderRadius:8,padding:"8px 10px"}}>{notice}</p>}
  {canManage&&<div className="nova-card" style={{padding:16,display:"grid",gap:10}}>
   <h3>{t.comp}</h3>
   <form onSubmit={e=>{e.preventDefault();runAction(()=>savePayrollCompensation(company.id,comp))}} style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(150px,1fr))",gap:8}}>
    <select required value={comp.membership_id} onChange={e=>setComp(v=>({...v,membership_id:e.target.value}))}><option value="">{t.employee}</option>{employeeOptions.map(x=><option key={x.membership_id} value={x.membership_id}>{x.full_name||x.email||x.membership_id}</option>)}</select>
    <input required maxLength={3} value={comp.currency} onChange={e=>setComp(v=>({...v,currency:e.target.value.toUpperCase()}))} placeholder={t.currency}/>
    <input required type="number" min="0" step="0.0001" value={comp.base_salary} onChange={e=>setComp(v=>({...v,base_salary:e.target.value}))} placeholder={t.salary}/>
    <input type="number" min="0" step="0.0001" value={comp.allowances} onChange={e=>setComp(v=>({...v,allowances:e.target.value}))} placeholder={t.allowances}/>
    <input type="number" min="0" step="0.0001" value={comp.fixed_deductions} onChange={e=>setComp(v=>({...v,fixed_deductions:e.target.value}))} placeholder={t.deductions}/>
    <label>{t.effective}<input type="date" required value={comp.effective_from} onChange={e=>setComp(v=>({...v,effective_from:e.target.value}))}/></label>
    <button type="submit" disabled={busy||!comp.membership_id}>{t.saveComp}</button>
   </form>
   <div style={{overflowX:"auto"}}><table style={{width:"100%"}}><thead><tr><th>{t.employee}</th><th>{t.salary}</th><th>{t.allowances}</th><th>{t.deductions}</th><th>{t.effective}</th></tr></thead><tbody>{compensations.map(x=><tr key={x.id}><td>{x.employee_name||x.membership_id}</td><td>{x.base_salary} {x.currency}</td><td>{x.allowances}</td><td>{x.fixed_deductions}</td><td>{x.effective_from}</td></tr>)}{!compensations.length&&<tr><td colSpan="5">{t.none}</td></tr>}</tbody></table></div>
  </div>}
  {canPayroll&&<div className="nova-card" style={{padding:16,display:"grid",gap:10}}>
   <h3>{t.runs}</h3>
   {canManage&&<form onSubmit={e=>{e.preventDefault();runAction(()=>createPayrollRun(company.id,run)).then(r=>{if(r)setRun(v=>({...v,run_number:""}))})}} style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(150px,1fr))",gap:8}}>
    <input required placeholder={t.runNo} value={run.run_number} onChange={e=>setRun(v=>({...v,run_number:e.target.value}))}/>
    <label>{t.from}<input required type="date" value={run.period_start} onChange={e=>setRun(v=>({...v,period_start:e.target.value}))}/></label>
    <label>{t.to}<input required type="date" value={run.period_end} onChange={e=>setRun(v=>({...v,period_end:e.target.value}))}/></label>
    <label>{t.payDate}<input required type="date" value={run.pay_date} onChange={e=>setRun(v=>({...v,pay_date:e.target.value}))}/></label>
    <button type="submit" disabled={busy}>{t.createRun}</button>
   </form>}
   {runs.map(x=><div key={x.id} style={{border:"1px solid var(--border,#ddd)",borderRadius:10,padding:12,display:"grid",gap:8}}>
    <div style={{display:"flex",justifyContent:"space-between",gap:8,flexWrap:"wrap"}}><strong>{x.run_number}</strong><span>{t[x.status]||x.status}</span></div>
    <div>{x.period_start} — {x.period_end} · {x.pay_date}</div>
    <div>{t.gross}: {x.gross_total} {x.currency} · {t.net}: {x.net_total} {x.currency}</div>
    <div style={{overflowX:"auto"}}><table style={{width:"100%"}}><thead><tr><th>{t.employee}</th><th>{t.salary}</th><th>{t.allowances}</th><th>{t.deductions}</th><th>{t.net}</th></tr></thead><tbody>{x.lines.map(l=><tr key={l.membership_id}><td>{l.employee_name}</td><td>{l.base_salary}</td><td>{l.allowances}</td><td>{l.deductions}</td><td>{l.net_amount}</td></tr>)}</tbody></table></div>
    <div style={{display:"flex",gap:8,flexWrap:"wrap"}}>
     {canManage&&x.status==="draft"&&<button type="button" disabled={busy} onClick={()=>runAction(()=>approvePayrollRun(company.id,x.id))}>{t.approve}</button>}
     {canPost&&x.status==="approved"&&<><select value={choosePeriod(x.id)} onChange={e=>setPeriodChoice(v=>({...v,[x.id]:e.target.value}))}><option value="">{t.period}</option>{periods.map(p=><option key={p.id} value={p.id}>{p.name} ({p.start_date}—{p.end_date})</option>)}</select><button type="button" disabled={busy||!choosePeriod(x.id)} onClick={()=>runAction(()=>preparePayrollJournal(company.id,x.id,choosePeriod(x.id)))}>{t.prepare}</button></>}
    </div>
   </div>)}
   {!runs.length&&<p>{t.none}</p>}
  </div>}
  <div className="nova-card" style={{padding:16,display:"grid",gap:10}}>
   <h3>{t.claims}</h3>
   <form onSubmit={e=>{e.preventDefault();runAction(()=>createExpenseClaim(company.id,claim)).then(r=>{if(r)setClaim(v=>({...v,claim_number:"",description:"",vendor_name:"",receipt_reference:"",amount:"",tax_amount:"0"}))})}} style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(150px,1fr))",gap:8}}>
    <input required placeholder={t.claimNo} value={claim.claim_number} onChange={e=>setClaim(v=>({...v,claim_number:e.target.value}))}/>
    <label>{t.date}<input required type="date" value={claim.expense_date} onChange={e=>setClaim(v=>({...v,expense_date:e.target.value}))}/></label>
    <input required placeholder={t.category} value={claim.category} onChange={e=>setClaim(v=>({...v,category:e.target.value}))}/>
    <input required placeholder={t.description} value={claim.description} onChange={e=>setClaim(v=>({...v,description:e.target.value}))}/>
    <input placeholder={t.vendor} value={claim.vendor_name} onChange={e=>setClaim(v=>({...v,vendor_name:e.target.value}))}/>
    <input placeholder={t.receipt} value={claim.receipt_reference} onChange={e=>setClaim(v=>({...v,receipt_reference:e.target.value}))}/>
    <input required maxLength={3} placeholder={t.currency} value={claim.currency} onChange={e=>setClaim(v=>({...v,currency:e.target.value.toUpperCase()}))}/>
    <input required type="number" min="0.0001" step="0.0001" placeholder={t.amount} value={claim.amount} onChange={e=>setClaim(v=>({...v,amount:e.target.value}))}/>
    <input type="number" min="0" step="0.0001" placeholder={t.tax} value={claim.tax_amount} onChange={e=>setClaim(v=>({...v,tax_amount:e.target.value}))}/>
    <button type="submit" disabled={busy}>{t.submit}</button>
   </form>
   {claims.map(x=><div key={x.id} style={{border:"1px solid var(--border,#ddd)",borderRadius:10,padding:12,display:"grid",gap:8}}>
    <div style={{display:"flex",justifyContent:"space-between",gap:8,flexWrap:"wrap"}}><strong>{x.claim_number} · {x.category}</strong><span>{t[x.status]||x.status}</span></div>
    <div>{x.expense_date} · {x.description}</div><div>{x.vendor_name||"—"} · {x.receipt_reference||"—"}</div>
    <div>{x.total_amount} {x.currency} ({t.amount}: {x.amount}, {t.tax}: {x.tax_amount})</div>
    {canApproveExpense&&x.status==="submitted"&&<div style={{display:"flex",gap:8,flexWrap:"wrap"}}><select value={codes[x.id]||""} onChange={e=>setCodes(v=>({...v,[x.id]:e.target.value}))}><option value="">{t.expenseAccount}</option>{accounts.map(a=><option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}</select><button type="button" disabled={busy||!codes[x.id]} onClick={()=>runAction(()=>decideExpenseClaim(company.id,x.id,{decision:"approve",expense_account_id:codes[x.id]}))}>{t.approve}</button><button type="button" disabled={busy} onClick={()=>runAction(()=>decideExpenseClaim(company.id,x.id,{decision:"reject"}))}>{t.reject}</button></div>}
    {canPost&&x.status==="approved"&&<div style={{display:"flex",gap:8,flexWrap:"wrap"}}><select value={choosePeriod(x.id)} onChange={e=>setPeriodChoice(v=>({...v,[x.id]:e.target.value}))}><option value="">{t.period}</option>{periods.map(p=><option key={p.id} value={p.id}>{p.name} ({p.start_date}—{p.end_date})</option>)}</select><button type="button" disabled={busy||!choosePeriod(x.id)} onClick={()=>runAction(()=>prepareExpenseClaimJournal(company.id,x.id,choosePeriod(x.id)))}>{t.prepare}</button></div>}
   </div>)}
   {!claims.length&&<p>{t.none}</p>}
  </div>
 </section>
}
