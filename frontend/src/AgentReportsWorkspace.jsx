import { NOVA_COMMON_TRANSLATIONS, NOVA_MODULE_TITLES } from "./i18n/common.js";
import { useCallback, useEffect, useMemo, useState } from "react";
import { RefreshCw, Search, ArrowLeft, FileText } from "lucide-react";
import { getAgentReports } from "./services/api";
import { formatAgentReport } from "./agentReportFormat";

const AGENTS = [
  ["procurement_manager", "Procurement Manager", "مدير المشتريات", "Responsable des achats"],
  ["quotation_analysis", "Quotation Analysis", "تحليل عروض الأسعار", "Analyse des devis"],
  ["negotiation", "Negotiation", "التفاوض", "Négociation"],
  ["purchase_orders", "Purchase Orders", "أوامر الشراء", "Bons de commande"],
  ["supplier_follow_up", "Supplier Follow-up", "متابعة الموردين", "Suivi fournisseurs"],
  ["inventory_demand_forecasting", "Inventory & Demand Forecasting", "المخزون وتوقع الطلب", "Stocks et prévisions"],
];

const TEXT = {
  ar: { title:"Agent Report", subtitle:"تقارير مستقلة ومنظمة لكل وكيل، مرتبطة بمراجع عمليات الشراء", choose:"اختر الوكيل لعرض تقاريره", back:"كل الوكلاء", refresh:"تحديث", loading:"جارٍ تحميل التقارير...", empty:"لا توجد تقارير مسجلة لهذا الوكيل بعد.", error:"تعذر تحميل التقارير.", date:"تاريخ التقرير", pr:"مرجع طلب الشراء", po:"مرجع أمر الشراء", rfq:"مرجع طلب عرض الأسعار", suppliers:"الموردون", noRef:"لا يوجد مرجع طلب شراء مرتبط بهذا التقرير في السجلات.", noSupplier:"غير محدد", report:"التقرير", search:"ابحث برقم PR أو PO أو اسم المورد...", count:"تقرير", details:"تفاصيل التقرير" },
  en: { title:"Agent Report", subtitle:"Separate, structured reports for each agent, linked to procurement references", choose:"Select an agent to view its reports", back:"All agents", refresh:"Refresh", loading:"Loading reports...", empty:"No reports recorded for this agent yet.", error:"Could not load reports.", date:"Report date", pr:"Purchase request reference", po:"Purchase order reference", rfq:"RFQ reference", suppliers:"Suppliers", noRef:"No purchase request reference is linked to this report in the records.", noSupplier:"Not specified", report:"Report", search:"Search PR, PO or supplier...", count:"reports", details:"Report details" },
  fr: { title:"Agent Report", subtitle:"Rapports distincts et structurés par agent, liés aux références achats", choose:"Sélectionnez un agent pour consulter ses rapports", back:"Tous les agents", refresh:"Actualiser", loading:"Chargement des rapports...", empty:"Aucun rapport enregistré pour cet agent.", error:"Impossible de charger les rapports.", date:"Date du rapport", pr:"Référence demande d'achat", po:"Référence bon de commande", rfq:"Référence RFQ", suppliers:"Fournisseurs", noRef:"Aucune demande d'achat liée à ce rapport dans les enregistrements.", noSupplier:"Non précisé", report:"Rapport", search:"Rechercher PR, PO ou fournisseur...", count:"rapports", details:"Détails du rapport" }
};

function dateLabel(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString();
}

export default function AgentReportsWorkspace({ company, language = "ar" }) {
  const t = { ...TEXT.en, ...(NOVA_COMMON_TRANSLATIONS[language] || {}), ...(TEXT[language] || {}) };
  const rtl = ["ar", "fa", "ur", "ps", "he"].includes(language);
  const [selectedAgent, setSelectedAgent] = useState("");
  const [reports, setReports] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");

  const load = useCallback(async () => {
    if (!company?.id || !selectedAgent) return;
    setLoading(true);
    setError("");
    try {
      const result = await getAgentReports(company.id, 500, selectedAgent);
      setReports(Array.isArray(result) ? result : []);
    } catch (e) {
      setError(e.message || t.error);
    } finally {
      setLoading(false);
    }
  }, [company?.id, selectedAgent, t.error]);

  useEffect(() => { load(); }, [load]);

  const visibleReports = useMemo(() => {
    const q = search.trim().toLocaleLowerCase();
    if (!q) return reports;
    return reports.filter((event) => {
      const refs = event.references || {};
      const values = [
        refs.purchase_request_number, ...(refs.purchase_order_numbers || []),
        refs.rfq_number, ...(refs.suppliers || []), event.request_id,
        event.event_type, event.payload?.supplier_name
      ];
      return values.some((value) => String(value || "").toLocaleLowerCase().includes(q));
    });
  }, [reports, search]);

  const selected = AGENTS.find(([key]) => key === selectedAgent);
  const agentName = selected ? (selected[language === "ar" ? 2 : language === "fr" ? 3 : 1]) : "";

  return (
    <div className="nova-agent-reports" dir={rtl ? "rtl" : "ltr"}>
      <style>{`
        .nova-agent-reports{color:var(--text-primary,var(--text,inherit));font-size:12px}
        .nar-head{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:16px}
        .nar-head h2{font-size:18px;margin:0 0 5px;font-weight:700;line-height:1.35;letter-spacing:-.2px}
        .nar-head p{margin:0;color:var(--muted,#888);font-size:12px;line-height:1.6}
        .nar-lines{font-size:12px;line-height:1.75}
        .nar-lines li{margin:4px 0}
        .nar-ref small{font-size:10px}
        .nar-ref strong,.nar-supplier{font-size:11px}
        .nar-card h3{font-size:12px;font-weight:650}
        .nar-btn{border:1px solid var(--border,rgba(130,130,150,.25));background:var(--surface,transparent);color:inherit;border-radius:8px;padding:8px 11px;display:inline-flex;align-items:center;gap:7px;cursor:pointer}
        .nar-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px}
        .nar-agent{display:flex;align-items:center;gap:12px;text-align:start;padding:14px;border:1px solid var(--border,rgba(130,130,150,.2));border-radius:10px;background:var(--surface,transparent);color:inherit;cursor:pointer;min-height:72px}
        .nar-agent:hover,.nar-agent.active{border-color:var(--accent,#7865dc);background:var(--accent-soft,rgba(103,82,213,.08))}
        .nar-icon{width:34px;height:34px;border-radius:9px;display:grid;place-items:center;background:var(--surface-2,rgba(130,130,150,.1));flex-shrink:0}
        .nar-agent strong{display:block;font-size:12px}.nar-agent small{display:block;color:var(--muted,#888);margin-top:4px}
        .nar-toolbar{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:14px 0}
        .nar-search{flex:1;min-width:190px;display:flex;align-items:center;gap:8px;padding:9px 11px;border:1px solid var(--border,rgba(130,130,150,.2));border-radius:8px;background:var(--surface,transparent)}
        .nar-search input{border:0;outline:0;background:transparent;color:inherit;width:100%;font:inherit}
        .nar-card{border:1px solid var(--border,rgba(130,130,150,.2));border-radius:11px;background:var(--surface,transparent);padding:14px;margin:10px 0}
        .nar-card-head{display:flex;justify-content:space-between;gap:12px;align-items:flex-start;flex-wrap:wrap}
        .nar-card h3{font-size:13px;margin:0 0 5px}.nar-date{color:var(--muted,#888);font-size:10px}
        .nar-refs{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:8px;margin:12px 0}
        .nar-ref{background:var(--surface-2,rgba(130,130,150,.07));border-radius:8px;padding:9px;min-width:0}
        .nar-ref small{display:block;color:var(--muted,#888);font-size:10px;margin-bottom:5px}
        .nar-ref strong{font-size:12px;overflow-wrap:anywhere}
        .nar-suppliers{display:flex;gap:6px;flex-wrap:wrap}.nar-supplier{padding:4px 8px;border-radius:6px;background:var(--surface-2,rgba(130,130,150,.08))}
        .nar-lines{padding-inline-start:20px;line-height:1.8;margin:8px 0}.nar-lines li{margin:3px 0}
        .nar-quote-table{width:100%;margin:12px 0;border:1px solid var(--border,rgba(130,130,150,.2));border-radius:8px;overflow:hidden}.nar-quote-row{display:grid;grid-template-columns:42px minmax(120px,1.3fr) minmax(95px,1fr) minmax(80px,.8fr) minmax(110px,1fr);gap:9px;align-items:center;padding:9px 10px;border-bottom:1px solid var(--border,rgba(130,130,150,.14));min-width:0}.nar-quote-row:last-child{border-bottom:0}.nar-quote-row>*{min-width:0;overflow-wrap:anywhere}.nar-quote-row small{display:block;color:var(--muted,#888);font-size:10px;margin-top:3px}.nar-quote-header{font-weight:700;background:var(--surface-2,rgba(130,130,150,.07));font-size:10px;color:var(--muted,#888)}
        .nar-empty,.nar-error{padding:18px;border:1px dashed var(--border,rgba(130,130,150,.25));border-radius:9px;color:var(--muted,#888);text-align:center}
        .nar-error{color:var(--danger,#c44);border-style:solid}
        @media(max-width:700px){.nar-quote-table{overflow-x:auto}.nar-quote-row{min-width:520px}}@media(max-width:600px){.nar-grid{grid-template-columns:1fr}.nar-card{padding:11px}}
      `}</style>
      <div className="nar-head">
        <div><h2 className="nar-section-title"><FileText size={18} style={{display:"inline",verticalAlign:"middle",marginInlineEnd:7}}/>{(NOVA_MODULE_TITLES[language]?.agentReports || t.title)}</h2><p className="nar-section-description">{t.subtitle}</p></div>
        {selectedAgent && <button className="nar-btn" onClick={load} disabled={loading}><RefreshCw size={14}/>{t.refresh}</button>}
      </div>

      {!selectedAgent ? (
        <>
          <p style={{color:"var(--muted,#888)",marginBottom:12}}>{t.choose}</p>
          <div className="nar-grid">
            {AGENTS.map(([key, en, ar, fr]) => (
              <button className="nar-agent" key={key} onClick={() => {setSelectedAgent(key);setSearch("");}}>
                <span className="nar-icon"><FileText size={17}/></span>
                <span><strong>{language === "ar" ? ar : language === "fr" ? fr : en}</strong><small>{en}</small></span>
              </button>
            ))}
          </div>
        </>
      ) : (
        <>
          <div className="nar-toolbar">
            <button className="nar-btn" onClick={() => {setSelectedAgent("");setReports([]);setSearch("");}}><ArrowLeft size={14}/>{t.back}</button>
            <strong>{agentName}</strong>
            <span style={{color:"var(--muted,#888)"}}>{visibleReports.length} {t.count}</span>
            <div className="nar-search"><Search size={14}/><input value={search} onChange={e=>setSearch(e.target.value)} placeholder={t.search}/></div>
          </div>
          {error && <div className="nar-error">{error}</div>}
          {loading ? <div className="nar-empty">{t.loading}</div> : !visibleReports.length ? <div className="nar-empty">{t.empty}</div> : visibleReports.map((event) => {
            const refs = event.references || {};
            const formatted = formatAgentReport(event, language);
            const title = String(event.event_type || t.report).replaceAll("_", " ");
            return (
              <article className="nar-card" key={event.id}>
                <div className="nar-card-head">
                  <div><h3>{title}</h3><div className="nar-date">{t.date}: {dateLabel(event.created_at)}</div></div>
                  <span className="nar-date">{t.details}</span>
                </div>
                <div className="nar-refs">
                  <div className="nar-ref"><small>{t.pr}</small><strong>{refs.purchase_request_number || "—"}</strong></div>
                  <div className="nar-ref"><small>{t.po}</small><strong>{(refs.purchase_order_numbers || []).join(", ") || "—"}</strong></div>
                  <div className="nar-ref"><small>{t.rfq}</small><strong>{refs.rfq_number || "—"}</strong></div>
                </div>
                <div className="nar-ref"><small>{t.suppliers}</small>
                  {refs.suppliers?.length ? <div className="nar-suppliers">{refs.suppliers.map((name,index)=><span className="nar-supplier" key={index}>{name}</span>)}</div> : <strong>{event.payload?.supplier_name || t.noSupplier}</strong>}
                </div>
                {refs.reference_missing && <div className="nar-date" style={{marginTop:8}}>{t.noRef}</div>}
                <ul className="nar-lines">{formatted.lines.map((line,index)=><li key={index}>{line}</li>)}</ul>
                {formatted.quotations.length > 0 && <div className="nar-quote-table" role="table" aria-label={formatted.labels.result}>
                  <div className="nar-quote-row nar-quote-header" role="row"><span>{formatted.labels.rank}</span><span>{formatted.labels.supplier}</span><span>{formatted.labels.total}</span><span>{formatted.labels.delivery}</span><span>{formatted.labels.payment}</span></div>
                  {formatted.quotations.map(q=><div className="nar-quote-row" role="row" key={q.rank}><span>{q.rank}</span><strong>{q.supplier}<small>{q.reference}</small></strong><span>{q.total || "—"}</span><span>{q.delivery || "—"}</span><span>{q.payment}</span></div>)}
                </div>}
                <div className="nar-date">{formatted.disclaimer}</div>
              </article>
            );
          })}
        </>
      )}
    </div>
  );
}
