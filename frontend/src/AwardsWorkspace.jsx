import { useCallback, useEffect, useMemo, useState } from "react";
import { Award, RefreshCw } from "lucide-react";
import { getRFQs, getSuppliers } from "./services/api";
import AwardWorkspace from "./AwardWorkspace";

const COPY = {
  ar: { title: "قرارات الترسية", subtitle: "اختيار العرض الفائز ومراجعة واعتماد قرار الترسية لكل طلب عروض أسعار.", choose: "اختر طلب عروض الأسعار", loading: "جارٍ تحميل الطلبات...", empty: "لا توجد طلبات عروض أسعار لهذه الشركة.", refresh: "تحديث", select: "اختر طلباً لعرض قرارات الترسية.", error: "تعذر تحميل بيانات الترسية." },
  fr: { title: "Décisions d’attribution", subtitle: "Sélection et approbation des offres pour chaque demande de devis.", choose: "Sélectionner une demande de devis", loading: "Chargement des demandes...", empty: "Aucune demande de devis pour cette entreprise.", refresh: "Actualiser", select: "Sélectionnez une demande pour afficher les décisions.", error: "Impossible de charger les données." },
  en: { title: "Award Decisions", subtitle: "Select the winning quotation and review or approve the award for each RFQ.", choose: "Select an RFQ", loading: "Loading RFQs...", empty: "No RFQs are available for this company.", refresh: "Refresh", select: "Select an RFQ to view its award decisions.", error: "Could not load award data." },
};

export default function AwardsWorkspace({ company, language = "ar", readOnly = false }) {
  const t = COPY[language] || COPY.en;
  const rtl = language === "ar";
  const [rfqs, setRfqs] = useState([]);
  const [suppliers, setSuppliers] = useState([]);
  const [selectedId, setSelectedId] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    if (!company?.id) return;
    setLoading(true); setError("");
    try {
      const [rfqResult, supplierResult] = await Promise.all([getRFQs(company.id), getSuppliers(company.id)]);
      const rows = Array.isArray(rfqResult) ? rfqResult : Array.isArray(rfqResult?.items) ? rfqResult.items : [];
      setRfqs(rows);
      setSuppliers(Array.isArray(supplierResult) ? supplierResult : []);
      setSelectedId(current => rows.some(row => row.id === current) ? current : (rows[0]?.id || ""));
    } catch (e) { setError(e.message || t.error); }
    finally { setLoading(false); }
  }, [company?.id, t.error]);
  useEffect(() => { load(); }, [load]);
  const selected = useMemo(() => rfqs.find(row => row.id === selectedId) || null, [rfqs, selectedId]);
  const rfqLabel = row => [row.rfq_number || row.request_number || row.number || row.id, row.title || row.subject, row.status].filter(Boolean).join(" · ");
  return <section className="nova-awards-workspace" dir={rtl ? "rtl" : "ltr"} style={{display:"grid",gap:12,minWidth:0}}>
    <header style={{display:"flex",justifyContent:"space-between",alignItems:"center",gap:12,flexWrap:"wrap"}}>
      <div><h2 style={{margin:"0 0 4px",fontSize:18}}><Award size={17} style={{verticalAlign:"middle",marginInlineEnd:7}}/>{t.title}</h2><p style={{margin:0,opacity:.75,fontSize:12}}>{t.subtitle}</p></div>
      <button type="button" onClick={load} disabled={loading}><RefreshCw size={14}/>{t.refresh}</button>
    </header>
    {error && <div role="alert" style={{color:"var(--danger,#b42318)"}}>{error}</div>}
    <label style={{display:"grid",gap:6,maxWidth:560,fontSize:12}}>{t.choose}
      <select value={selectedId} onChange={e=>setSelectedId(e.target.value)} disabled={loading || !rfqs.length}>
        <option value="">{loading ? t.loading : t.empty}</option>
        {rfqs.map(row=><option key={row.id} value={row.id}>{rfqLabel(row)}</option>)}
      </select>
    </label>
    {selected ? <AwardWorkspace company={company} rfq={selected} suppliers={suppliers} language={language} readOnly={readOnly}/> : <p style={{padding:14,border:"1px dashed var(--border,rgba(130,130,150,.25))",borderRadius:8,fontSize:12,opacity:.75}}>{rfqs.length ? t.select : t.empty}</p>}
  </section>;
}
