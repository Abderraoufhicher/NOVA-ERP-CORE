import { useCallback, useEffect, useState } from "react";
import { Building2, Plus, RefreshCw, Users, ClipboardList, AlertCircle, CheckCircle2 } from "lucide-react";
import {
  getProjects,
  createProject,
  updateProject,
  assignProjectMember,
  updateProjectMember,
  createPurchaseRequest,
  getProjectMembers,
  getProjectCostSummary,
  getProjectEligibleMembers,
} from "./services/api";

const copy = {
  ar: {
    title: "إدارة المشاريع", subtitle: "المشاريع والفرق وطلبات المواد المرتبطة بها",
    newProject: "مشروع جديد", code: "رمز المشروع", name: "اسم المشروع",
    description: "الوصف", status: "الحالة", create: "إنشاء المشروع", edit: "تعديل المشروع", save: "حفظ التعديلات", closeMember: "إلغاء الإسناد", budget: "الميزانية", currency: "العملة", startDate: "تاريخ البداية", endDate: "تاريخ النهاية",
    planned: "مخطط", active: "نشط", on_hold: "متوقف مؤقتاً",
    completed: "مكتمل", cancelled: "ملغى", team: "فريق المشروع",
    employee: "الموظف", role: "الدور في المشروع", assign: "إضافة إلى الفريق",
    project_manager: "مدير المشروع", project_engineer: "مهندس المشروع",
    site_supervisor: "مشرف الموقع", project_member: "عضو فريق", project_viewer: "مشاهد",
    request: "طلب مواد للمشروع", item: "المادة المطلوبة", quantity: "الكمية",
    unit: "الوحدة", send: "إرسال طلب الشراء", empty: "لا توجد مشاريع بعد",
    loading: "جارٍ التحميل...", refresh: "تحديث", success: "تم حفظ العملية بنجاح",
    error: "تعذر تنفيذ العملية", select: "اختر مشروعاً", noMembers: "لا تتوفر قائمة الموظفين لهذا الحساب", costSummary: "ملخص المشتريات", committed: "التزامات أوامر الشراء", received: "قيمة المواد المستلمة", basisNote: "قيمة الاستلام محسوبة من الكميات المقبولة في محاضر الاستلام المرحلة × سعر بند أمر الشراء. لا تشمل الخصومات والضرائب والشحن وتسويات فواتير الموردين، وليست التكلفة المحاسبية النهائية.", teamEmpty: "لا يوجد أعضاء معينون بعد",
  },
  en: {
    title: "Projects", subtitle: "Projects, teams and linked material requests",
    newProject: "New project", code: "Project code", name: "Project name",
    description: "Description", status: "Status", create: "Create project", edit: "Edit project", save: "Save changes", closeMember: "Remove from project", budget: "Budget", currency: "Currency", startDate: "Start date", endDate: "End date",
    planned: "Planned", active: "Active", on_hold: "On hold",
    completed: "Completed", cancelled: "Cancelled", team: "Project team",
    employee: "Employee", role: "Project role", assign: "Assign to project",
    project_manager: "Project manager", project_engineer: "Project engineer",
    site_supervisor: "Site supervisor", project_member: "Team member", project_viewer: "Viewer",
    request: "Request project materials", item: "Material description", quantity: "Quantity",
    unit: "Unit", send: "Send purchase request", empty: "No projects yet",
    loading: "Loading...", refresh: "Refresh", success: "Saved successfully",
    error: "The operation could not be completed", select: "Select a project",
    noMembers: "Employee directory is unavailable for this account", costSummary: "Purchasing overview", committed: "Committed purchase orders", received: "Received merchandise value", basisNote: "Receipt value uses accepted posted quantities × PO unit prices. It excludes order discounts, tax, freight and supplier-invoice adjustments; it is not final accounting cost.", teamEmpty: "No team members assigned yet",
  },
  fr: {
    title: "Projets", subtitle: "Projets, équipes et demandes de matériaux",
    newProject: "Nouveau projet", code: "Code du projet", name: "Nom du projet",
    description: "Description", status: "Statut", create: "Créer le projet", edit: "Modifier le projet", save: "Enregistrer", closeMember: "Retirer du projet", budget: "Budget", currency: "Devise", startDate: "Date de début", endDate: "Date de fin",
    planned: "Planifié", active: "Actif", on_hold: "En pause",
    completed: "Terminé", cancelled: "Annulé", team: "Équipe du projet",
    employee: "Employé", role: "Rôle", assign: "Affecter au projet",
    project_manager: "Chef de projet", project_engineer: "Ingénieur projet",
    site_supervisor: "Chef de chantier", project_member: "Membre", project_viewer: "Observateur",
    request: "Demander des matériaux", item: "Description du matériau", quantity: "Quantité",
    unit: "Unité", send: "Envoyer la demande d'achat", empty: "Aucun projet",
    loading: "Chargement...", refresh: "Actualiser", success: "Enregistré",
    error: "L'opération a échoué", select: "Choisir un projet",
    noMembers: "L'annuaire des employés n'est pas disponible", costSummary: "Aperçu des achats", committed: "Engagements des commandes", received: "Valeur des marchandises reçues", basisNote: "La valeur reçue utilise les quantités acceptées des réceptions validées × le prix unitaire du bon. Elle exclut remises, taxes, fret et ajustements de factures fournisseurs; ce n’est pas le coût comptable final.", teamEmpty: "Aucun membre affecté",
  },
};

export default function ProjectsWorkspace({ company, language = "en", currentUserRole, currentUserId }) {
  const t = copy[language] || copy.en;
  const companyId = company?.id;
  const canManage = ["company_admin", "procurement_manager"].includes(currentUserRole);
  const [projects, setProjects] = useState([]);
  const [members, setMembers] = useState([]);
  const [teamMembers, setTeamMembers] = useState([]);
  const [costSummary, setCostSummary] = useState(null);
  const [selectedId, setSelectedId] = useState("");
  const [form, setForm] = useState({ code: "", name: "", description: "", status: "planned", start_date: "", end_date: "", budget_amount: "", currency: company?.currency || "AED" });
  const [editForm, setEditForm] = useState({ code: "", name: "", description: "", status: "planned", start_date: "", end_date: "", budget_amount: "", currency: company?.currency || "AED" });
  const [assignment, setAssignment] = useState({ membership_id: "", project_role: "project_engineer" });
  const [material, setMaterial] = useState({ item_description: "", quantity: "1", unit: "pcs" });
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  const refresh = useCallback(async () => {
    if (!companyId) return;
    setError("");
    try {
      const data = await getProjects(companyId);
      setProjects(Array.isArray(data) ? data : []);
      if (!selectedId && data?.length) setSelectedId(data[0].id);
    } catch (err) {
      setError(err.message || t.error);
    }
    if (!selectedId) setMembers([]);
  }, [companyId, canManage, selectedId, t.error]);

  useEffect(() => { refresh(); }, [refresh]);

  useEffect(() => {
    if (!companyId || !selectedId) { setTeamMembers([]); setCostSummary(null); return; }
    getProjectMembers(companyId, selectedId).then(setTeamMembers).catch(() => setTeamMembers([]));
    getProjectCostSummary(companyId, selectedId).then(setCostSummary).catch(() => setCostSummary(null));
    getProjectEligibleMembers(companyId, selectedId).then(setMembers).catch(() => setMembers([]));
  }, [companyId, selectedId]);

  const selected = projects.find((project) => project.id === selectedId);

  useEffect(() => {
    if (!selected) return;
    setEditForm({
      code: selected.code || "",
      name: selected.name || "",
      description: selected.description || "",
      status: selected.status || "planned",
      start_date: selected.start_date || "",
      end_date: selected.end_date || "",
      budget_amount: selected.budget_amount == null ? "" : String(selected.budget_amount),
      currency: selected.currency || company?.currency || "AED",
    });
  }, [selectedId, selected?.updated_at]);
  const myProjectRole = teamMembers.find((member) => member.is_current_user)?.project_role;
  const canManageProject = canManage || myProjectRole === "project_manager";
  const canRequestMaterials = ["project_manager", "project_engineer", "site_supervisor"].includes(myProjectRole);

  async function submitProject(event) {
    event.preventDefault();
    setBusy(true); setError(""); setNotice("");
    try {
      const created = await createProject(companyId, form);
      setProjects((items) => [created, ...items]);
      setSelectedId(created.id);
      setForm({ code: "", name: "", description: "", status: "planned", start_date: "", end_date: "", budget_amount: "", currency: company?.currency || "AED" });
      setNotice(t.success);
    } catch (err) { setError(err.message || t.error); }
    finally { setBusy(false); }
  }

  async function submitProjectUpdate(event) {
    event.preventDefault();
    if (!selected) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const updated = await updateProject(companyId, selected.id, {
        code: editForm.code.trim() || null,
        name: editForm.name.trim(),
        description: editForm.description.trim() || null,
        status: editForm.status,
        start_date: editForm.start_date || null,
        end_date: editForm.end_date || null,
        budget_amount: editForm.budget_amount === "" ? null : Number(editForm.budget_amount),
        currency: editForm.currency,
      });
      setProjects((items) => items.map((item) => item.id === updated.id ? updated : item));
      setNotice(t.success);
    } catch (err) { setError(err.message || t.error); }
    finally { setBusy(false); }
  }

  async function changeProjectMemberRole(member, project_role) {
    if (!selected || !project_role || project_role === member.project_role) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await updateProjectMember(companyId, selected.id, member.id, { project_role });
      setTeamMembers(await getProjectMembers(companyId, selected.id));
      setNotice(t.success);
    } catch (err) { setError(err.message || t.error); }
    finally { setBusy(false); }
  }

  async function removeProjectMember(member) {
    if (!selected) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await updateProjectMember(companyId, selected.id, member.id, { is_active: false });
      const refreshed = await getProjectMembers(companyId, selected.id);
      setTeamMembers(refreshed);
      setNotice(t.success);
    } catch (err) { setError(err.message || t.error); }
    finally { setBusy(false); }
  }

  async function submitAssignment(event) {
    event.preventDefault();
    if (!selected) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await assignProjectMember(companyId, selected.id, assignment);
      const [updatedTeam, updatedEligible] = await Promise.all([
        getProjectMembers(companyId, selected.id),
        getProjectEligibleMembers(companyId, selected.id),
      ]);
      setTeamMembers(updatedTeam);
      setMembers(updatedEligible);
      setAssignment({ membership_id: "", project_role: "project_engineer" });
      setNotice(t.success);
    } catch (err) { setError(err.message || t.error); }
    finally { setBusy(false); }
  }

  async function submitMaterial(event) {
    event.preventDefault();
    if (!selected) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await createPurchaseRequest(companyId, {
        project_id: selected.id,
        department: "Projects",
        description: `Material request for ${selected.name}`,
        items: [{ ...material, quantity: Number(material.quantity) }],
      });
      setMaterial({ item_description: "", quantity: "1", unit: "pcs" });
      setNotice(t.success);
    } catch (err) { setError(err.message || t.error); }
    finally { setBusy(false); }
  }

  return (
    <section className="nova-projects-workspace" dir={language === "ar" ? "rtl" : "ltr"}>
      <header className="nova-projects-header">
        <div><h2><Building2 size={22} /> {t.title}</h2><p>{t.subtitle}</p></div>
        <button type="button" onClick={refresh} disabled={busy}><RefreshCw size={16} /> {t.refresh}</button>
      </header>
      {notice && <div className="nova-projects-notice"><CheckCircle2 size={16} />{notice}</div>}
      {error && <div className="nova-projects-error"><AlertCircle size={16} />{error}</div>}
      <div className="nova-projects-grid">
        <div className="nova-projects-panel">
          <h3>{t.newProject}</h3>
          {canManage && <form onSubmit={submitProject} className="nova-projects-form">
            <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder={t.name} required maxLength={200} />
            <input value={form.code} onChange={(e) => setForm({ ...form, code: e.target.value })} placeholder={t.code} maxLength={60} />
            <textarea value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} placeholder={t.description} />
            <select value={form.status} onChange={(e) => setForm({ ...form, status: e.target.value })}>
              {["planned", "active", "on_hold", "completed", "cancelled"].map((value) => <option key={value} value={value}>{t[value]}</option>)}
            </select>
            <div className="nova-projects-inline">
              <input type="date" value={form.start_date} onChange={(e) => setForm({ ...form, start_date: e.target.value })} aria-label={t.startDate} />
              <input type="date" value={form.end_date} onChange={(e) => setForm({ ...form, end_date: e.target.value })} aria-label={t.endDate} />
            </div>
            <div className="nova-projects-inline">
              <input type="number" min="0" step="0.01" value={form.budget_amount} onChange={(e) => setForm({ ...form, budget_amount: e.target.value })} placeholder={t.budget} />
              <input value={form.currency} onChange={(e) => setForm({ ...form, currency: e.target.value.toUpperCase() })} maxLength={3} placeholder={t.currency} />
            </div>
            <button type="submit" disabled={busy}><Plus size={16} /> {t.create}</button>
          </form>}
          <div className="nova-projects-list">
            {projects.length === 0 ? <p>{t.empty}</p> : projects.map((project) => (
              <button type="button" key={project.id} className={selectedId === project.id ? "selected" : ""} onClick={() => setSelectedId(project.id)}>
                <strong>{project.name}</strong><span>{project.code || "—"} · {t[project.status] || project.status}</span>
              </button>
            ))}
          </div>
        </div>
        <div className="nova-projects-panel">
          {selected ? <>
            <h3>{selected.name}</h3>
            <p>{selected.description || selected.code || "—"}</p>{selected.budget_amount != null && <p>{t.budget}: {selected.budget_amount} {selected.currency}</p>}
            {canManageProject && <form onSubmit={submitProjectUpdate} className="nova-projects-form">
              <h4>{t.edit}</h4>
              <input value={editForm.name} onChange={(e) => setEditForm({ ...editForm, name: e.target.value })} placeholder={t.name} required maxLength={200} />
              <input value={editForm.code} onChange={(e) => setEditForm({ ...editForm, code: e.target.value })} placeholder={t.code} maxLength={60} />
              <textarea value={editForm.description} onChange={(e) => setEditForm({ ...editForm, description: e.target.value })} placeholder={t.description} />
              <select value={editForm.status} disabled={!canManage} onChange={(e) => setEditForm({ ...editForm, status: e.target.value })}>
                {["planned", "active", "on_hold", "completed", "cancelled"].map((value) => <option key={value} value={value}>{t[value]}</option>)}
              </select>
              <div className="nova-projects-inline">
                <input type="date" value={editForm.start_date} onChange={(e) => setEditForm({ ...editForm, start_date: e.target.value })} aria-label={t.startDate} />
                <input type="date" value={editForm.end_date} onChange={(e) => setEditForm({ ...editForm, end_date: e.target.value })} aria-label={t.endDate} />
              </div>
              <div className="nova-projects-inline">
                <input type="number" min="0" step="0.01" value={editForm.budget_amount} onChange={(e) => setEditForm({ ...editForm, budget_amount: e.target.value })} placeholder={t.budget} />
                <input value={editForm.currency} onChange={(e) => setEditForm({ ...editForm, currency: e.target.value.toUpperCase() })} maxLength={3} placeholder={t.currency} />
              </div>
              <button type="submit" disabled={busy}>{t.save}</button>
            </form>}
            {canManageProject && <form onSubmit={submitAssignment} className="nova-projects-form">
              <h4><Users size={17} /> {t.team}</h4>
              <select value={assignment.membership_id} onChange={(e) => setAssignment({ ...assignment, membership_id: e.target.value })} required>
                <option value="">{t.employee}</option>
                {members.filter((member) => member.is_active).map((member) => <option key={member.id} value={member.id}>{member.full_name || member.email || member.id}</option>)}
              </select>
              <select value={assignment.project_role} onChange={(e) => setAssignment({ ...assignment, project_role: e.target.value })}>
                {["project_engineer", "site_supervisor", "project_member", "project_viewer", "project_manager"].map((value) => <option key={value} value={value}>{t[value]}</option>)}
              </select>
              <button type="submit" disabled={busy || !assignment.membership_id}><Plus size={16} /> {t.assign}</button>
            </form>}
            <div className="nova-projects-team">
              <h4>{t.team}</h4>
              {teamMembers.length ? teamMembers.map((member) => (
                <div className="nova-projects-member" key={member.id}>
                  <span>{member.member_name || member.member_email || member.membership_id}</span>
                  {canManageProject ? <>
                    <select value={member.project_role} disabled={busy} onChange={(event) => changeProjectMemberRole(member, event.target.value)}>
                      {["project_manager", "project_engineer", "site_supervisor", "project_member", "project_viewer"]
                        .filter((role) => canManage || role !== "project_manager")
                        .map((role) => <option key={role} value={role}>{t[role] || role}</option>)}
                    </select>
                    <button type="button" disabled={busy || member.project_role === "project_manager" && teamMembers.filter((item) => item.is_active && item.project_role === "project_manager").length <= 1} onClick={() => removeProjectMember(member)}>{t.closeMember}</button>
                  </> : <span>{t[member.project_role] || member.project_role}</span>}
                </div>
              )) : <p>{t.teamEmpty}</p>}
            </div>
            <div className="nova-projects-costs"><h4>{t.costSummary}</h4><p>{t.committed}</p>{(costSummary?.committed_purchase_orders || []).map((row) => <div key={row.currency}>{row.currency} {row.amount}</div>)}<p>{t.received}</p>{(costSummary?.received_merchandise_value || []).map((row) => <div key={row.currency}>{row.currency} {row.amount}</div>)}<small>{t.basisNote}</small></div>
            {canRequestMaterials && <form onSubmit={submitMaterial} className="nova-projects-form">
              <h4><ClipboardList size={17} /> {t.request}</h4>
              <input value={material.item_description} onChange={(e) => setMaterial({ ...material, item_description: e.target.value })} placeholder={t.item} required />
              <div className="nova-projects-inline">
                <input type="number" min="0.0001" step="0.0001" value={material.quantity} onChange={(e) => setMaterial({ ...material, quantity: e.target.value })} placeholder={t.quantity} required />
                <input value={material.unit} onChange={(e) => setMaterial({ ...material, unit: e.target.value })} placeholder={t.unit} required />
              </div>
              <button type="submit" disabled={busy}><ClipboardList size={16} /> {t.send}</button>
            </form>}
          </> : <p>{projects.length ? t.select : t.empty}</p>}
        </div>
      </div>
      <style>{`
        .nova-projects-workspace{display:grid;gap:18px;color:var(--text-primary,var(--text,inherit))}
        .nova-projects-header{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}
        .nova-projects-header h2{display:flex;align-items:center;gap:10px;margin:0;font-size:21px}
        .nova-projects-header p{margin:5px 0 0;color:var(--text-muted,#777)}
        .nova-projects-grid{display:grid;grid-template-columns:minmax(260px,.9fr) minmax(300px,1.1fr);gap:16px}
        .nova-projects-panel{border:1px solid var(--border,#ddd);border-radius:16px;padding:16px;background:var(--surface,#fff);min-width:0}
        .nova-projects-panel h3{margin:0 0 14px}
        .nova-projects-form{display:grid;gap:9px;margin:12px 0 18px}
        .nova-projects-form input,.nova-projects-form textarea,.nova-projects-form select{width:100%;min-width:0;padding:10px 12px;border:1px solid var(--border,#ddd);border-radius:9px;background:var(--surface,#fff);color:inherit;font:inherit}
        .nova-projects-form textarea{min-height:72px;resize:vertical}
        .nova-projects-form button,.nova-projects-header button{display:inline-flex;align-items:center;justify-content:center;gap:8px;padding:10px 14px;border:0;border-radius:9px;background:var(--accent,#6654d9);color:white;font:inherit;font-weight:700;cursor:pointer}
        .nova-projects-list{display:grid;gap:8px}
        .nova-projects-list button{display:grid;gap:4px;text-align:start;padding:12px;border:1px solid var(--border,#ddd);border-radius:10px;background:transparent;color:inherit;cursor:pointer}
        .nova-projects-list button.selected{border-color:var(--accent,#6654d9);background:var(--accent-soft,rgba(102,84,217,.08))}
        .nova-projects-list span{font-size:12px;color:var(--text-muted,#777)}
        .nova-projects-team,.nova-projects-costs{border-top:1px solid var(--border,#ddd);padding-top:10px;margin-top:14px}.nova-projects-team div,.nova-projects-costs div{padding:5px 0;font-size:13px}.nova-projects-member{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.nova-projects-member span{flex:1}.nova-projects-member select{max-width:190px;padding:6px;border:1px solid var(--border,#ddd);border-radius:8px;background:var(--surface,#fff);color:inherit}
        .nova-projects-inline{display:grid;grid-template-columns:1fr 1fr;gap:8px}
        .nova-projects-notice,.nova-projects-error{display:flex;gap:8px;align-items:center;padding:10px 12px;border-radius:10px;background:var(--surface-soft,#f4f4f6)}
        @media(max-width:760px){.nova-projects-grid{grid-template-columns:1fr}}
      `}</style>
    </section>
  );
}
