import { NOVA_COMMON_TRANSLATIONS, NOVA_MODULE_TITLES } from "./i18n/common.js";
import { useEffect, useMemo, useState } from "react";
import { FileSpreadsheet, RefreshCw, AlertCircle } from "lucide-react";
import { getRFQs, getSuppliers } from "./services/api";
import QuotationsWorkspace from "./QuotationsWorkspace";

export default function SupplierQuotationsDirectory({ company, language = "ar", readOnly = false }) {
  const rtl = ["ar", "fa", "ur", "ps", "he"].includes(language);
  const t = {
    ar: { title:"عروض أسعار الموردين", subtitle:"سجل مركزي لجميع عروض الموردين المرتبطة بطلبات الشراء وطلبات RFQ.", loading:"جارٍ تحميل طلبات عروض الأسعار...", refresh:"تحديث", choose:"اختر طلب عروض الأسعار", empty:"لا توجد طلبات RFQ صادرة بعد. أنشئ طلباً وأصدره أولاً من قسم طلبات عروض الأسعار.", noCompany:"اختر الشركة أولاً.", issued:"صادر", closed:"مغلق", status:"الحالة", instructions:"اختر طلب RFQ لعرض عروض الموردين وإدخال عروض جديدة وتشغيل المقارنة." },
    en: { title:"Supplier Quotations", subtitle:"Central register for supplier offers linked to purchase requests and RFQs.", loading:"Loading RFQs...", refresh:"Refresh", choose:"Select an RFQ", empty:"There are no issued RFQs yet. Create and issue an RFQ first.", noCompany:"Select a company first.", issued:"Issued", closed:"Closed", status:"Status", instructions:"Select an RFQ to view supplier offers, record new quotations and run the comparison." },
    fr: { title:"Offres des fournisseurs", subtitle:"Registre central des offres liées aux demandes d'achat et RFQ.", loading:"Chargement des RFQ...", refresh:"Actualiser", choose:"Sélectionner un RFQ", empty:"Aucun RFQ émis. Créez et émettez d'abord un RFQ.", noCompany:"Sélectionnez d'abord une entreprise.", issued:"Émis", closed:"Clôturé", status:"Statut", instructions:"Sélectionnez un RFQ pour consulter les offres, saisir les devis et lancer la comparaison." }
  }[language] || null;
  const labels = { ...(t || { title:"Supplier Quotations", subtitle:"Manage supplier offers", loading:"Loading...", refresh:"Refresh", choose:"Select an RFQ", empty:"No issued RFQs found.", noCompany:"Select a company first.", issued:"Issued", closed:"Closed", status:"Status", instructions:"Select an RFQ." }), ...(NOVA_COMMON_TRANSLATIONS[language] || {}) };
  const [rfqs,setRfqs]=useState([]);
  const [suppliers,setSuppliers]=useState([]);
  const [selectedId,setSelectedId]=useState("");
  const [loading,setLoading]=useState(false);
  const [error,setError]=useState("");
  async function load(){
    if(!company?.id) return;
    setLoading(true); setError("");
    try {
      const [r,s]=await Promise.all([getRFQs(company.id),getSuppliers(company.id)]);
      const eligible=(Array.isArray(r)?r:[]).filter(x=>["issued","closed"].includes(String(x.status||"").toLowerCase()));
      setRfqs(eligible); setSuppliers(Array.isArray(s)?s:[]);
      setSelectedId(current=>eligible.some(x=>String(x.id)===String(current))?current:(eligible[0]?.id||""));
    } catch(e){setError(e.message||labels.empty);}
    finally{setLoading(false);}
  }
  useEffect(()=>{load();},[company?.id]);
  const selected=useMemo(()=>rfqs.find(x=>String(x.id)===String(selectedId)),[rfqs,selectedId]);
  return <div className="nova-quotes-directory" dir={rtl?"rtl":"ltr"}>
    <header className="nova-company-heading" style={{marginBottom:18}}>
      <span className="nova-company-icon"><FileSpreadsheet size={22}/></span>
      <div><h2>{(NOVA_MODULE_TITLES[language]?.supplierQuotations || labels.title)}</h2><p>{labels.subtitle}</p></div>
      <button type="button" className="nova-rfq-btn" style={{marginInlineStart:"auto"}} onClick={load} disabled={loading}><RefreshCw size={14}/>{labels.refresh}</button>
    </header>
    {!company?.id && <p>{labels.noCompany}</p>}
    {loading && <p>{labels.loading}</p>}
    {error && <p role="alert" style={{color:"var(--danger,#c55)"}}><AlertCircle size={15}/> {error}</p>}
    {!loading && !error && rfqs.length===0 && <div className="nova-empty-state"><p>{labels.empty}</p></div>}
    {rfqs.length>0 && <>
      <div className="nova-rfq-card" style={{marginBottom:18}}>
        <label htmlFor="nova-quotation-rfq" style={{display:"block",fontWeight:700,marginBottom:8}}>{labels.choose}</label>
        <select id="nova-quotation-rfq" value={selectedId} onChange={e=>setSelectedId(e.target.value)} style={{width:"100%",minHeight:44}}>
          {rfqs.map(r=><option key={r.id} value={r.id}>{r.rfq_number || r.title || r.id} — {r.title || ""} ({String(r.status).toLowerCase()==="closed"?labels.closed:labels.issued})</option>)}
        </select>
        <p style={{margin:"10px 0 0",color:"var(--muted)"}}>{labels.instructions}</p>
      </div>
      {selected && <QuotationsWorkspace key={selected.id} company={company} rfq={selected} suppliers={suppliers} language={language} readOnly={readOnly}/>}
    </>}
  </div>;
}
