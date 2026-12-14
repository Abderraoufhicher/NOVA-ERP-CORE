import React, { useCallback, useEffect, useRef, useState } from "react";
import { Bot, RefreshCw, ShieldAlert, CheckCircle2, Clock3 } from "lucide-react";
import {
  getAccountingAIAuditFindings,
  runAccountingAIAudit,
  updateAccountingAIAuditFinding,
  getAccountingAIAgentReports,
  requestAccountingAIAgentAssessment,
} from "./services/api";

const COPY = {
  ar: {
    title: "مراقبة الحسابات بالوكلاء",
    subtitle: "فحص آلي للقيود والفواتير والتسويات البنكية مع إبقاء التصحيح بيد الموظف.",
    run: "فحص الآن", refresh: "تحديث", loading: "جارٍ الفحص...",
    empty: "لا توجد أخطاء أو تنبيهات مفتوحة حالياً.",
    open: "مفتوحة", acknowledged: "قيد المراجعة", resolved: "تمت المعالجة", completed: "اكتمل", partial: "مكتمل جزئياً", unavailable: "غير متاح",
    critical: "حرجة", high: "مرتفعة", medium: "متوسطة", low: "منخفضة", info: "معلومة",
    accounting_audit_manager: "مدير تدقيق الحسابات",
    ledger_auditor: "مدقق الأستاذ العام",
    invoice_match_auditor: "مدقق الفواتير",
    bank_reconciliation_auditor: "مدقق البنوك",
    tax_auditor: "مدقق الضرائب",
    source: "المصدر", recommendation: "الإجراء المقترح",
    acknowledge: "استلام للمراجعة", resolve: "تأكيد المعالجة", reopen: "إعادة فتح",
    error: "تعذر تحميل تقارير التدقيق.", runDone: "اكتمل الفحص", assessmentDone: "اكتمل تحليل ASI:One", assessmentPartial: "اكتمل التحليل جزئياً؛ راجع التقارير الناقصة.", assessmentNoNewFindings: "لا توجد نتائج جديدة تحتاج إلى مراجعة ASI:One.", assessmentUnavailable: "تعذر إكمال تحليل ASI:One؛ تحقق من الاتصال والإعدادات.",
    assign: "مسند إلى الموظف", details: "التفاصيل", agentReport: "تقرير وكلاء ASI:One", agentNextAction: "خطوة المراجعة التالية", askAgents: "استدعاء ASI:One", assessing: "جارٍ تحليل التقارير...", aiReports: "تحليلات وكلاء الحسابات", noAssessmentDetail: "لم يتوفر شرح إضافي لهذا الفحص. راجع سجل الخطأ والمستند المصدر.",
  },
  en: {
    title: "Accounting AI monitoring",
    subtitle: "Automated checks for journals, supplier invoices and bank reconciliation. Corrections remain with staff.",
    run: "Run audit", refresh: "Refresh", loading: "Auditing...",
    empty: "No open accounting issues or alerts.",
    open: "Open", acknowledged: "Under review", resolved: "Resolved", completed: "Completed", partial: "Partially completed", unavailable: "Unavailable",
    critical: "Critical", high: "High", medium: "Medium", low: "Low", info: "Info",
    accounting_audit_manager: "Accounting audit manager",
    ledger_auditor: "General ledger auditor",
    invoice_match_auditor: "Invoice matching auditor",
    bank_reconciliation_auditor: "Bank reconciliation auditor",
    tax_auditor: "Tax auditor",
    source: "Source", recommendation: "Recommended action",
    acknowledge: "Acknowledge", resolve: "Mark resolved", reopen: "Reopen",
    error: "Could not load audit reports.", runDone: "Audit completed", assessmentDone: "ASI:One assessment completed", assessmentPartial: "Assessment partially completed; review incomplete reports.", assessmentNoNewFindings: "No new findings need an ASI:One review.", assessmentUnavailable: "ASI:One assessment could not be completed; check connectivity and configuration.",
    assign: "Assigned to staff", details: "Details", agentReport: "ASI:One agent report", agentNextAction: "Next review step", askAgents: "Ask ASI:One", assessing: "Agents are reviewing...", aiReports: "Accounting agent assessments", noAssessmentDetail: "No additional explanation is available. Review the finding and its source record.",
  },
  fr: {
    title: "Surveillance comptable par IA",
    subtitle: "Contrôles des écritures, factures fournisseurs et rapprochements bancaires. Les corrections restent humaines.",
    run: "Lancer l’audit", refresh: "Actualiser", loading: "Audit en cours...",
    empty: "Aucune anomalie ou alerte ouverte.",
    open: "Ouverte", acknowledged: "En cours de vérification", resolved: "Résolue", completed: "Terminé", partial: "Partiellement terminé", unavailable: "Indisponible",
    critical: "Critique", high: "Élevée", medium: "Moyenne", low: "Faible", info: "Info",
    accounting_audit_manager: "Responsable de l’audit comptable",
    ledger_auditor: "Auditeur du grand livre",
    invoice_match_auditor: "Auditeur des factures",
    bank_reconciliation_auditor: "Auditeur bancaire",
    tax_auditor: "Auditeur fiscal",
    source: "Source", recommendation: "Action recommandée",
    acknowledge: "Prendre en charge", resolve: "Marquer comme résolue", reopen: "Rouvrir",
    error: "Impossible de charger les rapports.", runDone: "Audit terminé", assessmentDone: "Analyse ASI:One terminée", assessmentPartial: "Analyse partielle ; vérifiez les rapports incomplets.", assessmentNoNewFindings: "Aucune nouvelle anomalie ne nécessite une analyse ASI:One.", assessmentUnavailable: "L’analyse ASI:One n’a pas abouti ; vérifiez la connexion et la configuration.",
    assign: "Assigné", details: "Détails", agentReport: "Rapport ASI:One", agentNextAction: "Étape suivante", askAgents: "Interroger ASI:One", assessing: "Analyse des agents...", aiReports: "Analyses des agents comptables", noAssessmentDetail: "Aucune explication supplémentaire. Vérifiez l’anomalie et son document source.",
  },
};

function dateLabel(value, language) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString(language || "en");
}

export default function AccountingAIAuditPanel({ company, language = "ar", userRole = "viewer" }) {
  const t = COPY[language] || COPY.en;
  const rtl = ["ar", "fa", "ur"].includes(language);
  const canManage = ["company_admin", "accounts_manager"].includes(userRole);
  const [findings, setFindings] = useState([]);
  const [agentReports, setAgentReports] = useState([]);
  const [assessing, setAssessing] = useState(false);
  const [loading, setLoading] = useState(false);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const loadRequestRef = useRef(0);

  const load = useCallback(async () => {
    if (!company?.id) {
      loadRequestRef.current += 1;
      return;
    }
    const requestId = ++loadRequestRef.current;
    setLoading(true);
    setError("");
    try {
      const [rowsResult, reportsResult] = await Promise.allSettled([
        getAccountingAIAuditFindings(company.id, ""),
        getAccountingAIAgentReports(company.id),
      ]);
      if (requestId !== loadRequestRef.current) return;
      if (rowsResult.status === "rejected") throw rowsResult.reason;
      setFindings(Array.isArray(rowsResult.value) ? rowsResult.value : []);
      if (reportsResult.status === "fulfilled") {
        setAgentReports(Array.isArray(reportsResult.value) ? reportsResult.value : []);
      } else {
        // Keep the last successfully loaded reports visible during a transient
        // reports-endpoint failure; the error still makes the stale state clear.
        setError(reportsResult.reason?.message || t.error);
      }
    } catch (e) {
      if (requestId === loadRequestRef.current) setError(e.message || t.error);
    } finally {
      if (requestId === loadRequestRef.current) setLoading(false);
    }
  }, [company?.id, t.error]);

  useEffect(() => {
    load();
    const timer = setInterval(load, 30000);
    return () => clearInterval(timer);
  }, [load]);

  async function runAudit() {
    if (!company?.id || running) return;
    setRunning(true); setError(""); setNotice("");
    try {
      const result = await runAccountingAIAudit(company.id, language);
      const assessment = result?.asi_one || result?.fetch_ai;
      if (assessment?.status === "completed") {
        setNotice(t.assessmentDone);
      } else if (["partial", "no_new_findings", "no_findings"].includes(assessment?.status)) {
        setNotice(assessment.status === "partial" ? t.assessmentPartial : t.assessmentNoNewFindings);
      } else if (assessment) {
        setNotice(t.runDone);
        setError(t.assessmentUnavailable);
      } else {
        setNotice(t.runDone);
      }
      await load();
    } catch (e) {
      setError(e.message || t.error);
    } finally {
      setRunning(false);
    }
  }

  async function askAgents() {
    if (!company?.id || assessing) return;
    setAssessing(true); setError(""); setNotice("");
    try {
      const result = await requestAccountingAIAgentAssessment(company.id, language);
      await load();
      if (result?.status === "completed") setNotice(t.assessmentDone);
      else if (result?.status === "partial") setNotice(t.assessmentPartial);
      else if (["no_new_findings", "no_findings"].includes(result?.status)) setNotice(t.assessmentNoNewFindings);
      else setError(t.assessmentUnavailable);
    } catch (e) {
      setError(e.message || t.error);
    } finally {
      setAssessing(false);
    }
  }

  async function updateFinding(finding, status) {
    setError("");
    try {
      await updateAccountingAIAuditFinding(company.id, finding.id, { status });
      await load();
    } catch (e) {
      setError(e.message || t.error);
    }
  }

  const severityOrder = { critical: 0, high: 1, medium: 2, low: 3, info: 4 };
  const ordered = [...findings].sort((a, b) =>
    (severityOrder[a.severity] ?? 9) - (severityOrder[b.severity] ?? 9)
  );

  return (
    <section className="nova-accounting-ai" dir={rtl ? "rtl" : "ltr"}>
      <style>{`
        .nova-accounting-ai{display:grid;gap:12px;border:1px solid var(--border,rgba(130,130,150,.22));border-radius:13px;padding:15px;background:var(--surface,transparent);min-width:0}
        .naia-head{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
        .naia-head h3{font-size:14px;margin:0 0 4px}.naia-head p{font-size:11px;color:var(--muted,#888);margin:0;line-height:1.6}
        .naia-actions{display:flex;gap:7px;flex-wrap:wrap}.naia-actions button,.naia-card button{border:1px solid var(--border,rgba(130,130,150,.25));background:var(--surface-2,transparent);color:inherit;border-radius:8px;padding:7px 10px;font:inherit;font-size:11px;cursor:pointer}
        .naia-actions button.primary{background:var(--accent,#7865dc);color:white;border-color:transparent}
        .naia-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:9px}
        .naia-card{border:1px solid var(--border,rgba(130,130,150,.2));border-radius:10px;padding:12px;display:grid;gap:8px;min-width:0}
        .naia-card h4{font-size:12px;margin:0;line-height:1.5}.naia-card p{font-size:11px;line-height:1.65;margin:0;color:var(--muted,#888)}
        .naia-meta{display:flex;gap:6px;align-items:center;flex-wrap:wrap;font-size:10px;color:var(--muted,#888)}
        .naia-pill{border-radius:20px;padding:3px 7px;background:var(--surface-2,rgba(130,130,150,.1));font-size:10px}
        .naia-recommend{padding:8px;border-radius:8px;background:var(--surface-2,rgba(130,130,150,.07));font-size:11px;line-height:1.6}
        .naia-details{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:6px}
        .naia-details span{overflow-wrap:anywhere;font-size:10px;color:var(--muted,#888)}
        .naia-error{color:var(--danger,#c44);font-size:11px}.naia-empty{padding:15px;text-align:center;color:var(--muted,#888);font-size:12px;border:1px dashed var(--border,rgba(130,130,150,.25));border-radius:9px}
        @media(max-width:480px){.naia-grid{grid-template-columns:1fr}.naia-head{align-items:flex-start}}
      `}</style>
      <div className="naia-head">
        <div>
          <h3><Bot size={15} style={{verticalAlign:"middle",marginInlineEnd:6}}/>{t.title}</h3>
          <p>{t.subtitle}</p>
        </div>
        <div className="naia-actions">
          <button type="button" onClick={load} disabled={loading}><RefreshCw size={12}/> {t.refresh}</button>
          {canManage && <button type="button" className="primary" onClick={runAudit} disabled={running || assessing}><ShieldAlert size={12}/> {running ? t.loading : t.run}</button>}
          {canManage && <button type="button" onClick={askAgents} disabled={assessing || running || !findings.some(item => ["open", "acknowledged"].includes(item.status))}><Bot size={12}/> {assessing ? t.assessing : t.askAgents}</button>}
        </div>
      </div>
      {error && <div className="naia-error">{error}</div>}
      {notice && <div className="naia-meta"><CheckCircle2 size={13}/>{notice}</div>}
      {agentReports.length > 0 && <section style={{display:"grid",gap:8}}>
        <strong style={{fontSize:12}}>{t.aiReports}</strong>
        <div className="naia-grid">{agentReports.slice(0, 6).map(report => (
          <article className="naia-card" key={report.id}>
            <div className="naia-meta"><span className="naia-pill">{t[report.status] || t.partial}</span><span>{t[report.agent_key] || report.agent_key}</span><span>{dateLabel(report.created_at, language)}</span></div>
            <p>{report.summary}</p>
            {(report.assessments || []).map((item, index) => <div className="naia-recommend" key={item.finding_id || index}>
              <strong>{item.title || item.finding_title || t.details}</strong>
              <p>{item.summary || item.explanation || t.noAssessmentDetail}</p>
              {(item.next_action || item.action) && <p><strong>{t.agentNextAction}: </strong>{item.next_action || item.action}</p>}
            </div>)}
            {(report.caveats || []).map((item, index) => <small key={index} style={{color:"var(--muted,#888)"}}>{String(item)}</small>)}
          </article>
        ))}</div>
      </section>}
      {loading && !findings.length ? <div className="naia-empty">{t.loading}</div> :
        ordered.length ? <div className="naia-grid">{ordered.map(finding => (
          <article className="naia-card" key={finding.id}>
            <div className="naia-meta">
              <span className="naia-pill">{t[finding.severity] || finding.severity}</span>
              <span className="naia-pill">{t[finding.status] || finding.status}</span>
              <span>{t[finding.agent_key] || finding.agent_key}</span>
            </div>
            <h4>{finding.title}</h4>
            <p>{finding.description}</p>
            <div className="naia-recommend"><strong>{t.recommendation}: </strong>{finding.recommendation}</div>
            <div className="naia-details">
              <span>{t.source}: {finding.source_type} · {finding.source_id}</span>
              <span><Clock3 size={11} style={{verticalAlign:"middle",marginInlineEnd:4}}/>{dateLabel(finding.last_seen_at, language)}</span>
              {Object.entries(finding.details || {}).filter(([key, value]) => key !== "agent_report" && (value === null || typeof value !== "object")).slice(0, 4).map(([key, value]) =>
                <span key={key}>{key.replaceAll("_", " ")}: {String(value)}</span>
              )}
            </div>
            {canManage && <div className="naia-actions">
              {finding.status === "open" && <button type="button" onClick={() => updateFinding(finding, "acknowledged")}>{t.acknowledge}</button>}
              {finding.status !== "resolved" && <button type="button" onClick={() => updateFinding(finding, "resolved")}>{t.resolve}</button>}
              {finding.status === "resolved" && <button type="button" onClick={() => updateFinding(finding, "open")}>{t.reopen}</button>}
            </div>}
          </article>
        ))}</div> : <div className="naia-empty">{t.empty}</div>}
    </section>
  );
}
