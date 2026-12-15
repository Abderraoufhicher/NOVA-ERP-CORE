import React,{useCallback,useEffect,useState} from "react";
import { getLedgerPeriods,prepareYearEndClose,finalizeYearEnd,getTaxSummary } from "./services/api";

const copy={
 ar:{opening:"الأرصدة الافتتاحية للحسابات",openingHelp:"أدخل ميزان الحسابات الافتتاحي في قيد واحد متوازن. أرصدة المخزون تُدخل من وحدة المخزون حتى تبقى الكميات والتكلفة متطابقة.",date:"تاريخ الافتتاح",batchNo:"رقم الدفعة",approve:"اعتماد الدفعة",prepareOpening:"تحضير قيد الأستاذ",draft:"مسودة",approved:"معتمد",pending_post:"بانتظار ترحيل القيد",posted:"مرحّل",period:"الفترة المالية",description:"البيان",account:"الحساب",debit:"مدين",credit:"دائن",add:"إضافة سطر",remove:"حذف",save:"إنشاء قيد افتتاحي كمسودة",year:"إقفال السنة المالية",from:"بداية السنة",to:"نهاية السنة",prepare:"تحضير قيد إقفال السنة",finalize:"إقفال الفترات بعد ترحيل قيد الإقفال",tax:"ملخص الحسابات الضريبية",run:"عرض الملخص",output:"ضريبة المخرجات المستحقة",input:"ضريبة المدخلات القابلة للاسترداد",net:"صافي المركز الضريبي",warning:"تقرير إداري من حسابات الأستاذ المرحّلة فقط، وليس إقراراً ضريبياً قانونياً.",success:"تم تنفيذ الطلب. راجع القيد في دفتر الأستاذ قبل الترحيل.",error:"تعذر تنفيذ العملية",none:"لا توجد بيانات",balance:"يجب أن يتساوى إجمالي المدين والدائن."},
 en:{opening:"Account opening balances",openingHelp:"Enter the opening trial balance as one balanced journal. Enter inventory opening quantities and values in Inventory so stock and valuation remain synchronized.",date:"Opening date",batchNo:"Batch number",approve:"Approve batch",prepareOpening:"Prepare GL journal",draft:"Draft",approved:"Approved",pending_post:"Awaiting journal posting",posted:"Posted",period:"Fiscal period",description:"Description",account:"Account",debit:"Debit",credit:"Credit",add:"Add line",remove:"Remove",save:"Create opening journal draft",year:"Fiscal year close",from:"Year start",to:"Year end",prepare:"Prepare year-end closing journal",finalize:"Close periods after posting the closing journal",tax:"Tax-control account summary",run:"Run summary",output:"Output tax payable",input:"Recoverable input tax",net:"Net tax position",warning:"Management report from posted general-ledger tax-control accounts only; not a statutory tax return.",success:"Request completed. Review the journal in General Ledger before posting.",error:"Could not complete the operation",none:"No data",balance:"Total debits and credits must balance."},
 fr:{opening:"Soldes d'ouverture des comptes",openingHelp:"Saisissez la balance d'ouverture dans une seule écriture équilibrée. Les stocks d'ouverture doivent être saisis dans le module Stock afin de synchroniser quantités et valorisation.",date:"Date d'ouverture",batchNo:"Numéro du lot",approve:"Approuver le lot",prepareOpening:"Préparer l’écriture",draft:"Brouillon",approved:"Approuvé",pending_post:"En attente de comptabilisation",posted:"Comptabilisé",period:"Période fiscale",description:"Libellé",account:"Compte",debit:"Débit",credit:"Crédit",add:"Ajouter une ligne",remove:"Supprimer",save:"Créer le brouillon d'ouverture",year:"Clôture de l'exercice",from:"Début de l'exercice",to:"Fin de l'exercice",prepare:"Préparer l'écriture de clôture",finalize:"Clôturer les périodes après comptabilisation",tax:"Synthèse des comptes fiscaux",run:"Afficher la synthèse",output:"Taxe collectée à payer",input:"Taxe déductible",net:"Position fiscale nette",warning:"Rapport de gestion basé uniquement sur les comptes fiscaux du grand livre comptabilisés ; ce n'est pas une déclaration légale.",success:"Demande exécutée. Vérifiez l'écriture dans le grand livre avant comptabilisation.",error:"Opération impossible",none:"Aucune donnée",balance:"Le total débit doit être égal au total crédit."}
};
const today=()=>new Date().toISOString().slice(0,10);
const blank=()=>({account_id:"",description:"",debit:"",credit:"0"});

export default function FinanceControlsWorkspace({company,language="en",userRole="viewer"}){
 const t=copy[language]||copy.en;
 const canWrite=["company_admin","accounts_manager"].includes(userRole);
 const [periods,setPeriods]=useState([]);
 const [yearStart,setYearStart]=useState(today().slice(0,4)+"-01-01"),[yearEnd,setYearEnd]=useState(today()),[yearPeriod,setYearPeriod]=useState("");
 const [taxFrom,setTaxFrom]=useState(today().slice(0,4)+"-01-01"),[taxTo,setTaxTo]=useState(today()),[tax,setTax]=useState(null);
 const [busy,setBusy]=useState(false),[error,setError]=useState(""),[notice,setNotice]=useState("");
 const load=useCallback(async()=>{
  if(!company?.id)return;
  try{
   const p=await getLedgerPeriods(company.id);
   setPeriods(Array.isArray(p)?p:[]);
   setYearPeriod(v=>v||(p||[]).find(x=>x.status==="open"&&x.start_date<=today()&&x.end_date>=today())?.id||(p||[]).find(x=>x.status==="open")?.id||"");
  }catch(e){setError(e.message||t.error)}
 },[company?.id,t.error]);
 useEffect(()=>{load()},[load]);
 const action=async fn=>{setBusy(true);setError("");setNotice("");try{const result=await fn();setNotice(result?.message||t.success);await load();return result}catch(e){setError(e.message||t.error);return null}finally{setBusy(false)}};
 const prepare=e=>{e.preventDefault();action(()=>prepareYearEndClose(company.id,{start_date:yearStart,end_date:yearEnd,period_id:yearPeriod}));};
 const finalize=()=>action(()=>finalizeYearEnd(company.id,{start_date:yearStart,end_date:yearEnd,period_id:yearPeriod}));
 const runTax=e=>{e.preventDefault();action(async()=>{const result=await getTaxSummary(company.id,taxFrom,taxTo);setTax(result);return result;});};
 return <section className="nova-gl-card" style={{display:"grid",gap:14}}>
  <div><h3>{t.year}</h3></div>
  {canWrite&&<div style={{display:"grid",gap:8}}>
   <div className="nova-gl-grid">
    <label>{t.from}<input type="date" value={yearStart} onChange={e=>setYearStart(e.target.value)}/></label>
    <label>{t.to}<input type="date" value={yearEnd} onChange={e=>setYearEnd(e.target.value)}/></label>
    <label>{t.period}<select value={yearPeriod} onChange={e=>setYearPeriod(e.target.value)}><option value="">—</option>{periods.filter(x=>x.status==="open").map(x=><option key={x.id} value={x.id}>{x.name} · {x.start_date} — {x.end_date}</option>)}</select></label>
   </div>
   <div className="nova-gl-actions"><button className="primary" type="button" disabled={busy||!yearPeriod||yearEnd<yearStart} onClick={prepare}>{t.prepare}</button><button type="button" disabled={busy||!yearPeriod||yearEnd<yearStart} onClick={finalize}>{t.finalize}</button></div>
   <p className="nova-gl-tag">{language==="ar"?"التحضير ينشئ قيداً مسودة. رحّله من دفتر الأستاذ قبل تنفيذ الإقفال النهائي.":language==="fr"?"La préparation crée un brouillon. Comptabilisez-le dans le grand livre avant la clôture finale.":"Preparation creates a draft. Post it in General Ledger before finalizing the year."}</p>
  </div>}
  <div className="nova-gl-divider"/>
  <div><h3>{t.tax}</h3><p>{t.warning}</p></div>
  <form onSubmit={runTax} className="nova-gl-grid">
   <label>{t.from}<input type="date" value={taxFrom} onChange={e=>setTaxFrom(e.target.value)}/></label>
   <label>{t.to}<input type="date" value={taxTo} onChange={e=>setTaxTo(e.target.value)}/></label>
   <button type="submit" disabled={busy||taxTo<taxFrom}>{t.run}</button>
  </form>
  {tax&&<div className="nova-gl-kpis"><div className="nova-gl-kpi"><span>{t.output}</span><strong>{tax.output_tax_payable} {tax.base_currency}</strong></div><div className="nova-gl-kpi"><span>{t.input}</span><strong>{tax.input_tax_recoverable} {tax.base_currency}</strong></div><div className="nova-gl-kpi"><span>{t.net}</span><strong>{tax.net_tax_position} {tax.base_currency}</strong></div></div>}
 </section>;
}
