import React, { useCallback, useEffect, useState } from "react";
import {
  getSupportTickets, createSupportTicket, getDeveloperSection,
  getEmailConnections, connectEmailProvider, createCompanyExport,
} from "./services/api";

// Enterprise batch 8 (minimal): company-to-platform support tickets
// for every member; developer/infrastructure status, email
// integrations and data export for company admins only. The server
// enforces all of this regardless of what this UI shows; statuses
// such as not_configured / approved_not_provisioned are displayed
// exactly as reported, never dressed up as connected/provisioned.
const labels = {
  ar: {
    title: "الدعم والمنصة", subtitle: "تذاكر الدعم، حالة البنية التحتية، تكاملات البريد وتصدير البيانات",
    subject: "الموضوع", description: "الوصف", priority: "الأولوية", status: "الحالة",
    create: "فتح تذكرة دعم", refresh: "تحديث", empty: "لا توجد تذاكر بعد",
    developer: "قسم المطور والبنية التحتية", hosting: "نموذج الاستضافة",
    deployment: "حالة النشر", backup: "حالة النسخ الاحتياطي", hostname: "النطاق الفرعي",
    email: "تكاملات البريد (Outlook / Gmail)", connect: "بدء الربط",
    exportData: "تصدير بيانات الشركة (JSON)", error: "تعذر تنفيذ العملية",
    note: "حالات مثل not_configured تعني أن الإعداد الخارجي لم يكتمل بعد؛ لا يتم إنشاء أي اتصال أو نشر تلقائياً",
  },
  en: {
    title: "Support & Platform", subtitle: "Support tickets, infrastructure status, email integrations and data export",
    subject: "Subject", description: "Description", priority: "Priority", status: "Status",
    create: "Open support ticket", refresh: "Refresh", empty: "No tickets yet",
    developer: "Developer & infrastructure", hosting: "Hosting model",
    deployment: "Deployment status", backup: "Backup status", hostname: "Subdomain",
    email: "Email integrations (Outlook / Gmail)", connect: "Start connect",
    exportData: "Export company data (JSON)", error: "Could not complete the operation",
    note: "Statuses like not_configured mean external configuration is still required; nothing is connected or provisioned automatically",
  },
  fr: {
    title: "Support et plateforme", subtitle: "Tickets de support, infrastructure, intégrations e-mail et export des données",
    subject: "Sujet", description: "Description", priority: "Priorité", status: "Statut",
    create: "Ouvrir un ticket", refresh: "Actualiser", empty: "Aucun ticket",
    developer: "Développeur et infrastructure", hosting: "Modèle d'hébergement",
    deployment: "Statut de déploiement", backup: "Statut de sauvegarde", hostname: "Sous-domaine",
    email: "Intégrations e-mail (Outlook / Gmail)", connect: "Démarrer la connexion",
    exportData: "Exporter les données (JSON)", error: "Opération impossible",
    note: "Des statuts comme not_configured signifient qu'une configuration externe reste requise ; rien n'est connecté ni provisionné automatiquement",
  },
};

export default function PlatformWorkspace({ company, language = "en", userRole }) {
  const t = labels[language] || labels.en;
  const isAdmin = userRole === "company_admin";
  const [tickets, setTickets] = useState([]);
  const [developer, setDeveloper] = useState(null);
  const [connections, setConnections] = useState([]);
  const [form, setForm] = useState({ subject: "", description: "", priority: "normal" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    if (!company?.id) return;
    try {
      setTickets(await getSupportTickets(company.id));
      if (isAdmin) {
        setDeveloper(await getDeveloperSection(company.id));
        setConnections(await getEmailConnections(company.id));
      }
    } catch (err) {
      setError(err.message || t.error);
    }
  }, [company, isAdmin, t.error]);

  useEffect(() => { load(); }, [load]);

  async function run(action) {
    setBusy(true); setError("");
    try { await action(); await load(); }
    catch (err) { setError(err.message || t.error); }
    finally { setBusy(false); }
  }

  return (
    <section>
      <h2>{t.title}</h2>
      <p>{t.subtitle}</p>
      <p>{t.note}</p>
      {error && <p role="alert">{error}</p>}

      <h3>{t.create}</h3>
      <label>{t.subject}
        <input value={form.subject}
          onChange={(e) => setForm({ ...form, subject: e.target.value })} />
      </label>
      <label>{t.description}
        <textarea value={form.description}
          onChange={(e) => setForm({ ...form, description: e.target.value })} />
      </label>
      <label>{t.priority}
        <select value={form.priority}
          onChange={(e) => setForm({ ...form, priority: e.target.value })}>
          {["low", "normal", "high", "urgent"].map((p) => (
            <option key={p} value={p}>{p}</option>))}
        </select>
      </label>
      <button disabled={busy || form.subject.length < 3 || form.description.length < 3}
        onClick={() => run(async () => {
          await createSupportTicket(company.id, form);
          setForm({ subject: "", description: "", priority: "normal" });
        })}>{t.create}</button>
      <button disabled={busy} onClick={load}>{t.refresh}</button>

      {tickets.length === 0 ? <p>{t.empty}</p> : (
        <table>
          <thead><tr><th>{t.subject}</th><th>{t.priority}</th><th>{t.status}</th></tr></thead>
          <tbody>
            {tickets.map((ticket) => (
              <tr key={ticket.id}>
                <td>{ticket.subject}</td><td>{ticket.priority}</td><td>{ticket.status}</td>
              </tr>))}
          </tbody>
        </table>
      )}

      {isAdmin && developer && (
        <>
          <h3>{t.developer}</h3>
          <dl>
            <dt>{t.hostname}</dt><dd>{developer.identity.hostname || "—"}</dd>
            <dt>{t.hosting}</dt><dd>{developer.infrastructure.hosting_model}</dd>
            <dt>{t.deployment}</dt><dd>{developer.infrastructure.deployment_status}</dd>
            <dt>{t.backup}</dt><dd>{developer.infrastructure.backup_status}</dd>
          </dl>
          <h3>{t.email}</h3>
          <ul>
            {connections.map((row) => (
              <li key={row.provider}>
                {row.provider}: {row.status}
                <button disabled={busy}
                  onClick={() => run(async () => {
                    const result = await connectEmailProvider(company.id, row.provider);
                    if (result.authorize_url) window.location.assign(result.authorize_url);
                  })}>{t.connect}</button>
              </li>))}
          </ul>
          <button disabled={busy}
            onClick={() => run(async () => {
              const result = await createCompanyExport(company.id);
              const blob = new Blob([JSON.stringify(result.bundle, null, 2)],
                { type: "application/json" });
              const url = URL.createObjectURL(blob);
              const link = document.createElement("a");
              link.href = url;
              link.download = "nova-company-export.json";
              link.click();
              URL.revokeObjectURL(url);
            })}>{t.exportData}</button>
        </>
      )}
    </section>
  );
}
