import { useCallback, useEffect, useState } from "react";
import { Database, HardDrive, RefreshCw, Save, ShieldCheck } from "lucide-react";
import {
  getCompanyInfrastructureProfile,
  saveCompanyInfrastructureProfile,
  getCompanyInfrastructureConnector,
  enrollCompanyInfrastructureConnector,
  revokeCompanyInfrastructureConnector,
  getCompanyInfrastructurePlans,
  createCompanyInfrastructurePlan,
  getCompanyInfrastructureExecutions,
  requestCompanyInfrastructureExecution,
  approveCompanyInfrastructureExecution,
  runCompanyInfrastructureExecution,
} from "./services/api";

const translations = {
  ar: {
    connectorStale: "الاتصال متأخر — تحقق من خادم الشركة",
    connectorRevokedStatus: "تم إلغاء الموصل",
    connectorTitle: "موصل البنية التحتية",
    connectorIntro: "موصل صادر فقط يرسل حالة API ونسخ قاعدة البيانات الاحتياطية المشفرة. لا يملك أوامر Shell أو SQL ولا يغيّر الخادم.",
    connectorEnroll: "إنشاء رمز اتصال",
    connectorRotate: "تدوير رمز الاتصال",
    connectorRevoke: "إلغاء الاتصال",
    connectorActive: "الموصل مسجل",
    connectorPending: "بانتظار أول إشارة اتصال",
    connectorMissing: "لم يتم تسجيل موصل",
    connectorHealth: "حالة API",
    connectorBackup: "حالة النسخ الاحتياطي",
    connectorHeartbeat: "آخر اتصال",
    connectorTokenTitle: "رمز الموصل — يظهر مرة واحدة فقط",
    connectorTokenNotice: "انسخ الرمز الآن وضعه في ملف .env على خادم الشركة. لن تتمكن NOVA من عرضه مرة أخرى.",
    connectorTokenEnv: "NOVA_INFRA_CONNECTOR_TOKEN",
    connectorOwner: "إدارة رمز الموصل متاحة لمدير الشركة أو الموظف المفوض بصلاحية التعديل في قسم البنية التحتية.",
    viewOnly: "يمكنك الاطلاع على الإعدادات والحالة. التعديل يتطلب صلاحية التعديل في قسم البنية التحتية.",
    health: { healthy: "سليم", degraded: "متدهور", unavailable: "غير متاح", unknown: "غير معروف" },
    backupState: { current: "حديث", missing: "غير موجود", failed: "قديم أو فاشل", unknown: "غير معروف" },
    connectorError: "تعذر إدارة موصل البنية التحتية.",
    plansTitle: "خطط تجهيز البنية التحتية", planCreate: "إنشاء خطة قراءة فقط", planCreating: "جارٍ إعداد الخطة...", planEmpty: "لا توجد خطط بعد.", planDigest: "بصمة الخطة", planCost: "التكلفة غير متاحة حالياً — لا يوجد اتصال بمزود سحابي ولا إذن بالإنفاق.", planScope: "النطاق", planNoApply: "هذه خطة مراجعة فقط. لا تنشئ خادماً ولا تنقل بيانات ولا تنفذ تغييرات.", planCreated: "تم إنشاء خطة المراجعة.", executionTitle: "تنفيذ تجهيز البنية التحتية", executionRequest: "طلب تجهيز قائمة التنفيذ", executionApprove: "موافقة مدير آخر", executionRun: "إعداد قائمة التجهيز", executionPending: "بانتظار موافقة مدير آخر", executionApproved: "تمت الموافقة", executionPrepared: "قائمة التجهيز جاهزة", executionNotice: "هذه المرحلة تُعد قائمة فقط؛ لا تتصل بالخادم ولا تنشئ موارد ولا تنفق أموالاً.",
    title: "استضافة بيانات الشركة",
    intro: "اختر أحد نماذج NOVA الثلاثة. الحفظ يسجل سياسة الشركة فقط؛ إنشاء البنية السحابية أو نقل البيانات يحتاجان إعداداً وتفويضاً منفصلين.",
    mode: "نموذج الاستضافة",
    region: "الدولة أو المنطقة",
    regionPlaceholder: "مثال: الإمارات العربية المتحدة",
    data: "فئات البيانات التي تريد إبقاءها تحت سيطرتك",
    backup: "سياسة النسخ الاحتياطي",
    encryption: "سياسة التشفير",
    save: "حفظ التفضيلات",
    saving: "جارٍ الحفظ...",
    refresh: "تحديث",
    owner: "تغيير هذه الإعدادات متاح لمدير الشركة أو الموظف المفوض بصلاحية التعديل في قسم البنية التحتية.",
    notice: "تم حفظ التفضيلات. لم يتم الاتصال بأي خادم ولم تتغير بيانات الإنتاج.",
    error: "تعذر تحميل أو حفظ التفضيلات.",
    notConfigured: "لم تُحدد تفضيلات الاستضافة بعد.",
    status: "الحالة",
    planning: "قيد التخطيط — لا يوجد خادم متصل",
    modes: {
      cloud_hosted: "NOVA Cloud — الاستضافة السحابية المُدارة من NOVA",
      customer_hosted: "Private Cloud — سحابة خاصة تديرها الشركة",
      hybrid: "Hybrid Cloud — توزيع الخدمات والبيانات بين NOVA وسحابة الشركة",
    },
    backups: {
      provider_managed: "يديرها مزود الاستضافة",
      customer_managed: "تديرها الشركة",
      encrypted_daily: "نسخ يومية مشفرة",
      hybrid: "نسخ احتياطي هجين",
    },
    encryptionModes: {
      provider_managed: "مفاتيح التشفير لدى مزود الخدمة",
      customer_managed_key: "مفاتيح التشفير لدى الشركة",
      hybrid: "تشفير هجين",
    },
    dataClasses: {
      business_records: "سجلات الأعمال",
      employee_records: "بيانات الموظفين",
      financial_records: "البيانات المالية",
      supplier_records: "بيانات الموردين",
      customer_records: "بيانات العملاء",
      documents: "الملفات والمستندات",
      audit_logs: "سجلات التدقيق",
    },
  },
  en: {
    connectorStale: "Heartbeat is stale — check the company server",
    connectorRevokedStatus: "Connector revoked",
    connectorTitle: "Infrastructure connector",
    connectorIntro: "An outbound-only monitor that reports API health and encrypted database-backup freshness. It has no Shell or SQL commands and cannot change the server.",
    connectorEnroll: "Create connector token",
    connectorRotate: "Rotate connector token",
    connectorRevoke: "Revoke connector",
    connectorActive: "Connector enrolled",
    connectorPending: "Waiting for first heartbeat",
    connectorMissing: "No connector enrolled",
    connectorHealth: "API health",
    connectorBackup: "Backup status",
    connectorHeartbeat: "Last heartbeat",
    connectorTokenTitle: "Connector token — shown once only",
    connectorTokenNotice: "Copy this token now and place it in the company server's .env file. NOVA cannot show it again.",
    connectorTokenEnv: "NOVA_INFRA_CONNECTOR_TOKEN",
    connectorOwner: "Connector tokens can be managed by the company admin or a member with infrastructure edit access.",
    viewOnly: "You can view settings and status. Editing requires infrastructure module write access.",
    health: { healthy: "Healthy", degraded: "Degraded", unavailable: "Unavailable", unknown: "Unknown" },
    backupState: { current: "Current", missing: "Missing", failed: "Stale or failed", unknown: "Unknown" },
    connectorError: "Could not manage the infrastructure connector.",
    plansTitle: "Infrastructure deployment plans", planCreate: "Create read-only plan", planCreating: "Preparing plan...", planEmpty: "No plans yet.", planDigest: "Plan digest", planCost: "Cost unavailable — no cloud provider is connected and no spending is authorized.", planScope: "Scope", planNoApply: "Review-only plan. It does not create servers, move data or apply changes.", planCreated: "Review plan created.", executionTitle: "Infrastructure preparation", executionRequest: "Request preparation checklist", executionApprove: "Approve as a different admin", executionRun: "Prepare checklist", executionPending: "Awaiting approval from another admin", executionApproved: "Approved", executionPrepared: "Checklist prepared", executionNotice: "This stage prepares a checklist only. It does not contact servers, create resources or spend money.",
    title: "Company data hosting",
    intro: "Choose one of NOVA’s three hosting models. Saving records company policy only; cloud provisioning and data migration require separate setup and authorization.",
    mode: "Hosting model",
    region: "Country or region",
    regionPlaceholder: "Example: United Arab Emirates",
    data: "Data classes you want to keep under your control",
    backup: "Backup policy",
    encryption: "Encryption policy",
    save: "Save preferences",
    saving: "Saving...",
    refresh: "Refresh",
    owner: "The company admin or a member with infrastructure edit access can change these settings.",
    notice: "Preferences saved. No server was connected and no production data was changed.",
    error: "Could not load or save the preferences.",
    notConfigured: "Hosting preferences have not been configured.",
    status: "Status",
    planning: "Planning — no server connected",
    modes: {
      cloud_hosted: "NOVA Cloud — managed cloud operated by NOVA",
      customer_hosted: "Private Cloud — dedicated cloud environment controlled by the company",
      hybrid: "Hybrid Cloud — split services and data between NOVA and the company cloud",
    },
    backups: {
      provider_managed: "Managed by hosting provider",
      customer_managed: "Managed by the company",
      encrypted_daily: "Encrypted daily backups",
      hybrid: "Hybrid backups",
    },
    encryptionModes: {
      provider_managed: "Encryption keys managed by provider",
      customer_managed_key: "Encryption keys managed by company",
      hybrid: "Hybrid encryption",
    },
    dataClasses: {
      business_records: "Business records",
      employee_records: "Employee records",
      financial_records: "Financial records",
      supplier_records: "Supplier records",
      customer_records: "Customer records",
      documents: "Files and documents",
      audit_logs: "Audit logs",
    },
  },
  fr: {
    connectorStale: "Signal en retard — vérifiez le serveur de l’entreprise",
    connectorRevokedStatus: "Connecteur révoqué",
    connectorTitle: "Connecteur d’infrastructure",
    connectorIntro: "Un moniteur sortant uniquement qui signale l’état de l’API et la fraîcheur des sauvegardes chiffrées. Aucun accès Shell ou SQL, aucune modification du serveur.",
    connectorEnroll: "Créer un jeton",
    connectorRotate: "Renouveler le jeton",
    connectorRevoke: "Révoquer le connecteur",
    connectorActive: "Connecteur enregistré",
    connectorPending: "En attente du premier signal",
    connectorMissing: "Aucun connecteur enregistré",
    connectorHealth: "État de l’API",
    connectorBackup: "État des sauvegardes",
    connectorHeartbeat: "Dernier signal",
    connectorTokenTitle: "Jeton du connecteur — affiché une seule fois",
    connectorTokenNotice: "Copiez ce jeton maintenant dans le fichier .env du serveur de l’entreprise. NOVA ne pourra plus l’afficher.",
    connectorTokenEnv: "NOVA_INFRA_CONNECTOR_TOKEN",
    connectorOwner: "Le jeton peut être géré par l’administrateur de l’entreprise ou un membre disposant du droit de modification du module Infrastructure.",
    viewOnly: "Vous pouvez consulter les paramètres et l’état. La modification nécessite le droit d’écriture du module Infrastructure.",
    health: { healthy: "Opérationnel", degraded: "Dégradé", unavailable: "Indisponible", unknown: "Inconnu" },
    backupState: { current: "À jour", missing: "Absent", failed: "Ancien ou en échec", unknown: "Inconnu" },
    connectorError: "Impossible de gérer le connecteur d’infrastructure.",
    plansTitle: "Plans de déploiement de l’infrastructure", planCreate: "Créer un plan en lecture seule", planCreating: "Préparation du plan...", planEmpty: "Aucun plan pour le moment.", planDigest: "Empreinte du plan", planCost: "Coût indisponible — aucun fournisseur cloud n’est connecté et aucune dépense n’est autorisée.", planScope: "Portée", planNoApply: "Plan de revue uniquement. Aucun serveur créé, aucune donnée déplacée, aucun changement appliqué.", planCreated: "Plan de revue créé.", executionTitle: "Préparation de l’infrastructure", executionRequest: "Demander la liste de préparation", executionApprove: "Approuver comme autre administrateur", executionRun: "Préparer la liste", executionPending: "En attente de l’approbation d’un autre administrateur", executionApproved: "Approuvé", executionPrepared: "Liste préparée", executionNotice: "Cette étape prépare uniquement une liste. Aucun serveur n’est contacté, aucune ressource créée et aucune dépense engagée.",
    title: "Hébergement des données de l’entreprise",
    intro: "Choisissez l’un des trois modèles d’hébergement NOVA. L’enregistrement définit la politique uniquement ; le provisionnement et la migration exigent une configuration et une autorisation distinctes.",
    mode: "Mode d’hébergement",
    region: "Pays ou région",
    regionPlaceholder: "Exemple : Émirats arabes unis",
    data: "Catégories de données à garder sous votre contrôle",
    backup: "Politique de sauvegarde",
    encryption: "Politique de chiffrement",
    save: "Enregistrer les préférences",
    saving: "Enregistrement...",
    refresh: "Actualiser",
    owner: "L’administrateur de l’entreprise ou un membre disposant du droit d’écriture du module Infrastructure peut modifier ces paramètres.",
    notice: "Préférences enregistrées. Aucun serveur n’a été connecté et aucune donnée de production n’a été modifiée.",
    error: "Impossible de charger ou d’enregistrer les préférences.",
    notConfigured: "Les préférences d’hébergement ne sont pas encore configurées.",
    status: "État",
    planning: "Planification — aucun serveur connecté",
    modes: {
      cloud_hosted: "NOVA Cloud — cloud géré par NOVA",
      customer_hosted: "Private Cloud — environnement cloud privé contrôlé par l’entreprise",
      hybrid: "Hybrid Cloud — répartition des services et données entre NOVA et le cloud client",
    },
    backups: {
      provider_managed: "Géré par le fournisseur",
      customer_managed: "Géré par l’entreprise",
      encrypted_daily: "Sauvegardes quotidiennes chiffrées",
      hybrid: "Sauvegardes hybrides",
    },
    encryptionModes: {
      provider_managed: "Clés gérées par le fournisseur",
      customer_managed_key: "Clés gérées par l’entreprise",
      hybrid: "Chiffrement hybride",
    },
    dataClasses: {
      business_records: "Données métier",
      employee_records: "Données des employés",
      financial_records: "Données financières",
      supplier_records: "Données fournisseurs",
      customer_records: "Données clients",
      documents: "Fichiers et documents",
      audit_logs: "Journaux d’audit",
    },
  },
};

const dataKeys = [
  "business_records", "employee_records", "financial_records",
  "supplier_records", "customer_records", "documents", "audit_logs",
];

const defaults = {
  deployment_mode: "cloud_hosted",
  data_region: "",
  data_classes: [],
  backup_mode: "provider_managed",
  encryption_mode: "provider_managed",
};

export default function InfrastructurePreferencesPanel({ company, language = "ar", readOnly = false }) {
  const t = translations[language] || translations.en;
  const rtl = language === "ar";
  const [form, setForm] = useState(defaults);
  const [configured, setConfigured] = useState(false);
  const [canManage, setCanManage] = useState(false);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [connector, setConnector] = useState({ configured: false });
  const [connectorToken, setConnectorToken] = useState("");
  const [connectorBusy, setConnectorBusy] = useState(false);
  const [plans, setPlans] = useState([]);
  const [executions, setExecutions] = useState([]);
  const [planBusy, setPlanBusy] = useState(false);
  const [executionBusy, setExecutionBusy] = useState(false);

  const load = useCallback(async () => {
    if (!company?.id) return;
    setLoading(true);
    setError("");
    setConnectorToken("");
    try {
      const [result, connectorResult, plansResult, executionsResult] = await Promise.all([
        getCompanyInfrastructureProfile(company.id),
        getCompanyInfrastructureConnector(company.id),
        getCompanyInfrastructurePlans(company.id),
        getCompanyInfrastructureExecutions(company.id),
      ]);
      setConfigured(Boolean(result?.configured));
      setCanManage(!readOnly && Boolean(result?.can_manage && connectorResult?.can_manage));
      setConnector(connectorResult || { configured: false });
      setPlans(Array.isArray(plansResult) ? plansResult : []);
      setExecutions(Array.isArray(executionsResult) ? executionsResult : []);
      setForm({
        deployment_mode: result?.deployment_mode || defaults.deployment_mode,
        data_region: result?.data_region || "",
        data_classes: Array.isArray(result?.data_classes) ? result.data_classes : [],
        backup_mode: result?.backup_mode || defaults.backup_mode,
        encryption_mode: result?.encryption_mode || defaults.encryption_mode,
      });
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setLoading(false);
    }
  }, [company?.id, t.error, readOnly]);

  useEffect(() => { load(); }, [load]);

  function toggleDataClass(key) {
    setForm(current => ({
      ...current,
      data_classes: current.data_classes.includes(key)
        ? current.data_classes.filter(value => value !== key)
        : [...current.data_classes, key],
    }));
  }

  async function manageConnector(action) {
    if (readOnly || !company?.id) return;
    setConnectorBusy(true);
    setError("");
    setNotice("");
    try {
      if (action === "revoke") {
        const result = await revokeCompanyInfrastructureConnector(company.id);
        setConnector({ configured: true, ...result.connector });
        setConnectorToken("");
        setNotice(t.connectorRevoke);
      } else {
        const result = await enrollCompanyInfrastructureConnector(company.id);
        setConnector({ configured: true, ...result.connector });
        setConnectorToken(result.token || "");
        setNotice(result.notice || t.connectorTokenNotice);
      }
    } catch (err) {
      setError(err.message || t.connectorError);
    } finally {
      setConnectorBusy(false);
    }
  }


  async function createPlan() {
    if (readOnly || !company?.id) return;
    setPlanBusy(true);
    setError("");
    setNotice("");
    try {
      const created = await createCompanyInfrastructurePlan(company.id, "production");
      setPlans(current => [created, ...current.filter(item => item.id !== created.id)]);
      setNotice(t.planCreated);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setPlanBusy(false);
    }
  }

  async function manageExecution(action, planOrExecution) {
    if (readOnly || !company?.id) return;
    setExecutionBusy(true);
    setError("");
    setNotice("");
    try {
      let result;
      if (action === "request") {
        result = await requestCompanyInfrastructureExecution(company.id, planOrExecution.id, planOrExecution.plan_digest);
      } else if (action === "approve") {
        result = await approveCompanyInfrastructureExecution(company.id, planOrExecution.id);
      } else {
        result = await runCompanyInfrastructureExecution(company.id, planOrExecution.id);
      }
      setExecutions(current => [result, ...current.filter(item => item.id !== result.id)]);
      setNotice(t.executionNotice);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setExecutionBusy(false);
    }
  }

  async function save() {
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const result = await saveCompanyInfrastructureProfile(company.id, {
        ...form,
        data_region: form.data_region.trim() || null,
      });
      setConfigured(Boolean(result?.configured));
      setNotice(t.notice);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="nova-infra-preferences" dir={rtl ? "rtl" : "ltr"}>
      <style>{`
        .nova-infra-preferences{display:grid;gap:12px;border:1px solid var(--border,rgba(130,130,150,.2));border-radius:13px;padding:16px;background:var(--surface,transparent);color:var(--text-primary,var(--text,inherit));font-size:13px;min-width:0}
        .nova-infra-head{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
        .nova-infra-title{display:flex;align-items:center;gap:9px}.nova-infra-title h3{font-size:14px;margin:0}
        .nova-infra-preferences p{margin:0;line-height:1.65;color:var(--muted,#888)}
        .nova-infra-preferences label{display:grid;gap:5px;font-weight:600}
        .nova-infra-preferences select,.nova-infra-preferences input{width:100%;box-sizing:border-box;border:1px solid var(--border,rgba(130,130,150,.25));border-radius:8px;padding:9px;background:var(--surface-2,transparent);color:inherit;font:inherit}
        .nova-infra-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
        .nova-infra-checks{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
        .nova-infra-checks label{display:flex;align-items:center;gap:8px;font-weight:400}
        .nova-infra-checks input{width:auto}
        .nova-infra-preferences button{border:1px solid var(--border,rgba(130,130,150,.25));background:var(--surface,transparent);color:inherit;border-radius:8px;padding:9px 12px;display:inline-flex;align-items:center;gap:7px;cursor:pointer;font:inherit}
        .nova-infra-preferences button.primary{background:var(--accent,#7865dc);border-color:var(--accent,#7865dc);color:white}
        .nova-infra-preferences button:disabled{opacity:.55;cursor:wait}
        .nova-infra-status{font-size:11px;padding:4px 8px;border-radius:7px;background:var(--surface-2,rgba(120,120,140,.1))}
        .nova-infra-error{color:#c94b4b}.nova-infra-success{color:#239c70}
        @media(max-width:650px){.nova-infra-preferences{padding:12px}.nova-infra-grid,.nova-infra-checks{grid-template-columns:1fr}}
      `}</style>
      <div className="nova-infra-head">
        <div className="nova-infra-title">
          <Database size={19}/>
          <h3>{t.title}</h3>
          <span className="nova-infra-status">{configured ? t.planning : t.notConfigured}</span>
        </div>
        <button type="button" onClick={load} disabled={loading}><RefreshCw size={14}/>{t.refresh}</button>
      </div>
      <p>{t.intro}</p>
      <div className="nova-infra-grid">
        <label>{t.mode}
          <select disabled={!canManage || loading} value={form.deployment_mode} onChange={e => setForm(current => ({ ...current, deployment_mode: e.target.value }))}>
            {Object.entries(t.modes).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
        <div className="nova-infra-mode-explainer" style={{gridColumn:"1 / -1",border:"1px solid var(--border,rgba(130,130,150,.2))",borderRadius:9,padding:11,display:"grid",gap:6}}>
          <strong>{form.deployment_mode === "cloud_hosted" ? "NOVA Cloud" : form.deployment_mode === "customer_hosted" ? "Private Cloud" : "Hybrid Cloud"}</strong>
          <p>{form.deployment_mode === "cloud_hosted"
            ? (language === "ar" ? "تدير NOVA التطبيق والبنية السحابية. تظل بيانات الشركة ضمن نطاق صلاحياتها وعزل المستأجرين. توافر منطقة فعلية أو بيئة مخصصة يعتمد على خطة الاستضافة." : "NOVA operates the application and cloud infrastructure. Company records remain protected by tenant authorization boundaries. Dedicated regions and isolation tiers depend on the hosting plan.")
            : form.deployment_mode === "customer_hosted"
              ? (language === "ar" ? "تعمل قاعدة البيانات والتطبيق والملفات في بيئة سحابية تملكها أو تستأجرها الشركة. يتطلب ذلك تجهيز الخادم ونشر حزمة NOVA Self-Hosted؛ الموصل الحالي يراقب الحالة فقط ولا ينشئ الخادم." : "The database, application and files run in a cloud account controlled by the company. This requires provisioning a server and deploying NOVA Self-Hosted; the current connector monitors status only and does not create infrastructure.")
              : (language === "ar" ? "تُبقى مكونات مختارة في NOVA وتُنقل مكونات أخرى إلى بيئة الشركة وفق تصميم تكامل معتمد. لم تُفعّل بعد مزامنة البيانات أو توزيع قواعد البيانات تلقائياً." : "Selected components remain on NOVA while others run in the company environment under an approved integration design. Automatic data synchronization and database partitioning are not enabled yet.")}</p>
        </div>
        <label>{t.region}
          <input disabled={!canManage || loading} value={form.data_region} maxLength={100} onChange={e => setForm(current => ({ ...current, data_region: e.target.value }))} placeholder={t.regionPlaceholder}/>
        </label>
        <label>{t.backup}
          <select disabled={!canManage || loading} value={form.backup_mode} onChange={e => setForm(current => ({ ...current, backup_mode: e.target.value }))}>
            {Object.entries(t.backups).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
        <label>{t.encryption}
          <select disabled={!canManage || loading} value={form.encryption_mode} onChange={e => setForm(current => ({ ...current, encryption_mode: e.target.value }))}>
            {Object.entries(t.encryptionModes).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
        <div style={{gridColumn:"1 / -1",display:"grid",gap:8}}>
          <strong>{t.data}</strong>
          <div className="nova-infra-checks">
            {dataKeys.map(key => (
              <label key={key}>
                <input type="checkbox" disabled={!canManage || loading} checked={form.data_classes.includes(key)} onChange={() => toggleDataClass(key)}/>
                {t.dataClasses[key]}
              </label>
            ))}
          </div>
        </div>
        <div style={{gridColumn:"1 / -1",display:"flex",gap:8,alignItems:"center",flexWrap:"wrap"}}>
          <button className="primary" type="button" onClick={save} disabled={!canManage || saving || loading || !company?.id}>
            <Save size={14}/>{saving ? t.saving : t.save}
          </button>
          <span className="nova-infra-status">{canManage ? t.owner : t.viewOnly}</span>
          <span className="nova-infra-status"><ShieldCheck size={13} style={{display:"inline",verticalAlign:"middle",marginInlineEnd:4}}/>{t.owner}</span>
        </div>
      </div>
      <div className="nova-infra-connector" style={{display:"grid",gap:8,borderTop:"1px solid var(--border,rgba(130,130,150,.2))",paddingTop:12}}>
        <strong>{t.connectorTitle}</strong>
        <p>{t.connectorIntro}</p>
        <div className="nova-infra-status">
          {connector?.configured
            ? (connector.status === "revoked"
                ? t.connectorRevokedStatus
                : (!connector.last_heartbeat_at
                    ? t.connectorPending
                    : (Date.now() - new Date(connector.last_heartbeat_at).getTime() > 60 * 60 * 1000
                        ? t.connectorStale
                        : t.connectorActive)))
            : t.connectorMissing}
        </div>
        {connector?.configured && <>
          <div className="nova-infra-grid">
            <span>{t.connectorHealth}: <strong>{t.health?.[connector.health_status] || t.health.unknown}</strong></span>
            <span>{t.connectorBackup}: <strong>{t.backupState?.[connector.backup_status] || t.backupState.unknown}</strong></span>
            <span style={{gridColumn:"1 / -1"}}>{t.connectorHeartbeat}: {connector.last_heartbeat_at ? new Date(connector.last_heartbeat_at).toLocaleString() : "—"}</span>
          </div>
        </>}
        <div style={{display:"flex",gap:8,flexWrap:"wrap"}}>
          <button type="button" className="primary" onClick={() => manageConnector("enroll")} disabled={!canManage || connectorBusy || !configured || !["customer_hosted", "hybrid"].includes(form.deployment_mode)}>
            <ShieldCheck size={14}/>{connector?.configured ? t.connectorRotate : t.connectorEnroll}
          </button>
          {connector?.configured && connector.status === "active" &&
            <button type="button" onClick={() => manageConnector("revoke")} disabled={!canManage || connectorBusy}>{t.connectorRevoke}</button>}
        </div>
        {canManage && <span className="nova-infra-status">{t.connectorOwner}</span>}
        {connectorToken && <div style={{display:"grid",gap:6}}>
          <strong>{t.connectorTokenTitle}</strong>
          <p>{t.connectorTokenNotice}</p>
          <label>{t.connectorTokenEnv}
            <input readOnly value={connectorToken} onFocus={e => e.target.select()} />
          </label>
          <code style={{fontSize:11,overflowWrap:"anywhere"}}>NOVA_INFRA_CONNECTOR_TOKEN={connectorToken}</code>
        </div>}
      </div>

      <div className="nova-infra-plans" style={{display:"grid",gap:9,borderTop:"1px solid var(--border,rgba(130,130,150,.2))",paddingTop:12}}>
        <div className="nova-infra-head">
          <strong>{t.plansTitle}</strong>
          <button type="button" className="primary" onClick={createPlan} disabled={!canManage || !configured || planBusy || loading}>
            <ShieldCheck size={14}/>{planBusy ? t.planCreating : t.planCreate}
          </button>
        </div>
        <p>{t.planNoApply}</p>
        {!plans.length && <span className="nova-infra-status">{t.planEmpty}</span>}
        {plans.map(plan => {
          const execution = executions.find(item => item.plan_id === plan.id);
          return (
            <article key={plan.id} style={{display:"grid",gap:6,border:"1px solid var(--border,rgba(130,130,150,.2))",borderRadius:9,padding:10}}>
              <div className="nova-infra-head">
                <strong>{plan.environment_name} · {plan.provider_key}</strong>
                <span className="nova-infra-status">{plan.status}</span>
              </div>
              <span>{t.planDigest}: <code style={{overflowWrap:"anywhere"}}>{plan.plan_digest}</code></span>
              <p>{plan.plan?.scope || t.planNoApply}</p>
              <p>{t.planCost}</p>
              <span className="nova-infra-status">{t.planScope}: {(plan.plan?.resources || []).map(item => item.key).join(" · ")}</span>
              {plan.provider_key === "manual_private_cloud" && !execution && (
                <button type="button" onClick={() => manageExecution("request", plan)} disabled={!canManage || executionBusy}>
                  {t.executionRequest}
                </button>
              )}
              {execution && <>
                <div className="nova-infra-head">
                  <strong>{t.executionTitle}</strong>
                  <span className="nova-infra-status">{execution.status}</span>
                </div>
                {execution.status === "awaiting_approval" && canManage &&
                  <button type="button" onClick={() => manageExecution("approve", execution)} disabled={executionBusy}>{t.executionApprove}</button>}
                {execution.status === "approved" && canManage &&
                  <button type="button" className="primary" onClick={() => manageExecution("run", execution)} disabled={executionBusy}>{t.executionRun}</button>}
                {execution.status === "prepared" && <span className="nova-infra-status">{t.executionPrepared}</span>}
                {execution.status === "awaiting_approval" && <p>{t.executionPending}</p>}
                {execution.result?.checklist?.length > 0 && <ul style={{margin:"4px 0",paddingInlineStart:20}}>
                  {execution.result.checklist.map((item, index) => <li key={item.resource + index}>{item.resource}: {item.check}</li>)}
                </ul>}
              </>}
            </article>
          );
        })}
        {!canManage && <span className="nova-infra-status">{t.viewOnly}</span>}
      </div>
      {error && <p className="nova-infra-error" role="alert">{error}</p>}
      {notice && <p className="nova-infra-success" role="status">{notice}</p>}
    </section>
  );
}
