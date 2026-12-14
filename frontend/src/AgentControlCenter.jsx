import { NOVA_COMMON_TRANSLATIONS, NOVA_MODULE_TITLES } from "./i18n/common.js";
import { useCallback, useEffect, useState } from "react";
import { Activity, Bot, BrainCircuit, RefreshCw, Save, FileText, ShieldCheck, AlertTriangle } from "lucide-react";
import { getAgentControl, updateAgentInstructions, submitAgentTask, executeAgentCommand } from "./services/api";
import { formatAgentReport } from "./agentReportFormat";

const labels = {
  ar: {
    title: "مركز التحكم بالوكلاء", subtitle: "متابعة الوكلاء الستة وتقاريرهم وتوجيهاتهم التشغيلية",
    refresh: "تحديث", agents: "فريق المشتريات", reports: "التقارير والنشاط الأخير",
    instructions: "التعليمات التشغيلية", save: "حفظ التعليمات", saved: "تم الحفظ على المنصة",
    notReported: "لا يوجد تنفيذ مسجل بعد", notConfigured: "غير مربوط",
    configured: "سير عمل NOVA الأصلي", warning: "توضيح مهم",
    warningText: "هذه الأدوار الستة تعمل على قدرات المشتريات الحالية في NOVA. يمكن للمدير تقسيم الطلب إلى مراحل وتوزيعها على الاختصاصيين. كل مرحلة تسجل في تقارير الشركة؛ وتبقى الرسائل للموردين وأوامر الشراء خاضعة لموافقتك.",
    sync: "تُدار المهام عبر وحدات المشتريات الحالية", noReports: "لا توجد تقارير مسجلة بعد",
    report: "التقرير", agent: "الوكيل", time: "الوقت", status: "الحالة",
    noAccess: "تحتاج صلاحية مدير الشركة أو مدير المشتريات لتعديل التعليمات.",
    error: "تعذر تحميل مركز التحكم.", saveError: "تعذر حفظ التعليمات.",
    testAgents: "اختبار وظائف الوكلاء", testing: "جارٍ الاختبار...",
    testSuccess: "نجح اختبار وظائف الاختصاصيين الخمسة وحُفظت التقارير في NOVA.",
    testPartial: "اكتمل الاختبار جزئياً؛ بعض النتائج لم تُحفظ. راجع التقارير.",
    testHint: "يستخدم الاختبار بيانات اصطناعية فقط؛ لا يرسل رسائل ولا ينشئ أوامر شراء فعلية."
  },
  fr: {
    title: "Centre de contrôle des agents", subtitle: "Suivi des six agents, rapports et consignes opérationnelles",
    refresh: "Actualiser", agents: "Équipe achats", reports: "Rapports et activité récente",
    instructions: "Consignes opérationnelles", save: "Enregistrer", saved: "Enregistré sur la plateforme",
    notReported: "Aucune exécution enregistrée", notConfigured: "Non connecté",
    configured: "Flux de travail natifs NOVA", warning: "Précision importante",
    warningText: "Les six rôles utilisent les capacités achats existantes de NOVA. Le responsable peut découper une demande en étapes et les répartir entre spécialistes. Chaque étape est enregistrée dans les rapports de l’entreprise ; les messages fournisseurs et les bons de commande restent soumis à votre approbation.",
    sync: "Les tâches passent par les flux achats existants", noReports: "Aucun rapport enregistré",
    report: "Rapport", agent: "Agent", time: "Date", status: "État",
    noAccess: "Le rôle administrateur ou responsable achats est requis pour modifier les consignes.",
    error: "Impossible de charger le centre.", saveError: "Impossible d'enregistrer.",
    testAgents: "Tester les agents", testing: "Test en cours...",
    testSuccess: "Les cinq spécialistes ont réussi le test et les rapports ont été enregistrés dans NOVA.",
    testPartial: "Test partiellement terminé ; certains résultats n'ont pas été enregistrés.",
    testHint: "Le test utilise uniquement des données fictives ; aucun message n'est envoyé et aucun bon de commande réel n'est créé."
  },
  en: {
    title: "Agent Control Center", subtitle: "Monitor the six agents, reports and operating instructions",
    refresh: "Refresh", agents: "Procurement team", reports: "Reports and recent activity",
    instructions: "Operating instructions", save: "Save instructions", saved: "Saved in NOVA",
    notReported: "No execution recorded yet", notConfigured: "Not connected",
    configured: "Native NOVA workflows", warning: "Important clarification",
    warningText: "The six roles use NOVA’s existing procurement capabilities. The manager can split a request into stages and assign them to specialists. Each stage is recorded in company reports; supplier messages and purchase orders remain subject to your approval.",
    sync: "Tasks are handled by the existing procurement workflows", noReports: "No reports recorded yet",
    report: "Report", agent: "Agent", time: "Time", status: "Status",
    noAccess: "Company Admin or Procurement Manager permission is required to edit instructions.",
    error: "Could not load the control center.", saveError: "Could not save instructions.",
    testAgents: "Test agent functions", testing: "Testing...",
    testSuccess: "All five specialist functions passed and their reports were saved in NOVA.",
    testPartial: "The test completed partially; some results were not persisted. Check the reports.",
    testHint: "This test uses synthetic data only; it sends no messages and creates no real purchase orders."
  }
};

function formatDate(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString();
}

function readableAgentDetail(value, language, fallback) {
  if (value === undefined || value === null || value === "") return fallback;
  let report = value;
  if (typeof value === "string") {
    try { report = JSON.parse(value); }
    catch { return value.length > 220 ? value.slice(0, 217) + "…" : value; }
  }
  if (report && typeof report === "object") {
    return formatAgentReport(report, language).lines.join(" · ");
  }
  return String(report);
}

export default function AgentControlCenter({ company, language = "ar", onNavigate, readOnly = false }) {
  const t = { ...labels.en, ...(NOVA_COMMON_TRANSLATIONS[language] || {}), ...(labels[language] || {}) };
  const rtl = ["ar", "fa", "ur", "ps", "he"].includes(language);
  const [control, setControl] = useState(null);
  const [drafts, setDrafts] = useState({});
  const [loading, setLoading] = useState(true);
  const [savingKey, setSavingKey] = useState("");
  const [testing, setTesting] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [command, setCommand] = useState("");
  const [commandAgent, setCommandAgent] = useState("procurement_manager");
  const [commandBusy, setCommandBusy] = useState(false);
  const [commandResult, setCommandResult] = useState(null);
  const canManage = !readOnly && Boolean(control?.can_manage);

  const load = useCallback(async () => {
    if (!company?.id) return;
    setLoading(true); setError("");
    try {
      const snapshot = await getAgentControl(company.id);
      setControl(snapshot);
      setDrafts(Object.fromEntries((snapshot.agents || []).map(a => [a.agent_key, a.instructions || ""])));
    } catch (e) {
      setError(e.message || t.error);
    } finally {
      setLoading(false);
    }
  }, [company?.id, t.error]);

  useEffect(() => { load(); }, [load]);

  async function testAgentTeam() {
    if (readOnly) return;
    if (!company?.id || testing) return;
    setTesting(true); setError(""); setNotice("");
    const testId = "NOVA-AGENT-CHECK-" + Date.now();
    const checks = [
      ["quotes", "quotation_analysis", {
        request_id: testId + "-QUOTES", quantity: 10,
        quotations: [
          { supplier_name: "NOVA Test Supplier A", unit_price: 100, currency: "AED", delivery_days: 20, payment_terms: "30 days", quotation_reference: "TEST-Q-001" },
          { supplier_name: "NOVA Test Supplier B", unit_price: 105, currency: "AED", delivery_days: 15, payment_terms: "30 days", quotation_reference: "TEST-Q-002" }
        ]
      }],
      ["negotiation", "negotiation", {
        request_id: testId + "-NEGOTIATION", supplier_name: "NOVA Test Supplier",
        current_unit_price: 100, target_unit_price: 95, currency: "AED",
        quantity: 10, delivery_days: 20, payment_terms: "30 days",
        objectives: ["Connectivity test only"], constraints: ["No supplier contact"]
      }],
      ["po", "purchase_orders", {
        request_id: testId + "-PO", supplier_name: "NOVA Test Supplier",
        supplier_address: "Synthetic test data", quotation_reference: "TEST-Q-001",
        material: "Structural steel", specification: "S355", quantity: 1,
        unit: "MT", unit_price: 100, currency: "AED",
        delivery_location: "Synthetic test location", required_delivery_date: "",
        payment_terms: "30 days", incoterm: "DAP",
        notes: "Internal connectivity test only. Do not send or release."
      }],
      ["followup", "supplier_follow_up", {
        request_id: testId + "-FOLLOWUP", po_reference: "TEST-PO-001",
        supplier_name: "NOVA Test Supplier", update_status: "confirmed",
        promised_delivery_date: "", actual_delivery_date: "",
        tracking_reference: "", notes: "Synthetic connectivity test only; no supplier contact."
      }],
      ["inventory", "inventory_demand_forecasting", {
        request_id: testId + "-INVENTORY", item_code: "TEST-ST-001",
        material: "Structural steel", location: "TEST-WH",
        on_hand: 5, minimum_stock: 10, reorder_quantity: 8, unit: "MT"
      }],
      ["forecast", "inventory_demand_forecasting", {
        request_id: testId + "-FORECAST", material: "Structural steel",
        monthly_consumption: [10, 20, 30], lead_time_days: 30,
        safety_stock: 5, current_stock: 10, unit: "MT"
      }]
    ];
    const results = [];
    try {
      for (const [task, role, payload] of checks) {
        try {
          const response = await submitAgentTask(company.id, task, payload, language);
          const persisted = response?.result?.platform_event_status === "persisted";
          results.push({ role, persisted });
        } catch (e) {
          results.push({ role, persisted: false, error: e.message || "Task failed" });
        }
      }
      await load();
      const failed = results.filter(item => !item.persisted);
      if (failed.length) {
        const details = failed.map(item => item.role + (item.error ? ": " + item.error : "")).join("; ");
        setNotice(t.testPartial + " " + details);
      } else {
        setNotice(t.testSuccess + " " + t.testHint);
      }
    } finally {
      setTesting(false);
    }
  }

  async function save(agentKey) {
    if (readOnly) return;
    setSavingKey(agentKey); setError(""); setNotice("");
    try {
      const result = await updateAgentInstructions(company.id, agentKey, drafts[agentKey] || "");
      setNotice(result?.message || t.saved);
      await load();
    } catch (e) {
      setError(e.message || t.saveError);
    } finally {
      setSavingKey("");
    }
  }




  async function runCommand() {
    if (readOnly) return;
    if (readOnly || !company?.id || !command.trim() || commandBusy || !control?.can_manage) return;
    setCommandBusy(true); setError(""); setNotice(""); setCommandResult(null);
    try {
      const result = await executeAgentCommand(company.id, command.trim(), commandAgent, language);
      setCommandResult(result);
      if (result?.status === "completed") {
        setCommand("");
        await load();
      }
    } catch (e) {
      setError(e.message || (language === "ar" ? "تعذر تنفيذ الأمر." : "Command execution failed."));
    } finally {
      setCommandBusy(false);
    }
  }

  const statusLabel = (status) => {
    const known = {
      active: language === "ar" ? "نشط" : language === "fr" ? "Actif" : "Active",
      activated: language === "ar" ? "تم التفعيل" : language === "fr" ? "Activé" : "Activated",
      completed: language === "ar" ? "مكتمل" : language === "fr" ? "Terminé" : "Completed",
      confirmed: language === "ar" ? "تم التأكيد" : language === "fr" ? "Confirmé" : "Confirmed",
      pending_human_approval: language === "ar" ? "بانتظار الموافقة البشرية" : language === "fr" ? "En attente d'approbation humaine" : "Pending human approval",
      draft_prepared: language === "ar" ? "تم إعداد المسودة" : language === "fr" ? "Brouillon préparé" : "Draft prepared",
      draft_prepared_pending_approval: language === "ar" ? "مسودة بانتظار الموافقة" : language === "fr" ? "Brouillon en attente d'approbation" : "Draft pending approval",
      negotiation_recommendation: language === "ar" ? "توصية تفاوض" : language === "fr" ? "Recommandation de négociation" : "Negotiation recommendation",
      inventory_forecast: language === "ar" ? "توقع المخزون" : language === "fr" ? "Prévision de stock" : "Inventory forecast",
      quotation_analysis: language === "ar" ? "تحليل عروض الأسعار" : language === "fr" ? "Analyse des devis" : "Quotation analysis",
      request_status: language === "ar" ? "حالة الطلب" : language === "fr" ? "État de la demande" : "Request status",
      agent_status: language === "ar" ? "تحديث حالة الوكيل" : language === "fr" ? "Mise à jour de l'agent" : "Agent status update",
      final_report: language === "ar" ? "التقرير النهائي" : language === "fr" ? "Rapport final" : "Final report",
      waiting_for_quotes: language === "ar" ? "بانتظار عروض الأسعار" : "Waiting for quotations",
      waiting_for_analysis: language === "ar" ? "بانتظار التحليل" : "Waiting for analysis",
      waiting_for_human_award: language === "ar" ? "بانتظار اعتماد بشري" : "Waiting for human award",
      waiting_for_po: language === "ar" ? "بانتظار أمر الشراء" : "Waiting for PO",
      waiting_for_stock_data: language === "ar" ? "بانتظار بيانات المخزون" : "Waiting for stock data",
      not_reported: t.notReported,
      not_run: t.notReported,
      not_configured: t.notReported
    };
    return known[status] || status || t.notReported;
  };

  return (
    <div className="nova-agent-control" dir={rtl ? "rtl" : "ltr"}>
      <style>{`
        .nova-agent-control{color:var(--text-primary,var(--text,inherit));font-size:12px}
        .nova-agent-head{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:14px}
        .nova-agent-head h2{font-size:17px;margin:0 0 4px}.nova-agent-head p{font-size:11px;color:var(--muted,#888);margin:0}
        .nova-agent-btn{border:1px solid var(--border,rgba(130,130,150,.25));background:var(--surface,transparent);color:inherit;border-radius:8px;padding:8px 11px;display:inline-flex;align-items:center;gap:7px;cursor:pointer;font-size:11px}
        .nova-agent-runtime,.nova-agent-warning{padding:11px 13px;border-radius:9px;margin:10px 0 14px;background:var(--surface-2,rgba(130,130,150,.07));line-height:1.6}
        .nova-agent-warning{border:1px solid rgba(210,155,45,.35);background:rgba(210,155,45,.08)}
        .nova-agent-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px;margin:12px 0 20px}
        .nova-agent-card{border:1px solid var(--border,rgba(130,130,150,.2));border-radius:10px;padding:12px;background:var(--surface,transparent);min-width:0}
        .nova-agent-card h3{font-size:13px;margin:0 0 8px}.nova-agent-meta{color:var(--muted,#888);font-size:10px;line-height:1.6}
        .nova-agent-status{display:inline-block;padding:3px 7px;border-radius:6px;background:var(--surface-2,rgba(130,130,150,.1));font-size:10px;margin-bottom:8px}
        .nova-agent-card textarea{width:100%;min-height:84px;resize:vertical;margin-top:8px;padding:9px;border:1px solid var(--border,rgba(130,130,150,.25));border-radius:8px;background:var(--surface,transparent);color:inherit;font:inherit;line-height:1.6}
        .nova-agent-card button:disabled{opacity:.5;cursor:wait}
        .nova-agent-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
        .nova-agent-section-title{font-size:14px;margin:18px 0 10px}
        .nova-agent-report{border-bottom:1px solid var(--border,rgba(130,130,150,.15));padding:10px 0;display:grid;gap:4px}
        .nova-agent-report:last-child{border-bottom:0}
        .nova-agent-report small{color:var(--muted,#888);font-size:10px}\n        .nova-agent-report-lines{margin:5px 0;padding-inline-start:20px;line-height:1.8}\n        .nova-agent-report-lines li{margin:2px 0}
        .nova-agent-alert{padding:9px 11px;border-radius:8px;margin:8px 0;background:rgba(200,70,70,.08);color:var(--danger,#c44)}
        @media(max-width:600px){.nova-agent-grid{grid-template-columns:1fr}}
      `}</style>

      <div className="nova-agent-head">
        <div><h2>{(NOVA_MODULE_TITLES[language]?.agentControl || t.title)}</h2><p>{t.subtitle}</p></div>
        <div className="nova-agent-actions">
          {!readOnly && <button className="nova-agent-btn" onClick={testAgentTeam} disabled={testing || loading || !company?.id}><BrainCircuit size={14}/>{testing ? t.testing : t.testAgents}</button>}
          <button className="nova-agent-btn" onClick={load} disabled={loading || testing}><RefreshCw size={14}/>{t.refresh}</button>
        </div>
      </div>

      {error && <div className="nova-agent-alert">{error}</div>}
      {notice && <div className="nova-agent-runtime">{notice}</div>}

      <div className="nova-agent-runtime">
        <strong>{control?.runtime?.status === "native_workflows" ? t.configured : t.notConfigured}</strong>
        <div className="nova-agent-meta">{control?.runtime?.message || t.sync}</div>
      </div>

      <div className="nova-agent-warning">
        <strong><AlertTriangle size={13} style={{display:"inline",verticalAlign:"middle"}}/> {t.warning}</strong>
        <div>{t.warningText}</div>
      </div>


      <h3 className="nova-agent-section-title">{language === "ar" ? "أوامر مباشرة للوكلاء الستة" : language === "fr" ? "Commandes directes aux six agents" : "Direct commands to all six agents"}</h3>
      <section className="nova-agent-card" style={{marginBottom:16}}>
        <div className="nova-agent-meta" style={{marginBottom:8}}>
          {language === "ar"
            ? "اكتب مهمة قصيرة أو شاملة. يمكن لمدير المشتريات تقسيمها إلى مراحل وتوزيعها على الاختصاصيين، أو يمكنك توجيه أمر مباشر لأي وكيل."
            : language === "fr"
              ? "Décrivez une tâche simple ou complète. Le responsable peut la diviser en étapes et la répartir entre spécialistes, ou vous pouvez commander directement un agent."
              : "Describe a small or end-to-end task. The manager can split it into stages and delegate to specialists, or you can command any agent directly."}
        </div>
        <label className="nova-agent-meta" htmlFor="nova-command-agent">{language === "ar" ? "الوكيل المستلم" : language === "fr" ? "Agent destinataire" : "Target agent"}</label>
        <select id="nova-command-agent" value={commandAgent} onChange={e => {setCommandAgent(e.target.value);setCommandResult(null);}} disabled={!canManage || commandBusy} style={{display:"block",width:"100%",maxWidth:420,margin:"6px 0 10px",padding:9,borderRadius:8,border:"1px solid var(--border,rgba(130,130,150,.25))",background:"var(--surface,transparent)",color:"inherit"}}>
          {(control?.agents || []).map(agent => <option key={agent.agent_key} value={agent.agent_key}>{agent.name}</option>)}
        </select>
        <label className="nova-agent-meta" htmlFor="nova-agent-command">{language === "ar" ? "الأمر" : language === "fr" ? "Commande" : "Command"}</label>
        <textarea id="nova-agent-command" value={command} onChange={e => setCommand(e.target.value)} disabled={!control?.can_manage || commandBusy} placeholder={language === "ar" ? "مثال: حلل عروض الأسعار المسجلة لحديد التسليح وقارن السعر ومدة التوريد..." : language === "fr" ? "Exemple : analysez les offres enregistrées pour les barres d'armature..." : "Example: Analyze the recorded rebar quotations and compare price and lead time..."} style={{width:"100%",minHeight:92,margin:"6px 0 10px",padding:10,border:"1px solid var(--border,rgba(130,130,150,.25))",borderRadius:8,background:"var(--surface,transparent)",color:"inherit",font:"inherit",lineHeight:1.6}}/>
        <div className="nova-agent-actions">
          {canManage && <button className="nova-agent-btn" onClick={runCommand} disabled={!control?.can_manage || commandBusy || !command.trim()}>
            <BrainCircuit size={14}/>{commandBusy ? (language === "ar" ? "جارٍ التنفيذ..." : language === "fr" ? "Exécution..." : "Executing...") : (language === "ar" ? "إرسال الأمر" : language === "fr" ? "Exécuter" : "Execute command")}
          </button>}
          {!canManage && <span className="nova-agent-meta">{t.noAccess}</span>}
        </div>
        {commandResult && <div className="nova-agent-runtime" style={{marginTop:12}}>
          <strong>{commandResult.status === "completed" ? (language === "ar" ? "اكتمل التنفيذ" : language === "fr" ? "Exécution terminée" : "Execution completed") : (language === "ar" ? "مطلوب توضيح" : language === "fr" ? "Précisions requises" : "More information required")}</strong>
          <div style={{marginTop:5,lineHeight:1.7}}>{commandResult.summary || commandResult.message || ""}</div>
          {commandResult.stage_count > 1 && <div className="nova-agent-meta" style={{marginTop:6}}>{language === "ar" ? "المراحل المكتملة" : language === "fr" ? "Étapes terminées" : "Completed stages"}: {commandResult.stage_count}</div>}
          {(commandResult.completed_stages || []).map(stage => <div key={stage.stage} style={{borderTop:"1px solid var(--border,rgba(130,130,150,.18))",marginTop:9,paddingTop:8}}>
            <strong>{stage.stage}. {stage.agent_name}</strong>
            <div className="nova-agent-meta" style={{marginTop:4,whiteSpace:"pre-wrap"}}>{stage.result?.summary || stage.result?.draft_text || stage.result?.draft_message || stage.result?.explanation || stage.result?.alert || stage.result?.status || ""}</div>
          </div>)}
          {commandResult.result && <div className="nova-agent-meta" style={{marginTop:7,whiteSpace:"pre-wrap"}}>{commandResult.result.summary || commandResult.result.draft_text || commandResult.result.draft_message || commandResult.result.explanation || commandResult.result.alert || commandResult.result.status || ""}</div>}
          {commandResult.platform_event_status === "not_confirmed" && <div className="nova-agent-alert">{language === "ar" ? "تم تنفيذ المهمة لكن لم يؤكد النظام حفظ التقرير في NOVA." : language === "fr" ? "Tâche exécutée, mais l'enregistrement du rapport n'est pas confirmé." : "Task executed, but NOVA did not confirm report persistence."}</div>}
        </div>}
      </section>

      <h3 className="nova-agent-section-title">{t.agents}</h3>
      {loading && !control ? <div>{language === "ar" ? "جارٍ التحميل..." : "Loading..."}</div> : (
        <div className="nova-agent-grid">
          {(control?.agents || []).map(agent => (
            <article className="nova-agent-card" key={agent.agent_key}>
              <h3><Bot size={15} style={{display:"inline",verticalAlign:"middle"}}/> {agent.name}</h3>
              <div className="nova-agent-status">{statusLabel(agent.status)}</div>
              <div className="nova-agent-meta">{agent.workflow_area}</div>
              <div className="nova-agent-meta">{readableAgentDetail(agent.status_detail || agent.status, language, t.notReported)}</div>
              {agent.last_rfq_number && <div className="nova-agent-meta">RFQ: {agent.last_rfq_number}</div>}
              <div className="nova-agent-meta">{formatDate(agent.last_seen_at)}</div>
              <label className="nova-agent-meta" htmlFor={`agent-instruction-${agent.agent_key}`}>{t.instructions}</label>
              <textarea id={`agent-instruction-${agent.agent_key}`} value={drafts[agent.agent_key] || ""} disabled={!canManage} onChange={e => setDrafts(current => ({...current,[agent.agent_key]:e.target.value}))} placeholder={language === "ar" ? "أدخل التوجيهات التشغيلية..." : "Enter operating instructions..."}/>
              {canManage ? <button className="nova-agent-btn" onClick={() => save(agent.agent_key)} disabled={savingKey === agent.agent_key || !(drafts[agent.agent_key] || "").trim()}><Save size={13}/>{savingKey === agent.agent_key ? "…" : t.save}</button> : <div className="nova-agent-meta">{t.noAccess}</div>}
            </article>
          ))}
        </div>
      )}


      <h3 className="nova-agent-section-title">{t.reports}</h3>
      <section className="nova-agent-card">
        <div className="nova-agent-meta">
          {language === "ar"
            ? "تم نقل التقارير التفصيلية إلى قسم Agent Report، حيث تُعرض تقارير كل وكيل في فرع مستقل مع مراجع طلبات الشراء وأوامر الشراء والموردين."
            : language === "fr"
              ? "Les rapports détaillés sont disponibles dans Agent Report, séparés par agent et liés aux demandes d'achat, bons de commande et fournisseurs."
              : "Detailed reports are available in Agent Report, separated by agent and linked to purchase requests, purchase orders and suppliers."}
        </div>
        <button className="nova-agent-btn" style={{marginTop:10}} onClick={() => onNavigate?.("agentReports")}>
          <FileText size={14}/>{language === "ar" ? "فتح Agent Report" : language === "fr" ? "Ouvrir Agent Report" : "Open Agent Report"}
        </button>
      </section>
    </div>
  );
}
