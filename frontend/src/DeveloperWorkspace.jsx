import { NOVA_COMMON_TRANSLATIONS, NOVA_MODULE_TITLES } from "./i18n/common.js";
import { useCallback, useEffect, useState } from "react";
import { Code2, RefreshCw, Send, ShieldCheck, Check, XCircle, Clock3, LockKeyhole } from "lucide-react";
import DeveloperModulesPanel from "./DeveloperModulesPanel";
import InfrastructurePreferencesPanel from "./InfrastructurePreferencesPanel";
import {
  getCompanyDeveloperRequests,
  createCompanyDeveloperRequest,
  approveCompanyDeveloperRequest,
  rejectCompanyDeveloperRequest,
  analyzeCompanyDeveloperRequest,
  buildCompanyDeveloperSandboxModule,
  testCompanyDeveloperSandbox,
  publishCompanyDeveloperSandbox,
  runCompanyDeveloperSourceTests,
  getCompanyDeveloperSourceTestResult,
} from "./services/api";

const copy = {
  ar: {
    title: "NOVA Developer",
    subtitle: "مطوّر ذكي خاص بهذه الشركة — لا يملك صلاحية الوصول إلى شركات أخرى أو تعديل نواة NOVA.",
    prompt: "ما الذي تريد تطويره أو تغييره داخل حساب شركتك؟",
    placeholder: "مثال: أضف قسماً للموارد البشرية مع إدارة الموظفين والإجازات والصلاحيات...",
    send: "إرسال طلب التطوير", sending: "جارٍ الإرسال...", refresh: "تحديث",
    requests: "طلبات التطوير", empty: "لا توجد طلبات تطوير بعد.",
    submitted: "بانتظار مراجعة المالك", approved_for_sandbox: "موافق عليه للانتقال إلى بيئة الاختبار",
    rejected: "مرفوض", changes_requested: "مطلوب تعديل الطلب",
    testSandbox: "تشغيل اختبارات بيئة التطوير", testingSandbox: "جارٍ اختبار البيئة...", testPassed: "اجتازت بيئة الاختبار الفحوصات", publishSandbox: "نشر الوحدة داخل الشركة", publishingSandbox: "جارٍ النشر...", publishedSandbox: "تم نشر الوحدات داخل الشركة", testFailed: "فشلت بعض فحوصات بيئة الاختبار", schemaPreview: "معاينة تصميم الوحدة", fieldCount: "عدد الحقول", relatedPreview: "الوحدات المرتبطة", testReport: "تقرير الاختبارات", approve: "الموافقة للانتقال إلى الاختبار", reject: "رفض", analyze: "تحليل وتصميم الخطة", analyzing: "جارٍ التحليل...", planTitle: "خطة التطوير الأولية", planModules: "الوحدات المقترحة", planSteps: "مراحل التنفيذ", eccTitle: "منهجية ECC الهندسية", eccPending: "مراحل مقترحة — لم يبدأ تنفيذها بعد", eccSkills: "المهارات الهندسية المفعّلة", eccReview: "مراجعة ECC المستقلة", eccReviewPass: "اجتازت المراجعة الأولية", eccReviewChanges: "تحتاج إلى تعديلات", eccReviewPending: "لم تكتمل المراجعة — يلزم فحص يدوي", eccCriteria: "معايير القبول", eccTests: "حالات الاختبار المقترحة", eccFindings: "ملاحظات الأمان", reuseModules: "وحدات يمكن إعادة استخدامها", buildSandbox:"إنشاء / فتح نسخة الاختبار", builtSandbox:"تم إنشاء مساحة عمل معزولة للشركة.", workspaceTitle:"مساحة التنفيذ المعزولة", workspaceReady:"جاهزة للاختبار", workspaceTested:"اجتازت الفحوصات", workspaceFailed:"تحتاج إلى إصلاح", workspacePublished:"نُشرت داخل الشركة", workspaceChanges:"التغييرات المقترحة", sourceChanges:"ملفات المصدر البرمجي المعدّلة", workspaceSafety:"تنفيذ برمجي عام غير مفعّل؛ تم تشغيل فحوصات المخطط والعزل المسموح بها فقط.",
    approved: "تم تسجيل الموافقة", rejectedNotice: "تم تسجيل الرفض",
    note: "ملاحظة (اختياري)", error: "تعذر إكمال العملية.",
    guardTitle: "حماية مساحة الشركة",
    guardText: "كل طلب مرتبط بمعرّف هذه الشركة في الخادم. الموافقة الحالية تسمح بالانتقال إلى مرحلة الاختبار فقط؛ لا يتم تعديل الإنتاج أو نواة NOVA تلقائياً.",
    stageTitle: "حالة التنفيذ الحالية",
    stageText: "تتوفر الآن مساحة اختبار داخلية لبناء وحدات وحقول وسجلات خاصة بهذه الشركة فقط. هذه مساحة تخصيص آمنة وليست مشغّلاً لكود عشوائي؛ ولا تنشر تغييرات على نواة NOVA أو الشركات الأخرى.",
    min: "اكتب وصفاً أوضح (10 أحرف على الأقل).",
    sourceRunnerTitle: "اختبار ملفات المصدر في المشغّل المعزول", sourceRunnerHint: "اختبار اختياري لملفات Python فقط. الحد الأقصى 20 ملفاً و256 كيلوبايت. لا ينشر الملفات ولا يغيّر الإنتاج.", sourceRunnerPlaceholder: `{ "main.py": "print('NOVA isolated test')" }`, sourceRunnerRun: "إرسال للاختبار المعزول", sourceRunnerRefresh: "تحديث نتيجة الاختبار", sourceRunnerQueued: "تم وضع الاختبار في قائمة الانتظار", sourceRunnerPending: "الاختبار قيد الانتظار", sourceRunnerDone: "اكتمل الاختبار", sourceRunnerError: "تعذر اختبار الملفات", sourceRunnerInvalid: "أدخل كائن JSON يربط مسارات ملفات .py بمحتواها.", sourceRunnerExit: "رمز الخروج", sourceRunnerStdout: "المخرجات", sourceRunnerStderr: "الأخطاء",
  },
  fr: {
    title: "NOVA Developer",
    subtitle: "Développeur dédié à cette entreprise, sans accès aux autres espaces ni au cœur NOVA.",
    prompt: "Que souhaitez-vous développer ou modifier dans votre espace ?",
    placeholder: "Ex. : ajouter un module RH avec employés, congés et autorisations...",
    send: "Envoyer la demande", sending: "Envoi...", refresh: "Actualiser",
    requests: "Demandes de développement", empty: "Aucune demande pour le moment.",
    submitted: "En attente du propriétaire", approved_for_sandbox: "Approuvé pour l'environnement de test",
    rejected: "Refusé", changes_requested: "Modifications demandées",
    testSandbox: "Exécuter les tests du sandbox", testingSandbox: "Tests en cours...", testPassed: "Les contrôles du sandbox ont réussi", publishSandbox: "Publier les modules dans l’entreprise", publishingSandbox: "Publication...", publishedSandbox: "Modules publiés dans l’entreprise", testFailed: "Certains contrôles ont échoué", schemaPreview: "Aperçu du schéma", fieldCount: "Nombre de champs", relatedPreview: "Modules associés", testReport: "Rapport de test", approve: "Approuver pour les tests", reject: "Refuser", analyze: "Analyser et concevoir le plan", analyzing: "Analyse...", planTitle: "Plan initial", planModules: "Modules proposés", planSteps: "Étapes", eccTitle: "Méthodologie d’ingénierie ECC", eccPending: "Étapes proposées — exécution non commencée", eccSkills: "Compétences d’ingénierie activées", eccReview: "Revue ECC indépendante", eccReviewPass: "Revue initiale réussie", eccReviewChanges: "Modifications nécessaires", eccReviewPending: "Revue incomplète — contrôle manuel requis", eccCriteria: "Critères d’acceptation", eccTests: "Cas de test proposés", eccFindings: "Constats de sécurité", reuseModules: "Modules à réutiliser", buildSandbox:"Créer / ouvrir la version de test", builtSandbox:"La version de test a été créée dans cet espace.",
    approved: "Approbation enregistrée", rejectedNotice: "Refus enregistré",
    note: "Note (facultatif)", error: "Impossible de terminer l'opération.",
    guardTitle: "Espace d'entreprise protégé",
    guardText: "Chaque demande est liée à l'identifiant de cette entreprise côté serveur. L'approbation actuelle autorise uniquement le passage aux tests, sans modifier la production ni le cœur NOVA.",
    stageTitle: "État actuel",
    stageText: "Un espace de test interne permet maintenant de créer des modules, champs et enregistrements propres à cette entreprise. Il s’agit d’une personnalisation déclarative sécurisée, sans exécution de code arbitraire ni modification du cœur NOVA ou des autres entreprises.",
    min: "Veuillez décrire la demande (10 caractères minimum).",
    sourceRunnerTitle: "Tests des fichiers source dans le runner isolé", sourceRunnerHint: "Tests facultatifs de fichiers Python uniquement. Maximum 20 fichiers et 256 Ko. Aucun déploiement ni changement en production.", sourceRunnerPlaceholder: `{ "main.py": "print('NOVA isolated test')" }`, sourceRunnerRun: "Envoyer au test isolé", sourceRunnerRefresh: "Actualiser le résultat", sourceRunnerQueued: "Test ajouté à la file", sourceRunnerPending: "Test en attente", sourceRunnerDone: "Test terminé", sourceRunnerError: "Échec du test des fichiers", sourceRunnerInvalid: "Saisissez un objet JSON associant des chemins .py à leur contenu.", sourceRunnerExit: "Code de sortie", sourceRunnerStdout: "Sortie", sourceRunnerStderr: "Erreurs",
  },
  en: {
    title: "NOVA Developer",
    subtitle: "A developer dedicated to this company, with no access to other workspaces or NOVA Core.",
    prompt: "What would you like to build or change inside your company workspace?",
    placeholder: "Example: Add an HR module with employee records, leave management and permissions...",
    send: "Submit development request", sending: "Submitting...", refresh: "Refresh",
    requests: "Development requests", empty: "No development requests yet.",
    submitted: "Awaiting company owner review", approved_for_sandbox: "Approved for sandbox stage",
    rejected: "Rejected", changes_requested: "Changes requested",
    testSandbox: "Run sandbox tests", testingSandbox: "Testing sandbox...", testPassed: "Sandbox checks passed", publishSandbox: "Publish modules to company workspace", publishingSandbox: "Publishing...", publishedSandbox: "Modules published in this company", testFailed: "Some sandbox checks failed", schemaPreview: "Module schema preview", fieldCount: "Field count", relatedPreview: "Related modules", testReport: "Test report", approve: "Approve for testing", reject: "Reject", analyze: "Analyze and design plan", analyzing: "Analyzing...", planTitle: "Initial development plan", planModules: "Suggested modules", planSteps: "Implementation steps", eccTitle: "ECC engineering methodology", eccPending: "Proposed stages — execution has not started", eccSkills: "Engineering practices selected", eccReview: "Independent ECC review", eccReviewPass: "Initial review passed", eccReviewChanges: "Changes required", eccReviewPending: "Review incomplete — manual review required", eccCriteria: "Acceptance criteria", eccTests: "Proposed test cases", eccFindings: "Security findings", reuseModules: "Existing modules to reuse", buildSandbox:"Create / open sandbox version", builtSandbox:"An isolated company workspace was created.", workspaceTitle:"Isolated execution workspace", workspaceReady:"Ready for tests", workspaceTested:"Checks passed", workspaceFailed:"Needs fixes", workspacePublished:"Published in this company", workspaceChanges:"Proposed changes", sourceChanges:"Source files changed", workspaceSafety:"General code execution is not enabled; only allowlisted schema and tenant-isolation checks were run.",
    approved: "Approval recorded", rejectedNotice: "Rejection recorded",
    note: "Note (optional)", error: "Could not complete the operation.",
    guardTitle: "Protected company workspace",
    guardText: "Every request is bound to this company ID on the server. Current approval only authorizes moving to a test stage; it does not automatically modify production or NOVA Core.",
    stageTitle: "Current implementation stage",
    stageText: "An internal test workspace is available to build company-only modules, fields and records. It uses safe declarative configuration rather than arbitrary code execution and cannot change NOVA Core or other companies.",
    min: "Please describe the request (at least 10 characters).",
    sourceRunnerTitle: "Isolated source-file tests", sourceRunnerHint: "Optional tests for Python files only. Maximum 20 files and 256 KiB. This does not publish files or change production.", sourceRunnerPlaceholder: `{ "main.py": "print('NOVA isolated test')" }`, sourceRunnerRun: "Queue isolated tests", sourceRunnerRefresh: "Refresh test result", sourceRunnerQueued: "Test job queued", sourceRunnerPending: "Test is queued", sourceRunnerDone: "Test completed", sourceRunnerError: "Source tests failed", sourceRunnerInvalid: "Enter a JSON object mapping .py file paths to their contents.", sourceRunnerExit: "Exit code", sourceRunnerStdout: "Output", sourceRunnerStderr: "Errors",
  },
};

function dateLabel(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString();
}

export default function DeveloperWorkspace({ company, language = "ar", readOnly = false }) {
  const t = { ...copy.en, ...(NOVA_COMMON_TRANSLATIONS[language] || {}), ...(copy[language] || {}) };
  const rtl = ["ar", "fa", "ur", "ps", "he"].includes(language);
  const [requestText, setRequestText] = useState("");
  const [requests, setRequests] = useState([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [decisionNote, setDecisionNote] = useState("");
  const [modulesRefresh, setModulesRefresh] = useState(0);
  const [plans, setPlans] = useState({});
  const [sourceFilesDrafts, setSourceFilesDrafts] = useState({});
  const [sourceTestResults, setSourceTestResults] = useState({});

  const load = useCallback(async () => {
    if (!company?.id) return;
    setLoading(true);
    setError("");
    try {
      const rows = await getCompanyDeveloperRequests(company.id);
      setRequests(Array.isArray(rows) ? rows : []);
      setPlans(Object.fromEntries((Array.isArray(rows) ? rows : []).filter(row => row.proposed_plan?.analysis).map(row => [row.id, row.proposed_plan.analysis])));
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setLoading(false);
    }
  }, [company?.id, t.error]);

  useEffect(() => { load(); }, [load]);

  async function submit(event) {
    if (readOnly) return;
    event.preventDefault();
    if (requestText.trim().length < 10) { setError(t.min); return; }
    setBusy("submit"); setError(""); setNotice("");
    try {
      const created = await createCompanyDeveloperRequest(company.id, requestText.trim(), language);
      setRequestText("");
      setNotice(t.submitted);
      // Start the free, company-scoped planner immediately so NOVA responds to the
      // owner's instruction without requiring a second "Analyze" click.
      const plan = await analyzeCompanyDeveloperRequest(company.id, created.id);
      setPlans(current => ({ ...current, [created.id]: plan }));
      setNotice(language === "ar"
        ? "حلّل NOVA طلبك وأنشأ خطة تطوير أولية. راجع الخطة ثم وافق للانتقال إلى مساحة الاختبار."
        : language === "fr"
          ? "NOVA a analysé votre demande et préparé un plan initial. Examinez-le puis approuvez le passage au sandbox."
          : "NOVA analyzed your request and prepared an initial development plan. Review it, then approve the sandbox stage.");
      await load();
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setBusy("");
    }
  }

  async function decide(item, action) {
    if (readOnly) return;
    setBusy(item.id + action); setError(""); setNotice("");
    try {
      if (action === "approve") {
        await approveCompanyDeveloperRequest(company.id, item.id, decisionNote);
        setNotice(t.approved);
      } else {
        await rejectCompanyDeveloperRequest(company.id, item.id, decisionNote);
        setNotice(t.rejectedNotice);
      }
      setDecisionNote("");
      await load();
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setBusy("");
    }
  }

  async function analyze(item) {
    if (readOnly) return;
    setBusy(item.id + "analyze"); setError(""); setNotice("");
    try {
      const plan = await analyzeCompanyDeveloperRequest(company.id, item.id);
      setPlans(current => ({ ...current, [item.id]: plan }));
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setBusy("");
    }
  }

  async function buildSandbox(item) {
    if (readOnly) return;
    setBusy(item.id + "build"); setError(""); setNotice("");
    try {
      await buildCompanyDeveloperSandboxModule(company.id, item.id);
      setNotice(t.builtSandbox);
      setModulesRefresh(value => value + 1);
      await load();
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setBusy("");
    }
  }

  async function testSandbox(item) {
    if (readOnly) return;
    setBusy(item.id + "test"); setError(""); setNotice("");
    try {
      const result = await testCompanyDeveloperSandbox(company.id, item.id);
      setNotice(result.test_report?.passed ? t.testPassed : t.testFailed);
      await load();
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setBusy("");
    }
  }

  async function runSourceTests(item) {
    if (readOnly) return;
    setBusy(item.id + "source-test"); setError(""); setNotice("");
    try {
      const files = JSON.parse(sourceFilesDrafts[item.id] || "{}");
      if (!files || typeof files !== "object" || Array.isArray(files) || Object.keys(files).length === 0) {
        throw new Error(t.sourceRunnerInvalid);
      }
      const result = await runCompanyDeveloperSourceTests(company.id, item.id, files);
      setSourceTestResults(current => ({ ...current, [item.id]: result }));
      setNotice(t.sourceRunnerQueued);
      await load();
    } catch (err) {
      setError(err.message || t.sourceRunnerError);
    } finally {
      setBusy("");
    }
  }

  async function refreshSourceTest(item) {
    setBusy(item.id + "source-refresh"); setError("");
    try {
      const result = await getCompanyDeveloperSourceTestResult(company.id, item.id);
      setSourceTestResults(current => ({ ...current, [item.id]: result }));
      setNotice(result.completed ? t.sourceRunnerDone : t.sourceRunnerPending);
      await load();
    } catch (err) {
      setError(err.message || t.sourceRunnerError);
    } finally {
      setBusy("");
    }
  }

  async function publishSandbox(item) {
    if (readOnly) return;
    setBusy(item.id + "publish"); setError(""); setNotice("");
    try {
      await publishCompanyDeveloperSandbox(company.id, item.id);
      setNotice(t.publishedSandbox);
      setModulesRefresh(value => value + 1);
      await load();
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setBusy("");
    }
  }

  return (
    <section className={`nova-developer${readOnly ? " is-read-only" : ""}`} dir={rtl ? "rtl" : "ltr"}>
      <style>{`
        .nova-developer{display:grid;gap:16px;color:var(--text-primary,var(--text,inherit));font-size:13px;min-width:0}
        .nova-developer-head{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
        .nova-developer-title{display:flex;align-items:center;gap:11px}.nova-developer-title h2{font-size:20px;margin:0 0 4px}.nova-developer-title p{margin:0;color:var(--muted,#888);line-height:1.6}
        .nova-developer-icon{width:44px;height:44px;border-radius:12px;display:grid;place-items:center;background:var(--accent-soft,rgba(100,80,220,.12));color:var(--accent,#7865dc)}
        .nova-developer-card{border:1px solid var(--border,rgba(130,130,150,.2));background:var(--surface,transparent);border-radius:13px;padding:16px;min-width:0}
        .nova-developer-card h3{font-size:14px;margin:0 0 10px}.nova-developer textarea{width:100%;min-height:130px;resize:vertical;border:1px solid var(--border,rgba(130,130,150,.25));border-radius:10px;padding:12px;background:var(--surface-2,transparent);color:inherit;font:inherit;line-height:1.7;box-sizing:border-box}
        .nova-developer-actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:10px}
        .nova-developer button{border:1px solid var(--border,rgba(130,130,150,.25));background:var(--surface,transparent);color:inherit;border-radius:8px;padding:9px 12px;display:inline-flex;align-items:center;gap:7px;cursor:pointer;font:inherit}
        .nova-developer button.primary{background:var(--accent,#7865dc);border-color:var(--accent,#7865dc);color:white}.nova-developer button:disabled{opacity:.55;cursor:wait}
        .nova-developer-note{display:flex;gap:10px;align-items:flex-start;padding:12px;border-radius:10px;background:var(--surface-2,rgba(120,120,140,.08));line-height:1.65}
        .nova-developer-note p{margin:3px 0 0;color:var(--muted,#888)}
        .nova-developer-list{display:grid;gap:10px}.nova-developer-request{border:1px solid var(--border,rgba(130,130,150,.2));border-radius:11px;padding:13px;display:grid;gap:9px;min-width:0}
        .nova-developer-request-top{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap}.nova-developer-status{font-size:11px;padding:4px 8px;border-radius:7px;background:var(--surface-2,rgba(120,120,140,.1))}
        .nova-developer-request p{white-space:pre-wrap;line-height:1.7;margin:0;overflow-wrap:anywhere}.nova-developer-meta{font-size:11px;color:var(--muted,#888)}
        .nova-developer-error{color:#c94b4b}.nova-developer-success{color:#239c70}.nova-developer.is-read-only .nova-developer-actions{display:none!important}
        @media(max-width:650px){.nova-developer-card{padding:12px}.nova-developer-title h2{font-size:17px}}
      `}</style>
      <header className="nova-developer-head">
        <div className="nova-developer-title">
          <div className="nova-developer-icon"><Code2 size={23}/></div>
          <div><h2>{(NOVA_MODULE_TITLES[language]?.developer || t.title)}</h2><p>{t.subtitle}</p></div>
        </div>
        <button type="button" onClick={load} disabled={loading}><RefreshCw size={15}/>{t.refresh}</button>
      </header>

      <div className="nova-developer-note">
        <LockKeyhole size={19}/>
        <div><strong>{t.guardTitle}</strong><p>{t.guardText}</p></div>
      </div>

      {!readOnly && <form className="nova-developer-card" onSubmit={submit}>
        <h3>{t.prompt}</h3>
        <textarea value={requestText} onChange={e => setRequestText(e.target.value)} maxLength={12000} placeholder={t.placeholder}/>
        <div className="nova-developer-actions">
          <button className="primary" type="submit" disabled={busy === "submit" || !company?.id}><Send size={15}/>{busy === "submit" ? t.sending : t.send}</button>
        </div>
      </form>}

      <div className="nova-developer-note">
        <ShieldCheck size={19}/>
        <div><strong>{t.stageTitle}</strong><p>{t.stageText}</p></div>
      </div>

      {error && <div className="nova-developer-error" role="alert">{error}</div>}
      {notice && <div className="nova-developer-success" role="status">{notice}</div>}

      <InfrastructurePreferencesPanel company={company} language={language} readOnly={readOnly} />

      <DeveloperModulesPanel key={modulesRefresh} company={company} language={language} readOnly={readOnly} />

      <section className="nova-developer-card">
        <div className="nova-developer-head"><h3>{t.requests}</h3><span className="nova-developer-meta">{requests.length}</span></div>
        {loading ? <p>{t.sending}</p> : requests.length === 0 ? <p>{t.empty}</p> : (
          <div className="nova-developer-list">
            {requests.map(item => (
              <article className="nova-developer-request" key={item.id}>
                <div className="nova-developer-request-top">
                  <span className="nova-developer-status">{t[item.status] || item.status}</span>
                  <span className="nova-developer-meta">{dateLabel(item.created_at)}</span>
                </div>
                <p>{item.request_text}</p>
                <div className="nova-developer-actions">
                  <button type="button" disabled={Boolean(busy)} onClick={() => analyze(item)}>
                    <Code2 size={14}/>{busy === item.id + "analyze" ? t.analyzing : t.analyze}
                  </button>
                </div>
                {plans[item.id] && (
                  <div className="nova-developer-note" style={{display:"grid",gap:7}}>
                    <strong>{t.planTitle} — {plans[item.id].domain_label}</strong>
                    <div><strong>{t.planModules}</strong><p>{plans[item.id].suggested_modules.join("، ")}</p></div>
                    {plans[item.id].reuse_existing_modules.length > 0 && <div><strong>{t.reuseModules}</strong><p>{plans[item.id].reuse_existing_modules.join("، ")}</p></div>}
                    <div><strong>{t.planSteps}</strong><ol>{plans[item.id].implementation_steps.map((step,index)=><li key={index}>{step}</li>)}</ol></div>
                    {plans[item.id].engineering_methodology && <div><strong>{t.eccTitle}</strong><p>{t.eccPending}</p><p>{t.eccSkills}: {plans[item.id].engineering_methodology.skills.join(", ")}</p><p className="nova-developer-meta">ECC · MIT · {plans[item.id].engineering_methodology.source_ref}</p></div>}
                    {plans[item.id].engineering_review && <div><strong>{t.eccReview}: </strong><span>{plans[item.id].engineering_review.review_status === "pass" ? t.eccReviewPass : plans[item.id].engineering_review.review_status === "needs_changes" ? t.eccReviewChanges : t.eccReviewPending}</span>{plans[item.id].engineering_review.summary && <p>{plans[item.id].engineering_review.summary}</p>}{plans[item.id].engineering_review.acceptance_criteria?.length > 0 && <><strong>{t.eccCriteria}</strong><ul>{plans[item.id].engineering_review.acceptance_criteria.map((value,index)=><li key={index}>{value}</li>)}</ul></>}{plans[item.id].engineering_review.test_cases?.length > 0 && <><strong>{t.eccTests}</strong><ul>{plans[item.id].engineering_review.test_cases.map((value,index)=><li key={index}>{value}</li>)}</ul></>}{plans[item.id].engineering_review.security_findings?.length > 0 && <><strong>{t.eccFindings}</strong><ul>{plans[item.id].engineering_review.security_findings.map((value,index)=><li key={index}>{value}</li>)}</ul></>}{plans[item.id].engineering_review.blocking_findings?.length > 0 && <ul>{plans[item.id].engineering_review.blocking_findings.map((value,index)=><li key={index}>{value}</li>)}</ul>}<p className="nova-developer-meta">{plans[item.id].engineering_review.role || plans[item.id].engineering_review.reason || plans[item.id].engineering_review.status}</p></div>}
                    {plans[item.id].blueprint_preview && <div><strong>{t.schemaPreview}: {plans[item.id].blueprint_preview.module_name}</strong><p>{t.fieldCount}: {plans[item.id].blueprint_preview.fields.length}</p><p>{plans[item.id].blueprint_preview.fields.map(field => field.label + " (" + field.type + ")").join("، ")}</p>{plans[item.id].blueprint_preview.related_modules?.length > 0 && <><strong>{t.relatedPreview}</strong><p>{plans[item.id].blueprint_preview.related_modules.map(module => module.name).join("، ")}</p></>}</div>}
                    <p className="nova-developer-meta">{plans[item.id].notice}</p>
                  </div>
                )}
                {item.status === "approved_for_sandbox" && (
                  <div className="nova-developer-actions">
                    <button type="button" className="primary" disabled={Boolean(busy)} onClick={() => buildSandbox(item)}>
                      <Code2 size={14}/>{t.buildSandbox}
                    </button>
                    {item.proposed_plan?.sandbox_module_id && (
                      <button type="button" disabled={Boolean(busy)} onClick={() => testSandbox(item)}>
                        <ShieldCheck size={14}/>{busy === item.id + "test" ? t.testingSandbox : t.testSandbox}
                      </button>
                    )}
                  </div>
                )}
                {item.status === "approved_for_sandbox" && (
                  <div className="nova-developer-note" style={{display:"grid",gap:8}}>
                    <strong>{t.sourceRunnerTitle}</strong>
                    <p>{t.sourceRunnerHint}</p>
                    <textarea
                      aria-label={t.sourceRunnerTitle}
                      value={sourceFilesDrafts[item.id] || ""}
                      readOnly={readOnly}
                      onChange={event => setSourceFilesDrafts(current => ({...current,[item.id]:event.target.value}))}
                      placeholder={t.sourceRunnerPlaceholder}
                      style={{width:"100%",minHeight:100,boxSizing:"border-box",border:"1px solid var(--border,rgba(130,130,150,.25))",borderRadius:8,padding:10,background:"var(--surface-2,transparent)",color:"inherit",font:"inherit"}}
                    />
                    <div className="nova-developer-actions">
                      <button type="button" disabled={Boolean(busy)} onClick={() => runSourceTests(item)}>
                        <ShieldCheck size={14}/>{busy === item.id + "source-test" ? t.sending : t.sourceRunnerRun}
                      </button>
                      {(sourceTestResults[item.id] || item.proposed_plan?.isolated_source_test) && <button type="button" disabled={Boolean(busy)} onClick={() => refreshSourceTest(item)}>
                        <RefreshCw size={14}/>{busy === item.id + "source-refresh" ? t.sending : t.sourceRunnerRefresh}
                      </button>}
                    </div>
                    {(sourceTestResults[item.id] || item.proposed_plan?.isolated_source_test) && (
                      <div style={{display:"grid",gap:5}}>
                        <strong>{(sourceTestResults[item.id] || item.proposed_plan.isolated_source_test).completed ? t.sourceRunnerDone : t.sourceRunnerPending} · {(sourceTestResults[item.id] || item.proposed_plan.isolated_source_test).status}</strong>
                        {(sourceTestResults[item.id] || {}).exit_code !== undefined && <p>{t.sourceRunnerExit}: {(sourceTestResults[item.id] || {}).exit_code}</p>}
                        {(sourceTestResults[item.id] || {}).stdout && <pre style={{whiteSpace:"pre-wrap",overflowWrap:"anywhere",maxHeight:180,overflow:"auto"}}>{(sourceTestResults[item.id] || {}).stdout}</pre>}
                        {(sourceTestResults[item.id] || {}).stderr && <pre style={{whiteSpace:"pre-wrap",overflowWrap:"anywhere",maxHeight:180,overflow:"auto",color:"var(--danger,#b42318)"}}>{(sourceTestResults[item.id] || {}).stderr}</pre>}
                      </div>
                    )}
                  </div>
                )}
                {item.proposed_plan?.execution_workspace && (
                  <div className="nova-developer-note" style={{display:"grid",gap:5}}>
                    <strong>{t.workspaceTitle}</strong>
                    <p>{({
                      ready: t.workspaceReady,
                      tested: t.workspaceTested,
                      failed: t.workspaceFailed,
                      published: t.workspacePublished,
                    })[item.proposed_plan.execution_workspace.status] || item.proposed_plan.execution_workspace.status}</p>
                    <p>{t.workspaceChanges}: {(item.proposed_plan.execution_workspace.preview?.changes || []).map(change => change.after?.name || change.resource).join("، ")}</p>
                    <p>{t.sourceChanges}: {item.proposed_plan.execution_workspace.preview?.source_files_changed ?? 0}</p>
                    <p>{t.workspaceSafety}</p>
                    <p className="nova-developer-meta">SHA-256: {item.proposed_plan.execution_workspace.snapshot_digest}</p>
                  </div>
                )}
                {item.test_report && (
                  <div className="nova-developer-note" style={{display:"grid",gap:5}}>
                    <strong>{t.testReport}: {item.test_report.passed ? t.testPassed : t.testFailed}</strong>
                    {(item.test_report.checks || []).map(check => <p key={check.name}>{check.passed ? "✓" : "✕"} {check.name}: {check.detail}</p>)}
                  </div>
                )}
                {item.test_report?.passed === true && !item.proposed_plan?.published_at && (
                  <div className="nova-developer-actions">
                    <button type="button" className="primary" disabled={Boolean(busy)} onClick={() => publishSandbox(item)}>
                      <ShieldCheck size={14}/>{busy === item.id + "publish" ? t.publishingSandbox : t.publishSandbox}
                    </button>
                  </div>
                )}
                {item.implementation_summary && <p className="nova-developer-meta">{item.implementation_summary}</p>}
                {item.status === "submitted" && (
                  <div className="nova-developer-actions">
                    <input aria-label={t.note} value={decisionNote} onChange={e => setDecisionNote(e.target.value)} placeholder={t.note} style={{flex:"1 1 180px",minWidth:0,padding:"9px",border:"1px solid var(--border,rgba(130,130,150,.25))",borderRadius:8,background:"var(--surface-2,transparent)",color:"inherit"}}/>
                    <button type="button" className="primary" disabled={Boolean(busy)} onClick={() => decide(item,"approve")}><Check size={14}/>{t.approve}</button>
                    <button type="button" disabled={Boolean(busy)} onClick={() => decide(item,"reject")}><XCircle size={14}/>{t.reject}</button>
                  </div>
                )}
              </article>
            ))}
          </div>
        )}
      </section>
    </section>
  );
}
